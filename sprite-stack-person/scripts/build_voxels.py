#!/usr/bin/env python3
"""Build a voxel figure (for sprite stacking) from the pictures make_views.py made.

  python3 build_voxels.py character.json

Reads ./sprite-stack-out/<name>/{front,back,side,front_depth,back_depth}.png and doll/, and writes there:
  model.json     the voxels: w (front-back), h (left-right), l (layers), pal ([r,g,b,glow] per color),
                 data (base64 bytes, index z*h*w + y*w + x, 0 = empty, n = pal[n-1]),
                 hands / hand / shoulders (where to attach held items), leg (layers of separate legs), lamp
  slices.png     the layers side by side, bottom layer first: the sprite-stacking sheet
  views.png      front, right side and top, to check the shape
  turntable.png  the stacked slices drawn from 8 directions, to check how it looks in a game

How it works: each pixel of the front picture becomes a rod from the front to the back of the figure.
  - The rod's front end comes from the front depth (white = near), its back end from the back depth.
  - The side picture's outline fixes where each part sits front-to-back (blobs in a row of the front picture are
    matched to blobs in the same row of the side picture; the nearest in the depth map is the frontmost; when the side
    picture shows more blobs than the front picture, the body keeps the blob nearest the middle).
  - The front half takes its color from the front picture, the back half from the back picture, and the inside from
    the side picture (so an arm reaching forward is not painted with the color of the fist at its tip).
  - Where the mannequin's lines of sight pass through an arm and then the chest, a gap is kept between them
    (from the shoulders down: the head is left alone).
Needs Python 3, Pillow, numpy.
"""
import base64, json, os, sys
from collections import deque
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

GLOWC = {'eyes': (255, 70, 50), 'eyes_y': (250, 206, 60), 'lava': (255, 136, 36)}   # fixed colors for glowing parts (a lamp keeps its own)


def bbox(mask):
    ys, xs = np.nonzero(mask)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def premul(rgba):
    """RGB times alpha. Generated pictures keep color under transparent pixels (a lantern's glow spreads far into the
    background): averaging straight RGB would bleed that hidden color into the voxels at the edge of the figure."""
    a = rgba.astype(np.float32); a[..., :3] *= a[..., 3:4] / 255
    return a


def resample(arr, box, size, mode):
    """Shrink the box of arr to size (w, h). mode 'area' = mean, 'max' = largest value."""
    x0, y0, x1, y1 = box
    sub = arr[y0:y1, x0:x1].astype(np.float32)
    W, H = size
    out = np.zeros((H, W) + sub.shape[2:], np.float32)
    ys = np.linspace(0, sub.shape[0], H + 1).astype(int); xs = np.linspace(0, sub.shape[1], W + 1).astype(int)
    for j in range(H):
        for i in range(W):
            cell = sub[ys[j]:max(ys[j] + 1, ys[j + 1]), xs[i]:max(xs[i] + 1, xs[i + 1])]
            out[j, i] = cell.reshape(-1, *sub.shape[2:]).max(0) if mode == 'max' else cell.reshape(-1, *sub.shape[2:]).mean(0)
    return out


def blobs(m):
    """4-connected blobs of a boolean mask, as lists of (y, x)."""
    H, W = m.shape; lab = -np.ones((H, W), np.int32); comps = []
    for sy, sx in zip(*np.nonzero(m)):
        if lab[sy, sx] >= 0: continue
        q = deque([(sy, sx)]); lab[sy, sx] = len(comps); pts = []
        while q:
            y, x = q.popleft(); pts.append((y, x))
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and lab[ny, nx] < 0: lab[ny, nx] = lab[y, x]; q.append((ny, nx))
        comps.append(pts)
    return comps


