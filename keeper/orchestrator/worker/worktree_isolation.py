"""持久修复树与一次性验收树。补丁在字节边界上保存，避免 Windows 换行转换。"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from pathlib import Path

from keeper.spine._barrier import finish_barrier
from keeper.tracing import semconv, trace

from ..models import CandidateEvidence

CommandRunner = Callable[[str, Path, float], Awaitable[tuple[int, str]]]
_LOG_LIMIT = 4000


class GitOpError(RuntimeError):
    def __init__(self, cmd: list[str], returncode: int, stderr: str) -> None:
        self.cmd = cmd
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(f"Git exited with {returncode}: {shlex.join(cmd)}\n{stderr.strip()}")


async def run_git_operation[T](func: Callable[..., T], *args: object) -> T:
    # 取消 to_thread 不会停止底层 Git。先等写操作实际结束，才能删除工作树或交给下一轮。
    task = asyncio.create_task(asyncio.to_thread(func, *args))
    await finish_barrier(task)
    return task.result()


def _git(cwd: Path, *args: str, data: bytes | None = None, index: Path | None = None) -> bytes:
    git = shutil.which("git")
    if not git:
        raise FileNotFoundError("git")
    cmd = [git, *args]
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        env.pop(key, None)
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    proc = subprocess.run(cmd, cwd=cwd, env=env, input=data, capture_output=True)
    if proc.returncode:
        raise GitOpError(cmd, proc.returncode, proc.stderr.decode(errors="replace"))
    return proc.stdout


def get_current_sha(repo_root: Path) -> str:
    return _git(repo_root, "rev-parse", "--verify", "HEAD").decode("ascii").strip()


def create_worktree(repo_root: Path, target_path: Path, sha: str) -> None:
    _git(repo_root, "worktree", "add", "--detach", str(target_path), sha)


def remove_worktree(repo_root: Path, target_path: Path) -> None:
    # Windows 上刚退出的验收进程可能短暂占用文件。Git 注销成功后只重试清理残留目录。
    attempts = 4 if os.name == "nt" else 1
    registered = True
    for attempt in range(attempts):
        try:
            if registered:
                _git(repo_root, "worktree", "remove", "--force", str(target_path))
                registered = False
            if target_path.exists():
                shutil.rmtree(target_path)
            return
        except (GitOpError, PermissionError):
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * 2**attempt)


async def _stop_command(proc: asyncio.subprocess.Process) -> None:
    with suppress(ProcessLookupError):
        if os.name == "nt":
            if proc.returncode is None and (taskkill := shutil.which("taskkill.exe")):
                killer = await asyncio.create_subprocess_exec(
                    taskkill,
                    "/T",
                    "/F",
                    "/PID",
                    str(proc.pid),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                await killer.wait()
            if proc.returncode is None:
                proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    await proc.wait()


async def _run_command(command: str, cwd: Path, timeout_seconds: float) -> tuple[int, str]:
    """配置中的命令按 argv 执行，不把事件文本交给 shell。"""
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    if os.name == "nt":
        lexer.escape = ""
    argv = list(lexer)
    if not argv:
        return 1, "empty verifier command"
    if argv[0] in ("python", "python3"):
        executable = sys.executable
    elif os.path.dirname(argv[0]):
        executable = shutil.which(str(cwd / argv[0]))
    else:
        executable = shutil.which(argv[0])
    if not executable:
        return 127, f"command not found: {argv[0]}"
    # Windows 的受限进程可能无法创建 asyncio 命名管道。日志放在验收树之外，只读尾部。
    with tempfile.TemporaryFile(dir=cwd.parent) as output:
        proc = await asyncio.create_subprocess_exec(
            executable,
            *argv[1:],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
        timeout_note = ""
        try:
            async with asyncio.timeout(timeout_seconds):
                code = await proc.wait()
        except asyncio.CancelledError:
            await finish_barrier(asyncio.create_task(_stop_command(proc)))
            raise
        except TimeoutError:
            await finish_barrier(asyncio.create_task(_stop_command(proc)))
            code = 124
            timeout_note = f"\ntimed out after {timeout_seconds:g}s"
        size = output.seek(0, os.SEEK_END)
        output.seek(max(0, size - 4 * _LOG_LIMIT))
        log = output.read(4 * _LOG_LIMIT).decode(errors="replace")
        return code, (log + timeout_note)[-_LOG_LIMIT:]


class TicketWorktreeManager:
    def __init__(self, repo_root: Path, state_dir: Path) -> None:
        self.repo_root = repo_root.resolve()
        self.state_dir = state_dir.resolve()
        self.worktrees = self.state_dir / "orchestrator" / "worktrees"
        self.artifacts = self.state_dir / "orchestrator" / "artifacts"
        # Git 用末级目录名分配管理目录。并发注册同名 repair 时可能读到未写完的 commondir。
        # 仅串行化注册和注销，补丁生成、重放与验收仍可并发。
        self._worktree_lock = threading.Lock()

    @staticmethod
    def _path(root: Path, ticket_id: str, name: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", ticket_id):
            raise ValueError("Invalid ticket ID")
        path = root / ticket_id / name
        if path.resolve() != path:
            raise ValueError("Unexpected link in ticket path")
        return path

    def resolve_base_sha(self, base_sha: str | None = None) -> str:
        if not base_sha:
            return get_current_sha(self.repo_root)
        if not re.fullmatch(r"[0-9a-fA-F]{4,64}", base_sha):
            raise ValueError("Invalid base SHA")
        return base_sha

    def prepare_repair_worktree(self, ticket_id: str, base_sha: str | None = None) -> tuple[Path, str]:
        repair = self._path(self.worktrees, ticket_id, "repair")
        sha = self.resolve_base_sha(base_sha)
        with self._worktree_lock:
            if not repair.exists():
                repair.parent.mkdir(parents=True, exist_ok=True)
                create_worktree(self.repo_root, repair, sha)
            else:
                self._check_repair(repair)
        return repair, sha

    def _check_repair(self, repair: Path) -> None:
        # 不能只检查目录存在。若 .git 被删掉或指向主仓库，git add 可能写入错误的索引。
        marker = repair / ".git"
        if not marker.is_file() or marker.is_symlink():
            raise ValueError("Invalid repair worktree")
        admin = Path(_git(repair, "rev-parse", "--absolute-git-dir").decode().strip())
        common = Path(_git(self.repo_root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip())
        if admin.parent != common / "worktrees":
            raise ValueError("Unexpected Git directory")
        linked = (admin / "gitdir").read_text(encoding="utf-8").strip()
        if (admin / linked).resolve() != marker:
            raise ValueError("Unexpected Git worktree binding")

    def _save_patch(self, ticket_id: str, data: bytes) -> Path:
        path = self._path(self.artifacts, ticket_id, "candidate.patch")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            temp.write_bytes(data)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return path

    def extract_patch(
        self,
        ticket_id: str,
        repair_wt: Path,
        base_sha: str,
    ) -> tuple[str, tuple[str, ...], Path, str]:
        repair = self._path(self.worktrees, ticket_id, "repair")
        if repair_wt.resolve() != repair:
            raise ValueError("Expected this ticket's isolated repair worktree")
        self._check_repair(repair)
        return self._snapshot(ticket_id, repair, base_sha)

    def snapshot_repo(self, ticket_id: str, base_sha: str) -> tuple[str, tuple[str, ...], Path, str]:
        """显式关闭修复隔离时，仍使用一次性独立索引，保留主仓库的暂存区。"""
        index = self._path(self.artifacts, ticket_id, f"index-{uuid.uuid4().hex}")
        index.parent.mkdir(parents=True, exist_ok=True)
        try:
            _git(self.repo_root, "read-tree", self.resolve_base_sha(base_sha), index=index)
            return self._snapshot(ticket_id, self.repo_root, base_sha, index=index)
        finally:
            index.unlink(missing_ok=True)

    def _snapshot(
        self,
        ticket_id: str,
        cwd: Path,
        base_sha: str,
        *,
        index: Path | None = None,
    ) -> tuple[str, tuple[str, ...], Path, str]:
        sha = self.resolve_base_sha(base_sha)
        paths = []
        if index and self.state_dir.is_relative_to(cwd):
            paths = ["--", ".", f":(exclude){self.state_dir.relative_to(cwd).as_posix()}"]
        _git(cwd, "add", "-A", *paths, index=index)
        data = _git(cwd, "diff", "--cached", "--binary", sha, index=index)
        names = _git(cwd, "diff", "--cached", "--name-only", "-z", sha, index=index)
        files = tuple(name.decode(errors="replace") for name in names.split(b"\0") if name)
        return (
            data.decode(errors="surrogateescape"),
            files,
            self._save_patch(ticket_id, data),
            hashlib.sha256(data).hexdigest(),
        )

    def _replay(self, ticket_id: str, verify: Path, base_sha: str, data: bytes) -> tuple[Path, tuple[str, ...]]:
        verify.parent.mkdir(parents=True, exist_ok=True)
        with self._worktree_lock:
            create_worktree(self.repo_root, verify, base_sha)
        _git(verify, "apply", "--whitespace=nowarn", "-", data=data)
        stats = _git(verify, "apply", "--numstat", "-z", "-", data=data)
        files = tuple(row.split(b"\t", 2)[-1].decode(errors="replace") for row in stats.split(b"\0") if row)
        path = self._path(self.artifacts, ticket_id, "candidate.patch")
        if not path.is_file() or path.read_bytes() != data:
            path = self._save_patch(ticket_id, data)
        return path, files

    @trace.instrument("keeper.verifier", extract=semconv.keeper_verifier)
    async def verify_in_clean_worktree(
        self,
        ticket_id: str,
        base_sha: str,
        patch_text: str,
        commands: Sequence[str],
        *,
        timeout_seconds: float = 300.0,
        command_runner: CommandRunner | None = None,
    ) -> CandidateEvidence:
        if not patch_text.strip():
            return CandidateEvidence(base_sha=base_sha, exit_code=1, log_excerpt="empty patch: no changes produced")

        verify = self._path(self.worktrees, ticket_id, f"verify-{uuid.uuid4().hex[:8]}")
        data = patch_text.encode(errors="surrogateescape")
        try:
            try:
                path, files = await run_git_operation(
                    self._replay, ticket_id, verify, self.resolve_base_sha(base_sha), data
                )
            except GitOpError as exc:
                return CandidateEvidence(
                    base_sha=base_sha, exit_code=exc.returncode, log_excerpt=exc.stderr[-_LOG_LIMIT:]
                )

            attempted = []
            code, log = 0, ""
            for command in commands:
                attempted.append(command)
                try:
                    if command_runner:
                        async with asyncio.timeout(timeout_seconds):
                            code, output = await command_runner(command, verify, timeout_seconds)
                    else:
                        code, output = await _run_command(command, verify, timeout_seconds)
                except TimeoutError:
                    code, output = 124, f"timed out after {timeout_seconds:g}s"
                except (OSError, ValueError) as exc:
                    code, output = 1, str(exc)
                log = f"{log}$ {command}\n{output}\n"[-_LOG_LIMIT:]
                if code:
                    break
            return CandidateEvidence(
                base_sha=base_sha,
                changed_files=files,
                patch_path=str(path),
                patch_sha256=hashlib.sha256(data).hexdigest(),
                verifier_commands=tuple(attempted),
                exit_code=code,
                log_excerpt=log,
            )
        finally:
            await run_git_operation(self._remove_worktree, verify)

    def _remove_worktree(self, path: Path) -> None:
        with self._worktree_lock:
            if path.exists():
                remove_worktree(self.repo_root, path)

    def cleanup_repair_worktree(self, ticket_id: str) -> None:
        self._remove_worktree(self._path(self.worktrees, ticket_id, "repair"))
