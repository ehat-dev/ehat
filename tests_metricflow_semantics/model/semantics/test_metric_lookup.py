from __future__ import annotations

import logging
from copy import deepcopy

import pytest
from metricflow_semantics.errors.error_classes import InvalidManifestException
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from metricflow_semantic_interfaces.implementations.metric import PydanticMetricInput, PydanticMetricTimeWindow
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.references import MetricReference
from metricflow_semantic_interfaces.type_enums import TimeGranularity
from metricflow_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from metricflow_semantic_interfaces.validations.validator_helpers import SemanticManifestValidationException

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    "numerator, denominator",
    [
        (
            PydanticMetricInput(name="bookings", filter="{{ Dimension('booking__is_instant') }}"),
            PydanticMetricInput(name="bookings"),
        ),
        (
            PydanticMetricInput(name="bookings", alias="VIEWS"),
            PydanticMetricInput(name="views"),
        ),
        (PydanticMetricInput(name="views", alias="views"), PydanticMetricInput(name="views")),
        (PydanticMetricInput(name="views", alias="Total"), PydanticMetricInput(name="views", alias="total")),
        (
            PydanticMetricInput(name="views", alias="total", offset_window=PydanticMetricTimeWindow.parse("1 month")),
            PydanticMetricInput(name="views", alias="total"),
        ),
        (
            PydanticMetricInput(name="views"),
            PydanticMetricInput(name="views", offset_to_grain="year"),
        ),
    ],
)
def test_ambiguous_ratio_inputs(
    simple_semantic_manifest: PydanticSemanticManifest, numerator: PydanticMetricInput, denominator: PydanticMetricInput
) -> None:
    """Both validation and building the compiler lookup must reject an ambiguous ratio."""
    manifest = deepcopy(simple_semantic_manifest)
    ratio = next(metric for metric in manifest.metrics if metric.name == "bookings_per_view")
    ratio.type_params.numerator = numerator
    ratio.type_params.denominator = denominator

    message = "bookings_per_view.*numerator.*denominator.*alias"
    with pytest.raises(SemanticManifestValidationException, match=message):
        SemanticManifestValidator().checked_validations(manifest)
    with pytest.raises(InvalidManifestException, match=message):
        SemanticManifestLookup(manifest)


@pytest.mark.parametrize("alias", ["views ", "views\n", '"views"'])
def test_malformed_ratio_alias(simple_semantic_manifest: PydanticSemanticManifest, alias: str) -> None:
    """SQL can resolve a malformed alias to the same column as the other input."""
    manifest = deepcopy(simple_semantic_manifest)
    ratio = next(metric for metric in manifest.metrics if metric.name == "bookings_per_view")
    ratio.type_params.numerator = PydanticMetricInput(name="bookings", alias=alias)

    message = "bookings_per_view.*numerator alias.*unquoted"
    with pytest.raises(SemanticManifestValidationException, match=message):
        SemanticManifestValidator().checked_validations(manifest)
    with pytest.raises(InvalidManifestException, match=message):
        SemanticManifestLookup(manifest)


@pytest.mark.parametrize("alias", [None, "v", "View__Total"])
def test_identical_ratio_inputs(simple_semantic_manifest: PydanticSemanticManifest, alias: str | None) -> None:
    """Matching aliases and empty or omitted filters allow the planner to reuse the input."""
    manifest = deepcopy(simple_semantic_manifest)
    ratio = next(metric for metric in manifest.metrics if metric.name == "bookings_per_view")
    ratio.type_params.numerator = PydanticMetricInput(name="views", alias=alias, filter=[])
    ratio.type_params.denominator = PydanticMetricInput(name="views", alias=alias)

    SemanticManifestValidator().checked_validations(manifest)
    SemanticManifestLookup(manifest)


def test_min_queryable_time_granularity_for_different_agg_time_grains(  # noqa: D103
    extended_date_semantic_manifest_lookup: SemanticManifestLookup,
) -> None:
    metric_lookup = extended_date_semantic_manifest_lookup.metric_lookup

    min_queryable_grain = metric_lookup.get_min_queryable_time_granularity(
        MetricReference("monthly_bookings_to_daily_bookings")
    )

    # Since `monthly_bookings_to_daily_bookings` is based on metrics with DAY and MONTH aggregation time grains,
    # the minimum queryable grain should be MONTH.
    assert min_queryable_grain == TimeGranularity.MONTH


def test_custom_offset_window_for_metric(
    simple_semantic_manifest_lookup: SemanticManifestLookup,
) -> None:
    """Test offset window with custom grain supplied."""
    metric = simple_semantic_manifest_lookup.metric_lookup.get_metric(MetricReference("bookings_offset_alien_day"))

    assert len(metric.input_metrics) == 1
    assert metric.input_metrics[0].offset_window == PydanticMetricTimeWindow(count=1, granularity="alien_day")
