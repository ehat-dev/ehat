from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Tuple

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from ehat_semantics.toolkit.ehat_logging.pretty_print import ehat_pformat
from ehat_semantics.toolkit.string_helpers import ehat_indent
from typing_extensions import override

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InvalidMetricTimeDimensionIssue(EhatQueryResolutionIssue):
    """Describes when the `time_dimension` for a metric is not a time dimension in the semantic model of an input."""

    time_dimension: str
    # The simple metric that can't use the time dimension. It's the metric itself, or an input for it.
    simple_metric_name: str
    semantic_model_name: str
    time_dimension_suggestions: Tuple[str, ...]

    @staticmethod
    def from_parameters(  # noqa: D102
        time_dimension: str,
        simple_metric_name: str,
        semantic_model_name: str,
        time_dimension_suggestions: Tuple[str, ...],
        query_resolution_path: EhatQueryResolutionPath,
    ) -> InvalidMetricTimeDimensionIssue:
        return InvalidMetricTimeDimensionIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            time_dimension=time_dimension,
            simple_metric_name=simple_metric_name,
            semantic_model_name=semantic_model_name,
            time_dimension_suggestions=time_dimension_suggestions,
            query_resolution_path=query_resolution_path,
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        return (
            f"{self.time_dimension!r} can't be used as the time dimension because the semantic model"
            f" {self.semantic_model_name!r}, where the metric {self.simple_metric_name!r} is defined, does not have a"
            f" time dimension with that name.\n\n"
            f"Suggestions:\n"
            f"{ehat_indent(ehat_pformat(list(self.time_dimension_suggestions)))}"
        )

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> InvalidMetricTimeDimensionIssue:
        return replace(
            self,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
        )


@dataclass(frozen=True)
class ConversionMetricTimeDimensionIssue(EhatQueryResolutionIssue):
    """Describes when a `time_dimension` is given for a conversion metric, or for a metric that has one as an input.

    The time of the base event also decides which conversions are in the window, so another time dimension would change
    what the metric counts and not only where it's reported.
    """

    time_dimension: str
    conversion_metric_name: str

    @staticmethod
    def from_parameters(  # noqa: D102
        time_dimension: str,
        conversion_metric_name: str,
        query_resolution_path: EhatQueryResolutionPath,
    ) -> ConversionMetricTimeDimensionIssue:
        return ConversionMetricTimeDimensionIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            time_dimension=time_dimension,
            conversion_metric_name=conversion_metric_name,
            query_resolution_path=query_resolution_path,
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        return (
            f"The time dimension {self.time_dimension!r} can't be used because {self.conversion_metric_name!r} is a"
            f" conversion metric. Conversion metrics always use the `agg_time_dimension` of their inputs to match events."
        )

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> ConversionMetricTimeDimensionIssue:
        return replace(
            self,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
        )
