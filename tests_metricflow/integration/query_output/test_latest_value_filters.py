"""Result checks for filters on metrics that use the latest value, such as a current balance."""

from __future__ import annotations

import logging
from typing import Optional

import pytest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow_semantic_interfaces.implementations.metric import PydanticMetric
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

# The latest balance of each user. e.g. `u0004114` has a savings balance on January 6 and a `checkings` balance on
# January 10, so only the `checkings` balance is current.
_CURRENT_BALANCE = "current_account_balance_by_user"
_ACCOUNT_TYPE = "account__account_type"
_IS_SAVINGS = "{{ Dimension('account__account_type') }} = 'savings'"
_DAY = "{{ TimeDimension('metric_time', 'day') }}"


def _query_rows(
    engine: MetricFlowEngine,
    metric_name: str,
    group_by_names: tuple[str, ...] = (),
    where_constraints: tuple[str, ...] = (),
    optimizations: Optional[frozenset[DataflowPlanOptimization]] = None,
) -> tuple[tuple[object, ...], ...]:
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(metric_name,),
            group_by_names=group_by_names,
            order_by_names=group_by_names,
            where_constraints=where_constraints,
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    if result is None:
        pytest.fail("Expected a result")
    return tuple(tuple(row) for row in result.rows)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("group_by_name", ["user", "metric_time__month", "metric_time__day"])
@pytest.mark.parametrize(
    "optimizations",
    [frozenset(), frozenset(DataflowPlanOptimization)],
    ids=["no_optimizations", "all_optimizations"],
)
def test_filter_matches_grouped_rows(
    it_helpers: IntegrationTestHelpers, group_by_name: str, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """Filtering to one value of a column gives the rows for that value when grouping by the column."""
    engine = it_helpers.mf_engine
    grouped_rows = _query_rows(
        engine, _CURRENT_BALANCE, group_by_names=(group_by_name, _ACCOUNT_TYPE), optimizations=optimizations
    )
    for account_type in ("savings", "checking", "checkings"):
        filtered_rows = _query_rows(
            engine,
            _CURRENT_BALANCE,
            group_by_names=(group_by_name,),
            where_constraints=(f"{{{{ Dimension('{_ACCOUNT_TYPE}') }}}} = '{account_type}'",),
            optimizations=optimizations,
        )
        expected_rows = tuple((key, value) for key, row_type, value in grouped_rows if row_type == account_type)
        if len(expected_rows) == 0 or filtered_rows != expected_rows:
            pytest.fail(f"For {account_type=}: {filtered_rows=} {expected_rows=}")


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "where_constraints, expected",
    [
        pytest.param((_IS_SAVINGS,), (("u0005414", 5582), ("u0005432", 234)), id="column"),
        # e.g. the filter is in a saved query and also added by the user.
        pytest.param(
            (_IS_SAVINGS, _IS_SAVINGS), (("u0005414", 5582), ("u0005432", 234)), id="same_column_filter_twice"
        ),
        # As of January 6, the savings balance is the latest one for `u0004114`.
        pytest.param(
            (_IS_SAVINGS, f"{_DAY} <= '2020-01-06'"),
            (("u0004114", 1213), ("u0005414", 5582), ("u0005432", 234)),
            id="column_and_date",
        ),
        # A single filter that uses a date and a column chooses the rows to consider.
        pytest.param(
            (f"{_IS_SAVINGS} AND {_DAY} >= '2020-01-01'",),
            (("u0004114", 1213), ("u0005414", 5582), ("u0005432", 234)),
            id="column_and_date_in_one_filter",
        ),
    ],
)
def test_dates_choose_the_period(
    it_helpers: IntegrationTestHelpers,
    where_constraints: tuple[str, ...],
    expected: tuple[tuple[object, ...], ...],
) -> None:
    """A date filter limits which rows can be the latest. A column filter doesn't."""
    rows = _query_rows(
        it_helpers.mf_engine, _CURRENT_BALANCE, group_by_names=("user",), where_constraints=where_constraints
    )
    if rows != expected:
        pytest.fail(f"{rows=} {expected=}")


@pytest.mark.duckdb_only
@pytest.mark.parametrize("where_constraints", [(), (_IS_SAVINGS,)], ids=["no_query_filter", "same_query_filter"])
def test_metric_filter_chooses_rows(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    where_constraints: tuple[str, ...],
) -> None:
    """A filter in the metric definition defines a metric about those rows, even if the query repeats the filter."""
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "savings_balance",
                "type": "derived",
                "type_params": {
                    "expr": "balance",
                    "metrics": [
                        {
                            "name": _CURRENT_BALANCE,
                            "alias": "balance",
                            "filter": {"where_filters": [{"where_sql_template": _IS_SAVINGS}]},
                        }
                    ],
                },
            }
        )
    )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    rows = _query_rows(engine, "savings_balance", group_by_names=("user",), where_constraints=where_constraints)
    expected = (("u0004114", 1213), ("u0005414", 5582), ("u0005432", 234))
    if rows != expected:
        pytest.fail(f"{rows=} {expected=}")
