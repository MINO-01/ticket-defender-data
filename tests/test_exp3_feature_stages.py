"""보충 사전등록 1절 exp3 기능 단계(E1, E1_E2, E1_E2_E3) 시험입니다. 합성 가명 값만 씁니다."""

from __future__ import annotations

import sqlite3

import pytest
from pydantic import ValidationError

from schemas.multi_event import MultiEventArtifactManifest
from services.multi_event_artifact_jobs import MultiEventArtifactJobRepository
from tests.test_multi_event_artifact_jobs import (
    _artifact, _exp3_quantity_sidecar, _hash, _resource_signals, _scopes_for, _ticket,
)

PROJECTIONS = {
    "E1": "projection-v3-exp3-e1-ipwindow-purchase-0offset",
    "E1_E2": "projection-v3-exp3-e1-e2-ipwindow-purchase-0offset",
    "E1_E2_E3": "projection-v3-exp3-continuity-ipwindow-2offset",
}


def _manifest(rows, scopes, stage, projection=None):
    _raw, base = _artifact(scopes, rows)
    _sidecar, exp3_base = _exp3_quantity_sidecar(base)
    payload = exp3_base.model_dump(by_alias=True, mode="json")
    payload["scoreVersion"] = "score-v3-exp3-continuity"
    payload["projectionVersion"] = projection or PROJECTIONS[stage or "E1_E2_E3"]
    if stage is not None:
        payload["featureStage"] = stage
    return MultiEventArtifactManifest.model_validate(payload)


def _rows(scopes):
    ip = {"ipHash": _hash(555), "ipNetworkType": "RESIDENTIAL"}
    return [
        _ticket(scopes[0], "a", 1, 1, **_resource_signals("7", "9"), **ip),
        _ticket(scopes[0], "b", 2, 2, **ip),
        _ticket(scopes[2], "c", 3, 3, **_resource_signals("7", "9")),
        _ticket(scopes[2], "d", 4, 4),
    ]


def test_manifest_binds_each_stage_to_its_registered_projection():
    scopes = _scopes_for(["event-a", "event-a", "event-b"])
    rows = _rows(scopes)
    for stage, projection in PROJECTIONS.items():
        assert _manifest(rows, scopes, stage).projection_version == projection
    assert _manifest(rows, scopes, None).exp3_stage == "E1_E2_E3"
    with pytest.raises(ValidationError, match="registered graph projection"):
        _manifest(rows, scopes, "E1", projection=PROJECTIONS["E1_E2_E3"])
    with pytest.raises(ValidationError, match="registered graph projection"):
        _manifest(rows, scopes, None, projection=PROJECTIONS["E1"])
    _raw, exp2 = _artifact(scopes, rows)
    payload = exp2.model_dump(by_alias=True, mode="json")
    payload["featureStage"] = "E1"
    with pytest.raises(ValidationError, match="exp2 analysis cannot use exp3 feature stages"):
        MultiEventArtifactManifest.model_validate(payload)


def _run_e2(tmp_path, stage):
    scopes = _scopes_for(["event-a", "event-a", "event-b"])
    rows = _rows(scopes)
    raw, _ = _artifact(scopes, rows)
    manifest = _manifest(rows, scopes, stage)
    repository = MultiEventArtifactJobRepository(tmp_path / f"{stage}.sqlite")
    accepted = repository.create(stage, manifest)
    assert repository.start(accepted.job_id)
    repository.ingest(accepted.job_id, [raw], manifest)
    scope_by_id = {index: scope for index, scope in enumerate(manifest.ledger_scopes)}
    ids = {"X": "multi-" + "a" * 64, "Y": "multi-" + "b" * 64}
    members = {"X": ("a", "b"), "Y": ("c", "d")}
    with sqlite3.connect(repository.path) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        for name, candidate_id in ids.items():
            db.execute("""
                INSERT INTO mei_artifact_candidates(job_id,candidate_id,priority_band,score,distinct_account_count,
                  distinct_event_count,distinct_performance_count,verified_relationship_count,summary_json)
                VALUES(?,?,'LOW',0,2,1,1,0,'{}')
            """, (accepted.job_id, candidate_id))
            db.executemany("INSERT INTO mei_artifact_candidate_members(job_id,candidate_id,account_id) VALUES(?,?,?)",
                           [(accepted.job_id, candidate_id, _hash(account)) for account in members[name]])
        recurrences, available, connected = repository._build_exp3_e2_recurrences(
            db, accepted.job_id, manifest, scope_by_id, e2_enabled=manifest.exp3_stage != "E1")
        links = db.execute("SELECT count(*) FROM mei_artifact_exp3_e2_candidate_links WHERE job_id=?",
                           (accepted.job_id,)).fetchone()[0]
    return recurrences, available, connected, links, ids


def test_e1_stage_keeps_p0_recurrence_but_has_no_e2_links(tmp_path):
    recurrences, available, connected, links, ids = _run_e2(tmp_path, "E1")
    assert links == 0 and connected == set()
    # P2 공집합: X는 P0 한 회차, Y도 한 회차이므로 R3=0입니다.
    assert recurrences == {ids["X"]: 0.0, ids["Y"]: 0.0}
    # E2를 적용하지 않는 단계에는 E2 보유기간 미검증 표시를 붙이지 않습니다.
    assert available == set(ids.values())


def test_e1_e2_stage_links_direct_neighbors_across_events(tmp_path):
    recurrences, _available, connected, links, ids = _run_e2(tmp_path, "E1_E2")
    assert links == 2 and connected == set(ids.values())
    assert recurrences == {ids["X"]: pytest.approx(1 / 3), ids["Y"]: pytest.approx(1 / 3)}


@pytest.mark.parametrize("stage,expect_e3", [("E1", False), ("E1_E2", False), ("E1_E2_E3", True)])
def test_only_full_exp3_replaces_purchase_time_ip_windows(tmp_path, stage, expect_e3):
    scopes = _scopes_for(["event-a", "event-a", "event-b"])
    rows = [_ticket(scopes[0], "a", 1, 1, ipHash=_hash(555), ipNetworkType="RESIDENTIAL",
                    purchasedAt="2025-12-01T12:00:00Z", reservedAt="2025-11-30T23:59:45Z"),
            _ticket(scopes[0], "b", 2, 2, ipHash=_hash(555), ipNetworkType="RESIDENTIAL",
                    purchasedAt="2025-12-01T12:00:05Z", reservedAt="2025-11-30T23:59:50Z")]
    raw, _ = _artifact(scopes, rows)
    manifest = _manifest(rows, scopes, stage)
    repository = MultiEventArtifactJobRepository(tmp_path / f"ip-{stage}.sqlite")
    accepted = repository.create(f"ip-{stage}", manifest)
    assert repository.start(accepted.job_id)
    repository.ingest(accepted.job_id, [raw], manifest)

    def tokens():
        with sqlite3.connect(repository.path) as db:
            return {row[0] for row in db.execute(
                "SELECT token FROM mei_artifact_token_owners WHERE job_id=? AND signal LIKE 'ip_window:%'", (accepted.job_id,))}
    before = tokens()
    repository.prepare_exp3_features(accepted.job_id, manifest)
    after = tokens()
    assert before
    assert (after != before) is expect_e3
    if expect_e3:
        assert len(after) == 2  # 예약 시각 0초, 300초 두 창
