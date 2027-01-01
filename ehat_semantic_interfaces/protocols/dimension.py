from __future__ import annotations

from abc import abstractmethod
from typing import Optional, Protocol, Sequence

from ehat_semantic_interfaces.protocols.meta import SemanticLayerElementConfig
from ehat_semantic_interfaces.protocols.metadata import Metadata
from ehat_semantic_interfaces.references import (
    DimensionReference,
    TimeDimensionReference,
)
from ehat_semantic_interfaces.type_enums import DataType, DimensionType, TimeGranularity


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


class DimensionLookup(Protocol):
    """A value from the related rows of another semantic model, which the `expr` of a dimension uses by its name.

    There are two kinds, and both give one value for each row:

        {name: has_gift, exists: order__tags, where: "tag_name = 'gift'"}
        {name: latest_status, rows: order__shipments, field: status, max_by: shipped_at}
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """The name to use in the `expr`."""
        pass

    @property
    @abstractmethod
    def exists(self) -> Optional[str]:
        """The rows to look for, e.g. `order__tags`. The value is true if there is one, and false otherwise."""
        pass

    @property
    @abstractmethod
    def rows(self) -> Optional[str]:
        """The rows to pick one from, e.g. `order__shipments`. The value is the `field` of that row."""
        pass

    @property
    @abstractmethod
    def field(self) -> Optional[str]:
        """The field to read, e.g. `status`, or `carrier__country` for a field that's one link further."""
        pass

    @property
    @abstractmethod
    def max_by(self) -> Optional[str]:
        """Pick the row with the highest value of this field, e.g. `shipped_at`."""
        pass

    @property
    @abstractmethod
    def min_by(self) -> Optional[str]:
        """Pick the row with the lowest value of this field."""
        pass

    @property
    @abstractmethod
    def where(self) -> Optional[str]:
        """Only use the rows that meet this condition. It's the same as in an `EXISTS(order__tags WHERE ...)`."""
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
    def expr(self) -> Optional[str]:
        """SQL for the warehouse, which can use the columns of the table and the names of the `lookups`."""
        pass

    @property
    @abstractmethod
    def lookups(self) -> Sequence[DimensionLookup]:  # noqa: D102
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
