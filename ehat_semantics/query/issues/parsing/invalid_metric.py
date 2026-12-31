from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence, Tuple

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from ehat_semantics.toolkit.ehat_logging.pretty_print import ehat_pformat
from ehat_semantics.toolkit.string_helpers import ehat_indent
from typing_extensions import override


@dataclass(frozen=True)
class InvalidMetricIssue(EhatQueryResolutionIssue):
    """Describes when a metric specified as an input to a query does not match any of the known metrics."""

    metric_suggestions: Tuple[str, ...]

    @staticmethod
    def from_parameters(  # noqa: D102
        metric_suggestions: Sequence[str],
        query_resolution_path: EhatQueryResolutionPath,
    ) -> InvalidMetricIssue:
        return InvalidMetricIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            metric_suggestions=tuple(metric_suggestions),
            query_resolution_path=query_resolution_path,
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        return (
            f"The given input does not exactly match any known metrics.\n\n"
            f"Suggestions:\n"
            f"{ehat_indent(ehat_pformat(list(self.metric_suggestions)))}"
        )

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> InvalidMetricIssue:
        return InvalidMetricIssue(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
            metric_suggestions=self.metric_suggestions,
        )
