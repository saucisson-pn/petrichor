"""Test-side PNML reader for the reference corpus (RB-15, spec §13, §19.4).

Reads the bucket-1 PNML files of ``data/reference/corpus`` into validated
canonical models, so that the specification harness judges the engine over
the reference corpus itself. P/T nets import as ``formalism="pt"``; a
Symmetric net imports non-unfolded with its declared color domain, and the
engine then rejects it explicitly rather than silently unfolding it
(spec §14.2, §18.5).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ValidationError

from petrichor.models.petri_canonical import (
    InvalidCanonicalModelError,
    build_canonical_model,
)

if TYPE_CHECKING:
    from petrichor.models.petri_canonical import CanonicalModel

PNML_ROOT_ELEMENT = "pnml"
PNML_PT_NET_TYPE = "http://www.pnml.org/version-2009/grammar/pnml"
PNML_PT_NET_TYPE_STANDARD = "http://www.pnml.org/version-2009/grammar/ptnet"
SYMMETRIC_NET_TYPE_MARKER = "symmetric"
EXPECTED_NET_COUNT = 1
DEFAULT_INITIAL_MARKING = 0
DEFAULT_ARC_WEIGHT = 1
FIXED_IMPORT_TIME = "2026-12-08T00:00:00+00:00"
PENDING_MODEL_ID = "mdl_pnml_import"


class PnmlReaderError(Exception):
    """Base class of every PNML reading failure (test-side reader)."""


class MalformedPnmlError(PnmlReaderError):
    """The document is not well-formed PNML that this reader can read."""


class UnsupportedPnmlError(PnmlReaderError):
    """Well-formed PNML, but a dialect this reader does not support."""


def read_pnml_file(*, path: Path) -> CanonicalModel:
    """A corpus PNML file into a validated canonical model."""
    return read_pnml_model(text=path.read_text(encoding="utf-8"))


def read_pnml_model(*, text: str) -> CanonicalModel:
    """A PNML document into a validated, hash-stamped canonical model."""
    root = _parse_root(text=text)
    nets = _children(element=root, name="net")
    if len(nets) != EXPECTED_NET_COUNT:
        raise MalformedPnmlError(
            f"A PNML document must contain exactly {EXPECTED_NET_COUNT} <net>,"
            f" found {len(nets)}."
        )
    net = nets[0]
    return _build_model(net=net, formalism=_net_formalism(net_type=net.get("type")))


def _local_name(*, tag: str) -> str:
    """The element tag with its XML namespace stripped."""
    return tag.rsplit("}", maxsplit=1)[-1]


def _children(*, element: ET.Element, name: str) -> list[ET.Element]:
    """Direct children whose local tag name matches."""
    return [child for child in element if _local_name(tag=child.tag) == name]


def _text_value(*, element: ET.Element, name: str) -> str | None:
    """The stripped text of a ``<name>``/``<type>`` container wrapping a value."""
    holders = _children(element=element, name=name)
    if not holders:
        return None
    values = _children(element=holders[0], name="value")
    if not values or values[0].text is None:
        return None
    stripped = values[0].text.strip()
    return stripped or None


def _int_field(*, element: ET.Element, name: str, default: int) -> int:
    """The integer payload of an ``initialMarking``/``inscription`` container."""
    holders = _children(element=element, name=name)
    if not holders:
        return default
    texts = _children(element=holders[0], name="text")
    if not texts or texts[0].text is None:
        return default
    try:
        return int(texts[0].text.strip())
    except ValueError as error:
        raise MalformedPnmlError(f"<{name}> must be an integer.") from error


def _parse_root(*, text: str) -> ET.Element:
    """The parsed document root, requiring a ``<pnml>`` root element."""
    try:
        # stdlib ElementTree on the pinned CPython 3.15 runtime bundles expat
        # with built-in amplification limits and no external-entity
        # resolution; defusedxml would be a new dependency, outside M2 scope.
        root = ET.fromstring(text)  # noqa: S314
    except ET.ParseError as error:
        raise MalformedPnmlError(f"Not well-formed XML: {error}") from error
    if _local_name(tag=root.tag) != PNML_ROOT_ELEMENT:
        raise MalformedPnmlError(
            f"Root element must be <{PNML_ROOT_ELEMENT}>,"
            f" got <{_local_name(tag=root.tag)}>."
        )
    return root


def _net_formalism(*, net_type: str | None) -> str:
    """The formalism of the net; unsupported types are rejected explicitly."""
    if net_type is None or net_type in (PNML_PT_NET_TYPE, PNML_PT_NET_TYPE_STANDARD):
        return "pt"
    if SYMMETRIC_NET_TYPE_MARKER in net_type.lower():
        return "symmetric"
    raise UnsupportedPnmlError(
        f"Unsupported PNML net type {net_type!r}: this reader covers P/T and"
        " Symmetric nets only."
    )


def _payload_elements(*, net: ET.Element) -> tuple[list[ET.Element], dict[str, str]]:
    """The place/transition elements and the raw-to-canonical id map.

    Arc endpoints may be declared after the arcs themselves in PNML, so ids
    are collected in a first pass over places and transitions only.
    """
    parents = [net, *_children(element=net, name="page")]
    elements = [element for parent in parents for element in parent]
    nodes = [
        element
        for element in elements
        if _local_name(tag=element.tag) in ("place", "transition")
    ]
    canonical_by_raw: dict[str, str] = {}
    for element in nodes:
        raw_id = element.get("id")
        if not raw_id or raw_id in canonical_by_raw:
            raise MalformedPnmlError(f"Missing or duplicate element id {raw_id!r}.")
        kind = _local_name(tag=element.tag)
        canonical_by_raw[raw_id] = f"{'pl' if kind == 'place' else 'tr'}_{raw_id}"
    return nodes, canonical_by_raw


def _place_payload(*, element: ET.Element) -> dict[str, object]:
    """One PNML place into a raw canonical place payload."""
    raw_id = element.get("id")
    name = _text_value(element=element, name="name") or raw_id
    color_class = _text_value(element=element, name="type")
    return {
        "id": f"pl_{raw_id}",
        "name": name,
        "initial_marking": _int_field(
            element=element, name="initialMarking", default=DEFAULT_INITIAL_MARKING
        ),
        "layout": {"x": 0.0, "y": 0.0},
        "annotations": {"color_class": color_class} if color_class else {},
    }


def _transition_payload(*, element: ET.Element) -> dict[str, object]:
    """One PNML transition into a raw canonical transition payload."""
    raw_id = element.get("id")
    name = _text_value(element=element, name="name") or raw_id
    return {
        "id": f"tr_{raw_id}",
        "name": name,
        "layout": {"x": 0.0, "y": 0.0},
        "annotations": {},
    }


def _arc_payload(*, element: ET.Element, canonical_by_raw: dict[str, str]) -> dict[str, object]:
    """One PNML arc into a raw canonical arc payload, endpoints resolved."""
    raw_id = element.get("id")
    source_raw = element.get("source")
    target_raw = element.get("target")
    if (
        raw_id is None
        or source_raw is None
        or target_raw is None
        or source_raw not in canonical_by_raw
        or target_raw not in canonical_by_raw
    ):
        raise MalformedPnmlError(f"Arc {raw_id!r} is malformed or references an unknown element.")
    return {
        "id": f"ar_{raw_id}",
        "source": canonical_by_raw[source_raw],
        "target": canonical_by_raw[target_raw],
        "weight": _int_field(element=element, name="inscription", default=DEFAULT_ARC_WEIGHT),
        "annotations": {},
    }


def _build_model(*, net: ET.Element, formalism: str) -> CanonicalModel:
    """The whole net into one validated canonical model, hash stamped."""
    nodes, canonical_by_raw = _payload_elements(net=net)
    places = [
        _place_payload(element=element)
        for element in nodes
        if _local_name(tag=element.tag) == "place"
    ]
    transitions = [
        _transition_payload(element=element)
        for element in nodes
        if _local_name(tag=element.tag) == "transition"
    ]
    parents = [net, *_children(element=net, name="page")]
    arcs: list[dict[str, object]] = []
    arc_ids: set[str] = set()
    for parent in parents:
        for element in parent:
            if _local_name(tag=element.tag) != "arc":
                continue
            raw_id = element.get("id")
            if raw_id is None or raw_id in arc_ids:
                raise MalformedPnmlError(f"Missing or duplicate arc id {raw_id!r}.")
            arc_ids.add(raw_id)
            arcs.append(_arc_payload(element=element, canonical_by_raw=canonical_by_raw))
    color_classes = sorted(
        {
            color_class
            for element in nodes
            if _local_name(tag=element.tag) == "place"
            and (color_class := _text_value(element=element, name="type")) is not None
        }
    )
    payload: dict[str, object] = {
        "id": PENDING_MODEL_ID,
        "formalism": formalism,
        "places": places,
        "transitions": transitions,
        "arcs": arcs,
        "color_domain": {"classes": color_classes} if formalism == "symmetric" else None,
        "metadata": {"source": "pnml", "imported_at": FIXED_IMPORT_TIME},
    }
    try:
        return build_canonical_model(payload=payload)
    except (InvalidCanonicalModelError, ValidationError) as error:
        raise MalformedPnmlError(f"The net is not a valid canonical model: {error}") from error
