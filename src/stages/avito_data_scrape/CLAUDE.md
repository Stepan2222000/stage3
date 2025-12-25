# Avito Data Scraper

Async scraper for collecting listing data from Avito. Uses PostgreSQL (asyncpg) for storing tasks, listings and images.

## Project Structure

```
avito_data_scrape/
├── CLAUDE.md                     # Project documentation
├── proxies.txt                   # Proxy file (ip:port:user:password)
├── sever_data.txt                # Server data
├── app/
│   ├── __init__.py               # Main module, exports classes
│   ├── models.py                 # Data Models (dataclasses)
│   ├── database.py               # Singleton Database (asyncpg pool)
│   └── controller.py             # Controller for scraping management
└── migrations/
    └── 001_init_schema.sql       # SQL migration for schema creation
```

## File Descriptions

### app/__init__.py
Main package module. Exports:
- **Task, TaskStatus, Listing, Image, Proxy, TaskData** - data models
- **Database** - singleton class for DB operations
- **Controller** - scraping controller

### app/models.py
Data Models for Avito Image Scraper (dataclasses):

| Model | Table | Description |
|-------|-------|-------------|
| **Task** | `image_scraper.tasks` | Scraping task for listing |
| **TaskStatus** | - | Enum: pending, processing, completed, failed, removed |
| **Listing** | `image_scraper.listings` | Parsed listing data (title, price, description, characteristics) |
| **Image** | `image_scraper.images` | Image with SHA256 deduplication |
| **Proxy** | `image_scraper.proxies` | Proxy from pool |
| **TaskData** | - | Helper class for articulum + avito_item_id |

Each model has methods:
- `from_row(row)` - create from asyncpg Record
- `to_dict()` - serialize to dict

### app/database.py
Singleton **Database** class for PostgreSQL via asyncpg.

**Key methods:**
- `get_pool()` - singleton connection pool
- `close_pool()` - close pool with timeout

**Task Operations (REQ-DB-002):**
- `acquire_task(worker_id)` - atomic task acquisition (FOR UPDATE SKIP LOCKED)
- `update_task_status(task_id, status)` - update status
- `update_heartbeat(task_id)` - update heartbeat
- `get_stuck_tasks(timeout_minutes)` - find stuck tasks
- `reset_stuck_tasks(task_ids)` - return stuck tasks to queue

**Proxy Operations (REQ-DB-003):**
- `acquire_proxy(worker_id)` - atomic proxy acquisition
- `block_proxy(proxy_id)` - block proxy (403/407)
- `release_proxy(proxy_id)` - release proxy
- `get_proxy_stats()` - proxy statistics

**Listing/Image Operations:**
- `save_listing(listing_data)` - save listing
- `save_image(listing_id, order, data, hash)` - save image with deduplication

**Bulk Operations:**
- `create_tasks_bulk(tasks)` - bulk task creation (ON CONFLICT DO NOTHING)
- `load_proxies_bulk(proxies)` - full proxy replacement

**Statistics:**
- `get_task_stats()` - pending/processing/completed/failed/removed/total

### app/controller.py
Controller for scraping process management.

**Data source:**
- Connects to **zamer_sys** (81.30.105.134:5419) to get listings with `final_passed=true`

**Key methods:**
- `query_zamer_sys(articles)` - query listings by article list
- `query_zamer_sys_all_passed(limit)` - all listings with final_passed=true
- `create_tasks(tasks)` - create tasks in image_scraper.tasks
- `create_tasks_from_articles(articles)` - combines query + create
- `load_proxies(file_path)` - load proxies from file
- `load_articles_from_file(file_path)` - load articles from txt/csv
- `get_progress()` - current processing progress
- `get_proxy_status()` - proxy pool status

**Standalone function:**
- `run_scraping_workflow(articles_file, proxies_file, limit)` - run full workflow

### migrations/001_init_schema.sql
SQL migration for **image_scraper** schema creation.

**Tables:**
- **tasks** - scraping tasks (id, articulum, avito_item_id, status, attempts, worker_id, heartbeat_at)
- **listings** - parsed data (task_id, title, price, description, seller_name, characteristics JSONB)
- **images** - images (listing_id, image_order, image_data BYTEA, image_hash UNIQUE, file_size)
- **proxies** - proxy pool (proxy_address, is_blocked, is_in_use, worker_id)

**Indexes:**
- `idx_tasks_status` - for status selection
- `idx_tasks_heartbeat` - for stuck task search (WHERE status='processing')
- `idx_images_hash` - UNIQUE for SHA256 deduplication
- `idx_proxies_available` - for atomic acquisition

**Triggers:**
- `update_updated_at_column()` - auto-update updated_at

## Configuration

### Database (image_scraper)
```
Host: 81.30.105.134
Port: 5401
Database: ebay_validation_info
Schema: image_scraper
```

Override via env: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`

### Data source (zamer_sys)
```
Host: 81.30.105.134
Port: 5419
Database: zamer_sys
```

Override via env: `ZAMER_HOST`, `ZAMER_PORT`, `ZAMER_DB`, `ZAMER_USER`, `ZAMER_PASSWORD`

## Architecture

```
zamer_sys (source)                image_scraper (storage)
        |                                  |
        v                                  v
