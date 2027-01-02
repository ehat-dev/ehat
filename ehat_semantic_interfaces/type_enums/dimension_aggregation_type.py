from __future__ import annotations

from ehat_semantic_interfaces.enum_extension import ExtendedEnum


class DimensionAggregationType(ExtendedEnum):
    """How the value of a dimension is calculated from many rows."""

    # Whether the `expr` is true for at least one row.
    ANY = "any"
    COUNT = "count"
    COUNT_DISTINCT = "count_distinct"
    SUM = "sum"
    AVERAGE = "average"
    MEDIAN = "median"
    # The exact percentile, interpolated between two rows.
    PERCENTILE = "percentile"
    MIN = "min"
    MAX = "max"
    # The `expr` in the row with the lowest or highest `order_by`.
    MIN_BY = "min_by"
    MAX_BY = "max_by"

    @property
    def uses_one_row(self) -> bool:
        """Whether the value is from one of the rows, which `order_by` chooses."""
        return self in (DimensionAggregationType.MIN_BY, DimensionAggregationType.MAX_BY)
