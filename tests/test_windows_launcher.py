from __future__ import annotations

import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_one_batch_launcher_exposes_every_safe_and_production_action():
    batch_files = sorted(path.name for path in ROOT.glob("*.bat"))
    assert batch_files == ["Complete_Roll_Pull.bat"]

    launcher = (ROOT / batch_files[0]).read_text(encoding="utf-8")
    for action in ("check", "demo", "test", "report", "send", "positions"):
        assert f'if /I "%ROLL_ACTION%"=="{action}" goto {action}' in launcher
    for expected_call in (
        "-ListProducts",
        "-EmailMode display -Demo -RefreshPublicInDemo",
        "-EmailMode display",
        "-EmailMode none",
        "-EmailMode send",
        "-Positions",
    ):
        assert expected_call in launcher
    assert "Type SEND to continue" in launcher
    assert 'if /I not "%SEND_CONFIRMATION%"=="SEND"' in launcher


def test_windows_bootstrap_prefers_312_and_limits_supported_versions():
    bootstrap = (ROOT / "scripts" / "run_windows.ps1").read_text(encoding="utf-8")
    assert 'foreach ($Version in @("3.12", "3.11", "3.13"))' in bootstrap
    assert "sys.version_info[:2] in {(3, 11), (3, 12), (3, 13)}" in bootstrap
    assert "(3, 14)" not in bootstrap
    assert "Python 3.12, 3.11, or 3.13 was not found" in bootstrap

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["requires-python"] == ">=3.11,<3.14"


def test_documentation_references_only_the_consolidated_batch_launcher():
    documentation = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md")))
    )
    retired_names = (
        "Check_Complete_Roll_Pull.bat",
        "Check_Product_Catalog.bat",
        "Demo_Complete_Roll_Pull.bat",
        "Demo_Pace_of_Roll.bat",
        "Run_Complete_Roll_Pull.bat",
        "Run_Pace_of_Roll.bat",
        "Test_Complete_Roll_Pull.bat",
        "Test_Pace_of_Roll.bat",
    )
    assert "Complete_Roll_Pull.bat" in documentation
    assert not any(name in documentation for name in retired_names)
