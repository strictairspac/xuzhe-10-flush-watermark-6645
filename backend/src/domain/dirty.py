from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class DirtyPage:
    page: str
    rec_lsn: int
    page_lsn: int


class DirtySet:
    def __init__(self):
        self.pages: dict[str, DirtyPage] = {}

    def write(self, page: str, lsn: int) -> None:
        earliest = self.pages[page].rec_lsn if page in self.pages else lsn
        self.pages[page] = DirtyPage(page, earliest, lsn)

    def ordered(self) -> list[DirtyPage]:
        return sorted(self.pages.values(), key=lambda value: (value.rec_lsn, value.page))

    def mark_flushed(self, pages: list[DirtyPage]) -> None:
        for page in pages:
            del self.pages[page.page]

    def status(self) -> list[dict]:
        return [asdict(page) for page in self.ordered()]
