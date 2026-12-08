import socket

from self_healing_watchdog.cli import main
from self_healing_watchdog.incidents import write_incident
from tests.test_report import make_incident


def test_check_exit_codes(tmp_path, capsys):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        f"services:\n  - name: up\n    restart_command: 'true'\n    check: {{port: {port}}}\n",
        encoding="utf-8",
    )
    assert main(["check", str(cfg)]) == 0
    srv.close()
    assert main(["check", str(cfg)]) == 1
    assert "FAIL up" in capsys.readouterr().out


def test_report_command_renders_markdown_and_svg(tmp_path, capsys):
    write_incident(make_incident(), tmp_path)
    svg = tmp_path / "t.svg"
    assert main(["report", str(tmp_path), "--svg", str(svg)]) == 0
    assert "## Suspected cause" in capsys.readouterr().out
    assert svg.read_text(encoding="utf-8").startswith("<svg")


def test_bad_config_returns_2(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("services: []\n", encoding="utf-8")
    assert main(["check", str(bad)]) == 2
