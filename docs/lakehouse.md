# Databricks implementation path

Suggested Unity Catalog namespace: american_continuum.research (not deployed; customize before use).

| Layer | Grain | Tables |
|---|---|---|
| Bronze | Source vintage + source file | source_manifest, acs_summary_raw, tiger_tract_raw, lodes_od_raw, survey_response_raw (controlled) |
| Silver | GEOID + vintage | tract_geometry, acs_tract_features, tract_adjacency, h3_tract_crosswalk, commuting_flows, aggregated_survey |
| Gold | GEOID or H3 cell + model version + region/profile | profile_membership, cultural_affiliation_estimate (future calibrated), transition_zone_metrics, transect_metrics |

Use the delivered GeoParquet and CSV as portable local starters. In a cloud implementation, ingest attribute CSV with explicit string GEOID, and geometry separately using supported geospatial libraries/types. H3-native functions may be useful, but do not spatially assign tract counts from point anchors. Store model metadata and features/vintage; log MLflow experiment, preprocessing, fitted model, spatial holdout metrics, alpha/K sensitivity, data hashes and artifact version. Keep respondent-level data restricted and publish only statistically adequate aggregates.

No Databricks account, cluster, catalog, repo or production environment was changed.
