from __future__ import annotations

import logging
import re
import textwrap

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.errors.error_classes import InvalidQueryException
from metricflow_semantics.query.query_parser import MetricFlowQueryParser
from metricflow_semantics.specs.dimension_spec import DimensionSpec
from metricflow_semantics.specs.query_param_implementations import (
    DimensionOrEntityParameter,
    MetricParameter,
    OrderByParameter,
    TimeDimensionParameter,
)
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration
from metricflow_semantics.test_helpers.example_project_configuration import (
    EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
)
from metricflow_semantics.test_helpers.metric_time_dimension import MTD
from metricflow_semantics.test_helpers.snapshot_helpers import assert_object_snapshot_equal

from metricflow_semantic_interfaces.parsing.objects import YamlConfigFile
from metricflow_semantic_interfaces.references import EntityReference
from metricflow_semantic_interfaces.test_utils import as_datetime
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from tests_metricflow_semantics.query.conftest import BOOKINGS_YAML, query_parser_from_yaml

logger = logging.getLogger(__name__)

REVENUE_YAML = textwrap.dedent(
    """\
    semantic_model:
      name: revenue_source
      description: revenue

      node_relation:
        schema_name: some_schema
        alias: fct_revenue_table

      defaults:
        agg_time_dimension: ds

      measures:
        - name: revenue
          expr: revenue
          agg: sum
          create_metric: true
        - name: revenue_daily
          expr: revenue
          agg: sum
          create_metric: true
          agg_time_dimension: loaded_at


      dimensions:
        - name: ds
          type: time
          expr: created_at
          type_params:
            time_granularity: month
        - name: loaded_at
          type: time
          expr: created_at
          type_params:
            time_granularity: day
        - name: country
          type: categorical
          expr: country

      primary_entity: revenue_instance

      entities:
        - name: user
          type: foreign
          expr: user_id
    """
)

METRICS_YAML = textwrap.dedent(
    """\
    ---
    metric:
      name: revenue_cumulative
      description: Cumulative metric for revenue for testing purposes
      type: cumulative
      type_params:
        measure: revenue
        cumulative_type_params:
          window: 7 days
    ---
    metric:
      name: revenue_sub_10
      description: Derived cumulative metric for revenue for testing purposes
      type: derived
      type_params:
        expr: revenue_cumulative - 10
        metrics:
          - name: revenue_cumulative
    ---
    metric:
      name: revenue_growth_2_weeks
      description: Percentage growth of revenue compared to revenue 2 weeks prior
      type: derived
      type_params:
        expr: (revenue - revenue_2_weeks_ago) / revenue_2_weeks_ago
        metrics:
          - name: revenue
          - name: revenue
            offset_window: 14 days
            alias: revenue_2_weeks_ago
    ---
    metric:
      name: revenue_since_start_of_year
      description: Revenue since start of year
      type: derived
      type_params:
        expr: revenue - revenue_start_of_year
        metrics:
          - name: revenue
          - name: revenue
            offset_to_grain: year
            alias: revenue_start_of_year
    ---
    metric:
      name: monthly_revenue_last_7_days
      description: Derived offset metric with 2 different agg_time_dimensions
      type: derived
      type_params:
        expr: revenue - revenue_last_7_days
        metrics:
          - name: revenue
          - name: revenue_daily
            offset_window: 1 week
            alias: revenue_last_7_days
    """
)


@pytest.fixture
def revenue_query_parser() -> MetricFlowQueryParser:  # noqa
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    return query_parser_from_yaml([EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, revenue_yaml_file])


def test_query_parser(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    bookings_query_parser: MetricFlowQueryParser,
) -> None:
    result = bookings_query_parser.parse_and_validate_query(
        metric_names=["bookings"],
        group_by_names=["booking__is_instant", "listing", MTD],
        order_by_names=[MTD, "-bookings"],
    )
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


