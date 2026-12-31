from __future__ import annotations

from typing import Optional

from _pytest.fixtures import FixtureRequest
from ehat_semantics.dag.ehat_dag import DagId
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import (
    assert_plan_snapshot_text_equal,
    assert_snapshot_text_equal,
    make_schema_replacement_function,
)

from ehat.protocols.sql_client import SqlClient
from ehat.sql.render.sql_plan_renderer import DefaultSqlPlanRenderer
from ehat.sql.sql_plan import SqlPlan, SqlPlanNode
from tests_ehat.fixtures.setup_fixtures import check_sql_engine_snapshot_marker
from tests_ehat.snapshot_utils import (
    _EXCLUDE_TABLE_ALIAS_REGEX,
    SQL_ENGINE_HEADER_NAME,
)


def assert_default_rendered_sql_equal(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    plan_id: str,
    sql_plan_node: SqlPlanNode,
    expectation_description: Optional[str] = None,
) -> None:
    """Helper function to render a select statement and compare with the one saved as a file."""
    sql_query_plan = SqlPlan(render_node=sql_plan_node, plan_id=DagId.from_str(plan_id))
    rendered_sql = DefaultSqlPlanRenderer().render_sql_plan(sql_query_plan).sql

    assert_plan_snapshot_text_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        plan=sql_query_plan,
        plan_snapshot_text=rendered_sql,
        plan_snapshot_file_extension=".sql",
        incomparable_strings_replacement_function=make_schema_replacement_function(
            system_schema=ehat_test_configuration.ehat_system_schema,
            source_schema=ehat_test_configuration.ehat_source_schema,
        ),
        expectation_description=expectation_description,
    )


def assert_rendered_sql_equal(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    plan_id: str,
    sql_plan_node: SqlPlanNode,
    sql_client: SqlClient,
    expectation_description: Optional[str] = None,
) -> None:
    """Helper function to render a select statement and compare with the one saved as a file."""
    sql_query_plan = SqlPlan(render_node=sql_plan_node, plan_id=DagId.from_str(plan_id))

    assert_rendered_sql_from_plan_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        sql_query_plan=sql_query_plan,
        sql_client=sql_client,
        expectation_description=expectation_description,
    )


def assert_rendered_sql_from_plan_equal(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sql_query_plan: SqlPlan,
    sql_client: SqlClient,
    expectation_description: Optional[str] = None,
) -> None:
    """Similar to assert_rendered_sql_equal, but takes in a SQL query plan."""
    check_sql_engine_snapshot_marker(request)

    rendered_sql = sql_client.sql_plan_renderer.render_sql_plan(sql_query_plan).sql

    sql_engine = sql_client.sql_engine_type
    assert_snapshot_text_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        group_id=sql_query_plan.__class__.__name__,
        snapshot_id=sql_query_plan.dag_id.id_str,
        snapshot_text=rendered_sql,
        snapshot_file_extension=".sql",
        incomparable_strings_replacement_function=make_schema_replacement_function(
            system_schema=ehat_test_configuration.ehat_system_schema,
            source_schema=ehat_test_configuration.ehat_source_schema,
        ),
        exclude_line_regex=_EXCLUDE_TABLE_ALIAS_REGEX,
        additional_sub_directories_for_snapshots=(sql_engine.value,),
        additional_header_fields={SQL_ENGINE_HEADER_NAME: sql_engine.value},
        expectation_description=expectation_description,
    )


def assert_sql_plan_text_equal(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sql_query_plan: SqlPlan,
    expectation_description: Optional[str] = None,
) -> None:
    assert_plan_snapshot_text_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        plan=sql_query_plan,
        plan_snapshot_text=sql_query_plan.structure_text(),
        incomparable_strings_replacement_function=make_schema_replacement_function(
            system_schema=ehat_test_configuration.ehat_system_schema,
            source_schema=ehat_test_configuration.ehat_source_schema,
        ),
        expectation_description=expectation_description,
    )
