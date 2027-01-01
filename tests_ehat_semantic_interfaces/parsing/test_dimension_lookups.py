"""Tests loading the `lookups` of a dimension from YAML and JSON."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence

import pytest

from ehat_semantic_interfaces.implementations.elements.dimension import PydanticDimensionLookup
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.transformations.names import LowerCaseNamesRule
from ehat_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from tests_ehat_semantic_interfaces.example_project_configuration import (
    EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
)

logger = logging.getLogger(__name__)

_LOOKUPS = (
    "{name: has_gift, exists: Order__Tags, where: \"Tag_Name = 'Gift'\"}",
    "{name: latest_status, rows: order__shipments, field: Status, max_by: shipped_at}",
    "{name: first_status, rows: order__shipments, field: status, min_by: shipped_at, where: is_lost}",
)


def _load(lookups: Sequence[str]) -> PydanticSemanticManifest:
    contents = f"""\
semantic_model:
  name: orders
  node_relation: {{schema_name: some_schema, alias: orders}}
  defaults: {{agg_time_dimension: ds}}
  entities: [{{name: order, type: primary, expr: order_id}}]
  dimensions:
    - {{name: ds, type: time, type_params: {{time_granularity: day}}}}
    - {{name: kind, type: categorical, lookups: [{", ".join(lookups)}], expr: some_sql}}
    - {{name: status, type: categorical}}
  measures: [{{name: order_count, agg: sum, expr: "1"}}]
---
metric:
  name: orders
  type: cumulative
  type_params: {{measure: order_count}}
"""
    result = parse_yaml_files_to_validation_ready_semantic_manifest(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, YamlConfigFile(filepath="shop.yaml", contents=contents)]
    )
    if result.issues.has_blocking_issues:
        pytest.fail(f"Got {result.issues}")
    return result.semantic_manifest


def test_yaml_and_json() -> None:
    """All settings are still there after a round trip, and names are in lower case. The condition isn't changed."""
    manifest = _load(_LOOKUPS)
    for loaded_manifest in (manifest, PydanticSemanticManifest.parse_raw(manifest.json())):
        if loaded_manifest != manifest:
            pytest.fail("The manifest from JSON isn't the same")
        _, kind, status = loaded_manifest.semantic_models[0].dimensions
        if kind.expr != "some_sql" or status.lookups != ():
            pytest.fail(f"Unexpected dimensions: {kind} and {status}")
        expected_lookups = (
            PydanticDimensionLookup(name="has_gift", exists="order__tags", where="Tag_Name = 'Gift'"),
            PydanticDimensionLookup(name="latest_status", rows="order__shipments", field="status", max_by="shipped_at"),
            PydanticDimensionLookup(
                name="first_status", rows="order__shipments", field="status", min_by="shipped_at", where="is_lost"
            ),
        )
        if kind.lookups != expected_lookups:
            pytest.fail(f"Expected {expected_lookups}, got {kind.lookups}")
        errors = (
            SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(loaded_manifest).errors
        )
        if errors:
            pytest.fail(f"Got {errors}")


def test_json_without_lookups() -> None:
    """JSON from before there were lookups can still be loaded."""
    manifest = _load(())
    values = json.loads(manifest.json())
    for dimension in values["semantic_models"][0]["dimensions"]:
        del dimension["lookups"]
    if PydanticSemanticManifest.parse_raw(json.dumps(values)) != manifest:
        pytest.fail("The manifest without `lookups` isn't the same")


def test_lower_case_of_manifest_from_json() -> None:
    """A manifest that isn't from YAML can have names in upper case."""
    manifest = _load(())
    lookups = (
        PydanticDimensionLookup(name="Has_Gift", exists="ORDER__TAGS"),
        PydanticDimensionLookup(name="STATUS_2", rows="Order__Shipments", field="Status", min_by="Shipped_At"),
    )
    manifest.semantic_models[0].dimensions[1].lookups = lookups
    dimension = LowerCaseNamesRule.transform_model(manifest).semantic_models[0].dimensions[1]
    expected_lookups = (
        PydanticDimensionLookup(name="has_gift", exists="order__tags"),
        PydanticDimensionLookup(name="status_2", rows="order__shipments", field="status", min_by="shipped_at"),
    )
    if dimension.lookups != expected_lookups:
        pytest.fail(f"Expected {expected_lookups}, got {dimension.lookups}")


def test_generated_metric_name() -> None:
    """A metric that's created for a measure gets another name if a lookup has it, as both are read in one SELECT."""
    (generated_name,) = {metric.name for metric in _load(()).metrics} - {"orders"}
    names = {metric.name for metric in _load((f"{{name: {generated_name}, exists: order__tags}}",)).metrics}
    if generated_name in names or len(names) != 2:
        pytest.fail(f"Expected another name than {generated_name}, got {names}")


@pytest.mark.parametrize(
    "lookup", ("{exists: order__tags}", "{name: has__gift, exists: order__tags}", "{name: a_b, sum: c}")
)
def test_invalid_yaml(lookup: str) -> None:
    """A name is required, and there are no other settings."""
    with pytest.raises(Exception, match="(?s)Failed validating.*lookups"):
        _load((lookup,))