def test_query_parser_case_insensitivity_with_names(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    bookings_query_parser: MetricFlowQueryParser,
) -> None:
    result = bookings_query_parser.parse_and_validate_query(
        metric_names=["BOOKINGS"],
        group_by_names=["BOOKING__IS_INSTANT", "LISTING", MTD.upper()],
        order_by_names=[MTD.upper(), "-BOOKINGS"],
    )
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


def test_query_parser_case_insensitivity_with_parameter_objects(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    bookings_query_parser: MetricFlowQueryParser,
) -> None:
    metric = MetricParameter(name="BOOKINGS")
    group_by = (
        DimensionOrEntityParameter("BOOKING__IS_INSTANT"),
        DimensionOrEntityParameter("LISTING"),
        TimeDimensionParameter(MTD.upper()),
    )
    order_by = (
        OrderByParameter(order_by=TimeDimensionParameter(MTD.upper())),
        OrderByParameter(order_by=MetricParameter("BOOKINGS"), descending=True),
    )
    result = bookings_query_parser.parse_and_validate_query(metrics=[metric], group_by=group_by, order_by=order_by)
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


def test_query_parser_invalid_group_by(bookings_query_parser: MetricFlowQueryParser) -> None:  # noqa: D103
    with pytest.raises(InvalidQueryException):
        bookings_query_parser.parse_and_validate_query(group_by_names=["random_stuff"])


def test_query_parser_with_object_params(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    bookings_query_parser: MetricFlowQueryParser,
) -> None:
    metric = MetricParameter(name="bookings")
    group_by = (
        DimensionOrEntityParameter("booking__is_instant"),
        DimensionOrEntityParameter("listing"),
        TimeDimensionParameter(MTD),
    )
    order_by = (
        OrderByParameter(order_by=TimeDimensionParameter(MTD)),
        OrderByParameter(order_by=MetricParameter("bookings"), descending=True),
    )
    result = bookings_query_parser.parse_and_validate_query(metrics=[metric], group_by=group_by, order_by=order_by)
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


@pytest.mark.parametrize("alias", ("true", "FaLsE", "NULL"))
def test_sql_literal_metric_alias(bookings_query_parser: MetricFlowQueryParser, alias: str) -> None:
    """A bare reference to the alias would select a constant instead of the metric."""
    with pytest.raises(InvalidQueryException, match=rf"{re.escape(repr(alias))}.*SQL literal"):
        bookings_query_parser.parse_and_validate_query(metrics=(MetricParameter("bookings", alias=alias),))


@pytest.mark.parametrize("alias", (" true ", "true\u200b", "\ufeffNULL", "FalSe\u2060"))
def test_padded_sql_literal_alias(bookings_query_parser: MetricFlowQueryParser, alias: str) -> None:
    """A malformed alias can also fail earlier during unquoted identifier validation."""
    with pytest.raises(InvalidQueryException, match=rf"{re.escape(repr(alias))}.*(SQL literal|unquoted identifier)"):
        bookings_query_parser.parse_and_validate_query(metrics=(MetricParameter("bookings", alias=alias),))


@pytest.mark.parametrize(
    "group_by",
    (TimeDimensionParameter(MTD, "day", alias="TrUe"), DimensionOrEntityParameter("booking__is_instant", alias="TrUe")),
)
def test_sql_literal_group_by_alias(
    bookings_query_parser: MetricFlowQueryParser, group_by: TimeDimensionParameter | DimensionOrEntityParameter
) -> None:
    """A literal cannot serve as an unquoted sort key."""
    with pytest.raises(InvalidQueryException, match="'TrUe'.*SQL literal"):
        bookings_query_parser.parse_and_validate_query(
            metric_names=("bookings",), group_by=(group_by,), order_by=(OrderByParameter(group_by),)
        )


