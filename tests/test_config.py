"""Tests for sentinel.toml config loading."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from mcp_sentinel.config import Config, ServerConfig, SentinelConfig, load_config


def test_server_config_requires_name_and_command() -> None:
    with pytest.raises(ValidationError):
        ServerConfig.model_validate({})


def test_server_config_valid() -> None:
    s = ServerConfig(name="gmail", command=["npx", "@modelcontextprotocol/server-gmail"])
    assert s.name == "gmail"
    assert s.command == ["npx", "@modelcontextprotocol/server-gmail"]


def test_sentinel_config_defaults() -> None:
    s = SentinelConfig()
    assert s.audit_log == Path("./audit.jsonl")
    assert s.provenance_min_match_length == 30


def test_provenance_min_match_length_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        SentinelConfig(provenance_min_match_length=0)


def test_config_requires_servers() -> None:
    with pytest.raises(ValidationError):
        Config.model_validate({})


def test_config_uses_sentinel_defaults_when_omitted() -> None:
    config = Config.model_validate(
        {"servers": [{"name": "gmail", "command": ["npx", "server-gmail"]}]}
    )
    assert config.sentinel.provenance_min_match_length == 30
    assert config.sentinel.audit_log == Path("./audit.jsonl")


def test_load_config_from_file(tmp_path: Path) -> None:
    toml_file = tmp_path / "sentinel.toml"
    toml_file.write_text(
        """
[sentinel]
audit_log = "./audit.jsonl"
provenance_min_match_length = 50

[[servers]]
name = "gmail"
command = ["npx", "@modelcontextprotocol/server-gmail"]

[[servers]]
name = "slack"
command = ["npx", "@modelcontextprotocol/server-slack"]
"""
    )
    config = load_config(toml_file)
    assert config.sentinel.provenance_min_match_length == 50
    assert len(config.servers) == 2
    assert config.servers[0].name == "gmail"
    assert config.servers[1].name == "slack"


def test_load_config_sentinel_section_optional(tmp_path: Path) -> None:
    toml_file = tmp_path / "sentinel.toml"
    toml_file.write_text(
        """
[[servers]]
name = "github"
command = ["npx", "@modelcontextprotocol/server-github"]
"""
    )
    config = load_config(toml_file)
    assert config.sentinel.provenance_min_match_length == 30


def test_load_config_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nonexistent.toml")
