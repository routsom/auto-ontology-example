"""The checker decides pass/fail by comparing result sets. No model judges."""

from datetime import date, datetime
from decimal import Decimal

from eval.checker import results_match


def test_identical_scalar_matches() -> None:
    assert results_match([(144,)], [(144,)])


def test_different_scalar_does_not_match() -> None:
    assert not results_match([(120,)], [(144,)])


def test_decimal_and_float_compare_by_value() -> None:
    assert results_match([(441743.75,)], [(Decimal("441743.75"),)])


def test_tiny_rounding_difference_is_tolerated() -> None:
    # 0.01% relative tolerance: 5561.2421 vs 5561.24 is within it.
    assert results_match([(5561.24,)], [(5561.242125984252,)])


def test_real_numeric_difference_is_not_tolerated() -> None:
    # Gross invoiced amount vs net of refunds: off by a refund, about 1%.
    assert not results_match([(446_000.00,)], [(441_743.75,)])


def test_row_order_does_not_matter() -> None:
    gold = [("APAC", 240), ("NA", 552), ("EMEA", 456)]
    agent = [("EMEA", 456), ("APAC", 240), ("NA", 552)]
    assert results_match(agent, gold)


def test_column_order_does_not_matter() -> None:
    assert results_match([(240, "APAC"), (552, "NA")], [("APAC", 240), ("NA", 552)])


def test_extra_agent_columns_are_allowed() -> None:
    """An agent may label its number or add a count; the gold values must be there."""
    assert results_match([("revenue", 441743.75, 312)], [(441743.75,)])


def test_missing_gold_column_does_not_match() -> None:
    assert not results_match([("APAC",), ("NA",)], [("APAC", 240), ("NA", 552)])


def test_extra_rows_do_not_match() -> None:
    gold = [("a", 3), ("b", 2)]
    assert not results_match([("a", 3), ("b", 2), ("c", 1)], gold)


def test_missing_rows_do_not_match() -> None:
    assert not results_match([("a", 3)], [("a", 3), ("b", 2)])


def test_duplicate_rows_are_counted() -> None:
    assert not results_match([(1,), (1,)], [(1,), (2,)])


def test_strings_compare_ignoring_case_and_surrounding_space() -> None:
    assert results_match([(" Quarryline Health ",)], [("quarryline health",)])


def test_month_answer_matches_date_timestamp_or_year_month_text() -> None:
    gold = [(date(2026, 11, 1), Decimal("706277.75"))]
    assert results_match([(datetime(2026, 11, 1), 706277.75)], gold)
    assert results_match([("2026-11", 706277.75)], gold)
    assert results_match([(date(2026, 11, 1), 706277.75)], gold)


def test_wrong_month_does_not_match() -> None:
    gold = [(date(2026, 11, 1), Decimal("706277.75"))]
    assert not results_match([(date(2026, 8, 1), 706277.75)], gold)


def test_empty_agent_result_does_not_match() -> None:
    assert not results_match([], [(1,)])


def test_none_does_not_match_a_number() -> None:
    assert not results_match([(None,)], [(13765.5,)])


def test_month_answer_matches_month_name() -> None:
    gold = [(date(2026, 11, 1), Decimal("706277.75"))]
    for label in ("November", "Nov", "november 2026", "November 2026", "2026-11-01"):
        assert results_match([(label, 706277.75)], gold), label


def test_month_name_does_not_match_another_month_or_year() -> None:
    gold = [(date(2026, 11, 1), Decimal("706277.75"))]
    for label in ("October", "November 2025", "Novel"):
        assert not results_match([(label, 706277.75)], gold), label
