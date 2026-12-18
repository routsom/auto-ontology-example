"""Report arithmetic: Wilson bounds, per-question majorities, and the comparison."""

import pytest

from eval.report import GroupStats, compare, group_stats, majority, wilson_interval


def test_wilson_interval_matches_worked_values() -> None:
    # Reference values from the Wilson score formula with z = 1.96.
    lo, hi = wilson_interval(8, 10)
    assert lo == pytest.approx(0.4902, abs=1e-4)
    assert hi == pytest.approx(0.9433, abs=1e-4)
    assert wilson_interval(0, 10) == (0.0, pytest.approx(0.2775, abs=1e-4))
    assert wilson_interval(10, 10)[1] == pytest.approx(1.0)


def test_wilson_interval_with_no_trials_is_undefined() -> None:
    assert wilson_interval(0, 0) == (0.0, 1.0)


def _rec(qid: str, group: str, repeat: int, passed: bool, verdict: str = "x") -> dict:
    return {"id": qid, "group": group, "repeat": repeat, "passed": passed, "verdict": verdict}


def test_majority_of_repeats_decides_a_question() -> None:
    records = [_rec("A01", "A", 0, True), _rec("A01", "A", 1, True), _rec("A01", "A", 2, False),
               _rec("A02", "A", 0, False), _rec("A02", "A", 1, True), _rec("A02", "A", 2, False)]
    assert majority(records) == {"A01": True, "A02": False}


def test_group_stats_count_attempts_and_questions() -> None:
    records = [_rec("B01", "B", r, r < 2) for r in range(3)] + \
              [_rec("B02", "B", r, False) for r in range(3)]
    stats = group_stats(records, "B")
    assert stats == GroupStats(attempts_passed=2, attempts=6, questions_passed=1, questions=2)


def test_compare_lists_fixed_and_broken_questions() -> None:
    baseline = {"A01": True, "B01": False, "C01": True}
    ontology = {"A01": True, "B01": True, "C01": False}
    assert compare(baseline, ontology) == (["B01"], ["C01"])
