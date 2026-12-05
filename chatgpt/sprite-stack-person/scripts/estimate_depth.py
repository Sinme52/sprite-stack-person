#!/usr/bin/env python3
"""Estimate depth with a cached local model; downloads require --download-model."""
import argparse
import os

import numpy as np
from PIL import Image

import common as C
from workflow import check_state, rgba_image


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('config')
    ap.add_argument('--download-model', action='store_true', help='allow downloading the model from Hugging Face')
    ap.add_argument('--redo', action='store_true')
    args = ap.parse_args()
    try:
        cfg = C.load_config(args.config)
        d = C.work(cfg)
        check_state(cfg, d)
        views = [v for v in ('front', 'back') if args.redo or not (d / f'{v}_depth_est.png').exists()]
        images = {v: rgba_image(d / f'{v}.png') for v in views}
        if not views:
            print('Depth images already exist.')
            return
        if not args.download_model:
            os.environ['HF_HUB_OFFLINE'] = '1'
            os.environ['TRANSFORMERS_OFFLINE'] = '1'
        try:
            from transformers import AutoImageProcessor, AutoModelForDepthEstimation, pipeline
        except ImportError as exc:
            raise ValueError('detailed depth needs torch and transformers; use none/simple or install in a virtual environment') from exc
        model_id = os.environ.get('SPRITE_STACK_DEPTH_MODEL', 'depth-anything/Depth-Anything-V2-Small-hf')
        processor = AutoImageProcessor.from_pretrained(model_id, local_files_only=not args.download_model)
        model = AutoModelForDepthEstimation.from_pretrained(model_id, local_files_only=not args.download_model)
        pipe = pipeline('depth-estimation', model=model, image_processor=processor)
        for view, im in images.items():
            bg = Image.new('RGBA', im.size, (128, 128, 128, 255))
            bg.alpha_composite(im)
            dep = np.array(pipe(bg.convert('RGB'))['depth'].convert('L').resize(im.size, Image.Resampling.BILINEAR)).astype(np.float32)
            fig = np.array(im.getchannel('A')) > 128
            lo, hi = np.percentile(dep[fig], (1, 99))
            out = np.where(fig, 1 + 254 * np.clip((dep-lo) / max(1., hi-lo), 0, 1), 0).astype('uint8')
            Image.fromarray(out).save(d / f'{view}_depth_est.png')
        print('Depth written (white = near); inspect before building.')
    except (OSError, ValueError, RuntimeError) as exc:
        ap.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
