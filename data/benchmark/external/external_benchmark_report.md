# External benchmark: published planning cases vs the engine

Scope: research only. No synthetic clients, no repo code or data changed. Published recommendations are treated as reference points, not ground truth. Historical inputs are kept as published; every assumption added to make a case runnable is listed per case in `external_benchmark_clients.jsonl` (`assumptions_added`, each with a reason).

## 1. Method
1. Searched for public cases carrying both client information (CI) and a recommendation (PI): vendor sample plans, practitioner journal articles, firm case studies, exam/competition cases, and press series.
2. Extracted facts and PI from each source (pdftotext / page text only; image tables were not read). Facts not in the source are listed in `missing_fields`, never filled silently.
3. Labelled `case_type` (real_anonymised, professional_hypothetical, software_sample, academic_aggregate, exam_case) and `completeness` (complete / partial / ci_only / pi_only).
4. Cases with enough facts and a US tax setting were converted to the engine's persona format (`engine_ci`) and run one at a time through `build_trace` (500 paths). Where the published plan differs from what the engine searches (e.g. SS at 70), a labelled variant run was added. The published plan was also expressed as a policy on the client's own mix so engine metrics compare like for like.
5. Compared stage by stage (`benchmark_comparison.csv`). Materiality rules: success probability gap >= 5 points, SS claim age gap >= 2 years, different Roth bracket, equity share gap >= 10 points, lifetime tax gap >= 10%.

## 2. Counts
- Cases extracted: 30 (22 professional_hypothetical, 6 software_sample, 1 real_anonymised, 1 exam_case).
- Complete CI-PI pairs: 7 (AAII-01, AAII-02, TRP-01, TRP-02, GM-01, RM-01, RM-02). Partial: 16. CI only: 5. PI only: 2.
- Cases with an `engine_ci`: 11. Base engine runs: 11. Variant runs: 9 (LPL-01 spend/retire66/save, PCV-01 retire64, AAII-01/AAII-02/RC-01 ss70, RM-01 primary, RM-02 ss70). Total 20.
- Sources registered: 27 (S01-S27), see `source_registry.csv`.
- Only one case (GM-01, Canadian) is a real anonymised case, and it cannot be run.

## 3. Per-source findings
See `source_registry.csv` notes. Most useful: Reichenstein/Meyer (JFP 2020), AAII articles, T. Rowe Price, Kitces, PCV Software sample, RightCapital sample. CFP Board case studies are conduct cases (no portfolio PI). Pfau JAN23 tables and the FPA 2025 case are CI-only. DF-01 and SP-01 have PI only. Creative Planning's balance sheet is an image.

## 4. Per-case comparison and material differences
Detail rows are in `benchmark_comparison.csv`. Summary of what differs and why:
- **KIT-01** (couple, 100% equity in IRA/Roth): published SS 70 vs engine 62 (base run). Engine also picks a 30% equity mix vs published ~77%. Engine rates the published plan at 71% success vs 92% for its own plan. Published plan cuts engine lifetime tax by about half (177.7k to 89.1k), same direction as the source.
- **KIT-02** ($10M, 22% bracket conversions): bracket agrees; engine equity 65% vs published 40%.
- **AAII-01 / AAII-02**: SS 69 vs published 70 (grid limit, not material); the ss70 variant covers the published age. Engine's conversion bracket differs (none / 12% vs 22%). AAII-02 is an all-bond illustration; engine adds 13% equity.
- **TRP-01 / TRP-02**: SS 70 agrees. TRP-02 bracket 22% vs 12%. Engine equity 41% / 13% vs published 60%. Engine rates the published plans at 66% / 91% vs 84% / 97% for its best.
- **PCV-01** (2016 vendor sample): published retire-early plan gives engine success 11% on the current plan and 6.4% when only retirement age 64 is applied; engine best is 57% with SS 70 vs published 65. Vendor reports 100% of goal. Not comparable definitions.
- **RC-01** (vendor 67% to 78% success): engine rates the current plan 48% and the proposed one 54%. Both gaps exceed 5 points; the vendor's goal definition and returns are unknown.
- **LPL-01**: vendor options "last to 90 on average"; engine success 50-57% across paths. Not a contradiction (average path vs probability).
- **RM-01 / RM-02** (Reichenstein & Meyer): SS 70 agrees for RM-01 (spouse 66 in engine). Engine picks no conversion for RM-01 vs published 22% conversions; RM-02 engine 12% vs published 24%. Source reports survivor-tax and Medicare gains the engine models only approximately.

