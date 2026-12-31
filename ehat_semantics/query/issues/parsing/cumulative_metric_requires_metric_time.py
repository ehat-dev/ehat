from __future__ import annotations

from dataclasses import dataclass

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from typing_extensions import override

from ehat_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from ehat_semantic_interfaces.references import MetricReference


@dataclass(frozen=True)
class CumulativeMetricRequiresMetricTimeIssue(EhatQueryResolutionIssue):
    """Describes an issue with a query that includes a cumulative metric but does not include metric_time."""

    metric_reference: MetricReference

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        return (
            f"The query includes a cumulative metric {repr(self.metric_reference.element_name)} that does not "
            f"accumulate over all-time, but the group-by items do not include {repr(METRIC_TIME_ELEMENT_NAME)} "
            "or the metric's agg_time_dimension."
        )

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> CumulativeMetricRequiresMetricTimeIssue:
        return CumulativeMetricRequiresMetricTimeIssue(
            issue_type=self.issue_type,
            parent_issues=self.parent_issues,
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
            metric_reference=self.metric_reference,
        )

    @staticmethod
    def from_parameters(  # noqa: D102
        metric_reference: MetricReference, query_resolution_path: EhatQueryResolutionPath
    ) -> CumulativeMetricRequiresMetricTimeIssue:
        return CumulativeMetricRequiresMetricTimeIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            query_resolution_path=query_resolution_path,
            metric_reference=metric_reference,
        )
