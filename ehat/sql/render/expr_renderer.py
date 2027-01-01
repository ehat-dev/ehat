from __future__ import annotations

import datetime as dt
import logging
import re
import textwrap
from abc import ABC, abstractmethod
from collections import namedtuple
from collections.abc import Set
from dataclasses import dataclass
from typing import TYPE_CHECKING, Collection, List, Optional

import jinja2
from ehat_semantics.errors.error_classes import UnsupportedEngineFeatureError
from ehat_semantics.sql.reserved_words import RESERVED_WORDS, mark_name_in_filter
from ehat_semantics.sql.sql_bind_parameters import SqlBindParameterSet
from ehat_semantics.sql.sql_exprs import (
    SqlAddTimeExpression,
    SqlAggregateFunctionExpression,
    SqlArithmeticExpression,
    SqlBetweenExpression,
    SqlCaseExpression,
    SqlCastToTimestampExpression,
    SqlColumnAliasReferenceExpression,
    SqlColumnReferenceExpression,
    SqlComparisonExpression,
    SqlDateTruncExpression,
    SqlExpressionNode,
    SqlExpressionNodeVisitor,
    SqlExtractExpression,
    SqlFunction,
    SqlGenerateUuidExpression,
    SqlIntegerExpression,
    SqlIsNullExpression,
    SqlLogicalExpression,
    SqlNullExpression,
    SqlPercentileExpression,
    SqlPercentileFunctionType,
    SqlRatioComputationExpression,
    SqlStringExpression,
    SqlStringLiteralExpression,
    SqlSubtractTimeIntervalExpression,
    SqlWindowFunction,
    SqlWindowFunctionExpression,
)
from ehat_semantics.time.dateutil_adjuster import DateutilTimePeriodAdjuster
from ehat_semantics.toolkit.string_helpers import ehat_indent
from typing_extensions import override

from ehat.sql.render.rendering_constants import SqlRenderingConstants
from ehat.sql.sql_plan import SqlSelectColumn
from ehat_semantic_interfaces.type_enums.date_part import DatePart
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity

if TYPE_CHECKING:
    from ehat.protocols.sql_client import SqlEngine


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SqlExpressionRenderResult:
    """The result of rendering an SQL expression tree to a string."""

    sql: str
    bind_parameter_set: SqlBindParameterSet


class SqlExpressionRenderer(SqlExpressionNodeVisitor[SqlExpressionRenderResult], ABC):
    """Renders SqlExpressions into strings."""

    def render_sql_expr(self, sql_expr: SqlExpressionNode) -> SqlExpressionRenderResult:
        """Render the given expression to a string."""
        return sql_expr.accept(self)

    def render_group_by_expr(self, group_by_column: SqlSelectColumn) -> SqlExpressionRenderResult:
        """Render the input group by column to a string.

        This allows for engine-level overrides of the group by rendering behavior, since some engines only support
        rendering group by columns based on aliases.
        """
        return self.render_sql_expr(sql_expr=group_by_column.expr)

    @property
    def reserved_words(self) -> Set[str]:
        """Column names that need quotes, in lowercase."""
        return RESERVED_WORDS

    def quote_name(self, name: str) -> str:
        """Quote a column name so that it refers to the same column as the name without quotes."""
        return f'"{name}"'

    def render_column_name(self, name: str) -> str:
        """Render a column name, with quotes if it's a reserved word, e.g. `order` -> `"order"`."""
        return self.quote_name(name) if name.lower() in self.reserved_words else name

    @property
    @abstractmethod
    def double_data_type(self) -> str:
        """Property for the double data type, for engine-specific type casting."""
        raise NotImplementedError

    @property
    @abstractmethod
    def timestamp_data_type(self) -> str:
        """Property for the timestamp data type, for engine-specific type casting."""
        raise NotImplementedError

    @property
    @abstractmethod
    def supported_percentile_function_types(self) -> Collection[SqlPercentileFunctionType]:
        """Returns the sequence of supported percentile function types for the implementing renderer."""
        raise NotImplementedError

    def can_render_percentile_function(self, percentile_type: SqlPercentileFunctionType) -> bool:
        """Whether or not this SQL renderer supports rendering the particular percentile function type."""
        return percentile_type in self.supported_percentile_function_types


