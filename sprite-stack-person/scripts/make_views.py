#!/usr/bin/env python3
"""Make the pictures a sprite-stack person is built from, with pose-doll and gpt-image.

  python3 make_views.py character.json [--redo ref,front,side,back,depth,doll] [--quality low|medium|high]
                                      [--depth none|simple|detailed]

Writes into ./sprite-stack-out/<name>/ (SPRITE_STACK_OUT changes the root):
  ref.png          the character standing, seen from the front (drawn from "description", or copied from "ref")
  front.png        the character in the pose, from the front            (pose-doll pose2image, azimuth 0)
  side.png         the same, from the character's right (front faces right) (azimuth 270, with front.png for details)
  back.png         the same, from behind. Made from 3 pictures: ref.png, the mannequin from behind, and the
                   mirrored outline of front.png, so the back fills exactly the front's silhouette.
                   Two are drawn; the one whose outline matches best is kept (IoU is printed).
  doll/            the pose with this head count, the mannequin's depth from front and back, and rays.json
                   (where each line of sight passes through the mannequin, part by part)
  front_depth_est.png, back_depth_est.png
                   only with "depth": "detailed": depth (white = near) estimated from front.png / back.png by a
                   depth model (Depth Anything V2 through Hugging Face transformers; see DETAILED below)
Pictures that already exist are kept; --redo names the ones to make again.
About 5 images are generated per character (ref 1, front 1, side 1, back 2), at the quality
of the character file's "quality" (default low) or --quality. Depth ("depth" or --depth) costs no images:
none and simple need nothing more, detailed runs a local model.
"""
import json, os, shutil, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

SIZE = '1024x1536'
KEEP = "Keep the art style, the outfit, hair, colors and proportions of IMAGE 1 exactly. Plain, even lighting, no ground, no shadow. "
HIDDEN = (" This is a BACK view: we see the back of the head and the back of the clothes. "
          "Anything held in front of the chest is hidden behind the body: do not draw hands that the body hides.")
DEPTH_MODEL = os.environ.get('SPRITE_STACK_DEPTH_MODEL', 'depth-anything/Depth-Anything-V2-Small-hf')
DETAILED = f"""\"depth\": \"detailed\" estimates depth from the pictures with a depth model ({DEPTH_MODEL}),
which needs two Python packages that are not installed here:

  python3 -m pip install torch transformers

(PyTorch and Hugging Face transformers from PyPI: about 1 GB on disk with what they pull in. The model itself,
about 100 MB, is downloaded from Hugging Face to ~/.cache/huggingface the first time. SPRITE_STACK_DEPTH_MODEL picks
another depth-estimation model.) To keep them apart from your other Python packages, use a virtual environment:

  python3 -m venv ~/.venvs/sprite-depth
  ~/.venvs/sprite-depth/bin/python -m pip install torch transformers pillow numpy

and run make_views.py and build_voxels.py with ~/.venvs/sprite-depth/bin/python.
Or use "depth": "simple" (the mannequin's depth, nothing to install) or "none" (the default)."""
OUTLINE = """You are given three images.
IMAGE 1 is the CHARACTER reference, seen from the FRONT. We will see this character from BEHIND, so draw its back: the back of the head and hair, the back of the clothes, the heels. Because we look from behind, everything on the character's own right side now appears on the OTHER side of the picture; IMAGE 3 shows exactly where every part goes. Copy this character exactly: identical hairstyle and hair color, outfit, colors, body proportions and build, accessories and anything it carries, and the same art style and rendering quality.
IMAGE 2 is only a POSE reference: a featureless jointed artist's mannequin seen from behind. Take ONLY the body pose and the limb positions from it. Copy nothing else from it: not its grey/blue/red colors, not its ball joints, not its plastic surface, not its stick-like proportions, and NOT its size or position in the picture. On the mannequin, the BLUE limbs are the character's own LEFT arm and leg, and the RED limbs are the character's own RIGHT arm and leg. Grey objects on the mannequin are only stand-ins for items the character holds.
IMAGE 3 is the exact OUTLINE (black silhouette on white) that the finished figure must fill. Draw the character so that its outer silhouette matches this black shape as exactly as possible: the same position in the picture, the same overall height (the top of the head or hat and the soles of the feet at the same heights), the same width, the same head size and position, the same shoulder line, the same arm and leg positions, and the same shape and side of the hair, hat, horns and anything carried. Nothing of the figure may stick out of the black shape, and the black shape must be filled completely. Do not copy its black color: the figure has its own colors from IMAGE 1.
Task: draw the character from IMAGE 1 seen from behind, in the pose of IMAGE 2, filling exactly the outline of IMAGE 3.
{pose}
{note}
Plain, even lighting, no ground, no shadow. Output a single full-body character, fully transparent background, no text, no frame, no mannequin."""


