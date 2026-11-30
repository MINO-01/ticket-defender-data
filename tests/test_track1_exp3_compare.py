import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tests.exp3_contract_fixtures import contract_result, freeze_set, score_set


def freeze_exp3(*, evaluation_id, evaluation_round, v2_path, exp2_path, exp3_e1_path, exp3_e1_e2_path, exp3_path, output_dir):
    """기존 시험 호출을 결과 계약 v2 동결(공연별 H2 입력 포함)로 연결합니다."""
    inputs = {"v2": v2_path, "exp2": exp2_path, "exp3_e1": exp3_e1_path, "exp3_e1_e2": exp3_e1_e2_path, "exp3": exp3_path}
    return freeze_set(root=Path(v2_path).parent, evaluation_id=evaluation_id, evaluation_round=evaluation_round,
                      inputs=inputs, output_dir=output_dir)


def score_exp3(*, freeze_dir, truth_path, account_map_path, output_dir):
    """외부 기록에서 가져온 것으로 보는 manifest 해시와 함께 채점합니다."""
    return score_set(freeze_root=freeze_dir, truth_path=truth_path, account_map_path=account_map_path, output_dir=output_dir)


EVALUATION_ID = "11111111-1111-4111-8111-111111111111"
EVALUATION_ID_2 = "22222222-2222-4222-8222-222222222222"


def result(model, score_version, projection_version, candidates, evaluation_id=EVALUATION_ID, **extra):
    """시험 행을 결과 계약 v2 파일 내용으로 감쌉니다. 버전 인자는 보충 사전등록 표로 대체됩니다."""
    return contract_result(model, candidates, evaluation_id, **extra)


def candidate(identifier, score, accounts, **extra):
    band = "HIGH" if score >= 0.4 else "MEDIUM" if score >= 0.2 else "LOW"
    return {"candidateId": identifier, "score": score, "priorityBand": band, "accounts": accounts, **extra}


