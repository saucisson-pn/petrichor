"""The elicitation contract: clauses, questions, proofs, the export document (spec §4.8, §6).

The contract aggregates the session state into one document: the arbitrated
profile, the questions grouped by family with their status, the proof links
of arbitrated questions and the append-only journal. It is built purely
from the session state, so the export is replayable: building it twice
from the same state yields byte-identical output. The three sections of
the deliverable are ``never`` / ``always`` / ``hypo``, and every clause is
tied to an archived tool run (spec §1).

Pure domain, no I/O (ADR-0002): the Markdown rendering and the store are
service-layer concerns. Codes are English from day one (rebuild plan RB-16).
"""

from __future__ import annotations

from typing import Literal, NewType

from pydantic import BaseModel, ConfigDict, Field

from petrichor.models.checks import (
    CheckFamilyName,
    Fairness,
    KindPattern,
    RunId,
    RunStatus,
    SessionId,
    ToolVersion,
)
from petrichor.models.petri_canonical import JsonValue, ModelId
from petrichor.models.questions import EntryId, QuestionId, TemplateId
from petrichor.models.triage import TriageKind
from petrichor.models.witness import WitnessId

CONTRACT_VERSION: Literal["1.0"] = "1.0"
"""The version of the structured contract serialization."""

RUN_LINK_PREFIX = "/v1/runs/"
"""The proof-link prefix of a contract question (spec §4.8)."""

RunLink = NewType("RunLink", str)
"""The proof link of a run, e.g. ``/v1/runs/run_7c2a9f"."""

ClauseId = NewType("ClauseId", str)
"""The identifier of a clause of the contract (spec §6)."""

type ClauseSection = Literal["never", "always", "hypo"]
"""The three sections of the deliverable (spec §1, §6)."""

type ClauseStatus = Literal["proved", "refuted", "hypothesis"]
"""The status of a clause (spec §6): proved, refuted, or a hypothesis."""

type ContractQuestionStatus = Literal["pending", "accept", "refuse", "verify-first", "covered"]
"""The arbitration status of a contract question (spec §4.8)."""

type CrossStatus = Literal["unverified", "verified_by_n", "controversial"]
"""The cross-verification status of a clause (spec §17.4)."""

type FairnessStatus = Literal["none", "tool-specific", "unverifiable-under-fairness"]
"""The fairness comparability label of a clause (spec §14.7, §17.5)."""

def run_link(*, run_id: RunId) -> RunLink:
    """The proof link of one run."""
    return RunLink(f"{RUN_LINK_PREFIX}{run_id}")

class Clause(BaseModel):
    """One clause of the three-section contract (spec §6).

    A clause is the arbitrated unit of the deliverable: its section, its
    text, its status, the run that proves it, and its provenance. A
    fairness hypothesis clause carries ``repairs_run_id``: the link
    ``this clause repairs this run`` is contract data (spec §14.7).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    clause_id: ClauseId
    section: ClauseSection
    text: str = Field(min_length=1)
    status: ClauseStatus
    run_id: RunId | None = None
    """The archived run that proves or refutes the clause; None for a hypothesis."""
    source: str = Field(min_length=1)
    """The provenance of the clause: guideword template x role, or human proposition."""
    cluster: str | None = None
    """The convergence cluster the clause belongs to, when it covers several questions."""
    repairs_run_id: RunId | None = None
    """The run this fairness clause repairs (spec §14.7)."""

class ContractProof(BaseModel):
    """One available proof of a question: a run of the session, by link (spec §4.8)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: RunId
    link: RunLink
    status: RunStatus
    triage: TriageKind
    verdict: str | None = None
    """The verdict of a done run, stored verbatim from the run output (spec §19.4)."""
    tool_version: ToolVersion
    """The pinned version of the tool that executed the run (spec §12.5)."""
    technique: str | None = None
    """The technique reported by the run output, when present."""
    cost_tool_seconds: float | None = Field(default=None, ge=0)
    """The measured tool time of the run, when the output carries a cost."""
    witness_id: WitnessId | None = None
    """The content-hash id of the run's spec §16 witness, when it carries one."""

