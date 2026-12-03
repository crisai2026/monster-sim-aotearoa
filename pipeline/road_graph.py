#!/usr/bin/env python3
"""Real road network for the game: junction graph from OSM (motorways + main roads),
written into out/<slug>.game.json as key 'rg'.   Usage: python3 road_graph.py auckland"""
import json, os, sys, time
from collections import defaultdict
import numpy as np
import pyogrio, shapely
from shapely import box as sbox
from pyproj import Transformer
import build_city as B

slug = sys.argv[1] if len(sys.argv) > 1 else 'auckland'
C = B.CITIES[slug]; G = C['game']; GW, GH, row0 = G['gw'], G['gh'], G['row0']
CELL, W, H = C['cell'], C['w'], C['h']
X0, Y1 = C['x0'], C['y1']
s = W / GW
gm = CELL * s                                           # game square in metres
RX0, RX1 = X0, X0 + GW * gm
RY1 = Y1 - row0 * CELL; RY0 = RY1 - GH * gm            # metres, game rectangle
t0 = time.time()
def log(*a): print('%5.1fs' % (time.time() - t0), *a, flush=True)

to_ll = Transformer.from_crs(2193, 4326, always_xy=True)
xs, ys = to_ll.transform([RX0, RX1, RX0, RX1], [RY0, RY0, RY1, RY1])
bbox = (min(xs) - .01, min(ys) - .01, max(xs) + .01, max(ys) + .01)
ln = pyogrio.read_dataframe(C['osm'], layer='lines', bbox=bbox, where="highway IS NOT NULL", columns=['highway'])
ln = ln[ln['highway'].isin(B.ROAD_CLASS)].copy()
ln['cls'] = ln['highway'].map(B.ROAD_CLASS)
ln = ln.to_crs(2193)
ln['geometry'] = shapely.clip_by_rect(ln.geometry.values, RX0, RY0, RX1, RY1)
ln = ln[~ln.geometry.is_empty]
log('lines', len(ln), ln['cls'].value_counts().to_dict())

# every line as a list of vertices, in game-square units
lines = []
for g, cls in zip(ln.geometry, ln['cls']):
    parts = g.geoms if g.geom_type in ('MultiLineString', 'GeometryCollection') else [g]
    for p in parts:
        if p.geom_type != 'LineString' or p.length < 5: continue
        c = np.asarray(p.coords)
        lines.append((cls, np.column_stack([(c[:, 0] - RX0) / gm, (RY1 - c[:, 1]) / gm]), np.round(c, 1)))
log('pieces', len(lines))

# a vertex used by two different lines (or the end of a line) is a junction: OSM shares nodes there,
# overpasses do not, so this keeps bridges from connecting to the roads they cross
use = defaultdict(set)
for i, (cls, pts, key) in enumerate(lines):
    for k in map(tuple, key): use[k].add(i)
junction = {k for k, v in use.items() if len(v) >= 2}

edges = []                                              # (cls, vertex-key-a, vertex-key-b, pts)
for i, (cls, pts, key) in enumerate(lines):
    ks = list(map(tuple, key)); start = 0
    for j in range(1, len(ks)):
        if j == len(ks) - 1 or ks[j] in junction:
            if j > start:
                edges.append((cls, ks[start], ks[j], pts[start:j + 1]))
            start = j
log('raw edges', len(edges))

# contract nodes of degree 2 with the same road class (a street that only changes name)
def build_adj(es):
    adj = defaultdict(list)
    for n, e in enumerate(es):
        adj[e[1]].append(n); adj[e[2]].append(n)
    return adj
