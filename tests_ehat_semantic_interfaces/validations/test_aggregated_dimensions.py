"""Tests the definition of dimensions that are calculated from many rows, from loading the YAML to the validation."""

from __future__ import annotations

import logging
from collections.abc import Sequence

import pytest

from ehat_semantic_interfaces.implementations.elements.dimension import PydanticDimensionAggregation
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import (
    SemanticManifestBuildResult,
    parse_yaml_files_to_validation_ready_semantic_manifest,
)
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.type_enums import DimensionAggregationType
from ehat_semantic_interfaces.validations.aggregated_dimensions import AggregatedDimensionRule
from ehat_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from ehat_semantic_interfaces.validations.validator_helpers import SemanticManifestValidationException
from tests_ehat_semantic_interfaces.example_project_configuration import (
    EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
)

logger = logging.getLogger(__name__)

_IS_GIFT = "{name: is_gift, type: categorical, expr: tag_name = 'gift', aggregation: {per: order, agg: any}}"
_TIME = "type: time, type_params: {time_granularity: day}"
_YAML = """
semantic_model:
  name: tags
  node_relation: {schema_name: shop, alias: tags}
  defaults: {agg_time_dimension: tagged_at}
  entities:
    - {name: tag, type: primary, expr: tag_id}
    - {name: order, type: foreign, expr: order_id}
    - {name: customer, role: buyer, type: foreign, expr: buyer_id}
  dimensions:
    - {name: tagged_at, type: time, type_params: {time_granularity: day}}
    - $dimension
---
semantic_model:
  name: orders
  node_relation: {schema_name: shop, alias: orders}
  entities: [{name: order, type: primary, expr: order_id}]
---
semantic_model:
  name: customers
  node_relation: {schema_name: shop, alias: customers}
  entities: [{name: customer, type: primary, expr: customer_id}]
---
metric:
  name: tag_count
  type: simple
  type_params:
    expr: tag_id
    metric_aggregation_params: {semantic_model: tags, agg: count, agg_time_dimension: tagged_at}
"""


def _build(dimension: str, old: str = "", new: str = "") -> SemanticManifestBuildResult:
    yaml = _YAML.replace("$dimension", dimension)
    if old not in yaml:
        pytest.fail(f"{old} isn't in the YAML")
    return parse_yaml_files_to_validation_ready_semantic_manifest(
        [
            EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
            YamlConfigFile(filepath="shop.yaml", contents=yaml.replace(old, new) if old else yaml),
        ],
        apply_transformations=False,
    )


def _find_problems(manifest: PydanticSemanticManifest) -> Sequence[str]:
    """Return the messages of the rule, which also have to be errors in the full validation."""
    messages = [issue.message for issue in AggregatedDimensionRule.validate_manifest(manifest)]
    result = SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(manifest)
    assert set(messages) <= {error.message for error in result.errors}
    return messages


@pytest.mark.parametrize(
    "dimension",
    (
        _IS_GIFT,
        "{name: number_of_tags, type: categorical, aggregation: {per: order, agg: count}}",
        "{name: gifts, type: categorical, aggregation: {per: order, agg: count, where: tag_name = 'gift'}}",
        "{name: names, type: categorical, expr: tag_name, aggregation: {per: order, agg: count_distinct}}",
        # The `expr` is the name by default.
        "{name: weight, type: categorical, aggregation: {per: order, agg: sum}}",
        "{name: average_weight, type: categorical, expr: weight, aggregation: {per: order, agg: average}}",
        "{name: median_weight, type: categorical, expr: weight, aggregation: {per: order, agg: median}}",
        "{name: p90, type: categorical, expr: weight, aggregation: {per: order, agg: percentile, percentile: 0.9}}",
        f"{{name: first_tagged_at, {_TIME}, expr: tagged_at, aggregation: {{per: order, agg: min}}}}",
        f"{{name: last_tagged_at, {_TIME}, expr: tagged_at, aggregation: {{per: order, agg: MAX}}}}",
        "{name: first_tag, type: categorical, expr: tag_name, aggregation: {per: order, agg: min_by, order_by: tagged_at}}",
        f"{{name: last_time, {_TIME}, expr: seen_at, aggregation: {{per: order, agg: max_by, order_by: tagged_at}}}}",
        # A role, and another case.
        "{name: has_tag, type: categorical, expr: true, aggregation: {per: Buyer, agg: any}}",
    ),
)
def test_valid_dimensions(dimension: str) -> None:
    """There are no issues, also after a round trip through JSON."""
    manifest = _build(dimension).semantic_manifest
    loaded_manifest = PydanticSemanticManifest.parse_raw(manifest.json())
    assert loaded_manifest == manifest
    assert loaded_manifest.semantic_models[0].dimensions[1].aggregation is not None
    result = SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(loaded_manifest)
    assert result.all_issues == ()


