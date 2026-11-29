from src.domain.dirty import DirtySet


def reclaim_before(durable_lsn: int, dirty: DirtySet) -> int:
    """Return an exclusive LSN bound, even when written LSN values contain gaps."""
    cap = durable_lsn + 1
    earliest = min((page.rec_lsn for page in dirty.pages.values()), default=cap)
    return min(cap, earliest)


def retention_report(durable_lsn: int, highest_write: int, dirty: DirtySet) -> dict:
    return {
        "durable_lsn": durable_lsn,
        "highest_write_lsn": highest_write,
        "reclaim_lsn_exclusive": reclaim_before(durable_lsn, dirty),
        "dirty_pages": dirty.status(),
    }
