"""Tests what's allowed in the `lookups` of a dimension, and how the names of lookups and columns work together.

The manifest and the tables are the ones in `test_exists_lookups.py`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence

import pytest
from ehat_semantics.errors.error_classes import SemanticManifestConfigurationError

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from tests_ehat.integration.conftest import IntegrationTestHelpers
from tests_ehat.integration.query_output.test_exists_filters import (  # noqa: F401
    _check_rows,
    _create_engine,
    _Row,
)
from tests_ehat.integration.query_output.test_exists_filters import engine as engine_without_lookups  # noqa: F401
from tests_ehat.integration.query_output.test_exists_lookups import (  # noqa: F401
    _HAS_GIFT_TAG,
    _MANIFEST_WITH_DIMENSIONS_YAML,
    engine,
    engine_with_missing_rows,
    fail_if_an_optimizer_fails,
)

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_FIRST_DIMENSION = "    - name: is_gift\n"
_LATEST_TAG = "{name: latest_tag, rows: order__tags, field: tag_name, max_by: tagged_at}"


def _add_dimensions(*definitions: str) -> str:
    """Return the manifest with more dimensions in `orders`, e.g. for `name: a, expr: b`."""
    dimensions = "".join(f"    - {{type: categorical, {definition}}}\n" for definition in definitions)
    return _MANIFEST_WITH_DIMENSIONS_YAML.replace(_FIRST_DIMENSION, dimensions + _FIRST_DIMENSION)


def _check_error(it_helpers: IntegrationTestHelpers, manifest_yaml: str, parts: Sequence[str]) -> None:
    if manifest_yaml == _MANIFEST_WITH_DIMENSIONS_YAML:
        pytest.fail("Expected a change in the manifest")
    with pytest.raises(SemanticManifestConfigurationError) as exception_info:
        _create_engine(it_helpers, manifest_yaml)
    if any(part not in str(exception_info.value) for part in parts):
        pytest.fail(f"Expected {parts} in {exception_info.value}")


@pytest.mark.parametrize(
    "settings",
    (
        "where: weight = 1",
        "exists: order__tags, rows: order__tags",
        "exists: order__tags, field: weight",
        "exists: order__tags, max_by: weight",
        "rows: order__tags",
        "rows: order__tags, field: weight",
        "rows: order__tags, max_by: weight",
        "rows: order__tags, field: weight, max_by: weight, min_by: weight",
        "field: weight, max_by: weight",
    ),
)
def test_other_combinations_of_settings(it_helpers: IntegrationTestHelpers, settings: str) -> None:
    """There are two kinds of lookups, and the error shows both."""
    _check_error(
        it_helpers,
        _add_dimensions(f"name: tested, lookups: [{{name: tested, {settings}}}]"),
        ("Lookup `tested` of dimension `tested`", "{name: has_gift, exists: order__tags}", "max_by: shipped_at}"),
    )


@pytest.mark.parametrize(
    "definitions, parts",
    (
        # The names in one dimension.
        (
            (f"name: tested, lookups: [{_HAS_GIFT_TAG}, {_HAS_GIFT_TAG}], expr: has_gift_tag",),
            ("Lookup `has_gift_tag` of dimension `tested`", "Another lookup of the dimension has the same name"),
        ),
        # Another definition in another dimension.
        (
            ("name: tested, lookups: [{name: has_gift_tag, exists: order__tags}], expr: has_gift_tag",),
            ("The dimensions `tested` and `kind`", "different lookups with the name `has_gift_tag`"),
        ),
        # An element with the name of a lookup.
        (
            ("name: has_gift_tag, expr: status",),
            ("Dimension `has_gift_tag`", "the same name as a lookup of dimension `kind`"),
        ),
        (
            ("name: tested, lookups: [{name: customer, exists: order__tags}], expr: customer",),
            ("Entity `customer`", "the same name as a lookup of dimension `tested`"),
        ),
        (
            ("name: tested, lookups: [{name: average_amount, exists: order__tags}], expr: average_amount",),
            ("`average_amount` in semantic model `orders` has the same name as a lookup of dimension `tested`",),
        ),
        # An element that uses it without having it.
        (("name: tested, expr: has_gift_tag",), ("Dimension `tested`", "uses `has_gift_tag` in its `expr`")),
        (("name: tested, expr: NOT Has_Gift_Tag",), ("Dimension `tested`", "uses `has_gift_tag` in its `expr`")),
        (("name: tested, expr: 'NOT \"has_gift_tag\"'",), ("Dimension `tested`", "uses `has_gift_tag` in its `expr`")),
        # If the SQL can't be read, the name is somewhere in it.
        (
            ("name: tested, expr: has_gift_tag /* a /* b */",),
            ("Dimension `tested`", "uses `has_gift_tag` in its `expr`"),
        ),
        (
            ("name: tested, lookups: [{name: customer_id, exists: order__tags}], expr: customer_id",),
            ("Entity `customer`", "uses `customer_id` in its `expr`", "give the lookup another name"),
        ),
        (
            ("name: tested, lookups: [{name: amount, exists: order__tags}], expr: amount",),
            ("in semantic model `orders` uses `amount` in its `expr`", "lookup of dimension `tested`"),
        ),
        # The `expr` has to use each lookup. A text or a comment with the name doesn't.
        (
            (f"name: tested, lookups: [{_HAS_GIFT_TAG}], expr: \"CONCAT('has_gift_tag', status) -- has_gift_tag\"",),
            ("Lookup `has_gift_tag` of dimension `tested`", "The `expr` doesn't use it", "`expr: has_gift_tag`"),
        ),
        ((f"name: tested, lookups: [{_HAS_GIFT_TAG}]",), ("The `expr` doesn't use it",)),
        # The dimension and the lookup would be two different values with one name.
        (
            ("name: tested, lookups: [{name: tested, exists: order__tags}], expr: NOT tested",),
            ("Lookup `tested` of dimension `tested`", "the `expr` has to be left out"),
        ),
        # Names that can't be used.
        (("name: tested, lookups: [{name: select, exists: order__tags}], expr: select",), ("word of SQL",)),
        # The type of the dimension.
        (
            (
                "name: tested_at, type: time, type_params: {time_granularity: day}, "
                "lookups: [{name: tested_at, rows: order__tags, field: tagged_at, max_by: tagged_at}]",
            ),
            ("Lookup `tested_at` of dimension `tested_at`", "Only categorical dimensions can have lookups"),
        ),
    ),
)
def test_invalid_names(it_helpers: IntegrationTestHelpers, definitions: Sequence[str], parts: Sequence[str]) -> None:
    """A name that could mean two things is an error when the engine is created."""
    manifest_yaml = _add_dimensions(*definitions).replace(
        "type: categorical, name: tested_at, type", "name: tested_at, type"
    )
    _check_error(it_helpers, manifest_yaml, parts)


@pytest.mark.parametrize(
    "old, new, element",
    (
        (
            _FIRST_DIMENSION,
            "    - {name: old, type: categorical, expr: EXISTS(order__tags)}\n" + _FIRST_DIMENSION,
            "Dimension `old`",
        ),
        (
            _FIRST_DIMENSION,
            "    - {name: old, type: categorical, expr: \"status = 'a' OR NOT exists ( Customer__Orders where is_gift )\"}\n"
            + _FIRST_DIMENSION,
            "Dimension `old`",
        ),
        (
            "{name: ordered_at, type: time,",
            '{name: ordered_at, type: time, expr: "CASE WHEN EXISTS(order__tags) THEN ordered_at END",',
            "Dimension `ordered_at`",
        ),
        ("expr: amount, agg: average", 'expr: "EXISTS(order__tags)", agg: sum_boolean', "`average_amount`"),
        ("expr: customer_id}\n  measures", 'expr: "EXISTS(order__tags)"}\n  measures', "Entity `customer`"),
    ),
)
def test_exists_in_expr(it_helpers: IntegrationTestHelpers, old: str, new: str, element: str) -> None:
    """The form for filters doesn't work in an `expr`, and the error shows what to write."""
    _check_error(
        it_helpers,
        _MANIFEST_WITH_DIMENSIONS_YAML.replace(old, new),
        (element, "SQL for the warehouse", "lookups:", "expr: has_row"),
    )


