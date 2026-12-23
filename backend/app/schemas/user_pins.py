from typing import Literal

from pydantic import BaseModel, Field, field_validator

PinKind = Literal["favourites", "recents"]
PinType = Literal["project", "test_case", "defect", "test_run", "requirement"]

# Same caps as the browser (frontend/src/lib/pinnedItems.ts).
MAX_ITEMS: dict[str, int] = {"favourites": 30, "recents": 8}


class PinItem(BaseModel):
    type: PinType
    id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=500)
    at: int = Field(ge=0)

    @field_validator("url")
    @classmethod
    def _in_app_path(cls, v: str) -> str:
        # A tampered entry must never become an off-site link.
        if not v.startswith("/") or v.startswith("//") or "\\" in v:
            raise ValueError("url must be an in-app path")
        return v


class PinListRequest(BaseModel):
    items: list[PinItem]


class PinListsOut(BaseModel):
    favourites: list[PinItem]
    recents: list[PinItem]