def glow_mask(rgb, kind):
    """Pixels that glow. eyes / eyes_y: the two biggest small red (yellow) spots in the top 35% of the figure.
    lava: every bright orange-yellow pixel. lamp: a lantern's flame (the biggest pale, warm, very bright spot) and the
    warm light around it; for flat-colored pictures with no such spot, the biggest warm bright blob in the top 40%."""
    H, W = rgb.shape[:2]; r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    fig = rgb[..., 3] > 128; ys = np.nonzero(fig.any(1))[0]
    out = np.zeros((H, W), bool)
    if kind in ('eyes', 'eyes_y'):
        m = ((r > 200) & (g > 150) & (b < 120) & (r - b > 110) if kind == 'eyes_y' else (r > 170) & (g < 110) & (b < 110) & (r - g > 90)) & fig
        m[int(ys[0] + 0.35 * (ys[-1] - ys[0])):] = False
        for pts in sorted([c for c in blobs(m) if len(c) >= 20], key=len)[-2:]: out[tuple(zip(*pts))] = True
    elif kind == 'lava':
        out = (r > 200) & (g > 90) & (b < 110) & (r - b > 120) & fig
    elif kind == 'lamp':
        k = 4; s = rgb[::k, ::k]; sf = s[..., 3] > 128; R, G, Bl = s[..., 0], s[..., 1], s[..., 2]
        y0, y1 = np.nonzero(sf.any(1))[0][[0, -1]]
        # A flame is the hottest spot: nearly white but still warm (a face, a hand or a yellow coat is never this pale
        # and bright; a white catchlight in an eye is not warm). Take the biggest such spot, then the warm light around it.
        hot = (R > 240) & (G > 215) & (R - Bl > 30) & sf
        cand = [c for c in blobs(hot) if len(c) >= 2]
        warm = (R > 190) & (G > 100) & (Bl < 200) & (R >= G) & sf
        small = np.zeros(sf.shape, bool)
        if cand:
            core = max(cand, key=len); cy, cx_ = zip(*core)
            rad = max(3, max(cy) - min(cy), max(cx_) - min(cx_))
            box = np.zeros(sf.shape, bool); box[max(0, min(cy) - rad):max(cy) + rad + 1, max(0, min(cx_) - rad):max(cx_) + rad + 1] = True
            small[tuple(zip(*core))] = True
            for pts in blobs(warm & box):
                if any(small[p] for p in pts): small[tuple(zip(*pts))] = True
        else:   # flat colors (pixel-art style pictures): the biggest warm bright blob in the top 40% that is not the coat
            m = (R > 190) & (G > 100) & (Bl < 140) & (R >= G) & sf; total = m.sum()
            c2 = [c for c in blobs(m) if len(c) < 0.08 * total and (np.mean([p[0] for p in c]) - y0) / max(1, y1 - y0) < 0.4]
            for pts in sorted(c2, key=len)[-1:]: small[tuple(zip(*pts))] = True
        out = np.kron(small, np.ones((k, k), bool))[:H, :W]
    return out


def runs(row, gap=1):
    """Unbroken spans (start, end+1) of a boolean row; gaps of up to `gap` are joined."""
    out = []; i = 0; n = len(row)
    while i < n:
        if not row[i]: i += 1; continue
        k = i
        while k < n and row[k]: k += 1
        if out and i - out[-1][1] <= gap: out[-1] = (out[-1][0], k)
        else: out.append((i, k))
        i = k
    return out


