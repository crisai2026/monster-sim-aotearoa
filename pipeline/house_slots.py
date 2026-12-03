#!/usr/bin/env python3
"""Where do the little house icons go?  For every suburb square of the game, pick up to 6 REAL house positions
that sit in the middle of a street block (away from roads), spread out so they do not pile up.
Run after build_city.py and road_graph.py:   python3 house_slots.py auckland
Adds 'hp' (base64 bytes) to out/<slug>.game.json:  for each suburb square, in order: count, then (x, y) pairs 0..255."""
import base64, json, os, sys, time
import numpy as np
import pyogrio, rasterio
from rasterio import features
from rasterio.transform import from_origin
from scipy.ndimage import distance_transform_edt
from pyproj import Transformer
from build_city import CITIES, ROAD_CLASS, OUT

M = 6               # most icons per square
CLEAR = 18.0        # metres from the nearest road a chosen house should be
SEP = 0.12          # icons at least this far apart (fraction of a square, about 55 m)

def log(*a): print(time.strftime('%H:%M:%S'), *a, flush=True)

def main(slug):
    C = CITIES[slug]
    X0, Y1, CELL, W, H = C['x0'], C['y1'], C['cell'], C['w'], C['h']
    X1, Y0 = X0 + W * CELL, Y1 - H * CELL
    G = C['game']; GW, GH, row0 = G['gw'], G['gh'], G['row0']
    s = W / GW
    path = os.path.join(OUT, slug + '.game.json')
    game = json.load(open(path))
    tp = np.array(list(game['tp'])).reshape(GH, GW)

    # 1. roads -> distance (m) to the nearest road, on a 10 m raster
    to_ll = Transformer.from_crs(2193, 4326, always_xy=True)
    cs = [to_ll.transform(x, y) for x in (X0, X1) for y in (Y0, Y1)]
    bb = (min(c[0] for c in cs), min(c[1] for c in cs), max(c[0] for c in cs), max(c[1] for c in cs))
    ln = pyogrio.read_dataframe(C['osm'], layer='lines', bbox=bb, where="highway IS NOT NULL", columns=['highway'])
    ln = ln[ln['highway'].isin(ROAD_CLASS)].to_crs(2193)
    R = 10
    tr = from_origin(X0, Y1, R, R)
    shape = (int((Y1 - Y0) / R), int((X1 - X0) / R))
    mask = features.rasterize(((g, 1) for g in ln.geometry if g is not None and not g.is_empty), out_shape=shape, transform=tr, all_touched=True, dtype='uint8')
    dist = distance_transform_edt(mask == 0).astype(np.float32) * R
    log('roads raster', shape, 'road pixels', int(mask.sum()))

    # 2. real buildings
    b = pyogrio.read_dataframe(C['buildings'], bbox=(X0, Y0, X1, Y1), columns=[])
    cen = b.geometry.centroid; area = b.geometry.area.values
    x, y = cen.x.values, cen.y.values
    keep = (area >= 40) & (area < 400)
    x, y, area = x[keep], y[keep], area[keep]
    u = (x - X0) / CELL / s; v = ((Y1 - y) / CELL - row0) / s
    gx = np.floor(u).astype(int); gy = np.floor(v).astype(int)
    ok = (gx >= 0) & (gx < GW) & (gy >= 0) & (gy < GH)
    x, y, u, v, gx, gy = x[ok], y[ok], u[ok] - gx[ok], v[ok] - gy[ok], gx[ok], gy[ok]
    pr = np.clip(((Y1 - y) / R).astype(int), 0, shape[0] - 1); pc = np.clip(((x - X0) / R).astype(int), 0, shape[1] - 1)
    d = dist[pr, pc]
    sq = gy * GW + gx
    order = np.argsort(sq, kind='stable'); sq_s = sq[order]
    starts = np.searchsorted(sq_s, np.arange(GW * GH)); ends = np.searchsorted(sq_s, np.arange(GW * GH), side='right')
    log('house-sized buildings in game squares', len(sq))

    rng = np.random.default_rng(7)
    out = bytearray(); n_hist = np.zeros(M + 1, int); far = []
    for i in range(GW * GH):
        if tp.flat[i] != 'r':
            continue
        ids = order[starts[i]:ends[i]]
        if len(ids) == 0:
            out.append(0); n_hist[0] += 1; continue
        dd = d[ids]
        cand = ids[dd >= CLEAR]
        if len(cand) == 0:
            cand = ids[[int(np.argmax(dd))]]
        if len(cand) > 300:
            cand = rng.choice(cand, 300, replace=False)
        pts = np.column_stack([u[cand], v[cand]])
        c0 = int(np.argmin(((pts - pts.mean(0)) ** 2).sum(1)))
        chosen = [c0]; mind = np.hypot(*(pts - pts[c0]).T)
        while len(chosen) < M:
            j = int(np.argmax(mind))
            if mind[j] < SEP: break
            chosen.append(j); mind = np.minimum(mind, np.hypot(*(pts - pts[j]).T))
        out.append(len(chosen)); n_hist[len(chosen)] += 1
        for j in chosen:
            out.append(int(round(min(max(pts[j, 0], 0), 0.999) * 255))); out.append(int(round(min(max(pts[j, 1], 0), 0.999) * 255)))
        far.append(float(np.median(d[cand])))
    game['hp'] = base64.b64encode(bytes(out)).decode()
    json.dump(game, open(path, 'w'), separators=(',', ':'))
    log('slots per square histogram (0..%d icons):' % M, n_hist.tolist(), '| bytes', len(out), '| median clearance m', round(float(np.median(far)), 1))

if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'auckland')
