"""Canonical model and content-hash tests (RB-12, spec §13).

Acceptance criteria pinned directly: deterministic serialization with a
lossless round-trip, hash invariance under id/layout/annotation/metadata
changes, hash sensitivity to structure and initial marking, strict
rejection of invalid input, and the DEBUG narration contract. The sample
hash is pinned literally: it is the idempotence pillar of models, runs
and studies (issue #12), so any drift is a blocking regression.

The randomized property tests of the original corpus are replaced by a
deterministic enumeration of small nets: no new dependency may be added
(pyproject is CODEOWNERS-reserved), and a fixed corpus is reproducible
run for run.
"""

import json
import re
from typing import TYPE_CHECKING, cast

import pytest
from structlog.testing import capture_logs

from petrichor.models.petri_canonical import (
    CanonicalModel,
    ContentHash,
    ElementId,
    InvalidCanonicalModelError,
    UnknownElementError,
    build_canonical_model,
    compute_content_hash,
    parse_canonical_json,
    serialize_model,
    validate_canonical_model,
    with_element_annotation,
)

if TYPE_CHECKING:
    from collections.abc import Callable

CONTENT_HASH_REGEX = re.compile(r"sha256:[0-9a-f]{64}")
PINNED_SAMPLE_CONTENT_HASH = (
    "sha256:28da3bc49ddb993592319e2e3531847901f985e632ca2887ed7bece3dd45bc9f"
)


def sample_payload() -> dict[str, object]:
    """A two-place, one-transition net with two arcs, as a raw JSON document."""
    return {
        "id": "mdl_8f3ac1",
        "formalism": "pt",
        "places": [
            {
                "id": "pl_011",
                "name": "think_1",
                "initial_marking": 1,
                "layout": {"x": 320, "y": 78},
                "annotations": {"role_hint": "automaton-state"},
            },
            {
                "id": "pl_012",
                "name": "eat_1",
                "initial_marking": 0,
                "layout": {"x": 400, "y": 200},
                "annotations": {},
            },
        ],
        "transitions": [
            {
                "id": "tr_004",
                "name": "takeL_1",
                "layout": {"x": 254, "y": 102},
                "annotations": {"silent": False},
            }
        ],
        "arcs": [
            {
                "id": "ar_031",
                "source": "pl_011",
                "target": "tr_004",
                "weight": 1,
                "annotations": {},
            },
            {
                "id": "ar_032",
                "source": "tr_004",
                "target": "pl_012",
                "weight": 1,
                "annotations": {},
            },
        ],
        "metadata": {"source": "pnml", "imported_at": "2026-11-02T12:00:00Z"},
    }


def elements_of(*, payload: dict[str, object], section: str) -> list[dict[str, object]]:
    """One element list of a raw payload, typed for mutation."""
    # Typing escape: the payload is built by this test module; every
    # section is a list of dicts by construction.
    return cast("list[dict[str, object]]", payload[section])


def sample_model() -> CanonicalModel:
    """The canonical sample model, stamped with its content hash."""
    return build_canonical_model(payload=sample_payload())


def variant_of(*, mutate: Callable[[dict[str, object]], None]) -> CanonicalModel:
    """The sample model with one mutation applied to its raw payload."""
    payload = sample_payload()
    mutate(payload)
    return build_canonical_model(payload=payload)


def canonical_payload() -> dict[str, object]:
    """The sample model serialized back to a complete canonical document."""
    # Typing escape: json.loads returns Any; the serialized model is a
    # JSON object by construction.
    return cast("dict[str, object]", json.loads(serialize_model(model=sample_model())))


def rename_ids(payload: dict[str, object], *, suffix: str = "_r") -> None:
    """Rename every element id and the model id (names unchanged)."""
    for section in ("places", "transitions", "arcs"):
        for element in elements_of(payload=payload, section=section):
            element["id"] = str(element["id"]) + suffix
            for endpoint in ("source", "target"):
                if endpoint in element:
                    element[endpoint] = str(element[endpoint]) + suffix
    payload["id"] = str(payload["id"]) + suffix


def set_field(
    *, payload: dict[str, object], section: str, index: int, field: str, value: object
) -> None:
    """Replace one field of one element of a raw payload."""
    elements_of(payload=payload, section=section)[index][field] = value


