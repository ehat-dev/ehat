"""Tests for queries where a dataflow node from an earlier query has the same ID as a new one."""

from __future__ import annotations

import logging
from copy import deepcopy

import pytest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from ehat_semantic_interfaces.implementations.metric import (
    PydanticMetric,
    PydanticMetricInput,
    PydanticMetricTypeParams,
)
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.type_enums import MetricType
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


def test_earlier_query_does_not_change_sql(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> None:
    """Both queries filter by the same metric, so the second one reuses nodes with IDs from the first one."""
    filter_text = "{{ Metric('bookings', ['listing']) }} > 2"
    filters = PydanticWhereFilterIntersection(where_filters=[PydanticWhereFilter(where_sql_template=filter_text)])
    manifest = deepcopy(simple_semantic_manifest)
    manifest.metrics.append(
        PydanticMetric(
            name="popular_listing_bookings_and_views",
            type=MetricType.DERIVED,
            type_params=PydanticMetricTypeParams(
                expr="bookings + views",
                metrics=[
                    PydanticMetricInput(name="bookings", filter=filters),
                    PydanticMetricInput(name="views", filter=filters),
                ],
            ),
        )
    )
    request = EhatQueryRequest.create(
        metric_names=["popular_listing_bookings_and_views", "bookings", "bookings_growth_2_weeks"],
        group_by_names=["metric_time__day"],
        order_by_names=["metric_time__day"],
    )

    def create_engine() -> EhatEngine:
        return EhatEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)

    expected_sql = create_engine().explain(request).sql_statement.sql
    engine = create_engine()
    engine.explain(
        EhatQueryRequest.create(
            metric_names=["popular_listing_bookings_and_views"], group_by_names=["metric_time__day"]
        )
    )
    sql = engine.explain(request).sql_statement.sql
    if sql != expected_sql:
        pytest.fail(f"Expected:\n{expected_sql}\n\nGot after another query:\n{sql}")
