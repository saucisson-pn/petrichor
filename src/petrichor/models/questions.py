"""Generated elicitation questions and their stable identifiers (spec §14.1, §14.5).

Each productive (role, guideword) couple instantiates one question per
matching profile entry; every question carries a stable identifier: the
content hash of the template, the group and the formula. The catalog that
drives the instantiation is a versioned, frozen configuration (spec §14.1,
pre-registration spec §20.2) and lands with the elicitation engine; this
module carries the question record itself, pure domain (ADR-0002).
"""

from __future__ import annotations

import hashlib
from typing import NewType

from pydantic import BaseModel, ConfigDict, Field

from petrichor.models.checks import CheckFamilyName, KindPattern
from petrichor.models.triage import TriageKind

QUESTION_ID_PREFIX = "q_"
QUESTION_ID_HEX_DIGITS = 12

QuestionId = NewType("QuestionId", str)
"""The stable content-hash identifier of a question, e.g. ``q_3f9a1c2b7d4e``."""

TemplateId = NewType("TemplateId", str)
"""The identifier of the frozen catalog template a question instantiates."""

GroupId = NewType("GroupId", str)
"""The identifier of a coverage group of the semantic profile (spec §14.6)."""

EntryId = NewType("EntryId", str)
"""The identifier of a profile entry."""

def question_id(*, template_id: TemplateId, group_id: GroupId, formula: str) -> QuestionId:
    """The stable identifier of a question: the content hash of its material."""
    material = f"{template_id}\n{group_id}\n{formula}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return QuestionId(f"{QUESTION_ID_PREFIX}{digest[:QUESTION_ID_HEX_DIGITS]}")

class GeneratedQuestion(BaseModel):
    """One instantiated question: stable id, formula, triage, risk x cost, coverage."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    question_id: QuestionId
    template_id: TemplateId
    family: CheckFamilyName
    kind: KindPattern = Field(min_length=1)
    formula: str = Field(min_length=1)
    triage: TriageKind
    risk: int = Field(ge=1, le=5)
    cost: int = Field(ge=0)
    covers: tuple[GroupId, ...]
    """The coverage groups this question mentions (spec §14.6)."""
    scenario: str = Field(min_length=1)
    guideword: str = Field(min_length=1)
    role: str = Field(min_length=1)
    convergence_hint: QuestionId | None = None
    """The first earlier generated question this one converges with (spec §14.5)."""
