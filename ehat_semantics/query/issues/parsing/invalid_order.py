from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence, Tuple

from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.candidate_path_names import candidate_path_names
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from ehat_semantics.query.resolver_inputs.query_resolver_inputs import (
    ResolverInputForOrderByItem,
)
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.toolkit.ehat_logging.pretty_print import ehat_pformat
from ehat_semantics.toolkit.string_helpers import ehat_indent
from typing_extensions import override


@dataclass(frozen=True)
class InvalidOrderByItemIssue(EhatQueryResolutionIssue):
    """Describes a query issue where the order-by item does not match one of the queried metrics / group-by-items."""

    order_by_item_input: ResolverInputForOrderByItem
    # The items in the query that the input could mean.
    candidate_specs: Tuple[LinkableInstanceSpec, ...]

    @staticmethod
    def from_parameters(  # noqa: D102
        order_by_item_input: ResolverInputForOrderByItem,
        query_resolution_path: EhatQueryResolutionPath,
        candidate_specs: Sequence[LinkableInstanceSpec],
    ) -> InvalidOrderByItemIssue:
        return InvalidOrderByItemIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            query_resolution_path=query_resolution_path,
            order_by_item_input=order_by_item_input,
            candidate_specs=tuple(candidate_specs),
        )

    @property
    @override
    def candidate_paths(self) -> Tuple[str, ...]:
        return candidate_path_names(self.candidate_specs)

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        description = (
            f"The order-by item {repr(self.order_by_item_input.input_obj)} does not match exactly one "
            f"of the query items."
        )
        candidate_paths = self.candidate_paths
        if candidate_paths:
            description += (
                f"\n\nTo choose one, use its full name:\n\n{ehat_indent(ehat_pformat(list(candidate_paths)))}"
            )
        return description

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> InvalidOrderByItemIssue:
        return InvalidOrderByItemIssue(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
            order_by_item_input=self.order_by_item_input,
            candidate_specs=self.candidate_specs,
        )
