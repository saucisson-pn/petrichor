"""Petrichor - semantic profile elicitation for Petri net models.

The product package. Onion layers (ADR-0002), dependencies point inward
only: ``petrichor.main`` -> ``petrichor.infrastructure`` ->
``petrichor.services`` -> ``petrichor.models``. The import-linter
contract in ``pyproject.toml`` enforces it from the first commit.
"""
