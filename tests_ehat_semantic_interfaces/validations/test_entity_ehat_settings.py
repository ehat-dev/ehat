"""Tests the settings in `config.meta.ehat` of entities, from loading the YAML to validating the manifest."""
from __future__ import annotations

import logging
from typing import Sequence

import pytest

from ehat_semantic_interfaces.implementations.ehat_settings import joined_entity_reference
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.validations.common_entities import CommonEntitysRule
from ehat_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from ehat_semantic_interfaces.validations.validator_helpers import ValidationIssue
from tests_ehat_semantic_interfaces.example_project_configuration import (
    EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
)

logger = logging.getLogger(__name__)

_TARGET_USER = "config: {meta: {ehat: {target_entity: user}}}"
_BUYER = f"{{name: buyer, type: foreign, expr: buyer_id, {_TARGET_USER}}}"
_SELLER = f"{{name: seller, type: foreign, expr: seller_id, {_TARGET_USER}}}"
_USER = "{name: user, type: primary, expr: user_id}"


def _load(
    orders_entities: Sequence[str] = (_BUYER, _SELLER),
    users_entities: Sequence[str] = (_USER,),
    orders_config: str = "{}",
    visits_buyer: str = _BUYER,
    visits_config: str = "{}",
    accounts_primary_entity: str = "account",
) -> PydanticSemanticManifest:
    """Load a manifest from YAML, and then from JSON as that's the format that dbt writes."""
    contents = f"""\
semantic_model:
  name: orders
  config: {orders_config}
  node_relation: {{schema_name: some_schema, alias: orders}}
  defaults: {{agg_time_dimension: ds}}
  entities: [{{name: order, type: primary, expr: order_id}}, {", ".join(orders_entities)}]
  dimensions: [{{name: ds, type: time, type_params: {{time_granularity: day}}}}]
  measures: [{{name: order_count, agg: sum, expr: "1", create_metric: true}}]
---
semantic_model:
  name: visits
  config: {visits_config}
  node_relation: {{schema_name: some_schema, alias: visits}}
  defaults: {{agg_time_dimension: ds}}
  entities: [{{name: visit, type: primary, expr: visit_id}}, {visits_buyer}]
  dimensions: [{{name: ds, type: time, type_params: {{time_granularity: day}}}}]
  measures: [{{name: visit_count, agg: sum, expr: "1"}}]
---
semantic_model:
  name: users
  node_relation: {{schema_name: some_schema, alias: users}}
  entities: [{", ".join(users_entities)}]
  dimensions: [{{name: country, type: categorical}}]
---
semantic_model:
  name: companies
  node_relation: {{schema_name: some_schema, alias: companies}}
  entities: [{{name: company, type: primary, expr: company_id}}]
  dimensions: [{{name: company_name, type: categorical}}]
---
semantic_model:
  name: accounts
  node_relation: {{schema_name: some_schema, alias: accounts}}
  primary_entity: {accounts_primary_entity}
  dimensions: [{{name: plan, type: categorical}}]
---
metric:
  name: orders_after_visit
  type: conversion
  type_params:
    conversion_type_params: {{base_measure: visit_count, conversion_measure: order_count, entity: buyer}}
"""
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, YamlConfigFile(filepath="shop.yaml", contents=contents)]
    ).semantic_manifest
    return PydanticSemanticManifest.parse_raw(manifest.json())


def _find_issues(manifest: PydanticSemanticManifest) -> Sequence[ValidationIssue]:
    return SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(manifest).all_issues


def _check_has_error(manifest: PydanticSemanticManifest, *expected_texts: str) -> None:
    """Check that there is an error with all texts in the message or in the description of where the error is."""
    errors = [
        error.as_readable_str()
        for error in SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(manifest).errors
    ]
    if not any(all(text in error for text in expected_texts) for error in errors):
        pytest.fail(f"Expected an error with {expected_texts}, got {errors}")


def _foreign_buyer(ehat_settings: str) -> str:
    return f"{{name: buyer, type: foreign, expr: buyer_id, config: {{meta: {{ehat: {ehat_settings}}}}}}}"


