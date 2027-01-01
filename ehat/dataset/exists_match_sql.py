from __future__ import annotations

import dataclasses
import logging
import typing
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Optional, Tuple

from ehat_semantics.dag.id_prefix import StaticIdPrefix
from ehat_semantics.dag.sequential_id import SequentialIdGenerator
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.model.semantics.exists_dimension_lookup import ExistsDimension
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch, MaxByMatch
from ehat_semantics.sql.reserved_words import mark_name_in_filter
from ehat_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlCaseExpression,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlExpressionNode,
    SqlFunction,
    SqlIntegerExpression,
    SqlIsNullExpression,
    SqlStringExpression,
    SqlWindowFunction,
    SqlWindowFunctionExpression,
    SqlWindowOrderByArgument,
)
from ehat_semantics.sql.sql_join_type import SqlJoinType

from ehat.dataset.sql_dataset import SqlDataSet
from ehat.sql.sql_plan import SqlSelectColumn
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference, SemanticModelReference

if typing.TYPE_CHECKING:
    from ehat.dataset.convert_semantic_model import SemanticModelToDataSetConverter

logger = logging.getLogger(__name__)

# Columns that only exist in the subqueries for `MAX_BY`. The first one is also in the source of the model with the field.
# Names in a manifest can't have two underscores in a row, so a field of a model can't have one of these names.
ORDER_COLUMN_NAME = "ehat__order"
_KEY_COLUMN_PREFIX = "ehat__key"
_ROW_NUMBER_COLUMN_NAME = "ehat__row_number"


def create_joined_column(
    table_alias: str, column_name: str, column_alias: str, exists_dimension: Optional[ExistsDimension]
) -> SqlSelectColumn:
    """Select a column from the side of an outer join that can have no row.

    If it's a dimension that only depends on an `EXISTS`, NULL means that there's no row, so use the value for that. e.g.
    `COALESCE(subq_1.is_gift, FALSE)`.
    """
    expr: SqlExpressionNode = SqlColumnReferenceExpression.from_column_reference(table_alias, column_name)
    if exists_dimension is not None and exists_dimension.sql_expr_without_row is not None:
        value_expr = SqlStringExpression.create(exists_dimension.sql_expr_without_row, used_columns=())
        expr = SqlAggregateFunctionExpression.create(SqlFunction.COALESCE, (expr, value_expr))
    return SqlSelectColumn(expr=expr, column_alias=column_alias)


