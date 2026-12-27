"""Generates a standalone HTML map page with embedded CSS, JS, and Balfolk JSON data."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from models.event import EventPopup

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _safe_json_for_html(data: object) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> element."""
    raw_json = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw_json.replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def build_static_html(
    events: Iterable[EventPopup],
    output_path: Path,
    generated_at: Optional[datetime] = None,
    templates_dir: Path = TEMPLATES_DIR,
) -> Path:
    """Render the standalone Balfolk map HTML page with embedded JSON, CSS, and JS."""
    html_template = (templates_dir / "index.html").read_text(encoding="utf-8")
    css_source = (templates_dir / "styles.css").read_text(encoding="utf-8")
    js_source = (templates_dir / "app.js").read_text(encoding="utf-8")

    balfolk_events = [
        event.to_dict()
        for event in events
        if (event.evt_type or "balfolk").lower() == "balfolk"
    ]

    timestamp = (generated_at or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    embedded_json = _safe_json_for_html(balfolk_events)

    rendered = (
        html_template.replace("/*__EMBEDDED_CSS__*/", css_source)
        .replace("/*__EMBEDDED_JS__*/", js_source)
        .replace("__GENERATED_AT__", timestamp)
        .replace("__EMBEDDED_EVENTS_JSON__", embedded_json)
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered, encoding="utf-8")
    return output_path
