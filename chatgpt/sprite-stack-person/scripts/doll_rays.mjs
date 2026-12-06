#!/usr/bin/env node
// For every pixel of the mannequin seen from the front, find where the line of sight passes through the mannequin
// (front-back spans) and write them to JSON. build_voxels.py uses this to open the gap between an arm held in front
// of the body and the chest (a depth map only shows the nearest surface, so it cannot tell).
//
//   POSE_DOLL=<pose-doll skill folder> node doll_rays.mjs pose.json rays.json
//
// The mannequin is placed as render.mjs places it (front, level, 1024x1536, frame fixed; FRAME, AZ, EL override).
// Output: step (pixel spacing), ppu (pixels per unit at the doll's middle height),
//   rays: { "u,v": [[front end, back end], ...] } (larger = more to the front),
//   parts: { "u,v": [[front end, back end, part], ...] } (not merged; part = the nearest joint above it, e.g.
//     rightShoulder = right upper arm, rightElbow = right forearm, rightWrist = right hand, head; or prop),
//   hands, shoulders: left and right { u, v, f } (pixel and front-back position)
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const PD = process.env.POSE_DOLL;
if (!PD) { console.error('Set POSE_DOLL to the pose-doll skill folder'); process.exit(1); }
const [src, out] = process.argv.slice(2);
const { startServer } = await import(pathToFileURL(path.join(PD, 'scripts', 'server.mjs')).href);
let playwright;
for (const base of [process.env.POSE_DOLL_PLAYWRIGHT, path.join(os.homedir(), '.cache', 'pose-doll'), process.cwd(), path.join(PD, 'scripts'), '/opt/node-tools'].filter(Boolean)) {
  try { playwright = createRequire(path.join(base, 'noop.js'))('playwright'); break; } catch {}
}
if (!playwright) throw new Error('Playwright not found; set POSE_DOLL_PLAYWRIGHT to its installation directory');
const { chromium } = playwright;

const pose = JSON.parse(fs.readFileSync(src, 'utf8'));
pose.camera = { azimuth: +(process.env.AZ || 0), elevation: +(process.env.EL || 0), frame: process.env.FRAME || 'fixed' };   // same framing as the mannequin pictures
const server = await startServer(0);
let browser;
try {
  browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const page = await browser.newPage();
  await page.goto(`http://127.0.0.1:${server.address().port}/headless.html`);
  await page.waitForFunction('window.ready === true', null, { timeout: 20000 });
  const res = await page.evaluate(async (p) => {
    const THREE = await import('three');
    const { dollHand } = await import('./src/props.js');
    const W = 1024, H = 1536, step = 4;   // same size as the mannequin pictures
    await window.renderPose(p, { width: W, height: H, background: 'transparent' });
    const st = window.__stage, cam = st.camera;
    cam.updateMatrixWorld();
    const meshes = [];
    st.scene.traverse((o) => { if (o.isMesh && o !== st.ground && o.visible) { for (const m of [].concat(o.material)) m.side = THREE.DoubleSide; meshes.push(o); } });
    const box = new THREE.Box3().setFromObject(st.doll.root);
    if (st.propGroup) box.union(new THREE.Box3().setFromObject(st.propGroup));
    const center = box.getCenter(new THREE.Vector3());
    const fwd = cam.position.clone().sub(center); if (Math.abs(fwd.y) < 0.9 * fwd.length()) fwd.y = 0; fwd.normalize();   // "front" = toward the camera (level when the camera is level)
    const toPx = (v) => { const q = v.clone().project(cam); return [(q.x + 1) / 2 * W, (1 - q.y) / 2 * H]; };
    const a = toPx(center.clone().add(new THREE.Vector3(0, -0.5, 0))), b = toPx(center.clone().add(new THREE.Vector3(0, 0.5, 0)));
    const ppu = Math.abs(a[1] - b[1]);
    const rc = new THREE.Raycaster();
    const rays = {}, parts = {};
    const label = (o) => { for (; o; o = o.parent) { if (o === st.propGroup) return 'prop'; if (o.name && st.doll.joints[o.name]) return o.name; } return '?'; };
    for (let v = 0; v < H; v += step) for (let u = 0; u < W; u += step) {
      rc.setFromCamera(new THREE.Vector2((u + 0.5) / W * 2 - 1, 1 - (v + 0.5) / H * 2), cam);
      const hits = rc.intersectObjects(meshes, false);
      if (!hits.length) continue;
      const by = new Map();
      for (const h of hits) { if (!by.has(h.object)) by.set(h.object, []); by.get(h.object).push(h.point.dot(fwd)); }
      const iv = [], pv = [];
      for (const [obj, fs_] of by) {
        fs_.sort((x, y) => y - x);   // front to back
        const one = [];
        for (let k = 0; k + 1 < fs_.length; k += 2) one.push([fs_[k], fs_[k + 1]]);
        if (fs_.length % 2) one.push([fs_[fs_.length - 1], fs_[fs_.length - 1] - 0.01]);
        const lb = label(obj);
        for (const r of one) { iv.push(r); pv.push([+r[0].toFixed(4), +r[1].toFixed(4), lb]); }
      }
      iv.sort((x, y) => y[0] - x[0]);
      pv.sort((x, y) => y[0] - x[0]);
      parts[`${u},${v}`] = pv;
      const m = [];   // merge overlapping spans
      for (const r of iv) { const l = m[m.length - 1]; if (l && r[0] >= l[1]) l[1] = Math.min(l[1], r[1]); else m.push([r[0], r[1]]); }
      rays[`${u},${v}`] = m.map((r) => [+r[0].toFixed(4), +r[1].toFixed(4)]);
    }
    const hands = {};
    const shoulders = {};
    for (const s of ['left', 'right']) {
      const h = dollHand(st.doll, s).pos; const [u, v] = toPx(h); hands[s] = { u, v, f: h.dot(fwd) };
      const o = st.doll.joints[`${s}Shoulder`].getWorldPosition(new THREE.Vector3()); const [su, sv] = toPx(o); shoulders[s] = { u: su, v: sv, f: o.dot(fwd) };
    }
    return { W, H, step, ppu, rays, parts, hands, shoulders };
  }, pose);
  fs.writeFileSync(out, JSON.stringify(res));
  console.log(`${out}: ${Object.keys(res.rays).length} rays, ppu ${res.ppu.toFixed(1)}, hands ${JSON.stringify(res.hands)}`);
} finally {
  if (browser) await browser.close();
  server.close();
}
