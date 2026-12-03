#!/usr/bin/env python3
"""Turn real map data (OSM roads/places, LINZ buildings, LINZ elevation) into one
compact game-map file for a city, plus a preview picture.

Usage:  python3 build_city.py auckland
Outputs (in ./out): <slug>.json, <slug>_preview.png
"""
import glob, json, os, sys, time
import numpy as np
import geopandas as gpd
import pyogrio
import rasterio
from rasterio.merge import merge
from pyproj import Transformer
from shapely import box as sbox
import shapely

D = '/mnt/user-data/uploads/data:auckland/'
CITIES = {
    'auckland': dict(
        name='Auckland', slug='auckland',
        x0=1724000, y1=5937080, cell=200, w=296, h=237,        # NZTM 2000 (EPSG:2193), metres
        dem=[D + t + '.tif' for t in ('EK', 'EL', 'FK', 'FL')],
        osm=D + 'planet_173.896_-36.558_38ec0944.osm.pbf',
        buildings=D + 'nz-building-outlines.gpkg',
        pop_total=1656486,                                   # only used if no census files are given
        census=(D + 'statsnz-2023-census-totals-by-topic-for-individuals-by-statistical-a-CSV/2023-census-totals-by-topic-for-individuals-by-statistical-a.csv',
                D + 'statsnz-statistical-area-1-2023-generalised-SHP (1)/statistical-area-1-2023-generalised.shp'),
        game=dict(gw=128, gh=88, row0=3), cbd_day_pop=157500,                    # the game's grid, and which real row it starts at
    ),
}

