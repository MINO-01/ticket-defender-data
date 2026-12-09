"""Reuse the existing small artifact fixtures; no new evaluation dataset or GDS run."""

from collections import Counter
import hashlib
import json
import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from core.dependencies import get_exp4_review_service
from main import app
from schemas.multi_event import MultiEventArtifactManifest
import services.exp4_review as review
import services.exp4_rank_v2 as rank
from services.multi_event_artifact_jobs import MultiEventArtifactJobRepository
from tests.test_multi_event_artifact_jobs import _artifact, _exp3_quantity_sidecar, _hash, _scopes, _ticket


@pytest.fixture
def completed(tmp_path, monkeypatch):
    # Same overlapping phone/device candidates as the pre-existing artifact worker test.
    scopes = _scopes()
    rows = []
    for scope in scopes:
        rows.extend(_ticket(scope, account, ordinal, ordinal) for ordinal, account in enumerate("abc", 1))
        rows.extend(_ticket(scope, account, ordinal, ordinal, phoneHash=None, deviceIdHash=_hash("d"))
                    for ordinal, account in enumerate("ab", 4))
    raw, base = _artifact(scopes, rows)
    sidecar, exp3 = _exp3_quantity_sidecar(base)
    lines = [json.loads(line) for line in sidecar.splitlines()]
    quantities = [line for line in lines if line["recordType"] == "EXP3_ACCOUNT_QUANTITY_EVIDENCE"]
    lines = [line for line in lines if line["recordType"] != "EXP3_ACCOUNT_QUANTITY_EVIDENCE"]
    for scope in scopes:
        counts = Counter(row["accountId"] for row in rows if row["performanceId"] == scope["performanceId"])
        m = next(line for line in lines if line["recordType"] == "EXP3_QUANTITY_SCOPE_MANIFEST"
                 and line["performanceId"] == scope["performanceId"])
        m.update(expectedAccountCount=3, expectedActiveSourceRowCount=5,
                 expectedTicketUnitRowCount=5, expectedActualTicketQuantity=5)
        template = next(line for line in quantities if line["performanceId"] == scope["performanceId"])
        lines.extend(dict(template, accountHmac=account, activeSourceRowCount=count,
                          ticketUnitRowCount=count, actualTicketQuantity=count) for account, count in counts.items())
    sidecar = b"".join(json.dumps(line).encode() + b"\n" for line in lines)
    payload = exp3.model_dump(mode="json", by_alias=True)
    payload.update(scoreVersion="score-v3-exp3-continuity",
                   projectionVersion="projection-v3-exp3-continuity-ipwindow-2offset")
    payload["exp3QuantityEvidenceArtifact"].update(sha256=hashlib.sha256(sidecar).hexdigest(), recordCount=len(lines))
    manifest = MultiEventArtifactManifest.model_validate(payload)
    repository = MultiEventArtifactJobRepository(tmp_path / "artifact.sqlite")
    job = repository.create("exp4-existing-fixture", manifest).job_id
    assert repository.start(job)
    repository.ingest(job, [raw], manifest)
    repository.ingest_exp3_quantity_evidence(job, [sidecar], manifest, manifest.exp3_quantity_evidence_artifact)
    repository.prepare_exp3_features(job, manifest)
    repository.prepare_projected_tokens(job)
    for scope in repository.scope_rows(job):
        accounts = repository.account_page(job, scope["scope_id"], 0, 500)
        repository.add_community_batch(job, scope["scope_id"], [(row["account_id"], 1) for row in accounts])
    algorithm = "gds-2.6.6;" + manifest.projection_version + ";" + manifest.score_version
    repository.build_results(job, manifest, algorithm)
    repository.transition(job, "COMPLETED", algorithm=algorithm)
    monkeypatch.setenv("TRACK1_INTERNAL_SHARED_SECRET", "synthetic-exp4-internal-test-" + "x" * 32)
    monkeypatch.setenv("TRACK1_BULK_STATE_DB", str(repository.path))
    return repository, manifest, job


def params(manifest, **extra):
    return {"tenantId": manifest.tenant_id, "supplierNamespace": manifest.supplier_namespace,
            "ledgerVersionSetDigest": manifest.ledger_version_set_digest,
            "hmacKeyVersion": manifest.hmac_key_version, **extra}


