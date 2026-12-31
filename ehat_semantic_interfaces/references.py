from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from ehat_semantic_interfaces.dataclass_serialization import SerializableDataclass


@dataclass(frozen=True, order=True)
class ElementReference(SerializableDataclass):
    """Used when we need to refer to a dimension, measure, entity, but other attributes are unknown."""

    element_name: str


@dataclass(frozen=True, order=True)
class LinkableElementReference(ElementReference):
    """Used when we need to refer to a dimension or entity, but other attributes are unknown."""

    pass


@dataclass(frozen=True, order=True)
class MeasureReference(ElementReference):
    """Used when we need to refer to a measure.

    This is separate from LinkableElementReference because measures aren't linkable.
    """

    pass


@dataclass(frozen=True, order=True)
class DimensionReference(LinkableElementReference):  # noqa: D101
    pass

    @property
    def time_dimension_reference(self) -> TimeDimensionReference:  # noqa: D102
        return TimeDimensionReference(element_name=self.element_name)


@dataclass(frozen=True, order=True)
class EntityReference(LinkableElementReference):  # noqa: D101
    pass


@dataclass(frozen=True, order=True)
class TimeDimensionReference(DimensionReference):  # noqa: D101
    pass

    @property
    def dimension_reference(self) -> DimensionReference:  # noqa: D102
        return DimensionReference(element_name=self.element_name)


@dataclass(frozen=True)
class MetricReference(ElementReference):
    """Refers to a metric, and to the time dimension that a query uses for it.

    `revenue` by `shipped_at` and `revenue` by `ordered_at` are different metrics in a query, so the time dimension is
    a part of the reference.
    """

    # The name of the time dimension to use as `metric_time`. If not set, it's the metric's `agg_time_dimension`.
    time_dimension: Optional[str] = None

    def input_reference(self, input_metric_name: str) -> MetricReference:
        """Refer to an input of this metric. An input uses the same time dimension as the metric that it's for."""
        return MetricReference(element_name=input_metric_name, time_dimension=self.time_dimension)

    @property
    def _ordering_key(self) -> Tuple[str, bool, str]:
        """Allows for a missing time dimension, which sorts first. `None` and strings can't be compared."""
        return (self.element_name, self.time_dimension is not None, self.time_dimension or "")

    # The parent class defines all four of these, but those only compare the name.
    def __lt__(self, other: MetricReference) -> bool:  # type: ignore[override]  # noqa: D105
        if other.__class__ is not self.__class__:
            return NotImplemented
        return self._ordering_key < other._ordering_key

    def __le__(self, other: MetricReference) -> bool:  # type: ignore[override]  # noqa: D105
        if other.__class__ is not self.__class__:
            return NotImplemented
        return self._ordering_key <= other._ordering_key

    def __gt__(self, other: MetricReference) -> bool:  # type: ignore[override]  # noqa: D105
        if other.__class__ is not self.__class__:
            return NotImplemented
        return self._ordering_key > other._ordering_key

    def __ge__(self, other: MetricReference) -> bool:  # type: ignore[override]  # noqa: D105
        if other.__class__ is not self.__class__:
            return NotImplemented
        return self._ordering_key >= other._ordering_key

    def __repr__(self) -> str:
        """Leave out the time dimension if it's not set."""
        time_dimension = f", time_dimension={self.time_dimension!r}" if self.time_dimension is not None else ""
        return f"{self.__class__.__name__}(element_name={self.element_name!r}{time_dimension})"


@dataclass(frozen=True)
class GroupByMetricReference(LinkableElementReference):
    """Represents a group by metric.

    Different from MetricReference because it inherits linkable element attributes.
    """

    pass


@dataclass(frozen=True, order=True)
class ModelReference(SerializableDataclass):
    """A reference to something in the model.

    For example, a measure instance could have a defined_from field that has a model reference to the measure / data
    source that it is supposed to reference. Added for exploratory purposes, so whether this is needed is TBD.
    """

    pass


@dataclass(frozen=True, order=True)
class SemanticModelReference(ModelReference):
    """A reference to a semantic model definition in the model."""

    semantic_model_name: str


@dataclass(frozen=True, order=True)
class SemanticModelElementReference(ModelReference):
    """A reference to an element definition in a semantic model definition in the model.

    TODO: Fields should be *Reference objects.
    """

    semantic_model_name: str
    element_name: str

    @staticmethod
    def create_from_references(  # noqa: D102
        semantic_model_reference: SemanticModelReference, element_reference: ElementReference
    ) -> SemanticModelElementReference:
        return SemanticModelElementReference(
            semantic_model_name=semantic_model_reference.semantic_model_name,
            element_name=element_reference.element_name,
        )

    @property
    def semantic_model_reference(self) -> SemanticModelReference:  # noqa: D102
        return SemanticModelReference(self.semantic_model_name)

    def is_from(self, ref: SemanticModelReference) -> bool:
        """Returns true if this reference is from the same semantic model as the supplied reference."""
        return self.semantic_model_name == ref.semantic_model_name


@dataclass(frozen=True, order=True)
class MetricModelReference(ModelReference):
    """A reference to a metric definition in the model."""

    metric_name: str