def test_loaded_fields() -> None:  # noqa: D103
    dimension = (
        "{name: last_tag, type: categorical, expr: tag_name, "
        "aggregation: {per: order, agg: max_by, order_by: tagged_at, where: weight > 1}}"
    )
    (_, loaded_dimension) = _build(dimension).semantic_manifest.semantic_models[0].dimensions
    assert loaded_dimension.expr == "tag_name"
    assert loaded_dimension.aggregation == PydanticDimensionAggregation(
        per="order", agg=DimensionAggregationType.MAX_BY, order_by="tagged_at", where="weight > 1"
    )

    dimension = (
        "{name: p90, type: categorical, expr: weight, aggregation: {per: order, agg: percentile, percentile: 0.9}}"
    )
    (_, loaded_dimension) = _build(dimension).semantic_manifest.semantic_models[0].dimensions
    assert loaded_dimension.aggregation == PydanticDimensionAggregation(
        per="order", agg=DimensionAggregationType.PERCENTILE, percentile=0.9
    )


_START = "The `aggregation` of dimension `some_value` in semantic model `tags` isn't valid. "


@pytest.mark.parametrize(
    "dimension, message",
    (
        (
            "type: categorical, expr: tag_name, aggregation: {per: order, agg: max_by}",
            "`max_by` needs an `order_by`, such as the column with the time of the row.",
        ),
        (
            "type: categorical, expr: tag_name, aggregation: {per: order, agg: max, order_by: tagged_at}",
            "`max` can't have an `order_by`. That's only for `min_by` and `max_by`.",
        ),
        (
            "type: categorical, expr: tag_name, aggregation: {per: order, agg: count}",
            "`count` counts rows, so it can't have an `expr`. Use `where` to count some of them.",
        ),
        (
            "type: categorical, aggregation: {per: order, agg: any}",
            "`any` needs an `expr` with a condition, such as `tag_name = 'gift'`.",
        ),
        *(
            (
                f"{_TIME}, {expr}aggregation: {{per: order, agg: {agg}}}",
                f"`{agg}` isn't a time. Use `type: categorical`, or one of `min`, `max`, `min_by` and `max_by`.",
            )
            for agg, expr in (
                ("any", "expr: true, "),
                ("count", ""),
                ("count_distinct", ""),
                ("sum", ""),
                ("average", ""),
                ("median", ""),
            )
        ),
        (
            f"{_TIME}, aggregation: {{per: order, agg: percentile, percentile: 0.5}}",
            "`percentile` isn't a time. Use `type: categorical`, or one of `min`, `max`, `min_by` and `max_by`.",
        ),
        (
            "type: categorical, expr: weight, aggregation: {per: order, agg: percentile}",
            "`percentile` needs a `percentile`, such as `percentile: 0.9`.",
        ),
        *(
            (
                f"type: categorical, expr: weight, aggregation: {{per: order, agg: percentile, percentile: {percentile}}}",
                f"The `percentile` is {float(percentile)}, but it has to be more than 0 and less than 1, such as 0.9. Use "
                "`min` or `max` for the lowest or highest value.",
            )
            for percentile in ("0", "1", "-0.1", "90")
        ),
        *(
            (
                f"type: categorical, {settings}, percentile: 0.5}}",
                f"`{agg}` can't have a `percentile`. That's only for `agg: percentile`.",
            )
            for agg, settings in (
                ("median", "expr: weight, aggregation: {per: order, agg: median"),
                ("average", "expr: weight, aggregation: {per: order, agg: average"),
                ("count", "aggregation: {per: order, agg: count"),
                ("max_by", "expr: weight, aggregation: {per: order, agg: max_by, order_by: tagged_at"),
            )
        ),
        (
            "type: categorical, expr: tag_name, aggregation: {per: tag, agg: min}",
            "`per: tag` has to be a foreign entity of semantic model `tags`, or its role. It has `order`, `buyer`.",
        ),
        # An entity with a role only has that name.
        (
            "type: categorical, expr: tag_name, aggregation: {per: customer, agg: min}",
            "`per: customer` has to be a foreign entity of semantic model `tags`, or its role. It has `order`, `buyer`.",
        ),
    ),
)
def test_invalid_settings(dimension: str, message: str) -> None:  # noqa: D103
    assert _find_problems(_build(f"{{name: some_value, {dimension}}}").semantic_manifest) == [f"{_START}{message}"]


def test_partition_or_validity_window() -> None:
    """Such a dimension would be a date or partition of the entity, and its rows would have many versions."""
    dimension = (
        "{name: some_value, type: categorical, is_partition: true, expr: tag_name, aggregation: {per: order, agg: min}}"
    )
    assert f"{_START}The dimension can't be a partition or a part of a validity window." in _find_problems(
        _build(dimension).semantic_manifest
    )
    dimension = (
        "{name: some_value, type: time, type_params: {time_granularity: day, validity_params: {is_start: true}}, "
        "expr: tagged_at, aggregation: {per: order, agg: min}}"
    )
    assert f"{_START}The dimension can't be a partition or a part of a validity window." in _find_problems(
        _build(dimension).semantic_manifest
    )


_SOME_VALUE = (
    "{name: some_value, type: categorical, expr: tag_name, aggregation: {per: order, agg: min_by, order_by: tagged_at}}"
)


