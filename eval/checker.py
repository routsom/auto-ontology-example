"""Deterministic result-set comparison. No model judges anything.

An agent's answer passes when its result set contains the gold result set:

- Same number of rows. Row order is ignored; duplicate rows are counted.
- Every gold column appears among the agent's columns, in any order. Extra
  agent columns are allowed, so a labelled or annotated answer still passes,
  but each gold column must map to a different agent column.
- Numbers compare by value (int, float and Decimal alike) within
  REL_TOLERANCE, relative to the gold value, or ABS_TOLERANCE near zero.
- Strings compare ignoring case and surrounding whitespace.
- Dates and timestamps compare as dates. A gold date on the first of a month
  is a month answer (every such gold query truncates to the month), so it also
  matches any date or timestamp in that month, text starting "YYYY-MM", or
  an English month name with an optional matching year ("November",
  "Nov 2026"). Every month question names its year, so a bare name is
  unambiguous.
- NULL matches only NULL.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from itertools import permutations
from typing import Any

REL_TOLERANCE = 1e-4  # 0.01%
ABS_TOLERANCE = 1e-6
# Above this many agent columns, the column-mapping search is not attempted.
MAX_AGENT_COLUMNS = 8

Row = Sequence[Any]

_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december"]
_MONTH_TEXT = re.compile(r"^([a-z]+)\.?(?:\s+(\d{4}))?$")


def _text_names_month(text: str, month: date) -> bool:
    text = text.strip().casefold()
    if text.startswith(month.strftime("%Y-%m")):
        return True
    m = _MONTH_TEXT.match(text)
    if not m or (m.group(2) and int(m.group(2)) != month.year):
        return False
    name = _MONTHS[month.month - 1]
    return m.group(1) in (name, name[:3])


def _is_number(v: Any) -> bool:
    return isinstance(v, int | float | Decimal) and not isinstance(v, bool)


def _as_date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return None


def values_match(agent: Any, gold: Any) -> bool:
    if gold is None or agent is None:
        return gold is None and agent is None
    if _is_number(gold):
        if not _is_number(agent):
            return False
        g, a = float(gold), float(agent)
        return abs(a - g) <= max(ABS_TOLERANCE, REL_TOLERANCE * abs(g))
    gold_date = _as_date(gold)
    if gold_date is not None:
        agent_date = _as_date(agent)
        if gold_date.day == 1:  # a month answer
            if agent_date is not None:
                return (agent_date.year, agent_date.month) == (gold_date.year, gold_date.month)
            return isinstance(agent, str) and _text_names_month(agent, gold_date)
        return agent_date == gold_date
    if isinstance(gold, str):
        return isinstance(agent, str) and agent.strip().casefold() == gold.strip().casefold()
    return agent == gold


def _rows_match_as_multiset(agent_rows: list[tuple[Any, ...]],
                            gold_rows: list[tuple[Any, ...]]) -> bool:
    """Each gold row pairs with a distinct agent row whose values all match."""
    unused = list(agent_rows)
    for gold_row in gold_rows:
        for i, agent_row in enumerate(unused):
            if all(values_match(a, g) for a, g in zip(agent_row, gold_row, strict=True)):
                del unused[i]
                break
        else:
            return False
    return not unused


def results_match(agent_rows: Sequence[Row], gold_rows: Sequence[Row]) -> bool:
    if len(agent_rows) != len(gold_rows) or not gold_rows:
        return False
    n_gold = len(gold_rows[0])
    n_agent = len(agent_rows[0])
    if n_agent < n_gold or n_agent > MAX_AGENT_COLUMNS:
        return False
    gold = [tuple(r) for r in gold_rows]
    for columns in permutations(range(n_agent), n_gold):
        projected = [tuple(row[c] for c in columns) for row in agent_rows]
        if _rows_match_as_multiset(projected, gold):
            return True
    return False