def set_root(*, payload: dict[str, object], field: str, value: object) -> None:
    """Replace one top-level field of a raw payload."""
    payload[field] = value


def redecorate(payload: dict[str, object]) -> None:
    """Move a node and rewrite annotations (layout/annotations are not hashed)."""
    set_field(
        payload=payload, section="places", index=0, field="layout", value={"x": 9999, "y": -1}
    )
    set_field(
        payload=payload,
        section="places",
        index=0,
        field="annotations",
        value={"role_hint": "changed"},
    )
    set_field(
        payload=payload, section="transitions", index=0, field="annotations", value={"silent": True}
    )


def drop_second_place(payload: dict[str, object]) -> None:
    """Remove the second place and the second arc (structure change)."""
    elements_of(payload=payload, section="places").pop()
    elements_of(payload=payload, section="arcs").pop()


class TestCanonicalSerialization:
    def test_round_trip_is_lossless(self) -> None:
        model = sample_model()
        text = serialize_model(model=model)
        parsed = parse_canonical_json(text=text)
        assert parsed == model
        assert serialize_model(model=parsed) == text

    def test_serialization_is_deterministic_with_sorted_keys(self) -> None:
        text = serialize_model(model=sample_model())
        assert serialize_model(model=sample_model()) == text
        assert json.dumps(json.loads(text), sort_keys=True, separators=(",", ":")) == text

    def test_element_order_is_preserved_not_sorted(self) -> None:
        def reverse_places(payload: dict[str, object]) -> None:
            elements_of(payload=payload, section="places").reverse()

        text = serialize_model(model=variant_of(mutate=reverse_places))
        stored_ids = [place["id"] for place in json.loads(text)["places"]]
        assert stored_ids == ["pl_012", "pl_011"]


INVARIANCE_CASES: list[tuple[str, Callable[[dict[str, object]], None]]] = [
    ("ids renamed", rename_ids),
    ("layout and annotations changed", redecorate),
    (
        "metadata changed",
        lambda payload: set_root(payload=payload, field="metadata", value={"source": "hand"}),
    ),
]


@pytest.mark.parametrize(
    ("case_name", "mutate"), INVARIANCE_CASES, ids=[case[0] for case in INVARIANCE_CASES]
)
def test_cosmetic_changes_do_not_change_the_hash(
    case_name: str, mutate: Callable[[dict[str, object]], None]
) -> None:
    """Renaming ids, moving nodes or editing annotations/metadata keeps the hash."""
    assert compute_content_hash(model=variant_of(mutate=mutate)) == sample_model().content_hash


SENSITIVITY_CASES: list[tuple[str, Callable[[dict[str, object]], None]]] = [
    (
        "arc added",
        lambda payload: elements_of(payload=payload, section="arcs").append(
            {
                "id": "ar_033",
                "source": "pl_012",
                "target": "tr_004",
                "weight": 1,
                "annotations": {},
            }
        ),
    ),
    ("place removed", drop_second_place),
    (
        "initial marking changed",
        lambda payload: set_field(
            payload=payload, section="places", index=0, field="initial_marking", value=0
        ),
    ),
    (
        "arc weight changed",
        lambda payload: set_field(
            payload=payload, section="arcs", index=0, field="weight", value=2
        ),
    ),
    (
        "element name changed",
        lambda payload: set_field(
            payload=payload, section="places", index=0, field="name", value="ponder_1"
        ),
    ),
]


@pytest.mark.parametrize(
    ("case_name", "mutate"), SENSITIVITY_CASES, ids=[case[0] for case in SENSITIVITY_CASES]
)
def test_semantic_changes_change_the_hash(
    case_name: str, mutate: Callable[[dict[str, object]], None]
) -> None:
    """Structure, initial marking, arc weights and names are all hash-covered."""
    assert variant_of(mutate=mutate).content_hash != sample_model().content_hash


def test_hash_has_the_canonical_format() -> None:
    assert CONTENT_HASH_REGEX.fullmatch(sample_model().content_hash) is not None


def test_sample_hash_is_pinned_literally() -> None:
    """The sample hash is pinned: any serialization drift is a blocking regression."""
    assert sample_model().content_hash == ContentHash(PINNED_SAMPLE_CONTENT_HASH)


