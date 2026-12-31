from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable

from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.toolkit.string_helpers import ehat_indent

from ehat_semantic_interfaces.enum_extension import assert_values_exhausted
from tests_ehat.release_validation.explain_runner import ExplainQueryStatus, ExplainTaskResult
from tests_ehat.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)


def assert_explain_tester_results_equal(
    request: FixtureRequest, ehat_test_configuration: EhatTestConfiguration, results: Iterable[ExplainTaskResult]
) -> None:
    """Snapshot the results of `DuckDbExplainTester`.

    The snapshot is of the form:

    query_id:
      status: ...
      explain_sql: ...
      ehat_exception: ...
      ...
    """
    sorted_results = sorted(results, key=lambda result: result.request_name)
    snapshot_lines = []
    for result in sorted_results:
        file_path_set = result.result_file_path_set
        snapshot_lines.append(f"{result.request_name}:")
        request_lines = [f"status: {result.status.name}"]
        result_status = result.status
        if result_status is ExplainQueryStatus.PASS:
            request_lines.append(_render_section("explain_sql", file_path_set.explain_sql_file_path))
        elif result_status is ExplainQueryStatus.EHAT_UNSUPPORTED:
            request_lines.append(_render_section("ehat_unsupported", file_path_set.ehat_unsupported_file_path))
        elif result_status is ExplainQueryStatus.SQL_EXCEPTION:
            request_lines.append(_render_section("explain_sql", file_path_set.explain_sql_file_path))
            request_lines.append(_render_section("sql_exception", file_path_set.sql_exception_file_path))
        elif result_status is ExplainQueryStatus.EHAT_EXCEPTION:
            request_lines.append(_render_section("ehat_exception", file_path_set.ehat_exception_file_path))
        elif result_status is ExplainQueryStatus.EHAT_EXCEPTION:
            pass
        else:
            assert_values_exhausted(result_status)

        snapshot_lines.append(ehat_indent("\n".join(request_lines)) + "\n")

    assert_str_snapshot_equal(
        request=request, ehat_test_configuration=ehat_test_configuration, snapshot_str="\n".join(snapshot_lines)
    )


def _render_section(section_name: str, file_path: Path) -> str:
    with open(file_path) as f:
        return "\n".join(
            [
                f"{section_name}:",
                ehat_indent(f.read()),
            ]
        )
