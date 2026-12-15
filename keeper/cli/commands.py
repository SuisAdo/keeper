"""Keeper CLI entry point for event handling, tickets and interactive sessions."""

import os
import sys

# 强制 Windows 控制台使用 UTF-8 编码。
if sys.platform == "win32":
    if sys.stdout.encoding != "utf-8":
        os.environ["PYTHONIOENCODING"] = "utf-8"
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

import typer
from rich.console import Console

from keeper import __logo__, __version__
from keeper.product import CLI_NAME, PRODUCT_NAME

app = typer.Typer(
    name=CLI_NAME,
    help=f"{__logo__} {PRODUCT_NAME} — Event-driven software maintenance and autonomous coding",
    no_args_is_help=False,
    invoke_without_command=True,
)
console = Console()


def version_callback(value: bool):
    if value:
        console.print(f"{__logo__} {PRODUCT_NAME} v{__version__}")
        raise typer.Exit()


@app.callback()
def main(
    ctx: typer.Context,
    version: bool = typer.Option(None, "--version", "-v", callback=version_callback, is_eager=True),
):
    """Show help when no command is given."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit()


# ============================================================================
# 顶层命令注册
# ============================================================================

from keeper.cli import (
    agent_commands,
    doctor_commands,
    gateway_commands,
    onboard_commands,
    plugin_commands,
    tracing_commands,
)
from keeper.cli.orchestrator_commands import emit, start, status, tickets_app

app.command("start")(start)
app.command("status")(status)
app.add_typer(tickets_app, name="tickets")
app.command("emit")(emit)
agent_commands.register(app)
gateway_commands.register(app)
doctor_commands.register(app)
onboard_commands.register(app)
plugin_commands.register(app)
tracing_commands.register(app)


# ============================================================================
# 子命令注册
# ============================================================================

from keeper.cli.channel_commands import channels_app
from keeper.cli.cron_commands import cron_app
from keeper.cli.provider_commands import provider_app
from keeper.cli.sandbox_commands import sandbox_app
from keeper.cli.session_commands import session_app
from keeper.cli.skill_commands import skill_app

app.add_typer(channels_app, name="channels")
app.add_typer(cron_app, name="cron")
app.add_typer(provider_app, name="provider")
app.add_typer(sandbox_app, name="sandbox", hidden=True)
app.add_typer(skill_app, name="skills")
app.add_typer(session_app, name="sessions")


def run() -> None:
    """Console-script entry point.

    Runs the Typer app, then hard-exits past CPython interpreter finalization
    when a native runtime that segfaults at finalization is live (lancedb's
    Rust/tokio background thread — see :mod:`keeper.cli._exit`). Any command that
    builds the agent loop starts that thread, so guarding here covers them all
    at once. CliRunner invokes ``app`` directly and never reaches this wrapper,
    so in-process test hosts keep normal exit semantics.
    """
    from keeper.cli._exit import flush_and_hard_exit, lancedb_finalization_hazard
    from keeper.config.loader import ConfigReadError

    try:
        app()
    except ConfigReadError as exc:
        # 写配置命令（channels/provider/onboard）遇到无法解析的配置。写入层已拒绝操作
        # （文件未改动）；在此统一为所有命令清晰展示一次，而不是输出回溯。
        from rich.console import Console

        Console(stderr=True).print(f"[red]✗[/red] {exc}")
        raise SystemExit(1) from exc
    except SystemExit as exc:
        code = exc.code
        if not isinstance(code, int):
            code = 0 if code is None else 1
        if lancedb_finalization_hazard():
            flush_and_hard_exit(code)
        raise


if __name__ == "__main__":
    run()
