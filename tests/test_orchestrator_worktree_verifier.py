"""用真实 Git 和 Python 验证补丁可独立重放。"""

from __future__ import annotations

import asyncio
import hashlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from keeper.orchestrator.worker import worktree_isolation
from keeper.orchestrator.worker.worktree_isolation import GitOpError, TicketWorktreeManager


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo).decode().strip()


def init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    (repo / "calc.py").write_text("value = 0\n", encoding="utf-8")
    (repo / "check.py").write_text(
        "from calc import value\nassert value == 42, f'wrong answer: {value}'\nprint('passed')\n",
        encoding="utf-8",
    )
    (repo / ".gitignore").write_text("__pycache__/\nlocal_only.py\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=Tester", "-c", "user.email=test@example.org", "commit", "-qm", "base")
    return repo


@pytest.fixture
def manager(tmp_path: Path) -> TicketWorktreeManager:
    return TicketWorktreeManager(init_repo(tmp_path), tmp_path / "state")


def check_clean(manager: TicketWorktreeManager) -> None:
    assert not list(manager.worktrees.glob("*/verify-*"))
    assert "verify-" not in git(manager.repo_root, "worktree", "list", "--porcelain")
    assert git(manager.repo_root, "status", "--porcelain") == ""
    assert (manager.repo_root / "calc.py").read_text() == "value = 0\n"


def test_windows_cleanup_retries_git_then_only_leftover_files(tmp_path, monkeypatch):
    target = tmp_path / "worktree"
    target.mkdir()
    git_remove = Mock(side_effect=[GitOpError(["git"], 1, "locked"), b""])
    cleanup = Mock(side_effect=[PermissionError("locked"), None])
    monkeypatch.setattr(worktree_isolation, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(worktree_isolation, "_git", git_remove)
    monkeypatch.setattr(worktree_isolation.shutil, "rmtree", cleanup)
    monkeypatch.setattr(worktree_isolation.time, "sleep", Mock())

    worktree_isolation.remove_worktree(tmp_path, target)

    assert git_remove.call_count == 2
    assert cleanup.call_count == 2


async def test_concurrent_tickets_replay_in_independent_worktrees(manager):
    both_ready = asyncio.Barrier(2)

    async def repair(ticket_id, value):
        wt, sha = await asyncio.to_thread(manager.prepare_repair_worktree, ticket_id)
        (wt / "calc.py").write_text(f"value = {value}\n")
        (wt / "new file.bin").write_bytes(bytes(range(256)))
        await asyncio.wait_for(both_ready.wait(), timeout=10)
        assert manager.prepare_repair_worktree(ticket_id, sha) == (wt, sha)
        assert (wt / "calc.py").read_text() == f"value = {value}\n"
        patch, files, path, digest = manager.extract_patch(ticket_id, wt, sha)
        assert files == ("calc.py", "new file.bin")
        assert path.read_bytes() == patch.encode()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
        assert not git(manager.repo_root, "status", "--porcelain")
        commands = ("python check.py", "python -c \"print('second')\"")
        evidence = await manager.verify_in_clean_worktree(ticket_id, sha, patch, commands)
        assert evidence.changed_files == files
        assert evidence.patch_path == str(path)
        assert evidence.patch_sha256 == digest
        assert evidence.base_sha == sha
        return evidence

    good, bad = await asyncio.gather(repair("T-a", 42), repair("T-b", 9))
    assert good.exit_code == 0 and "second" in good.log_excerpt
    assert bad.exit_code != 0 and "wrong answer: 9" in bad.log_excerpt
    assert bad.verifier_commands == ("python check.py",)
    check_clean(manager)
    manager.cleanup_repair_worktree("T-a")
    manager.cleanup_repair_worktree("T-a")
    assert (manager.worktrees / "T-b" / "repair").exists()
    manager.cleanup_repair_worktree("T-b")


async def test_ignored_local_dependency_cannot_fake_clean_success(manager):
    wt, sha = manager.prepare_repair_worktree("T-1")
    (wt / "calc.py").write_text("from local_only import value\n")
    (wt / "local_only.py").write_text("value = 42\n")
    subprocess.run([sys.executable, "check.py"], cwd=wt, check=True)
    patch, files, *_ = manager.extract_patch("T-1", wt, sha)
    assert files == ("calc.py",)
    result = await manager.verify_in_clean_worktree("T-1", sha, patch, ["python check.py"])
    assert result.exit_code != 0 and "local_only" in result.log_excerpt
    check_clean(manager)


async def test_empty_invalid_and_apply_only(manager):
    wt, sha = manager.prepare_repair_worktree("T-1")
    empty, *_ = manager.extract_patch("T-1", wt, sha)
    result = await manager.verify_in_clean_worktree("T-1", sha, empty, [])
    assert result.exit_code == 1 and result.log_excerpt == "empty patch: no changes produced"
    failure = await manager.verify_in_clean_worktree("T-1", sha, "invalid patch", [])
    assert failure.exit_code != 0 and failure.log_excerpt
    (wt / "calc.py").write_text("value = 42\n")
    patch, *_ = manager.extract_patch("T-1", wt, sha)
    assert (await manager.verify_in_clean_worktree("T-1", sha, patch, [])).exit_code == 0
    check_clean(manager)


async def test_timeout_and_cancel_cleanup(manager):
    wt, sha = manager.prepare_repair_worktree("T-1")
    (wt / "calc.py").write_text("value = 42\n")
    patch, *_ = manager.extract_patch("T-1", wt, sha)
    timeout = await manager.verify_in_clean_worktree(
        "T-1",
        sha,
        patch,
        ['python -c "import time; time.sleep(30)"'],
        timeout_seconds=0.1,
    )
    assert timeout.exit_code == 124
    check_clean(manager)
    started = asyncio.Event()

    async def runner(command, cwd, seconds):
        assert command == "test" and seconds == 300
        assert cwd != wt and cwd.name.startswith("verify-")
        assert (cwd / "calc.py").read_text() == "value = 42\n"
        started.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(manager.verify_in_clean_worktree("T-1", sha, patch, ["test"], command_runner=runner))
    await asyncio.wait_for(started.wait(), timeout=10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    check_clean(manager)


def test_extraction_cannot_stage_main_checkout_or_escape_state(manager):
    with pytest.raises(ValueError):
        manager.prepare_repair_worktree("../escape")
    with pytest.raises(ValueError):
        manager.extract_patch("T-1", manager.repo_root, manager.resolve_base_sha())
    wt = manager.worktrees / "T-1" / "repair"
    wt.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {manager.repo_root.as_posix()}/.git\n", encoding="utf-8")
    (wt / "calc.py").write_text("value = 99\n")
    with pytest.raises(ValueError):
        manager.extract_patch("T-1", wt, manager.resolve_base_sha())
    check_clean(manager)


def test_opt_out_uses_a_private_index(manager):
    repo = manager.repo_root
    (repo / "calc.py").write_text("value = 10\n")
    git(repo, "add", "calc.py")
    (repo / "calc.py").write_text("value = 42\n")
    patch, files, *_ = manager.snapshot_repo("T-1", manager.resolve_base_sha())
    assert "value = 42" in patch
    assert files == ("calc.py",)
    assert git(repo, "show", ":calc.py") == "value = 10"
    assert not list(manager.artifacts.rglob("index-*"))
