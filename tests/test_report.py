import json

from self_healing_watchdog.incidents import (
    RESOLVED,
    Incident,
    load_incidents,
    render_markdown,
    timeline_svg,
    write_incident,
)


def make_incident() -> Incident:
    inc = Incident.open("flaky", now=1_700_000_000.0)
    inc.add("check_failed", "process exited with code 1", ts=1_700_000_000.0)
    inc.diagnoses.append(
        {
            "category": "oom",
            "summary": "The process ran out of memory.",
            "rule": "oom",
            "evidence": ["MemoryError: Cannot allocate memory"],
            "confidence": 0.75,
        }
    )
    inc.add("diagnosed", "oom", ts=1_700_000_000.1)
    inc.add("restart_scheduled", "restart #1 in 1.0s", ts=1_700_000_000.2)
    inc.add("restarted", "restarted (pid 7)", ts=1_700_000_001.2)
    inc.restarts = 1
    inc.add("recovered", "healthy again", ts=1_700_000_003.0)
    inc.status, inc.resolved_at = RESOLVED, 1_700_000_003.0
    return inc


def test_markdown_contains_cause_and_timeline():
    md = render_markdown(make_incident())
    assert "## Suspected cause" in md
    assert "**oom**" in md
    assert "MemoryError: Cannot allocate memory" in md
    assert "| 1.20 | `restarted` |" in md
    assert "RESOLVED" in md


def test_json_roundtrip_via_files(tmp_path):
    inc = make_incident()
    md_path, json_path = write_incident(inc, tmp_path)
    assert md_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["suspected_cause"]["category"] == "oom"
    assert data["duration_seconds"] == 3.0
    loaded = load_incidents(tmp_path)
    assert len(loaded) == 1
    assert loaded[0].id == inc.id
    assert [e.kind for e in loaded[0].events] == [e.kind for e in inc.events]


def test_svg_timeline_is_wellformed_and_labelled():
    import xml.dom.minidom as minidom

    svg = timeline_svg(make_incident())
    minidom.parseString(svg)  # raises on malformed XML
    assert "Suspected cause: oom" in svg
    assert svg.count("<circle") == 5
