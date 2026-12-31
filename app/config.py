"""Settings from environment variables (documented in README.md)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./data/tellerblick.db"
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "openai/gpt-6-luna"
    # With a known weight the kind of food decides, and this model recognizes it better (measured, see README)
    openrouter_model_weighed: str = "anthropic/claude-haiku-5.5"
    # false: OpenRouter only routes to providers that do not store or train on the pictures
    openrouter_data_collection: bool = False
    max_analyses_per_day: int = 40
    # Header with the login name, set by a reverse proxy (for example Remote-User). Empty: one single user.
    auth_header: str = ""
    # One person with several logins shares one diary: "login=name,other-login=name"
    user_aliases: str = ""
    timezone: str = "Europe/Berlin"
    max_upload_mb: int = 15
    # Reminders on the phone. The push services want an address they can turn to: "mailto:..." or a website.
    reminders: bool = True
    push_contact: str = "https://github.com/DominikLudwig1995/Tellerblick"

    @property
    def aliases(self) -> dict[str, str]:
        pairs = (part.partition("=") for part in self.user_aliases.lower().split(","))
        return {login.strip(): name.strip() for login, _, name in pairs if login.strip() and name.strip()}

    def model_for(self, note: str) -> str:
        return self.openrouter_model_weighed if "gewogen" in note.lower() else self.openrouter_model

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def _bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def load(env: dict[str, str] | None = None) -> Settings:
    """An empty variable counts as not set, so a compose file can pass everything through."""
    source = os.environ if env is None else env
    values: dict[str, object] = {}
    for name, default in Settings().__dict__.items():
        raw = source.get(name.upper(), "").strip()
        if not raw:
            continue
        if isinstance(default, bool):
            values[name] = _bool(raw)
        elif isinstance(default, int):
            values[name] = int(raw)
        else:
            values[name] = raw
    return Settings(**values)  # type: ignore[arg-type]
