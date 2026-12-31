from __future__ import annotations

from dataclasses import dataclass

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from ehat_semantics.query.resolver_inputs.query_resolver_inputs import ResolverInputForQuery
from typing_extensions import override


@dataclass(frozen=True)
class NoMetricOrGroupByIssue(EhatQueryResolutionIssue):
    """Describes an issue with the query where there are no metrics or group by inputs in the query."""

    resolver_input_for_query: ResolverInputForQuery

    @staticmethod
    def from_parameters(  # noqa: D102
        resolver_input_for_query: ResolverInputForQuery, query_resolution_path: EhatQueryResolutionPath
    ) -> NoMetricOrGroupByIssue:
        return NoMetricOrGroupByIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            resolver_input_for_query=resolver_input_for_query,
            query_resolution_path=query_resolution_path,
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        return "There are no metrics or group by items requested in the query."

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> NoMetricOrGroupByIssue:
        return NoMetricOrGroupByIssue(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            resolver_input_for_query=self.resolver_input_for_query,
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
        )
