from __future__ import annotations

import logging
from typing import Generic, Iterable, List, Sequence

from ehat_semantic_interfaces.aggregated_dimensions import (
    find_foreign_entity,
    find_reason_for_many_versions,
    find_row_key,
)
from ehat_semantic_interfaces.protocols import Dimension, DimensionAggregation, SemanticManifestT, SemanticModel
from ehat_semantic_interfaces.references import MetricModelReference, SemanticModelElementReference
from ehat_semantic_interfaces.type_enums import DimensionAggregationType, DimensionType, EntityType
from ehat_semantic_interfaces.validations.validator_helpers import (
    FileContext,
    MetricContext,
    SemanticManifestValidationRule,
    SemanticModelElementContext,
    SemanticModelElementType,
    ValidationError,
    ValidationIssue,
    validate_safely,
)

logger = logging.getLogger(__name__)


class AggregatedDimensionRule(SemanticManifestValidationRule[SemanticManifestT], Generic[SemanticManifestT]):
    """Checks the dimensions with an `aggregation` in the semantic model that has the rows."""

    @staticmethod
    @validate_safely(whats_being_done="checking the dimensions that are calculated from many rows")
    def validate_manifest(semantic_manifest: SemanticManifestT) -> Sequence[ValidationIssue]:  # noqa: D102
        issues: List[ValidationIssue] = []
        name_to_model = {semantic_model.name: semantic_model for semantic_model in semantic_manifest.semantic_models}
        for semantic_model in semantic_manifest.semantic_models:
            for dimension in semantic_model.dimensions:
                aggregation = dimension.aggregation
                if aggregation is None:
                    continue
                problems = (
                    *AggregatedDimensionRule._find_problems_with_settings(dimension, aggregation),
                    *AggregatedDimensionRule._find_problems_with_rows(aggregation, semantic_model),
                )
                issues.extend(
                    ValidationError(
                        context=SemanticModelElementContext(
                            file_context=FileContext.from_metadata(metadata=dimension.metadata),
                            semantic_model_element=SemanticModelElementReference(
                                semantic_model_name=semantic_model.name, element_name=dimension.name
                            ),
                            element_type=SemanticModelElementType.DIMENSION,
                        ),
                        message=f"The `aggregation` of dimension `{dimension.name}` in semantic model `{semantic_model.name}` "
                        f"isn't valid. {problem}",
                    )
                    for problem in problems
                )

        # `SemanticModelDefaultsRule` and `AggregationTimeDimensionRule` check the defaults and the measures.
        for metric in semantic_manifest.metrics:
            params = metric.type_params.metric_aggregation_params
            metric_model = name_to_model.get(params.semantic_model) if params is not None else None
            if params is None or metric_model is None:
                continue
            if any(
                dimension.name == params.agg_time_dimension and dimension.aggregation is not None
                for dimension in metric_model.dimensions
            ):
                issues.append(
                    ValidationError(
                        context=MetricContext(
                            file_context=FileContext.from_metadata(metadata=metric.metadata),
                            metric=MetricModelReference(metric_name=metric.name),
                        ),
                        message=f"Metric `{metric.name}` has the `agg_time_dimension` `{params.agg_time_dimension}`, which "
                        f"is calculated from many rows. Use a date of the rows in semantic model `{metric_model.name}`.",
                    )
                )
        return issues

    @staticmethod
    def _find_problems_with_settings(dimension: Dimension, aggregation: DimensionAggregation) -> Iterable[str]:
        agg = aggregation.agg
        if agg.uses_one_row and aggregation.order_by is None:
            yield f"`{agg.value}` needs an `order_by`, such as the column with the time of the row."
        if not agg.uses_one_row and aggregation.order_by is not None:
            yield f"`{agg.value}` can't have an `order_by`. That's only for `min_by` and `max_by`."
        if agg is DimensionAggregationType.COUNT and dimension.expr is not None:
            yield "`count` counts rows, so it can't have an `expr`. Use `where` to count some of them."
        if agg is DimensionAggregationType.ANY and dimension.expr is None:
            yield "`any` needs an `expr` with a condition, such as `tag_name = 'gift'`."
        if dimension.type is DimensionType.TIME and not (
            agg.uses_one_row or agg in (DimensionAggregationType.MIN, DimensionAggregationType.MAX)
        ):
            yield f"`{agg.value}` isn't a time. Use `type: categorical`, or one of `min`, `max`, `min_by` and `max_by`."
        if dimension.is_partition or dimension.validity_params is not None:
            yield "The dimension can't be a partition or a part of a validity window."

    @staticmethod
    def _find_problems_with_rows(aggregation: DimensionAggregation, semantic_model: SemanticModel) -> Iterable[str]:
        reason = find_reason_for_many_versions(semantic_model)
        if reason is not None:
            yield f"Semantic model `{semantic_model.name}` {reason}, so an entity has too many rows in it."
        if aggregation.agg.uses_one_row and find_row_key(semantic_model) is None:
            yield (
                f"`{aggregation.agg.value}` needs a primary or unique entity with a column in semantic model "
                f"`{semantic_model.name}`, so that it's always the same row if several have the same `order_by`."
            )

        entity = find_foreign_entity(semantic_model, aggregation.per)
        if entity is None:
            names = ", ".join(
                f"`{entity.reference.element_name}`"
                for entity in semantic_model.entities
                if entity.type is EntityType.FOREIGN
            )
            yield (
                f"`per: {aggregation.per}` has to be a foreign entity of semantic model `{semantic_model.name}`, or its "
                f"role. It has {names or 'none'}."
            )
