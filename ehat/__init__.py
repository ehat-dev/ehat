"""Compile metric queries to SQL.

`EhatCompiler` is the public API. Other modules can change without notice.
"""

from __future__ import annotations

from ehat.compiler import EhatCompiler
from ehat.compiler_models import (
    AffectedBucketsResult,
    ChangedDates,
    CompileResult,
    DateRange,
    EhatQueryError,
    EmptySetBehavior,
    FilterMetricTimeGrain,
    GraphInspectionResult,
    ItemKind,
    NameAndGrain,
    OtherPaths,
    QueryableNames,
    QueryErrorCode,
    ReachableDimension,
    ReferencedRelation,
    ResolvedQuerySpec,
    ResolvedSavedQuery,
    SavedQueryExport,
    SavedQueryFilterItem,
    SavedQueryGroupBy,
    SavedQueryOrderBy,
    UnreachableDimension,
    ValidationIssue,
    ValidationResult,
)

__all__ = [
    "AffectedBucketsResult",
    "ChangedDates",
    "CompileResult",
    "DateRange",
    "EhatCompiler",
    "EhatQueryError",
    "EmptySetBehavior",
    "FilterMetricTimeGrain",
    "GraphInspectionResult",
    "ItemKind",
    "NameAndGrain",
    "OtherPaths",
    "QueryErrorCode",
    "QueryableNames",
    "ReachableDimension",
    "ReferencedRelation",
    "ResolvedQuerySpec",
    "ResolvedSavedQuery",
    "SavedQueryExport",
    "SavedQueryFilterItem",
    "SavedQueryGroupBy",
    "SavedQueryOrderBy",
    "UnreachableDimension",
    "ValidationIssue",
    "ValidationResult",
]
