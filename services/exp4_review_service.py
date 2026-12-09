"""Read-only exp4 overlay on one completed, scope-bound exp3 artifact snapshot.

No jobs, tables, cache, graph execution or source-result updates are created.
"""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

from fastapi import HTTPException

from schemas.exp4_review import Exp4Query
from schemas.exp3_quantity_evidence import Exp3QuantityScopeManifest
from schemas.multi_event import MultiEventArtifactManifest, MultiEventCandidateSummary
from services.exp4_rank_v2 import load_quantity_evidence, rerank
from services.exp4_review import load_review_input, require, review_units
from services.track1_scoring_exp3 import SCORE_VERSION_EXP3


class Exp4ReviewService:
    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)

    def compute(self, job_id: str, query: Exp4Query):
        """Use mode=ro (including WAL), not immutable=1 on a live product DB."""
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                job = db.execute("SELECT * FROM mei_artifact_jobs WHERE job_id=?", (job_id,)).fetchone()
                if job is None:
                    raise HTTPException(404, detail={"code": "MULTI_EVENT_JOB_NOT_FOUND"})
                # The authenticated Spring caller supplies its server-owned scope.
                stored = json.loads(job["manifest_json"])
                expected = {"tenantId": query.tenant_id, "supplierNamespace": query.supplier_namespace,
                            "ledgerVersionSetDigest": query.ledger_version_set_digest,
                            "hmacKeyVersion": query.hmac_key_version}
                if any(stored.get(key) != value for key, value in expected.items()):
                    raise HTTPException(404, detail={"code": "MULTI_EVENT_JOB_NOT_FOUND"})
                if job["status"] != "COMPLETED":
                    raise HTTPException(409, detail={"code": "RESULT_NOT_AVAILABLE"})
                manifest = MultiEventArtifactManifest.model_validate(stored)
                if manifest.score_version != SCORE_VERSION_EXP3 or manifest.exp3_stage != "E1_E2_E3":
                    raise HTTPException(409, detail={"code": "EXP4_REQUIRES_FULL_EXP3"})
                require(job["algorithm_version"].split(";")[0] == "gds-2.6.6", "unexpected GDS source")
                require(job["input_record_count"] == job["processed_record_count"] == manifest.record_count,
                        "source row count mismatch")
                require(job["supplier_namespace"] == manifest.supplier_namespace
                        and job["hmac_key_version"] == manifest.hmac_key_version, "source identity mismatch")
                require(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "sqlite integrity")
                fixed = {scope.key: scope for scope in manifest.ledger_scopes}
                scopes = {}
                for row in db.execute("SELECT * FROM mei_artifact_scopes WHERE job_id=?", (job_id,)):
                    key = (row["event_id"], row["performance_id"], row["ledger_version_id"])
                    require(key in fixed and json.loads(row["scope_json"]) == fixed[key].model_dump(mode="json", by_alias=True),
                            "stored scope mismatch")
                    scopes[row["scope_id"]] = key
                require(set(scopes.values()) == set(fixed), "stored scope coverage mismatch")
                # Recheck provenance before applying unchanged research eligibility rules.
                for row in db.execute("SELECT * FROM mei_artifact_exp3_quantity_scopes WHERE job_id=?", (job_id,)):
                    item = Exp3QuantityScopeManifest.model_validate_json(row["manifest_json"])
                    require(row["scope_id"] in scopes, "unknown quantity scope")
                    require((item.analysis_id, item.tenant_id, item.supplier_namespace, item.hmac_purpose,
                             item.hmac_key_version, item.analysis_start_at, item.analysis_end_at)
                            == (manifest.analysis_id, manifest.tenant_id, manifest.supplier_namespace, manifest.hmac_purpose,
                                manifest.hmac_key_version, manifest.analysis_start_at, manifest.analysis_end_at),
                            "quantity provenance mismatch")
                    require((item.event_id, item.performance_id, item.ledger_version_id) == scopes[row["scope_id"]],
                            "quantity scope identity mismatch")
                    require(item.policy_snapshot_id == fixed[scopes[row["scope_id"]]].policy_snapshot_id,
                            "quantity policy snapshot mismatch")
                raw, witness = load_review_input(db, job_id)
                candidate_scopes, evidence = load_quantity_evidence(db, job_id)
                for item in raw:
                    summary = MultiEventCandidateSummary.model_validate(item["summary"])
                    require(summary.candidate_id == item["candidateId"]
                            and summary.score_version == manifest.score_version
                            and summary.projection_version == manifest.projection_version
                            and summary.priority_band == item["priorityBand"], "candidate provenance mismatch")
                    require({s.key for s in summary.source_scopes}
                            == {scopes[sid] for sid in candidate_scopes.get(item["candidateId"], ())},
                            "candidate source scope mismatch")
                ranked = rerank(review_units(raw, witness), candidate_scopes, evidence)
                return raw, ranked
        except HTTPException:
            raise
        except (sqlite3.Error, OSError):
            raise HTTPException(503, detail={"code": "EXP4_SOURCE_UNAVAILABLE"}) from None
        except (RuntimeError, ValueError, KeyError, TypeError, AttributeError) as exc:
            code = "EXP4_COMPUTATION_BUDGET_EXCEEDED" if isinstance(exc, RuntimeError) and "budget" in str(exc) else "EXP4_INPUT_INTEGRITY_FAILED"
            raise HTTPException(422, detail={"code": code}) from None

    def page(self, job_id: str, query: Exp4Query, review_id: str | None = None, *, sources=False):
        raw, ranked = self.compute(job_id, query)
        if review_id is None:
            rows = [dict(rank=index, **{k: v for k, v in unit.items() if k != "accounts"})
                    for index, unit in enumerate(ranked, 1)]
        else:
            unit = next((unit for unit in ranked if unit["candidateId"] == review_id), None)
            if unit is None:
                raise HTTPException(404, detail={"code": "EXP4_REVIEW_UNIT_NOT_FOUND"})
            originals = {item["candidateId"]: item["summary"] for item in raw}
            rows = [originals[cid] for cid in unit["sourceCandidateIds"]] if sources else unit["accounts"]
        offset = 0 if query.cursor is None else int(query.cursor)
        if offset > len(rows):
            raise HTTPException(422, detail={"code": "INVALID_CURSOR"})
        records = rows[offset:offset + query.limit]
        result = dict(jobId=job_id, ledgerVersionSetDigest=query.ledger_version_set_digest,
                      cursor=query.cursor, nextCursor=str(offset + len(records)) if offset + len(records) < len(rows) else None,
                      totalCount=len(rows), records=records)
        if review_id is not None:
            result["candidateId"] = review_id
        return result
