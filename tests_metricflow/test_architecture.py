"""Check the direct import boundaries described in ARCHITECTURE.md."""

from __future__ import annotations

import ast
import logging
from importlib.util import resolve_name
from types import ModuleType

import metricflow_semantics
import pytest

import metricflow
import metricflow_semantic_interfaces
import tests_metricflow
import tests_metricflow_semantic_interfaces
import tests_metricflow_semantics
from metricflow import dataflow, engine, execution, metric_evaluation, plan_conversion, sql
from tests_metricflow import TESTS_METRICFLOW_DIRECTORY_ANCHOR

logger = logging.getLogger(__name__)


class _ImportVisitor(ast.NodeVisitor):
    """Collect direct imports, including those inside functions and type-checking blocks."""

    def __init__(self, package: str) -> None:  # noqa: D107
        self._package = package
        self.imports: list[tuple[int, str]] = []

    def visit_Import(self, node: ast.Import) -> None:
        """Use the imported name, irrespective of aliases."""
        self.imports.extend((node.lineno, item.name) for item in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """Resolve both 'from ..sql import X' and 'from .. import sql' to the same package."""
        module = resolve_name("." * node.level + (node.module or ""), self._package)
        self.imports.extend((node.lineno, f"{module}.{item.name}") for item in node.names)


# Source package -> additional packages it cannot import directly.
_FORBIDDEN_IMPORTS: dict[ModuleType, tuple[ModuleType, ...]] = {
    metricflow_semantic_interfaces: (metricflow_semantics, metricflow),
    metricflow_semantics: (metricflow,),
    metricflow: (),
    metric_evaluation: (dataflow, sql, engine, execution),
    dataflow: (sql, engine, execution),
    plan_conversion: (metric_evaluation, engine, execution),
    sql: (metric_evaluation, dataflow, plan_conversion, engine, execution),
}


@pytest.mark.parametrize("package", _FORBIDDEN_IMPORTS, ids=[module.__name__ for module in _FORBIDDEN_IMPORTS])
def test_import_boundaries(package: ModuleType) -> None:
    """Keep the compiler independent of tests and dbt, and keep planning and SQL separate."""
    # The dbt packages are intentionally absent from the core environment.
    blocked = {"dbt", "dbt_metricflow", "tests_dbt_metricflow"}
    test_packages = (tests_metricflow, tests_metricflow_semantic_interfaces, tests_metricflow_semantics)
    blocked.update(module.__name__ for module in test_packages + _FORBIDDEN_IMPORTS[package])
    root = TESTS_METRICFLOW_DIRECTORY_ANCHOR.directory.parent
    source = root.joinpath(*package.__name__.split("."))
    assert source.is_dir()
    violations = []
    for path in sorted(source.rglob("*.py")):
        if not path.is_file():
            continue
        relative_path = path.relative_to(root)
        visitor = _ImportVisitor(".".join(relative_path.parent.parts))
        visitor.visit(ast.parse(path.read_bytes(), filename=str(relative_path)))
        for line, target in visitor.imports:
            if any(target == name or target.startswith(name + ".") for name in blocked):
                violations.append(f"{relative_path}:{line} imports {target}")

    assert not violations, "See ARCHITECTURE.md for where this code belongs.\n" + "\n".join(violations)
