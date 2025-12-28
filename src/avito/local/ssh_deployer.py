"""
SSH деплой парсеров на удалённые серверы.

Полная реализация:
- Параллельный SSH деплой на все серверы
- Копирование container/ через SFTP
- docker build + docker-compose up
- Graceful shutdown
"""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

import asyncssh
import yaml

logger = logging.getLogger(__name__)

# Заглушаем подробные логи asyncssh (SFTP операции, каналы)
logging.getLogger("asyncssh").setLevel(logging.WARNING)


@dataclass
class ServerConfig:
    """Конфигурация сервера для парсинга."""
    name: str
    host: str
    port: int = 22
    user: str = "root"
    password: Optional[str] = None
    workers: int = 10
    enabled: bool = True


@dataclass
class DeployConfig:
    """Конфигурация деплоя."""
    remote_path: str = "/opt/avito-scraper"
    ssh_timeout: int = 30
    docker_build_timeout: int = 600
    max_retries: int = 3
    retry_delay: int = 5


@dataclass
class ParseStats:
    """Статистика парсинга."""
    total: int = 0
    completed: int = 0
    failed: int = 0
    duration_seconds: float = 0


class SSHDeployer:
    """
    SSH деплой и управление парсерами.

    Использует asyncssh для асинхронных SSH операций.
    """

    def __init__(self, config_path: Optional[Path] = None):
        self.config_path = config_path or Path(__file__).parent.parent / "servers.yaml"
        self.servers: List[ServerConfig] = []
        self.deploy: DeployConfig = DeployConfig()
        self.connections: Dict[str, asyncssh.SSHClientConnection] = {}
        self.failed_servers: Set[str] = set()
        self.container_path = Path(__file__).parent.parent / "container"

    async def deploy_and_run(self) -> ParseStats:
        """@alg: avito-parser/run-parsing

        Главный метод: деплой на все серверы и запуск парсинга.

        1. Загрузить конфигурацию
        2. Параллельный деплой на все серверы
        3. Если все failed → RuntimeError
        4. Возврат статистики
        """
        import time
        start_time = time.time()

        # Загружаем конфигурацию
        self._load_config()

        if not self.servers:
            logger.warning("Нет серверов для деплоя")
            return ParseStats()

        enabled_servers = [s for s in self.servers if s.enabled]
        if not enabled_servers:
            logger.warning("Все серверы отключены")
            return ParseStats()

        logger.info(f"SSH деплой на {len(enabled_servers)} серверов...")

        # Параллельный деплой
        results = await asyncio.gather(
            *[self._deploy_to_server(s) for s in enabled_servers],
            return_exceptions=True,
        )

        # Проверяем результаты
        success_count = sum(1 for r in results if r is True)
        if success_count == 0:
            raise RuntimeError("Все серверы парсинга недоступны")

        logger.info(f"Деплой завершён: {success_count}/{len(enabled_servers)} серверов успешно")

        duration = time.time() - start_time
        return ParseStats(duration_seconds=duration)

    def _load_config(self) -> None:
        """Загрузка конфигурации из servers.yaml."""
        if not self.config_path.exists():
            logger.warning(f"Конфигурация не найдена: {self.config_path}")
            return

        with open(self.config_path) as f:
            data = yaml.safe_load(f)

        # Парсим серверы
        for srv in data.get("servers", []):
            # Пароль из ENV если не указан явно
            password = srv.get("password") or os.getenv(
                f"SSH_PASSWORD_{srv['name'].upper().replace('-', '_')}",
                os.getenv("SSH_PASSWORD_DEFAULT", ""),
            )

            self.servers.append(ServerConfig(
                name=srv["name"],
                host=srv["host"],
                port=srv.get("port", 22),
                user=srv.get("user", "root"),
                password=password,
                workers=srv.get("workers", 10),
                enabled=srv.get("enabled", True),
            ))

        # Парсим конфигурацию деплоя
        deploy = data.get("deploy", {})
        self.deploy = DeployConfig(
            remote_path=deploy.get("remote_path", "/opt/avito-scraper"),
            ssh_timeout=deploy.get("ssh_connect_timeout", 30),
            docker_build_timeout=deploy.get("docker_build_timeout", 600),
            max_retries=deploy.get("max_retries", 3),
            retry_delay=deploy.get("retry_delay", 5),
        )

    async def _deploy_to_server(self, server: ServerConfig) -> bool:
        """Деплой на один сервер с retry."""
        import time as time_module

        deploy_start = time_module.time()

        for attempt in range(self.deploy.max_retries):
            try:
                logger.info(f"[{server.name}] Подключение (попытка {attempt + 1})...")

                # SSH подключение с keepalive для предотвращения разрыва при долгих операциях
                conn = await asyncio.wait_for(
                    asyncssh.connect(
                        server.host,
                        port=server.port,
                        username=server.user,
                        password=server.password,
                        known_hosts=None,  # Отключаем проверку host key
                        keepalive_interval=60,  # Keepalive каждые 60 сек
                        keepalive_count_max=10,  # До 10 мин без ответа
                    ),
                    timeout=self.deploy.ssh_timeout,
                )

                self.connections[server.name] = conn
                logger.info(f"[{server.name}] Подключено")

                # Копируем файлы
                await self._copy_container_files(conn, server)

                # Останавливаем предыдущие контейнеры если есть
                await self._cleanup_previous(conn, server)

                # Docker build
                await self._docker_build(conn, server)

                # Docker compose up
                await self._docker_compose_up(conn, server)

                elapsed = time_module.time() - deploy_start
                logger.info(f"[{server.name}] ✓ Деплой успешен ({elapsed:.0f}s)")
                return True

            except asyncio.TimeoutError:
                logger.warning(f"[{server.name}] Таймаут подключения")
            except asyncssh.Error as e:
                logger.warning(f"[{server.name}] SSH ошибка: {e}")
            except Exception as e:
                logger.warning(f"[{server.name}] Ошибка: {e}")

            if attempt < self.deploy.max_retries - 1:
                await asyncio.sleep(self.deploy.retry_delay)

        self.failed_servers.add(server.name)
        logger.error(f"[{server.name}] Все попытки исчерпаны")
        return False

    async def _copy_container_files(
        self,
        conn: asyncssh.SSHClientConnection,
        server: ServerConfig,
    ) -> None:
        """Копирование container/ на сервер через SFTP."""
        remote_path = self.deploy.remote_path

        # Создаём директорию
        await conn.run(f"mkdir -p {remote_path}", check=True)

        # Копируем через SFTP (исключаем __pycache__ и .pyc)
        async with conn.start_sftp_client() as sftp:
            for file in self.container_path.rglob("*"):
                if not file.is_file():
                    continue

                # Пропускаем .pyc файлы и __pycache__ директории
                if file.suffix == ".pyc" or "__pycache__" in file.parts:
                    continue

                rel_path = file.relative_to(self.container_path)
                remote_file = f"{remote_path}/{rel_path}"

                # Создаём родительскую директорию
                await conn.run(f"mkdir -p {Path(remote_file).parent}", check=False)

                # Копируем файл
                await sftp.put(str(file), remote_file)

        logger.info(f"[{server.name}] Файлы скопированы")

    async def _cleanup_previous(
        self,
        conn: asyncssh.SSHClientConnection,
        server: ServerConfig,
    ) -> None:
        """Остановка предыдущих контейнеров перед новым билдом."""
        cleanup_cmd = f"cd {self.deploy.remote_path} && docker compose down --remove-orphans 2>&1 || true"

        try:
            async with conn.create_process(cleanup_cmd) as process:
                async for line in process.stdout:
                    logger.debug(f"[{server.name}] cleanup: {line.rstrip()}")
                await process.wait()
            logger.info(f"[{server.name}] Предыдущие контейнеры остановлены")
        except Exception as e:
            # Игнорируем ошибки очистки — это не критично
            logger.debug(f"[{server.name}] Cleanup warning: {e}")

    async def _run_with_heartbeat(
        self,
        conn: asyncssh.SSHClientConnection,
        server: ServerConfig,
        cmd: str,
        operation: str,
    ) -> int:
        """Выполнить команду с параллельным heartbeat для поддержания соединения.

        Heartbeat отправляет простую SSH команду каждые 30 секунд,
        генерируя трафик и предотвращая разрыв соединения.
        """
        import time as time_module

        line_count = 0
        heartbeat_task = None
        done = False
        start_time = time_module.time()
        last_log_time = start_time

        async def heartbeat():
            """Периодический heartbeat пока основная задача выполняется."""
            while not done:
                await asyncio.sleep(30)
                if done:
                    break
                try:
                    await conn.run("echo heartbeat", check=False)
                except Exception:
                    pass

        try:
            heartbeat_task = asyncio.create_task(heartbeat())

            async with conn.create_process(cmd) as process:
                async for line in process.stdout:
                    line_count += 1
                    now = time_module.time()
                    # Логируем прогресс каждые 60 секунд
                    if now - last_log_time >= 60:
                        elapsed = int(now - start_time)
                        logger.info(f"[{server.name}] {operation}... ({elapsed}s, {line_count} строк)")
                        last_log_time = now

                await process.wait()
                return process.exit_status or 0

        finally:
            done = True
            if heartbeat_task:
                heartbeat_task.cancel()
                try:
                    await heartbeat_task
                except asyncio.CancelledError:
                    pass

    async def _docker_build(
        self,
        conn: asyncssh.SSHClientConnection,
        server: ServerConfig,
    ) -> None:
        """Docker build на сервере с heartbeat для поддержания соединения."""
        # 2>&1 перенаправляет stderr в stdout для активного чтения
        cmd = f"cd {self.deploy.remote_path} && docker build -t avito-scraper . 2>&1"

        exit_status = await self._run_with_heartbeat(conn, server, cmd, "docker build")

        if exit_status != 0:
            raise RuntimeError(f"docker build failed with exit code {exit_status}")

        logger.info(f"[{server.name}] Docker build успешен")

    async def _docker_compose_up(
        self,
        conn: asyncssh.SSHClientConnection,
        server: ServerConfig,
    ) -> None:
        """Запуск docker compose с активным чтением вывода."""
        logger.info(f"[{server.name}] Docker compose up...")
        cmd = f"cd {self.deploy.remote_path} && WORKERS_COUNT={server.workers} docker compose up -d 2>&1"

        async with conn.create_process(cmd) as process:
            # Читаем вывод молча (нужно для поддержания соединения)
            async for _ in process.stdout:
                pass

            await process.wait()

            if process.exit_status != 0:
                raise RuntimeError(f"docker compose up failed with exit code {process.exit_status}")

        logger.info(f"[{server.name}] ✓ Запущено ({server.workers} воркеров)")

    async def shutdown_all(self) -> None:
        """Graceful shutdown всех серверов."""
        logger.info("Остановка всех серверов...")

        tasks = []
        for name, conn in self.connections.items():
            if name not in self.failed_servers:
                tasks.append(self._shutdown_server(name, conn))

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        # Закрываем соединения
        for conn in self.connections.values():
            conn.close()

        self.connections.clear()
        logger.info("Все серверы остановлены")

    async def _shutdown_server(
        self,
        name: str,
        conn: asyncssh.SSHClientConnection,
    ) -> None:
        """Остановка одного сервера."""
        try:
            cmd = f"cd {self.deploy.remote_path} && docker compose down"
            await asyncio.wait_for(conn.run(cmd), timeout=60)
            logger.info(f"[{name}] Остановлен")
        except Exception as e:
            logger.warning(f"[{name}] Ошибка остановки: {e}")
