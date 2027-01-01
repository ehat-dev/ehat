from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Sequence, Tuple

from ehat_semantics.model.semantics.picked_model import PickedModel
from ehat_semantics.model.semantics.semantic_model_helper import SemanticModelHelper
from ehat_semantics.naming.linkable_spec_name import StructuredLinkableSpecName
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat

from ehat_semantic_interfaces.protocols import Dimension, SemanticModel
from ehat_semantic_interfaces.references import DimensionReference, EntityReference
from ehat_semantic_interfaces.type_enums import DimensionType


@dataclass(frozen=True)
class DimensionInvariant:
    """For a given manifest, all defined dimensions with the same name should have these same properties."""

    dimension_type: DimensionType
    is_partition: bool


class DimensionLookup:
    """Looks up properties related to dimensions."""

    def __init__(  # noqa: D107
        self, semantic_models: Sequence[SemanticModel], picked_models: Sequence[PickedModel] = ()
    ) -> None:
        self._reference_to_picked_model = {
            picked_model.semantic_model.reference: picked_model for picked_model in picked_models
        }
        self._dimension_reference_to_invariant: Dict[DimensionReference, DimensionInvariant] = {}
        self.dimensions_by_dunder_name: Dict[str, Dimension] = {}
        for semantic_model in semantic_models:
            for dimension in semantic_model.dimensions:
                invariant = DimensionInvariant(
                    dimension_type=dimension.type,
                    is_partition=dimension.is_partition,
                )
                dimension_reference = dimension.reference
                existing_invariant = self._dimension_reference_to_invariant.get(dimension_reference)
                if existing_invariant is not None and existing_invariant != invariant:
                    raise ValueError(
                        LazyFormat(
                            "Dimensions with the same name have been defined with conflicting values that "
                            "should have been the same in a given semantic manifest. This should have been caught "
                            "during validation.",
                            dimension_reference=dimension_reference,
                            existing_invariant=existing_invariant,
                            conflicting_invariant=invariant,
                            semantic_model_reference=semantic_model.reference,
                        )
                    )

                self._dimension_reference_to_invariant[dimension_reference] = invariant
                structured_name = StructuredLinkableSpecName(
                    entity_link_names=tuple(link.element_name for link in self.get_entity_links(semantic_model)),
                    element_name=dimension.name,
                )
                self.dimensions_by_dunder_name[structured_name.dunder_name] = dimension

    def get_entity_links(self, semantic_model: SemanticModel) -> Tuple[EntityReference, ...]:
        """Return the entities in the name of the dimensions. e.g. `order`, or `order` and `latest_shipment`."""
        picked_model = self._reference_to_picked_model.get(semantic_model.reference)
        if picked_model is not None:
            return (picked_model.joined_entity, picked_model.pick_reference)
        return (SemanticModelHelper.resolved_primary_entity(semantic_model),)

    def get_invariant(self, dimension_reference: DimensionReference) -> DimensionInvariant:
        """Get invariants for the given dimension in the semantic manifest."""
        # dimension_reference might be a TimeDimensionReference, so change types.
        dimension_reference = DimensionReference(element_name=dimension_reference.element_name)
        invariant = self._dimension_reference_to_invariant[dimension_reference]
        if invariant is None:
            raise ValueError(
                LazyFormat(
                    "Unknown dimension reference",
                    dimension_reference=dimension_reference,
                    known_dimension_references=list(self._dimension_reference_to_invariant.keys()),
                )
            )

        return invariant
