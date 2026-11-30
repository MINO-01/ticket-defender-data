"""제품 run 결과를 `td-exp3-evaluation-result-v2` 파일로 만드는 순수 생성, 검증 계층입니다.

규칙은 `docs/preregistration/score-v3-exp3-supplement-1.md` 1절, 3절, 4절을 따릅니다.
이 모듈은 DB에 접속하지 않습니다. 운영자는 격리 검증 DB를 읽기 전용으로 조회한 값과 원본 파일 정보를
넘기고, 이 모듈은 다음을 보장합니다.

- 원본 파일은 제품 가져오기 기록(선언 해시, 바이트 수, 수락 행 수, 공급자 회차 코드)과 같아야 합니다.
- 모델 슬롯, featureStage, scoreVersion, projectionVersion, 실제 GDS 실행 기록이 일치해야 합니다.
- 다공연 run의 원장 범위, 분석 기간, 실제 사용한 analysisAsOf가 평가 세트 범위와 같아야 합니다.
- 다른 모델 결과의 복사나 신호 사후 제거는 지원하지 않습니다. run 하나 또는 v2 bulk job 묶음만 씁니다.
- 결과 파일은 저장소 밖 새 경로에만 쓰고 쓴 뒤 공식 `_read_result`로 다시 검증합니다.
- 원본 계정 ID, 티켓 번호, HMAC 키와 자원 HMAC 값은 받지도 쓰지도 않습니다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Sequence

from .exp3_compare import (
    BAND_THRESHOLDS, FEATURE_STAGES, GDS_VERSION, LINK_STAGES, MODELS, SCHEMA, SCOPE_SCHEMA, SOURCE_SCHEMA,
    _read_result, _repository_root, canonical_sha256, validate_scope, validate_source_input,
)
from .results import _assert_outside_repository


@dataclass(frozen=True)
class ProductCandidate:
    candidate_id: str
    score: float
    accounts: tuple[str, ...]
    performance_ids: tuple[str, ...]
    family_id: str | None = None
    family_score: float | None = None


@dataclass(frozen=True)
class ProductLink:
    source_candidate_id: str
    target_candidate_id: str
    resource_types: tuple[str, ...]
    qualification_basis: str


@dataclass(frozen=True)
class ProductRun:
    """다공연 run 하나 또는 v2 bulk job 하나의 읽기 전용 값입니다."""

    source_id: str
    status: str
    score_version: str
    projection_version: str
    feature_stage: str
    algorithm_version: str
    ledger_version_ids: tuple[str, ...]
    candidates: tuple[ProductCandidate, ...]
    links: tuple[ProductLink, ...] = field(default=())
    analysis_start_at: str | None = None
    analysis_end_at: str | None = None
    analysis_as_of: str | None = None
    artifact_sha256: str | None = None
    quantity_sidecar_sha256: str | None = None
    all_active_in_window: bool = True


@dataclass(frozen=True)
class SourceFile:
    """운영자가 보관한 원본 CSV 파일의 실제 SHA-256, 바이트 수, 데이터 행 수, 회차 코드입니다."""

    sha256: str
    bytes: int
    rows: int
    supplier_scopes: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ImportRecord:
    """제품 가져오기 기록(선언 해시, 선언 바이트 수, 수락 행 수, 공급자 회차)입니다."""

    declared_sha256: str
    declared_bytes: int
    accepted_rows: int
    supplier_scopes: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ScopeEntry:
    event_id: str
    performance_id: str
    ledger_version_id: str
    source_batch_id: str
    source_file_sha256: str
    source_event_code: str
    source_performance_code: str


@dataclass(frozen=True)
class Execution:
    backend_commit: str
    data_commit: str
    backend_artifact_sha256: str


def format_utc(value: datetime) -> str:
    """보충 사전등록 4.1 시각 형식(UTC, 마이크로초 6자리)입니다."""
    if value.tzinfo is None:
        raise ValueError("time must be timezone-aware")
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def file_rows(path: Path) -> SourceFile:
    """원본 파일의 실제 바이트에서 SHA-256, 바이트 수, 데이터 행 수, 회차 코드를 읽습니다."""
    import csv
    import io
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    scopes = sorted({(row["source_event_code"], row["source_performance_code"]) for row in rows})
    return SourceFile(hashlib.sha256(raw).hexdigest(), len(raw), len(rows), tuple(scopes))


def source_input_document(files: Sequence[SourceFile], records: Sequence[ImportRecord]) -> dict:
    """원본 파일이 제품 가져오기 기록과 하나씩 정확히 대응하는지 확인하고 공통 원본 문서를 만듭니다."""
    by_sha = {}
    for record in records:
        if record.declared_sha256 in by_sha:
            raise ValueError("the same original file was imported twice in the evaluation set")
        by_sha[record.declared_sha256] = record
    if {item.sha256 for item in files} != set(by_sha) or len(files) != len(by_sha):
        raise ValueError("original files must match the product import records one to one")
    entries = []
    for item in files:
        record = by_sha[item.sha256]
        if (item.bytes != record.declared_bytes or item.rows != record.accepted_rows
                or sorted(item.supplier_scopes) != sorted(record.supplier_scopes)):
            raise ValueError("original file bytes, rows or supplier scopes do not match the product import record")
        entries.append({"sha256": item.sha256, "bytes": item.bytes, "rows": item.rows,
                        "supplierScopes": [list(code) for code in sorted(item.supplier_scopes)]})
    document = {"schema": SOURCE_SCHEMA, "files": sorted(entries, key=lambda entry: entry["sha256"])}
    validate_source_input(document)
    return document


def scope_document(*, supplier_namespace: str, analysis_start_at: str, analysis_end_at: str,
                   analysis_as_of: str, entries: Sequence[ScopeEntry], source_input: dict) -> dict:
    items = sorted(({
        "eventId": entry.event_id, "performanceId": entry.performance_id, "ledgerVersionId": entry.ledger_version_id,
        "sourceBatchId": entry.source_batch_id, "sourceFileSha256": entry.source_file_sha256,
        "sourceEventCode": entry.source_event_code, "sourcePerformanceCode": entry.source_performance_code,
    } for entry in entries), key=lambda item: (item["performanceId"], item["ledgerVersionId"]))
    document = {"schema": SCOPE_SCHEMA, "supplierNamespace": supplier_namespace, "analysisStartAt": analysis_start_at,
                "analysisEndAt": analysis_end_at, "analysisAsOf": analysis_as_of, "ledgerScopes": items}
    validate_scope(document, validate_source_input(source_input))
    return document


def _check_runs(model: str, runs: Sequence[ProductRun], scope: dict) -> None:
    if model not in MODELS:
        raise ValueError("unknown evaluation model slot")
    if not runs:
        raise ValueError("at least one product run is required")
    ids = [run.source_id for run in runs]
    if len(ids) != len(set(ids)):
        raise ValueError("product sources must be unique")
    ledger_ids = {item["ledgerVersionId"] for item in scope["ledgerScopes"]}
    for run in runs:
        if (run.score_version, run.projection_version) != MODELS[model]:
            raise ValueError("product run version does not match the requested model slot")
        if run.feature_stage != FEATURE_STAGES[model]:
            raise ValueError("product run featureStage does not match the requested model slot")
        if run.status != "COMPLETED":
            raise ValueError("only completed product runs can be exported")
        if not GDS_VERSION.fullmatch(run.algorithm_version):
            raise ValueError("product run has no executed GDS algorithm record")
    if model == "v2":
        covered = [version for run in runs for version in run.ledger_version_ids]
        if any(len(run.ledger_version_ids) != 1 for run in runs) or sorted(covered) != sorted(ledger_ids):
            raise ValueError("v2 needs exactly one completed bulk job per selected ledger version")
        if any(not run.all_active_in_window for run in runs):
            raise ValueError("v2 bulk jobs cover ACTIVE purchases outside the evaluation window")
        if any(run.artifact_sha256 is None for run in runs):
            raise ValueError("v2 bulk job artifact hash is not recorded by the product")
        return
    if len(runs) != 1:
        raise ValueError("multi-performance models export exactly one product run")
    run = runs[0]
    if set(run.ledger_version_ids) != ledger_ids:
        raise ValueError("product run ledger scopes do not match the evaluation set scope")
    if (run.analysis_start_at, run.analysis_end_at) != (scope["analysisStartAt"], scope["analysisEndAt"]):
        raise ValueError("product run analysis window does not match the evaluation set")
    if run.analysis_as_of != scope["analysisAsOf"]:
        raise ValueError("product run analysisAsOf does not match the evaluation set T_asOf")
    if run.artifact_sha256 is None:
        raise ValueError("product run artifact hash is not recorded")


def build_result(*, evaluation_id: str, model: str, runs: Sequence[ProductRun], source_input: dict, scope: dict,
                 execution: Execution, h2_event: str | None = None) -> dict:
    """모델 슬롯 하나의 v2 결과 객체를 만듭니다. v2만 회차별 bulk job 여러 개를 받습니다."""
    _check_runs(model, runs, scope)
    if model == "v2":
        model_input = {"bulkJobArtifacts": sorted(({"ledgerVersionId": run.ledger_version_ids[0],
                                                    "artifactSha256": run.artifact_sha256} for run in runs),
                                                  key=lambda item: item["ledgerVersionId"])}
    else:
        model_input = {"artifactSha256": runs[0].artifact_sha256, "quantitySidecarSha256": runs[0].quantity_sidecar_sha256}
    algorithms = {run.algorithm_version for run in runs}
    if len(algorithms) != 1:
        raise ValueError("all product runs of one model must use the same GDS version")
    algorithm = next(iter(algorithms))
    uses_as_of = model != "v2"
    execution_config = {
        "model": model, "featureStage": FEATURE_STAGES[model],
        "scoreVersion": MODELS[model][0], "projectionVersion": MODELS[model][1],
        "algorithmVersion": algorithm, "backendCommit": execution.backend_commit, "dataCommit": execution.data_commit,
        "backendArtifactSha256": execution.backend_artifact_sha256,
        "analysisAsOf": scope["analysisAsOf"] if uses_as_of else None,
        "analysisAsOfUsage": "USED" if uses_as_of else "NOT_USED",
        "jvmTimeZone": "UTC", "bandThresholds": list(BAND_THRESHOLDS[model]),
    }
    high, medium = (float(item) for item in BAND_THRESHOLDS[model])
    rows: dict[str, dict] = {}
    for run in runs:
        for candidate in run.candidates:
            if candidate.candidate_id in rows:
                raise ValueError("candidate identifiers must be unique across exported sources")
            score = round(float(candidate.score), 4)
            rows[candidate.candidate_id] = {
                "candidateId": candidate.candidate_id, "score": score,
                "priorityBand": "HIGH" if score >= high else "MEDIUM" if score >= medium else "LOW",
                "accounts": sorted(candidate.accounts), "performanceIds": sorted(set(candidate.performance_ids)),
                "sourceId": run.source_id,
            }
    # 부록 A.2 순위: S 내림차순, 계정 튜플 오름차순
    candidates = sorted(rows.values(), key=lambda row: (-row["score"], row["accounts"], row["candidateId"]))
    links = []
    for run in runs:
        for link in run.links:
            links.append({"signalType": "RESOURCE_CONTINUITY", "sourceCandidateId": link.source_candidate_id,
                          "targetCandidateId": link.target_candidate_id, "sharedResourceTypes": sorted(link.resource_types),
                          "qualificationBasis": link.qualification_basis})
    links.sort(key=lambda item: (item["sourceCandidateId"], item["targetCandidateId"]))
    families: dict[str, dict] = {}
    for run in runs:
        for candidate in run.candidates:
            if candidate.family_id is None:
                continue
            family = families.setdefault(candidate.family_id, {"familyId": candidate.family_id, "candidateIds": [],
                                                               "familyScore": candidate.family_score})
            if family["familyScore"] != candidate.family_score:
                raise ValueError("candidate family score must be identical within a family")
            family["candidateIds"].append(candidate.candidate_id)
    for family in families.values():
        family["candidateIds"].sort()
    result = {
        "schemaVersion": SCHEMA, "evaluationId": evaluation_id, "model": model, "featureStage": FEATURE_STAGES[model],
        "analysisStatus": "COMPLETED", "scoreVersion": MODELS[model][0], "projectionVersion": MODELS[model][1],
        "bandThresholds": list(BAND_THRESHOLDS[model]),
        "sourceInput": source_input, "sourceInputSha256": canonical_sha256(source_input),
        "scope": scope, "scopeSha256": canonical_sha256(scope),
        "modelInput": model_input, "modelInputSha256": canonical_sha256(model_input),
        "executionConfig": execution_config, "executionConfigSha256": canonical_sha256(execution_config),
        "analysisAsOf": scope["analysisAsOf"], "analysisAsOfUsage": execution_config["analysisAsOfUsage"],
        "algorithmStatus": {"louvain": "EXECUTED:" + algorithm},
        "sourceIds": sorted(run.source_id for run in runs),
        "candidates": candidates,
        "candidateLinksStatus": "PRODUCT_STORED" if FEATURE_STAGES[model] in LINK_STAGES else "NOT_APPLICABLE",
        "candidateLinks": links,
        "candidateFamilies": sorted(families.values(), key=lambda item: item["familyId"]),
    }
    if h2_event is not None:
        result["h2Event"] = h2_event
    return result


def canonical_content(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def write_result(result: dict, path: Path) -> str:
    """저장소 밖 새 파일로만 쓰고 공식 결과 계약으로 다시 읽어 검증한 뒤 결과 파일 SHA-256을 돌려줍니다."""
    target = Path(path)
    _assert_outside_repository(target.parent, _repository_root())
    if target.exists():
        raise ValueError("refuse to overwrite an existing evaluation result")
    raw = (json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with target.open("xb") as handle:
        handle.write(raw)
    _read_result(target, result["model"], result["evaluationId"], h2_event=result.get("h2Event"))
    return hashlib.sha256(raw).hexdigest()


def verify_result_matches_source(path: Path, rebuilt: dict) -> None:
    """파일 내용이 같은 product source를 다시 읽어 만든 결과와 같은지 확인합니다(바꿔치기나 이름 변경 방지)."""
    stored = json.loads(Path(path).read_bytes())
    if canonical_content(stored) != canonical_content(rebuilt):
        raise ValueError("evaluation result does not match its product source")
