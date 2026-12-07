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
| 0101 | OIDC web authentication (re-carried from original ADR-0109) | RB-19 | draft |
| 0102 | React/Vite front (original ADR-0101) | RB-03 | reserved |
| 0103 | Containerization (original ADR-0102) | RB-06 | reserved |
| 0104 | VPS deployment model (original ADR-0103) | RB-08 | reserved |
| 0105 | Tailwind (original ADR-0104) | RB-03 | reserved |
| 0106 | Model catalog port (original ADR-0105) | RB-56 | reserved |
| 0107 | Server-side ingestion (original ADR-0106) | RB-57 | reserved |
| 0108 | Import UI (original ADR-0107) | RB-58 | reserved |
| 0109 | LLM routing (original ADR-0108) | RB-61 | reserved |
| 0110 | Accounts and ownership schema (RB-27) | M5 | reserved |
| 0111 | Versioning, pinning and freeze (RB-31) | M6 | reserved |

Correspondence with the original repository's project ADRs (old to new):
the original project ADRs 0101-0109 re-carry as new 0101-0109 (OIDC, original
ADR-0109, takes 0101 first, then original ADR-0101..0108 as 0102-0109 in
order), keeping the series gap-free from 0100 per the adr-sequence gate; the
original ADR-0100 (source layout) is not re-carried because the gabarit seed
layout replaces it. Later reservations take 0110+. The re-carried content is
updated only where the new naming or a deliberate divergence (PostgreSQL
stores, review protocol, deployment model) requires it.
