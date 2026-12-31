"""Trace the Kapuvari "37 Americas" reference-map borders as a comparison overlay.

Method: georeference img/1794267697967.jpeg via its labeled city dots
(seed positions refined to nearby round dark blobs, i.e. the dots not label
text), fit a thin-plate-spline lon/lat->pixel interpolator, sample each
region's fill color at an interior seed point, classify every image pixel to
its nearest region color, then rasterize each county polygon into pixel space
and take the modal region class. Ambiguous counties (near-identical palette
colors) resolve by rules or nearest seed; thin/compact regions (Chesapeake,
NYC Metro, South Florida) use proximity fallbacks; stragglers fill from
touching neighbors. Dissolves counties by region and writes
site/data/regions.geojson (+ data/processed/conus/county_regions.csv).

The result is an APPROXIMATE visual trace for comparison only — it is not the
original county-region dataset (see docs/research_design.md).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "img/1794267697967.jpeg"
OUT = ROOT / "site/data/regions.geojson"
OUT_LBL = ROOT / "site/data/regions-labels.geojson"

# (region_name, seed_pixel_x, seed_pixel_y) — interior points, estimated from the
# 1024x910 preview scaled to the native 1280x1137 image.
REGION_SEEDS = [
    ("Cascadia",          187, 350), ("Columbia Plateau", 250, 437),
    ("Rocky Mountains",   400, 388), ("Northern Great Plains", 550, 475),
    ("Northwoods",        800, 425), ("Upper Midwest",    712, 487),
    ("Great Lakes",       900, 512), ("New England",     1150, 425),
    ("Upstate NY",       1062, 487), ("NYC Metro",       1120, 510),
    ("Mid-Atlantic",     1115, 570), ("Chesapeake",      1095, 610),
    ("Upper Appalachia", 1037, 550), ("Ohio River Valley", 875, 588),
    ("Lower Midwest",     775, 600), ("Great Basin",      262, 575),
    ("Norcal",            150, 512), ("Bay Area",         135, 625),
    ("Central Valley",    190, 620), ("Socal",            250, 690),
    ("Southwest",         350, 738), ("Southern Great Plains", 575, 700),
    ("Texas Heartland",   662, 812), ("Rio Grande",       600, 930),
    ("The Ozarks",        720, 690), ("Upland South",     888, 665),
    ("Lower Appalachia", 1000, 625), ("Mid-Atlantic South", 1062, 700),
    ("Deep South",        790, 760), ("Gulf Coast",       900, 840),
    ("Cajun/Acadiana",    750, 860), ("Lowcountry",      1030, 763),
    ("Central Florida",  1030, 900), ("South Florida",   1060, 950),
]

# (city, lon, lat, seed_x, seed_y) — dot locations estimated from the preview;
# refined to the nearest dark blob centroid before fitting.
CITIES = [
    ("Seattle", -122.33, 47.60, 197, 322), ("Portland", -122.68, 45.52, 175, 374),
    ("Billings", -108.50, 45.78, 446, 420), ("Boise", -116.20, 43.61, 286, 456),
    ("Salt Lake City", -111.89, 40.76, 354, 550), ("Las Vegas", -115.14, 36.17, 274, 678),
    ("Phoenix", -112.07, 33.45, 333, 746), ("Denver", -104.99, 39.74, 496, 606),
    ("Albuquerque", -106.65, 35.08, 461, 720), ("Omaha", -95.93, 41.26, 696, 559),
    ("Minneapolis", -93.27, 44.98, 750, 465), ("Chicago", -87.63, 41.88, 832, 547),
    ("Detroit", -83.05, 42.33, 959, 517), ("St. Louis", -90.20, 38.63, 831, 626),
    ("Kansas City", -94.58, 39.10, 722, 627), ("Indianapolis", -86.16, 39.77, 889, 607),
    ("Pittsburgh", -79.98, 40.44, 980, 564), ("Philadelphia", -75.17, 39.95, 1072, 550),
    ("New York", -74.01, 40.71, 1096, 534), ("Boston", -71.06, 42.36, 1181, 475),
    ("Washington", -77.04, 38.90, 1046, 589), ("Charlotte", -80.84, 35.23, 1024, 699),
    ("Nashville", -86.78, 36.16, 900, 697), ("Atlanta", -84.39, 33.75, 959, 767),
    ("Memphis", -90.05, 35.15, 827, 735), ("New Orleans", -90.07, 29.95, 846, 876),
    ("Houston", -95.37, 29.76, 700, 884), ("Dallas", -96.80, 32.78, 672, 796),
    ("San Antonio", -98.49, 29.42, 582, 891), ("Oklahoma City", -97.52, 35.47, 660, 724),
    ("San Francisco", -122.42, 37.77, 122, 584), ("Los Angeles", -118.24, 34.05, 183, 707),
    ("San Diego", -117.16, 32.72, 200, 748), ("Orlando", -81.38, 28.54, 1011, 884),
    ("Miami", -80.19, 25.76, 1047, 956),
]


def dark_blob_centroid(px, x0, y0, r=18):
    """Centroid of the dark connected component nearest (x0,y0) — the city dot.
    Component-based so nearby label text does not pull the estimate."""
    from scipy import ndimage
    x0, y0 = int(x0), int(y0)
    y1, y2 = max(0, y0-r), y0+r+1
    x1, x2 = max(0, x0-r), x0+r+1
    w = px[y1:y2, x1:x2].astype(float).mean(2)
    mask = w < 125
    if not mask.any():
        return float(x0), float(y0)
    lab, n = ndimage.label(mask, structure=np.ones((3, 3)))
    ys, xs = np.where(mask)
    near = (xs + x1 - x0) ** 2 + (ys + y1 - y0) ** 2
    comp = lab[ys[near.argmin()], xs[near.argmin()]]
    ys, xs = np.where(lab == comp)
    # prefer small roundish components (the dot) over label text; if the best
    # component looks wrong, keep the original estimate
    h, w2 = np.ptp(ys) + 1, np.ptp(xs) + 1
    if len(xs) > 400 or max(h, w2) > 3 * min(h, w2) or near.min() > 12 ** 2:
        return float(x0), float(y0)
    cx, cy = xs.mean() + x1, ys.mean() + y1
    if (cx - x0) ** 2 + (cy - y0) ** 2 > 15 ** 2:
        return float(x0), float(y0)
    return cx, cy


def patch_median(px, x, y, r=7):
    return np.median(px[max(0,int(y)-r):int(y)+r+1, max(0,int(x)-r):int(x)+r+1]
                     .reshape(-1,3), axis=0)


def rbf_fit(pts, smoothing=25.0):
    """Thin-plate-spline lon/lat->pixel interpolator. Projection-agnostic:
    TPS reproduces any smooth map projection given enough control points."""
    from scipy.interpolate import RBFInterpolator
    lonlat = np.array([[p[0], p[1]] for p in pts])
    xy = np.array([[p[2], p[3]] for p in pts])
    return RBFInterpolator(lonlat, xy, kernel="thin_plate_spline",
                           smoothing=smoothing)


def project(lon, lat, rbf):
    return rbf(np.stack([np.asarray(lon, dtype=float),
                         np.asarray(lat, dtype=float)], -1))


def main():
    px = np.asarray(Image.open(IMG).convert("RGB"))

    # 1. Georeference: refine city dots, fit TPS, report residuals.
    pts = []
    for name, lon, lat, sx, sy in CITIES:
        x, y = dark_blob_centroid(px, sx, sy)
        pts.append((lon, lat, x, y))
    rbf = rbf_fit(pts)
    xy_fit = project([p[0] for p in pts], [p[1] for p in pts], rbf)
    resid = np.hypot(xy_fit[:, 0] - [p[2] for p in pts],
                     xy_fit[:, 1] - [p[3] for p in pts])
    for (name, *_), r in zip(CITIES, resid):
        flag = "  <-- check" if r > 12 else ""
        print(f"{name:16s} resid={r:5.1f}px{flag}")
    print(f"georef: median={np.median(resid):.1f}px max={resid.max():.1f}px")

    # 2. Region palette from seed patches.
    palette = {name: patch_median(px, x, y) for name, x, y in REGION_SEEDS}
    for n, c in palette.items():
        print(f"  {n:22s} rgb={tuple(c.astype(int))}")

    # 3. Classify every image pixel to its nearest region color (or non-region).
    H, W = px.shape[:2]
    names = list(palette)
    cols = np.stack([palette[n] for n in names])
    flat = px.reshape(-1, 3).astype(float)
    lum = flat.mean(1)
    dmat = np.linalg.norm(cols[None, :, :] - flat[:, None, :], axis=2)
    nearest = dmat.argmin(1)
    neardist = dmat.min(1)
    bg = (np.abs(flat - 232).max(1) < 18) | (lum < 95)
    cls = np.where(bg | (neardist > 55), -1, nearest).reshape(H, W).astype(np.int16)

    seed_xy = {n: (x, y) for n, x, y in REGION_SEEDS}

    # 4. County vote: rasterize each county polygon into pixel space on a 2px
    # grid; the modal merged class wins, then resolve inside the class —
    # explicit rules for the hard clusters, nearest seed otherwise.
    from matplotlib.path import Path as MplPath
    co = gpd.read_file(ROOT / "data/raw/counties.zip",
                       columns=["STATEFP", "GEOID", "NAMELSAD"])
    co = co[~co.STATEFP.isin({"02", "15", "72"})].copy()
    co["cen"] = co.geometry.representative_point()
    cen_xy = project(co.cen.x, co.cen.y, rbf)
    co["px_x"], co["px_y"] = cen_xy[:, 0], cen_xy[:, 1]

    CA_TRIO = {"Norcal", "Central Valley", "Socal"}
    # Fills within ~35 RGB of each other — JPEG noise splits votes arbitrarily
    # between them (a San Antonio county once landed in 'Lower Appalachia').
    # Members of each group are geographically disjoint, so always let the
    # nearest seed decide inside a group.
    CONFUSION = [
        {"Rio Grande", "Central Florida", "The Ozarks", "Lower Appalachia",
         "Upland South"},
        {"Texas Heartland", "Mid-Atlantic South", "Gulf Coast"},
        {"Upstate NY", "Upper Appalachia", "Mid-Atlantic"},
        {"Columbia Plateau", "Rocky Mountains", "Great Lakes", "Upper Midwest"},
        {"Northern Great Plains", "Great Basin"},
        {"Northwoods", "Lower Midwest"},
        {"New England", "Chesapeake"},
        {"Cajun/Acadiana", "Lowcountry"},
    ]

    def resolve(cands, st, lon, lat, x, y):
        if len(cands) == 1:
            return cands[0]
        # Cajun is confined to southern Louisiana
        if "Cajun/Acadiana" in cands:
            if st == "22":
                return "Cajun/Acadiana"
            cands = [c for c in cands if c != "Cajun/Acadiana"]
        # the pale-green California regions share nearly identical fills
        if st == "06" and set(cands) <= CA_TRIO:
            if lat < 35.0:
                return "Socal"
            return "Norcal" if (lon < -121.9 and lat > 38.4) else "Central Valley"
        if len(cands) == 1:
            return cands[0]
        best, bd = None, 9e9
        for n in cands:
            sx, sy = seed_xy[n]
            d = np.hypot(x - sx, y - sy)
            if d < bd:
                best, bd = n, d
        return best

    def county_pixels(geom, step=2):
        """Image-pixel coords (yi, xi) inside the county's projected footprint."""
        ys_, xs_ = [], []
        polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
        for poly in polys:
            xs, ys = poly.exterior.coords.xy
            pxy = project(np.asarray(xs), np.asarray(ys), rbf)
            xmin, ymin = np.floor(pxy.min(0) - 2).astype(int)
            xmax, ymax = np.ceil(pxy.max(0) + 2).astype(int)
            if (xmax - xmin) * (ymax - ymin) < 3000:
                step = 1  # small/thin counties (boroughs, Delmarva) need 1px
            gx, gy = np.meshgrid(np.arange(xmin, xmax + 1, step),
                                 np.arange(ymin, ymax + 1, step))
            path = MplPath(pxy)
            pts = np.stack([gx.ravel(), gy.ravel()], 1)
            inside = path.contains_points(pts).reshape(gx.shape)
            yi, xi = np.where(inside)
            yi = np.clip(yi + ymin, 0, H - 1); xi = np.clip(xi + xmin, 0, W - 1)
            ys_.append(yi); xs_.append(xi)
        if not ys_:
            return None, None
        return np.concatenate(ys_), np.concatenate(xs_)

    def centroid_disk(x, y, r=6):
        """Fallback for counties too small/thin for the raster grid (Manhattan,
        South FL tip, Chesapeake strip): pixels in a disk around the centroid."""
        yy, xx = np.ogrid[:H, :W]
        m = (yy - int(round(y))) ** 2 + (xx - int(round(x))) ** 2 <= r * r
        yi, xi = np.where(m)
        return yi, xi

    def assign(votes, st, lon, lat, x, y):
        v = votes[votes >= 0]
        if not len(v):
            return None
        counts = np.bincount(v, minlength=len(names))
        j = int(counts.argmax())
        # runner-up colors similar enough to confuse under JPEG noise become
        # candidates; resolve by rule, else nearest seed in pixel space
        cands = [names[j]]
        # Confusion groups: fills near-identical at JPEG fidelity — the true
        # region is always in the group, so always let geography pick.
        for grp in CONFUSION:
            if names[j] in grp:
                cands = list(grp)
                break
        if len(cands) == 1:
            for k in np.argsort(counts)[::-1][1:]:
                if counts[k] < counts[j] * 0.25:
                    break
                if np.linalg.norm(cols[j] - cols[k]) < 45:
                    cands.append(names[k])
        return resolve(cands, st, lon, lat, x, y)

    pts_list = [county_pixels(g) for g in co.geometry]
    votes_list = []
    for k, ((yi, xi), x, y) in enumerate(
            zip(pts_list, co.px_x, co.px_y)):
        if yi is None or len(yi) < 25:
            dy, dx = centroid_disk(x, y, 9)
            yi = dy if yi is None else np.concatenate([yi, dy])
            xi = dx if xi is None else np.concatenate([xi, dx])
            pts_list[k] = (yi, xi)
        votes_list.append(cls[yi, xi])
    co["region"] = [assign(v, st, c.x, c.y, x, y)
                    for v, st, c, x, y in zip(
                        votes_list, co.STATEFP, co.cen, co.px_x, co.px_y)]

    # Boundary-ring check: paint just OUTSIDE a county is uncontaminated by
    # its own votes. If the assigned color is nearly absent from the ring
    # banding the county, the vote came from a look-alike fill — adopt the
    # ring's dominant region, or drop to unassigned for the neighbor fill.
    from scipy.ndimage import distance_transform_edt, binary_dilation
    edt = {n: distance_transform_edt(cls != i) for i, n in enumerate(names)}
    nidx = {n: i for i, n in enumerate(names)}
    reflips = 0
    for pos, (i, r) in enumerate(co.iterrows()):
        n = r.region
        if pd.isna(n):
            continue
        yi, xi = pts_list[pos]
        if yi is None:
            continue
        foot = np.zeros((H, W), bool)
        foot[yi, xi] = True
        core = binary_dilation(foot, iterations=3)  # fuse the sample grid
        ring = binary_dilation(core, iterations=5) & ~core
        rcls = cls[ring]
        rcls = rcls[rcls >= 0]
        if len(rcls) < 50:
            continue
        cnt = np.bincount(rcls, minlength=len(names))
        if cnt[nidx[n]] / len(rcls) < 0.08:
            j = int(cnt.argmax())
            co.loc[i, "region"] = names[j] if cnt[j] / len(rcls) > 0.40 else pd.NA
            reflips += 1
    print(f"ring reassignments: {reflips}")

    # Thin strips a raster can't reliably land on: Chesapeake covers a narrow
    # band along the Bay — assign MD/DE/VA counties by vote share OR proximity
    # of their projected centroid to the teal fill.
    ches_i = names.index("Chesapeake")
    ches_dist = edt["Chesapeake"]
    co["ches_frac"] = [float((v[v >= 0] == ches_i).mean()) if (v >= 0).any() else 0.0
                       for v in votes_list]
    co["ches_d"] = [ches_dist[int(round(y)), int(round(x))]
                    if 0 <= int(round(x)) < W and 0 <= int(round(y)) < H else 999
                    for x, y in zip(co.px_x, co.px_y)]
    ches_mask = co.STATEFP.isin({"24", "10", "51"}) & (
        (co.ches_frac > 0.30) | (co.ches_d <= 18))
    co.loc[ches_mask, "region"] = "Chesapeake"

    # Compact metro/tip regions a raster can't reliably land on at this scale:
    # counties whose projected centroid sits inside ~30px of the region seed.
    co.loc[co.GEOID.isin(["36005", "36047", "36061", "36081", "36085"]),
           "region"] = "NYC Metro"  # five boroughs
    for name, rad in [("NYC Metro", 30), ("South Florida", 32)]:
        sx, sy = seed_xy[name]
        d = np.hypot(co.px_x - sx, co.px_y - sy)
        co.loc[d < rad, "region"] = name

    # Drop speckle: JPEG-degraded fills let a few scattered counties vote for a
    # look-alike color far from the region's real mass (e.g. pale-mint 'Socal'
    # counties in Minnesota and Louisiana). Same-region connected components
    # smaller than 5 counties are treated as noise — except regions that are
    # legitimately compact or water-fragmented. The neighbor fill below then
    # reassigns those counties to their surrounding region.
    COMPACT_OK = {"NYC Metro", "South Florida", "Chesapeake", "Bay Area"}
    region_of = dict(zip(co.GEOID, co.region))
    touch = {}
    for i, r in co.iterrows():
        touch[r.GEOID] = co[co.touches(r.geometry)].GEOID.tolist()
    seen = set()
    drop = set()
    for gid in touch:
        if gid in seen or pd.isna(region_of[gid]):
            continue
        comp = {gid}
        queue = [gid]
        while queue:
            n = queue.pop()
            for m in touch.get(n, ()):
                if m not in comp and region_of.get(m) == region_of[gid]:
                    comp.add(m)
                    queue.append(m)
        seen |= comp
        if len(comp) < 5 and region_of[gid] not in COMPACT_OK:
            drop |= comp
    co.loc[co.GEOID.isin(drop), "region"] = pd.NA
    print(f"speckle-dropped {len(drop)} counties")

    # 5. Rescue unassigned counties (water-edge centroids, label occlusion,
    # georef extrapolation): modal region among touching neighbors.
    for _ in range(3):
        left = co[co.region.isna()]
        if not len(left):
            break
        for i, r in left.iterrows():
            nb = co[co.touches(r.geometry) & co.region.notna()].region
            if len(nb):
                co.loc[i, "region"] = nb.mode().iloc[0]
    # Editorial departures from the source: its coarse blobs paint metro
    # corridors and the Virginia Piedmont as Appalachia — DC, Baltimore,
    # central MD, northern VA, the PA Philly suburbs, Delaware, the
    # NY-metro NJ Highlands and Poconos, and the VA Piedmont east of the
    # Blue Ridge all land in "Upper"/"Lower Appalachia". Reassign them to
    # the regions they actually belong to; genuinely Appalachian counties
    # painted the same colors (MD panhandle, Shenandoah Valley, WV
    # interior, Susquehanna PA, ARC foothill VA counties) keep the traced
    # label. Applied last so no pass can undo it.
    EDITORIAL = {
        "Mid-Atlantic": [
            "11001",
            # Baltimore + Washington metros, MD coastal plain
            "24510", "24005", "24003", "24013", "24025", "24027",
            "24035", "24031", "24033", "24021", "24009", "24017",
            "24037", "24015", "24029",
            # Washington MSA, VA side
            "51013", "51059", "51600", "51610", "51510", "51107",
            "51153", "51683", "51685", "51179", "51177", "51630",
            "51061", "51043", "51187", "51047", "51113", "51157",
            # WV eastern panhandle (DC commuter shed)
            "54037", "54003",
            # Philadelphia MSA (PA side) + Lehigh Valley + Warren Co NJ
            "42017", "42029", "42045", "42107", "42077", "42095",
            "42025", "34041",
            # Delaware
            "10003", "10001"],
        "NYC Metro": [
            # NY-metro NJ Highlands + Poconos (NYC MSA/CSA)
            "34027", "34037", "42103", "42089"],
        "Mid-Atlantic South": [
            # Virginia Piedmont + Southside, east of the Blue Ridge
            "51003", "51540", "51009", "51011", "51031", "51680",
            "51065", "51079", "51075", "51085", "51109", "51125",
            "51137", "51083", "51143", "51590", "51033"],
        "Chesapeake": [
            # VA Northern Neck + Middle Peninsula
            "51193", "51057", "51097", "51101", "51099"],
    }
    for dst, ids in EDITORIAL.items():
        hit = co.GEOID.isin(ids)
        print(f"editorial: {hit.sum()} counties -> {dst}")
        co.loc[hit, "region"] = dst

    print(co.region.value_counts(dropna=False).to_string())
    print(f"unassigned counties: {co.region.isna().sum()}")
    co[["GEOID", "NAMELSAD", "region"]].to_csv(
        ROOT / "data/processed/conus/county_regions.csv", index=False)

    # 4. Dissolve + export borders.
    reg = co[co.region.notna()].dissolve(by="region")[["geometry"]].reset_index()
    reg = gpd.GeoDataFrame(reg.drop(columns="geometry"),
        geometry=shapely.set_precision(
            reg.geometry.to_crs(5070).simplify(200, preserve_topology=True).to_crs(4326), 1e-5),
        crs=4326)
    # geojson-vt classifies rings by winding — force CCW exterior so fills draw
    def _orient(g):
        if g.geom_type == "Polygon":
            return shapely.geometry.polygon.orient(g, sign=1.0)
        return shapely.geometry.MultiPolygon(
            [shapely.geometry.polygon.orient(p, sign=1.0) for p in g.geoms])
    reg["geometry"] = reg.geometry.map(_orient)
    reg["name"] = reg.region
    reg["fill"] = ["#%02x%02x%02x" % tuple(int(v) for v in palette[n])
                   for n in reg.name]
    reg["border"] = ["#%02x%02x%02x" % tuple(int(v * 0.45) for v in palette[n])
                     for n in reg.name]
    reg = reg[["name", "fill", "border", "geometry"]]
    reg.to_file(OUT, driver="GeoJSON", write_bbox=True)
    print(f"wrote {OUT} ({OUT.stat().st_size/1e6:.2f} MB, {len(reg)} regions)")

    # One label point per region — a symbol layer over the polygons would
    # scatter a label per polygon part per tile.
    lab = reg[["name", "geometry"]].copy()
    lab["geometry"] = reg.geometry.representative_point()
    lab.to_file(OUT_LBL, driver="GeoJSON")
    print(f"wrote {OUT_LBL} ({len(lab)} label points)")


if __name__ == "__main__":
    main()
