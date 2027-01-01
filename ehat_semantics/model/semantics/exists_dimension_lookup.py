from __future__ import annotations

import itertools
import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Optional, Tuple

import sqlglot
from ehat_semantics.errors.error_classes import SemanticManifestConfigurationError
from ehat_semantics.model.semantics.collection_lookup import CollectionLookup
from ehat_semantics.query.group_by_item.filter_spec_resolution.exists_resolver import ExistsResolver
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from ehat_semantic_interfaces.call_parameter_sets import InvalidExistsException
from ehat_semantic_interfaces.parsing.where_filter.exists_template import ExistsTemplate
from ehat_semantic_interfaces.protocols import SemanticManifest, SemanticModel
from ehat_semantic_interfaces.references import SemanticModelElementReference, SemanticModelReference
from ehat_semantic_interfaces.type_enums import DimensionType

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


@dataclass(frozen=True)
class ExistsDimension:
    """A dimension with an `EXISTS(order__tags WHERE ...)`, `MAX_BY` or `MIN_BY` in its `expr`.

    e.g. `CASE WHEN EXISTS(order__tags WHERE tag_name = 'gift') THEN 'gift' ELSE status END` or
    `COALESCE(MAX_BY(order__shipments.status, shipped_at), 'not shipped')`.
    """

    template: ExistsTemplate
    # One for each of the calls in the template.
    matches: Tuple[ExistsMatch, ...]

    @cached_property
    def sql_expr(self) -> str:
        """The `expr` for a query that has the column of each match."""
        return self.template.render(tuple(match.dimension_sql for match in self.matches))

    @cached_property
    def sql_expr_without_row(self) -> Optional[str]:
        """The value if a join finds no row, e.g. for an item without an order. Each `EXISTS` is false then.

        If the `expr` depends on nothing else, its value is never NULL for a row that exists:

            `CASE WHEN EXISTS(order__tags) THEN 'tags' ELSE 'none' END` -> `CASE WHEN FALSE THEN 'tags' ELSE 'none' END`

        Otherwise, this is `None`, as the dimension is NULL without a row, like others. e.g. with `ELSE status` or `MAX_BY`.
        """
        if any(match.as_max_by_match is not None for match in self.matches):
            return None
        sql = self.template.render(("FALSE",) * len(self.matches))
        try:
            token_types = [token.token_type for token in sqlglot.Tokenizer().tokenize(sql)]
        except SqlglotError:
            return None
        if not _CONSTANT_TOKEN_TYPES.issuperset(token_types):
            return None
        # With another `END`, it's a column. e.g. `FALSE OR end < 3`
        case_count, else_count, end_count = map(token_types.count, (TokenType.CASE, TokenType.ELSE, TokenType.END))
        return sql if case_count == else_count == end_count else None


