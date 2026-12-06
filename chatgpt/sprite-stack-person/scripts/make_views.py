#!/usr/bin/env python3
"""Prepare native image-tool requests and import results; never call an image API."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil

import numpy as np
from PIL import Image

import common as C
from prompts import SIZE, KEEP, HIDDEN, OUTLINE
from workflow import VIEWS, PRODUCTS, check_state, check_ready, rgba_image, back_iou


def archive(d, paths):
    paths = [p for p in paths if p.exists()]
    if not paths:
        return
    dest = d / 'archive' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    for p in paths:
        target = dest / p.relative_to(d)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(target))


def invalidate(d, stage):
    dependent = {'ref': VIEWS, 'front': ('front', 'side', 'back'),
                 'side': ('side',), 'back': ('back',)}[stage]
    paths = [d / f'{v}.png' for v in dependent] + [d / p for p in PRODUCTS]
    if stage in ('ref', 'front', 'back'):
        paths += [d / f'{v}_depth_est.png' for v in ('front', 'back')]
    if stage in ('ref', 'front'):
        paths += [d / 'outline.png']
    paths += list((d / 'requests').glob('*.json'))
    archive(d, paths)


def import_image(d, stage, source):
    source = Path(source).expanduser().resolve()
    if source in [d / f'{v}.png' for v in VIEWS] or d / 'doll' in source.parents or d / 'archive' in source.parents:
        raise ValueError('import a separate generated image outside active inputs, doll/ and archive/')
    im = rgba_image(source)
    invalidate(d, stage)
    im.save(d / f'{stage}.png')
    C.clear_hidden(d / f'{stage}.png')


def render_doll(cfg, d):
    pd = C.pose_doll_dir()
    pose = C.pose_file(cfg, d)
    for view, az in (('front', 0), ('side', 270), ('back', 180)):
        outputs = [d / 'doll' / f'{view}{suffix}' for suffix in ('.png', '.json', '.depth.png')]
        if all(p.is_file() for p in outputs):
            continue
        C.run(['node', pd / 'scripts/render.mjs', pose, '--azimuth', az, '--elevation', 0,
               '--heads', cfg['heads'], '--size', SIZE, '--frame', 'fixed',
               '--background', 'transparent', '--layers', 'depth', '--out', outputs[0]])
    if not (d / 'doll/rays.json').is_file():
        C.run(['node', C.HERE / 'doll_rays.mjs', pose, d / 'doll/rays.json'],
              env={**os.environ, 'POSE_DOLL': str(pd), 'FRAME': 'fixed'})


def request(cfg, d, stage):
    refs, roles, warnings = [], [], []
    if stage == 'ref':
        prompt = (f"Draw this character: {cfg['description']}. About {cfg['heads']} heads tall. "
                  "Full body seen from the FRONT, facing the viewer, standing straight with arms "
                  "hanging down a little away from the body, empty hands, feet a little apart. "
                  f"{cfg['style']} Orthographic view at chest height, no perspective. "
                  "Plain even lighting, no ground or shadow, crisp silhouette, transparent background, no text. "
                  "Use a portrait canvas, approximately 2:3, with margin around the whole figure.")
        if cfg.get('style_image'):
            refs = [Path(C.rel(cfg, cfg['style_image'])).resolve()]
            roles = ['art style only; create a new character']
            prompt = 'IMAGE 1 shows only the ART STYLE. Create a NEW character in that style. ' + prompt
    else:
        render_doll(cfg, d)
        sidecar = json.loads((d / 'doll' / f'{stage}.json').read_text())
        description = sidecar['description']
        warnings = sidecar.get('warnings') or []
        refs = [d / 'ref.png', d / 'doll' / f'{stage}.png']
        roles = ['character appearance', 'target pose and camera only']
        if stage == 'back':
            a = np.array(rgba_image(d / 'front.png').transpose(Image.Transpose.FLIP_LEFT_RIGHT).getchannel('A')) > 128
            Image.fromarray(np.where(a, 0, 255).astype('uint8')).convert('RGB').save(d / 'outline.png')
            refs.append(d / 'outline.png')
            roles.append('exact mirrored front silhouette; fill this shape')
            prompt = OUTLINE.format(pose=description, note=KEEP + cfg['extra'] + HIDDEN + ' ' + cfg['back_note'])
            prompt += ' Use the same canvas aspect ratio as IMAGE 3.'
        else:
            prompt = ("IMAGE 1 defines character appearance. IMAGE 2 defines ONLY the pose and camera. "
                      "Do not copy the mannequin's colors, ball joints, materials or proportions. "
                      "Its BLUE limbs are the character's LEFT and RED limbs the RIGHT. "
                      f"Pose details: {description}\n{KEEP}{cfg['extra']} "
                      "Orthographic view at chest height. Full body, transparent background, no text or frame. "
                      "Use a portrait canvas, approximately 2:3, with margins around the whole figure.")
            if stage == 'side':
                refs.append(d / 'front.png')
                roles.append('accepted front appearance; preserve outfit and proportions')
                prompt += " IMAGE 3 confirms appearance. Draw a strict RIGHT SIDE profile: face points RIGHT."
    for p in refs:
        if not p.is_file():
            raise ValueError(f'missing reference: {p}')
    args = {'prompt': prompt, 'transparent_background': True}
    if refs:
        args['referenced_image_paths'] = [str(p) for p in refs]
    result = {'kind': 'chatgpt-image-request', 'stage': stage, 'input_roles': roles,
              'warnings': warnings, 'tool_args': args, 'save_as': str(d / f'{stage}.png')}
    out = d / 'requests' / f'{stage}.json'
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {'status': 'awaiting_image', 'request': str(out), **result}


def prepare(cfg, *, stage='auto', source=None, redo=None, restart=False):
    d = C.work(cfg)
    if restart:
        archive(d, [p for p in d.iterdir() if p.name != 'archive'])
        (d / 'doll').mkdir(exist_ok=True)
        (d / 'tmp').mkdir(exist_ok=True)
    check_state(cfg, d, initialize=True)
    if redo:
        invalidate(d, redo)
        stage = redo
    if source:
        if stage not in VIEWS:
            raise ValueError('--import-image requires --stage ref|front|side|back')
        needed = {'ref': (), 'front': ('ref',), 'side': ('ref', 'front'), 'back': ('ref', 'front')}[stage]
        if any(not (d / f'{v}.png').is_file() for v in needed):
            raise ValueError('import reference and front before dependent views')
        import_image(d, stage, source)
        stage = 'auto'
    if not (d / 'ref.png').exists() and cfg.get('ref'):
        rgba_image(C.rel(cfg, cfg['ref'])).save(d / 'ref.png')
        C.clear_hidden(d / 'ref.png')
        if stage == 'ref':
            stage = 'auto'
    target = next((v for v in VIEWS if not (d / f'{v}.png').exists()), None) if stage == 'auto' else stage
    if target:
        if target != 'ref' and not (d / 'ref.png').exists():
            raise ValueError('complete ref first')
        if target in ('side', 'back') and not (d / 'front.png').exists():
            raise ValueError('complete front first')
        if target == 'ref' and not cfg.get('description'):
            raise ValueError('config.ref is already copied; supply description to request a new reference')
        return request(cfg, d, target)
    render_doll(cfg, d)
    if cfg['depth'] == 'detailed':
        missing = [v for v in ('front', 'back') if not (d / f'{v}_depth_est.png').is_file()]
        if missing:
            return {'status': 'awaiting_depth', 'views': missing,
                    'next': 'Run estimate_depth.py CONFIG after checking local model availability.'}
    score = back_iou(d)
    report = {'status': 'ready' if score >= 0.9 else 'redo_back', 'back_outline_iou': score,
              'out_dir': str(d), 'visual_review_required': [f'{v}.png' for v in VIEWS]}
    if score >= 0.9:
        check_ready(cfg, d)
    (d / 'review.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('config')
    ap.add_argument('--stage', choices=('auto',) + VIEWS, default='auto')
    ap.add_argument('--import-image', help='separate generated local image to accept for --stage')
    ap.add_argument('--redo', choices=VIEWS, help='archive this view and dependent outputs, then request it')
    ap.add_argument('--restart', action='store_true', help='archive previous run after character/pose changes')
    ap.add_argument('--depth', choices=('none', 'simple', 'detailed'))
    args = ap.parse_args()
    if args.redo and args.import_image:
        ap.error('use --redo or --import-image, not both')
    try:
        cfg = C.load_config(args.config)
        if args.depth:
            cfg['depth'] = args.depth
        print(json.dumps(prepare(cfg, stage=args.stage, source=args.import_image,
                                 redo=args.redo, restart=args.restart), ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        ap.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
