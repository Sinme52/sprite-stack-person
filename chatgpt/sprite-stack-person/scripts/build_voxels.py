#!/usr/bin/env python3
"""Build a voxel figure (for sprite stacking) from the pictures make_views.py made.

  python3 build_voxels.py character.json [--depth none|simple|detailed]

Reads ./sprite-stack-out/<name>/{front,back,side}.png and doll/, and writes there:
  model.json     the voxels: w (front-back), h (left-right), l (layers), pal ([r,g,b,glow] per color),
                 data (base64 bytes, index z*h*w + y*w + x, 0 = empty, n = pal[n-1]),
                 hands / hand / shoulders (where to attach held items), leg (layers of separate legs), lamp
  slices.png     the layers side by side, bottom layer first: the sprite-stacking sheet
  views.png      front, right side and top, to check the shape
  turntable.png  the stacked slices drawn from 8 directions, to check how it looks in a game

How it works: each pixel of the front picture becomes a rod from the front to the back of the figure.
  - The side picture's outline sets how far each rod reaches to the front and to the back; "round" rounds the rows.
  - Depth ("depth" in the character file, or --depth) shapes the front and back surfaces within that:
      none      (default) no depth: the side outline and "round" alone. The mannequin's depth still tells which of
                two blobs in a row is in front (the front leg in a stride).
      simple    the mannequin's depth (doll/front.depth.png, back.depth.png), fitted to the character's outline.
      detailed  depth estimated from front.png and back.png by a depth model (make_views.py --depth detailed writes
                front_depth_est.png and back_depth_est.png; it needs extra Python packages).
  - The side picture's outline fixes where each part sits front-to-back (blobs in a row of the front picture are
    matched to blobs in the same row of the side picture; the nearest in depth is the frontmost; when the side
    picture shows more blobs than the front picture, the body keeps the blob nearest the middle).
  - Parts that only the side picture shows (a ponytail behind the head, a ribbon) get rods of their own, running left to
    right, as long as the side picture's span is deep ("side_rods").
  - Every face that a picture sees takes the color of the picture that faces it most squarely ("paint": "facing"): the
    front picture for faces looking forward, the side picture (mirrored for the left) for faces looking sideways. A
    face a picture does not see never takes its color (the chest behind a hanging arm, seen from the front). The inside
    takes the side picture's color (so an arm reaching forward is not painted with the color of the fist at its tip).
    "paint": "halves" is the older way: the front half of each rod from the front picture, the back half from the
    back picture, then the faces that look sideways from the side picture ("side_paint").
  - With "doll_reach" on (for a zombie's reach), arms the mannequin stretches forward are rebuilt as round rods from the chest to the hand.
  - Held items ("props") can be swapped for ready-made voxels cut from another model.json.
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


def doll_depth(path, box, ny, nz, mirror):
    """The mannequin's depth picture (white = near), fitted to the character's outline box the way the lines of sight
    are (same height, centered), averaged over each cell. Cells the mannequin does not cover (a hood, a wide coat)
    take the nearest value in the row, or the nearest row."""
    a = np.array(Image.open(path).convert('L')).astype(np.float32)
    if mirror: a = a[:, ::-1]
    db = bbox(a > 2); hc = box[3] - box[1]; k = (db[3] - db[1]) / hc
    cxc, cxd = (box[0] + box[2]) / 2, (db[0] + db[2]) / 2
    cw, ch = (box[2] - box[0]) / ny * k, hc / nz * k
    out = np.full((nz, ny), np.nan, np.float32)
    for j in range(nz):
        v0 = int(db[1] + j * ch); v1 = max(v0 + 1, int(db[1] + (j + 1) * ch))
        for i in range(ny):
            u0 = int(cxd + (box[0] + i * (box[2] - box[0]) / ny - cxc) * k); u1 = max(u0 + 1, int(u0 + cw))
            cell = a[max(0, v0):v1, max(0, u0):u1]; m = cell > 2
            if m.size and m.sum() >= 0.25 * m.size: out[j, i] = cell[m].mean()
    for j in range(nz):
        ok = np.nonzero(~np.isnan(out[j]))[0]
        if len(ok): out[j] = out[j, ok[np.abs(np.arange(ny)[:, None] - ok[None]).argmin(1)]]
    rows = np.nonzero(~np.isnan(out[:, 0]))[0]
    for j in range(nz):
        if np.isnan(out[j, 0]): out[j] = out[rows[np.abs(rows - j).argmin()]] if len(rows) else 128
    return out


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


def side_bars(d, B, nz, ny, occ, fdn, bdn, XF, XB, cx, rank):
    """Use the side picture's outline to place each rod front-to-back."""
    side = np.array(Image.open(d / 'side.png').convert('RGBA').transpose(Image.FLIP_LEFT_RIGHT))   # seen from the right (front faces right): flip so the front is on the left
    sb = bbox(side[..., 3] > 128)
    nsx = int(round((sb[2] - sb[0]) / (sb[3] - sb[1]) * nz))
    sa = resample(premul(side), sb, (nsx, nz), 'area'); socc = sa[..., 3] > 110
    scol = dict(col=sa[..., :3] / np.maximum(sa[..., 3:4] / 255, 0.05), ok=sa[..., 3] > 60, solid=sa[..., 3] > 150, occ=socc, nsx=nsx)
    legs = np.nonzero(socc[int(nz * 0.85):])[1]; c_leg = legs.mean() if len(legs) else nsx / 2; scol['c_leg'] = c_leg   # the feet are the front-back middle
    tox = lambda k: cx + (c_leg - k)
    XF, XB = XF.copy(), XB.copy(); K = 3.0; lab = -np.ones((nz, ny), np.int32); scol['segs'] = []
    for j in range(nz):
        segs = [(tox(k1 - 0.5), tox(k0 + 0.5)) for k0, k1 in runs(socc[j], gap=1)]   # (back end, front end)
        segs = [sg for sg in segs if sg[1] - sg[0] >= 1.5] or segs
        scol['segs'].append(segs)
        if not segs: continue
        segs.sort(key=lambda sg: -sg[1])
        fr = runs(occ[j], gap=1)
        if not fr: continue
        order = sorted(fr, key=lambda r: -rank[j, r[0]:r[1]].mean())
        body = max(segs, key=lambda sg: sg[1] - sg[0])
        widest = max(fr, key=lambda r: r[1] - r[0])
        # Pair front blobs with side spans, frontmost with frontmost. But when one blob is clearly the body (at least
        # twice as wide as any other), the body first takes the span nearest the front-back middle (where the feet
        # stand). Otherwise a lantern held up beside the head, which stands out in front of the head in the side
        # picture but is missing from (or merged into) that row of the front picture, or which the depth does not
        # put in front, would take the head row with it: the row became a thin sheet at the lantern's depth, and the
        # doll's limits then cut it away (whole layers came out empty).
        pair, rest = {}, list(segs)
        if len(segs) > 1 and all(r is widest or 2 * (r[1] - r[0]) <= widest[1] - widest[0] for r in fr):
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


