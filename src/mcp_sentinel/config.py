"""Config loading for sentinel.toml."""

import tomllib
from pathlib import Path

from pydantic import BaseModel, Field


class ServerConfig(BaseModel):
    """A single upstream MCP server entry."""

    name: str
    command: list[str]


class SentinelConfig(BaseModel):
    """Operational settings for the proxy."""

    audit_log: Path = Field(default=Path("./audit.jsonl"))
    provenance_min_match_length: int = Field(default=30, ge=1)


class Config(BaseModel):
    """Top-level configuration loaded from sentinel.toml."""

    sentinel: SentinelConfig = Field(default_factory=SentinelConfig)
    servers: list[ServerConfig]


def load_config(path: Path) -> Config:
    """Load and validate a sentinel.toml file."""
    with open(path, "rb") as f:
        data = tomllib.load(f)
    return Config.model_validate(data)
