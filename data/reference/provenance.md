# Provenance of the bucket-1 data corpus (RB-13)

Every file in this table was relayed byte-identical from the read-only
original repository `saucisson/petrichor` (commit 9baf4423c88a32d8d57ec5146aabd244e55f0f3c)
into this repository: fetched through the GitHub contents API and
re-pushed with no transformation. The git blob SHA is content-addressed:
an identical SHA on both sides is the byte-identity proof. Character
counts are the lengths of the relayed text content.

| Rebuilt path | Original path | Chars | Git blob SHA |
| --- | --- | --- | --- |
| `data/reference/corpus/philosophes3.pnml` | `tests/fixtures/philosophes3.pnml` | 3819 | c42d62eb4d8a5226977c4fd551cc4dac7b0826a9 |
| `data/reference/corpus/philosophes3-maquette.pnml` | `tests/fixtures/philosophes3-maquette.pnml` | 4950 | 5c13c131d939f00a052d2acd00ee26458cf2cdbc |
| `data/reference/corpus/philosophes3-symmetric.pnml` | `tests/fixtures/philosophes3-symmetric.pnml` | 4159 | 3f1d0dd21c9ac74cec5c78a4a5cffcaf3ab35f36 |
| `data/reference/oracles/mcc_oracles.json` | `tests/mcc_oracles.json` | 5349 | 3dbe5fe1d07850d891e1a999b763cd8f05f9a290 |
| `data/reference/catalog/elicitation_catalog.v1.json` | `src/petrichor/elicitation_catalog.v1.json` | 3988 | 1166a254220c819542b45bc649d250040e25405a |
| `data/reference/catalog/catalog_sources.json` | `src/petrichor/catalog_sources.json` | 2846 | e00c0156039867e94296aa24f0ed11bde2ead455 |
| `data/reference/llm-golden/preregistration.json` | `src/petrichor/llm/golden/preregistration.json` | 847 | 4d400128ae05aa7b58a9240848d6c78f07e5bd99 |
| `data/reference/llm-golden/sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316/cluster.json` | `src/petrichor/llm/golden/sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316/cluster.json` | 483 | a3487b19dc1466e31e3754670e7e1b9ab7f91000 |
| `data/reference/llm-golden/sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316/narration.json` | `src/petrichor/llm/golden/sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316/narration.json` | 1351 | 830283235f589d701bbd9c171184adeea0e55b70 |
| `data/reference/llm-golden/sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316/reading.json` | `src/petrichor/llm/golden/sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316/reading.json` | 3635 | fd3ecd13f40b1ac8c0d69c40da0865137332fd2a |
| `data/reference/llm-golden/sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316/semantic-profile.json` | `src/petrichor/llm/golden/sha256:48fb522c37d91504f4dc22ead01e8be6269eed234d62ab6b562a0fc38f9fb316/semantic-profile.json` | 1497 | d8edbac7f72d5f7a2a0c09d297317073eb724ef7 |

Transfer method: single fetch-then-push per file, content never edited
between the two ends. The bucket-1 reuse charter (rebuild plan §2)
applies: data files keep their bytes as-is, comments included; French
bytes are allowed here because `data/**` is outside the English-only
gate's scan (ADR-0100 item 3).
