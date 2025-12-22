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
│   │   ├── worker.py             # Worker (main loop)
│   │   ├── browser_manager.py    # BrowserManager (Playwright)
│   │   ├── heartbeat_monitor.py  # HeartbeatMonitor + HeartbeatUpdater
│   │   ├── detector_handler.py   # DetectorHandler (Strategy Pattern) - Iteration 3
│   │   ├── parser.py             # Parser (parse_card + save) - Iteration 3
│   │   └── logging_config.py     # Structured JSON logging (structlog)
│   ├── Dockerfile
│   ├── docker-compose.yml
│   └── requirements.txt
│
└── tests/                        # pytest-bdd tests
    ├── conftest.py
    ├── test_detectors.py         # Detector handler tests - Iteration 3
    ├── test_parsing.py           # Parser tests - Iteration 3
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
Main task processing loop with DetectorHandler and Parser integration (Iteration 3).

**Lifecycle:**
1. Initialize: acquire proxy, create browser
2. Main loop: acquire task → process with DetectorHandler → heartbeat
3. Cleanup: release proxy, close browser

**Task Processing Flow (Iteration 3):**
```
page.goto(url) → DetectorHandler.handle() → Action → execute_action()
                      ↓
    ┌─────────────────┼─────────────────────────────────────┐
    │                 │                                     │
 RETRY_WITH_NEW_PROXY │  SAVE_DATA → Parser.parse_and_save() │
 (block proxy, retry) │  (parse HTML, save to DB)           │
                      │                                     │
              RETRY_TASK                           MARK_REMOVED/FAILED
         (return to queue)                      (update task status)
```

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

## Iteration 3: Detection & Parsing (avito-library Integration)

**Status: COMPLETED**

Integration with avito-library for page state detection, captcha solving, and card parsing.

**Validates:** REQ-PAR-001, REQ-PAR-002, REQ-PAR-004

### New Components

#### DetectorHandler (`container/app/detector_handler.py`)
Handles 9 detector states from avito-library using **Strategy Pattern**.

**Architecture:**
```
DetectorHandler
    ├── DETECTOR_STRATEGIES (mapping)
    │   ├── proxy_block_403_detector → ProxyBlockStrategy
    │   ├── proxy_auth_407_detector  → ProxyBlockStrategy
    │   ├── proxy_block_429_detector → CaptchaStrategy
    │   ├── captcha_geetest_detector → CaptchaStrategy
    │   ├── continue_button_detector → CaptchaStrategy
    │   ├── removed_or_not_found_detector → RemovedStrategy
    │   ├── card_found_detector      → CardFoundStrategy
    │   └── not_detected             → NotDetectedStrategy
    │
    └── _unknown_strategy → UnknownStrategy (edge case)
```

**Strategy Classes:**

| Strategy | Detectors | Action |
|----------|-----------|--------|
| `ProxyBlockStrategy` | 403, 407 | Block proxy → RETRY_WITH_NEW_PROXY |
| `CaptchaStrategy` | captcha, 429, continue | resolve_captcha_flow() → re-detect |
| `RemovedStrategy` | removed_or_not_found | MARK_REMOVED |
| `CardFoundStrategy` | card_found | Get HTML → SAVE_DATA |
| `NotDetectedStrategy` | not_detected | RETRY_TASK or MARK_FAILED (max 5 attempts) |
| `UnknownStrategy` | unknown | MARK_FAILED |

**ActionType Enum:**
```python
class ActionType(str, Enum):
    RETRY_WITH_NEW_PROXY = "RETRY_WITH_NEW_PROXY"  # Proxy blocked
    RETRY_TASK = "RETRY_TASK"                       # Task issue, return to queue
    MARK_REMOVED = "MARK_REMOVED"                   # Listing removed (404/410)
    SAVE_DATA = "SAVE_DATA"                         # Card found, parse & save
    MARK_FAILED = "MARK_FAILED"                     # Max attempts reached
```

**Key methods:**
- `handle(page, response, task, proxy)` → Action
- `_handle_state(page, task, proxy, state)` → Action (via strategy)

#### Parser (`container/app/parser.py`)
Parses card data via avito-library and saves to DB.

**Algorithm 3 (from design.md):**
1. `parse_card(html)` → CardData (title, price, description, seller, characteristics, images)
2. Save listing to `image_scraper.listings` table
3. Save images with SHA256 deduplication to `image_scraper.images` table

