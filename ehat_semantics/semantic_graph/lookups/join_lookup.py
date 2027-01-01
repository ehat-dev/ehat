from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Mapping

from ehat_semantics.semantic_graph.lookups.manifest_object_lookup import ManifestObjectLookup
from ehat_semantics.semantic_graph.model_id import SemanticModelId
from ehat_semantics.toolkit.collections.ordered_set import MutableOrderedSet, OrderedSet
from ehat_semantics.toolkit.dataclass_helpers import fast_frozen_dataclass
from typing_extensions import override

from ehat_semantic_interfaces.entity_joins import is_valid_entity_join

logger = logging.getLogger(__name__)


@fast_frozen_dataclass()
class JoinModelOnRightDescriptor:
    """How to join one semantic model onto another, using a specific entity."""

    # The name of the entity in the left model, which is also the name used in queries.
    entity_name: str
    # The name of the entity in the right model.
    right_entity_name: str


class SemanticModelJoinLookup:
    """Lookup for valid joins between semantic models.

    * This is a simplified / refactored version of the `SemanticModelJoinEvaluator` with no significant logic changes.
    * Migrating `SemanticModelJoinEvaluator` to this one will be done after the semantic graph is fully in place to
      ensure that we have a reference path to compare results in case of differences during rollout.
    """

    @override
    def __init__(self, manifest_object_lookup: ManifestObjectLookup) -> None:
        self._model_id_to_lookup = manifest_object_lookup.model_id_to_lookup
        self._entity_name_to_model_lookups = manifest_object_lookup.entity_name_to_model_lookups
        self._entity_name_to_model_ids = manifest_object_lookup.entity_name_to_model_ids

    def get_join_model_on_right_descriptors(
        self, left_model_id: SemanticModelId
    ) -> Mapping[SemanticModelId, OrderedSet[JoinModelOnRightDescriptor]]:
        """Return descriptors for semantic models that can be joined to `left_model_id`.

        The returned dict maps the ID of the semantic model on the right to the entities in the corresponding model
        that can be used as a join key.
        """
        right_model_id_to_join_descriptors: dict[
            SemanticModelId, MutableOrderedSet[JoinModelOnRightDescriptor]
        ] = defaultdict(MutableOrderedSet)
        left_model = self._model_id_to_lookup[left_model_id].semantic_model
        for left_entity in left_model.entities:
            for right_model_id in self._entity_name_to_model_ids.get(left_entity.name, ()):
                right_model = self._model_id_to_lookup[right_model_id].semantic_model
                for right_entity in right_model.entities:
                    if right_entity.reference.element_name == left_entity.name and is_valid_entity_join(
                        left_model=left_model,
                        left_entity=left_entity,
                        right_model=right_model,
                        right_entity=right_entity,
                    ):
                        right_model_id_to_join_descriptors[right_model_id].add(
                            JoinModelOnRightDescriptor(
                                entity_name=left_entity.reference.element_name,
                                right_entity_name=left_entity.name,
                            )
                        )
        return right_model_id_to_join_descriptors
