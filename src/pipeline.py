"""Reproducible tract-level pilot; statistical profiles are NOT cultural identities."""
import argparse, hashlib, json, platform, socket, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import geopandas as gpd
import h3
from scipy.sparse import coo_matrix, diags
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw"
OUT = ROOT / "data/processed"
PILOTS = json.loads((ROOT / "config/pilots.json").read_text())
STATE_CODES = sorted({c[:2] for p in PILOTS.values() for c in p["counties"]})
COUNTY_TO_PILOT = {c:k for k,p in PILOTS.items() for c in p["counties"]}
ACS = "https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData"
TIGER = "https://www2.census.gov/geo/tiger/GENZ2024/shp"
FIELDS = {"B01003":[1],"C16001":[1,2,3,6,9,12],"B05002":[1,2,3,4,5,6,7,8,13],"B07003":[1,4,7,10,13,16]}
FEATURES = ["log_population_density","born_in_state_share","same_house_share","interstate_move_share"]
# Contiguous 48 states + DC (excludes AK 02, HI 15 and territories).
CONUS_STATES = ["01","04","05","06","08","09","10","11","12","13","16","17","18","19","20",
                "21","22","23","24","25","26","27","28","29","30","31","32","33","34","35",
                "36","37","38","39","40","41","42","44","45","46","47","48","49","50","51",
                "53","54","55","56"]

socket.setdefaulttimeout(120)

def conus_counties():
    # All county-equivalents in the contiguous 48 + DC, from the cartographic county layer.
    c = gpd.read_file(RAW/"counties.zip", columns=["STATEFP","GEOID"])
    return sorted(c.loc[c.STATEFP.isin(CONUS_STATES),"GEOID"])

def sources(conus=False):
    # Tract geometry is published state-by-state (cb_500k); CONUS iterates all state files,
    # then organizes coverage county-by-county downstream.
    sc = CONUS_STATES if conus else STATE_CODES
    return {**{f"{t.lower()}.dat":f"{ACS}/acsdt5y2024-{t.lower()}.dat" for t in FIELDS},
            **{f"tract_{s}.zip":f"{TIGER}/cb_2024_{s}_tract_500k.zip" for s in sc},
            "counties.zip":f"{TIGER}/cb_2024_us_county_500k.zip",
            **{f"{t}.json":f"https://api.census.gov/data/2024/acs/acs5/groups/{t}.json" for t in FIELDS if t!="B01003"}}

def _fetch(name,url,tries=3):
    path=RAW/name
    if path.exists(): return
    tmp=path.with_suffix(path.suffix+".partial")
    for a in range(tries):
        try:
            urllib.request.urlretrieve(url,tmp); tmp.replace(path); return
        except Exception:
            if a==tries-1: raise

def download(conus=False):
    RAW.mkdir(parents=True, exist_ok=True)
    for _ in range(2 if conus else 1):  # 2nd pass: county files resolvable once counties.zip exists
        items=list(sources(conus).items())
        with ThreadPoolExecutor(8) as ex:
            futs=[ex.submit(_fetch,n,u) for n,u in items]
            for i,f in enumerate(as_completed(futs)):
                f.result()
                if (i+1)%200==0: print(f"  {i+1}/{len(futs)} files",flush=True)

def manifest(conus=False):
    records=[]
    for name,url in sources(conus).items():
        p=RAW/name
        with p.open("rb") as f: sha=hashlib.file_digest(f,"sha256").hexdigest()
        records.append({"file":name,"url":url,"bytes":p.stat().st_size,"sha256":sha,
                        "vintage":"2024","status":"downloaded and used" if name!="counties.zip" and not name.endswith(".json") else "downloaded reference"})
    name = "source_manifest_conus.csv" if conus else "source_manifest.csv"
    pd.DataFrame(records).to_csv(ROOT/"data/reference"/name,index=False)

