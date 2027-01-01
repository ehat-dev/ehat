from __future__ import annotations

import logging
import re
from collections.abc import Sequence

from ehat_semantics.model.semantics.collection_lookup import Collection, CollectionField, CollectionLookup
from ehat_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch
from ehat_semantics.sql.field_condition import FieldConditionError, parse_field_condition

from ehat_semantic_interfaces.call_parameter_sets import ExistsCallParameterSet, InvalidExistsException
from ehat_semantic_interfaces.protocols import SemanticModel
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference

logger = logging.getLogger(__name__)

# e.g. `EXISTS (SELECT 1 FROM order__tags WHERE` -> `order__tags`. Not for a name with a schema.
_EXISTS_WITH_SELECT = re.compile(r"\bEXISTS\s*\(\s*SELECT\b.*?\bFROM\s+(\w+)\b(?!\s*\.)", re.IGNORECASE | re.DOTALL)


class ExistsResolver:
    """Resolves `EXISTS(order__tags WHERE ...)` to the model and fields that it needs."""

    def __init__(self, collection_lookup: CollectionLookup) -> None:  # noqa: D107
        self._collection_lookup = collection_lookup

    def check_sql(self, where_sql_template: str) -> None:
        """Raise an `InvalidExistsException` if the name of a collection is used like a table of the warehouse."""
        for match in _EXISTS_WITH_SELECT.finditer(where_sql_template):
            path = match[1].lower()
            if self._collection_lookup.has_path(path):
                raise InvalidExistsException(f"Write EXISTS({path} WHERE ...), without SELECT.")

    def resolve(self, call: ExistsCallParameterSet, entity: AnnotatedSpec) -> ExistsMatch:
        """Resolve the call, given the group-by item of the entity that it starts with."""
        return self._resolve(
            call,
            collections=self._collection_lookup.get_collections(entity),
            row_entity=EntitySpec(
                element_name=entity.element_name,
                entity_links=tuple(EntityReference(name) for name in entity.entity_link_names),
            ),
        )

    def resolve_in_model(self, call: ExistsCallParameterSet, semantic_model: SemanticModel) -> ExistsMatch:
        """Resolve the call for the rows of a semantic model, which only have the entities in the definition."""
        entity_names = tuple(entity.reference.element_name for entity in semantic_model.entities)
        entity_reference = call.entity.entity_reference
        if len(call.entity.entity_path) > 0 or entity_reference.element_name not in entity_names:
            raise InvalidExistsException(
                f"EXISTS({call.path}) has to start with an entity of semantic model `{semantic_model.name}`: "
                f"{', '.join(f'`{entity_name}`' for entity_name in entity_names)}."
            )
        return self._resolve(
            call,
            collections=self._collection_lookup.get_collections_in_models(
                (SemanticModelElementReference.create_from_references(semantic_model.reference, entity_reference),)
            ),
            row_entity=EntitySpec.create_from_reference(entity_reference),
        )

    @staticmethod
    def _resolve(
        call: ExistsCallParameterSet, collections: Sequence[Collection], row_entity: EntitySpec
    ) -> ExistsMatch:
        path = call.path
        matching_collections = tuple(
            collection for collection in collections if collection.name == call.collection_name
        )
        if len(matching_collections) == 0:
            entity_path = path.removesuffix(call.collection_name)
            names = ", ".join(dict.fromkeys(f"`{entity_path}{collection.name}`" for collection in collections))
            raise InvalidExistsException(
                f"There is no `{path}`. "
                + (
                    f"EXISTS can be used with {names}."
                    if names
                    else f"`{row_entity.element_name}` has nothing for EXISTS."
                )
            )
        if len(matching_collections) > 1:
            links = " and ".join(
                f"`{collection.entity_reference.element_name}` in `{collection.model_reference.semantic_model_name}`"
                for collection in matching_collections
            )
            raise InvalidExistsException(
                f"`{path}` isn't clear, as it's the name for {links}. Give the entities a different `related_name`."
            )
        (collection,) = matching_collections
        if collection.unsupported_reason is not None:
            raise InvalidExistsException(
                f"EXISTS can't be used with `{path}`, as semantic model "
                f"`{collection.model_reference.semantic_model_name}` {collection.unsupported_reason}."
            )

        condition_sql = None
        fields: list[CollectionField] = []
        if call.condition is not None:
            try:
                condition = parse_field_condition(call.condition, collection.field_names)
            except FieldConditionError as e:
                raise InvalidExistsException(
                    f"In EXISTS({path} WHERE {call.condition}): {e}\n"
                    f"The fields of `{path}` are: {', '.join(collection.field_names)}.\n"
                    "Conditions on anything else go outside of EXISTS."
                ) from e
            condition_sql = condition.sql
            for field_name in condition.field_names:
                matching_fields = tuple(field for field in collection.fields if field.name == field_name)
                if len(matching_fields) > 1:
                    model_names = " and ".join(
                        f"`{field.model_reference.semantic_model_name}`" for field in matching_fields
                    )
                    raise InvalidExistsException(
                        f"In EXISTS({path} WHERE {call.condition}): `{field_name}` isn't clear, as it's defined in "
                        f"{model_names}."
                    )
                fields.extend(matching_fields)

        return ExistsMatch(
            row_entity=row_entity,
            model_reference=collection.model_reference,
            entity_reference=collection.entity_reference,
            fields=tuple(fields),
            condition_sql=condition_sql,
        )
