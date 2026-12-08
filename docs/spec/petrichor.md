# Petrichor — Complete application design

*AI assistance for the elicitation and formal verification of Petri nets (P/T, Symmetric) — a research prototype.*

**Identity.** The name **Petrichor** denotes the smell of dry earth at the first touch of rain: what becomes perceptible just before it reveals itself — exactly the product: invisible properties made sensitive before being proven. The word contains "Petri". Tagline: *"The AI proposes, the engineer arbitrates, the tools verify."* No formal-verification tool bears this name.

Reference document v1.4 · Basis: the adopted API v2 architecture + the Philosophes-3 elicitation mockup (all of its functions are carried below as frontend requirements) + the detailed specifications (canonical format, elicitation engine, LLM contract, witnesses, MCC tool capacity, implementation protocol). See the changelog at the end of this document.

> Translation note (rebuild, RB-11). This document is the faithful English
> translation of the original French specification v1.4 (read-only reference
> `saucisson/petrichor`, `docs/spec/petrichor.md`) and is the
> normative product specification of the rebuilt instance. Section numbers are
> never edited (issues cite them); only sections are ever added. Service verbs
> use the English vocabulary fixed by the rebuild plan
> (`data/reference/rebuild-plan.md` §4): Manage (Gérer), Understand
> (Comprendre), Analyze (Analyser), Transform (Transformer), Propose (Proposer),
> Verify (Trancher — the sole verdict emitter), Explain (Expliquer), Arbitrate
> (Arbitrer). References of the form #N, P…, F…, M… point at the original
> repository's history unless prefixed RB-; the auth line of §3 is superseded
> by the M3 authentication ADR (ADR-0101), noted in place.

---

## 1. Object, scope, principles

**Goal.** Help an engineer produce a complete and traceable *verification contract* for a Petri net: the AI generates candidate questions, the engineer arbitrates, the tools of the Model Checking Contest settle the verdicts. Every clause of the final contract is tied to an archived tool run.

**Non-negotiable principles.**

1. **"The AI proposes, the tools dispose."** No AI layer emits a semantic verdict. Any claim becomes a formal question asked to a tool. The only verdict emitter is the *Verify* service (tool execution).
2. **No AI conversion between formalisms.** The AI works in the original formalism. Detected quasi-symmetries are *smells* → elicitation questions, never an automatic P/T → Symmetric recoloring.
3. **Read-only models.** The application does not edit the net. Transformations produce *derived models* with lineage and a certificate, never an in-place mutation.
4. **Full traceability.** Every clause carries: its provenance (guideword template × role, or human proposition), its timestamped human arbitration, its tool run (verdict, cost, tool version), and the report status.
5. **Initial scope**: P/T + Symmetric nets, from the start. Abstract LLM layer (API / local / **deterministic mock** for tests and reproducibility). Goal: research prototype + publication; priority to the engineer elicitation module (M6).

**Assumed non-goals.** No permanent free chat (it short-circuits triage and budget); no net editor; no real-time multi-user in the prototype.

---

## 2. Overview

```mermaid
flowchart TD
  FE["React frontend — elicitation session"]
  API["FastAPI REST API — services + content negotiation + polling"]
  subgraph SERVICES ["Business services (8 verbs)"]
    GERER["Manage"]
    COMPRENDRE["Understand"]
    ANALYSER["Analyze"]
    TRANSF["Transform"]
    PROPOSER["Propose"]
    TRANCHER["Verify"]
    EXPLIQUER["Explain"]
    ARBITRER["Arbitrate"]
  end
  LLM["LLM layer — API / local / deterministic mock"]
  subgraph RUNNERS ["Runner containers — one per MCC tool"]
    R1["LoLA"]
    R2["ITS-Tools"]
    R3["TAPAAL"]
    R4["GreatSPN"]
  end
  STORE["Storage — canonical JSON + archived runs (hash + tool version)"]
  FE -->|"REST + polling"| API
  API --> GERER
  API --> COMPRENDRE
  API --> ANALYSER
  API --> TRANSF
  API --> PROPOSER
  API --> TRANCHER
  API --> EXPLIQUER
  API --> ARBITRER
  COMPRENDRE -->|"proposals"| LLM
  PROPOSER -->|"proposals"| LLM
  EXPLIQUER -->|"proposals"| LLM
  TRANCHER -->|"execution"| R1
  TRANCHER -->|"execution"| R2
  TRANCHER -->|"execution"| R3
  TRANCHER -->|"execution"| R4
  GERER --> STORE
  TRANCHER --> STORE
  ARBITRER --> STORE
```

**Structuring rule: the services exchange identifiers, never content.** `question_id`, `run_id`, `model_id` circulate between them; content (formulas, markings, traces) is resolved at the resource concerned. A service never reuses another service's raw output: it asks the storage or the tool for it again.

---

## 3. Technical foundation (adopted)

