from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OPT_IN_MARKERS = (
    "real_llm",
    "llm_judge",
    "real_vm",
    "real_channel",
    "external_runtime",
    "e2e",
)
OPT_IN_EXPRESSION = "not (" + " or ".join(OPT_IN_MARKERS) + ")"


def test_make_test_retained_uses_pytest_default_marker_filter() -> None:
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    run = "uv run --frozen --extra dev"
    args = "--all-extras pytest tests -q --strict-markers"
    assert f"RUN = {run}\n" in makefile
    assert "test test-retained: test-python\n" in makefile
    assert f"test-python:\n\t$(RUN) {args}\n" in makefile

    if make := shutil.which("make"):
        result = subprocess.run(
            [make, "-n", "test-retained"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        assert f"{run} {args}" in result.stdout.splitlines()


def test_pytest_defaults_require_explicit_opt_in() -> None:
    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    addopts = config["tool"]["pytest"]["ini_options"]["addopts"]

    assert addopts == ["-m", OPT_IN_EXPRESSION]


def test_retained_tests_use_an_isolated_home(tmp_path: Path) -> None:
    from keeper.config.loader import get_config_path
    from tests.conftest import _is_external_environment

    isolated_home = tmp_path / "home"
    assert Path.home() == isolated_home
    assert get_config_path() == isolated_home / ".keeper" / "config.json"
    assert _is_external_environment("ANTHROPIC_API_KEY_KEEPER")
    assert _is_external_environment("OPENAI_API_KEY_KEEPER")
    assert _is_external_environment("SSH_AUTH_SOCK")
    assert _is_external_environment("HTTPS_PROXY")
    assert not _is_external_environment("GIT_AUTHOR_NAME")
    assert not [name for name in os.environ if _is_external_environment(name)]


def test_exception_ledger_is_empty_and_cannot_waive_v_d0() -> None:
    ledger = tomllib.loads((REPO_ROOT / "tests" / "fixtures" / "exception-ledger.toml").read_text(encoding="utf-8"))

    assert ledger["policy"]["v_d0_exceptions_allowed"] is False
    assert ledger.get("diagnostic", []) == []
    assert ledger.get("dependency", []) == []