def geometry(conus=False):
    sc = CONUS_STATES if conus else STATE_CODES
    with ThreadPoolExecutor(8) as ex:
        g=pd.concat(list(ex.map(gpd.read_file,[RAW/f"tract_{s}.zip" for s in sc])),ignore_index=True)
    g=gpd.GeoDataFrame(g,geometry="geometry",crs="EPSG:4269")
    g["county_fips"]=g.STATEFP+g.COUNTYFP
    if conus:
        g["pilot"]="conus"
    else:
        g=g[g.county_fips.isin(COUNTY_TO_PILOT)].copy()
        g["pilot"]=g.county_fips.map(COUNTY_TO_PILOT)
    g=g.rename(columns={"GEOID":"geoid","NAMELSADCO":"county_name","STUSPS":"state","ALAND":"land_m2"})
    g=g[["geoid","county_fips","county_name","state","pilot","land_m2","geometry"]].sort_values("geoid").reset_index(drop=True)
    g=g.to_crs(4326)
    assert g.geoid.is_unique and g.geometry.is_valid.all(), "Invalid tract shape or duplicate GEOID"
    if conus:
        missing=sorted(set(conus_counties())-set(g.county_fips))
        assert not missing, f"Counties without tracts: {missing[:10]}"
    else:
        assert set(COUNTY_TO_PILOT)==set(g.county_fips), "A configured county did not resolve"
    # Representative internal point, not a point-based allocation of areal counts.
    points=g.to_crs(5070).representative_point().to_crs(4326)
    g["lon"]=points.x; g["lat"]=points.y
    g["h3_r7_anchor"]=[h3.latlng_to_cell(y,x,7) for y,x in zip(g.lat,g.lon)]
    return g

def read_acs(geoids):
    base=pd.DataFrame({"geoid":geoids})
    wanted={"1400000US"+x for x in geoids}
    for t,nums in FIELDS.items():
        cols=["GEO_ID"]+[f"{t}_{s}{n:03d}" for n in nums for s in ("E","M")]
        chunks=[]
        for ch in pd.read_csv(RAW/f"{t.lower()}.dat",sep="|",usecols=cols,dtype={"GEO_ID":str},chunksize=100000,low_memory=False):
            chunks.append(ch[ch.GEO_ID.isin(wanted)].copy())
        d=pd.concat(chunks,ignore_index=True)
        d["geoid"]=d.pop("GEO_ID").str[-11:]
        for c in cols[1:]:
            d[c]=pd.to_numeric(d[c],errors="coerce").where(lambda v:v>=0)
        assert d.geoid.is_unique
        base=base.merge(d,on="geoid",how="left",validate="one_to_one")
    return base

def ratio(df,name,t,n,d=1):
    num=df[f"{t}_E{n:03d}"]; den=df[f"{t}_E{d:03d}"]
    mn=df[f"{t}_M{n:03d}"]; md=df[f"{t}_M{d:03d}"]
    r=(num/den.where(den>0)).where(lambda v:v.between(0,1))
    # Conservative ratio MOE (RSS addition, not exact survey covariance).
    moe=np.sqrt(mn**2+(r*md)**2)/den.where(den>0)
    df[name]=r;df[name+"_moe90_conservative"]=moe
    return df

def assemble(conus=False):
    g=geometry(conus)
    d=g.merge(read_acs(g.geoid.tolist()),on="geoid",validate="one_to_one")
    for name,t,n in [("english_only_share","C16001",2),("spanish_home_share","C16001",3),
                     ("french_haitian_cajun_share","C16001",6),("germanic_home_share","C16001",9),
                     ("slavic_home_share","C16001",12),("foreign_born_share","B05002",13),
                     ("born_in_state_share","B05002",3),("born_in_northeast_share","B05002",5),
                     ("born_in_midwest_share","B05002",6),("born_in_south_share","B05002",7),
                     ("born_in_west_share","B05002",8),("same_house_share","B07003",4),
                     ("within_county_move_share","B07003",7),("in_state_county_move_share","B07003",10),
                     ("interstate_move_share","B07003",13),("abroad_move_share","B07003",16)]:
        ratio(d,name,t,n)
    d["population_density_km2"]=d.B01003_E001/(d.land_m2/1e6).where(d.land_m2>0)
    d["log_population_density"]=np.log1p(d.population_density_km2)
    return d

