"""Compare a verified private research package and frozen R8 arms with product reads.

Inputs, account identifiers and truth never get copied into this repository or
the aggregate output. Truth is opened only after each calculation hash is saved.
This does not generate data, execute GDS or run a product E2E.
"""

import argparse
import ast
from contextlib import closing
import hashlib
import importlib
import json
from pathlib import Path
import sqlite3
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from schemas.exp4_review import Exp4Query, Exp4ReviewPage, Exp4MemberPage, Exp4SourcePage
from services.exp4_review_service import Exp4ReviewService
from services.exp4_review import load_review_input
from services.exp4_rank_v2 import load_quantity_evidence


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def save(path, data):
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


def need(ok, message):
    if not ok:
        raise RuntimeError(message)


def functions(path):
    return {node.name: ast.dump(node, include_attributes=False)
            for node in ast.parse(Path(path).read_text(encoding="utf-8")).body
            if isinstance(node, ast.FunctionDef)}


def check_arm(label, folder, archive, output, ref, rank_ref, runner):
    db_path = folder / "result.sqlite"
    before = sha(db_path)
    frozen = read(folder / "freeze.json")
    lock = read(folder / "input-lock.json")
    report = read(folder / "run-report.json")
    historical = read(archive / label / "output-freeze.json")
    comparison = read(archive / label / "comparison.json")
    need(before == frozen["files"]["result.sqlite"] == historical["sourceDatabaseSha256"], "source DB freeze mismatch")
    need(report["sourceCommit"] == historical["sourceCommit"] == "7702f0f38c6e8ae06d6b035ead7900a30f22f9ca", "source commit mismatch")
    need(report["sourceFilesVerified"] == 142, "source provenance mismatch")
    for name, digest in historical["files"].items():
        need(sha(archive / label / name) == digest, "archived calculation hash mismatch")
    # No writer is opened on either the live/frozen input DB.
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT job_id,manifest_json FROM mei_artifact_jobs").fetchone()
        job = row["job_id"]
        manifest = json.loads(row["manifest_json"])
        query = Exp4Query.model_validate({key: manifest[key] for key in (
            "tenantId", "supplierNamespace", "ledgerVersionSetDigest", "hmacKeyVersion",
        )})
        research_raw, witness = ref.load_frozen_db(db_path, job)
        scopes, quantities = rank_ref.load_quantity_evidence(db_path, job)
        need(load_review_input(db, job) == (research_raw, witness), "source or witness adapter mismatch")
        need(load_quantity_evidence(db, job) == (scopes, quantities), "quantity adapter mismatch")
    research_v1 = ref.review_units(research_raw, witness)
    research_v2 = rank_ref.rerank(research_v1, scopes, quantities)
    need(hashlib.sha256(ref.encoded(research_raw)).hexdigest() == frozen["files"]["candidates.json"], "raw candidate reconstruction mismatch")
    need(research_v2 == read(archive / label / "review-units-v2.json"), "archived research mismatch")
    service = Exp4ReviewService(db_path)
    raw, product = service.compute(job, query)
    need(raw == research_raw, "original source results mismatch")
    need(product == research_v2, "product calculation mismatch")
    # Full dict equality includes source IDs, memberships, scores, ordering,
    # inherited bands, source scores and every quantity evidence counter/status.
    calc_hash = hashlib.sha256(ref.encoded(product)).hexdigest()
    save(output / f"{label}-calculation-freeze.json", {
        "sourceDatabaseSha256": before, "researchAndProductOutputSha256": calc_hash,
        "researchAndProductEqual": True, "truthOpenedByThisRun": False,
        "productCodeHashes": {name: sha(REPO / name) for name in (
            "services/exp4_review.py", "services/exp4_rank_v2.py", "services/exp4_review_service.py",
        )},
    })
    records = []
    cursor = None
    while True:
        q = query.model_copy(update={"cursor": cursor, "limit": 7})
        page = Exp4ReviewPage.model_validate(service.page(job, q))
        records.extend(page.model_dump(mode="json")["records"])
        cursor = page.nextCursor
        if cursor is None:
            break
    need(records == [dict(rank=i, **{k: v for k, v in u.items() if k != "accounts"})
                     for i, u in enumerate(research_v2, 1)], "ranking pagination mismatch")
    by_id = {r["candidateId"]: r["summary"] for r in raw}
    for unit in product[:1] + product[-1:]:
        # Full equality above covers all units. Sample both ends through the views.
        members = Exp4MemberPage.model_validate(service.page(job, query.model_copy(update={"limit": 500}), unit["candidateId"]))
        need(members.records == unit["accounts"], "member view mismatch")
        sources = Exp4SourcePage.model_validate(service.page(job, query.model_copy(update={"limit": 500}), unit["candidateId"], sources=True))
        expected = [by_id[cid] for cid in unit["sourceCandidateIds"]]
        need(sources.model_dump(mode="json", by_alias=True)["records"] == expected, "source evidence view mismatch")
    need(sorted(cid for u in product for cid in u["sourceCandidateIds"]) == sorted(by_id), "lost original source candidate")
    need({u["candidateId"]: (u["accounts"], u["sourceCandidateIds"]) for u in research_v1}
         == {u["candidateId"]: (u["accounts"], u["sourceCandidateIds"]) for u in product}, "grouping mutation")
    # Scoring alone sees the frozen historical truth. It is never passed to product code.
    need(sha(folder / "truth.json") == lock["files"]["truth.json"], "truth lock mismatch")
    truth = read(folder / "truth.json")
    metrics = runner.metrics(product, truth)
    detail = metrics["allTargetMetrics"]
    detail["inheritedV1HighExposureAllCandidates"] = detail.pop("highExposureAllCandidates")
    detail["tiePolicy"] = "v2_score_desc_then_v1_score_desc_then_review_unit_id_asc"
    need(metrics == comparison["reviewUnitsV2"], "historical metrics mismatch")
    need(sha(db_path) == before, "original DB changed")
    # Aggregate-only evidence. No member, witness, raw scope or target IDs.
    return {"arm": label, "sourceCandidates": len(raw), "reviewUnits": len(product),
            "equal": {key: True for key in ("members", "ids", "scores", "rankOrder", "evidence", "rawCandidates", "witnesses", "quantityScopes", "sampledUnitViews", "historicalMetrics")},
            "sourceDatabaseUnchanged": True, "sourceDatabaseSha256": before,
            "primaryAll": metrics["primaryAll"], "exactAll": metrics["exactAll"],
            "top5": metrics["top5"], "top10": metrics["top10"], "goal": metrics["goal"],
            "allTargetMetrics": detail, "newGds": "NOT_RUN", "productE2E": "NOT_RUN"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "run-a", "run-b", "research-output", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    checks = {name: sha(args.package / name) == digest
              for name, digest in read(args.package / "package-hashes.json").items()}
    need(all(checks.values()), "research package hash mismatch")
    save(args.output / "package-hashes.json", checks)
    core = {}
    for module, names in {
        "exp4_review.py": ("require", "compatible", "review_units"),
        "exp4_rank_v2.py": ("policy_limit", "aware", "validated_scope", "rerank"),
    }.items():
        old, new = functions(args.package / module), functions(REPO / "services" / module)
        core.update({name: old[name] == new[name] for name in names})
    need(all(core.values()), "calculation AST mismatch")
    save(args.output / "calculation-ast-equivalence.json", core)
    sys.path.insert(0, str(args.package.resolve()))
    ref = importlib.import_module("exp4_review")
    rank_ref = importlib.import_module("exp4_rank_v2")
    runner = importlib.import_module("run_exp4_v2")
    results = [check_arm(label, folder, args.research_output, args.output, ref, rank_ref, runner)
               for label, folder in (("A", args.run_a), ("B", args.run_b))]
    save(args.output / "equivalence.json", {"status": "PASS", "classification": "R8_DEVELOPMENT_EQUIVALENCE",
                                         "results": results, "independentNewData": "NOT_RUN", "productE2E": "NOT_RUN"})
    print(json.dumps({"status": "PASS", "arms": [{k: r[k] for k in (
        "arm", "sourceCandidates", "reviewUnits", "primaryAll", "exactAll", "top5", "top10", "goal",
    )} for r in results]}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never emit input values, pseudonyms or SQLite contents in a traceback.
        print("EXP4_EQUIVALENCE_FAILED:" + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