def test_two_entities_with_the_same_target() -> None:
    """Tests that this is valid, and that both join to the target."""
    manifest = _load()
    issues = [issue.message for issue in _find_issues(manifest)]
    if any("buyer" in message or "seller" in message or "user" in message for message in issues):
        pytest.fail(f"Got {issues}")

    orders = manifest.semantic_models[0]
    joined_entities = {entity.name: joined_entity_reference(entity, orders).element_name for entity in orders.entities}
    if joined_entities != {"order": "order", "buyer": "user", "seller": "user"}:
        pytest.fail(f"Got {joined_entities}")


def test_meta_has_only_the_values_from_the_yaml() -> None:
    """Tests that `meta` is the same after loading it from YAML and JSON, e.g. that it has no details of the parser."""
    manifest = _load(orders_config="{meta: {owner: {team: sales}, tags: [{name: a}]}}")
    orders = manifest.semantic_models[0]
    metas = [orders.config and orders.config.meta, orders.entities[1].config and orders.entities[1].config.meta]
    model_meta = {"owner": {"team": "sales"}, "tags": [{"name": "a"}]}
    if metas != [model_meta, {**model_meta, "ehat": {"target_entity": "user"}}]:
        pytest.fail(f"Got {metas}")


def test_settings_of_the_semantic_model_are_not_settings_of_entities() -> None:
    """Tests entities that got the `meta` of the semantic model, as those would otherwise have unknown settings."""
    manifest = _load(
        orders_entities=(_BUYER, "{name: company, type: foreign, expr: company_id}"),
        orders_config="{meta: {ehat: {setting_of_model: 1}}}",
    )
    orders = manifest.semantic_models[0]
    company_config = orders.entities[2].config
    if company_config is None or company_config.meta != {"ehat": {"setting_of_model": 1}}:
        pytest.fail(f"The semantic model's `meta` should have been copied to the entity. Got {company_config}")

    joined_entities = {entity.name: joined_entity_reference(entity, orders).element_name for entity in orders.entities}
    if joined_entities != {"order": "order", "buyer": "user", "company": "company"}:
        pytest.fail(f"Got {joined_entities}")
    entity_errors = [issue.message for issue in _find_issues(manifest) if "setting_of_model" in issue.message]
    if entity_errors:
        pytest.fail(f"Got {entity_errors}")


@pytest.mark.parametrize(
    "ehat_settings, expected_text",
    (
        pytest.param("{target_entity: usr}", "no other semantic model has a primary, unique or natural", id="unknown"),
        # `visits` has it as a foreign entity.
        pytest.param("{target_entity: buyer}", "no other semantic model has", id="only_foreign"),
        pytest.param("{target_entity: order}", "no other semantic model has", id="only_in_the_same_semantic_model"),
        # There is no column for this one.
        pytest.param("{target_entity: account}", "no other semantic model has", id="primary_entity_without_column"),
        pytest.param("{target_entity: ''}", "the name of the target entity is empty", id="empty"),
        pytest.param("{target_entity: }", "the name of the target entity is empty", id="no_value"),
        pytest.param("{target_entity: [user]}", "str type expected", id="wrong_type"),
        pytest.param("{target_entty: user}", "extra fields not permitted", id="unknown_key"),
        pytest.param("{target_entity: 1}", "str type expected", id="number"),
        pytest.param("", "expected a mapping, but got None", id="null"),
        pytest.param("user", "expected a mapping, but got 'user'", id="text"),
        pytest.param("''", "expected a mapping, but got ''", id="empty_text"),
        pytest.param("[]", "expected a mapping, but got []", id="empty_list"),
        pytest.param("[[target_entity, user]]", "expected a mapping, but got [['target_entity', 'user']]", id="pairs"),
    ),
)
def test_invalid_settings(ehat_settings: str, expected_text: str) -> None:
    """Tests that there is one error, which says which entity in which file has the problem.

    The other rules that read the settings shouldn't fail. `CommonEntitysRule` isn't one of the default rules.
    """
    manifest = _load(orders_entities=(_foreign_buyer(ehat_settings),), orders_config="{meta: {owner: sales}}")
    _check_has_error(manifest, "Entity `buyer` in semantic model `orders`", "shop.yaml", expected_text)

    default_rules = SemanticManifestValidator[PydanticSemanticManifest]().DEFAULT_RULES
    rules = (*default_rules, CommonEntitysRule[PydanticSemanticManifest]())
    errors = SemanticManifestValidator[PydanticSemanticManifest](rules).validate_semantic_manifest(manifest).errors
    if len(errors) != 1:
        pytest.fail(f"Expected one error, got {[error.as_readable_str() for error in errors]}")


