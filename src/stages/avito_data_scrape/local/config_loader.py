"""
Config Loader - загрузка конфигурации из YAML и .env.

REQ-INF-004: Конфигурация через servers.yaml и .env.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
import yaml
import structlog
from pydantic import BaseModel, Field, field_validator, ValidationError as PydanticValidationError

logger = structlog.get_logger(__name__)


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
    """Pydantic модель для валидации DatabaseConfig."""
    host: str = Field(default="81.30.105.134")
    port: int = Field(default=5401, ge=1, le=65535)
    database: str = Field(default="ebay_validation_info")
    user: str = Field(default="admin")
    password: str = Field(default="Password123")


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
    """Конфигурация подключения к БД."""
    host: str = "81.30.105.134"
    port: int = 5401
    database: str = "ebay_validation_info"
    user: str = "admin"
    password: str = "Password123"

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

    REQ-INF-004: Загрузка из servers.yaml и .env.
    """

    def __init__(
        self,
        servers_yaml_path: str = "servers.yaml",
        env_path: str = ".env"
    ):
        self.servers_yaml_path = Path(servers_yaml_path)
        self.env_path = Path(env_path)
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

        logger.info("Servers loaded from YAML", count=len(servers))
        return servers

    def load_db_config(self) -> DatabaseConfig:
        """
        Загрузка конфигурации БД из .env.

        REQ-INF-004-2: Загрузка .env файла.
        """
        env_vars = {}

        # Загружаем из .env файла, если существует
        if self.env_path.exists():
            with open(self.env_path, "r") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        key, value = line.split("=", 1)
                        env_vars[key.strip()] = value.strip()

        # Переопределяем из environment variables
        for key in ["DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"]:
            if key in os.environ:
                env_vars[key] = os.environ[key]

        # Создаём модель для валидации
        model = DatabaseConfigModel(
            host=env_vars.get("DB_HOST", "81.30.105.134"),
            port=int(env_vars.get("DB_PORT", "5401")),
            database=env_vars.get("DB_NAME", "ebay_validation_info"),
            user=env_vars.get("DB_USER", "admin"),
            password=env_vars.get("DB_PASSWORD", "Password123")
        )

        self._db_config = DatabaseConfig.from_model(model)
        logger.info("Database config loaded", host=self._db_config.host, port=self._db_config.port)
        return self._db_config

    def generate_server_env(self, server: ServerConfig) -> str:
        """
        Генерация .env файла для сервера.

        REQ-INF-004-6: Генерация .env с WORKERS_COUNT.
        """
        if self._db_config is None:
            self.load_db_config()

        return (
            f"DB_HOST={self._db_config.host}\n"
            f"DB_PORT={self._db_config.port}\n"
            f"DB_NAME={self._db_config.database}\n"
            f"DB_USER={self._db_config.user}\n"
            f"DB_PASSWORD={self._db_config.password}\n"
            f"WORKERS_COUNT={server.workers_count}\n"
            f"HEARTBEAT_TIMEOUT_MINUTES=5\n"
            f"MAX_TASK_ATTEMPTS=5\n"
        )


# ============================================================================
# Utility functions
# ============================================================================

def load_config(
    servers_yaml_path: str = "servers.yaml",
    env_path: str = ".env"
) -> tuple[list[ServerConfig], DatabaseConfig]:
    """
    Загрузка полной конфигурации.

    Returns:
        Tuple of (servers, db_config)
    """
    loader = ConfigLoader(servers_yaml_path, env_path)
    servers = loader.load_servers()
    db_config = loader.load_db_config()
    return servers, db_config
