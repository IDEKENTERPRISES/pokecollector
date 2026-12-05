"""Work out what a restore does to live tables that the dump does not hold.

``pg_dump --clean --if-exists`` drops and recreates the tables it contains. If the live
database has other tables with foreign keys to them (a partial "group" backup, or tables
created by a newer version of the app), PostgreSQL refuses:

    cannot drop constraint users_pkey on table users because other objects depend on it

The only way to restore such a dump is to drop those dependent tables first, inside the
restore transaction, and recreate them from the models afterwards. They come back
**empty**, so this is never done silently: the caller gets the list and must have it
confirmed by the administrator.

Everything here only reads the catalog; the statements it builds come from catalog
names, quoted as identifiers, never from the text of the uploaded file.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable

SCHEMA = "public"

# (child_table, parent_table) for every foreign key between tables in the schema.
FkEdge = tuple[str, str]

FK_EDGES_SQL = """
SELECT child.relname, parent.relname
FROM pg_constraint AS con
JOIN pg_class AS child ON child.oid = con.conrelid
JOIN pg_namespace AS child_ns ON child_ns.oid = child.relnamespace
JOIN pg_class AS parent ON parent.oid = con.confrelid
JOIN pg_namespace AS parent_ns ON parent_ns.oid = parent.relnamespace
WHERE con.contype = 'f'
  AND child_ns.nspname = %s
  AND parent_ns.nspname = %s
"""

TABLES_SQL = "SELECT tablename FROM pg_tables WHERE schemaname = %s"

# Emptied by every restore anyway (everyone signs in again, queued writes are re-sent),
# so losing them is not something the administrator has to confirm.
CLEARED_BY_EVERY_RESTORE = frozenset({"user_sessions", "idempotency_keys"})

# Runs after the dump, in the restore's transaction: sessions that were revoked since the
# backup was made must not come back with it.
CLEAR_SESSIONS_SQL = (
    "DO $$ BEGIN IF to_regclass('public.user_sessions') IS NOT NULL "
    "THEN DELETE FROM public.user_sessions; END IF; END $$;"
)


@dataclass(frozen=True)
class RestorePlan:
    # Live tables outside the dump to drop before it runs (they depend on tables in it).
    drop_first: list[str] = field(default_factory=list)
    # Live tables whose rows the restore loses without putting any back.
    emptied: list[str] = field(default_factory=list)


def quote_ident(name: str) -> str:
    """Quote a catalog name as a PostgreSQL identifier."""
    return '"' + name.replace('"', '""') + '"'


def compute_dependent_tables(dump_tables: Iterable[str], fk_edges: Iterable[FkEdge]) -> list[str]:
    """Tables outside the dump that reference, directly or transitively, a table inside it."""
    in_dump = set(dump_tables)
    children_of: dict[str, set[str]] = defaultdict(set)
    for child, parent in fk_edges:
        if child != parent:
            children_of[parent].add(child)

    dependents: set[str] = set()
    pending = list(in_dump)
    while pending:
        parent = pending.pop()
        for child in children_of.get(parent, ()):
            if child in in_dump or child in dependents:
                continue
            dependents.add(child)
            pending.append(child)
    return sorted(dependents)


def build_drop_sql(tables: Iterable[str]) -> str | None:
    """One ``DROP TABLE IF EXISTS ... CASCADE`` for the given catalog names, or None."""
    names = sorted(set(tables))
    if not names:
        return None
    targets = ", ".join(f"{quote_ident(SCHEMA)}.{quote_ident(name)}" for name in names)
    return f"DROP TABLE IF EXISTS {targets} CASCADE;"


def fetch_catalog(params: dict) -> tuple[list[str], list[FkEdge]]:
    """The live ``public`` tables and the foreign keys between them (read-only)."""
    import psycopg2

    connection = psycopg2.connect(
        user=params["user"],
        password=params["password"],
        host=params["host"],
        port=params["port"],
        dbname=params["dbname"],
        connect_timeout=15,
    )
    try:
        connection.set_session(readonly=True, autocommit=True)
        with connection.cursor() as cursor:
            cursor.execute(TABLES_SQL, (SCHEMA,))
            tables = [name for (name,) in cursor.fetchall()]
            cursor.execute(FK_EDGES_SQL, (SCHEMA, SCHEMA))
            return tables, [(child, parent) for child, parent in cursor.fetchall()]
    finally:
        connection.close()


def plan_restore(created: Iterable[str], dropped: Iterable[str], params: dict, fetch=None) -> RestorePlan:
    """What restoring a dump that creates ``created`` and drops ``dropped`` would do.

    Raises if the live catalog cannot be read: without it the restore must not run.
    """
    created, dropped = set(created), set(dropped)
    in_dump = created | dropped
    if not in_dump:
        return RestorePlan()
    live_tables, edges = (fetch or fetch_catalog)(params)
    dependents = compute_dependent_tables(in_dump, edges)
    # A table the dump drops but never creates again is lost as well.
    lost = set(dependents) | ((dropped - created) & set(live_tables))
    return RestorePlan(drop_first=dependents, emptied=sorted(lost - CLEARED_BY_EVERY_RESTORE))


def restore_command(command: list[str], drop_first: Iterable[str]) -> list[str]:
    """Add the drops before ``-f <dump>`` and the session purge after it.

    ``--single-transaction`` wraps all of them in one.
    """
    index = command.index("-f")
    drop_sql = build_drop_sql(drop_first)
    before = ["-c", drop_sql] if drop_sql else []
    return [*command[:index], *before, *command[index:index + 2], "-c", CLEAR_SESSIONS_SQL, *command[index + 2:]]