@pytest.fixture(scope="module")
def literal_query_parser() -> MetricFlowQueryParser:
    """Valid manifest with literal column names used at different stages of a query."""
    definitions = """\
    metric:
      name: "null"
      type: simple
      type_params:
        measure: bookings
    ---
    metric:
      name: booking_ratio
      type: ratio
      type_params:
        numerator: {name: "null"}
        denominator: {name: bookings}
    ---
    metric:
      name: booking_total
      type: derived
      type_params:
        expr: COALESCE(true, 999)
        metrics:
          - name: bookings
            alias: "true"
    ---
    metric:
      name: listing_conversion
      type: conversion
      type_params:
        conversion_type_params:
          base_measure: listings_count
          conversion_measure: views
          entity: "false"
          window: 7 days
          constant_properties: [{base_property: "true", conversion_property: "true"}]
    ---
    metric:
      name: filtered_listings
      type: simple
      type_params: {measure: listings_count}
      filter: "{{ Entity('false') }} = 1"
    ---
    semantic_model:
      name: listings
      node_relation: {schema_name: some_schema, alias: listings}
      defaults: {agg_time_dimension: ds}
      measures:
        - {name: listings_count, expr: "1", agg: sum, create_metric: true}
        - {name: views, expr: "1", agg: sum}
        - name: latest_views
          expr: views
          agg: sum
          create_metric: true
          non_additive_dimension: {name: ds, window_choice: max, window_groupings: ["false"]}
      entities:
        - {name: listing, type: primary, expr: listing_id}
        - {name: "false", type: foreign}
      dimensions:
        - {name: "true", type: categorical, expr: is_lux}
        - {name: ds, type: time, type_params: {time_granularity: day}}
    """
    return query_parser_from_yaml(
        [
            EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
            YamlConfigFile(filepath="bookings.yaml", contents=BOOKINGS_YAML),
            YamlConfigFile(filepath="definitions.yaml", contents=textwrap.dedent(definitions)),
        ]
    )


def test_sql_literal_metric_name_before_aliasing(literal_query_parser: MetricFlowQueryParser) -> None:
    """The original metric name is still referenced before the output alias is applied."""
    with pytest.raises(InvalidQueryException, match="'null'.*SQL literal"):
        literal_query_parser.parse_and_validate_query(metrics=(MetricParameter("null", alias="is_true"),))


def test_sql_literal_input_metrics(literal_query_parser: MetricFlowQueryParser) -> None:
    """Report both the ratio input name and the derived metric input alias."""
    with pytest.raises(InvalidQueryException, match="(?s)'null'.*SQL literal.*'true'.*SQL literal"):
        literal_query_parser.parse_and_validate_query(metric_names=("booking_ratio", "booking_total"))


def test_sql_literal_join_and_filter(literal_query_parser: MetricFlowQueryParser) -> None:
    """A join can reference bare column names even when the final name includes an entity path."""
    with pytest.raises(InvalidQueryException, match="(?s)'true'.*SQL literal.*'false'.*SQL literal"):
        literal_query_parser.parse_and_validate_query(
            metric_names=("bookings",),
            group_by_names=("listing__true",),
            where_constraint_strs=("{{ Entity('listing__false') }} = 77",),
        )


def test_sql_literal_window_grouping(literal_query_parser: MetricFlowQueryParser) -> None:
    """The latest value per entity needs a grouping key even without a requested group-by."""
    with pytest.raises(InvalidQueryException, match="'false'.*SQL literal"):
        literal_query_parser.parse_and_validate_query(metric_names=("latest_views",))


def test_sql_literal_conversion_keys(literal_query_parser: MetricFlowQueryParser) -> None:
    """The conversion entity and constant properties can both be projected as bare names."""
    with pytest.raises(InvalidQueryException, match="(?s)'false'.*SQL literal.*'true'.*SQL literal"):
        literal_query_parser.parse_and_validate_query(metric_names=("listing_conversion",))


def test_sql_literal_physical_column(literal_query_parser: MetricFlowQueryParser) -> None:
    """Without an expression, even a qualified local entity reads its bare physical name."""
    with pytest.raises(InvalidQueryException, match="'false'.*SQL literal"):
        literal_query_parser.parse_and_validate_query(
            metric_names=("listings_count",), group_by_names=("listing__false",)
        )


