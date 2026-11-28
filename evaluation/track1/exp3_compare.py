"""Two-step, integrity-checked comparison of frozen exp2 and exp3 results."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any
import uuid

from .results import _assert_outside_repository


SCHEMA = "td-exp3-evaluation-result-v1"
FREEZE_SCHEMA = "td-exp3-freeze-v1"
MODELS = {
    "v2": ("score-v2-exp1", "projection-v2.1-account-relative-hub"),
    "exp2": ("score-v2-exp2-multi-performance-recurrence", "projection-v2.2-exp2-ipwindow-softhub"),
    "exp3_e1": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
    "exp3_e1_e2": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
    "exp3": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
}
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _read_result(path: Path, expected_model: str, evaluation_id: str | None = None) -> tuple[bytes, dict[str, Any]]:
    resolved = path.resolve(strict=True)
    if _repository_root() == resolved or _repository_root() in resolved.parents:
        raise ValueError("evaluation input must be outside the Git repository")
    raw = resolved.read_bytes()
    value = json.loads(raw)
    if not isinstance(value, dict) or value.get("schemaVersion") != SCHEMA:
        raise ValueError("analysis result does not match the registered result contract")
    if value.get("model") != expected_model:
        raise ValueError("analysis result model does not match its freeze slot")
    if not isinstance(value.get("evaluationId"), str) or not value["evaluationId"].strip():
        raise ValueError("evaluationId is required")
    if evaluation_id is not None and value["evaluationId"] != evaluation_id:
        raise ValueError("analysis result evaluationId does not match the other frozen runs")
    if value.get("analysisStatus") != "COMPLETED":
        raise ValueError("only completed analysis results can be frozen")
    if value.get("scoreVersion") != MODELS[expected_model][0] or value.get("projectionVersion") != MODELS[expected_model][1]:
        raise ValueError("analysis result score or projection version does not match the registered model")
    for key in ("inputSha256", "scopeSha256"):
        if not isinstance(value.get(key), str) or not SHA256.fullmatch(value[key]):
            raise ValueError(f"{key} must be a lowercase SHA-256")
    if not isinstance(value.get("productCommit"), str) or not re.fullmatch(r"[0-9a-f]{40,64}", value["productCommit"]):
        raise ValueError("productCommit must be a Git commit hash")
    algorithm_status = value.get("algorithmStatus")
    if not isinstance(algorithm_status, dict) or not algorithm_status or not all(
        isinstance(key, str) and isinstance(status, str) for key, status in algorithm_status.items()
    ):
        raise ValueError("algorithmStatus must record the execution state of each analysis algorithm")
    candidates = value.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("candidates must be an array")
    ids: set[str] = set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("candidate rows must be objects")
        candidate_id = candidate.get("candidateId")
        score = candidate.get("score")
        accounts = candidate.get("accounts")
        if not isinstance(candidate_id, str) or not candidate_id or candidate_id in ids:
            raise ValueError("candidate identifiers must be present and unique")
        ids.add(candidate_id)
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("candidate score must be finite and between zero and one")
        if not isinstance(accounts, list) or len(accounts) < 2 or not all(isinstance(account, str) and account for account in accounts):
            raise ValueError("candidate accounts must contain at least two non-empty string identifiers")
        if len(accounts) != len(set(accounts)):
            raise ValueError("candidate account identifiers must be unique within a candidate")
        band = "HIGH" if score >= 0.40 else "MEDIUM" if score >= 0.20 else "LOW"
        if candidate.get("priorityBand") != band:
            raise ValueError("candidate priorityBand does not match the registered thresholds")
    return raw, value


def freeze_exp3(
    *, evaluation_id: str, evaluation_round: int, v2_path: Path, exp2_path: Path,
    exp3_e1_path: Path, exp3_e1_e2_path: Path, exp3_path: Path, output_dir: Path,
) -> Path:
    """Copy all registered model and feature-step outputs without opening truth or mappings."""
    if evaluation_round not in (1, 2):
        raise ValueError("evaluation_round must be 1 or 2")
    parsed_id = str(uuid.UUID(evaluation_id))
    _assert_outside_repository(output_dir, _repository_root())
    loaded: dict[str, tuple[bytes, dict[str, Any]]] = {}
    for model, path in (
        ("v2", v2_path), ("exp2", exp2_path), ("exp3_e1", exp3_e1_path),
        ("exp3_e1_e2", exp3_e1_e2_path), ("exp3", exp3_path),
    ):
        loaded[model] = _read_result(path, model, parsed_id)
    metadata = {(item[1]["inputSha256"], item[1]["scopeSha256"]) for item in loaded.values()}
    if len(metadata) != 1:
        raise ValueError("v2, exp2 and exp3 must use the same input and selected scope")
    target_dir = output_dir / f"freeze-{parsed_id}"
    target_dir.mkdir(parents=True, exist_ok=False)
    files: dict[str, dict[str, object]] = {}
    try:
        for model, (raw, _) in loaded.items():
            name = f"{model}.json"
            (target_dir / name).write_bytes(raw)
            files[model] = {"file": name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
        manifest: dict[str, object] = {
            "schemaVersion": FREEZE_SCHEMA,
            "evaluationId": parsed_id,
            "evaluationRound": evaluation_round,
            "frozenAtUtc": datetime.now(timezone.utc).isoformat(),
            "inputSha256": next(iter(metadata))[0],
            "scopeSha256": next(iter(metadata))[1],
            "models": {
                model: {
                    **files[model],
                    "scoreVersion": value["scoreVersion"],
                    "projectionVersion": value["projectionVersion"],
                    "productCommit": value["productCommit"],
                    "algorithmStatus": value["algorithmStatus"],
                }
                for model, (_, value) in loaded.items()
            },
            "truthAccess": "NOT_READ",
            "mappingAccess": "NOT_READ",
        }
        canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        manifest["manifestSha256"] = hashlib.sha256(canonical).hexdigest()
        manifest_path = target_dir / "freeze.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    except Exception:
        # Preserve partial freeze artifacts for inspection; never silently replace or clean them.
        raise
    return manifest_path


def _verify_freeze(freeze_dir: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    manifest_path = freeze_dir / "freeze.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != FREEZE_SCHEMA:
        raise ValueError("freeze manifest schema is invalid")
    if manifest.get("truthAccess") != "NOT_READ" or manifest.get("mappingAccess") != "NOT_READ":
        raise ValueError("freeze manifest must record that truth and mapping were not read")
    if manifest.get("evaluationRound") not in (1, 2):
        raise ValueError("freeze manifest must identify evaluation round 1 or 2")
    expected_hash = manifest.get("manifestSha256")
    unsigned = {key: value for key, value in manifest.items() if key != "manifestSha256"}
    canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if not isinstance(expected_hash, str) or hashlib.sha256(canonical).hexdigest() != expected_hash:
        raise ValueError("freeze manifest integrity check failed")
    outputs: dict[str, dict[str, Any]] = {}
    models = manifest.get("models")
    if not isinstance(models, dict) or set(models) != set(MODELS):
        raise ValueError("freeze must contain v2, exp2, exp3_e1, exp3_e1_e2 and exp3")
    for model, expected_version in MODELS.items():
        entry = models[model]
        if not isinstance(entry, dict) or entry.get("file") != f"{model}.json":
            raise ValueError("freeze model path is invalid")
        raw = (freeze_dir / entry["file"]).read_bytes()
        if len(raw) != entry.get("bytes") or hashlib.sha256(raw).hexdigest() != entry.get("sha256"):
            raise ValueError(f"frozen {model} result integrity check failed")
        value = json.loads(raw)
        if (value.get("evaluationId") != manifest.get("evaluationId")
                or value.get("scoreVersion") != expected_version[0]
                or value.get("projectionVersion") != expected_version[1]
                or value.get("productCommit") != entry.get("productCommit")
                or value.get("algorithmStatus") != entry.get("algorithmStatus")):
            raise ValueError(f"frozen {model} result metadata does not match the manifest")
        outputs[model] = value
    return manifest, outputs


def _truth_roles(payload: Any) -> tuple[dict[str, set[str]], dict[str, set[str]], set[str], set[str]]:
    if not isinstance(payload, dict):
        raise ValueError("truth must be an object")
    roles = payload.get("accountRoles")
    if not isinstance(roles, dict) or not roles or not all(
        isinstance(account, str) and account and isinstance(role, str) and role for account, role in roles.items()
    ):
        raise ValueError("accountRoles must map evaluation account identifiers to role names")
    scalper: dict[str, set[str]] = defaultdict(set)
    normal_groups: dict[str, set[str]] = defaultdict(set)
    normal_accounts: set[str] = set()
    ambiguous: set[str] = set()
    for account, role in roles.items():
        if role.startswith("SCALPER_"):
            scalper[role].add(account)
        elif role.startswith("NORMAL_"):
            normal_groups[role].add(account)
            normal_accounts.add(account)
        else:
            ambiguous.add(account)
    return dict(scalper), dict(normal_groups), normal_accounts, ambiguous


def _mapped_candidates(rows: list[dict[str, Any]], account_map: dict[str, str]) -> list[dict[str, Any]]:
    mapped = []
    for row in rows:
        accounts = sorted({account_map.get(account, "__UNMAPPED__" + hashlib.sha256(account.encode("utf-8")).hexdigest()) for account in row["accounts"]})
        mapped.append({**row, "accounts": accounts})
    return sorted(mapped, key=lambda row: (-float(row["score"]), tuple(row["accounts"])))


def _matching_pairs(predicted: list[set[str]], truth_groups: dict[str, set[str]]) -> list[tuple[int, str]]:
    """Return deterministic maximum-cardinality candidate/group pairs."""
    truth_ids = sorted(truth_groups)
    truth_index = {group_id: index for index, group_id in enumerate(truth_ids)}
    account_groups: dict[str, list[str]] = defaultdict(list)
    for group_id, accounts in truth_groups.items():
        for account in accounts:
            account_groups[account].append(group_id)
    neighbors: list[list[int]] = []
    for predicted_group in predicted:
        intersections: dict[str, int] = defaultdict(int)
        for account in predicted_group:
            for group_id in account_groups.get(account, []):
                intersections[group_id] += 1
        choices = []
        for group_id, intersection in intersections.items():
            truth_count = len(truth_groups[group_id])
            union = len(predicted_group) + truth_count - intersection
            iou = intersection / union if union else 0.0
            sensitivity = intersection / truth_count if truth_count else 0.0
            if iou >= 0.5 and sensitivity >= 0.8:
                choices.append((group_id, iou))
        choices.sort(key=lambda item: (-item[1], item[0]))
        neighbors.append([truth_index[group_id] for group_id, _ in choices])
    matched_truth: dict[int, int] = {}

    def augment(candidate_index: int, seen: set[int]) -> bool:
        for group_index in neighbors[candidate_index]:
            if group_index in seen:
                continue
            seen.add(group_index)
            if group_index not in matched_truth or augment(matched_truth[group_index], seen):
                matched_truth[group_index] = candidate_index
                return True
        return False

    for candidate_index in range(len(predicted)):
        augment(candidate_index, set())
    return sorted((candidate_index, truth_ids[group_index]) for group_index, candidate_index in matched_truth.items())


def _metrics(candidates: list[dict[str, Any]], roles: dict[str, str], normal_groups: dict[str, set[str]], ambiguous: set[str]) -> dict[str, Any]:
    scalper: dict[str, set[str]] = defaultdict(set)
    normal_accounts: set[str] = set()
    for account, role in roles.items():
        if role.startswith("SCALPER_"):
            scalper[role].add(account)
        elif role.startswith("NORMAL_"):
            normal_accounts.add(account)
    known = set(roles) - ambiguous
    result: dict[str, Any] = {
        "tiePolicy": "score_desc_then_sorted_account_ids_asc",
        "ambiguousTruthAccountCountExcludedFromQuality": len(ambiguous),
        "normalGroupCount": len(normal_groups) if normal_groups else None,
        "normalHighExposureGroupCount": None,
        "normalHighExposureAccountCount": None,
        "normalHighExposureStatus": "COMPUTED" if normal_groups else "N/A_NORMAL_GROUP_MEMBERSHIP_NOT_PROVIDED",
    }
    normal_exposed: set[str] = set()
    normal_exposed_accounts: set[str] = set()
    if normal_groups:
        for candidate in candidates:
            if float(candidate["score"]) < 0.40:
                continue
            predicted = set(candidate["accounts"])
            normal_exposed_accounts.update(predicted & normal_accounts)
            for group_id, members in normal_groups.items():
                intersection = len(predicted & members)
                union = len(predicted | members)
                if intersection and intersection / union >= 0.5 and intersection / len(members) >= 0.8:
                    normal_exposed.add(group_id)
        result["normalHighExposureGroupCount"] = len(normal_exposed)
        result["normalHighExposureAccountCount"] = len(normal_exposed_accounts)
        result["normalHighExposureStatus"] = "COMPUTED"
    for k in (3, 5, 10):
        selected = candidates[:k]
        evaluable_rows = [(rank, row, set(row["accounts"]) & known) for rank, row in enumerate(selected, start=1)]
        evaluable_rows = [(rank, row, members) for rank, row, members in evaluable_rows if members]
        pairs = _matching_pairs([members for _, _, members in evaluable_rows], dict(scalper))
        matched = len(pairs)
        unique_reviewed = len(set().union(*(set(row["accounts"]) for row in selected)) if selected else set())
        result[f"groupPrecisionAt{k}"] = matched / len(evaluable_rows) if evaluable_rows else None
        result[f"groupRecallAt{k}"] = matched / len(scalper) if scalper else None
        result[f"evaluableCandidateCountAt{k}"] = len(evaluable_rows)
        result[f"uniqueReviewAccountsAt{k}"] = unique_reviewed
        result[f"investigationCostAccountsPerMatchedGroupAt{k}"] = unique_reviewed / matched if matched else None
        result[f"matchedScalperGroupsAt{k}"] = matched
        cumulative_accounts: set[str] = set()
        discovery_cost: dict[int, int] = {}
        for rank, row in enumerate(selected, start=1):
            cumulative_accounts.update(row["accounts"])
            discovery_cost[rank] = len(cumulative_accounts)
        result[f"matchedGroupDiscoveryCostAt{k}"] = [
            {"matchedGroupOrdinal": sorted(scalper).index(group_id) + 1,
             "candidateRank": evaluable_rows[predicted_index][0],
             "uniqueAccountsReviewed": discovery_cost[evaluable_rows[predicted_index][0]]}
            for predicted_index, group_id in pairs
        ]
    # Retain the pre-registered candidate-unit precision@20 as an explicitly separate reference.
    selected20 = candidates[:20]
    known20 = [set(row["accounts"]) & known for row in selected20]
    known20 = [members for members in known20 if members]
    scalper_accounts = set().union(*scalper.values()) if scalper else set()
    result["candidatePrecisionAt20"] = (
        sum(1 for members in known20 if len(members & scalper_accounts) * 2 > len(members)) / len(known20)
        if known20 else None
    )
    for k in (5,):
        selected = candidates[:k]
        evaluable = [set(row["accounts"]) & known for row in selected]
        evaluable = [members for members in evaluable if members]
        result[f"candidatePrecisionAt{k}"] = (
            sum(1 for members in evaluable if len(members & scalper_accounts) * 2 > len(members)) / len(evaluable)
            if evaluable else None
        )
    result["topKMatchedGroupDiscoveryCost"] = {
        "definition": "unique accounts in the union of top K original candidates divided by matched scalper groups",
        "at5": result["investigationCostAccountsPerMatchedGroupAt5"],
    }
    return result


def _exact_mcnemar_p_value(exp2_only: int, exp3_only: int) -> float:
    discordant = exp2_only + exp3_only
    if discordant == 0:
        return 1.0
    tail = sum(math.comb(discordant, index) for index in range(min(exp2_only, exp3_only) + 1)) / (2 ** discordant)
    return min(1.0, 2 * tail)


def _best_matching_rank(candidates: list[dict[str, Any]], truth_group: set[str], known: set[str]) -> int | None:
    for rank, candidate in enumerate(candidates, start=1):
        predicted = set(candidate["accounts"]) & known
        intersection = len(predicted & truth_group)
        union = len(predicted | truth_group)
        if intersection and intersection / union >= 0.5 and intersection / len(truth_group) >= 0.8:
            return rank
    return None


def score_exp3(*, freeze_dir: Path, truth_path: Path, account_map_path: Path, output_dir: Path) -> Path:
    """Verify both frozen evaluation rounds before opening truth or correspondence inputs."""
    _assert_outside_repository(output_dir, _repository_root())
    _assert_outside_repository(freeze_dir, _repository_root())
    freeze_dirs = sorted(path for path in freeze_dir.glob("freeze-*") if path.is_dir())
    if len(freeze_dirs) != 2:
        raise ValueError("both evaluation rounds must be frozen before scoring")
    frozen: dict[int, tuple[dict[str, Any], dict[str, dict[str, Any]]]] = {}
    evaluation_ids: set[str] = set()
    for item in freeze_dirs:
        manifest, runs = _verify_freeze(item)
        evaluation_round = manifest["evaluationRound"]
        if evaluation_round in frozen or manifest["evaluationId"] in evaluation_ids:
            raise ValueError("frozen evaluation rounds must have distinct round and evaluation identifiers")
        frozen[evaluation_round] = (manifest, runs)
        evaluation_ids.add(manifest["evaluationId"])
    if set(frozen) != {1, 2}:
        raise ValueError("frozen evaluation rounds must include round 1 and round 2")
    truth_path = truth_path.resolve(strict=True)
    account_map_path = account_map_path.resolve(strict=True)
    _assert_outside_repository(truth_path, _repository_root())
    _assert_outside_repository(account_map_path, _repository_root())
    truth_bytes = truth_path.read_bytes()
    truth_payload = json.loads(truth_bytes)
    scalper_groups, normal_groups, normal_accounts, ambiguous = _truth_roles(truth_payload)
    roles = truth_payload["accountRoles"]
    map_bytes = account_map_path.resolve(strict=True).read_bytes()
    mapping_payload = json.loads(map_bytes)
    account_map = mapping_payload.get("candidateToTruthAccount") if isinstance(mapping_payload, dict) else None
    if not isinstance(account_map, dict) or not all(isinstance(left, str) and isinstance(right, str) for left, right in account_map.items()):
        raise ValueError("account map must contain candidateToTruthAccount string pairs")
    if any(account not in roles for account in account_map.values()):
        raise ValueError("account map refers to an account absent from the sealed truth")
    evaluation_results: dict[str, Any] = {}
    for evaluation_round in (1, 2):
        manifest, runs = frozen[evaluation_round]
        metrics: dict[str, Any] = {}
        for model, run in runs.items():
            candidates = _mapped_candidates(run["candidates"], account_map)
            metrics[model] = _metrics(candidates, roles, normal_groups, ambiguous)
        hypotheses = {
            "H1": {"status": "NOT_ASSESSABLE", "reason": "registered G1-G3 and F1-F2 role groups are not all present"},
            "H2": {"status": "NOT_ASSESSABLE", "reason": "precision@5 cannot be calculated from the frozen candidates"},
            "H3": {"status": "NOT_ASSESSABLE", "reason": "registered day, performance, role-swap and browser-profile metadata is absent"},
            "H4": {"status": "NOT_ASSESSABLE", "reason": "registered same-IP family scenario labels are absent"},
            "H5": {"status": "NOT_ASSESSABLE", "reason": "registered LTE-only scenario labels are absent"},
            "H6": {"status": "NOT_ASSESSABLE", "reason": "registered shared-Wi-Fi scenario labels are absent"},
            "H7": {"status": "NOT_ASSESSABLE", "reason": "registered resource-dispersion scenario labels are absent"},
            "H8": {"status": "NOT_ASSESSABLE", "reason": "cross-performance account-swap scenario inputs are absent"},
            "H9": {"status": "NOT_ASSESSABLE", "reason": "normal-group membership is unavailable"},
            "H10": {"status": "NOT_ASSESSABLE", "reason": "registered rebooking scenario pairs are absent"},
            "H11": {"status": "NOT_ASSESSABLE", "reason": "registered IP-boundary group labels are absent"},
            "H12": {"status": "NOT_ASSESSABLE", "reason": "pre/post family display result rows are absent"},
        }
        named_scalpers = {name: group for group in scalper_groups for name in (group.removeprefix("SCALPER_"),)}
        named_normals = {name: group for group in normal_groups for name in (group.removeprefix("NORMAL_"),)}
        if all(name in named_scalpers for name in ("G1", "G2", "G3")) and all(name in named_normals for name in ("F1", "F2")):
            exp2_candidates = _mapped_candidates(runs["exp2"]["candidates"], account_map)
            known_accounts = set(roles) - ambiguous
            scalper_ranks = [_best_matching_rank(exp2_candidates, scalper_groups[named_scalpers[name]], known_accounts) for name in ("G1", "G2", "G3")]
            family_ranks = [_best_matching_rank(exp2_candidates, normal_groups[named_normals[name]], known_accounts) for name in ("F1", "F2")]
            if all(rank is not None for rank in scalper_ranks + family_ranks):
                supported = max(scalper_ranks) < min(family_ranks)
                hypotheses["H1"] = {"status": "SUPPORTED" if supported else "NOT_SUPPORTED", "scalperBestRanks": scalper_ranks, "familyBestRanks": family_ranks}
            else:
                hypotheses["H1"] = {"status": "NOT_ASSESSABLE", "reason": "one or more registered groups did not have a candidate meeting the registered match thresholds"}
        h2_exp2 = _legacy_candidate_precision_at5(_mapped_candidates(runs["exp2"]["candidates"], account_map), roles, ambiguous)
        h2_v2 = _legacy_candidate_precision_at5(_mapped_candidates(runs["v2"]["candidates"], account_map), roles, ambiguous)
        hypotheses["H2"] = {"status": "SUPPORTED" if h2_exp2 is not None and h2_v2 is not None and h2_exp2 > h2_v2 else "NOT_SUPPORTED" if h2_exp2 is not None and h2_v2 is not None else "NOT_ASSESSABLE", "exp2PrecisionAt5": h2_exp2, "v2PrecisionAt5": h2_v2}
        if metrics["exp2"]["normalHighExposureGroupCount"] is not None and metrics["exp3"]["normalHighExposureGroupCount"] is not None:
            delta = metrics["exp3"]["normalHighExposureGroupCount"] - metrics["exp2"]["normalHighExposureGroupCount"]
            hypotheses["H9"] = {"status": "SUPPORTED" if delta <= 1 else "NOT_SUPPORTED", "normalHighGroupDelta": delta, "limit": 1}
        exp2_detected = {group_id for _, group_id in _matching_pairs(
            [set(row["accounts"]) & (set(roles) - ambiguous) for row in _mapped_candidates(runs["exp2"]["candidates"], account_map)], scalper_groups,
        )}
        exp3_detected = {group_id for _, group_id in _matching_pairs(
            [set(row["accounts"]) & (set(roles) - ambiguous) for row in _mapped_candidates(runs["exp3"]["candidates"], account_map)], scalper_groups,
        )}
        exp2_only = len(exp2_detected - exp3_detected)
        exp3_only = len(exp3_detected - exp2_detected)
        all_candidates = [candidate for run in runs.values() for candidate in run["candidates"]]
        round_unmapped = {account for candidate in all_candidates for account in candidate["accounts"] if account not in account_map}
        feature_steps = []
        for step, model in (("exp2", "exp2"), ("+E1", "exp3_e1"), ("+E1+E2", "exp3_e1_e2"), ("+E1+E2+E3", "exp3")):
            values = metrics[model]
            feature_steps.append({
                "step": step,
                "model": model,
                "groupPrecisionAt3": values["groupPrecisionAt3"],
                "groupPrecisionAt5": values["groupPrecisionAt5"],
                "groupPrecisionAt10": values["groupPrecisionAt10"],
                "groupRecallAt5": values["groupRecallAt5"],
                "candidatePrecisionAt5": values["candidatePrecisionAt5"],
                "candidatePrecisionAt20": values["candidatePrecisionAt20"],
                "normalHighExposureGroupCount": values["normalHighExposureGroupCount"],
                "normalGroupCount": values["normalGroupCount"],
                "normalHighExposureAccountCount": values["normalHighExposureAccountCount"],
                "uniqueReviewAccountsAt5": values["uniqueReviewAccountsAt5"],
                "investigationCostAccountsPerMatchedGroupAt5": values["investigationCostAccountsPerMatchedGroupAt5"],
            })
        evaluation_results[str(evaluation_round)] = {
            "evaluationId": manifest["evaluationId"],
            "freezeManifestSha256": manifest["manifestSha256"],
            "inputSha256": manifest["inputSha256"],
            "scopeSha256": manifest["scopeSha256"],
            "results": metrics,
            "featureAdditionComparison": {"status": "COMPUTED", "steps": feature_steps},
            "algorithmStatus": {model: run["algorithmStatus"] for model, run in runs.items()},
            "productCommit": {model: run["productCommit"] for model, run in runs.items()},
            "hypotheses": hypotheses,
            "pairedGroupDetectionMcNemar": {"exp2Only": exp2_only, "exp3Only": exp3_only,
                                             "exactTwoSidedPValue": _exact_mcnemar_p_value(exp2_only, exp3_only)},
            "unmappedCandidateAccountCount": len(round_unmapped),
        }
    output = {
        "schemaVersion": "td-exp3-evaluation-score-v2",
        "frozenEvaluationRounds": 2,
        "evaluations": evaluation_results,
        "truthSha256": hashlib.sha256(truth_bytes).hexdigest(),
        "accountMapSha256": hashlib.sha256(map_bytes).hexdigest() if map_bytes else None,
        "scoreGeneratedAtUtc": datetime.now(timezone.utc).isoformat(),
        "unmappedCandidateAccountIds": [],
        "truthAccountCounts": {"scalperGroups": len(scalper_groups), "normalGroups": len(normal_groups), "normalAccounts": len(normal_accounts), "ambiguousAccounts": len(ambiguous)},
        "truthReadAfterBothRoundsFrozen": True,
        "limitations": ["Candidate identifiers and account identifiers are omitted from the aggregate score output.", "Hypotheses requiring unprovided scenario inputs are NOT_ASSESSABLE.", "This tool reports supplied result files and does not claim to execute GDS."],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"score-{evaluation_results['1']['evaluationId']}-{evaluation_results['2']['evaluationId']}.json"
    report_target = target.with_suffix(".md")
    if target.exists() or report_target.exists():
        raise FileExistsError("evaluation score output already exists")
    with target.open("x", encoding="utf-8") as stream:
        json.dump(output, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write("\n")
    with report_target.open("x", encoding="utf-8") as stream:
        stream.write(_markdown_report(output))
    return target


def _markdown_report(output: dict[str, Any]) -> str:
    lines = ["# exp2 및 exp3 평가 요약", "", "동결된 두 평가 회차를 각각 채점했습니다. 원본 계정 식별자는 보고서에 포함하지 않습니다.", ""]
    for round_number in ("1", "2"):
        result = output["evaluations"][round_number]
        lines.extend([f"## 평가 회차 {round_number}", "", "### 기능 단계 비교", "",
                      "| 단계 | Group P@3 | Group P@5 | Group P@10 | Group Recall@5 | 정상 집단 HIGH 노출/전체 | HIGH 정상 계정 수 | 후보 Precision@5 | 후보 Precision@20 | 고유 검토 계정 수 | 매칭 집단당 조사 계정 수 |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for item in result["featureAdditionComparison"]["steps"]:
            normal_groups = "{}/{}".format(_display_metric(item["normalHighExposureGroupCount"]),
                                             _display_metric(item["normalGroupCount"]))
            lines.append("| {step} | {p3} | {p5} | {p10} | {recall} | {normal} | {normal_accounts} | {candidate5} | {candidate20} | {reviewed} | {cost} |".format(
                step=item["step"], p3=_display_metric(item["groupPrecisionAt3"]),
                p5=_display_metric(item["groupPrecisionAt5"]), p10=_display_metric(item["groupPrecisionAt10"]),
                recall=_display_metric(item["groupRecallAt5"]), normal=normal_groups,
                normal_accounts=_display_metric(item["normalHighExposureAccountCount"]),
                candidate5=_display_metric(item["candidatePrecisionAt5"]),
                candidate20=_display_metric(item["candidatePrecisionAt20"]),
                reviewed=_display_metric(item["uniqueReviewAccountsAt5"]),
                cost=_display_metric(item["investigationCostAccountsPerMatchedGroupAt5"]),
            ))
        paired = result["pairedGroupDetectionMcNemar"]
        lines.extend(["", "집단 검출 McNemar: exp2만 {exp2}, exp3만 {exp3}, 양측 p={p}".format(
            exp2=paired["exp2Only"], exp3=paired["exp3Only"], p=paired["exactTwoSidedPValue"]), ""])
        lines.extend(["", "### 가설 판정", "", "| 가설 | 상태 |", "| --- | --- |"])
        for hypothesis, value in result["hypotheses"].items():
            lines.append(f"| {hypothesis} | {value['status']} |")
        lines.append("")
    lines.extend(["## 해석 한계", "", "등록된 시나리오 입력이 없는 가설은 NOT_ASSESSABLE로 남겼습니다. 이 보고서는 전달받은 결과를 요약하며 실제 GDS 실행을 주장하지 않습니다.", ""])
    return "\n".join(lines)


def _display_metric(value: Any) -> str:
    return "N/A" if value is None else str(value)


def _legacy_candidate_precision_at5(candidates: list[dict[str, Any]], roles: dict[str, str], ambiguous: set[str]) -> float | None:
    known = set(roles) - ambiguous
    selected = candidates[:5]
    evaluable = [set(row["accounts"]) & known for row in selected]
    evaluable = [members for members in evaluable if members]
    if not evaluable:
        return None
    positive = {account for account, role in roles.items() if role.startswith("SCALPER_")}
    return sum(1 for members in evaluable if len(members & positive) * 2 > len(members)) / len(evaluable)
