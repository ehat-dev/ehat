from __future__ import annotations

from abc import abstractmethod
from typing import Optional, Protocol

from ehat_semantic_interfaces.protocols.meta import SemanticLayerElementConfig
from ehat_semantic_interfaces.protocols.metadata import Metadata
from ehat_semantic_interfaces.references import (
    DimensionReference,
    TimeDimensionReference,
)
from ehat_semantic_interfaces.type_enums import (
    DataType,
    DimensionAggregationType,
    DimensionType,
    TimeGranularity,
)


class DimensionValidityParams(Protocol):
    """Parameters identifying a given dimension as an entity for validity state.

    This construct is used for supporting SCD Type II tables, such as might be
    created via dbt's snapshot feature, or generated via periodic loads from external
    dimension data sources. In either of those cases, there is typically a time dimension
    associated with the SCD data source that indicates the start and end times of a
    validity window, where the dimension value is valid for any time within that range.
    """

    @property
    @abstractmethod
    def is_start(self) -> bool:  # noqa: D102
        pass

    @property
    @abstractmethod
    def is_end(self) -> bool:  # noqa: D102
        pass


class DimensionTypeParams(Protocol):
    """PydanticDimension type params add context to some types of dimensions (like time)."""

    @property
    @abstractmethod
    def time_granularity(self) -> TimeGranularity:  # noqa: D102
        pass

    @property
    @abstractmethod
    def validity_params(self) -> Optional[DimensionValidityParams]:  # noqa: D102
        pass


class DimensionAggregation(Protocol):
    """Calculates a dimension of an entity from the many rows that belong to it.

    e.g. in the semantic model `tags`, `{per: order, agg: any}` with the `expr` `tag_name = 'gift'` says whether an order has a
    gift tag.

    `expr`, `order_by` and `where` are SQL on the columns of the table with the rows, e.g. `tags`.
    """

    @property
    @abstractmethod
    def per(self) -> str:
        """The foreign entity in the semantic model with the rows, or its role."""
        pass

    @property
    @abstractmethod
    def agg(self) -> DimensionAggregationType:  # noqa: D102
        pass

    @property
    @abstractmethod
    def order_by(self) -> Optional[str]:
        """Chooses the row for `min_by` and `max_by`. NULL is the last choice."""
        pass

    @property
    @abstractmethod
    def where(self) -> Optional[str]:
        """If set, only the rows that meet this condition are used."""
        pass

    @property
    @abstractmethod
    def percentile(self) -> Optional[float]:
        """Only for `percentile`, and between 0 and 1, e.g. 0.9."""
        pass


class Dimension(Protocol):
    """Describes a dimension."""

    @property
    @abstractmethod
    def name(self) -> str:  # noqa: D102
        pass

    @property
    @abstractmethod
    def description(self) -> Optional[str]:  # noqa: D102
        pass

    @property
    @abstractmethod
    def type(self) -> DimensionType:  # noqa: D102
        pass

    @property
    @abstractmethod
    def datatype(self) -> Optional[DataType]:
        """Specific logical data type of the dimension, if known.

        Unused by ehat's own validation or query logic. Purely a passthrough annotation for downstream
        consumers (e.g. round-tripping Ossie's `Field.datatype` through a semantic manifest).
        """
        pass

    @property
    @abstractmethod
    def is_partition(self) -> bool:  # noqa: D102
        pass

    @property
    @abstractmethod
    def type_params(self) -> Optional[DimensionTypeParams]:  # noqa: D102
        pass

    @property
    @abstractmethod
    def expr(self) -> Optional[str]:  # noqa: D102
        pass

    @property
    @abstractmethod
    def aggregation(self) -> Optional[DimensionAggregation]:
        """If set, the value is calculated from many rows, and `expr` is the value in each of them."""
        pass

    @property
    @abstractmethod
    def metadata(self) -> Optional[Metadata]:  # noqa: D102
        pass

    @property
    @abstractmethod
    def reference(self) -> DimensionReference:
        """Returns a DimensionReference object for the dimension implementation."""
        ...

    @property
    @abstractmethod
    def time_dimension_reference(self) -> Optional[TimeDimensionReference]:
        """Returns a TimeDimensionReference if the dimension implementation is a time dimension."""
        ...

    @property
    @abstractmethod
    def validity_params(self) -> Optional[DimensionValidityParams]:
        """Returns the DimensionValidityParams if they exist for the dimension implementation."""
        ...

    @property
    @abstractmethod
    def label(self) -> Optional[str]:
        """Returns a string representing a human readable label for the dimension."""
        pass

    @property
    @abstractmethod
    def config(self) -> Optional[SemanticLayerElementConfig]:  # noqa: D102
        pass
