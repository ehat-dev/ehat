"""Result checks for filters with a line break in a value or after a comment."""

from __future__ import annotations

import logging

import pytest

from ehat.engine.ehat_engine import EhatQueryRequest
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

_COUNTRY = "{{ Dimension('listing__country_latest') }}"


@pytest.mark.duckdb_only
@pytest.mark.parametrize("optimization_level", list(SqlOptimizationLevel), ids=lambda level: level.value)
@pytest.mark.parametrize(
    "where",
    (
        f"{_COUNTRY} || CHR(10) || '!' = 'us\n!'",
        # Several kinds of quotes, and an even number of each in every line.
        f"{_COUNTRY} || CHR(39) || CHR(10) || CHR(39) = $$us'\n'$$",
        f"{_COUNTRY} = 'us' -- don't look\nAND {_COUNTRY} || CHR(10) = 'us\n'",
        f"{_COUNTRY} = 'us' -- the last line",
        f"\n-- the first line\n{_COUNTRY} = 'us'",
        # Python also sees this character as the end of a line.
        f"{_COUNTRY} || CHR(8232) || '!' = 'us\u2028!'",
    ),
)
def test_filter_with_line_break(
    it_helpers: IntegrationTestHelpers, where: str, optimization_level: SqlOptimizationLevel
) -> None:
    """Indentation must not change a value in quotes, and a comment must not hide other parts of the query."""
    rows = []
    for constraint in (f"{_COUNTRY} = 'us'", where):
        result = it_helpers.ehat_engine.query(
            EhatQueryRequest.create(
                metric_names=("bookings", "instant_booking_value", "views"),
                group_by_names=("metric_time__day", "listing__country_latest"),
                where_constraints=(constraint,),
                order_by_names=("metric_time__day",),
                sql_optimization_level=optimization_level,
            )
        ).result_df
        if result is None:
            pytest.fail("Expected a result")
        rows.append(result.rows)
    expected, actual = rows
    if not expected or actual != expected:
        pytest.fail(f"Expected {len(expected)} rows, got {len(actual)}: {expected[:3]=} {actual[:3]=}")
