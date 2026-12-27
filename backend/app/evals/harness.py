"""Measure whether a prompt change helped.

The prompts are the product, and prompt edits do not fail loudly — they shift behaviour
on inputs nobody re-checks. This grades extraction against hand-labelled real posts so a
change can be judged instead of guessed at.

Grading is deliberately asymmetric. A wrong recipient address means the application
vanishes, so that field is exact-match and fatal. A missing preferred skill is noise.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import BACKEND_ROOT
from app.core.llm import Spend
from app.pipeline.extract import extract
from app.schemas.job_post import JobPost

CASES_DIR = BACKEND_ROOT / "evals" / "cases"

# Fields where being wrong costs an application, not a little quality.
FATAL_FIELDS = {"emails", "is_job_post", "required_subject_line"}


@dataclass
class Case:
    name: str
    path: Path
    text: str | None = None
    image: str | None = None
    note: str | None = None
    expect: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> Case:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            name=data.get("name") or path.stem,
            path=path,
            text=data.get("text"),
            image=data.get("image"),
            note=data.get("note"),
            expect=data.get("expect") or {},
        )

    def source(self) -> str | list[Path]:
        if self.image:
            image_path = (self.path.parent / self.image).resolve()
            if not image_path.is_file():
                raise FileNotFoundError(f"{self.name}: {image_path} is missing")
            return [image_path]
        if not self.text:
            raise ValueError(f"{self.name}: needs either 'text' or 'image'")
        return self.text


@dataclass
class FieldResult:
    field: str
    passed: bool
    expected: Any
    actual: Any
    fatal: bool

    def line(self) -> str:
        mark = "ok  " if self.passed else ("FATAL" if self.fatal else "miss")
        return f"      {mark:6} {self.field}: expected {self.expected!r}, got {self.actual!r}"


@dataclass
class CaseResult:
    name: str
    fields: list[FieldResult] = field(default_factory=list)
    error: str | None = None
    seconds: float = 0.0

    @property
    def passed(self) -> bool:
        return self.error is None and all(f.passed for f in self.fields)

    @property
    def fatal_failures(self) -> list[FieldResult]:
        return [f for f in self.fields if not f.passed and f.fatal]


def _norm(value: Any) -> Any:
    if isinstance(value, str):
        return " ".join(value.lower().split())
    if isinstance(value, list):
        return sorted(_norm(v) for v in value)
    return value


def _grade(expect: dict[str, Any], post: JobPost) -> list[FieldResult]:
    results: list[FieldResult] = []

    for key, wanted in expect.items():
        fatal = key.split("_contains")[0] in FATAL_FIELDS

        if key == "emails":
            # Exact set match, case-insensitive. An extra address is as wrong as a
            # missing one: the sender picks from this list.
            actual = sorted(e.email.lower() for e in post.emails)
            expected = sorted(str(e).lower() for e in wanted)
            results.append(FieldResult(key, actual == expected, expected, actual, True))
            continue

        if key.endswith("_contains"):
            base = key[: -len("_contains")]
            actual_value = getattr(post, base, None)
            actual_set = {_norm(v) for v in (actual_value or [])}
            missing = [w for w in wanted if _norm(w) not in actual_set]
            results.append(
                FieldResult(key, not missing, wanted, sorted(actual_set), fatal)
            )
            continue

        if key == "confidence_at_least":
            results.append(
                FieldResult(
                    key, post.confidence >= float(wanted), wanted, post.confidence, False
                )
            )
            continue

        actual_value = getattr(post, key, None)
        results.append(
            FieldResult(
                key, _norm(actual_value) == _norm(wanted), wanted, actual_value, fatal
            )
        )

    return results


def load_cases(directory: Path | None = None) -> list[Case]:
    directory = directory or CASES_DIR
    if not directory.is_dir():
        return []
    return [Case.load(p) for p in sorted(directory.glob("*.json"))]


def run_case(case: Case, *, spend: Spend) -> CaseResult:
    started = time.monotonic()
    try:
        post = extract(case.source(), note=case.note, spend=spend)
    except Exception as exc:  # noqa: BLE001 — a broken case is a result, not a crash
        return CaseResult(case.name, error=str(exc), seconds=time.monotonic() - started)
    return CaseResult(
        name=case.name,
        fields=_grade(case.expect, post),
        seconds=time.monotonic() - started,
    )


def run_all(cases: list[Case]) -> tuple[list[CaseResult], Spend]:
    spend = Spend()
    return [run_case(case, spend=spend) for case in cases], spend
