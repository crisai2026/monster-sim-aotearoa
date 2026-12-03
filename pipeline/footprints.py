#!/usr/bin/env python3
"""Real building footprints for the game.  Every LINZ building becomes a small oriented rectangle (its minimum
rotated rectangle) stored in 5 bytes, grouped by game square.  Run after build_city.py:   python3 footprints.py auckland
Adds 'fpn' (uint16 count per game square, base64) and 'fp' (base64) to out/<slug>.game.json.
Per building:  x, y = position inside the square (0..255);  w, d = long / short side;  a = angle of the long side (0..255 -> 0..180 deg).
Side codes:    v <= 200 -> v * 0.4 m (0..80 m);   v > 200 -> 80 m + (v - 200) * 8 m."""
import base64, json, os, sys, time
import numpy as np, shapely, pyogrio
from build_city import CITIES, OUT

MIN_AREA = 14.0     # m2, smaller than this is a shed / bin store: skip

def log(*a): print(time.strftime('%H:%M:%S'), *a, flush=True)

def code_side(m):
    m = np.asarray(m, float)
    return np.where(m <= 80, np.round(m / 0.4), 200 + np.round((m - 80) / 8)).clip(1, 255).astype(np.uint8)

def main(slug):
    C = CITIES[slug]
    X0, Y1, CELL, W, H = C['x0'], C['y1'], C['cell'], C['w'], C['h']
    X1, Y0 = X0 + W * CELL, Y1 - H * CELL
    G = C['game']; GW, GH, row0 = G['gw'], G['gh'], G['row0']
    s = W / GW
    path = os.path.join(OUT, slug + '.game.json')
    game = json.load(open(path))
    b = pyogrio.read_dataframe(C['buildings'], bbox=(X0, Y0, X1, Y1), columns=[])
    geom = b.geometry.values
    area = shapely.area(geom)
    keep = area >= MIN_AREA
    geom, area = geom[keep], area[keep]
    log('buildings in box', len(b), 'kept', len(geom))
    rect = shapely.minimum_rotated_rectangle(geom)
    P = shapely.get_coordinates(rect)
    ok = np.array([len(shapely.get_coordinates(r)) == 5 for r in rect[:50]]).all()
    P = P.reshape(-1, 5, 2)
    c = P[:, :4].mean(1)
    e1 = P[:, 1] - P[:, 0]; e2 = P[:, 2] - P[:, 1]
    l1 = np.hypot(*e1.T); l2 = np.hypot(*e2.T)
    long_e = np.where((l1 >= l2)[:, None], e1, e2)
    wl = np.maximum(l1, l2); wd = np.minimum(l1, l2)
    ang = np.mod(np.arctan2(-long_e[:, 1], long_e[:, 0]), np.pi)          # y flipped: the game's y points down
    u = (c[:, 0] - X0) / CELL / s; v = ((Y1 - c[:, 1]) / CELL - row0) / s
    gx = np.floor(u).astype(int); gy = np.floor(v).astype(int)
    inn = (gx >= 0) & (gx < GW) & (gy >= 0) & (gy < GH) & (wl > 0.5) & (wd > 0.5)
    u, v, gx, gy, wl, wd, ang = u[inn], v[inn], gx[inn], gy[inn], wl[inn], wd[inn], ang[inn]
    sq = gy * GW + gx
    xb = np.clip(np.round((u - gx) * 255), 0, 255).astype(np.uint8)
    yb = np.clip(np.round((v - gy) * 255), 0, 255).astype(np.uint8)
    ab = np.clip(np.round(ang / np.pi * 255), 0, 255).astype(np.uint8)
    order = np.lexsort((xb, yb, sq))
    sq = sq[order]
    rec = np.column_stack([xb[order], yb[order], code_side(wl[order]), code_side(wd[order]), ab[order]]).astype(np.uint8)
    cnt = np.bincount(sq, minlength=GW * GH).astype('<u2')
    log('in game squares', len(sq), '| max per square', int(cnt.max()), '| squares with any', int((cnt > 0).sum()))
    game['fpm'] = s * CELL                                                  # metres per game square
    game['fpn'] = base64.b64encode(cnt.tobytes()).decode()
    game['fp'] = base64.b64encode(rec.tobytes()).decode()
    json.dump(game, open(path, 'w'), separators=(',', ':'))
    log('raw bytes', rec.nbytes + cnt.nbytes, '| base64', len(game['fp']) + len(game['fpn']), '| game.json now', os.path.getsize(path))

if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'auckland')
