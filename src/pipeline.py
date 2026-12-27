"""Reproducible tract-level pilot; statistical profiles are NOT cultural identities."""
import argparse, hashlib, json, platform, sys, urllib.request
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
SOURCES = {**{f"{t.lower()}.dat":f"{ACS}/acsdt5y2024-{t.lower()}.dat" for t in FIELDS},
           **{f"tract_{s}.zip":f"{TIGER}/cb_2024_{s}_tract_500k.zip" for s in STATE_CODES},
           "counties.zip":f"{TIGER}/cb_2024_us_county_500k.zip",
           **{f"{t}.json":f"https://api.census.gov/data/2024/acs/acs5/groups/{t}.json" for t in FIELDS if t!="B01003"}}

def download():
    RAW.mkdir(parents=True, exist_ok=True)
    for name,url in SOURCES.items():
        path=RAW/name
        if not path.exists():
            tmp=path.with_suffix(path.suffix+".partial")
            print("Downloading",url,flush=True)
            urllib.request.urlretrieve(url,tmp)
            tmp.replace(path)

def manifest():
    records=[]
    for name,url in SOURCES.items():
        p=RAW/name
        with p.open("rb") as f: sha=hashlib.file_digest(f,"sha256").hexdigest()
        records.append({"file":name,"url":url,"bytes":p.stat().st_size,"sha256":sha,
                        "vintage":"2024","status":"downloaded and used" if name!="counties.zip" and not name.endswith(".json") else "downloaded reference"})
    pd.DataFrame(records).to_csv(ROOT/"data/reference/source_manifest.csv",index=False)

def geometry():
    g=pd.concat([gpd.read_file(RAW/f"tract_{s}.zip") for s in STATE_CODES],ignore_index=True)
    g=gpd.GeoDataFrame(g,geometry="geometry",crs="EPSG:4269")
    g["county_fips"]=g.STATEFP+g.COUNTYFP
    g=g[g.county_fips.isin(COUNTY_TO_PILOT)].copy()
    g["pilot"]=g.county_fips.map(COUNTY_TO_PILOT)
    g=g.rename(columns={"GEOID":"geoid","NAMELSADCO":"county_name","STUSPS":"state","ALAND":"land_m2"})
    g=g[["geoid","county_fips","county_name","state","pilot","land_m2","geometry"]].sort_values("geoid").reset_index(drop=True)
    g=g.to_crs(4326)
    assert g.geoid.is_unique and g.geometry.is_valid.all(), "Invalid tract shape or duplicate GEOID"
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

def assemble():
    g=geometry()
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

def fit(d,k=4,alpha=.25,within_pilot=True):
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
    profiles.to_csv(OUT/"profile_centers.csv",index=False)
    config={"features":FEATURES,"n_components":k,"alpha":alpha,"seed":42,"model":"GaussianMixture pooled pilot tracts, 1st/99th percentile clipping, standardization, one queen-neighbor smoothing step",
      "eligible_min_population":100,"eligible_complete_cases":int(valid.sum()),"fit_converged":bool(model.converged_),"fit_iterations":int(model.n_iter_),"mixed_threshold":.75,
      "adjacency_within_pilot":within_pilot,"cross_pilot_tract_pairs":n_cross,
      "warnings":["Probabilities are posterior memberships in exploratory statistical profiles, NOT calibrated cultural affiliations.","Language and foreign-born descriptors not used in the default model.",
        "Spatial smoothing assumes similar adjacent tracts; "+(f"{n_cross} cross-pilot tract pairs excluded" if within_pilot else f"{n_cross} cross-pilot tract pairs included")+"; no hard county line in model."],
      "winsor_lower":lo.tolist(),"winsor_upper":hi.tolist(),"scaler_mean":scaler.mean_.tolist(),"scaler_scale":scaler.scale_.tolist(),
      "package_versions":{"geopandas":gpd.__version__,"pandas":pd.__version__,"numpy":np.__version__,"python":platform.python_version()}}
    (OUT/"model_metadata.json").write_text(json.dumps(config,indent=2)+"\n")
    assert np.allclose(sm[valid].sum(axis=1),1)
    assert np.all((sm[valid]>=0)&(sm[valid]<=1))
    # Save an edge list for reproducible spatial analysis.
    i,j=a.nonzero(); edges=pd.DataFrame({"source_geoid":d.geoid.to_numpy()[i],"target_geoid":d.geoid.to_numpy()[j]})
    edges=edges[edges.source_geoid<edges.target_geoid]
    edges.to_parquet(OUT/"tract_adjacency.parquet",index=False)
    return d

