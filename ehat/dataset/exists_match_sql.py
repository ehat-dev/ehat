from __future__ import annotations

import dataclasses
import logging
import typing
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Optional, Tuple

from ehat_semantics.dag.id_prefix import StaticIdPrefix
from ehat_semantics.dag.sequential_id import SequentialIdGenerator
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.model.semantics.collection_lookup import CollectionField
from ehat_semantics.model.semantics.lookup_dimension_finder import LookupDimension
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.each_group_by import EachGroupBy
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch, LookupMatch, PickedField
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
from ehat.sql.sql_select_text_node import SqlSelectTextNode
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference, SemanticModelReference

if typing.TYPE_CHECKING:
    from ehat.dataset.convert_semantic_model import SemanticModelToDataSetConverter

logger = logging.getLogger(__name__)

# Columns in the subqueries for lookups. Names in a manifest can't have two underscores in a row, so a field or a lookup can't
# have one of these names.
_LOOKUP_KEY_COLUMN_NAME = "ehat__lookup_key"
_KEY_COLUMN_PREFIX = "ehat__key"
_ROW_NUMBER_COLUMN_NAME = "ehat__row_number"
# This one is also in the source of the model with the field.
ORDER_COLUMN_NAME = "ehat__order"


def create_joined_column(
    table_alias: str, column_name: str, column_alias: str, lookup_dimension: Optional[LookupDimension]
) -> SqlSelectColumn:
    """Select a column from the side of an outer join that can have no row.

    If it's a dimension that only depends on `exists` lookups, NULL means that there's no row, so use the value for that. e.g.
    `COALESCE(subq_1.is_gift, FALSE)`.
    """
    expr: SqlExpressionNode = SqlColumnReferenceExpression.from_column_reference(table_alias, column_name)
    if lookup_dimension is not None and lookup_dimension.sql_expr_without_row is not None:
        value_expr = SqlStringExpression.create(lookup_dimension.sql_expr_without_row, used_columns=())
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
        self._lookup_dimension_finder = semantic_manifest_lookup.lookup_dimension_finder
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

    def add_each_columns(self, select_node: SqlSelectStatementNode, each: EachGroupBy) -> SqlSelectStatementNode:
        """Repeat each row for each of its groups, and add the columns for the group. They're NULL for a row that has none.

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

        An order with many `gift` tags is in `subq_4` once for `gift`, so it's counted once in that group. With more fields of
        the same rows, `subq_4` has each combination of their values once, and leaves out a tag if all of them are NULL.
        """
        row_alias = self._next_table_alias()
        groups_node = self._select_matching_entities(each.rows, field_names=tuple(dict.fromkeys(each.field_names)))
        entity_column = groups_node.select_columns[0]
        name_to_column = {column.column_alias: column for column in groups_node.select_columns[1:]}
        groups_alias = self._next_table_alias()
        return SqlSelectStatementNode.create(
            description="Add the Groups of EACH",
            select_columns=(
                *(
                    SqlSelectColumn(expr=column.reference_from(row_alias), column_alias=column.column_alias)
                    for column in select_node.select_columns
                ),
                *(
                    SqlSelectColumn(
                        expr=name_to_column[field_name].reference_from(groups_alias),
                        column_alias=self._column_association_resolver.resolve_spec(spec).column_name,
                    )
                    for spec, field_name in zip(each.specs, each.field_names, strict=True)
                ),
            ),
            from_source=select_node,
            from_source_alias=row_alias,
            join_descs=(
                self._create_join(
                    left_expr=SqlColumnReferenceExpression.from_column_reference(
                        table_alias=row_alias,
                        column_name=self._column_association_resolver.resolve_spec(each.rows.row_entity).column_name,
                    ),
                    right_source=groups_node,
                    right_alias=groups_alias,
                    right_column_name=entity_column.column_alias,
                ),
            ),
        )

    def create_lookup_joins(
        self, lookups: Iterable[LookupMatch], entity_exprs: Mapping[EntityReference, SqlExpressionNode]
    ) -> Sequence[SqlJoinDescription]:
        """Create the joins for the lookups of the dimensions in a model. Each lookup is a column with its name.

        This is for the SELECT that reads the model. e.g. for `{name: has_gift, exists: order__tags}`:

            SELECT NOT has_gift AS is_normal
            FROM orders orders_src
            LEFT OUTER JOIN (
              SELECT subq_2.order AS ehat__lookup_key FROM (<order_tags>) subq_2 GROUP BY subq_2.order
            ) subq_3
            ON orders_src.order_id = subq_3.ehat__lookup_key
            INNER JOIN (SELECT TRUE AS has_gift UNION ALL SELECT FALSE AS has_gift) subq_4
            ON subq_4.has_gift = (subq_3.ehat__lookup_key IS NOT NULL)

        The second join makes it a column that is never NULL, so that the `expr` doesn't have to be changed. Exactly one of its
        rows is a match. Joins are left out of the query if nothing uses their lookups.

        Args:
            lookups: The lookups, which are the same if they have the same name.
            entity_exprs: The entities in the table.
        """
        join_descs: list[SqlJoinDescription] = []
        for shared_lookups in self._group_by_join(lookups):
            rows = shared_lookups[0].rows
            key_alias = self._next_table_alias()
            lookup_names = tuple(lookup.name for lookup in shared_lookups)
            picked_field = shared_lookups[0].picked_field
            key_join = self._create_join(
                left_expr=entity_exprs[rows.row_entity.reference],
                right_source=(
                    self._select_matching_entities(rows, entity_column_name=_LOOKUP_KEY_COLUMN_NAME)
                    if picked_field is None
                    else self._select_first_rows(shared_lookups, picked_field)
                ),
                right_alias=key_alias,
                right_column_name=_LOOKUP_KEY_COLUMN_NAME,
            )
            join_descs.append(dataclasses.replace(key_join, only_for_lookups=lookup_names))
            for lookup_name in lookup_names if picked_field is None else ():
                value_alias = self._next_table_alias()
                join_descs.append(
                    SqlJoinDescription(
                        right_source=SqlSelectTextNode.create(
                            f"SELECT TRUE AS {lookup_name} UNION ALL SELECT FALSE AS {lookup_name}",
                            has_only_constants=True,
                        ),
                        right_source_alias=value_alias,
                        join_type=SqlJoinType.INNER,
                        on_condition=SqlComparisonExpression.create(
                            left_expr=SqlColumnReferenceExpression.from_column_reference(value_alias, lookup_name),
                            comparison=SqlComparison.EQUALS,
                            right_expr=SqlStringExpression.create(
                                f"{_LOOKUP_KEY_COLUMN_NAME} IS NOT NULL",
                                text_around_columns=("", " IS NOT NULL"),
                                columns=(
                                    SqlColumnReferenceExpression.from_column_reference(
                                        key_alias, _LOOKUP_KEY_COLUMN_NAME
                                    ),
                                ),
                            ),
                        ),
                        only_for_lookups=(lookup_name,),
                    )
                )
        return join_descs

    def _group_by_join(self, lookups: Iterable[LookupMatch]) -> Sequence[Sequence[LookupMatch]]:
        """Group the lookups that need the same rows, or the same row of an order.

        If the field of a row needs other tables, it has its own join, so that they're only read for that field.
        """
        key_to_lookups: dict[Tuple[ExistsMatch, Optional[PickedField]], dict[LookupMatch, None]] = defaultdict(dict)
        for lookup in lookups:
            rows, picked_field = lookup.rows, lookup.picked_field
            if picked_field is not None:
                field = picked_field.value_field
                if (
                    field.link is None
                    and self._lookup_dimension_finder.get(field.model_reference, field.element_name) is None
                ):
                    rows = dataclasses.replace(rows, fields=())
                    picked_field = dataclasses.replace(picked_field, value_field=picked_field.order_field)
            key_to_lookups[(rows, picked_field)][lookup] = None
        return tuple(tuple(shared_lookups) for shared_lookups in key_to_lookups.values())

    def _select_first_rows(self, lookups: Sequence[LookupMatch], picked_field: PickedField) -> SqlSelectStatementNode:
        """Select one row for each entity. The lookups only differ in the field.

        e.g. for `{name: latest, rows: order__shipments, field: status, max_by: shipped_at, where: weight > 2}`:

            SELECT subq_3.order AS ehat__lookup_key, subq_3.status AS latest
            FROM (
              SELECT
                subq_2.order
                , subq_2.status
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

        The `MAX_BY` of a warehouse isn't used, as some skip rows where the field is NULL, and ties can have any result. The
        lookups get their name outside of the SELECT with the condition, as ClickHouse would use them in the condition.
        """
        # All fields, so that one source has them.
        fields = tuple(dict.fromkeys(field for lookup in lookups for field in lookup.rows.fields))
        rows = dataclasses.replace(lookups[0].rows, fields=fields)
        fields_node = self._select_fields(rows, picked_field)
        fields_alias = self._next_table_alias()
        entity_column_name = fields_node.select_columns[0].column_alias
        value_names = {
            lookup.name: lookup.picked_field.value_field.name for lookup in lookups if lookup.picked_field is not None
        }

        def create_reference(column_name: str) -> SqlExpressionNode:
            return SqlColumnReferenceExpression.from_column_reference(fields_alias, column_name)

        order_expr = create_reference(ORDER_COLUMN_NAME)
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
                SqlWindowOrderByArgument(order_expr, descending=picked_field.descending),
                *(
                    SqlWindowOrderByArgument(
                        create_reference(f"{_KEY_COLUMN_PREFIX}_{index}"), descending=picked_field.descending
                    )
                    for index in range(len(picked_field.key_references))
                ),
            ),
        )
        condition_sql = f"{mark_name_in_filter(entity_column_name)} IS NOT NULL"
        if rows.condition_sql is not None:
            condition_sql += f" AND ({rows.condition_sql})"
        numbered_node = SqlSelectStatementNode.create(
            description="Number the Rows of Each Entity",
            select_columns=(
                *(
                    self._create_column(fields_alias, name, name)
                    for name in dict.fromkeys((entity_column_name, *value_names.values()))
                ),
                SqlSelectColumn(row_number_expr, _ROW_NUMBER_COLUMN_NAME),
            ),
            from_source=fields_node,
            from_source_alias=fields_alias,
            where=SqlStringExpression.create(
                condition_sql, used_columns=(entity_column_name, *(field.name for field in rows.fields))
            ),
        )
        numbered_alias = self._next_table_alias()
        return SqlSelectStatementNode.create(
            description=f"Use the First Row in '{rows.model_reference.semantic_model_name}'",
            select_columns=(
                self._create_column(numbered_alias, entity_column_name, _LOOKUP_KEY_COLUMN_NAME),
                *(
                    self._create_column(numbered_alias, value_name, lookup_name)
                    for lookup_name, value_name in value_names.items()
                ),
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
        self,
        exists_match: ExistsMatch,
        entity_column_name: Optional[str] = None,
        field_names: Sequence[str] = (),
    ) -> SqlSelectStatementNode:
        """Select the entities with a row that meets the condition, each of them once.

        By default, the column has the name of the entity. With fields, select each combination of their values for the entity
        once. Rows that don't have any of the values aren't used.
        """
        model_name = exists_match.model_reference.semantic_model_name
        fields_node = self._select_fields(exists_match)
        fields_alias = self._next_table_alias()
        entity_column = fields_node.select_columns[0]
        name_to_column = {column.column_alias: column for column in fields_node.select_columns[1:]}
        output_columns = (
            SqlSelectColumn(
                expr=entity_column.reference_from(fields_alias),
                column_alias=entity_column_name or entity_column.column_alias,
            ),
            *(
                SqlSelectColumn(expr=name_to_column[name].reference_from(fields_alias), column_alias=name)
                for name in field_names
            ),
        )
        condition_sql = exists_match.condition_sql
        if len(field_names) > 0:
            has_value_sql = " OR ".join(f"{mark_name_in_filter(name)} IS NOT NULL" for name in field_names)
            if condition_sql is not None:
                has_value_sql = f"({has_value_sql})" if len(field_names) > 1 else has_value_sql
                condition_sql = f"({condition_sql}) AND {has_value_sql}"
            else:
                condition_sql = has_value_sql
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

    def _select_fields(
        self, exists_match: ExistsMatch, picked_field: Optional[PickedField] = None
    ) -> SqlSelectStatementNode:
        """Select the entity, and the fields by their name. For a picked field, also select what the rows are ordered by.

        e.g. for `EXISTS(order__items WHERE product__color = 'red')`:

            SELECT subq_1.order, subq_2.color AS product__color
            FROM (<order_items>) subq_1
            LEFT OUTER JOIN (<products>) subq_2
            ON subq_1.product = subq_2.product
        """
        order_field = picked_field.order_field if picked_field is not None else None
        row_data_set = self._create_data_set(
            exists_match, link=None, model_reference=exists_match.model_reference, order_field=order_field
        )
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
                data_set = self._create_data_set(exists_match, field.link, field.model_reference, order_field)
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
            lookup_dimension = (
                self._lookup_dimension_finder.get(field.model_reference, field.element_name)
                if field.link is not None
                else None
            )
            select_columns.append(
                create_joined_column(
                    alias,
                    self._find_column_name(data_set, field.element_name),
                    column_alias=field.name,
                    lookup_dimension=lookup_dimension,
                )
            )
            if field == order_field:
                select_columns.append(
                    create_joined_column(alias, ORDER_COLUMN_NAME, ORDER_COLUMN_NAME, lookup_dimension=lookup_dimension)
                )
        for index, key_reference in enumerate(picked_field.key_references if picked_field is not None else ()):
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
        self,
        exists_match: ExistsMatch,
        link: Optional[EntityReference],
        model_reference: SemanticModelReference,
        order_field: Optional[CollectionField],
    ) -> SqlDataSet:
        """Read a model, with only those dimensions with lookups that are used as fields.

        The others could need the rows that are read here, which would never end.
        """
        return self._data_set_converter.create_sql_source_data_set(
            model_reference,
            order_element_name=(
                order_field.element_name
                if order_field is not None
                and order_field.link == link
                and order_field.model_reference == model_reference
                else None
            ),
            lookup_dimension_names=tuple(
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
