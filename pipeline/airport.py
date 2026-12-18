#!/usr/bin/env python3
"""Auckland Airport from an OpenStreetMap export -> the AIRPORT_DATA block used in index.html.

Usage:  python3 airport.py path/to/map.osm        (export the airport area from openstreetmap.org)
Output: ./out/airport.json  (paste it in index.html as `const AIRPORT_DATA = ...;`)

It keeps: runway outline and centre line, taxiways, aprons, terminals, hangars, other buildings inside the
airport fence, jet bridges, parking stands (with the way each plane faces) and the taxi routes from a few
stands to both runway ends. Coordinates are in the game's map units (1 unit = 462.5 m).
"""
import sys, os, math, json, heapq, random, collections
import xml.etree.ElementTree as ET
from pyproj import Transformer
from shapely.geometry import Polygon, Point, LineString
from shapely.ops import nearest_points

T = Transformer.from_crs(4326, 2193, always_xy=True)
def gxy(lat, lon):
    e, n = T.transform(lon, lat); return ((e - 1724000) / 462.5, (5937080 - n - 600) / 462.5)
def load(path='/mnt/user-data/uploads/4376dd19-map_2.osm'):
    r=ET.parse(path).getroot(); nodes={}; ways={}; rels={}
    for n in r.findall('node'): nodes[n.get('id')]=(float(n.get('lat')),float(n.get('lon')),{k.get('k'):k.get('v') for k in n.findall('tag')})
    for w in r.findall('way'): ways[w.get('id')]=([x.get('ref') for x in w.findall('nd')],{k.get('k'):k.get('v') for k in w.findall('tag')})
    for e in r.findall('relation'): rels[e.get('id')]=({k.get('k'):k.get('v') for k in e.findall('tag')},[(m.get('type'),m.get('ref'),m.get('role')) for m in e.findall('member')])
    return nodes,ways,rels
def wpts(ways,nodes,wid): return [gxy(nodes[n][0],nodes[n][1]) for n in ways[wid][0] if n in nodes]
def rings(ways,nodes,members,role):
    """assemble ways of a given role into closed rings"""
    segs=[list(ways[ref][0]) for t,ref,rl in members if t=='way' and rl==role and ref in ways]
    out=[]
    while segs:
        cur=segs.pop(0)
        changed=True
        while cur[0]!=cur[-1] and changed:
            changed=False
            for i,s in enumerate(segs):
                if s[0]==cur[-1]: cur+=s[1:]; segs.pop(i); changed=True; break
                if s[-1]==cur[-1]: cur+=s[::-1][1:]; segs.pop(i); changed=True; break
                if s[-1]==cur[0]: cur=s[:-1]+cur; segs.pop(i); changed=True; break
                if s[0]==cur[0]: cur=s[::-1][:-1]+cur; segs.pop(i); changed=True; break
        out.append([gxy(nodes[n][0],nodes[n][1]) for n in cur if n in nodes])
    return out

nodes, ways, rels = load(sys.argv[1])
def poly(ids): return [gxy(nodes[n][0], nodes[n][1]) for n in ids if n in nodes]
F = {'rw_area': [], 'twl': [], 'twa': [], 'apron': [], 'term': [], 'hang': [], 'park': [], 'jb': [], 'aerodrome': [], 'expansion': [], 'stopway': []}
for wid, (nd, tg) in ways.items():
    a = tg.get('aeroway')
    if a == 'runway' and tg.get('area') == 'yes': F['rw_area'].append(poly(nd))
    elif a == 'stopway': F['stopway'].append(poly(nd))
    elif a == 'taxiway': F['twl'].append((poly(nd), tg.get('ref'), tg.get('area')))
    elif a == 'apron': F['apron'].append((poly(nd), tg.get('ref')))
    elif a == 'terminal': F['term'].append((poly(nd), tg.get('name'), tg.get('building')))
    elif a == 'hangar': F['hang'].append((poly(nd), tg.get('name')))
    elif a == 'parking_position': F['park'].append((poly(nd), tg.get('ref'), tg.get('disused')))
    elif a == 'jet_bridge': F['jb'].append(poly(nd))