class ExistsMatchSqlBuilder:
    """Writes the SQL for each `EXISTS` as a column that is true or false for the row.

    e.g. for the filter `EXISTS(order__tags WHERE weight > 2) OR order__status = 'open'`:

        SELECT subq_5.order, subq_5.order__status
        FROM (
          SELECT
            subq_1.order
            , subq_1.order__status
            , CASE WHEN subq_4.order IS NULL THEN FALSE ELSE TRUE END AS exists_1
          FROM (<orders>) subq_1
          LEFT OUTER JOIN (
            SELECT subq_3.order
            FROM (SELECT subq_2.order, subq_2.weight FROM (<order_tags>) subq_2) subq_3
            WHERE weight > 2
            GROUP BY subq_3.order
          ) subq_4
          ON subq_1.order = subq_4.order
        ) subq_5
        WHERE exists_1 OR order__status = 'open'

    An order is in `subq_4` at most once, so the join doesn't repeat rows. All engines support this, while some don't support
    `EXISTS` with a correlated subquery next to an `OR`. The condition has its own subquery, so that it can't refer to a
    column of the order by accident.
    """

    def __init__(  # noqa: D107
        self,
        column_association_resolver: ColumnAssociationResolver,
        semantic_manifest_lookup: SemanticManifestLookup,
        data_set_converter: SemanticModelToDataSetConverter,
    ) -> None:
        self._column_association_resolver = column_association_resolver
        self._semantic_model_lookup = semantic_manifest_lookup.semantic_model_lookup
        self._exists_dimension_lookup = semantic_manifest_lookup.exists_dimension_lookup
        self._data_set_converter = data_set_converter

    @staticmethod
    def _next_table_alias() -> str:
        return SequentialIdGenerator.create_next_id(StaticIdPrefix.SUB_QUERY).str_value

    def add_match_columns(
        self, select_node: SqlSelectStatementNode, exists_matches: Sequence[ExistsMatch]
    ) -> SqlSelectStatementNode:
        """Add a column for each of the matches, with the name `ExistsMatch.column_name`."""
        row_alias = self._next_table_alias()
        select_columns = [
            SqlSelectColumn(expr=column.reference_from(row_alias), column_alias=column.column_alias)
            for column in select_node.select_columns
        ]
        join_descs: list[SqlJoinDescription] = []
        for exists_match in exists_matches:
            matching_entities_node = self._select_matching_entities(exists_match)
            (entity_column,) = matching_entities_node.select_columns
            match_alias = self._next_table_alias()
            join_descs.append(
                self._create_join(
                    left_expr=SqlColumnReferenceExpression.from_column_reference(
                        table_alias=row_alias,
                        column_name=self._column_association_resolver.resolve_spec(exists_match.row_entity).column_name,
                    ),
                    right_source=matching_entities_node,
                    right_alias=match_alias,
                    right_column_name=entity_column.column_alias,
                )
            )
            select_columns.append(
                SqlSelectColumn(
                    expr=SqlCaseExpression.create(
                        {
                            SqlIsNullExpression.create(
                                entity_column.reference_from(match_alias)
                            ): SqlStringExpression.create("FALSE")
                        },
                        else_expr=SqlStringExpression.create("TRUE"),
                    ),
                    column_alias=exists_match.column_name,
                )
            )
        return SqlSelectStatementNode.create(
            description="Find Rows With a Match",
            select_columns=select_columns,
            from_source=select_node,
            from_source_alias=row_alias,
            join_descs=tuple(join_descs),
        )

    def group_by_join(self, exists_matches: Iterable[ExistsMatch]) -> Sequence[Sequence[ExistsMatch]]:
        """Group the matches that `create_optional_join` can read with one join.

        Those are the `MAX_BY` with the same rows, condition and order. If a field needs other tables, it has its own join, so
        that they're only read for that field.
        """
        join_key_to_matches: dict[ExistsMatch, dict[ExistsMatch, None]] = defaultdict(dict)
        for match in exists_matches:
            join_key = match
            max_by_match = match.as_max_by_match
            if max_by_match is not None:
                field = max_by_match.value_field
                if field.link is None and self._exists_dimension_lookup.get(field.model_reference, field.name) is None:
                    join_key = dataclasses.replace(max_by_match, fields=(), value_field=max_by_match.order_field)
            join_key_to_matches[join_key][match] = None
        return tuple(tuple(matches) for matches in join_key_to_matches.values())

    def create_optional_join(
        self, exists_matches: Sequence[ExistsMatch], entity_expr: SqlExpressionNode
    ) -> SqlJoinDescription:
        """Join a column with the name `ExistsMatch.column_name` for each match, which is NULL if there is no row.

        This is for the SELECT that reads a model, as the SQL in an `expr` is written for the columns of the table. The join
        is left out if those columns aren't used.

        Args:
            exists_matches: One of the groups from `group_by_join`.
            entity_expr: The entity in the table.
        """
        max_by_matches = tuple(match.as_max_by_match for match in exists_matches if match.as_max_by_match is not None)
        right_source = (
            self._select_first_rows(max_by_matches)
            if len(max_by_matches) > 0
            else self._select_matching_entities(exists_matches[0], entity_column_name=exists_matches[0].column_name)
        )
        join_desc = self._create_join(
            left_expr=entity_expr,
            right_source=right_source,
            right_alias=self._next_table_alias(),
            right_column_name=right_source.select_columns[0].column_alias,
        )
        return dataclasses.replace(join_desc, only_for_columns=tuple(match.column_name for match in exists_matches))

    def _select_first_rows(self, matches: Sequence[MaxByMatch]) -> SqlSelectStatementNode:
        """Select one row for each entity. The matches only differ in the field.

        e.g. for `MAX_BY(order__shipments.status, shipped_at WHERE weight > 2)`:

            SELECT subq_3.max_by_1_entity, subq_3.max_by_1
            FROM (
              SELECT
                subq_2.order AS max_by_1_entity
                , subq_2.status AS max_by_1
                , ROW_NUMBER() OVER (
                    PARTITION BY subq_2.order
                    ORDER BY
                      CASE WHEN subq_2.ehat__order IS NULL THEN 1 ELSE 0 END ASC
                      , subq_2.ehat__order DESC
                      , subq_2.ehat__key_0 DESC
                  ) AS ehat__row_number
              FROM (
                SELECT subq_1.order, subq_1.weight, subq_1.ehat__order, subq_1.status, subq_1.shipment AS ehat__key_0
                FROM (<shipments>) subq_1
              ) subq_2
              WHERE order IS NOT NULL AND (weight > 2)
            ) subq_3
            WHERE subq_3.ehat__row_number = 1

        The `MAX_BY` of a warehouse isn't used, as some skip rows where the field is NULL, and ties can have any result.
        """
        # All fields, so that one source has them.
        match = dataclasses.replace(
            matches[0], fields=tuple(dict.fromkeys(field for match in matches for field in match.fields))
        )
        fields_node = self._select_fields(match)
        fields_alias = self._next_table_alias()
        entity_column_name = fields_node.select_columns[0].column_alias

        def create_reference(column_name: str) -> SqlExpressionNode:
            return SqlColumnReferenceExpression.from_column_reference(fields_alias, column_name)

        order_expr = create_reference(ORDER_COLUMN_NAME)
        output_columns = (
            # The name has to differ from the columns of the table that this is joined to.
            SqlSelectColumn(create_reference(entity_column_name), f"{match.column_name}_entity"),
            *(SqlSelectColumn(create_reference(match.value_field.name), match.column_name) for match in matches),
        )
        row_number_expr = SqlWindowFunctionExpression.create(
            sql_function=SqlWindowFunction.ROW_NUMBER,
            partition_by_args=(create_reference(entity_column_name),),
            order_by_args=(
                # BigQuery doesn't document `NULLS LAST` for window functions, and the default differs between engines.
                SqlWindowOrderByArgument(
                    SqlCaseExpression.create(
                        {SqlIsNullExpression.create(order_expr): SqlIntegerExpression.create(1)},
                        else_expr=SqlIntegerExpression.create(0),
                    ),
                    # The default direction is a setting in DuckDB.
                    descending=False,
                ),
                SqlWindowOrderByArgument(order_expr, descending=match.descending),
                *(
                    SqlWindowOrderByArgument(
                        create_reference(f"{_KEY_COLUMN_PREFIX}_{index}"), descending=match.descending
                    )
                    for index in range(len(match.key_references))
                ),
            ),
        )
        condition_sql = f"{mark_name_in_filter(entity_column_name)} IS NOT NULL"
        if match.condition_sql is not None:
            condition_sql += f" AND ({match.condition_sql})"
        numbered_node = SqlSelectStatementNode.create(
            description="Number the Rows of Each Entity",
            select_columns=(*output_columns, SqlSelectColumn(row_number_expr, _ROW_NUMBER_COLUMN_NAME)),
            from_source=fields_node,
            from_source_alias=fields_alias,
            where=SqlStringExpression.create(
                condition_sql, used_columns=(entity_column_name, *(field.name for field in match.fields))
            ),
        )
        numbered_alias = self._next_table_alias()
        return SqlSelectStatementNode.create(
            description=f"Use the First Row in '{match.model_reference.semantic_model_name}'",
            select_columns=tuple(
                SqlSelectColumn(column.reference_from(numbered_alias), column.column_alias) for column in output_columns
            ),
            from_source=numbered_node,
            from_source_alias=numbered_alias,
            where=SqlComparisonExpression.create(
                left_expr=SqlColumnReferenceExpression.from_column_reference(numbered_alias, _ROW_NUMBER_COLUMN_NAME),
                comparison=SqlComparison.EQUALS,
                right_expr=SqlIntegerExpression.create(1),
            ),
        )

    def _select_matching_entities(
        self, exists_match: ExistsMatch, entity_column_name: Optional[str] = None
    ) -> SqlSelectStatementNode:
        """Select the entities with a row that meets the condition, each of them once.

        By default, the column has the name of the entity.
        """
        model_name = exists_match.model_reference.semantic_model_name
        fields_node = self._select_fields(exists_match)
        fields_alias = self._next_table_alias()
        entity_column = fields_node.select_columns[0]
        output_columns = (
            SqlSelectColumn(
                expr=entity_column.reference_from(fields_alias),
                column_alias=entity_column_name or entity_column.column_alias,
            ),
        )
        return SqlSelectStatementNode.create(
            description=f"Find Entities With a Match in '{model_name}'",
            select_columns=output_columns,
            from_source=fields_node,
            from_source_alias=fields_alias,
            where=(
                SqlStringExpression.create(
                    sql_expr=exists_match.condition_sql,
                    used_columns=tuple(field.name for field in exists_match.fields),
                )
                if exists_match.condition_sql is not None
                else None
            ),
            group_bys=output_columns,
        )

    def _select_fields(self, exists_match: ExistsMatch) -> SqlSelectStatementNode:
        """Select the entity, and the fields by their name. For a `MAX_BY`, also select what it orders by.

        e.g. for `EXISTS(order__items WHERE product__color = 'red')`:

            SELECT subq_1.order, subq_2.color AS product__color
            FROM (<order_items>) subq_1
            LEFT OUTER JOIN (<products>) subq_2
            ON subq_1.product = subq_2.product
        """
        row_data_set = self._create_data_set(exists_match, link=None, model_reference=exists_match.model_reference)
        row_alias = self._next_table_alias()
        entity_column_name = self._find_column_name(row_data_set, exists_match.entity_reference.element_name)
        select_columns = [self._create_column(row_alias, entity_column_name, entity_column_name)]
        join_descs: list[SqlJoinDescription] = []
        max_by_match = exists_match.as_max_by_match
        link_to_data_set: dict[Tuple[EntityReference, SemanticModelReference], Tuple[SqlDataSet, str]] = {}
        for field in exists_match.fields:
            if field.link is None:
                data_set, alias = row_data_set, row_alias
            elif (field.link, field.model_reference) in link_to_data_set:
                data_set, alias = link_to_data_set[(field.link, field.model_reference)]
            else:
                data_set = self._create_data_set(exists_match, field.link, field.model_reference)
                alias = self._next_table_alias()
                link_to_data_set[(field.link, field.model_reference)] = (data_set, alias)
                linked_entity = self._semantic_model_lookup.get_joined_entity_reference(
                    SemanticModelElementReference.create_from_references(exists_match.model_reference, field.link)
                )
                join_descs.append(
                    self._create_join(
                        left_expr=SqlColumnReferenceExpression.from_column_reference(
                            table_alias=row_alias,
                            column_name=self._find_column_name(row_data_set, field.link.element_name),
                        ),
                        right_source=data_set.checked_sql_select_node,
                        right_alias=alias,
                        right_column_name=self._find_column_name(data_set, linked_entity.element_name),
                    )
                )
            exists_dimension = (
                self._exists_dimension_lookup.get(field.model_reference, field.element_name)
                if field.link is not None
                else None
            )
            select_columns.append(
                create_joined_column(
                    alias,
                    self._find_column_name(data_set, field.element_name),
                    column_alias=field.name,
                    exists_dimension=exists_dimension,
                )
            )
            if max_by_match is not None and field == max_by_match.order_field:
                select_columns.append(
                    create_joined_column(
                        alias, ORDER_COLUMN_NAME, column_alias=ORDER_COLUMN_NAME, exists_dimension=exists_dimension
                    )
                )
        for index, key_reference in enumerate(max_by_match.key_references if max_by_match is not None else ()):
            key_column_name = self._find_column_name(row_data_set, key_reference.element_name)
            select_columns.append(self._create_column(row_alias, key_column_name, f"{_KEY_COLUMN_PREFIX}_{index}"))
        return SqlSelectStatementNode.create(
            description=f"Select Fields of '{exists_match.model_reference.semantic_model_name}'",
            select_columns=select_columns,
            from_source=row_data_set.checked_sql_select_node,
            from_source_alias=row_alias,
            join_descs=tuple(join_descs),
        )

    def _create_data_set(
        self, exists_match: ExistsMatch, link: Optional[EntityReference], model_reference: SemanticModelReference
    ) -> SqlDataSet:
        """Read a model, with only those dimensions with an `EXISTS` that are used as fields.

        The others could need the rows that are read here, which would never end.
        """
        max_by_match = exists_match.as_max_by_match
        order_field = max_by_match.order_field if max_by_match is not None else None
        return self._data_set_converter.create_sql_source_data_set(
            model_reference,
            order_element_name=(
                order_field.element_name
                if order_field is not None
                and order_field.link == link
                and order_field.model_reference == model_reference
                else None
            ),
            exists_dimension_names=tuple(
                field.element_name
                for field in exists_match.fields
                if field.link == link and field.model_reference == model_reference
            ),
        )

    @staticmethod
    def _create_column(table_alias: str, column_name: str, column_alias: str) -> SqlSelectColumn:
        return SqlSelectColumn(
            expr=SqlColumnReferenceExpression.from_column_reference(table_alias=table_alias, column_name=column_name),
            column_alias=column_alias,
        )

    @staticmethod
    def _create_join(
        left_expr: SqlExpressionNode,
        right_source: SqlSelectStatementNode,
        right_alias: str,
        right_column_name: str,
    ) -> SqlJoinDescription:
        return SqlJoinDescription(
            right_source=right_source,
            right_source_alias=right_alias,
            join_type=SqlJoinType.LEFT_OUTER,
            on_condition=SqlComparisonExpression.create(
                left_expr=left_expr,
                comparison=SqlComparison.EQUALS,
                right_expr=SqlColumnReferenceExpression.from_column_reference(
                    table_alias=right_alias, column_name=right_column_name
                ),
            ),
        )

    @staticmethod
    def _find_column_name(data_set: SqlDataSet, element_name: str) -> str:
        """Return the column of an element in the source of its model.

        For a time dimension, that's the one with the time granularity in the definition, which is the smallest one.
        """
        instance_set = data_set.instance_set
        time_dimension_columns = [
            (instance.spec.time_granularity.base_granularity.to_int(), instance.associated_column.column_name)
            for instance in instance_set.time_dimension_instances
            if instance.spec.element_name == element_name
            and instance.spec.entity_links == ()
            and instance.spec.time_granularity is not None
        ]
        if len(time_dimension_columns) > 0:
            return min(time_dimension_columns)[1]
        element_columns = (
            *((instance.spec, instance.associated_column) for instance in instance_set.dimension_instances),
            *((instance.spec, instance.associated_column) for instance in instance_set.entity_instances),
        )
        for spec, column in element_columns:
            if spec.element_name == element_name and spec.entity_links == ():
                return column.column_name
        raise RuntimeError(f"There is no column for {repr(element_name)} in {data_set}")
