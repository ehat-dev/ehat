from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Sequence, Tuple

from ehat_semantics.naming.object_builder_scheme import ObjectBuilderNamingScheme
from ehat_semantics.query.group_by_item.candidate_push_down.group_by_item_candidate import GroupByItemCandidateSet
from ehat_semantics.query.group_by_item.resolution_dag.resolution_nodes.base_node import GroupByItemResolutionNode
from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.candidate_path_names import candidate_path_names
from ehat_semantics.query.issues.issues_base import (
    EhatQueryIssueType,
    EhatQueryResolutionIssue,
)
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.toolkit.ehat_logging.pretty_print import PrettyFormatDictOption, ehat_pformat
from ehat_semantics.toolkit.string_helpers import ehat_indent
from typing_extensions import override


@dataclass(frozen=True)
class NoCommonItemsInParents(EhatQueryResolutionIssue):
    """Describes an issue during group-by-item resolution where parents don't have common items that match a pattern.

    Currently, this only occurs when resolving a time dimension specified without a grain in a where filter. In such
    cases, only the time dimension at the defined grain is available from parents. This is how we defined how such
    ambiguous time dimensions should be resolved.

    e.g. a query for a daily metric and a monthly metric would consist of a query node with the daily metric node and
    the monthly metric node as the parents.

    To resolve a query filter like "{{ TimeDimension('metric_time') }} = '2020-01-01'", the query node would receive
    metric_time__day from the daily metric node and metric_time__month from the monthly metric node. Then this issue
    would be created to let the user know that the ambiguous group-by-item in the where filter can't be resolved.
    """

    parent_candidate_sets: Tuple[GroupByItemCandidateSet, ...]
    # If the parents use different entity paths for the input, the items that can be used for the whole query instead.
    candidate_specs: Tuple[LinkableInstanceSpec, ...]

    @staticmethod
    def from_parameters(  # noqa: D102
        query_resolution_path: EhatQueryResolutionPath,
        parent_node_to_candidate_set: Dict[GroupByItemResolutionNode, GroupByItemCandidateSet],
        parent_issues: Sequence[EhatQueryResolutionIssue],
        candidate_specs: Sequence[LinkableInstanceSpec],
    ) -> NoCommonItemsInParents:
        return NoCommonItemsInParents(
            issue_type=EhatQueryIssueType.ERROR,
            query_resolution_path=query_resolution_path,
            parent_candidate_sets=tuple(candidate_set for _, candidate_set in parent_node_to_candidate_set.items()),
            parent_issues=tuple(parent_issues),
            candidate_specs=tuple(candidate_specs),
        )

    @property
    @override
    def candidate_paths(self) -> Tuple[str, ...]:
        return candidate_path_names(self.candidate_specs)

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        last_path_item = self.query_resolution_path.last_item
        last_path_item_parent_descriptions = ", ".join(
            [parent_node.ui_description for parent_node in last_path_item.parent_nodes]
        )
        naming_scheme = (
            associated_input.input_pattern_description.naming_scheme
            if associated_input.input_pattern_description is not None
            else ObjectBuilderNamingScheme()
        )

        parent_to_available_items = {}
        for candidate_set in self.parent_candidate_sets:
            resolution_node = candidate_set.path_from_leaf_node.last_item
            spec_as_strs = tuple(naming_scheme.input_str(spec) for spec in candidate_set.specs)
            parent_to_available_items["Matching items for: " + resolution_node.ui_description] = [
                (spec_str if spec_str is not None else "None") for spec_str in spec_as_strs
            ]

        candidate_paths = self.candidate_paths
        return "\n\n".join(
            (
                f"{last_path_item.ui_description} is built from:",
                f"{ehat_indent(last_path_item_parent_descriptions)}.",
                "However, the given input does not match to a common item that is available to those parents:",
                f"{ehat_indent(ehat_pformat(parent_to_available_items, format_option=PrettyFormatDictOption(max_line_length=80)))}",
                "For time-dimension inputs, please specify a time grain as resolution of ambiguous grains"
                "\nis successful only when the parents have the same defined time grain.",
            )
            + (
                (
                    "The parents use different entity paths for this input. To choose one, use its full name:",
                    ehat_indent(ehat_pformat(list(candidate_paths))),
                )
                if candidate_paths
                else ()
            )
        )

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> NoCommonItemsInParents:
        return NoCommonItemsInParents(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
            parent_candidate_sets=tuple(
                candidate_set.with_path_prefix(path_prefix) for candidate_set in self.parent_candidate_sets
            ),
            candidate_specs=self.candidate_specs,
        )
