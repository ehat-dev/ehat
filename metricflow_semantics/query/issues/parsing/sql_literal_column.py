from __future__ import annotations

import logging
from dataclasses import dataclass, replace

from metricflow_semantics.query.group_by_item.resolution_path import MetricFlowQueryResolutionPath
from metricflow_semantics.query.issues.issues_base import MetricFlowQueryResolutionIssue
from metricflow_semantics.query.resolver_inputs.base_resolver_inputs import MetricFlowQueryResolverInput
from typing_extensions import override

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SqlLiteralColumnIssue(MetricFlowQueryResolutionIssue):
    """An unquoted column reference would evaluate to a SQL literal."""

    column_name: str

    @override
    def ui_description(self, associated_input: MetricFlowQueryResolverInput) -> str:
        return (
            f"Column name {self.column_name!r} is a SQL literal when unquoted. "
            "Change the name or alias to a distinct identifier such as 'is_true'."
        )

    @override
    def with_path_prefix(self, path_prefix: MetricFlowQueryResolutionPath) -> SqlLiteralColumnIssue:
        return replace(self, query_resolution_path=self.query_resolution_path.with_path_prefix(path_prefix))
