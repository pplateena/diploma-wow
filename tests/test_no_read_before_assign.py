"""Static guard: no function may read a local before assigning it.

Added 2026-08-27, the same day it cost a flight session. `_on_start_policy`'s
worker did:

    self._q.put(("flight_config", dict(manifest_extra)))   # read
    ...
    manifest_extra = dict(manifest_extra)                  # rebind

Assigning to a closed-over name ANYWHERE in a function makes it local for the
WHOLE function, so the earlier read hit an unassigned local and every policy
flight died with `UnboundLocalError` before the loop started. The test suite
did not catch it: the UI's worker bodies are inspected as source, never run.

This is a narrow check on purpose — one rule, no linter dependency, no config.
It walks each function's OWN body (nested defs, lambdas and comprehensions are
separate scopes and are skipped) and flags any name whose first `Load` appears
lexically before its first `Store`.
"""
from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "mountnav"

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
           ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _params(fn) -> set[str]:
    a = fn.args
    names = {x.arg for x in (a.posonlyargs + a.args + a.kwonlyargs)}
    if a.vararg:
        names.add(a.vararg.arg)
    if a.kwarg:
        names.add(a.kwarg.arg)
    return names


def _findings(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    out: list[str] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        declared = {n for node in ast.walk(fn)
                    if isinstance(node, (ast.Global, ast.Nonlocal))
                    for n in node.names}
        skip = declared | _params(fn)
        first_store: dict[str, tuple[int, int]] = {}
        first_load: dict[str, tuple[int, int]] = {}

        def visit(node) -> None:
            if isinstance(node, _SCOPES):
                return                      # its own scope; not this one's
            if isinstance(node, ast.Name):
                where = (node.lineno, node.col_offset)
                if isinstance(node.ctx, ast.Store):
                    first_store.setdefault(node.id, where)
                elif isinstance(node.ctx, ast.Load):
                    first_load.setdefault(node.id, where)
            for child in ast.iter_child_nodes(node):
                visit(child)

        for stmt in fn.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                continue                    # a nested def is a separate scope
            visit(stmt)

        for name, store in first_store.items():
            load = first_load.get(name)
            if name not in skip and load is not None and load < store:
                try:
                    shown = path.relative_to(SRC.parents[1])
                except ValueError:
                    shown = path          # a tmp_path case from the self-tests
                out.append(
                    f"{shown}:{load[0]} in {fn.name}(): reads local "
                    f"{name!r} before assigning it at line {store[0]}")
    return out


def test_no_function_reads_a_local_before_assigning_it():
    hits = [h for p in sorted(SRC.rglob("*.py")) for h in _findings(p)]
    assert not hits, "\n" + "\n".join(hits)


def test_the_check_catches_the_bug_it_was_written_for(tmp_path):
    """A guard that cannot fail is not a guard."""
    p = tmp_path / "case.py"
    p.write_text(
        "def worker(manifest_extra):\n"
        "    def inner():\n"
        "        put(dict(manifest_extra))\n"
        "        manifest_extra = dict(manifest_extra)\n"
        "        manifest_extra['speed_rule'] = True\n"
        "    return inner\n")
    hits = _findings(p)
    assert len(hits) == 1 and "manifest_extra" in hits[0], hits


def test_a_nested_functions_parameters_are_not_flagged(tmp_path):
    """`find(i)` rebinding its own parameter inside a while loop is correct;
    an early version of this check descended into nested defs and flagged it."""
    p = tmp_path / "case.py"
    p.write_text(
        "def outer(parent):\n"
        "    def find(i):\n"
        "        while parent[i] != i:\n"
        "            i = parent[i]\n"
        "        return i\n"
        "    return find\n")
    assert _findings(p) == []
