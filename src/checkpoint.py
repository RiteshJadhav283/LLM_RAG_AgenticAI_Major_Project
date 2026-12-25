"""Durable SQLite-backed LangGraph checkpointer for crash-resilient workflow execution."""
import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterator, Sequence

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)

DEFAULT_DB = Path(__file__).resolve().parents[1] / "runtime" / "shiftcare.db"
_WRITE_LOCK = threading.Lock()


class SQLiteCheckpointSaver(BaseCheckpointSaver):
    """Persist LangGraph checkpoints and pending writes in a dedicated SQLite file."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        super().__init__()
        self._explicit_path = Path(db_path) if db_path else None

    def _connect(self) -> sqlite3.Connection:
        base = self._explicit_path or Path(os.getenv("SHIFTCARE_DB", DEFAULT_DB))
        path = base if self._explicit_path else base.with_suffix(".checkpoints.db")
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS lg_checkpoints (
                thread_id TEXT NOT NULL,
                checkpoint_ns TEXT NOT NULL DEFAULT '',
                checkpoint_id TEXT NOT NULL,
                parent_checkpoint_id TEXT,
                type TEXT,
                checkpoint BLOB,
                metadata BLOB,
                PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
            );
            CREATE TABLE IF NOT EXISTS lg_writes (
                thread_id TEXT NOT NULL,
                checkpoint_ns TEXT NOT NULL DEFAULT '',
                checkpoint_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                idx INTEGER NOT NULL,
                channel TEXT NOT NULL,
                type TEXT,
                value BLOB,
                PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
            );
            """
        )
        return conn

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        configurable = config.get("configurable", {})
        thread_id = configurable.get("thread_id")
        if not thread_id:
            return None
        ns = configurable.get("checkpoint_ns", "")
        cid = configurable.get("checkpoint_id")

        with self._connect() as conn:
            if cid:
                row = conn.execute(
                    "SELECT checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata "
                    "FROM lg_checkpoints WHERE thread_id=? AND checkpoint_ns=? AND checkpoint_id=?",
                    (thread_id, ns, cid),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata "
                    "FROM lg_checkpoints WHERE thread_id=? AND checkpoint_ns=? "
                    "ORDER BY rowid DESC LIMIT 1",
                    (thread_id, ns),
                ).fetchone()
            if not row:
                return None

            ckpt_id, parent_id, ctype, cbytes, mbytes = row
            checkpoint = self.serde.loads_typed((ctype, cbytes))
            metadata = json.loads(mbytes.decode("utf-8")) if mbytes else {}
            write_rows = conn.execute(
                "SELECT task_id, channel, type, value FROM lg_writes "
                "WHERE thread_id=? AND checkpoint_ns=? AND checkpoint_id=? ORDER BY idx ASC",
                (thread_id, ns, ckpt_id),
            ).fetchall()
            pending_writes = [
                (tid, ch, self.serde.loads_typed((wtype, wval)))
                for tid, ch, wtype, wval in write_rows
            ]

        return CheckpointTuple(
            config={"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": ckpt_id}},
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=(
                {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": parent_id}}
                if parent_id
                else None
            ),
            pending_writes=pending_writes,
        )

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        if not config:
            return
        thread_id = config.get("configurable", {}).get("thread_id")
        if not thread_id:
            return
        ns = config.get("configurable", {}).get("checkpoint_ns", "")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT checkpoint_id FROM lg_checkpoints WHERE thread_id=? AND checkpoint_ns=? ORDER BY rowid DESC",
                (thread_id, ns),
            ).fetchall()
        count = 0
        for (cid,) in rows:
            if limit is not None and count >= limit:
                break
            tup = self.get_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": cid}})
            if tup is not None:
                count += 1
                yield tup

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        configurable = config["configurable"]
        thread_id = configurable["thread_id"]
        ns = configurable.get("checkpoint_ns", "")
        parent_id = configurable.get("checkpoint_id")
        ctype, cbytes = self.serde.dumps_typed(checkpoint)
        mbytes = json.dumps(metadata, default=str).encode("utf-8")
        with _WRITE_LOCK, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO lg_checkpoints "
                "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (thread_id, ns, checkpoint["id"], parent_id, ctype, cbytes, mbytes),
            )
            conn.commit()
        return {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": checkpoint["id"]}}

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        configurable = config["configurable"]
        thread_id = configurable["thread_id"]
        ns = configurable.get("checkpoint_ns", "")
        cid = configurable["checkpoint_id"]
        with _WRITE_LOCK, self._connect() as conn:
            for idx, (channel, value) in enumerate(writes):
                wtype, wbytes = self.serde.dumps_typed(value)
                conn.execute(
                    "INSERT OR REPLACE INTO lg_writes "
                    "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, value) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (thread_id, ns, cid, task_id, idx, channel, wtype, wbytes),
                )
            conn.commit()