QUALITY = 'low'   # set from the character file or --quality


def gpt(args, d, name):
    """Run the gpt-image skill; return the written files (in d/tmp)."""
    out = C.run([sys.executable, C.gpt_image_script(), *args, '--quality', QUALITY, '--out-dir', d / 'tmp', '--name', name])
    return json.loads(out)['files']


def make_ref(cfg, d):
    if cfg.get('ref'):
        Image.open(C.rel(cfg, cfg['ref'])).convert('RGBA').save(d / 'ref.png'); C.clear_hidden(d / 'ref.png'); return 'copied'
    text = (f"Draw this character: {cfg['description']}. About {cfg['heads']} heads tall. Full body, seen from the FRONT, facing the viewer, "
            "standing straight with both arms hanging down a little away from the body, empty hands, feet a little apart. "
            f"{cfg['style']} Orthographic view at chest height, no perspective. Plain, even lighting, no ground, no shadow, crisp clean silhouette, "
            "fully transparent background, no text.")
    if cfg.get('style_image'):
        files = gpt(['edit', '--image', C.rel(cfg, cfg['style_image']), '--prompt', 'IMAGE 1 shows only the ART STYLE. Draw a NEW character in that style. ' + text,
                     '--size', SIZE, '--background', 'transparent'], d, 'ref')
    else:
        files = gpt(['generate', '--prompt', text, '--size', SIZE, '--background', 'transparent'], d, 'ref')
    shutil.copy(files[0], d / 'ref.png'); C.clear_hidden(d / 'ref.png'); return 'drawn'


def render_doll(cfg, d, pose):
    """The mannequin's depth from the front and from behind (fixed frame, same as doll_rays.mjs), and rays.json."""
    PD = C.pose_doll_dir()
    for v, az in (('front', 0), ('back', 180)):
        C.run(['node', PD / 'scripts' / 'render.mjs', pose, '--azimuth', az, '--elevation', 0, '--heads', cfg['heads'], '--size', SIZE,
               '--frame', 'fixed', '--background', 'transparent', '--layers', 'depth', '--out', d / 'doll' / f'{v}.png'])
    C.run(['node', C.HERE / 'doll_rays.mjs', pose, d / 'doll' / 'rays.json'], env={**os.environ, 'POSE_DOLL': str(PD), 'FRAME': 'fixed'})
    return 'ok'


def pose_view(cfg, d, pose, view, az):
    PD = C.pose_doll_dir()
    cmd = [sys.executable, PD / 'scripts' / 'pose2image.py', '--character', d / 'ref.png', '--pose', pose, '--azimuth', az, '--elevation', 0,
           '--heads', cfg['heads'], '--size', SIZE, '--background', 'transparent', '--extra', KEEP + cfg['extra'], '--quality', QUALITY, '--out-dir', d / 'tmp', '--name', view]
    if view != 'front': cmd += ['--consistency', d / 'front.png']
    C.run(cmd)
    shutil.copy(d / 'tmp' / f'{view}.png', d / f'{view}.png'); C.clear_hidden(d / f'{view}.png'); return 'ok'