REJECTION_CASES: list[tuple[str, Callable[[dict[str, object]], None], str]] = [
    (
        "unknown arc endpoint",
        lambda payload: set_field(
            payload=payload, section="arcs", index=0, field="target", value="tr_x"
        ),
        "unknown place or transition id",
    ),
    (
        "arc endpoint referencing another arc",
        lambda payload: set_field(
            payload=payload, section="arcs", index=0, field="target", value="ar_032"
        ),
        "unknown place or transition id",
    ),
    (
        "duplicate element ids",
        lambda payload: set_field(
            payload=payload, section="transitions", index=0, field="id", value="pl_011"
        ),
        "ids must be unique",
    ),
    (
        "duplicate element names",
        lambda payload: set_field(
            payload=payload, section="transitions", index=0, field="name", value="think_1"
        ),
        "names must be unique",
    ),
    (
        "negative initial marking",
        lambda payload: set_field(
            payload=payload, section="places", index=0, field="initial_marking", value=-1
        ),
        "greater than or equal to 0",
    ),
    (
        "zero arc weight",
        lambda payload: set_field(
            payload=payload, section="arcs", index=0, field="weight", value=0
        ),
        "greater than or equal to 1",
    ),
    (
        "unknown extra field",
        lambda payload: set_root(payload=payload, field="unexpected", value=True),
        "unexpected",
    ),
    (
        "malformed content hash",
        lambda payload: set_root(payload=payload, field="content_hash", value="sha256:not-hex"),
        "content_hash must be",
    ),
    (
        "tampered content hash",
        lambda payload: set_root(
            payload=payload, field="content_hash", value="sha256:" + "a" * 64
        ),
        "content_hash mismatch",
    ),
    (
        "pt net with color domain",
        lambda payload: set_root(
            payload=payload, field="color_domain", value={"philosopher": ["thinking"]}
        ),
        "color_domain",
    ),
]


@pytest.mark.parametrize(
    ("case_name", "mutate", "match"),
    REJECTION_CASES,
    ids=[case[0] for case in REJECTION_CASES],
)
def test_invalid_input_is_rejected_with_an_explicit_error(
    case_name: str, mutate: Callable[[dict[str, object]], None], match: str
) -> None:
    """Every schema violation raises InvalidCanonicalModelError with a message."""
    payload = canonical_payload()
    mutate(payload)
    with pytest.raises(InvalidCanonicalModelError, match=match):
        validate_canonical_model(payload=payload)


def test_malformed_json_is_rejected_with_an_explicit_error() -> None:
    with pytest.raises(InvalidCanonicalModelError, match="Not valid JSON"):
        parse_canonical_json(text="{not json")


def test_non_object_document_is_rejected() -> None:
    with pytest.raises(InvalidCanonicalModelError, match="must be a JSON object"):
        validate_canonical_model(payload=[])


class TestElementAnnotations:
    def test_annotation_keeps_the_content_hash(self) -> None:
        model = sample_model()
        annotated = with_element_annotation(
            model=model, element_id=ElementId("pl_011"), key="role_hint", value="corrected"
        )
        assert annotated.content_hash == model.content_hash
        assert annotated.places[0].annotations["role_hint"] == "corrected"

    def test_annotation_on_an_arc_is_allowed(self) -> None:
        model = sample_model()
        annotated = with_element_annotation(
            model=model, element_id=ElementId("ar_031"), key="inhibitor", value=True
        )
        assert annotated.arcs[0].annotations["inhibitor"] is True

    def test_unknown_element_is_rejected(self) -> None:
        model = sample_model()
        with (
            capture_logs() as logs,
            pytest.raises(UnknownElementError, match="no element"),
        ):
            with_element_annotation(
                model=model, element_id=ElementId("pl_x"), key="role_hint", value="x"
            )
        assert any(event["event"] == "canonical.annotation.rejected" for event in logs)

    def test_empty_annotation_key_is_rejected(self) -> None:
        model = sample_model()
        with pytest.raises(ValueError, match="non-empty"):
            with_element_annotation(
                model=model, element_id=ElementId("pl_011"), key="", value="x"
            )


