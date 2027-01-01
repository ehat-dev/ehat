from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Sized, Tuple

from ehat_semantics.model.semantic_model_derivation import SemanticModelDerivation
from ehat_semantics.query.group_by_item.filter_spec_resolution.filter_spec_lookup import (
    FilterSpecResolutionLookUp,
)
from ehat_semantics.query.group_by_item.resolution_dag.dag import GroupByItemResolutionDag
from ehat_semantics.query.issues.issues_base import EhatQueryResolutionIssueSet
from ehat_semantics.query.other_paths import OtherPaths
from ehat_semantics.query.resolver_inputs.base_resolver_inputs import EhatQueryResolverInput
from ehat_semantics.specs.query_spec import EhatQuerySpec
from ehat_semantics.toolkit.ehat_logging.pretty_print import ehat_pformat
from ehat_semantics.toolkit.merger import Mergeable
from typing_extensions import override

from ehat_semantic_interfaces.references import SemanticModelReference


@dataclass(frozen=True)
class InputToIssueSetMappingItem:
    """A mapping item that associates an input to issues generated when resolving the input."""

    resolver_input: EhatQueryResolverInput
    issue_set: EhatQueryResolutionIssueSet


@dataclass(frozen=True)
class InputToIssueSetMapping(Mergeable, Sized):
    """Collection of InputToIssueSetMappingItems.

    This implements Sized to aid ehat_pformat(). Sized is used in ehat_pformat() when excluding display of empty items.
    """

    items: Tuple[InputToIssueSetMappingItem, ...]

    @property
    def has_issues(self) -> bool:  # noqa: D102
        return any(item.issue_set.has_issues for item in self.items)

    @property
    def merged_issue_set(self) -> EhatQueryResolutionIssueSet:
        """Return an issue set that contains all issues in the included mapping items."""
        return EhatQueryResolutionIssueSet.merge_iterable(item.issue_set for item in self.items)

    @override
    def merge(self, other: InputToIssueSetMapping) -> InputToIssueSetMapping:
        return InputToIssueSetMapping(items=self.items + other.items)

    @classmethod
    @override
    def empty_instance(cls) -> InputToIssueSetMapping:
        return InputToIssueSetMapping(
            items=(),
        )

    @staticmethod
    def from_one_item(  # noqa: D102
        resolver_input: EhatQueryResolverInput, issue_set: EhatQueryResolutionIssueSet
    ) -> InputToIssueSetMapping:
        return InputToIssueSetMapping(
            items=(InputToIssueSetMappingItem(resolver_input=resolver_input, issue_set=issue_set),)
        )

    @override
    def __len__(self) -> int:
        return len(self.items)


@dataclass(frozen=True)
class EhatQueryResolution(SemanticModelDerivation):
    """The result of resolving query inputs to specs."""

    # Can be None if there were errors.
    query_spec: Optional[EhatQuerySpec]
    # The resolution DAG generated for the query.
    resolution_dag: Optional[GroupByItemResolutionDag]
    # The lookup that is used later in the DataflowPlanBuilder to figure out which specs are required by the filters
    # in the queries / metrics.
    filter_spec_lookup: FilterSpecResolutionLookUp
    # Mapping of issues with the inputs.
    input_to_issue_set: InputToIssueSetMapping
    # The semantic models that would be queried to resolve the query.
    queried_semantic_models: Tuple[SemanticModelReference, ...]
    # For the names in the query that have multiple paths.
    other_paths: Tuple[OtherPaths, ...] = ()

    @property
    @override
    def derived_from_semantic_models(self) -> Sequence[SemanticModelReference]:
        return self.queried_semantic_models

    @property
    def checked_query_spec(self) -> EhatQuerySpec:
        """Returns the query_spec, but if EhatQueryResolution.has_errors was True, raise a RuntimeError."""
        if self.input_to_issue_set.has_issues:
            raise RuntimeError(
                f"Can't get the query spec because errors were present in the resolution:\n"
                f"{ehat_pformat(self.input_to_issue_set.has_issues)}"
            )
        if self.query_spec is None:
            raise RuntimeError("If there were no errors, query_spec should have been populated.")
        return self.query_spec

    @property
    def has_errors(self) -> bool:  # noqa: D102
        return self.input_to_issue_set.has_issues or self.filter_spec_lookup.has_errors
