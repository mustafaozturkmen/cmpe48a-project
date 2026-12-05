"""Request bodies. Responses are built by serializers.py (to control the datetime format)."""
import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, field_validator, model_validator

COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
SLUG_RE = re.compile(r"^[a-z0-9-]{1,64}$")
INT32_MAX = 2**31 - 1

EVENT_TYPES = {
    "kickoff", "goal", "shot", "shot_on_target", "corner", "foul",
    "yellow", "red", "sub", "half_time", "full_time", "possession",
}
TEAM_REQUIRED = {"goal", "shot", "shot_on_target", "corner", "foul", "yellow", "red", "sub"}


class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    display_name: str

    @field_validator("email")
    @classmethod
    def lower_email(cls, v: str) -> str:
        return v.lower()

    @field_validator("password")
    @classmethod
    def check_password(cls, v: str) -> str:
        if not 8 <= len(v) <= 128:
            raise ValueError("password must be 8-128 characters")
        return v

    @field_validator("display_name")
    @classmethod
    def check_display_name(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= 40:
            raise ValueError("display_name must be 1-40 characters after stripping")
        return v


class LoginIn(BaseModel):
    email: str
    password: str


class PurchaseIn(BaseModel):
    card_number: str

    @field_validator("card_number")
    @classmethod
    def check_card(cls, v: str) -> str:
        digits = v.replace(" ", "")
        if not (digits.isascii() and digits.isdigit() and 12 <= len(digits) <= 19):
            raise ValueError("card_number must be 12-19 digits")
        return digits


class MetaIn(BaseModel):
    slug: str
    title: str
    home_team: str
    away_team: str
    home_color: str
    away_color: str
    competition: str
    duration_s: int
    price_cents: int

    @field_validator("slug")
    @classmethod
    def check_slug(cls, v: str) -> str:
        if not SLUG_RE.match(v):
            raise ValueError("slug must match ^[a-z0-9-]{1,64}$")
        return v

    @field_validator("home_color", "away_color")
    @classmethod
    def check_color(cls, v: str) -> str:
        if not COLOR_RE.match(v):
            raise ValueError("color must be #RRGGBB")
        return v

    @field_validator("duration_s", "price_cents")
    @classmethod
    def check_positive(cls, v: int) -> int:
        if not 0 < v <= INT32_MAX:
            raise ValueError("must be > 0 (and fit in 32 bits)")
        return v


class EventIn(BaseModel):
    video_t: float
    minute: int
    type: str
    team: Literal["home", "away"] | None = None
    player: str | None = None
    detail: dict[str, Any] = {}

    @field_validator("minute")
    @classmethod
    def check_minute(cls, v: int) -> int:
        if not 0 <= v <= 130:
            raise ValueError("minute must be 0-130")
        return v

    @field_validator("type")
    @classmethod
    def check_type(cls, v: str) -> str:
        if v not in EVENT_TYPES:
            raise ValueError(f"unknown event type {v!r}")
        return v

    @model_validator(mode="after")
    def check_team_and_detail(self):
        if self.type in TEAM_REQUIRED and self.team is None:
            raise ValueError(f"team is required for {self.type}")
        if self.type not in TEAM_REQUIRED and self.team is not None:
            raise ValueError(f"team must be null for {self.type}")
        if self.type == "possession":
            home = self.detail.get("home")
            if isinstance(home, bool) or not isinstance(home, (int, float)) or not 0 <= home <= 100:
                raise ValueError("possession needs detail.home in 0..100")
        return self


class MatchReadyIn(BaseModel):
    meta: MetaIn
    events: list[EventIn] = []

    @model_validator(mode="after")
    def check_video_t(self):
        for i, ev in enumerate(self.events):
            if not 0 <= ev.video_t <= self.meta.duration_s:
                raise ValueError(f"events[{i}].video_t must be within 0..duration_s")
        return self


class ExtendItem(BaseModel):
    match_id: int
    starts_at: datetime


class ExtendIn(BaseModel):
    broadcasts: list[ExtendItem]