class ExistsDimensionLookup:
    """Finds the dimensions that are defined with an `EXISTS` or `MAX_BY`, and checks them.

    Raises a `SemanticManifestConfigurationError` if one of them in the semantic manifest can't be used. Those in filters
    are checked with the query.
    """

    def __init__(self, semantic_manifest: SemanticManifest, collection_lookup: CollectionLookup) -> None:  # noqa: D107
        self._exists_resolver = ExistsResolver(collection_lookup)
        self._reference_to_dimension: Mapping[SemanticModelElementReference, ExistsDimension] = dict(
            itertools.chain.from_iterable(
                self._create_dimensions(semantic_model) for semantic_model in semantic_manifest.semantic_models
            )
        )
        for reference in self._reference_to_dimension:
            self._check_cycle((reference,))

        for semantic_model in semantic_manifest.semantic_models:
            model_description = f"semantic model `{semantic_model.name}`"
            for entity in semantic_model.entities:
                self._check_has_no_exists(
                    f"Entity `{entity.reference.element_name}` in {model_description}", entity.expr
                )
            for measure in semantic_model.measures:
                self._check_has_no_exists(f"Measure `{measure.name}` in {model_description}", measure.expr)
            for dimension in semantic_model.dimensions:
                if dimension.type is not DimensionType.CATEGORICAL:
                    self._check_has_no_exists(
                        f"Time dimension `{dimension.name}` in {model_description}", dimension.expr
                    )
        for metric in semantic_manifest.metrics:
            self._check_has_no_exists(f"Metric `{metric.name}`", metric.type_params.expr)

    def _create_dimensions(
        self, semantic_model: SemanticModel
    ) -> Iterable[Tuple[SemanticModelElementReference, ExistsDimension]]:
        for dimension in semantic_model.dimensions:
            if dimension.expr is None or dimension.type is not DimensionType.CATEGORICAL:
                continue
            try:
                template = ExistsTemplate.parse(dimension.expr)
                matches = tuple(self._exists_resolver.resolve_in_model(call, semantic_model) for call in template.calls)
            except InvalidExistsException as e:
                raise SemanticManifestConfigurationError(
                    f"Dimension `{dimension.name}` in semantic model `{semantic_model.name}` isn't valid. {e}"
                ) from e
            if len(matches) > 0:
                yield (
                    SemanticModelElementReference.create_from_references(semantic_model.reference, dimension.reference),
                    ExistsDimension(template=template, matches=matches),
                )

    @staticmethod
    def _check_has_no_exists(description: str, expr: Optional[str]) -> None:
        if expr is None:
            return
        try:
            has_exists = len(ExistsTemplate.parse(expr).calls) > 0
        except InvalidExistsException:
            has_exists = True
        if has_exists:
            raise SemanticManifestConfigurationError(
                f"{description} can't have an EXISTS or MAX_BY over other rows in its `expr`. Define a categorical "
                f"dimension with it, and use the dimension in a filter. The `expr` is: {expr}"
            )

    def _get_used_dimensions(
        self, model_reference: SemanticModelReference, dimension_name: str
    ) -> Iterable[SemanticModelElementReference]:
        """Return the fields that this one reads, if it's defined with an `EXISTS` or `MAX_BY`."""
        dimension = self.get(model_reference, dimension_name)
        for match in dimension.matches if dimension is not None else ():
            for field in match.fields:
                yield SemanticModelElementReference(field.model_reference.semantic_model_name, field.element_name)

    def _check_cycle(self, path: Tuple[SemanticModelElementReference, ...]) -> None:
        for used_dimension in self._get_used_dimensions(path[-1].semantic_model_reference, path[-1].element_name):
            if used_dimension in path:
                names = " -> ".join(
                    f"`{reference.semantic_model_name}.{reference.element_name}`"
                    for reference in (*path[path.index(used_dimension) :], used_dimension)
                )
                raise SemanticManifestConfigurationError(
                    f"These dimensions use each other in an EXISTS or MAX_BY: {names}"
                )
            self._check_cycle((*path, used_dimension))

    def get(self, model_reference: SemanticModelReference, dimension_name: str) -> Optional[ExistsDimension]:
        """Return the definition, or `None` if the dimension has no `EXISTS` or `MAX_BY`."""
        return self._reference_to_dimension.get(
            SemanticModelElementReference(model_reference.semantic_model_name, dimension_name)
        )

    def get_read_models(
        self, model_reference: SemanticModelReference, element_name: str
    ) -> Sequence[SemanticModelReference]:
        """Return the other models that are read for an element. It's empty for those without an `EXISTS` or `MAX_BY`."""
        dimension = self.get(model_reference, element_name)
        if dimension is None:
            return ()
        return tuple(
            dict.fromkeys(
                itertools.chain(
                    *(match.model_references for match in dimension.matches),
                    *(
                        self.get_read_models(used_dimension.semantic_model_reference, used_dimension.element_name)
                        for used_dimension in self._get_used_dimensions(model_reference, element_name)
                    ),
                )
            )
        )
