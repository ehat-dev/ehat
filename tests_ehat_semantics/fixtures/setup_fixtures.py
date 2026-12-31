from __future__ import annotations

import logging

import _pytest.config
import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import (
    DISPLAY_SNAPSHOTS_CLI_FLAG,
    OVERWRITE_SNAPSHOTS_CLI_FLAG,
    add_display_snapshots_cli_flag,
    add_overwrite_snapshots_cli_flag,
)

from tests_ehat_semantics import TESTS_EHAT_SEMANTICS_DIRECTORY_ANCHOR

logger = logging.getLogger(__name__)


def pytest_addoption(parser: _pytest.config.argparsing.Parser) -> None:
    """Add options for running pytest through the CLI."""
    add_overwrite_snapshots_cli_flag(parser)
    add_display_snapshots_cli_flag(parser)


def ehat_add_slow_marker(config: _pytest.config.Config) -> None:  # noqa: D103
    config.addinivalue_line(
        name="markers",
        line="slow: mark tests as taking a long time to run.",
    )


def pytest_configure(config: _pytest.config.Config) -> None:
    """Hook as specified by the pytest API for configuration."""
    ehat_add_slow_marker(config)


@pytest.fixture(scope="session")
def ehat_test_configuration(  # noqa: D103
    request: FixtureRequest,
) -> EhatTestConfiguration:
    return EhatTestConfiguration(
        sql_engine_url="N/A",
        sql_engine_password="N/A",
        ehat_system_schema="N/A",
        ehat_source_schema="N/A",
        display_snapshots=bool(request.config.getoption(DISPLAY_SNAPSHOTS_CLI_FLAG, default=False)),
        display_graphs=False,
        overwrite_snapshots=bool(request.config.getoption(OVERWRITE_SNAPSHOTS_CLI_FLAG, default=False)),
        use_persistent_source_schema=False,
        snapshot_directory=TESTS_EHAT_SEMANTICS_DIRECTORY_ANCHOR.directory.joinpath("snapshots"),
        tests_directory=TESTS_EHAT_SEMANTICS_DIRECTORY_ANCHOR.directory,
    )
