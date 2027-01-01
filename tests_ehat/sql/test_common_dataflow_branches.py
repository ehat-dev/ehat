from __future__ import annotations

import logging

from _pytest.fixtures import FixtureRequest
from ehat_semantics.query.query_parser import EhatQueryParser
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import (
    assert_str_snapshot_equal,
)
from ehat_semantics.toolkit.ehat_logging.pretty_print import PrettyFormatDictOption, ehat_pformat_dict

from ehat.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from ehat.dataflow.dataflow_plan_analyzer import DataflowPlanAnalyzer

logger = logging.getLogger(__name__)


def test_shared_metric_query(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    column_association_resolver: ColumnAssociationResolver,
    dataflow_plan_builder: DataflowPlanBuilder,
    query_parser: EhatQueryParser,
) -> None:
    """For a known case, test that a metric computation node is identified as a common branch.

    A query for `bookings` and `bookings_per_booker` should have the computation for `bookings` as a common branch in
    the dataflow plan.
    """
    parse_result = query_parser.parse_and_validate_query(
        metric_names=("bookings", "bookings_per_booker"),
        group_by_names=("metric_time",),
    )
    dataflow_plan = dataflow_plan_builder.build_plan(parse_result.query_spec, optimizations=frozenset())

    obj_dict = {
        "dataflow_plan": dataflow_plan.structure_text(),
    }

    common_branch_leaf_nodes = DataflowPlanAnalyzer.find_common_branches(dataflow_plan)
    for i, common_branch_leaf_node in enumerate(sorted(common_branch_leaf_nodes)):
        obj_dict[f"common_branch_{i}"] = common_branch_leaf_node.structure_text()

    assert_str_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        snapshot_id="result",
        snapshot_str=ehat_pformat_dict(
            obj_dict=obj_dict,
            format_option=PrettyFormatDictOption(
                preserve_raw_strings=True,
                pad_items_with_newlines=True,
            ),
        ),
    )
