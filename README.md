# Balfolk Events Crawler

A lightweight Python batch crawler and static map generator for **Balfolk** dance and music events. It concurrently fetches upcoming events from multiple sources, merges them into a timestamped JSON snapshot (`balfolk_events_YYYYMMDD_HHMMSS.json`), builds a self-contained interactive Leaflet map (`index_YYYYMMDD_HHMMSS.html`) that can be opened locally via `file://` or served statically, and diffs newly added events against the previous extraction for Telegram notifications. Dated outputs older than 7 days are automatically pruned.

## Event Sources

| Source ID | Platform | Coverage | Mechanism |
| --- | --- | --- | --- |
| `agendatrad` | [AgendaTrad](https://agendatrad.org) | Europe | Cookie pre-flight + map JSON endpoint |
| `umap` | TuttoBalfolk (OpenStreetMap uMap) | Italy | uMap GeoJSON datalayer |
| `folkdance` | [Folkdance.page](https://folkdance.page) | International | JSON API + city geocoding |
| `portugal` | Agenda Danças Europeias | Portugal | Public Google Calendar `.ics` feed + RRULE expansion |

## Project Structure

```text
.
├── Dockerfile               # Container image running APScheduler
├── docker-compose.yml       # Compose config injecting .env & mounting ./output
├── env.template             # Template for Telegram & scheduler environment variables
├── build_and_run.sh         # Builds and runs scheduled crawler via docker compose
├── requirements.txt         # Python dependencies (requests, APScheduler)
└── src/
    ├── batch_build.py       # Batch orchestrator (scrape -> JSON -> static HTML -> Telegram)
    ├── scheduler.py         # APScheduler cron runner for Docker / daemon use
    ├── models/
    │   └── event.py         # Normalized EventPopup schema
    ├── scrapers/
    │   ├── base.py          # Abstract BaseScraper interface
    │   ├── agendatrad.py
    │   ├── umap.py
    │   ├── folkdance.py
    │   └── portugal_ical.py
    ├── utils/
    │   ├── TelegramBoot.py  # Telegram Bot API client for messages & index HTML
    │   ├── date_utils.py    # French/Italian date & range parsing
    │   ├── event_diff.py    # Snapshot diffing and new-event list formatting
    │   ├── geocoder.py      # Static city_coords.json cache + Open-Meteo fallback
    │   ├── ical_utils.py    # Zero-dependency RFC 5545 .ics + RRULE parser
    │   ├── http_client.py   # Shared requests.Session factory
    │   └── io_utils.py      # JSON load/save, timestamped naming & retention helpers
    ├── data/
    │   └── city_coords.json # Bundled city coordinates cache
    └── generator/
        ├── html_builder.py  # Embeds CSS, JS, and event JSON into index.html
        └── templates/       # index.html, app.js, styles.css
```

## Quick Start with Docker / Podman Compose

The container runs [`src/scheduler.py`](src/scheduler.py) using **APScheduler**, executing [`src/batch_build.py`](src/batch_build.py) on a cron schedule, writing timestamped results to `/app/output` (retaining the last 7 days by default), comparing against the previous extraction, and notifying via Telegram when credentials are configured in `.env`.

### 1. Configure `.env`

Copy `env.template` to `.env` and fill in your Telegram bot credentials (`.env` is gitignored):

```bash
cp env.template .env
```

### 2. Run with `build_and_run.sh` or Compose

```bash
# Build image and start scheduled crawler (loads .env automatically)
./build_and_run.sh

# Use podman-compose (or another compose CLI) instead of "docker compose"
# (can also be configured via COMPOSE_CMD in .env)
COMPOSE_CMD="podman-compose" ./build_and_run.sh

# Or run directly with docker compose / podman-compose (detached)
docker compose up -d --build

# Custom cron schedule and timezone
CRON_EXPRESSION="0 */6 * * *" TZ="Europe/Rome" ./build_and_run.sh

# Wait until the next scheduled cron tick instead of running on startup
RUN_ON_STARTUP=false ./build_and_run.sh

# Pass extra flags to batch_build.py (e.g., subset of sources or skip Telegram)
./build_and_run.sh --sources agendatrad umap --skip-telegram -v
```

Outputs are written to `./output` (ignored by `.gitignore`).

### Container Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `TELEGRAM_BOOT_NAME` | *(optional)* | Telegram bot display name / username |
| `TELEGRAM_BOOT_KEY` | *(optional)* | Telegram Bot API token from `@BotFather` |
| `TELEGRAM_DESTINATION_ID` | *(optional)* | Target Telegram user or group chat ID |
| `CRON_EXPRESSION` | `0 8 * * *` | Standard 5-field cron expression (default: every day at 08:00) |
| `RUN_ON_STARTUP` | `true` | Run `batch_build.py` immediately when the container starts (`true`/`false`) |
| `RETENTION_DAYS` | `7` | Number of days of dated output files to retain (`0` disables automatic deletion) |
| `TZ` | `UTC` | Timezone for cron evaluation (e.g. `Europe/Rome`) |

> When all three `TELEGRAM_*` variables are set (unless `--skip-telegram` is passed), `batch_build.py` compares the new extraction with the previous snapshot after creating `index_YYYYMMDD_HHMMSS.html`:
> - If **no new events** are found, it sends `"No new balfolk events respect <prev execution timestamp>"`.
> - If **new events** are found, it sends the date-ordered list of new events and uploads `index_YYYYMMDD_HHMMSS.html`.
> - If **no previous snapshot** exists yet, it uploads `index_YYYYMMDD_HHMMSS.html`.
> If none of the `TELEGRAM_*` variables are set, Telegram delivery is skipped.

### Manual Docker Commands

```bash
# Build the image
docker build -t balfolk-events-crawler .

# Run as a scheduled container with .env
docker run --rm \
  --env-file .env \
  -e CRON_EXPRESSION="0 8 * * *" \
  -e TZ="Europe/Rome" \
  -v "$(pwd)/output:/app/output" \
  balfolk-events-crawler

# Run once and exit (bypassing the scheduler)
docker run --rm \
  --env-file .env \
  --entrypoint python3 \
  -v "$(pwd)/output:/app/output" \
  balfolk-events-crawler \
  src/batch_build.py --output-folder /app/output
```

## Local Usage (Python)

### Setup

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Run the Batch Builder

```bash
# Scrape all sources and build output/index_YYYYMMDD_HHMMSS.html
python3 src/batch_build.py

# Write outputs to a custom folder
python3 src/batch_build.py --output-folder /path/to/output

# Scrape only specific sources
python3 src/batch_build.py --sources agendatrad folkdance

# Rebuild index_YYYYMMDD_HHMMSS.html from existing JSON snapshots without scraping
python3 src/batch_build.py --from-json

# Scrape JSON only (skip HTML generation)
python3 src/batch_build.py --skip-html

# Generate HTML without sending via Telegram
python3 src/batch_build.py --skip-telegram

# Override output retention window (default: 7 days; 0 disables cleanup)
python3 src/batch_build.py --retention-days 14
```

### Run the Scheduler Locally

```bash
CRON_EXPRESSION="0 8 * * *" python3 src/scheduler.py --output-folder output
```

## Generated Output

Running the batch builder produces timestamped files with a `_YYYYMMDD_HHMMSS` suffix (keeping extensions unaltered) and automatically removes dated outputs older than the last 7 days (`--retention-days` / `RETENTION_DAYS`):

```text
output/
├── index_YYYYMMDD_HHMMSS.html               # Standalone interactive Leaflet map
└── json/
    └── balfolk_events_YYYYMMDD_HHMMSS.json  # Merged events from all requested sources
```

Each entry in the JSON files follows the `EventPopup` schema:

```json
{
  "lat": 48.8534,
  "lng": 2.3488,
  "content": "<h4>...</h4>...",
  "evt_type": "balfolk",
  "source": "agendatrad",
  "start_date": "2026-05-15",
  "end_date": "2026-05-17"
}
```

### Static Map Features (`index.html`)
- Fullscreen Leaflet map with marker clustering and automatic `file://`-compatible OpenStreetMap tile selection (plus a tile layer switcher).
- Collapsible floating filter HUD with per-source counters, date presets (`All Dates`, `This Weekend`, `Next 7 Days`, `Next 30 Days`), custom From/To date pickers with a single-day **Bind** toggle, and fit-to-bounds button.
- Popup HTML sanitization via DOMPurify with an offline DOM-based fallback sanitizer.
