from typing import TYPE_CHECKING

from .registry import PackRegistry, default_registry
from .schema import ExperimentRef, ExperimentSpec

if TYPE_CHECKING:
    from .harness import rebuild_report, run
    from .report import FullReport as ShipReport


def __getattr__(name: str) -> object:
    # Standalone packs can run on Windows without importing the full campaign runner.
    if name in {"rebuild_report", "run"}:
        from . import harness

        return getattr(harness, name)
    if name == "ShipReport":
        from .report import FullReport

        return FullReport
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


__all__ = [
    "ExperimentRef",
    "ExperimentSpec",
    "PackRegistry",
    "ShipReport",
    "default_registry",
    "rebuild_report",
    "run",
]
