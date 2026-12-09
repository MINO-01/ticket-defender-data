# exp4 v2 investigation review ranking

This is a read-only postprocessing model on a completed full exp3 artifact job.
It creates no new GDS community, job, state, table or persisted result. Existing
exp2/exp3 generation, weights, hub handling, candidate IDs, scores, bands and
evidence endpoints are unchanged. A request computes against one SQLite read
transaction (`mode=ro`, including WAL). Each page is recomputed; no cache is added.

## Pinned implementation basis

- Source commit: `7702f0f38c6e8ae06d6b035ead7900a30f22f9ca`.
- Grouping version: `exp4-minimal-review-v1`.
- Score version: `exp4-v2-verified-excess-rank`.
- Research grouping SHA-256: `b2ba17a249c8506a9fe46eeff87a40988c488302e6453e0542fe10544ec2a548`.
- Research ranking SHA-256: `f8843d15cc0e460f32fae8e90d4dcb44557a8f6e83b6329fd0b64554deb9f922`.
- DESIGN SHA-256: `76093ea6539a9f0b5b326fbfcee3d392f50441280c9d053340d759c51e9b004d`.

`services/exp4_review.py` and `services/exp4_rank_v2.py` preserve the research
calculation functions. File/export helpers are omitted; database loaders receive
the same read-only connection. The research-only 5,000-row assertion is replaced
by the product manifest's unchanged 1 to 400,000 row contract and exact processed
row reconciliation. GDS 2.6.6, full `E1_E2_E3`, completed status, immutable scope
binding and stored quantity provenance are checked before calculation. No other
model is silently reinterpreted as exp4.

## Fixed algorithm

1. Order original candidates by score descending, then candidate ID ascending.
2. Candidates are compatible only when they share at least two accounts, one is
   a subset of the other or intersection/union is at least 0.5, and they share
   an identical `(signal, token, accountA, accountB)` witness. A witness must be
   observed in at least two distinct performances within each candidate's source
   scopes. Only existing post-hub, post-GDS evidence groups for refund account,
   phone, device and address signals qualify. Tokens remain internal.
3. Insert into the first group compatible with every existing member. Do not
   apply transitive merging. Keep sorted union members, original candidate IDs,
   original scores and the representative candidate's original band.
4. Set `S_v1 = max(original candidate scores in the review unit)`. Use only the
   union of those original candidates' source scopes, not every selected scope.
5. A scope can supply excess evidence only when snapshot completeness, net
   cancellation handling, deduplication, source version/time and confirmed
   positive integer policy limit meet the unchanged research rules. Claimed
   complete quantities must reconcile with active rows and manifest totals.
   Integrity errors fail the request instead of supplying clean findings.
6. An account counts once when its verified active quantity is strictly greater
   than the limit in any eligible source scope. Repeated excess across distinct
   `(eventId, performanceId)` pairs is reported separately, without extra weight.
7. `E = accountsWithVerifiedExcess / memberCount`.
   `S4 = round(0.5 * S_v1 + 0.5 * E, 4)` using Python's unchanged rounding.
8. Order by `S4` descending, `S_v1` descending, then review unit ID ascending.

The `review-` ID is SHA-256 of the compact JSON array of sorted original candidate
IDs, exactly as in research. Original `multi-` IDs are preserved. Budgets remain
10,000 candidates, 2,000,000 grouping comparisons, a separate 2,000,000 evidence
pair operation budget, and 400,000 quantity rows. Exceeding a budget fails the
whole request; no candidate is dropped to fit a budget.

Missing policy/quantity cannot create positive evidence. `E` still divides by
all review members. Status is `UNAVAILABLE`, `PARTIAL_OBSERVED_LOWER_BOUND` or
`COMPLETE_SOURCE_SCOPE_EVIDENCE`, with the exact research interpretation. An
unavailable `E=0` yields `S4=S_v1/2` and does not establish absence of excess.
The evidence fraction and score are investigation aids, not misconduct probabilities.

