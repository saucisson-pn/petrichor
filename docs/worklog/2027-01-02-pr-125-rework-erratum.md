# Additive rework erratum for the PR #125 worklog record

- Date: 2027-01-02
- References: the reviewer report on PR #125 at head `e13a660` (45 standing
  findings, 35 superseded at head) and the human-authorized rework session.
- Record correction: the earlier errata's iteration/probe counts are not
  evidence for this rework. The reviewed head had 32 commits; this session
  re-carves that diary instead of adding fixes to faulted commit slots. The
  original PR #125 card remains unedited. The inherited PR #108 card and the
  superseded errata are not part of the re-carved PR #125 diff.
- Defect causality correction: an empty JWK `n` would make three-argument
  `pow` raise `ValueError` for a zero modulus; an empty `e` means exponent
  zero and returns 1 rather than raising `ZeroDivisionError`. The guard now
  raises `InvalidTokenError` for both before exponentiation. Any earlier
  `ZeroDivisionError` wording is corrected by this note.
- Evidence on the reworked tree before history reconstruction:
  - the same seven scratch regression tests failed on `e13a660` (7 failed)
    and passed on the corrected tree (7 passed): strict base64url, required
    `iat`, CSRF entropy length, secret-free `repr`, mixed JWKS, discovery
    problem+json mapping, and CSRF migration row preservation;
  - the seven modified suites collected 81 tests: 75 passed, 6 skipped;
  - `make check` passed: english-only, adr-sequence, Ruff, format check,
    mypy strict over 37 files, import-linter, and pytest 87 passed / 6 skipped;
  - `docs/api/auth.openapi.yaml` parsed successfully and names exactly the
    four auth paths, with POST as the only logout method.
- Exact-head evidence: the pull request body records the final re-carved head
  and the final `make check` / `make probe-merge` results; unexecuted checks
  are marked `not run`, never implied.
- Known limits: the six local skips are the PostgreSQL-parametrized contract
  cases and require CI; the live Zitadel flow remains RB-21 scope. Legacy
  NULL-token sessions are preserved but rejected at read time; their physical
  cleanup and the NOT NULL contraction belong to a later migration after all
  writers use the token-bearing shape.
- Alternative: deleting every legacy session during migration 0003 was
  rejected because it destroys data and violates expand/contract (F4). Adding
  fix commits on top of the faulted walk was rejected because the incremental
  review would stop at the same slots again (ADR-0021/ADR-0025).
