from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Optional, Tuple

from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.each_group_by import EachGroupBy
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch
from ehat_semantics.sql.reserved_words import mark_name_in_filter
from ehat_semantics.sql.sql_exprs import (
    SqlCaseExpression,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlIsNullExpression,
    SqlStringExpression,
)
from ehat_semantics.sql.sql_join_type import SqlJoinType

from ehat.dataset.convert_semantic_model import SemanticModelToDataSetConverter
from ehat.dataset.sql_dataset import SqlDataSet
from ehat.sql.sql_plan import SqlSelectColumn
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference, SemanticModelReference

logger = logging.getLogger(__name__)


class ExistsMatchSqlBuilder:
    """Writes the SQL for each `EXISTS` in a filter as a column that is true or false for the row.

    e.g. for `EXISTS(order__tags WHERE weight > 2) OR order__status = 'open'`:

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
        next_table_alias: Callable[[], str],
    ) -> None:
        self._column_association_resolver = column_association_resolver
        self._semantic_model_lookup = semantic_manifest_lookup.semantic_model_lookup
        self._data_set_converter = SemanticModelToDataSetConverter(
            column_association_resolver, semantic_manifest_lookup
        )
        self._next_table_alias = next_table_alias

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
                    left_alias=row_alias,
                    left_column_name=self._column_association_resolver.resolve_spec(
                        exists_match.row_entity
                    ).column_name,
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

    def add_each_column(self, select_node: SqlSelectStatementNode, each: EachGroupBy) -> SqlSelectStatementNode:
        """Repeat each row for each of its groups, and add a column for the group. It's NULL for a row that has none.

        e.g. for `EACH(order__tags.tag_name WHERE weight > 2)`:

            SELECT subq_1.order, subq_1.__revenue, subq_4.tag_name AS each_order__tags__tag_name
            FROM (<orders>) subq_1
            LEFT OUTER JOIN (
              SELECT subq_3.order, subq_3.tag_name
              FROM (SELECT subq_2.order, subq_2.tag_name, subq_2.weight FROM (<order_tags>) subq_2) subq_3
              WHERE (weight > 2) AND tag_name IS NOT NULL
              GROUP BY subq_3.order, subq_3.tag_name
            ) subq_4
            ON subq_1.order = subq_4.order

        An order with many `gift` tags is in `subq_4` once for `gift`, so it's counted once in that group.
        """
        row_alias = self._next_table_alias()
        groups_node = self._select_matching_entities(each.rows, field_name=each.field_name)
        entity_column, field_column = groups_node.select_columns
        groups_alias = self._next_table_alias()
        return SqlSelectStatementNode.create(
            description="Add the Groups of EACH",
            select_columns=(
                *(
                    SqlSelectColumn(expr=column.reference_from(row_alias), column_alias=column.column_alias)
                    for column in select_node.select_columns
                ),
                SqlSelectColumn(
                    expr=field_column.reference_from(groups_alias),
                    column_alias=self._column_association_resolver.resolve_spec(each.spec).column_name,
                ),
            ),
            from_source=select_node,
            from_source_alias=row_alias,
            join_descs=(
                self._create_join(
                    left_alias=row_alias,
                    left_column_name=self._column_association_resolver.resolve_spec(each.rows.row_entity).column_name,
                    right_source=groups_node,
                    right_alias=groups_alias,
                    right_column_name=entity_column.column_alias,
                ),
            ),
        )

    def _select_matching_entities(
        self, exists_match: ExistsMatch, field_name: Optional[str] = None
    ) -> SqlSelectStatementNode:
        """Select the entities with a row that meets the condition, each of them once.

        With a field, select each of its values for the entity once. Rows that don't have a value aren't used.
        """
        model_name = exists_match.model_reference.semantic_model_name
        fields_node = self._select_fields(exists_match)
        fields_alias = self._next_table_alias()
        entity_column = fields_node.select_columns[0]
        output_columns = tuple(
            SqlSelectColumn(expr=column.reference_from(fields_alias), column_alias=column.column_alias)
            for column in fields_node.select_columns
            if column is entity_column or column.column_alias == field_name
        )
        condition_sql = exists_match.condition_sql
        if field_name is not None:
            has_value_sql = f"{mark_name_in_filter(field_name)} IS NOT NULL"
            condition_sql = f"({condition_sql}) AND {has_value_sql}" if condition_sql is not None else has_value_sql
        return SqlSelectStatementNode.create(
            description=f"Find Entities With a Match in '{model_name}'",
            select_columns=output_columns,
            from_source=fields_node,
            from_source_alias=fields_alias,
            where=(
                SqlStringExpression.create(
                    sql_expr=condition_sql,
                    used_columns=tuple(field.name for field in exists_match.fields),
                )
                if condition_sql is not None
                else None
            ),
            group_bys=output_columns,
        )

    def _select_fields(self, exists_match: ExistsMatch) -> SqlSelectStatementNode:
        """Select the entity, and the fields in the condition by their name there.

        e.g. for `EXISTS(order__items WHERE product__color = 'red')`:

            SELECT subq_1.order, subq_2.color AS product__color
            FROM (<order_items>) subq_1
            LEFT OUTER JOIN (<products>) subq_2
            ON subq_1.product = subq_2.product
        """
        row_data_set: SqlDataSet = self._data_set_converter.create_sql_source_data_set(exists_match.model_reference)
        row_alias = self._next_table_alias()
        entity_column_name = self._find_column_name(row_data_set, exists_match.entity_reference.element_name)
        select_columns = [self._create_column(row_alias, entity_column_name, entity_column_name)]
        join_descs: list[SqlJoinDescription] = []
        link_to_data_set: dict[Tuple[EntityReference, SemanticModelReference], Tuple[SqlDataSet, str]] = {}
        for field in exists_match.fields:
            if field.link is None:
                data_set, alias = row_data_set, row_alias
            elif (field.link, field.model_reference) in link_to_data_set:
                data_set, alias = link_to_data_set[(field.link, field.model_reference)]
            else:
                data_set = self._data_set_converter.create_sql_source_data_set(field.model_reference)
                alias = self._next_table_alias()
                link_to_data_set[(field.link, field.model_reference)] = (data_set, alias)
                linked_entity = self._semantic_model_lookup.get_joined_entity_reference(
                    SemanticModelElementReference.create_from_references(exists_match.model_reference, field.link)
                )
                join_descs.append(
                    self._create_join(
                        left_alias=row_alias,
                        left_column_name=self._find_column_name(row_data_set, field.link.element_name),
                        right_source=data_set.checked_sql_select_node,
                        right_alias=alias,
                        right_column_name=self._find_column_name(data_set, linked_entity.element_name),
                    )
                )
            select_columns.append(
                self._create_column(alias, self._find_column_name(data_set, field.element_name), field.name)
            )
        return SqlSelectStatementNode.create(
            description=f"Select Fields of '{exists_match.model_reference.semantic_model_name}'",
            select_columns=select_columns,
            from_source=row_data_set.checked_sql_select_node,
            from_source_alias=row_alias,
            join_descs=tuple(join_descs),
        )

    @staticmethod
    def _create_column(table_alias: str, column_name: str, column_alias: str) -> SqlSelectColumn:
        return SqlSelectColumn(
            expr=SqlColumnReferenceExpression.from_column_reference(table_alias=table_alias, column_name=column_name),
            column_alias=column_alias,
        )

    @staticmethod
    def _create_join(
        left_alias: str,
        left_column_name: str,
        right_source: SqlSelectStatementNode,
        right_alias: str,
        right_column_name: str,
    ) -> SqlJoinDescription:
        return SqlJoinDescription(
            right_source=right_source,
            right_source_alias=right_alias,
            join_type=SqlJoinType.LEFT_OUTER,
            on_condition=SqlComparisonExpression.create(
                left_expr=SqlColumnReferenceExpression.from_column_reference(
                    table_alias=left_alias, column_name=left_column_name
                ),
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
