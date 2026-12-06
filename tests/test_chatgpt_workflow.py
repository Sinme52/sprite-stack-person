"""Offline integration tests; mannequin fixtures do not stand in for a browser test."""
import base64
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'chatgpt/sprite-stack-person/scripts'
sys.path.insert(0, str(SCRIPTS))
import common as C
import make_views as M
import workflow as W
import build_voxels as B


class NativeWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = patch.dict(os.environ, {'POSE_DOLL': str(self.root / 'pose-doll')})
        self.env.start()
        self.addCleanup(self.env.stop)
        pd = self.root / 'pose-doll'
        (pd / 'scripts').mkdir(parents=True)
        (pd / 'scripts/render.mjs').write_text('// dependency locator fixture only')
        self.out = patch.object(C, 'OUT_ROOT', self.root / 'out')
        self.out.start()
        self.addCleanup(self.out.stop)
        self.path = self.root / 'hero.json'
        self.path.write_text(json.dumps({'name': 'hero', 'description': 'a guard in red'}))
        self.cfg = C.load_config(self.path)
        self.d = C.work(self.cfg)
        im = Image.new('RGBA', (256, 384))
        draw = ImageDraw.Draw(im)
        draw.ellipse((90, 20, 166, 96), fill='#f0b080')
        draw.rectangle((78, 98, 178, 245), fill='#b53030')
        for box in ((44, 110, 68, 235), (188, 110, 212, 235)):
            draw.rectangle(box, fill='#b53030')
        for box in ((80, 245, 120, 360), (136, 245, 176, 360)):
            draw.rectangle(box, fill='#303040')
        self.ref = self.root / 'generated.png'
        im.save(self.ref)
        self.seed_doll(im)

    def seed_doll(self, im):
        alpha = np.array(im.getchannel('A')) > 128
        dep = np.where(alpha, 128, 0).astype('uint8')
        for v in ('front', 'side', 'back'):
            im.save(self.d / 'doll' / f'{v}.png')
            Image.fromarray(dep).save(self.d / 'doll' / f'{v}.depth.png')
            (self.d / 'doll' / f'{v}.json').write_text(json.dumps({
                'description': f'A standing guard seen from {v}', 'warnings': []}))
        rays = {f'{u},{v}': [[0.2, -0.2]] for v in range(0, 384, 4)
                for u in range(0, 256, 4) if alpha[v, u]}
        hands = {'left': {'u': 200, 'v': 220, 'f': 0}, 'right': {'u': 56, 'v': 220, 'f': 0}}
        shoulders = {'left': {'u': 178, 'v': 110, 'f': 0}, 'right': {'u': 78, 'v': 110, 'f': 0}}
        (self.d / 'doll/rays.json').write_text(json.dumps({
            'W': 256, 'H': 384, 'step': 4, 'ppu': 150, 'rays': rays,
            'parts': {}, 'hands': hands, 'shoulders': shoulders}))

    def complete(self):
        M.prepare(self.cfg)
        for v in W.VIEWS:
            image = self.ref
            if v == 'back':
                image = self.root / 'back-generated.png'
                with Image.open(self.ref) as im:
                    im.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(image)
            result = M.prepare(self.cfg, stage=v, source=image)
        return result

    def test_native_requests_and_resume(self):
        first = M.prepare(self.cfg)
        self.assertEqual(first['stage'], 'ref')
        self.assertNotIn('referenced_image_paths', first['tool_args'])
        self.assertEqual(M.prepare(self.cfg)['stage'], 'ref')
        front = M.prepare(self.cfg, stage='ref', source=self.ref)
        self.assertEqual(front['stage'], 'front')
        self.assertEqual(len(front['tool_args']['referenced_image_paths']), 2)
        side = M.prepare(self.cfg, stage='front', source=self.ref)
        self.assertEqual(side['stage'], 'side')
        self.assertIn('face points RIGHT', side['tool_args']['prompt'])
        back = M.prepare(self.cfg, stage='side', source=self.ref)
        self.assertEqual(back['stage'], 'back')
        self.assertEqual(len(back['tool_args']['referenced_image_paths']), 3)
        self.assertTrue((self.d / 'outline.png').exists())

    def test_build_both_depth_modes_and_legacy_equivalence(self):
        self.assertEqual(self.complete()['status'], 'ready')
        for mode in ('none', 'simple'):
            self.cfg['depth'] = mode
            model = B.build(self.cfg)
            data = base64.b64decode(model['data'])
            self.assertEqual(len(data), model['w'] * model['h'] * model['l'])
            self.assertGreater(np.count_nonzero(np.frombuffer(data, dtype='uint8')), 0)
            self.assertIn('hands', model)
            with Image.open(self.d / 'slices.png') as sheet:
                self.assertEqual(sheet.size, (model['h'] * model['l'], model['w']))
            expected = {p: (self.d / p).read_bytes() for p in W.PRODUCTS if p != 'review.json'}
            run = subprocess.run([sys.executable, str(ROOT / 'sprite-stack-person/scripts/build_voxels.py'),
                                  str(self.path), '--depth', mode], capture_output=True,
                                 env={**os.environ, 'SPRITE_STACK_OUT': str(self.root / 'out')})
            self.assertEqual(run.returncode, 0, run.stderr.decode())
            self.assertEqual(expected, {p: (self.d / p).read_bytes() for p in expected})

    def test_front_replacement_archives_dependent_views(self):
        self.complete()
        B.build(self.cfg)
        result = M.prepare(self.cfg, stage='front', source=self.ref)
        self.assertEqual(result['stage'], 'side')
        self.assertFalse((self.d / 'side.png').exists())
        self.assertFalse((self.d / 'back.png').exists())
        self.assertFalse((self.d / 'model.json').exists())
        self.assertTrue(list((self.d / 'archive').glob('*/model.json')))

    def test_rejects_opaque_and_empty_images_without_mutating(self):
        self.complete()
        old = (self.d / 'front.png').read_bytes()
        for mode, color in [('RGB', 'white'), ('RGBA', (0, 0, 0, 0))]:
            Image.new(mode, (20, 20), color).save(self.root / 'bad.png')
            with self.assertRaises(ValueError):
                M.prepare(self.cfg, stage='front', source=self.root / 'bad.png')
            self.assertEqual(old, (self.d / 'front.png').read_bytes())

    def test_config_changes_require_restart_but_build_changes_do_not(self):
        M.prepare(self.cfg)
        changed = copy.deepcopy(self.cfg)
        changed['description'] = 'a different character'
        with self.assertRaisesRegex(ValueError, 'restart'):
            M.prepare(changed)
        changed = copy.deepcopy(self.cfg)
        changed['build']['height'] = 40
        self.assertEqual(M.prepare(changed)['stage'], 'ref')

    def test_bad_back_shape_is_blocked(self):
        self.complete()
        Image.new('RGBA', (100, 100)).save(self.root / 'wrong.png')
        im = Image.open(self.root / 'wrong.png')
        ImageDraw.Draw(im).rectangle((10, 10, 90, 90), fill='red')
        im.save(self.root / 'wrong.png')
        report = M.prepare(self.cfg, stage='back', source=self.root / 'wrong.png')
        self.assertEqual(report['status'], 'redo_back')
        with self.assertRaisesRegex(ValueError, 'IoU'):
            B.build(self.cfg)

    def test_own_pose_resolves_without_pose_doll(self):
        empty = self.root / 'nowhere'
        empty.mkdir()
        with patch.dict(os.environ, {'HOME': str(empty), 'CODEX_HOME': str(empty / '.codex')}), \
                patch.object(Path, 'cwd', return_value=empty):
            os.environ.pop('POSE_DOLL')
            self.assertEqual(C.pose_source(self.cfg), C.SKILL / 'poses/stand-open.json')
            W.fingerprint(self.cfg)
            with self.assertRaises(SystemExit):
                C.pose_source({**self.cfg, 'pose': 'a-pose-doll-preset'})

    def test_finds_assembled_pose_doll_in_a_clone(self):
        work = self.root / 'project'
        built = self.root / 'pose-doll/build/chatgpt/pose-doll'
        (built / 'scripts').mkdir(parents=True)
        (built / 'SKILL.md').write_text('fixture')
        (built / 'scripts/render.mjs').write_text('// fixture')
        work.mkdir()
        with patch.dict(os.environ, {'HOME': str(self.root / 'nohome'), 'CODEX_HOME': str(self.root / 'nohome/.codex')}), \
                patch.object(Path, 'cwd', return_value=work):
            os.environ.pop('POSE_DOLL')
            self.assertEqual(C.pose_doll_dir(), built.resolve())

    def test_missing_inputs_fail_before_build(self):
        M.prepare(self.cfg)
        with self.assertRaisesRegex(ValueError, 'missing inputs'):
            B.build(self.cfg)

    def test_path_traversal_and_invalid_palette_are_rejected(self):
        for name in ('../escape', '/absolute', '..'):
            self.path.write_text(json.dumps({'name': name, 'description': 'x'}))
            with self.assertRaises(ValueError):
                C.load_config(self.path)
        self.path.write_text(json.dumps({'name': 'x', 'description': 'x', 'build': {'colors': 256}}))
        with self.assertRaises(ValueError):
            C.load_config(self.path)

    def test_legacy_quality_is_not_silently_accepted(self):
        self.path.write_text(json.dumps({'name': 'x', 'description': 'x', 'quality': 'low'}))
        with self.assertRaisesRegex(ValueError, 'quality'):
            C.load_config(self.path)

    def test_existing_reference_is_copied_and_can_be_reloaded(self):
        self.cfg['ref'] = str(self.ref)
        self.assertEqual(M.prepare(self.cfg)['stage'], 'front')
        self.assertEqual(M.prepare(self.cfg, redo='ref')['stage'], 'front')
        self.assertTrue((self.d / 'ref.png').exists())

    def test_restart_archives_inputs_before_new_character(self):
        self.complete()
        self.cfg['description'] = 'a new guard'
        result = M.prepare(self.cfg, restart=True)
        self.assertEqual(result['stage'], 'ref')
        self.assertTrue(list((self.d / 'archive').glob('*/front.png')))
        self.assertFalse((self.d / 'front.png').exists())

    def test_detailed_depth_requires_estimates_without_download(self):
        self.complete()
        self.cfg['depth'] = 'detailed'
        self.assertEqual(M.prepare(self.cfg)['status'], 'awaiting_depth')
        with self.assertRaisesRegex(ValueError, 'front_depth_est.png'):
            B.build(self.cfg)


if __name__ == '__main__':
    unittest.main()
