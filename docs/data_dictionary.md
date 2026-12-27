# Data dictionary and grain
One row per 2024 Census tract (11-digit string geoid), with a pilot tag. County FIPS is a 5-digit string; preserve leading zeros. ACS uses geographic key 1400000US + geoid. Census cartographic land area is square meters and geometry is EPSG:4326 after reprojection.

## Source columns
Columns of form TABLE_E### are ACS estimates; TABLE_M### are associated 90% margins of error. Negative special Census values are made null (including suppressed/unavailable and not-applicable margins). Estimates/MOEs are not imputed. Tables:
- B01003 001 total population
- C16001 001 population age 5+; 002 English only; 003 Spanish; 006 French/Haitian/Cajun; 009 German/other West Germanic; 012 Russian/Polish/other Slavic
- B05002 001 total; 002 native; 003 born in current state; 004 born in other US state; 005 Northeast, 006 Midwest, 007 South, 008 West (other-state native birth); 013 foreign born
- B07003 001 population age 1+; 004 same house; 007 moved within county; 010 moved from different county in same state; 013 different state; 016 abroad 
- Official group-level JSON metadata and upstream links are in data/reference. Group labels identify detailed subcategories; e.g. born_in_midwest_share refers only to other-state US-born Midwest, not all people born in the Midwest.

## Derived columns
- *_share: selected count divided by the relevant table's universe, fraction 0–1; null if denominator zero or unavailable.
- *_moe90_conservative: sqrt(MOE_num² + (share × MOE_den)²) / denominator. Approximate conservative ratio MOE; no survey covariance is modeled. MOE may exceed 1; no clipping. Missing source MOE yields missing ratio MOE.
- population_density_km2: population / (land_m2 / 1e6); log_population_density = log1p(density).
- lon, lat: representative internal polygon point. h3_r7_anchor: corresponding H3 cell; many tracts may share a cell, not area-allocated.
- model_eligible: population >=100 and all four model features available.
- profile_N_raw: fitted GMM component responsibility; smoothed is heuristic graph blend. Values probabilities only in model context, not cultural identity; missing for ineligible tracts.
- dominant_profile: largest smoothed weight; no cultural name.
- max_profile_membership: largest smoothed weight.
- membership_entropy: normalized Shannon entropy of smoothed vector 0–1; measures overlap/ambiguity of statistical profiles, not posterior parameter uncertainty.
- mixed_profile_flag: max smoothed membership below 0.75 (arbitrary).
- neighbor_count, eligible_neighbor_count: number of intersecting tracts (excluding itself) in same pilot, all/eligible (all pilots when run with --cross-pilot-adjacency).
- Geometry is simplified and does not represent finer within-tract variation. County extent used for pilot selection only. Population fields are estimates, not exact enumeration.
