# Petrichor — Rebuild plan (saucisson-pn)

Ordered rebuild plan for petrichor in a new repository under `saucisson-pn`, written per the saucisson-pn rebuild guidelines. Input: the inventory of `saucisson/petrichor`, branch `daily` (10 milestones, 92 issues, 89 worklog records, ADRs 0100-0109, spec v1.4 `docs/spec/petrichor.md`, 65 test files, product code under `src/petrichor/`). The plan is reviewed by the human before any milestone or issue is created in the new repository.

Protocol source of truth: `saucisson-pn/gabarit` at its head (2026-12-04, ADR-0018 wave) — `AGENTS.md`, `docs/protocol.md`, `docs/rules.md`, `docs/decisions/` — read at head before execution; this plan restates that protocol, never replaces it. The existing `saucisson-pn/petrichor` is a pre-ADR-0018 instantiation (vendored `scripts/`, no `saucisson-gabarit` pin, a `daily-sync` branch from the superseded sync model): the repository is deleted and recreated, per RB-01.

## 1. Mission, scope, authorization limits

Petrichor is a web service for eliciting a semantic profile of Petri net models: import a PNML model, the LLM proposes (never decides), the human arbitrates every card, the built-in static engine and external model checkers (Tapaal/verifypn, ITS-Tools, SMPT) produce cross-verified verdicts, and the session closes as an exportable contract with proof dossiers. Governing principle: no invented verdict.

Scope of the rebuild: everything the deployed product needs, in the skeleton order below. Carried over after the rebuild: the pilot and the studies/publication program (original milestones P3-P4, still open in the original), as the research tail M11-M12.

Authorization limits:

- VPS side (reverse proxy, TLS, DNS on `linard.fr`) and IdP clients (Zitadel on `auth.linard.fr`, per the platform repository) stay with the human. The agent codes against the test IdP and the permanent local-dev bypass.
- Repository deletion and re-creation are human acts: the human deletes the existing `saucisson-pn/petrichor` and creates the empty repository; the agent bootstraps it (RB-01).
- The deploy pipeline SSHes from CI with the repository secret; the agent never runs SSH itself.
- The original repository is read-only reference throughout.

## 2. Inventory classification (reuse charter)

Bucket 1 — data and norms, reused byte for byte (English translation where French):

