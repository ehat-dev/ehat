"""Tests `pick_one` of entities, from loading the YAML to validating the manifest."""
from __future__ import annotations

import logging
from typing import Sequence

import pytest

from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from tests_ehat_semantic_interfaces.example_project_configuration import (
    EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
)

logger = logging.getLogger(__name__)

_LATEST = "{name: latest_shipment, max_by: shipped_at}"


def _parse(
    pick_one: str = _LATEST,
    order_entity: str = "name: order, type: foreign, expr: order_id",
    other_entities: str = "{name: shipment, type: primary, expr: shipment_id}, {name: carrier, type: foreign}",
    model_field: str = "description: All shipments",
    other_dimensions: str = "{name: status, type: categorical}",
    returns_entity: str = "{name: order, type: foreign}",
    returns_dimension: str = "reason",
) -> PydanticSemanticManifest:
    contents = f"""\
semantic_model:
  name: orders
  node_relation: {{schema_name: some_schema, alias: orders}}
  entities: [{{name: order, type: primary, expr: order_id}}]
  defaults: {{agg_time_dimension: ordered_at}}
  measures: [{{name: order_count, agg: sum, expr: "1", create_metric: true}}]
  dimensions:
    - {{name: channel, type: categorical}}
    - {{name: ordered_at, type: time, type_params: {{time_granularity: day}}}}
---
semantic_model:
  name: shipments
  {model_field}
  node_relation: {{schema_name: some_schema, alias: shipments}}
  entities:
    - {{{order_entity}, pick_one: [{pick_one}]}}
    - {other_entities.replace("}, {", "}" + chr(10) + "    - {")}
  dimensions:
    - {{name: shipped_at, type: time, type_params: {{time_granularity: day}}}}
    - {other_dimensions.replace("}, {", "}" + chr(10) + "    - {")}
---
semantic_model:
  name: returns
  node_relation: {{schema_name: some_schema, alias: returns}}
  entities: [{{name: return, type: primary, expr: return_id}}, {returns_entity}]
  dimensions: [{{name: {returns_dimension}, type: categorical}}]
"""
    return parse_yaml_files_to_validation_ready_semantic_manifest(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, YamlConfigFile(filepath="shop.yaml", contents=contents)]
    ).semantic_manifest


def _find_errors(manifest: PydanticSemanticManifest) -> Sequence[str]:
    """Return the messages including the description of where the error is."""
    result = SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(manifest)
    return [error.as_readable_str() for error in result.errors]


def _check_has_error(manifest: PydanticSemanticManifest, expected_text: str) -> None:
    errors = [error for error in _find_errors(manifest) if expected_text in error]
    if len(errors) != 1 or "in semantic model `shipments` in file `shop.yaml`" not in errors[0]:
        pytest.fail(f"Expected one error with {expected_text!r}, got {errors or _find_errors(manifest)}")


def test_valid_picks() -> None:
    """They are kept in the JSON, which is the format that dbt writes. Names of fields can be in upper case."""
    manifest = _parse(
        pick_one="{name: latest_shipment, max_by: Shipped_at}, "
        "{name: first_lost, min_by: carrier, where: \"Status = 'Lost'\"}, "
        # A field of `returns`, but that one is `return__reason`.
        "{name: reason, max_by: shipped_at}"
    )
    manifest = PydanticSemanticManifest.parse_raw(manifest.json())
    errors = _find_errors(manifest)
    if errors:
        pytest.fail(f"Got {errors}")
    picks = [
        (pick.name, pick.max_by, pick.min_by, pick.where) for pick in manifest.semantic_models[1].entities[0].pick_one
    ]
    if picks != [
        ("latest_shipment", "shipped_at", None, None),
        ("first_lost", None, "carrier", "Status = 'Lost'"),
        ("reason", "shipped_at", None, None),
    ]:
        pytest.fail(f"Got {picks}")


