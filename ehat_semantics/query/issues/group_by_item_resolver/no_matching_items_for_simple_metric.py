from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Sequence, Tuple

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from ehat_semantics.toolkit.ehat_logging.pretty_print import PrettyFormatDictOption, ehat_pformat
from ehat_semantics.toolkit.string_helpers import ehat_indent
from typing_extensions import override

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NoMatchingItemsForSimpleMetric(EhatQueryResolutionIssue):
    """Describes an issue with the query where there are no matching items for a simple-metric input.

    This can happen if the user specifies a group-by-item that does not exist or is not available for the measure.
    """

    suggestions: Tuple[str, ...]

    @staticmethod
    def create(  # noqa: D102
        parent_issues: Sequence[EhatQueryResolutionIssue],
        query_resolution_path: EhatQueryResolutionPath,
        input_suggestions: Sequence[str],
    ) -> NoMatchingItemsForSimpleMetric:
        return NoMatchingItemsForSimpleMetric(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=tuple(parent_issues),
            query_resolution_path=query_resolution_path,
            suggestions=tuple(input_suggestions),
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        lines = [
            f"The given input does not match any of the available group-by-items for\n"
            f"{self.query_resolution_path.last_item.ui_description}. Common issues are:\n",
            ehat_indent(
                "* Incorrect names.\n"
                "* No valid join paths exist from the measure to the group-by-item.\n"
                "  (fan-out join support is pending).\n"
                "* There are multiple matching join paths.\n"
                "  (disambiguation support is pending)."
            ),
        ]

        if len(self.suggestions) > 0:
            lines.append(
                f"\nSuggestions:\n{ehat_indent(ehat_pformat(list(self.suggestions), format_option=PrettyFormatDictOption(max_line_length=80)))}"
            )
        return "\n".join(lines)

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> NoMatchingItemsForSimpleMetric:
        return NoMatchingItemsForSimpleMetric(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
            suggestions=self.suggestions,
        )