def adjacency(g,within_pilot=True):
    i,j=g.sindex.query(g.geometry,predicate="intersects")
    ok=i!=j
    same=g.pilot.to_numpy()[i]==g.pilot.to_numpy()[j]
    n_cross=int((ok&~same).sum())
    if within_pilot: ok&=same
    i,j=i[ok],j[ok]
    a=coo_matrix((np.ones(len(i)),(i,j)),shape=(len(g),len(g))).tocsr()
    return a,n_cross

def fit(d,k=4,alpha=.25,within_pilot=True,outdir=None):
    outdir=outdir or OUT
    if k<2: raise ValueError("k must be at least 2")
    if not 0<=alpha<=1: raise ValueError("alpha must be between 0 and 1")
    d=d.drop(columns=[c for c in d.columns if c.startswith("profile_")])
    X=d[FEATURES].replace([np.inf,-np.inf],np.nan)
    valid=(X.notna().all(axis=1)&(d.B01003_E001>=100)).to_numpy()
    x=X.loc[valid].to_numpy()
    lo,hi=np.quantile(x,[.01,.99],axis=0)
    scaler=StandardScaler()
    z=scaler.fit_transform(np.clip(x,lo,hi))
    model=GaussianMixture(n_components=k,covariance_type="full",random_state=42,n_init=5,reg_covar=1e-5)
    model.fit(z)
    # Deterministic profile ordering: increasing transformed density mean.
    order=np.argsort(model.means_[:,0]); p=model.predict_proba(z)[:,order]
    base=np.full((len(d),k),np.nan); base[valid]=p
    a,n_cross=adjacency(d,within_pilot)
    v=a@valid.astype(float); neighbor=a@np.nan_to_num(base)
    sm=base.copy(); mask=valid&(v>0)
    sm[mask]=(1-alpha)*base[mask]+alpha*neighbor[mask]/v[mask,None]
    for ix in range(k):
        d[f"profile_{ix+1}_raw"]=base[:,ix]
        d[f"profile_{ix+1}_smoothed"]=sm[:,ix]
    d["model_eligible"]=valid
    d["neighbor_count"]=np.asarray(a.sum(axis=1)).ravel().astype(int)
    d["eligible_neighbor_count"]=v.astype(int)
    d["dominant_profile"]=pd.array([f"P{np.argmax(row)+1}" if ok else None for row,ok in zip(sm,valid)],dtype="string")
    maxp=np.full(len(d),np.nan); maxp[valid]=sm[valid].max(axis=1)
    d["max_profile_membership"]=maxp
    ent=np.full(len(d),np.nan)
    ent[valid]=-np.sum(sm[valid]*np.log(np.clip(sm[valid],1e-15,1)),axis=1)/np.log(k)
    d["membership_entropy"]=ent
    d["mixed_profile_flag"]=pd.array([bool(q<.75) if ok else pd.NA for q,ok in zip(maxp,valid)],dtype="boolean")
    centers=scaler.inverse_transform(model.means_[order])
    profiles=pd.DataFrame(centers,columns=FEATURES)
    profiles.insert(0,"profile_id",[f"P{i+1}" for i in range(k)])
    profiles["density_km2_approx"]=np.expm1(profiles.log_population_density)
    profiles.to_csv(outdir/"profile_centers.csv",index=False)
    scope = "conus" if d.pilot.eq("conus").all() else "pilots"
    config={"scope":scope,"features":FEATURES,"n_components":k,"alpha":alpha,"seed":42,"model":"GaussianMixture pooled pilot tracts, 1st/99th percentile clipping, standardization, one queen-neighbor smoothing step",
      "eligible_min_population":100,"eligible_complete_cases":int(valid.sum()),"fit_converged":bool(model.converged_),"fit_iterations":int(model.n_iter_),"mixed_threshold":.75,
      "adjacency_within_pilot":within_pilot,"cross_pilot_tract_pairs":n_cross,
      "warnings":["Probabilities are posterior memberships in exploratory statistical profiles, NOT calibrated cultural affiliations.","Language and foreign-born descriptors not used in the default model.",
        "Spatial smoothing assumes similar adjacent tracts; "+(f"{n_cross} cross-pilot tract pairs excluded" if within_pilot else f"{n_cross} cross-pilot tract pairs included")+"; no hard county line in model."],
      "winsor_lower":lo.tolist(),"winsor_upper":hi.tolist(),"scaler_mean":scaler.mean_.tolist(),"scaler_scale":scaler.scale_.tolist(),
      "package_versions":{"geopandas":gpd.__version__,"pandas":pd.__version__,"numpy":np.__version__,"python":platform.python_version()}}
    (outdir/"model_metadata.json").write_text(json.dumps(config,indent=2)+"\n")
    assert np.allclose(sm[valid].sum(axis=1),1)
    assert np.all((sm[valid]>=0)&(sm[valid]<=1))
    # Save an edge list for reproducible spatial analysis.
    i,j=a.nonzero(); edges=pd.DataFrame({"source_geoid":d.geoid.to_numpy()[i],"target_geoid":d.geoid.to_numpy()[j]})
    edges=edges[edges.source_geoid<edges.target_geoid]
    edges.to_parquet(outdir/"tract_adjacency.parquet",index=False)
    return d

