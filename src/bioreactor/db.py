"""Thin wrapper over the embedded TuringDB engine.

TuringDB has a git-like versioning model. Writing data is a multi-step
"change" ceremony:

    new_change()  ->  CREATE / SET ...  ->  COMMIT  ->  CHANGE SUBMIT  ->  checkout(main)

This module hides that ceremony behind three intent-revealing methods:

  * ``commit(queries)``  - run writes and merge them into ``main`` (a normal commit).
  * ``branch(queries)``  - run writes, commit them, but DO NOT merge into ``main``;
                           returns the change id so it can be checked out later.
                           This is how we model competing "scenarios".
  * ``read(query, on)``  - run a read-only MATCH against ``main`` or a branch.

Two facts about the embedded Cypher subset that shape everything here, both
verified against turingdb 1.34.0:

  * Nodes created in a change are NOT visible to a ``MATCH`` later in the *same*
    change. So node creation and edge creation must live in separate commits
    (seed nodes first, then wire edges). ``seed_graph`` in model.py relies on this.
  * After ``CHANGE SUBMIT`` you must ``checkout(change="main")`` to clear the
    active change before starting the next one.
"""

from __future__ import annotations

import contextlib
import os
import sys
from typing import Iterable

import pandas as pd
from turingdb import TuringDB


# The embedded engine can only be initialised once per process (a second
# TuringDB(type="embedded") raises "Could not initialize system event handler").
# We therefore cache a single engine and let every Database share it, switching
# between graphs with set_graph.
_ENGINE: TuringDB | None = None


@contextlib.contextmanager
def _mute_engine_logs():
    """Silence the embedded engine's [info] chatter (it writes to OS fd 1)."""
    sys.stdout.flush()
    saved = os.dup(1)
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.close(devnull)
    try:
        yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


class Database:
    """A versioned graph, scoped to a single named graph in the embedded engine."""

    def __init__(self, graph: str = "bioprocess", quiet: bool = True):
        self.graph = graph
        self._quiet = quiet
        global _ENGINE
        with self._maybe_mute():
            if _ENGINE is None:
                _ENGINE = TuringDB(type="embedded")
            self._db = _ENGINE
            try:
                # create_graph both creates and loads a fresh graph
                self._db.create_graph(graph)
            except Exception:
                # already exists on disk from a previous run: load it into the
                # session (create_graph does not load an existing graph)
                self._db.load_graph(graph, raise_if_loaded=False)
            self._db.set_graph(graph)

    def _maybe_mute(self):
        return _mute_engine_logs() if self._quiet else contextlib.nullcontext()

    # -- low level -----------------------------------------------------------

    def _run(self, query: str) -> pd.DataFrame:
        with self._maybe_mute():
            return self._db.query(query)

    # -- write ceremonies ----------------------------------------------------

    def commit(self, queries: Iterable[str]) -> None:
        """Run writes and merge them into ``main`` as one commit."""
        with self._maybe_mute():
            self._db.new_change()
            for q in queries:
                self._db.query(q)
            self._db.query("COMMIT")
            self._db.query("CHANGE SUBMIT")
            self._db.checkout(change="main")

    def branch(self, queries: Iterable[str]) -> int:
        """Run writes on a new change, commit them, but leave them off ``main``.

        Returns the change id, which behaves like a branch name you can read
        from later via ``read(query, on=<id>)``.
        """
        with self._maybe_mute():
            change_id = self._db.new_change()
            for q in queries:
                self._db.query(q)
            self._db.query("COMMIT")
            # deliberately NO `CHANGE SUBMIT`: this keeps it as a side branch
            self._db.checkout(change="main")
        return change_id

    def clear(self) -> None:
        """Detach-delete every node so the demo is idempotent on a fixed graph."""
        self.commit(["MATCH (n) DETACH DELETE n"])

    # -- read ----------------------------------------------------------------

    def read(self, query: str, on: int | str = "main") -> pd.DataFrame:
        """Read against ``main`` (default) or a branch produced by ``branch``."""
        with self._maybe_mute():
            self._db.checkout(change=on)
            df = self._db.query(query)
            self._db.checkout(change="main")
        return df
