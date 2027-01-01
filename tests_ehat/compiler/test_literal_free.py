"""Tests that values in a query don't get into errors or logs, since those can be personal data."""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable, Sequence

import ehat_semantics
import pytest
from ehat_semantics.errors.error_classes import InformativeUserError
from ehat_semantics.test_helpers.recorded_logging_context import recorded_logging_context
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat

import ehat
from ehat import EhatCompiler, EhatQueryError
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

# Looks like a name in the manifest, so that leaving out all text with special characters is not enough.
_CANARY = "canary_value"

_CHANNEL_FILTER = f"{{{{ Dimension('order__channel') }}}} = '{_CANARY}'"

# Metrics, group-by items, filters and the code of the error.
_INVALID_QUERIES: tuple[tuple[Sequence[str], Sequence[str], Sequence[str], str], ...] = (
    (["revenue"], [], [f"{{{{ Dimension('order__chanel') }}}} = '{_CANARY}'"], "INVALID_DIMENSION"),
    (["revenue"], [], [f"{{{{ Dimension('channel') }}}} = '{_CANARY}'"], "INVALID_FILTER_SYNTAX"),
    (["revenue"], [], [f"{{{{ Dimension('order__channel') }} = '{_CANARY}'"], "INVALID_FILTER_SYNTAX"),
    (["revenue"], [], [f"{{{{ Column('order__channel') }}}} = '{_CANARY}'"], "INVALID_FILTER_SYNTAX"),
    (["revenue"], [], [f"{{{{ {_CANARY} }}}} = 1"], "INVALID_FILTER_SYNTAX"),
    (["revenue"], [], [f"{{% if %}} '{_CANARY}'"], "INVALID_FILTER_SYNTAX"),
    (["revenue"], [], [f"{{{{ TimeDimension('metric_time', 'era') }}}} > '{_CANARY}'"], "INVALID_DIMENSION"),
    (
        ["revenue"],
        [],
        [f"{{{{ Dimension('metric_time__month').grain('day') }}}} > '{_CANARY}'"],
        "INVALID_FILTER_SYNTAX",
    ),
    (["revenue"], [], [f"{{{{ Dimension('order__channel__month') }}}} > '{_CANARY}'"], "INVALID_DIMENSION"),
    (["revenue"], [], [f"{{{{ Metric('sales', group_by=['seller']) }}}} > '{_CANARY}'"], "INVALID_DIMENSION"),
    (["revenue"], [], [f"{{{{ Metric('cost', group_by=['seller']) }}}} > '{_CANARY}'"], "PRIVATE_METRIC"),
    (["revenue"], [], [f"{{{{ Entity('buyer') }}}} IN (SELECT ((FROM '{_CANARY}'"], "INVALID_QUERY"),
    (["sales"], [], [_CHANNEL_FILTER], "UNKNOWN_METRIC"),
    (["cost"], [], [_CHANNEL_FILTER], "PRIVATE_METRIC"),
    (["revenue"], ["order__chanel"], [_CHANNEL_FILTER], "INVALID_DIMENSION"),
    (["revenue"], ["order__channel", "order__channel"], [_CHANNEL_FILTER], "INVALID_QUERY"),
    (["revenue_last_3_days"], [], [_CHANNEL_FILTER], "INVALID_QUERY"),
    ([], [], [_CHANNEL_FILTER], "INVALID_QUERY"),
)


def _check_has_no_canary(error: EhatQueryError) -> None:
    """Check everything that a caller could show or log, including chained exceptions."""
    attributes = (error.message, error.offending_item, error.candidates, error.competing_paths, error.args)
    assert _CANARY not in repr(attributes)
    assert _CANARY not in "".join(traceback.format_exception_only(error))
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest.mark.parametrize("metrics, group_by, where, code", _INVALID_QUERIES)
def test_errors(
    shop_compiler: EhatCompiler, metrics: Sequence[str], group_by: Sequence[str], where: Sequence[str], code: str
) -> None:
    """Errors name the semantic objects but not the values in a filter."""
    with pytest.raises(EhatQueryError) as exception_info:
        shop_compiler.compile(metrics, group_by, where)
    assert exception_info.value.code == code
    _check_has_no_canary(exception_info.value)


def test_error_for_ambiguous_path(simple_multi_hop_join_manifest: PydanticSemanticManifest) -> None:
    """The error for an ambiguous item in a filter has the paths but not the value."""
    compiler = EhatCompiler(simple_multi_hop_join_manifest, "duckdb")
    with pytest.raises(EhatQueryError) as exception_info:
        where = f"{{{{ Dimension('entity_0__country') }}}} = '{_CANARY}'"
        compiler.compile(["entity_1_and_entity_2_metric"], where=[where])
    assert exception_info.value.code == "AMBIGUOUS_JOIN_PATH"
    assert exception_info.value.competing_paths == ("entity_1__entity_0__country", "entity_2__entity_0__country")
    _check_has_no_canary(exception_info.value)


def test_engine_errors_have_the_canary(shop_compiler: EhatCompiler, sql_client: SqlClient) -> None:
    """Negative control: the text of the original exceptions has the value, and the check finds it."""
    engine = EhatEngine(shop_compiler._planner.lookup, sql_client)
    count = 0
    for metrics, group_by, where, _ in _INVALID_QUERIES:
        try:
            engine.explain(
                EhatQueryRequest.create(metric_names=metrics, group_by_names=group_by, where_constraints=where)
            )
        except InformativeUserError as exception:
            if _CANARY in str(exception):
                count += 1
    assert count >= 5

    error = EhatQueryError("INVALID_QUERY", candidates=(_CANARY,))
    with pytest.raises(AssertionError):
        _check_has_no_canary(error)


def _info_messages(action: Callable[[], object]) -> str:
    """Return what ehat logs at the INFO level or above."""
    with (
        recorded_logging_context(logging.getLogger(ehat.__name__), logging.INFO) as (_, handler),
        recorded_logging_context(logging.getLogger(ehat_semantics.__name__), logging.INFO) as (_, semantics_handler),
    ):
        action()
    return "\n".join(record.getMessage() for record in (*handler.log_records, *semantics_handler.log_records))


def test_logs(shop_compiler: EhatCompiler, sql_client: SqlClient) -> None:
    """The compiler and the engine log the names in a query and the number of filters, but not the filters."""
    engine = EhatEngine(shop_compiler._planner.lookup, sql_client)
    request = EhatQueryRequest.create(
        metric_names=["revenue"], group_by_names=["order__channel"], where_constraints=[_CHANNEL_FILTER]
    )

    def _run_engine() -> None:
        # This database doesn't have the table, so the query fails after all steps before it are logged.
        with pytest.raises(Exception, match="shop.orders"):
            engine.query(request)

    for action in (lambda: shop_compiler.compile(["revenue"], ["order__channel"], [_CHANNEL_FILTER]), _run_engine):
        messages = _info_messages(action)
        assert "revenue" in messages
        assert "order__channel" in messages
        # Short messages are on one line.
        assert "filter_count=1" in messages or "filter_count: 1" in messages
        assert _CANARY not in messages


def test_log_capture_finds_the_canary() -> None:
    """Negative control: the value is in the request, and `test_logs` fails if the request is logged."""
    request = EhatQueryRequest.create(metric_names=["revenue"], where_constraints=[_CHANNEL_FILTER])
    engine_logger = logging.getLogger(EhatEngine.__module__)
    messages = _info_messages(lambda: engine_logger.info(LazyFormat("Starting query request", ehat_request=request)))
    assert _CANARY in messages
