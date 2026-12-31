"""Finds the columns in the SQL text of a filter."""

from __future__ import annotations

import logging
from typing import FrozenSet, Optional, Set

import sqlglot
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

logger = logging.getLogger(__name__)


def extract_unqualified_column_names(
    where_sql: str, allowed_ast_keys: Optional[FrozenSet[str]] = None
) -> Optional[FrozenSet[str]]:
    """Parse a SQL boolean expression via `sqlglot` and return lowercased unqualified column names.

    Intent: prove complete column dependencies before moving a filter. Returns `None` if that's not possible. Every bare
    identifier token in `where_sql` must match an extracted AST column or a `Var` inside `INTERVAL`/`EXTRACT`/`DataType`
    (catching parser normalizations such as `DATE_TRUNC(col_grain, metric_time__day)` turning `col_grain` into a string
    literal).

    If `allowed_ast_keys` is set, the result is also `None` for any other AST node key, e.g. for a volatile function, and
    for a `Var` in any other place. Otherwise, such a `Var` is returned as a column, as `sqlglot` can read a column as a
    time unit, e.g. `ds` in `DATE_DIFF('day', '2020-01-01', ds)`.

    Example:
        "user__home_state_latest = 'CA' AND LOWER(country) = 'us'" -> frozenset({"user__home_state_latest", "country"})
        "DATE_TRUNC(user__reporting_grain, metric_time__day) >= '2020-03-01'" -> None
        "user__home_state_latest = 'CA' AND uniform(0, 100, 42) < 50" -> None, if `uniform` isn't an allowed key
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
        if allowed_ast_keys is not None and ast_node.key not in allowed_ast_keys:
            return None
        if ast_node.key == "var":
            parent = ast_node.parent
            allowed_var = parent is not None and (
                (parent.key == "interval" and ast_node is parent.args.get("unit"))
                or (parent.key == "extract" and ast_node is parent.this)
                or parent.key == "datatype"
            )
            if allowed_var:
                allowed_var_names.add(ast_node.name.lower())
            elif allowed_ast_keys is None:
                column_names.add(ast_node.name.lower())
            else:
                return None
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
