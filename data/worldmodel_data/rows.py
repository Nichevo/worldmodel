"""Insert many Python rows into a DuckDB table quickly.

DuckDB's executemany runs one statement per row: 90,000 crowd questions took minutes that way. Here
the rows go in as one Arrow table instead (a fraction of a second), and if Arrow cannot read a
column (mixed kinds of value in one column) as a few hundred rows per statement.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import duckdb

log = logging.getLogger(__name__)


def insert_rows(con: duckdb.DuckDBPyConnection, table: str, rows: Sequence[Sequence], columns: Sequence[str] | None = None) -> None:
    """Insert `rows` (tuples in the order of `columns`, or of the table's own columns) into `table`."""
    if not rows:
        return
    cols = list(columns) if columns else [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
    names = ", ".join(cols)
    try:
        import pyarrow as pa

        data = pa.table({f"c{i}": pa.array([r[i] for r in rows]) for i in range(len(cols))})
    except Exception as exc:  # noqa: BLE001 -- pyarrow missing or a column it cannot type
        log.debug("%s: inserting in chunks (%s)", table, exc)
        _chunks(con, table, cols, rows)
        return
    view = f"_rows_{id(data)}"
    con.register(view, data)
    try:
        con.execute(f"INSERT INTO {table} ({names}) SELECT {', '.join(f'c{i}' for i in range(len(cols)))} FROM {view}")
    finally:
        con.unregister(view)


def _chunks(con: duckdb.DuckDBPyConnection, table: str, cols: list[str], rows: Sequence[Sequence], per: int = 500) -> None:
    one = f"({', '.join('?' * len(cols))})"
    for i in range(0, len(rows), per):
        chunk = rows[i:i + per]
        con.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES {', '.join([one] * len(chunk))}",
                    [v for r in chunk for v in r])
