"""Smoke tests for the mcp_sentinel package."""

import importlib


def test_package_importable() -> None:
    """Package can be imported without errors."""
    mod = importlib.import_module("mcp_sentinel")
    assert mod is not None


def test_version_set() -> None:
    """Package exposes a non-empty version string."""
    import mcp_sentinel

    assert isinstance(mcp_sentinel.__version__, str)
    assert len(mcp_sentinel.__version__) > 0