def test_sql_literal_distinct_values(literal_query_parser: MetricFlowQueryParser) -> None:
    """A distinct-values query can join two otherwise local dimensions."""
    with pytest.raises(InvalidQueryException, match="'true'.*SQL literal"):
        literal_query_parser.parse_and_validate_query(group_by_names=("booking__is_instant", "listing__true"))


@pytest.mark.parametrize(
    ("metric", "literal"),
    (("null", "null"), ("booking_ratio", "null"), ("latest_views", "false"), ("filtered_listings", "false")),
)
def test_sql_literal_filter_metric(literal_query_parser: MetricFlowQueryParser, metric: str, literal: str) -> None:
    """Check the metric, its inputs and its filters before planning its subquery."""
    with pytest.raises(InvalidQueryException, match=rf"'{literal}'.*SQL literal"):
        literal_query_parser.parse_and_validate_query(
            metric_names=("bookings",), where_constraint_strs=("{{ Metric('%s', group_by=['listing']) }} > 1" % metric,)
        )


@pytest.mark.parametrize("quoted", (False, True))
@pytest.mark.parametrize(("metric", "column"), (("sales", "false"), ("booking_conversion", "true")))
def test_sql_literal_physical_inputs(quoted: bool, metric: str, column: str) -> None:
    """Only implicit names are unsafe in the measure and the conversion-side aggregation time."""
    measure_expr = ", expr: '\"false\"'" if quoted else ""
    time_expr = ", expr: '\"true\"'" if quoted else ""
    definitions = """\
    metric:
      name: booking_conversion
      type: conversion
      type_params:
        conversion_type_params:
          base_measure: bookings
          conversion_measure: purchases
          entity: listing
          window: 7 days
    ---
    metric:
      name: sales
      type: simple
      type_params: {measure: "false"}
    ---
    semantic_model:
      name: transactions
      node_relation: {schema_name: some_schema, alias: transactions}
      defaults: {agg_time_dimension: ds}
      measures:
        - {name: "false", agg: sum%s}
        - {name: purchases, agg: sum, expr: "1", agg_time_dimension: "true"}
      entities:
        - {name: transaction, type: primary, expr: transaction_id}
        - {name: listing, type: foreign, expr: listing_id}
      dimensions:
        - {name: ds, type: time, type_params: {time_granularity: day}}
        - {name: "true", type: time%s, type_params: {time_granularity: day}}
    """ % (
        measure_expr,
        time_expr,
    )
    parser = query_parser_from_yaml(
        [
            EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE,
            YamlConfigFile(filepath="bookings.yaml", contents=BOOKINGS_YAML),
            YamlConfigFile(filepath="transactions.yaml", contents=textwrap.dedent(definitions)),
        ]
    )
    if quoted:
        parser.parse_and_validate_query(metric_names=(metric,))
    else:
        with pytest.raises(InvalidQueryException, match=rf"'{column}'.*SQL literal"):
            parser.parse_and_validate_query(metric_names=(metric,))


def test_local_qualified_distinct_values(literal_query_parser: MetricFlowQueryParser) -> None:
    """The shared listing entity and the qualified dimension can both come from listings."""
    literal_query_parser.parse_and_validate_query(group_by_names=("listing", "listing__true"))
    literal_query_parser.parse_and_validate_query(
        group_by_names=("listing__true",), where_constraint_strs=("{{ Entity('listing') }} = 1",)
    )


def test_local_qualified_dimension(literal_query_parser: MetricFlowQueryParser) -> None:
    """The local dimension stays qualified from the source through the output."""
    result = literal_query_parser.parse_and_validate_query(
        metric_names=("listings_count",), group_by_names=("listing__true",)
    )
    if result.query_spec.dimension_specs[0].dunder_name != "listing__true":
        pytest.fail("Expected the qualified dimension name to be preserved.")


