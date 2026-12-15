"""Trial isolation including fields retained for historical EverOS campaigns."""

from __future__ import annotations

import os
import re
import shutil
import stat
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _remove_readonly(func, path, error):
    # Git pack files and loose objects may be read-only on Windows.
    if isinstance(error, PermissionError):
        Path(path).chmod(stat.S_IWRITE)
        func(path)
        return
    raise error


def _rmtree_with_retry(root: Path, *, attempts: int = 8) -> None:
    for attempt in range(attempts):
        if not root.exists():
            return
        try:
            shutil.rmtree(root, onexc=_remove_readonly)
            return
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


@contextmanager
def temporary_workspace(parent: Path) -> Iterator[Path]:
    # Inherit the workspace ACL on Windows. tempfile's owner-only directories can exclude a sandbox token.
    root = parent.resolve() / f"keeperbench-{uuid.uuid4().hex}"
    root.mkdir(parents=True, mode=0o777 if os.name == "nt" else 0o700)
    try:
        yield root
    finally:
        _rmtree_with_retry(root)


@dataclass(frozen=True)
class TrialIsolation:
    root: Path
    workspace: Path
    keeper_home: Path
    everos_root: Path
    session_root: Path
    trace_root: Path
    evidence_root: Path

    @classmethod
    def create(cls, root: Path, attempt_id: str) -> TrialIsolation:
        if not _SAFE_ID.fullmatch(attempt_id):
            raise ValueError(f"attempt_id must be a portable identifier: {attempt_id!r}")
        trial_root = Path(root) / attempt_id
        return cls(
            root=trial_root,
            workspace=trial_root / "workspace",
            keeper_home=trial_root / "keeper-home",
            everos_root=trial_root / "everos",
            session_root=trial_root / "sessions",
            trace_root=trial_root / "traces",
            evidence_root=trial_root / "evidence",
        )

    def prepare(self) -> None:
        for path in (
            self.workspace,
            self.keeper_home,
            self.everos_root,
            self.session_root,
            self.trace_root,
            self.evidence_root,
        ):
            path.mkdir(parents=True, exist_ok=False)

    def child_environment(self) -> dict[str, str]:
        return {
            "KEEPER_HOME": str(self.keeper_home),
            "EVEROS_ROOT": str(self.everos_root),
            "KEEPER_TRACING_DIR": str(self.trace_root),
        }
