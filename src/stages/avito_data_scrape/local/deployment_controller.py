"""
Deployment Controller - оркестрация деплоя и мониторинга.

REQ-INF-001, REQ-INF-003, REQ-INF-004: Полный workflow.
"""
import asyncio
from typing import Optional
import structlog

from .config_loader import ConfigLoader, ServerConfig, DatabaseConfig
from .deployer import Deployer, DeployResult
from .progress_monitor import ProgressMonitor, TaskStats

logger = structlog.get_logger(__name__)


class DeploymentController:
    """
    Контроллер деплоя и мониторинга.

    Объединяет:
    - ConfigLoader: загрузка конфигурации
    - Deployer: деплой на серверы
    - ProgressMonitor: мониторинг прогресса
    """

    def __init__(
        self,
        servers_yaml_path: str = "servers.yaml",
        env_path: str = ".env",
        local_container_path: str = "container/",
        remote_path: str = "/root/avito-scraper"
    ):
        self.config_loader = ConfigLoader(servers_yaml_path, env_path)
        self.local_container_path = local_container_path
        self.remote_path = remote_path

        self._servers: Optional[list[ServerConfig]] = None
        self._db_config: Optional[DatabaseConfig] = None
        self._deployer: Optional[Deployer] = None
        self._monitor: Optional[ProgressMonitor] = None

    def load_config(self):
        """Загрузка конфигурации."""
        logger.info("Loading configuration")
        self._servers = self.config_loader.load_servers()
        self._db_config = self.config_loader.load_db_config()
        logger.info(
            "Configuration loaded",
            servers_count=len(self._servers),
            db_host=self._db_config.host
        )

    async def deploy(self) -> list[DeployResult]:
        """
        Деплой на все серверы.

        REQ-INF-001: Параллельный деплой.
        """
        if self._servers is None:
            self.load_config()

        self._deployer = Deployer(
            servers=self._servers,
            db_config=self._db_config,
            local_container_path=self.local_container_path,
            remote_path=self.remote_path
        )

        return await self._deployer.deploy_to_servers()

    async def monitor(self, db_pool=None, poll_interval: float = 10.0) -> TaskStats:
        """
        Мониторинг прогресса.

        REQ-INF-003: tqdm + поллинг БД.
        """
        self._monitor = ProgressMonitor(
            db_pool=db_pool,
            poll_interval=poll_interval
        )

        return await self._monitor.start_monitoring()

    async def stop_servers(self):
        """
        Остановка контейнеров на всех серверах.

        REQ-INF-001-6: docker-compose down.
        """
        if self._deployer is None:
            if self._servers is None:
                self.load_config()
            self._deployer = Deployer(
                servers=self._servers,
                db_config=self._db_config,
                local_container_path=self.local_container_path,
                remote_path=self.remote_path
            )

        await self._deployer.stop_all_servers()

    async def run_full_workflow(self, db_pool=None) -> tuple[list[DeployResult], TaskStats]:
        """
        Полный workflow: deploy + monitor + stop.

        1. Загрузка конфигурации
        2. Деплой на все серверы
        3. Мониторинг прогресса
        4. Остановка серверов после завершения
        """
        logger.info("Starting full deployment workflow")

        # 1. Загрузка конфигурации
        self.load_config()

        # 2. Деплой
        deploy_results = await self.deploy()

        # Проверяем, что хотя бы один сервер успешно развёрнут
        success_count = sum(1 for r in deploy_results if r.success)
        if success_count == 0:
            logger.error("All deployments failed")
            raise RuntimeError("All deployments failed")

        logger.info(f"Successfully deployed to {success_count}/{len(deploy_results)} servers")

        # 3. Мониторинг
        final_stats = await self.monitor(db_pool=db_pool)

        # 4. Остановка серверов
        await self.stop_servers()

        logger.info(
            "Workflow completed",
            deployed=success_count,
            completed=final_stats.completed,
            failed=final_stats.failed,
            removed=final_stats.removed
        )

        return deploy_results, final_stats


# ============================================================================
# CLI Entry Point
# ============================================================================

async def main():
    """CLI entry point."""
    import argparse

    parser = argparse.ArgumentParser(description="Deploy Avito Scraper")
    parser.add_argument("--config", default="servers.yaml", help="Path to servers.yaml")
    parser.add_argument("--env", default=".env", help="Path to .env file")
    parser.add_argument("--container", default="container/", help="Local container path")
    parser.add_argument("--remote", default="/root/avito-scraper", help="Remote path")
    parser.add_argument("--action", choices=["deploy", "monitor", "stop", "full"], default="full",
                        help="Action to perform")
    parser.add_argument("--poll-interval", type=float, default=10.0, help="Monitor poll interval")

    args = parser.parse_args()

    controller = DeploymentController(
        servers_yaml_path=args.config,
        env_path=args.env,
        local_container_path=args.container,
        remote_path=args.remote
    )

    if args.action == "deploy":
        results = await controller.deploy()
        success = sum(1 for r in results if r.success)
        print(f"Deploy completed: {success}/{len(results)} successful")

    elif args.action == "monitor":
        stats = await controller.monitor(poll_interval=args.poll_interval)
        print(f"Monitoring completed: {stats.completed} tasks done")

    elif args.action == "stop":
        await controller.stop_servers()
        print("All servers stopped")

    elif args.action == "full":
        deploy_results, final_stats = await controller.run_full_workflow()
        success = sum(1 for r in deploy_results if r.success)
        print(f"Workflow completed: {success} servers, {final_stats.completed} tasks")


if __name__ == "__main__":
    asyncio.run(main())