def render(d,conus=False):
    if conus:
        fig,ax=plt.subplots(figsize=(15,9),layout="constrained")
        sub=d.to_crs(5070)
        sub.plot(ax=ax,column="membership_entropy",cmap="magma",vmin=0,vmax=1,linewidth=0,missing_kwds={"color":"#c9c9c9"})
        sub.dissolve(by="state").boundary.plot(ax=ax,color="#aab4bd",linewidth=.5,alpha=.7)
        ax.set_title("Continental United States",loc="left",fontweight="bold",fontsize=15)
        ax.set_axis_off()
        axs=[ax]; fig.suptitle("American Continuum | Profile overlap — CONUS",fontsize=20,fontweight="bold")
    else:
        fig,axs=plt.subplots(2,2,figsize=(13,10),layout="constrained")
        for ax,(pilot,p) in zip(axs.ravel(),PILOTS.items()):
            sub=d[d.pilot==pilot].to_crs(5070)
            sub.plot(ax=ax,column="membership_entropy",cmap="magma",vmin=0,vmax=1,linewidth=0,missing_kwds={"color":"#c9c9c9"})
            sub.dissolve(by="county_fips").boundary.plot(ax=ax,color="#aab4bd",linewidth=.45,alpha=.65)
            ax.set_title(p["label"],loc="left",fontweight="bold",fontsize=13)
            ax.set_axis_off()
        axs=list(axs.ravel()); fig.suptitle("American Continuum | Pilot profile overlap",fontsize=20,fontweight="bold")
    sm=plt.cm.ScalarMappable(cmap="magma",norm=plt.Normalize(0,1)); sm.set_array([])
    cb=fig.colorbar(sm,ax=axs,orientation="horizontal",shrink=.70,pad=.025)
    cb.set_label("Normalized statistical profile entropy (0 = concentrated, 1 = evenly mixed)")
    name="conus_profile_entropy.png" if conus else "pilot_profile_entropy.png"
    fig.savefig(ROOT/"outputs"/name,dpi=160,bbox_inches="tight")
    plt.close(fig)