@pytest.mark.parametrize(
    "expr",
    (
        "MAX_BY(order__tags.tag_name, tagged_at)",
        "(SELECT MAX_BY(stg__ship.status, d) FROM stg__ship)",
        "EXISTS (SELECT 1 FROM order__tags WHERE weight = 2)",
        # A function for arrays.
        "exists(order__tags, x -> x = 2)",
        "utils.exists(order__tags)",
        # There's no such collection.
        "EXISTS(order__things)",
        "status = 'EXISTS(order__tags)' -- EXISTS(order__tags)",
    ),
)
def test_sql_of_the_warehouse_is_not_changed(
    engine: EhatEngine, it_helpers: IntegrationTestHelpers, expr: str  # noqa: F811
) -> None:
    """The same with and without lookups in the dimension. Not all of these run in DuckDB."""
    for definition, full_expr in (
        ("", expr),
        (f"lookups: [{_HAS_GIFT_TAG}], ", f"has_gift_tag OR {expr}"),
    ):
        yaml_expr = full_expr.replace("'", "''")
        sql = (
            _create_engine(it_helpers, _add_dimensions(f"name: tested, {definition}expr: '{yaml_expr}'"))
            .explain(EhatQueryRequest.create(metric_names=("revenue",), group_by_names=("order__tested",)))
            .sql_statement.sql
        )
        if full_expr not in sql:
            pytest.fail(f"Expected {full_expr} in\n{sql}")


