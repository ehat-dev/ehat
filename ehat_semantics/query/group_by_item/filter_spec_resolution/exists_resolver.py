from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Optional

from ehat_semantics.model.semantics.collection_lookup import Collection, CollectionField, CollectionLookup
from ehat_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.each_group_by import EachGroupBy
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch
from ehat_semantics.sql.field_condition import FieldConditionError, parse_field_condition

from ehat_semantic_interfaces.call_parameter_sets import (
    EachCallParameterSet,
    ExistsCallParameterSet,
    InvalidExistsException,
)
from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.protocols import SemanticModel
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference

logger = logging.getLogger(__name__)

# e.g. `EXISTS (SELECT 1 FROM order__tags WHERE` -> `order__tags`. Not for a name with a schema.
_EXISTS_WITH_SELECT = re.compile(r"\bEXISTS\s*\(\s*SELECT\b.*?\bFROM\s+(\w+)\b(?!\s*\.)", re.IGNORECASE | re.DOTALL)

# e.g. `EACH(order__tags.tag_name) = 'gift'` -> `order__tags`, `tag_name`.
_EACH_IN_FILTER = re.compile(r"\bEACH\s*\(\s*(\w+)\s*\.\s*(\w+)", re.IGNORECASE)


class ExistsResolver:
    """Resolves `EXISTS(order__tags WHERE ...)` to the model and fields that it needs.

    Also resolves `EACH(order__tags.tag_name WHERE ...)` in a group-by, which uses the same rows.
    """

    def __init__(self, collection_lookup: CollectionLookup) -> None:  # noqa: D107
        self._collection_lookup = collection_lookup

    def check_sql(self, where_sql_template: str) -> None:
        """Raise an `InvalidExistsException` if the name of a collection is used in a way that only looks valid."""
        for match in _EXISTS_WITH_SELECT.finditer(where_sql_template):
            path = match[1].lower()
            self._check_not_one_row("EXISTS", path)
            if self._collection_lookup.has_path(path):
                raise InvalidExistsException(f"Write EXISTS({path} WHERE ...), without SELECT.")
        for match in _EACH_IN_FILTER.finditer(where_sql_template):
            path, field_name = match[1].lower(), match[2].lower()
            self._check_not_one_row("EACH", path, field_name)
            # e.g. `order__customer__reviews` -> `customer__reviews`
            if self._collection_lookup.has_path(DUNDER.join(path.split(DUNDER)[-2:])):
                raise InvalidExistsException(
                    f"EACH is for a group-by. In a filter, write EXISTS({path} WHERE {field_name} = ...)."
                )

    def _check_not_one_row(
        self, keyword: str, path: str, field_name: Optional[str] = None, in_group_by: bool = False
    ) -> None:
        """Raise an `InvalidExistsException` if this is the name of a row in `pick_one`, e.g. `order__latest_shipment`."""
        entity_path, _, row_name = path.rpartition(DUNDER)
        for picked_model in self._collection_lookup.get_picked_models(entity_path.rpartition(DUNDER)[2]):
            if picked_model.pick_reference.element_name != row_name:
                continue
            field_names = tuple(dimension.name for dimension in picked_model.semantic_model.dimensions)
            name = DUNDER.join((path, field_name if field_name in field_names else field_names[0]))
            example = f"`{name}`" if in_group_by else f"{{{{ Dimension('{name}') }}}}"
            raise InvalidExistsException(
                f"`{path}` is one row, so its fields can be used in a query without {keyword}, such as {example}."
            )

    def resolve(self, call: ExistsCallParameterSet, entity: AnnotatedSpec) -> ExistsMatch:
        """Resolve the call, given the group-by item of the entity that it starts with."""
        self._check_not_one_row("EXISTS", call.path)
        collection = self._find_collection("EXISTS", call, self._collection_lookup.get_collections(entity))
        return self._create_match(call.text, "EXISTS", call, self._create_row_entity(entity), collection)

    def resolve_in_model(self, call: ExistsCallParameterSet, semantic_model: SemanticModel) -> ExistsMatch:
        """Resolve the call for the rows of a semantic model, which only have the entities in the definition."""
        entity_names = tuple(entity.reference.element_name for entity in semantic_model.entities)
        entity_reference = call.entity.entity_reference
        if len(call.entity.entity_path) > 0 or entity_reference.element_name not in entity_names:
            raise InvalidExistsException(
                f"EXISTS({call.path}) has to start with an entity of semantic model `{semantic_model.name}`: "
                f"{', '.join(f'`{entity_name}`' for entity_name in entity_names)}."
            )
        self._check_not_one_row("EXISTS", call.path)
        collections = self._collection_lookup.get_collections_in_models(
            (SemanticModelElementReference.create_from_references(semantic_model.reference, entity_reference),)
        )
        return self._create_match(
            call.text,
            "EXISTS",
            call,
            EntitySpec.create_from_reference(entity_reference),
            self._find_collection("EXISTS", call, collections),
        )

    def resolve_each(self, call: EachCallParameterSet, entity: AnnotatedSpec) -> EachGroupBy:
        """Resolve the call, given the group-by item of the entity that it starts with."""
        collection = self._find_each_collection(call, entity)
        field = self._find_each_field(call, collection)
        rows = self._create_match(call.text, "EACH", call.rows, self._create_row_entity(entity), collection)
        return EachGroupBy(
            spec=DimensionSpec(element_name=call.column_name, entity_links=()),
            field_name=field.name,
            rows=replace(rows, fields=tuple(dict.fromkeys((field, *rows.fields)))),
        )

    def _find_each_collection(self, call: EachCallParameterSet, entity: AnnotatedSpec) -> Collection:
        self._check_not_one_row("EACH", call.rows.path, call.field_name, in_group_by=True)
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
            names = ", ".join(self._collection_lookup.get_each_field_names(collection))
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
