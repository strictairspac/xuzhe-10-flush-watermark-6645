from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing_extensions import Self


Lsn = Annotated[int, Field(strict=True, ge=1, le=1_000_000_000)]
Page = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9-]{0,23}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Write(Strict):
    kind: Literal["write"]
    page: Page
    lsn: Lsn


class Sync(Strict):
    kind: Literal["sync"]
    durable_lsn: Lsn


class Window(Strict):
    kind: Literal["window"]
    label: Annotated[str, Field(min_length=1, max_length=48)]
    page_budget: Annotated[int, Field(strict=True, ge=0, le=100)]


Event = Annotated[Write | Sync | Window, Field(discriminator="kind")]


class Payload(Strict):
    events: Annotated[list[Event], Field(min_length=2, max_length=500)]

    @model_validator(mode="after")
    def event_order(self) -> Self:
        written, durable, window_names = 0, 0, set()
        for event in self.events:
            if isinstance(event, Write):
                if event.lsn <= written:
                    raise ValueError("write LSN must strictly increase")
                written = event.lsn
            elif isinstance(event, Sync):
                if not durable <= event.durable_lsn <= written:
                    raise ValueError("sync LSN must be monotonic and already written")
                durable = event.durable_lsn
            else:
                if event.label in window_names:
                    raise ValueError("window labels must be unique")
                window_names.add(event.label)
        if not written or not window_names:
            raise ValueError("at least one write and one window are required")
        return self
