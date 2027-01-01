from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta
from functools import partial
from typing import Mapping, Sequence

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.toolkit.ehat_logging.pretty_print import PrettyFormatDictOption, ehat_pformat_dict
from sqlalchemy import create_engine

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatExplainResult, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient, SqlEngine
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat.sql.render.redshift import RedshiftSqlPlanRenderer
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture, SemanticManifestSetup
from tests_ehat.fixtures.sql_clients.sqlalchemy_ddl_client import SqlAlchemyDDLSqlClient
from tests_ehat.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)


def _explain_one_query(ehat_engine: EhatEngine) -> str:
    explain_result: EhatExplainResult = ehat_engine.explain(EhatQueryRequest.create(saved_query_name="p0_booking"))
    return explain_result.sql_statement.sql


def test_default_optimizations() -> None:
    """All dataflow plan optimizations are applied to a query by default on an engine that they were tested on."""
    if EhatQueryRequest.create(metric_names=("bookings",)).dataflow_plan_optimizations is not None:
        pytest.fail("A request should leave the choice of optimizations to the engine")
    engine_to_optimizations = {
        engine: DataflowPlanOptimization.default_optimizations(engine.features) for engine in SqlEngine
    }
    expected = {engine: frozenset(DataflowPlanOptimization) for engine in SqlEngine}
    expected[SqlEngine.REDSHIFT] = frozenset((DataflowPlanOptimization.SOURCE_SCAN,))
    if engine_to_optimizations != expected:
        pytest.fail(f"Unexpected default optimizations: {engine_to_optimizations}")


def test_explain_on_an_untested_engine(simple_semantic_manifest_lookup: SemanticManifestLookup) -> None:
    """A query on Redshift only gets the optimizations that are applied by default there."""
    # The queries aren't run, so any database will do.
    duckdb_engine = create_engine("duckdb://")
    redshift_client = SqlAlchemyDDLSqlClient(
        engine=duckdb_engine,
        sql_engine_type=SqlEngine.REDSHIFT,
        sql_plan_renderer=RedshiftSqlPlanRenderer(),
        dry_run_engine=duckdb_engine,
    )
    engine = EhatEngine(semantic_manifest_lookup=simple_semantic_manifest_lookup, sql_client=redshift_client)
    default_sql, source_scan_sql, all_sql = (
        engine.explain(
            EhatQueryRequest.create(
                metric_names=("trailing_2_months_revenue",),
                group_by_names=("metric_time",),
                dataflow_plan_optimizations=optimizations,
            )
        ).sql_statement.sql
        for optimizations in (
            None,
            frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
            DataflowPlanOptimization.all_optimizations(),
        )
    )
    if default_sql != source_scan_sql:
        pytest.fail(f"Expected:\n{source_scan_sql}\nbut got:\n{default_sql}")
    if default_sql == all_sql:
        pytest.fail(f"The other optimizations should change this query, or the test checks nothing:\n{all_sql}")


def test_concurrent_explain_consistency(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture]
) -> None:
    """Tests that concurrent requests for the same query generate the same SQL.

    Prior to consistency fixes for ID generation, this test would fail due to issues with sequentially numbered aliases.
    """
    ehat_engine = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].ehat_engine

    request_count = 4
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures: Sequence[Future] = [executor.submit(_explain_one_query, ehat_engine) for _ in range(request_count)]
        results = [future.result() for future in futures]
        for result in results:
            assert result == results[0], "Expected only one unique result / results to be the same"


def _explain_bookings_for_day(engine: EhatEngine, day_offset: int) -> str:
    day = datetime(2020, 1, 1) + timedelta(days=day_offset)
    result = engine.explain(
        EhatQueryRequest.create(
            metric_names=("bookings",),
            time_constraint_start=day,
            time_constraint_end=day,
        )
    )
    return result.sql_statement.sql


def test_explain_output_data_set_cache_is_bounded(
    simple_semantic_manifest_lookup: SemanticManifestLookup,
    sql_client: SqlClient,
) -> None:
    """Distinct queries fill the LRU without evicting any source nodes."""
    cache_limit = 10
    engine = EhatEngine(
        semantic_manifest_lookup=simple_semantic_manifest_lookup,
        sql_client=sql_client,
        max_cached_output_data_sets=cache_limit,
    )
    builder = engine._dataflow_plan_builder
    resolver = builder._node_data_set_resolver
    retained = dict(resolver._retained_output_data_set_cache)
    assert retained.keys() == set(builder._source_node_set.all_nodes)

    for day_offset in range(3 * cache_limit):
        _explain_bookings_for_day(engine, day_offset)
        assert len(resolver._lru_output_data_set_cache._cache_dict) <= cache_limit

    assert len(resolver._lru_output_data_set_cache._cache_dict) == cache_limit
    assert resolver._retained_output_data_set_cache == retained


def test_explain_sql_with_output_data_set_eviction(
    simple_semantic_manifest_lookup: SemanticManifestLookup,
    sql_client: SqlClient,
) -> None:
    """A one-entry cache produces the same SQL as the default under concurrent eviction."""
    default_engine = EhatEngine(semantic_manifest_lookup=simple_semantic_manifest_lookup, sql_client=sql_client)
    small_cache_engine = EhatEngine(
        semantic_manifest_lookup=simple_semantic_manifest_lookup,
        sql_client=sql_client,
        max_cached_output_data_sets=1,
    )
    day_offsets = range(20)
    expected = [_explain_bookings_for_day(default_engine, day_offset) for day_offset in day_offsets]

    with ThreadPoolExecutor(max_workers=4) as executor:
        actual = list(executor.map(partial(_explain_bookings_for_day, small_cache_engine), day_offsets))

    assert actual == expected


@pytest.mark.sql_engine_snapshot
@pytest.mark.duckdb_only
def test_optimization_level(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Tests that the results of explain reflect the SQL optimization level in the request."""
    ehat_engine = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].ehat_engine

    results = {}
    for optimization_level in SqlOptimizationLevel:
        # Skip lower optimization levels as they are generally not used.
        if optimization_level <= SqlOptimizationLevel.O3:
            continue

        explain_result: EhatExplainResult = ehat_engine.explain(
            EhatQueryRequest.create(
                metric_names=("bookings", "views"),
                group_by_names=("metric_time", "listing__country_latest"),
                sql_optimization_level=optimization_level,
            )
        )
        results[optimization_level.value] = explain_result.sql_statement.without_descriptions.sql

    assert_str_snapshot_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        snapshot_id="result",
        snapshot_str=ehat_pformat_dict(
            description=None,
            obj_dict=results,
            format_option=PrettyFormatDictOption(preserve_raw_strings=True, pad_items_with_newlines=True),
        ),
        expectation_description=f"The result for {SqlOptimizationLevel.O5} should be SQL uses a CTE.",
    )
