from __future__ import annotations

import logging
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import List, Optional, Sequence, Tuple

from ehat_semantics.aggregation_properties import AggregationState
from ehat_semantics.dag.id_prefix import DynamicIdPrefix, StaticIdPrefix
from ehat_semantics.dag.sequential_id import SequentialIdGenerator
from ehat_semantics.instances import (
    DimensionInstance,
    EntityInstance,
    InstanceSet,
    SimpleMetricInputInstance,
    TimeDimensionInstance,
)
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.model.semantics.semantic_model_helper import SemanticModelHelper
from ehat_semantics.semantic_graph.lookups.simple_metric_model_object_lookup import SimpleMetricModelObjectLookup
from ehat_semantics.semantic_graph.model_id import SemanticModelId
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.simple_metric_input_spec import SimpleMetricInputSpec
from ehat_semantics.specs.time_dimension_spec import DEFAULT_TIME_GRANULARITY, TimeDimensionSpec
from ehat_semantics.sql.reserved_words import RESERVED_WORDS_AND_USER
from ehat_semantics.sql.sql_exprs import (
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlDateTruncExpression,
    SqlExpressionNode,
    SqlExtractExpression,
    SqlStringExpression,
)
from ehat_semantics.sql.sql_table import SqlTable
from ehat_semantics.time.granularity import ExpandedTimeGranularity
from ehat_semantics.time.time_spine_source import TimeSpineSource
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat

from ehat.dataset.exists_match_sql import ORDER_COLUMN_NAME, ExistsMatchSqlBuilder
from ehat.dataset.semantic_model_adapter import SemanticModelDataSet
from ehat.dataset.sql_dataset import SqlDataSet
from ehat.sql.sql_plan import (
    SqlSelectColumn,
)
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat.sql.sql_table_node import SqlTableNode
from ehat_semantic_interfaces.protocols.dimension import Dimension, DimensionType
from ehat_semantic_interfaces.protocols.entity import Entity
from ehat_semantic_interfaces.protocols.semantic_model import SemanticModel
from ehat_semantic_interfaces.references import (
    EntityReference,
    SemanticModelElementReference,
    SemanticModelReference,
)
from ehat_semantic_interfaces.transformations.convert_count import ConvertCountMetricToSumRule
from ehat_semantic_interfaces.type_enums.date_part import DatePart
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DimensionConversionResult:
    """Helper class for returning the results of converting dimensions from a semantic model."""

    dimension_instances: Sequence[DimensionInstance]
    time_dimension_instances: Sequence[TimeDimensionInstance]
    select_columns: Sequence[SqlSelectColumn]


