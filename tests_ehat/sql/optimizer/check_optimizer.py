from __future__ import annotations

import logging
from typing import Optional

from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import assert_str_snapshot_equal
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat
from ehat_semantics.toolkit.string_helpers import ehat_indent

from ehat.sql.optimizer.sql_query_plan_optimizer import SqlPlanOptimizer
from ehat.sql.render.sql_plan_renderer import SqlPlanRenderer
from ehat.sql.sql_plan import SqlPlan
from ehat.sql.sql_select_node import SqlSelectStatementNode

logger = logging.getLogger(__name__)


def assert_optimizer_result_snapshot_equal(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    optimizer: SqlPlanOptimizer,
    sql_plan_renderer: SqlPlanRenderer,
    select_statement: SqlSelectStatementNode,
    expectation_description: Optional[str] = None,
) -> None:
    """Helper to assert that the SQL snapshot of the optimizer result is the same as the stored one."""
    sql_before_optimizing = sql_plan_renderer.render_sql_plan(SqlPlan(select_statement)).sql
    logger.debug(
        LazyFormat(
            "Optimizing SELECT statement",
            select_statement=select_statement.structure_text(),
            sql_before_optimizing=sql_before_optimizing,
        )
    )

    column_pruned_select_node = optimizer.optimize(select_statement)
    sql_after_optimizing = sql_plan_renderer.render_sql_plan(SqlPlan(column_pruned_select_node)).sql
    logger.debug(
        LazyFormat(
            "Optimized SQL",
            sql_before_optimizing=sql_before_optimizing,
            sql_after_optimizing=sql_after_optimizing,
        )
    )
    snapshot_str = "\n".join(
        [
            "optimizer:",
            ehat_indent(optimizer.__class__.__name__),
            "",
            "sql_before_optimizing:",
            ehat_indent(sql_before_optimizing),
            "",
            "sql_after_optimizing:",
            ehat_indent(sql_after_optimizing),
        ]
    )
    assert_str_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        snapshot_id="result",
        snapshot_str=snapshot_str,
        expectation_description=expectation_description,
    )
