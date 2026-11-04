"""Minimal SQL syntax highlighting: find keywords, comments, strings and @@system variables.

A word-level scan, not a parser: a column named like a keyword is coloured too. PostgreSQL $$ … $$
bodies are scanned as code, so a DO block is highlighted inside rather than shown as one string.
"""
from __future__ import annotations

import bisect
import re

_COMMON = """
add all alter and any as asc authorization begin between bigint binary bit by cascade case cast char
character check close coalesce collate column commit constraint create cross current current_date
current_time current_timestamp current_user cursor database date datetime dec decimal declare default
delete desc distinct double drop else end escape except exec execute exists fetch float for foreign
from full function grant group having identity if in index inner insert int integer intersect into is
join key left like limit merge national natural nchar next no not null nullif numeric nvarchar of off
offset on open option or order outer over partition percent precision primary procedure real
references return returns revoke right rollback row rows schema select session_user set smallint some
table then time timestamp to top transaction trigger true false truncate union unique update use user
using values varchar view when where while with
"""
_MSSQL = """
backup break browse bulk checkpoint clustered compute contains containstable continue datetime2
datetimeoffset dbcc deallocate deny disk distributed dump errlvl exit external file fillfactor freetext
freetexttable go goto holdlock identity_insert identitycol image kill lineno load money nocheck
nocount nonclustered ntext openquery openrowset openxml output pivot plan print proc raiserror
readtext reconfigure replication restore revert rowcount rowguidcol rule save securityaudit
semantickeyphrasetable shutdown smalldatetime smallmoney sql_variant statistics system_user tablesample
text textsize throw tinyint tran try catch tsequal uniqueidentifier unpivot updatetext varbinary waitfor
writetext xact_abort xml ansi_nulls quoted_identifier ansi_padding sysname
"""
_POSTGRESQL = """
analyze array bigserial boolean bool bytea call concurrently conflict copy do elsif enum exception
explain extension format generated ilike immutable inherits interval jsonb json language lateral
lock loop materialized nothing notice notify only owner perform plpgsql raise refresh rename replace
returning security serial similar stable strict text uuid vacuum verbose volatile window
"""

KEYWORDS = {
    "mssql": frozenset((_COMMON + _MSSQL).split()),
    "postgresql": frozenset((_COMMON + _POSTGRESQL).split()),
}

_TOKEN = re.compile(
    r"(?P<comment>--[^\n]*|/\*.*?(?:\*/|\Z))"
    r"|(?P<string>[NnEe]?'(?:[^']|'')*'?)"
    r'|(?P<quoted>"[^"]*"?|\[[^\]]*\]?)'
    r"|(?P<sysvar>@@\w+)"
    r"|(?P<var>[@#$]\w+)"
    r"|(?P<word>[A-Za-z_]\w*)",
    re.DOTALL,
)


def spans(text: str, engine: str = "mssql") -> list[tuple[str, int, int]]:
    """(kind, start, end) for each piece to colour: "keyword", "comment", "string" or "sysvar"."""
    keywords = KEYWORDS.get(engine, KEYWORDS["mssql"])
    found = []
    for match in _TOKEN.finditer(text):
        kind = match.lastgroup
        if kind == "word":
            if match.group().lower() in keywords:
                found.append(("keyword", match.start(), match.end()))
        elif kind in ("comment", "string", "sysvar"):
            found.append((kind, match.start(), match.end()))
    return found


def line_starts(text: str) -> list[int]:
    return [0] + [m.end() for m in re.finditer("\n", text)]


def line_col(starts: list[int], offset: int) -> str:
    """A Tk text index ("line.column") for a character offset."""
    line = bisect.bisect_right(starts, offset) - 1
    return f"{line + 1}.{offset - starts[line]}"