@pytest.mark.parametrize("entity_type", ("primary", "unique", "natural"))
def test_target_of_entity_that_is_not_foreign(entity_type: str) -> None:  # noqa: D103
    company = f"{{name: company_user, type: {entity_type}, expr: user_id, {_TARGET_USER}}}"
    _check_has_error(
        _load(users_entities=(company, "{name: user, type: unique, expr: user_id}")),
        f"has the type `{entity_type}`, but only a foreign entity can have a `target_entity`",
    )


@pytest.mark.parametrize("entity_type", ("primary", "unique", "natural"))
def test_types_of_target(entity_type: str) -> None:
    """Tests that a foreign entity can have a target of any type with one row for a value (in a period)."""
    manifest = _load(users_entities=(f"{{name: user, type: {entity_type}, expr: user_id}}",))
    messages = [issue.message for issue in _find_issues(manifest) if "target_entity" in issue.message]
    if messages:
        pytest.fail(f"Got {messages}")


def test_same_name_for_two_entities_with_a_target() -> None:
    """Tests that names still have to be unique, as the target doesn't make them different."""
    _check_has_error(
        _load(orders_entities=(_BUYER, _BUYER.replace("buyer_id", "seller_id"))),
        "can't use name `buyer` for a entity when it was already used for a entity",
    )


@pytest.mark.parametrize(
    "visits_buyer, users_entities, accounts_primary_entity, other_joined_entity, other_model",
    (
        pytest.param(
            _foreign_buyer("{target_entity: company}"), (_USER,), "account", "company", "visits", id="other_target"
        ),
        pytest.param("{name: buyer, type: foreign}", (_USER,), "account", "buyer", "visits", id="foreign"),
        pytest.param(_BUYER, (_USER, "{name: buyer, type: unique}"), "account", "buyer", "users", id="unique"),
        pytest.param(
            _BUYER,
            ("{name: user, type: unique}", "{name: buyer, type: primary}"),
            "account",
            "buyer",
            "users",
            id="primary",
        ),
        # Without a column, but `buyer__plan` would be from this semantic model.
        pytest.param(_BUYER, (_USER,), "buyer", "buyer", "accounts", id="primary_entity_without_column"),
    ),
)
def test_same_name_for_different_things(
    visits_buyer: str,
    users_entities: Sequence[str],
    accounts_primary_entity: str,
    other_joined_entity: str,
    other_model: str,
) -> None:
    """Tests a `buyer` that is a user in one of the semantic models, and something else in another one."""
    _check_has_error(
        _load(
            visits_buyer=visits_buyer, users_entities=users_entities, accounts_primary_entity=accounts_primary_entity
        ),
        "Entity `buyer` in semantic model `orders`",
        "shop.yaml",
        f"joins to `user`, but in semantic model `{other_model}` it's `{other_joined_entity}`",
    )


def test_same_name_for_different_things_without_target() -> None:
    """Tests that a manifest without any `target_entity` can have the same name for any types, as before."""
    plain_buyer = "{name: buyer, type: foreign, expr: buyer_id}"
    manifest = _load(
        orders_entities=(plain_buyer,),
        visits_buyer=plain_buyer,
        users_entities=(_USER, "{name: buyer, type: unique}"),
        accounts_primary_entity="buyer",
    )
    if SemanticManifestValidator[PydanticSemanticManifest]().validate_semantic_manifest(manifest).errors:
        pytest.fail(f"Got {_find_issues(manifest)}")


def test_target_of_semantic_model() -> None:
    """Tests that this is an error, even if the entities have the same value and it would make no difference."""
    config = "{meta: {ehat: {target_entity: user}}}"
    for manifest, name in ((_load(orders_config=config), "orders"), (_load(visits_config=config), "visits")):
        _check_has_error(manifest, f"Semantic model `{name}` has a `target_entity` in `config.meta.ehat`", "shop.yaml")


def test_common_entities() -> None:
    """Tests that there is no warning for `buyer`, `seller` and `user`, as those are joined with each other."""
    issues = (
        SemanticManifestValidator[PydanticSemanticManifest]([CommonEntitysRule()])
        .validate_semantic_manifest(_load())
        .all_issues
    )
    entity_names = sorted(issue.message.split("`")[1] for issue in issues)
    if entity_names != ["company", "order", "visit"]:
        pytest.fail(f"Got {[issue.message for issue in issues]}")
