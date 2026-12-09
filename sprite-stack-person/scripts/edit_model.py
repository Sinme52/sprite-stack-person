#!/usr/bin/env python3
"""Edit a voxel figure (model.json) in the browser.

  python3 edit_model.py [model.json or its folder ...] [--port 8740] [--no-open]
  python3 edit_model.py --render model.json [...]

The first form starts a small server on this computer only (127.0.0.1) and opens the editor
(../editor/editor.html) in the browser. The editor lists every figure under ./sprite-stack-out
(or $SPRITE_STACK_OUT) and the ones given here, and saves back to the same file:

  - the first save of a file keeps the original as model.orig.json next to it
  - saving a model.json redraws slices.png, views.png and turntable.png in its folder
  - "save as" writes <out>/<name>/model.json

--render redraws the pictures of a model.json edited some other way.

The editor also works without this server: open editor.html directly, load files with the
open button (or drop them on the page) and save by download.
"""
import base64, json, os, shutil, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

HERE = Path(__file__).resolve().parent
EDITOR = HERE.parent / 'editor' / 'editor.html'
MAX_SIDE = 512


def out_root():
    return Path(os.environ.get('SPRITE_STACK_OUT', 'sprite-stack-out')).resolve()


def model_path(p):
    """A model.json from a path to it or to its folder."""
    p = Path(p).expanduser().resolve()
    return p / 'model.json' if p.is_dir() else p


def check_model(m):
    """The model as (data bytes, pal) after checking it is whole; raises ValueError."""
    w, h, l = (int(m[k]) for k in ('w', 'h', 'l'))
    if not all(1 <= v <= MAX_SIDE for v in (w, h, l)): raise ValueError('frame size out of range')
    pal = m['pal']
    if not isinstance(pal, list) or len(pal) > 255: raise ValueError('pal must be a list of at most 255 colors')
    for p in pal:
        if len(p) != 4 or not all(isinstance(v, int) and 0 <= v <= 255 for v in p): raise ValueError('bad color in pal')
    data = base64.b64decode(m['data'])
    if len(data) != w * h * l: raise ValueError(f'data has {len(data)} bytes, the frame needs {w * h * l}')
    if data and max(data) > len(pal): raise ValueError('data uses a color that is not in pal')
    return data, pal


def render(path):
    """Redraw slices.png, views.png and turntable.png next to a model.json."""
    import numpy as np
    sys.path.insert(0, str(HERE))
    from build_voxels import write_pictures
    m = json.loads(Path(path).read_text())
    data, pal = check_model(m)
    arr = np.frombuffer(data, np.uint8).reshape(m['l'], m['h'], m['w'])
    write_pictures(Path(path).parent, arr, pal)
    return [str(Path(path).parent / n) for n in ('slices.png', 'views.png', 'turntable.png')]


def save(path, model):
    """Write a model.json (keeping the first original as model.orig.json) and redraw its pictures."""
    check_model(model)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    orig = path.with_name(path.stem + '.orig.json')
    if path.exists() and not orig.exists(): shutil.copy2(path, orig)
    path.write_text(json.dumps(model, separators=(',', ':')))
    pics = render(path) if path.name == 'model.json' else []
    return {'ok': True, 'path': str(path), 'pictures': pics, 'backup': str(orig) if orig.exists() else None}


class Editor:
    def __init__(self, models):
        self.models = [model_path(p) for p in models]
        self.roots = {out_root(), Path.cwd().resolve()} | {p.parent for p in self.models}

    def allowed(self, p):
        p = Path(p).expanduser().resolve()
        return p.suffix == '.json' and any(r == p or r in p.parents for r in self.roots)

    def listing(self):
        found = {p for p in self.models if p.exists()}
        if out_root().is_dir(): found |= set(out_root().glob('*/model.json'))
        found = sorted(found, key=lambda p: -p.stat().st_mtime)
        return [{'name': p.parent.name if p.name == 'model.json' else p.stem, 'path': str(p)} for p in found]

    def new_path(self, name):
        name = str(name).strip()
        if not name or name in ('.', '..') or any(c in name for c in '/\\:') or name.startswith('.'):
            raise ValueError('bad name')
        return out_root() / name / 'model.json'


def handler(ed):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def send(self, code, body, ctype='application/json; charset=utf-8'):
            if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path); q = parse_qs(u.query)
            if u.path in ('/', '/editor.html'):
                return self.send(200, EDITOR.read_bytes(), 'text/html; charset=utf-8')
            if u.path == '/api/list':
                return self.send(200, {'models': ed.listing(), 'out': str(out_root())})
            if u.path == '/api/model':
                p = (q.get('path') or [''])[0]
                if not ed.allowed(p) or not Path(p).is_file(): return self.send(404, {'error': 'not found'})
                return self.send(200, Path(p).read_bytes())
            self.send(404, {'error': 'not found'})

        def do_POST(self):
            if urlparse(self.path).path != '/api/save': return self.send(404, {'error': 'not found'})
            # a page from another site can post here too: accept only our own page
            origin = self.headers.get('Origin')
            if origin and urlparse(origin).netloc != self.headers.get('Host'): return self.send(403, {'error': 'forbidden'})
            try:
                req = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                p = ed.new_path(req['name']) if req.get('name') else Path(req['path']).expanduser().resolve()
                if not ed.allowed(p): return self.send(403, {'error': 'can only save inside the output folder or next to the opened models'})
                if req.get('name') and p.exists() and not req.get('overwrite'):
                    return self.send(409, {'error': 'exists', 'path': str(p)})
                res = save(p, req['model'])
                ed.models.append(p); ed.roots.add(p.parent)
                self.send(200, res)
            except (KeyError, ValueError, TypeError) as e:
                self.send(400, {'error': str(e)})
    return H


def main(argv):
    if '--render' in argv:
        for a in [a for a in argv if a != '--render']:
            print('\n'.join(render(model_path(a))))
        return
    port, opened = 8740, True
    if '--port' in argv: i = argv.index('--port'); port = int(argv[i + 1]); del argv[i:i + 2]
    if '--no-open' in argv: argv.remove('--no-open'); opened = False
    ed = Editor(argv)
    for p in ed.models:
        if not p.exists(): sys.exit(f'not found: {p}')
    for k in range(20):
        try: srv = ThreadingHTTPServer(('127.0.0.1', port + k), handler(ed)); break
        except OSError: continue
    else: sys.exit('no free port')
    url = f'http://127.0.0.1:{srv.server_port}/'
    if ed.models: url += '?model=' + quote(str(ed.models[0]))
    print(f'voxel editor: {url}\n(out folder: {out_root()}; Ctrl+C to stop)', flush=True)
    if opened: threading.Timer(0.4, webbrowser.open, (url,)).start()
    try: srv.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == '__main__':
    main(sys.argv[1:])
