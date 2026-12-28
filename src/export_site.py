"""Export processed tracts as static web assets for the site.
Pilots mode:  GeoJSON files. CONUS mode: simplified GeoJSON -> tippecanoe -> PMTiles."""
import argparse, json, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / "data/processed"
SITE = ROOT / "site/data"
GRID = 1e-5  # coordinate precision grid, degrees (~1 m)

PILOT_ORDER = ["san_antonio", "northern_virginia", "buffalo", "maryland_pennsylvania"]
PILOTS = json.loads((ROOT / "config/pilots.json").read_text())

# Interpretive names for the reference CONUS k=4 fit (centers are ordered by
# density). Authored descriptions, not model output — see docs/research_design.md.
PROFILE_COPY = {
    "P1": ("Rural rooted",
           "Open countryside and small towns: the sparsest tracts, where nearly "
           "three-quarters of residents were born in their state and most have not "
           "moved in years."),
    "P2": ("Mobile suburbia",
           "Suburbs and growing edge communities that pull newcomers — the lowest "
           "born-in-state share and by far the highest interstate-move rate. "
           "America's migration destinations."),
    "P3": ("Urban crossroads",
           "Dense urban fabric with middling roots: more in-state natives than "
           "mobile suburbia, but more turnover than the rooted big-city cores."),
    "P4": ("Big-city rooted",
           "The densest tracts are also among the most settled — high born-in-state "
           "share and almost no out-of-state inflow. Long-established metropolitan "
           "neighborhoods."),
}

CENTER_DIMS = [("density_km2_approx", "density"),
               ("born_in_state_share", "born-in-state share"),
               ("same_house_share", "same-house share"),
               ("interstate_move_share", "interstate-move share")]


def profile_payload(d, centers, k, conus):
    """Interpretive profile metadata: name, blurb, signature extremes, national
    population-weighted share, and exemplar counties by weighted membership."""
    v = d[d.model_eligible]
    pop = v.B01003_E001
    cz = centers.set_index("profile_id")
    profiles = {}
    for i in range(1, k + 1):
        pid = f"P{i}"
        col = f"profile_{i}_smoothed"
        signature = []
        for dim, label in CENTER_DIMS:
            s = cz[dim]
            if s.idxmax() == pid:
                signature.append(f"highest {label}")
            elif s.idxmin() == pid:
                signature.append(f"lowest {label}")
        if conus:
            name, blurb = PROFILE_COPY.get(pid, (f"Profile {pid}", ""))
        else:
            name, blurb = f"Profile {pid}", ""
        g = v.assign(w=v[col] * pop).groupby(
            ["county_fips", "county_name", "state"]).agg(
                w=("w", "sum"), pop=("B01003_E001", "sum"))
        g = g[g["pop"] >= 25000]
        ex = (g.w / g["pop"]).nlargest(3)
        profiles[pid] = {
            "name": name, "blurb": blurb, "signature": signature,
            "pop_share": round(float((v[col] * pop).sum() / pop.sum()), 3),
            "exemplars": [[idx[1], idx[2]] for idx in ex.index],
        }
    return profiles


def webprops(d, k):
    keep = {
        "geoid": "geoid", "county_name": "county", "state": "st", "pilot": "pilot",
        "B01003_E001": "pop", "population_density_km2": "dens",
        "model_eligible": "elig", "dominant_profile": "dom",
        "membership_entropy": "ent", "max_profile_membership": "maxm",
        "mixed_profile_flag": "mix",
        **{f"profile_{i}_smoothed": f"p{i}" for i in range(1, k + 1)},
    }
    t = d[list(keep)].rename(columns=keep).copy()
    for c in ["ent", "maxm", "dens"]:
        t[c] = t[c].round(4)
    for i in range(1, k + 1):
        t[f"p{i}"] = t[f"p{i}"].round(4)
    t["pop"] = t["pop"].fillna(-1).astype(int)
    t["dens"] = t["dens"].fillna(-1)
    t["mix"] = t["mix"].astype("boolean")
    t["dom"] = t["dom"].astype("string")
    return t


def simplify(geom, tol_m):
    g = geom.to_crs(5070).simplify(tol_m, preserve_topology=True).to_crs(4326)
    return shapely.set_precision(g, GRID)