+-------------------+             +-------------------+
| analytics_        |             | tasks             |
| articulum_        |------------>| listings          |
| report            |             | images            |
| (final_passed)    |             | proxies           |
+-------------------+             +-------------------+
        |                                  ^
        |                                  |
        +-------------Controller-----------+
```

## Workflow

1. **Load proxies** - `controller.load_proxies("proxies.txt")`
2. **Query zamer_sys** - get avito_item_id with final_passed=true
3. **Create tasks** - bulk insert into image_scraper.tasks
4. **Workers** - atomic task acquisition (FOR UPDATE SKIP LOCKED)
5. **Scraping** - parse listing, save listing + images
6. **Monitoring** - get_progress(), reset_stuck_tasks()

## Validates (KIRO specs)

- **REQ-DB-001** - Load data from zamer_sys
- **REQ-DB-002** - Atomic task acquisition
- **REQ-DB-003** - Atomic proxy acquisition
- **REQ-DB-004** - Heartbeat and stuck task recovery
- **REQ-DB-005** - Load proxies from file
- **REQ-PAR-002** - Parse and save listing data
- **REQ-PAR-003** - Browser management with proxy
- **REQ-INF-002** - Worker isolation (Xvfb + subprocess)
- **REQ-INF-003** - Progress monitoring

---

## Iteration 2: Worker Pool & Browser Infrastructure

### Container Structure (Docker)

```
avito_data_scrape/
├── container/                    # DOCKER CONTAINER
│   ├── app/
│   │   ├── __init__.py           # Package exports
│   │   ├── main.py               # WorkerPool + entrypoint
│   │   ├── worker.py             # Worker (main loop + parse_card) - Iteration 4
│   │   ├── browser_manager.py    # BrowserManager (Playwright)
│   │   ├── heartbeat_monitor.py  # HeartbeatMonitor + HeartbeatUpdater
│   │   ├── parser.py             # Parser (save to DB only) - Iteration 4
│   │   └── logging_config.py     # Structured JSON logging (structlog)
│   ├── Dockerfile
│   ├── docker-compose.yml
│   └── requirements.txt
│
└── tests/                        # pytest-bdd tests
    └── features/
        ├── worker_isolation.feature
        ├── heartbeat.feature
        ├── browser.feature
        └── test_*.py
```

### Container Components

#### WorkerPool (`container/app/main.py`)
Manages N workers as asyncio subprocesses with Xvfb isolation.

**Key features:**
- Each worker runs in separate subprocess with unique Xvfb display (:1, :2, ..., :N)
- Automatic restart of crashed workers
- Graceful shutdown with 30s timeout
- HeartbeatMonitor for stuck task recovery

**Configuration (env vars):**
- `WORKERS_COUNT=15` - number of workers
- `GRACEFUL_SHUTDOWN_TIMEOUT=30` - shutdown timeout in seconds
- `HEARTBEAT_TIMEOUT_MINUTES=5` - stuck task timeout
- `HEARTBEAT_CHECK_INTERVAL=60` - check interval for stuck tasks

#### Worker (`container/app/worker.py`)
Main task processing loop with parse_card integration (Iteration 4).

**Lifecycle:**
1. Initialize: acquire proxy, create browser
2. Main loop: acquire task → parse_card → save data → heartbeat
3. Cleanup: release proxy, close browser

**Task Processing Flow (Iteration 4):**
```
page.goto(url) → parse_card(page, response) → CardParseResult
                      ↓
    ┌─────────────────┼─────────────────────────────────────┐
    │                 │                                     │
    │   SUCCESS       │  → Parser.save_card_data()           │
    │                 │    (save to DB)                     │
    │                 │                                     │
    │   PROXY_BLOCKED → block proxy, get new, retry          │
    │   NOT_FOUND     → mark task REMOVED                    │
    │   CAPTCHA_FAILED→ return to queue (no increment)       │
    │   PAGE_NOT_DETECTED → retry with increment             │
    └────────────────────────────────────────────────────────┘
```

**Key change in Iteration 4:**
- `DetectorHandler` removed (логика внутри библиотеки)
- Single call: `parse_card(page, response, fields, max_captcha_attempts=30)`
- Library handles: detection, captcha solving, HTML parsing, image downloading

#### BrowserManager (`container/app/browser_manager.py`)
Playwright browser lifecycle management.

**Key features:**
- Creates browser with proxy (headless=False for Xvfb)
- Long-lived browser (reused for multiple tasks)
- Recreates browser on proxy block (403/407)

#### HeartbeatMonitor (`container/app/heartbeat_monitor.py`)
Stuck task recovery.

**Key features:**
- Checks for stuck tasks every 60 seconds
- Returns tasks to pending if heartbeat > 5 minutes old
- HeartbeatUpdater updates heartbeat every 30 seconds during processing

### Running Container

```bash
# Build and run
cd avito_data_scrape/container
docker-compose up --build

