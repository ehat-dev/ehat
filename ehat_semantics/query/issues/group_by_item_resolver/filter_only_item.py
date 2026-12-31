from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from typing_extensions import override

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FilterOnlyItemIssue(EhatQueryResolutionIssue):
    """Describes an invalid use of an item that can only be used in a filter. See `FilterOnlyItemResolver`."""

    description: str

    @staticmethod
    def for_group_by(model_names: Sequence[str], query_resolution_path: EhatQueryResolutionPath) -> FilterOnlyItemIssue:
        """The item was used to group a query."""
        return FilterOnlyItemIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            query_resolution_path=query_resolution_path,
            description=(
                "The given input can only be used in a filter, not to group or select. A row of the metric can have many "
                f"matching rows in {_describe_models(model_names)}, so it would be counted more than once."
            ),
        )

    @staticmethod
    def for_ambiguous_name(
        model_names: Sequence[str], query_resolution_path: EhatQueryResolutionPath
    ) -> FilterOnlyItemIssue:
        """The item is defined in multiple models."""
        return FilterOnlyItemIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            query_resolution_path=query_resolution_path,
            description=(
                f"The given input is ambiguous and can't be resolved. It is defined in {_describe_models(model_names)}. "
                f"Rename the dimension in one of them."
            ),
        )

    @staticmethod
    def for_mixed_filter(
        where_sql_template: str, input_str: str, model_name: str, query_resolution_path: EhatQueryResolutionPath
    ) -> FilterOnlyItemIssue:
        """The item was used in a filter that also has items from other models."""
        return FilterOnlyItemIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            query_resolution_path=query_resolution_path,
            description=(
                f"Split this filter into separate filters: {repr(where_sql_template)}. {input_str} tests if there is a "
                f"matching row in {_describe_models((model_name,))}, so the filter can't have items from other semantic "
                f"models."
            ),
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        return self.description

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> FilterOnlyItemIssue:
        return FilterOnlyItemIssue(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
            description=self.description,
        )


def _describe_models(model_names: Sequence[str]) -> str:
    """e.g. `("a", "b")` -> "semantic model 'a' and semantic model 'b'"."""
    return " and ".join(f"semantic model {repr(model_name)}" for model_name in sorted(model_names))
