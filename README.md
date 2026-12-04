# Petrichor

Petrichor is a web service for eliciting a **semantic profile of Petri net
models**: import a PNML model, the LLM proposes (never decides), the human
arbitrates every card, the built-in static engine and external model checkers
(Tapaal/verifypn, ITS-Tools, SMPT) produce cross-verified verdicts, and the
session closes as an exportable contract with proof dossiers. Governing
principle: **no invented verdict**.

The behavioral reference is `saucisson/petrichor`, branch `daily` (read-only
reference throughout the rebuild).

This repository is a rebuild from the gabarit template
(`saucisson-pn/gabarit`): the constitution lives in `AGENTS.md` and `docs/`;
the agent drivers are consumed as the pinned `saucisson-gabarit` package
(ADR-0018), never vendored. The rebuild plan is `data/reference/rebuild-plan.md`.

Status: seeded on 2026-12-04 per the rebuild plan (RB-01). The milestones
M1-M12 are instantiated as issues; the product scaffolds land with RB-02 to
RB-04.
