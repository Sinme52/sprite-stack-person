"""The editor's server: saving, checks and the paths it will touch (both copies of the skill)."""
import base64
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
COPIES = [ROOT / 'sprite-stack-person', ROOT / 'chatgpt/sprite-stack-person']


def load(copy):
    spec = importlib.util.spec_from_file_location(f'edit_model_{copy.parent.name}', copy / 'scripts/edit_model.py')
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def model(w=4, h=3, l=5, fill=1):
    d = np.zeros((l, h, w), np.uint8); d[0:3, 1, 1:3] = fill
    return dict(w=w, h=h, l=l, pal=[[200, 40, 40, 0], [250, 200, 60, 1]], leg=1, split=1.0, data=base64.b64encode(d.tobytes()).decode())


class EditModel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = patch.dict(os.environ, {'SPRITE_STACK_OUT': str(self.root / 'out')}); env.start(); self.addCleanup(env.stop)
        (self.root / 'out/hero').mkdir(parents=True)
        self.path = self.root / 'out/hero/model.json'
        self.path.write_text(json.dumps(model()))

    def test_both_copies_are_the_same(self):
        for rel in ('scripts/edit_model.py', 'editor/editor.html'):
            self.assertEqual((COPIES[0] / rel).read_bytes(), (COPIES[1] / rel).read_bytes(), rel)

    def test_save_keeps_the_original_and_draws_pictures(self):
        E = load(COPIES[0])
        m = model(fill=2)
        res = E.save(self.path, m)
        self.assertEqual(json.loads(self.path.read_text()), m)
        self.assertEqual(json.loads((self.path.parent / 'model.orig.json').read_text()), model())
        for n in ('slices.png', 'views.png', 'turntable.png'): self.assertTrue((self.path.parent / n).exists(), n)
        E.save(self.path, model(fill=1))   # a second save leaves the first original alone
        self.assertEqual(json.loads((self.path.parent / 'model.orig.json').read_text()), model())
        self.assertTrue(res['ok'])

    def test_check_model(self):
        E = load(COPIES[0])
        bad = model(); bad['data'] = base64.b64encode(b'\0' * 7).decode()
        self.assertRaises(ValueError, E.check_model, bad)
        bad = model(fill=3)   # color 3 is not in pal
        self.assertRaises(ValueError, E.check_model, bad)
        bad = model(); bad['pal'] = [[0, 0, 0, 0]] * 256
        self.assertRaises(ValueError, E.check_model, bad)

    def test_server_saves_only_inside_its_folders(self):
        E = load(COPIES[0])
        ed = E.Editor([str(self.path.parent)])
        srv = E.ThreadingHTTPServer(('127.0.0.1', 0), E.handler(ed))
        threading.Thread(target=srv.serve_forever, daemon=True).start(); self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        base = f'http://127.0.0.1:{srv.server_port}/'

        def post(body, origin=None):
            req = urllib.request.Request(base + 'api/save', json.dumps(body).encode(), {'Content-Type': 'application/json'})
            if origin: req.add_header('Origin', origin)
            try:
                with urllib.request.urlopen(req) as r: return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e: return e.code, json.loads(e.read())

        with urllib.request.urlopen(base) as r: self.assertIn(b'voxel editor', r.read())
        with urllib.request.urlopen(base + 'api/list') as r: self.assertEqual([m['name'] for m in json.loads(r.read())['models']], ['hero'])
        self.assertEqual(post({'path': str(self.path), 'model': model(fill=2)})[0], 200)
        self.assertEqual(post({'path': str(self.root / 'elsewhere.json'), 'model': model()})[0], 403)
        self.assertEqual(post({'path': str(self.path), 'model': model()}, origin='https://example.com')[0], 403)
        self.assertEqual(post({'name': '../x', 'model': model()})[0], 400)
        code, res = post({'name': 'hero-edit', 'model': model()})
        self.assertEqual(code, 200); self.assertTrue((self.root / 'out/hero-edit/model.json').exists())
        self.assertEqual(post({'name': 'hero-edit', 'model': model()})[0], 409)   # asks before overwriting
        self.assertEqual(post({'name': 'hero-edit', 'model': model(), 'overwrite': True})[0], 200)
        with urllib.request.urlopen(base + 'api/model?path=' + str(self.root / 'out/hero-edit/model.json')) as r:
            self.assertEqual(json.loads(r.read())['w'], 4)


if __name__ == '__main__':
    unittest.main()
