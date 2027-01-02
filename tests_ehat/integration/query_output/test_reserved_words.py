"""Result checks for column names that are also words in SQL."""

from __future__ import annotations

import logging

import pytest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlEngine
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.elements.entity import PydanticEntity
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.type_enums import EntityType
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.parametrize("optimization_level", list(SqlOptimizationLevel), ids=lambda level: level.value)
@pytest.mark.parametrize("entity_name", ["order", "end", "true", "user"])
def test_entity_named_like_sql_word(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    entity_name: str,
    optimization_level: SqlOptimizationLevel,
) -> None:
    """Group, filter, and sort by an entity that has the same values as `user`, but another name."""
    manifest = simple_semantic_manifest.copy(deep=True)
    if entity_name != "user":
        visits_source = next(model for model in manifest.semantic_models if model.name == "visits_source")
        visits_source.entities.append(PydanticEntity(name=entity_name, type=EntityType.FOREIGN, expr="user_id"))
    engine = EhatEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client)
    result = engine.query(
        EhatQueryRequest.create(
            metric_names=("visits",),
            group_by_names=(entity_name,),
            where_constraints=(f"{{{{ Entity('{entity_name}') }}}} IN ('u0004114', 'u0005432')",),
            order_by_names=(f"-{entity_name}",),
            sql_optimization_level=optimization_level,
        )
    ).result_df
    if result is None:
        pytest.fail("Expected a result")
    expected_rows = (("u0005432", 2), ("u0004114", 3))
    column_names = tuple(result.column_names)
    if it_helpers.sql_client.sql_engine_type is SqlEngine.SNOWFLAKE:
        # For a word that is reserved in Snowflake, SQLAlchemy gives the name in upper case.
        column_names = (column_names[0].lower(), *column_names[1:])
    if column_names != (entity_name, "visits") or result.rows != expected_rows:
        pytest.fail(f"{column_names=} {result.rows=} {expected_rows=}")
