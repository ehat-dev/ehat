from __future__ import annotations

from abc import ABC

from ehat_semantics.dag.ehat_dag import DisplayedProperty
from ehat_semantics.toolkit.ehat_type_aliases import AnyLengthTuple


class HasDisplayedProperty(ABC):
    """Mixin for classes that have properties that should be displayed in visualizations."""

    @property
    def displayed_properties(self) -> AnyLengthTuple[DisplayedProperty]:
        """Return the properties that should be displayed in visualization."""
        return ()


class EhatGraphElement(HasDisplayedProperty, ABC):
    """An element in a graph (e.g. node)."""

    pass
