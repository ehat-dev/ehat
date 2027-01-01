from __future__ import annotations

import logging
from collections.abc import Sequence

from ehat_semantics.dag.id_prefix import DynamicIdPrefix
from ehat_semantics.dag.sequential_id import SequentialIdGenerator
from ehat_semantics.model.semantics.picked_model import PickedModel
from ehat_semantics.sql.reserved_words import mark_name_in_filter
from ehat_semantics.sql.sql_exprs import (
    SqlCaseExpression,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlExpressionNode,
    SqlIntegerExpression,
    SqlIsNullExpression,
    SqlLogicalExpression,
    SqlLogicalOperator,
    SqlStringExpression,
    SqlWindowFunction,
    SqlWindowFunctionExpression,
    SqlWindowOrderByArgument,
)

from ehat.dataset.sql_dataset import SqlDataSet
from ehat.sql.sql_plan import SqlSelectColumn
from ehat.sql.sql_select_node import SqlSelectStatementNode

logger = logging.getLogger(__name__)

# Names for columns that are only used inside of the subqueries below.
_ORDER_COLUMN_PREFIX = "ehat_order"
_ROW_NUMBER_COLUMN = "ehat_row_number"


def create_picked_row_node(
    picked_model: PickedModel, rows_data_set: SqlDataSet, order_by_exprs: Sequence[SqlExpressionNode]
) -> SqlSelectStatementNode:
    """Select one row for each entity from a data set that has all rows.

    e.g. for `{name: latest_shipment, where: "status <> 'draft'", max_by: shipped_at}` for the entity `order`:

        SELECT latest_shipment__status, order
        FROM (
          SELECT
            latest_shipment__status
            , order
            , ROW_NUMBER() OVER (
                PARTITION BY order
                ORDER BY CASE WHEN ehat_order_0 IS NULL THEN 1 ELSE 0 END, ehat_order_0 DESC, ehat_order_1 DESC
              ) AS ehat_row_number
          FROM (
            SELECT
              status AS latest_shipment__status
              , order_id AS order
              , shipped_at AS ehat_order_0
              , shipment_id AS ehat_order_1
              , status
            FROM shipments
          ) rows
          WHERE order IS NOT NULL AND status <> 'draft'
        ) numbered
        WHERE ehat_row_number = 1

    The condition is applied to a subquery that has the fields by their name, as in `ExistsMatchSqlBuilder`.

    Args:
        picked_model: Describes which row to pick.
        rows_data_set: Has the entity and the fields for all rows.
        order_by_exprs: The field for the order and the keys, for the source of `rows_data_set`. This field has the full
        time, while a time dimension is truncated.
    """
    rows_node = rows_data_set.checked_sql_select_node
    alias_to_expr = {column.column_alias: column.expr for column in rows_node.select_columns}
    entity_column_name = rows_data_set.find_element_column_name(picked_model.joined_entity.element_name)
    order_column_names = [f"{_ORDER_COLUMN_PREFIX}_{index}" for index in range(len(order_by_exprs))]
    condition = picked_model.condition

    source_node = SqlSelectStatementNode.create(
        description=f"Read Rows for '{picked_model.dunder_name}'",
        select_columns=(
            *rows_node.select_columns,
            *(SqlSelectColumn(expr, name) for expr, name in zip(order_by_exprs, order_column_names)),
            *(
                SqlSelectColumn(
                    alias_to_expr[
                        rows_data_set.find_element_column_name(field_name, entity_links=(picked_model.pick_reference,))
                    ],
                    field_name,
                )
                for field_name in (condition.field_names if condition is not None else ())
            ),
        ),
        from_source=rows_node.from_source,
        from_source_alias=rows_node.from_source_alias,
        join_descs=rows_node.join_descs,
    )

    is_pickable: SqlExpressionNode = SqlStringExpression.create(
        sql_expr=f"{mark_name_in_filter(entity_column_name)} IS NOT NULL",
        used_columns=(entity_column_name,),
        requires_parenthesis=False,
    )
    if condition is not None:
        is_pickable = SqlLogicalExpression.create(
            operator=SqlLogicalOperator.AND,
            args=(
                is_pickable,
                SqlStringExpression.create(sql_expr=condition.sql, used_columns=condition.field_names),
            ),
        )
    source_alias = _create_table_alias(picked_model, "rows")
    numbered_node = SqlSelectStatementNode.create(
        description="Number the Rows of Each Entity",
        select_columns=(
            *(SqlSelectColumn(_create_reference(source_alias, name), name) for name in alias_to_expr),
            SqlSelectColumn(
                SqlWindowFunctionExpression.create(
                    sql_function=SqlWindowFunction.ROW_NUMBER,
                    partition_by_args=(_create_reference(source_alias, entity_column_name),),
                    order_by_args=(
                        # BigQuery doesn't document `NULLS LAST` for window functions. The other columns are keys.
                        SqlWindowOrderByArgument(
                            expr=SqlCaseExpression.create(
                                when_to_then_exprs={
                                    SqlIsNullExpression.create(
                                        _create_reference(source_alias, order_column_names[0])
                                    ): SqlIntegerExpression.create(1)
                                },
                                else_expr=SqlIntegerExpression.create(0),
                            )
                        ),
                        *(
                            SqlWindowOrderByArgument(
                                expr=_create_reference(source_alias, name), descending=picked_model.descending
                            )
                            for name in order_column_names
                        ),
                    ),
                ),
                _ROW_NUMBER_COLUMN,
            ),
        ),
        from_source=source_node,
        from_source_alias=source_alias,
        where=is_pickable,
    )

    numbered_alias = _create_table_alias(picked_model, "numbered")
    return SqlSelectStatementNode.create(
        description=f"Pick One Row for '{picked_model.dunder_name}'",
        select_columns=tuple(SqlSelectColumn(_create_reference(numbered_alias, name), name) for name in alias_to_expr),
        from_source=numbered_node,
        from_source_alias=numbered_alias,
        where=SqlComparisonExpression.create(
            left_expr=_create_reference(numbered_alias, _ROW_NUMBER_COLUMN),
            comparison=SqlComparison.EQUALS,
            right_expr=SqlIntegerExpression.create(1),
        ),
    )


def _create_table_alias(picked_model: PickedModel, suffix: str) -> str:
    return SequentialIdGenerator.create_next_id(DynamicIdPrefix(f"{picked_model.dunder_name}_{suffix}")).str_value


def _create_reference(table_alias: str, column_name: str) -> SqlExpressionNode:
    return SqlColumnReferenceExpression.from_column_reference(table_alias=table_alias, column_name=column_name)
