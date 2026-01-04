"""
Config Loader - загрузка конфигурации из YAML.

REQ-INF-004: Конфигурация через servers.yaml.
Конфигурация БД: src/config.py
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import yaml
import logging
from pydantic import BaseModel, Field, field_validator, ValidationError as PydanticValidationError

from src.config import VALIDATION_INFO

logger = logging.getLogger(__name__)


# ============================================================================
# Exceptions
# ============================================================================

class ConfigError(Exception):
    """Ошибка конфигурации."""
    pass


# ============================================================================
# Pydantic Models (REQ-INF-004-4)
# ============================================================================

class ServerConfigModel(BaseModel):
    """
    Pydantic модель для валидации ServerConfig.

    REQ-INF-004-4: Валидация через Pydantic.
    """
    host: str = Field(..., min_length=1, description="IP адрес или hostname сервера")
    user: str = Field(default="root", description="SSH пользователь")
    password: str = Field(..., min_length=1, description="SSH пароль")
    workers_count: int = Field(default=10, ge=1, description="Количество воркеров")

    @field_validator("host")
    @classmethod
    def validate_host(cls, v):
        if not v or not v.strip():
            raise ValueError("host is required")
        return v.strip()

    @field_validator("workers_count")
    @classmethod
    def validate_workers_count(cls, v):
        if v <= 0:
            raise ValueError("workers_count must be positive")
        return v


class DatabaseConfigModel(BaseModel):
    """Pydantic модель для валидации DatabaseConfig. Defaults из src/config.py."""
    host: str = Field(default=VALIDATION_INFO.host)
    port: int = Field(default=VALIDATION_INFO.port, ge=1, le=65535)
    database: str = Field(default=VALIDATION_INFO.database)
    user: str = Field(default=VALIDATION_INFO.user)
    password: str = Field(default=VALIDATION_INFO.password)


# ============================================================================
# Data classes
# ============================================================================

@dataclass
class ServerConfig:
    """Конфигурация сервера для деплоя."""
    host: str
    user: str
    password: str
    workers_count: int = 10

    @classmethod
    def from_model(cls, model: ServerConfigModel) -> "ServerConfig":
        return cls(
            host=model.host,
            user=model.user,
            password=model.password,
            workers_count=model.workers_count
        )


@dataclass
class DatabaseConfig:
    """Конфигурация подключения к БД. Defaults из src/config.py."""
    host: str = VALIDATION_INFO.host
    port: int = VALIDATION_INFO.port
    database: str = VALIDATION_INFO.database
    user: str = VALIDATION_INFO.user
    password: str = VALIDATION_INFO.password

    @classmethod
    def from_model(cls, model: DatabaseConfigModel) -> "DatabaseConfig":
        return cls(
            host=model.host,
            port=model.port,
            database=model.database,
            user=model.user,
            password=model.password
        )


# ============================================================================
# Config Loader
# ============================================================================

class ConfigLoader:
    """
    Загрузчик конфигурации.

    REQ-INF-004: Загрузка из servers.yaml.
    Конфигурация БД: src/config.py
    """

    def __init__(self, servers_yaml_path: str = "servers.yaml"):
        self.servers_yaml_path = Path(servers_yaml_path)
        self._db_config: Optional[DatabaseConfig] = None

    def load_servers(self) -> list[ServerConfig]:
        """
        Загрузка серверов из YAML.

        REQ-INF-004-1: Загрузка servers.yaml.
        """
        if not self.servers_yaml_path.exists():
            raise ConfigError(f"servers.yaml not found: {self.servers_yaml_path}")

        try:
            with open(self.servers_yaml_path, "r") as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ConfigError(f"Invalid YAML: {e}")

        if not data or "servers" not in data:
            raise ConfigError("servers.yaml must contain 'servers' key")

        servers = []
        for i, server_data in enumerate(data["servers"]):
            try:
                model = ServerConfigModel(**server_data)
                servers.append(ServerConfig.from_model(model))
            except PydanticValidationError as e:
                errors = e.errors()
                field = errors[0]["loc"][0] if errors else "unknown"
                msg = errors[0]["msg"] if errors else str(e)
                raise ConfigError(f"Server {i+1} validation error: {field} - {msg}")

        logger.info(f"Servers loaded from YAML: count={len(servers)}")
        return servers

    def load_db_config(self) -> DatabaseConfig:
        """
        Загрузка конфигурации БД.

        Конфигурация: src/config.py (VALIDATION_INFO)
        """
        self._db_config = DatabaseConfig(
            host=VALIDATION_INFO.host,
            port=VALIDATION_INFO.port,
            database=VALIDATION_INFO.database,
            user=VALIDATION_INFO.user,
            password=VALIDATION_INFO.password,
        )
        logger.info(f"Database config loaded: host={self._db_config.host}, port={self._db_config.port}")
        return self._db_config

    def generate_server_env(self, server: ServerConfig) -> str:
        """
        Генерация .env файла для сервера (передаётся в контейнер).

        REQ-INF-004-6: Генерация .env с WORKERS_COUNT.
        Конфигурация: src/config.py (VALIDATION_INFO)
        """
        from src.config import WORKERS_COUNT, HEARTBEAT_TIMEOUT_MINUTES, MAX_TASK_ATTEMPTS

        return (
            f"DB_HOST={VALIDATION_INFO.host}\n"
            f"DB_PORT={VALIDATION_INFO.port}\n"
            f"DB_NAME={VALIDATION_INFO.database}\n"
            f"DB_USER={VALIDATION_INFO.user}\n"
            f"DB_PASSWORD={VALIDATION_INFO.password}\n"
            f"WORKERS_COUNT={server.workers_count}\n"
            f"HEARTBEAT_TIMEOUT_MINUTES={HEARTBEAT_TIMEOUT_MINUTES}\n"
            f"MAX_TASK_ATTEMPTS={MAX_TASK_ATTEMPTS}\n"
        )


# ============================================================================
# Utility functions
# ============================================================================

def load_config(servers_yaml_path: str = "servers.yaml") -> tuple[list[ServerConfig], DatabaseConfig]:
    """
    Загрузка полной конфигурации.

    Конфигурация БД: src/config.py

    Returns:
        Tuple of (servers, db_config)
    """
    loader = ConfigLoader(servers_yaml_path)
    servers = loader.load_servers()
    db_config = loader.load_db_config()
    return servers, db_config