def request(client, job, manifest, suffix="", **extra):
    return client.get(f"/api/v2/multi-event/jobs/{job}/exp4/review-units{suffix}",
                      params=params(manifest, **extra),
                      headers={"X-TD-Track1-Key": "synthetic-exp4-internal-test-" + "x" * 32})


def test_api_ranking_members_sources_and_original_evidence_unchanged(completed):
    repository, manifest, job = completed
    before_bytes = repository.path.read_bytes()
    before_candidates = repository.candidate_page(job, None, 500).model_dump(mode="json", by_alias=True)
    with TestClient(app) as client:
        response = request(client, job, manifest, limit=1)
        assert response.status_code == 200
        page = response.json()
        assert page["scoreVersion"] == rank.VERSION
        assert page["totalCount"] == 1
        unit = page["records"][0]
        assert unit["rank"] == 1 and unit["candidateId"].startswith("review-")
        assert len(unit["sourceCandidateIds"]) == 2
        assert unit["v1Score"] == max(item["score"] for item in unit["sourceScores"])
        assert unit["score"] == round(unit["v1Score"] / 2, 4)
        assert unit["scoreBreakdownV2"]["quantityEvidenceStatus"] == "UNAVAILABLE"
        assert unit["priorityBandMeaning"] == "INHERITED_V1_SOURCE_BAND_NOT_V2_BAND"
        assert "accounts" not in unit
        members = request(client, job, manifest, f"/{unit['candidateId']}/members", limit=2).json()
        tail = request(client, job, manifest, f"/{unit['candidateId']}/members", cursor=members["nextCursor"]).json()
        assert members["records"] + tail["records"] == [_hash(account) for account in "abc"]
        sources = request(client, job, manifest, f"/{unit['candidateId']}/sources", limit=1).json()
        next_sources = request(client, job, manifest, f"/{unit['candidateId']}/sources", cursor=sources["nextCursor"]).json()
        originals = sources["records"] + next_sources["records"]
        assert [item["candidateId"] for item in originals] == unit["sourceCandidateIds"]
        by_id = {item["candidateId"]: item for item in before_candidates["records"]}
        assert originals == [by_id[cid] for cid in unit["sourceCandidateIds"]]
        for original in originals:
            assert repository.relationship_page(job, original["candidateId"], None, 500).total_count > 0
        assert _hash("d") not in response.text
    assert repository.candidate_page(job, None, 500).model_dump(mode="json", by_alias=True) == before_candidates
    assert repository.path.read_bytes() == before_bytes


@pytest.mark.parametrize("field,value", [
    ("tenantId", str(uuid4())), ("supplierNamespace", "another-supplier"),
    ("ledgerVersionSetDigest", "f" * 64), ("hmacKeyVersion", "other-key-version"),
])
def test_every_exp4_view_requires_matching_server_scope(completed, field, value):
    _, manifest, job = completed
    with TestClient(app) as client:
        for suffix in ("", "/review-" + "a" * 64 + "/members", "/review-" + "a" * 64 + "/sources"):
            assert request(client, job, manifest, suffix, **{field: value}).status_code == 404


def test_auth_and_validation_run_before_service_and_never_echo_input(monkeypatch):
    monkeypatch.setenv("TRACK1_INTERNAL_SHARED_SECRET", "synthetic-exp4-internal-test-" + "x" * 32)
    def unused():
        raise AssertionError("invalid requests must not compute exp4")
    app.dependency_overrides[get_exp4_review_service] = unused
    try:
        with TestClient(app) as client:
            url = f"/api/v2/multi-event/jobs/{uuid4()}/exp4/review-units"
            assert client.get(url).status_code == 401
    finally:
        app.dependency_overrides.clear()
    with TestClient(app) as client:
        response = client.get(url, params={"tenantId": "PRIVATE_INPUT_SENTINEL"},
                              headers={"X-TD-Track1-Key": "synthetic-exp4-internal-test-" + "x" * 32})
        assert response.status_code == 422
        assert "PRIVATE_INPUT_SENTINEL" not in response.text


@pytest.mark.parametrize("status", ["QUEUED", "RUNNING", "FAILED", "INPUT_REJECTED", "INTERRUPTED"])
def test_unfinished_or_failed_source_never_becomes_empty_success(completed, status):
    repository, manifest, job = completed
    with sqlite3.connect(repository.path) as db:
        db.execute("UPDATE mei_artifact_jobs SET status=? WHERE job_id=?", (status, job))
    with TestClient(app) as client:
        assert request(client, job, manifest).status_code == 409


