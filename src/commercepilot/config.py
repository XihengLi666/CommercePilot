import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    public_fixtures: Path = Path("fixtures/public")
    history_path: Path = Path(".commercepilot/history.sqlite3")
    database_host: str | None = None
    model: str | None = None
    model_base_url: str | None = None
    model_api_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            public_fixtures=Path(os.getenv("COMMERCEPILOT_PUBLIC_FIXTURES", "fixtures/public")),
            history_path=Path(
                os.getenv("COMMERCEPILOT_HISTORY_PATH", ".commercepilot/history.sqlite3")
            ),
            database_host=os.getenv("COMMERCEPILOT_DATABASE_HOST") or None,
            model=os.getenv("COMMERCEPILOT_MODEL") or None,
            model_base_url=os.getenv("COMMERCEPILOT_MODEL_BASE_URL") or None,
            model_api_key=os.getenv("COMMERCEPILOT_MODEL_API_KEY") or None,
        )
