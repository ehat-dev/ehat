"""Tests that a grain in the name of a `Dimension()`, e.g. `Dimension('metric_time__month')`, is not ignored."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime

import duckdb
import pytest

from ehat import EhatCompiler, EhatQueryError
from ehat_semantic_interfaces.implementations.filters.where_filter import PydanticWhereFilter
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.implementations.time_spine import PydanticTimeSpineCustomGranularityColumn

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_MONTH_ITEMS = (
    "TimeDimension('metric_time', 'month')",
    "TimeDimension('metric_time__month')",
    "Dimension('metric_time').grain('month')",
    "Dimension('metric_time__month')",
    "Dimension('metric_time__month').grain('month')",
    "Dimension('order__ordered_at').grain('month')",
    "Dimension('order__ordered_at__month')",
)

_DIFFERENT_GRAIN_ITEMS = (
    "TimeDimension('metric_time__month', 'day')",
    "Dimension('metric_time__month').grain('day')",
    "Dimension('order__ordered_at__month').grain('day')",
)


def _days(compiler: EhatCompiler, database: duckdb.DuckDBPyConnection, item: str, value: str = "'2024-01-01'") -> int:
    """Return the number of days with revenue when the item has the value. Each day in the table has an order."""
    sql = compiler.compile(["revenue"], ["metric_time__day"], [f"{{{{ {item} }}}} = {value}"]).sql
    return len(database.execute(sql).fetchall())


def test_filter(shop_compiler: EhatCompiler, shop_database: duckdb.DuckDBPyConnection) -> None:
    """Filters by month have all days in January. As a control, the ones by day only have the first."""
    assert {item: _days(shop_compiler, shop_database, item) for item in _MONTH_ITEMS} == dict.fromkeys(_MONTH_ITEMS, 31)
    for item in ("Dimension('metric_time')", "Dimension('metric_time__day')", "Dimension('order__ordered_at__day')"):
        assert _days(shop_compiler, shop_database, item) == 1


def test_group_by(shop_compiler: EhatCompiler, shop_database: duckdb.DuckDBPyConnection) -> None:
    """Group-by and order-by items have the grain as well."""
    for item in _MONTH_ITEMS:
        result = shop_compiler.compile(["order_count"], [item])
        assert sorted(shop_database.execute(result.sql).fetchall()) == [
            (datetime(2024, 1, 1), 31),
            (datetime(2024, 2, 1), 29),
            (datetime(2024, 3, 1), 31),
        ]
        query_spec = shop_compiler._planner.query_parser.parse(
            ["order_count"], [item], order_by=[f"-{item}"]
        ).query_spec
        (order_by_spec,) = query_spec.order_by_specs
        assert order_by_spec.descending
        assert order_by_spec.instance_spec == query_spec.time_dimension_specs[0]


def test_date_part(shop_compiler: EhatCompiler, shop_database: duckdb.DuckDBPyConnection) -> None:
    """A part of a date with a grain is the same as with `TimeDimension()`."""
    for name, date_part, value, day_count in (("month", "year", "2024", 91), ("month", "month", "2", 29)):
        for item in (
            f"TimeDimension('metric_time__{name}', date_part_name='{date_part}')",
            f"Dimension('metric_time').grain('{name}').date_part('{date_part}')",
            f"Dimension('metric_time__{name}').date_part('{date_part}')",
        ):
            assert _days(shop_compiler, shop_database, item, value) == day_count


def test_custom_grain(shop_manifest: PydanticSemanticManifest, shop_database: duckdb.DuckDBPyConnection) -> None:
    """A custom grain in the name is used in filters and group-by items."""
    shop_database.execute("ALTER TABLE shop.days ADD COLUMN half_month TIMESTAMP")
    shop_database.execute(
        "UPDATE shop.days SET half_month = date_trunc('month', ds) + INTERVAL (if(day(ds) > 15, 15, 0)) DAY"
    )
    manifest = shop_manifest.copy(deep=True)
    manifest.project_configuration.time_spines[0].custom_granularities = [
        PydanticTimeSpineCustomGranularityColumn(name="half_month")
    ]
    compiler = EhatCompiler(manifest, "duckdb")
    for item in ("Dimension('metric_time').grain('half_month')", "Dimension('metric_time__half_month')"):
        assert _days(compiler, shop_database, item) == 15
        sql = compiler.compile(["order_count"], [item]).sql
        assert sorted(row[1] for row in shop_database.execute(sql).fetchall()) == [14, 15, 15, 15, 16, 16]
    with pytest.raises(EhatQueryError) as exception_info:
        _days(compiler, shop_database, "Dimension('metric_time__half_month').grain('day')")
    assert exception_info.value.code == "INVALID_FILTER_SYNTAX"


def test_grain_of_other_dimension(shop_compiler: EhatCompiler) -> None:
    """A dimension that is not a date doesn't have grains."""
    shop_compiler.compile(["revenue"], where=["{{ Dimension('order__channel') }} = 'web'"])
    with pytest.raises(EhatQueryError) as exception_info:
        shop_compiler.compile(["revenue"], where=["{{ Dimension('order__channel__month') }} = 'web'"])
    assert exception_info.value.code == "INVALID_DIMENSION"


@pytest.mark.parametrize("item", _DIFFERENT_GRAIN_ITEMS)
def test_different_grains(shop_manifest: PydanticSemanticManifest, shop_compiler: EhatCompiler, item: str) -> None:
    """A grain in the name can't be changed by another one in a filter, group-by item, order-by item or saved query."""
    parser = shop_compiler._planner.query_parser
    queries: Sequence[tuple[Sequence[str], Sequence[str], Sequence[str], str]] = (
        ([], [f"{{{{ {item} }}}} = '2024-01-01'"], [], "INVALID_FILTER_SYNTAX"),
        ([item], [], [], "INVALID_QUERY"),
        (["metric_time__day", "metric_time__month"], [], [item], "INVALID_QUERY"),
    )
    for group_by, where, order_by, code in queries:
        with pytest.raises(EhatQueryError) as exception_info:
            parser.parse(["revenue"], group_by, where, order_by=order_by)
        assert exception_info.value.code == code

    for is_filter in (True, False):
        manifest = shop_manifest.copy(deep=True)
        query_params = next(query for query in manifest.saved_queries if query.name == "big_sellers").query_params
        if is_filter:
            assert query_params.where is not None
            query_params.where.where_filters.append(
                PydanticWhereFilter(where_sql_template=f"{{{{ {item} }}}} > '2024'")
            )
        else:
            query_params.group_by.append(item)
        issues = EhatCompiler(manifest, "duckdb").validate().issues
        assert any("Received different grains" in issue.message for issue in issues)
