"""Configuration loaded from environment variables."""
from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SAUNTER_",
        env_file=".env",
        env_file_encoding="utf-8",
    )

    # The single configured project for v1.
    project_root: Path = Field(..., description="Absolute path to the repo root.")
    project_parent: Path | None = Field(
        default=None,
        description="Parent dir for read-only access (siblings like data/). Defaults to project_root.parent.",
    )

    # claude CLI
    claude_binary: str = Field(default="claude", description="Path/name of the claude CLI.")
    claude_timeout_seconds: int = Field(default=600, description="Hard cap per dispatch.")

    # Network — bind only to Tailscale interface in production
    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8765)

    # Storage
    db_path: Path = Field(default=Path.home() / ".saunter" / "saunter.db")

    # Anthropic API key for the formulate step (separate from claude CLI auth).
    anthropic_api_key: str = Field(default="", description="For prompt-formulation calls.")
    formulate_model: str = Field(default="claude-sonnet-4-6")

    # Auth — shared bearer token between claude.ai MCP and bridge.
    bearer_token: str = Field(..., description="Random secret, sent as Authorization: Bearer.")

    def resolved_parent(self) -> Path:
        return self.project_parent or self.project_root.parent


def load_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