@pytest.mark.parametrize("field,value", [
    ("tenantId", str(uuid4())), ("supplierNamespace", "another-supplier"),
    ("analysisId", str(uuid4())), ("hmacKeyVersion", "another-key"),
    ("analysisStartAt", "2025-11-01T00:00:00Z"), ("eventId", "other-event"),
])
def test_stored_quantity_scope_contamination_is_rejected(completed, field, value):
    repository, manifest, job = completed
    with sqlite3.connect(repository.path) as db:
        m = json.loads(db.execute("SELECT manifest_json FROM mei_artifact_exp3_quantity_scopes WHERE job_id=? AND scope_id=0", (job,)).fetchone()[0])
        m[field] = value
        db.execute("UPDATE mei_artifact_exp3_quantity_scopes SET manifest_json=? WHERE job_id=? AND scope_id=0", (json.dumps(m), job))
    with TestClient(app) as client:
        response = request(client, job, manifest)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "EXP4_INPUT_INTEGRITY_FAILED"


@pytest.mark.parametrize("module,attribute", [(review, "MAX_PAIRS"), (rank, "MAX_ROWS")])
def test_research_budgets_fail_instead_of_truncating(completed, monkeypatch, module, attribute):
    _, manifest, job = completed
    monkeypatch.setattr(module, attribute, 0)
    with TestClient(app) as client:
        response = request(client, job, manifest)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "EXP4_COMPUTATION_BUDGET_EXCEEDED"


def test_missing_sources_unknown_units_and_invalid_pagination(completed):
    repository, manifest, job = completed
    with TestClient(app) as client:
        assert request(client, str(uuid4()), manifest).status_code == 404
        assert request(client, job, manifest, "/review-" + "f" * 64 + "/members").status_code == 404
        for query in ({"cursor": "999"}, {"cursor": "-1"}, {"limit": 501}, {"limit": 0}):
            assert request(client, job, manifest, **query).status_code == 422
    repository.path.unlink()
    with TestClient(app) as client:
        assert request(client, job, manifest).status_code == 503
    assert not repository.path.exists()


def test_another_jobs_rows_and_evidence_cannot_enter_this_result(completed):
    repository, manifest, job = completed
    with TestClient(app) as client:
        before = request(client, job, manifest).json()
        other = manifest.model_copy(update={"analysis_id": str(uuid4()), "tenant_id": str(uuid4()),
                                           "supplier_namespace": "another-supplier"})
        other_job = repository.create("exp4-other-tenant", other).job_id
        with sqlite3.connect(repository.path) as db:
            # Identical account/token/candidate IDs in a different job must not join.
            for table in ("mei_artifact_rows", "mei_artifact_evidence_groups", "mei_artifact_evidence_members",
                          "mei_artifact_candidate_members", "mei_artifact_candidate_scopes",
                          "mei_artifact_exp3_quantity_scopes", "mei_artifact_exp3_account_quantities"):
                columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
                select = ["?" if name == "job_id" else name for name in columns]
                db.execute(f"INSERT INTO {table} SELECT {','.join(select)} FROM {table} WHERE job_id=?",
                           (other_job, job))
        assert request(client, job, manifest).json() == before


@pytest.mark.parametrize("stage", ["EXP2", "E1", "E1_E2"])
def test_other_models_are_not_silently_reinterpreted(completed, stage):
    repository, manifest, job = completed
    m = manifest.model_dump(mode="json", by_alias=True)
    if stage == "EXP2":
        m.update(scoreVersion="score-v2-exp2-multi-performance-recurrence",
                 projectionVersion="projection-v2.2-exp2-ipwindow-softhub")
    else:
        m.update(featureStage=stage, projectionVersion={
            "E1": "projection-v3-exp3-e1-ipwindow-purchase-0offset",
            "E1_E2": "projection-v3-exp3-e1-e2-ipwindow-purchase-0offset",
        }[stage])
    with sqlite3.connect(repository.path) as db:
        db.execute("UPDATE mei_artifact_jobs SET manifest_json=? WHERE job_id=?", (json.dumps(m), job))
    with TestClient(app) as client:
        response = request(client, job, manifest)
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "EXP4_REQUIRES_FULL_EXP3"
