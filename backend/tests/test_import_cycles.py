"""Architecture guard (Stage 2, 4.5): the service layer has no import cycles.

Reads the source only (no database).  A cycle is a set of modules that import each
other; a function-local import hides it from Python but not from this test.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


def _modules() -> dict[str, Path]:
    mods: dict[str, Path] = {}
    for p in APP.rglob("*.py"):
        parts = ["app", *p.relative_to(APP).with_suffix("").parts]
        if parts[-1] == "__init__":
            parts = parts[:-1]
        mods[".".join(parts)] = p
    return mods


def _edges(path: Path, mods: dict[str, Path], include_local: bool) -> set[str]:
    out: set[str] = set()

    def visit(node: ast.AST, in_function: bool) -> None:
        for child in ast.iter_child_nodes(node):
            inside = in_function or isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef)
            if include_local or not inside:
                if isinstance(child, ast.Import):
                    out.update(a.name for a in child.names if a.name in mods)
                elif isinstance(child, ast.ImportFrom) and child.module and child.level == 0:
                    for a in child.names:
                        full = f"{child.module}.{a.name}"
                        target = full if full in mods else child.module
                        if target in mods:
                            out.add(target)
            visit(child, inside)

    visit(ast.parse(path.read_text(encoding="utf-8")), False)
    return out


def _cycles(include_local: bool, scope: str = "app.services") -> list[list[str]]:
    mods = _modules()
    graph = {
        m: {t for t in _edges(p, mods, include_local) if t.startswith(scope)}
        for m, p in mods.items()
        if m.startswith(scope)
    }
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on: set[str] = set()
    found: list[list[str]] = []
    counter = [0]

    def strong(v: str) -> None:
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in graph.get(v, ()):
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                found.append(sorted(comp))

    for v in list(graph):
        if v not in index:
            strong(v)
    return found


def test_services_have_no_top_level_import_cycle() -> None:
    assert _cycles(include_local=False) == []


# Cycles that exist only through function-local imports, known and left for now: each
# needs its dispatch rewritten (job handlers, or the project/allocation/test-case core),
# which is more than 4.5 should carry.  The list may only shrink: a *new* cycle fails the
# test, and so does fixing one without removing it from here.
# (The first is the same cycle as before 4.2b; it now names the parts of the two packages that
# were split out of its members, as the defect_service entry does.)
KNOWN_LOCAL_CYCLES = [
    [
        "app.services.allocation_service",
        "app.services.allocation_service.assignment",
        "app.services.allocation_service.common",
        "app.services.allocation_service.create",
        "app.services.allocation_service.lifecycle",
        "app.services.allocation_service.planning",
        "app.services.allocation_service.read",
        "app.services.allocation_service.sources",
        "app.services.execution_service",
        "app.services.project_service",
        "app.services.repository_service",
        "app.services.repository_suite_service",
        "app.services.test_case_service",
        "app.services.test_case_service.common",
        "app.services.test_case_service.listing",
        "app.services.test_case_service.quarantine",
        "app.services.test_case_service.review",
        "app.services.test_case_service.serialise",
        "app.services.test_case_service.versions",
        "app.services.test_case_service.write",
    ],
    [
        "app.services.defect_export_service",
        "app.services.defect_service",
        "app.services.defect_service.create",
        "app.services.defect_service.links",
        "app.services.defect_service.listing",
        "app.services.defect_service.serialise",
    ],
    [
        # job_service.run_job imports each job type's service inside the function; the
        # services enqueue through job_service. ADR-229 added the AI executions job.
        "app.services.ai.executions",
        "app.services.export_service",
        "app.services.import_export_service",
        "app.services.job_service",
        "app.services.repository_export_service",
        "app.services.repository_file_mapper",
        "app.services.repository_import_service",
    ],
]


def test_function_local_cycles_are_only_the_known_ones() -> None:
    assert sorted(_cycles(include_local=True)) == sorted(KNOWN_LOCAL_CYCLES)
