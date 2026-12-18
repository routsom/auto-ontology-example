"""Load the question set."""

import json
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

QUESTIONS_PATH = Path(__file__).parent / "questions.json"

Group = Literal["A", "B", "C", "D"]


class Question(TypedDict):
    id: str
    group: Group
    question: str
    expected: Literal["sql", "refuse"]
    gold_sql: str | None
    # Group B only: the other team's reading, kept to show which one an agent picked.
    alt_sql: NotRequired[str]


def load_questions(path: Path = QUESTIONS_PATH) -> list[Question]:
    return json.loads(path.read_text())