for i, (la, lo, tg) in nodes.items():
    if tg.get('aeroway') == 'parking_position': F['park'].append(([gxy(la, lo)], tg.get('ref'), None))
for rid, (tg, m) in rels.items():
    if tg.get('area:aeroway') == 'taxiway': F['twa'] += rings(ways, nodes, m, 'outer')
    if tg.get('aeroway') == 'terminal': F['term'] += [(r, tg.get('name'), 'rel') for r in rings(ways, nodes, m, 'outer')]
    if tg.get('aeroway') == 'aerodrome': F['aerodrome'] = rings(ways, nodes, m, 'outer')
    if tg.get('landuse') == 'construction' and 'airfield' in tg.get('name', ''): F['expansion'] = rings(ways, nodes, m, 'outer')

R3 = lambda v: round(v, 3)
def flat(pts): return [R3(c) for p in pts for c in p]
def simp(pts, tol=0.0016): return [tuple(p) for p in LineString(pts).simplify(tol).coords] if len(pts) > 2 else pts
out = {}
out['aero'] = flat(max(F['aerodrome'], key=len)); out['exp'] = flat(max(F['expansion'], key=len))
out['rwy'] = [flat(p) for p in F['rw_area']]; out['stop'] = [flat(p) for p in F['stopway']]
out['tw'] = [flat(simp(p)) for p, ref, a in F['twl'] if len(p) > 1 and a != 'yes']
out['twa'] = [flat(r) for r in F['twa']]; out['ap'] = [flat(p) for p, ref in F['apron']]
out['term'] = [{'p': flat(p), 'n': n or ''} for p, n, b in F['term']]
out['hang'] = [flat(p) for p, n in F['hang']]; out['jb'] = [flat(p) for p in F['jb']]
aero = Polygon(max(F['aerodrome'], key=len)).buffer(0); bl = []
for wid, (nd, tg) in ways.items():                                   # other buildings inside the fence
    if 'building' not in tg or tg.get('aeroway') in ('terminal', 'hangar'): continue
    pts = poly(nd)
    if len(pts) >= 4 and Polygon(pts).is_valid and aero.contains(Polygon(pts).representative_point()): bl.append(flat(pts))
out['bld'] = bl
# main runway centre line (OSM way with ref 05R/23L and a length tag)
RW = next(i for i, (nd, tg) in ways.items() if tg.get('aeroway') == 'runway' and tg.get('width') == '45' and tg.get('ref') == '05R/23L')
rwn = ways[RW][0]; rwp = [gxy(*nodes[n][:2]) for n in rwn]; out['rwl'] = flat(rwp)
ang = math.atan2(rwp[-1][1] - rwp[0][1], rwp[-1][0] - rwp[0][0])
# planned runway (2,525 m): not mapped as a runway, so it is placed parallel to the main one where it fits best inside the airfield expansion area
exp = Polygon(max(F['expansion'], key=len)); L = 2525 / 462.5; best = None; minx, miny, maxx, maxy = exp.bounds
xx = minx
while xx <= maxx:
    yy = miny
    while yy <= maxy:
        seg = LineString([(xx - L / 2 * math.cos(ang), yy - L / 2 * math.sin(ang)), (xx + L / 2 * math.cos(ang), yy + L / 2 * math.sin(ang))])
        ins = seg.intersection(exp).length / seg.length
        if best is None or ins > best[0] + 1e-9: best = (ins, xx, yy)
        yy += 0.05
    xx += 0.05
out['plan'] = [R3(best[1] - L / 2 * math.cos(ang)), R3(best[2] - L / 2 * math.sin(ang)), R3(best[1] + L / 2 * math.cos(ang)), R3(best[2] + L / 2 * math.sin(ang))]
# stands: end of each lead-in line, facing along it; point stands face the nearest terminal
termpolys = [(Polygon(p), n) for p, n, b in F['term'] if len(p) > 2]
def zone(x, y):                                                      # 0 international, 1 domestic, 2 business jets, 3 elsewhere
    b = (1e9, 3)
    for pl, n in termpolys:
        d = pl.distance(Point(x, y)) * 462.5; z = 0 if 'International' in n else 1 if 'Domestic' in n else 2 if ('Jet' in n or 'Corporate' in n) else 3
        if d < b[0]: b = (d, z)
    return b[1] if b[0] < 350 else 3
