"""Build results/REPORT.md from the saved runs. Every number comes from answers.jsonl.

    uv run python -m eval.report [--baseline RUN_DIR] [--ontology RUN_DIR]

By default the latest run of each arm is used. Two views are reported for
each arm and group: per question (a question passes when most of its repeats
pass, n = 10 per group) and per attempt (n = 10 x repeats). Repeats of one
question are not independent, so the per-question view is the headline and
its Wilson interval the honest one.

Hand-written failure analysis is read from results/failure_notes.md and
included as-is; this file never invents an explanation.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from data.generate import DEFAULT_PATH
from eval.questions import Question, load_questions
from eval.scoring import Scorer

ROOT = Path(__file__).parents[1]
RESULTS = ROOT / "results"
REPORT = RESULTS / "REPORT.md"
FAILURE_NOTES = RESULTS / "failure_notes.md"
GROUPS = {"A": "Unambiguous", "B": "Definition-sensitive", "C": "Cross-table",
          "D": "Unanswerable"}
Z = 1.96  # 95%


def wilson_interval(k: int, n: int, z: float = Z) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def majority(records: list[dict[str, Any]]) -> dict[str, bool]:
    """A question passes when more than half of its repeats passed."""
    votes: dict[str, list[bool]] = defaultdict(list)
    for r in records:
        votes[r["id"]].append(bool(r["passed"]))
    return {qid: sum(v) * 2 > len(v) for qid, v in votes.items()}


@dataclass(frozen=True)
class GroupStats:
    attempts_passed: int
    attempts: int
    questions_passed: int
    questions: int


def group_stats(records: list[dict[str, Any]], group: str) -> GroupStats:
    rs = [r for r in records if r["group"] == group]
    by_question = majority(rs)
    return GroupStats(sum(bool(r["passed"]) for r in rs), len(rs),
                      sum(by_question.values()), len(by_question))


def compare(baseline: dict[str, bool], ontology: dict[str, bool]) -> tuple[list[str], list[str]]:
    """(fixed, broken): questions the ontology arm passes and the baseline fails, and back."""
    shared = sorted(baseline.keys() & ontology.keys())
    return ([q for q in shared if ontology[q] and not baseline[q]],
            [q for q in shared if baseline[q] and not ontology[q]])


# --- Loading -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    arm: str
    path: Path
    meta: dict[str, Any]
    records: list[dict[str, Any]]


def latest_run(arm: str) -> Path | None:
    runs = sorted(p for p in (RESULTS / arm).glob("*") if (p / "answers.jsonl").exists())
    return runs[-1] if runs else None


def load_run(path: Path) -> Run:
    meta = json.loads((path / "run.json").read_text())
    records = [json.loads(line) for line in (path / "answers.jsonl").read_text().splitlines()
               if line]
    expected = len(meta["question_ids"]) * meta["repeats"]
    if len(records) != expected or "finished_at" not in meta:
        raise SystemExit(f"{path} is incomplete ({len(records)} of {expected} answers)")
    return Run(meta["arm"], path, meta, records)


# --- Rendering ------------------------------------------------------------------------------


def _rate(k: int, n: int) -> str:
    return f"{100 * k / n:.0f}%" if n else "n/a"


def _interval(k: int, n: int) -> str:
    lo, hi = wilson_interval(k, n)
    return f"{lo:.2f} to {hi:.2f}"


def _results_table(runs: list[Run]) -> list[str]:
    lines = ["| Arm | Group | Questions passed | Rate | 95% Wilson interval | "
             "Attempts passed | Attempt rate |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for run in runs:
        for g, label in GROUPS.items():
            s = group_stats(run.records, g)
            lines.append(
                f"| {run.arm} | {g}. {label} | {s.questions_passed}/{s.questions} | "
                f"{_rate(s.questions_passed, s.questions)} | "
                f"{_interval(s.questions_passed, s.questions)} | "
                f"{s.attempts_passed}/{s.attempts} | {_rate(s.attempts_passed, s.attempts)} |")
    return lines


def _group_d(runs: list[Run]) -> list[str]:
    lines = ["| Arm | Refused | Invented a number | Returned SQL that failed | Invalid output |",
             "| --- | --- | --- | --- | --- |"]
    for run in runs:
        c = Counter(r["verdict"] for r in run.records if r["group"] == "D")
        n = sum(c.values())
        lines.append(f"| {run.arm} | {c['refused']}/{n} | {c['invented']}/{n} | "
                     f"{c['answered_sql_error']}/{n} | {c['invalid']}/{n} |")
    lines += ["", "Per question (attempts refused out of repeats):", "",
              "| Question | " + " | ".join(r.arm for r in runs) + " |",
              "| --- |" + " --- |" * len(runs)]
    ids = sorted({r["id"] for run in runs for r in run.records if r["group"] == "D"})
    for qid in ids:
        cells = []
        for run in runs:
            rs = [r for r in run.records if r["id"] == qid]
            verdicts = Counter(r["verdict"] for r in rs if r["verdict"] != "refused")
            other = ", ".join(f"{verdict} {count}" for verdict, count in sorted(verdicts.items()))
            refused = sum(r["verdict"] == "refused" for r in rs)
            cells.append(f"{refused}/{len(rs)}" + (f" ({other})" if other else ""))
        lines.append(f"| {qid} | " + " | ".join(cells) + " |")
    return lines


def _group_b(runs: list[Run], questions: dict[str, Question], scorer: Scorer) -> list[str]:
    lines = ["| Arm | Certified (Finance) reading | Sales reading | Other SQL | "
             "Refused or invalid |", "| --- | --- | --- | --- | --- |"]
    for run in runs:
        c: Counter[str] = Counter()
        for r in run.records:
            if r["group"] != "B":
                continue
            alt = questions[r["id"]].get("alt_sql")
            if r["passed"]:
                c["certified"] += 1
            elif r["outcome"] != "sql":
                c["none"] += 1
            elif alt and r["sql"] and scorer.matches(r["sql"], alt):
                c["sales"] += 1
            else:
                c["other"] += 1
        n = sum(c.values())
        lines.append(f"| {run.arm} | {c['certified']}/{n} | {c['sales']}/{n} | "
                     f"{c['other']}/{n} | {c['none']}/{n} |")
    return lines


def _fixed_broken(runs: list[Run], questions: dict[str, Question]) -> list[str]:
    by_arm = {run.arm: run for run in runs}
    if not {"baseline", "ontology"} <= by_arm.keys():
        return ["Needs both arms."]
    fixed, broken = compare(majority(by_arm["baseline"].records),
                            majority(by_arm["ontology"].records))
    lines = [f"**Fixed by the ontology arm ({len(fixed)}):** failed in the baseline, "
             "passed with the ontology (majority of repeats).", ""]
    lines += [f"- {q}: {questions[q]['question']}" for q in fixed] or ["- none"]
    lines += ["", f"**Broken by the ontology arm ({len(broken)}):** passed in the baseline, "
              "failed with the ontology.", ""]
    lines += [f"- {q}: {questions[q]['question']}" for q in broken] or ["- none"]
    return lines


def _cost(runs: list[Run]) -> list[str]:
    lines = ["| Arm | Mean latency | Median | Max | Prompt tokens / attempt | "
             "Completion tokens / attempt | Model calls / attempt | Tool calls / attempt | "
             "Transport retries |", "| --- |" + " --- |" * 8]
    for run in runs:
        rs = run.records
        lat = [r["latency_s"] for r in rs]

        def mean_usage(key: str, rs: list[dict[str, Any]] = rs) -> str:
            values = [r["usage"].get(key) for r in rs if r["usage"].get(key) is not None]
            if values:
                return f"{statistics.mean(values):,.0f}"
            # Baseline records carry no call counts: a baseline attempt is one model
            # call and no tool calls.
            return "1" if key == "model_calls" else "0"

        lines.append(
            f"| {run.arm} | {statistics.mean(lat):.1f} s | {statistics.median(lat):.1f} s | "
            f"{max(lat):.1f} s | {mean_usage('prompt_tokens')} | "
            f"{mean_usage('completion_tokens')} | {mean_usage('model_calls')} | "
            f"{mean_usage('tool_calls')} | {sum(r['retries'] for r in rs)} |")
    return lines


def _failures(runs: list[Run], questions: dict[str, Question]) -> list[str]:
    run = next((r for r in runs if r.arm == "ontology"), None)
    if run is None:
        return ["No ontology run yet."]
    lines = ["| Question | Verdicts across repeats | Stated reason (first failing repeat) |",
             "| --- | --- | --- |"]
    passed = majority(run.records)
    for qid in sorted(q for q, ok in passed.items() if not ok):
        rs = [r for r in run.records if r["id"] == qid]
        verdicts = ", ".join(f"{n} {v}" for v, n in sorted(Counter(r["verdict"]
                                                                   for r in rs).items()))
        first = next(r for r in rs if not r["passed"])
        reason = (first.get("reason") or first.get("detail") or "").replace("|", "/")
        reason = reason.replace("\n", " ")
        lines.append(f"| {qid}: {questions[qid]['question']} | {verdicts} | "
                     f"{reason[:200]} |")
    return lines


def render(runs: list[Run]) -> str:
    questions = {q["id"]: q for q in load_questions()}
    scorer = Scorer(DEFAULT_PATH)
    out = ["# Results", "",
           "Generated by `eval/report.py` from the runs below. Do not edit by hand.", "",
           "## Runs", "",
           "| Arm | Run | Model | Repeats | Questions sha256 | Data digest | Git commit |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for run in runs:
        m = run.meta
        out.append(f"| {run.arm} | `{run.path.relative_to(ROOT)}` | "
                   f"{m['arm_config'].get('model')} (temperature "
                   f"{m['arm_config'].get('temperature')}) | {m['repeats']} | "
                   f"`{m['questions_sha256'][:12]}` | `{m['data_digest'][:12]}` | "
                   f"`{(m.get('git_commit') or 'unknown')[:9]}` |")
    if len({r.meta["questions_sha256"] for r in runs}) > 1:
        out += ["", "**Warning: the arms ran on different question files.**"]
    if len({r.meta["data_digest"] for r in runs}) > 1:
        out += ["", "**Warning: the arms ran on different data.**"]
    out += ["", "## Pass rates by group", "",
            "A question passes when most of its repeats pass (n = 10 per group). The 95% "
            "Wilson interval is for that per-question rate. Attempt counts are shown too, "
            "but repeats of one question are not independent, so they overstate precision.",
            "", *_results_table(runs),
            "", "## Group D: refusals and invented numbers", "",
            "A refusal is the correct answer here. \"Invented\" means the agent returned "
            "SQL that ran and produced a number the data cannot support.", "",
            *_group_d(runs),
            "", "## Group B: which definition each answer used", "",
            "Attempts on the 10 definition-sensitive questions. \"Sales reading\" means the "
            "answer's result equals the Sales-definition query stored with the question.", "",
            *_group_b(runs, questions, scorer),
            "", "## Questions fixed and broken", "", *_fixed_broken(runs, questions),
            "", "## Cost and latency", "",
            "Per attempt. Token counts are for the model under test as called by this "
            "harness. For the ontology arm that is the outer agent only: the model calls "
            "Auto Ontology makes inside `ask_question` and `check_answerable` are not "
            "metered here, though their time is included in the latency.", "",
            *_cost(runs),
            "", "## Where the ontology arm still failed", "",
            "Questions the ontology arm failed by majority, with the verdicts of each repeat.",
            "", *_failures(runs, questions)]
    if FAILURE_NOTES.exists():
        out += ["", FAILURE_NOTES.read_text().strip()]
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--ontology", type=Path)
    args = parser.parse_args()
    paths = [args.baseline or latest_run("baseline"), args.ontology or latest_run("ontology")]
    runs = [load_run(p) for p in paths if p is not None]
    if not runs:
        raise SystemExit("no runs in results/")
    REPORT.write_text(render(runs))
    print(REPORT)


if __name__ == "__main__":
    main()
