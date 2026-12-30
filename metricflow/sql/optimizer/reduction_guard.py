"""Decide when projecting directly from a subquery would change the result."""

from __future__ import annotations

import logging

from metricflow.sql.sql_select_node import SqlSelectStatementNode

logger = logging.getLogger(__name__)


def projects_column_references(node: SqlSelectStatementNode) -> bool:
    """Return whether every output is an unmodified input column."""
    return all(column.expr.as_column_reference_expression is not None for column in node.select_columns)


def preserves_row_count(node: SqlSelectStatementNode, source: SqlSelectStatementNode) -> bool:
    """Guard against losing a DISTINCT, moving a LIMIT, or removing a scalar aggregate."""
    if node.distinct or source.distinct:
        return False
    # Plain projections can merge consecutive limits, including zero.
    if source.limit is not None and (
        node.where is not None or node.group_bys or node.order_bys or not projects_column_references(node)
    ):
        return False
    # Substitution would drop an unreferenced aggregate, e.g. SELECT 1 FROM (SELECT SUM(x) ...).
    if source.group_bys:
        return True
    projected_aliases = {
        reference.col_ref.column_name
        for column in node.select_columns
        for reference in column.expr.lineage.column_reference_exprs
        if reference.col_ref.table_alias == node.from_source_alias
    }
    return not source.missing_aggregate_aliases(projected_aliases)


def captures_raw_sql_alias(node: SqlSelectStatementNode, source: SqlSelectStatementNode) -> bool:
    """Keep raw SQL in its original scope when SELECT aliases can shadow unqualified inputs."""
    # ClickHouse can substitute a new alias in WHERE or SELECT, e.g. day AS orders, revenue / orders.
    if source.where is not None and source.where.lineage.contains_string_exprs:
        return True
    new_aliases = {
        column.column_alias
        for column in node.select_columns
        if column.expr.as_column_reference_expression is None
        or column.expr.as_column_reference_expression.col_ref.column_name != column.column_alias
    }
    # Absence proves no capture. A substring match (e.g. id in order_id) is conservative.
    return bool(new_aliases) and any(
        alias in raw.sql_expr
        for column in source.select_columns
        for raw in column.expr.lineage.string_exprs
        for alias in new_aliases
    )
