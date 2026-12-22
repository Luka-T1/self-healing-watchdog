"""Incident model, Markdown/JSON reports and an SVG timeline."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape

OPEN = "open"
RESOLVED = "resolved"
CIRCUIT_OPEN = "circuit_open"


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@dataclass
class Event:
    ts: float
    kind: str
    message: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Incident:
    id: str
    service: str
    opened_at: float
    status: str = OPEN
    resolved_at: Optional[float] = None
    events: list[Event] = field(default_factory=list)
    diagnoses: list[dict[str, Any]] = field(default_factory=list)
    restarts: int = 0

    @classmethod
    def open(cls, service: str, now: Optional[float] = None) -> Incident:
        now = time.time() if now is None else now
        stamp = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
        return cls(id=f"{service}-{stamp}", service=service, opened_at=now)

    def add(self, kind: str, message: str, ts: Optional[float] = None, **data: Any) -> Event:
        event = Event(time.time() if ts is None else ts, kind, message, data)
        self.events.append(event)
        return event

    @property
    def suspected_cause(self) -> dict[str, Any]:
        """The most recent diagnosis that is not 'unknown', else the latest one."""
        informative = [d for d in self.diagnoses if d["category"] != "unknown"]
        pool = informative or self.diagnoses
        return (
            pool[-1]
            if pool
            else {"category": "unknown", "summary": "No diagnosis.", "evidence": []}
        )

    @property
    def duration(self) -> float:
        end = (
            self.resolved_at
            if self.resolved_at is not None
            else (self.events[-1].ts if self.events else self.opened_at)
        )
        return max(0.0, end - self.opened_at)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "service": self.service,
            "status": self.status,
            "opened_at": iso(self.opened_at),
            "resolved_at": iso(self.resolved_at) if self.resolved_at else None,
            "duration_seconds": round(self.duration, 2),
            "restarts": self.restarts,
            "suspected_cause": self.suspected_cause,
            "events": [
                {
                    "t": round(e.ts - self.opened_at, 3),
                    "ts": iso(e.ts),
                    "kind": e.kind,
                    "message": e.message,
                    "data": e.data,
                }
                for e in self.events
            ],
            "_epoch": {"opened_at": self.opened_at, "resolved_at": self.resolved_at},
            "_diagnoses": self.diagnoses,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Incident:
        opened = d["_epoch"]["opened_at"]
        inc = cls(
            id=d["id"],
            service=d["service"],
            opened_at=opened,
            status=d["status"],
            resolved_at=d["_epoch"]["resolved_at"],
            restarts=d.get("restarts", 0),
            diagnoses=d.get("_diagnoses", []),
        )
        for e in d["events"]:
            inc.events.append(Event(opened + e["t"], e["kind"], e["message"], e.get("data", {})))
        return inc


_STATUS_TEXT = {
    OPEN: "OPEN (not yet recovered)",
    RESOLVED: "RESOLVED (service healthy again)",
    CIRCUIT_OPEN: "CIRCUIT OPEN (restart budget exhausted, manual action required)",
}


def render_markdown(inc: Incident) -> str:
    cause = inc.suspected_cause
    lines = [
        f"# Incident {inc.id}",
        "",
        f"- **Service:** `{inc.service}`",
        f"- **Status:** {_STATUS_TEXT.get(inc.status, inc.status)}",
        f"- **Opened:** {iso(inc.opened_at)}",
        f"- **Resolved:** {iso(inc.resolved_at) if inc.resolved_at else '-'}",
        f"- **Duration:** {inc.duration:.1f}s",
        f"- **Restarts attempted:** {inc.restarts}",
        "",
        "## Suspected cause",
        "",
        f"**{cause['category']}** - {cause['summary']}",
        "",
    ]
    if cause.get("evidence"):
        lines += ["Evidence from the logs:", "", "```text", *cause["evidence"], "```", ""]
    actions = [e for e in inc.events if e.kind == "action"]
    if actions:
        lines += [
            "## Remediation actions",
            "",
            "| t+ (s) | Category | Command | Result |",
            "|---:|---|---|---|",
        ]
        for e in actions:
            lines.append(
                f"| {e.ts - inc.opened_at:.2f} | {e.data.get('category', '-')} "
                f"| `{' '.join(e.data.get('command', []))}` | {_action_result(e)} |"
            )
        lines.append("")
    lines += ["## Timeline", "", "| t+ (s) | Event | Detail |", "|---:|---|---|"]
    for e in inc.events:
        detail = e.message.replace("|", "\\|")
        lines.append(f"| {e.ts - inc.opened_at:.2f} | `{e.kind}` | {detail} |")
    lines.append("")
    return "\n".join(lines)


def _action_result(e: Event) -> str:
    if e.data.get("timed_out"):
        return "timed out"
    if e.data.get("error"):
        return "could not start"
    return f"exit code {e.data.get('exit_code')}"


def render_summary(incidents: list[Incident]) -> str:
    lines = [
        "# Incident summary",
        "",
        f"{len(incidents)} incident(s).",
        "",
        "| Incident | Service | Status | Cause | Restarts | Duration |",
        "|---|---|---|---|---:|---:|",
    ]
    for inc in incidents:
        lines.append(
            f"| `{inc.id}` | {inc.service} | {inc.status} | {inc.suspected_cause['category']} "
            f"| {inc.restarts} | {inc.duration:.1f}s |"
        )
    lines.append("")
    for inc in incidents:
        lines += ["---", "", render_markdown(inc)]
    return "\n".join(lines)


def write_incident(inc: Incident, directory: str | Path) -> tuple[Path, Path]:
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    md_path, json_path = out / f"{inc.id}.md", out / f"{inc.id}.json"
    md_path.write_text(render_markdown(inc), encoding="utf-8")
    json_path.write_text(json.dumps(inc.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return md_path, json_path


def load_incidents(directory: str | Path) -> list[Incident]:
    items = []
    for p in sorted(Path(directory).glob("*.json")):
        try:
            items.append(Incident.from_dict(json.loads(p.read_text(encoding="utf-8"))))
        except (KeyError, ValueError):
            continue  # not an incident file
    return sorted(items, key=lambda i: i.opened_at)


_LANES = [
    ("check_failed", "Health check failed", "#d64545"),
    ("diagnosed", "Diagnosis", "#e8912d"),
    ("action", "Remediation action", "#8e44ad"),
    ("restart_scheduled", "Restart scheduled (backoff)", "#7b8794"),
    ("restarted", "Service restarted", "#2f7de1"),
    ("recovered", "Recovered", "#2e9e5b"),
    ("circuit_open", "Circuit open", "#7a1f1f"),
]


def timeline_svg(inc: Incident) -> str:
    kinds = {e.kind for e in inc.events}
    lanes = [lane for lane in _LANES if lane[0] in kinds]
    left, right, top, lane_h = 230, 40, 78, 44
    width = 900
    height = top + lane_h * len(lanes) + 50
    span = max(inc.events[-1].ts - inc.opened_at, 0.001) if inc.events else 1.0
    plot_w = width - left - right

    def x(ts: float) -> float:
        return left + (ts - inc.opened_at) / span * plot_w

    cause = inc.suspected_cause
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" font-family="Segoe UI, Helvetica, Arial, sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="24" y="30" font-size="18" font-weight="600" fill="#1f2933">'
        f"Incident timeline: {escape(inc.service)} ({escape(inc.status)})</text>",
        f'<text x="24" y="52" font-size="13" fill="#52606d">Suspected cause: '
        f"{escape(cause['category'])} | {inc.restarts} restart(s) | {inc.duration:.1f}s total</text>",
    ]
    for i, (kind, label, color) in enumerate(lanes):
        y = top + i * lane_h + lane_h / 2
        out.append(f'<line x1="{left}" y1="{y}" x2="{width - right}" y2="{y}" stroke="#e4e7eb"/>')
        out.append(
            f'<text x="{left - 12}" y="{y + 4}" font-size="12" text-anchor="end" '
            f'fill="#323f4b">{escape(label)}</text>'
        )
        for e in (e for e in inc.events if e.kind == kind):
            cx = x(e.ts)
            out.append(f'<circle cx="{cx:.1f}" cy="{y}" r="6" fill="{color}"/>')
            out.append(
                f'<text x="{cx:.1f}" y="{y - 11}" font-size="10" text-anchor="middle" '
                f'fill="#616e7c">+{e.ts - inc.opened_at:.1f}s</text>'
            )
    axis_y = top + len(lanes) * lane_h + 14
    out.append(
        f'<line x1="{left}" y1="{axis_y}" x2="{width - right}" y2="{axis_y}" stroke="#9aa5b1"/>'
    )
    for k in range(5):
        t = span * k / 4
        px = left + plot_w * k / 4
        out.append(
            f'<line x1="{px:.1f}" y1="{axis_y}" x2="{px:.1f}" y2="{axis_y + 5}" stroke="#9aa5b1"/>'
        )
        out.append(
            f'<text x="{px:.1f}" y="{axis_y + 20}" font-size="10" text-anchor="middle" '
            f'fill="#616e7c">{t:.1f}s</text>'
        )
    out.append("</svg>")
    return "\n".join(out)