@pytest.mark.parametrize("alias", ("is_true", "listing__true", "fal\u017fe"))
def test_sql_literal_in_longer_alias(literal_query_parser: MetricFlowQueryParser, alias: str) -> None:
    """SQL recognizes whole ASCII keywords only, even if Unicode case folding would yield one."""
    metric = MetricParameter("bookings", alias=alias)
    result = literal_query_parser.parse_and_validate_query(metrics=(metric,), order_by=(OrderByParameter(metric),))
    if result.query_spec.metric_specs[0].alias != alias:
        pytest.fail("Expected the requested metric alias to be preserved.")


def test_order_by_granularity_conversion(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that the granularity of the primary time dimension in the order by is returned appropriately.

    In the case where the primary time dimension is specified in the order by without a granularity suffix, the order
    by spec returned by the parser should have a granularity appropriate for the queried metrics.
    """
    # "bookings" has a granularity of DAY, "revenue" has a granularity of MONTH
    bookings_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=BOOKINGS_YAML)
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_2", contents=REVENUE_YAML)

    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, bookings_yaml_file, revenue_yaml_file]
    )
    result = query_parser.parse_and_validate_query(
        metric_names=["bookings", "revenue"], group_by_names=[MTD], order_by_names=[f"-{MTD}"]
    )
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


def test_order_by_granularity_no_conversion(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    bookings_query_parser: MetricFlowQueryParser,
) -> None:
    result = bookings_query_parser.parse_and_validate_query(
        metric_names=["bookings"], group_by_names=[MTD], order_by_names=[MTD]
    )
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


def test_time_range_constraint_conversion(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that the returned time constraint in the query spec is adjusted to match the granularity of the query."""
    bookings_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=BOOKINGS_YAML)
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_2", contents=REVENUE_YAML)

    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, bookings_yaml_file, revenue_yaml_file]
    )

    # "bookings" has a granularity of DAY, "revenue" has a granularity of MONTH
    result = query_parser.parse_and_validate_query(
        metric_names=["bookings", "revenue"],
        group_by_names=[MTD],
        time_constraint_start=as_datetime("2020-01-15"),
        time_constraint_end=as_datetime("2020-02-15"),
    )
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


def test_parse_and_validate_where_constraint_dims(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    bookings_query_parser: MetricFlowQueryParser,
) -> None:
    """Test that the returned time constraint in the query spec is adjusted to match the granularity of the query."""
    # check constraint on invalid_dim raises InvalidQueryException
    with pytest.raises(InvalidQueryException, match="does not match any of the available"):
        bookings_query_parser.parse_and_validate_query(
            metric_names=["bookings"],
            group_by_names=[MTD],
            time_constraint_start=as_datetime("2020-01-15"),
            time_constraint_end=as_datetime("2020-02-15"),
            where_constraint_strs=["{{ Dimension('booking__invalid_dim') }} = '1'"],
        )

    with pytest.raises(InvalidQueryException, match="Error parsing where filter"):
        bookings_query_parser.parse_and_validate_query(
            metric_names=["bookings"],
            group_by_names=[MTD],
            time_constraint_start=as_datetime("2020-01-15"),
            time_constraint_end=as_datetime("2020-02-15"),
            where_constraint_strs=["{{ Dimension('invalid_format') }} = '1'"],
        )

    result = bookings_query_parser.parse_and_validate_query(
        metric_names=["bookings"],
        group_by_names=[MTD],
        time_constraint_start=as_datetime("2020-01-15"),
        time_constraint_end=as_datetime("2020-02-15"),
        where_constraint_strs=["{{ Dimension('booking__is_instant') }} = '1'"],
    )
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)
    assert (
        DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),))
        not in result.query_spec.dimension_specs
    )


