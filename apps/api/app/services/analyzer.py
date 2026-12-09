"""Error analyzer: one LLM call per learner answer (PLAN_V1.md, section 8).

Runs in the background after the tutor has started answering, so it never adds to
the conversation's latency. Its output is validated (Pydantic), skills are mapped to
the closed list, and corrections that cannot be trusted are dropped: ones that do not
quote the learner, change nothing, or touch a word the recognizer was unsure about.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from app.services.llm_client import CallContext, LLMClient
from app.services.prompts import render_prompt
from app.services.skills import Area, normalize_skill, skills_for_prompt

log = logging.getLogger(__name__)

# Words Whisper heard with less confidence than this are flagged as unsure, and no
# correction may touch them. Kept low on purpose: in the literal transcript the
# learner's own errors score low too ("most of the people is hard": "is" 0.33,
# "depends of": "of" 0.33), because Whisper finds ungrammatical words unlikely.
UNSURE_BELOW = 0.2
_WORDS = re.compile(r"[a-z0-9']+")


class AnalyzedError(BaseModel):
    area: Literal["grammar", "vocabulary", "fluency"]
    skill: str = Field(max_length=60)
    original: str = Field(min_length=1, max_length=300)
    correction: str = Field(min_length=1, max_length=300)
    explanation_es: str = Field(min_length=1, max_length=400)
    severity: int = Field(ge=1, le=3)


class AnalyzerOutput(BaseModel):
    errors: list[AnalyzedError] = Field(default_factory=list, max_length=12)
    well_used: list[str] = Field(default_factory=list, max_length=8)


@dataclass
class Analysis:
    errors: list[AnalyzedError] = field(default_factory=list)
    well_used: list[tuple[str, Area]] = field(default_factory=list)


def _words(text: str) -> list[str]:
    return _WORDS.findall(text.lower().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'"))


def _quotes(answer: list[str], part: list[str]) -> bool:
    """True if `part` appears in the answer as consecutive words."""
    n = len(part)
    return n > 0 and any(answer[i : i + n] == part for i in range(len(answer) - n + 1))


def clean_output(output: AnalyzerOutput, answer: str, unsure: set[str]) -> Analysis:
    answer_words = _words(answer)
    result = Analysis()
    seen: set[tuple[str, str]] = set()
    for error in output.errors:
        original = _words(error.original)
        reason = None
        if original == _words(error.correction):
            reason = "correction changes nothing"
        elif not _quotes(answer_words, original):
            reason = "original is not in the answer"
        elif unsure & set(original):
            reason = "touches a word the recognizer was unsure about"
        elif (key := (" ".join(original), error.skill)) in seen:
            reason = "duplicate"
        if reason:
            log.info("analyzer error dropped", extra={"reason": reason, "original": error.original})
            continue
        seen.add(key)
        skill, area = normalize_skill(error.skill, error.area)
        result.errors.append(error.model_copy(update={"skill": skill, "area": area}))
    wrong = {e.skill for e in result.errors}
    for raw in output.well_used:
        skill, area = normalize_skill(raw, "grammar")
        if skill.startswith("other_") or skill in wrong:
            continue  # only reinforce skills from the list, and not ones just missed
        if all(skill != s for s, _ in result.well_used):
            result.well_used.append((skill, area))
    return result


class Analyzer:
    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm
        self._system = render_prompt("analyzer", SKILLS=skills_for_prompt())

    async def analyze(
        self, tutor_text: str, answer: str, unsure: set[str], ctx: CallContext | None = None
    ) -> Analysis:
        """Raises LLMError (or BudgetExceeded) if the call fails twice; callers carry on."""
        unsure_text = ", ".join(sorted(unsure)) if unsure else "none"
        user = (
            f'Tutor said: "{tutor_text or "(start of the call)"}"\n'
            f'Learner\'s answer: "{answer}"\n'
            f"Words the recognizer was unsure about: {unsure_text}"
        )
        output = await self._llm.complete_json(
            [{"role": "system", "content": self._system}, {"role": "user", "content": user}],
            AnalyzerOutput,
            ctx,
        )
        return clean_output(output, answer, {w for u in unsure for w in _words(u)})
