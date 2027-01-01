from __future__ import annotations

import textwrap
from typing import Optional

EHAT_INDENT_2_SPACE = "  "


def ehat_newline_join(*args: str) -> str:
    """Convenience function for joining string with newlines."""
    return "\n".join(args)


def ehat_indent(message: str, indent_level: int = 1, indent_prefix: str = EHAT_INDENT_2_SPACE) -> str:
    """Indent all lines that aren't blank.

    `textwrap.indent()` also adds spaces after other characters, e.g. a carriage return in a quoted SQL value.
    """
    prefix = indent_prefix * indent_level
    return "\n".join(prefix + line if line.strip() else line for line in message.split("\n"))


def ehat_dedent(text: str) -> str:
    """Remove leading newlines, dedents, and remove tailing newlines.

    This function simplifies the somewhat-frequently used:

        text = textwrap.dedent(
            [triple quote][backslash]
            Line 0
            Line 1
            [triple quote]
        ).rstrip()

    to:

       text = ehat_dedent(
           [triple quote]
           Line 0
           Line 1
           [triple quote]
       )
    """
    return textwrap.dedent(text.lstrip("\n")).rstrip("\n")


def ehat_wrap(text: str, width: Optional[int] = None) -> str:
    """Wraps text to the specified width. Useful for user-facing messages."""
    return "\n".join(textwrap.wrap(text=text, width=width if width is not None else 80))
