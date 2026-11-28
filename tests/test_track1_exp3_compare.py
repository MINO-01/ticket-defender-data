import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from evaluation.track1.exp3_compare import freeze_exp3, score_exp3


EVALUATION_ID = "11111111-1111-4111-8111-111111111111"
EVALUATION_ID_2 = "22222222-2222-4222-8222-222222222222"


def result(model, score_version, projection_version, candidates, evaluation_id=EVALUATION_ID):
    return {
        "schemaVersion": "td-exp3-evaluation-result-v1",
        "evaluationId": evaluation_id,
        "model": model,
        "analysisStatus": "COMPLETED",
        "scoreVersion": score_version,
        "projectionVersion": projection_version,
        "inputSha256": hashlib.sha256(b"same-synthetic-input").hexdigest(),
        "scopeSha256": hashlib.sha256(b"same-synthetic-scope").hexdigest(),
        "productCommit": "a" * 40,
        "algorithmStatus": {"gdsLouvain": "COMPLETED"},
        "candidates": candidates,
    }


def candidate(identifier, score, accounts):
    band = "HIGH" if score >= 0.4 else "MEDIUM" if score >= 0.2 else "LOW"
    return {"candidateId": identifier, "score": score, "priorityBand": band, "accounts": accounts}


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


if __name__ == "__main__":
    unittest.main()