class ContractQuestion(BaseModel):
    """One question of the contract, with its status and its proof links (spec §4.8)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    question_id: QuestionId
    template_id: TemplateId
    family: CheckFamilyName
    kind: KindPattern = Field(min_length=1)
    formula: str = Field(min_length=1)
    triage: TriageKind
    risk: int = Field(ge=1, le=5)
    cost: int = Field(ge=0)
    scenario: str = Field(min_length=1)
    role: str = Field(min_length=1)
    status: ContractQuestionStatus
    proofs: tuple[ContractProof, ...] = ()
    cross_status: CrossStatus
    """The computed cross-verification status of the clause (spec §17.4)."""
    verified_by: int = Field(ge=0)
    """How many done proofs agree on the verdict; 0 when unverified or controversial."""
    covered_by: QuestionId | None = None
    """The surviving question of the human fusion covering this one (spec §12.2)."""
    convergence_hint: QuestionId | None = None
    """The earlier generated question this one converges with (spec §14.5)."""
    fairness: Fairness = "none"
    """The fairness hypothesis attached to this clause (spec §14.7)."""
    repairs_run_id: RunId | None = None
    """The run that repairs this liveness clause (spec §14.7)."""
    fairness_status: FairnessStatus = "none"
    """``tool-specific`` when a fairness-capable tool ran it; otherwise, with a
    fairness run on a non-capable tool, ``unverifiable-under-fairness`` - the
    explicit degradation of spec §17.5, never masked."""

class ContractProfileEntry(BaseModel):
    """One profile entry as exported: the proposed hypothesis plus its arbitration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entry_id: EntryId
    elements: str = Field(min_length=1)
    proposed_role: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str = Field(min_length=1)
    accepted: bool
    chosen_role: str | None = None
    """The role the human chose; None while the entry is not arbitrated."""

class ContractBudget(BaseModel):
    """The MC budget of the session at export time (spec §12.4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    budget_seconds: float = Field(gt=0)
    """The session's own budget cap in tool seconds; never carried over."""
    consumed_seconds: float = Field(ge=0)
    """The measured tool time of the session's terminal runs."""
    remaining_seconds: float
    """Cap minus consumed; negative only if the cap changed after the fact."""

class ContractProofDossier(BaseModel):
    """One clickable proof dossier: a clause with its runs and witnesses (spec §9)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    question_id: QuestionId
    formula: str = Field(min_length=1)
    status: ContractQuestionStatus
    cross_status: CrossStatus
    verified_by: int = Field(ge=0)
    proofs: tuple[ContractProof, ...]
    """The runs proving the clause: verdict per tool, technique, cost, witness id."""
    camps: tuple[str, ...] = ()
    """On controversy, the two camps ``tool_version : verdict``, exported as-is."""

class ContractDocument(BaseModel):
    """The whole contract of one session (spec §4.8): the exportable deliverable."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: Literal["1.0"] = CONTRACT_VERSION
    session_id: SessionId
    model_id: ModelId
    profile: tuple[ContractProfileEntry, ...]
    """The arbitrated profile: every proposed entry with its arbitration."""
    questions: tuple[ContractQuestion, ...]
    """The questions of the session, in solicitation order (spec §14.3)."""
    budget: ContractBudget
    """The session's MC budget at export time (spec §12.4)."""
    proof_dossiers: tuple[ContractProofDossier, ...] = ()
    """The clickable proof dossiers of the session's clauses (spec §9)."""
    journal: tuple[dict[str, JsonValue], ...]
    """The append-only journal entries, serialized as plain JSON objects."""

def cross_status_for_proofs(*, proofs: tuple[ContractProof, ...]) -> tuple[CrossStatus, int]:
    """The cross-verification status of a clause over its done proofs (spec §17.4).

    Concordance yields ``verified_by_n`` with the count of agreeing done
    proofs; discordance yields ``controversial`` and is raised to the
    engineer, never settled by the tool; with no decided proof the clause
    stays ``unverified``.
    """
    verdicts = [
        proof.verdict
        for proof in proofs
        if proof.status == "done" and proof.verdict is not None
    ]
    if not verdicts:
        return "unverified", 0
    first_verdict = verdicts[0]
    if all(verdict == first_verdict for verdict in verdicts):
        return "verified_by_n", len(verdicts)
    return "controversial", 0
