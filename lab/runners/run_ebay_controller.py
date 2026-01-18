import argparse
import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from src.stages.parser_ebay.container.app.parser_ebay.config import config
from src.stages.parser_ebay.local.controller import EbayPhotoController, EbayPhotoRequest
from src.stages.parser_ebay.container.app.parser_ebay.database.connection import Database
from src.stages.parser_ebay.container.app.parser_ebay.database import queries as db_queries

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def load_item_ids(path: str, limit: int | None) -> List[str]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Item IDs file not found: {path}")

    item_ids: List[str] = []
    for line in file_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        item_ids.append(line)
        if limit and len(item_ids) >= limit:
            break
    return item_ids


async def fetch_status_summary(item_ids: List[str]) -> dict:
    rows = await Database.fetch(db_queries.TASK_STATUS_BATCH, item_ids)
    status_by_item = {row["item_id"]: row for row in rows} if rows else {}

    final_results = {}
    pending = []
    timeout = []
    missing = []

    for item_id in item_ids:
        row = status_by_item.get(item_id)
        if not row:
            missing.append(item_id)
            continue
        status = row.get("status")
        result = row.get("result") or status
        final_results[item_id] = result
        if status in {"pending", "in_progress"}:
            pending.append(item_id)
        if result == "timeout":
            timeout.append(item_id)

    summary_rows = await Database.fetch(db_queries.TASK_RESULTS_SUMMARY, item_ids)
    summary = {row["final_result"]: row["count"] for row in summary_rows} if summary_rows else {}

    return {
        "final_results": final_results,
        "pending_item_ids": pending,
        "timeout_item_ids": timeout,
        "missing_item_ids": missing,
        "summary": summary,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Run eBay photo controller")
    parser.add_argument("--item-ids-file", required=True, help="Path to item_ids txt file")
    parser.add_argument("--output", required=True, help="Path to output JSON file")
    parser.add_argument("--servers-yaml", help="Path to servers.yaml (optional)")
    parser.add_argument("--container-path", help="Path to container directory (optional)")
    parser.add_argument("--limit", type=int, help="Limit number of item_ids")
    args = parser.parse_args()

    logger.info("Загрузка списка объявлений")
    item_ids = load_item_ids(args.item_ids_file, args.limit)
    logger.info(f"Загружено объявлений: {len(item_ids)}")

    controller = EbayPhotoController(
        servers_yaml_path=args.servers_yaml,
        container_path=args.container_path,
    )

    logger.info("Запуск контроллера")
    started_at = datetime.now(timezone.utc)
    result = await controller.start(EbayPhotoRequest(item_ids=item_ids))
    logger.info("Контроллер завершил работу")

    logger.info("Формирование итогового отчета")
    status_summary = await fetch_status_summary(item_ids)
    finished_at = datetime.now(timezone.utc)

    output = {
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "headless_mode": config.headless_mode,
        "requested_count": len(item_ids),
        "success_count": result.success_count,
        "error_count": result.error_count,
        "blocked_item_ids": result.blocked_item_ids,
        "deleted_item_ids": result.deleted_item_ids,
        "timeout_item_ids": result.timeout_item_ids,
        "status_summary": status_summary["summary"],
        "pending_item_ids": status_summary["pending_item_ids"],
        "timeout_item_ids_summary": status_summary["timeout_item_ids"],
        "missing_item_ids": status_summary["missing_item_ids"],
        "all_done": len(status_summary["pending_item_ids"]) == 0
        and len(status_summary["timeout_item_ids"]) == 0,
    }

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    await Database.close()

    duration = (finished_at - started_at).total_seconds()
    logger.info(
        f"Завершено: успешно={result.success_count}, "
        f"ошибки={result.error_count}, "
        f"время={duration:.0f}с"
    )
    logger.info(f"Результаты сохранены: {output_path}")


if __name__ == "__main__":
    asyncio.run(main())
