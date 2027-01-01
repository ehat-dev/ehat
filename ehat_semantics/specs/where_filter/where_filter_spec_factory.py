from __future__ import annotations

import logging
import re
from typing import List, Optional, Sequence, Tuple

import jinja2
from ehat_semantics.errors.error_classes import RenderSqlTemplateException
from ehat_semantics.query.group_by_item.filter_spec_resolution.filter_location import WhereFilterLocation
from ehat_semantics.query.group_by_item.filter_spec_resolution.filter_spec_lookup import (
    FilterSpecResolutionLookUp,
    ResolvedSpecLookUpKey,
)
from ehat_semantics.semantic_graph.attribute_resolution.group_by_item_set import (
    GroupByItemSet,
)
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.rendered_spec_tracker import RenderedSpecTracker
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch
from ehat_semantics.specs.where_filter.where_filter_dimension import WhereFilterDimension, WhereFilterDimensionFactory
from ehat_semantics.specs.where_filter.where_filter_entity import WhereFilterEntity, WhereFilterEntityFactory
from ehat_semantics.specs.where_filter.where_filter_metric import WhereFilterMetric, WhereFilterMetricFactory
from ehat_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from ehat_semantics.specs.where_filter.where_filter_time_dimension import (
    WhereFilterTimeDimension,
    WhereFilterTimeDimensionFactory,
)
from ehat_semantics.sql.sql_bind_parameters import SqlBindParameterSet
from jinja2.sandbox import SandboxedEnvironment

from ehat_semantic_interfaces.implementations.filters.where_filter import PydanticWhereFilterIntersection
from ehat_semantic_interfaces.parsing.where_filter.exists_template import ExistsTemplate
from ehat_semantic_interfaces.protocols import WhereFilter, WhereFilterIntersection

logger = logging.getLogger(__name__)

# Put on both sides of a column name while rendering a filter to know where the names are. SQL can't contain it.
_COLUMN_MARK = "\0"

# Matches text in quotes, e.g. 'O''Brien', "O'Brien" or `a`. A doubled quote is matched as two adjacent texts.
_QUOTED_TEXT_RE = re.compile(r"'[^']*'|\"[^\"]*\"|`[^`]*`")

# Outside quotes, these start a comment or another kind of quoted text, or are a quote without an end.
_UNCLEAR_SQL_RE = re.compile(r"--|/\*|[#$'\"`]")


def _mark_column(value: object) -> object:
    """Mark the output of `{{ Dimension('a') }}`, but not of e.g. `{{ Dimension('a') | upper }}`, which is a string."""
    if type(value) in (WhereFilterDimension, WhereFilterTimeDimension, WhereFilterEntity, WhereFilterMetric):
        return f"{_COLUMN_MARK}{value}{_COLUMN_MARK}"
    return value


def _split_at_columns(marked_sql: str) -> Tuple[str, ...]:
    """See `WhereFilterSpec.where_sql_split_at_columns`."""
    # Engines disagree on what a backslash or three quotes do, so the end of the quoted text isn't certain.
    if _COLUMN_MARK not in marked_sql or any(text in marked_sql for text in ("\\", "'''", '"""')):
        return ()
    unquoted_sql = _QUOTED_TEXT_RE.sub("", marked_sql)
    if unquoted_sql.count(_COLUMN_MARK) != marked_sql.count(_COLUMN_MARK) or _UNCLEAR_SQL_RE.search(unquoted_sql):
        return ()
    split_sql = tuple(marked_sql.split(_COLUMN_MARK))
    # A reserved word that was changed, e.g. `{{ Entity('order') | upper }}`. See `mark_name_in_filter()`.
    if any('(("' in text for text in split_sql[::2]):
        return ()
    return split_sql


