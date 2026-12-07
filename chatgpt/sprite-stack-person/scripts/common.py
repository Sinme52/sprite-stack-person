"""Shared helpers for the native ChatGPT image workflow (no image API)."""
import glob, json, os, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
OUT_ROOT = Path(os.environ.get('SPRITE_STACK_OUT', 'sprite-stack-out'))

# Defaults for every character. A character file (JSON) overrides any of these.
DEFAULTS = {
    'heads': 3.5,                 # how many heads tall (chibi 3-4, realistic 7-8)
    'pose': 'stand-open',         # pose-doll pose: a file, a preset name of this skill (poses/) or of pose-doll
    'style': ('Stylized 3D game character with chunky proportions, simple flat colors and clear shapes, '
              'like a figure for a voxel game.'),
    'style_image': None,          # optional picture that shows the art style (sent with the description)
    'ref': None,                  # optional ready-made front picture of the character (skips generating it)
    'extra': '',                  # extra words for every view (must agree with the pose)
    'back_note': '',              # extra words for the back view only
    'depth': 'none',              # none | simple | detailed: how the front and back surfaces get their relief (see
                                  # build_voxels.py). none = from the side outline alone; simple = the mannequin's depth;
                                  # detailed = a depth model on the pictures (needs extra packages)
    'build': {
        'grid': [40, 32, 64],     # voxel box: depth (front-back) x width (left-right) x height (layers)
        'height': 50,             # how many layers tall the figure is
        'tmin': 1.5, 'tmax': 7.0, # thickness in front of (and behind) the middle line, in voxels, for far / near parts
        'recess': 1.0,            # hollows are at most this deep, so faces in hoods do not vanish
        'round': 0.35,            # round the cross-section: edges of a row are thinner (0 = off, 1 = box)
        'loose': True,            # small blobs beside the body (arms, held items) keep their own thickness
        'side_paint': True,       # paint the faces that look left or right from the side picture (else they show the
                                  # front and back pictures' outlines as dark stripes)
        'side_rods': True,        # add left-right rods where only the side picture shows the figure (a ponytail, a ribbon)
        'paint': 'facing',        # facing: each visible face takes the color of the picture that faces it most squarely;
                                  # halves: the front half of each rod from the front picture, the back half from the back
        'colors': 40,             # palette size (glowing voxels get up to 6 more)
        'glow': 'none',           # none | eyes (red) | eyes_y (yellow) | lava (orange cracks) | lamp (a warm light high up)
        'squeeze': True,          # a figure wider than the box is narrowed (and made thinner) to fit
        'doll_arms': True,        # arms raised above the shoulders (and items held there) are placed where the mannequin has them
        'doll_reach': False,      # turn on for arms stretched straight out (a zombie's reach): rebuilt as round rods along the mannequin's arm
        'reach_radius': 2.3,      # their thickness (half, in voxels, for a figure 50 layers tall)
    },
}


def load_config(path):
    cfg = json.loads(Path(path).read_text(encoding='utf-8'))
    if 'name' not in cfg: sys.exit(f'{path}: "name" is required')
    name = cfg['name']
    if not isinstance(name, str) or not name or name in ('.', '..') or any(c in name for c in '/\\\0'):
        raise ValueError('name must be a single folder name')
    if cfg.get('quality') is not None:
        raise ValueError('quality is not exposed by the native image tool; remove it from the config')
    out = dict(DEFAULTS); out.update({k: v for k, v in cfg.items() if k != 'build'})
    out['build'] = dict(DEFAULTS['build']); out['build'].update(cfg.get('build', {}))
    out['config_dir'] = str(Path(path).resolve().parent)
    if not out.get('ref') and not out.get('description'): sys.exit(f'{path}: give "description" (to draw the character) or "ref" (a picture of it)')
    if out['depth'] not in ('none', 'simple', 'detailed'):
        raise ValueError('depth must be none, simple or detailed')
    if not isinstance(out['heads'], (int, float)) or not 1 <= out['heads'] <= 12:
        raise ValueError('heads must be between 1 and 12')
    b = out['build']
    if len(b['grid']) != 3 or any(type(n) is not int or n < 2 for n in b['grid']):
        raise ValueError('build.grid must contain three integers >= 2')
    if type(b['height']) is not int or b['height'] < 2:
        raise ValueError('build.height must be an integer >= 2')
    if b['paint'] not in ('facing', 'halves'):
        raise ValueError('build.paint must be facing or halves')
    if type(b['colors']) is not int or not 1 <= b['colors'] <= 249:
        raise ValueError('build.colors must be between 1 and 249 (six slots reserved for glow)')
    return out


