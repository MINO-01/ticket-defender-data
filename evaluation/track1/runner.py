"""CLI orchestration for offline synthetic and IEEE-CIS Track 1 evaluation."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from time import perf_counter
from typing import Iterable

from .baselines import b0_random, b1_shared_signal_rule, b2_wcc
from .gds import b3_existing_gds_louvain, b3_legacy_v1_gds_louvain
from .ieee import default_ieee_data_dir, holdout_test_dataset, load_ieee_cis
from .metrics import evaluate
from .models import BaselineOutput, EvaluationDataset
from .results import default_results_dir, write_results
from .synthetic import DEFAULT_SEED, build_synthetic_suite
from .exp2_compare import compare_exp2
from .exp3_compare import freeze_exp3, manifest_file_sha256, score_exp3


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _run_outputs(
    dataset: EvaluationDataset, *, seed: int, gds_uri: str | None, gds_password: str | None
) -> Iterable[tuple[BaselineOutput, int, int | None]]:
    # B0 repetitions use deterministic adjacent seeds and remain separate rows.
    for repetition in range(3):
        started = perf_counter()
        yield b0_random(dataset.records, seed + repetition), round((perf_counter() - started) * 1000), repetition
    for factory in (b1_shared_signal_rule, b2_wcc):
        started = perf_counter()
        yield factory(dataset.records), round((perf_counter() - started) * 1000), None
    started = perf_counter()
    yield b3_existing_gds_louvain(dataset.records, uri=gds_uri, password=gds_password), round((perf_counter() - started) * 1000), None
    # 계정 단위 전환 뒤에도 같은 입력의 티켓 단위 기준선을 별도 행으로 남깁니다.
    started = perf_counter()
    yield b3_legacy_v1_gds_louvain(dataset.records, uri=gds_uri, password=gds_password), round((perf_counter() - started) * 1000), None


def evaluate_datasets(
    datasets: Iterable[EvaluationDataset], *, seed: int, gds_uri: str | None, gds_password: str | None
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for dataset in datasets:
        for output, elapsed_ms, repetition in _run_outputs(
            dataset, seed=seed, gds_uri=gds_uri, gds_password=gds_password
        ):
            row: dict[str, object] = {
                "dataset": dataset.name,
                "baseline": output.name,
                "status": output.status,
                "runtime_ms": elapsed_ms,
                "failure_count": 1 if output.status == "FAILED" else 0,
                "algorithm_version": output.algorithm_version,
                "detail": output.detail,
                "random_seed": seed + repetition if repetition is not None else None,
                "random_repetition": repetition,
            }
            row.update(evaluate(dataset, output))
            rows.append(row)
    return rows


def run_synthetic(args: argparse.Namespace) -> dict[str, Path]:
    password = os.getenv(args.gds_password_env) if args.gds_uri else None
    datasets = build_synthetic_suite(args.seed)
    rows = evaluate_datasets(datasets, seed=args.seed, gds_uri=args.gds_uri, gds_password=password)
    status = "COMPLETED_WITH_GDS_SKIP" if any(row["status"] == "SKIPPED_GDS_ISOLATION" for row in rows) else "COMPLETED"
    return write_results(
        repository=_repository_root(), output_dir=args.output_dir, run_name="track1-synthetic",
        status=status, rows=rows,
        metadata={"suite": "S1-S8", "seed": args.seed, "gds_uri_provided": bool(args.gds_uri)},
    )


def run_ieee(args: argparse.Namespace) -> dict[str, Path]:
    password = os.getenv(args.gds_password_env) if args.gds_uri else None
    max_rows = None if args.full else args.max_rows
    try:
        dataset, split = load_ieee_cis(args.data_dir, max_rows=max_rows)
    except FileNotFoundError:
        return write_results(
            repository=_repository_root(), output_dir=args.output_dir, run_name="track1-ieee-cis",
            status="PENDING_DATASET", rows=[],
            metadata={
                "required_files": ["train_transaction.csv", "train_identity.csv"],
                "data_dir": str(args.data_dir), "source_rows_not_read": True,
            },
        )
    except (OSError, ValueError) as error:
        return write_results(
            repository=_repository_root(), output_dir=args.output_dir, run_name="track1-ieee-cis",
            status="FAILED_INPUT_VALIDATION", rows=[],
            metadata={"error_type": type(error).__name__, "data_dir": str(args.data_dir)},
        )
    heldout = holdout_test_dataset(dataset, split)
    rows = evaluate_datasets((heldout,), seed=args.seed, gds_uri=args.gds_uri, gds_password=password)
    status = "COMPLETED_WITH_GDS_SKIP" if any(row["status"] == "SKIPPED_GDS_ISOLATION" for row in rows) else "COMPLETED"
    return write_results(
        repository=_repository_root(), output_dir=args.output_dir, run_name="track1-ieee-cis",
        status=status, rows=rows,
        metadata={**dataset.metadata, "evaluated_partition": "test", "full_run_explicit": bool(args.full)},
    )


def run_exp2_compare(args: argparse.Namespace) -> dict[str, Path]:
    return {"result": compare_exp2(args.tickets, args.truth, args.output_dir)}


def _h2_inputs(values: list[str] | None) -> dict[str, Path]:
    """`공연코드=결과경로` 형식의 공연별 H2 exp2 입력을 읽습니다. 같은 공연을 두 번 주면 거절합니다."""
    result: dict[str, Path] = {}
    for value in values or []:
        event, separator, path = value.partition("=")
        if not separator or not event or not path or event in result:
            raise ValueError("--h2-exp2 must be EVENT_CODE=PATH and each event may appear once")
        result[event] = Path(path)
    return result


def run_exp3_freeze(args: argparse.Namespace) -> dict[str, Path]:
    manifest = freeze_exp3(
        evaluation_id=args.evaluation_id, evaluation_round=args.evaluation_round,
        v2_path=args.v2, exp2_path=args.exp2, exp3_e1_path=args.exp3_e1,
        exp3_e1_e2_path=args.exp3_e1_e2, exp3_path=args.exp3,
        output_dir=args.output_dir, h2_exp2_paths=_h2_inputs(args.h2_exp2),
    )
    # 이 값은 저장소와 결과 폴더 밖의 실험 기록에 적습니다. manifest 파일 안에는 넣지 않습니다.
    print(f"freeze manifest sha256 (record externally): {manifest_file_sha256(manifest)}")
    return {"freeze": manifest}


def run_exp3_score(args: argparse.Namespace) -> dict[str, Path]:
    return {"score": score_exp3(
        freeze_dir=args.freeze_dir, truth_path=args.truth, account_map_path=args.account_map,
        output_dir=args.output_dir, expected_manifest_sha256s=args.expected_freeze_sha256,
    )}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline Track 1 effectiveness evaluation")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def shared_options(command: argparse.ArgumentParser) -> None:
        command.add_argument("--output-dir", type=Path, default=default_results_dir(), help="External aggregate result directory")
        command.add_argument("--seed", type=int, default=DEFAULT_SEED)
        command.add_argument("--gds-uri", help="Only an isolated local GDS URI, never an application database")
        command.add_argument("--gds-password-env", default="TD_GDS_TEST_PASSWORD", help="Environment variable holding the isolated GDS password")

    synthetic = subparsers.add_parser("synthetic", help="Run fixed-seed S1-S8 suite")
    shared_options(synthetic)
    synthetic.set_defaults(handler=run_synthetic)

    ieee = subparsers.add_parser("ieee", help="Run user-provided local IEEE-CIS CSVs")
    shared_options(ieee)
    ieee.add_argument("--data-dir", type=Path, default=default_ieee_data_dir(), help="External directory containing the two CSV files")
    ieee.add_argument("--max-rows", type=int, default=5000, help="Explicit small transaction sample; default: 5000")
    ieee.add_argument("--full", action="store_true", help="Explicitly permit a full source read; never the default")
    ieee.set_defaults(handler=run_ieee)

    compare = subparsers.add_parser("compare-exp2", help="Compare fixed v2 and exp2 inputs against separate truth")
    compare.add_argument("--tickets", type=Path, required=True, help="Pseudonymous ticket JSON outside the repository")
    compare.add_argument("--truth", type=Path, required=True, help="Separate account-to-role truth JSON outside the repository")
    compare.add_argument("--output-dir", type=Path, required=True, help="External output directory")
    compare.set_defaults(handler=run_exp2_compare)

    compare_exp3_parser = subparsers.add_parser("compare-exp3", help="Freeze model outputs, then score the sealed evaluation")
    exp3_steps = compare_exp3_parser.add_subparsers(dest="exp3_step", required=True)
    freeze = exp3_steps.add_parser("freeze", help="Freeze v2, exp2 and exp3 feature-step outputs without opening truth")
    freeze.add_argument("--evaluation-id", required=True, help="UUID shared by the five completed model and feature-step results")
    freeze.add_argument("--round", dest="evaluation_round", type=int, choices=(1, 2), required=True, help="Pre-registered evaluation round")
    freeze.add_argument("--v2", type=Path, required=True, help="External v2 result JSON")
    freeze.add_argument("--exp2", type=Path, required=True, help="External exp2 result JSON")
    freeze.add_argument("--exp3-e1", type=Path, required=True, help="External exp3 result with E1 enabled")
    freeze.add_argument("--exp3-e1-e2", type=Path, required=True, help="External exp3 result with E1 and E2 enabled")
    freeze.add_argument("--exp3", type=Path, required=True, help="External exp3 result JSON")
    freeze.add_argument("--output-dir", type=Path, required=True, help="External freeze directory")
    freeze.add_argument("--h2-exp2", action="append", metavar="EVENT_CODE=PATH",
                        help="Per-event exp2 result for H2; required once per event when the set covers several events")
    freeze.set_defaults(handler=run_exp3_freeze)
    score = exp3_steps.add_parser("score", help="Verify a completed freeze, then open truth and optional mapping")
    score.add_argument("--freeze-dir", type=Path, required=True, help="Parent directory containing the verified round 1 and round 2 freeze directories")
    score.add_argument("--truth", type=Path, required=True, help="External account-role and normal-group truth JSON")
    score.add_argument("--account-map", type=Path, required=True, help="External PR 7 candidateToTruthAccount mapping JSON")
    score.add_argument("--output-dir", type=Path, required=True, help="External aggregate result directory")
    score.add_argument("--expected-freeze-sha256", nargs=2, required=True, metavar="SHA256",
                       help="Both freeze manifest file hashes taken from the external experiment record")
    score.set_defaults(handler=run_exp3_score)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = args.handler(args)
    print("status results written:")
    for kind, path in paths.items():
        print(f"{kind}={path}")
    return 0
