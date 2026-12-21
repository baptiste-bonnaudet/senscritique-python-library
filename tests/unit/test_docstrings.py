"""Every public thing explains itself.

The library is read through ``help()`` and an IDE tooltip as much as through
the docs, so an undocumented public method is a real gap rather than a style
nit. Dunders are exempt: the class docstring right above them is the place to
explain construction and context-manager behaviour.
"""

from __future__ import annotations

import ast
import pathlib
from collections.abc import Iterator

import pytest

SOURCE = pathlib.Path(__file__).parents[2] / "src" / "senscritique"

Definition = ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef


def _is_public(node: Definition) -> bool:
    return not node.name.startswith("_")


def _public_definitions(tree: ast.AST) -> Iterator[Definition]:
    for node in ast.walk(tree):
        if isinstance(node, Definition) and _is_public(node):
            yield node


def _undocumented(path: pathlib.Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        f"{path.name}:{node.lineno} {node.name}"
        for node in _public_definitions(tree)
        if not ast.get_docstring(node)
    ]


@pytest.mark.parametrize(
    "path", sorted(SOURCE.glob("*.py")), ids=lambda path: str(path.name)
)
def test_every_public_definition_has_a_docstring(path: pathlib.Path) -> None:
    assert _undocumented(path) == []


@pytest.mark.parametrize(
    "path", sorted(SOURCE.glob("*.py")), ids=lambda path: str(path.name)
)
def test_every_module_has_a_docstring(path: pathlib.Path) -> None:
    assert ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))


def test_the_sync_facade_documents_every_operation() -> None:
    """The class scripts and the CLI actually use, so it carries the weight."""
    tree = ast.parse((SOURCE / "sync.py").read_text(encoding="utf-8"))
    facade = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "SensCritiqueSync"
    )
    operations = [
        node
        for node in facade.body
        if isinstance(node, ast.FunctionDef) and _is_public(node)
    ]

    assert len(operations) >= 44
    assert [op.name for op in operations if not ast.get_docstring(op)] == []
