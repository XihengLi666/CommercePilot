import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    public_fixtures: Path = Path("fixtures/public")
    database_host: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            public_fixtures=Path(os.getenv("COMMERCEPILOT_PUBLIC_FIXTURES", "fixtures/public")),
            database_host=os.getenv("COMMERCEPILOT_DATABASE_HOST") or None,
        )