class Exp3FreezeScoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.inputs = {1: {}, 2: {}}
        models = {
            "v2": ("score-v2-exp1", "projection-v2.1-account-relative-hub"),
            "exp2": ("score-v2-exp2-multi-performance-recurrence", "projection-v2.2-exp2-ipwindow-softhub"),
            "exp3_e1": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
            "exp3_e1_e2": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
            "exp3": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
        }
        rows = [candidate("scalper", 0.60, ["alias-a", "alias-b"]), candidate("normal", 0.41, ["alias-n1", "alias-n2"])]
        for evaluation_round, evaluation_id in ((1, EVALUATION_ID), (2, EVALUATION_ID_2)):
            for model, (score_version, projection_version) in models.items():
                path = self.root / f"{evaluation_round}-{model}.json"
                path.write_text(json.dumps(result(model, score_version, projection_version, rows, evaluation_id)), encoding="utf-8")
                self.inputs[evaluation_round][model] = path
            self.freeze = freeze_exp3(
                evaluation_id=evaluation_id, evaluation_round=evaluation_round,
                v2_path=self.inputs[evaluation_round]["v2"], exp2_path=self.inputs[evaluation_round]["exp2"],
                exp3_e1_path=self.inputs[evaluation_round]["exp3_e1"],
                exp3_e1_e2_path=self.inputs[evaluation_round]["exp3_e1_e2"],
                exp3_path=self.inputs[evaluation_round]["exp3"], output_dir=self.root / "frozen",
            )

    def tearDown(self):
        self.temp.cleanup()

    def test_freeze_records_hashes_without_truth_or_mapping(self):
        manifest = json.loads(self.freeze.read_text(encoding="utf-8"))
        self.assertEqual(manifest["truthAccess"], "NOT_READ")
        self.assertEqual(manifest["mappingAccess"], "NOT_READ")
        self.assertEqual(manifest["evaluationRound"], 2)
        self.assertEqual(set(manifest["models"]), {"v2", "exp2", "exp3_e1", "exp3_e1_e2", "exp3"})
        with self.assertRaises(FileExistsError):
            freeze_exp3(
                evaluation_id=EVALUATION_ID, evaluation_round=1,
                v2_path=self.inputs[1]["v2"], exp2_path=self.inputs[1]["exp2"],
                exp3_e1_path=self.inputs[1]["exp3_e1"],
                exp3_e1_e2_path=self.inputs[1]["exp3_e1_e2"],
                exp3_path=self.inputs[1]["exp3"], output_dir=self.root / "frozen",
            )

    def test_score_refuses_to_read_truth_until_both_rounds_are_frozen(self):
        one_round = self.root / "one-round"
        freeze_exp3(
            evaluation_id=EVALUATION_ID, evaluation_round=1,
            v2_path=self.inputs[1]["v2"], exp2_path=self.inputs[1]["exp2"],
            exp3_e1_path=self.inputs[1]["exp3_e1"],
            exp3_e1_e2_path=self.inputs[1]["exp3_e1_e2"],
            exp3_path=self.inputs[1]["exp3"], output_dir=one_round,
        )
        with self.assertRaisesRegex(ValueError, "both evaluation rounds"):
            score_exp3(freeze_dir=one_round, truth_path=self.root / "does-not-exist.json",
                       account_map_path=self.root / "also-missing.json", output_dir=self.root / "scores")

    def test_score_rejects_repository_output_path(self):
        repository = Path(__file__).resolve().parents[1]
        with self.assertRaisesRegex(ValueError, "outside the Git repository"):
            score_exp3(freeze_dir=self.root / "frozen", truth_path=self.root / "not-read.json",
                       account_map_path=self.root / "not-read-map.json", output_dir=repository)

    def test_score_checks_frozen_hash_then_computes_registered_group_metrics(self):
        truth = self.root / "truth.json"
        truth.write_text(json.dumps({"accountRoles": {
            "a": "SCALPER_G1", "b": "SCALPER_G1", "n1": "NORMAL_F1", "n2": "NORMAL_F1",
        }}), encoding="utf-8")
        mapping = self.root / "mapping.json"
        mapping.write_text(json.dumps({"candidateToTruthAccount": {
            "alias-a": "a", "alias-b": "b", "alias-n1": "n1", "alias-n2": "n2",
        }}), encoding="utf-8")
        output = score_exp3(freeze_dir=self.root / "frozen", truth_path=truth, account_map_path=mapping, output_dir=self.root / "scores")
        score = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(score["frozenEvaluationRounds"], 2)
        self.assertEqual(set(score["evaluations"]), {"1", "2"})
        round_one = score["evaluations"]["1"]
        self.assertEqual(round_one["results"]["exp3"]["groupPrecisionAt5"], 0.5)
        self.assertEqual(round_one["results"]["exp3"]["groupRecallAt5"], 1.0)
        self.assertEqual(round_one["results"]["exp3"]["normalHighExposureGroupCount"], 1)
        self.assertEqual(round_one["results"]["exp3"]["normalHighExposureAccountCount"], 2)
        self.assertEqual(round_one["results"]["exp3"]["uniqueReviewAccountsAt5"], 4)
        self.assertEqual(round_one["results"]["exp3"]["matchedGroupDiscoveryCostAt5"][0]["uniqueAccountsReviewed"], 2)
        self.assertEqual(round_one["hypotheses"]["H9"]["status"], "SUPPORTED")
        self.assertEqual(round_one["pairedGroupDetectionMcNemar"], {"exp2Only": 0, "exp3Only": 0, "exactTwoSidedPValue": 1.0})
        self.assertEqual([step["step"] for step in round_one["featureAdditionComparison"]["steps"]], ["exp2", "+E1", "+E1+E2", "+E1+E2+E3"])
        self.assertEqual(score["truthReadAfterBothRoundsFrozen"], True)
        self.assertNotIn("alias-a", output.read_text(encoding="utf-8"))
        report = output.with_suffix(".md").read_text(encoding="utf-8")
        self.assertIn("기능 단계 비교", report)
        self.assertNotIn("alias-a", report)

    def test_modified_frozen_result_is_rejected_before_truth_is_read(self):
        frozen_exp3 = self.freeze.parent / "exp3.json"
        frozen_exp3.write_text(frozen_exp3.read_text(encoding="utf-8") + " ", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "integrity check failed"):
            score_exp3(freeze_dir=self.root / "frozen", truth_path=self.root / "does-not-exist.json", account_map_path=self.root / "also-missing.json", output_dir=self.root / "scores")

    def test_registered_scenario_inputs_compute_hypotheses_h3_through_h12(self):
        scenario_root = self.root / "scenario-run"
        scenario_root.mkdir()
        role_groups = {
            **{f"s{group}{suffix}": f"SCALPER_G{group}" for group in (1, 2, 3) for suffix in ("a", "b")},
            **{f"f{group}{suffix}": f"NORMAL_F{group}" for group in (1, 2) for suffix in ("a", "b")},
        }
        role_groups.update({
            "n4a": "NORMAL_H4", "n4b": "NORMAL_H4", "n6": "NORMAL_H6", "s6": "SCALPER_WIFI",
            "s7a": "SCALPER_H7", "s7b": "SCALPER_H7", "swapA": "SCALPER_SWAP", "swapB": "SCALPER_SWAP",
            "cancelA": "UNKNOWN_CANCEL", "rebookB": "UNKNOWN_REBOOK", "ipA": "SCALPER_IP", "ipB": "SCALPER_IP",
            "fa": "UNKNOWN_FAMILY", "fb": "UNKNOWN_FAMILY", "fc": "UNKNOWN_FAMILY",
        })
        mapping = {"candidateToTruthAccount": {account: account for account in role_groups}}
        truth = {
            "accountRoles": role_groups,
            "scenarioInputs": {
                "H3": {"scenarioId": "h3", "performanceId": "perf-B", "day": 3, "performanceName": "B", "roleSwap": ["P1", "P3"], "newBrowserProfile": True},
                "H4": {"scenarioId": "h4", "accountIds": ["n4a", "n4b"], "sameHomeIp": True, "minutesAfterSaleOpen": 60, "separateBookings": True},
                "H5": {"network": "LTE", "participants": [
                    {"participantId": "p1", "accountId": "swapA", "ipTokenHash": "synthetic-token-a"},
                    {"participantId": "p2", "accountId": "swapB", "ipTokenHash": "synthetic-token-b"},
                ]},
                "H6": {"scenarioId": "h6", "normalAccountIds": ["n6"], "sharedWifi": True},
                "H7": {"groups": [{"accountIds": ["s7a", "s7b"], "concentratedScenarioId": "h7-c", "dispersedScenarioId": "h7-d"}]},
                "H8": {"accountPairs": [{"leftAccountId": "swapA", "rightAccountId": "swapB", "leftPerformanceId": "perf-left", "rightPerformanceId": "perf-right"}]},
                "H10": {"scenarioId": "h10", "accountPairs": [{"cancelAccountId": "cancelA", "rebookAccountId": "rebookB"}]},
                "H11": {"scenarioId": "h11", "groups": [["ipA", "ipB"]]},
            },
        }
        truth_path = scenario_root / "truth.json"
        truth_path.write_text(json.dumps(truth), encoding="utf-8")
        mapping_path = scenario_root / "mapping.json"
        mapping_path.write_text(json.dumps(mapping), encoding="utf-8")

        model_versions = {
            "v2": ("score-v2-exp1", "projection-v2.1-account-relative-hub"),
            "exp2": ("score-v2-exp2-multi-performance-recurrence", "projection-v2.2-exp2-ipwindow-softhub"),
            "exp3_e1": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
            "exp3_e1_e2": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
            "exp3": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
        }
        freeze_root = scenario_root / "freezes"
        for evaluation_round, evaluation_id in ((1, EVALUATION_ID), (2, EVALUATION_ID_2)):
            for model, (score_version, projection_version) in model_versions.items():
                rows = [
                    candidate(f"{model}-h3-g{group}", 0.90 - group * 0.02, [f"s{group}a", f"s{group}b"], scenarioId="h3", performanceIds=["perf-B"])
                    for group in (1, 2, 3)
                ]
                rows += [
                    candidate(f"{model}-h3-f{group}", 0.24 - group * 0.02, [f"f{group}a", f"f{group}b"], scenarioId="h3", performanceIds=["perf-B"])
                    for group in (1, 2)
                ]
                rows += [candidate(f"{model}-h4", 0.25, ["h4x", "h4y"], scenarioId="h4")]
                rows += [candidate(f"{model}-h6", 0.35, ["s6", "n6"], scenarioId="h6")]
                rows += [
                    candidate(f"{model}-h7-c-target", 0.80, ["s7a", "s7b"], scenarioId="h7-c"),
                    candidate(f"{model}-h7-c-noise", 0.50, ["h7x", "h7y"], scenarioId="h7-c"),
                    candidate(f"{model}-h7-d-noise", 0.90, ["h7x", "h7y"], scenarioId="h7-d"),
                    candidate(f"{model}-h7-d-target", 0.30, ["s7a", "s7b"], scenarioId="h7-d"),
                ]
                if model == "exp3":
                    rows.append(candidate(f"{model}-h8-pair", 0.68, ["swapA", "swapB"], performanceIds=["perf-left", "perf-right"]))
                    rows.append(candidate(f"{model}-h10-pair", 0.55, ["cancelA", "rebookB", "h10x"], scenarioId="h10"))
                    rows.append(candidate(f"{model}-h11-pair", 0.62, ["ipA", "ipB"], scenarioId="h11"))
                else:
                    rows += [
                        candidate(f"{model}-h8-left", 0.60, ["swapA", "h8x"], performanceIds=["perf-left"]),
                        candidate(f"{model}-h8-right", 0.59, ["swapB", "h8y"], performanceIds=["perf-right"]),
                        candidate(f"{model}-h11-left", 0.60, ["ipA", "h11x"], scenarioId="h11"),
                        candidate(f"{model}-h11-right", 0.59, ["ipB", "h11y"], scenarioId="h11"),
                    ]
                rows += [candidate(f"{model}-family-parent", 0.70, ["fa", "fb", "fc"]), candidate(f"{model}-family-child", 0.60, ["fa", "fb"])]
                input_path = scenario_root / f"{evaluation_round}-{model}.json"
                extra = {}
                if model == "exp3":
                    family_groups = [{"familyId": "family-nested", "candidateIds": [f"{model}-family-parent", f"{model}-family-child"], "familyScore": 0.70}]
                    family_groups.extend({"familyId": f"family-{row['candidateId']}", "candidateIds": [row["candidateId"]], "familyScore": row["score"]} for row in rows if row["candidateId"] not in {f"{model}-family-parent", f"{model}-family-child"})
                    by_candidate = {row["candidateId"]: row for row in rows}
                    family_groups.sort(key=lambda family: (-family["familyScore"], tuple(sorted(set().union(*(set(by_candidate[item]["accounts"]) for item in family["candidateIds"]))))))
                    extra["candidateFamilies"] = family_groups
                input_path.write_text(json.dumps(result(model, score_version, projection_version, rows, evaluation_id, **extra)), encoding="utf-8")
                self.inputs[evaluation_round][model] = input_path
            freeze_exp3(
                evaluation_id=evaluation_id, evaluation_round=evaluation_round,
                v2_path=self.inputs[evaluation_round]["v2"], exp2_path=self.inputs[evaluation_round]["exp2"],
                exp3_e1_path=self.inputs[evaluation_round]["exp3_e1"],
                exp3_e1_e2_path=self.inputs[evaluation_round]["exp3_e1_e2"],
                exp3_path=self.inputs[evaluation_round]["exp3"], output_dir=freeze_root,
            )

        output = score_exp3(freeze_dir=freeze_root, truth_path=truth_path, account_map_path=mapping_path, output_dir=scenario_root / "scores")
        score = json.loads(output.read_text(encoding="utf-8"))
        hypotheses = score["evaluations"]["1"]["hypotheses"]
        self.assertEqual(hypotheses["H1"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H3"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H4"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H5"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H6"]["status"], "OBSERVED")
        self.assertEqual(hypotheses["H7"]["rankDecreasedGroupCount"], 1)
        self.assertEqual(hypotheses["H8"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H9"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H10"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H11"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H12"]["status"], "SUPPORTED")
        report = output.with_suffix(".md").read_text(encoding="utf-8")
        self.assertIn("H12 | SUPPORTED", report)
        self.assertNotIn("synthetic-token-a", output.read_text(encoding="utf-8"))
        self.assertNotIn("swapA", report)

    def test_completed_empty_scenarios_are_scored_as_zero_findings(self):
        scenario_root = self.root / "empty-scenario-run"
        scenario_root.mkdir()
        truth = {
            "accountRoles": {
                "home-a": "NORMAL_HOME", "home-b": "NORMAL_HOME",
                "cancel-a": "UNKNOWN_CANCEL", "rebook-b": "UNKNOWN_REBOOK",
                "ip-a": "SCALPER_IP", "ip-b": "SCALPER_IP",
            },
            "scenarioInputs": {
                "H4": {"scenarioId": "home", "accountIds": ["home-a", "home-b"], "sameHomeIp": True,
                       "minutesAfterSaleOpen": 60, "separateBookings": True},
                "H10": {"scenarioId": "rebook", "accountPairs": [{"cancelAccountId": "cancel-a", "rebookAccountId": "rebook-b"}]},
                "H11": {"scenarioId": "ip-boundary", "groups": [["ip-a", "ip-b"]]},
            },
        }
        truth_path = scenario_root / "truth.json"
        truth_path.write_text(json.dumps(truth), encoding="utf-8")
        mapping_path = scenario_root / "mapping.json"
        mapping_path.write_text(json.dumps({"candidateToTruthAccount": {account: account for account in truth["accountRoles"]}}), encoding="utf-8")
        model_versions = {
            "v2": ("score-v2-exp1", "projection-v2.1-account-relative-hub"),
            "exp2": ("score-v2-exp2-multi-performance-recurrence", "projection-v2.2-exp2-ipwindow-softhub"),
            "exp3_e1": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
            "exp3_e1_e2": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
            "exp3": ("score-v3-exp3-continuity", "projection-v3-exp3-continuity-ipwindow-2offset"),
        }
        freeze_root = scenario_root / "freezes"
        for evaluation_round, evaluation_id in ((1, EVALUATION_ID), (2, EVALUATION_ID_2)):
            files = {}
            for model, (score_version, projection_version) in model_versions.items():
                path = scenario_root / f"{evaluation_round}-{model}.json"
                extra = {"completedScenarioIds": ["home", "rebook", "ip-boundary"]}
                if model == "exp3":
                    extra["candidateFamilies"] = []
                path.write_text(json.dumps(result(model, score_version, projection_version, [], evaluation_id, **extra)), encoding="utf-8")
                files[model] = path
            freeze_exp3(
                evaluation_id=evaluation_id, evaluation_round=evaluation_round,
                v2_path=files["v2"], exp2_path=files["exp2"], exp3_e1_path=files["exp3_e1"],
                exp3_e1_e2_path=files["exp3_e1_e2"], exp3_path=files["exp3"], output_dir=freeze_root,
            )

        output = score_exp3(freeze_dir=freeze_root, truth_path=truth_path, account_map_path=mapping_path, output_dir=scenario_root / "scores")
        hypotheses = json.loads(output.read_text(encoding="utf-8"))["evaluations"]["1"]["hypotheses"]
        self.assertEqual(hypotheses["H4"], {"status": "SUPPORTED", "selectedNormalAccountCount": 0})
        self.assertEqual(hypotheses["H10"]["status"], "NOT_SUPPORTED")
        self.assertEqual(hypotheses["H11"]["status"], "NOT_SUPPORTED")
        self.assertEqual(hypotheses["H11"]["exp2SplitRate"], 1.0)
        self.assertEqual(hypotheses["H12"]["status"], "NOT_SUPPORTED")


if __name__ == "__main__":
    unittest.main()
