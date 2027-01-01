from __future__ import annotations

import logging
from collections.abc import Sequence

from ehat_semantics.model.semantics.collection_lookup import Collection, CollectionField, CollectionLookup
from ehat_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch, MaxByMatch
from ehat_semantics.sql.field_condition import FieldConditionError, parse_field_condition

from ehat_semantic_interfaces.call_parameter_sets import ExistsCallParameterSet, InvalidExistsException
from ehat_semantic_interfaces.protocols import SemanticModel
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference

logger = logging.getLogger(__name__)


class ExistsResolver:
    """Resolves `EXISTS(order__tags WHERE ...)`, `MAX_BY` and `MIN_BY` to the model and fields that they need."""

    def __init__(self, collection_lookup: CollectionLookup) -> None:  # noqa: D107
        self._collection_lookup = collection_lookup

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
                f"{call.function_name}({call.path}) has to start with an entity of semantic model `{semantic_model.name}`: "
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
                    f"{call.function_name} can be used with {names}."
                    if names
                    else f"`{row_entity.element_name}` has nothing for {call.function_name}."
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
                f"{call.function_name} can't be used with `{path}`, as semantic model "
                f"`{collection.model_reference.semantic_model_name}` {collection.unsupported_reason}."
            )

        condition_sql = None
        field_names: list[str] = []
        if call.condition is not None:
            try:
                condition = parse_field_condition(call.condition, collection.field_names)
            except FieldConditionError as e:
                raise InvalidExistsException(
                    f"In {call.sql}: {e}\n"
                    f"The fields of `{path}` are: {', '.join(collection.field_names)}.\n"
                    f"Conditions on anything else go outside of {call.function_name}."
                ) from e
            condition_sql = condition.sql
            field_names.extend(condition.field_names)

        fields = tuple(ExistsResolver._find_field(call, collection, field_name) for field_name in field_names)
        max_by_call = call.as_max_by_call
        if max_by_call is None:
            return ExistsMatch(
                row_entity=row_entity,
                model_reference=collection.model_reference,
                entity_reference=collection.entity_reference,
                fields=fields,
                condition_sql=condition_sql,
            )

        if len(collection.key_references) == 0:
            raise InvalidExistsException(
                f"{call.function_name} can't be used with `{path}`, as semantic model "
                f"`{collection.model_reference.semantic_model_name}` has no primary or unique entity with a column. It's "
                f"needed to always use the same row if several have the same `{max_by_call.order_field_name}`."
            )
        value_field = ExistsResolver._find_field(call, collection, max_by_call.field_name)
        order_field = ExistsResolver._find_field(call, collection, max_by_call.order_field_name)
        return MaxByMatch(
            row_entity=row_entity,
            model_reference=collection.model_reference,
            entity_reference=collection.entity_reference,
            fields=tuple(dict.fromkeys((*fields, order_field, value_field))),
            condition_sql=condition_sql,
            value_field=value_field,
            order_field=order_field,
            key_references=collection.key_references,
            descending=max_by_call.descending,
        )

    @staticmethod
    def _find_field(call: ExistsCallParameterSet, collection: Collection, field_name: str) -> CollectionField:
        matching_fields = tuple(field for field in collection.fields if field.name == field_name)
        if len(matching_fields) == 0:
            raise InvalidExistsException(
                f"In {call.sql}: `{field_name}` isn't a field of `{call.path}`. The fields are: "
                f"{', '.join(collection.field_names)}."
            )
        if len(matching_fields) > 1:
            model_names = " and ".join(f"`{field.model_reference.semantic_model_name}`" for field in matching_fields)
            raise InvalidExistsException(
                f"In {call.sql}: `{field_name}` isn't clear, as it's defined in {model_names}."
            )
        return matching_fields[0]
