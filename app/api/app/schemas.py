"""Request bodies. Responses are built by serializers.py (to control the datetime format)."""
import json
import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, field_validator, model_validator

# Always used with fullmatch (a trailing newline must not pass, spec C15).
COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}")
SLUG_RE = re.compile(r"[a-z0-9-]{1,64}")
INT32_MAX = 2**31 - 1
MIN_YEAR, MAX_YEAR = 2000, 2100  # accepted range for client-supplied datetimes (spec C15)


def _no_nul(v: str) -> str:
    # Postgres text cannot hold NUL bytes; reject them here instead of failing with a 500.
    if "\x00" in v:
        raise ValueError("NUL characters are not allowed")
    return v

EVENT_TYPES = {
    "kickoff", "goal", "shot", "shot_on_target", "corner", "foul",
    "yellow", "red", "sub", "half_time", "full_time", "possession", "commentary",
}
TEAM_OPTIONAL = {"commentary"}  # v2: team may be set or null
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
        v = _no_nul(v.strip())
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


SHORT_RE = re.compile(r"[A-Z]{3}")
FORM_RE = re.compile(r"[WDL]{5}")
FORMATION_RE = re.compile(r"[0-9]+(-[0-9]+)+")
MAX_TEXT = 200


def _text(v: str, limit: int = MAX_TEXT) -> str:
    v = _no_nul(v)
    if len(v) > limit:
        raise ValueError(f"must be at most {limit} characters")
    return v


class PlayerIn(BaseModel):
    number: int
    name: str
    pos: Literal["GK", "DF", "MF", "FW"]

    @field_validator("number")
    @classmethod
    def check_number(cls, v: int) -> int:
        if not 1 <= v <= 99:
            raise ValueError("number must be 1-99")
        return v

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        v = _text(v, 80)
        if not v.strip():
            raise ValueError("name must not be empty")
        return v


class LineupIn(BaseModel):
    formation: str
    players: list[PlayerIn]
    bench: list[PlayerIn] = []

    @field_validator("formation")
    @classmethod
    def check_formation(cls, v: str) -> str:
        if not FORMATION_RE.fullmatch(v) or len(v) > 16:
            raise ValueError("formation must look like 4-3-3")
        return v

    @field_validator("players")
    @classmethod
    def check_players(cls, v: list) -> list:
        if len(v) != 11:
            raise ValueError("players must have exactly 11 entries")
        return v

    @field_validator("bench")
    @classmethod
    def check_bench(cls, v: list) -> list:
        if len(v) > 9:
            raise ValueError("bench must have 0-9 entries")
        return v


class LineupsIn(BaseModel):
    home: LineupIn
    away: LineupIn


class WeatherIn(BaseModel):
    temp_c: int
    condition: str

    @field_validator("temp_c")
    @classmethod
    def check_temp(cls, v: int) -> int:
        if not -100 <= v <= 100:
            raise ValueError("temp_c must be -100..100")
        return v

    @field_validator("condition")
    @classmethod
    def check_condition(cls, v: str) -> str:
        return _text(v, 80)


class HeadToHeadIn(BaseModel):
    home_wins: int
    draws: int
    away_wins: int

    @field_validator("home_wins", "draws", "away_wins")
    @classmethod
    def check_count(cls, v: int) -> int:
        if not 0 <= v <= INT32_MAX:
            raise ValueError("must be >= 0")
        return v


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
    # v2 optional fields (spec 15.3); absent -> null
    home_short: str | None = None
    away_short: str | None = None
    venue: str | None = None
    attendance: int | None = None
    referee: str | None = None
    weather: WeatherIn | None = None
    home_form: str | None = None
    away_form: str | None = None
    head_to_head: HeadToHeadIn | None = None
    tagline: str | None = None
    lineups: LineupsIn | None = None

    @field_validator("home_short", "away_short")
    @classmethod
    def check_short(cls, v: str | None) -> str | None:
        if v is not None and not SHORT_RE.fullmatch(v):
            raise ValueError("must be 3 upper-case letters")
        return v

    @field_validator("home_form", "away_form")
    @classmethod
    def check_form(cls, v: str | None) -> str | None:
        if v is not None and not FORM_RE.fullmatch(v):
            raise ValueError("form must be exactly 5 of W/D/L")
        return v

    @field_validator("venue", "referee")
    @classmethod
    def check_opt_text(cls, v: str | None) -> str | None:
        return None if v is None else _text(v)

    @field_validator("tagline")
    @classmethod
    def check_tagline(cls, v: str | None) -> str | None:
        return None if v is None else _text(v, 140)

    @field_validator("attendance")
    @classmethod
    def check_attendance(cls, v: int | None) -> int | None:
        if v is not None and not 0 <= v <= INT32_MAX:
            raise ValueError("attendance must be >= 0")
        return v

    @field_validator("slug")
    @classmethod
    def check_slug(cls, v: str) -> str:
        if not SLUG_RE.fullmatch(v):
            raise ValueError("slug must match ^[a-z0-9-]{1,64}$")
        return v

    @field_validator("home_color", "away_color")
    @classmethod
    def check_color(cls, v: str) -> str:
        if not COLOR_RE.fullmatch(v):
            raise ValueError("color must be #RRGGBB")
        return v

    @field_validator("title", "home_team", "away_team", "competition")
    @classmethod
    def check_text(cls, v: str) -> str:
        return _no_nul(v)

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
    text: str | None = None

    @field_validator("text")
    @classmethod
    def check_text_line(cls, v: str | None) -> str | None:
        return None if v is None else _text(v, 200)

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

    @field_validator("player")
    @classmethod
    def check_player(cls, v: str | None) -> str | None:
        return None if v is None else _no_nul(v)

    @field_validator("detail")
    @classmethod
    def check_detail(cls, v: dict) -> dict:
        try:
            dumped = json.dumps(v, allow_nan=False)  # NaN/Infinity aren't valid JSON for jsonb
        except ValueError:
            raise ValueError("detail must not contain NaN or Infinity")
        if "\\u0000" in dumped:  # jsonb rejects \u0000 too
            raise ValueError("NUL characters are not allowed")
        return v

    @model_validator(mode="after")
    def check_team_and_detail(self):
        if self.type in TEAM_REQUIRED and self.team is None:
            raise ValueError(f"team is required for {self.type}")
        if self.type not in TEAM_REQUIRED and self.type not in TEAM_OPTIONAL and self.team is not None:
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

    @field_validator("starts_at")
    @classmethod
    def check_range(cls, v: datetime) -> datetime:
        try:
            year = v.astimezone(timezone.utc).year if v.tzinfo else v.year  # naive means UTC
        except OverflowError:
            year = v.year
        if not MIN_YEAR <= year <= MAX_YEAR:
            raise ValueError(f"starts_at must be within years {MIN_YEAR}-{MAX_YEAR}")
        return v


class ExtendIn(BaseModel):
    broadcasts: list[ExtendItem]
