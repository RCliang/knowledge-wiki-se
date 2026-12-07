import os
from typing import Annotated, Literal

from croniter import croniter
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Token = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]+$")]


class WikiSpace(BaseModel):
    type: Literal["wiki_space"]
    space_id: Token
    root_node_token: Token | None = None
    recursive: bool = True


class DriveFolder(BaseModel):
    type: Literal["drive_folder"]
    folder_token: Token
    recursive: bool = True


class DocList(BaseModel):
    type: Literal["doc_list"]
    tokens: list[Token]


class Feishu(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app_id: str = ""
    app_secret: str = ""
    verification_token: str = ""
    sources: list[Annotated[WikiSpace | DriveFolder | DocList, Field(discriminator="type")]] = []


class SyncSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    poll_interval_minutes: float = Field(60, gt=0)
    debounce_seconds: float = Field(600, ge=0)
    full_organize_cron: str = "0 3 * * 0"
    feishu: Feishu = Feishu()

    @field_validator("full_organize_cron")
    @classmethod
    def cron(cls, value):
        if len(value.split()) != 5 or not croniter.is_valid(value):
            raise ValueError("expected a five-field cron expression")
        return value


def credential(value: str) -> str:
    if value.startswith("$" + "{") and value.endswith("}"):
        return os.environ.get(value[2:-1], "")
    return value
