"""평가 결과 export 생성 계층(결과 계약 v2) 시험입니다. 합성 가명 값만 사용합니다."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
import uuid

from evaluation.track1.exp3_compare import _read_result
from evaluation.track1.result_export import (
    Execution, ImportRecord, ProductCandidate, ProductLink, ProductRun, ScopeEntry, SourceFile,
    build_result, file_rows, scope_document, source_input_document, verify_result_matches_source, write_result,
)

A, B, C, D = ("1" * 64, "2" * 64, "3" * 64, "4" * 64)
FILE_SHA = "f" * 64
EXECUTION = Execution("a" * 40, "b" * 40, "c" * 64)
START, END = "2026-11-24T09:00:00.000000Z", "2026-11-25T15:00:00.000000Z"
P1, P2 = "perf-1", "perf-2"


def source():
    files = [SourceFile(FILE_SHA, 1234, 20, (("EVT-A", "PERF-A1"), ("EVT-A", "PERF-A2")))]
    records = [ImportRecord(FILE_SHA, 1234, 20, (("EVT-A", "PERF-A2"), ("EVT-A", "PERF-A1")))]
    return source_input_document(files, records)


def scope(source_input, as_of=END):
    entries = [ScopeEntry("event-a", P1, "ver-1", "batch", FILE_SHA, "EVT-A", "PERF-A1"),
               ScopeEntry("event-a", P2, "ver-2", "batch", FILE_SHA, "EVT-A", "PERF-A2")]
    return scope_document(supplier_namespace="TD_SYNTHETIC", analysis_start_at=START, analysis_end_at=END,
                          analysis_as_of=as_of, entries=entries, source_input=source_input)


def multi_run(model, stage, score_version, projection, candidates, links=(), as_of=END, source_id="run-1", versions=("ver-1", "ver-2")):
    return ProductRun(source_id, "COMPLETED", score_version, projection, stage, "gds-2.6.6", versions,
                      tuple(candidates), tuple(links), START, END, as_of, "e" * 64, None)


class ResultExportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.out = Path(self.temp.name)
        self.evaluation_id = str(uuid.uuid4())
        self.source = source()
        self.scope = scope(self.source)

    def tearDown(self):
        self.temp.cleanup()

    def test_source_input_must_match_product_import_records(self):
        with self.assertRaisesRegex(ValueError, "do not match the product import record"):
            source_input_document([SourceFile(FILE_SHA, 1234, 21, (("EVT-A", "PERF-A1"),))],
                                  [ImportRecord(FILE_SHA, 1234, 20, (("EVT-A", "PERF-A1"),))])
        with self.assertRaisesRegex(ValueError, "one to one"):
            source_input_document([SourceFile(FILE_SHA, 1234, 20, (("EVT-A", "PERF-A1"),))],
                                  [ImportRecord("e" * 64, 1234, 20, (("EVT-A", "PERF-A1"),))])
        with self.assertRaisesRegex(ValueError, "imported twice"):
            source_input_document([], [ImportRecord(FILE_SHA, 1, 1, (("E", "P"),)), ImportRecord(FILE_SHA, 1, 1, (("E", "P"),))])

    def test_file_rows_reads_actual_bytes_rows_and_codes(self):
        path = self.out / "source.csv"
        path.write_bytes(b"source_event_code,source_performance_code,x\r\nEVT-A,PERF-A1,1\r\nEVT-A,PERF-A2,2\r\n")
        info = file_rows(path)
        self.assertEqual((info.bytes, info.rows, info.supplier_scopes), (path.stat().st_size, 2, (("EVT-A", "PERF-A1"), ("EVT-A", "PERF-A2"))))

    def test_v2_uses_its_own_thresholds_and_records_unused_as_of(self):
        runs = [ProductRun(f"job-{index}", "COMPLETED", "score-v2-exp1", "projection-v2.1-account-relative-hub", "V2",
                           "gds-2.6.6", (version,), (ProductCandidate(f"v2-{index}", score, (A, B), (perf,)),),
                           artifact_sha256=str(index) * 64)
                for index, (version, perf, score) in enumerate((("ver-1", P1, 0.45), ("ver-2", P2, 0.75)), start=1)]
        result = build_result(evaluation_id=self.evaluation_id, model="v2", runs=runs, source_input=self.source,
                              scope=self.scope, execution=EXECUTION)
        self.assertEqual([(row["score"], row["priorityBand"]) for row in result["candidates"]], [(0.75, "HIGH"), (0.45, "MEDIUM")])
        self.assertEqual((result["analysisAsOfUsage"], result["executionConfig"]["analysisAsOf"]), ("NOT_USED", None))
        self.assertEqual(result["analysisAsOf"], END)
        write_result(result, self.out / "v2.json")
        with self.assertRaisesRegex(ValueError, "outside the evaluation window"):
            build_result(evaluation_id=self.evaluation_id, model="v2",
                         runs=[runs[0], ProductRun(**{**runs[1].__dict__, "all_active_in_window": False})],
                         source_input=self.source, scope=self.scope, execution=EXECUTION)

    def test_exp3_stage_exports_stored_links_and_round_trips(self):
        candidates = [ProductCandidate("multi-a", 0.544, (A, B), (P1,), "multi-a", 0.544),
                      ProductCandidate("multi-b", 0.1813, (C, D), (P2,), "multi-b", 0.1813)]
        links = [ProductLink("multi-a", "multi-b", ("device_id_hash",), "SINGLE_TYPE_VERIFIED_Q")]
        run = multi_run("exp3_e1_e2", "E1_E2", "score-v3-exp3-continuity",
                        "projection-v3-exp3-e1-e2-ipwindow-purchase-0offset", candidates, links)
        result = build_result(evaluation_id=self.evaluation_id, model="exp3_e1_e2", runs=[run], source_input=self.source,
                              scope=self.scope, execution=EXECUTION)
        self.assertEqual((result["featureStage"], result["candidateLinksStatus"]), ("E1_E2", "PRODUCT_STORED"))
        path = self.out / "exp3_e1_e2.json"
        write_result(result, path)
        _, value = _read_result(path, "exp3_e1_e2", self.evaluation_id)
        self.assertEqual(value["candidateLinks"][0]["sharedResourceTypes"], ["device_id_hash"])
        self.assertNotIn(A, json.dumps(value["candidateLinks"]))
        verify_result_matches_source(path, result)
        with self.assertRaisesRegex(ValueError, "refuse to overwrite"):
            write_result(result, path)

    def test_run_must_match_slot_stage_scope_window_and_as_of(self):
        rows = [ProductCandidate("multi-a", 0.3, (A, B), (P1, P2))]
        common = dict(evaluation_id=self.evaluation_id, source_input=self.source, scope=self.scope, execution=EXECUTION)
        with self.assertRaisesRegex(ValueError, "model slot"):
            build_result(model="exp3", runs=[multi_run("exp2", "EXP2", "score-v2-exp2-multi-performance-recurrence",
                                                       "projection-v2.2-exp2-ipwindow-softhub", rows)], **common)
        with self.assertRaisesRegex(ValueError, "featureStage"):
            build_result(model="exp3_e1", runs=[multi_run("exp3_e1", "E1_E2_E3", "score-v3-exp3-continuity",
                                                          "projection-v3-exp3-e1-ipwindow-purchase-0offset", rows)], **common)
        with self.assertRaisesRegex(ValueError, "T_asOf"):
            build_result(model="exp2", runs=[multi_run("exp2", "EXP2", "score-v2-exp2-multi-performance-recurrence",
                                                       "projection-v2.2-exp2-ipwindow-softhub", rows,
                                                       as_of="2026-11-30T00:00:00.000000Z")], **common)
        with self.assertRaisesRegex(ValueError, "ledger scopes"):
            build_result(model="exp2", runs=[multi_run("exp2", "EXP2", "score-v2-exp2-multi-performance-recurrence",
                                                       "projection-v2.2-exp2-ipwindow-softhub", rows, versions=("ver-1",))], **common)
        proxy = ProductRun(**{**multi_run("exp2", "EXP2", "score-v2-exp2-multi-performance-recurrence",
                                          "projection-v2.2-exp2-ipwindow-softhub", rows).__dict__, "algorithm_version": "networkx-proxy"})
        with self.assertRaisesRegex(ValueError, "GDS"):
            build_result(model="exp2", runs=[proxy], **common)

    def test_swapped_file_does_not_match_its_product_source(self):
        rows = [ProductCandidate("multi-a", 0.2544, (A, B, C), (P1, P2))]
        exp2 = build_result(evaluation_id=self.evaluation_id, model="exp2", source_input=self.source, scope=self.scope,
                            execution=EXECUTION, runs=[multi_run("exp2", "EXP2", "score-v2-exp2-multi-performance-recurrence",
                                                                 "projection-v2.2-exp2-ipwindow-softhub", rows)])
        other = build_result(evaluation_id=self.evaluation_id, model="exp2", source_input=self.source, scope=self.scope,
                             execution=EXECUTION, runs=[multi_run("exp2", "EXP2", "score-v2-exp2-multi-performance-recurrence",
                                                                  "projection-v2.2-exp2-ipwindow-softhub",
                                                                  [ProductCandidate("multi-z", 0.9, (A, D), (P1, P2))],
                                                                  source_id="run-9")])
        swapped = self.out / "swapped.json"
        write_result(other, swapped)
        with self.assertRaisesRegex(ValueError, "product source"):
            verify_result_matches_source(swapped, exp2)


if __name__ == "__main__":
    unittest.main()
