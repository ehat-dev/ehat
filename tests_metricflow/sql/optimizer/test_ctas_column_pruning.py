from __future__ import annotations

import logging

import pytest
from metricflow_semantics.sql.sql_exprs import SqlAggregateFunctionExpression, SqlFunction
from metricflow_semantics.sql.sql_table import SqlTable

from metricflow.sql.optimizer.column_pruning.column_pruner import SqlColumnPrunerOptimizer
from metricflow.sql.optimizer.column_pruning.cte_mapping_lookup_builder import SqlCteAliasMappingLookupBuilderVisitor
from metricflow.sql.optimizer.column_pruning.required_column_aliases import SqlMapRequiredColumnAliasesVisitor
from metricflow.sql.sql_ctas_node import SqlCreateTableAsNode
from metricflow.sql.sql_plan import SqlSelectColumn
from metricflow.sql.sql_select_node import SqlSelectStatementNode
from metricflow.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)


@pytest.mark.parametrize("grouped", [False, True])
def test_prune_create_table_as_node(grouped: bool) -> None:
    """Retain the full table projection, including non-grouping columns, and prune unused inputs."""
    inner = SqlSelectStatementNode.create(
        description="inner",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="dim_col"),
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="metric_col"),
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="unused_col"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
    )
    dim_col = SqlSelectColumn.from_column_reference(table_alias="src", column_name="dim_col")
    metric_col = SqlSelectColumn.from_column_reference(table_alias="src", column_name="metric_col")
    if grouped:
        metric_col = SqlSelectColumn(
            expr=SqlAggregateFunctionExpression.create(
                sql_function=SqlFunction.SUM, sql_function_args=(metric_col.expr,)
            ),
            column_alias="total",
        )

    ctas = SqlCreateTableAsNode.create(
        sql_table=SqlTable(schema_name="demo", table_name="out_table"),
        parent_node=SqlSelectStatementNode.create(
            description="outer",
            select_columns=(dim_col, metric_col),
            from_source=inner,
            from_source_alias="src",
            group_bys=(dim_col,) if grouped else (),
        ),
    )
    pruned = SqlColumnPrunerOptimizer().optimize(ctas)
    parent = pruned.parent_nodes[0].as_select_node
    assert parent is not None
    assert parent.select_columns == (dim_col, metric_col)
    source = parent.from_source.as_select_node
    assert source is not None
    assert [column.column_alias for column in source.select_columns] == ["dim_col", "metric_col"]


@pytest.mark.parametrize("grouped", [False, True])
def test_ctas_without_required_aliases_raises(grouped: bool) -> None:
    """An aggregate or grouping key cannot substitute for missing output aliases on a table write."""
    column = SqlSelectColumn.from_column_reference(table_alias="t", column_name="metric_col")
    dimension = SqlSelectColumn.from_column_reference(table_alias="t", column_name="dim_col")
    group_bys = (dimension,) if grouped else ()
    total = SqlSelectColumn(
        expr=SqlAggregateFunctionExpression.create(sql_function=SqlFunction.SUM, sql_function_args=(column.expr,)),
        column_alias="total",
    )
    query = SqlSelectStatementNode.create(
        description="aggregate",
        group_bys=group_bys,
        select_columns=(*group_bys, total),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
    )
    root = SqlCreateTableAsNode.create(
        sql_table=SqlTable(schema_name="demo", table_name="out_table"), parent_node=query
    )
    lookup_builder = SqlCteAliasMappingLookupBuilderVisitor()
    root.accept(lookup_builder)
    visitor = SqlMapRequiredColumnAliasesVisitor(
        start_node=root,
        required_column_aliases_in_start_node=frozenset({"unknown"}) if grouped else frozenset(),
        cte_alias_mapping_lookup=lookup_builder.cte_alias_mapping_lookup,
    )
    with pytest.raises(RuntimeError, match="No columns are required in this node"):
        root.accept(visitor)
