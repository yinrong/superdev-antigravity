"""Requirement clarifier: bilingual (Chinese + English) vague-word and short-input gate."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from superdev_agy.engines import Engine

__all__ = ["Question", "Clarifier"]


@dataclass(frozen=True)
class Question:
    """One clarification question with candidate options."""

    text: str
    options: list[str] = field(default_factory=list)


class Clarifier:
    """Requirement clarifier: judge -> ask one question -> record answer -> return clarified text."""

    VAGUE_WORDS_ZH = ("可能", "大概", "再说", "尽量", "也许", "差不多")
    VAGUE_WORDS_EN = ("maybe", "probably", "roughly", "tbd", "later")
    VAGUE_WORDS = VAGUE_WORDS_ZH + VAGUE_WORDS_EN
    MIN_LENGTH = 10

    _OPTIONS = {
        "可能": ("must be supported", "explicitly unsupported", "decided by a config option"),
        "大概": ("give an exact value or range", "implement the minimum usable version", "unconstrained"),
        "再说": ("do it this iteration", "skip this iteration, leave an interface only", "split into a separate task"),
        "尽量": ("must be done, part of acceptance criteria", "best effort, not acceptance-tested", "eighty percent is enough"),
        "也许": ("must be supported", "explicitly unsupported", "decided by a config option"),
        "差不多": ("give an exact value or range", "implement the minimum usable version", "unconstrained"),
        "maybe": ("must be supported", "explicitly unsupported", "decided by a config option"),
        "probably": ("must be done in this release", "defer to backlog", "gate behind a flag"),
        "roughly": ("give an exact threshold or range", "implement the minimum viable threshold", "unconstrained"),
        "tbd": ("define exact specification now", "split into research task first", "drop requirement"),
        "later": ("do it this iteration", "skip this iteration, leave interface only", "create follow-up task"),
    }
    _SHORT_OPTIONS = (
        "add what to build and the acceptance criteria",
        "add usage scenarios and boundaries",
        "keep it as-is, implement literally",
    )

    def __init__(self, engine: Engine | None = None):
        self.engine = engine
        self.records: list[dict[str, object]] = []

    def _find_vague_word(self, text: str) -> str | None:
        for w in self.VAGUE_WORDS_ZH:
            if w in text:
                return w
        lower = text.lower()
        for w in self.VAGUE_WORDS_EN:
            if re.search(rf"\b{re.escape(w)}\b", lower):
                return w
        return None

    def needs_clarification(self, requirement: str) -> bool:
        """Requirement shorter than 10 characters or containing a vague word -> True."""
        text = (requirement or "").strip()
        if len(text) < self.MIN_LENGTH:
            return True
        return self._find_vague_word(text) is not None

    def next_question(self, requirement: str) -> Question:
        text = (requirement or "").strip()
        if not self.needs_clarification(text):
            raise ValueError("requirement is already clear, nothing to ask")
        word = self._find_vague_word(text)
        if word is not None:
            question = Question(f'How should "{word}" be defined?', list(self._OPTIONS[word]))
        else:
            question = Question(
                f"The requirement is only {len(text)} characters (fewer than {self.MIN_LENGTH}); what exactly should be built?",
                list(self._SHORT_OPTIONS),
            )
        return self._refine_by_engine(question, text)

    def record_answer(self, requirement: str, q: Question, answer: str) -> str:
        text = (requirement or "").strip()
        answer = (answer or "").strip()
        word = self._find_vague_word(text)
        if word is not None:
            if word in self.VAGUE_WORDS_ZH:
                merged = text.replace(word, answer, 1)
            else:
                merged = re.sub(rf"\b{re.escape(word)}\b", answer, text, count=1, flags=re.IGNORECASE)
        elif text:
            merged = f"{text} (supplement: {answer})"
        else:
            merged = answer
        self.records.append(
            {"question": q.text, "options": list(q.options), "answer": answer, "merged": merged}
        )
        return merged

    def format_records(self) -> str:
        if not self.records:
            return ""
        lines = ["## Requirement clarification log", ""]
        for r in self.records:
            opts = " / ".join(r["options"]) if r["options"] else "(no options)"
            lines.append(f"- Q: {r['question']}")
            lines.append(f"  options: {opts}")
            lines.append(f"  A: {r['answer']}")
        return "\n".join(lines) + "\n"

    def append_records(self, path: str | Path) -> str:
        md = self.format_records()
        if md:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "a", encoding="utf-8", newline="\n") as f:
                f.write(md)
        return md

    def _refine_by_engine(self, question: Question, requirement: str) -> Question:
        if self.engine is None:
            return question
        try:
            refined = self.engine.run_round(
                "Rewrite the clarification question to be more specific",
                f"requirement: {requirement}\nquestion: {question.text}",
            )
        except Exception:
            return question
        refined = (refined or "").strip()
        return Question(refined, question.options) if refined else question
