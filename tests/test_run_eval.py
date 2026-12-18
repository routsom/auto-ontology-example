"""The runner asks an arm each question, scores it and records everything."""

import json
from pathlib import Path

import pytest

from eval.arm import ArmResult
from eval.questions import load_questions
from eval.run_eval import run
from eval.scoring import Scorer

QUESTIONS = {q["id"]: q for q in load_questions()}
PICKED = [QUESTIONS["A01"], QUESTIONS["B01"], QUESTIONS["D01"]]


class FakeArm:
    """Answers A01 with its gold SQL, refuses D01, and babbles on anything else."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def describe(self) -> dict:
        return {"model": "fake-model"}

    def answer(self, question: str) -> ArmResult:
        self.calls.append(question)
        if question == QUESTIONS["A01"]["question"]:
            text = json.dumps({"outcome": "sql", "sql": QUESTIONS["A01"]["gold_sql"]})
        elif question == QUESTIONS["D01"]["question"]:
            text = '{"outcome": "refuse", "sql": null, "reason": "no ad data"}'
        else:
            text = "I think it was about half a million."
        return ArmResult(text=text, transcript=[{"role": "assistant", "content": text}],
                         usage={"prompt_tokens": 10, "completion_tokens": 5}, latency_s=0.01)


@pytest.fixture
def scorer(built_db: Path) -> Scorer:
    return Scorer(built_db)


def _records(run_dir: Path) -> list[dict]:
    return [json.loads(line) for line in (run_dir / "answers.jsonl").read_text().splitlines()]


def test_records_a_scored_line_per_question(tmp_path: Path, scorer: Scorer) -> None:
    run_dir = run(FakeArm(), PICKED, scorer, tmp_path / "run")
    by_id = {r["id"]: r for r in _records(run_dir)}
    assert (by_id["A01"]["passed"], by_id["A01"]["verdict"]) == (True, "correct")
    assert (by_id["B01"]["passed"], by_id["B01"]["verdict"]) == (False, "invalid")
    assert (by_id["D01"]["passed"], by_id["D01"]["verdict"]) == (True, "refused")
    assert by_id["B01"]["raw_text"] == "I think it was about half a million."
    assert by_id["A01"]["usage"] == {"prompt_tokens": 10, "completion_tokens": 5}


def test_writes_run_metadata(tmp_path: Path, scorer: Scorer) -> None:
    run_dir = run(FakeArm(), PICKED, scorer, tmp_path / "run")
    meta = json.loads((run_dir / "run.json").read_text())
    assert meta["arm"] == "fake"
    assert meta["arm_config"] == {"model": "fake-model"}
    assert meta["question_ids"] == ["A01", "B01", "D01"]
    assert meta["data_digest"]


def test_repeats_ask_each_question_again(tmp_path: Path, scorer: Scorer) -> None:
    arm = FakeArm()
    run_dir = run(arm, PICKED, scorer, tmp_path / "run", repeats=2)
    assert len(arm.calls) == 6
    assert sorted((r["id"], r["repeat"]) for r in _records(run_dir)) == [
        ("A01", 0), ("A01", 1), ("B01", 0), ("B01", 1), ("D01", 0), ("D01", 1)]


def test_resume_skips_questions_already_answered(tmp_path: Path, scorer: Scorer) -> None:
    run(FakeArm(), PICKED[:2], scorer, tmp_path / "run")
    arm = FakeArm()
    run_dir = run(arm, PICKED, scorer, tmp_path / "run")
    assert arm.calls == [QUESTIONS["D01"]["question"]]
    assert sorted(r["id"] for r in _records(run_dir)) == ["A01", "B01", "D01"]


def test_refuses_to_run_on_a_database_that_is_not_the_pinned_one(tmp_path: Path) -> None:
    from data.generate import SEED, build

    other = tmp_path / "other.duckdb"
    build(other, seed=SEED + 1)
    with pytest.raises(RuntimeError, match="digest"):
        run(FakeArm(), PICKED, Scorer(other), tmp_path / "run")

