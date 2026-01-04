"""
Deployer - деплой контейнеров на удалённые серверы.

REQ-INF-001: SSH deploy с логином/паролем, rsync, docker-compose.

Использует:
- subprocess + sshpass для SSH/rsync с паролем
- asyncio.gather для параллельного деплоя
- Retry логика для SSH операций (REQ-INF-001-7)
"""
import asyncio
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from functools import wraps
from typing import Optional, Callable, TypeVar, Any
import structlog

from .config_loader import ServerConfig, DatabaseConfig

logger = structlog.get_logger(__name__)


def check_sshpass() -> None:
    """
    Проверка наличия sshpass в системе.

    Raises:
        RuntimeError: Если sshpass не установлен
    """
    if not shutil.which("sshpass"):
        raise RuntimeError(
            "sshpass not found. Install it:\n"
            "  macOS: brew install hudochenkov/sshpass/sshpass\n"
            "  Ubuntu: apt-get install sshpass\n"
            "  RHEL: yum install sshpass"
        )

# Retry configuration
MAX_SSH_RETRIES = 3
RETRY_DELAY_SECONDS = 5

T = TypeVar('T')


def with_retry(
    max_retries: int = MAX_SSH_RETRIES,
    delay: float = RETRY_DELAY_SECONDS,
    exceptions: tuple = (RuntimeError, OSError, ConnectionError)
):
    """
    Декоратор для retry логики SSH операций.

    REQ-INF-001-7: Retry при временных сбоях SSH.
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            last_error = None
            for attempt in range(1, max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                except exceptions as e:
                    last_error = e
                    if attempt < max_retries:
                        logger.warning(
                            f"Retry {attempt}/{max_retries} for {func.__name__}",
                            error=str(e),
                            delay=delay
                        )
                        await asyncio.sleep(delay)
                    else:
                        logger.error(
                            f"All {max_retries} retries failed for {func.__name__}",
                            error=str(e)
                        )
            raise last_error
        return wrapper
    return decorator


# ============================================================================
# Data classes
# ============================================================================

# ServerConfig и DatabaseConfig импортируются из config_loader

@dataclass
class DeployResult:
    """Результат деплоя на один сервер."""
    server: str
    success: bool
    workers: int = 0
    error: Optional[str] = None


# ============================================================================
# Deployer
# ============================================================================

class Deployer:
    """
    Деплой контейнеров на удалённые серверы.

    Алгоритм деплоя (REQ-INF-001):
    1. SSH подключение с логином/паролем (НЕ ключи)
    2. rsync копирование container/ в /root/avito-scraper
    3. Генерация .env файла
    4. docker-compose build (установка зависимостей)
    5. docker-compose up -d (запуск контейнера)
    """

    def __init__(
        self,
        servers: list[ServerConfig],
        db_config: DatabaseConfig = None,
        local_container_path: str = "container/",
        remote_path: str = "/root/avito-scraper",
        log_callback: Optional[Callable[[str], None]] = None,
    ):
        self.servers = servers
        self.db_config = db_config or DatabaseConfig()
        self.local_container_path = local_container_path
        self.remote_path = remote_path
        self.log_callback = log_callback

    def _log(self, message: str, source: str = "AVITO"):
        """Вывод лога через callback или structlog."""
        if self.log_callback:
            timestamp = datetime.now().strftime("%H:%M:%S")
            self.log_callback(f"[{timestamp}] [{source}] {message}")
        else:
            logger.info(message)

    async def deploy_to_servers(self) -> list[DeployResult]:
        """
        Параллельный деплой на все серверы.

        REQ-INF-001-5: asyncio.gather для параллельного деплоя.
        """
        # Проверка sshpass перед началом деплоя
        check_sshpass()

        logger.info("Starting parallel deploy", servers_count=len(self.servers))

        tasks = [self._deploy_single(server) for server in self.servers]
        results = await asyncio.gather(*tasks, return_exceptions=False)

        success_count = sum(1 for r in results if r.success)
        logger.info(
            "Deploy completed",
            total=len(results),
            success=success_count,
            failed=len(results) - success_count
        )

        return results

    async def _deploy_single(self, server: ServerConfig) -> DeployResult:
        """
        Деплой на один сервер.

        REQ-INF-001-5: Изоляция ошибок - ошибка одного сервера не влияет на другие.
        """
        log = logger.bind(host=server.host, workers=server.workers_count)
        log.info("Starting deploy to server")

        try:
            # 1. Копирование файлов через rsync
            self._log(f"Deploy → {server.host}: rsync...")
            await self._copy_container(server)
            log.info("Files copied via rsync")

            # 2. Генерация .env файла
            await self._generate_env(server)
            log.info("Environment file generated")

            # 3. Сборка Docker образа
            self._log(f"Deploy → {server.host}: docker build...")
            await self._docker_compose_build(server)
            log.info("Docker image built")

            # 4. Запуск контейнера
            await self._docker_compose_up(server)
            self._log(f"Deploy → {server.host}: started ({server.workers_count} workers)")
            log.info("Container started")

            log.info("Deploy successful")
            return DeployResult(
                server=server.host,
                success=True,
                workers=server.workers_count
            )

        except Exception as e:
            self._log(f"Deploy → {server.host}: FAILED - {e}", "ERROR")
            log.error("Deploy failed", error=str(e))
            return DeployResult(
                server=server.host,
                success=False,
                error=str(e)
            )

    async def _copy_container(self, server: ServerConfig):
        """
        Копирование файлов контейнера через rsync.

        REQ-INF-001-2: rsync с sshpass для пароля.
        """
        destination = f"{server.user}@{server.host}:{self.remote_path}"

        # sshpass -p 'password' rsync -avz --delete container/ user@host:/path
        # ServerAliveInterval предотвращает разрыв соединения
        cmd = [
            "sshpass", "-p", server.password,
            "rsync", "-avz", "--delete",
            "-e", "ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ServerAliveInterval=30",
            self.local_container_path,
            destination
        ]

        await self._run_subprocess(cmd, "rsync")

    async def _generate_env(self, server: ServerConfig):
        """
        Генерация .env файла на сервере.

        REQ-INF-001-2: .env с WORKERS_COUNT и DB credentials.
        """
        env_content = (
            f"DB_HOST={self.db_config.host}\n"
            f"DB_PORT={self.db_config.port}\n"
            f"DB_NAME={self.db_config.database}\n"
            f"DB_USER={self.db_config.user}\n"
            f"DB_PASSWORD={self.db_config.password}\n"
            f"WORKERS_COUNT={server.workers_count}\n"
            f"HEARTBEAT_TIMEOUT_MINUTES=5\n"
            f"MAX_TASK_ATTEMPTS=5\n"
        )

        # Записываем .env через SSH
        remote_env_path = f"{self.remote_path}/.env"
        await self._ssh_exec(
            server,
            f"cat > {remote_env_path} << 'EOF'\n{env_content}EOF"
        )

    async def _docker_compose_build(self, server: ServerConfig):
        """
        Сборка Docker образа с зависимостями.

        REQ-INF-001-3: docker compose build (с кэшем для ускорения).
        Выводит логи build в реальном времени.
        """
        # Используем стриминг для docker build
        cmd = [
            "sshpass", "-p", server.password,
            "ssh",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=10",
            f"{server.user}@{server.host}",
            f"cd {self.remote_path} && docker compose build 2>&1"
        ]

        await self._run_subprocess_with_streaming(cmd, "docker build", server.host)

    async def _docker_compose_up(self, server: ServerConfig):
        """
        Запуск контейнера.

        REQ-INF-001-3: docker compose up -d.
        """
        await self._ssh_exec(
            server,
            f"cd {self.remote_path} && docker compose up -d"
        )

    async def stop_all_servers(self):
        """
        Остановка контейнеров на всех серверах.

        REQ-INF-001-6: docker-compose down после завершения.
        """
        logger.info("Stopping all servers", servers_count=len(self.servers))

        tasks = [self._stop_server(server) for server in self.servers]
        await asyncio.gather(*tasks, return_exceptions=True)

        logger.info("All servers stopped")

    async def _stop_server(self, server: ServerConfig):
        """Остановка контейнера на одном сервере."""
        try:
            await self._ssh_exec(
                server,
                f"cd {self.remote_path} && docker compose down"
            )
            logger.info("Server stopped", host=server.host)
        except Exception as e:
            logger.error("Failed to stop server", host=server.host, error=str(e))

    async def _ssh_exec(self, server: ServerConfig, command: str) -> str:
        """
        Выполнение команды через SSH.

        REQ-INF-001-1: SSH с логином/паролем (НЕ ключи).
        """
        # sshpass -p 'password' ssh user@host 'command'
        # ServerAliveInterval предотвращает разрыв при долгих операциях (docker build)
        cmd = [
            "sshpass", "-p", server.password,
            "ssh",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=10",
            f"{server.user}@{server.host}",
            command
        ]

        return await self._run_subprocess(cmd, "ssh")

    @with_retry(max_retries=MAX_SSH_RETRIES, delay=RETRY_DELAY_SECONDS)
    async def _run_subprocess(self, cmd: list[str], name: str) -> str:
        """Выполнение subprocess асинхронно с retry."""
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error_msg = stderr.decode() if stderr else f"{name} failed"
            raise RuntimeError(f"{name} failed: {error_msg}")

        return stdout.decode() if stdout else ""

    async def _run_subprocess_with_streaming(
        self,
        cmd: list[str],
        name: str,
        server_host: str,
    ) -> str:
        """
        Выполнение subprocess со стримингом логов.

        Выводит краткие логи build в реальном времени.
        """
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,  # Объединяем stderr в stdout
        )

        output_lines = []
        step_count = 0

        async for line in process.stdout:
            decoded = line.decode().strip()
            output_lines.append(decoded)

            # Фильтруем и выводим только ключевые строки
            if decoded.startswith("Step ") or decoded.startswith("#"):
                step_count += 1
                # Краткий вывод: "Step 3/12: RUN pip install..."
                short_line = decoded[:60] + "..." if len(decoded) > 60 else decoded
                self._log(f"  {server_host}: {short_line}", "BUILD")
            elif "Successfully built" in decoded or "Successfully tagged" in decoded:
                self._log(f"  {server_host}: {decoded}", "BUILD")
            elif "error" in decoded.lower() and "error:" in decoded.lower():
                self._log(f"  {server_host}: {decoded}", "ERROR")

        await process.wait()

        if process.returncode != 0:
            # Последние 10 строк для диагностики
            last_lines = "\n".join(output_lines[-10:])
            raise RuntimeError(f"{name} failed (exit {process.returncode}):\n{last_lines}")

        return "\n".join(output_lines)


# ============================================================================
# Utility functions
# ============================================================================

async def deploy_from_config(config_path: str = "servers.yaml") -> list[DeployResult]:
    """
    Деплой из конфигурационного файла.

    Загружает серверы из YAML и запускает деплой.
    """
    from .config_loader import ConfigLoader

    loader = ConfigLoader(config_path)
    servers = loader.load_servers()
    db_config = loader.load_db_config()

    deployer = Deployer(servers, db_config)
    return await deployer.deploy_to_servers()