def side_bars(d, B, nz, ny, occ, fdn, bdn, XF, XB, cx):
    """Use the side picture's outline to place each rod front-to-back."""
    side = np.array(Image.open(d / 'side.png').convert('RGBA').transpose(Image.FLIP_LEFT_RIGHT))   # seen from the right (front faces right): flip so the front is on the left
    sb = bbox(side[..., 3] > 128)
    nsx = int(round((sb[2] - sb[0]) / (sb[3] - sb[1]) * nz))
    sa = resample(premul(side), sb, (nsx, nz), 'area'); socc = sa[..., 3] > 110
    scol = dict(col=sa[..., :3] / np.maximum(sa[..., 3:4] / 255, 0.05), ok=sa[..., 3] > 60, nsx=nsx)
    legs = np.nonzero(socc[int(nz * 0.85):])[1]; c_leg = legs.mean() if len(legs) else nsx / 2; scol['c_leg'] = c_leg   # the feet are the front-back middle
    tox = lambda k: cx + (c_leg - k)
    XF, XB = XF.copy(), XB.copy(); K = 3.0; lab = -np.ones((nz, ny), np.int32)
    for j in range(nz):
        segs = [(tox(k1 - 0.5), tox(k0 + 0.5)) for k0, k1 in runs(socc[j], gap=1)]   # (back end, front end)
        segs = [sg for sg in segs if sg[1] - sg[0] >= 1.5] or segs
        if not segs: continue
        segs.sort(key=lambda sg: -sg[1])
        fr = runs(occ[j], gap=1)
        if not fr: continue
        order = sorted(fr, key=lambda r: -fdn[j, r[0]:r[1]].mean())
        body = max(segs, key=lambda sg: sg[1] - sg[0])
        widest = max(fr, key=lambda r: r[1] - r[0])
        # Pair front blobs with side spans, frontmost with frontmost. But when the side picture shows more spans than
        # the front picture shows blobs, and one blob is clearly the body (at least twice as wide as any other), the
        # body takes the span nearest the front-back middle (where the feet stand) first. Otherwise a lantern held up
        # beside the head, which stands out in front of the head in the side picture but is missing from (or merged
        # into) that row of the front picture, would take the head row with it: the row would become a thin sheet at
        # the lantern's depth, and the doll's limits would then cut it away (whole layers came out empty).
        pair, rest = {}, list(segs)
        if len(fr) < len(segs) and all(r is widest or 2 * (r[1] - r[0]) <= widest[1] - widest[0] for r in fr):
            mid = min(segs, key=lambda sg: (max(0, sg[0] - cx, cx - sg[1]), sg[0] - sg[1]))
            pair[widest] = mid; rest.remove(mid)
        for r in order:
            if r not in pair: pair[r] = rest.pop(0) if len(segs) > 1 and rest else body
        for i0, i1 in order:
            if B['loose'] and (i1 - i0) < 0.6 * (widest[1] - widest[0]): continue   # small blobs beside the body keep their own thickness
            lo, hi = pair[(i0, i1)]
            lab[j, i0:i1] = int(round(hi * 64 + lo))
            fmax, bmax = fdn[j, i0:i1].max(), bdn[j, i0:i1].max()
            for i in range(i0, i1):
                f = min(hi - (fmax - fdn[j, i]) * K, hi); b = max(lo + (bmax - bdn[j, i]) * K, lo)
                if f < b: f = b = (f + b) / 2
                XF[j, i], XB[j, i] = f, b
    m = B['recess']; P = lambda a, v: np.pad(a, 2, constant_values=v)
    xf, xb, lb = P(XF, -1e9), P(XB, 1e9), P(lab, -2)
    hiF = np.full((nz, ny), -1e9); loB = np.full((nz, ny), 1e9)
    for dy in range(5):
        for dx in range(5):
            same = lb[dy:dy + nz, dx:dx + ny] == lab
            hiF = np.where(same, np.maximum(hiF, xf[dy:dy + nz, dx:dx + ny]), hiF); loB = np.where(same, np.minimum(loB, xb[dy:dy + nz, dx:dx + ny]), loB)
    XF = np.where(lab >= 0, np.maximum(XF, hiF - m), XF); XB = np.where(lab >= 0, np.minimum(XB, loB + m), XB)
    return XF, XB, scol


