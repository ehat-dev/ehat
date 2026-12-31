from __future__ import annotations

import logging

from _pytest.fixtures import FixtureRequest
from ehat_semantics.query.query_parser import EhatQueryParser
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from tests_ehat.dataflow.optimizer.source_scan.source_scan_optimizer_helpers import check_source_scan_optimization

logger = logging.getLogger(__name__)


def test_metrics_with_and_without_null_fill_values(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    query_parser: EhatQueryParser,
    dataflow_plan_builder: DataflowPlanBuilder,
) -> None:
    """Tests combining 2 metrics from a single source where one uses a null-fill value."""
    check_source_scan_optimization(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_parser.parse_and_validate_query(
            metric_names=["booking_value", "bookings_fill_nulls_with_0_without_time_spine"],
            group_by_names=["metric_time"],
        ).query_spec,
        expected_num_sources_in_unoptimized=2,
        expected_num_sources_in_optimized=1,
    )