The material differences are almost always driven by (a) allocation: the engine's frontier and capital-market assumptions vs broad asset-class targets, (b) the engine's success-probability objective vs the source's deterministic or after-tax-legacy objective, and (c) the SS grid, which covers only the client's claim age and one engine-chosen age.

## 5. Tax, date and jurisdiction differences
- The engine uses current (2026) law, RMD age 75. Sources written under pre-SECURE or TCJA-sunset assumptions (Reichenstein 2020: RMD 70.5; T. Rowe Price 2026: TCJA expiry assumed; Kitces 2015-18; PCV 2016) are therefore compared across a rule change. No current-rules variant of any historical input was created; the published inputs were kept and the differences disclosed in each case's assumptions.
- Canadian and UK cases (GM-01, SNP-01, MS-01, Snap, FOS) are outside the engine (no RRSP/TFSA/CPP/OAS) and were not run.
- The engine models health costs inside spending and ACA premiums before 65; sources mostly do not.
- Restricted-application SS strategies (RM-01) cannot be modelled.

## 6. Limitations
- Few complete CI-PI pairs (7), and almost all hypothetical. Published recommendations are marketing or teaching examples; agreement or disagreement says nothing about correctness.
- Several CI values were derived (SS from the PIA formula, allocation by renormalising); each is recorded as an assumption.
- Image-based tables (Baird, Creative Planning) could not be extracted. The Pfau article text and the full Globe and Mail series were not retrieved.
- 500 paths per run, one seed; success probabilities carry sampling noise of a few points.
- The CFP Board index URL gave 404; the PDF was used.

## 7. Large-dataset access investigation
| Dataset | Has CI | Has PI | Access |
|---|---|---|---|
| Foerster et al. (J. Finance 2017), Canadian advisor-client records, 10k+ advisors, 800k clients | yes | resulting portfolios | proprietary, NDA; only via the authors/firms |
| Stolper & Walter (RFS 2019), ~2,400 bank advisory meetings | yes | advice followed or not | proprietary bank data; no public data |
| d'Astous, Gemmo, Michaud (NBER 30205), Canadian planner vignette experiment | yes | recommendations | not public; contact authors |
| Mullainathan, Noeth, Schoar audit study (NBER 17929) | yes | advice per visit | aggregates only |
| UK Financial Ombudsman decisions | yes, narrative | the firm's advice (often criticised) | open, searchable |
| SEC/FINRA Reg BI orders; FCA and ASIC file reviews | partial | non-compliant recommendation | orders open; file-level data not public |
| SCF (Federal Reserve), HRS/RAND | yes | no | open or free registration; useful for realistic CI distributions only |
| Bogleheads / reddit portfolio reviews | self-reported | peer opinion only | open, not extracted (ToS, no professional PI) |

No large dataset with both CI and professional PI is publicly downloadable. The nearest routes are author collaboration (Foerster, d'Astous) or the UK FOS database.

## 8. Recommendations for the later synthetic set
- Seed synthetic CI from SCF/HRS distributions; keep the case-type label `synthetic`.
- Include cases where the PI is a known tax or SS action (conversion bracket, claim age) so stages 2-4 are testable.
- Widen the SS grid in tests or run ss70 variants, since a 62-70 claim comparison otherwise depends on the engine's two-age grid.
- Add a historical-law switch if comparisons against pre-2026 sources are wanted.
- Specify the success objective explicitly when comparing with vendor success percentages.

## 9. Testable stages per case
Per-case `stages_testable` in the clients file. In general: stage 1 profile, 2-4 plans (allocation, SS, conversions, withdrawal order) and 6-7 simulation/evaluator are testable for the 11 runnable cases; stage 5 (switching cost) only for cases with taxable holdings and basis; stage 8 (recommendation) allocation direction for CP-01 only; CFP cases are conduct-only.