@pytest.mark.parametrize(
    "pick_one, message",
    (
        pytest.param(
            "{name: latest_shipment}",
            "`latest_shipment` needs `max_by` or `min_by`, to choose if one `order` has several `shipments`.",
            id="no_order",
        ),
        pytest.param(
            "{name: lost, where: status = 'lost'}",
            "`lost` needs `max_by` or `min_by`, to choose if one `order` has several `shipments` where "
            "`status = 'lost'`.",
            id="no_order_with_condition",
        ),
        pytest.param(
            "{name: latest_shipment, max_by: shipped_at, min_by: shipped_at}",
            "`latest_shipment` has `max_by` and `min_by`. Keep one.",
            id="two_orders",
        ),
        pytest.param(
            "{name: latest_shipment, max_by: shiped_at}",
            "`shiped_at` isn't a field of `shipments`. Fields: shipped_at, status, shipment, carrier.",
            id="unknown_field",
        ),
        pytest.param(
            f"{_LATEST}, {_LATEST}", "`order__latest_shipment` is already defined in `shipments`.", id="same_pick"
        ),
        pytest.param(
            "{name: shipments, max_by: shipped_at}",
            "`order__shipments` is already defined in `shipments`.",
            id="name_of_collection",
        ),
        pytest.param(
            "{name: channel, max_by: shipped_at}", "`order__channel` is already defined in `orders`.", id="field"
        ),
        pytest.param(
            "{name: status, max_by: shipped_at}",
            "`status` in `pick_one` is also a field of `shipments`. Use another name.",
            id="own_field",
        ),
        pytest.param(
            "{name: carrier, max_by: shipped_at}",
            "`carrier` can't be used in `pick_one`, as it's an entity in `shipments`.",
            id="name_of_entity",
        ),
        pytest.param(
            "{name: martian_week, max_by: shipped_at}",
            "`martian_week` can't be used in `pick_one`, as it's a custom granularity.",
            id="name_of_custom_granularity",
        ),
        pytest.param("{name: day, max_by: shipped_at}", "`day` in `pick_one` isn't a valid name.", id="reserved_name"),
    ),
)
def test_invalid_pick(pick_one: str, message: str) -> None:  # noqa: D103
    _check_has_error(_parse(pick_one=pick_one), message)


@pytest.mark.parametrize("entity_type", ("primary", "unique"))
def test_entity_with_one_row(entity_type: str) -> None:  # noqa: D103
    manifest = _parse(
        order_entity=f"name: order, type: {entity_type}, expr: order_id",
        other_entities="{name: carrier, type: foreign}",
    )
    _check_has_error(
        manifest, "`shipments` already has one row for each `order`, so there is nothing to pick for `latest_shipment`."
    )


@pytest.mark.parametrize(
    "order_entity, other_entities, other_dimensions, message",
    (
        pytest.param(
            "name: order, type: foreign",
            "{name: carrier, type: foreign}",
            "{name: status, type: categorical}",
            "`shipments` needs a primary or unique entity with a column, to break ties in `latest_shipment`.",
            id="no_key",
        ),
        pytest.param(
            "name: order, type: foreign",
            "{name: shipment, type: primary}",
            "{name: part, type: categorical, is_partition: true}",
            "`pick_one` can't be used, as `shipments` has partitions.",
            id="partitions",
        ),
        pytest.param(
            "name: order, type: foreign",
            "{name: shipment, type: natural}",
            "{name: valid_from, type: time, type_params: {time_granularity: day, validity_params: {is_start: true}}}, "
            "{name: valid_to, type: time, type_params: {time_granularity: day, validity_params: {is_end: true}}}",
            "`pick_one` can't be used, as `shipments` has rows that are only valid for a period.",
            id="validity_window",
        ),
        pytest.param(
            "name: order, type: natural",
            "{name: shipment, type: primary}",
            "{name: status, type: categorical}",
            "`order` has the type `natural`, but only a foreign entity can have `pick_one`.",
            id="natural",
        ),
    ),
)
def test_unsupported_models(  # noqa: D103
    order_entity: str, other_entities: str, other_dimensions: str, message: str
) -> None:
    model_field = "primary_entity: delivery" if "shipment" not in other_entities else "description: All shipments"
    _check_has_error(
        _parse(
            order_entity=order_entity,
            other_entities=other_entities,
            other_dimensions=other_dimensions,
            model_field=model_field,
        ),
        message,
    )


@pytest.mark.parametrize(
    "returns_entity, returns_dimension",
    (
        pytest.param("{name: order, type: foreign, related_name: latest_shipment}", "reason", id="related_name"),
        pytest.param("{name: order, type: unique}", "latest_shipment", id="field"),
        # A query with `first_order__latest_shipment` would have the same problem.
        pytest.param(
            "{name: order, role: first_order, type: foreign, related_name: latest_shipment}", "reason", id="role"
        ),
    ),
)
def test_name_in_other_model(returns_entity: str, returns_dimension: str) -> None:  # noqa: D103
    _check_has_error(
        _parse(returns_entity=returns_entity, returns_dimension=returns_dimension),
        "`order__latest_shipment` is already defined in `returns`.",
    )


def test_same_name_for_different_entities() -> None:
    """Both `order__latest_shipment` and `carrier__latest_shipment` are clear."""
    manifest = _parse(
        other_entities=f"{{name: shipment, type: primary}}, {{name: carrier, type: foreign, pick_one: [{_LATEST}]}}"
    )
    errors = _find_errors(manifest)
    if errors:
        pytest.fail(f"Got {errors}")
