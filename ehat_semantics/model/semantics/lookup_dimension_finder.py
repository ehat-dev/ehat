from __future__ import annotations

import itertools
import logging
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Optional, Tuple

import sqlglot
from ehat_semantics.errors.error_classes import SemanticManifestConfigurationError
from ehat_semantics.model.semantics.collection_lookup import CollectionLookup
from ehat_semantics.query.group_by_item.filter_spec_resolution.exists_resolver import ExistsResolver
from ehat_semantics.specs.where_filter.exists_match import LookupMatch
from ehat_semantics.sql.reserved_words import RESERVED_WORDS_AND_USER
from sqlglot.errors import SqlglotError
from sqlglot.tokens import Token, TokenType

from ehat_semantic_interfaces.call_parameter_sets import InvalidExistsException
from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.protocols import Dimension, Metric, SemanticManifest, SemanticModel
from ehat_semantic_interfaces.references import SemanticModelElementReference, SemanticModelReference
from ehat_semantic_interfaces.type_enums import DimensionType
from ehat_semantic_interfaces.validations.unique_valid_name import UniqueAndValidNameRule

logger = logging.getLogger(__name__)

# SQL with only these has the same value for each row, and can't be NULL if each `CASE` has an `ELSE`.
_CONSTANT_TOKEN_TYPES = frozenset(
    (
        *(TokenType.TRUE, TokenType.FALSE, TokenType.STRING, TokenType.NUMBER),
        # For numbers such as `-1` and `.5`, and for `1 - CASE ... END`.
        *(TokenType.DASH, TokenType.DOT),
        *(TokenType.AND, TokenType.OR, TokenType.NOT, TokenType.L_PAREN, TokenType.R_PAREN),
        *(TokenType.CASE, TokenType.WHEN, TokenType.THEN, TokenType.ELSE, TokenType.END),
        *(TokenType.EQ, TokenType.NEQ, TokenType.LT, TokenType.LTE, TokenType.GT, TokenType.GTE),
    )
)


def _tokenize(sql: str) -> Optional[Sequence[Token]]:
    """Return `None` for SQL that can't be read, e.g. if it's only valid in one warehouse."""
    try:
        return sqlglot.Tokenizer().tokenize(sql)
    except SqlglotError:
        return None


def _uses_name(sql: str, name: str) -> bool:
    """Whether the SQL has the name outside of a text or a comment. If that's not clear, this is true."""
    tokens = _tokenize(sql)
    if tokens is None:
        return name in sql.lower()
    return any(token.token_type is not TokenType.STRING and token.text.lower() == name for token in tokens)


@dataclass(frozen=True)
class LookupDimension:
    """A dimension with `lookups`, which are values from the related rows of other models.

    The `expr` is SQL for the warehouse, and it isn't changed. A query has a column for each lookup, with its name.
    """

    sql_expr: str
    lookups: Tuple[LookupMatch, ...]

    @cached_property
    def lookup_names(self) -> Tuple[str, ...]:  # noqa: D102
        return tuple(lookup.name for lookup in self.lookups)

    @cached_property
    def sql_expr_without_row(self) -> Optional[str]:
        """The value if a join finds no row, e.g. for an item without an order. Each `exists` is false then.

        If the `expr` depends on nothing else, its value is never NULL for a row that exists:

            `CASE WHEN has_tags THEN 'tags' ELSE 'none' END` -> `CASE WHEN FALSE THEN 'tags' ELSE 'none' END`

        Otherwise, this is `None`, as the dimension is NULL without a row, like others. e.g. with `ELSE status`, or with a
        field of the latest shipment.
        """
        tokens = _tokenize(self.sql_expr)
        if tokens is None:
            return None
        exists_names = {lookup.name for lookup in self.lookups if lookup.picked_field is None}
        token_types: list[TokenType] = []
        sql_parts: list[str] = []
        sql_part_start = 0
        for token in tokens:
            if token.token_type is not TokenType.STRING and token.text.lower() in exists_names:
                sql_parts.extend((self.sql_expr[sql_part_start : token.start], "FALSE"))
                sql_part_start = token.end + 1
            else:
                token_types.append(token.token_type)
        if not _CONSTANT_TOKEN_TYPES.issuperset(token_types):
            return None
        # With another `END`, it's a column. e.g. `has_tags OR end < 3`
        case_count, else_count, end_count = map(token_types.count, (TokenType.CASE, TokenType.ELSE, TokenType.END))
        if not case_count == else_count == end_count:
            return None
        return "".join((*sql_parts, self.sql_expr[sql_part_start:]))


@dataclass(frozen=True)
class _Element:
    """Something that the SELECT for a semantic model reads from the table."""

    # For messages, e.g. "Entity `customer` in semantic model `orders`".
    description: str
    # The names in the SELECT and in the table.
    names: Tuple[str, ...]
    sql_expr: Optional[str]
    lookup_names: Tuple[str, ...] = ()


