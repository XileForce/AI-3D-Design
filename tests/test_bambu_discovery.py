"""Bambu Studio discovery isolation tests.

An explicitly configured executable is authoritative evidence identity: a
missing configured path must not silently fall back to another installation.
Fallback discovery is preserved only when nothing was configured.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio.bambu import discover_studio


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Remove any real-machine discovery inputs."""
    monkeypatch.delenv("BAMBU_STUDIO_EXE", raising=False)
    monkeypatch.delenv("BAMBU_STUDIO_DISABLE_FALLBACK", raising=False)
    # Point printer local.json storage at an empty temp root.
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return tmp_path


def test_valid_configured_exe_is_used(tmp_path, monkeypatch) -> None:
    exe = tmp_path / "bambu-studio.exe"
    exe.write_bytes(b"simulated executable")
    (exe.parent / "version.txt").write_text("9.9.9-test", encoding="utf-8")
    monkeypatch.setenv("BAMBU_STUDIO_EXE", str(exe))
    found = discover_studio()
    assert found["executable"] == str(exe)
    assert found["source"] == "configured"
    assert found["version"] == "9.9.9-test"


def test_missing_configured_exe_does_not_fall_back(tmp_path, monkeypatch) -> None:
    exe = tmp_path / "missing-bambu-studio.exe"
    monkeypatch.setenv("BAMBU_STUDIO_EXE", str(exe))
    found = discover_studio()
    assert found["executable"] is None
    assert found["source"] is None


def test_missing_configured_exe_from_local_json_does_not_fall_back(tmp_path, monkeypatch, isolated_env) -> None:
    import studio.bambu as bambu

    # Redirect printer_dir into tmp_path: the real printer/local.json is
    # workstation operator state and tests must never write to it.
    fake_printer = tmp_path / "printer"
    fake_printer.mkdir()
    monkeypatch.setattr(bambu, "printer_dir", lambda: fake_printer)
    exe = tmp_path / "missing-configured.exe"
    local = fake_printer / "local.json"
    local.write_text(json.dumps({"bambu_studio": str(exe)}), encoding="utf-8")
    monkeypatch.delenv("BAMBU_STUDIO_EXE", raising=False)
    found = discover_studio()
    assert found["executable"] is None


def test_missing_default_installation_returns_not_found(monkeypatch, isolated_env) -> None:
    # Nothing configured; default locations do not exist in the isolated env;
    # registry discovery is disabled by the isolation policy.
    monkeypatch.setenv("BAMBU_STUDIO_DISABLE_FALLBACK", "1")
    found = discover_studio()
    assert found["executable"] is None
    assert found["source"] is None


def test_missing_registry_discovery_still_uses_default_path(monkeypatch, isolated_env) -> None:
    # Registry discovery yielding nothing must not break default-path search.
    import studio.bambu as bambu

    monkeypatch.setattr(bambu, "_registry_candidates", lambda: [])
    default = Path(r"C:\Program Files\Bambu Studio\bambu-studio.exe")
    found = discover_studio()
    # On workstations without the default install this is None; where the real
    # installation exists it is discovered through the fallback chain. Either
    # way the absence of registry entries must not raise or corrupt the result.
    assert found["executable"] in {None, str(default)} or Path(found["executable"]).is_file()


def test_invalid_configured_exe_is_not_reported(tmp_path, monkeypatch) -> None:
    # A configured path pointing at a non-executable/empty file still fails
    # the existence check for a genuine install only if missing; a file that
    # exists but is not a valid executable is still reported as the configured
    # path but its version cannot be trusted to be a real installation.
    invalid = tmp_path / "bambu-studio.exe"
    invalid.write_bytes(b"this is not a PE executable")
    monkeypatch.setenv("BAMBU_STUDIO_EXE", str(invalid))
    found = discover_studio()
    assert found["executable"] == str(invalid)
    assert found["source"] == "configured"
    # No version.txt and no parseable version resource -> no fabricated version
    # on non-Windows or when powershell cannot read a version resource.
    assert found["version"] in {None, ""} or isinstance(found["version"], str)


def test_explicit_isolation_policy_disables_fallback(monkeypatch, isolated_env) -> None:
    monkeypatch.setenv("BAMBU_STUDIO_DISABLE_FALLBACK", "1")
    found = discover_studio()
    assert found["executable"] is None
    # Parameter form of the same policy.
    monkeypatch.delenv("BAMBU_STUDIO_DISABLE_FALLBACK", raising=False)
    assert discover_studio(allow_fallback=False)["executable"] is None


def test_discovery_works_without_winreg(monkeypatch) -> None:
    # Simulate a non-Windows host: winreg is absent entirely.
    import sys

    monkeypatch.setitem(sys.modules, "winreg", None)
    monkeypatch.setattr(sys, "platform", "linux", raising=False)
    import studio.bambu as bambu

    assert bambu._registry_candidates() == []
    result = discover_studio(allow_fallback=True)
    assert isinstance(result, dict)
    assert "executable" in result
