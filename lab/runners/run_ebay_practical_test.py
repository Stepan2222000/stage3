#!/usr/bin/env python3
"""
Run a practical end-to-end test for parser_ebay listing photo pipeline.
Supports direct (no proxy) mode and proxy mode.
"""
import os
import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


def _ensure_log_dir() -> None:
    if not os.environ.get("LOKI_LOG_DIR"):
        project_root = Path(__file__).resolve().parent.parent.parent
        log_dir = project_root / "lab" / "results" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        os.environ["LOKI_LOG_DIR"] = str(log_dir)


_ensure_log_dir()

from src.stages.parser_ebay.container.app.parser_ebay.main import Application
from src.stages.parser_ebay.container.app.parser_ebay.config import config
from src.stages.parser_ebay.container.app.parser_ebay.database.connection import Database
from src.stages.parser_ebay.container.app.parser_ebay.database import queries as db_queries
from src.stages.parser_ebay.container.app.parser_ebay.proxy.manager import ProxyManager
from src.stages.parser_ebay.container.app.parser_ebay.tasks.manager import TaskManager
from src.stages.parser_ebay.container.app.parser_ebay.browser.manager import BrowserManager
from src.stages.parser_ebay.container.app.parser_ebay.browser.cloudflare import CloudflareHandler, CloudflareError, PageLoadError
from src.stages.parser_ebay.container.app.parser_ebay.utils.logging import setup_logging


DEFAULT_ITEM_IDS = [
    "406174436859",
    "357349423131",
    "376252575785",
    "125737808345",
]


async def fetch_task(item_id: str) -> Optional[dict]:
    row = await Database.fetchrow(
        "SELECT id, item_id, retry_count FROM listing_tasks WHERE item_id=$1 ORDER BY created_at DESC LIMIT 1",
        item_id,
    )
    return dict(row) if row else None


async def fetch_status(task_id: int) -> Optional[dict]:
    row = await Database.fetchrow(
        "SELECT status, result, retry_count FROM listing_tasks WHERE id=$1",
        task_id,
    )
    return dict(row) if row else None


async def fetch_photo_count(item_id: str, since_ts) -> int:
    return await Database.fetchval(
        "SELECT COUNT(*) FROM ebay_photos WHERE item_id=$1 AND created_at >= $2",
        item_id,
        since_ts,
    ) or 0


async def run_test(item_ids: list[str], use_proxy: bool, timeout: int, output_path: Path) -> dict:
    setup_logging()
    start_ts = datetime.now(timezone.utc)
    results = {
        "started_at": start_ts.isoformat(),
        "headless_mode": config.headless_mode,
        "proxy_mode": "proxy" if use_proxy else "direct",
        "items": [],
        "completed": False,
    }

    if not await Database.is_connected():
        results["error"] = "db_connection_failed"
        return results

    await ProxyManager.cleanup_stale_locks(config.server_id)
    await TaskManager.cleanup_stale_tasks()

    worker_id = "manual-runner"
    proxy_manager = ProxyManager(worker_id, config.server_id)
    task_manager = TaskManager(worker_id, config.server_id)
    browser_manager = BrowserManager(worker_id)
    cf_handler = CloudflareHandler(worker_id)
    app = Application()

    try:
        proxy = None
        if use_proxy:
            proxy = await proxy_manager.acquire_proxy()
            if not proxy:
                results["error"] = "no_proxy_available"
                return results
        await browser_manager.create(proxy)

        for item_id in item_ids:
            item_result = {
                "item_id": item_id,
                "status": None,
                "result": None,
                "retry_count": None,
                "photos_saved": 0,
                "parsed_count": None,
                "errors": [],
            }

            task = await fetch_task(item_id)
            if not task:
                item_result["errors"].append("task_not_found")
                results["items"].append(item_result)
                continue

            await Database.execute(
                db_queries.LISTING_MARK_IN_PROGRESS,
                worker_id,
                config.server_id,
                task["id"],
            )
            task_manager._current_task = task

            try:
                await asyncio.wait_for(
                    app._process_listing(
                        task,
                        browser_manager,
                        task_manager,
                        proxy_manager,
                        cf_handler,
                    ),
                    timeout=timeout,
                )
            except asyncio.TimeoutError:
                item_result["errors"].append("timeout")
                await task_manager.return_current_task()
            except CloudflareError as e:
                item_result["errors"].append(f"CloudflareError: {e}")
                await task_manager.return_current_task()
            except PageLoadError as e:
                item_result["errors"].append(f"PageLoadError: {e}")
                await task_manager.return_current_task()
            except Exception as e:
                item_result["errors"].append(f"Error: {e}")
                await task_manager.return_current_task()

            status = await fetch_status(task["id"])
            if status:
                item_result["status"] = status.get("status")
                item_result["result"] = status.get("result")
                item_result["retry_count"] = status.get("retry_count")

            item_result["photos_saved"] = await fetch_photo_count(item_id, start_ts)

            if item_result["status"] == "completed" and browser_manager.page:
                try:
                    parsed_urls = await app._parse_gallery(browser_manager.page)
                    item_result["parsed_count"] = len(parsed_urls)
                except Exception as e:
                    item_result["errors"].append(f"parse_after_error: {e}")

            if (
                item_result["parsed_count"] is not None
                and item_result["parsed_count"] != item_result["photos_saved"]
            ):
                item_result["errors"].append(
                    f"count_mismatch parsed={item_result['parsed_count']} saved={item_result['photos_saved']}"
                )

            results["items"].append(item_result)

    finally:
        await browser_manager.close()
        await proxy_manager.release_proxy()
        await Database.close()

    results["completed"] = True
    results["finished_at"] = datetime.now(timezone.utc).isoformat()
    results["all_ok"] = all(
        (item["status"] in {"completed", "no_images", "not_found", "item_deleted"})
        and not item["errors"]
        and (
            item["status"] != "completed"
            or (item["photos_saved"] and item["parsed_count"] == item["photos_saved"])
        )
        for item in results["items"]
    )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Practical test for parser_ebay")
    parser.add_argument("--item-id", action="append", dest="item_ids", help="eBay item_id (repeatable)")
    parser.add_argument("--use-proxy", action="store_true", help="Use proxies from DB")
    parser.add_argument("--timeout", type=int, default=300, help="Timeout per item in seconds")
    parser.add_argument(
        "--output",
        type=str,
        default="results/ebay_photo_practical_test.json",
        help="Path to JSON results file",
    )
    args = parser.parse_args()

    item_ids = args.item_ids or DEFAULT_ITEM_IDS
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    results = asyncio.run(run_test(item_ids, args.use_proxy, args.timeout, output_path))
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if results.get("all_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