def test_parse_and_validate_where_constraint_metric_time(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that granularity of metric_time reference in where constraint is at least that of the ds dimension."""
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_2", contents=REVENUE_YAML)

    query_parser = query_parser_from_yaml([EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, revenue_yaml_file])
    with pytest.raises(InvalidQueryException, match="does not match any of the available"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue"],
            group_by_names=[MTD],
            where_constraint_strs=["{{ TimeDimension('metric_time', 'day') }} > '2020-01-15'"],
        )


def test_parse_and_validate_metric_constraint_dims(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that the returned time constraint in the query spec is adjusted to match the granularity of the query.

    TODO: This test doesn't do what it says it does.
    """
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_2", contents=REVENUE_YAML)
    query_parser = query_parser_from_yaml([EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, revenue_yaml_file])

    # check constraint on invalid_dim raises InvalidQueryException
    with pytest.raises(InvalidQueryException, match="given input does not exactly match"):
        query_parser.parse_and_validate_query(
            metric_names=["metric_with_invalid_constraint"],
            group_by_names=[MTD],
            time_constraint_start=as_datetime("2020-01-15"),
            time_constraint_end=as_datetime("2020-02-15"),
        )


def test_cumulative_metric_no_time_dimension_validation(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that queries for cumulative metrics fail if no time dimensions are selected.

    This is a test of validation enforcement to ensure users don't get incorrect results due to current
    limitations, and should be deleted or updated when this restriction is lifted.
    """
    bookings_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=BOOKINGS_YAML)
    metrics_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=METRICS_YAML)
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, bookings_yaml_file, revenue_yaml_file, metrics_yaml_file]
    )

    with pytest.raises(InvalidQueryException, match="do not include 'metric_time'"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue_cumulative"],
        )


def test_cumulative_metric_wrong_time_dimension_validation(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that queries for cumulative metrics fail if the agg_time_dimension is not selected.

    Our current behavior for cases where a different time dimension is selected by the agg_time_dimension is
    not is undefined. Until we add support for grouping by a different time dimension for a cumulative metric
    computed against metric_time, overriding the agg_time_dimension at query time, or both, this query is
    restricted.

    This is a test of validation enforcement to ensure users don't get incorrect results due to current
    limitations, and should be deleted or updated when this restriction is lifted.
    """
    bookings_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=BOOKINGS_YAML)
    metrics_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=METRICS_YAML)
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, bookings_yaml_file, revenue_yaml_file, metrics_yaml_file]
    )

    with pytest.raises(InvalidQueryException, match="do not include 'metric_time'"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue_cumulative"],
            group_by_names=["revenue_instance__loaded_at"],
        )


def test_cumulative_metric_agg_time_dimension_name_validation(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that queries for cumulative metrics succeed if the agg_time_dimension is selected by name."""
    bookings_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=BOOKINGS_YAML)
    metrics_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=METRICS_YAML)
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, bookings_yaml_file, revenue_yaml_file, metrics_yaml_file]
    )

    result = query_parser.parse_and_validate_query(
        metric_names=["revenue_cumulative"], group_by_names=["revenue_instance__ds"]
    )
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


def test_derived_metric_query_parsing(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test derived metric inputs are properly validated."""
    bookings_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=BOOKINGS_YAML)
    metrics_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=METRICS_YAML)
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, bookings_yaml_file, revenue_yaml_file, metrics_yaml_file]
    )
    # Attempt to query with no dimension
    with pytest.raises(InvalidQueryException, match="do not include 'metric_time'"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue_sub_10"],
            group_by_names=[],
        )

    # Attempt to query with non-time dimension
    with pytest.raises(InvalidQueryException, match="does not match any of the available"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue_sub_10"],
            group_by_names=["country"],
        )

    # Query with time dimension
    query_parser.parse_and_validate_query(
        metric_names=["revenue_sub_10"],
        group_by_names=[MTD],
    )


