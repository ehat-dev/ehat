from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

from ehat_semantics.errors.error_classes import InvalidManifestException
from ehat_semantics.instances import InstanceSet, InstanceSetTransform, SimpleMetricInputInstance
from ehat_semantics.semantic_graph.lookups.manifest_object_lookup import ManifestObjectLookup
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.simple_metric_input_spec import SimpleMetricInputSpec
from ehat_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlArithmeticExpression,
    SqlArithmeticOperator,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlExpressionNode,
    SqlFunction,
    SqlFunctionExpression,
    SqlPercentileExpressionArgument,
    SqlRatioComputationExpression,
)
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat

from ehat.plan_conversion.instance_set_transforms.select_columns import CreateSelectColumnsForInstances
from ehat.plan_conversion.select_column_gen import SelectColumnSet
from ehat.sql.sql_plan import SqlSelectColumn
from ehat_semantic_interfaces.type_enums import AggregationType


@dataclass(frozen=True)
class CreateAggregatedSimpleMetricInputsResult:
    """Result class for `CreateAggregatedSimpleMetricInputsTransform`."""

    # Columns that should be in the `SELECT` clause.
    select_column_set: SelectColumnSet
    # Columns that should be in the `GROUP BY` clause.
    group_by_column_set: SelectColumnSet
    # The simple-metric inputs in the output.
    simple_metric_input_instances: Tuple[SimpleMetricInputInstance, ...]


