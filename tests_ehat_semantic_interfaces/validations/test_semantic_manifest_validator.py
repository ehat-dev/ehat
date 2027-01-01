from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy

import pytest

from ehat_semantic_interfaces.implementations.semantic_manifest import (
    PydanticSemanticManifest,
)
from ehat_semantic_interfaces.validations import semantic_manifest_validator
from ehat_semantic_interfaces.validations.semantic_manifest_validator import (
    SemanticManifestValidator,
)

# Note: Using `assert results.errors == ()` instead of `assert not results.has_blocking_issues` as the diff shows up
# better in pytest output.


def test_semantic_manifest_validator_default_success(  # noqa: D103
    simple_semantic_manifest: PydanticSemanticManifest,
) -> None:
    semantic_manifest = deepcopy(simple_semantic_manifest)
    validator = SemanticManifestValidator[PydanticSemanticManifest]()
    results = validator.validate_semantic_manifest(semantic_manifest)
    assert not results.has_blocking_issues


def test_semantic_manifest_validator_default_failure(  # noqa: D103
    simple_semantic_manifest: PydanticSemanticManifest,
) -> None:
    semantic_manifest = deepcopy(simple_semantic_manifest)
    semantic_manifest.metrics = []
    semantic_manifest.semantic_models = []

    validator = SemanticManifestValidator[PydanticSemanticManifest]()
    results = validator.validate_semantic_manifest(semantic_manifest)
    assert results.has_blocking_issues


def test_semantic_manifest_validator_succeeds_with_empty_measures(  # noqa: D103
    simple_semantic_manifest: PydanticSemanticManifest,
) -> None:
    semantic_manifest = deepcopy(simple_semantic_manifest)

    validator = SemanticManifestValidator[PydanticSemanticManifest]()
    model = next(model for model in semantic_manifest.semantic_models if model.name == "no_measures_source")

    validator.checked_validations(semantic_manifest)
    assert model.measures == []


def test_multi_process_validator_results_same_as_sync(  # noqa: D103
    simple_semantic_manifest: PydanticSemanticManifest,
) -> None:
    semantic_manifest = deepcopy(simple_semantic_manifest)

    validator = SemanticManifestValidator[PydanticSemanticManifest]()
    default_results = validator.validate_semantic_manifest(semantic_manifest)
    multi_process_results = validator.validate_semantic_manifest(
        semantic_manifest=semantic_manifest, multi_process=True
    )
    assert not default_results.has_blocking_issues
    assert not multi_process_results.has_blocking_issues
    assert default_results.all_issues == multi_process_results.all_issues

    semantic_manifest.metrics = []
    semantic_manifest.semantic_models = []
    default_results = validator.validate_semantic_manifest(semantic_manifest)
    multi_process_results = validator.validate_semantic_manifest(
        semantic_manifest=semantic_manifest, multi_process=True
    )
    assert default_results.has_blocking_issues
    assert multi_process_results.has_blocking_issues
    assert default_results.all_issues == multi_process_results.all_issues


def test_process_pool_is_only_created_for_multiple_processes(
    simple_semantic_manifest: PydanticSemanticManifest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Validation in one process also works where other processes can't be started."""
    created_pools: list[ProcessPoolExecutor] = []

    class _RecordedProcessPoolExecutor(ProcessPoolExecutor):
        def __init__(self, max_workers: int | None = None) -> None:
            created_pools.append(self)
            super().__init__(max_workers=max_workers)

    monkeypatch.setattr(semantic_manifest_validator, ProcessPoolExecutor.__name__, _RecordedProcessPoolExecutor)
    validator = SemanticManifestValidator[PydanticSemanticManifest](max_workers=2)
    validator.validate_semantic_manifest(simple_semantic_manifest)
    validator.checked_validations(simple_semantic_manifest)
    assert created_pools == []

    # Negative control: a pool is recorded when it's needed.
    validator.validate_semantic_manifest(simple_semantic_manifest, multi_process=True)
    assert len(created_pools) == 1