def test_derived_metric_with_offset_parsing(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that querying derived metrics with a time offset requires a time dimension."""
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    metrics_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=METRICS_YAML)
    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, revenue_yaml_file, metrics_yaml_file]
    )
    # Attempt to query with no dimension
    with pytest.raises(InvalidQueryException, match="do not include 'metric_time'"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue_growth_2_weeks"],
            group_by_names=[],
        )

    # Attempt to query with non-time dimension
    with pytest.raises(InvalidQueryException, match="do not include 'metric_time'"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue_growth_2_weeks"],
            group_by_names=["revenue_instance__country"],
        )

    # Query with time dimension
    result = query_parser.parse_and_validate_query(
        metric_names=["revenue_growth_2_weeks"],
        group_by_names=[MTD],
    )
    assert_object_snapshot_equal(request=request, snapshot_configuration=mf_test_configuration, obj=result)


def test_date_part_parsing(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that querying with a date_part verifies compatibility with time_granularity."""
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    metrics_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=METRICS_YAML)
    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, revenue_yaml_file, metrics_yaml_file]
    )

    # Date part is incompatible with metric's defined time granularity
    with pytest.raises(InvalidQueryException, match="does not match any of the available"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue"],
            group_by=(TimeDimensionParameter(name="metric_time", date_part=DatePart.DOW),),
        )

    # Can't query date part for cumulative metrics
    with pytest.raises(InvalidQueryException, match="does not allow"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue_cumulative"],
            group_by=(TimeDimensionParameter(name="metric_time", date_part=DatePart.YEAR),),
        )

    # Can't query date part for metrics with offset to grain
    with pytest.raises(InvalidQueryException, match="does not allow group-by-items with a date part in the query"):
        query_parser.parse_and_validate_query(
            metric_names=["revenue_since_start_of_year"],
            group_by=(TimeDimensionParameter(name="metric_time", date_part=DatePart.MONTH),),
        )

    # Date part is compatible
    query_parser.parse_and_validate_query(
        metric_names=["revenue"],
        group_by=(TimeDimensionParameter(name="metric_time", date_part=DatePart.MONTH),),
    )


def test_duplicate_metric_query(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    bookings_query_parser: MetricFlowQueryParser,
) -> None:
    with pytest.raises(InvalidQueryException, match="duplicate metric"):
        bookings_query_parser.parse_and_validate_query(
            metric_names=["bookings", "bookings"],
            group_by_names=[MTD],
        )


def test_no_metrics_or_group_by(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    bookings_query_parser: MetricFlowQueryParser,
) -> None:
    with pytest.raises(InvalidQueryException, match="no metrics or group by items"):
        bookings_query_parser.parse_and_validate_query()


def test_offset_metric_with_diff_agg_time_dims_error() -> None:  # noqa: D103
    metrics_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=METRICS_YAML)
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, revenue_yaml_file, metrics_yaml_file]
    )
    with pytest.raises(InvalidQueryException, match="does not match any of the available group-by-items"):
        query_parser.parse_and_validate_query(
            metric_names=["monthly_revenue_last_7_days"],
            group_by_names=["revenue___ds"],
        )


def test_invalid_group_by_metric(bookings_query_parser: MetricFlowQueryParser) -> None:
    """Tests that a query for an invalid group by metric gives an appropriate group by metric suggestion."""
    with pytest.raises(InvalidQueryException, match="Metric\\('bookings', group_by=\\['listing'\\]\\)"):
        bookings_query_parser.parse_and_validate_query(
            metric_names=("bookings",), where_constraint_strs=["{{ Metric('listings', ['garbage']) }} > 1"]
        )


def test_parse_and_validate_metric_with_duplicate_metric_alias(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Test that a query with duplicate alias fails parsing."""
    bookings_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=BOOKINGS_YAML)
    metrics_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=METRICS_YAML)
    revenue_yaml_file = YamlConfigFile(filepath="inline_for_test_1", contents=REVENUE_YAML)
    query_parser = query_parser_from_yaml(
        [EXAMPLE_PROJECT_CONFIGURATION_YAML_CONFIG_FILE, bookings_yaml_file, revenue_yaml_file, metrics_yaml_file]
    )

    with pytest.raises(InvalidQueryException, match="Query contains duplicate output column names"):
        query_parser.parse_and_validate_query(
            metrics=(
                MetricParameter(name="revenue", alias="alias1"),
                MetricParameter(name="revenue"),
            ),
            group_by=(
                DimensionOrEntityParameter(name="user", alias="alias1"),
                DimensionOrEntityParameter(name="revenue_instance__country", alias="revenue"),
            ),
        )
