from __future__ import annotations

import logging
from decimal import Decimal
from typing import Union, cast

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.query_param_implementations import MetricParameter
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal
from tests_metricflow.sql.compare_data_table import check_data_tables_are_equal

logger = logging.getLogger(__name__)


@pytest.mark.sql_engine_snapshot
def test_metric_name_same_as_dimension_name(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    name_edge_case_it_helpers: IntegrationTestHelpers,
) -> None:
    """Check a soon-to-be-deprecated use case where a manifest contains a metric with the same name as a dimension."""
    query_result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["homonymous_metric_and_dimension"],
            group_by_names=["booking__homonymous_metric_and_dimension"],
            order_by_names=["booking__homonymous_metric_and_dimension"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_homonymous_metric_and_entity(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    name_edge_case_it_helpers: IntegrationTestHelpers,
) -> None:
    """Check a soon-to-be-deprecated use case where a manifest contains a metric with the same name as an entity."""
    query_result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["homonymous_metric_and_entity"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time", "homonymous_metric_and_entity"],
            where_constraints=["homonymous_metric_and_entity IS NOT NULL"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_filter_by_metric_name_with_2_measures_from_same_source_node(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    name_edge_case_it_helpers: IntegrationTestHelpers,
) -> None:
    """Check a soon-to-be-deprecated use case of filtering by a metric name with 2 metrics from the same source node."""
    query_result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["homonymous_metric_and_entity", "homonymous_metric_and_dimension"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time", "homonymous_metric_and_entity"],
            where_constraints=["homonymous_metric_and_entity IS NOT NULL"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.parametrize("metric_name", ["homonymous_metric_and_entity", "homonymous_metric_and_dimension"])
def test_filter_by_entity_with_simple_metric(
    name_edge_case_it_helpers: IntegrationTestHelpers, metric_name: str
) -> None:
    """The entity filter must read the entity, even when the numeric metric has the same name."""
    engine = name_edge_case_it_helpers.mf_engine
    expected = engine.query(
        MetricFlowQueryRequest.create(metric_names=[metric_name], group_by_names=["metric_time"])
    ).result_df
    # The fixture assigns this entity value to every booking.
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=[metric_name],
            group_by_names=["metric_time"],
            where_constraints=["{{ Entity('homonymous_metric_and_entity') }} = 'dummy_entity_value'"],
        )
    ).result_df
    assert expected is not None and actual is not None
    check_data_tables_are_equal(expected_table=expected, actual_table=actual)

    excluded = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=[metric_name],
            group_by_names=["metric_time"],
            where_constraints=["{{ Entity('homonymous_metric_and_entity') }} <> 'dummy_entity_value'"],
        )
    ).result_df
    assert excluded is not None and excluded.row_count == 0


def test_qualified_dimension_and_metric_filter(name_edge_case_it_helpers: IntegrationTestHelpers) -> None:
    """A qualified dimension stays distinct from a same-named metric even in a selective filter."""
    result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["homonymous_metric_and_dimension"],
            group_by_names=["metric_time"],
            where_constraints=[
                "{{ Dimension('booking__homonymous_metric_and_dimension') }} <> 'dummy_dimension_value'"
            ],
        )
    ).result_df
    assert result is not None and result.row_count == 0


def test_group_by_homonymous_entity_with_dimension_filter(name_edge_case_it_helpers: IntegrationTestHelpers) -> None:
    """An unrelated dimension filter must preserve both the grouping key and the metric input."""
    engine = name_edge_case_it_helpers.mf_engine
    expected = engine.query(MetricFlowQueryRequest.create(metric_names=["homonymous_metric_and_entity"])).result_df
    result = engine.query(
        MetricFlowQueryRequest.create(
            metrics=[MetricParameter(name="homonymous_metric_and_entity", alias="total")],
            group_by_names=["homonymous_metric_and_entity"],
            limit=1,
            where_constraints=["{{ Dimension('booking__homonymous_metric_and_dimension') }} = 'dummy_dimension_value'"],
        )
    ).result_df
    assert expected is not None and result is not None and result.row_count == 1
    assert result.rows[0][0] == "dummy_entity_value"
    assert result.rows[0][1] == pytest.approx(expected.rows[0][0])


@pytest.mark.parametrize("metric_name", ["doubled_booking_value", "relative_booking_value"])
def test_compute_from_metric_named_after_grouping_key(
    name_edge_case_it_helpers: IntegrationTestHelpers, metric_name: str
) -> None:
    """A metric expression and its grouping key must read different columns, including across a shared CTE."""
    result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=[
                MetricParameter(name=metric_name),
                MetricParameter(name="homonymous_metric_and_entity", alias="total"),
            ],
            group_by_names=["homonymous_metric_and_entity"],
        )
    ).result_df
    assert result is not None and result.row_count == 1
    row = result.rows[0]
    assert row[0] == "dummy_entity_value"
    total = cast(Union[float, Decimal], row[result.column_name_index("total")])
    expected = 2 * total if metric_name == "doubled_booking_value" else 1
    assert row[result.column_name_index(metric_name)] == pytest.approx(expected)


@pytest.mark.parametrize("metric_name", ["doubled_booking_value", "relative_booking_value"])
def test_computed_metric_named_after_grouping_key(
    name_edge_case_manifest: SemanticManifestLookup,
    name_edge_case_it_helpers: IntegrationTestHelpers,
    metric_name: str,
) -> None:
    """A computed metric must keep its numeric value until the final alias projection."""
    manifest = cast(PydanticSemanticManifest, name_edge_case_manifest.semantic_manifest).copy(deep=True)
    entity = next(
        item
        for model in manifest.semantic_models
        for item in model.entities
        if item.name == "homonymous_metric_and_entity"
    )
    entity.name = metric_name
    engine = MetricFlowEngineTestFixture.from_parameters(
        name_edge_case_it_helpers.sql_client, manifest
    ).metricflow_engine
    metric = MetricParameter(name=metric_name, alias="total")
    expected = engine.query(MetricFlowQueryRequest.create(metrics=[metric])).result_df
    result = engine.query(
        MetricFlowQueryRequest.create(
            metrics=[metric],
            group_by_names=[metric_name],
            where_constraints=[f"{{{{ Entity('{metric_name}') }}}} = 'dummy_entity_value'"],
        )
    ).result_df
    assert expected is not None and result is not None and result.row_count == 1
    assert result.rows[0][0] == "dummy_entity_value"
    assert result.rows[0][1] == pytest.approx(expected.rows[0][0])
