from sqlalchemy import Engine

from src.domain.dirty import DirtySet
from src.domain.inputs import Payload, Sync, Write
from src.domain.retention import retention_report
from src.domain.scheduler import flush


def compute(payload: Payload, db: Engine) -> dict:
    dirty = DirtySet()
    written, durable, windows = 0, 0, []
    for event in payload.events:
        if isinstance(event, Write):
            written = event.lsn
            dirty.write(event.page, event.lsn)
        elif isinstance(event, Sync):
            durable = event.durable_lsn
        else:
            windows.append(flush(dirty, durable, event))
    return {
        "windows": windows,
        "handoff": retention_report(durable, written, dirty),
        "total_flushes": sum(len(window["flushed"]) for window in windows),
    }
