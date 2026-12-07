# ADR-0100: Petrichor instance adaptation of the gabarit mechanics

- Status: draft (date-opened: 2026-12-04; acceptance per ADR-0011 - the
  seven-day window, a green implementation and a respected-in-code reviewer
  verdict; the backing issue #1 carries `needs-human` until then)
- Date: 2026-12-04
- Reversal cost: low - the adaptations are seed-time configuration, not
  architecture; reverting is a new seed commit.

## Context

`saucisson-pn/petrichor` is rebuilt from `saucisson-pn/gabarit` at its head
(ADR-0018 wave, 2026-12-04) per `data/reference/rebuild-plan.md`. The pre-ADR-0018
instantiation (vendored `scripts/`, no package pin, a `daily-sync` branch
from the superseded sync model) was deleted and the repository recreated
empty by the human (RB-01); the original `saucisson/petrichor` stays
read-only reference.

## Decision

The instance adaptations, each recorded once here:

1. **Pinned tooling package.** The drivers are the published
   `saucisson-gabarit` package pinned exactly at `0.1.0` in `pyproject.toml`
   and the committed `uv.lock`, invoked only through the `gabarit` CLI with
   make targets as thin sugar. No copy of the drivers, of `tools/gabarit`
   or of the `notify` worked example lives in this repository (ADR-0018).
   Dependabot owns the bumps (ADR-0013).
2. **Environments.** `gates.yaml` declares `environments: [python, react]`:
   the Python API plus the React front (RB-02/RB-03). The `n2-license-node`
   flavor stays disabled until the front's `package-lock.json` lands with
   RB-03 (issue #3).
3. **English-only scope and the bucket-1 reference data.** The
   `english-only` gate scans root Markdown, `docs/**`, `tools/**` and
   `.github` Markdown; its allow-list lives in the pinned package and is
   not instance-editable. The reused bucket-1 data files keep their French
   bytes by living under `data/` (reference corpus, MCC oracles, elicitation
   catalog, LLM golden files, catalog sources), outside the scan scope;
   the French reference documents (spike notes, web-v1 consigne) land under
   `data/reference/` on the same footing. New prose artifacts stay English.
4. **Platform pin pending.** The platform registry
   (`saucisson/platform`) does not exist yet, so `gates.yaml` carries
   `pin: pending` and no `platform-lock.txt` is committed yet; the file and
   the `platform-pin-verify` gate land as the first work item once the
   registry exists (ADR-0010). Authentication (M3) consumes the shared
   auth domain through that pin when it lands.
5. **Branch protection platform constraint.** GitHub refuses
   `required_linear_history` on a repository whose only merge method is the
   merge commit ("cannot enforce linear history without a non-merge
   strategy enabled"), so both protected branches carry it disabled; the
   plan's ADR-0016 restatement ("no linear-history requirement") is what the
   platform permits. Force pushes and deletions are forbidden on `main`
   and `daily`, merge commits are the only merge method, and the `quality
   gate` / `security gates` checks are required (verified by
   `make verify-protection`).
6. **Stores.** Deliberate divergence from the original's file-backed
   stores: the state store and the review-verdict store are contract-first
   with an in-memory implementation, PostgreSQL durable implementation at
   RB-07 (rebuild plan Rule 2).
7. **Deployment pipeline layout.** The deploy script lives in the top-level
   `deploy/` directory (`deploy/deploy.sh`, self-contained, invoked from CI
   over SSH as user `deploy` on the VPS); the top-level entry is declared in
   `allowed-root.txt`. The VPS-side configuration (nginx site, stack layout)
   is owned by the human through `saucisson-pn/infrastructure`.
8. **Product-targeted gates.** The seed `make check` runs the
   template-level gates (english-only, adr-sequence); the product-targeted
   chain (ruff, mypy strict, import-linter, pytest with coverage floor over
   `src/petrichor`, react gates) is retargeted from the first product commit
   (RB-02/RB-03/RB-04) - the original never retargeted its gates off the
   template, and that lesson is an acceptance criterion, not a step.

## Consequences

- The tooling drift ends by construction: this repository runs a named,
  pinned tooling version and updates ride the Dependabot queue.
- The bucket-1 French bytes stay verifiable (outside the English scan
  scope) without weakening the english-only gate for prose artifacts.
- The platform-dependent pieces (pin file, pin gate, OIDC adapter boundary)
  wait on the registry; nothing in this seed pretends otherwise.
