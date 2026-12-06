"""Validate local inputs, resumable state and the mirrored back silhouette."""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

import common as C

VIEWS = ('ref', 'front', 'side', 'back')
PRODUCTS = ('model.json', 'slices.png', 'views.png', 'turntable.png', 'review.json')


def fingerprint(cfg):
    # Geometry and art changes invalidate views; build/depth adjustments do not.
    data = {k: v for k, v in cfg.items() if k not in ('build', 'depth', 'config_dir')}
    data['pose_content'] = C.pose_source(cfg).read_text(encoding='utf-8')
    for key in ('ref', 'style_image'):
        if cfg.get(key):
            data[key] = hashlib.sha256(Path(C.rel(cfg, cfg[key])).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def check_state(cfg, d, *, initialize=False):
    expected = fingerprint(cfg)
    path = d / 'workflow.json'
    if path.exists():
        if json.loads(path.read_text())['fingerprint'] != expected:
            raise ValueError('character, pose or reference changed; use --restart to archive the previous run')
    elif initialize:
        path.write_text(json.dumps({'fingerprint': expected}, indent=2) + '\n')
    else:
        raise ValueError('run make_views.py for this config before building')


def rgba_image(path):
    with Image.open(path) as src:
        im = src.convert('RGBA')
    alpha = np.array(im.getchannel('A'))
    if not (alpha > 128).any():
        raise ValueError(f'empty figure: {path}')
    if not (alpha < 128).any():
        raise ValueError(f'background must be transparent: {path}')
    return im


def normalized_mask(path, *, mirror=False):
    im = rgba_image(path)
    a = np.array(im.getchannel('A')) > 128
    if mirror:
        a = a[:, ::-1]
    ys, xs = np.nonzero(a)
    crop = Image.fromarray(a[ys.min():ys.max()+1, xs.min():xs.max()+1].astype('uint8') * 255)
    scale = 900 / crop.height
    width = max(1, round(crop.width * scale))
    if width > 1800:
        raise ValueError('figure is too wide for a standing humanoid')
    canvas = Image.new('L', (1800, 900))
    canvas.paste(crop.resize((width, 900), Image.Resampling.NEAREST), ((1800-width)//2, 0))
    return np.array(canvas) > 128


def back_iou(d):
    front = normalized_mask(d / 'front.png', mirror=True)
    back = normalized_mask(d / 'back.png')
    return float((front & back).sum() / (front | back).sum())


def check_ready(cfg, d):
    check_state(cfg, d)
    required = [f'{v}.png' for v in VIEWS] + [
        'doll/front.png', 'doll/side.png', 'doll/back.png',
        'doll/front.depth.png', 'doll/back.depth.png', 'doll/rays.json']
    if cfg['depth'] == 'detailed':
        required += ['front_depth_est.png', 'back_depth_est.png']
    missing = [p for p in required if not (d / p).is_file()]
    if missing:
        raise ValueError('missing inputs: ' + ', '.join(missing) + '; resume make_views.py')
    for view in VIEWS:
        rgba_image(d / f'{view}.png')
    score = back_iou(d)
    if score < 0.9:
        raise ValueError(f'back silhouette IoU {score:.3f} < 0.9; inspect and redo back')
    return score
