from __future__ import annotations

from metricflow_semantics.sql.sql_bind_parameters import SqlBindParameterSet
from metricflow_semantics.sql.sql_exprs import (
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlColumnReplacements,
    SqlComparison,
    SqlComparisonExpression,
    SqlLogicalExpression,
    SqlLogicalOperator,
    SqlStringExpression,
    SqlStringLiteralExpression,
)
from metricflow_semantics.sql.sql_table import SqlTable

from metricflow.sql.optimizer.rewriting_sub_query_reducer import (
    SqlRewritingSubQueryReducer,
    SqlRewritingSubQueryReducerVisitor,
)
from metricflow.sql.sql_plan import SqlSelectColumn
from metricflow.sql.sql_select_node import SqlSelectStatementNode
from metricflow.sql.sql_table_node import SqlTableNode


def test_combined_where_rewrites_outer_references() -> None:
    """Both sides of a combined WHERE must reference the surviving source alias."""
    source = SqlSelectStatementNode.create(
        description="Filtered source",
        select_columns=(SqlSelectColumn.from_column_reference("src0", "ds"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="observations")),
        from_source_alias="src0",
        where=SqlComparisonExpression.create(
            left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("src0", "ds")),
            comparison=SqlComparison.GREATER_THAN_OR_EQUALS,
            right_expr=SqlStringLiteralExpression.create("2020-01-01"),
        ),
    )
    outer_where = SqlLogicalExpression.create(
        operator=SqlLogicalOperator.OR,
        args=(
            SqlComparisonExpression.create(
                left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("src1", "ds")),
                comparison=SqlComparison.LESS_THAN,
                right_expr=SqlStringLiteralExpression.create("2020-02-01"),
            ),
            SqlComparisonExpression.create(
                left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("src1", "ds")),
                comparison=SqlComparison.GREATER_THAN,
                right_expr=SqlStringLiteralExpression.create("2020-02-29"),
            ),
        ),
    )
    outer = SqlSelectStatementNode.create(
        description="Outer filtered source",
        select_columns=(SqlSelectColumn.from_column_reference("src1", "ds"),),
        from_source=source,
        from_source_alias="src1",
        where=outer_where,
    )

    reduced = SqlRewritingSubQueryReducer().optimize(outer).as_select_node

    if reduced is None or reduced.where is None:
        raise RuntimeError("Reducer did not produce a select with a combined WHERE")
    references = reduced.where.lineage.column_reference_exprs
    assert {reference.col_ref.table_alias for reference in references} == {"src0"}
    assert {reference.col_ref.column_name for reference in references} == {"ds"}
    assert len(references) == 3


def test_combined_where_keeps_bind_parameters() -> None:
    """Combining WHERE clauses retains bind parameters from either predicate."""
    parameter_set = SqlBindParameterSet.create_from_dict({"cutoff": "2020-02-01"})
    bound_predicate = SqlStringExpression.create(
        sql_expr="ds >= :cutoff", bind_parameter_set=parameter_set, used_columns=("ds",)
    )
    replacement = SqlComparisonExpression.create(
        left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("outer", "ds")),
        comparison=SqlComparison.EQUALS,
        right_expr=SqlStringLiteralExpression.create("2020-02-01"),
    )
    result = SqlRewritingSubQueryReducerVisitor._rewrite_where(
        column_replacements=SqlColumnReplacements(
            {SqlColumnReference("outer", "ds"): SqlColumnReferenceExpression.create(SqlColumnReference("inner", "ds"))}
        ),
        node_where=replacement,
        parent_node_where=bound_predicate,
    )

    if result is None:
        raise RuntimeError("Combining two WHERE clauses unexpectedly returned no expression")
    preserved_bound_predicates = [
        expression for expression in result.lineage.string_exprs if expression.bind_parameter_set == parameter_set
    ]
    assert len(preserved_bound_predicates) == 1
    assert {reference.col_ref.table_alias for reference in result.lineage.column_reference_exprs} == {"inner"}
