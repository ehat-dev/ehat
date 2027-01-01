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

from ehat_semantic_interfaces.naming.keywords import DUNDER

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CollectionIssue(EhatQueryResolutionIssue):
    """Describes an invalid use of a collection or its fields. See `Collection`."""

    description: str

    @staticmethod
    def create(description: str, query_resolution_path: EhatQueryResolutionPath) -> CollectionIssue:  # noqa: D102
        return CollectionIssue(
            issue_type=EhatQueryIssueType.ERROR,
            parent_issues=(),
            query_resolution_path=query_resolution_path,
            description=description,
        )

    @staticmethod
    def for_picked_row(
        path: str, field_names: Sequence[str], query_resolution_path: EhatQueryResolutionPath
    ) -> CollectionIssue:
        """The name of a picked row was used like a field. e.g. `order__latest_shipment`."""
        return CollectionIssue.create(
            description=f"`{path}` is a row. Use one of its fields: "
            + ", ".join(f"`{path}{DUNDER}{field_name}`" for field_name in field_names),
            query_resolution_path=query_resolution_path,
        )

    @staticmethod
    def _describe_picked_fields(path: str, field_name: str, picked_row_names: Sequence[str]) -> str:
        """If there are rows of the collection with a name in `pick_one`, their fields can be used instead."""
        if len(picked_row_names) == 0:
            return ""
        entity_name = path.rpartition(DUNDER)[0]
        return "\n\nOr use the value of one row: " + ", ".join(
            f"`{entity_name}{DUNDER}{name}{DUNDER}{field_name}`" for name in picked_row_names
        )

    @staticmethod
    def for_field(
        path: str, field_name: str, picked_row_names: Sequence[str], query_resolution_path: EhatQueryResolutionPath
    ) -> CollectionIssue:
        """A field of a collection was used like a normal one in a filter."""
        entity_name = path.rpartition(DUNDER)[0]
        return CollectionIssue.create(
            description=(
                f"`{field_name}` is a field of `{path}`. There can be many of those for each `{entity_name}`, so it can "
                f"only be used in a filter with EXISTS:\n\n"
                f"  EXISTS({path} WHERE {field_name} = ...)       at least one has this value\n"
                f"  NOT EXISTS({path} WHERE {field_name} = ...)   none has this value\n"
                f"  EXISTS({path} WHERE {field_name} <> ...)      at least one has another value"
                + CollectionIssue._describe_picked_fields(path, field_name, picked_row_names)
            ),
            query_resolution_path=query_resolution_path,
        )

    @staticmethod
    def for_group_by(
        path: str, field_name: str, picked_row_names: Sequence[str], query_resolution_path: EhatQueryResolutionPath
    ) -> CollectionIssue:
        """A field of a collection was used like a normal one in a group-by."""
        entity_name = path.rpartition(DUNDER)[0]
        return CollectionIssue.create(
            description=(
                f"`{field_name}` is a field of `{path}`. There can be many of those for each `{entity_name}`. To count "
                f"the `{entity_name}` under each of them, group by:\n\n"
                f"  EACH({path}.{field_name})"
                + CollectionIssue._describe_picked_fields(path, field_name, picked_row_names)
            ),
            query_resolution_path=query_resolution_path,
        )

    @override
    def ui_description(self, associated_input: EhatQueryResolverInput) -> str:
        return self.description

    @override
    def with_path_prefix(self, path_prefix: EhatQueryResolutionPath) -> CollectionIssue:
        return CollectionIssue(
            issue_type=self.issue_type,
            parent_issues=tuple(issue.with_path_prefix(path_prefix) for issue in self.parent_issues),
            query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix),
            description=self.description,
        )
