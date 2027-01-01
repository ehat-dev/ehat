from __future__ import annotations

import logging
from typing import AbstractSet, Mapping

import pytest
from ehat_semantics.errors.error_classes import UnsupportedEngineFeatureError
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from sqlalchemy import create_engine

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlEngine
from ehat.sql.render.big_query import BigQuerySqlPlanRenderer
from ehat.sql.render.clickhouse import ClickHouseSqlPlanRenderer
from ehat.sql.render.databricks import DatabricksSqlPlanRenderer
from ehat.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from ehat.sql.render.postgres import PostgresSQLSqlPlanRenderer
from ehat.sql.render.redshift import RedshiftSqlPlanRenderer
from ehat.sql.render.snowflake import SnowflakeSqlPlanRenderer
from ehat.sql.render.sql_plan_renderer import SqlPlanRenderer
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.type_enums import AggregationType
from tests_ehat.fixtures.sql_clients.sqlalchemy_client import SqlAlchemyBasedSqlClient

logger = logging.getLogger(__name__)

_RENDERERS: Mapping[SqlEngine, SqlPlanRenderer] = {
    SqlEngine.BIGQUERY: BigQuerySqlPlanRenderer(),
    SqlEngine.CLICKHOUSE: ClickHouseSqlPlanRenderer(),
    SqlEngine.DATABRICKS: DatabricksSqlPlanRenderer(),
    SqlEngine.DUCKDB: DuckDbSqlPlanRenderer(),
    SqlEngine.POSTGRES: PostgresSQLSqlPlanRenderer(),
    SqlEngine.REDSHIFT: RedshiftSqlPlanRenderer(),
    SqlEngine.SNOWFLAKE: SnowflakeSqlPlanRenderer(),
}
_DISCRETE_PERCENTILE_METRICS = frozenset({"fire_response_seconds_p90_discrete"})


def _metrics_with_percentiles(manifest: PydanticSemanticManifest) -> AbstractSet[str]:
    """Metrics that need a median or percentile, directly or through the metrics they are built from."""
    names = {
        metric.name
        for metric in manifest.metrics
        if metric.type_params.metric_aggregation_params is not None
        and metric.type_params.metric_aggregation_params.agg in (AggregationType.MEDIAN, AggregationType.PERCENTILE)
    }
    while True:
        built_from_them = {
            metric.name for metric in manifest.metrics if names.intersection(item.name for item in metric.input_metrics)
        }
        if built_from_them <= names:
            return names
        names |= built_from_them


@pytest.mark.parametrize("sql_engine", tuple(SqlEngine), ids=lambda sql_engine: sql_engine.value)
@pytest.mark.duckdb_only
def test_everything_compiles(sf_civic_manifest: PydanticSemanticManifest, sql_engine: SqlEngine) -> None:
    """Every metric and saved query compiles for every engine, except percentiles the engine doesn't have."""
    # Nothing is run, so the connection doesn't have to match the SQL dialect.
    connection = create_engine("duckdb://")
    engine = EhatEngine(
        semantic_manifest_lookup=SemanticManifestLookup(sf_civic_manifest),
        sql_client=SqlAlchemyBasedSqlClient(
            engine=connection,
            sql_engine_type=sql_engine,
            sql_plan_renderer=_RENDERERS[sql_engine],
            dry_run_engine=connection,
        ),
    )
    refused = set()
    for metric in sf_civic_manifest.metrics:
        try:
            engine.explain(EhatQueryRequest.create(metric_names=(metric.name,), group_by_names=("metric_time",)))
        except UnsupportedEngineFeatureError:
            refused.add(metric.name)
    refused_saved_queries = set()
    for saved_query in sf_civic_manifest.saved_queries:
        try:
            engine.explain(EhatQueryRequest.create(saved_query_name=saved_query.name))
        except UnsupportedEngineFeatureError:
            refused_saved_queries.add(saved_query.name)

    expected_refused: AbstractSet[str] = frozenset()
    if sql_engine is SqlEngine.BIGQUERY:
        expected_refused = _metrics_with_percentiles(sf_civic_manifest)
    elif sql_engine in (SqlEngine.CLICKHOUSE, SqlEngine.DATABRICKS, SqlEngine.REDSHIFT):
        expected_refused = _DISCRETE_PERCENTILE_METRICS
    assert refused == expected_refused
    assert refused_saved_queries == {
        saved_query.name
        for saved_query in sf_civic_manifest.saved_queries
        if expected_refused & set(saved_query.query_params.metrics)
    }
