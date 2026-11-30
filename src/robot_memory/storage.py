"""A replaceable metadata adapter. Evidence bytes never enter these tables."""

from __future__ import annotations
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

from .model import Proposal, Query, Record, canonical, digest


VERSION_SQL = "SELECT v FROM meta WHERE id=1"
CURSOR_SQL = "SELECT coalesce(max(cursor),-1) FROM progress WHERE session=? AND writer=?"


class RevisionConflict(RuntimeError):
    pass


def record_id(kind, p, expiry=None):
    return digest(
        [
            kind,
            p.session,
            p.entity,
            p.predicate,
            p.value,
            p.source,
            p.observed_ns,
            p.evidence,
            expiry,
        ]
    )


class Store(Protocol):
    def version(self) -> int: ...
    def cursor(self, session, writer) -> int: ...
    def snapshot(self, query, writer, limit): ...
    def commit(
        self, items, *, expected, committed_ns, committed_seq, progress=None
    ): ...
    def close(self): ...


class SQLiteStore:
    def __init__(self, root: Path, *, volatile=False):
        self.volatile = volatile
        self.location = (
            ("file:rm-" + uuid.uuid4().hex + "?mode=memory&cache=shared")
            if volatile
            else str(root / "metadata.sqlite3")
        )
        self._keeper = self._connect() if volatile else None
        with self.connection() as c:
            if not volatile:
                c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS meta(id INTEGER PRIMARY KEY CHECK (id=1),v INTEGER NOT NULL);
            INSERT OR IGNORE INTO meta VALUES(1,0);
            CREATE TABLE IF NOT EXISTS records(
             id TEXT PRIMARY KEY,kind TEXT,session TEXT,entity TEXT,predicate TEXT,value TEXT,
             observed INTEGER,source TEXT,evidence TEXT,committed INTEGER,prefix INTEGER,v INTEGER,expires INTEGER);
            CREATE INDEX IF NOT EXISTS lookup ON records(session,entity,predicate,observed,committed,prefix,v);
            CREATE TABLE IF NOT EXISTS progress(
             session TEXT,writer TEXT,cursor INTEGER,committed INTEGER,prefix INTEGER,v INTEGER,
             PRIMARY KEY(session,writer,v));
            """)

    def _connect(self):
        return sqlite3.connect(
            self.location, uri=self.volatile, timeout=0.25, isolation_level=None
        )

    @contextmanager
    def connection(self):
        c = self._connect()
        try:
            yield c
        finally:
            c.close()

    def close(self):
        if self._keeper:
            self._keeper.close()
            self._keeper = None

    def version(self):
        with self.connection() as c:
            return c.execute(VERSION_SQL).fetchone()[0]

    def cursor(self, session, writer):
        with self.connection() as c:
            return c.execute(CURSOR_SQL, (session, writer)).fetchone()[0]

    def snapshot(self, q: Query, writer, limit):
        with self.connection() as c:
            c.execute("BEGIN")
            version = c.execute(VERSION_SQL).fetchone()[0]
            if q.as_of_version is not None:
                if q.as_of_version > version:
                    raise ValueError("metadata snapshot does not exist yet")
                version = q.as_of_version
            found = c.execute(
                """SELECT id,kind,session,entity,predicate,value,observed,source,evidence,committed,prefix,v,expires
                FROM records WHERE session=? AND entity=? AND predicate=? AND kind!='proposal'
                AND observed<=? AND committed<=? AND prefix<=? AND v<=?
                ORDER BY observed DESC,prefix DESC,v DESC,id DESC LIMIT ?""",
                (
                    q.session,
                    q.entity,
                    q.predicate,
                    q.as_of_ns,
                    q.as_of_ns,
                    q.through_seq,
                    version,
                    limit + 1,
                ),
            ).fetchall()
            cursor = c.execute(
                CURSOR_SQL + " AND committed<=? AND prefix<=? AND v<=?",
                (q.session, writer, q.as_of_ns, q.through_seq, version),
            ).fetchone()[0]
        output = tuple(
            Record(
                i,
                k,
                Proposal(s, e, p, json.loads(v), t, src, tuple(json.loads(ids))),
                ct,
                cs,
                ver,
                exp,
            )
            for i, k, s, e, p, v, t, src, ids, ct, cs, ver, exp in found[:limit]
        )
        return version, cursor, output, len(found) > limit

    def commit(self, items, *, expected, committed_ns, committed_seq, progress=None):
        with self.connection() as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute(VERSION_SQL).fetchone()[0]
            if expected is not None and old != expected:
                raise RevisionConflict("metadata snapshot advanced")
            new = old + 1
            changed = False
            ids = []
            for kind, p, expiry in items:
                # Idempotent retry of the same semantic revision. Re-observation with new evidence is distinct.
                key = record_id(kind, p, expiry)
                n = c.execute(
                    """INSERT OR IGNORE INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        key,
                        kind,
                        p.session,
                        p.entity,
                        p.predicate,
                        canonical(p.value).decode(),
                        p.observed_ns,
                        p.source,
                        canonical(p.evidence).decode(),
                        committed_ns,
                        committed_seq,
                        new,
                        expiry,
                    ),
                ).rowcount
                ids.append(key)
                changed = changed or bool(n)
            if progress is not None:
                s, w, pos = progress
                if pos > c.execute(CURSOR_SQL, (s, w)).fetchone()[0]:
                    c.execute(
                        "INSERT INTO progress VALUES(?,?,?,?,?,?)",
                        (s, w, pos, committed_ns, committed_seq, new),
                    )
                    changed = True
            if changed:
                c.execute("UPDATE meta SET v=? WHERE id=1", (new,))
            c.commit()
            return tuple(ids), new if changed else old