class DefaultSqlExpressionRenderer(SqlExpressionRenderer):
    """Renders the SQL query plan assuming ANSI SQL."""

    @property
    def sql_engine(self) -> Optional[SqlEngine]:  # noqa: D102
        return None

    @property
    @override
    def double_data_type(self) -> str:
        return "DOUBLE"

    @property
    @override
    def timestamp_data_type(self) -> str:
        return "TIMESTAMP"

    @property
    @override
    def supported_percentile_function_types(self) -> Collection[SqlPercentileFunctionType]:
        return {}

    def visit_string_expr(self, node: SqlStringExpression) -> SqlExpressionRenderResult:
        """Renders an arbitrary string expression like 1+1=2."""
        if node.has_known_columns:
            sql = node.text_around_columns[0]
            bind_parameter_set = node.bind_parameter_set
            for column, text in zip(node.parent_nodes, node.text_around_columns[1:]):
                rendered = self.render_sql_expr(column)
                sql += (f"({rendered.sql})" if column.requires_parenthesis else rendered.sql) + text
                bind_parameter_set = bind_parameter_set.merge(rendered.bind_parameter_set)
            return SqlExpressionRenderResult(sql=sql, bind_parameter_set=bind_parameter_set)

        sql = node.sql_expr
        for column_name in node.used_columns or ():
            marked_name = mark_name_in_filter(column_name)
            if marked_name != column_name:
                # Filters can add quotes or change the case of the name. In both cases, replace the whole name, e.g.
                # `"{{ Entity('order') | upper }}" = 1` -> `"(("ORDER"))" = 1` -> `"order" = 1`.
                sql = re.sub(
                    f'["`]?{re.escape(marked_name)}["`]?',
                    self.render_column_name(column_name),
                    sql,
                    flags=re.IGNORECASE,
                )
        return SqlExpressionRenderResult(sql=sql, bind_parameter_set=node.bind_parameter_set)

    def visit_column_reference_expr(self, node: SqlColumnReferenceExpression) -> SqlExpressionRenderResult:
        """Render a reference to a column in a table like my_table.my_col."""
        column_name = self.render_column_name(node.col_ref.column_name)
        return SqlExpressionRenderResult(
            sql=f"{node.col_ref.table_alias}.{column_name}" if node.should_render_table_alias else column_name,
            bind_parameter_set=SqlBindParameterSet(),
        )

    def visit_column_alias_reference_expr(self, node: SqlColumnAliasReferenceExpression) -> SqlExpressionRenderResult:
        """Render a reference to a column without a known table alias. e.g. foo.bar vs bar."""
        return SqlExpressionRenderResult(
            sql=self.render_column_name(node.column_alias),
            bind_parameter_set=SqlBindParameterSet(),
        )

    def visit_comparison_expr(self, node: SqlComparisonExpression) -> SqlExpressionRenderResult:
        """Render a comparison expression like 1 = 2."""
        combined_params = SqlBindParameterSet()

        left_expr_rendered = self.render_sql_expr(node.left_expr)
        combined_params = combined_params.merge(left_expr_rendered.bind_parameter_set)

        right_expr_rendered = self.render_sql_expr(node.right_expr)
        combined_params = combined_params.merge(right_expr_rendered.bind_parameter_set)

        # To avoid issues with operator precedence, use parenthesis to group the left / right expressions if they
        # contain operators.
        return SqlExpressionRenderResult(
            # Render a + b = c
            sql=(
                (f"({left_expr_rendered.sql})" if node.left_expr.requires_parenthesis else left_expr_rendered.sql)
                + f" {node.comparison.value} "
                + (f"({right_expr_rendered.sql})" if node.right_expr.requires_parenthesis else right_expr_rendered.sql)
            ),
            bind_parameter_set=combined_params,
        )

    def visit_function_expr(self, node: SqlAggregateFunctionExpression) -> SqlExpressionRenderResult:
        """Render a function call like CONCAT(a, b)."""
        args_rendered = [self.render_sql_expr(x) for x in node.sql_function_args]
        combined_params = SqlBindParameterSet()
        for arg_rendered in args_rendered:
            combined_params = combined_params.merge(arg_rendered.bind_parameter_set)

        if node.sql_function is SqlFunction.CUSTOM_PERIOD_DATE:
            return SqlExpressionRenderResult(
                sql=self._custom_period_date(*(arg.sql for arg in args_rendered)), bind_parameter_set=combined_params
            )
        is_distinct = SqlFunction.is_distinct_aggregation(node.sql_function)
        function_name = SqlFunction.COUNT.value if is_distinct else node.sql_function.value
        distinct_prefix = "DISTINCT " if is_distinct else ""
        args_string = ", ".join([x.sql for x in args_rendered])

        return SqlExpressionRenderResult(
            sql=f"{function_name}({distinct_prefix}{args_string})",
            bind_parameter_set=combined_params,
        )

    def _custom_period_date(
        self, label: str, period_start: str, database: str, schema: str, table: str, column: str
    ) -> str:
        """Use temporal labels verbatim. String labels, even '2020-01-01', identify a physical period."""
        from ehat.protocols.sql_client import SqlEngine

        # The manifest describes the base date's grain but has no SQL type for the label.
        # Check the type, never its contents. Cast inside CASE so both arms bind as timestamps.
        if self.sql_engine is SqlEngine.CLICKHOUSE:
            # assumeNotNull removes Nullable, including inside LowCardinality(Nullable(Date)).
            type_sql = f"toTypeName(assumeNotNull({label}))"
            return (
                f"if(startsWith({type_sql}, 'Date') OR startsWith({type_sql}, 'LowCardinality(Date'), "
                f"accurateCastOrNull({label}, 'DateTime64(3)'), {period_start})"
            )
        if self.sql_engine is SqlEngine.REDSHIFT:
            # Redshift exposes the column type through its catalog, not TYPEOF.
            catalog, schema_key, type_key = "svv_columns", "table_schema", "data_type"
            catalog_filter = f" AND LOWER(table_catalog) = LOWER({database})" if database != "''" else ""
            schema_sql = "CURRENT_SCHEMA()" if schema == "''" else schema
            temporal = (
                f"EXISTS (SELECT 1 FROM {catalog} WHERE LOWER({schema_key}) = LOWER({schema_sql})"
                f" AND LOWER(table_name) = LOWER({table}) AND LOWER(column_name) = LOWER({column})"
                f"{catalog_filter} AND (UPPER({type_key}) = 'DATE' OR UPPER({type_key}) LIKE 'TIMESTAMP%'))"
            )
        else:
            type_sql = f"TYPEOF({label})"
            if self.sql_engine is SqlEngine.POSTGRES:
                type_sql = f"CAST(pg_typeof({label}) AS TEXT)"
            elif self.sql_engine is SqlEngine.SNOWFLAKE:
                type_sql = f"SYSTEM$TYPEOF({label})"
            temporal = f"UPPER({type_sql}) LIKE 'DATE%' OR UPPER({type_sql}) LIKE 'TIMESTAMP%'"
        # Both CASE branches must bind. A numeric period ID like 202401 has no direct
        # timestamp cast on PostgreSQL. Only a temporal label reaches the conversion.
        text_type = "STRING" if self.sql_engine in (SqlEngine.BIGQUERY, SqlEngine.DATABRICKS) else "VARCHAR"
        label_text = f"CAST({label} AS {text_type})"
        if self.sql_engine is SqlEngine.BIGQUERY:
            # Timestamp strings can include a UTC offset, which DATETIME cannot parse directly.
            label_text = f"CAST({label_text} AS TIMESTAMP)"
        return (
            f"CASE WHEN {temporal} THEN CAST({label_text} AS {self.timestamp_data_type})"
            f" ELSE CAST({period_start} AS {self.timestamp_data_type}) END"
        )

    def visit_percentile_expr(self, node: SqlPercentileExpression) -> SqlExpressionRenderResult:
        """Render a percentile expression."""
        raise RuntimeError(
            "Default expression render has no percentile implementation - an engine-specific renderer should be implemented."
        )

    def visit_null_expr(self, node: SqlNullExpression) -> SqlExpressionRenderResult:  # noqa: D102
        return SqlExpressionRenderResult(
            sql="NULL",
            bind_parameter_set=SqlBindParameterSet(),
        )

    def visit_string_literal_expr(self, node: SqlStringLiteralExpression) -> SqlExpressionRenderResult:  # noqa: D102
        return SqlExpressionRenderResult(
            sql=f"'{node.literal_value}'",
            bind_parameter_set=SqlBindParameterSet(),
        )

    def visit_logical_expr(self, node: SqlLogicalExpression) -> SqlExpressionRenderResult:  # noqa: D102
        RenderedExpr = namedtuple("RenderedExpr", ["expr", "requires_parenthesis"])
        args_rendered = [RenderedExpr(self.render_sql_expr(x), x.requires_parenthesis) for x in node.args]
        combined_parameters = SqlBindParameterSet()
        args_sql: List[str] = []

        can_be_rendered_in_one_line = sum(len(x.expr.sql) for x in args_rendered) < 60

        for arg_rendered in args_rendered:
            combined_parameters = combined_parameters.merge(arg_rendered.expr.bind_parameter_set)
            arg_sql = self._render_logical_arg(
                arg_rendered.expr, arg_rendered.requires_parenthesis, render_in_one_line=can_be_rendered_in_one_line
            )
            args_sql.append(arg_sql)

        sql = f" {node.operator.value} ".join(args_sql)

        return SqlExpressionRenderResult(
            sql=sql,
            bind_parameter_set=combined_parameters,
        )

    @staticmethod
    def _render_logical_arg(
        arg_rendered: SqlExpressionRenderResult, requires_parenthesis: bool, render_in_one_line: bool
    ) -> str:
        # Put everything on 1 line for short expressions, but otherwise put one expression per line
        # Note: multi-line expressions are always enclosed in parentheses.

        # e.g.
        # Put everything on 1 line for short expressions like:
        #
        # (1 < 2) AND foo
        #
        # but for long expressions do:
        #
        #  (
        #    some_long_expression1
        #  ) AND (
        #    some_long_expression2
        #  ) AND (
        #    some_long_expression3
        # )

        if render_in_one_line:
            return arg_rendered.sql if not requires_parenthesis else f"({arg_rendered.sql})"
        else:
            return (
                jinja2.Template(
                    textwrap.dedent(
                        """\
                    (
                      {{ arg_sql | indent(2) }}
                    )
                    """
                    )
                )
                .render(arg_sql=arg_rendered.sql)
                .rstrip()
            )

    def visit_is_null_expr(self, node: SqlIsNullExpression) -> SqlExpressionRenderResult:  # noqa: D102
        arg_rendered = self.render_sql_expr(node.arg)

        return SqlExpressionRenderResult(
            sql=f"{arg_rendered.sql} IS NULL" if not node.arg.requires_parenthesis else f"({arg_rendered.sql}) IS NULL",
            bind_parameter_set=arg_rendered.bind_parameter_set,
        )

    def visit_cast_to_timestamp_expr(  # noqa: D102
        self, node: SqlCastToTimestampExpression
    ) -> SqlExpressionRenderResult:  # noqa: D102
        arg_rendered = self.render_sql_expr(node.arg)
        return SqlExpressionRenderResult(
            sql=f"CAST({arg_rendered.sql} AS {self.timestamp_data_type})",
            bind_parameter_set=arg_rendered.bind_parameter_set,
        )

    def _validate_granularity_for_engine(self, time_granularity: TimeGranularity) -> None:
        if self.sql_engine and time_granularity in self.sql_engine.unsupported_granularities:
            raise UnsupportedEngineFeatureError(
                f"{self.sql_engine.name} does not support time granularity {time_granularity.name}."
            )

    def visit_date_trunc_expr(self, node: SqlDateTruncExpression) -> SqlExpressionRenderResult:  # noqa: D102
        self._validate_granularity_for_engine(node.time_granularity)

        arg_rendered = self.render_sql_expr(node.arg)

        return SqlExpressionRenderResult(
            sql=f"DATE_TRUNC('{node.time_granularity.value}', {arg_rendered.sql})",
            bind_parameter_set=arg_rendered.bind_parameter_set,
        )

    def visit_extract_expr(self, node: SqlExtractExpression) -> SqlExpressionRenderResult:  # noqa: D102
        arg_rendered = self.render_sql_expr(node.arg)

        return SqlExpressionRenderResult(
            sql=f"EXTRACT({self.render_date_part(node.date_part)} FROM {arg_rendered.sql})",
            bind_parameter_set=arg_rendered.bind_parameter_set,
        )

    def render_date_part(self, date_part: DatePart) -> str:
        """Render DATE PART for an EXTRACT expression.

        For DatePart.DOW (day of week) we use the ISO date part to ensure all engines return consistent results.
        """
        if date_part is DatePart.DOW:
            return "isodow"

        return date_part.value

    def visit_subtract_time_interval_expr(  # noqa: D102
        self, node: SqlSubtractTimeIntervalExpression
    ) -> SqlExpressionRenderResult:
        arg_rendered = node.arg.accept(self)

        count = node.count
        granularity = node.granularity
        if granularity is TimeGranularity.QUARTER:
            granularity = TimeGranularity.MONTH
            count *= 3
        return SqlExpressionRenderResult(
            sql=f"DATEADD({granularity.value}, -{count}, {arg_rendered.sql})",
            bind_parameter_set=arg_rendered.bind_parameter_set,
        )

    def _render_add_time_count(self, node: SqlAddTimeExpression) -> tuple[TimeGranularity, SqlExpressionRenderResult]:
        """Convert quarters to months after grouping the count, e.g. (row_number - 1) * 3."""
        count = node.count_expr.accept(self)
        count_sql = f"({count.sql})" if node.count_expr.requires_parenthesis else count.sql
        granularity = node.granularity
        if granularity is TimeGranularity.QUARTER:
            granularity = TimeGranularity.MONTH
            count_sql = f"({count_sql} * 3)"
        return granularity, SqlExpressionRenderResult(sql=count_sql, bind_parameter_set=count.bind_parameter_set)

    def visit_add_time_expr(self, node: SqlAddTimeExpression) -> SqlExpressionRenderResult:  # noqa: D102
        arg_rendered = node.arg.accept(self)
        granularity, count_rendered = self._render_add_time_count(node)

        return SqlExpressionRenderResult(
            sql=f"DATEADD({granularity.value}, {count_rendered.sql}, {arg_rendered.sql})",
            bind_parameter_set=SqlBindParameterSet.merge_iterable(
                (arg_rendered.bind_parameter_set, count_rendered.bind_parameter_set)
            ),
        )

    def visit_ratio_computation_expr(self, node: SqlRatioComputationExpression) -> SqlExpressionRenderResult:
        """Render the ratio computation for a ratio metric.

        This requires both a type cast to a floating point type (default to DOUBLE, engine-permitting) and
        the requisite division between numerator and denominator
        """
        rendered_numerator = self.render_sql_expr(node.numerator)
        rendered_denominator = self.render_sql_expr(node.denominator)

        numerator_sql = f"CAST({rendered_numerator.sql} AS {self.double_data_type})"
        denominator_sql = f"CAST(NULLIF({rendered_denominator.sql}, 0) AS {self.double_data_type})"

        bind_parameter_set = SqlBindParameterSet()
        bind_parameter_set = bind_parameter_set.merge(rendered_numerator.bind_parameter_set)
        bind_parameter_set = bind_parameter_set.merge(rendered_denominator.bind_parameter_set)

        return SqlExpressionRenderResult(
            sql=f"{numerator_sql} / {denominator_sql}",
            bind_parameter_set=bind_parameter_set,
        )

    @property
    def can_filter_dates_without_truncation(self) -> bool:
        """Whether `DATE_TRUNC('day', x) >= '2020-01-01'` and `x >= '2020-01-01'` agree for every type of date column."""
        return True

    def _render_start_of_day(self, day: dt.date) -> str:
        """Render a day to compare with a column that can be a date or a timestamp, with or without a time zone."""
        return f"'{day.isoformat()}'"

    def _render_date_range_without_truncation(self, node: SqlBetweenExpression) -> Optional[SqlExpressionRenderResult]:
        """Compare the column itself so that warehouses can skip partitions and use indexes.

        e.g. DATE_TRUNC('month', x) BETWEEN '2020-01-01' AND '2020-02-29' -> x >= '2020-01-01' AND x < '2020-03-01'

        Returns None unless the range consists of whole days. A date column can't be compared with a time of day.
        """
        date_trunc = node.column_arg.as_date_trunc_expression
        start_literal = node.start_expr.as_string_literal_expression
        end_literal = node.end_expr.as_string_literal_expression
        if (
            not self.can_filter_dates_without_truncation
            or date_trunc is None
            or date_trunc.time_granularity < TimeGranularity.SECOND
            # Other expressions can be costly or random, and would be evaluated twice.
            or date_trunc.arg.as_column_reference_expression is None
            or start_literal is None
            or end_literal is None
        ):
            return None

        self._validate_granularity_for_engine(date_trunc.time_granularity)
        period_adjuster = DateutilTimePeriodAdjuster()
        start = dt.datetime.fromisoformat(start_literal.literal_value)
        last_period_end = period_adjuster.adjust_to_end_of_period(
            date_trunc.time_granularity, dt.datetime.fromisoformat(end_literal.literal_value)
        )
        end = last_period_end + dt.timedelta(seconds=1)
        if (
            start != period_adjuster.adjust_to_start_of_period(date_trunc.time_granularity, start)
            or start.time() != dt.time.min
            or end.time() != dt.time.min
        ):
            return None

        column = self.render_sql_expr(date_trunc.arg)
        return SqlExpressionRenderResult(
            sql=(
                f"{column.sql} >= {self._render_start_of_day(start.date())}"
                f" AND {column.sql} < {self._render_start_of_day(end.date())}"
            ),
            bind_parameter_set=column.bind_parameter_set,
        )

    def visit_between_expr(self, node: SqlBetweenExpression) -> SqlExpressionRenderResult:  # noqa: D102
        date_range = self._render_date_range_without_truncation(node)
        if date_range is not None:
            return date_range

        rendered_column_arg = self.render_sql_expr(node.column_arg)
        rendered_start_expr = self.render_sql_expr(node.start_expr)
        rendered_end_expr = self.render_sql_expr(node.end_expr)

        bind_parameter_set = SqlBindParameterSet()
        bind_parameter_set = bind_parameter_set.merge(rendered_column_arg.bind_parameter_set)
        bind_parameter_set = bind_parameter_set.merge(rendered_start_expr.bind_parameter_set)
        bind_parameter_set = bind_parameter_set.merge(rendered_end_expr.bind_parameter_set)

        return SqlExpressionRenderResult(
            sql=f"{rendered_column_arg.sql} BETWEEN {rendered_start_expr.sql} AND {rendered_end_expr.sql}",
            bind_parameter_set=bind_parameter_set,
        )

    def _render_window_call(self, function: SqlWindowFunction, args: tuple[str, ...]) -> tuple[str, bool]:
        """Return the function call and whether an ordered window needs a frame clause."""
        return f"{function.value}({', '.join(args)})", function.allows_frame_clause

    def visit_window_function_expr(self, node: SqlWindowFunctionExpression) -> SqlExpressionRenderResult:  # noqa: D102
        sql_function_args_rendered = [self.render_sql_expr(x) for x in node.sql_function_args]
        partition_by_args_rendered = [self.render_sql_expr(x) for x in node.partition_by_args]
        order_by_args_rendered = {self.render_sql_expr(x.expr): x for x in node.order_by_args}

        combined_params = SqlBindParameterSet()
        args_rendered = []
        if sql_function_args_rendered:
            args_rendered.extend(sql_function_args_rendered)
        if partition_by_args_rendered:
            args_rendered.extend(partition_by_args_rendered)
        if order_by_args_rendered:
            args_rendered.extend(list(order_by_args_rendered.keys()))
        for arg_rendered in args_rendered:
            combined_params = combined_params.merge(arg_rendered.bind_parameter_set)

        call, use_frame_clause = self._render_window_call(
            node.sql_function, tuple(x.sql for x in sql_function_args_rendered)
        )
        window_string_lines: List[str] = []
        if len(partition_by_args_rendered) == 1:
            window_string_lines.append(f"PARTITION BY {partition_by_args_rendered[0].sql}")
        elif len(partition_by_args_rendered) > 1:
            window_string_lines.append("PARTITION BY")
            window_string_lines.append(
                ehat_indent(
                    "\n, ".join([x.sql for x in partition_by_args_rendered]),
                    indent_prefix=SqlRenderingConstants.INDENT,
                )
            )
        if len(order_by_args_rendered) == 1:
            rendered_result, order_by_arg = tuple(order_by_args_rendered.items())[0]
            window_string_lines.append(
                "ORDER BY " + rendered_result.sql + (f" {order_by_arg.suffix}" if order_by_arg.suffix else "")
            )
        elif len(order_by_args_rendered) > 1:
            window_string_lines.append("ORDER BY")
            window_string_lines.append(
                ehat_indent(
                    "\n, ".join(
                        [
                            rendered_result.sql + (f" {order_by_arg.suffix}" if order_by_arg.suffix else "")
                            for rendered_result, order_by_arg in order_by_args_rendered.items()
                        ]
                    ),
                    indent_prefix=SqlRenderingConstants.INDENT,
                )
            )

        if order_by_args_rendered and use_frame_clause:
            # An order only matters to e.g. SUM() if it adds up the rows so far.
            frame_end = "UNBOUNDED FOLLOWING" if node.sql_function.requires_ordering else "CURRENT ROW"
            window_string_lines.append(f"ROWS BETWEEN UNBOUNDED PRECEDING AND {frame_end}")

        window_string = "\n".join(window_string_lines)

        if len(window_string_lines) <= 1:
            return SqlExpressionRenderResult(
                sql=f"{call} OVER ({window_string})",
                bind_parameter_set=combined_params,
            )
        else:
            indented_window_string = ehat_indent(window_string, indent_prefix=SqlRenderingConstants.INDENT)
            return SqlExpressionRenderResult(
                sql=f"{call} OVER (\n{indented_window_string}\n)",
                bind_parameter_set=combined_params,
            )

    def visit_generate_uuid_expr(self, node: SqlGenerateUuidExpression) -> SqlExpressionRenderResult:  # noqa: D102
        return SqlExpressionRenderResult(
            sql="UUID()",
            bind_parameter_set=SqlBindParameterSet(),
        )

    def visit_case_expr(self, node: SqlCaseExpression) -> SqlExpressionRenderResult:  # noqa: D102
        combined_parameters = SqlBindParameterSet()
        sql = "CASE\n"
        for when, then in node.when_to_then_exprs.items():
            when_rendered = self.render_sql_expr(when)
            then_rendered = self.render_sql_expr(then)
            combined_parameters = combined_parameters.merge(when_rendered.bind_parameter_set)
            combined_parameters = combined_parameters.merge(then_rendered.bind_parameter_set)
            sql += ehat_indent(f"WHEN {when_rendered.sql}\n", indent_prefix=SqlRenderingConstants.INDENT) + ehat_indent(
                f"THEN {then_rendered.sql}\n",
                indent_prefix=SqlRenderingConstants.INDENT * 2,
            )
        if node.else_expr:
            else_rendered = self.render_sql_expr(node.else_expr)
            combined_parameters = combined_parameters.merge(else_rendered.bind_parameter_set)
            sql += ehat_indent(
                f"ELSE {else_rendered.sql}\n",
                indent_prefix=SqlRenderingConstants.INDENT,
            )
        sql += "END"
        return SqlExpressionRenderResult(sql=sql, bind_parameter_set=combined_parameters)

    def visit_arithmetic_expr(self, node: SqlArithmeticExpression) -> SqlExpressionRenderResult:  # noqa: D102
        sql = f"{self.render_sql_expr(node.left_expr).sql} {node.operator.value} {self.render_sql_expr(node.right_expr).sql}"
        return SqlExpressionRenderResult(sql=sql, bind_parameter_set=SqlBindParameterSet())

    def visit_integer_expr(self, node: SqlIntegerExpression) -> SqlExpressionRenderResult:  # noqa: D102
        return SqlExpressionRenderResult(sql=str(node.integer_value), bind_parameter_set=SqlBindParameterSet())