cands = []
for p, ref, dis in F['park']:
    if dis: continue
    if len(p) >= 2:
        dx = p[-1][0] - p[-2][0]; dy = p[-1][1] - p[-2][1]
        if math.hypot(dx, dy) < 1e-6 and len(p) > 2: dx = p[-2][0] - p[-3][0]; dy = p[-2][1] - p[-3][1]
        cands.append((0, p[-1][0], p[-1][1], math.atan2(dy, dx), ref))
    else:
        pt = Point(*p[0]); bt = min(((pl.distance(pt), pl) for pl, n in termpolys), key=lambda t: t[0], default=None)
        h = ang + math.pi / 2
        if bt and bt[0] * 462.5 < 400: q = nearest_points(pt, bt[1])[1]; h = math.atan2(q.y - p[0][1], q.x - p[0][0])
        cands.append((1, p[0][0], p[0][1], h, ref))
cands.sort(key=lambda c: c[0]); stands = []
for t, x, y, h, ref in cands:
    if all(math.hypot(x - s['x'], y - s['y']) > 0.075 for s in stands) and not any(pl.contains(Point(x, y)) for pl, n in termpolys): stands.append({'x': x, 'y': y, 'h': h, 'z': zone(x, y)})
# taxi routes over the taxiway / lead-in graph (never along the runway itself)
adj = collections.defaultdict(list)
def addway(nd):
    for a, b in zip(nd, nd[1:]):
        if a in nodes and b in nodes:
            pa = gxy(*nodes[a][:2]); pb = gxy(*nodes[b][:2]); d = math.hypot(pa[0] - pb[0], pa[1] - pb[1]) * 462.5
            adj[a].append((b, d)); adj[b].append((a, d))
for wid, (nd, tg) in ways.items():
    a = tg.get('aeroway')
    if (a == 'taxiway' and tg.get('area') != 'yes') or (a == 'parking_position' and len(nd) >= 2) or wid == RW: addway(nd)
rwset = set(rwn)
def dijk(src):
    dist = {src: 0}; prev = {}; pq = [(0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist[u]: continue
        for v, w in adj[u]:
            if u in rwset and v in rwset: continue
            if d + w < dist.get(v, 1e18): dist[v] = d + w; prev[v] = u; heapq.heappush(pq, (d + w, v))
    return dist, prev
def path(prev, dst):
    p = [dst]
    while p[-1] in prev: p.append(prev[p[-1]])
    return p[::-1]
def near(x, y, maxd=0.06):
    b = min(((math.hypot(gxy(*nodes[n][:2])[0] - x, gxy(*nodes[n][:2])[1] - y), n) for n in adj), default=None)
    return b[1] if b and b[0] <= maxd else None
# runway entries (second node from each end) and exits (first junction at least 1.5 km from the arrival end); node indexes are for the Auckland export
E05, E23, X05, X23 = rwn[1], rwn[len(rwn) - 2], rwn[4], rwn[5]
D = {k: dijk(v) for k, v in {'d05': E05, 'd23': E23, 'a05': X05, 'a23': X23}.items()}
for s in stands: s['n'] = near(s['x'], s['y'])
usable = [i for i, s in enumerate(stands) if s['n'] and s['z'] in (0, 1, 3) and all(s['n'] in D[k][0] for k in D)]
random.seed(7); random.shuffle(usable); routes = []
for i in usable[:28]:
    s = stands[i]; r = {'s': i}
    for k in ('d05', 'd23'): r[k] = flat(simp([gxy(*nodes[n][:2]) for n in path(D[k][1], s['n'])[::-1]]))
    for k in ('a05', 'a23'): r[k] = flat(simp([gxy(*nodes[n][:2]) for n in path(D[k][1], s['n'])]))
    routes.append(r)
out['st'] = [[R3(s['x']), R3(s['y']), R3(s['h']), s['z']] for s in stands]; out['rt'] = routes
os.makedirs('out', exist_ok=True); json.dump(out, open('out/airport.json', 'w'), separators=(',', ':'))
print('stands', len(stands), 'routes', len(routes), 'bytes', os.path.getsize('out/airport.json'))
