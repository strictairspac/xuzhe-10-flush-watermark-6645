from dataclasses import asdict

from src.domain.dirty import DirtySet
from src.domain.inputs import Window
from src.domain.retention import reclaim_before


def flush(dirty: DirtySet, durable_lsn: int, window: Window) -> dict:
    initial_watermark = reclaim_before(durable_lsn, dirty)
    ready, blocked = [], []
    for page in dirty.ordered():
        if page.page_lsn <= durable_lsn:
            ready.append(page)
        else:
            blocked.append(page)
    written, deferred = ready[:window.page_budget], ready[window.page_budget:]
    dirty.mark_flushed(written)
    return {
        "label": window.label,
        "durable_lsn": durable_lsn,
        "budget": window.page_budget,
        "unused_budget": window.page_budget - len(written),
        "flushed": [asdict(page) for page in written],
        "waiting_for_log": [asdict(page) for page in blocked],
        "waiting_for_budget": [asdict(page) for page in deferred],
        "watermark_before": initial_watermark,
        "watermark_after": reclaim_before(durable_lsn, dirty),
    }
