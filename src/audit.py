"""Append-only application audit trail; filesystem owners can still alter it."""
import os
from pathlib import Path
from src.schemas import AuditEntry

AUDIT_PATH = Path(__file__).resolve().parents[1] / 'data' / 'audit_log.jsonl'


def append_audit_entry(entry: AuditEntry, path: Path = AUDIT_PATH) -> None:
    """Append one validated event as one JSON line, failing on write errors."""
    entry = AuditEntry.model_validate(entry)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (entry.model_dump_json() + '\n').encode('utf-8')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if os.write(fd, data) != len(data):
            raise OSError('Incomplete audit write')
        os.fsync(fd)
    finally:
        os.close(fd)