@pytest.mark.parametrize(
    "definition, expected_rows",
    (
        # Only the name of a lookup, also in another case.
        (f"lookups: [{_HAS_GIFT_TAG}], expr: has_gift_tag", ((True, 30), (False, 280))),
        (f"lookups: [{_HAS_GIFT_TAG}], expr: Has_Gift_Tag", ((True, 30), (False, 280))),
        ("lookups: [{name: tested, exists: order__tags}]", ((True, 230), (False, 80))),
        ("lookups: [{name: tested, exists: order__tags}], expr: tested", ((True, 230), (False, 80))),
        # The SQL that's generated for a count is read in another way.
        (f"lookups: [{_LATEST_TAG}], expr: CASE WHEN latest_tag IS NOT NULL THEN 1 ELSE 0 END", ((1, 70), (0, 240))),
        (f"lookups: [{_HAS_GIFT_TAG}], expr: CASE WHEN has_gift_tag IS NOT NULL THEN 1 ELSE 0 END", ((1, 310),)),
        # A text with the name isn't the lookup.
        ("expr: \"'has_gift_tag'\"", (("has_gift_tag", 310),)),
    ),
)
def test_values(
    engine: EhatEngine,  # noqa: F811
    it_helpers: IntegrationTestHelpers,
    definition: str,
    expected_rows: Sequence[_Row],
) -> None:
    """Values by revenue. The first tag of each of the orders 1, 2 and 3 has a name."""
    engine_with_dimension = _create_engine(it_helpers, _add_dimensions(f"name: tested, {definition}"))
    _check_rows(engine_with_dimension, it_helpers.sql_client, ("revenue",), (), expected_rows, ("order__tested",))


def test_shared_join(engine: EhatEngine) -> None:  # noqa: F811
    """Dimensions with the same definition read the tags once."""
    for group_by_names, expected_count in (
        (("order__is_not_gift", "order__gift_or_other", "order__gift_or_status"), 1),
        # The same rows with another name.
        (("order__is_not_gift", "order__is_gift"), 1),
    ):
        sql = engine.explain(
            EhatQueryRequest.create(metric_names=("revenue",), group_by_names=group_by_names)
        ).sql_statement.sql
        if sql.count(".fo_order_tags") != expected_count:
            pytest.fail(f"Expected to read the tags {expected_count} times in\n{sql}")