class LookupDimensionFinder:
    """Finds the dimensions that are defined with `lookups`, and checks them.

    Raises a `SemanticManifestConfigurationError` if the semantic manifest has a lookup that can't be used.
    """

    def __init__(self, semantic_manifest: SemanticManifest, collection_lookup: CollectionLookup) -> None:  # noqa: D107
        self._exists_resolver = ExistsResolver(collection_lookup)
        self._collection_paths = frozenset(collection_lookup.path_to_collections)
        self._model_name_to_metrics: dict[str, list[Metric]] = defaultdict(list)
        for metric in semantic_manifest.metrics:
            if metric.type_params.metric_aggregation_params is not None:
                model_name = metric.type_params.metric_aggregation_params.semantic_model
                self._model_name_to_metrics[model_name].append(metric)
        self._reference_to_dimension: dict[SemanticModelElementReference, LookupDimension] = {}
        for semantic_model in semantic_manifest.semantic_models:
            for element in self._get_elements(semantic_model):
                self._check_has_no_exists(element.description, element.sql_expr)
            for dimension in semantic_model.dimensions:
                if len(dimension.lookups) > 0:
                    self._reference_to_dimension[
                        SemanticModelElementReference.create_from_references(
                            semantic_model.reference, dimension.reference
                        )
                    ] = self._create_dimension(dimension, semantic_model)
            self._check_name_clashes(semantic_model)
        for metric in semantic_manifest.metrics:
            self._check_has_no_exists(f"Metric `{metric.name}`", metric.type_params.expr)
        for reference in self._reference_to_dimension:
            self._check_cycle((reference,))

    def _get_elements(self, semantic_model: SemanticModel) -> Iterable[_Element]:
        in_model = f"in semantic model `{semantic_model.name}`"
        for dimension in semantic_model.dimensions:
            lookup_dimension = self.get(semantic_model.reference, dimension.name)
            yield _Element(
                f"Dimension `{dimension.name}` {in_model}",
                names=(dimension.name,),
                sql_expr=dimension.expr,
                lookup_names=lookup_dimension.lookup_names if lookup_dimension is not None else (),
            )
        for entity in semantic_model.entities:
            entity_name = entity.reference.element_name
            yield _Element(f"Entity `{entity_name}` {in_model}", (entity_name, entity.name), entity.expr)
        for measure in semantic_model.measures:
            yield _Element(f"Measure `{measure.name}` {in_model}", (measure.name,), measure.expr)
        for metric in self._model_name_to_metrics.get(semantic_model.name, ()):
            yield _Element(f"Metric `{metric.name}` {in_model}", (metric.name,), metric.type_params.expr)

    def _check_has_no_exists(self, description: str, expr: Optional[str]) -> None:
        """Raise an error for `EXISTS(order__tags)`, which only works in a filter. Other SQL is for the warehouse."""
        tokens = _tokenize(expr) if expr is not None and "exists" in expr.lower() else None
        if tokens is None:
            return
        for index in range(len(tokens) - 3):
            exists_token, parenthesis_token, name_token, next_token = tokens[index : index + 4]
            path = name_token.text.lower()
            if (
                exists_token.token_type is TokenType.EXISTS
                # A function in a schema, e.g. `utils.exists(tags)`.
                and (index == 0 or tokens[index - 1].token_type is not TokenType.DOT)
                and parenthesis_token.token_type is TokenType.L_PAREN
                and next_token.token_type in (TokenType.R_PAREN, TokenType.WHERE)
                # e.g. `customer__reviews` for `order__customer__reviews`.
                and DUNDER.join(path.split(DUNDER)[-2:]) in self._collection_paths
            ):
                raise SemanticManifestConfigurationError(
                    f"{description} has EXISTS({path} ...) in its `expr`, which is SQL for the warehouse. Define a lookup in "
                    f"a categorical dimension instead, and use its name in the `expr`:\n"
                    f"  lookups:\n"
                    f'    - {{name: has_row, exists: {path}, where: "..."}}\n'
                    f"  expr: has_row\n"
                    f"Entities, time dimensions, measures and metrics can't have lookups. For those, use the dimension in a "
                    f"filter. The `expr` is: {expr}"
                )

    def _create_dimension(self, dimension: Dimension, semantic_model: SemanticModel) -> LookupDimension:
        sql_expr = dimension.expr or dimension.name
        matches: list[LookupMatch] = []
        for lookup in dimension.lookups:
            try:
                if dimension.type is not DimensionType.CATEGORICAL:
                    raise InvalidExistsException("Only categorical dimensions can have lookups.")
                for issue in UniqueAndValidNameRule.check_valid_name(lookup.name):
                    raise InvalidExistsException(issue.message)
                if lookup.name in RESERVED_WORDS_AND_USER:
                    raise InvalidExistsException(
                        "The name is a word of SQL in some warehouses. Use another one, such as "
                        f"`{lookup.name}_value`."
                    )
                if any(match.name == lookup.name for match in matches):
                    raise InvalidExistsException("Another lookup of the dimension has the same name.")
                match = self._exists_resolver.resolve_lookup(lookup, semantic_model)
                if not _uses_name(sql_expr, lookup.name):
                    raise InvalidExistsException(
                        f"The `expr` doesn't use it. Write its name there, such as `expr: {lookup.name}`, or remove it."
                    )
                # ClickHouse reads a name in the `expr` as the column of the result, e.g. in `NOT is_gift AS is_gift`.
                if lookup.name == dimension.name and sql_expr.lower() != lookup.name:
                    raise InvalidExistsException(
                        "With the name of the dimension, it's the value of the dimension, so the `expr` has to be left out. "
                        "Give the lookup another name to use it in an `expr`."
                    )
            except InvalidExistsException as e:
                raise SemanticManifestConfigurationError(
                    f"Lookup `{lookup.name}` of dimension `{dimension.name}` in semantic model `{semantic_model.name}` isn't "
                    f"valid. {e}"
                ) from e
            matches.append(match)
        return LookupDimension(sql_expr=sql_expr, lookups=tuple(matches))

    def _check_name_clashes(self, semantic_model: SemanticModel) -> None:
        """All elements are in one SELECT with the lookups, so a name there can only mean one thing."""
        name_to_lookup: dict[str, Tuple[LookupMatch, str]] = {}
        for dimension in semantic_model.dimensions:
            lookup_dimension = self.get(semantic_model.reference, dimension.name)
            for lookup in lookup_dimension.lookups if lookup_dimension is not None else ():
                other_lookup, other_dimension_name = name_to_lookup.setdefault(lookup.name, (lookup, dimension.name))
                if other_lookup != lookup:
                    raise SemanticManifestConfigurationError(
                        f"The dimensions `{other_dimension_name}` and `{dimension.name}` in semantic model "
                        f"`{semantic_model.name}` have different lookups with the name `{lookup.name}`. Use another name for "
                        f"one of them, or the same definition."
                    )
        if len(name_to_lookup) == 0:
            return
        for element in self._get_elements(semantic_model):
            for name, (_, dimension_name) in name_to_lookup.items():
                if name in element.lookup_names:
                    continue
                if name in element.names:
                    raise SemanticManifestConfigurationError(
                        f"{element.description} has the same name as a lookup of dimension `{dimension_name}`. Give the "
                        f"lookup another name."
                    )
                if element.sql_expr is not None and _uses_name(element.sql_expr, name):
                    raise SemanticManifestConfigurationError(
                        f"{element.description} uses `{name}` in its `expr`, which is the name of a lookup of dimension "
                        f"`{dimension_name}`. If it's a column of the table, give the lookup another name. A categorical "
                        f"dimension can use the lookup if it has the same definition in its own `lookups`."
                    )

    def _get_used_dimensions(
        self, model_reference: SemanticModelReference, dimension_name: str
    ) -> Iterable[SemanticModelElementReference]:
        """Return the fields that the lookups of this dimension read."""
        dimension = self.get(model_reference, dimension_name)
        for lookup in dimension.lookups if dimension is not None else ():
            for field in lookup.rows.fields:
                yield SemanticModelElementReference(field.model_reference.semantic_model_name, field.element_name)

    def _check_cycle(self, path: Tuple[SemanticModelElementReference, ...]) -> None:
        for used_dimension in self._get_used_dimensions(path[-1].semantic_model_reference, path[-1].element_name):
            if used_dimension in path:
                names = " -> ".join(
                    f"`{reference.semantic_model_name}.{reference.element_name}`"
                    for reference in (*path[path.index(used_dimension) :], used_dimension)
                )
                raise SemanticManifestConfigurationError(f"These dimensions use each other in their lookups: {names}")
            self._check_cycle((*path, used_dimension))

    def get(self, model_reference: SemanticModelReference, dimension_name: str) -> Optional[LookupDimension]:
        """Return the definition, or `None` if the dimension has no lookups."""
        return self._reference_to_dimension.get(
            SemanticModelElementReference(model_reference.semantic_model_name, dimension_name)
        )

    def get_read_models(
        self, model_reference: SemanticModelReference, element_name: str
    ) -> Sequence[SemanticModelReference]:
        """Return the other models that are read for an element. It's empty for those without lookups."""
        dimension = self.get(model_reference, element_name)
        if dimension is None:
            return ()
        return tuple(
            dict.fromkeys(
                itertools.chain(
                    *(lookup.rows.model_references for lookup in dimension.lookups),
                    *(
                        self.get_read_models(used_dimension.semantic_model_reference, used_dimension.element_name)
                        for used_dimension in self._get_used_dimensions(model_reference, element_name)
                    ),
                )
            )
        )
