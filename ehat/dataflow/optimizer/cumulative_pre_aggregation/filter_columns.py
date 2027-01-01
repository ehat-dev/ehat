from __future__ import annotations

import logging
from typing import FrozenSet, Optional, Set

import sqlglot
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

logger = logging.getLogger(__name__)

# Allowlist of deterministic, side-effect-free `sqlglot` AST node keys permitted in filters that are
# analyzed for pushdown or pre-aggregation. Matching by `node.key` (rather than version-specific
# `sqlglot.exp` class attributes) guarantees compatibility across all `sqlglot>=20.0.0` releases
# while conservatively rejecting volatile functions (`rand`, `uniform`, `randstr`, `uuid`, ...),
# unknown dialect UDFs (`anonymous`), dynamic column selectors (`columns`), subqueries, and windows.
_SAFE_PURE_FILTER_AST_KEYS: FrozenSet[str] = frozenset(
    (
        "and",
        "or",
        "not",
        "paren",
        "eq",
        "neq",
        "gt",
        "gte",
        "lt",
        "lte",
        "is",
        "in",
        "between",
        "like",
        "ilike",
        "nullsafeeq",
        "literal",
        "boolean",
        "null",
        "neg",
        "column",
        "identifier",
        "placeholder",
        "parameter",
        "cast",
        "trycast",
        "datatype",
        "datatypeparam",
        "interval",
        "var",
        "tuple",
        "add",
        "sub",
        "mul",
        "div",
        "mod",
        "coalesce",
        "if",
        "case",
        "lower",
        "upper",
        "trim",
        "length",
        "substring",
        "concat",
        "replace",
        "abs",
        "round",
        "floor",
        "ceil",
        "datetrunc",
        "extract",
        "date",
        "timestamp",
    )
)


def extract_unqualified_column_names(where_sql: str) -> Optional[FrozenSet[str]]:
    """Parse a SQL boolean expression via `sqlglot` and return lowercased unqualified column names.

    Intent: prove complete, deterministic column dependencies before moving a filter or inserting
    pre-aggregation. Only pure expression AST node keys in `_SAFE_PURE_FILTER_AST_KEYS` are allowed,
    every `Var` must appear inside `INTERVAL`/`EXTRACT`/`DataType`, and every bare identifier token
    in `sqlglot.tokenize(where_sql)` must match an extracted AST column or allowed `Var` (catching
    parser normalizations such as `DATE_TRUNC(col_grain, metric_time__day)` turning `col_grain`
    into a string literal). Any violation returns `None` so the optimizer conservatively bails out.

    Example:
        "user__home_state_latest = 'CA' AND LOWER(country) = 'us'" -> frozenset({"user__home_state_latest", "country"})
        "DATE_TRUNC(user__reporting_grain, metric_time__day) >= '2020-03-01'" -> None
        "user__home_state_latest = 'CA' AND uniform(0, 100, 42) < 50" -> None
    """
    try:
        parsed = sqlglot.parse_one(where_sql)
        tokens = sqlglot.Tokenizer().tokenize(where_sql)
    except SqlglotError:
        return None

    column_names: Set[str] = set()
    allowed_var_names: Set[str] = set()
    # Use `find_all(sqlglot.exp.Expression)` (not `.walk()`, which yielded 3-tuples in sqlglot 20.x-22.x)
    # and `Tokenizer().tokenize(...)` (not `sqlglot.tokenize`, added later) for full `sqlglot>=20.0.0` support.
    for ast_node in parsed.find_all(sqlglot.exp.Expression):
        if ast_node.key not in _SAFE_PURE_FILTER_AST_KEYS:
            return None
        if ast_node.key == "var":
            parent = ast_node.parent
            allowed_var = parent is not None and (
                (parent.key == "interval" and ast_node is parent.args.get("unit"))
                or (parent.key == "extract" and ast_node is parent.this)
                or parent.key == "datatype"
            )
            if not allowed_var:
                return None
            allowed_var_names.add(ast_node.name.lower())
        elif ast_node.key == "column":
            if ast_node.args.get("table"):
                return None
            column_names.add(ast_node.name.lower())

    # Cross-check raw identifier tokens so parser normalizations (e.g. `DATE_TRUNC(col_name, ts)`)
    # cannot silently drop a column dependency by rewriting an identifier token into a literal.
    for idx, token in enumerate(tokens):
        if token.token_type in (TokenType.VAR, TokenType.IDENTIFIER):
            next_token = tokens[idx + 1] if idx + 1 < len(tokens) else None
            if next_token is not None and next_token.token_type is TokenType.L_PAREN:
                continue
            prev_token = tokens[idx - 1] if idx > 0 else None
            if prev_token is not None and prev_token.token_type is TokenType.COLON:
                continue
            normalized_token = token.text.strip('"`[]').lower()
            if normalized_token not in column_names and normalized_token not in allowed_var_names:
                return None

    return frozenset(column_names)
