import socket
import sys

from self_healing_watchdog.checks import check_http, check_tcp
from self_healing_watchdog.config import CheckSpec, ServiceConfig
from self_healing_watchdog.supervisor import ManagedProcess


def test_tcp_check_open_and_closed():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    assert check_tcp("127.0.0.1", port).ok
    srv.close()
    assert not check_tcp("127.0.0.1", port, timeout=0.5).ok


def test_http_check_unreachable_reports_failure():
    res = check_http("http://127.0.0.1:1/health", timeout=0.5)
    assert not res.ok
    assert res.detail


def test_managed_process_captures_logs_and_exit_code():
    cfg = ServiceConfig(
        name="t",
        check=CheckSpec(type="process"),
        command=[sys.executable, "-c", "print('boom: MemoryError'); raise SystemExit(3)"],
    )
    mp = ManagedProcess(cfg)
    mp.start()
    mp.proc.wait(10)
    mp.stop()
    assert mp.exit_code() == 3
    assert any("MemoryError" in ln for ln in mp.tail())