| Building block | Choice | Rationale |
|---|---|---|
| Backend | **Python + FastAPI** | Petri/tools ecosystem, Pydantic validation, async for polling |
| Frontend | **React + TypeScript (Vite)** | Direct continuation of the mockup |
| Tools | **Runner** containers (LoLA, ITS-Tools, TAPAAL, GreatSPN) | One container per tool, the dialect adapter embedded in the container |
| LLM | `LLMProvider` abstraction layer | Implementations: `MistralAPIProvider`, `LocalProvider` (vLLM/Ollama), `DeterministicMockProvider` |
| Storage | **Canonical JSON = truth**; PNML = interop | stable element ids, first-class `layout` and `annotations` |
| Auth | OIDC session cookie (web v1, #207) + Bearer PAT; `X-API-Key` removed | Public zones + authenticated workshop |

*(Rebuild note, RB-11: the authentication line is superseded by the M3
authentication ADR of the rebuilt repository — OIDC Authorization Code + PKCE
with server-side sessions (ADR-0101), Bearer access tokens and personal
access tokens through the credentials middleware (RB-20). The static
`X-API-Key` credential never exists in the new history; the original
reference #207 points at the original repository.)*

The **deterministic mock** is a first-class citizen: the prototype's LLM outputs (semantic profiles, natural readings, clusters) are scripted in *golden files*, which makes the experiments reproducible — a requirement for the publication (study C, fault-injection benchmark).

---

## 4. The eight services

### 4.1 Manage — models and sessions

Responsibilities: PNML import → canonical JSON (stable ids, `layout`, `annotations`), idempotence by **content hash**, first-class lineage, elicitation sessions.

- `POST /v1/models` — body `application/pnml+xml` → `application/petri+json; version=1.0`. **201** if new, **200** if the hash already exists (same model returned). *No batch import*: a client script pushes the benchmark models one by one.
- `GET /v1/models/{mid}` — negotiation: `petri+json` (canonical) or `pnml+xml` (interop re-export).
- `GET /v1/models/{mid}/lineage` — `parent`, `children`, `derivations`, `certificates`.
- `POST /v1/sessions` `{ "model_id": "…" }` → elicitation session (empty contract, budget allocated).
- `GET /v1/sessions/{sid}` — full state (questions, arbitrations, contract, budget, journal) → **session resumption**.

### 4.2 Understand — semantic profile

Responsibilities: role extraction (automaton state, holding, critical section, resource, flow), confidences, proofs; **in-situ human corrections** (click a place of the graph and correct its role); quasi-symmetries reported as smells.

- `POST /v1/models/{mid}/semantic-profile` — LLM extraction → roles + confidences + proofs + smells. Output validated by JSON schema; *always* labeled "semantic hypothesis", never a verdict.
- `PATCH /v1/models/{mid}/semantic-profile` — human correction of a role: traced as a human answer, timestamped to the journal; corrected roles guide question generation.

### 4.3 Analyze — structural/static analyses (free)

Responsibilities: everything settled *without state-space exploration*: place invariants, conservation, static mutex, boundedness. **One endpoint per analysis** (no polymorphic dispatch); each result is a fine-grained view **cached** (key = content hash + tool version).

- `POST /v1/models/{mid}/analyses/invariants` → 202 + `run_id`
- `POST /v1/models/{mid}/analyses/structural` — conservations, producers/consumers, imposed flows
- `POST /v1/models/{mid}/analyses/symmetry-smells` — quasi-symmetries → elicitation questions (never recoloring)

### 4.4 Transform — derived models with verified preservation

Responsibilities: transformations (e.g. Symmetric → P/T unfolding for a given tool, reductions). Output = **derived model** (child in the lineage) + **preservation certificate verified by a tool** (not by the AI) + mandatory `element_map`. Verification failure → no derived model, explicit error.

- `POST /v1/models/{mid}/transformations/{name}` — e.g. `unfold-symmetric`, `stubborn-reduction` → 202 + `run_id`; eventually `derived_model_id` + certificate.

### 4.5 Propose — candidate questions and human propositions

Responsibilities: generate questions by the **semantic roles × guidewords** grid (No/More/Less/Early/Late/Reverse/As well as); **static vs MC** triage; risk × cost; non-vacuity attached to every question; the formalization loop for human natural-language propositions (reformulation → clarification chips → MCC formula); **convergence detection** (a proposition ≡ an already-arbitrated question → merge).

- `POST /v1/sessions/{sid}/question-sets` — instantiates the guidewords × roles grid → static + MC candidate questions (reference corpus: 17 questions → 9 static + 8 MC).
- `GET /v1/sessions/{sid}/questions` — catalog with triage, risk×cost, vacuity, provenance.
- `POST /v1/sessions/{sid}/propositions` — human NL proposition → clarification loop (LLM) → formula + reading + non-vacuity + triage estimate. No false verdict: what cannot be scripted goes to the asynchronous verification queue.

### 4.6 Verify — tool execution (the sole verdict emitter)

Responsibilities: execute a formal question on the tools, **cross-verification between tools** (2 tools by default, concordance reported), budget, costs, witnesses. One endpoint per property family; the formula is in the body.

- `POST /v1/models/{mid}/checks/reachability` — `EF φ`
- `POST /v1/models/{mid}/checks/safety` — `AG ¬φ`
- `POST /v1/models/{mid}/checks/liveness` — `AG AF φ` (+ weak/strong fairness parameter)
- `POST /v1/models/{mid}/checks/recovery` — `AG EF φ`
- `POST /v1/models/{mid}/checks/deadlock` — `EF DEADLOCK`
- `GET /v1/runs/{rid}` — polling: `queued → running → done | failed`; per-tool verdict + **concordance**, cost, witness.

**Shared runs**: cache key = content hash + formula + tool versions. The same property re-verified (by another session, or after an arbitration revision) **starts a billed run** — unless the key already exists (free). The session's cumulative budget is incremented per run.

### 4.7 Explain — inverse translation, readings, witnesses

Responsibilities: natural reading of every formula + the "**what it does not say**" caveat (the audit of the translation is part of the translation); step-by-step replayable traces (active states, fired transition, narration); clustering of witnesses → **Model vs Specification** root causes. Everything leaving this layer is an LLM *proposition*, labeled as such.

- `POST /v1/readings` `{ "formula": "AG AF (eat_1)" }` → reading + does-not-say + pattern (EF / AG EF / AG AF look-alikes).
- `GET /v1/runs/{rid}/witness` — step-by-step trace (markings, fired transition, narration).
- `POST /v1/sessions/{sid}/witness-clusters` — clustering of the violation witnesses → clusters with cause (model defect / missing specification hypothesis) and remediation.

### 4.8 Arbitrate — the elicitation contract

Responsibilities: record the human arbitrations ("impossible" / "expected" / "verify-first", then classification into clause or hypothesis), **revisability** of arbitrations (the old decision stays in the journal), convergence merges, timestamped journal, 3-section contract, export.

- `POST /v1/sessions/{sid}/arbitration-requests` `{ "question_id": "M3", "decision": "verify-first" }`
- `POST /v1/sessions/{sid}/clauses` — clause (section `never` | `always` | `hypo`, text, `run_id`, provenance, cluster)
- `POST /v1/sessions/{sid}/clauses/{cid}/revisions` — revision: the clause is replaced, the previous decision kept in the journal; a revision may start a run again (billed).
- `POST /v1/sessions/{sid}/convergences` `{ "question_id": "M3", "proposition_id": "H1" }` — merge: the question is marked covered, never re-solicited.
- `GET /v1/sessions/{sid}/journal` — timestamped timeline (arbitrations, runs, revisions, merges) — audit requirement.
- `GET /v1/sessions/{sid}/contract` — negotiation: `application/contract+json; version=1.0` (sections, violations, clusters, proof dossiers) or `text/markdown` (deliverable export).

---

## 5. Transverse API contract

**Content negotiation** by headers, versioned media types:

| Media type | Usage |
|---|---|
| `application/petri+json; version=1.0` | Canonical model (truth) |
| `application/pnml+xml` | Import / interop re-export |
| `application/semantic-profile+json; version=1.0` | Semantic profile |
| `application/contract+json; version=1.0` | Contract |
| `application/problem+json` | Errors (RFC 7807) |

**Asynchronism: polling only** (no webhooks in the prototype). Every execution: `202 Accepted` + `Location: /v1/runs/{rid}`; the client polls `GET /v1/runs/{rid}` until `done | failed`.

**Errors.** `401` unauthenticated; `406/415` impossible negotiation; `404` resource; `409` session budget exhausted (with the consumed budget in the body); `422` malformed formula; `500` runner. Always `problem+json`, with `tool`, `run_id`, `budget` in `extensions`.

**Idempotence.** Models: content hash. Runs: key = hash + formula + tool versions. A `POST` replayed with the same key returns the existing run without billing again.

**Budget.** Allocated per session; every run carries its cost (tool time, explored states); the cumulative budget is visible everywhere (frontend, contract, journal). Static questions: free.

---

## 6. Main resources (conceptual level)

- **Model**: `id`, `formalism` (`pt` | `symmetric`), `content_hash`, elements with stable ids, `layout`, `annotations`, `parent`, `children`, `derivations[]`, `certificates[]`.
- **Session**: `id`, `model_id`, current contract, allocated/consumed budget, question states, journal.
- **Question**: `id`, `origin` (`grid` | `human`), `guideword`, `element`, `formula`, `pattern`, `vacuity`, `triage` (`static` | `mc`), `risk`, `cost`, `status` (`open` | `answered` | `covered`).
- **Run**: `id`, `tools[]` (with version), `verdicts[]` + `concordance`, `cost`, `witness_ref`, `log_ref`, `derived_model_id?` (transformations).
- **Clause**: `id`, `section` (`never` | `always` | `hypo`), `text`, `status` (`proved` | `refuted` | `hypothesis`), `run_id`, `source` (provenance), `cluster?`.
- **Witness**: step-by-step active states, fired transition, narration, cyclicity.
- **Journal**: timestamped entries `{ ts, actor (human | tool | system), label, refs }`.

---

## 7. Tool adapters & dialects

Every runner embeds its **dialect adapter**: the services layer never knows a tool's proprietary syntax. The adapter translates formal question → dialect (the contest's MCC property), and raw output → normalized fine-grained view (verdict, witness, cost).

- **Cross-verification**: default = 2 tools per MC run (e.g. Tapaal + ITS-Tools), concordance exposed; divergence = a strong signal raised to the engineer. Detailed pairing per family in §17.
- **Publication reproducibility**: every run archives command, tool version, timeout, input hash. Runs are *experiment data* — never silently purged.
- **Transformation certificates**: preservation verified by the tool, mandatory `element_map`; without certificate, no derived model.

---

## 8. LLM layer

`LLMProvider` (single interface): `MistralAPIProvider`, `LocalProvider`, `DeterministicMockProvider` (golden files from the mockup corpus). Rules:

- **Typed outputs**: every LLM call targets a JSON schema (roles, reading, cluster…). Validation failure → bounded re-ask, then explicit degradation, never an invented verdict.
- **Temperature 0** by default; every output is labeled `provenance: llm` and presented as a *proposition* or *semantic hypothesis*.
- Usages: semantic-profile extraction, reformulation/clarification of propositions, natural readings and "does not say", witness narration, clustering. Forbidden: verdicts, formalism conversions, model edits.

---

## 9. Frontend (React)

The elicitation mockup becomes the **reference UI specification**. The application carries over integrally:

- **4-step journey**: Seeding (semantic profile, in-situ corrections on the graph) → Static questions → Model checking → Synthesis.
- **Question cards**: 3 answers (impossible / expected / verify-first), free static vs risk×cost MC triage, non-vacuity chip, displayed cross-tool verification, collapsed formula with reading + "does not say" + provenance, **formula editable in advanced mode** with automatic inverse re-reading and re-verification queuing.
- **Permanent net view**: full P/T (places, rectangular transitions, arrowed arcs, fired transition highlighted in witnesses), coverage overlay (unconstrained elements grayed), highlight of a question's elements on hover, in-situ seeding (click a place/transition → role + confidence + correction).
- **Human proposition loop**: natural language → chip clarification → MCC formula → verification → verdict → arbitration; convergence with existing questions (merge, "covered" marking, no double solicitation).
- **3-section contract** (must never happen / must happen / explicit hypotheses) with clickable **proof dossiers** (formula, run, cost, status), **Markdown export** of the deliverable, cluster diagnostics (Model vs Specification).
- **Revisability** of every arbitration + side **timestamped journal**; **cumulative MC budget**; **resumable session**; accessibility (aria, visible focus, keyboard witness readers).

**Frontend architecture.** React + TypeScript + Vite; typed REST client with a generic polling hook (`202 + Location` → polling → notification); server state = source of truth (`GET /sessions/{sid}`), optimistic local state for the UI; SVG rendering of the net **driven by the canonical layout** (the mockup's NetView component becomes the generic rendering engine).

**v1.3 (2026-11-19) — adopted decisions (wave 7, issues P52–P57).**

1. **Framework**: React 18+ & strict TypeScript & Vite replace the vanilla JS delivered in P18 ("static UI without dependency" — superseded decision; P52's implementation ADR justifies it against the alternatives, main argument: the reference mockup `docs/ui-mockup/philosophes-3.tsx` is already React TSX, mature i18n and test ecosystem). Complementary stack: `react-i18next`, `vitest` + `@testing-library/react`, ESLint + `tsc --noEmit` as gates, Playwright for browser e2e.
2. **i18n**: French by default, English available. The **UI chrome is translated, never the study data produced by the server** (formulas, verdicts, witnesses, LLM narrations, contract, journal displayed as-is). *(Rebuild note: the rebuilt instance inverts the defaults — English by default, French locale — per the rebuild plan; the rule "chrome translated, server data never" is unchanged.)*
3. **Completeness**: P34 (asymmetric convergence), P37 (editable formula) and P38 (clickable proof dossiers) become usable at click; the "UI unobserved" friction F5 (`docs/studies/pilote/v1/audit/frictions.md`) is closed by a UI e2e suite in CI + an audit **addendum** (the committed audit is never rewritten, append-only culture).
4. **Server as source of truth**: no verdict is computed client-side (§19.4 unchanged); the frontend build is served under `/ui/` with no URL gap.
5. **Schedule**: wave 7 is a prerequisite of P48 (study-a, human subjects); it can run in parallel with P43/P45–P47.

**v1.4 (2026-11-20) — adopted decisions (wave 9, issues P66–P71).** Origin: human finding of 2026-11-20 (wave 9) — the v2 UI is functionally complete but visually poor (no design system, confusing header, unguided navigation, no message banners); adopted human decision: visual redesign via a CSS framework motivated by an ADR (expected: Tailwind), pinned versions.

1. **Design system**: a CSS framework (choice adopted by ADR, motivated alternatives: in-house design system, CSS modules, other frameworks) replaces the utility `styles.css`; Vite build with dead-CSS purge (ADR-0101); no heavy runtime dependency; documented design foundation (palette, spacing, typography, radii, focus/disabled/hover/error states) as named tokens; AA contrast minimum everywhere (a11y, mockup P12).
2. **Chrome and guidance**: header restructured into visible groups (connection, session, language); guided stepper — without an active session, the Questions/Verifications/Synthesis steps are disabled with the reason displayed, current step signaled (`aria-current="step"`); distinct primary/secondary buttons; typed messages (server errors displayed verbatim, never translated — v1.3 rule unchanged; loadings, confirmations).
3. **Strict parity**: the redesign changes no behavior and no string; i18n of the chrome at 100% (never the server contents); every existing test (vitest, e2e `@ui`) passes. *(Rebuild note: the rebuilt instance's locales are en (default) / fr.)*
4. **Import routes**: the Seeding step accepts the local file (PNML or zip/tgz/tar.gz archive), the pasted URL (PNML or archive), and the name from the model catalog (§21) — see §21 for the server port, search and common rules.

---

## 10. End-to-end flow — human proposition (reference corpus)

```mermaid
sequenceDiagram
  participant Ing as Engineer
  participant FE as Frontend
  participant API as API (services)
  participant LLM as LLM layer
  participant RN as Runners (tools)
  Ing->>FE: property in natural language
  FE->>API: POST /sessions/{sid}/propositions
  API->>LLM: reformulation + clarification
  LLM-->>API: variants + MCC formula + reading
  Ing->>FE: clarification choice (chips)
  FE->>API: POST /models/{mid}/checks/liveness
  API->>RN: LoLA + ITS-Tools execution
  API-->>FE: 202 + run_id (budget debited)
  FE->>API: GET /runs/{rid} (polling)
  API-->>FE: refuted verdict + witness + concordance
  API->>API: convergence detected: H1 ≡ M3
  Ing->>FE: arbitration: violation or fairness hypothesis
  FE->>API: POST /sessions/{sid}/clauses
  API-->>FE: updated contract + timestamped journal
```

Philosophes-3 reference case: "a philosopher who is hungry will always eventually eat" → `AG AF (eat_1)` → refuted without fairness (witness: philosopher 2's cycle) → convergence with M3 → the engineer settles *strong fairness hypothesis* → cluster B "missing specification hypothesis", not a model bug.

---

## 11. Roadmap (adopted)

| Phase | Content | Milestone |
|---|---|---|
| **0** | Foundation: runner containers, dialect adapters, `POST /models` + hashing, deterministic LLM mock | Import Philosophes-3, execute `EF DEADLOCK` on a real engine (first qualified adapter, cf. §17) and read the run |
| **1** | MVP: semantic profile + static questions + minimal elicitation (seeding, cards, contract, journal) | Complete elicitation session without state exploration |
| **2** | Full MC chain: per-family checks, cross-verification, replayable witnesses, budget, human propositions, convergence, export | The mockup, wired to real verdicts |
| **3** | Pilot study (protocol §20) | 1 real model, complete contract, cumulative cost measured |
| **4** | Studies A–D (protocol §20), including **C**: fault-injection benchmark (the "asymmetrization" class) | Publication |

---

## 12. Adopted decisions (review of hot points)

1. **Check granularity: per family.** Endpoints `/checks/{family}` (reachability, safety, liveness, recovery, deadlock); the precise patterns are typed body schemas within the family. Rationale: triage, cross-verification tool pairing and API stability live at the family level; the cache key already contains the exact formula, nothing to gain by going finer. Anti-polymorphism guard: an endpoint never changes semantics depending on its body — out-of-family pattern = `422`, never reinterpreted.
2. **Convergence: asymmetric.** *Propose* detects at generation (early warning "this question already exists, arbitrate it once"); *Arbitrate* alone merges (`covered` status, solicitation withdrawal) — it is a contract state decision.
3. **Fairness: separate status.** A fairness hypothesis is both documented in the hypotheses section *and* consumed as a parameter of liveness runs — the clause is tied to the run it repairs (`repairs_run_id`).
4. **Cost: consumed tool time.** MCC unit; configurable per-session ceiling; no budget carry-over. Explored states are archived as metadata, not as currency.
5. **Retention: full run archiving.** The (model, run) pair is the experiment data of study C — the budget limits what is produced, never what is kept.
6. **Symmetric: import from phase 0, unfolding in phase 2.** The canonical format accepts both formalisms from the foundation (non-lying data schema); transformations with certificates arrive only with the MC chain.
7. **Revisions: propagation.** Revising a question's arbitration also reopens the clauses of the questions covered by convergence with it; the journal keeps all decisions (old and new).

---

## 13. The canonical format `petri+json` (version 1.0)

The storage truth. Three design invariants: **stable ids** (never reused, never reordered — lineage and `element_map` depend on them), **first-class layout and annotations** (the graph redraws without loss, the semantics are discussed on it), **semantic hash separated from raw content** (moving a node or renaming a place does not create a new model).

```json
{
  "id": "mdl_8f3ac1",
  "formalism": "pt",
  "content_hash": "sha256:9a41…",
  "parent": null,
  "children": [],
  "derivations": [],
  "places": [
    { "id": "pl_011", "name": "think_1", "initial_marking": 1,
      "layout": { "x": 320, "y": 78 },
      "annotations": { "role_hint": "automaton-state", "comments": [] } }
  ],
  "transitions": [
    { "id": "tr_004", "name": "takeL_1",
      "layout": { "x": 254, "y": 102 },
      "annotations": { "role_hint": "acquisition", "silent": false } }
  ],
  "arcs": [
    { "id": "ar_031", "source": "pl_011", "target": "tr_004", "weight": 1, "annotations": {} }
  ],
  "color_domain": null,
  "metadata": { "source": "pnml", "imported_at": "2026-11-02T12:00:00Z" }
}
```

For a Symmetric net, `color_domain` is added (color classes, domains) and the places carry their color classes — same skeleton, the hash covers both formalisms.

**Hashing rules.**

- **Canonical hash** (import idempotence, `POST /models`): deterministic serialization (sorted keys, structurally sorted elements) of the *semantic* part only — structure, initial marking, arc weights. **Excluded**: ids, layout, annotations, metadata. Two cosmetically different PNML files can share the hash → same model returned.
- **Run cache key**: canonical hash + normalized formula + tool versions.
- **Annotations outside the model**: `role_hint` is a suggestion written by *Understand*; human corrections go to the semantic profile (dedicated resource), never into the model — read-only, adopted.

## 14. The elicitation engine — business specification

The product's heart: turning a semantic profile into verifiable, triaged, prioritized, non-redundant questions. Petrichor's originality lives here; the rest is engineering around it.

### 14.1 The generation catalog (roles × guidewords)

Every productive pair = a **template**: scenario text parameterized by the role's elements, pattern (`family.kind`), triage, risk and base cost. Non-productive pairs are **documented as such** — generation silence is forbidden (we always know why we do not ask).

| Role (profile) | Guideword | Typical scenario | Pattern (`family.kind`) | Triage |
|---|---|---|---|---|
| shared resource | More | double holding | `safety.invariant` | static |
| shared resource | As well as | loss / duplication | `safety.conservation` | static |
| shared resource | No | captive forever | `recovery.unconditional` | MC |
| automaton state | More | simultaneous states | `safety.state_invariant` | static |
| critical section | No | frozen in critical section | `liveness.conditional` | MC |
| intermediate holding | Less | gesture started, never finished | `liveness.conditional_disj` | MC |
| global pattern | No | total impasse | `deadlock` | MC |
| global pattern | Late | starvation under global liveness | `liveness.unconditional` | MC |
| acquisition | Early | inverted acquisition order | `structural.precondition` | static |
| release | Early | early restitution | `structural.producer` | static |
| critical flow | Reverse | short-circuited path | `structural.unique_producer` | static |

On Philosophes-3, the grid produces **17 candidates** (9 static + 8 MC); the mockup detailed 11. Quasi-symmetries (smells) add as **elicitation questions** ("this P/T is nearly symmetric — would the Symmetric formalism be more faithful?") — never a recoloring.

### 14.2 Static vs MC triage rule

A question is **static** if it reduces to one of the three decidable forms without exploration: (i) linear invariant (P/T-invariants), (ii) state equation / conservation, (iii) local structural property (precondition, unique producer). Otherwise MC.

**Explicit degradation, never an implicit verdict**: if the static proof fails (no invariant found in bounded time, inconclusive structure), the question is **demoted to MC** with the reason "static proof not found". A heuristic's failure is never interpreted as a verdict.

### 14.3 Risk × cost and ordering

- **Risk** = template base (1–5), modulated by: role confidence (a role corrected by a human raises the priority), business severity (critical section > waiting), associated smell.
- **Cost** = pattern base: static 0; `EF` and `AG EF` 1; `AG (φ → AF ψ)` 2; `AG AF φ` 3 (may require a second fairness-parameterized run).
- **Solicitation order**: decreasing risk, then increasing cost; under remaining budget — a question beyond budget stays queued, visible and explained.

### 14.4 Non-vacuity

Every liveness/recurrence question carries a **reachability guard** (`EF φ`); every safety question carries the guard `EF (risk)`. Guard satisfied → ✔ chip; vacuous → discreet chip; **mute guard → ✗ and clarification priority**: no verdict is ever produced on a mute property ("says nothing about this model"). The guard is a distinct run, cached like the others.

### 14.5 Convergence — equivalence rule

Two questions converge if: same `family.kind`, same targets **up to substitution of symmetry indices** (under a verified order-3 symmetry, `eat_1 ≡ eat_2 ≡ eat_3`), or identical formula after normalization. *Propose* emits a `convergence_hint` at generation ("this question already exists, arbitrate it once"); *Arbitrate* alone merges (`covered` status, never re-solicited). Revising an arbitration propagates to covered questions (adopted).

### 14.6 Coverage — and its feedback loop

**Coverage groups** derive from the semantic profile: one sub-role per group (thinking, holding, eating, resource, left acquisition, right acquisition, release). A group is covered by any arbitrated question that mentions it (`cover`). Coverage is not just display: **uncovered groups re-seed the grid** — the generator targets the holes first, completeness is a driven objective, not a fortuitous consequence.

### 14.7 Fairness — the separate-status mechanism (adopted)

- Every liveness check accepts `fairness: none | weak | strong` — one parameter set = a distinct run, billed as such.
- The **differential diagnosis** is a pair of runs: refuted without fairness + proved under strong fairness ⇒ the defect is a **missing specification hypothesis**, not a model bug (cluster "Specification").
- The fairness hypothesis clause carries `repairs_run_id`: the link "this clause repairs this run" is contract data, consultable from the proof dossier.

## 15. LLM contract — output schemas & golden files

Four usages, four typed outputs (schema-validated, temperature 0, **2 attempts max then explicit degradation** — never invention):

| Usage | Typed output | Fields |
|---|---|---|
| `semantic-profile` | roles + confidences + proofs + smells | `{ role, conf, evidence, options? }` |
| `reading` | reading + does-not-say + pattern + crossing | `{ reading, not_says, pattern, cross }` |
| `clarification` | reformulation + options (chips) | `{ reform, options[] }` |
| `cluster` | groups + cause + remediation | `{ cause: "model" \| "specification", fix, members[] }` |

**Golden files** (deterministic mock): `golden/{model_hash}/{usage}.json` — the initial corpus is the mockup's scripted content (Philosophes-3 profile with its deliberately false role, readings of the catalog's 7 formulas, clusters A/B). The mock serves them as-is; they are the prompt-engineering non-regression tests and the reproducibility guarantee for study C.

## 16. Witness format & narration

```json
{
  "run_id": "run_7c2",
  "kind": "counterexample",
  "cyclic": false,
  "back_edge": null,
  "steps": [
    { "index": 0, "marking": ["think_1","think_2","think_3","fork_1","fork_2","fork_3"], "fired": null },
    { "index": 1, "marking": ["hasL_1","think_2","think_3","fork_2","fork_3"], "fired": "takeL_1" }
  ]
}
```

- **Structure = tool** (markings, firings, cyclicity, back-edge); **narration = LLM proposition** (one sentence per step, labeled `provenance: llm`, never a verdict).
- The frontend step-by-step reader (fired transition highlighted — already in the mockup) consumes this format as-is.
- A witness shared by several violations (clustering) is **stored once, referenced n times**.

## 17. Tool capacity & endpoint association

Research conducted on the MCC (2024–2026 editions). The contest's sites block automated access; the synthesis builds on the results pages, tool teams' announcements, MCC integration repositories and the reference paper (Amat et al., *Behind the Scene of the Model Checking Contest*, TOOLympics 2023, LNCS 14550). This section refines §7: **who can verify what, in which dialect**, and fixes the cross-verification pairing. The capacities below remain to be cross-checked in phase 0 against the real executables.

### 17.1 MCC examination categories (2025–2026 set)

| MCC category | Content | Production |
|---|---|---|
| StateSpace | marking-graph construction (size, depth) | statistics |
| GlobalProperties | ReachabilityDeadlock, QuasiLiveness, StableMarking, Liveness, OneSafe | booleans |
| UpperBounds | bound on the number of reachable states | integer |
| ReachabilityCardinality | `EF` of a formula over place cardinalities | boolean |
| ReachabilityFireability | `EF` of a fireability formula (`FIREABLE t`) | boolean |
| CTLCardinality / CTLFireability | CTL formulas (`AG`, `EF`, `AF`, `AU`…) with cardinality / fireability atoms | booleans |
| LTLCardinality / LTLFireability | LTL formulas (`G`, `F`, `U`, `R`…) with cardinality / fireability atoms | booleans |

Historical notes: `*Simple`/`*Sim` variants (2015); deadlock was a dedicated category (2019) then grouped into GlobalProperties. Every MCC examination ships with an **expected result** in the XML — the raw material of our conformance tests (§17.5).

### 17.2 Tools: coverage per category (MCC 2026)

| Tool | Origin | 2026 categories | Dominant technique | Colored nets | Petrichor role |
|---|---|---|---|---|---|
| ITS-Tools | Y. Thierry-Mieg, LIP6 | all | symbolic SDD/DDD + structural reductions (incl. stutter-sensitive LTL); embeds LTSMin and Spot | yes | versatile foundation, default candidate for every family |
| Tapaal (verifypn) | J. Srba, Aalborg | GlobalProperties, UpperBounds, Reachability, CTL, LTL | explicit + structural reductions, untangling for CTL, automata-guided POR for LTL; gold Reachability + CTL + LTL in MCC'24 **and** MCC'25 (100% confidence badge) | yes | explicit reference, witness producer |
| TY | A. Yates, Ferrite Technology | StateSpace, GlobalProperties, UpperBounds, Reachability, CTL, LTL | to be documented (new 2026 tool) | yes | 2nd cross-verifier once qualified in phase 0 |
| smpt | N. Amat, ONERA | ReachabilityCardinality / Fireability | SMT, polyhedral abstraction, SMT witnesses | yes (not yet in the image) | technological differential on reachability |
| tedd | B. Berthomieu, LAAS | StateSpace | fast graph generation | yes | not retained (no verdicts) |
| petrivet | M. Dyer, TUM | StateSpace, GlobalProperties | sequential, single-core | no (P/T) | GlobalProperties comparison baseline |

Historical participants not registered in 2026 (integrable as "out-of-MCC" engines, to be confirmed case by case): **LoLA 2** (LTL/CTL, native `AGEF`, `GF`, `FG` patterns — the historical LTL specialist), **GreatSPN** (MDD/saturation; LTL and CTL* via starMC since 2020), LTSMin, Marcie, Smart, SVSKit (fireability only), Sift.

### 17.3 Petrichor families → MCC examinations

| Endpoint | Target examination(s) | Dialect note |
|---|---|---|
| `/checks/deadlock:*` | GlobalProperties.ReachabilityDeadlock; fallback `EF(deadlock)` in ReachabilityCardinality | dedicated examination = the soberer dialect |
| `/checks/reachability:*` | ReachabilityCardinality | atoms = place-cardinality comparisons |
| `/checks/safety:*` | ReachabilityCardinality on the negation (`AG ¬φ ≡ ¬EF φ`); counter-variant in CTLCardinality | two dialects for the same semantics → two independent cross-verifications |
| `/checks/liveness:unconditional` (`AG AF φ`) | CTLCardinality | `AG AF` is pure CTL; **≠ LTL `GF φ`** (path semantics). Adopted choice: CTL |
| `/checks/liveness:conditional` (`AG (φ→AF ψ)`) | CTLCardinality | not expressible in LTL (`A` quantifier) |
| `/checks/recovery:*` (`AG EF φ`) | CTLCardinality | not expressible in LTL |
| "transition t will eventually fire" patterns | ReachabilityFireability / LTLFireability | `FIREABLE(t)` atom — v2 extension of the catalog |
| bounds, 1-safety, return to initial marking, transition liveness | UpperBounds; GlobalProperties (OneSafe, StableMarking, QuasiLiveness, Liveness) | direct mapping of several HAZOP catalog templates (§14) |

### 17.4 Cross-verification pairing policy per family

- **Principle**: two tools per MC run, chosen for their **technological distance** (explicit+reductions / symbolic / SMT). Never two instances of the same brick — ITS-Tools embeds LTSMin and Spot, so "ITS-Tools × LTSMin" is not a cross-verification.
- **reachability**: Tapaal × ITS-Tools; smpt as 3rd (SMT) differential for critical or discordant properties.
- **safety**: same, plus the dialect counter-variant (Reachability vs CTL, §17.3) at one of the two.
- **liveness / recovery (CTL)**: Tapaal × ITS-Tools in CTLCardinality; TY as 3rd. If the engineer asks for path semantics (`GF φ`), it is a **distinct** LTLCardinality examination — never merged with the CTL verdict, displayed as two separate questions.
- **deadlock**: GlobalProperties.ReachabilityDeadlock at 2 tools; the tools' random-walk probe is fast, unreliable detection — never alone in a contract.
- **Concordance** → "verified-by-n-tools" clause. **Discordance** → arbitration run (re-run, reductions disabled when possible); if it persists, **disputed** clause raised to the engineer — never settled by the AI.

### 17.5 Conventions & extensions outside the MCC dialect

- **Fairness**: no MCC examination encodes a fairness hypothesis. `fairness: none|weak|strong` (§14, differential diagnosis) is a run parameter executed by a tool supporting it natively — candidate: LoLA 2 (to be confirmed). Otherwise **explicit degradation**: verdict rendered without fairness, clause marked "not verifiable under fairness with the current tooling" (status of reference case M3). These runs are labeled `semantics: tool-specific` in the contract — not comparable across tools.
- **LTL convention**: the MCC makes the marking graph total (self-loop on states without successor) — same convention as the mockup ("frozen impasse"). To be confirmed in phase 0 on the official XML.
- **Adapter golden tests**: the MCC benchmark instances (PNML + `Examination.xml` + expected result) become every adapter's conformance suite. An adapter is **qualified** for a family only if it reproduces the benchmark's expected verdicts on that family; before qualification, it never alone carries a clause.

### 17.6 To settle in phase 0

1. **TY**: real capacities, stability, license, distribution (poorly documented 2026 tool).
2. **LoLA 2**: effective weak/strong fairness options → decides whether the fairness differential is natively tooled or stays a documented degradation.
3. **MCC LTL convention** (self-loop on impasses): verify on the official formula files.
4. **smpt**: integrate the colored engine in the image, or unfold (decision tied to §12).
5. **Fireability**: extend the template catalog (§14) with `FIREABLE` atoms, or stay cardinality-only in v1 (recommendation: cardinality-only, fireability in v2).

## 18. Static analysis & transformation tooling

Completes §17 on the **Analyze** (static triage, §14) and **Transform** (certificates, §7) services. Same research method as §17; publicly undocumented points are flagged.

### 18.1 Static panorama

| Tool | Origin | Static capacities | License | Petrichor role |
|---|---|---|---|---|
| built-in mini-engine | internal | P/T-invariants (incidence kernel), siphons/traps, structural subclasses, bounds, Tarjan, BFS — already validated on the reference corpus | n/a | foundation of static triage (zero cost, reproducible, native witness) |
| **SMPT** | Amat, Dal Zilio, Le Botlan — LAAS | polyhedral abstraction (= generalized invariant calculus), SMT (Z3) reachability, witnesses | open source | external invariant prover; §17.4 SMT differential; static answers **with witness** |
| **ITS-Tools "reducer"** | Thierry-Mieg, LIP6 | without exhaustive engines: SMT over-approximation (proves TRUE), random walks (refutes FALSE), reductions; otherwise produces `model.sr.pnml` + projected formula — the official pipeline of the MCC "+red" variants | GPL | static proof first, then certified reduction before the MC run |
| **verifypn (TAPAAL)** | Aalborg | published structural reduction rules (JLAP 2019), formula simplification, siphon-trap for deadlock freedom | open source (GPL) | reductions + static deadlock |
| **Token Elimination** | Jensen, Larsen, Srba — TACAS'25 | **marking-only** reduction, net structure intact; static/dynamic variants; public reproducibility package | open source | the reduction most compatible with our certificates: `element_map` ≈ identity |
| **Charlie / Charlie 2** | Roch, Starke — BTU DSSZ | P/T invariants, siphon/trap, structural and behavioral properties; multi-thread Java, extensible | free, non-commercial use | optional static cross-check (OK for a research prototype) |
| **INA** | Starke — HU Berlin | the classic: invariants, net reductions, structural analysis, high-level nets | free | historical reference, not retained in v1 |
| **PIPE** | Imperial College, open source | Java modules: invariants (kernel), siphon/trap, classification, net comparison | open source | fallback library if an autonomous module is needed |
| **TINA** | Berthomieu et al. — LAAS | editor, condensed state spaces, mu-calculus, structural path analysis; `tedd` | free of charge (not open source) | not retained in v1; reserved for temporal extensions |

### 18.2 Structural reductions — what it implies for certificates

- Two families: **(a)** net rewriting (verifypn, ITS-Tools: places/transitions deleted, merged, aggregated — place names preserved, transitions reindexed); **(b)** marking reduction (Token Elimination — net intact).
- The rules preserve the **formula support** ("red" places at ITS-Tools), not the full mapping of deleted elements.
- §7 requirement (certificate + mandatory `element_map`), declined:
  - Token Elimination: compatible by construction (identity on elements, projection on the marking).
  - verifypn/ITS-Tools rules: allowed only if (i) the property needs no full witness, or (ii) the witness produced on the reduced net is **replayed and validated on the original net**.
  - never a silent reduction: the contract displays the reduced net, the applied rules and the saved cost; the run stays archived (§12).

### 18.3 Unfolding & dialect conversions

- **`mcc` / High-Level Nets Blaster** (Dal Zilio — LAAS): unfolds colored PNML nets → P/T (outputs PNML, TINA `.net`, LoLA); the tool that produced the benchmark's reference P/T versions. **Single candidate for unfolding (phase 2)**, validated by cross-check: the MCC-distributed "unfolded" P/T serves as oracle (equality up to renaming, ≥ 5 models — acceptance criterion already set on the integration side). Known limits: negative arc annotations (e.g. DatabaseWithMutex, PhilosophersDyn flagged non-translatable by ITS-Tools).
- **cpn2pn**: CPN→P/T converter (Python) — simple plan B.
- **MCC-drivers / BenchKit** (GPL-3): reference implementation of the PNML MCC conversions → dialects of a dozen tools (lola, marcie, greatspn, smart, smpt, tapaal, pnmc, ltsmin…) + oracle reading. To be reused **as a specification** for §7's adapters (light reimplementation rather than a GPL shell dependency).
- **TINA**: complementary format conversions (`.net`, `.ktz`, `.ndr`, `.aut`).
- **NuPN**: the hierarchical annotation shipped in the benchmark's PNML is free structural information — to be exploited by the Understand service (non-vacuity, readability), without a dedicated tool in v1 (the Bouvier/Garavel decomposition chain is not distributed).

### 18.4 Proposed decisions (to be adopted)

1. **Analyze v1** = built-in mini-engine + **SMPT** (polyhedral invariants, witnessed reachability); ITS-Tools reducer as an opt-in "static proof first" on large nets.
2. **Transform v1** = dialect conversions (reimplemented MCC-drivers specification); **opt-in reductions** with certificate — Token Elimination first, verifypn/ITS-Tools rules when no witness is required; **unfolding** = Dal Zilio's `mcc` with MCC oracle (phase 2).
3. The static never emits a verdict alone on the contract's clauses: a static answer is either a **proof** (invariant, siphon) or a marked degradation — same state grammar as the §14 triage.

### 18.5 To settle in phase 0 (completes §17.6)

6. Effective export of verifypn's reduction mapping; otherwise systematic witness replay on the original net.
7. Licenses & redistribution: Charlie (non-commercial — to be declared in the study protocol), TINA (free of charge), Docker image of each tool.
8. SMPT: behavior on large colored nets, image version to pin.
9. Dal Zilio's `mcc`: behavior on negative annotations (decide: explicit model rejection rather than a false unfolding).

## 19. AI-assisted implementation protocol — agent guide

This section addresses the coding agent implementing Petrichor. **Given environment, to be verified, never reinstalled**: WSL2 Ubuntu; a GitHub repository populated with a Python template "adaptated to AI coding"; the `gh` client installed and authenticated; Docker and `docker compose` installed. The agent **creates the backlog (issues)** then **works it**; this document is its reference specification.

### 19.0 Rule hierarchy

1. The principle "the AI proposes, the tools dispose" (no verdict ever produced outside engines) — inviolable.
2. The adopted decisions (§12, §18.4) — a contradiction is a bug, even if the code works.
3. The rest of this document.
4. The repository template (workflow, branches, PR size, merge rules, coding conventions, tests, CI) — applied as-is, never copied here nor contradicted.
5. The agent's tastes — last.

Arbitration: on a **generic engineering** point, the template prevails; on a **business** point (verdicts, budget, spec), this document prevails. The document is imported into the repository's `docs/spec/`; **section numbers are never edited** (issues cite them), only sections are added. Divergence observed between code and spec: documentation issue first, code second.

### 19.1 Bootstrapping (before any issue)

```
gh auth status && gh repo view && docker compose version
make setup && make check && make ui-check   # if a frontend is present
```

Everything must be green **before writing the first line**. The repository template already brings the whole generic floor — pinned environments, lint + strict types, tests + coverage, pre-commit, Makefile, conventional commits, CI, PR size, merge rules — and its agent-rules file (`AGENTS.md`, which imports this spec). **The agent reads and applies the template's rules; it does not copy them here and invents none.** This document adds only the Petrichor business layer.

### 19.2 Building the backlog

- **Idempotent population script** (`scripts/create_issues.sh` or a `gh` equivalent): creates labels → milestones → issues; always `--dry-run` first; idempotence on titles (never two identical issues).
- **Milestones = §11 phases** (0–4) + an "engine tooling" milestone (compose, images, drivers).
- **Split**: 1 issue = 1 mergeable PR in one session, testable in isolation. Epics: the 8 services (§4), one per tool adapter (§17.2), static mini-engine (§18), LLM + golden files (§15), frontend (§9), studies (phases 3–4).
- **Mandatory issue body**: context (exact citations of sections, e.g. "Spec: §5, §17.3"), acceptance criteria verifiable by a command or a test, explicit out-of-scope, dependencies (`blocked-by:#N`).
- **Labels**: `area:{api,ui,llm,engine,static,docs,study}`, `kind:{feat,test,chore,spike}`, priority, `blocked-by`.
- No issue without a verifiable acceptance criterion; a `spike` expires (max duration, written conclusion even if negative).

### 19.3 Work loop (one issue = one PR)

The mechanics — branches, commits, PR size, review, merge rules, CI — are the template's, applied **without exception or adaptation**. This section adds only the business guards:

- **Entry ritual**: self-assign (`gh issue edit N --add-assignee @me`) and check that the `blocked-by` are closed before starting.
- **Traceability**: every PR references its issue (`Closes #N`) and cites the spec sections it implements; the evidence (command outputs, test results, UI captures) lives in the PR.
- **Pre-merge human review** for: golden files, convergence/merge (§12.2), arbitrations, anything touching a verdict or a budget.
- **Business prohibitions** (in addition to the template's): "fixing" a verdict test to pass; editing golden files outside a dedicated issue; purging runs or logs (§12.5).

### 19.4 Business rules specific to the project

The generic coding conventions are the template's. Only Petrichor-specific rules live here:

- **Verdict locks**: only the `engines/` package (adapters + mini-engine) may produce a verdict value; a guard test verifies that no other module imports it. The deterministic mock and golden files (§15–16) are the only verdict source in engine-less tests.
- **Engines**: one engine = one `docker compose` service, image built **locally** (GPL licenses: no redistribution), pinned version + digest, healthcheck, non-privileged container, no outbound network beyond the necessary. Known-verdict tests **in the real container** (MCC benchmark oracles, §17.5), marked `@engine`: an engine failure is a CI failure, never a silent skip.
- **Budget & async** (§5, §12.4): every engine command goes through the session ceiling; timeout always defined; `202 + Location`, hash idempotence and session/PAT authentication tested.
- **Mock determinism**: configurable seed, injected clock; two executions of the same session produce an identical journal (test).
- **PNML inputs**: validated at import, never blindly trusted XML — explicit rejection rather than a false unfolding (cf. §18.5).

### 19.5 Wave 1 — phase-0 milestone content

| # | Issue | Spec | Acceptance criterion |
|---|---|---|---|
| 1 | Environment verification + green CI on the template | §19.1 | the bootstrap commands pass on WSL2 |
| 2 | Canonical `petri+json` schema v1.0 + hashing (ids/layout excluded) | §13 | renaming ids does not change the hash (test) |
| 3 | `POST /models` + P/T PNML import, then non-unfolded Symmetric | §13 | Philosophes-3 import, explicit rejection of invalid PNML |
| 4 | Engines compose + `dummy` driver + normalized-output contract | §4, §17 | a dummy run produces verdict + witness + JSON cost |
| 5 | Built-in static mini-engine (invariants, siphons/traps, Tarjan, `AG EF` BFS) | §18.1 | results identical to the reference corpus (14 states, 6 invariants, 1 deadlock) |
| 6 | Async runs: `POST /checks` → 202+Location, session/PAT auth, idempotence | §5 | replaying the same request returns the same run |
| 7 | Run archiving + session budget | §12.4–5 | no run deletable by code; ceiling tested |
| 8 | Deterministic LLM mock + golden files (Philosophes-3 corpus) | §15–16 | two executions produce an identical journal |
| 9 | Milestone: real end to end | §11 | Philosophes-3 imported, `EF DEADLOCK` on a qualified real engine, run readable — same scenario replayed on the mock |

### 19.6 Definition of done (every PR)

The generic definition of done (CI, review, merge, changelog) is the template's. Additional business guards: the issue's acceptance criteria checked and **demonstrated in the PR**; `@engine` tests green on the concerned engines; golden files intact outside a dedicated issue; no run purge, no budget regression.

## 20. Experimental protocol (phases 3–4)

Goal: measure what Petrichor brings **while never giving the AI a decision role**. Every study isolates one piece — the pilot the full chain, A usability, B the LLM, C the deterministic engine, D the tooling — so that no conclusion exceeds what was measured. The hypotheses and thresholds below are **pre-registered** (frozen before the first session; §15's golden files carry the dated trace).

### 20.1 Research questions & thresholds

| Study | Research question | Operational hypothesis (go threshold) |
|---|---|---|
| Pilot (P3) | Does the chain hold on a real model, at what cost? | exportable complete contract; cumulative cost ≤ ceiling; "zero invented verdict" audit (journal vs archive) |
| A (P4) | Does guided elicitation reduce the cost of obtaining a complete contract vs. manual elicitation (paper + CLI)? | median time < baseline; coverage ≥ baseline; SUS ≥ 68 |
| B (P4) | Are the LLM proposals correct and relevant? | reading accuracy ≥ 90%; Fleiss kappa ≥ 0.6 |
| C (P4) | Does the engine detect asymmetrization faults, at what cost? | sensitivity ≥ 0.8 all classes; specificity ≥ 0.95; median cost per detected fault ≤ 50% of the ceiling |
| D (P4) | Is cross-verification reliable and sustainable? | inter-tool concordance ≥ 95%; 100% of adapters qualified on their families (§17.5) |

Explicit role split: C runs on **replays** (does not evaluate the LLM); B evaluates only the LLM; A uses the real LLM live (full chain); D does not evaluate elicitation.

### 20.2 Common materials

- **Reference corpus**: Philosophes-3 with its deliberately false role — the smoke model of the five studies (f1 is already instantiated there by the mockup).
- **C/D corpus**: N = 12 P/T models of the MCC benchmark, distinct families, bounded state space (criterion: complete session replayable under the ceiling), expected verdicts available. The 12 **healthy** nets are the control condition (specificity).
- **Session ceiling**: identical for all conditions (3600 s cumulative tool time, the §12.4 unit) — measured, never exceeded.
- **Frozen grid and catalog**: coverage grid (§14) and formula catalog frozen before the study; any modification = a new study version (v1, v2…), never retro-applied.

### 20.3 Study C — fault injection (the core)

**"Asymmetrization" fault generator** — deterministic service of Transform (certificate + mandatory `element_map`, §7); every fault breaks a functional symmetry without changing the net's structural class:

| Class | Transformation | Reference-case instance |
|---|---|---|
| **f1** — acquisition inversion | permute one agent's resource acquisition order | one left-handed philosopher |
| **f2** — missing release | remove one agent's release arc | a fork never put back |
| **f3** — choice polarization | bias one agent's conflict (weight, inhibitor) | one systematically served philosopher |
| **f4** — asymmetric duplication | duplicate an incomplete agent, without its resource | philosopher without his right fork |

**Automated procedure** (`study-c` script, replayable):
1. For every healthy model m: healthy session (control).
2. For every faulty variant (m, fᵢ, j): complete scripted session — seeding, static triage, MC questions, cross-verification, convergence, synthesis.
3. **Oracle**: no home-made truth — a fault's oracle is the delta of **concordant verdicts between two technologically distinct tools** (§17.4) between m and m_f over the frozen catalog; the mini-engine (exhaustive exploration) arbitrates on bounded-size nets.
4. **Detection**: a fault is detected if the final contract contains at least one clause (i) whose verdict changes between m and m_f — read in the run archive — and (ii) **produced by the chain**, not merely present in the catalog.
5. CSV export + figures; every session archived (§12.5) with canonical hashes (the faulty net has its own hash).

**LLM determinism**: the LLM outputs are executed once (temperature 0, real provider), archived as transcripts, then **replayed** by the mock for all re-runs; 3 additional archived draws bound the LLM variance (reported as dispersion, outside the main metric).

### 20.4 Study A — guided elicitation (human subjects)

- **Subjects**: 6–8 verification/formal-methods engineers, varied expertise. **Design**: within-subject, 2 models (1 unknown to the subject), counterbalanced order; baseline = same task with paper + a CLI model checker.
- **Task**: produce a contract of arbitrated questions covering the frozen grid, up to the stop criterion (full coverage or explicit refusal).
- **Measures**: total time, grid coverage, #arbitrations, #revisions, SUS + NASA-TLX, blocking verbatim (silent observer).
- Written consent, anonymization, right of withdrawal (GDPR).

### 20.5 Study B — LLM proposal quality

- **Material**: stratified sample (≥ 100 items) of real LLM outputs on the corpus: formula readings, convergence clusters, witness readings.
- **Procedure**: 3 experts independently annotate correct/incorrect against a frozen criterion; disagreements arbitrated in session, blind to the scores.
- **Measures**: accuracy per typed usage (§15), Fleiss kappa, schema-rejection rate (JSON validation failures), drift between draws.

### 20.6 Study D — tool-chain robustness

Replay the MCC benchmark: every adapter must reproduce the expected verdicts on its qualified families (qualification §17.5). Measure: concordance of the pairing couples (§17.4) per family; cost (tool time per verdict); rate and typology of discordances; effect of certified reductions (§18) on cost and witnesses (witness replay on the original net).

### 20.7 Analysis

Descriptives + 95% CIs (Wilson for proportions, bootstrap for costs); paired comparisons (McNemar / exact binomial) for healthy vs faulty and A vs baseline; Holm correction if more than one test per RQ; effect sizes reported. **Analysis plan frozen before the first session.**

### 20.8 Threats to validity

- **Internal — circular oracle** (the tools serve as detectors and oracle): mitigated by the distinct technological pairing (§17.4) + mini-engine arbiter.
- **Construct — "detection" depends on the grid**: frozen grid and catalog, pre-registered thresholds.
- **External — biased MCC corpus** (competition models): pilot on a real model + reference corpus; declared fault classes not exhaustive.
- **LLM — variance between draws**: archived replays, bounded dispersion (§20.3).
- **Conclusion — mock vs real**: explicit role split (§20.1), no study concludes beyond what it isolates.

### 20.9 Reproducibility & publication

- Everything is archived: runs (§12.5), LLM transcripts, seeds, engine image digests, study scripts in the repository (`make study-p / study-a / study-b / study-c / study-d`), raw CSV + figure notebooks.
- Goal: **artifact evaluation** (badge) — the package reproduces C and D identically; A and B with anonymized data.
- Targets: tool paper (TACAS / Petri Nets) + empirical results (A–D). Licenses to declare in the protocol: Charlie non-commercial use (§18.5).

### 20.10 Study order & go/no-go

- **P3 pilot**: go if complete contract, cost ≤ ceiling, "zero invented verdict" audit, friction journal (at most k major changes before P4); otherwise phase-2 iteration.
- **P4**: C and D first (automated, iterable without human cost), then B (experts), then A (subjects) — the order protects the human subjects from engine instabilities. Any threshold failure in C/D is handled by a v2 study version, never by silently adjusting thresholds.

---

## 21. Model catalog and import routes (v1.4 — wave 9)

Origin: human finding of 2026-11-20 (wave 9) — import went only through the local file; adopted human decision: import by name from suitable repositories (MCC and mirrors), server-side. Founding session finding: `docs/spikes/2026-11-20-catalogues-mcc.md` (appendix A, inspected sources and machine access routes).

### 21.1 The `ModelCatalog` port (onion architecture, ADR-0002)

- Domain port behind which the infrastructure adapters live: search by name, paginated listing, PNML retrieval of an instance. No business code depends on a concrete source.
- **Sources in versioned configuration** (adding a repository needs no code change); three types, official MCC first:
  1. `metadata` — official repository `pnrepository.lip6.fr` (`models/all/metadata.json`, `models/<Family>/pnml.json`, permanent archives `archive/<Family>-pnml.tar.gz`);
  2. `edition` — official site `mcc.lip6.fr` per edition (`archives/INPUTS-<year>.tar.gz`, one `.tgz` archive per instance);
  3. `static-index` — GitHub Pages mirrors `yanntm.github.io/pnmcc-models-<year>` (`.tgz` per instance, repaired PNML).
- **Background download at startup**: asynchronous task, disk cache bounded by configuration (directory, quota, TTL), sha256 digest per archive, explicit User-Agent. Network failure or unexpected format → explicit degradation ("catalog unavailable"), never a startup crash, no download blocks a request. Out-of-quota instances (e.g. > 100 MB compressed) refused with an explicit error.

### 21.2 REST API (ADR-0016, `openapi.yaml` kept current)

- Paginated catalog listing with **search by name** (instance and family) and **facets**: family, formalism (`PT`/`COL`), edition, source, size (derived bucket); stable sorts. The formalism facet feeds the COL warning (non-unfolded symmetric, §18.3 unchanged) and suggests the `-PT-` twins when they exist.
- **Idempotent import by name**: reuses the content hash of `POST /v1/models` (same model = same id); typed errors: unknown name, unavailable source, invalid PNML after extraction.
- **Provenance persisted** in the canonical model's `annotations` (outside the hash): `catalog`, `source`, `edition`, `name`, `url`, `sha256`.

### 21.3 All import routes

- **Local file**: PNML, or archive (`zip`/`tgz`/`tar.gz`) containing PNML, within the quota.
- **Pasted URL**: PNML or archive; domain allowlist in versioned configuration (default: `pnrepository.lip6.fr`, `mcc.lip6.fr`, `yanntm.github.io`, `raw.githubusercontent.com`), https scheme only, timeout and size quota, rejection of private/local networks (SSRF, ADR-0008).
- **Name from the catalog** (§21.2).
- **"One PNML or candidates" rule** for every archive (local or remote): exactly one PNML → direct import; several → typed response listing the candidates (name, size, digest, detected formalism) then import on explicit choice; zero → typed error. **Never a silent multi-import.**
- **Protected extraction**: zip-slip refused (absolute paths and `..`), refused files listed in the error.

---

## Changelog

- **v1.4 — 2026-11-20**: wave 9 "UI v3 — clarity & catalog" (issues P66–P71), origin: human finding of 2026-11-20. §9: visual redesign of the chrome via a CSS framework adopted by ADR (Tailwind expected), tokenized design foundation, AA contrast, guided stepper, typed messages, strict parity. §21 (new): server-side `ModelCatalog` port, three source types in versioned configuration (official MCC, editions, mirrors), search + facets, idempotent import by name, background download with bounded cache, provenance in `annotations`, and all import routes (file, URL, catalog) with the "one PNML or candidates" rule. Foundation: `docs/spikes/2026-11-20-catalogues-mcc.md`.
- **v1.3 — 2026-11-19**: §9 adopted in v1.3 — React 18+ / strict TypeScript / Vite framework (supersedes P18's vanilla JS), i18n of the UI chrome only, client-side completeness of P34/P37/P38, closing of friction F5 by browser e2e in CI + audit addendum (append-only). Detailed decisions in §9 "v1.3", wave 7 of the backlog (P52–P57, prerequisite of P48).
- **v1.2**: adopted API v2 architecture + Philosophes-3 elicitation mockup as the reference UI specification (document basis).
