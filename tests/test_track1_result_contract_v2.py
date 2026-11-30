"""결과 계약 v2, 동결, 채점 진입의 거절 사례 시험입니다(보충 사전등록 4절). 합성 가짜 값만 씁니다."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from evaluation.track1.exp3_compare import (
    LEGACY_SCHEMA, canonical_sha256, freeze_exp3, manifest_file_sha256, score_exp3,
)
from tests.exp3_contract_fixtures import contract_result, write

EVALUATION_ID = "33333333-3333-4333-8333-333333333333"
EVALUATION_ID_2 = "44444444-4444-4444-8444-444444444444"
SINGLE_EVENT = {"perf-A1": "EVT-A", "perf-A2": "EVT-A"}
ROWS = [{"candidateId": "c1", "score": 0.5, "accounts": ["alias-a", "alias-b"]}]
MODELS = ("v2", "exp2", "exp3_e1", "exp3_e1_e2", "exp3")


def rehash(value: dict) -> dict:
    """변조 시험에서 내부 문서를 바꾼 뒤 해시를 다시 맞춥니다(해시 자체는 맞지만 규칙 위반인 경우 시험)."""
    for key, document in (("sourceInputSha256", "sourceInput"), ("scopeSha256", "scope"),
                          ("modelInputSha256", "modelInput"), ("executionConfigSha256", "executionConfig")):
        value[key] = canonical_sha256(value[document])
    return value


class ResultContractV2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def files(self, evaluation_id=EVALUATION_ID, events=SINGLE_EVENT, mutate=None, prefix="set"):
        paths = {}
        for model in MODELS:
            value = contract_result(model, ROWS, evaluation_id, performance_events=events)
            if mutate is not None:
                value = mutate(model, value) or value
            paths[model] = write(self.root / f"{prefix}-{evaluation_id[:4]}-{model}.json", value)
        return paths

    def freeze(self, paths, evaluation_id=EVALUATION_ID, evaluation_round=1, h2=None, output="frozen"):
        return freeze_exp3(evaluation_id=evaluation_id, evaluation_round=evaluation_round, v2_path=paths["v2"],
                           exp2_path=paths["exp2"], exp3_e1_path=paths["exp3_e1"], exp3_e1_e2_path=paths["exp3_e1_e2"],
                           exp3_path=paths["exp3"], output_dir=self.root / output, h2_exp2_paths=h2)

    def assert_freeze_rejected(self, message, mutate=None, **kwargs):
        paths = self.files(mutate=mutate)
        with self.assertRaisesRegex(ValueError, message):
            self.freeze(paths, **kwargs)

    def test_single_event_set_freezes_without_manifest_self_hash(self):
        manifest_path = self.freeze(self.files())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertNotIn("manifestSha256", manifest)
        self.assertEqual(manifest["events"], ["EVT-A"])
        self.assertEqual(manifest["h2Exp2"], {})
        self.assertEqual({entry["featureStage"] for entry in manifest["models"].values()},
                         {"V2", "EXP2", "E1", "E1_E2", "E1_E2_E3"})
        self.assertRegex(manifest_file_sha256(manifest_path), r"^[0-9a-f]{64}$")

    def test_missing_model_file_is_rejected(self):
        paths = self.files()
        paths["exp3_e1"] = self.root / "never-exported.json"
        with self.assertRaises(FileNotFoundError):
            self.freeze(paths)

    def test_not_completed_or_proxy_results_are_rejected(self):
        self.assert_freeze_rejected("only completed", lambda m, v: {**v, "analysisStatus": "BLOCKED"} if m == "exp3" else v)
        self.assert_freeze_rejected("proxy results are not accepted",
                                    lambda m, v: {**v, "algorithmStatus": {"louvain": "EXECUTED:networkx-proxy"}} if m == "exp2" else v)

    def test_stage_projection_and_band_mismatches_are_rejected(self):
        self.assert_freeze_rejected("featureStage", lambda m, v: {**v, "featureStage": "E1_E2_E3"} if m == "exp3_e1" else v)
        self.assert_freeze_rejected("score or projection version",
                                    lambda m, v: {**v, "projectionVersion": "projection-v3-exp3-continuity-ipwindow-2offset"} if m == "exp3_e1" else v)

        def v2_contract_band(model, value):
            if model == "v2":
                value["bandThresholds"] = ["0.40", "0.20"]
            return value
        self.assert_freeze_rejected("band thresholds", v2_contract_band)

        def wrong_band(model, value):
            if model == "v2":
                value["candidates"][0]["priorityBand"] = "HIGH"  # 0.5는 v2 기준(0.6/0.3)에서 MEDIUM
            return value
        self.assert_freeze_rejected("registered thresholds", wrong_band)

    def test_swapped_or_reused_runs_are_rejected(self):
        paths = self.files()
        exp3 = json.loads(paths["exp3"].read_text(encoding="utf-8"))
        swapped = write(self.root / "swapped.json", {**exp3, "model": "exp3_e1"})
        with self.assertRaisesRegex(ValueError, "featureStage"):
            self.freeze({**paths, "exp3_e1": swapped})

        def reuse_run(model, value):
            if model == "exp3_e1_e2":
                value["sourceIds"] = [f"exp3-run-set-{EVALUATION_ID[:8]}"]
            return value
        self.assert_freeze_rejected("independent product run", reuse_run)

    def test_source_scope_as_of_and_execution_mismatches_are_rejected(self):
        def other_source(model, value):
            if model == "exp2":
                value["sourceInput"]["files"][0]["rows"] += 1
                rehash(value)
            return value
        self.assert_freeze_rejected("same original input, scope and T_asOf", other_source)

        def other_as_of(model, value):
            if model != "v2":
                return value
            value["scope"]["analysisAsOf"] = "2026-11-25T15:00:00.000001Z"
            value["analysisAsOf"] = value["scope"]["analysisAsOf"]
            return rehash(value)
        self.assert_freeze_rejected("same original input, scope and T_asOf", other_as_of)

        def other_commit(model, value):
            if model == "exp3":
                value["executionConfig"]["backendCommit"] = "d" * 40
                rehash(value)
            return value
        self.assert_freeze_rejected("same product commits", other_commit)

        def stale_hash(model, value):
            if model == "exp3":
                value["scope"]["supplierNamespace"] = "OTHER"
            return value
        self.assert_freeze_rejected("scopeSha256 does not match", stale_hash)

    def test_v2_must_record_unused_as_of_and_multi_models_the_set_as_of(self):
        def v2_used(model, value):
            if model == "v2":
                value["executionConfig"]["analysisAsOfUsage"] = "USED"
                rehash(value)
            return value
        self.assert_freeze_rejected("does not use analysisAsOf", v2_used)

        def run_as_of(model, value):
            if model == "exp2":
                value["executionConfig"]["analysisAsOf"] = "2026-11-25T16:00:00.000000Z"
                rehash(value)
            return value
        self.assert_freeze_rejected("T_asOf", run_as_of)

    def test_legacy_v1_results_cannot_be_frozen(self):
        self.assert_freeze_rejected("development records only", lambda m, v: {**v, "schemaVersion": LEGACY_SCHEMA} if m == "v2" else v)

    def test_links_only_for_e2_stages(self):
        link = {"signalType": "RESOURCE_CONTINUITY", "sourceCandidateId": "c1", "targetCandidateId": "c1",
                "sharedResourceTypes": ["device_id_hash"], "qualificationBasis": "MULTI_TYPE_SHARED"}
        self.assert_freeze_rejected("without E2", lambda m, v: {**v, "candidateLinks": [link]} if m == "exp3_e1" else v)

    def test_multi_event_set_requires_matching_per_event_h2_inputs(self):
        events = {"perf-A1": "EVT-A", "perf-B1": "EVT-B"}
        paths = self.files(events=events)
        with self.assertRaisesRegex(ValueError, "per-event H2 exp2 result for every event"):
            self.freeze(paths)
        h2_a = write(self.root / "h2-a.json", contract_result("exp2", ROWS, EVALUATION_ID, event="EVT-A", performance_events=events))
        with self.assertRaisesRegex(ValueError, "every event"):
            self.freeze(paths, h2={"EVT-A": h2_a})
        wrong_b = contract_result("exp2", ROWS, EVALUATION_ID, event="EVT-B", performance_events=events)
        wrong_b["scope"]["analysisEndAt"] = "2026-11-25T14:00:00.000000Z"
        rehash(wrong_b)
        with self.assertRaisesRegex(ValueError, "share the set window"):
            self.freeze(paths, h2={"EVT-A": h2_a, "EVT-B": write(self.root / "h2-b-wrong.json", wrong_b)})
        h2_b = write(self.root / "h2-b.json", contract_result("exp2", ROWS, EVALUATION_ID, event="EVT-B", performance_events=events))
        manifest = json.loads(self.freeze(paths, h2={"EVT-A": h2_a, "EVT-B": h2_b}).read_text(encoding="utf-8"))
        self.assertEqual(sorted(manifest["h2Exp2"]), ["EVT-A", "EVT-B"])

    def test_existing_freeze_is_not_overwritten(self):
        paths = self.files()
        self.freeze(paths)
        with self.assertRaises(FileExistsError):
            self.freeze(paths)

    def frozen_pair(self):
        first = self.freeze(self.files(EVALUATION_ID), EVALUATION_ID, 1)
        second = self.freeze(self.files(EVALUATION_ID_2, prefix="two"), EVALUATION_ID_2, 2)
        return first, second

    def test_score_refuses_to_open_truth_without_matching_external_manifest_hashes(self):
        first, second = self.frozen_pair()
        missing_truth = self.root / "truth-must-not-be-read.json"
        with self.assertRaisesRegex(ValueError, "two distinct external"):
            score_exp3(freeze_dir=self.root / "frozen", truth_path=missing_truth, account_map_path=missing_truth,
                       output_dir=self.root / "scores")
        with self.assertRaisesRegex(ValueError, "does not match the external record"):
            score_exp3(freeze_dir=self.root / "frozen", truth_path=missing_truth, account_map_path=missing_truth,
                       output_dir=self.root / "scores", expected_manifest_sha256s=[manifest_file_sha256(first), "0" * 64])

    def test_tampered_manifest_or_result_is_rejected_before_truth(self):
        first, second = self.frozen_pair()
        hashes = [manifest_file_sha256(first), manifest_file_sha256(second)]
        missing_truth = self.root / "truth-must-not-be-read.json"
        result_file = first.parent / "exp3.json"
        original = result_file.read_bytes()
        result_file.write_bytes(original + b" ")
        with self.assertRaisesRegex(ValueError, "integrity check failed"):
            score_exp3(freeze_dir=self.root / "frozen", truth_path=missing_truth, account_map_path=missing_truth,
                       output_dir=self.root / "scores", expected_manifest_sha256s=hashes)
        result_file.write_bytes(original)
        second.write_bytes(second.read_bytes().replace(b'"NOT_READ"', b'"NOT_READ" ', 1))
        with self.assertRaisesRegex(ValueError, "does not match the external record"):
            score_exp3(freeze_dir=self.root / "frozen", truth_path=missing_truth, account_map_path=missing_truth,
                       output_dir=self.root / "scores", expected_manifest_sha256s=hashes)

    def test_h8_rejects_pairs_within_the_same_event(self):
        first, second = self.frozen_pair()
        truth = write(self.root / "truth.json", {
            "accountRoles": {"a": "SCALPER_SWAP", "b": "SCALPER_SWAP"},
            "scenarioInputs": {"H8": {"accountPairs": [{"leftAccountId": "a", "rightAccountId": "b",
                                                        "leftPerformanceId": "perf-A1", "rightPerformanceId": "perf-A2"}]}},
        })
        mapping = write(self.root / "map.json", {"candidateToTruthAccount": {"alias-a": "a", "alias-b": "b"}})
        with self.assertRaisesRegex(ValueError, "cross different events"):
            score_exp3(freeze_dir=self.root / "frozen", truth_path=truth, account_map_path=mapping,
                       output_dir=self.root / "scores",
                       expected_manifest_sha256s=[manifest_file_sha256(first), manifest_file_sha256(second)])


if __name__ == "__main__":
    unittest.main()


class ScenarioSetRunTests(unittest.TestCase):
    """시나리오 태그 없는 동결 세트 run으로 H4, H10, H11은 판정하고 H7은 판정 불가로 남기는지 확인합니다."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_untagged_set_run_scores_set_level_scenarios_but_not_h7(self):
        rows = [{"candidateId": "c1", "score": 0.5, "accounts": ["alias-cancel", "alias-rebook"]},
                {"candidateId": "c2", "score": 0.45, "accounts": ["alias-ip-a", "alias-ip-b"]}]
        manifests = []
        for evaluation_round, evaluation_id in ((1, EVALUATION_ID), (2, EVALUATION_ID_2)):
            paths = {model: write(self.root / f"{evaluation_round}-{model}.json",
                                  contract_result(model, rows, evaluation_id, performance_events=SINGLE_EVENT))
                     for model in MODELS}
            manifests.append(freeze_exp3(evaluation_id=evaluation_id, evaluation_round=evaluation_round, v2_path=paths["v2"],
                                         exp2_path=paths["exp2"], exp3_e1_path=paths["exp3_e1"],
                                         exp3_e1_e2_path=paths["exp3_e1_e2"], exp3_path=paths["exp3"],
                                         output_dir=self.root / "frozen"))
        roles = {"cancel": "UNKNOWN_CANCEL", "rebook": "UNKNOWN_REBOOK", "ip-a": "SCALPER_IP", "ip-b": "SCALPER_IP",
                 "home": "NORMAL_HOME", "s7": "SCALPER_H7", "s7b": "SCALPER_H7"}
        truth = write(self.root / "truth.json", {"accountRoles": roles, "scenarioInputs": {
            "H4": {"scenarioId": "home", "accountIds": ["home"], "sameHomeIp": True, "minutesAfterSaleOpen": 60, "separateBookings": True},
            "H7": {"groups": [{"accountIds": ["s7", "s7b"], "concentratedScenarioId": "c", "dispersedScenarioId": "d"}]},
            "H10": {"scenarioId": "rebook", "accountPairs": [{"cancelAccountId": "cancel", "rebookAccountId": "rebook"}]},
            "H11": {"scenarioId": "ip-boundary", "groups": [["ip-a", "ip-b"]]},
        }})
        mapping = write(self.root / "map.json", {"candidateToTruthAccount": {
            "alias-cancel": "cancel", "alias-rebook": "rebook", "alias-ip-a": "ip-a", "alias-ip-b": "ip-b",
            "alias-home": "home", "alias-s7": "s7", "alias-s7b": "s7b"}})
        output = score_exp3(freeze_dir=self.root / "frozen", truth_path=truth, account_map_path=mapping,
                            output_dir=self.root / "scores",
                            expected_manifest_sha256s=[manifest_file_sha256(path) for path in manifests])
        hypotheses = json.loads(output.read_text(encoding="utf-8"))["evaluations"]["1"]["hypotheses"]
        self.assertEqual(hypotheses["H4"], {"status": "SUPPORTED", "selectedNormalAccountCount": 0})
        self.assertEqual(hypotheses["H10"]["status"], "SUPPORTED")
        self.assertEqual(hypotheses["H11"]["status"], "NOT_SUPPORTED")
        self.assertEqual(hypotheses["H7"]["status"], "NOT_ASSESSABLE")

    def test_scenario_bound_to_another_event_is_not_scored_in_this_set(self):
        rows = [{"candidateId": "c1", "score": 0.5, "accounts": ["alias-cancel", "alias-rebook"]}]
        manifests = []
        for evaluation_round, evaluation_id in ((1, EVALUATION_ID), (2, EVALUATION_ID_2)):
            paths = {model: write(self.root / f"{evaluation_round}-{model}.json",
                                  contract_result(model, rows, evaluation_id, performance_events=SINGLE_EVENT))
                     for model in MODELS}
            manifests.append(freeze_exp3(evaluation_id=evaluation_id, evaluation_round=evaluation_round, v2_path=paths["v2"],
                                         exp2_path=paths["exp2"], exp3_e1_path=paths["exp3_e1"],
                                         exp3_e1_e2_path=paths["exp3_e1_e2"], exp3_path=paths["exp3"],
                                         output_dir=self.root / "frozen"))
        set_event = json.loads(Path(manifests[0]).parent.joinpath("exp3.json").read_text(encoding="utf-8"))["scope"]["ledgerScopes"][0]["sourceEventCode"]
        roles = {"cancel": "UNKNOWN_CANCEL", "rebook": "UNKNOWN_REBOOK", "home": "NORMAL_HOME"}
        truth = write(self.root / "truth.json", {"accountRoles": roles, "scenarioInputs": {
            "H4": {"scenarioId": "home", "eventCode": "OTHER-EVENT", "accountIds": ["home"], "sameHomeIp": True,
                   "minutesAfterSaleOpen": 60, "separateBookings": True},
            "H10": {"scenarioId": "rebook", "eventCode": set_event,
                    "accountPairs": [{"cancelAccountId": "cancel", "rebookAccountId": "rebook"}]},
        }})
        mapping = write(self.root / "map.json", {"candidateToTruthAccount": {
            "alias-cancel": "cancel", "alias-rebook": "rebook", "alias-home": "home"}})
        output = score_exp3(freeze_dir=self.root / "frozen", truth_path=truth, account_map_path=mapping,
                            output_dir=self.root / "scores",
                            expected_manifest_sha256s=[manifest_file_sha256(path) for path in manifests])
        hypotheses = json.loads(output.read_text(encoding="utf-8"))["evaluations"]["1"]["hypotheses"]
        self.assertEqual(hypotheses["H4"], {"status": "NOT_ASSESSABLE",
                                            "reason": "the registered scenario event is outside this evaluation set"})
        self.assertEqual(hypotheses["H10"]["status"], "SUPPORTED")

    def test_h3_is_not_assessable_when_required_h1_groups_are_absent_on_performance_b(self):
        performance_events = {"perf-A1": "EVT-A", "perf-B1": "EVT-A"}
        rows = [{"candidateId": "b-candidate", "score": 0.5,
                 "accounts": ["alias-g1", "alias-f1"], "performanceIds": ["perf-B1"]}]
        manifests = []
        for evaluation_round, evaluation_id in ((1, EVALUATION_ID), (2, EVALUATION_ID_2)):
            paths = {model: write(self.root / f"h3-{evaluation_round}-{model}.json",
                                  contract_result(model, rows, evaluation_id, performance_events=performance_events))
                     for model in MODELS}
            manifests.append(freeze_exp3(evaluation_id=evaluation_id, evaluation_round=evaluation_round, v2_path=paths["v2"],
                                         exp2_path=paths["exp2"], exp3_e1_path=paths["exp3_e1"],
                                         exp3_e1_e2_path=paths["exp3_e1_e2"], exp3_path=paths["exp3"],
                                         output_dir=self.root / "h3-frozen"))
        roles = {"g1": "SCALPER_G1", "g2": "SCALPER_G2", "g3": "SCALPER_G3",
                 "f1": "NORMAL_F1", "f2": "NORMAL_F2"}
        truth = write(self.root / "h3-truth.json", {"accountRoles": roles, "scenarioInputs": {
            "H3": {"scenarioId": "day-three-b", "eventCode": "EVT-A", "performanceId": "perf-B1",
                   "day": 3, "performanceName": "B", "roleSwap": ["P1", "P3"], "newBrowserProfile": True},
        }})
        mapping = write(self.root / "h3-map.json", {"candidateToTruthAccount": {
            "alias-g1": "g1", "alias-g2": "g2", "alias-g3": "g3", "alias-f1": "f1", "alias-f2": "f2"}})
        output = score_exp3(freeze_dir=self.root / "h3-frozen", truth_path=truth, account_map_path=mapping,
                            output_dir=self.root / "h3-scores",
                            expected_manifest_sha256s=[manifest_file_sha256(path) for path in manifests])
        h3 = json.loads(output.read_text(encoding="utf-8"))["evaluations"]["1"]["hypotheses"]["H3"]
        self.assertEqual(h3["status"], "NOT_ASSESSABLE")
        self.assertIn("SCALPER_G2", h3["reason"])
        self.assertIn("NORMAL_F2", h3["reason"])
