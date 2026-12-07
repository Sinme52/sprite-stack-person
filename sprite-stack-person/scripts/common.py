"""Shared helpers: character config, work folder, and finding the pose-doll and gpt-image skills."""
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
    'quality': 'low',             # image quality for every generated picture: low | medium | high. The pictures are only
                                  # used to build voxels about 20 wide, so low is enough; most of the cost is the input images anyway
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
    cfg = json.load(open(path, encoding='utf-8'))
    if 'name' not in cfg: sys.exit(f'{path}: "name" is required')
    out = dict(DEFAULTS); out.update({k: v for k, v in cfg.items() if k != 'build'})
    out['build'] = dict(DEFAULTS['build']); out['build'].update(cfg.get('build', {}))
    out['config_dir'] = str(Path(path).resolve().parent)
    if not out.get('ref') and not out.get('description'): sys.exit(f'{path}: give "description" (to draw the character) or "ref" (a picture of it)')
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
    d = OUT_ROOT / cfg['name']
    (d / 'doll').mkdir(parents=True, exist_ok=True)
    (d / 'tmp').mkdir(exist_ok=True)
    return d


def pose_doll_dir():
    """The pose-doll skill folder (POSE_DOLL overrides the search)."""
    if os.environ.get('POSE_DOLL'): return Path(os.environ['POSE_DOLL'])
    home = Path.home()
    pats = [home / '.claude/skills/pose-doll', home / '.claude/skills/**/pose-doll', Path('.claude/skills/pose-doll'),
            Path('/root/.claude/skills/synced/*/pose-doll'), home / '.claude/plugins/**/skills/pose-doll']
    for pat in pats:
        for hit in sorted(glob.glob(str(pat), recursive=True)):
            if (Path(hit) / 'scripts' / 'pose2image.py').exists(): return Path(hit)
    sys.exit('pose-doll skill not found; install it or set POSE_DOLL=/path/to/pose-doll')


def gpt_image_script():
    """The gpt-image skill's gpt_image.py, found the same way pose-doll finds it (GPT_IMAGE_SCRIPT overrides)."""
    sys.path.insert(0, str(pose_doll_dir() / 'scripts'))
    import pose2image
    return pose2image.skill_script()


def pose_file(cfg, d):
    """Write the pose with this character's head count to <work>/doll/pose.json and return its path."""
    p = cfg['pose']
    cands = [rel(cfg, p), str(SKILL / 'poses' / f'{p}.json'), str(pose_doll_dir() / 'scripts' / 'poses' / f'{p}.json')]
    src = next((c for c in cands if c and os.path.exists(c)), None)
    if not src: sys.exit(f'pose not found: {p}')
    pose = json.load(open(src, encoding='utf-8'))
    pose.setdefault('build', {})['headsTall'] = cfg['heads']
    pose.setdefault('camera', {})['view'] = 'front'
    out = d / 'doll' / 'pose.json'
    json.dump(pose, open(out, 'w', encoding='utf-8'), indent=2)
    return str(out)


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-600:])
    return r.stdout
