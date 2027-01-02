# ADR numbering map

Reserved numbers for the planned decisions of the petrichor rebuild
(`data/reference/rebuild-plan.md`, section 7). A number is claimed here before a
drafting pull request opens; a draft never takes a number reserved for
another decision. The adr-sequence gate (ADR-0011 process, `gabarit
adr-sequence`) runs in CI from the seed. After the reserved range, numbers
are claimed at drafting, next free, recorded in this map before the pull
request opens.

| Number | Decision | Drafted at | Status |
| ------ | -------- | ---------- | ------ |
| 0100 | Instance adaptation of the gabarit mechanics (this seed) | RB-01 | draft |
| 0101 | OIDC web authentication (re-carried from original ADR-0109) | RB-19 | reserved |
| 0102 | React/Vite front (original ADR-0101) | RB-03 | reserved |
| 0103 | Containerization (original ADR-0102) | RB-06 | reserved |
| 0104 | VPS deployment model (original ADR-0103) | RB-08 | reserved |
| 0105 | Tailwind (original ADR-0104) | RB-03 | reserved |
| 0106 | Model catalog port (original ADR-0105) | RB-56 | reserved |
| 0107 | Server-side ingestion (original ADR-0106) | RB-57 | reserved |
| 0108 | Import UI (original ADR-0107) | RB-58 | reserved |
| 0109 | LLM routing (original ADR-0108) | RB-61 | reserved |
| 0110 | OIDC web authentication (original ADR-0109) | RB-19 | released 2027-01-02 (claimed at 0101, see note) |
| 0111 | Accounts and ownership schema (RB-27) | M5 | reserved |
| 0112 | Versioning, pinning and freeze (RB-31) | M6 | reserved |
| 0113 | Source layout (re-carried from original ADR-0100) | M2 | reserved (moved from 0101, see note) |

Correspondence with the original repository's project ADRs (old to new):
original ADR-0100 (Source layout) is reserved at 0113; original ADRs
0101-0108 map to 0102-0109; original ADR-0109 (OIDC web authentication)
is reserved at 0101 under the regularization note below, and 0110 is
released. Content is updated only where the new naming or a deliberate
divergence (PostgreSQL stores, review protocol, deployment model) requires it.

Regularization note (owner decision 2027-01-02, recorded at
https://github.com/saucisson-pn/petrichor/issues/19#issuecomment-8297691652):
the RB-19 draft claimed 0101 while it was reserved for Source layout, and
the branch map had silently renumbered the 0110-0112 reservations. The
adr-sequence gate requires committed decision files contiguous from 0100,
so the OIDC decision stays at 0101 (the only contiguous number); this map
regularizes the claims instead: 0101 is recorded as claimed by OIDC with
owner sign-off, the OIDC reservation at 0110 is released, and the Source
layout reservation moves to 0113. Reservations 0102-0112 are restored to
their original numbers.