ROAD_CLASS = {
    'motorway': 'motorway', 'motorway_link': 'motorway', 'trunk': 'motorway', 'trunk_link': 'motorway',
    'primary': 'main', 'primary_link': 'main', 'secondary': 'main', 'secondary_link': 'main',
    'tertiary': 'main', 'tertiary_link': 'main',
    'residential': 'local', 'unclassified': 'local', 'living_street': 'local',
}

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out')
os.makedirs(OUT, exist_ok=True)


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def game_layer(C, W, H, land, elev, n_house, n_large, a_large, pop, motorways, pois, slug, pop_total):
    """Squash the 200 m map onto the game's grid and label every game cell with a type."""
    G = C['game']; GW, GH, row0 = G['gw'], G['gh'], G['row0']
    s = W / GW                                     # real cells per game cell (2.3125 -> 462.5 m)
    rows, cols = np.mgrid[0:H, 0:W]
    gx = np.floor(cols / s).astype(int)
    gy = np.floor((rows - row0) / s).astype(int)
    ok = (gy >= 0) & (gy < GH) & (gx < GW)
    idx = (gy * GW + gx)[ok]

    def agg(a):
        return np.bincount(idx, weights=a[ok], minlength=GW * GH).reshape(GH, GW)

    cnt = agg(np.ones((H, W)))
    landn = agg(land.astype(float))
    landfrac = landn / np.maximum(cnt, 1)
    emean = agg(np.where(land, elev, 0.0)) / np.maximum(landn, 1)
    hs, lg, la, pp = agg(n_house), agg(n_large), agg(a_large), agg(pop)
    isl = landfrac >= 0.5
    np.save(os.path.join(OUT, slug + '_lg.npy'), lg); np.save(os.path.join(OUT, slug + '_la.npy'), la); np.save(os.path.join(OUT, slug + '_hs.npy'), hs)

    sky = pois['skytower']
    skyg = [sky[0] / s, (sky[1] - row0) / s] if sky else None
    yy, xx = np.mgrid[0:GH, 0:GW]
    dsky = np.hypot(xx + 0.5 - skyg[0], yy + 0.5 - skyg[1]) if skyg else np.full((GH, GW), 99.0)

    T = np.full((GH, GW), 'l', dtype='<U1')
    T[~isl] = 'w'
    built = isl & (hs + lg >= 3)
    T[isl & (emean >= 120) & (hs < 30)] = 'm'                      # high, empty ground: bush and volcano
    T[isl & (hs >= 20)] = 'r'                                      # suburbs
    T[isl & (lg >= 10) & (lg > 0.25 * (hs + 1))] = 'i'             # many big buildings, few houses
    # the city centre: dense tall-building ground within about 2 km of the Sky Tower
    T[built & (dsky <= 2.6)] = 'c'
    T[isl & (dsky <= 4.6) & (lg >= 18) & (la >= 20000)] = 'c'
    # ports: built ground next to the water, close to a port on the map
    for p in pois['ports']:
        px, py = p['p'][0] / s, (p['p'][1] - row0) / s
        for y in range(max(0, int(py) - 2), min(GH, int(py) + 3)):
            for x in range(max(0, int(px) - 2), min(GW, int(px) + 3)):
                if np.hypot(x + 0.5 - px, y + 0.5 - py) > 1.5 or not isl[y, x] or T[y, x] in 'wm':
                    continue
                wet = any(0 <= y + dy < GH and 0 <= x + dx < GW and not isl[y + dy, x + dx] for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                if wet and T[y, x] != 'c':
                    T[y, x] = 'o'
    # motorways: every game cell a motorway line passes through (over water = bridge)
    hw = np.zeros((GH, GW), bool)
    for pl in motorways:
        px = pl[:, 0] / s; py = (pl[:, 1] - row0) / s
        for i in range(len(px) - 1):
            L = max(1, int(np.hypot(px[i + 1] - px[i], py[i + 1] - py[i]) / 0.3))
            for t in np.linspace(0, 1, L + 1):
                x = int(px[i] + (px[i + 1] - px[i]) * t); y = int(py[i] + (py[i + 1] - py[i]) * t)
                if 0 <= x < GW and 0 <= y < GH:
                    hw[y, x] = True
    T[hw & (T == 'w')] = 'b'
    T[hw & (T == 'l')] = 'h'                                       # motorways only turn open land into road squares; through suburbs and the centre the square keeps its type

    DAY = C.get('cbd_day_pop')
    if DAY and (T == 'c').any():
        cb = (T == 'c'); night = pp[cb].sum()
        w = la[cb] / la[cb].sum()
        rest = pp[~cb].sum(); scale = (pop_total - DAY) / rest
        pp = pp * scale
        pp[cb] = DAY * w
        log('daytime: city centre', int(night), '->', int(pp[cb].sum()), '| rest scaled', round(scale, 3), '| centre squares', int(cb.sum()))
    out = {
        'gw': GW, 'gh': GH, 'cell_m': C['cell'] * s,
        'tp': ''.join(T.ravel()),
        'el': [int(round(v)) for v in emean.ravel()],
        'hs': [int(v) for v in hs.ravel()],
        'pp': [int(round(v)) for v in pp.ravel()],
        'sky': [int(skyg[0]), int(skyg[1])] if skyg else None,
        'houses_total': int(hs[T == 'r'].sum()),
        'pop_total': int(pop_total),
        'daytime': ('Daytime attack: about %s people work in the city centre (Auckland Council, 2023).' % format(DAY, ',')) if DAY else None,
        'credits': ['Map data \u00a9 OpenStreetMap contributors', 'Buildings and elevation: LINZ Data Service, CC BY 4.0'] + (['People numbers: Stats NZ, 2023 Census, CC BY 4.0'] if C.get('census') else []),
    }
    path = os.path.join(OUT, slug + '.game.json')
    with open(path, 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    log('game layer', path, round(os.path.getsize(path) / 1000), 'KB;', {k: int((T == k).sum()) for k in 'wlmhbcior'})

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    cols_ = {'w': '#9fc7e6', 'l': '#9bb97a', 'm': '#6b6b52', 'h': '#d9531e', 'b': '#7a3b1b', 'c': '#3a3f4b', 'i': '#8a8f98', 'o': '#00695c', 'r': '#4f8a4b'}
    keys = list(cols_)
    cm = ListedColormap([cols_[k] for k in keys])
    img = np.vectorize(keys.index)(T)
    fig, ax = plt.subplots(figsize=(12.8, 8.8), dpi=100)
    ax.imshow(img, cmap=cm, vmin=0, vmax=len(keys) - 1, interpolation='nearest')
    if skyg:
        ax.plot(skyg[0], skyg[1], marker='*', color='#fff', ms=14, mec='black')
    ax.set_xticks([]); ax.set_yticks([])
    handles = [plt.Rectangle((0, 0), 1, 1, color=cols_[k]) for k in keys]
    names = {'w': 'water', 'l': 'open land', 'm': 'bush / hills', 'h': 'motorway', 'b': 'bridge', 'c': 'city centre', 'i': 'industrial', 'o': 'port', 'r': 'suburbs'}
    ax.legend(handles, [names[k] for k in keys], loc='lower left', ncol=3, fontsize=11, framealpha=0.9)
    ax.set_title('Game grid %dx%d, one square = %d m' % (GW, GH, round(C['cell'] * s)))
    plt.tight_layout(); plt.savefig(os.path.join(OUT, slug + '_game_preview.png'))


def main(slug):
    C = CITIES[slug]
    X0, Y1, CELL, W, H = C['x0'], C['y1'], C['cell'], C['w'], C['h']
    X1, Y0 = X0 + W * CELL, Y1 - H * CELL
    to_nz = Transformer.from_crs(4326, 2193, always_xy=True)
    to_ll = Transformer.from_crs(2193, 4326, always_xy=True)
    lo0, la0 = to_ll.transform(X0, Y0)
    lo1, la1 = to_ll.transform(X1, Y1)
    # bbox in lon/lat covering the whole box (use all four corners)
    cs = [to_ll.transform(x, y) for x in (X0, X1) for y in (Y0, Y1)]
    ll_bbox = (min(c[0] for c in cs), min(c[1] for c in cs), max(c[0] for c in cs), max(c[1] for c in cs))
    log('grid', W, 'x', H, 'cells of', CELL, 'm  box km', (X1 - X0) / 1000, 'x', (Y1 - Y0) / 1000)

    # ---------- 1. elevation + land/water -------------------------------------------------
    srcs = [rasterio.open(p) for p in C['dem']]
    arr, tr = merge(srcs, nodata=-32767)
    a = arr[0]
    px = abs(tr.a)                                  # 8 m
    k = int(round(CELL / px))                       # pixels per cell edge
    assert abs(tr.c - X0) < 1 and abs(tr.f - Y1) < 1, (tr.c, tr.f)
    need_h, need_w = H * k, W * k
    full = np.full((need_h, need_w), -32767, dtype=np.float32)
    hh, ww = min(need_h, a.shape[0]), min(need_w, a.shape[1])
    full[:hh, :ww] = a[:hh, :ww]
    valid = full != -32767
    v4 = valid.reshape(H, k, W, k)
    f4 = np.where(valid, full, 0).reshape(H, k, W, k)
    vcount = v4.sum(axis=(1, 3))
    vsum = f4.sum(axis=(1, 3))
    landfrac = vcount / float(k * k)
    land = landfrac >= 0.5
    elev = np.where(vcount > 0, vsum / np.maximum(vcount, 1), 0.0)
    hmax = np.where(valid, full, -1e9).reshape(H, k, W, k).max(axis=(1, 3))
    hmax = np.where(vcount > 0, hmax, 0.0)
    del arr, a, full, valid, v4, f4
    log('land cells', int(land.sum()), 'of', W * H, ' max elev', round(float(elev.max())), 'm')

    # ---------- 2. buildings --------------------------------------------------------------
    b = pyogrio.read_dataframe(C['buildings'], bbox=(X0, Y0, X1, Y1), columns=['use'])
    log('buildings in box', len(b))
    cen = b.geometry.centroid
    area = b.geometry.area.values
    cx, cy = cen.x.values, cen.y.values
    col = np.floor((cx - X0) / CELL).astype(int)
    row = np.floor((Y1 - cy) / CELL).astype(int)
    ok = (col >= 0) & (col < W) & (row >= 0) & (row < H)
    col, row, area, use = col[ok], row[ok], area[ok], b['use'].values[ok]
    idx = row * W + col
    cls_small = area < 40                              # sheds, garages
    cls_large = area >= 400                            # commercial, industrial, apartment blocks
    cls_house = ~cls_small & ~cls_large                # house-sized

    def cellsum(mask, weights=None):
        return np.bincount(idx[mask], weights=None if weights is None else weights[mask], minlength=W * H).reshape(H, W)

    n_house, n_small, n_large = cellsum(cls_house), cellsum(cls_small), cellsum(cls_large)
    a_house, a_large = cellsum(cls_house, area), cellsum(cls_large, area)
    n_school = cellsum(use == 'School')
    n_hosp = cellsum(use == 'Hospital')
    log('house-sized', int(n_house.sum()), 'small', int(n_small.sum()), 'large', int(n_large.sum()))

    # ---------- 3. population estimate (placeholder until census) -------------------------
    weight = a_house + 0.25 * a_large
    weight = np.where(land, weight, 0.0)
    pop = C['pop_total'] * weight / weight.sum()
    census_note = None
    if C.get('census'):
        import pandas as pd
        cen_df = pd.read_csv(C['census'][0], usecols=['SA12023_V1_00', 'VAR_1_3'], dtype={'SA12023_V1_00': str})
        cen_df['VAR_1_3'] = pd.to_numeric(cen_df['VAR_1_3'], errors='coerce').fillna(0).clip(lower=0)   # 2023 usual resident population
        sa = gpd.read_file(C['census'][1]).to_crs(2193)
        sa['code'] = sa['SA12023_V1'].astype(str)
        sa = sa.merge(cen_df, left_on='code', right_on='SA12023_V1_00', how='left')
        sa['VAR_1_3'] = sa['VAR_1_3'].fillna(0)
        bx = sbox(X0, Y0, X1, Y1)
        sa = sa[sa.intersects(bx)].reset_index(drop=True)
        frac = (sa.geometry.intersection(bx).area / sa.geometry.area).clip(0, 1)      # areas that stick out of the map count only for the part inside
        sa['pop_in'] = sa['VAR_1_3'] * frac
        wb = np.where(cls_house, area, np.where(cls_large, 0.25 * area, 0.0))        # who lives where: house footprints, a quarter weight for big blocks
        pts = gpd.GeoDataFrame({'wb': wb, 'idx': idx}, geometry=shapely.points(cx[ok], cy[ok]), crs=2193)
        j = gpd.sjoin(pts, sa[['geometry']], predicate='within', how='left')
        j = j[~j.index.duplicated(keep='first')]
        sid = j['index_right'].values
        has = ~np.isnan(sid)
        sid_i = np.where(has, sid, 0).astype(int)
        wsum = np.bincount(sid_i[has], weights=wb[has], minlength=len(sa))
        per_b = np.where(has & (wsum[sid_i] > 0), sa['pop_in'].values[sid_i] * wb / np.maximum(wsum[sid_i], 1e-9), 0.0)
        pop_c = np.bincount(idx, weights=per_b, minlength=W * H).reshape(H, W)
        got = pop_c.sum()
        # areas with people but no buildings in them: put them on the cell of the polygon's middle point
        miss = sa[(wsum == 0) & (sa['pop_in'] > 0)]
        for _, r in miss.iterrows():
            p = r.geometry.representative_point()
            c_, r_ = int((p.x - X0) // CELL), int((Y1 - p.y) // CELL)
            if 0 <= c_ < W and 0 <= r_ < H:
                pop_c[r_, c_] += r['pop_in']
        lost = np.where(land, 0.0, pop_c).sum()
        pop = np.where(land, pop_c, 0.0)
        log('census: %d SA1 areas touch the map; people counted %d (%d on non-land cells dropped; %d areas had no buildings, %d people)' % (
            len(sa), pop.sum(), lost, len(miss), miss['pop_in'].sum()))
        C['pop_total'] = int(round(pop.sum()))
        census_note = 'Stats NZ 2023 Census usual resident population by SA1, spread over buildings by footprint.'

    # ---------- 4. roads ------------------------------------------------------------------
    ln = pyogrio.read_dataframe(C['osm'], layer='lines', bbox=ll_bbox, where="highway IS NOT NULL",
                                columns=['highway'])
    ln = ln[ln['highway'].isin(ROAD_CLASS)].copy()
    ln['cls'] = ln['highway'].map(ROAD_CLASS)
    ln = ln.to_crs(2193)
    ln['geometry'] = shapely.clip_by_rect(ln.geometry.values, X0, Y0, X1, Y1)
    ln = ln[~ln.geometry.is_empty]
    ln['geometry'] = ln.geometry.simplify(12)
    roads = {}
    road_km = {}
    lines_for_plot = {}
    for cls in ('motorway', 'main', 'local'):
        geoms = []
        for g in ln.loc[ln['cls'] == cls, 'geometry']:
            if g is None or g.is_empty:
                continue
            if g.geom_type == 'LineString':
                geoms.append(g)
            elif g.geom_type == 'MultiLineString':
                geoms.extend(g.geoms)
        geoms = [g for g in geoms if g.length >= (30 if cls == 'local' else 10)]
        lens, flat = [], []
        plot = []
        total = 0.0
        for g in geoms:
            c = np.asarray(g.coords)
            qx = np.round((c[:, 0] - X0) / 10).astype(int)
            qy = np.round((Y1 - c[:, 1]) / 10).astype(int)
            lens.append(len(c))
            flat.append(int(qx[0])); flat.append(int(qy[0]))
            dx, dy = np.diff(qx), np.diff(qy)
            for i in range(len(dx)):
                flat.append(int(dx[i])); flat.append(int(dy[i]))
            plot.append(np.column_stack([(c[:, 0] - X0) / CELL, (Y1 - c[:, 1]) / CELL]))
            total += g.length
        roads[cls] = {'n': lens, 'p': flat}
        road_km[cls] = round(total / 1000, 1)
        lines_for_plot[cls] = plot
        log('roads', cls, len(geoms), 'lines', road_km[cls], 'km')

    # ---------- 5. key places -------------------------------------------------------------
    def to_grid(x, y):
        return [round((x - X0) / CELL, 2), round((Y1 - y) / CELL, 2)]

    pois = {'skytower': None, 'hospitals': [], 'airports': [], 'ports': [], 'power': [], 'stadiums': []}
    pt = pyogrio.read_dataframe(C['osm'], layer='points', bbox=ll_bbox, where="name LIKE '%Sky Tower%'",
                                columns=['name'])
    if len(pt):
        x, y = to_nz.transform(pt.geometry.x.iloc[0], pt.geometry.y.iloc[0])
        pois['skytower'] = to_grid(x, y)
    mp = pyogrio.read_dataframe(
        C['osm'], layer='multipolygons', bbox=ll_bbox,
        where=("amenity='hospital' OR aeroway='aerodrome' OR leisure='stadium' "
               "OR other_tags LIKE '%\"power\"=>\"plant\"%' OR other_tags LIKE '%\"landuse\"=>\"port\"%' "
               "OR other_tags LIKE '%\"industrial\"=>\"port\"%'"),
        columns=['name', 'amenity', 'aeroway', 'leisure', 'other_tags'])
    mp = mp.to_crs(2193)
    mp['area'] = mp.geometry.area
    mp['cxm'], mp['cym'] = mp.geometry.centroid.x, mp.geometry.centroid.y
    mp = mp[(mp['cxm'] >= X0) & (mp['cxm'] < X1) & (mp['cym'] > Y0) & (mp['cym'] <= Y1)]

    def add(kind, sub):
        sub = sub.sort_values('area', ascending=False)
        seen = set()
        for _, r in sub.iterrows():
            nm = r['name'] if isinstance(r['name'], str) else ''
            if nm and nm in seen:
                continue
            seen.add(nm)
            pois[kind].append({'n': nm, 'p': to_grid(r['cxm'], r['cym'])})

    tags = mp['other_tags'].fillna('')
    add('hospitals', mp[mp.amenity == 'hospital'])
    add('airports', mp[mp.aeroway == 'aerodrome'])
    add('stadiums', mp[mp.leisure == 'stadium'])
    add('power', mp[tags.str.contains('"power"=>"plant"')])
    add('ports', mp[tags.str.contains('"landuse"=>"port"') | tags.str.contains('"industrial"=>"port"')])
    log('places', {k: (len(v) if isinstance(v, list) else v) for k, v in pois.items()})

    # ---------- 6. write the file ---------------------------------------------------------
    def flat_i(m):
        return [int(v) for v in np.rint(m).astype(int).ravel()]

    out = {
        'meta': {
            'name': C['name'], 'crs': 'EPSG:2193', 'x0': X0, 'y1': Y1, 'cell': CELL, 'w': W, 'h': H,
            'road_unit_m': 10,
            'pop_total_assumed': C['pop_total'],
            'notes': census_note or 'pop is a placeholder: the Auckland census total spread over buildings by footprint.',
            'credits': [
                '© OpenStreetMap contributors (ODbL)',
                'Sourced from the LINZ Data Service and licensed for reuse under CC BY 4.0',
            ],
        },
        'land': flat_i(land),
        'elev': flat_i(elev),
        'hmax': flat_i(hmax),
        'houses': flat_i(n_house), 'small': flat_i(n_small), 'large': flat_i(n_large),
        'area': flat_i((a_house + a_large) / 10),                 # footprint m2 / 10
        'pop': flat_i(pop),
        'schools': flat_i(n_school), 'hospital_bldgs': flat_i(n_hosp),
        'roads': roads,
        'pois': pois,
    }
    path = os.path.join(OUT, slug + '.json')
    with open(path, 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    size = os.path.getsize(path)
    log('wrote', path, round(size / 1e6, 2), 'MB')

    # ---------- 7. preview picture --------------------------------------------------------
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.colors import LightSource, ListedColormap
    fig, axs = plt.subplots(1, 2, figsize=(24, 9.6), dpi=100)
    ext = (0, W, H, 0)
    # panel 1: terrain + roads + places
    ax = axs[0]
    water = np.zeros((H, W, 3)); water[:] = (0.62, 0.78, 0.9)
    ls = LightSource(azdeg=315, altdeg=40)
    e2 = np.where(land, elev, 0)
    rgb = ls.shade(e2, cmap=plt.get_cmap('YlGn_r'), vert_exag=6, dx=CELL, dy=CELL, blend_mode='overlay',
                   vmin=0, vmax=250)[:, :, :3]
    img = np.where(land[:, :, None], rgb, water)
    ax.imshow(img, extent=ext, interpolation='nearest')
    ax.add_collection(LineCollection(lines_for_plot['local'], colors='#ffffff', linewidths=0.25, alpha=0.9))
    ax.add_collection(LineCollection(lines_for_plot['main'], colors='#8a8a8a', linewidths=0.6))
    ax.add_collection(LineCollection(lines_for_plot['motorway'], colors='#d9531e', linewidths=1.6))
    if pois['skytower']:
        ax.plot(*pois['skytower'], marker='*', color='#7b1fa2', ms=18, mec='white')
    for kind, colr, mk in (('hospitals', '#c62828', 'P'), ('airports', '#1565c0', '^'), ('ports', '#00695c', 's'),
                           ('power', '#f9a825', 'D'), ('stadiums', '#6a1b9a', 'o')):
        for p in pois[kind]:
            ax.plot(*p['p'], marker=mk, color=colr, ms=7, mec='white', mew=0.6)
    ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.set_title('%s: land, hills, roads, key places' % C['name'], fontsize=16)
    ax.set_xticks([]); ax.set_yticks([])
    # panel 2: building density (houses + large per cell)
    ax = axs[1]
    dens = np.where(land, n_house + n_large, np.nan)
    ax.imshow(water, extent=ext)
    im = ax.imshow(np.where(land, 0.0, np.nan), extent=ext, cmap=ListedColormap(['#eeeeee']), vmin=0, vmax=1)
    im = ax.imshow(dens, extent=ext, cmap='magma_r', vmin=0, vmax=np.nanpercentile(dens, 99), interpolation='nearest')
    ax.add_collection(LineCollection(lines_for_plot['motorway'], colors='#1b5e20', linewidths=0.8, alpha=0.7))
    ax.set_xlim(0, W); ax.set_ylim(H, 0)
    ax.set_title('Buildings per 200 m cell (darker = more)', fontsize=16)
    ax.set_xticks([]); ax.set_yticks([])
    plt.colorbar(im, ax=ax, fraction=0.035, pad=0.01)
    plt.tight_layout()
    pp = os.path.join(OUT, slug + '_preview.png')
    plt.savefig(pp)
    log('preview', pp)

    # ---------- 8. the game's own (coarser) grid ------------------------------------------
    if C.get('game'):
        game_layer(C, W, H, land, elev, n_house, n_large, a_large, pop, lines_for_plot['motorway'], pois, slug, pop_total=C['pop_total'])

    # ---------- summary -------------------------------------------------------------------
    print('\n==== SUMMARY', C['name'], '====')
    print('box km: %.1f x %.1f   land cells: %d (%.0f km2 land)' % ((X1 - X0) / 1000, (Y1 - Y0) / 1000,
          land.sum(), land.sum() * (CELL / 1000) ** 2))
    print('buildings: house-sized %d, small(<40m2) %d, large(>=400m2) %d' % (n_house.sum(), n_small.sum(), n_large.sum()))
    print('roads km:', road_km)
    print('densest cell: %d house-sized buildings' % n_house.max())
    print('pop (placeholder): %d   max per cell %d' % (pop.sum(), pop.max()))
    print('file: %.2f MB' % (size / 1e6))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'auckland')
