from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace

from ehat_semantics.model.linkable_element_property import GroupByItemProperty
from ehat_semantics.model.semantics.collection_lookup import Collection, CollectionField, CollectionLookup
from ehat_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.each_group_by import EachGroupBy
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch, LookupMatch, PickedField
from ehat_semantics.sql.field_condition import FieldConditionError, parse_field_condition

from ehat_semantic_interfaces.call_parameter_sets import (
    EachCallParameterSet,
    ExistsCallParameterSet,
    InvalidExistsException,
)
from ehat_semantic_interfaces.parsing.where_filter.exists_template import create_rows_call
from ehat_semantic_interfaces.protocols import DimensionLookup, SemanticModel
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference

logger = logging.getLogger(__name__)


class ExistsResolver:
    """Resolves `EXISTS(order__tags WHERE ...)` to the model and fields that it needs.

    Also resolves `EACH(order__tags.tag_name WHERE ...)` in a group-by and the `lookups` of a dimension, which use the same rows.
    """

    def __init__(self, collection_lookup: CollectionLookup) -> None:  # noqa: D107
        self._collection_lookup = collection_lookup

    def resolve(self, call: ExistsCallParameterSet, entity: AnnotatedSpec) -> ExistsMatch:
        """Resolve the call, given the group-by item of the entity that it starts with."""
        collection = self._find_collection("EXISTS", call, self._collection_lookup.get_collections(entity))
        return self._create_match(call.text, "EXISTS", call, self._create_row_entity(entity), collection)

    def resolve_lookup(self, lookup: DimensionLookup, semantic_model: SemanticModel) -> LookupMatch:
        """Resolve a lookup for the rows of a semantic model, which only have the entities in the definition."""
        keyword, path = ("`exists`", lookup.exists) if lookup.exists is not None else ("`rows`", lookup.rows)
        order_keyword, order_field_name = (
            ("`max_by`", lookup.max_by) if lookup.max_by is not None else ("`min_by`", lookup.min_by)
        )
        setting_is_used = tuple(
            value is not None for value in (lookup.exists, lookup.rows, lookup.field, lookup.max_by, lookup.min_by)
        )
        if path is None or setting_is_used not in (
            (True, False, False, False, False),
            (False, True, True, True, False),
            (False, True, True, False, True),
        ):
            raise InvalidExistsException(
                "Write `exists` to know if there is a row, such as {name: has_gift, exists: order__tags}, or `rows`, `field` "
                "and one of `max_by` and `min_by` for a field of one row, such as {name: latest_status, rows: "
                "order__shipments, field: status, max_by: shipped_at}. Both can have a `where`."
            )

        where_text = "`where`"
        call = create_rows_call(
            path=path,
            condition=lookup.where,
            path_text=f"{keyword} with `{path}`",
            condition_text=where_text,
            keyword=where_text,
        )
        entity_names = tuple(entity.reference.element_name for entity in semantic_model.entities)
        entity_reference = call.entity.entity_reference
        if len(call.entity.entity_path) > 0 or entity_reference.element_name not in entity_names:
            raise InvalidExistsException(
                f"`{path}` has to start with an entity of semantic model `{semantic_model.name}`: "
                f"{', '.join(f'`{entity_name}`' for entity_name in entity_names)}."
            )
        collections = self._collection_lookup.get_collections_in_models(
            (SemanticModelElementReference.create_from_references(semantic_model.reference, entity_reference),)
        )
        collection = self._find_collection(keyword, call, collections)
        rows = self._create_match(
            where_text, where_text, call, EntitySpec.create_from_reference(entity_reference), collection
        )
        if lookup.field is None or order_field_name is None:
            return LookupMatch(name=lookup.name, rows=rows, picked_field=None)

        if len(collection.key_references) == 0:
            raise InvalidExistsException(
                f"`{path}` can't be used, as semantic model `{collection.model_reference.semantic_model_name}` has no primary "
                f"or unique entity with a column. Add one, so that it's always the same row if several have the same "
                f"`{order_field_name}`."
            )
        picked_field = PickedField(
            value_field=self._find_field("`field`", collection, path, lookup.field),
            order_field=self._find_field(order_keyword, collection, path, order_field_name),
            descending=lookup.max_by is not None,
            key_references=collection.key_references,
        )
        fields = dict.fromkeys((*rows.fields, picked_field.order_field, picked_field.value_field))
        return LookupMatch(name=lookup.name, rows=replace(rows, fields=tuple(fields)), picked_field=picked_field)

    def _find_field(self, written: str, collection: Collection, path: str, field_name: str) -> CollectionField:
        """Return the only field with this name."""
        fields = self._find_fields(written, collection, (field_name,))
        if len(fields) == 0:
            raise InvalidExistsException(
                f"In {written}: `{field_name}` isn't a field of `{path}`. The fields are: "
                f"{', '.join(collection.field_names)}."
            )
        return fields[0]

    def resolve_each(self, call: EachCallParameterSet, column_name: str, entity: AnnotatedSpec) -> EachGroupBy:
        """Resolve the call, given the column for it and the group-by item of the entity that it starts with."""
        collection = self._find_each_collection(call, entity)
        field = self._find_each_field(call, collection)
        row_entity = self._create_row_entity(entity)
        # e.g. for a metric of the orders, `order__customer` is the same as `customer`, so both are about the same visits.
        if GroupByItemProperty.LOCAL in entity.property_set and GroupByItemProperty.JOINED not in entity.property_set:
            row_entity = EntitySpec.create_from_reference(row_entity.reference)
        rows = self._create_match(call.text, "EACH", call.rows, row_entity, collection)
        return EachGroupBy(
            specs=(DimensionSpec(element_name=column_name, entity_links=()),),
            field_names=(field.name,),
            rows=replace(rows, fields=tuple(dict.fromkeys((field, *rows.fields)))),
        )

    def _find_each_collection(self, call: EachCallParameterSet, entity: AnnotatedSpec) -> Collection:
        return self._find_collection("EACH", call.rows, self._collection_lookup.get_collections(entity))

    def _find_each_field(
        self, call: EachCallParameterSet, collection: Collection, allow_date: bool = False
    ) -> CollectionField:
        """Return the field that has the groups."""
        fields = self._find_fields(call.text, collection, (call.field_name,))
        if len(fields) == 0 or (self._collection_lookup.is_date(fields[0]) and not allow_date):
            problem = (
                f"`{call.rows.path}` has no `{call.field_name}`."
                if len(fields) == 0
                else "EACH can't group by a date yet."
            )
            names = ", ".join(field.name for field in self._collection_lookup.get_each_fields(collection))
            raise InvalidExistsException(f"{problem} The fields for EACH({call.rows.path}. ...) are: {names}.")
        return fields[0]

    def has_one_row(self, call: EachCallParameterSet, entity: AnnotatedSpec) -> bool:
        """See `CollectionLookup.has_one_row`."""
        return self._collection_lookup.has_one_row(self._find_each_collection(call, entity), entity)

    def get_normal_name(self, call: EachCallParameterSet, entity: AnnotatedSpec) -> str:
        """Return the name of the field in a group-by without `EACH`, e.g. `tag__tag_name`."""
        collection = self._find_each_collection(call, entity)
        field = self._find_each_field(call, collection, allow_date=True)
        return self._collection_lookup.get_group_by_name(collection, field)

    @staticmethod
    def _create_row_entity(entity: AnnotatedSpec) -> EntitySpec:
        return EntitySpec(
            element_name=entity.element_name,
            entity_links=tuple(EntityReference(name) for name in entity.entity_link_names),
        )

    @staticmethod
    def _find_collection(keyword: str, call: ExistsCallParameterSet, collections: Sequence[Collection]) -> Collection:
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
                    f"{keyword} can be used with {names}."
                    if names
                    else f"`{call.entity.entity_reference.element_name}` has nothing for {keyword}."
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
                f"{keyword} can't be used with `{path}`, as semantic model "
                f"`{collection.model_reference.semantic_model_name}` {collection.unsupported_reason}."
            )
        return collection

    @staticmethod
    def _find_fields(written: str, collection: Collection, field_names: Sequence[str]) -> Sequence[CollectionField]:
        """Return the fields with these names. `written` is the call in the query, for the message."""
        fields: list[CollectionField] = []
        for field_name in field_names:
            matching_fields = tuple(field for field in collection.fields if field.name == field_name)
            if len(matching_fields) > 1:
                model_names = " and ".join(
                    f"`{field.model_reference.semantic_model_name}`" for field in matching_fields
                )
                raise InvalidExistsException(
                    f"In {written}: `{field_name}` isn't clear, as it's defined in {model_names}."
                )
            fields.extend(matching_fields)
        return fields

    def _create_match(
        self, written: str, keyword: str, call: ExistsCallParameterSet, row_entity: EntitySpec, collection: Collection
    ) -> ExistsMatch:
        condition_sql = None
        fields: Sequence[CollectionField] = ()
        if call.condition is not None:
            try:
                condition = parse_field_condition(call.condition, collection.field_names)
            except FieldConditionError as e:
                raise InvalidExistsException(
                    f"In {written}: {e}\n"
                    f"The fields of `{call.path}` are: {', '.join(collection.field_names)}.\n"
                    f"Conditions on anything else go outside of {keyword}."
                ) from e
            condition_sql = condition.sql
            fields = self._find_fields(written, collection, condition.field_names)

        return ExistsMatch(
            row_entity=row_entity,
            model_reference=collection.model_reference,
            entity_reference=collection.entity_reference,
            fields=tuple(fields),
            condition_sql=condition_sql,
        )
