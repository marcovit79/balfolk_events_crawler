"""Tests for YYYYMMDD_HHMMSS output naming, event diffing, Telegram notifications, and 7-day retention."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import batch_build
from models.event import EventPopup
from scrapers.base import BaseScraper
from utils.TelegramBoot import TelegramBoot
from utils.event_diff import (
    enrich_missing_locations,
    expand_popup_events,
    find_new_events,
    format_event_html_line,
    format_event_line,
    format_new_events_html_messages,
    format_new_events_messages,
    format_no_new_events_html_message,
)
from utils.io_utils import (
    append_timestamp_suffix,
    find_latest_json,
    format_snapshot_timestamp,
    prune_old_dated_files,
    save_events_json,
)


def _sample_event(
    source: str,
    title: str | None = None,
    start_date: str = "2026-12-30",
    end_date: str | None = None,
    location: str = "",
) -> EventPopup:
    ev_title = title or f"Test {source}"
    loc_html = (
        f'<p class="event_orgas_bands"><b class="gris">Luogo:</b> {location}</p>'
        if location
        else ""
    )
    return EventPopup(
        lat=45.0,
        lng=9.0,
        content=f"<h4>{start_date}</h4><h5><a href='https://example.org'>{ev_title}</a></h5>{loc_html}",
        evt_type="balfolk",
        source=source,
        start_date=start_date,
        end_date=end_date or start_date,
    )


class _FailingScraper(BaseScraper):
    source_id = "failing"
    source_name = "Failing"

    def fetch(self) -> list[EventPopup]:
        raise RuntimeError("boom")


class TestTimestampSuffixAndRetention(unittest.TestCase):
    def test_append_timestamp_suffix_preserves_extensions(self) -> None:
        run_dt = datetime(2026, 12, 29, 14, 45, 11)
        self.assertEqual(
            append_timestamp_suffix(Path("output/index.html"), run_dt),
            Path("output/index_20261229_144511.html"),
        )
        self.assertEqual(
            append_timestamp_suffix(Path("output/json/balfolk_events.json"), run_dt),
            Path("output/json/balfolk_events_20261229_144511.json"),
        )
        self.assertEqual(
            append_timestamp_suffix(Path("output/archive.v1.json"), run_dt),
            Path("output/archive.v1_20261229_144511.json"),
        )
        # Idempotent when already suffixed with the same timestamp
        self.assertEqual(
            append_timestamp_suffix(Path("output/index_20261229_144511.html"), run_dt),
            Path("output/index_20261229_144511.html"),
        )

    def test_find_latest_json_and_exclude_resolution_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            json_dir = Path(tmp)
            legacy = json_dir / "balfolk_events.json"
            legacy.write_text("[]", encoding="utf-8")
            self.assertEqual(find_latest_json(json_dir, "balfolk_events"), legacy)

            day_only = json_dir / "balfolk_events_20261228.json"
            morning = json_dir / "balfolk_events_20261229_080000.json"
            afternoon = json_dir / "balfolk_events_20261229_144511.json"
            invalid = json_dir / "balfolk_events_20261229_999999.json"
            for f in (day_only, morning, afternoon, invalid):
                f.write_text("[]", encoding="utf-8")

            self.assertEqual(find_latest_json(json_dir, "balfolk_events"), afternoon)
            self.assertEqual(
                find_latest_json(json_dir, "balfolk_events", exclude=afternoon),
                morning,
            )
            self.assertEqual(
                format_snapshot_timestamp(morning, "balfolk_events"),
                "2026-12-29 08:00:00",
            )
            self.assertEqual(
                format_snapshot_timestamp(day_only, "balfolk_events"),
                "2026-12-28",
            )

    def test_prune_old_dated_files_handles_datetime_and_legacy_date_suffixes(self) -> None:
        ref_date = date(2026, 12, 29)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            created: dict[int, Path] = {}
            for days_ago in range(10):
                dt = datetime(ref_date.year, ref_date.month, ref_date.day, 8, 0, 0) - timedelta(
                    days=days_ago
                )
                p = append_timestamp_suffix(out_dir / "index.html", run_dt=dt)
                p.write_text("ok", encoding="utf-8")
                created[days_ago] = p

            # Also test legacy YYYYMMDD files
            legacy_expired = out_dir / "index_20261220.html"
            legacy_kept = out_dir / "index_20261228.html"
            legacy_expired.write_text("old", encoding="utf-8")
            legacy_kept.write_text("keep", encoding="utf-8")

            # Files that must never be touched
            unsuffixed = out_dir / "index.html"
            unrelated = out_dir / "other_20200101_080000.html"
            invalid_date = out_dir / "index_20269999_080000.html"
            symlink_old = out_dir / "index_20200101_080000.html"
            unsuffixed.write_text("keep", encoding="utf-8")
            unrelated.write_text("keep", encoding="utf-8")
            invalid_date.write_text("keep", encoding="utf-8")
            symlink_old.symlink_to(unsuffixed)

            deleted = prune_old_dated_files(
                out_dir,
                stems=["index"],
                ext=".html",
                retention_days=7,
                reference_date=ref_date,
            )

            expected_deleted = {created[7], created[8], created[9], legacy_expired}
            self.assertEqual(set(deleted), expected_deleted)
            for days_ago in range(7):
                self.assertTrue(created[days_ago].exists(), f"day -{days_ago} should be kept")
            for days_ago in range(7, 10):
                self.assertFalse(created[days_ago].exists(), f"day -{days_ago} should be deleted")

            self.assertTrue(legacy_kept.exists())
            self.assertTrue(unsuffixed.exists())
            self.assertTrue(unrelated.exists())
            self.assertTrue(invalid_date.exists())
            self.assertTrue(symlink_old.is_symlink())


class TestEventDiff(unittest.TestCase):
    def test_find_new_events_ordered_by_date_and_deduplicated(self) -> None:
        ev_old = _sample_event("umap", "Existing Ball", "2027-01-10")
        ev_new_late = _sample_event("folkdance", "March Fest", "2027-03-05", "2027-03-07", "Lyon, France")
        ev_new_early = _sample_event("agendatrad", "January Bal", "2027-01-02")
        ev_new_mid = _sample_event("portugal", "Lisboa Trad", "2027-02-14", location="Lisboa, Portugal")

        new_events = find_new_events(
            current_events=[ev_new_late, ev_old, ev_new_mid, ev_new_early, ev_new_early],
            previous_events=[ev_old],
        )
        self.assertEqual(
            [e.start_date for e in new_events],
            ["2027-01-02", "2027-02-14", "2027-03-05"],
        )
        self.assertIn(
            "March Fest (→ 2027-03-07) — 📍 Lyon, France (45.0000, 9.0000) [Folkdance.page]",
            format_event_line(new_events[2]),
        )

    def test_format_new_events_messages_chunks_long_lists(self) -> None:
        events = [
            expand_popup_events(
                _sample_event("agendatrad", f"Event number {i}", f"2027-01-{(i % 28) + 1:02d}")
            )[0]
            for i in range(15)
        ]
        messages = format_new_events_messages(events, "2026-12-28 08:00:00", max_length=260)
        self.assertGreater(len(messages), 1)
        for msg in messages:
            self.assertLessEqual(len(msg), 260)
        combined = "\n".join(messages)
        self.assertIn("2026-12-28 08:00:00", combined)
        self.assertIn("Event number 0", combined)
        self.assertIn("Event number 14", combined)

    def test_html_messages_sort_and_group_by_date_with_positions(self) -> None:
        ev_feb = expand_popup_events(
            _sample_event("folkdance", "Feb Fest", "2027-02-10", "2027-02-12", "Lyon, France")
        )[0]
        ev_jan_b = expand_popup_events(
            _sample_event("umap", "Zeta Bal", "2027-01-16", location="Torino (TO)")
        )[0]
        ev_jan_a = expand_popup_events(
            _sample_event("agendatrad", "Alpha Bal", "2027-01-16")
        )[0]

        # Enrich missing AgendaTrad location via mock reverse geocoder
        enriched = enrich_missing_locations(
            [ev_feb, ev_jan_b, ev_jan_a],
            reverse_geocoder=lambda lat, lng: "Rivarolo Canavese, Italia",
        )
        msgs = format_new_events_html_messages(enriched, "2026-12-28 08:00:00")
        self.assertEqual(len(msgs), 1)
        msg = msgs[0]

        # Grouped once per date and ordered chronologically (2027-01-16 before 2027-02-10)
        self.assertEqual(msg.count("📅 <b>2027-01-16</b>"), 1)
        self.assertEqual(msg.count("📅 <b>2027-02-10</b>"), 1)
        self.assertLess(msg.index("2027-01-16"), msg.index("2027-02-10"))
        # Within same date, sorted alphabetically (Alpha Bal before Zeta Bal)
        self.assertLess(msg.index("Alpha Bal"), msg.index("Zeta Bal"))
        # Positions linked to Google Maps coordinates
        self.assertIn(
            '📍 <a href="https://www.google.com/maps?q=45.0000,9.0000">Rivarolo Canavese, Italia</a>',
            msg,
        )
        self.assertIn(
            '📍 <a href="https://www.google.com/maps?q=45.0000,9.0000">Torino (TO)</a>',
            msg,
        )
        self.assertIn("<code>(→ 2027-02-12)</code>", msg)

    def test_multi_event_popup_reordering_does_not_create_false_positives(self) -> None:
        block_a = (
            '<h4 style="font-size: 16px;">jeudi 31 déc. 2026</h4>'
            '<h5><a href="https://agendatrad.org/e1">Capodanno</a></h5><div>a</div>'
        )
        block_b = (
            '<h4 style="font-size: 16px;">vendredi 15 janv. 2027</h4>'
            '<h5><a href="https://agendatrad.org/e2">BiFolc</a></h5><div>b</div>'
        )
        block_c = (
            '<h4 style="font-size: 16px;">samedi 23 janv. 2027</h4>'
            '<h5><a href="https://agendatrad.org/e3">Brand New Bal</a></h5><div>c</div>'
        )
        prev_popup = EventPopup(
            lat=45.0, lng=7.5, content=block_a + block_b, source="agendatrad",
            start_date="2026-12-31", end_date="2026-12-31",
        )
        # Reversed order only -> 0 new events
        reordered_popup = EventPopup(
            lat=45.0, lng=7.5, content=block_b + block_a, source="agendatrad",
            start_date="2027-01-15", end_date="2027-01-15",
        )
        self.assertEqual(find_new_events([reordered_popup], [prev_popup]), [])

        # Reversed order + 1 newly added event in same venue popup -> detects only the new one
        added_popup = EventPopup(
            lat=45.0, lng=7.5, content=block_b + block_c + block_a, source="agendatrad",
            start_date="2027-01-15", end_date="2027-01-15",
        )
        new_events = find_new_events([added_popup], [prev_popup])
        self.assertEqual(len(new_events), 1)
        self.assertEqual(new_events[0].title, "Brand New Bal")
        self.assertEqual(new_events[0].start_date, "2027-01-23")
        self.assertEqual(new_events[0].url, "https://agendatrad.org/e3")

    def test_html_formatting_escapes_special_chars_and_includes_links(self) -> None:
        ev = _sample_event(
            "folkdance",
            'Folk &amp; &lt;Trad&gt; "Night"',
            "2027-02-10",
            location="Gent &lt;BE&gt;",
        )
        entry = expand_popup_events(ev)[0]
        self.assertEqual(entry.title, 'Folk & <Trad> "Night"')
        self.assertEqual(entry.location, "Gent <BE>")
        html_line = format_event_html_line(entry)
        self.assertIn(
            '<a href="https://example.org"><b>Folk &amp; &lt;Trad&gt; &quot;Night&quot;</b></a>',
            html_line,
        )
        self.assertIn(
            '📍 <a href="https://www.google.com/maps?q=45.0000,9.0000">Gent &lt;BE&gt;</a>',
            html_line,
        )
        self.assertIn("<i>(Folkdance.page)</i>", html_line)

        msgs = format_new_events_html_messages([entry], "2026-12-28 08:00:00", max_length=4096)
        self.assertEqual(len(msgs), 1)
        self.assertIn("<b>1 new Balfolk event</b>", msgs[0])
        self.assertIn("📅 <b>2027-02-10</b>", msgs[0])
        self.assertIn("<i>(respect 2026-12-28 08:00:00)</i>", msgs[0])

        no_new = format_no_new_events_html_message("2026-12-28 08:00:00")
        self.assertEqual(
            no_new,
            "ℹ️ <b>No new balfolk events</b> <i>(respect 2026-12-28 08:00:00)</i>",
        )

    def test_telegram_boot_sends_parse_mode_and_disables_preview(self) -> None:
        env_patch = {
            "TELEGRAM_BOOT_NAME": "bot",
            "TELEGRAM_BOOT_KEY": "secret",
            "TELEGRAM_DESTINATION_ID": "999",
        }
        fake_resp = mock.Mock(status_code=200)
        fake_resp.json.return_value = {"ok": True}

        with (
            mock.patch.dict(os.environ, env_patch, clear=False),
            mock.patch("utils.TelegramBoot.requests.post", return_value=fake_resp) as mock_post,
        ):
            bot = TelegramBoot()
            bot.send_message("<b>Hi</b>", parse_mode="HTML", disable_web_page_preview=True)
            _, kwargs = mock_post.call_args
            self.assertEqual(
                kwargs["json"],
                {
                    "chat_id": "999",
                    "text": "<b>Hi</b>",
                    "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True},
                },
            )

            with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as tf:
                tf.write("<html></html>")
                tmp_path = tf.name
            try:
                bot.send_file(tmp_path, caption="<b>Map</b>", parse_mode="HTML")
                _, file_kwargs = mock_post.call_args
                self.assertEqual(
                    file_kwargs["data"],
                    {"chat_id": "999", "caption": "<b>Map</b>", "parse_mode": "HTML"},
                )
            finally:
                os.unlink(tmp_path)


class TestBatchBuildDiffAndNotifications(unittest.TestCase):
    def _run_batch_with_mocks(
        self,
        out_dir: Path,
        fixed_now: datetime,
        events_by_source: dict[str, list[EventPopup]],
        extra_args: list[str] | None = None,
    ) -> tuple[int, list[str], list[tuple[str, str | None]]]:
        class _FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None) -> datetime:
                return fixed_now

        def _make_scraper(src_id: str, evs: list[EventPopup]):
            class _MockScraper(BaseScraper):
                source_id = src_id
                source_name = src_id

                def fetch(self) -> list[EventPopup]:
                    return list(evs)

            return _MockScraper

        fake_registry = {
            src: _make_scraper(src, evs) for src, evs in events_by_source.items()
        }

        sent_messages: list[tuple[str, str | None, bool]] = []
        sent_files: list[tuple[str, str | None, str | None]] = []

        class _FakeBot:
            MAX_MESSAGE_LENGTH = 4096

            def __init__(self, logger=None) -> None:
                pass

            def send_message(
                self,
                message: str,
                parse_mode: str | None = None,
                disable_web_page_preview: bool = False,
            ) -> dict:
                sent_messages.append((message, parse_mode, disable_web_page_preview))
                return {"ok": True}

            def send_file(
                self,
                file_path: str,
                caption: str | None = None,
                parse_mode: str | None = None,
            ) -> dict:
                sent_files.append((file_path, caption, parse_mode))
                return {"ok": True}

        env_patch = {
            "TELEGRAM_BOOT_NAME": "bot",
            "TELEGRAM_BOOT_KEY": "key",
            "TELEGRAM_DESTINATION_ID": "123",
        }
        argv = ["--output-folder", str(out_dir), "--sources", *events_by_source.keys()]
        if extra_args:
            argv.extend(extra_args)

        with (
            mock.patch.object(batch_build, "datetime", _FixedDateTime),
            mock.patch.object(batch_build, "SCRAPER_REGISTRY", fake_registry),
            mock.patch.object(batch_build, "TelegramBoot", _FakeBot),
            mock.patch.object(
                batch_build,
                "enrich_missing_locations",
                side_effect=lambda evs: evs,
            ),
            mock.patch.dict(os.environ, env_patch, clear=False),
        ):
            rc = batch_build.main(argv)

        return rc, sent_messages, sent_files

    def test_no_new_events_sends_text_only_without_html(self) -> None:
        fixed_now = datetime(2026, 12, 29, 14, 45, 11)
        existing = _sample_event("umap", "Existing Ball", "2027-01-10")

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            json_dir = out_dir / "json"
            prev_json = json_dir / "balfolk_events_20261228_080000.json"
            save_events_json([existing], prev_json)

            rc, sent_messages, sent_files = self._run_batch_with_mocks(
                out_dir=out_dir,
                fixed_now=fixed_now,
                events_by_source={"umap": [existing]},
            )

            self.assertEqual(rc, 0)
            self.assertTrue((out_dir / "index_20261229_144511.html").is_file())
            self.assertTrue((json_dir / "balfolk_events_20261229_144511.json").is_file())
            self.assertEqual(
                sent_messages,
                [
                    (
                        "ℹ️ <b>No new balfolk events</b> <i>(respect 2026-12-28 08:00:00)</i>",
                        "HTML",
                        True,
                    )
                ],
            )
            self.assertEqual(sent_files, [])

    def test_new_events_sends_date_ordered_list_and_html_and_prunes_old(self) -> None:
        fixed_now = datetime(2026, 12, 29, 14, 45, 11)
        existing = _sample_event("umap", "Existing Ball", "2027-01-10")
        new_late = _sample_event("folkdance", "Late Fest", "2027-02-20", location="Gent, Belgium")
        new_early = _sample_event("agendatrad", "Early Bal", "2027-01-05")

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            json_dir = out_dir / "json"
            # Previous snapshot is older than 7 days -> must still be read before pruning!
            expired_prev = json_dir / "balfolk_events_20261220_093000.json"
            save_events_json([existing], expired_prev)
            expired_html = out_dir / "index_20261220_093000.html"
            expired_html.write_text("old", encoding="utf-8")

            rc, sent_messages, sent_files = self._run_batch_with_mocks(
                out_dir=out_dir,
                fixed_now=fixed_now,
                events_by_source={
                    "agendatrad": [new_early],
                    "umap": [existing],
                    "folkdance": [new_late],
                },
            )

            self.assertEqual(rc, 0)
            self.assertTrue((out_dir / "index_20261229_144511.html").is_file())
            self.assertTrue((json_dir / "balfolk_events_20261229_144511.json").is_file())
            # Old snapshot was used for diff AND then pruned
            self.assertFalse(expired_prev.exists())
            self.assertFalse(expired_html.exists())

            # Sent HTML list of 2 new events ordered by date (Early Bal before Late Fest)
            self.assertEqual(len(sent_messages), 1)
            msg, parse_mode, preview_disabled = sent_messages[0]
            self.assertEqual(parse_mode, "HTML")
            self.assertTrue(preview_disabled)
            self.assertIn("2026-12-20 09:30:00", msg)
            self.assertIn('<a href="https://example.org"><b>Early Bal</b></a>', msg)
            self.assertNotIn("Existing Ball", msg)
            self.assertLess(msg.index("Early Bal"), msg.index("Late Fest"))

            # Also sent the new HTML file with HTML caption (without "upcoming")
            self.assertEqual(len(sent_files), 1)
            self.assertEqual(Path(sent_files[0][0]).name, "index_20261229_144511.html")
            self.assertIn("3 events", sent_files[0][1] or "")
            self.assertNotIn("upcoming", (sent_files[0][1] or "").lower())
            self.assertEqual(sent_files[0][2], "HTML")

    def test_first_run_without_previous_snapshot_sends_html(self) -> None:
        fixed_now = datetime(2026, 12, 29, 14, 45, 11)
        ev = _sample_event("umap", "First Ball", "2027-01-10")

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            rc, sent_messages, sent_files = self._run_batch_with_mocks(
                out_dir=out_dir,
                fixed_now=fixed_now,
                events_by_source={"umap": [ev]},
            )
            self.assertEqual(rc, 0)
            self.assertEqual(sent_messages, [])
            self.assertEqual(len(sent_files), 1)
            html_path = Path(sent_files[0][0])
            self.assertEqual(html_path.name, "index_20261229_144511.html")
            html_content = html_path.read_text(encoding="utf-8")
            self.assertIn("ITALY_BOUNDS", html_content)
            self.assertIn("syncUi(false);", html_content)

    def test_failed_scrape_does_not_prune_existing_outputs(self) -> None:
        fixed_now = datetime(2026, 12, 29, 14, 45, 11)

        class _FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None) -> datetime:
                return fixed_now

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            json_dir = out_dir / "json"
            json_dir.mkdir(parents=True)
            old_json = json_dir / "balfolk_events_20261201_080000.json"
            old_html = out_dir / "index_20261201_080000.html"
            old_json.write_text("[]", encoding="utf-8")
            old_html.write_text("old", encoding="utf-8")

            with (
                mock.patch.object(batch_build, "datetime", _FixedDateTime),
                mock.patch.object(batch_build, "SCRAPER_REGISTRY", {"failing": _FailingScraper}),
            ):
                rc = batch_build.main(
                    ["--output-folder", str(out_dir), "--sources", "failing", "--skip-telegram"]
                )

            self.assertEqual(rc, 1)
            self.assertTrue(old_json.exists())
            self.assertTrue(old_html.exists())


if __name__ == "__main__":
    unittest.main()
