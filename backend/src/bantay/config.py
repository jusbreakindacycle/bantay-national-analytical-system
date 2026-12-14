"""Environment configuration with a fail-closed default."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Settings:
    environment: str
    database_url: str

    @property
    def synthetic_mode(self) -> bool:
        return self.environment == "synthetic"

    @classmethod
    def from_environment(cls) -> Settings:
        return cls(
            environment=os.getenv("BANTAY_ENV", "disabled").strip().lower(),
            database_url=os.getenv(
                "DATABASE_URL", "sqlite+pysqlite:///./bantay.synthetic.db"
            ),
        )
