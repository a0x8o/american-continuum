# Research design: from statistical overlap to cultural affiliation

## Target estimand
For place i and candidate regional identity r, estimate p(i,r), the expected relative affiliation reported by a resident sampled from a clearly defined target population when asked to allocate 100 points across multiple identities (including "other" or "none"). The vector sums to one by survey construction; if asking independently about multiple identities instead, use independent probabilities which need not sum to one. Never interpret the estimate as an identity assigned to a person.

**Distinguish three quantities:** (1) mixture/overlap in identities, (2) uncertainty from sparse evidence and model parameters, and (3) geographic gradient in the expected affiliations. A high entropy score can be real mixture even when precisely estimated. Conversely uncertainty can be high in a location that is usually single-affiliation.

## Baseline implemented
Features: log(1 + population/km²), fraction born in current state, fraction aged 1+ in same house a year ago, fraction aged 1+ moved from another state. Pooled, unweighted, valid pilot tracts, clipping at pooled 1st/99th percentiles, standardized, GMM K=4 with full covariance. GMM raw posterior component weights are meaningful only under its feature model. Component ordering is by fitted log-density; labels are arbitrary. For eligible tract i, a simple smoothing step blends its own vector with the mean of eligible tracts that intersect its boundary (25% weight; same pilot by default, all pilots with --cross-pilot-adjacency). Simplified geometry may introduce missing/spurious contacts. Report both raw and smoothed vectors. Entropy = -sum(p log p)/log(K). The smoothed output is a heuristic convex combination rather than a posterior from a fitted spatial probability model. Do not treat it as a calibrated posterior.

The model currently does not propagate ACS sampling error through the mixture or include survey data, LODES connectivity or historical context. Density dominates some profiles, and state-of-birth may induce state-border effects in the feature itself. These are hypotheses to stress-test, not findings on cultural identity.

## Four pilots and falsifiable hypotheses
| Pilot | Candidate affiliations (not labels) | Test design |
|---|---|---|
| San Antonio | Texas Heartland, Rio Grande / Tejano, Southwest, Southern Great Plains | Austin–New Braunfels–San Antonio–Pleasanton–Cotulla–Laredo. Test whether locally reported Tejano/South Texas and Central Texas affiliations overlap across Bexar and Medina/Atascosa rather than flip at county lines. Add commuting and cultural-historical evidence. |
| Northern Virginia | Washington metro, Mid-Atlantic, Chesapeake, Piedmont, Appalachian foothills | Washington–Arlington–Tysons–Leesburg–Purcellville–Winchester; Fairfax–Manassas–Fredericksburg. Test DC labor-market gradient versus historical and self-reported Virginia regional identity. |
| Buffalo | Great Lakes, Western/Upstate New York, Upper Appalachia | Cleveland–Erie–Dunkirk–Buffalo–Batavia–Rochester. Test Great Lakes affiliation separately from Upstate identity, dialect and industrial/labor networks. Do not assume exclusivity or use the state boundary as truth. |
| Maryland–Pennsylvania | Chesapeake, Mid-Atlantic, Upper Appalachia, Pennsylvania Dutch / Susquehanna | Baltimore–York, Frederick–Gettysburg–Harrisburg, Hagerstown–Chambersburg. Compare actual state-line discontinuity to gradients in nearby parallel transects. Control for urban proximity and terrain. |

Kapuvari's map is an interpretive prior, not a validated dataset; regional vocabulary will be revised with local respondents. Treat "Western NY" as a nested/overlapping regional identity rather than force it into a Midwest/Northeast dichotomy.

## Next data sprint
1. LODES 2024 v8.5 OD main and aux files, all pilot states. OD records use workplace and home census block IDs; join via explicit geographic vintage/crosswalk, aggregate to tract pairs, preserve cross-state commuters and coverage caveats. Filter pairs only after combining files. Compare flow-normalized adjacency to geographic adjacency. Do not interpret work ties as cultural identity.
2. Additional ACS tables for commuting mode/duration and urban/rural references, historical migration flows, place-level public cultural institution GIS, and credible historical boundary/reference datasets, with licensing review.
3. Separate dialect/cultural survey evidence from language-at-home counts. Collect anonymous, opt-in, multiple-identity self-report and pretest regional names, with representative or clearly weighted recruitment across each transect. Avoid inference about sensitive characteristics of individuals or communities based on proxies.
4. Use true tract polygons and Census blocks/population to allocate extensive counts to H3 via areal or dasymetric weights; preserve totals; compute ratios from allocated numerators/denominators, not averages of rates. A resolution-7 anchor is currently just a point index. Use alternative resolutions for robustness.
5. Fit spatial hierarchical multinomial/Dirichlet model (or independent multi-label logistic model) with a spatial graph prior and explicit observation/survey error. Permit discontinuities where data support them; use transport and commute ties as explanatory structure. Incorporate prior map hypothesis softly, compare no-prior fit.
6. Validate using spatially blocked holdouts, held-out survey observations, calibration/reliability diagrams, Brier/log loss, bootstrap uncertainty, regional and urban/rural stratification, alternative K/alpha, feature ablation (especially state-of-birth) and alternative spatial scales. Run sensitivity to survey question wording and sampling. Publish a posterior interval layer plus an overlap/entropy layer and gradient layer. 
7. Compare model to a hard-county baseline using the same held-out identity data. If original county-region assignments become available with permission, use them only as a benchmark. Otherwise do not reconstruct missing original assignments.
 
## Map products
- Individual affiliation surfaces (one color per identity and intensity for probability)
- Leading affinity + next-largest affinity (never suppress alternatives)
- Normalized entropy/mixture and independent uncertainty intervals
- Directional transects and gradient magnitude, showing where transitions occur
- County labels for orientation only; confidence mask for poorly observed blocks/cells

This is a research prototype, not a claim that cultural regions can be objectively determined by demographics.
