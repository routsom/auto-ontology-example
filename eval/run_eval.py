"""Run one eval arm over the question set and record every answer.

    uv run python -m eval.run_eval --arm baseline|ontology [--repeats N] [--only A01,B01]

Writes results/<arm>/<run-id>/run.json (settings) and answers.jsonl (one
scored record per question and repeat, with the raw model output). A run can
be resumed with --run-id: answered questions are skipped.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from data.generate import DEFAULT_PATH, EXPECTED_DIGEST, content_digest
from eval import checker
from eval.answer import parse_answer
from eval.arm import Arm
from eval.questions import QUESTIONS_PATH, Question, load_questions
from eval.scoring import Scorer

ROOT = Path(__file__).parents[1]
RESULTS = ROOT / "results"
NVIDIA_PIN = "v1.3.0 (25318762ed36b717b4d87a6826e09ea42fccef3f)"
# The optional policy gate (scripts/fetch_portcullis.sh, gate/portcullis.toml).
GATE_PIN = "routsom/portcullis 052e8b85f34a51cf987cf69b75287cdb5bd54671"
# check_readiness counts only UI-managed connections, and DuckDB can only be
# connected through CONNECTION_STRINGS, so it reports "no database connection"
# for this deployment although SQL executes (NOTES.md). It is hidden from the
# agent, which is told the truth instead.
READINESS_NOTE = ("This Auto Ontology deployment has been checked and is ready: its "
                  "semantic layer is compiled and its database connection executes SQL.")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _done(answers: Path) -> set[tuple[str, int]]:
    if not answers.exists():
        return set()
    records = [json.loads(line) for line in answers.read_text().splitlines() if line]
    return {(r["id"], r["repeat"]) for r in records}


def run(arm: Arm, questions: list[Question], scorer: Scorer, run_dir: Path,
        repeats: int = 1) -> Path:
    digest = content_digest(scorer.db_path)
    if digest != EXPECTED_DIGEST:
        raise RuntimeError(f"database digest {digest} is not the pinned {EXPECTED_DIGEST}; "
                           "run `make data`")
    run_dir.mkdir(parents=True, exist_ok=True)
    meta_path = run_dir / "run.json"
    meta: dict[str, Any] = json.loads(meta_path.read_text()) if meta_path.exists() else {
        "arm": arm.name,
        "arm_config": arm.describe(),
        "question_ids": [q["id"] for q in questions],
        "questions_sha256": hashlib.sha256(QUESTIONS_PATH.read_bytes()).hexdigest(),
        "repeats": repeats,
        "data_digest": digest,
        "git_commit": _git_commit(),
        "checker": {"rel_tolerance": checker.REL_TOLERANCE,
                    "abs_tolerance": checker.ABS_TOLERANCE},
        "sql_timeout_s": scorer.timeout_s,
        "started_at": _now(),
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")

    answers = run_dir / "answers.jsonl"
    done = _done(answers)
    with answers.open("a") as out:
        for repeat in range(repeats):
            for q in questions:
                if (q["id"], repeat) in done:
                    continue
                print(f"[{arm.name}] repeat {repeat} {q['id']}: {q['question']}",
                      file=sys.stderr)
                result = arm.answer(q["question"])
                answer = parse_answer(result.text)
                score = scorer.score(q, answer)
                print(f"  -> {score.verdict} ({result.latency_s:.1f}s)", file=sys.stderr)
                record = {
                    "id": q["id"], "group": q["group"], "repeat": repeat,
                    "question": q["question"], "expected": q["expected"],
                    "outcome": answer.outcome, "sql": answer.sql, "reason": answer.reason,
                    **dataclasses.asdict(score),
                    "latency_s": round(result.latency_s, 3), "usage": result.usage,
                    "retries": result.retries, "raw_text": result.text,
                    "transcript": result.transcript, "answered_at": _now(),
                }
                out.write(json.dumps(record, default=str) + "\n")
                out.flush()

    meta["finished_at"] = _now()
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    return run_dir


def _make_arm(name: str, db_path: Path) -> Arm:
    from eval.model import ChatModel, ModelConfig

    model = ChatModel(ModelConfig.from_env())
    if name == "baseline":
        from eval.baseline import BaselineArm

        return BaselineArm(model, db_path)
    if name == "ontology":
        from eval.mcp_auth import McpAuth
        from eval.ontology import OntologyArm, mcp_connector

        extra: dict[str, str] = {"auto_ontology": NVIDIA_PIN}
        gate_url = os.environ.get("MCP_GATE_URL")
        if gate_url:  # through the policy gate, which holds the Auto Ontology credential
            gate_token = _env("PORTCULLIS_TOKEN_AGENT")
            connect = mcp_connector(gate_url, lambda: gate_token)
            extra |= {"mcp_url": gate_url, "gate": f"{GATE_PIN}, gate/portcullis.toml"}
        else:
            mcp_public_url = _env("AUTO_ONTOLOGY_MCP_PUBLIC_URL")
            auth = McpAuth(_env("APP_URL"), mcp_public_url, _env("AUTO_ONTOLOGY_ADMIN_EMAIL"),
                           _env("AUTO_ONTOLOGY_ADMIN_PASSWORD"))
            extra["mcp_url"] = mcp_public_url.rstrip("/") + "/mcp"
            connect = mcp_connector(extra["mcp_url"], auth.token)
        return OntologyArm(model, connect, describe_extra=extra,
                           exclude_tools=frozenset({"check_readiness"}),
                           context_note=READINESS_NOTE)
    raise SystemExit(f"unknown arm {name!r}")


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Set {name} in .env (run scripts/init_env.sh)")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--arm", required=True, choices=["baseline", "ontology"])
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--only", help="comma-separated question ids")
    parser.add_argument("--run-id", help="resume or name a run (default: UTC timestamp)")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    questions = load_questions()
    if args.only:
        wanted = set(args.only.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    run_id = args.run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    try:
        arm = _make_arm(args.arm, DEFAULT_PATH)
    except RuntimeError as exc:  # missing configuration
        raise SystemExit(f"error: {exc}") from None
    # Gated runs are kept apart, so `make report` keeps using the recorded runs.
    results_name = (f"{args.arm}-gated" if args.arm == "ontology"
                    and os.environ.get("MCP_GATE_URL") else args.arm)
    run_dir = run(arm, questions, Scorer(DEFAULT_PATH), RESULTS / results_name / run_id,
                  repeats=args.repeats)
    print(run_dir)


if __name__ == "__main__":
    main()
