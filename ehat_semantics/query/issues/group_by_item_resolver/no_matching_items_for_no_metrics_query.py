from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from typing_extensions import override


@dataclass(frozen=True)
class NoMatchingItemsForNoMetricsQuery(EhatQueryResolutionIssue):
    """Describes an issue with the query where there are no matching items for a no-metrics / distinct values query."""

    @staticmethod
    def from_parameters(  # noqa: D102
        parent_issues: Sequence[EhatQueryResolutionIssue],
        query_resolution_path: EhatQueryResolutionPath,
    ) -> NoMatchingItemsForNoMetricsQuery:
        return NoMatchingItemsForNoMetricsQuery(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=tuple(parent_issues),
            query_resolution_path=query_resolution_path,
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        # Could be useful to list the candidates, but it makes the logs very long.
        return (
            "The given input does not match any of the available group-by-items for a distinct\n"
            "values query without metrics."
        )

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> NoMatchingItemsForNoMetricsQuery:
        return NoMatchingItemsForNoMetricsQuery(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
        )
