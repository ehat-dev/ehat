from __future__ import annotations

import logging
import textwrap
from typing import Sequence

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.errors.error_classes import InvalidQueryException
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.query.query_parser import EhatQueryParser
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.example_project_configuration import (
    EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
)
from ehat_semantics.test_helpers.snapshot_helpers import assert_object_snapshot_equal, assert_str_snapshot_equal

from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from tests_ehat_semantics.query.conftest import query_parser_from_yaml

logger = logging.getLogger(__name__)

# `ride__status` is in both `rides` and `ride_checks`, so it is ambiguous for the `rides` metric. Riders have a link to their
# first ride, so there is also a longer name that ends the same way: `rider__ride__status`.
RIDES_YAML = textwrap.dedent(
    """\
    semantic_model:
      name: rides
      node_relation: {schema_name: some_schema, alias: rides}
      defaults: {agg_time_dimension: ride_date}
      entities:
        - {name: ride, type: primary, expr: ride_id, default_path_to: [ride_check]}
        - {name: rider, type: foreign, expr: rider_id}
      dimensions:
        - {name: ride_date, type: time, type_params: {time_granularity: day}}
        - {name: status, type: categorical}
      measures:
        - {name: rides, agg: count, expr: ride_id, create_metric: true}
    ---
    semantic_model:
      name: ride_checks
      node_relation: {schema_name: some_schema, alias: ride_checks}
      entities:
        - {name: ride_check, type: primary, expr: ride_check_id}
        - {name: ride, type: unique, expr: ride_id}
      dimensions:
        - {name: status, type: categorical}
    ---
    semantic_model:
      name: riders
      node_relation: {schema_name: some_schema, alias: riders}
      entities:
        - {name: rider, type: primary, expr: rider_id}
        - {name: ride, type: foreign, expr: first_ride_id}
    """
)


@pytest.fixture(scope="module")
def rides_query_parser() -> EhatQueryParser:  # noqa: D103
    return query_parser_from_yaml(
        [
            EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
            YamlConfigFile(filepath="inline_for_test", contents=RIDES_YAML),
        ]
    )


@pytest.fixture
def multi_hop_query_parser(  # noqa: D103
    simple_multi_hop_join_manifest_lookup: SemanticManifestLookup,
) -> EhatQueryParser:
    return EhatQueryParser(semantic_manifest_lookup=simple_multi_hop_join_manifest_lookup)


def test_resolvable_ambiguous_entity_path(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    multi_hop_query_parser: EhatQueryParser,
) -> None:
    query_spec = multi_hop_query_parser.parse_and_validate_query(
        metric_names=["entity_1_metric"],
        group_by_names=["entity_0__country"],
    ).query_spec

    assert_object_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        obj_id="result_0",
        obj=query_spec,
    )


def test_ambiguous_entity_path_resolves_to_shortest_entity_path_item(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    multi_hop_query_parser: EhatQueryParser,
) -> None:
    """Tests that 'entity_1__country' resolves to 'entity_1__country' not 'entity_1__entity_0__country'."""
    query_spec = multi_hop_query_parser.parse_and_validate_query(
        metric_names=["all_entity_metric"],
        group_by_names=["entity_1__country"],
    ).query_spec

    assert_object_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        obj_id="result_0",
        obj=query_spec,
    )


def test_non_resolvable_ambiguous_entity_path_due_to_multiple_matches(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    multi_hop_query_parser: EhatQueryParser,
) -> None:
    """Tests an input with an ambiguous entity-path that can't be resolved due to multiple matches.

    'entity_0__country' matches ['entity_1__entity_0__country', 'entity_2__entity_0__country']
    """
    with pytest.raises(InvalidQueryException) as e:
        multi_hop_query_parser.parse_and_validate_query(
            metric_names=["entity_1_and_entity_2_metric"],
            group_by_names=["entity_0__country"],
        ).query_spec

    assert_str_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        snapshot_id="result_0",
        snapshot_str=str(e.value),
    )


def test_non_resolvable_ambiguous_entity_path_due_to_mismatch(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    multi_hop_query_parser: EhatQueryParser,
) -> None:
    """Tests an input with an ambiguous entity-path that can't be resolved due to a mismatch between metrics.

    'entity_0__country' matches ['entity_1__entity_0__country', 'entity_0__country']
    """
    with pytest.raises(InvalidQueryException) as e:
        multi_hop_query_parser.parse_and_validate_query(
            metric_names=["entity_0_metric", "entity_1_metric"],
            group_by_names=["entity_0__country"],
        ).query_spec

    assert_str_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        snapshot_id="result_0",
        snapshot_str=str(e.value),
    )


@pytest.mark.parametrize(
    ("group_by_names", "where_constraint_strs"),
    (
        (("ride__status",), ()),
        ((), ("{{ Dimension('ride__status') }} = 'paid'",)),
    ),
    ids=("group_by", "filter"),
)
def test_ambiguous_name_does_not_resolve_to_longer_entity_path(
    rides_query_parser: EhatQueryParser,
    group_by_names: Sequence[str],
    where_constraint_strs: Sequence[str],
) -> None:
    """Tests that the ambiguous 'ride__status' is an error instead of resolving to 'rider__ride__status'."""
    with pytest.raises(InvalidQueryException, match="There are multiple matching join paths") as exception_info:
        rides_query_parser.parse_and_validate_query(
            metric_names=["rides"],
            group_by_names=group_by_names,
            where_constraint_strs=where_constraint_strs,
        )

    # That's the status of another ride, so it shouldn't be suggested either.
    input_to_issue_set = exception_info.value.input_to_issue_set
    assert input_to_issue_set is not None
    assert [issue.candidate_paths for item in input_to_issue_set.items for issue in item.issue_set.issues] == [()]


def test_longer_entity_path_with_ambiguous_suffix(rides_query_parser: EhatQueryParser) -> None:
    """Tests that 'rider__ride__status' can still be queried by its full name."""
    query_spec = rides_query_parser.parse_and_validate_query(
        metric_names=["rides"],
        group_by_names=["rider__ride__status"],
        where_constraint_strs=["{{ Dimension('ride__status', entity_path=['rider']) }} = 'paid'"],
    ).query_spec

    dunder_names = [spec.dunder_name for spec in query_spec.dimension_specs]
    if dunder_names != ["rider__ride__status"]:
        pytest.fail(f"Unexpected dimensions in the query: {dunder_names}")