class CreateAggregatedSimpleMetricInputsTransform(InstanceSetTransform[CreateAggregatedSimpleMetricInputsResult]):
    """Create select columns of the form "fct_bookings.bookings AS bookings" for all the instances.

    However, for simple-metric-input columns, convert them into expressions like
    "SUM(fct_bookings.bookings) AS bookings" so that the resulting expressions can be used for aggregations.

    Also add an output alias that conforms to the alias

    With `split_averages`, an average becomes two columns, like "SUM(fare) AS fare" and "COUNT(fare) AS fare__count". The
    next aggregation combines them to "SUM(fare) / SUM(fare__count) AS fare".
    """

    def __init__(  # noqa: D107
        self,
        table_alias: str,
        column_resolver: ColumnAssociationResolver,
        manifest_object_lookup: ManifestObjectLookup,
        split_averages: bool = False,
        cast_before_division: bool = True,
    ) -> None:
        self._table_alias = table_alias
        self._column_resolver = column_resolver
        self._manifest_object_lookup = manifest_object_lookup
        self._split_averages = split_averages
        self._cast_before_division = cast_before_division
        self._create_select_column_transform = CreateSelectColumnsForInstances(
            table_alias=table_alias,
            column_resolver=column_resolver,
        )

    def _make_sql_column_expression_for_aggregation(
        self, instances: Tuple[SimpleMetricInputInstance, ...]
    ) -> Tuple[Tuple[SimpleMetricInputInstance, SqlSelectColumn], ...]:
        """Return the output instances with their columns."""
        specs = {instance.spec for instance in instances}
        value_count_specs = {spec.value_count_spec for spec in specs} & specs
        output: List[Tuple[SimpleMetricInputInstance, SqlSelectColumn]] = []
        for instance in instances:
            spec = instance.spec
            count_spec = spec.value_count_spec
            if spec in value_count_specs:
                # Used for the average below.
                continue
            elif count_spec in value_count_specs:
                total = self._aggregate_column(SqlFunction.SUM, spec)
                count = self._aggregate_column(SqlFunction.SUM, count_spec)
                average = (
                    SqlRatioComputationExpression.create(numerator=total, denominator=count)
                    if self._cast_before_division
                    # Without values the sum is NULL, and then the result is NULL as well.
                    else SqlArithmeticExpression.create(total, SqlArithmeticOperator.DIVIDE, count)
                )
                output.append((instance, self._select_as(spec, average)))
            elif (
                self._split_averages
                and self._manifest_object_lookup.simple_metric_name_to_input[spec.element_name].agg
                is AggregationType.AVERAGE
            ):
                count_instance = instance.with_new_spec(count_spec, self._column_resolver)
                count = self._aggregate_column(SqlFunction.COUNT, spec)
                output.append((instance, self._select_as(spec, self._aggregate_column(SqlFunction.SUM, spec))))
                output.append((count_instance, self._select_as(count_spec, count)))
            else:
                column = self._make_aggregation_sql_column_expression(instance=instance, output_spec=spec)
                output.append((instance, column))

        return tuple(output)

    def _aggregate_column(self, sql_function: SqlFunction, spec: SimpleMetricInputSpec) -> SqlExpressionNode:
        column_name = self._column_resolver.resolve_spec(spec).column_name
        return SqlAggregateFunctionExpression.create(
            sql_function=sql_function,
            sql_function_args=(SqlColumnReferenceExpression.from_column_reference(self._table_alias, column_name),),
        )

    def _select_as(self, spec: SimpleMetricInputSpec, expr: SqlExpressionNode) -> SqlSelectColumn:
        return SqlSelectColumn(expr=expr, column_alias=self._column_resolver.resolve_spec(spec).column_name)

    def _make_aggregation_sql_column_expression(
        self, instance: SimpleMetricInputInstance, output_spec: SimpleMetricInputSpec
    ) -> SqlSelectColumn:
        """Convert one simple-metric input instance into a SQL column."""
        # Get the column name of the simple-metric input in the table that we're reading from
        column_name_in_table = instance.associated_column.column_name

        # Create an expression that will aggregate the given simple-metric input.
        simple_metric_input = self._manifest_object_lookup.simple_metric_name_to_input[instance.spec.element_name]

        read_expression = SqlColumnReferenceExpression.create(
            SqlColumnReference(self._table_alias, column_name_in_table)
        )

        # Figure out the aggregation function for the simple metric.
        aggregation_type = simple_metric_input.agg

        if aggregation_type is AggregationType.PERCENTILE:
            agg_params = simple_metric_input.agg_params
            if agg_params is None or agg_params.percentile is None:
                raise InvalidManifestException(
                    LazyFormat(
                        "Percentile value not set for a simple metric configured with a percentile aggregation."
                        " This indicates an error in the manifest and should have been caught in validation.",
                        simple_metric_name=simple_metric_input.name,
                    )
                )

            aggregation_expression = SqlFunctionExpression.build_expression_for_percentile_aggregation(
                percentile_args=SqlPercentileExpressionArgument.create(
                    percentile=agg_params.percentile,
                    approximate=agg_params.use_approximate_percentile,
                    discrete=agg_params.use_discrete_percentile,
                ),
                sql_column_expression=read_expression,
            )
        else:
            aggregation_expression = SqlFunctionExpression.build_expression_for_non_percentile_aggregation(
                aggregation_type=aggregation_type,
                sql_column_expression=read_expression,
            )

        # Get the output column name for the simple-metric input.

        aggregated_column_association = self._column_resolver.resolve_spec(output_spec)
        aggregated_column_name = aggregated_column_association.column_name

        return SqlSelectColumn(
            expr=aggregation_expression,
            column_alias=aggregated_column_name,
        )

    def transform(self, instance_set: InstanceSet) -> CreateAggregatedSimpleMetricInputsResult:  # noqa: D102
        instance_set_without_simple_metric_inputs = instance_set.without_simple_metric_inputs()
        column_set_without_simple_metric_inputs = self._create_select_column_transform.transform(
            instance_set_without_simple_metric_inputs
        ).select_column_set
        group_by_column_set = self._create_select_column_transform.transform(
            instance_set_without_simple_metric_inputs
        ).select_column_set
        simple_metric_input_output = self._make_sql_column_expression_for_aggregation(
            instance_set.simple_metric_input_instances
        )

        return CreateAggregatedSimpleMetricInputsResult(
            select_column_set=column_set_without_simple_metric_inputs.merge(
                SelectColumnSet.create(simple_metric_input_columns=[column for _, column in simple_metric_input_output])
            ),
            group_by_column_set=group_by_column_set,
            simple_metric_input_instances=tuple(instance for instance, _ in simple_metric_input_output),
        )