class TestLogNarration:
    def test_hash_computation_narrates_a_debug_event(self) -> None:
        with capture_logs() as logs:
            model = sample_model()
        hash_events = [event for event in logs if event["event"] == "canonical.hash.computed"]
        assert len(hash_events) == 1
        assert hash_events[0]["model_id"] == "mdl_8f3ac1"
        assert hash_events[0]["content_hash"] == model.content_hash

    def test_validation_narrates_a_debug_event(self) -> None:
        with capture_logs() as logs:
            parse_canonical_json(text=serialize_model(model=sample_model()))
        assert any(event["event"] == "canonical.model.validated" for event in logs)

    def test_rejection_narrates_a_warning(self) -> None:
        with (
            capture_logs() as logs,
            pytest.raises(InvalidCanonicalModelError),
        ):
            parse_canonical_json(text="{not json")
        assert any(event["event"] == "canonical.model.rejected" for event in logs)


MAX_ENUMERATED_PLACES = 3
MAX_ENUMERATED_TRANSITIONS = 2
MAX_ENUMERATED_ARCS = 3


def enumerated_payload(
    *, place_count: int, transition_count: int, arc_count: int
) -> dict[str, object]:
    """A deterministic small P/T net as a raw JSON document."""
    place_ids = [f"pl_{index}" for index in range(place_count)]
    transition_ids = [f"tr_{index}" for index in range(transition_count)]
    element_ids = [*place_ids, *transition_ids]
    places = [
        {
            "id": place_ids[index],
            "name": f"place_{index}",
            "initial_marking": index % 3,
            "layout": {"x": 0, "y": 0},
            "annotations": {},
        }
        for index in range(place_count)
    ]
    transitions = [
        {
            "id": transition_ids[index],
            "name": f"transition_{index}",
            "layout": {"x": 0, "y": 0},
            "annotations": {},
        }
        for index in range(transition_count)
    ]
    arcs = [
        {
            "id": f"ar_{index}",
            "source": element_ids[index % len(element_ids)],
            "target": element_ids[(2 * index + 1) % len(element_ids)],
            "weight": (index % 3) + 1,
            "annotations": {},
        }
        for index in range(arc_count)
    ]
    return {
        "id": "mdl_enumerated",
        "formalism": "pt",
        "places": places,
        "transitions": transitions,
        "arcs": arcs,
        "metadata": {},
    }


ENUMERATED_CASES: list[tuple[int, int, int]] = [
    (place_count, transition_count, arc_count)
    for place_count in range(MAX_ENUMERATED_PLACES + 1)
    for transition_count in range(MAX_ENUMERATED_TRANSITIONS + 1)
    for arc_count in range(MAX_ENUMERATED_ARCS + 1)
    if (place_count + transition_count) > 0 or arc_count == 0
]


@pytest.mark.parametrize(
    ("place_count", "transition_count", "arc_count"),
    ENUMERATED_CASES,
    ids=[f"p{p}t{t}a{a}" for p, t, a in ENUMERATED_CASES],
)
def test_corpus_round_trip_is_lossless(
    place_count: int, transition_count: int, arc_count: int
) -> None:
    """Every enumerated net survives serialize -> parse without loss."""
    payload = enumerated_payload(
        place_count=place_count, transition_count=transition_count, arc_count=arc_count
    )
    model = build_canonical_model(payload=payload)
    assert parse_canonical_json(text=serialize_model(model=model)) == model


@pytest.mark.parametrize(
    ("place_count", "transition_count", "arc_count"),
    ENUMERATED_CASES,
    ids=[f"p{p}t{t}a{a}" for p, t, a in ENUMERATED_CASES],
)
def test_corpus_renaming_never_changes_the_hash(
    place_count: int, transition_count: int, arc_count: int
) -> None:
    """Renaming every id (elements and model) never changes the content hash."""
    payload = enumerated_payload(
        place_count=place_count, transition_count=transition_count, arc_count=arc_count
    )
    model = build_canonical_model(payload=payload)
    rename_ids(payload, suffix=f"_x{place_count}{transition_count}{arc_count}")
    renamed = build_canonical_model(payload=payload)
    assert compute_content_hash(model=renamed) == model.content_hash