def args_with_depth(argv):
    """Split --depth MODE (and --depth=MODE) off the command line: (other arguments, mode or None)."""
    out, depth, k = [], None, 0
    while k < len(argv):
        a = argv[k]
        if a == '--depth' and k + 1 < len(argv): depth = argv[k + 1]; k += 2; continue
        if a.startswith('--depth='): depth = a.split('=', 1)[1]
        else: out.append(a)
        k += 1
    if depth not in (None, 'none', 'simple', 'detailed'): sys.exit(f'--depth must be none, simple or detailed, not {depth!r}')
    return out, depth


def rel(cfg, p):
    """A path from the character file, relative to that file's folder."""
    if p is None: return None
    q = Path(p)
    return str(q if q.is_absolute() else Path(cfg['config_dir']) / q)


def clear_hidden(path):
    """Set the color of fully transparent pixels to black. GPT Image leaves color there (a glowing lantern's light spreads
    over the whole background), which shows up as a colored halo wherever the alpha is dropped, e.g. in a JPEG sheet."""
    from PIL import Image
    import numpy as np
    im = Image.open(path)
    if im.mode != 'RGBA': return
    a = np.array(im); a[a[..., 3] == 0, :3] = 0
    Image.fromarray(a).save(path)


def work(cfg):
    d = (OUT_ROOT / cfg['name']).resolve()
    if SKILL.resolve() == d or SKILL.resolve() in d.parents:
        raise ValueError('write outputs outside the skill directory')
    (d / 'doll').mkdir(parents=True, exist_ok=True)
    (d / 'tmp').mkdir(exist_ok=True)
    return d


def pose_doll_dir():
    """The pose-doll skill folder (POSE_DOLL overrides the search)."""
    if os.environ.get('POSE_DOLL'):
        p = Path(os.environ['POSE_DOLL']).expanduser().resolve()
        if not (p / 'scripts' / 'render.mjs').is_file():
            raise ValueError(f'POSE_DOLL has no scripts/render.mjs: {p}')
        return p
    home = Path.home()
    roots = list(Path.cwd().resolve().parents)[:4]
    roots.insert(0, Path.cwd().resolve())
    pats = []
    for root in roots:
        pats += [root / '.agents/skills/pose-doll', root / '.codex/skills/pose-doll',
                 root / 'pose-doll/build/chatgpt/pose-doll', root / 'pose-doll']   # a pose-doll clone's assembled ChatGPT edition
    codex = Path(os.environ.get('CODEX_HOME', home / '.codex'))
    pats += [home / '.agents/skills/pose-doll', codex / 'skills/pose-doll',
             codex / 'skills/remote-skills/*', home / '.claude/skills/pose-doll']
    for pat in pats:
        for hit in sorted(glob.glob(str(pat), recursive=True)):
            if (Path(hit) / 'SKILL.md').is_file() and (Path(hit) / 'scripts' / 'render.mjs').is_file(): return Path(hit).resolve()
    sys.exit('pose-doll skill not found; install it or set POSE_DOLL=/path/to/pose-doll')


def pose_source(cfg):
    p = cfg['pose']
    for c in (rel(cfg, p), str(SKILL / 'poses' / f'{p}.json')):
        if c and os.path.exists(c): return Path(c)
    # Only a pose-doll preset needs pose-doll: a pose file or one of this skill's poses must resolve without it,
    # so that build_voxels.py and estimate_depth.py still run where pose-doll is not installed.
    src = pose_doll_dir() / 'scripts' / 'poses' / f'{p}.json'
    if not src.exists(): sys.exit(f'pose not found: {p}')
    return src


def pose_file(cfg, d):
    """Write the pose with this character's head count to <work>/doll/pose.json."""
    src = pose_source(cfg)
    pose = json.loads(src.read_text(encoding='utf-8'))
    pose.setdefault('build', {})['headsTall'] = cfg['heads']
    pose.setdefault('camera', {})['view'] = 'front'
    out = d / 'doll' / 'pose.json'
    out.write_text(json.dumps(pose, indent=2), encoding='utf-8')
    return str(out)


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-600:])
    return r.stdout