class SemanticModelToDataSetConverter:
    """Converts a semantic model in the model to a data set that can be used with the dataflow plan builder.

    Entity links generally refer to the entities used to join the simple-metric source to the dimension source. For
    example, the dimension name "user_id__device_id__platform" has entity links "user_id" and "device_id" and would
    mean that the simple-metric source was joined by "user_id" to an intermediate source, and then it was joined by
    "device_id" to the source containing the "platform" dimension.
    """

    # Regex for inferring whether an expression for an element is a column reference.
    _SQL_IDENTIFIER_REGEX = re.compile("^[a-zA-Z_][a-zA-Z_0-9]*$")

    def __init__(  # noqa: D107
        self,
        column_association_resolver: ColumnAssociationResolver,
        manifest_lookup: SemanticManifestLookup,
    ) -> None:
        self._column_association_resolver = column_association_resolver
        self._manifest_lookup = manifest_lookup
        self._manifest_object_lookup = manifest_lookup.manifest_object_lookup
        self._lookup_dimension_finder = manifest_lookup.lookup_dimension_finder

    def _create_dimension_instance(
        self,
        semantic_model_name: str,
        dimension: Dimension,
        entity_links: Tuple[EntityReference, ...],
    ) -> DimensionInstance:
        """Create a dimension instance from the dimension object in the model."""
        dimension_spec = DimensionSpec(
            element_name=dimension.reference.element_name,
            entity_links=entity_links,
        )
        return DimensionInstance(
            associated_columns=(self._column_association_resolver.resolve_spec(dimension_spec),),
            spec=dimension_spec,
            defined_from=(
                SemanticModelElementReference(
                    semantic_model_name=semantic_model_name,
                    element_name=dimension.reference.element_name,
                ),
            ),
        )

    def _create_time_dimension_instance(
        self,
        element_name: str,
        entity_links: Tuple[EntityReference, ...],
        time_granularity: Optional[ExpandedTimeGranularity] = None,
        date_part: Optional[DatePart] = None,
        semantic_model_name: Optional[str] = None,
    ) -> TimeDimensionInstance:
        """Create a time dimension instance from the dimension object from a semantic model in the model."""
        time_dimension_spec = TimeDimensionSpec(
            element_name=element_name,
            entity_links=entity_links,
            time_granularity=time_granularity,
            date_part=date_part,
        )

        return TimeDimensionInstance(
            associated_columns=(self._column_association_resolver.resolve_spec(time_dimension_spec),),
            spec=time_dimension_spec,
            defined_from=(
                (
                    SemanticModelElementReference(
                        semantic_model_name=semantic_model_name,
                        element_name=element_name,
                    ),
                )
                if semantic_model_name
                else ()
            ),
        )

    def _create_entity_instance(
        self,
        semantic_model_name: str,
        entity: Entity,
        entity_links: Tuple[EntityReference, ...],
    ) -> EntityInstance:
        """Create an entity instance from the entity object from a semantic modelin the model."""
        entity_spec = EntitySpec(
            element_name=entity.reference.element_name,
            entity_links=entity_links,
        )
        return EntityInstance(
            associated_columns=(self._column_association_resolver.resolve_spec(entity_spec),),
            spec=entity_spec,
            defined_from=(
                SemanticModelElementReference(
                    semantic_model_name=semantic_model_name,
                    element_name=entity.reference.element_name,
                ),
            ),
        )

    @staticmethod
    def _make_element_sql_expr(
        table_alias: str,
        element_name: str,
        element_expr: Optional[str] = None,
        lookup_name_to_alias: Mapping[str, str] = MappingProxyType({}),
    ) -> SqlExpressionNode:
        """Create an expression that can be used for reading the element from the semantic model's SQL.

        `lookup_name_to_alias` has the lookups of the element, and the aliases of the joined subqueries with their values.
        """
        if element_expr:
            if SemanticModelToDataSetConverter._SQL_IDENTIFIER_REGEX.match(
                element_expr
            ) and element_expr.upper() not in (
                "TRUE",
                "FALSE",
                "NULL",
            ):
                lookup_alias = lookup_name_to_alias.get(element_expr.lower())
                return SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias=lookup_alias or table_alias,
                        column_name=element_expr if lookup_alias is None else element_expr.lower(),
                    )
                )
            count_match = ConvertCountMetricToSumRule.COUNT_CONVERSION_RE.match(element_expr)
            if count_match and count_match[1].lower() not in RESERVED_WORDS_AND_USER:
                return SqlStringExpression.create(
                    sql_expr=element_expr,
                    is_row_level=True,
                    text_around_columns=(element_expr[: count_match.start(1)], element_expr[count_match.end(1) :]),
                    columns=(
                        SqlColumnReferenceExpression.create(
                            SqlColumnReference(
                                table_alias=lookup_name_to_alias.get(count_match[1].lower(), table_alias),
                                column_name=count_match[1],
                            ),
                            should_render_table_alias=False,
                        ),
                    ),
                )
            # Model elements are inputs at the source row grain. Metric aggregation happens above this projection.
            return SqlStringExpression.create(
                sql_expr=element_expr, is_row_level=True, lookup_names=tuple(lookup_name_to_alias)
            )

        return SqlColumnReferenceExpression.create(
            SqlColumnReference(
                table_alias=table_alias,
                column_name=element_name,
            )
        )

    def _convert_simple_metric_inputs(
        self,
        model_lookup: SimpleMetricModelObjectLookup,
        table_alias: str,
    ) -> Tuple[Sequence[SimpleMetricInputInstance], Sequence[SqlSelectColumn]]:
        # Convert the simple metrics associated with the given model.
        simple_metric_instances = []
        select_columns = []
        for (
            aggregation_configuration,
            simple_metric_inputs,
        ) in model_lookup.aggregation_configuration_to_simple_metric_inputs.items():
            for simple_metric_input in simple_metric_inputs:
                spec = SimpleMetricInputSpec(
                    element_name=simple_metric_input.name,
                    fill_nulls_with=None,
                )
                instance = SimpleMetricInputInstance(
                    associated_columns=(self._column_association_resolver.resolve_spec(spec),),
                    spec=spec,
                    defined_from=(
                        SemanticModelElementReference(
                            semantic_model_name=model_lookup.model_id.model_name,
                            element_name=simple_metric_input.name,
                        ),
                    ),
                    aggregation_state=AggregationState.NON_AGGREGATED,
                )
                simple_metric_instances.append(instance)
                select_columns.append(
                    SqlSelectColumn(
                        expr=SemanticModelToDataSetConverter._make_element_sql_expr(
                            table_alias=table_alias,
                            element_name=simple_metric_input.name,
                            element_expr=simple_metric_input.expr,
                        ),
                        column_alias=instance.associated_column.column_name,
                    )
                )

        return simple_metric_instances, select_columns

    def _make_dimension_sql_expr(
        self,
        model_reference: SemanticModelReference,
        dimension: Dimension,
        table_alias: str,
        lookup_name_to_alias: Mapping[str, str],
    ) -> SqlExpressionNode:
        lookup_dimension = self._lookup_dimension_finder.get(model_reference, dimension.name)
        if lookup_dimension is None:
            return self._make_element_sql_expr(table_alias, dimension.reference.element_name, dimension.expr)
        return self._make_element_sql_expr(
            table_alias,
            dimension.reference.element_name,
            lookup_dimension.sql_expr,
            {lookup_name: lookup_name_to_alias[lookup_name] for lookup_name in lookup_dimension.lookup_names},
        )

    def _convert_dimensions(
        self,
        semantic_model_name: str,
        dimensions: Sequence[Dimension],
        entity_links: Tuple[EntityReference, ...],
        table_alias: str,
        lookup_name_to_alias: Mapping[str, str],
    ) -> DimensionConversionResult:
        dimension_instances = []
        time_dimension_instances = []
        select_columns = []

        for dimension in dimensions or []:
            dimension_select_expr = self._make_dimension_sql_expr(
                SemanticModelReference(semantic_model_name), dimension, table_alias, lookup_name_to_alias
            )
            if dimension.type == DimensionType.CATEGORICAL:
                dimension_instance = self._create_dimension_instance(
                    semantic_model_name=semantic_model_name,
                    dimension=dimension,
                    entity_links=entity_links,
                )
                dimension_instances.append(dimension_instance)
                select_columns.append(
                    SqlSelectColumn(
                        expr=dimension_select_expr,
                        column_alias=dimension_instance.associated_column.column_name,
                    )
                )
            elif dimension.type == DimensionType.TIME:
                derived_time_dimension_instances, time_select_columns = self._convert_time_dimension(
                    dimension_select_expr=dimension_select_expr,
                    dimension=dimension,
                    semantic_model_name=semantic_model_name,
                    entity_links=entity_links,
                )
                time_dimension_instances += derived_time_dimension_instances
                select_columns += time_select_columns
            else:
                assert False, f"Unhandled dimension type: {dimension.type}"

        return DimensionConversionResult(
            dimension_instances=dimension_instances,
            time_dimension_instances=time_dimension_instances,
            select_columns=select_columns,
        )

    def _convert_time_dimension(
        self,
        dimension_select_expr: SqlExpressionNode,
        dimension: Dimension,
        semantic_model_name: str,
        entity_links: Tuple[EntityReference, ...],
    ) -> Tuple[List[TimeDimensionInstance], List[SqlSelectColumn]]:
        """Converts Dimension objects with type TIME into the relevant DataSet columns.

        Time dimensions require special handling that includes adding additional instances
        and select column statements for each granularity and date part
        """
        time_dimension_instances: List[TimeDimensionInstance] = []
        select_columns: List[SqlSelectColumn] = []

        defined_time_granularity = DEFAULT_TIME_GRANULARITY
        if dimension.type_params and dimension.type_params.time_granularity:
            defined_time_granularity = dimension.type_params.time_granularity

        time_dimension_instance = self._create_time_dimension_instance(
            semantic_model_name=semantic_model_name,
            element_name=dimension.reference.element_name,
            entity_links=entity_links,
            time_granularity=ExpandedTimeGranularity.from_time_granularity(defined_time_granularity),
        )
        time_dimension_instances.append(time_dimension_instance)

        # Until we support minimal granularities, we cannot truncate for
        # any time dimension used as part of a validity window, since a validity window might
        # be stored in seconds while we would truncate to daily.
        if dimension.validity_params:
            select_columns.append(
                SqlSelectColumn(
                    expr=dimension_select_expr,
                    column_alias=time_dimension_instance.associated_column.column_name,
                )
            )
        else:
            select_columns.append(
                self._build_column_for_standard_time_granularity(
                    time_granularity=defined_time_granularity,
                    expr=dimension_select_expr,
                    column_alias=time_dimension_instance.associated_column.column_name,
                )
            )

        new_instances, new_columns = self._build_time_dimension_instances_and_columns(
            semantic_model_name=semantic_model_name,
            defined_time_granularity=defined_time_granularity,
            element_name=dimension.reference.element_name,
            entity_links=entity_links,
            dimension_select_expr=dimension_select_expr,
        )
        time_dimension_instances.extend(new_instances)
        select_columns.extend(new_columns)
        return (time_dimension_instances, select_columns)

    def _build_time_dimension_instances_and_columns(
        self,
        defined_time_granularity: TimeGranularity,
        element_name: str,
        entity_links: Tuple[EntityReference, ...],
        dimension_select_expr: SqlExpressionNode,
        semantic_model_name: Optional[str] = None,
    ) -> Tuple[List[TimeDimensionInstance], List[SqlSelectColumn]]:
        time_dimension_instances: List[TimeDimensionInstance] = []
        select_columns: List[SqlSelectColumn] = []
        # Add time dimensions with a larger granularity for ease in query resolution
        for time_granularity in TimeGranularity:
            if time_granularity.to_int() > defined_time_granularity.to_int():
                time_dimension_instance = self._create_time_dimension_instance(
                    semantic_model_name=semantic_model_name,
                    element_name=element_name,
                    entity_links=entity_links,
                    time_granularity=ExpandedTimeGranularity.from_time_granularity(time_granularity),
                )
                time_dimension_instances.append(time_dimension_instance)

                select_columns.append(
                    self._build_column_for_standard_time_granularity(
                        time_granularity=time_granularity,
                        expr=dimension_select_expr,
                        column_alias=time_dimension_instance.associated_column.column_name,
                    )
                )

        # Add all date part options for easy query resolution
        for date_part in DatePart:
            if date_part.to_int() >= defined_time_granularity.to_int():
                time_dimension_instance = self._create_time_dimension_instance(
                    semantic_model_name=semantic_model_name,
                    element_name=element_name,
                    entity_links=entity_links,
                    date_part=date_part,
                )
                time_dimension_instances.append(time_dimension_instance)

                select_columns.append(
                    SqlSelectColumn(
                        expr=SqlExtractExpression.create(date_part=date_part, arg=dimension_select_expr),
                        column_alias=time_dimension_instance.associated_column.column_name,
                    )
                )

        return (time_dimension_instances, select_columns)

    def _build_column_for_standard_time_granularity(
        self, time_granularity: TimeGranularity, expr: SqlExpressionNode, column_alias: str
    ) -> SqlSelectColumn:
        return SqlSelectColumn(
            expr=SqlDateTruncExpression.create(time_granularity=time_granularity, arg=expr), column_alias=column_alias
        )

    def _create_entity_instances(
        self,
        semantic_model_name: str,
        entities: Sequence[Entity],
        entity_links: Tuple[EntityReference, ...],
        table_alias: str,
    ) -> Tuple[Sequence[EntityInstance], Sequence[SqlSelectColumn]]:
        entity_instances = []
        select_columns = []
        for entity in entities or []:
            # We don't want to create something like user_id__user_id, so skip if the link is the same as the
            # entity.
            if len(entity_links) == 1 and entity.reference == entity_links[0]:
                continue

            entity_instance = self._create_entity_instance(
                semantic_model_name=semantic_model_name,
                entity=entity,
                entity_links=entity_links,
            )

            entity_instances.append(entity_instance)
            select_columns.append(
                SqlSelectColumn(
                    expr=SemanticModelToDataSetConverter._make_element_sql_expr(
                        table_alias=table_alias,
                        element_name=entity.name,
                        element_expr=entity.expr,
                    ),
                    column_alias=entity_instance.associated_column.column_name,
                )
            )
        return entity_instances, select_columns

    def _create_lookup_joins(
        self, semantic_model: SemanticModel, dimensions: Sequence[Dimension], table_alias: str
    ) -> Sequence[SqlJoinDescription]:
        """Create the joins for the lookups of the dimensions. Dimensions with the same lookup share a join."""
        lookup_dimensions = (
            self._lookup_dimension_finder.get(semantic_model.reference, dimension.name) for dimension in dimensions
        )
        lookups = tuple(
            lookup
            for lookup_dimension in lookup_dimensions
            if lookup_dimension is not None
            for lookup in lookup_dimension.lookups
        )
        if len(lookups) == 0:
            return ()
        sql_builder = ExistsMatchSqlBuilder(
            self._column_association_resolver, self._manifest_lookup, data_set_converter=self
        )
        return sql_builder.create_lookup_joins(
            lookups,
            entity_exprs={
                entity.reference: self._make_element_sql_expr(table_alias, entity.name, entity.expr)
                for entity in semantic_model.entities
            },
        )

    def create_sql_source_data_set(
        self,
        model_reference: SemanticModelReference,
        lookup_dimension_names: Optional[Collection[str]] = None,
        order_element_name: Optional[str] = None,
    ) -> SemanticModelDataSet:
        """Create an SQL source data set from a semantic model in the model.

        Args:
            model_reference: The semantic model.
            lookup_dimension_names: If set, other dimensions with lookups are left out.
            order_element_name: If set, add a column with the value of this dimension or entity to order by. The normal column
            of a time dimension isn't enough, as it's truncated to e.g. the day.
        """
        # Gather all instances and columns from all semantic models.
        all_simple_metric_input_instances: List[SimpleMetricInputInstance] = []
        all_dimension_instances: List[DimensionInstance] = []
        all_time_dimension_instances: List[TimeDimensionInstance] = []
        all_entity_instances: List[EntityInstance] = []

        all_select_columns: List[SqlSelectColumn] = []
        model_name = model_reference.semantic_model_name
        from_source_alias = SequentialIdGenerator.create_next_id(DynamicIdPrefix(prefix=f"{model_name}_src")).str_value
        # Handle simple metrics
        model_lookup = self._manifest_object_lookup.model_id_to_simple_metric_model_lookup.get(
            SemanticModelId.get_instance(model_reference.semantic_model_name)
        )

        if model_lookup is not None:
            simple_metric_input_instances, select_columns = self._convert_simple_metric_inputs(
                model_lookup=model_lookup,
                table_alias=from_source_alias,
            )
            all_simple_metric_input_instances.extend(simple_metric_input_instances)
            all_select_columns.extend(select_columns)

        # Group by items in the semantic model can be accessed though a subset of the entities defined in the model.
        possible_entity_links: List[Tuple[EntityReference, ...]] = [
            (),
        ]

        semantic_model = self._manifest_lookup.semantic_model_lookup.get_by_reference(model_reference)
        if semantic_model is None:
            raise RuntimeError(
                LazyFormat("Did not find a semantic model with the given reference", model_reference=model_reference)
            )
        for entity_link in SemanticModelHelper.entity_links_for_local_elements(semantic_model):
            possible_entity_links.append((entity_link,))

        # Handle dimensions
        dimensions = tuple(
            dimension
            for dimension in semantic_model.dimensions
            if lookup_dimension_names is None
            or dimension.name in lookup_dimension_names
            or self._lookup_dimension_finder.get(model_reference, dimension.name) is None
        )
        lookup_joins = self._create_lookup_joins(semantic_model, dimensions, from_source_alias)
        # An `exists` has two joins, and the value is in the last one.
        lookup_name_to_alias = {
            lookup_name: join_desc.right_source_alias
            for join_desc in lookup_joins
            for lookup_name in join_desc.only_for_lookups
        }
        conversion_results = [
            self._convert_dimensions(
                semantic_model_name=semantic_model.name,
                dimensions=dimensions,
                entity_links=entity_links,
                table_alias=from_source_alias,
                lookup_name_to_alias=lookup_name_to_alias,
            )
            for entity_links in possible_entity_links
        ]

        all_dimension_instances.extend(
            [
                dimension_instance
                for conversion_result in conversion_results
                for dimension_instance in conversion_result.dimension_instances
            ]
        )

        all_time_dimension_instances.extend(
            [
                time_dimension_instance
                for conversion_result in conversion_results
                for time_dimension_instance in conversion_result.time_dimension_instances
            ]
        )

        all_select_columns.extend(
            [
                select_column
                for conversion_result in conversion_results
                for select_column in conversion_result.select_columns
            ]
        )

        # Handle entities
        for entity_links in possible_entity_links:
            entity_instances, select_columns = self._create_entity_instances(
                semantic_model_name=semantic_model.name,
                entities=semantic_model.entities,
                entity_links=entity_links,
                table_alias=from_source_alias,
            )
            all_entity_instances.extend(entity_instances)
            all_select_columns.extend(select_columns)

        for dimension in dimensions:
            if dimension.name == order_element_name:
                order_expr = self._make_dimension_sql_expr(
                    model_reference, dimension, from_source_alias, lookup_name_to_alias
                )
                all_select_columns.append(SqlSelectColumn(order_expr, ORDER_COLUMN_NAME))
        for entity in semantic_model.entities:
            if entity.reference.element_name == order_element_name:
                order_expr = self._make_element_sql_expr(from_source_alias, entity.name, entity.expr)
                all_select_columns.append(SqlSelectColumn(order_expr, ORDER_COLUMN_NAME))

        # Generate the "from" clause depending on whether it's an SQL query or an SQL table.
        from_source = SqlTableNode.create(sql_table=SqlTable.from_string(semantic_model.node_relation.relation_name))

        select_statement_node = SqlSelectStatementNode.create(
            description=f"Read Elements From Semantic Model '{semantic_model.name}'",
            select_columns=tuple(all_select_columns),
            from_source=from_source,
            from_source_alias=from_source_alias,
            join_descs=tuple(lookup_joins),
        )

        return SemanticModelDataSet(
            semantic_model_reference=SemanticModelReference(semantic_model_name=semantic_model.name),
            instance_set=InstanceSet(
                simple_metric_input_instances=tuple(all_simple_metric_input_instances),
                dimension_instances=tuple(all_dimension_instances),
                time_dimension_instances=tuple(all_time_dimension_instances),
                entity_instances=tuple(all_entity_instances),
                metric_instances=(),
            ),
            sql_select_node=select_statement_node,
        )

    def build_time_spine_source_data_set(self, time_spine_source: TimeSpineSource) -> SqlDataSet:
        """Build data set for time spine."""
        from_source_alias = SequentialIdGenerator.create_next_id(StaticIdPrefix.TIME_SPINE_SOURCE).str_value
        base_granularity = time_spine_source.base_granularity
        base_column_name = time_spine_source.base_column

        time_dimension_instances: List[TimeDimensionInstance] = []
        select_columns: List[SqlSelectColumn] = []

        # Build base time dimension instances & columns
        base_time_dimension_instance = self._create_time_dimension_instance(
            element_name=base_column_name,
            entity_links=(),
            time_granularity=ExpandedTimeGranularity.from_time_granularity(base_granularity),
        )
        time_dimension_instances.append(base_time_dimension_instance)
        base_dimension_select_expr = SqlColumnReferenceExpression.from_column_reference(
            table_alias=from_source_alias, column_name=base_column_name
        )
        base_select_column = SqlSelectColumn(
            expr=base_dimension_select_expr, column_alias=base_time_dimension_instance.associated_column.column_name
        )
        select_columns.append(base_select_column)
        new_base_instances, new_base_columns = self._build_time_dimension_instances_and_columns(
            defined_time_granularity=base_granularity,
            element_name=base_column_name,
            entity_links=(),
            dimension_select_expr=base_dimension_select_expr,
        )
        time_dimension_instances.extend(new_base_instances)
        select_columns.extend(new_base_columns)

        # Build custom granularity time dimension instances & columns
        for custom_granularity in time_spine_source.custom_granularities:
            custom_time_dimension_instance = self._create_time_dimension_instance(
                # Use base column name here for ease in building metric_time elements in MetricTimeDimensionTransformNode.
                element_name=base_column_name,
                entity_links=(),
                time_granularity=ExpandedTimeGranularity(
                    name=custom_granularity.name, base_granularity=base_granularity
                ),
            )
            time_dimension_instances.append(custom_time_dimension_instance)
            custom_select_column = SqlSelectColumn(
                expr=SemanticModelToDataSetConverter._make_element_sql_expr(
                    table_alias=from_source_alias, element_name=custom_granularity.parsed_column_name
                ),
                column_alias=custom_time_dimension_instance.associated_column.column_name,
            )
            select_columns.append(custom_select_column)

        return SqlDataSet(
            instance_set=InstanceSet(time_dimension_instances=tuple(time_dimension_instances)),
            sql_select_node=SqlSelectStatementNode.create(
                description=time_spine_source.data_set_description,
                select_columns=tuple(select_columns),
                from_source=SqlTableNode.create(sql_table=time_spine_source.sql_table),
                from_source_alias=from_source_alias,
            ),
        )