# Or directly
docker build -t avito-scraper .
docker run -e WORKERS_COUNT=15 avito-scraper
```

### Testing

```bash
# Install test dependencies
pip install pytest-bdd freezegun

# Run tests
cd avito_data_scrape
pytest tests/ -v
```

### Key Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| Heartbeat update interval | 30s | Worker updates heartbeat_at |
| Heartbeat check interval | 60s | Monitor checks for stuck tasks |
| Heartbeat timeout | 5min | Task considered stuck |
| Graceful shutdown timeout | 30s | Max wait for worker shutdown |
| Worker monitor interval | 5s | Check worker process status |
| Page timeout | 30s | Playwright page.goto timeout |
| Xvfb resolution | 1920x1080x24 | Virtual display resolution |

---

## Iteration 4: Migration to New avito-library API

**Status: COMPLETED**

Migration from manual state detection (DetectorHandler + Strategy Pattern) to unified `parse_card()` API.

**Validates:** REQ-PAR-001, REQ-PAR-002, REQ-PAR-004

### Key Changes

**Before (Iteration 3):**
- Manual state detection: `detect_page_state()` → 9 states
- Manual captcha solving: `resolve_captcha_flow()`
- Manual HTML parsing: `parse_card(html)`
- DetectorHandler with 7 Strategy classes (~475 lines)
- 3-4 library calls per task

**After (Iteration 4):**
- Single call: `parse_card(page, response, fields, max_captcha_attempts=30)`
- Library handles everything internally
- DetectorHandler deleted
- ~550 lines of code removed

### New avito-library API

```python
from avito_library import parse_card, CardParseStatus

result = await parse_card(
    page,
    response,
    fields=['title', 'price', 'description', 'seller', 'characteristics', 'images'],
    max_captcha_attempts=30,
)

# CardParseStatus enum:
# - SUCCESS: card parsed, data in result.data
# - PROXY_BLOCKED: 403/407, need new proxy
# - NOT_FOUND: 404/410, listing removed
# - CAPTCHA_FAILED: captcha not solved after max_attempts
# - PAGE_NOT_DETECTED: unknown page state
```

### CardData from Library

```python
# result.data contains:
@dataclass
class CardData:
    title: Optional[str]
    price: Optional[int]
    seller: Optional[dict]  # {"name": ..., "profile_url": ...}
    description: Optional[str]
    characteristics: Optional[dict]
    images: Optional[list[bytes]]
    images_errors: Optional[list[str]]
```

**Note:** `seller` is now a dict, not a string. Parser extracts `seller_name` from `seller.get("name", "")`.

### Updated Components

#### Worker (`container/app/worker.py`)

**New method `_process_page()`:**
```python
async def _process_page(self, task, page, response):
    result = await parse_card(
        page, response,
        fields=['title', 'price', 'description', 'seller', 'characteristics', 'images'],
        max_captcha_attempts=30,
    )

    if result.status == CardParseStatus.SUCCESS:
        await self._save_card_data(task, result.data)
    elif result.status == CardParseStatus.PROXY_BLOCKED:
        await self._handle_proxy_block(task, "Proxy blocked")
    elif result.status == CardParseStatus.NOT_FOUND:
        await Database.update_task_status(task.id, TaskStatus.REMOVED)
    elif result.status == CardParseStatus.CAPTCHA_FAILED:
        await self._handle_captcha_failed(task)
    elif result.status == CardParseStatus.PAGE_NOT_DETECTED:
        await self._handle_task_retry(task, "Page state not detected")
```

**Stubs for testing:** When avito-library not installed, worker uses stub classes.

#### Parser (`container/app/parser.py`)

**Simplified to save only:**
- Removed: `CardData` class (uses library's)
- Removed: `parse_card` wrapper
- New method: `save_card_data(task, card_data)` → (listing_id, errors)
- Updated: `_save_listing()` extracts `seller_name` from `seller` dict

### Retry Logic (unchanged)

| Status | Attempts | Proxy | Action |
|--------|----------|-------|--------|
| `PROXY_BLOCKED` | NO increment | Block | New proxy, retry |
| `CAPTCHA_FAILED` | NO increment | Keep | Return to queue |
| `PAGE_NOT_DETECTED` | Increment | Keep | Retry (max 5) |
| `NOT_FOUND` | — | — | Mark REMOVED |
| `SUCCESS` | — | — | Save data |

### Constants

| Constant | Value | Description |
|----------|-------|-------------|
| MAX_TASK_ATTEMPTS | 5 | Max retry attempts for task issues |
| max_captcha_attempts | 30 | Passed to parse_card (library default) |
| PAGE_TIMEOUT | 60000ms | Playwright page.goto timeout |

### Deleted Files

- `container/app/detector_handler.py` (~475 lines)
- Removed exports from `__init__.py`: DetectorHandler, Action, ActionType, CardData

### Structured Logging

All components use `structlog` for JSON-formatted logs:

```python
from .logging_config import get_logger
logger = get_logger(__name__)

logger.info("parse_card result", worker_id=self.worker_id, task_id=task.id, status=result.status.value)
```
