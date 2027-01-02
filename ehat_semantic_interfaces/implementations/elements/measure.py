from __future__ import annotations

from typing import List, Optional

from ehat_pydantic_shim import Field
from ehat_semantic_interfaces.implementations.base import (
    HashableBaseModel,
    ModelWithMetadataParsing,
)
from ehat_semantic_interfaces.implementations.element_config import (
    PydanticSemanticLayerElementConfig,
)
from ehat_semantic_interfaces.implementations.metadata import PydanticMetadata
from ehat_semantic_interfaces.references import MeasureReference
from ehat_semantic_interfaces.type_enums import AggregationType


class PydanticNonAdditiveDimensionParameters(HashableBaseModel):
    """Describes the params for specifying non-additive dimensions in a measure.

    NOTE: Currently, only TimeDimensions are supported for this filter
    """

    name: str

    # Optional Fields
    window_choice: AggregationType = AggregationType.MIN
    window_groupings: List[str] = Field(default_factory=list)


class PydanticMeasureAggregationParameters(HashableBaseModel):
    """Describes parameters for aggregations."""

    percentile: Optional[float] = None
    use_discrete_percentile: bool = False
    use_approximate_percentile: bool = False
    order_by: Optional[str] = None


class PydanticMeasure(HashableBaseModel, ModelWithMetadataParsing):
    """Describes a measure."""

    name: str
    agg: AggregationType
    description: Optional[str]
    create_metric: Optional[bool]
    expr: Optional[str] = None
    agg_params: Optional[PydanticMeasureAggregationParameters]
    where: Optional[str] = None
    metadata: Optional[PydanticMetadata]
    non_additive_dimension: Optional[PydanticNonAdditiveDimensionParameters] = None
    agg_time_dimension: Optional[str] = None
    label: Optional[str] = None
    config: Optional[PydanticSemanticLayerElementConfig] = None

    @property
    def reference(self) -> MeasureReference:  # noqa: D102
        return MeasureReference(element_name=self.name)

    @property
    def metric_expr(self) -> str:
        """The `expr` for a metric on this measure. Without one, it's a count of the rows or the column with this name."""
        return self.expr or ("1" if self.agg is AggregationType.COUNT else self.name)