ARM = ('Shoulder', 'Elbow', 'Wrist')   # mannequin parts of an arm (left/right + joint name); 'prop' is a held item


class Doll:
    """The mannequin's lines of sight (doll/rays.json), mapped onto the voxel box: rows j and columns i of the front
    picture, front-back position x."""
    def __init__(self, d, fbox, nz, ny, cx, sq=1.0):
        R = self.R = json.loads((d / 'doll' / 'rays.json').read_text()); self.s = R['step']
        db = self.db = bbox(np.array(Image.open(d / 'doll' / 'front.depth.png').convert('L')) > 2)
        self.fbox, self.nz, self.ny, self.cx = fbox, nz, ny, cx
        self.hc, self.hd = fbox[3] - fbox[1], db[3] - db[1]; self.k = self.hd / self.hc
        self.cxc, self.cxd = (fbox[0] + fbox[2]) / 2, (db[0] + db[2]) / 2
        self.vpu = nz / (self.hd / R['ppu']); self.vox = self.hd / nz
        key = lambda kk: tuple(map(int, kk.split(',')))
        self.rays = {key(kk): v for kk, v in R['rays'].items()}
        self.parts = {key(kk): v for kk, v in R.get('parts', {}).items()}
        fl = np.mean([(a + b) / 2 for (u, v), iv in self.rays.items() if v > db[1] + 0.85 * self.hd for a, b in iv])   # the legs' front-back middle is cx
        self.X = lambda f: cx + (f - fl) * self.vpu * sq
        # the shoulders' height (less a voxel): limits for the arm and chest start here, raised arms are above it
        self.top = min(P['v'] for P in R['shoulders'].values()) - self.vox if 'shoulders' in R else db[1] + 0.2 * self.hd

    def v(self, j): return self.db[1] + (j + 0.5) / self.nz * self.hc * self.k
    def u(self, i): return self.cxd + (self.fbox[0] + (i + 0.5) / self.ny * (self.fbox[2] - self.fbox[0]) - self.cxc) * self.k
    def at(self, table, u, v): return table.get((int(u) // self.s * self.s, int(v) // self.s * self.s))

    def cols(self, P):
        u, v = (P['u'] - self.cxd) / self.k + self.cxc, (P['v'] - self.db[1]) / self.k + self.fbox[1]
        return ((u - self.fbox[0]) / (self.fbox[2] - self.fbox[0]) * self.ny, (v - self.fbox[1]) / self.hc * self.nz)

    def where(self):
        """Where the hands and shoulders are (columns and rows of the front picture)."""
        R = self.R
        return dict(hands=[self.cols(R['hands'][h]) for h in ('left', 'right')],
                    shoulders=[self.cols(R['shoulders'][h]) for h in ('left', 'right')] if 'shoulders' in R else None)


def doll_allow(D, mt=2.0, ma=1.5):
    """Only for rows where a line of sight passes through two parts (an arm and the chest), return the front-back spans
    that may be filled; elsewhere None (no limit). Never on the head: a hood or hair is bigger than the mannequin's head
    (limiting it flattened the face, or emptied whole layers around the neck). With part names (rays.json "parts"),
    columns whose line of sight meets the mannequin's head first are left alone; without them, the limits start at the
    shoulders."""
    vox, s = D.vox, D.s
    gap = lambda iv: any((iv[n][1] - iv[n + 1][0]) * D.vpu >= 1.5 for n in range(len(iv) - 1))
    top = D.db[1] + 0.2 * D.hd if D.parts else D.top
    band = [v for (u, v), iv in D.rays.items() if gap(iv) and top < v < D.db[1] + 0.7 * D.hd]
    b0, b1 = (max(top, min(band) - vox), max(band) + vox) if band else (1, 0)
    def near(u, v):
        best = None
        for du in range(-int(1.5 * vox), int(1.5 * vox) + 1, s):
            for dv in np.arange(-1.5, 1.6, 0.5) * vox:   # the character's arms are thicker than the mannequin's
                key = (int(u + du) // s * s, int(v + dv) // s * s); iv = D.rays.get(key)
                if iv and (best is None or (abs(du), -len(iv), abs(dv)) < best[0]): best = ((abs(du), -len(iv), abs(dv)), key)
        return best and best[1]
    out = [[None] * D.ny for _ in range(D.nz)]
    for j in range(D.nz):
        v = D.v(j)
        if not b0 <= v <= b1: continue
        for i in range(D.ny):
            key = near(D.u(i), v)
            if not key: continue
            pv = D.parts.get(key)
            if pv and pv[0][2] == 'head': continue   # the head is in front here: head_caps() looks after it
            iv = D.rays[key]
            out[j][i] = [(D.X(b) - (mt if n == len(iv) - 1 else ma), D.X(f) + (mt if n == len(iv) - 1 else ma)) for n, (f, b) in enumerate(iv)]
    return out


def head_caps(D, occ, XF, XB, arms, segs=None, jump=2.5, near=6):
    """Where the side picture shows a hand or arm in front of the head (a hand raised beside the face, arms reaching
    forward at shoulder height), the side outline cannot tell them apart and the head's rods reached out to the hand:
    the face (or the neck between the arms) jutted forward. In rows where the mannequin's arm passes in front of its
    head, the head's own columns stop at the head's front in the nearest clean row above (half a voxel more).
    The pictures and the mannequin rarely agree on the exact rows: a lantern held up in front of the face merges with
    the face a few rows above where the mannequin's hand is. Such rows are not clean either, and are capped too: within
    `near` rows of the arm, the head's front jumps more than `jump` voxels ahead of the rows above and of the
    mannequin's head, and reaches into something the side picture shows on its own in front of the head within `near`
    rows (the lantern, before it merges with the face). A hat brim or a visor juts forward too, but is never apart from
    the head in the side picture.
    In those rows, the other columns that reach into that thing (the forearm between the face and the lantern) start at
    its back or at the back of the mannequin's arm, whichever is further back (a voxel less), instead of at the back of
    the head: the arm and the lantern stay in front of the face instead of a plank from the back of the head, and an
    arm reaching forward from the shoulder (a zombie's) keeps its length.
    Returns ({(j, i): front x}, {(j, i): back x})."""
    if not D.parts: return {}, {}
    s = D.s
    isarm = lambda lb: lb == 'prop' or lb.endswith(ARM)
    def first(i, v):   # the mannequin part first met at this column (the nearest hit in the row if the line misses)
        for di in sorted(range(-D.ny, D.ny + 1), key=abs):
            pv = D.at(D.parts, D.u(i + di), v)
            if pv: return pv[0][2]
        return None
    def armback(i, v):   # the back of the mannequin's arm at this column (the nearest column that has one)
        for di in sorted(range(-3, 4), key=abs):
            pv = [r[1] for r in (D.at(D.parts, D.u(i + di), v) or []) if isarm(r[2])]
            if pv: return D.X(min(pv))
        return None
    rows, clean, colsof, headx = {}, [], {}, {}
    for j in range(D.nz):
        v = D.v(j); vv = int(v) // s * s
        hits = [r for (u, w), pv in D.parts.items() if w == vv for r in pv]
        head = [r[0] for r in hits if r[2] == 'head']
        if not head: continue
        cols = [i for i in range(D.ny) if occ[j, i] and (j, i) not in arms and first(i, v) == 'head']
        if not cols: continue
        colsof[j], headx[j] = cols, D.X(max(head))
        if any(isarm(r[2]) and r[0] > max(head) for r in hits): rows[j] = cols
        else: clean.append((j, max(XF[j, i] for i in cols)))
    def apart(j, x):   # back ends of side-picture spans on their own in front of x, within `near` rows
        return [sg[0] for k in range(max(0, j - near), min(len(segs), j + near + 1)) if len(segs[k]) > 1
                for sg in segs[k] if sg[0] > x] if segs else []
    if segs:
        kept, armrows = [], list(rows)
        for j, m in clean:   # top down
            ref = [c for jj, c in kept if jj < j][-3:]
            if (ref and any(abs(j - a) <= near for a in armrows)
                    and m - max(ref) > jump and m - headx[j] > jump             # ahead of the rows above and of the mannequin's head
                    and any(m > b for b in apart(j, max(ref)))):                # and reached into the thing in front
                rows[j] = colsof[j]
            else: kept.append((j, m))
        clean = kept
    if not rows or not clean: return {}, {}
    out, back = {}, {}
    for j, cols in rows.items():   # the nearest row above with no arm in front (or the nearest below, if none)
        cap = min(clean, key=lambda c: (c[0] > j, abs(c[0] - j)))[1] + 0.5
        for i in cols: out[(j, i)] = cap
        bs = apart(j, cap)
        for i in range(D.ny):
            if occ[j, i] and i not in cols and (j, i) not in arms:
                b = [x for x in bs if x < XF[j, i]]
                ab = armback(i, D.v(j))
                if b and ab is not None and XB[j, i] < cap: back[(j, i)] = min(max(b), ab) - 1
    return out, back


def doll_arms(D, occ, ma=0.7, mt=1.0):
    """Arms raised above the shoulders (and items held there), placed where the mannequin has them.
    In the front picture a raised arm touches the hood, and in the side picture the hand merges with the hood, so the
    side picture's outline cannot tell them apart: the arm became a plate as deep as the head.
    Returns {(j, i): [(back, front), ...]}: pixels whose line of sight first meets the arm fill only the arm's span (and
    the body behind it, if any: (None, front) = from the rod's own back end)."""
    R = D.R
    if not D.parts or 'shoulders' not in R: return {}
    vox, s = D.vox, D.s
    up = [h for h in ('left', 'right') if R['hands'][h]['v'] < R['shoulders'][h]['v'] - vox]   # arms whose hand is above the shoulder
    if not up: return {}
    isarm = lambda lb: lb == 'prop' or any(lb.startswith(h) and lb.endswith(ARM) for h in up)
    spans = {}
    for j in range(D.nz):
        v = D.v(j)
        if v >= D.top: continue
        for i in range(D.ny):
            if not occ[j, i]: continue
            own = D.at(D.parts, D.u(i), v)
            if own and not isarm(own[0][2]): continue   # the mannequin's head is in front here: leave it
            best = None   # the character's arm is thicker than the mannequin's: look 1.5 voxels around (nearest first)
            for du in range(-int(1.5 * vox), int(1.5 * vox) + 1, s):
                for dv in range(-int(1.5 * vox), int(1.5 * vox) + 1, s):
                    pv = D.at(D.parts, D.u(i) + du, v + dv)
                    if pv and isarm(pv[0][2]) and (best is None or du * du + dv * dv < best[0]): best = (du * du + dv * dv, pv)
            if not best: continue
            pv = best[1]; n = 0
            while n < len(pv) and isarm(pv[n][2]): n += 1   # a forearm pointing at the viewer is behind the hand on the same line of sight
            sp = [(D.X(min(r[1] for r in pv[:n])) - ma, D.X(pv[0][0]) + ma)]
            body = pv[n:]
            if body: sp.append((None, D.X(body[0][0]) + mt))
            spans[(j, i)] = sp
    # an arm that climbs steeply toward the viewer jumps forward from one layer to the next: stretch each arm span
    # halfway toward the arm in the layer above and below, so the arm stays in one piece
    grow = {}
    for (j, i), sp in spans.items():
        lo, hi = sp[0]
        for jj in (j - 1, j + 1):
            nb = [spans[(jj, ii)][0] for ii in (i - 1, i, i + 1) if (jj, ii) in spans]
            if not nb or any(b <= hi and a >= lo for a, b in nb): continue
            a, b = min(nb, key=lambda r: min(abs(r[0] - hi), abs(r[1] - lo)))
            if a > hi: hi = max(hi, (hi + a) / 2 + 0.5)
            elif b < lo: lo = min(lo, (lo + b) / 2 - 0.5)
        grow[(j, i)] = [(lo, hi)] + sp[1:]
    return grow


def doll_reach(D, vol, cols, glows, scol, fcol, occ, nz, ny, y0, cx, sq, radius):
    """Arms that the mannequin stretches forward (a zombie's reach, a guard aiming), rebuilt as round rods.
    Seen from the front, such an arm is only a hand and a cuff, as wide as the hand: the side picture's outline (and
    side_rods) stretched that width out to the hand's depth, and the arm became a flat board, widest at the hand.
    For each arm whose hand is in front of its shoulder by 4 voxels or more (and not raised above it: doll_arms), the
    voxels in front of the chest on that side, at the arm's height, are taken away and replaced by a rod `radius`
    voxels thick (scaled with the figure's height, 50 layers = 1) from the chest to the hand, where the mannequin has
    them. The hand hangs down as far as the front picture shows it below the rod (at most a rod's width more).
    The inside takes the side picture's color where it sees the arm (the sleeve), else the front picture's; the faces
    are painted afterwards like the rest (the hand's front from the front picture, the sleeve from the side picture).
    Returns the number of arms rebuilt."""
    R = D.R
    FL, FH, FW = vol.shape
    r = radius * nz / 50
    done = 0
    for side in ('left', 'right'):
        H = R['hands'][side]; S = R.get('shoulders', {}).get(side)
        if S and H['v'] < S['v'] - D.vox: continue   # raised: doll_arms looks after it
        xh = D.X(H['f']); ih, jh = D.cols(H)
        zh, yh = nz - jh, y0 + (ny - ih)
        if S: i_s, js = D.cols(S); zs, ys = nz - js, y0 + (ny - i_s)
        else: zs, ys = zh, yh   # older rays.json without shoulders: start level with the hand, then from the voxels
        mid = y0 + ny / 2
        out = (lambda y: y < mid) if yh < mid else (lambda y: y >= mid)   # this arm's half of the box
        # the chest's front: the front of the body on this side, a little below the arm
        zlo = int(min(zh, zs) - 2 * r)
        half = np.array([out(y) for y in range(FH)])
        fr = [int(np.nonzero((vol[z][half] >= 0).any(0))[0].max()) for z in range(max(0, zlo - 8), max(0, zlo - 2))
              if (vol[z][half] >= 0).any()]
        if not fr: continue
        x0 = int(np.median(fr)) + 1
        if xh - x0 < 4: continue   # not stretched forward
        if not S:   # the arm's root: the middle of what the pictures put just in front of the chest, on this side, at the arm's height
            zz, yv = np.nonzero((vol[max(0, int(zh - 2 * r)):int(zh + 2 * r) + 1, :, x0:x0 + 2] >= 0).any(2))
            keep = [n for n in range(len(yv)) if out(yv[n])]
            if keep: zs, ys = zz[keep].mean() + max(0, int(zh - 2 * r)), yv[keep].mean()
        # the hand hangs down as far as the front picture shows it under the rod
        ic, jd = int(round(ih - 0.5)), int(round(jh))
        while 0 <= ic < ny and jd + 1 < nz and occ[jd + 1, ic] and jd + 1 - jh < 3 * r: jd += 1
        droop = min(max(0.0, jd - jh - r), r + 1)
        z0, z1 = int(np.floor(min(zh, zs) - r - droop - 1)), int(np.ceil(max(zh, zs) + r + 1))
        for z in range(max(0, z0), min(FL, z1 + 1)):
            for y in range(FH):
                if out(y): vol[z, y, x0:] = -1
        xe = int(round(xh))
        for x in range(x0, min(FW, xe + 1)):
            t = (x - x0) / max(1, xe - x0)
            cz, cy = zs + (zh - zs) * t, ys + (yh - ys) * t
            hang = droop if x >= xe - max(1, int(r)) else 0
            for z in range(int(np.floor(cz - r - hang)), int(np.ceil(cz + r)) + 1):
                for y in range(int(np.floor(cy - r)), int(np.ceil(cy + r)) + 1):
                    dz = z - cz if z >= cz else min(0.0, z - cz + hang)
                    if dz * dz + (y - cy) ** 2 > r * r + 0.3 or not (0 <= z < FL and 0 <= y < FH and out(y)): continue
                    j = nz - 1 - z; c = None
                    if scol is not None and 0 <= j < nz:
                        kk = int(round(scol['c_leg'] - (x - cx) / sq))
                        if 0 <= kk < scol['nsx'] and scol['solid'][j, kk]: c = scol['col'][j, kk]
                    if c is None:
                        i = int(np.clip(round(y0 + ny - 1 - y), 0, ny - 1)); c = fcol[int(np.clip(j, 0, nz - 1)), i]
                    vol[z, y, x] = len(cols); cols.append(tuple(np.clip(c, 0, 255).astype(int))); glows.append(False)
        done += 1
    return done


def load_prop(spec, base):
    """A held item for "props": voxels cut from a model.json (this skill's format), as [(x, y, z, [r, g, b, glow])], with
    its grip point. spec: model (path, from the character file's folder), box ([[x0, x1], [y0, y1], [z0, z1]], inclusive,
    default all), mirror (swap left and right), grip ([x, y, z] in the model; default the top middle)."""
    m = json.load(open(Path(base) / spec['model']))
    a = np.frombuffer(base64.b64decode(m['data']), np.uint8).reshape(m['l'], m['h'], m['w'])
    (x0, x1), (y0, y1), (z0, z1) = spec.get('box') or [[0, m['w'] - 1], [0, m['h'] - 1], [0, m['l'] - 1]]
    vox = [(x, y, z, m['pal'][a[z, y, x] - 1]) for z in range(z0, z1 + 1) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
           if 0 <= z < m['l'] and 0 <= y < m['h'] and 0 <= x < m['w'] and a[z, y, x]]
    if not vox: raise ValueError(f'props: nothing in {spec["model"]} inside {spec.get("box")}')
    P = np.array([v[:3] for v in vox], float)
    top = P[P[:, 2] == P[:, 2].max()]
    grip = np.array(spec.get('grip') or [top[:, 0].mean(), top[:, 1].mean(), P[:, 2].max()], float)
    if spec.get('mirror'):
        vox = [(x, 2 * grip[1] - y, z, c) for x, y, z, c in vox]
    return vox, grip


def apply_props(data, pal, info, props, base):
    """Held items ("props"): take away what the pictures made of an item in the hand, and put a ready-made item there.
    An item drawn in the pictures (a lantern) is built from the pictures alone and comes out rough, smeared into the
    face or the hood. Each entry: hand ("left" or "right"), model / box / mirror / grip (load_prop), offset ([x, y, z]
    from the hand to the grip, default [0, 0, -2]: just under the hand), clear (voxels around the new item that are
    taken away first, and every glowing voxel there, default 3; the hand itself (above the grip) is kept).
    The hand is the middle of the voxels around info["hands"]. Returns the new data and palette."""
    data = data.copy(); pal = [list(p) for p in pal]; FL, FH, FW = data.shape
    for spec in props:
        vox, grip = load_prop(spec, base)
        k = {'left': 0, 'right': 1}[spec.get('hand', 'right')]
        hx, hy, hz = info['hands'][k]
        zz, yy, xx = np.nonzero(data[max(0, int(hz) - 2):int(hz) + 4, max(0, int(round(hy)) - 2):int(round(hy)) + 3])
        if len(xx): hand = np.array([xx.mean(), yy.mean() + max(0, int(round(hy)) - 2), zz.mean() + max(0, int(hz) - 2)])
        else: hand = np.array([hx, hy, hz], float)
        to = hand + np.array(spec.get('offset', [0, 0, -2]), float) - grip
        placed = [(int(round(x + to[0])), int(round(y + to[1])), int(round(z + to[2])), c) for x, y, z, c in vox]
        P = np.array([p[:3] for p in placed]); cl = spec.get('clear', 3)
        (x0, y0, z0), (x1, y1, z1) = P.min(0) - cl, P.max(0) + cl
        ztop = int(round(hand[2] + spec.get('offset', [0, 0, -2])[2]))   # the hand above the grip stays
        glow = {t + 1 for t, p in enumerate(pal) if p[3]}
        for z in range(max(0, z0), min(FL, z1 + 1)):
            for y in range(max(0, y0), min(FH, y1 + 1)):
                for x in range(max(0, x0), min(FW, x1 + 1)):
                    if data[z, y, x] and (z <= ztop or data[z, y, x] in glow): data[z, y, x] = 0
        for x, y, z, c in placed:
            if not (0 <= x < FW and 0 <= y < FH and 0 <= z < FL): continue
            c = [int(v) for v in c[:3]] + [1 if c[3] else 0]
            if c not in pal:
                if len(pal) >= 255: c = min(pal, key=lambda p: sum((p[n] - c[n]) ** 2 for n in range(3)) + 1e6 * (p[3] != c[3]))
                else: pal.append(c)
            data[z, y, x] = pal.index(c) + 1
    return data, pal


def side_paint(vol, cols, glows, scol, nz, cx, sq, jtop, far=90):
    """Paint the faces that look to the left or right with the side picture's colors.
    The front half of a rod is painted from the front picture and the back half from the back picture, so the voxels
    at the left and right edges of the figure carry those pictures' outlines: seen from the side, the figure was
    striped with dark lines. For every (layer, front-back position), the outermost voxel on each side whose face points
    more sideways than to the front or back (the gradient of the blurred shape) takes the color the side picture shows
    there; the left side uses the same picture, mirrored. Faces that point to the front or back keep their color.
    Above the shoulders (rows above `jtop`) the side picture is always taken: hair that falls over the cheek is only
    in the side picture. Below them, an arm hangs beside the body, and the voxel arm is thicker front-to-back than the
    arm drawn in the side picture: its edges would pick up what is beside the arm there (the trousers). There, a
    color the part does not have (none of the 3 most common colors, in steps of 32, of the front and back faces within
    `reach` columns (half an arm's width) in that layer is within `far`) is replaced by the most common of those colors.
    Glowing voxels are left alone."""
    occ = vol >= 0
    sideways = np.abs(normals(occ)[1]) >= np.abs(normals(occ)[0])
    pick = side_picker(vol, cols, scol, jtop, far)
    FW = vol.shape[2]; n = 0
    for z in range(nz):
        j = nz - 1 - z
        for x in range(FW):
            kk = int(round(scol['c_leg'] - (x - cx) / sq))
            if not (0 <= kk < scol['nsx'] and scol['solid'][j, kk]): continue
            ys = np.nonzero(occ[z, :, x])[0]
            if not len(ys): continue
            for y in {int(ys[0]), int(ys[-1])}:
                t = vol[z, y, x]
                if glows[t] or not sideways[z, y, x]: continue
                cols[t] = pick(z, y, j, scol['col'][j, kk]); n += 1
    return n


def normals(occ):
    """Outward normal of the blurred shape, front-back (x) and left-right (y) parts."""
    f = np.pad(occ.astype(np.float32), 3)
    for ax in range(3): f = sum(np.roll(f, k, ax) for k in range(-2, 3)) / 5
    f = f[3:-3, 3:-3, 3:-3]
    return -np.gradient(f, axis=2), -np.gradient(f, axis=1)


def side_picker(vol, cols, scol, jtop, far):
    """The side picture's color for a voxel on the left or right surface, with the fix for arms below the shoulders
    (see side_paint)."""
    occ = vol >= 0; old = np.array(cols, np.float32); FH = vol.shape[1]
    reach = max(1, int(round(occ.any((0, 2)).sum() / 14)))   # half an arm's width: 1 column for a figure 18 wide, 2 for 29
    def pick(z, y, j, c):
        if j >= jtop:
            row = occ[z].any(1)
            lo = hi = y   # this part alone: the columns it fills in this layer, at most `reach` to each side
            while lo > max(0, y - reach) and row[lo - 1]: lo -= 1
            while hi < min(FH - 1, y + reach) and row[hi + 1]: hi += 1
            ends = [vol[z, yy, xs[e]] for yy in range(lo, hi + 1) for xs in [np.nonzero(occ[z, yy])[0]] if len(xs) for e in (0, -1)]
            near = old[ends]; key = (near // 32).astype(np.int64) @ np.array([64, 8, 1]); keys, cnt = np.unique(key, return_counts=True)
            main = [near[key == k].mean(0) for k in keys[np.argsort(-cnt)[:3]]]
            if min(np.abs(q - c).sum() for q in main) > far: c = main[0]
        return tuple(np.clip(c, 0, 255).astype(int))
    return pick


def side_rods(vol, cols, glows, scol, occ, nz, ny, y0, cx, sq, rnd, hands=None):
    """Rods from the side picture, running left-right: parts that only the side picture shows (a ponytail behind the
    head, a ribbon at the back of the neck, a nose or a visor) were missing, because each row of the front picture keeps
    only one span of the side picture per blob. Where the side picture shows the figure at a front-back position that
    has no voxel at all in that layer, a rod is added there. It is as long, left to right, as the side picture's span is
    deep (a round cross-section, rounded like "round"), and never outside the front picture's outline. It is centered on
    the voxels nearest to it front-to-back in that layer (a ponytail hangs behind the middle of the head, a visor in front
    of it), except in front of the body near the mannequin's hands (`hands`: columns and rows of the front picture): a
    hand or a lantern held forward is beside the head, not in front of the face, so the rod is centered on the nearest
    hand's column there. Rods that do not touch the rest of the figure are dropped when they make only a small speck (half
    a percent of the figure): a hand placed beside the head where the arm is not. Returns how many voxels were added."""
    FL, FH, FW = vol.shape; n = 0; color = {}
    for j in range(nz):
        z = nz - 1 - j
        inside = np.zeros(FH, bool)
        for i in np.nonzero(occ[j])[0]: inside[y0 + ny - 1 - i] = True
        have = vol[z] >= 0; xs_have = np.nonzero(have.any(0))[0]
        if not inside.any() or not len(xs_have): continue
        new = []
        for k0, k1 in runs(scol['occ'][j], gap=1):
            half = (k1 - k0) / 2
            for k in range(k0, k1):
                x = int(round(cx + (scol['c_leg'] - k) * sq))
                if not 0 <= x < FW or have[:, x].any(): continue
                u = (k + 0.5 - (k0 + half)) / half
                h = half * sq * max(rnd, np.sqrt(max(0.0, 1 - u * u))) if rnd else half * sq
                xn = xs_have[np.abs(xs_have - x).argmin()]
                yc = np.nonzero(have[:, xn])[0].mean()
                near = [h for h in hands or [] if abs(h[1] - j) <= 0.12 * nz]
                if near and x > xn: yc = y0 + ny - min(near, key=lambda h: abs(h[1] - j))[0]
                for y in range(int(np.floor(yc - h + 0.5)), int(np.ceil(yc + h - 0.5)) + 1):
                    if 0 <= y < FH and inside[y]: new.append((y, x, scol['col'][j, k]))
        for y, x, c in new:
            if vol[z, y, x] == -1: vol[z, y, x] = -2; color[(z, y, x)] = c
    seen = vol >= 0; q = deque(zip(*np.nonzero(seen)))   # keep the new voxels that touch the figure
    while q:
        z, y, x = q.popleft()
        for dz, dy, dx in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            p = (z + dz, y + dy, x + dx)
            if 0 <= p[0] < FL and 0 <= p[1] < FH and 0 <= p[2] < FW and vol[p] == -2 and not seen[p]: seen[p] = True; q.append(p)
    rest = {p for p in color if not seen[p]}; big = max(8, 0.005 * int((vol >= 0).sum()))
    while rest:   # a piece on its own is kept when it is big (a lantern held out in front), small specks are dropped
        part = [rest.pop()]; q = deque(part)
        while q:
            z, y, x = q.popleft()
            for dz in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        p = (z + dz, y + dy, x + dx)
                        if p in rest: rest.remove(p); q.append(p); part.append(p)
        if len(part) >= big:
            for p in part: seen[p] = True
    for p, c in color.items():
        if seen[p]: vol[p] = len(cols); cols.append(tuple(np.clip(c, 0, 255).astype(int))); glows.append(False); n += 1
        else: vol[p] = -1
    return n


def paint_facing(vol, cols, glows, P, nz, ny, y0, cx, sq, jtop, side=True, far=90):
    """Paint every voxel that the front, back, right or left picture sees with the color of the picture that faces it
    most squarely (the normal of the blurred shape), among the pictures that see it. The left side is the side picture
    mirrored. A voxel a picture does not see (the chest behind a hanging arm, seen from the front) never takes that
    picture's color: painting the front half of each rod from the front picture had given the side of the chest the
    arm's color. Faces seen from the side take the side picture's color with side_paint's fix for arms. Glowing voxels
    keep their color. Returns how many voxels were painted."""
    occ = vol >= 0; nx, nyv = normals(occ); FL, FH, FW = vol.shape
    best, front = {}, set()
    def see(t, w, c):
        if c[0] == 'c': front.add(t)
        if not glows[t] and (t not in best or w > best[t][0]): best[t] = (w, c)
    scol = P['scol']; pick = side_picker(vol, cols, scol, jtop, far) if side and scol is not None else None
    for z in range(nz):
        j = nz - 1 - z
        for y in range(FH):
            i = ny - 1 - (y - y0)
            if not 0 <= i < ny: continue
            xs = np.nonzero(occ[z, y])[0]
            if not len(xs): continue
            if P['fsol'][j, i]: x = xs[-1]; see(vol[z, y, x], nx[z, y, x], ('c', P['fcol'][j, i]))
            if P['bsol'][j, i]: x = xs[0]; see(vol[z, y, x], -nx[z, y, x], ('c', P['bcol'][j, i]))
        if not pick: continue
        for x in range(FW):
            kk = int(round(scol['c_leg'] - (x - cx) / sq))
            if not (0 <= kk < scol['nsx'] and scol['solid'][j, kk]): continue
            ys = np.nonzero(occ[z, :, x])[0]
            if not len(ys): continue
            for y, w in ((ys[-1], nyv[z, ys[-1], x]), (ys[0], -nyv[z, ys[0], x])):
                see(vol[z, y, x], w, ('s', (z, y, j, scol['col'][j, kk])))
    for t, (w, (how, c)) in best.items():
        if how == 'c': cols[t] = tuple(np.clip(c, 0, 255).astype(int))
        elif t in front: cols[t] = pick(*c)   # also seen from the front or back: an arm's edge keeps the arm's colors
        else: cols[t] = tuple(np.clip(c[3], 0, 255).astype(int))
    return len(best)


def build(cfg):
    d = C.work(cfg); B = cfg['build']
    from workflow import check_ready
    check_ready(cfg, d)
    FW, FH, FL = B['grid']
    load = lambda f, mirror=False: (lambda im: im.transpose(Image.FLIP_LEFT_RIGHT) if mirror else im)(Image.open(d / f))
    front, back = np.array(load('front.png').convert('RGBA')), np.array(load('back.png', True).convert('RGBA'))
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
    def norm(a):
        v = a[occ]; lo, hi = np.percentile(v, 3), np.percentile(v, 97)
        return np.clip((a - lo) / max(1, hi - lo), 0, 1)
    mode = cfg['depth']
    doll = (d / 'doll' / 'front.depth.png').exists() and (d / 'doll' / 'back.depth.png').exists()
    dollf = norm(doll_depth(d / 'doll' / 'front.depth.png', fbox, ny, nz, False)) if doll else None
    if mode == 'detailed':
        miss = [f for f in ('front_depth_est.png', 'back_depth_est.png') if not (d / f).exists()]
        if miss: sys.exit(f'{cfg["name"]}: "depth": "detailed" needs {", ".join(miss)}: run make_views.py with --depth detailed first')
        fdn = norm(resample(np.array(load('front_depth_est.png').convert('L')), fbox, (ny, nz), 'area'))
        bdn = norm(resample(np.array(load('back_depth_est.png', True).convert('L')), bbox_, (ny, nz), 'area'))
    elif mode == 'simple':
        if not doll: sys.exit(f'{cfg["name"]}: "depth": "simple" needs doll/front.depth.png and doll/back.depth.png (make_views.py draws them)')
        fdn, bdn = dollf, norm(doll_depth(d / 'doll' / 'back.depth.png', bbox_, ny, nz, True))
    elif mode == 'none':
        fdn = bdn = np.full((nz, ny), 0.5, np.float32)
    else: sys.exit(f'{cfg["name"]}: "depth" must be none, simple or detailed, not {mode!r}')
    rank = fdn if mode != 'none' or dollf is None else dollf   # which blob of a row is in front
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
    if (d / 'side.png').exists(): XF, XB, scol = side_bars(d, B, nz, ny, occ, fdn, bdn, XF, XB, cx, rank)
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
    allow, hands, arms, D = None, None, {}, None
    jtop = int(0.3 * nz)   # the first row below the shoulders (side_paint)
    if (d / 'doll' / 'rays.json').exists():
        D = Doll(d, fbox, nz, ny, cx, sq); allow, hands = doll_allow(D), D.where()
        jtop = next((j for j in range(nz) if D.v(j) >= D.top), nz)
        if B['doll_arms']: arms = doll_arms(D, occ)
        caps, backs = head_caps(D, occ, XF, XB, arms, scol and scol['segs'])
        for (j, i), cap in caps.items():   # the head stops at its own front, not at the hand's
            if XF[j, i] > cap: XF[j, i] = max(cap, XB[j, i] + 1)
        for (j, i), b in backs.items():    # the arm and the lantern in front of the face start at their own back
            XB[j, i] = min(max(XB[j, i], b), XF[j, i] - 1)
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
            sp = arms.get((j, i))
            if sp:   # a raised arm: only the mannequin's arm span (and the body behind it)
                sp = [(XB[j, i] if lo is None else lo, hi) for lo, hi in sp]
                xf, xb = int(round(max(hi for _, hi in sp))), int(round(min(lo for lo, _ in sp)))
            for x in range(max(0, xb), min(FW - 1, xf) + 1):
                fr = x >= cx
                if sp and not any(lo - 0.5 <= x <= hi + 0.5 for lo, hi in sp): continue
                if al and fr and not any(lo <= x <= hi for lo, hi in al): continue   # the gap between arm and chest
                c = tuple(np.clip(fcol[j, i] if fr else bcol[j, i], 0, 255).astype(int)); gl = bool(fglow[j, i] if fr else bglow[j, i])
                if scol is not None and not gl and not sp and xb + 1 < x < xf - 1:   # inside: the side picture's color at this depth and height
                    kk = int(round(scol['c_leg'] - (x - cx) / sq))
                    if 0 <= kk < scol['nsx'] and scol['ok'][j, kk]: c = tuple(np.clip(scol['col'][j, kk], 0, 255).astype(int))
                if gl and kind in GLOWC: c = GLOWC[kind]
                vol[z, y, x] = len(cols); cols.append(c); glows.append(gl)
    if scol is not None and B['side_rods'] and cols: side_rods(vol, cols, glows, scol, occ, nz, ny, y0, cx, sq, B['round'], hands and hands['hands'])
    if D is not None and B['doll_reach'] and cols: doll_reach(D, vol, cols, glows, scol, fcol, occ, nz, ny, y0, cx, sq, B['reach_radius'])
    if B['paint'] == 'facing' and cols:
        P = dict(fcol=fcol, bcol=bcol, scol=scol, fsol=fa[..., 3] > 150, bsol=(ba[..., 3] > 150) | ((ba[..., 3] <= 60) & (fa[..., 3] > 150)))
        paint_facing(vol, cols, glows, P, nz, ny, y0, cx, sq, jtop, side=B['side_paint'])
    elif B['paint'] != 'halves': sys.exit(f'{cfg["name"]}: "paint" must be facing or halves, not {B["paint"]!r}')
    elif scol is not None and B['side_paint'] and cols: side_paint(vol, cols, glows, scol, nz, cx, sq, jtop)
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
    if cfg.get('props'):
        if not hands: sys.exit(f'{cfg["name"]}: "props" needs the hands (doll/rays.json)')
        data, pal = apply_props(data, pal, info, cfg['props'], cfg['config_dir'])
        info['pal'] = pal; info['data'] = base64.b64encode(data.tobytes()).decode(); m = data > 0
        gz, gy, gx = np.nonzero(np.isin(data, [t + 1 for t, p in enumerate(pal) if p[3]]))
        if len(gx): info['lamp'] = [round(float(gx.mean()), 2), round(float(gy.mean()), 2), round(float(gz.mean()), 2)]
    (d / 'model.json').write_text(json.dumps(info, separators=(',', ':')))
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
    args, depth = C.args_with_depth(sys.argv[1:])
    if not args: sys.exit(__doc__)
    for path in args:
        cfg = C.load_config(path)
        if depth: cfg['depth'] = depth
        try:
            build(cfg)
        except (OSError, ValueError, RuntimeError) as exc:
            sys.exit(str(exc))