@pytest.mark.parametrize(
    "old, new, message",
    (
        (
            _SOME_VALUE,
            f"{_SOME_VALUE}\n    - {{name: region, type: categorical, is_partition: true}}",
            "Semantic model `tags` has partitions, so an entity has too many rows in it.",
        ),
        (
            _SOME_VALUE,
            f"{_SOME_VALUE}\n"
            "    - {name: valid_from, type: time, type_params: {time_granularity: day, validity_params: {is_start: true}}}\n"
            "    - {name: valid_to, type: time, type_params: {time_granularity: day, validity_params: {is_end: true}}}",
            "Semantic model `tags` has rows that are only valid for a period, so an entity has too many rows in it.",
        ),
        (
            "  entities:\n    - {name: tag, type: primary, expr: tag_id}\n",
            "  primary_entity: tag\n  entities:\n",
            "`min_by` needs a primary or unique entity with a column in semantic model `tags`, so that it's always the same "
            "row if several have the same `order_by`.",
        ),
    ),
)
def test_rows_that_cannot_be_used(old: str, new: str, message: str) -> None:  # noqa: D103
    assert f"{_START}{message}" in _find_problems(_build(_SOME_VALUE, old, new).semantic_manifest)


def test_unique_entity_for_ties() -> None:  # noqa: D103
    yaml_change = ("    - {name: tag, type: primary, expr: tag_id}\n", "    - {name: tag_row, type: unique}\n")
    manifest = _build(
        _SOME_VALUE, "  entities:\n" + yaml_change[0], "  primary_entity: tag\n  entities:\n" + yaml_change[1]
    )
    assert _find_problems(manifest.semantic_manifest) == []


@pytest.mark.parametrize(
    "old, new",
    (
        ("agg: count, agg_time_dimension: tagged_at", "agg: count, agg_time_dimension: first_tagged_at"),
        ("defaults: {agg_time_dimension: tagged_at}", "defaults: {agg_time_dimension: first_tagged_at}"),
    ),
)
def test_date_of_metric(old: str, new: str) -> None:
    """A metric needs a date of each row."""
    dimension = f"{{name: first_tagged_at, {_TIME}, expr: tagged_at, aggregation: {{per: order, agg: min}}}}"
    manifest = _build(dimension, old, new).semantic_manifest
    result = SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(manifest)
    assert any("first_tagged_at" in error.message for error in result.errors)


@pytest.mark.parametrize(
    "aggregation, message",
    (
        ("{agg: any}", "'per' is a required property"),
        ("{per: order}", "'agg' is a required property"),
        ("{per: order, agg: mode}", "'mode' is not one of"),
        ("{per: order, agg: percentile, percentile: half}", "'half' is not of type 'number'"),
        ("{per: order, agg: any, filter: a}", "'filter' was unexpected"),
    ),
)
def test_schema(aggregation: str, message: str) -> None:  # noqa: D103
    with pytest.raises(SemanticManifestValidationException, match=message):
        _build(f"{{name: some_value, type: categorical, expr: a, aggregation: {aggregation}}}")


_ORDERS = "entities: [{name: order, type: primary, expr: order_id}]"
_DIMENSION = "dimensions: [{name: is_gift, type: categorical}]"


@pytest.mark.parametrize(
    "new",
    (
        f"{_ORDERS}\n  {_DIMENSION}",
        f"primary_entity: order\n  entities: [{{name: note, type: unique}}]\n  {_DIMENSION}",
        f"entities: [{{name: note, type: primary}}, {{name: order, type: unique}}]\n  {_DIMENSION}",
        "entities: [{name: note, type: primary}, {name: order, type: foreign}]\n"
        "  dimensions: [{name: is_gift, type: categorical, expr: a, aggregation: {per: order, agg: max}}]",
        # Another role is the same entity.
        "entities: [{name: note, type: primary}, {name: order, role: first_order, type: foreign}]\n"
        "  dimensions: [{name: is_gift, type: categorical, expr: a, aggregation: {per: first_order, agg: max}}]",
    ),
    ids=("primary", "primary_entity", "unique", "aggregation", "role"),
)
def test_second_definition(new: str) -> None:
    """The name of an order's dimension is for any table with the key of an order, so it can't have two meanings."""
    (problem,) = _find_problems(_build(_IS_GIFT, _ORDERS, new).semantic_manifest)
    assert problem.startswith("The name `order__is_gift` has more than one definition: in semantic model ")
    assert "`tags`" in problem and "`orders`" in problem


@pytest.mark.parametrize(
    "new",
    (
        # The same name in a query would be `note__is_gift`.
        f"entities: [{{name: note, type: primary}}, {{name: order, type: foreign}}]\n  {_DIMENSION}",
        # No other table has a row for each order.
        "entities: [{name: note, type: primary}]",
    ),
)
def test_entity_without_other_definition(new: str) -> None:  # noqa: D103
    manifest = _build(_IS_GIFT, _ORDERS, new).semantic_manifest
    assert SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(manifest).all_issues == ()
