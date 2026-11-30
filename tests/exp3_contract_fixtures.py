"""compare-exp3 시험용 결과 계약 v2 가짜 fixture입니다. 실제 원본, 정답, 키를 쓰지 않습니다."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from evaluation.track1.exp3_compare import (
    BAND_THRESHOLDS, FEATURE_STAGES, LINK_STAGES, MODELS, SCHEMA, SCOPE_SCHEMA, SOURCE_SCHEMA,
    canonical_sha256, freeze_exp3, manifest_file_sha256, score_exp3,
)

# 고정 시험 범위: perf-right만 공연 B, 나머지는 공연 A입니다(H8 공연 간 쌍 시험용).
PERFORMANCE_EVENTS = {"perf-A1": "EVT-A", "perf-B": "EVT-A", "perf-left": "EVT-A", "perf-right": "EVT-B"}
T_AS_OF = "2026-11-25T15:00:00.000000Z"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def source_and_scope(performance_events: dict[str, str] = PERFORMANCE_EVENTS, event: str | None = None):
    selected = {perf: code for perf, code in performance_events.items() if event is None or code == event}
    files = []
    for code in sorted(set(selected.values())):
        perfs = sorted(perf for perf, item in selected.items() if item == code)
        files.append({"sha256": _sha(f"synthetic-file-{code}"), "bytes": 100 * len(perfs), "rows": 10 * len(perfs),
                      "supplierScopes": [[code, perf] for perf in perfs]})
    files.sort(key=lambda item: item["sha256"])
    source = {"schema": SOURCE_SCHEMA, "files": files}
    items = sorted(({"eventId": f"event-{code}", "performanceId": perf, "ledgerVersionId": f"ver-{perf}",
                     "sourceBatchId": "batch-1", "sourceFileSha256": _sha(f"synthetic-file-{code}"),
                     "sourceEventCode": code, "sourcePerformanceCode": perf} for perf, code in selected.items()),
                   key=lambda item: (item["performanceId"], item["ledgerVersionId"]))
    scope = {"schema": SCOPE_SCHEMA, "supplierNamespace": "TD_SYNTHETIC", "analysisStartAt": "2026-11-24T09:00:00.000000Z",
             "analysisEndAt": T_AS_OF, "analysisAsOf": T_AS_OF, "ledgerScopes": items}
    return source, scope


def contract_result(model: str, rows: list[dict], evaluation_id: str, *, event: str | None = None,
                    performance_events: dict[str, str] = PERFORMANCE_EVENTS, run_suffix: str = "", **extra) -> dict:
    source, scope = source_and_scope(performance_events, event)
    performances = [item["performanceId"] for item in scope["ledgerScopes"]]
    high, medium = (float(item) for item in BAND_THRESHOLDS[model])
    candidates = []
    for row in rows:
        perfs = [perf for perf in row.get("performanceIds", []) if perf in performances]
        if event is not None and len(perfs) != len(row.get("performanceIds", [])):
            continue
        if model == "v2":
            perfs = perfs[:1] or [performances[0]]
        score = row["score"]
        candidates.append({**row, "performanceIds": perfs,
                           "priorityBand": "HIGH" if score >= high else "MEDIUM" if score >= medium else "LOW"})
    if model == "v2":
        model_input = {"bulkJobArtifacts": [{"ledgerVersionId": item["ledgerVersionId"], "artifactSha256": _sha(f"v2-{item['ledgerVersionId']}")}
                                            for item in sorted(scope["ledgerScopes"], key=lambda item: item["ledgerVersionId"])]}
        source_ids = [f"v2-job-{item['ledgerVersionId']}-{evaluation_id[:8]}" for item in scope["ledgerScopes"]]
    else:
        model_input = {"artifactSha256": _sha(f"{model}-{event}-{evaluation_id}"), "quantitySidecarSha256": None}
        source_ids = [f"{model}-run-{event or 'set'}-{evaluation_id[:8]}{run_suffix}"]
    uses = model != "v2"
    execution = {"model": model, "featureStage": FEATURE_STAGES[model], "scoreVersion": MODELS[model][0],
                 "projectionVersion": MODELS[model][1], "algorithmVersion": "gds-2.6.6", "backendCommit": "a" * 40,
                 "dataCommit": "b" * 40, "backendArtifactSha256": "c" * 64,
                 "analysisAsOf": scope["analysisAsOf"] if uses else None, "analysisAsOfUsage": "USED" if uses else "NOT_USED",
                 "jvmTimeZone": "UTC", "bandThresholds": list(BAND_THRESHOLDS[model])}
    value = {
        "schemaVersion": SCHEMA, "evaluationId": evaluation_id, "model": model, "featureStage": FEATURE_STAGES[model],
        "analysisStatus": "COMPLETED", "scoreVersion": MODELS[model][0], "projectionVersion": MODELS[model][1],
        "bandThresholds": list(BAND_THRESHOLDS[model]),
        "sourceInput": source, "sourceInputSha256": canonical_sha256(source),
        "scope": scope, "scopeSha256": canonical_sha256(scope),
        "modelInput": model_input, "modelInputSha256": canonical_sha256(model_input),
        "executionConfig": execution, "executionConfigSha256": canonical_sha256(execution),
        "analysisAsOf": scope["analysisAsOf"], "analysisAsOfUsage": execution["analysisAsOfUsage"],
        "algorithmStatus": {"louvain": "EXECUTED:gds-2.6.6"}, "sourceIds": source_ids, "candidates": candidates,
        "candidateLinksStatus": "PRODUCT_STORED" if FEATURE_STAGES[model] in LINK_STAGES else "NOT_APPLICABLE",
        "candidateLinks": [],
    }
    if event is not None:
        value["h2Event"] = event
    value.update(extra)
    if event is not None or extra.get("candidateFamilies") is not None:
        ids = {row["candidateId"] for row in candidates}
        if value.get("candidateFamilies"):
            value["candidateFamilies"] = [family for family in value["candidateFamilies"] if set(family["candidateIds"]) <= ids]
    return value


def write(path: Path, value: dict) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def freeze_set(*, root: Path, evaluation_id: str, evaluation_round: int, inputs: dict[str, Path], output_dir: Path) -> Path:
    """다섯 모델 파일과 공연별 H2 exp2 파일(exp2 결과의 행을 공연 범위로 제한한 가짜 독립 run)로 동결합니다."""
    exp2 = json.loads(inputs["exp2"].read_text(encoding="utf-8"))
    events = sorted({item["sourceEventCode"] for item in exp2["scope"]["ledgerScopes"]})
    h2 = {}
    if len(events) > 1:
        for event in events:
            h2[event] = write(root / f"{evaluation_round}-h2-{event}.json",
                              contract_result("exp2", exp2["candidates"], evaluation_id, event=event))
    return freeze_exp3(evaluation_id=evaluation_id, evaluation_round=evaluation_round,
                       v2_path=inputs["v2"], exp2_path=inputs["exp2"], exp3_e1_path=inputs["exp3_e1"],
                       exp3_e1_e2_path=inputs["exp3_e1_e2"], exp3_path=inputs["exp3"], output_dir=output_dir,
                       h2_exp2_paths=h2)


def score_set(*, freeze_root: Path, truth_path: Path, account_map_path: Path, output_dir: Path) -> Path:
    hashes = [manifest_file_sha256(path / "freeze.json") for path in sorted(Path(freeze_root).glob("freeze-*"))
              if (path / "freeze.json").exists()]
    return score_exp3(freeze_dir=freeze_root, truth_path=truth_path, account_map_path=account_map_path,
                      output_dir=output_dir, expected_manifest_sha256s=hashes)