@pytest.mark.parametrize(
    "group_by_names, where, expected_join_types, expected_rows",
    (
        (("order__status",), (), (), (("open", 110), ("closed", 200))),
        (("order__is_gift",), (), ("LEFT OUTER", "INNER"), ((True, 30), (False, 280))),
        ((), ("{{ Dimension('order__is_gift') }}",), ("LEFT OUTER", "INNER"), ((30,),)),
        ((), ("NOT {{ Dimension('order__is_gift') }}",), ("LEFT OUTER", "INNER"), ((280,),)),
        (("order__tested",), (), ("LEFT OUTER",), (("gift", 30), ("sale", 40), (None, 240))),
        ((), ("{{ Dimension('order__tested') }} IS NULL",), ("LEFT OUTER",), ((240,),)),
        # Only orders with a tag can meet this condition.
        ((), ("{{ Dimension('order__tested') }} = 'sale'",), ("INNER",), ((40,),)),
    ),
)
def test_optimizers_keep_orders_without_match(
    engine: EhatEngine,  # noqa: F811
    it_helpers: IntegrationTestHelpers,
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_join_types: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    """An order without a tag needs a LEFT JOIN, and the condition on the tags has to stay in the joined subquery."""
    lookup = "{name: first_sent_tag, rows: order__tags, field: tag_name, min_by: tagged_at, where: weight > 0}"
    engine_with_dimension = _create_engine(
        it_helpers, _add_dimensions(f"name: tested, lookups: [{lookup}], expr: first_sent_tag")
    )
    _check_rows(engine_with_dimension, it_helpers.sql_client, ("revenue",), where, expected_rows, group_by_names)
    sql = engine_with_dimension.explain(
        EhatQueryRequest.create(metric_names=("revenue",), group_by_names=group_by_names, where_constraints=where)
    ).sql_statement.sql
    join_types = tuple(re.findall(r"(\S+(?: OUTER)?) JOIN", sql))
    if join_types != expected_join_types or sql.count(".fo_order_tags") != min(len(expected_join_types), 1):
        pytest.fail(f"Expected {expected_join_types}, got {join_types} in\n{sql}")


def test_text_with_name_of_lookup(engine: EhatEngine, it_helpers: IntegrationTestHelpers) -> None:  # noqa: F811
    """The declared lookups decide which tables are read, and not the text of the `expr`."""
    sql = (
        _create_engine(it_helpers, _add_dimensions("name: tested, expr: \"status || 'has_gift_tag'\""))
        .explain(EhatQueryRequest.create(metric_names=("revenue",), group_by_names=("order__tested",)))
        .sql_statement.sql
    )
    if ".fo_order_tags" in sql:
        pytest.fail(f"Expected not to read the tags in\n{sql}")


@pytest.mark.parametrize(
    "definition",
    (
        f"lookups: [{_HAS_GIFT_TAG}], expr: NOT has_gift_tag",
        # ClickHouse reads the column of the table if there's one join, unless there's a setting.
        f"lookups: [{_LATEST_TAG}], expr: \"COALESCE(latest_tag, 'none')\"",
    ),
)
def test_column_that_no_element_uses(
    engine: EhatEngine, it_helpers: IntegrationTestHelpers, definition: str  # noqa: F811
) -> None:
    """If the table has a column with the name of a lookup, there's an error or the lookup is used."""
    sql_client = it_helpers.sql_client
    for name in ("is_gift", "has_gift_tag", "latest_tag"):
        sql_client.execute(
            f"ALTER TABLE {it_helpers.source_schema}.fo_orders ADD COLUMN {name} VARCHAR DEFAULT 'column'"
        )
    for dimension_name in ("is_gift", "tested"):
        request = EhatQueryRequest.create(metric_names=("revenue",), group_by_names=(f"order__{dimension_name}",))
        engine_with_dimension = _create_engine(it_helpers, _add_dimensions(f"name: tested, {definition}"))
        if dimension_name == "is_gift":
            result = engine_with_dimension.query(request).result_df
            if result is None or set(result.rows) != {(True, 30), (False, 280)}:
                pytest.fail(f"Expected the values of the lookup, got {result}")
        else:
            with pytest.raises(Exception, match="(?i)ambiguous"):
                engine_with_dimension.query(request)