def county_rollup(d,k):
    # Population-weighted mean of smoothed tract memberships per county-equivalent.
    prof=[f"profile_{i}_smoothed" for i in range(1,k+1)]
    v=d[d.model_eligible].copy()
    w=v.B01003_E001.to_numpy(float)
    num=pd.DataFrame(v[prof].to_numpy()*w[:,None],columns=prof,index=v.index)
    num["county_fips"]=v.county_fips.values
    denom=v.groupby("county_fips").B01003_E001.sum()
    sm=num.groupby("county_fips")[prof].sum().div(denom,axis=0)
    out=pd.DataFrame({"tracts":d.groupby("county_fips").size(),
                      "county_name":d.groupby("county_fips").county_name.first(),
                      "state":d.groupby("county_fips").state.first(),
                      "population_estimate_sum":d.groupby("county_fips").B01003_E001.sum().astype(int)})
    out["eligible_tracts"]=v.groupby("county_fips").size().reindex(out.index).fillna(0).astype(int)
    for i,c in enumerate(prof): out[f"profile_{i+1}_weighted"]=sm[c].reindex(out.index)
    mv=sm.reindex(out.index)
    out["membership_entropy"]=-(mv*np.log(np.clip(mv,1e-15,1))).sum(axis=1)/np.log(k)
    out["max_profile_membership"]=mv.max(axis=1)
    out["dominant_profile"]=pd.array([f"P{i+1}" if np.isfinite(row).all() else None
                                      for i,row in zip(mv.to_numpy().argmax(axis=1),mv.to_numpy())],dtype="string")
    out["mixed_profile_flag"]=pd.array([bool(q<.75) if pd.notna(q) else pd.NA for q in out.max_profile_membership],dtype="boolean")
    return out.reset_index(names="county_fips")

def run(k=4,alpha=.25,within_pilot=True,refit=False,conus=False):
    outdir = OUT/"conus" if conus else OUT
    outdir.mkdir(parents=True,exist_ok=True);(ROOT/"outputs").mkdir(exist_ok=True)
    base = "tracts" if conus else "pilot_tracts"
    if refit:
        src=outdir/f"{base}.geoparquet"
        if not src.exists(): sys.exit(f"{src} missing; run with --download first")
        d=gpd.read_parquet(src)
    else:
        manifest(conus)
        d=assemble(conus)
    d=fit(d,k,alpha,within_pilot,outdir)
    d.to_parquet(outdir/f"{base}.geoparquet",index=False)
    tab=pd.DataFrame(d.drop(columns="geometry"))
    tab.to_csv(outdir/f"{base}.csv",index=False)
    if conus:
        county_rollup(d,k).to_csv(outdir/"counties.csv",index=False)
    rows=[]
    for p,sub in d.groupby("pilot"):
        good=sub[sub.model_eligible]
        rows.append({"pilot":p,"tracts":len(sub),"counties":sub.county_fips.nunique(),"population_estimate_sum":int(sub.B01003_E001.sum()),"model_eligible":len(good),"mixed_profile_tracts":int(good.mixed_profile_flag.sum()),"mean_entropy":good.membership_entropy.mean()})
    pd.DataFrame(rows).to_csv(outdir/("conus_summary.csv" if conus else "pilot_summary.csv"),index=False)
    render(d,conus)
    print(pd.DataFrame(rows).to_string(index=False))

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    src=parser.add_mutually_exclusive_group()
    src.add_argument("--download",action="store_true",help="Download raw source files first")
    src.add_argument("--refit",action="store_true",help="Re-fit on existing processed tracts without raw files")
    parser.add_argument("--k",type=int,default=4)
    parser.add_argument("--alpha",type=float,default=.25)
    parser.add_argument("--conus",action="store_true",help="Continental-US run (48 states + DC, per-county TIGER tracts) into data/processed/conus/")
    parser.add_argument("--cross-pilot-adjacency",action="store_true",help="Let smoothing use intersecting tracts from other pilot windows")
    args=parser.parse_args()
    if args.download: download(args.conus)
    run(args.k,args.alpha,within_pilot=not args.cross_pilot_adjacency,refit=args.refit,conus=args.conus)
