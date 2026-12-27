import json
import unittest
from pathlib import Path
import numpy as np
import pandas as pd
import geopandas as gpd

ROOT=Path(__file__).resolve().parents[1]
P=ROOT/"data/processed"

class OutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=gpd.read_parquet(P/"pilot_tracts.geoparquet")
        cls.meta=json.loads((P/"model_metadata.json").read_text())
        cls.cfg=json.loads((ROOT/"config/pilots.json").read_text())

    def test_ids_geometry_and_coverage(self):
        d=self.d
        self.assertTrue(d.geoid.is_unique)
        self.assertTrue(d.geoid.str.fullmatch(r"\d{11}").all())
        self.assertTrue((d.geoid.str[:5]==d.county_fips).all())
        self.assertEqual(d.crs.to_epsg(),4326)
        self.assertTrue(d.geometry.is_valid.all())
        self.assertEqual(set(d.county_fips),{c for p in self.cfg.values() for c in p["counties"]})

    def test_probability_contract(self):
        d=self.d; valid=d.model_eligible; k=self.meta["n_components"]
        for kind in ["raw","smoothed"]:
            a=d[[f"profile_{i+1}_{kind}" for i in range(k)]]
            self.assertTrue(np.allclose(a.loc[valid].sum(axis=1),1))
            self.assertTrue(a.loc[valid].ge(0).all().all() and a.loc[valid].le(1).all().all())
            self.assertTrue(a.loc[~valid].isna().all().all())
        self.assertTrue(d.loc[valid,"membership_entropy"].between(0,1).all())
        self.assertTrue(d.loc[~valid,"membership_entropy"].isna().all())
        self.assertTrue(self.meta["fit_converged"])

    def test_acs_and_adjacency(self):
        d=self.d
        for c in [x for x in d if x.endswith("_share")]:
            self.assertTrue(d[c].dropna().between(0,1).all(),c)
        for c in [x for x in d if "_M" in x or x.endswith("_moe90_conservative")]:
            self.assertTrue(d[c].dropna().ge(0).all(),c)
        edges=pd.read_parquet(P/"tract_adjacency.parquet")
        self.assertTrue((edges.source_geoid<edges.target_geoid).all())
        self.assertFalse(edges.duplicated().any())
        lookup=d.set_index("geoid").pilot
        if self.meta.get("adjacency_within_pilot",True):
            self.assertTrue((edges.source_geoid.map(lookup)==edges.target_geoid.map(lookup)).all())
        self.assertTrue(edges.source_geoid.isin(set(d.geoid)).all() and edges.target_geoid.isin(set(d.geoid)).all())
        self.assertEqual(d.neighbor_count.sum(),2*len(edges))
    
    def test_csv_parity_and_manifest(self):
        csv=pd.read_csv(P/"pilot_tracts.csv",dtype={"geoid":str,"county_fips":str})
        self.assertEqual(csv.geoid.tolist(),self.d.geoid.tolist())
        self.assertEqual(csv.county_fips.tolist(),self.d.county_fips.tolist())
        m=pd.read_csv(ROOT/"data/reference/source_manifest.csv")
        self.assertTrue(m.sha256.str.fullmatch("[0-9a-f]{64}").all())
        self.assertTrue(m.bytes.gt(0).all())

if __name__=="__main__": unittest.main()