**CardData dataclass:**
```python
@dataclass
class CardData:
    title: str
    price: int
    description: str
    seller_name: str
    characteristics: Dict[str, str]  # → JSONB
    images: List[bytes]              # Binary image data
    images_errors: List[str]         # Download errors (partial parsing)
    seller_url: Optional[str]
```

**Key methods:**
- `parse_and_save(html, task)` → listing_id or None
- `parse_and_save_with_errors(html, task)` → (listing_id, errors)
- `_save_listing(task, card_data)` → listing_id
- `_save_images(listing_id, images)` → (saved_count, skipped_duplicates)

**SHA256 Deduplication:**
```python
image_hash = hashlib.sha256(image_bytes).hexdigest()
exists = await Database.image_exists_by_hash(image_hash)
if not exists:
    await Database.save_image(listing_id, order, image_bytes, image_hash, file_size)
```

### avito-library Integration

**Functions used:**
```python
from avito_library import detect_page_state, resolve_captcha_flow, parse_card

# Detection
state = await detect_page_state(page, last_response=response)
# Returns: "proxy_block_403_detector", "card_found_detector", etc.

# Captcha solving
html, success = await resolve_captcha_flow(page, max_attempts=3)

# Card parsing
card_data = await parse_card(html, fields=['title', 'price', 'description',
                                            'seller', 'characteristics', 'images'])
```

**Stub mode:** When avito-library is not installed, stubs are used for testing.

### Retry Logic (REQ-PAR-004)

**Proxy problems (attempts NOT increased):**
- `proxy_block_403_detector` → block proxy, get new proxy, retry
- `proxy_auth_407_detector` → block proxy, get new proxy, retry
- Captcha not solved → release proxy (NOT block!), return task to queue

**Task problems (attempts += 1):**
- `not_detected` → increment attempts, retry until MAX_TASK_ATTEMPTS (5)
- After 5 attempts with not_detected → MARK_FAILED

### Constants

| Constant | Value | Description |
|----------|-------|-------------|
| MAX_TASK_ATTEMPTS | 5 | Max retry attempts for task issues |
| MAX_CAPTCHA_ATTEMPTS | 3 | Max captcha solving attempts |
| PAGE_TIMEOUT | 30000ms | Playwright page.goto timeout |

### Testing

**Test files:**
- `tests/test_detectors.py` - DetectorHandler unit tests
- `tests/test_parsing.py` - Parser unit tests

**Run tests:**
```bash
cd avito_data_scrape
pytest tests/test_detectors.py tests/test_parsing.py -v
```

### Structured Logging

All components use `structlog` for JSON-formatted logs:

```python
from .logging_config import get_logger
logger = get_logger(__name__)

logger.info("Card found", worker_id=self.worker_id, task_id=task.id,
            avito_item_id=task.avito_item_id, action="SAVE_DATA")
```

**Log fields:**
- `timestamp` - ISO format
- `level` - INFO, WARNING, ERROR
- `worker_id` - Worker identifier
- `task_id` - Task ID
- `message` - Log message
- Context-specific fields (proxy_id, detector, action, etc.)

### Design Notes (Implementation vs design.md)

**NotDetectedStrategy refinement:**

Design.md Algorithm 2 step 5 shows simplified flow:
```
5. ELIF state == "not_detected":
   RETURN Action(type="MARK_FAILED", ...)
```

Implementation (NotDetectedStrategy) adds **retry logic** per REQ-PAR-004:
```python
if new_attempts >= MAX_TASK_ATTEMPTS:
    return Action(type=ActionType.MARK_FAILED, ...)
else:
    return Action(type=ActionType.RETRY_TASK, ...)  # Retry with incremented attempts
```

**CaptchaStrategy proxy handling:**

When captcha is NOT solved, implementation **releases** proxy (NOT blocks):
```python
# Капча не решена — освобождаем прокси (НЕ блокируем!)
await Database.release_proxy(proxy.id)
return Action(type=ActionType.RETRY_TASK, ...)
```

This follows REQ-PAR-004-1: "При проблеме с прокси (403/407): прокси блокируется, задача возвращается в очередь **без** увеличения attempts."

Captcha failure ≠ proxy block, so proxy is released for reuse.
