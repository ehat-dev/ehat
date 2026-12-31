from __future__ import annotations

from dataclasses import dataclass

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from typing_extensions import override


@dataclass(frozen=True)
class InvalidLimitIssue(EhatQueryResolutionIssue):
    """Describes an issue with the query where the limit is invalid."""

    limit: int

    @staticmethod
    def from_parameters(  # noqa: D102
        limit: int, query_resolution_path: EhatQueryResolutionPath
    ) -> InvalidLimitIssue:  # noqa: D102
        return InvalidLimitIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            query_resolution_path=query_resolution_path,
            limit=limit,
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        return f"The limit {repr(self.limit)} is not >= 0."

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> InvalidLimitIssue:
        return InvalidLimitIssue(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
            limit=self.limit,
        )