changed = True
while changed:
    changed = False
    adj = build_adj(edges); dead = set(); new = []
    for k, ids in adj.items():
        if len(ids) == 2 and ids[0] != ids[1] and not (set(ids) & dead):
            a, b = edges[ids[0]], edges[ids[1]]
            if a[0] != b[0] or a[1] == a[2] or b[1] == b[2]: continue
            # orient both so that they meet at k: a ... k , k ... b
            pa = a[3] if a[2] == k else a[3][::-1]; ka = a[1] if a[2] == k else a[2]
            pb = b[3] if b[1] == k else b[3][::-1]; kb = b[2] if b[1] == k else b[1]
            if ka == kb: continue                       # would close a loop onto itself
            new.append((a[0], ka, kb, np.vstack([pa, pb[1:]])))
            dead |= set(ids); changed = True
    if changed:
        edges = [e for n, e in enumerate(edges) if n not in dead] + new
log('contracted edges', len(edges))

# drop tiny dead-end stubs of neighbourhood streets (cul-de-sacs, driveways mapped as roads)
STUB = 0.12                                             # game squares, about 55 m
for _ in range(2):
    deg = defaultdict(int)
    for e in edges: deg[e[1]] += 1; deg[e[2]] += 1
    edges = [e for e in edges if not (e[0] == 'local' and e[1] != e[2] and (deg[e[1]] == 1 or deg[e[2]] == 1)
                                      and float(np.hypot(*np.diff(e[3], axis=0).T).sum()) < STUB)]
log('after pruning stubs', len(edges))

# keep only the biggest connected piece plus anything drawn (draw all, route on the big one in the game)
node_id = {}
def nid(k):
    if k not in node_id: node_id[k] = len(node_id)
    return node_id[k]
out_edges = []
for cls, ka, kb, pts in edges:
    if ka == kb: continue
    # thin out the geometry (about 35 m tolerance), keep the two ends
    line = shapely.simplify(shapely.linestrings(pts), 0.12 if cls == 'local' else 0.08)
    p = np.asarray(line.coords)
    if len(p) < 2: continue
    a, b = nid(ka), nid(kb)
    p[0] = pts[0]; p[-1] = pts[-1]
    out_edges.append((a, b, 2 if cls == 'motorway' else (1 if cls == 'main' else 0), p))
nodes = np.zeros((len(node_id), 2))
for e in out_edges:                                      # node position = the end of an edge
    nodes[e[0]] = e[3][0]; nodes[e[1]] = e[3][-1]
log('nodes', len(nodes), 'edges', len(out_edges))

# pack: node coords and edge geometry, 1/20 of a game square
Q = 20
nx = np.round(nodes * Q).astype(int)
epack = []
tot_km = {0: 0.0, 1: 0.0, 2: 0.0}
for a, b, c, p in out_edges:
    q = np.round(p * Q).astype(int)
    q[0] = nx[a]; q[-1] = nx[b]
    d = np.diff(q, axis=0)
    epack.append([a, b, c, len(q) - 2] + [int(v) for v in d.ravel()])
    tot_km[c] += float(np.hypot(*(np.diff(p, axis=0) * gm).T).sum()) / 1000
log('km', {k: round(v) for k, v in tot_km.items()})
rg = {'q': Q, 'n': [int(v) for v in nx.ravel()], 'e': epack}

# main-road crossings of water squares become bridges (two or more samples inside a water square)
path = os.path.join(B.OUT, slug + '.game.json')
d = json.load(open(path))
tp = list(d['tp'])
wcnt = defaultdict(int)
for a, b, c, p in out_edges:
    if c == 0: continue                                  # neighbourhood streets never turn water into bridge
    for i in range(len(p) - 1):
        L = max(1, int(np.hypot(*(p[i + 1] - p[i])) / 0.2))
        for t in np.linspace(0, 1, L + 1):
            x, y = p[i] + (p[i + 1] - p[i]) * t
            xi, yi = int(x), int(y)
            if 0 <= xi < GW and 0 <= yi < GH and tp[yi * GW + xi] == 'w': wcnt[yi * GW + xi] += 1
nb = 0
for k, v in wcnt.items():
    if v >= 2: tp[k] = 'b'; nb += 1
d['tp'] = ''.join(tp); d['rg'] = rg
json.dump(d, open(path, 'w'), separators=(',', ':'))
log('extra bridge squares', nb, '| wrote', path, round(os.path.getsize(path) / 1000), 'KB')