def mask(p, flip):
    im = Image.open(p).convert('RGBA')
    if flip: im = im.transpose(Image.FLIP_LEFT_RIGHT)
    a = np.array(im)[..., 3] > 128; ys, xs = np.nonzero(a)
    return np.array(Image.fromarray(a[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255).resize((300, 900))) > 127


def outline_back(cfg, d, pose):
    a = np.array(Image.open(d / 'front.png').convert('RGBA').transpose(Image.FLIP_LEFT_RIGHT))[..., 3] > 128
    sil = np.full(a.shape, 255, np.uint8); sil[a] = 0
    Image.fromarray(sil).convert('RGB').save(d / 'tmp' / 'outline.png')
    PD = C.pose_doll_dir()
    dry = json.loads(C.run([sys.executable, PD / 'scripts' / 'pose2image.py', '--character', d / 'ref.png', '--pose', pose, '--azimuth', 180, '--elevation', 0,
                            '--heads', cfg['heads'], '--size', SIZE, '--background', 'transparent', '--out-dir', d / 'tmp', '--name', 'back_pose', '--dry-run']))
    line = next((l for l in dry['prompt'].split('\n') if l.startswith('Pose details')), '')   # pose2image's words for the pose
    note = KEEP + cfg['extra'] + HIDDEN + ' ' + cfg['back_note']
    files = gpt(['edit', '--image', d / 'ref.png', '--image', dry['pose_png'], '--image', d / 'tmp' / 'outline.png', '--prompt', OUTLINE.format(pose=line, note=note),
                 '--size', SIZE, '--background', 'transparent', '--n', 2], d, 'back')
    f = mask(d / 'front.png', True)
    scores = []
    for p in files:
        b = mask(p, False); scores.append((float((f & b).sum() / (f | b).sum()), p))
    best = max(scores)
    shutil.copy(best[1], d / 'back.png'); C.clear_hidden(d / 'back.png')
    return 'outline IoU ' + ' / '.join(f'{s:.3f}' for s, _ in scores) + f' -> kept {best[0]:.3f}'


def estimate_depth(d, views):
    """Depth (white = near) of front.png / back.png from a depth model, kept only inside the figure."""
    try:
        from transformers import pipeline
    except ImportError:
        sys.exit(DETAILED)
    pipe = pipeline('depth-estimation', model=DEPTH_MODEL)
    for view in views:
        im = Image.open(d / f'{view}.png').convert('RGBA')
        bg = Image.new('RGBA', im.size, (128, 128, 128, 255)); bg.alpha_composite(im)   # a plain grey background
        dep = np.array(pipe(bg.convert('RGB'))['depth'].convert('L').resize(im.size, Image.BILINEAR)).astype(np.float32)
        fig = np.array(im)[..., 3] > 128
        v = dep[fig]; lo, hi = np.percentile(v, 1), np.percentile(v, 99)
        out = np.where(fig, 1 + 254 * np.clip((dep - lo) / max(1.0, hi - lo), 0, 1), 0).astype(np.uint8)
        Image.fromarray(out).save(d / f'{view}_depth_est.png')
    return 'ok'


def main():
    argv, depth = C.args_with_depth(sys.argv[1:])
    args = [a for k, a in enumerate(argv) if not a.startswith('--') and (k == 0 or argv[k - 1] not in ('--redo', '--quality'))]
    if not args: sys.exit(__doc__)
    redo = set(sys.argv[sys.argv.index('--redo') + 1].split(',')) if '--redo' in sys.argv else set()
    cfg = C.load_config(args[0]); d = C.work(cfg)
    if depth: cfg['depth'] = depth
    if cfg['depth'] == 'detailed':   # check before drawing anything
        try:
            import transformers  # noqa: F401
        except ImportError:
            sys.exit(DETAILED)
    global QUALITY
    QUALITY = sys.argv[sys.argv.index('--quality') + 1] if '--quality' in sys.argv else cfg['quality']
    need = lambda k, f: k in redo or not (d / f).exists()
    log = lambda *a: print(cfg['name'], *a, flush=True)
    pose = C.pose_file(cfg, d)
    with ThreadPoolExecutor(2) as ex:
        jobs = []
        if need('doll', 'doll/rays.json'): jobs.append(('doll', ex.submit(render_doll, cfg, d, pose)))
        if need('ref', 'ref.png'): log('ref', make_ref(cfg, d))
        if need('front', 'front.png'): log('front', pose_view(cfg, d, pose, 'front', 0))
        for k, f in jobs: log(k, f.result())
    todo = [(k, fn) for k, fn in (('side', lambda: pose_view(cfg, d, pose, 'side', 270)), ('back', lambda: outline_back(cfg, d, pose))) if need(k, f'{k}.png')]
    with ThreadPoolExecutor(2) as ex:
        for (k, _), r in zip(todo, ex.map(lambda j: j[1](), todo)): log(k, r)
    if cfg['depth'] == 'detailed':
        todo = [v for v in ('front', 'back') if need('depth', f'{v}_depth_est.png')]
        if todo: log('depth', estimate_depth(d, todo))
    log('done ->', d)


if __name__ == '__main__':
    main()