`priorityBand` is retained only as inherited original audit metadata, explicitly
marked `priorityBandMeaning=INHERITED_V1_SOURCE_BAND_NOT_V2_BAND`. Do not apply
exp2/exp3 HIGH/MEDIUM/LOW thresholds to `S4`. Original L/G/B/Q/R remain accessible
through the source candidates; they are not recalculated for a review union.

## Additive internal API

All endpoints require the existing `X-TD-Track1-Key` authentication. Spring must
authorize the entire original run before supplying server-owned query bindings:
`tenantId`, `supplierNamespace`, `ledgerVersionSetDigest`, `hmacKeyVersion`.
All four must match the stored manifest on every request. A job ID alone does
not authorize these reads. Data does not replace Spring's user authorization.

Base: `/api/v2/multi-event/jobs/{jobId}/exp4/review-units`

| Method | Suffix | Response |
|---|---|---|
| GET | none | Ranked review units without account identifiers |
| GET | `/{reviewId}/members` | Sorted union account HMACs, internal Spring use only |
| GET | `/{reviewId}/sources` | Unchanged original candidate summaries in research source order |

Pagination uses optional `cursor` and `limit` (default 100, maximum 500). Response
envelopes contain `jobId`, `ledgerVersionSetDigest`, `scoreVersion`,
`groupingVersion`, `cursor`, `nextCursor`, `totalCount`, and `records`.
Member/source envelopes additionally contain `candidateId` for the review unit.
Review records include absolute `rank`, `score`, `v1Score`, `sourceCandidateIds`,
`sourceScores`, representative ID, inherited band meaning and every research
`scoreBreakdownV2` counter/status.

Use each source's original ID with the existing `/results/{candidateId}/members`,
`member-reasons` and `relationships` endpoints. Do not attach a source relation
to every union member or invent a relation between original candidates.

| Status | Code | Meaning |
|---|---|---|
| 404 | `MULTI_EVENT_JOB_NOT_FOUND` | Missing job or mismatched query binding |
| 404 | `EXP4_REVIEW_UNIT_NOT_FOUND` | Unit absent from this job |
| 409 | `RESULT_NOT_AVAILABLE` | Source job not completed |
| 409 | `EXP4_REQUIRES_FULL_EXP3` | Source is exp2 or partial exp3 |
| 422 | `EXP4_INPUT_INTEGRITY_FAILED` | Stored provenance/data failed validation |
| 422 | `EXP4_COMPUTATION_BUDGET_EXCEEDED` | Unchanged research budget exceeded |
| 422 | `INVALID_CURSOR` | Offset exceeds result size |
| 503 | `EXP4_SOURCE_UNAVAILABLE` | Database cannot be read |

Malformed requests use the existing sanitized artifact validation response.
Failures are never returned as an empty successful page.

## Verification and minimal consumer follow-up

The 26 pinned research tests are preserved with import-path changes only. API
tests reuse existing small unit fixtures and cover source preservation, paging,
authentication, scope isolation, budget and integrity failures. No new independent
evaluation dataset is introduced.

`scripts/verify_exp4_equivalence.py` takes explicit private `--package`, `--run-a`,
`--run-b`, `--research-output` and new `--output` directories. It checks package
hashes and calculation AST identity, compares all R8 members/IDs/scores/order/
evidence, preserves source DB hashes, then checks frozen historical metrics with
the existing scorer. Outputs are aggregate-only and remain outside Git. A's goal
achievement and B's goal failure must both be reproduced. These are development
equivalence checks, not an independent effectiveness evaluation or product E2E.

Backend follow-up can reuse the completed exp3 run and current authorization:
proxy these three reads, bind the server scope, retain distinct exp4 DTOs, and
convert internal HMACs to opaque browser member references. No new analysis job
or MySQL schema is necessary for an on-demand exp4 view. Validate exp4 scores
separately from the existing L/G/B and band checks.

Frontend follow-up can add an exp4 view on a completed exp3 run, show `S4`,
`S_v1`, `E` and evidence status, and link original candidates to existing details
and relationship graphs. Treat `review-` IDs separately from `multi-` IDs and
preserve server order. Backend and Frontend are unchanged in this Data change.