- `docs/spec/petrichor.md` v1.4: normative product specification, translated to English (the only bucket-1 item whose bytes change, by explicit permission of the guidelines; the translation is faithful, and the auth section's "API key" line is superseded by the M3 ADR, noted in place).
- Elicitation catalog `elicitation_catalog.v1.json` (11 role templates × guidewords), MCC oracle sample `mcc_oracles.json`, Philosophes-3 corpus and fixtures, LLM golden files, `catalog_sources.json` (MCC catalog sources). Data files keep their bytes as-is, comments included.
- Spike conclusions: `docs/spikes/` notes (MCC catalogs, TY, LoLA 2, reviewer reliability) and `docs/consigne-interface-web-v1.md`, imported as reference documents. Spikes are not re-run unless the tooling changed.
- Logo family (rain-on-strata, three variants), integrated as-is.

Bucket 2 — decisions, re-carried: ADRs 0100-0109 (source layout, React/Vite, containerization, VPS, Tailwind, model catalog port, server-side ingestion, import UI, LLM routing, OIDC web) keep their content, renumbered from 0100 in the project series, updated only where the new naming or a deliberate divergence (PostgreSQL stores, review protocol, deployment model) requires it.

Bucket 3 — behavior, rewritten: all product and test code. The original implementation is a behavioral oracle, read for subtleties, never copied. The 65 test files describe the contract to re-derive. Known contract anchors: canonical content hash excluding ids/layout/annotations; Philosophes-3 reference findings (14 states, 27 arcs, 1 deadlock, 6 invariants, 6 orbits, cyclic starvation witness); polling-only asynchronism; `problem+json` typed errors.

Bucket 4 — lessons, folded in (never rebuilt as milestones):

- UI version chain (P18 vanilla, P52-P56 React migration, P66-P68 Tailwind, P76-P81 refonte and fixes): the final shape is built once in M7/M9; the migration issues are evidence of that shape, not steps.
- OIDC transition (PT-1..PT-3, #207, #210): authentication is M3; the `X-API-Key` static credential never exists in the new history.
- LLM real iterations (P72-P75, fix #176): one final-shape pipeline in M9, with the prompts-aligned-to-schemas lesson as an acceptance criterion.
- Review tooling wave (P58-P63): owned by gabarit now; folded here as standing criteria (machine artifacts out of the review diff) and never re-implemented.
- Worklog v2 (P51), sync-daily incident (#74), release-please and renovate: gabarit mechanics (ADR-0022, ADR-0009 no-releases, ADR-0013 Dependabot).
- Deployment milestones P64-P65: superseded by Rule 3 (daily-only continuous deployment from the platform milestone).
- Pilot-audit friction F5 (UI unobserved in CI): folded as an acceptance criterion — the browser e2e suite is in CI from the start (M7), behind the `@ui` marker with prebuilt images and adapted timeouts; a slow run is a slow verdict, never a watchdog error.
- The original pyproject stayed in template configuration ("notify") while the product lived in `src/petrichor`: folded as an M1/M2 acceptance criterion — product-targeted gates from the first product commit.
- Pilot v1 materials (`docs/studies/pilote/`) are reference data for M11, a comparison yardstick, not a replay script.

## 3. Original milestones → disposition

| Original milestone | Disposition |
|---|---|
| P0 — socle | Absorbed by M1-M2 (platform, core) and M4-M5 (server, ownership) |
| P1 — MVP élicitation | M7 (workshop), on the finished M3-M5 mechanisms |
| Outillage — moteurs & transformations | M8 (verification chain) |
| P2 — chaîne MC | M8-M9 (chain API + chain UI) |
| P3 — pilote | M11 (research tail) |
| P4 — études & publication | M12 (research tail) |
| UI v2 — refonte frontend | Folded (Rule 2: final UI built once) |
| Outillage — fiabilité de la revue | Gabarit; folded as standing criteria |
| UI v3 — clarté & catalogue | Folded (final shape) + M9 catalog/ingestion issues |
| Web v1 — zones publiques & OIDC (milestone #12) | M3 (authentication) + M9 (public zones, preferences) |

## 4. Vocabulary mapping (Rule 5)

One name per concept, standard English, everywhere (UI, glossary, docs, codes). Reused data files keep their bytes; their French labels are mapped at the boundary.

| Original (French) | Rebuild (English) |
|---|---|
| Gérer (service) | Manage |
| Comprendre | Understand |
| Analyser | Analyze |
| Transformer | Transform |
| Proposer | Propose |
| Trancher | Verify (sole verdict emitter) |
| Expliquer | Explain |
| Arbitrer | Arbitrate |
| Amorçage (UI zone) | Seeding |
| Questions statiques (zone) | Static questions |
| Vérifications MC (zone) | Model checking |
| Synthèse (zone) | Synthesis |
| mini-moteur | built-in static engine |
| fil rouge | reference corpus |
| témoin | witness |
| contre-vérification croisée | cross-verification |
| clause controversée | disputed clause |
| concordance | concordance |
| convergence (fusion) | convergence (merge) |
| grille de couverture / re-semmage | coverage grid / re-seeding |
| mots-guides | guidewords |
| triage statique / MC / dégradé | triage: static / model-checking / degraded |
| carte de question | question card |
| volet (never/always/hypo) | contract section: never / always / hypothesis |
| arbitrages « Impossible / C'est normal / Vérifier d'abord » | impossible / expected / verify-first |
| encart « ce qu'elle ne dit pas » | does-not-say caveat |
| dossiers de preuve | proof dossiers |
| journal (d'arbitrage) | decision log |
| hachage de contenu | content hash |
| lignage | lineage |
| équité faible/forte | weak/strong fairness |
| dépliage Symmetric | Symmetric unfolding |
| fautes d'asymétrisation | asymmetrization faults |
| pré-enregistrement | pre-registration |
| statut « vérifiée par n outils » | verified-by-n-tools |

Run states (queued/running/done/failed), clause statuses (proved/refuted/hypothesis), question statuses (open/answered/covered) and problem codes (`problem+json`, RFC 7807) are already English and stay. All new UI strings land through the i18n gate with stable English message codes.

## 5. Standing acceptance criteria (never restated per issue)

The verification chain is green on the PR head; all new strings land through the i18n gate in every locale; every displayed quantity is measured, never hardcoded; docs touched by the change stay truthful; every merged PR carries its proposed daily tests; the issue closes only when its own acceptance criteria pass. Every milestone that introduces server-side state adds its store types and migrations to the M1 store contract. Machine artifacts (run archives, golden files, audit outputs) never enter the review diff. Protocol-level, restated here once: every pull request opens with its worklog card committed on the branch as its own `worklog: PR #<N>` commit, never edited after the review starts; no pushed red commit is ever repaired — new branch, new pull request, supersession by comment then close; one shell command per invocation, never chained steps whose failure the chain would mask; `make probe-merge` proves every commit green before the branch is pushed; a pull request touching a CODEOWNERS-reserved path carries `needs-human`; merges into `daily` are one fast-forward push of the reviewed head, same SHAs, nothing rewritten (ADR-0016); the human merges `daily` into `main` only after the `sync-main` coverage record passes.

## 6. Working method (gabarit protocol at head, restated)

The package `saucisson-gabarit` (PyPI, v0.1.0 at plan time) is the only source of the working protocol's mechanics; the `gabarit` CLI is the single invocation surface and every make target is thin sugar. The instance pins the exact version in its committed lockfile; Dependabot owns the bumps (ADR-0013); an instance never carries a copy of the drivers (ADR-0018). The loop, restated from the gabarit head:

- Morning: the human sets the directive (never edited by agents) and tags the restore point (`make day-start`); the triage gate admits an issue only with acceptance criteria, an assignable branch name, and every `Depends on: #N` line naming a closed item — otherwise `blocked`, naming the dependency.
- Work: one issue at a time, branch `feat/<issue>` or `fix/<issue>` from `daily`, pull requests under ~500 changed lines, one idea per commit, `make probe-merge` proving each commit green before the push, rebase on `daily` before opening.
- Review and merge: wait actively with `gh pr checks <N> --watch --fail-fast`, then `make review PR=N` (one isolated reviewer session per commit plus the composition pass; exit 0 clean, 1 findings to address, 2 protocol failure — never retry blindly, 3 preconditions unmet — not a verdict, not an attempt), then `make merge-pr PR=N`: one fast-forward push of the reviewed head onto `daily`, the driver deletes the branch; then the session is cleared.
- Never: merge by hand or into `main`, write GitHub outside `gh`, rewrite `daily` or force-push anything, repair a pushed red commit, weaken a test, rule or threshold to pass it, work an unclaimed item, touch a constitutional file without an approved escalation.
- Budgets and blocking: 3 attempts per issue across the whole loop, then `blocked` + `needs-human` with the structured question; answered `needs-human` issues take priority over new work; an urgent escalation stops all merges; the incident protocol is revert first, debug second.
- The night loop and the attended day loop run the same contract, one fresh session per item, claim first (`night-claimed`); the open Dependabot pull requests belong to the day's worklist, oldest first — never the night.
- End of day: freeze merges, `make smoke-test`, `make audit-cards`, `make verify-protection`, `make sync-main PR=N` (the coverage record over `main..daily`), then the human tests and merges `daily` into `main`; mutation testing runs on `daily` at EOD and surviving mutants become issues.
- ADRs: drafted inside the pull request, numbered from 0100, merging in `draft` status behind a flag, default off; acceptance is the separate driver step of ADR-0011 (seven-day window, no material change, green implementation, respected-in-code reviewer verdict); the `adr-sequence` gate enforces the numbering, `english-only` the all-English rule.
- This project's addition (RB-09), layered on the package machinery, never replacing it: every merged pull request carries its proposed daily tests; their verdicts live in the durable store and on the review panel (M3), and gate the human's `daily`→`main` merges.

## 7. Milestones and issues

### M1 · Platform and tooling

Done: repository from gabarit, verification chain in CI, both stores, containers, daily deployment live on `petrichor.linard.fr`, review protocol recorded, shell and brand in place.

- **RB-01 · Delete and recreate the repository; consume `saucisson-gabarit`** — the human deletes the existing `saucisson-pn/petrichor` (a pre-ADR-0018 instantiation: vendored `scripts/`, no package pin, a `daily-sync` branch from the superseded sync model) and creates the empty repository; the agent instantiates it from the gabarit head: constitution docs, `gates.yaml` (python and react environments), `allowed-root.txt`, `license-allowlist.txt`, `platform-lock.txt`, CODEOWNERS, protocol labels (`make labels`), Dependabot, branch protections per ADR-0016 verified by `make verify-protection` (merge commits the only merge method, rebase and squash disabled repository-wide, force pushes forbidden on both branches, quality and security checks required, no linear-history requirement). The tooling is the pinned package: `saucisson-gabarit` at an exact version in `pyproject.toml` and the committed lockfile, invoked only through the `gabarit` CLI with make targets as thin sugar; no copied drivers; Dependabot owns the bumps (ADR-0018/ADR-0013). The `english-only` gate runs with documented exclusions for the bucket-1 reference data, which keeps its French bytes. No change to gabarit itself: divergences are escalated, never patched locally; one ADR documents the instance-specific adaptations.
- **RB-02 · Backend scaffold** — `src/petrichor` package, onion layers enforced by import-linter from the first commit, mypy strict and ruff targeted at the product (the original never retargeted its gates off the template: not repeated).
- **RB-03 · Frontend scaffold and i18n plumbing** — React 18, TypeScript strict, Vite, Tailwind pinned; build served by the API under `/ui/` with no URL gap; English default, French locale, extraction and completeness gate, stable message codes.
- **RB-04 · Verification chain and CI** — `make check` (english-only, adr-sequence, lint, typecheck, imports, test with coverage floor) plus the security gate (gitleaks over history), the `allowed-root.txt` root-inventory check, the license gate on `license-allowlist.txt`, and the platform pin verification on `platform-lock.txt` (ADR-0012/ADR-0010); one CI verify job replaying the local chain; a deliberately broken build must go red. A disabled gate requires an ADR reference carried in `gates.yaml`.
- **RB-05 · Store contract** — state-store contract with the in-memory implementation and the migrations framework; review-verdict store types included. Deliberate divergence from the original's file-backed stores, per Rule 2.
- **RB-06 · Packaging and local deployment** — API and frontend containers, compose with PostgreSQL, local dev verified end to end, truthful deployment doc.
- **RB-07 · PostgreSQL store implementation** — the durable implementation plus the contract harness run against both stores.
- **RB-08 · Daily deployment pipeline** — every green `daily` build deploys to `petrichor.linard.fr`; no staging, no `main` deployment; SSH key in openssh format, canary connection check (a libcrypto rejection of the secret is the known pitfall).
- **RB-09 · Daily review protocol: records and loop** — a project-specific layer on top of the package machinery (the review, merge and sync drivers stay the package's, unmodified): PR template "proposed daily tests" section, verdicts recorded through the durable store, agent-readable feedback, refusal asks for a reason and opens a correction issue before the next `daily`→`main` merge (panel UI lands in M3).
- **RB-10 · Shell, theme and brand** — error boundary, toasts, loading states, dark mode, petrichor logo family, 404, accessibility of the shell.

### M2 · Core

Done: the domain kernel with its English normative specification, the reused corpus in place, the executable specification harness closing over it, the core gates measured. M2 and M3 are independent and can proceed in parallel.

- **RB-11 · Normative specification in English** — faithful translation of spec v1.4 as the normative product spec (auth line superseded by the M3 ADR, noted in place); import of reference docs (React mockup, web-v1 consigne, spike notes, logos).
- **RB-12 · Canonical model and content hash** — `petri+json` v1.0 schema, strict validation, canonical serialization, round-trip, hash excluding ids, layout and annotations. This hash is the idempotence pillar of models, runs and studies; any regression is blocking.
- **RB-13 · Reused data corpus** — bucket-1 files land with provenance: reference corpus (Philosophes-3), MCC oracle sample, elicitation catalog v1, LLM golden files, catalog sources.
- **RB-14 · Built-in static engine** — place invariants, conservation, siphons/traps, structural bounds, Tarjan SCC, `AG EF` BFS, deadlock detection; explicit rejection of nets beyond capacity.
- **RB-15 · Executable specification harness** — the spec is the judge, over the reference corpus and dedicated cases; reference findings must be reproduced (14 states, 27 arcs, 1 deadlock, 6 invariants, 6 orbits, cyclic starvation witness).
- **RB-16 · Domain model** — questions, triage, verdicts, witnesses, runs, clauses, contract records (pure domain, no I/O); English verdict and status codes from day one.
- **RB-17 · Domain guards** — executable invariants: only the engine layer produces verdict values; degradation always explicit; anti-polymorphism (out-of-family pattern → 422); typed `problem+json` errors.
- **RB-18 · Core gates** — coverage on the pure layers, measured mutation baseline, static-engine benchmarks.

### M3 · Authentication

Done: real OIDC authentication on the deployed daily, every route protected, the review panel live.

- **RB-19 · OIDC client stack** — discovery, JWKS, local RS256 validation with the stdlib, Authorization Code + PKCE, server-side sessions, RP-initiated logout; the authentication ADR (re-carried from original ADR-0109) is drafted at milestone start. The platform is consumed through `platform-lock.txt` (ADR-0010): the shared auth domain is pinned at the platform registry commit, and only adapter-boundary edits are admissible while a registry decision is pending.
- **RB-20 · Credentials middleware** — accepts the session cookie, a Bearer JWT, a Bearer personal access token (introspection); the local-dev bypass is permanent and guarded against production; no API is ever born unprotected, no static credential ever exists.
- **RB-21 · Login UI and auth harnesses** — coded against the test IdP; the human creates the Zitadel clients out of band.
- **RB-22 · Review panel UI** — behind authentication: pending proposed daily tests, accept and refuse with reason, durable verdicts through the store, readable by the agent.

### M4 · Server

Done: the read API born protected and durable, hardened, rate-limited, harness-covered.

- **RB-23 · Read API on durable stores** — model reads (`petri+json` canonical, PNML re-export, lineage), owner-scoped session, contract and decision-log reads; content negotiation with versioned media types; `openapi.yaml` kept current.
- **RB-24 · Hardening by design** — HEAD, SPA fallback, MIME table, cache headers, security headers defined exactly once, SEO metadata, no hardcoded endpoint URL.
- **RB-25 · Rate limiting** — through the store contract.
- **RB-26 · HTTP integration harness.**

### M5 · Users and ownership

Done: the write API in its final shape, ownership at the door and at the protocol level.

- **RB-27 · Accounts ADR and store schema** — users, ownership columns, migration; no access-code mechanism (the original's `X-API-Key` is not reborn under any name).
- **RB-28 · Write API born with ownership** — `POST /v1/models` (PNML import, P/T canonical, Symmetric stored unfolded, hash idempotence), `POST /v1/sessions` (budget allocated), per-user scoping of every write and read.
- **RB-29 · Arbitration writes and decision log** — append-only, revisable (a revision is a new decision, the old one stays), final error shape from birth.
- **RB-30 · Ownership of domain artifacts** — models, sessions, contracts, runs: visibility and sharing decided and documented; workshop authenticated-only (deliberate adaptation: no anonymous write flow to preserve).

### M6 · Versioning and pre-registration

Done: the versioned artifacts of the domain have their versioning, pinning and freeze mechanisms, once.

- **RB-31 · Versioning ADR** — schema version, contract and profile versions, artifact freeze mechanism; run archives immutable by construction.
- **RB-32 · Pinning registry** — engine image pins with digests, qualification records, LLM routing pins; filled by M8/M9, defined here.
- **RB-33 · Pre-registration freeze** — frozen study grids as versioned config; golden files carry dated pre-registration stamps (a study-c requirement, designed in, not retrofitted).
- **RB-34 · Re-pin harness and drift rules** — re-pinning, drift and diamond rules at assembly, with benchmarks.

### M7 · Feature line 1 — Elicitation workshop

Done: a full elicitation session works on the deployed daily without any model-checking run, with the UI in its final shape and the e2e suite in CI.

- **RB-35 · LLM proposal pipeline and offline harness** — the four typed usages (roles, readings, clusters, narrations), schema-validated outputs, bounded re-ask then explicit degradation; the injected-model harness is permanent (test and study replay), not temporary; no LLM output ever contains a verdict (guard).
- **RB-36 · Understand: semantic profile** — role proposal with confidences and proofs, in-situ human corrections traced as human answers, symmetry smells surfaced as elicitation questions.
- **RB-37 · Coverage grid and re-seeding** — coverage groups derived from the profile, one sub-role per group, uncovered groups exposed as re-seeding targets; nothing applied without human arbitration.
- **RB-38 · Propose: question generation** — 11 role templates × guidewords from the reused catalog, triage with justification, risk × cost ordering, coverage holes first, non-vacuity attached, stable question ids, 422 anti-polymorphism; human proposition loop (natural language → clarification chips → MCC formula).
- **RB-39 · Arbitrate: cards, clauses, contract** — decisions impossible / expected / verify-first, clauses (never / always / hypothesis), revisability with the full decision log, the three-section contract, Markdown export replayable from session state.
- **RB-40 · Static questions** — resolved by the built-in engine without a checking run, `technique: static`, non-vacuity chips, explicit degraded state displayed.
- **RB-41 · Workshop UI in final shape** — the four zones (Seeding, Static questions, Model checking, Synthesis) built once: guided stepper with disabled-and-explained steps, structured header (connection, session, language), typed messages, server errors displayed verbatim, active waiting during LLM calls, verdict pictograms, permanent model view with in-situ annotations and coverage graying, dark mode, WCAG AA, complete i18n.
- **RB-42 · Elicitation e2e suite in CI** — scripted full session on the offline harness and static engine; two runs produce identical journals (determinism); browser e2e behind the `@ui` marker, prebuilt images, adapted timeouts.

### M8 · Feature line 2 — Verification chain

Done: real cross-verified verdicts on small nets, budgeted, archived, with witnesses.

- **RB-43 · Engine service contract and reference fixture** — driver contract (formal question in → verdict, witness, cost, technique out), compose service rules (local pinned image, digest, healthcheck, timeout, non-privileged); the dummy engine is the permanent conformance fixture of the contract, never a placeholder for a real adapter.
- **RB-44 · verifypn adapter (Tapaal)** — complete: reachability, deadlock, CTL, LTL, witnesses normalized (cyclicity, back-edge); GPL: local build, no redistribution.
- **RB-45 · ITS-Tools adapter** — all families, LTL stutter documented; embedded LTSmin and Spot documented in the adapter sheet (pairing impact).
- **RB-46 · Qualification by MCC oracles** — `@engine` suite replaying expected verdicts per (adapter, family) from the reused oracle sample; qualification status stored and consumed by the orchestrator; guard: no clause rests on a single unqualified adapter; an engine failure is a CI failure, never a skip.
- **RB-47 · Verify: five check families** — reachability, safety (complement plus counter-variant as two independent checks), liveness (with fairness parameter), recovery, deadlock; per-tool formula translation; no silent LTL rewriting; 422 per family × tool.
- **RB-48 · Cross-verification pairing** — versioned pairing matrix (default Tapaal × ITS-Tools, SMPT as third differential), two runs per clause, concordance computed, discordance → arbitration run → disputed status; no code path yields a single verdict on discordance (guard).
- **RB-49 · Async runs, budget, archives** — 202 + Location polling, run states, idempotence by (content hash, formula, tool versions), session budget of measured tool time, 409 with consumed budget, append-only run archive artifacts (immutable files, never deleted).
- **RB-50 · Witnesses** — normalized for all tools, step-by-step reader, LLM narration labeled and never verdict-bearing (guard over the corpus), shared witnesses stored once.
- **RB-51 · Explain: readings and clusters** — inverse reading plus the does-not-say caveat, witness clustering into Model-versus-Specification root causes with remediation.
- **RB-52 · Fairness** — weak/strong parameter where tools support it (the original's LoLA 2 spike conclusion is the design input; re-verify only if the tooling changed), runs labeled `semantics: tool-specific`, liveness clause linked to its repair run; unsupported → explicit degradation, never masked.
- **RB-53 · Transform: reductions and unfolding** — certified Token Elimination with mandatory `element_map` and witness replay on the original net; uncertified reductions refused; ITS-Tools static-first reducer (opt-in on large nets, same clause states as triage); Symmetric unfolding cross-checked against the MCC unfolded P/T oracle on ≥ 5 models; negative arc annotations rejected.

### M9 · Feature line 3 — Chain UI, catalog, public zones, real LLM

Done: the deployed site is the full product: chain visible, catalog importable, public zones live, personal AI token, real LLM.

- **RB-54 · Convergence** — detected at generation, merged by Arbitrate only (covered question never re-solicited), revisions propagate to covered questions, full history kept.
- **RB-55 · Chain UI** — per-tool verdicts (verdict, technique, cost, version), verified-by-n-tools vs disputed with both camps, budget displayed continuously, witness step reader, formula editing with inverse re-reading through the standard chain, proof dossiers clickable in the synthesis, disputed clauses rendered without smoothing.
- **RB-56 · Model catalog port** — `ModelCatalog` behind the onion; versioned sources (official LIP6 repository, per-edition archives, repaired mirrors), paginated search with facets (family, PT/COL, edition, source, size), import by name idempotent by content hash, background download with bounded disk cache and sha256, explicit catalog-unavailable degradation.
- **RB-57 · Server-side ingestion** — archives (zip/tar/gz) within quota, protected extraction (zip-slip refusal), URL import with domain allowlist, https only, SSRF refusal of private networks, the one-PNML-or-candidates rule with explicit choice; never a silent multi-import (guard).
- **RB-58 · Seeding UI** — search and facets, three import routes (catalog by name, local file or archive, pasted URL), candidates wizard, COL warning with `-PT-` twin suggestion, provenance shown, server errors verbatim, `@ui` e2e extended.
- **RB-59 · Landing and Discover zones** — public landing page and public discovery of non-arbitrated content; everything touching sessions and arbitrations stays behind authentication.
- **RB-60 · Preferences and personal AI token** — the personal Mistral API token is entered in preferences, stored client-side only, sent per request in a dedicated header; never a server-side AI key in production.
- **RB-61 · Real LLM pipeline, final shape** — one document per call, canonical digest of the net, routing by typed usage with pinned versions (M6 registry), prompts aligned with the Pydantic schemas, LLM cost displayed apart from the tool budget; offline harness unchanged as the test and study replay path. Judgment call, documented: no SSE streaming — outputs are short, typed and schema-validated, and journal determinism rules; active waiting instead.
- **RB-62 · Chain e2e suite in CI** — the full journey on real engines on small nets, budget measured, `@engine` suite green, mock-versus-real comparison documented.

### M10 · Closeout

- **RB-63 · Cross review of the deployed daily** — replicating the original's review method (human session review of the deployed site, as its wave-9 constat and friction audits did); findings opened as correction issues and worked.
- **RB-64 · Closeout** — measured quantities, glossary coverage, truthful README and deployment docs, clean changelog.
- **RB-65 · Merge dossier** — everything the human needs to merge `daily` into `main` with all review-panel verdicts accepted; the merge itself is the human's act.

### Research tail (outside the rebuild skeleton, carried from the original's open milestones)

M11 · Pilot (original P3, issues #40-42, spec §20): **RB-66** preparation (real model, frozen grid, pre-registration, go/no-go thresholds, 3600 s tool-time ceiling); **RB-67** execution (full session to the stop criterion, cumulative cost measured, everything archived with hashes); **RB-68** audit (zero-invented-verdict audit crossing the session log with the run archive, categorized friction journal, written go/no-go).

M12 · Studies and publication (original P4, issues #43-50, open in the original, bodies reused without delta): **RB-69** asymmetrization fault generator f1-f4 with certificates (deterministic, seeded); **RB-70** study-d MCC benchmark replay and chain robustness; **RB-71** study-c fault injection with the concordance oracle over 12 healthy models; **RB-72** LLM replays and variance bounding (temperature 0, executed once, mock replay, three extra draws annexed); **RB-73** study-b expert evaluation of LLM proposals (≥ 100 stratified items, 3 experts, Fleiss kappa); **RB-74** study-a guided versus manual elicitation with human subjects (6-8 engineers, within-subject, counterbalanced, GDPR); **RB-75** analysis, figures and the artifact-evaluation package (thresholds confronted without post-hoc adjustment); **RB-76** publication skeleton (Petri Nets 2027 regular paper, the arbitrated semantic profile; academic anchor E. Paviot-Adet per the current program).

## 8. Recommended order

M1 strictly first (RB-01 → RB-04, then RB-05/RB-06/RB-08, RB-09/RB-10 in parallel; RB-07 after RB-05). M2 and M3 in parallel from M1's completion; within M2, RB-11 and RB-13 before everything else, RB-15 after RB-13 and RB-14. M4 after M3; M5 after M4; M6 after M5 (can overlap with M7's start). Feature line: M7 (RB-35 needs RB-13's golden corpus and RB-16), then M8 (adapters RB-44/RB-45 and qualification RB-46 can start once RB-43 lands, in parallel with M7), then M9 (RB-54/RB-55 need M8's API and M7's UI; RB-56-RB-58 only need M5; RB-59-RB-61 need M3 and RB-35). M10 last, after M9. M11 after M10 plus RB-53 (its grids freeze through M6); M12 after M11, with study-d before study-b and study-a. Every issue is one PR of the daily protocol; three attempts then `blocked` + `needs-human`.

## 9. Definition of done

The verification chain is green end to end; the e2e suites (workshop, chain, browser) are green; every green `daily` build has been deployed continuously to `petrichor.linard.fr` since M1, durable from the first build, with real IdP authentication from M3; every `daily`→`main` merge went through the `sync-main` coverage record (every commit covered by a posted review walk or its worklog card) with its proposed daily tests accepted on the review panel; no static credential and no stubbed route ever existed; the headline capability works on the deployed site (import Philosophes-3, arbitrate a session, cross-verified deadlock verdict with witness and cost); the cross review has been run and its findings fixed; and the doctrine is clean: worklog cards per PR, ADRs up to date and each accepted through the seven-day window of ADR-0011, truthful docs, measured quantities throughout, the tooling pinned at a named `saucisson-gabarit` version. The pilot and the studies (M11-M12) are the research program that follows, on the rebuilt chain.