def doll_allow(d, fbox, nz, ny, cx, sq=1.0, mt=2.0, ma=1.5):
    """Map the mannequin's lines of sight (doll/rays.json) onto the voxel box. Only for rows where a line of sight passes
    through two parts (an arm and the chest), return the front-back spans that may be filled; elsewhere None (no limit).
    Also return where the hands and shoulders are (columns and rows of the front picture)."""
    R = json.load(open(d / 'doll' / 'rays.json')); s = R['step']
    db = bbox(np.array(Image.open(d / 'doll' / 'front.depth.png').convert('L')) > 2)
    hc, hd = fbox[3] - fbox[1], db[3] - db[1]; k = hd / hc; cxc, cxd = (fbox[0] + fbox[2]) / 2, (db[0] + db[2]) / 2
    vpu = nz / (hd / R['ppu']); vox = hd / nz
    rays = {tuple(map(int, kk.split(','))): v for kk, v in R['rays'].items()}
    fl = np.mean([(a + b) / 2 for (u, v), iv in rays.items() if v > db[1] + 0.85 * hd for a, b in iv])   # the legs' front-back middle is cx
    X = lambda f: cx + (f - fl) * vpu * sq
    gap = lambda iv: any((iv[n][1] - iv[n + 1][0]) * vpu >= 1.5 for n in range(len(iv) - 1))
    # The limits are for an arm in front of the chest, so they start at the shoulders: never on the head, which a hood
    # or hair makes bigger than the mannequin's (it would flatten the face, or empty whole layers around the neck).
    top = min(P['v'] for P in R['shoulders'].values()) - vox if 'shoulders' in R else db[1] + 0.2 * hd
    band = [v for (u, v), iv in rays.items() if gap(iv) and top < v < db[1] + 0.7 * hd]
    b0, b1 = (max(top, min(band) - vox), max(band) + vox) if band else (1, 0)
    def near(u, v):
        best = None
        for du in range(-int(1.5 * vox), int(1.5 * vox) + 1, s):
            for dv in np.arange(-1.5, 1.6, 0.5) * vox:   # the character's arms are thicker than the mannequin's
                iv = rays.get((int(u + du) // s * s, int(v + dv) // s * s))
                if iv and (best is None or (abs(du), -len(iv), abs(dv)) < best[0]): best = ((abs(du), -len(iv), abs(dv)), iv)
        return best and best[1]
    out = [[None] * ny for _ in range(nz)]
    for j in range(nz):
        v = db[1] + (j + 0.5) / nz * hc * k
        if not b0 <= v <= b1: continue
        for i in range(ny):
            iv = near(cxd + (fbox[0] + (i + 0.5) / ny * (fbox[2] - fbox[0]) - cxc) * k, v)
            if iv: out[j][i] = [(X(b) - (mt if n == len(iv) - 1 else ma), X(f) + (mt if n == len(iv) - 1 else ma)) for n, (f, b) in enumerate(iv)]
    def cols(P):
        u, v = (P['u'] - cxd) / k + cxc, (P['v'] - db[1]) / k + fbox[1]
        return ((u - fbox[0]) / (fbox[2] - fbox[0]) * ny, (v - fbox[1]) / hc * nz)
    return out, dict(hands=[cols(R['hands'][h]) for h in ('left', 'right')], shoulders=[cols(R['shoulders'][h]) for h in ('left', 'right')] if 'shoulders' in R else None)


def build(cfg):
    d = C.work(cfg); B = cfg['build']
    FW, FH, FL = B['grid']
    load = lambda f, mirror=False: (lambda im: im.transpose(Image.FLIP_LEFT_RIGHT) if mirror else im)(Image.open(d / f))
    front, back = np.array(load('front.png').convert('RGBA')), np.array(load('back.png', True).convert('RGBA'))
    fd, bd = np.array(load('front_depth.png').convert('L')), np.array(load('back_depth.png', True).convert('L'))
    fbox, bbox_ = bbox(front[..., 3] > 128), bbox(back[..., 3] > 128)
    nz = min(B['height'], FL); ny = int(round((fbox[2] - fbox[0]) / (fbox[3] - fbox[1]) * nz))
    sq = 1.0
    if ny > FH:
        if not B['squeeze']: sys.exit(f'{cfg["name"]}: {ny} voxels wide does not fit the box ({FH}); lower "height", widen "grid" or set "squeeze"')
        print(f'{cfg["name"]}: narrowed from {ny} to {FH} voxels wide'); sq = FH / ny; ny = FH
    fa = resample(premul(front), fbox, (ny, nz), 'area'); ba = resample(premul(back), bbox_, (ny, nz), 'area')
    occ = fa[..., 3] > 110
    fcol = fa[..., :3] / np.maximum(fa[..., 3:4] / 255, 0.05); bcol = np.where(ba[..., 3:4] > 60, ba[..., :3] / np.maximum(ba[..., 3:4] / 255, 0.05), fcol)
    kind = B['glow']; gt = {'eyes': 0.05, 'eyes_y': 0.05, 'lava': 0.12}.get(kind, 0.3)
    fglow = resample(glow_mask(front.astype(np.float32), kind).astype(np.float32), fbox, (ny, nz), 'area') > gt
    bglow = resample(glow_mask(back.astype(np.float32), kind).astype(np.float32), bbox_, (ny, nz), 'area') > gt
    if kind in ('eyes', 'eyes_y'):   # eyes grow to 2x2 voxels so they read from above
        mid = ny / 2
        for j, i in zip(*np.nonzero(fglow.copy())):
            for jj, ii in ((j + 1, i), (j, i - 1 if i < mid else i + 1), (j + 1, i - 1 if i < mid else i + 1)):
                if 0 <= jj < nz and 0 <= ii < ny and occ[jj, ii]: fglow[jj, ii] = True
    fdep = resample(fd, fbox, (ny, nz), 'area'); bdep = resample(bd, bbox_, (ny, nz), 'area')
    def norm(a):
        v = a[occ]; lo, hi = np.percentile(v, 3), np.percentile(v, 97)
        return np.clip((a - lo) / max(1, hi - lo), 0, 1)
    fdn, bdn = norm(fdep), norm(bdep)
    run = np.zeros((nz, ny), np.float32)   # width of the unbroken span each pixel is in: thickness is at most 0.45 of it
    for j in range(nz):
        for i0, i1 in runs(occ[j], gap=0): run[j, i0:i1] = i1 - i0
    cap = np.maximum(1.0, run * 0.45)
    hf = np.minimum(B['tmin'] + (B['tmax'] - B['tmin']) * fdn, cap)
    hb = np.minimum(B['tmin'] + (B['tmax'] - B['tmin']) * bdn, cap)
    def limit(h, m):   # hollows are shallow: never more than `recess` below the highest point around (5x5)
        hp = np.pad(np.where(occ, h, 0), 2); hi = np.max([hp[dy:dy + nz, dx:dx + ny] for dy in range(5) for dx in range(5)], axis=0)
        return np.minimum(np.maximum(h, hi - m), cap)
    hf, hb = limit(hf, B['recess']), limit(hb, B['recess'])
    cx = FW / 2 - 0.5
    XF, XB = cx + hf, cx - hb
    scol = None
    if (d / 'side.png').exists(): XF, XB, scol = side_bars(d, B, nz, ny, occ, fdn, bdn, XF, XB, cx)
    if B['round']:
        for j in range(nz):
            for i0, i1 in runs(occ[j], gap=0):
                half = (i1 - i0) / 2
                for i in range(i0, i1):
                    u = (i + 0.5 - (i0 + half)) / half
                    f = max(B['round'], np.sqrt(max(0.0, 1 - u * u)))
                    mid = (XF[j, i] + XB[j, i]) / 2; XF[j, i] = mid + (XF[j, i] - mid) * f; XB[j, i] = mid + (XB[j, i] - mid) * f
    if kind == 'lamp':   # a held lamp: a rod as thick as the lamp is wide, not as thick as the body behind it
        gj, gi = np.nonzero(fglow)
        if len(gj):
            m = 2; j0, j1, i0, i1 = max(0, gj.min() - m), min(nz, gj.max() + m + 1), max(0, gi.min() - m), min(ny, gi.max() + m + 1)
            half = (i1 - i0) * 0.45; XF[j0:j1, i0:i1] = cx + half; XB[j0:j1, i0:i1] = cx - half
    if sq < 1: XF, XB = cx + (XF - cx) * sq, cx + (XB - cx) * sq
    allow, hands = doll_allow(d, fbox, nz, ny, cx, sq) if (d / 'doll' / 'rays.json').exists() else (None, None)
    # voxels: x = front-back (front is larger), y = left-right (the character's right hand is larger), z = height (0 = bottom)
    y0 = (FH - ny) // 2
    vol = np.zeros((FL, FH, FW), np.int32) - 1
    cols, glows = [], []
    for j in range(nz):
        z = nz - 1 - j
        for i in range(ny):
            if not occ[j, i]: continue
            y = y0 + (ny - 1 - i)   # the left of the front picture is the character's right hand
            xf, xb = int(round(XF[j, i])), int(round(XB[j, i]))
            al = allow[j][i] if allow else None
            for x in range(max(0, xb), min(FW - 1, xf) + 1):
                fr = x >= cx
                if al and fr and not any(lo <= x <= hi for lo, hi in al): continue   # the gap between arm and chest
                c = tuple(np.clip(fcol[j, i] if fr else bcol[j, i], 0, 255).astype(int)); gl = bool(fglow[j, i] if fr else bglow[j, i])
                if scol is not None and not gl and xb + 1 < x < xf - 1:   # inside: the side picture's color at this depth and height
                    kk = int(round(scol['c_leg'] - (x - cx) / sq))
                    if 0 <= kk < scol['nsx'] and scol['ok'][j, kk]: c = tuple(np.clip(scol['col'][j, kk], 0, 255).astype(int))
                if gl and kind in GLOWC: c = GLOWC[kind]
                vol[z, y, x] = len(cols); cols.append(c); glows.append(gl)
    cols = np.array(cols, np.uint8); glows = np.array(glows)
    pal, lut = [], np.zeros(len(cols), np.int32)
    for flag, n in ((False, B['colors']), (True, 6)):
        sel = np.nonzero(glows == flag)[0]
        if not len(sel): continue
        q = Image.fromarray(cols[sel][None, :, :]).quantize(colors=min(n, len(sel)), method=Image.Quantize.MEDIANCUT)
        qp = q.getpalette()[:3 * min(n, len(sel))]; qi = np.array(q)[0]
        base = len(pal); pal += [[qp[3 * t], qp[3 * t + 1], qp[3 * t + 2], 1 if flag else 0] for t in range(len(qp) // 3)]
        lut[sel] = base + qi
    data = np.zeros((FL, FH, FW), np.uint8)
    m = vol >= 0; data[m] = lut[vol[m]] + 1
    leg = 0
    for j in range(nz - 1, -1, -1):   # legs: rows from the bottom that are split in two or more
        if np.count_nonzero(np.diff(np.r_[0, occ[j].astype(int), 0]) == 1) >= 2: leg = nz - j
        else: break
    info = dict(w=FW, h=FH, l=FL, pal=pal, leg=int(leg), split=float(y0 + ny / 2), data=base64.b64encode(data.tobytes()).decode())
    gz, gy, gx = np.nonzero(np.isin(data, [t + 1 for t, p in enumerate(pal) if p[3]]))
    if len(gx) and kind == 'lamp': info['lamp'] = [round(float(gx.mean()), 2), round(float(gy.mean()), 2), round(float(gz.mean()), 2)]   # voxel units
    if hands:
        def at(c, front=True):
            y, z = y0 + (ny - c[0]), nz - c[1]
            zz, yy, xx = np.nonzero(data[max(0, int(z) - 2):int(z) + 3, max(0, int(y) - 3):int(y) + 4])
            return [(int(xx.max()) if front else int(xx.min())) if len(xx) else int(cx), round(float(y), 1), round(float(z), 1)]
        H = hands['hands']; info['hands'] = [at(h) for h in H]
        info['hand'] = at(((H[0][0] + H[1][0]) / 2, (H[0][1] + H[1][1]) / 2))
        if hands['shoulders']: info['shoulders'] = [at(h, False) for h in hands['shoulders']]
    json.dump(info, open(d / 'model.json', 'w'), separators=(',', ':'))
    write_pictures(d, data, pal)
    print(f'{cfg["name"]}: {nz} layers tall, {ny} wide, {len(pal)} colors, {int(m.sum())} voxels, legs {leg} layers -> {d / "model.json"}')
    return info


def slice_images(data, pal):
    """One RGBA picture per layer, seen from above: columns = left-right as seen from the front (the character's right on
    the left), rows = front-back with the FRONT at the BOTTOM. Drawn unrotated, the figure faces down the screen."""
    P = np.array([[0, 0, 0, 0]] + [[p[0], p[1], p[2], 255] for p in pal], np.uint8)
    return [P[data[z].T[:, ::-1]] for z in range(data.shape[0])]   # data[z] is [y, x]; transposed: rows = x (front larger, so the front is at the bottom), cols = y flipped (right hand on the left)


def write_pictures(d, data, pal):
    sl = slice_images(data, pal)
    used = max([z for z in range(len(sl)) if sl[z][..., 3].any()] + [0]) + 1
    h, w = sl[0].shape[:2]
    sheet = Image.new('RGBA', (w * len(sl), h))
    for z, a in enumerate(sl): sheet.paste(Image.fromarray(a), (z * w, 0))
    sheet.save(d / 'slices.png')
    # front, right side, top: the first voxel seen along each axis
    P = np.array([[0, 0, 0]] + [p[:3] for p in pal], np.uint8)
    def view(axis):
        dd = np.flip(data, axis); first = np.argmax(dd > 0, axis=axis); hit = (dd > 0).any(axis=axis)
        img = np.take_along_axis(dd, np.expand_dims(first, axis), axis).squeeze(axis)
        return (P[img] * hit[..., None] + (~hit[..., None]) * np.array([70, 72, 96], np.uint8)).astype(np.uint8)
    ims = [view(2)[::-1, ::-1], view(1)[::-1], view(0)]
    ims = [Image.fromarray(a).resize((a.shape[1] * 8, a.shape[0] * 8), Image.NEAREST) for a in ims]
    W = sum(i.width for i in ims) + 40; H = max(i.height for i in ims)
    s = Image.new('RGB', (W, H), (40, 40, 48)); x = 0
    for i in ims: s.paste(i, (x, H - i.height)); x += i.width + 20
    s.save(d / 'views.png')
    # turntable: stack the slices with a small step per layer, the way a sprite-stacking game draws them
    S, step = 4, 3
    frames = []
    for a in range(0, 360, 45):
        size = int(max(w, h) * S * 1.5) ; can = Image.new('RGBA', (size, size + used * step), (40, 40, 48, 255))
        for z in range(used):
            im = Image.fromarray(sl[z]).resize((w * S, h * S), Image.NEAREST).rotate(a, expand=True, resample=Image.NEAREST)
            shade = 0.72 + 0.28 * z / max(1, used - 1)   # lower layers a little darker, so the stack reads as a solid
            px = np.array(im).astype(np.float32); px[..., :3] *= shade; im = Image.fromarray(px.astype(np.uint8))
            can.alpha_composite(im, ((size - im.width) // 2, size // 2 - im.height // 2 + (used - z) * step))
        frames.append(can)
    T = Image.new('RGB', (frames[0].width * 4, frames[0].height * 2), (40, 40, 48))
    for k, f in enumerate(frames): T.paste(f.convert('RGB'), ((k % 4) * f.width, (k // 4) * f.height))
    T.save(d / 'turntable.png')


if __name__ == '__main__':
    if len(sys.argv) < 2: sys.exit(__doc__)
    for path in sys.argv[1:]: build(C.load_config(path))