class WhereFilterSpecFactory:
    """Renders the SQL template in the WhereFilter and converts it to a WhereFilterSpec."""

    def __init__(  # noqa: D107
        self,
        column_association_resolver: ColumnAssociationResolver,
        spec_resolution_lookup: FilterSpecResolutionLookUp,
        custom_grain_names: Sequence[str],
    ) -> None:
        self._column_association_resolver = column_association_resolver
        self._spec_resolution_lookup = spec_resolution_lookup
        self._custom_grain_names = tuple(custom_grain_names)

    def create_from_where_filter(  # noqa: D102
        self,
        filter_location: WhereFilterLocation,
        where_filter: WhereFilter,
    ) -> WhereFilterSpec:
        return self.create_from_where_filter_intersection(
            filter_location=filter_location,
            filter_intersection=PydanticWhereFilterIntersection(where_filters=[where_filter]),
        )[0]

    def create_from_where_filter_intersection(  # noqa: D102
        self,
        filter_location: WhereFilterLocation,
        filter_intersection: Optional[WhereFilterIntersection],
    ) -> Sequence[WhereFilterSpec]:
        if filter_intersection is None:
            return ()

        filter_specs: List[WhereFilterSpec] = []

        for where_filter in filter_intersection.where_filters:
            rendered_spec_tracker = RenderedSpecTracker()
            dimension_factory = WhereFilterDimensionFactory(
                column_association_resolver=self._column_association_resolver,
                spec_resolution_lookup=self._spec_resolution_lookup,
                where_filter_location=filter_location,
                rendered_spec_tracker=rendered_spec_tracker,
                custom_granularity_names=self._custom_grain_names,
            )
            time_dimension_factory = WhereFilterTimeDimensionFactory(
                column_association_resolver=self._column_association_resolver,
                spec_resolution_lookup=self._spec_resolution_lookup,
                where_filter_location=filter_location,
                rendered_spec_tracker=rendered_spec_tracker,
                custom_granularity_names=self._custom_grain_names,
            )
            entity_factory = WhereFilterEntityFactory(
                column_association_resolver=self._column_association_resolver,
                spec_resolution_lookup=self._spec_resolution_lookup,
                where_filter_location=filter_location,
                rendered_spec_tracker=rendered_spec_tracker,
            )
            metric_factory = WhereFilterMetricFactory(
                column_association_resolver=self._column_association_resolver,
                spec_resolution_lookup=self._spec_resolution_lookup,
                where_filter_location=filter_location,
                rendered_spec_tracker=rendered_spec_tracker,
            )
            exists_template = ExistsTemplate.parse(where_filter.where_sql_template)
            exists_matches: List[ExistsMatch] = []
            for exists_call in exists_template.calls:
                exists_matches.append(self._spec_resolution_lookup.checked_exists_match(filter_location, exists_call))
                rendered_spec_tracker.record_rendered_spec(
                    self._spec_resolution_lookup.checked_resolved_spec(
                        ResolvedSpecLookUpKey(filter_location=filter_location, call_parameter_set=exists_call.entity)
                    )
                )
            try:
                # If there was an error with the template, it should have been caught while resolving the specs for
                # the filters during query resolution. `SandboxedEnvironment` is used here (rather than a plain
                # `jinja2.Template`) as defense in depth against SSTI, since `where_sql_template` is
                # caller/model-controlled -- see GHSA-g857-633q-gjj8.
                marked_sql = (
                    SandboxedEnvironment(undefined=jinja2.StrictUndefined, finalize=_mark_column)
                    .from_string(exists_template.render(tuple(match.column_name for match in exists_matches)))
                    .render(
                        {
                            "Dimension": dimension_factory.create,
                            "TimeDimension": time_dimension_factory.create,
                            "Entity": entity_factory.create,
                            "Metric": metric_factory.create,
                        }
                    )
                )
            except (
                jinja2.exceptions.UndefinedError,
                jinja2.exceptions.TemplateSyntaxError,
                jinja2.exceptions.SecurityError,
            ) as e:
                raise RenderSqlTemplateException(
                    f"Error while rendering Jinja template:\n{where_filter.where_sql_template}"
                ) from e

            where_sql = marked_sql.replace(_COLUMN_MARK, "")
            # A blank filter, e.g. `ehat query --where ""`, has no condition to put after `WHERE`.
            if not where_sql.strip():
                continue

            filter_specs.append(
                WhereFilterSpec(
                    where_sql=where_sql,
                    bind_parameters=SqlBindParameterSet(),
                    element_set=GroupByItemSet.create(*rendered_spec_tracker.rendered_specs),
                    exists_matches=tuple(dict.fromkeys(exists_matches)),
                    where_sql_split_at_columns=_split_at_columns(marked_sql) if len(exists_matches) == 0 else (),
                )
            )

        return filter_specs
