"""The formula of a derived metric can be merged into the query that calculates its inputs."""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Mapping, Tuple

import pytest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.plan_conversion.sql_expression_safety import split_at_columns
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.metric import (
    PydanticMetric,
    PydanticMetricInput,
    PydanticMetricTypeParams,
)
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.type_enums.metric_type import MetricType
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    "formula, expected_result",
    (
        ("a - b", ("", "a", " - ", "b", "")),
        ("ROUND(a / NULLIF(b, 0), 2)", ("ROUND(", "a", " / NULLIF(", "b", ", 0), 2)")),
        ("CASE WHEN a > 1 THEN a END", ("CASE WHEN ", "a", " > 1 THEN ", "a", " END")),
        # Only the name outside the quotes is a column.
        ("CASE WHEN a = 'a' THEN 1 END", ("CASE WHEN ", "a", " = 'a' THEN 1 END")),
        # Not certain: another column, a quoted name, a name with a table, and a name in capitals.
        ("a - c", ()),
        ('a - "b"', ()),
        ("a - t.b", ()),
        ("a - B", ()),
        # The value depends on other rows, on chance, or on a function that isn't known.
        ("a / SUM(a) OVER ()", ()),
        ("a + RANDOM()", ()),
        ("a + my_function(b)", ()),
        ("a - (SELECT MAX(b) FROM a)", ()),
        # The second `a` is a unit.
        ("DATE '2025-01-01' + a * INTERVAL '1' a", ()),
        # The input `interval` is read as a keyword.
        ("interval - a", ()),
        # No column.
        ("1", ()),
    ),
)
def test_split_at_columns(formula: str, expected_result: Tuple[str, ...]) -> None:  # noqa: D103
    result = split_at_columns(formula, column_names=("a", "b", "interval"))
    if result != expected_result:
        pytest.fail(f"Expected {expected_result}, got {result}")


def _query_and_check_rows(
    manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    formulas: Mapping[str, Tuple[str, Tuple[str, ...]]],
    group_by_names: Tuple[str, ...] = ("listing",),
) -> str:
    """Return the SQL for the last formula, after checking that it gives the same rows as unoptimized SQL.

    `formulas` has the formula and the names of its inputs for each new metric.
    """
    manifest = deepcopy(manifest)
    for name, (formula, input_names) in formulas.items():
        manifest.metrics.append(
            PydanticMetric(
                name=name,
                type=MetricType.DERIVED,
                type_params=PydanticMetricTypeParams(
                    expr=formula,
                    metrics=[PydanticMetricInput(name=input_name) for input_name in input_names],
                ),
            )
        )
    engine = EhatEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    rows = []
    for level in (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5):
        request = EhatQueryRequest.create(
            metric_names=(name,), group_by_names=group_by_names, sql_optimization_level=level
        )
        table = engine.query(request).result_df
        if table is None:
            pytest.fail("No result")
        rows.append(sorted(table.rows, key=str))
    sql = engine.explain(request).sql_statement.sql
    if rows[0] != rows[1] or all(row[-1] is None for row in rows[0]):
        pytest.fail(f"Expected {rows[0]} with at least one value, got {rows[1]} from:\n{sql}")
    return sql


def test_formula_is_part_of_the_join(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> None:
    """The metrics are from different tables, so they are joined. Some listings have only views."""
    sql = _query_and_check_rows(
        simple_semantic_manifest, it_helpers, {"difference": ("views - bookings", ("views", "bookings"))}
    )
    if ") - MAX(" not in sql:
        pytest.fail(f"Expected the difference of two aggregates in:\n{sql}")


def test_formula_in_formula_keeps_order_of_operations(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> None:
    """`10 - (views - bookings)` must not become `10 - views - bookings`."""
    sql = _query_and_check_rows(
        simple_semantic_manifest,
        it_helpers,
        {"difference": ("views - bookings", ("views", "bookings")), "rest": ("10 - difference", ("difference",))},
    )
    if "10 - (MAX(" not in sql:
        pytest.fail(f"Expected brackets around the inner formula in:\n{sql}")


@pytest.mark.parametrize("group_by_names", (("listing",), ()))
def test_repeated_input_is_calculated_once(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    group_by_names: Tuple[str, ...],
) -> None:
    """An input that a formula uses twice stays in its own step, as the query would repeat the aggregate or formula."""
    inputs = ("views", "bookings")
    sql = _query_and_check_rows(
        simple_semantic_manifest,
        it_helpers,
        {"growth": ("(views - bookings) / NULLIF(bookings, 0)", inputs)},
        group_by_names,
    )
    if "(views - bookings) / NULLIF(bookings, 0)" not in sql:
        pytest.fail(f"Expected the formula to use the names of its inputs in:\n{sql}")

    sql = _query_and_check_rows(
        simple_semantic_manifest,
        it_helpers,
        {"twice": ("bookings + bookings", ("bookings",)), "four_times": ("twice + twice", ("twice",))},
        group_by_names,
    )
    if "twice + twice" not in sql:
        pytest.fail(f"Expected the formula to use the name of its input in:\n{sql}")

    sql = _query_and_check_rows(
        simple_semantic_manifest,
        it_helpers,
        {"ratio_change": ("bookings_per_view - 1 / NULLIF(bookings_per_view, 0)", ("bookings_per_view",))},
        group_by_names,
    )
    if "bookings_per_view - 1 / NULLIF(bookings_per_view, 0)" not in sql:
        pytest.fail(f"Expected the formula to use the name of its input in:\n{sql}")


def test_unknown_function_stays_outside(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> None:
    """A window function needs the finished rows, so the step before stays."""
    sql = _query_and_check_rows(
        simple_semantic_manifest, it_helpers, {"share": ("views - MIN(bookings) OVER ()", ("views", "bookings"))}
    )
    if "views - MIN(bookings) OVER ()" not in sql:
        pytest.fail(f"The formula changed:\n{sql}")
