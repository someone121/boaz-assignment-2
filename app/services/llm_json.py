"""Parse the homework-review JSON an LLM returns, without trusting response_format.

Providers may ignore response_format (Gemini's compatibility layer silently drops
unsupported parameters), so the reply can arrive wrapped in ``` fences or with
text around it. We strip fences, take the outermost {...}, json.loads it and
validate it with Pydantic, clamping each score to 0-20.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, field_validator, model_validator

RUBRIC_KEYS = ("correctness", "design_oop", "code_quality", "tests", "documentation")
MAX_CRITERION_SCORE = 20.0

_CRITERION_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "number"}, "feedback": {"type": "string"}},
    "required": ["score", "feedback"],
}
REVIEW_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "criteria": {
            "type": "object",
            "properties": {key: _CRITERION_SCHEMA for key in RUBRIC_KEYS},
            "required": list(RUBRIC_KEYS),
        },
        "overall_feedback": {"type": "string"},
    },
    "required": ["criteria", "overall_feedback"],
}
REVIEW_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {"name": "homework_review", "schema": REVIEW_JSON_SCHEMA},
}

_FENCE = re.compile(r"```[a-zA-Z0-9_-]*\s*\n?(.*?)```", re.DOTALL)


class RubricCriterion(BaseModel):
    score: float
    feedback: str = ""

    @field_validator("score", mode="before")
    @classmethod
    def _clamp(cls, value: Any) -> float:
        if isinstance(value, str):
            match = re.search(r"-?\d+(?:\.\d+)?", value)  # "15", "15/20"
            if not match:
                raise ValueError(f"score is not a number: {value!r}")
            value = match.group(0)
        number = float(value)
        if number != number:  # NaN
            raise ValueError("score is NaN")
        return round(min(MAX_CRITERION_SCORE, max(0.0, number)), 1)

    @field_validator("feedback", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        return "" if value is None else str(value)


class ReviewPayload(BaseModel):
    criteria: dict[str, RubricCriterion]
    overall_feedback: str = ""

    @model_validator(mode="after")
    def _all_rubric_keys(self) -> "ReviewPayload":
        missing = [key for key in RUBRIC_KEYS if key not in self.criteria]
        if missing:
            raise ValueError(f"criteria missing: {', '.join(missing)}")
        self.criteria = {key: self.criteria[key] for key in RUBRIC_KEYS}
        return self

    @property
    def total_score(self) -> float:
        return round(sum(c.score for c in self.criteria.values()), 1)

    def criteria_dict(self) -> dict[str, dict]:
        return {key: c.model_dump() for key, c in self.criteria.items()}


def extract_json_object(text: str) -> dict:
    """Return the outermost JSON object in text (fenced or not). Raises ValueError."""
    body = (text or "").strip()
    fenced = _FENCE.search(body)
    if fenced:
        body = fenced.group(1).strip()
    start, end = body.find("{"), body.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the response")
    data = json.loads(body[start : end + 1])  # json.JSONDecodeError is a ValueError
    if not isinstance(data, dict):
        raise ValueError("the JSON is not an object")
    return data


def parse_review(text: str) -> ReviewPayload:
    """Parse and validate an LLM homework review. Raises ValueError (incl. pydantic.ValidationError)."""
    return ReviewPayload.model_validate(extract_json_object(text))
