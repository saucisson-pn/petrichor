# Additive hardening erratum for PR #125

- Date: 2027-01-02
- References: the first re-carved review answers for commits 1-6 and the
  human-authorized second re-carve. The obsolete review walk was stopped
  before composition; it produced no merge verdict.
- Corrections: keyword-only domain records; a closed JWT algorithm type;
  runtime-resolvable annotations; named migration columns and DEBUG events;
  divergent-schema rejection; dependency declarations colocated with their
  execution tests; PKCE entropy lengths; canonical signature length/range;
  string-only audience arrays; strict NaN/Infinity rejection; query-safe
  endpoint builders; and WARNING narration for adapter rejections.
- Expected-red evidence: the same seven scratch regressions failed on
  `136f4eaeae01db4e534b6d97a50b0f6027c3e943` (7 failed) and passed on
  `dafb0c8db41d93cd9ad61a79bf66ae08dec66238` (7 passed). They cover
  keyword-only records, PKCE entropy, canonical signature length, NaN
  payloads, existing query strings, divergent schemas, and adapter WARNING
  narration.
- Gate evidence at `dafb0c8db41d93cd9ad61a79bf66ae08dec66238`:
  `make check` passed with 97 passed / 6 skipped, and
  `GABARIT_REVIEW_EXCLUDE=tests/** make probe-merge BASE=origin/daily`
  passed 12/12 commits. The modified suites separately passed 85 tests with
  6 PostgreSQL skips. Final-head CI and review evidence is recorded in the
  pull request body; unexecuted checks are not implied.
- Review-bundle note: the size probe excludes the root `tests/` tree as R8
  requires. The next review walk retains those tests in its bundle because
  the driver's fail-closed anchor-test rule otherwise reports every behavior
  as unpinned without reading the assertions. This changes no test,
  threshold, or size accounting.
- Known limits: local PostgreSQL skips still require CI; live Zitadel remains
  RB-21 scope; legacy NULL-token cleanup and NOT NULL remain a later contract
  migration. At the hardening checkpoint, numbering acceptance was still
  pending; the owner later explicitly accepted 0101 in issue comment
  8297691652, so no numbering escalation remains open.
