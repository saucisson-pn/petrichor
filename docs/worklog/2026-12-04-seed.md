# Seed: petrichor repository instantiated on the gabarit protocol (RB-01)

- Date: 2026-12-04
- Type: hotfix
- Scope: whole repository seed - constitution documents from the gabarit
  head (ADR-0018 wave), uv environment pinning `saucisson-gabarit` 0.1.0,
  thin-sugar Makefile, gates manifest (python + react environments),
  allowed-root inventory, CODEOWNERS, Dependabot config, seed CI, ADR
  numbering map, draft ADR-0100, rebuild plan, this card
- Motive: rebuild plan RB-01 - the pre-ADR-0018 instantiation (vendored
  `scripts/`, no package pin, `daily-sync` branch) was structurally obsolete
  per ADR-0018; the human deleted the repository and recreated it empty
  (2026-12-04T19:07:51Z), and the seed consumes the published tooling
  package instead of vendoring a driver copy.
- Evidence: `gh repo delete` / `gh repo create` (human act, authorized in
  session); branches `main` and `daily` created at an empty root commit,
  ADR-0016 protections applied and read back (merge commits only, force
  pushes and deletions forbidden, `quality gate` + `security gates`
  required); protocol labels created; milestones M1-M12 and issues
  RB-01..RB-76 (#1-#76) created in plan order; seed branch `feat/1` with
  `gabarit english-only` and `gabarit adr-sequence` green locally.
- Known limits: the product scaffolds (backend, frontend, full CI chain)
  land with RB-02..RB-04; the platform registry pin (`platform-lock.txt`)
  waits on `saucisson/platform` (ADR-0010); GitHub refuses
  `required_linear_history` under a merge-commit-only policy, so both
  branches carry it disabled (recorded in ADR-0100); the required check
  contexts only exist once the CI chain lands with RB-04.
- Alternative: harvesting the deleted repository's branches was rejected by
  the plan (section 1): a vendored driver copy has no update path by
  construction (ADR-0018).
