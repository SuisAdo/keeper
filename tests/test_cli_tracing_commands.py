"""Unit tests for ``keeper/cli/tracing_commands.py`` viewer-launch helpers.

Focus: the port-reuse guard. A live port must only be reused when it is *our*
tracing viewer (answers ``/api/health`` with ``{"ok": true}``); a foreign or
stale server holding the port must be detected so the launcher can move on.
"""

from __future__ import annotations

import json
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import Mock

import pytest
import typer

from keeper.cli import tracing_commands as tc


@pytest.mark.parametrize("version", ["v22.0.0", "v24.1.2"])
def test_resolve_node_checks_executable_from_path(monkeypatch, version):
    node = "/path with spaces/node"
    monkeypatch.setattr(tc.shutil, "which", lambda name: node if name == "node" else None)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=f"{version}\n"))
    monkeypatch.setattr(tc.subprocess, "run", run)
    assert tc._resolve_node() == node
    assert run.call_args.args[0] == [node, "--version"]


@pytest.mark.parametrize("version", [None, "v21.9.1", "not a version"])
def test_resolve_node_rejects_missing_old_or_invalid_node(monkeypatch, version):
    monkeypatch.setattr(tc.shutil, "which", lambda _: "/bin/node" if version else None)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=version))
    monkeypatch.setattr(tc.subprocess, "run", run)
    with pytest.raises(typer.Exit) as exc:
        tc._resolve_node()
    assert exc.value.exit_code == 1
    if version is None:
        run.assert_not_called()


def test_resolve_node_handles_version_timeout(monkeypatch):
    monkeypatch.setattr(tc.shutil, "which", lambda _: "/bin/node")
    monkeypatch.setattr(tc.subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("node", 5)))
    with pytest.raises(typer.Exit) as exc:
        tc._resolve_node()
    assert exc.value.exit_code == 1


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 — BaseHTTPRequestHandler 接口
        if self.path == "/api/health" and getattr(self.server, "health_ok", False):
            body = json.dumps({"ok": True, "port": 0, "stateDir": "/x"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not found")

    def do_POST(self):  # noqa: N802 — BaseHTTPRequestHandler 接口
        if (
            self.path == "/api/shutdown"
            and getattr(self.server, "health_ok", False)
            and self.headers.get("X-Keeper-Viewer-Action") == "shutdown"
        ):
            body = json.dumps({"ok": True, "stopping": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(403)
            self.end_headers()

    def log_message(self, *_a):
        pass


def _serve(port: int, health_ok: bool) -> HTTPServer:
    srv = HTTPServer(("127.0.0.1", port), _Handler)
    srv.health_ok = health_ok  # type: ignore[attr-defined]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_viewer_health_false_when_nothing_listening():
    assert tc._viewer_health(_free_port()) is False


def test_viewer_health_false_for_foreign_server():
    port = _free_port()
    srv = _serve(port, health_ok=False)
    try:
        assert tc._viewer_health(port) is False
    finally:
        srv.shutdown()


def test_viewer_health_true_for_our_viewer():
    port = _free_port()
    srv = _serve(port, health_ok=True)
    try:
        assert tc._viewer_health(port) is True
    finally:
        srv.shutdown()


def test_find_free_port_skips_occupied():
    port = _free_port()
    srv = _serve(port, health_ok=False)
    try:
        got = tc._find_free_port(port)
        assert got is not None
        assert got != port
    finally:
        srv.shutdown()


def test_viewer_env_does_not_add_unrelated_environment(monkeypatch):
    monkeypatch.delenv("KEEPER_VIEWER_TEST_VALUE", raising=False)

    env = tc._viewer_env(4318)

    assert "KEEPER_VIEWER_TEST_VALUE" not in env


def test_viewer_env_preserves_unrelated_operator_environment(monkeypatch):
    monkeypatch.setenv("KEEPER_VIEWER_TEST_VALUE", "operator-value")

    assert tc._viewer_env(4318)["KEEPER_VIEWER_TEST_VALUE"] == "operator-value"


def test_stop_dashboard_sends_guarded_shutdown_request():
    port = _free_port()
    srv = _serve(port, health_ok=True)
    try:
        tc._stop_dashboard(port)
    finally:
        srv.shutdown()
