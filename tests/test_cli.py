"""kiwix-serve: what the running container serves, and the restart after a build. Docker itself is faked."""

import json
import subprocess

import pytest

from aozora_zim import build as build_module
from aozora_zim import cli

IMAGE = "ghcr.io/kiwix/kiwix-serve:3.8.2"


def inspect_output(source, running=True, port="8081"):
    """The parts of `docker inspect aozora-zim-kiwix` that the CLI reads."""
    return json.dumps([{
        "State": {"Running": running},
        "Config": {"Image": IMAGE},
        "HostConfig": {"PortBindings": {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": port}]}},
        "Mounts": [{"Type": "bind", "Source": str(source), "Destination": "/data", "RW": False}],
    }])


def test_reads_what_the_running_container_serves(tmp_path):
    assert cli._server_from_inspect(inspect_output(tmp_path)) == cli._Server(tmp_path, 8081, IMAGE)
    assert cli._server_from_inspect(inspect_output(tmp_path, running=False)) is None
    # no such container, docker printing an error, a container started some other way
    for text in ("[]", "", "Error: No such object", json.dumps([{"State": {"Running": True}}])):
        assert cli._server_from_inspect(text) is None


def test_start_serves_every_zim_in_the_directory(tmp_path, monkeypatch):
    for name in ("b.zim", "a.zim", "a.report.json"):
        (tmp_path / name).write_bytes(b"")
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(cli.subprocess, "run", run)
    assert cli._start_server("docker", tmp_path, 8081, IMAGE) == ["a.zim", "b.zim"]
    assert calls == [
        ["docker", "rm", "-f", cli.CONTAINER],
        ["docker", "run", "-d", "--rm", "--name", cli.CONTAINER, "-p", "127.0.0.1:8081:8080",
         "--mount", f"type=bind,source={tmp_path},target=/data,readonly", IMAGE, "a.zim", "b.zim"],
    ]


@pytest.fixture
def docker(monkeypatch):
    """A fake container: set state["server"]; restarts are recorded in state["started"]."""
    state = {"server": None, "started": []}

    def start(docker, out, port, image):
        state["started"].append((out, port, image))
        return ["new.zim"]

    monkeypatch.setattr(cli, "_running_server", lambda docker: state["server"])
    monkeypatch.setattr(cli, "_start_server", start)
    return state


def test_a_build_restarts_the_server_on_its_directory(tmp_path, docker, capsys):
    docker["server"] = cli._Server(tmp_path, 8081, IMAGE)
    cli._refresh_server(tmp_path / "sub" / "..", "docker")
    assert docker["started"] == [(tmp_path.resolve(), 8081, IMAGE)]  # same port and image as before
    err = capsys.readouterr().err
    assert "restarted" in err and "new.zim" in err and "http://127.0.0.1:8081/" in err


def test_a_build_leaves_other_servers_alone(tmp_path, docker, capsys):
    docker["server"] = cli._Server(tmp_path / "elsewhere", 8081, IMAGE)
    cli._refresh_server(tmp_path, "docker")
    docker["server"] = None
    cli._refresh_server(tmp_path, "docker")
    docker["server"] = cli._Server(tmp_path, 8081, IMAGE)
    cli._refresh_server(tmp_path, None)  # no docker: CI, the Docker image
    assert docker["started"] == []
    assert capsys.readouterr().err == ""


def test_the_build_command_refreshes_the_server(tmp_path, monkeypatch, capsys):
    seen = []
    report = {"zim": str(tmp_path / "x.zim"), "failures": [], "options": {}}
    monkeypatch.setattr(build_module, "build", lambda opts: dict(report))
    monkeypatch.setattr(cli, "_refresh_server", lambda out, docker: seen.append(out))
    assert cli.cmd_build(cli._parser().parse_args(["build", "--out", str(tmp_path)])) == 0
    assert seen == [tmp_path]
    assert json.loads(capsys.readouterr().out)["zim"] == report["zim"]  # stdout stays pure JSON
