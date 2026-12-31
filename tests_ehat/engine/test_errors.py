from __future__ import annotations

import logging
from collections.abc import Mapping

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.errors.error_classes import UnknownMetricError
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture, SemanticManifestSetup
from tests_ehat.snapshot_utils import assert_object_snapshot_equal

logger = logging.getLogger(__name__)


def test_metadata_methods_with_invalid_metics(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Check the exception raised when invalid metric names are provided to metadata methods in `EhatEngine."""
    ehat_engine = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].ehat_engine
    results: dict[str, str] = {}

    # Include 1 valid and 2 invalid metric names.
    metric_names = ["bookings"] + [f"invalid_metric_{i}" for i in range(2)]

    for method_name, method in [
        ("entities_for_metrics", ehat_engine.entities_for_metrics),
        ("list_dimensions", ehat_engine.list_dimensions),
        ("list_group_bys", ehat_engine.list_group_bys),
        ("simple_dimensions_for_metrics", ehat_engine.simple_dimensions_for_metrics),
    ]:
        with pytest.raises(UnknownMetricError) as exception_info:
            method(metric_names=metric_names)  # type: ignore[operator]
        results[method_name] = str(exception_info.value)

    assert_object_snapshot_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        obj=results,
    )
