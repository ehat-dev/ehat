from __future__ import annotations

import logging
from typing import Dict

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.naming.object_builder_scheme import ObjectBuilderNamingScheme
from ehat_semantics.query.group_by_item.filter_spec_resolution.filter_location import WhereFilterLocation
from ehat_semantics.query.group_by_item.group_by_item_resolver import GroupByItemResolver
from ehat_semantics.query.group_by_item.resolution_dag.dag import GroupByItemResolutionDag
from ehat_semantics.query.group_by_item.resolution_dag.resolution_nodes.query_resolution_node import (
    QueryGroupByItemResolutionNode,
)
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import assert_object_snapshot_equal

from ehat_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from tests_ehat_semantics.query.group_by_item.conftest import AmbiguousResolutionQueryId

logger = logging.getLogger(__name__)


@pytest.mark.parametrize("dag_case_id", [case_id.value for case_id in AmbiguousResolutionQueryId])
def test_ambiguous_metric_time_in_query_filter(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    ambiguous_resolution_manifest_lookup: SemanticManifestLookup,
    resolution_dags: Dict[AmbiguousResolutionQueryId, GroupByItemResolutionDag],
    dag_case_id: str,
) -> None:
    case_id = AmbiguousResolutionQueryId(dag_case_id)
    resolution_dag = resolution_dags[case_id]
    group_by_item_resolver = GroupByItemResolver(
        manifest_lookup=ambiguous_resolution_manifest_lookup,
        resolution_dag=resolution_dag,
    )

    input_str = f"TimeDimension('{METRIC_TIME_ELEMENT_NAME}')"
    spec_pattern = ObjectBuilderNamingScheme().spec_pattern(
        input_str, semantic_manifest_lookup=ambiguous_resolution_manifest_lookup
    )

    assert isinstance(resolution_dag.sink_node, QueryGroupByItemResolutionNode)
    result = group_by_item_resolver.resolve_matching_item_for_filters(
        input_str=input_str,
        spec_pattern=spec_pattern,
        resolution_node=resolution_dag.sink_node,
        filter_location=WhereFilterLocation.for_query(resolution_dag.sink_node.metrics_in_query),
    )

    assert_object_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        obj_id="result",
        obj=result,
    )