def export(conus, summary_only=False):
    SITE.mkdir(parents=True, exist_ok=True)
    indir = P / "conus" if conus else P
    base = "tracts" if conus else "pilot_tracts"
    d = gpd.read_parquet(indir / f"{base}.geoparquet")
    meta = json.loads((indir / "model_metadata.json").read_text())
    centers = pd.read_csv(indir / "profile_centers.csv")
    k = meta["n_components"]

    t = webprops(d, k)
    if conus:
        t = t.drop(columns=["pilot"])
    tol = 250 if conus else 100
    g = simplify(d.geometry, tol)
    t = gpd.GeoDataFrame(t, geometry=g, crs=4326)
    t = t[t.geometry.notna() & ~t.geometry.is_empty]

    # County boundaries: pilots dissolve; CONUS uses the cartographic county layer
    # joined to the county rollup (population-weighted tract memberships).
    if conus:
        cr = pd.read_csv(indir / "counties.csv", dtype={"county_fips": str})
        co = gpd.read_file(ROOT / "data/raw/counties.zip",
                           columns=["STATEFP", "GEOID", "NAMELSAD", "STUSPS"])
        co = co[co.STATEFP.isin(d.county_fips.str[:2].unique())].rename(
            columns={"GEOID": "county_fips", "NAMELSAD": "county", "STUSPS": "st"})
        co = co.merge(cr.drop(columns=["county_name", "state"]), on="county_fips", how="left")
        co["elig"] = co.eligible_tracts.gt(0)
        co["pop"] = co.population_estimate_sum
        co["tracts_n"] = co.tracts
        co = co.rename(columns={"membership_entropy": "ent", "max_profile_membership": "maxm",
                                "dominant_profile": "dom", "mixed_profile_flag": "mix",
                                **{f"profile_{i}_weighted": f"p{i}" for i in range(1, k + 1)}})
        co = co[["county_fips", "county", "st", "tracts_n", "pop", "elig", "dom", "ent",
                 "maxm", "mix", *[f"p{i}" for i in range(1, k + 1)], "geometry"]]
        for c in ["ent", "maxm"] + [f"p{i}" for i in range(1, k + 1)]:
            co[c] = co[c].round(4)
        co["mix"] = co["mix"].astype("boolean")
        co["dom"] = co["dom"].astype("string")
        co = gpd.GeoDataFrame(co, geometry=simplify(co.geometry, 500), crs=4326)
    else:
        co = d.dissolve(by="county_fips")[["county_name", "state", "pilot", "geometry"]].reset_index()
        co = gpd.GeoDataFrame(co.drop(columns="geometry"),
                              geometry=simplify(co.geometry, tol), crs=4326)

    # Summary payload (pilot stats table only in pilots mode; conus gets totals).
    payload = {"k": k, "model": {x: meta[x] for x in
               ["features", "n_components", "alpha", "scope", "eligible_min_population",
                "eligible_complete_cases", "mixed_threshold", "adjacency_within_pilot",
                "cross_pilot_tract_pairs", "warnings"] if x in meta},
               "profile_centers": centers.round(4).to_dict("records"),
               "profiles": profile_payload(d, centers, k, conus)}
    if conus:
        v = d[d.model_eligible]
        payload["conus"] = {"tracts": len(d), "eligible": int(d.model_eligible.sum()),
                            "counties": int(d.county_fips.nunique()),
                            "population_estimate_sum": int(d.B01003_E001.sum()),
                            "mixed_profile_tracts": int(v.mixed_profile_flag.sum()),
                            "mean_entropy": round(float(v.membership_entropy.mean()), 4)}
        # Pilot-window bounds computed on the CONUS extent for fly-to bookmarks.
        pilots = {}
        for pk, p in PILOTS.items():
            sub = d[d.county_fips.isin(p["counties"])]
            if len(sub):
                pilots[pk] = {"bounds": [round(v, 6) for v in sub.to_crs(5070).to_crs(4326).total_bounds]}
        payload["pilots"] = pilots
    else:
        summary = pd.read_csv(indir / "pilot_summary.csv")
        payload["pilot_summary"] = summary.round(4).to_dict("records")
        pilots = {}
        for pilot in PILOT_ORDER:
            sub = d[d.pilot == pilot].to_crs(5070)
            bl = gpd.GeoSeries([shapely.box(*sub.total_bounds)], crs=5070).to_crs(4326).total_bounds
            pilots[pilot] = {"bounds": [round(v, 6) for v in bl]}
        payload["pilots"] = pilots

    (SITE / "summary.json").write_text(json.dumps(payload, indent=1) + "\n")
    if summary_only:
        return

    # Pilot outline overlay (both modes): dissolve counties in each window.
    if conus:
        cty = co[["county_fips", "geometry"]]
        pl = []
        for pk, p in PILOTS.items():
            sub = cty[cty.county_fips.isin(p["counties"])]
            if len(sub):
                pl.append({"pilot": pk, "label": p["label"],
                           "geometry": sub.union_all()})
        pl = gpd.GeoDataFrame(pl, crs=4326)
        pl = gpd.GeoDataFrame(pl.drop(columns="geometry"),
                              geometry=simplify(pl.geometry, 400), crs=4326)
        pl.to_file(SITE / "pilots.geojson", driver="GeoJSON", write_bbox=True)

    if conus:
        with tempfile.TemporaryDirectory() as tmp:
            tj, cj = Path(tmp)/"tracts.json", Path(tmp)/"counties.json"
            t.to_file(tj, driver="GeoJSON")
            co.to_file(cj, driver="GeoJSON")
            subprocess.run(["tippecanoe", "-o", str(SITE/"tracts.pmtiles"), "--force",
                            "-Z9", "-z11", "--drop-densest-as-needed",
                            "--detect-shared-borders", "--quiet",
                            "--layer=tracts", str(tj)], check=True)
            subprocess.run(["tippecanoe", "-o", str(SITE/"counties.pmtiles"), "--force",
                            "-Z3", "-z11", "--drop-densest-as-needed",
                            "--detect-shared-borders", "--quiet",
                            "--layer=counties", str(cj)], check=True)
    else:
        t.to_file(SITE / "tracts.geojson", driver="GeoJSON", write_bbox=True)
        co.to_file(SITE / "counties.geojson", driver="GeoJSON", write_bbox=True)

    for f in sorted(SITE.iterdir()):
        print(f"{f.name:22s} {f.stat().st_size/1e6:.2f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--conus", action="store_true")
    ap.add_argument("--summary-only", action="store_true",
                    help="Rewrite summary.json only; skip GeoJSON/PMTiles baking")
    args = ap.parse_args()
    export(args.conus, args.summary_only)
