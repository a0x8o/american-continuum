# American Continuum
## Probabilistic cultural geography — public-data research starter, v0.1

**Research question:** Can regional affiliation be measured as overlapping, spatially continuous cultural affinities rather than exclusive assignments to administrative counties?

This independent research prototype takes Trevor Kapuvari's *37 Americas* map (provided as a reference image) as a **set of hypotheses**, not as ground truth or training labels. The map itself is not redistributed. Four deliberately broad, configurable pilot windows cover San Antonio, Northern Virginia, Buffalo and the Maryland–Pennsylvania border. Their county lists define the study extent ONLY: no county or state boundaries constrain memberships within each window.

### What is actually included

- Real 2020–2024 ACS detailed-table observations at 5,045 census tracts across 85 counties and county equivalents, in six states and DC. 5,013 tracts pass the exploratory model's minimum-population and completeness rules.
- Matching 2024 Census 1:500,000 cartographic tract geometries, in EPSG:4326, with land area and representative internal point.
- Four ACS tables, with selected original count estimates and 90% margins of error retained; derived proportions have deliberately conservative approximate ratio margins of error.
- H3 resolution 7 anchor identifiers. These are **point indexes**, not gridded population observations or a tract-to-cell overlay.
- A reproducible exploratory Gaussian mixture model (GMM), raw memberships, one graph-smoothing step, entropy, mixed-profile flag and graph edge list.
- A source manifest with exact download URLs, bytes and SHA-256 for every raw source; original national raw bulk files are omitted from the ZIP to keep it practical, but can be downloaded by the pipeline without an API key.
- A genuine computed four-panel diagnostic map; no invented culture labels or synthetic observations.

### Quick start

Requires Python 3.12 (tested), internet access for download and about 250 MB disk space for raw files. On macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # or -r requirements.lock for exact pins
# Existing computed outputs are available immediately. Verify them:
python -m unittest discover -s tests -v
# Optional sensitivity experiment on existing processed tracts — no raw
# download needed. Writes over processed outputs, so copy the project
# first if you want to preserve the reference run:
python src/pipeline.py --refit --k 5 --alpha 0.10
# Same, but let smoothing use intersecting tracts across pilot windows:
python src/pipeline.py --refit --cross-pilot-adjacency
# Re-download raw files and rebuild all outputs from scratch:
python src/pipeline.py --download
python -m unittest discover -s tests -v
```

### Continental (CONUS) build

`--conus` expands coverage to all 48 contiguous states plus DC (~3,230
county-equivalents, ~83,500 tracts) using the same 2024 cartographic state
tract files — Census does not publish per-county tract packages in TIGER2024,
so county-by-county results are delivered as a rollup output instead:

```bash
python src/pipeline.py --download --conus   # writes data/processed/conus/
```

Outputs: `tracts.{csv,geoparquet}` (tract-level; gitignored — over GitHub's
100MB file limit), `counties.csv` (population-weighted memberships per
county-equivalent — the county-by-county deliverable), `tract_adjacency.parquet`,
`conus_summary.csv`, `model_metadata.json` and `outputs/conus_profile_entropy.png`.

### Website

```bash
python src/export_site.py            # pilots → GeoJSON
python src/export_site.py --conus    # CONUS → PMTiles (requires tippecanoe)
```

Serve `site/` statically. PMTiles need a server that honors HTTP Range
requests (GitHub Pages does). The live map layers counties at low zoom
(population-weighted rollup) and tracts from zoom 9.

### Repository guide

| Path | Purpose |
|---|---|
| config/pilots.json | Explicit study window FIPS and candidate cultural hypotheses |
| src/pipeline.py | Download, provenance, join, transformation, adjacency, modeling and render |
| data/reference/source_manifest.csv | Actual upstream download provenance and SHA-256 hashes |
| data/reference/source_registry.csv | Acquired and prioritized candidate sources |
| data/reference/*.json | Official ACS variable labels |
| data/processed/pilot_tracts.csv | Readable tract-level data without geometry |
| data/processed/pilot_tracts.geoparquet | Same features and model output plus native geometry |
| data/processed/tract_adjacency.parquet | Undirected Queen-style intersection edges |
| data/processed/profile_centers.csv | Fitted profile means in source units (density back-transformed) |
| data/processed/model_metadata.json | Estimator settings, features, scaling and convergence |
| data/processed/pilot_summary.csv | Counts, population estimate sum and overlap diagnostics |
| outputs/pilot_profile_entropy.png | Computed four-pilot overlap map |
| docs/research_design.md | Formal next-stage methodology and pilot hypotheses |
| docs/data_dictionary.md | Field definitions and uncertainty notes |
| docs/lakehouse.md | Databricks-ready design, not provisioned |
| tests/test_outputs.py | Integrity and reproducibility checks |
| data/processed/conus/counties.csv | CONUS county-equivalent rollup: weighted memberships, entropy, dominance |
| src/export_site.py | Rebuilds site/data/* web assets (GeoJSON for pilots, PMTiles for CONUS) |
| site/ | Static website (MapLibre GL + PMTiles); deployed via GitHub Pages |
| requirements.lock | Pinned resolver output for reproducible installs (uv pip compile) |

### Reference run

| Pilot | Counties | Tracts | Eligible | Mixed profile | Mean normalized entropy |
|---|---:|---:|---:|---:|---:|
| San Antonio | 21 | 966 | 960 | 328 | 0.422 |
| Northern Virginia | 25 | 1,421 | 1,411 | 265 | 0.298 |
| Buffalo / Lake Erie | 19 | 1,363 | 1,350 | 271 | 0.312 |
| Maryland–Pennsylvania | 20 | 1,295 | 1,292 | 425 | 0.415 |

A mixed-profile flag is an arbitrary diagnostic (maximum smoothed membership below 0.75), **not** proof of multicultural identity or a cultural boundary. These counts are unweighted tract counts. The four-component model is a starting statistical baseline, trained on pooled pilot tracts, not a nationwide model, and not four cultural regions. No identity inference is made about individuals. Use observed self-identification, dialect, shared activities and functional networks to validate or reject region hypotheses.

### Attribution
Census Bureau ACS public summary files and Census cartographic boundaries; see manifest for exact source URLs. User-provided map credited to Trevor Kapuvari. Baseline methodology and code are independent. No affiliation with Census Bureau or the map's author is implied.
