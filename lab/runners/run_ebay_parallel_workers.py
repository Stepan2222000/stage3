#!/usr/bin/env python3
"""
Run parallel workers for parser_ebay using item_ids from a txt file.
No-proxy mode is supported for local testing.
"""
import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


def _ensure_log_dir() -> None:
    if not os.environ.get("LOKI_LOG_DIR"):
        project_root = Path(__file__).resolve().parent.parent
        os.environ["LOKI_LOG_DIR"] = str(project_root / "logs")


_ensure_log_dir()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.stages.parser_ebay.container.app.parser_ebay.main import Application
from src.stages.parser_ebay.container.app.parser_ebay.config import config
from src.stages.parser_ebay.container.app.parser_ebay.database.connection import Database
from src.stages.parser_ebay.container.app.parser_ebay.database import queries as db_queries
from src.stages.parser_ebay.container.app.parser_ebay.proxy.manager import ProxyManager
from src.stages.parser_ebay.container.app.parser_ebay.tasks.manager import TaskManager
from src.stages.parser_ebay.container.app.parser_ebay.browser.manager import BrowserManager
from src.stages.parser_ebay.container.app.parser_ebay.browser.cloudflare import CloudflareHandler, CloudflareError, PageLoadError
from src.stages.parser_ebay.container.app.parser_ebay.utils.logging import setup_logging, set_worker_context, set_batch_context


def read_item_ids(file_path: Path) -> list[str]:
    lines = file_path.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip()]


async def fetch_task_summary(task_id: int) -> Optional[dict]:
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


async def run_workers(
    item_ids: list[str],
    workers_count: int,
    timeout: int,
    output_path: Path,
    use_proxy: bool,
) -> dict:
    setup_logging()
    start_ts = datetime.now(timezone.utc)
    results = {
        "started_at": start_ts.isoformat(),
        "headless_mode": config.headless_mode,
        "proxy_mode": "proxy" if use_proxy else "direct",
        "workers": workers_count,
        "items": {},
        "errors": [],
        "completed": False,
    }

    if not await Database.is_connected():
        results["error"] = "db_connection_failed"
        return results

    await ProxyManager.cleanup_stale_locks(config.server_id)
    await TaskManager.cleanup_stale_tasks()

    seeder = TaskManager("manual-seed", config.server_id)
    created = await seeder.create_listing_tasks(item_ids)
    results["created_tasks"] = len(created)

    lock = asyncio.Lock()

    async def save_results() -> None:
        snapshot = dict(results)
        snapshot["items"] = list(results["items"].values())
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    async def record_error(item_id: str, error: str) -> None:
        async with lock:
            results["errors"].append({"item_id": item_id, "error": error})
            await save_results()

    async def update_item(item_id: str, data: dict) -> None:
        async with lock:
            results["items"][item_id] = data
            await save_results()

    async def worker_loop(worker_index: int) -> None:
        worker_id = f"manual-parallel-{worker_index}"
        set_worker_context(worker_id, config.server_id)
        set_batch_context(config.batch_id)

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
                    await record_error("worker", f"no_proxy_available worker={worker_id}")
                    return
            await browser_manager.create(proxy)

            while True:
                task_type, task = await task_manager.get_next_task()
                if not task:
                    pending = await Database.fetchval(db_queries.LISTING_PENDING_COUNT)
                    if pending == 0:
                        break
                    await asyncio.sleep(2)
                    continue

                if task_type != "listing":
                    await asyncio.sleep(1)
                    continue

                item_id = task["item_id"]
                item_result = {
                    "item_id": item_id,
                    "status": None,
                    "result": None,
                    "retry_count": None,
                    "photos_saved": 0,
                    "errors": [],
                }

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

                status_row = await fetch_task_summary(task["id"])
                if status_row:
                    item_result["status"] = status_row.get("status")
                    item_result["result"] = status_row.get("result")
                    item_result["retry_count"] = status_row.get("retry_count")

                item_result["photos_saved"] = await fetch_photo_count(item_id, start_ts)
                await update_item(item_id, item_result)

        finally:
            await browser_manager.close()
            await proxy_manager.release_proxy()

    await save_results()
    await asyncio.gather(*(worker_loop(i + 1) for i in range(workers_count)))

    async with lock:
        results["completed"] = True
        results["finished_at"] = datetime.now(timezone.utc).isoformat()
        results["status_counts"] = {}
        for item in results["items"].values():
            status = item.get("status") or "unknown"
            results["status_counts"][status] = results["status_counts"].get(status, 0) + 1
        results["all_ok"] = all(
            (item["status"] in {"completed", "no_images", "not_found", "item_deleted"})
            and not item["errors"]
            for item in results["items"].values()
        )
        await save_results()

    await Database.close()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run parser_ebay workers in parallel")
    parser.add_argument(
        "--item-ids-file",
        type=str,
        default="ebay_item_ids.txt",
        help="Path to txt file with item_id per line",
    )
    parser.add_argument("--workers", type=int, default=5, help="Number of workers")
    parser.add_argument("--timeout", type=int, default=300, help="Timeout per item in seconds")
    parser.add_argument("--use-proxy", action="store_true", help="Use proxies from DB")
    parser.add_argument(
        "--output",
        type=str,
        default="results/ebay_parallel_test.json",
        help="Path to JSON results file",
    )
    args = parser.parse_args()

    item_ids = read_item_ids(Path(args.item_ids_file).resolve())
    output_path = Path(args.output).resolve()

    results = asyncio.run(
        run_workers(
            item_ids=item_ids,
            workers_count=args.workers,
            timeout=args.timeout,
            output_path=output_path,
            use_proxy=args.use_proxy,
        )
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if results.get("all_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
