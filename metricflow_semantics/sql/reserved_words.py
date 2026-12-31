from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Words that at least one supported engine doesn't accept as a column name without quotes. Quoting a word that an engine
# does accept is harmless. Words for values, such as `current_date`, aren't included as `expr: current_date` in a model
# means today's date.
RESERVED_WORDS = frozenset(
    """
    aes128 aes256 all allowoverwrite alter analyse analyze and anti any array as asc asof assert_rows_modified
    asymmetric at authorization auto az64 backup between bigint binary blanksasnull both by bytedict bzip2 case
    cast check collate collation column columns concurrently connect constraint contains create credentials
    cross cube current deallocate default deferrable define deflate defrag delete delta delta32k desc describe
    disable distinct do drop else emptyasnull enable encode encrypt encryption end enum escape except exclude
    execute exists explicit extract false fetch first following for foreign freeze from full glob globaldict256
    globaldict64k grant graph_table group grouping groups gzip hash having identity if ignore ilike in increment
    initially inner insert intersect interval into is isnull join json_array json_exists json_object json_query
    json_serialize json_table json_value lambda last lateral leading left like limit listagg lookup lun luns lzo
    lzop merge minus mostly16 mostly32 mostly8 natural new no normalize not notnull null nulls of off offline
    offset oid old on only open or order outer over overlaps parallel partition percent permissions pivot
    pivot_longer pivot_wider placing positional preceding prepare primary proto qualify range raw readratio
    recover recursive references regexp rejectlog resort respect restore returning revoke right rlike rollup row
    rows sample select semi set show similar skip snapshot some start struct summarize symmetric system table
    tablesample tag tdes text255 text32k then timestamp to top trailing treat trigger trim true truncatecolumns
    type uescape unbounded union unique unnest unpack unpivot update using values variadic verbose view wallet
    when whenever where window with within without
    """.split()
)

# Without quotes, some engines read `user` as the name of the logged-in user instead of the column. As `user` is a common
# name and works in the other engines, only the renderers of those engines quote it.
RESERVED_WORDS_AND_USER = RESERVED_WORDS | {"user"}


def mark_name_in_filter(column_name: str) -> str:
    """Return the column name as it should be written in the SQL of a filter.

    Filters are rendered before the engine is known, so names that may need quotes are marked, e.g. `order = 1` ->
    `(("order")) = 1`. The SQL renderer replaces the mark with the quotes for the engine. The mark is valid SQL, as some
    optimizers parse filters, and the two pairs of parentheses tell it apart from text that a user wrote.
    """
    if column_name in RESERVED_WORDS_AND_USER:
        return f'(("{column_name}"))'
    return column_name
