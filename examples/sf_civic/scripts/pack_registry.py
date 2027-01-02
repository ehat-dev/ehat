#!/usr/bin/env python3
"""Per-pack registration for `sf_civic` source packs.

`sources_manifest.yml` stays the only registry of raw sources. Each `packs/<pack>.yml` registers what a pack builds
on top of them (models, saved queries, tenant policies and PII columns), so the shared scripts extend from data instead of
another hard-coded table list.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parents[1]
PACKS_DIR = ROOT_DIR / "packs"
MANIFEST_PATH = ROOT_DIR / "sources_manifest.yml"

_PACK_KEYS = {
    "pack", "description", "models", "optional_edges", "geo_intermediate_models", "geo_consumers",
    "tenant_tables", "public_tables", "pii_columns", "saved_queries",
}


@dataclass(frozen=True)
class Pack:
    name: str
    models: dict[str, frozenset[str]] = field(default_factory=dict)
    optional_edges: frozenset[tuple[str, str]] = frozenset()
    geo_intermediate_models: tuple[str, ...] = ()
    geo_consumers: tuple[str, ...] = ()
    tenant_tables: tuple[str, ...] = ()
    public_tables: tuple[str, ...] = ()
    pii_columns: dict[str, frozenset[str]] = field(default_factory=dict)
    saved_queries: dict[str, frozenset[str]] = field(default_factory=dict)


def _strs(value: Any, ctx: str) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v for v in value):
        raise ValueError(f"{ctx}: expected a non-empty string or list of strings, got {value!r}")
    return tuple(value)


def _raw_sets(value: Any, known_raw: set[str], ctx: str) -> dict[str, frozenset[str]]:
    out: dict[str, frozenset[str]] = {}
    for name, raws in (value or {}).items():
        unknown = sorted(set(raws or []) - known_raw)
        if unknown:
            raise ValueError(f"{ctx}.{name}: unknown raw source(s) {unknown}")
        out[name] = frozenset(raws or [])
    return out


def _parse_pack(path: Path, known_raw: set[str]) -> Pack:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    ctx = path.name
    if not isinstance(doc, dict) or doc.get("pack") != path.stem:
        raise ValueError(f"{ctx}: `pack` must equal the file name {path.stem!r}")
    unknown_keys = sorted(set(doc) - _PACK_KEYS)
    if unknown_keys:
        raise ValueError(f"{ctx}: unknown key(s) {unknown_keys}")

    models = _raw_sets(doc.get("models"), known_raw, f"{ctx}: models")
    tenant = tuple(doc.get("tenant_tables") or ())
    public = tuple(doc.get("public_tables") or ())
    core = {m for m in models if m.startswith(("dim_", "fct_"))}
    if set(tenant) & set(public) or set(tenant) | set(public) != core:
        raise ValueError(f"{ctx}: every dim_/fct_ model needs exactly one of tenant_tables or public_tables; got "
                         f"unassigned={sorted(core - set(tenant) - set(public))} both={sorted(set(tenant) & set(public))} "
                         f"unregistered={sorted((set(tenant) | set(public)) - core)}")
    pii = {t: frozenset(_strs(cols, f"{ctx}: pii_columns.{t}")) for t, cols in (doc.get("pii_columns") or {}).items()}
    if set(pii) - core:
        raise ValueError(f"{ctx}: pii_columns on unregistered model(s) {sorted(set(pii) - core)}")

    return Pack(
        name=path.stem, models=models,
        optional_edges=frozenset((parent, child) for parent, child in (doc.get("optional_edges") or [])),
        geo_intermediate_models=tuple(doc.get("geo_intermediate_models") or ()),
        geo_consumers=tuple(doc.get("geo_consumers") or ()),
        tenant_tables=tenant, public_tables=public, pii_columns=pii,
        saved_queries=_raw_sets(doc.get("saved_queries"), known_raw, f"{ctx}: saved_queries"),
    )


@lru_cache(maxsize=1)
def load_packs() -> tuple[Pack, ...]:
    known_raw = set(yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))["datasets"])
    packs = tuple(_parse_pack(p, known_raw) for p in sorted(PACKS_DIR.glob("*.yml")))
    for attr in ("models", "saved_queries"):
        seen: dict[str, str] = {}
        for pack in packs:
            for name in getattr(pack, attr):
                if name in seen:
                    raise ValueError(f"{attr} {name!r} is registered by both {seen[name]} and {pack.name}")
                seen[name] = pack.name
    return packs
