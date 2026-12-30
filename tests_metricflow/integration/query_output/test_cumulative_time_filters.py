from __future__ import annotations

import logging

import pytest
from metricflow_semantics.errors.error_classes import InvalidQueryException
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.query.query_parser import MetricFlowQueryParser
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from metricflow_semantic_interfaces.implementations.metric import PydanticMetric
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.test_utils import as_datetime
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    "time_reference",
    ["TimeDimension('metric_time', 'day')", "Dimension('metric_time')", "TimeDimension('revenue_instance__ds', 'day')"],
)
def test_cumulative_time_filter_requires_grouping(query_parser: MetricFlowQueryParser, time_reference: str) -> None:
    """A filter alone cannot choose which running balance to return."""
    with pytest.raises(InvalidQueryException, match="cumulative metric"):
        query_parser.parse_and_validate_query(
            metric_names=("revenue_all_time",), where_constraint_strs=("{{ " + time_reference + " }} >= '2020-01-01'",)
        )


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "time_name, alias",
    [("metric_time", None), ("revenue_instance__ds", None), ("revenue_instance__ds", "closing_month")],
)
def test_cumulative_time_filter_grouped_by_month(
    it_helpers: IntegrationTestHelpers, time_name: str, alias: str | None
) -> None:
    """A monthly closing balance includes revenue earned before the filtered days."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_all_time"],
            group_by=[TimeDimensionParameter(name=time_name, grain="month", alias=alias)],
            where_constraints=["{{ TimeDimension('" + time_name + "', 'day') }} BETWEEN '2020-04-01' AND '2020-04-30'"],
        )
    ).result_df
    assert result is not None
    # April opens at 8,000 and a transaction on April 2 increases the closing balance.
    assert tuple(result.column_names) == (alias or f"{time_name}__month", "revenue_all_time")
    assert result.rows == ((as_datetime("2020-04-01"), 12000),)


def test_cumulative_filter_scope(query_parser: MetricFlowQueryParser) -> None:
    """Other entities' dates and filters on sibling metrics do not expand this metric over time."""
    query_parser.parse_and_validate_query(
        metric_names=("revenue_all_time",), where_constraint_strs=("{{ Dimension('user__ds') }} >= '2020-01-01'",)
    )
    query_parser.parse_and_validate_query(
        metric_names=("revenue_all_time", "bookings_join_to_time_spine_with_tiered_filters")
    )


@pytest.mark.parametrize("filter_location", ["simple", "input", "cumulative", "derived_input", "derived"])
def test_nested_cumulative_time_filter(
    simple_semantic_manifest: PydanticSemanticManifest, filter_location: str
) -> None:
    """Time filters anywhere along the path to the simple input require a time group."""
    manifest = simple_semantic_manifest.copy(deep=True)
    simple_input: dict[str, object] = {"name": "revenue"}
    cumulative_input: dict[str, object] = {"name": "filtered_revenue"}
    cumulative: dict[str, object] = {
        "name": "filtered_revenue",
        "type": "cumulative",
        "type_params": {"cumulative_type_params": {"metric": simple_input}},
    }
    derived: dict[str, object] = {
        "name": "derived_revenue",
        "type": "derived",
        "type_params": {"expr": "filtered_revenue", "metrics": [cumulative_input]},
    }
    locations = {"input": simple_input, "cumulative": cumulative, "derived_input": cumulative_input, "derived": derived}
    predicate = "{{ Dimension('metric_time') }} >= '2020-01-01'"
    if filter_location == "simple":
        revenue = next(metric for metric in manifest.metrics if metric.name == "revenue")
        revenue.filter = PydanticWhereFilterIntersection(
            where_filters=[PydanticWhereFilter(where_sql_template=predicate)]
        )
    else:
        locations[filter_location]["filter"] = predicate
    manifest.metrics.extend((PydanticMetric.parse_obj(cumulative), PydanticMetric.parse_obj(derived)))
    parser = MetricFlowQueryParser(semantic_manifest_lookup=SemanticManifestLookup(manifest))
    parser.parse_and_validate_query(metric_names=("derived_revenue",), group_by_names=("metric_time__day",))
    with pytest.raises(InvalidQueryException, match="cumulative metric 'filtered_revenue'"):
        parser.parse_and_validate_query(metric_names=("derived_revenue",))


def test_cumulative_explicit_bounds_without_group(it_helpers: IntegrationTestHelpers) -> None:
    """Without a time group, only transactions in the requested range contribute to the total."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("revenue_all_time",),
            time_constraint_start=as_datetime("2020-02-01"),
            time_constraint_end=as_datetime("2020-02-29"),
            # Isolate the bounds check from subquery reduction of the two time constraints.
            sql_optimization_level=SqlOptimizationLevel.O3,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((4000,),)
