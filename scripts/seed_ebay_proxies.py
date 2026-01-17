import argparse
import asyncio
from pathlib import Path
from typing import List

from src.stages.parser_ebay.container.app.parser_ebay.database.connection import Database

DEFAULT_PROXIES = [
    "95.164.110.193:9818:PnvWYW:xWRqb1",
    "168.0.212.149:9235:PnvWYW:xWRqb1",
    "134.195.155.186:9123:PnvWYW:xWRqb1",
    "94.131.54.242:9240:PnvWYW:xWRqb1",
    "186.179.61.112:9987:PnvWYW:xWRqb1",
    "23.229.17.5:9483:PnvWYW:xWRqb1",
    "191.102.172.142:9755:PnvWYW:xWRqb1",
    "168.228.47.238:9616:PnvWYW:xWRqb1",
    "23.236.138.86:9455:PnvWYW:xWRqb1",
]


def load_proxies(path: str | None) -> List[str]:
    if not path:
        return DEFAULT_PROXIES

    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Proxy file not found: {path}")

    proxies: List[str] = []
    for line in file_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        proxies.append(line)
    return proxies


async def seed_proxies(proxies: List[str]) -> int:
    if not proxies:
        return 0

    upsert_sql = """
        INSERT INTO proxies (
            proxy_string,
            is_frozen,
            frozen_until,
            cloudflare_fail_count,
            is_active,
            worker_id,
            server_id,
            last_used,
            created_at
        )
        VALUES ($1, FALSE, NULL, 0, FALSE, NULL, NULL, NULL, NOW())
        ON CONFLICT (proxy_string) DO UPDATE SET
            is_frozen = FALSE,
            frozen_until = NULL,
            cloudflare_fail_count = 0,
            is_active = FALSE,
            worker_id = NULL,
            server_id = NULL,
            last_used = NULL
    """

    for proxy in proxies:
        await Database.execute(upsert_sql, proxy)

    return len(proxies)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Seed eBay proxies into DB")
    parser.add_argument("--proxies-file", help="Path to proxies file (ip:port:user:pass)")
    args = parser.parse_args()

    proxies = load_proxies(args.proxies_file)
    count = await seed_proxies(proxies)
    await Database.close()

    print(f"seeded_proxies: {count}")


if __name__ == "__main__":
    asyncio.run(main())