def render(d):
    fig,axs=plt.subplots(2,2,figsize=(13,10),layout="constrained")
    for ax,(pilot,p) in zip(axs.ravel(),PILOTS.items()):
        sub=d[d.pilot==pilot].to_crs(5070)
        sub.plot(ax=ax,column="membership_entropy",cmap="magma",vmin=0,vmax=1,linewidth=0,missing_kwds={"color":"#c9c9c9"})
        sub.dissolve(by="county_fips").boundary.plot(ax=ax,color="#aab4bd",linewidth=.45,alpha=.65)
        ax.set_title(p["label"],loc="left",fontweight="bold",fontsize=13)
        ax.set_axis_off()
    fig.suptitle("American Continuum | Pilot profile overlap",fontsize=20,fontweight="bold")
    sm=plt.cm.ScalarMappable(cmap="magma",norm=plt.Normalize(0,1)); sm.set_array([])
    cb=fig.colorbar(sm,ax=axs.ravel().tolist(),orientation="horizontal",shrink=.70,pad=.025)
    cb.set_label("Normalized statistical profile entropy (0 = concentrated, 1 = evenly mixed)")
    fig.savefig(ROOT/"outputs/pilot_profile_entropy.png",dpi=160,bbox_inches="tight")
    plt.close(fig)
    
def run(k=4,alpha=.25,within_pilot=True,refit=False):
    OUT.mkdir(parents=True,exist_ok=True);(ROOT/"outputs").mkdir(exist_ok=True)
    if refit:
        src=OUT/"pilot_tracts.geoparquet"
        if not src.exists(): sys.exit(f"{src} missing; run with --download first")
        d=gpd.read_parquet(src)
    else:
        manifest()
        d=assemble()
    d=fit(d,k,alpha,within_pilot)
    d.to_parquet(OUT/"pilot_tracts.geoparquet",index=False)
    tab=pd.DataFrame(d.drop(columns="geometry"))
    tab.to_csv(OUT/"pilot_tracts.csv",index=False)
    rows=[]
    for p,sub in d.groupby("pilot"):
        good=sub[sub.model_eligible]
        rows.append({"pilot":p,"tracts":len(sub),"counties":sub.county_fips.nunique(),"population_estimate_sum":int(sub.B01003_E001.sum()),"model_eligible":len(good),"mixed_profile_tracts":int(good.mixed_profile_flag.sum()),"mean_entropy":good.membership_entropy.mean()})
    pd.DataFrame(rows).to_csv(OUT/"pilot_summary.csv",index=False)
    render(d)
    print(pd.DataFrame(rows).to_string(index=False))

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    src=parser.add_mutually_exclusive_group()
    src.add_argument("--download",action="store_true",help="Download raw source files first")
    src.add_argument("--refit",action="store_true",help="Re-fit on existing data/processed/pilot_tracts.geoparquet without raw files")
    parser.add_argument("--k",type=int,default=4)
    parser.add_argument("--alpha",type=float,default=.25)
    parser.add_argument("--cross-pilot-adjacency",action="store_true",help="Let smoothing use intersecting tracts from other pilot windows")
    args=parser.parse_args()
    if args.download: download()
    run(args.k,args.alpha,within_pilot=not args.cross_pilot_adjacency,refit=args.refit)
