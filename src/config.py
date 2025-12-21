"""
Конфигурация системы валидации.

@alg: orchestrator/init-session
"""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    """Конфигурация orchestrator."""

    # Лимиты и пороги
    MIN_ORIGINAL_COUNT: int = 5
    DELIVERY_RATE_USD_PER_KG: float = 18.0
    MARGIN_PERCENT: float = 0.10
    MARGIN_MIN_USD: float = 20.0
    AGENT_MAX_PRICE_TTL_DAYS: int = 60

    # Семафоры (параллелизм)
    AGENT1_SEMAPHORE: int = 3
    AGENT2_SEMAPHORE: int = 2
    WEBSEARCH_SEMAPHORE: int = 5

    # Database
    DB_HOST: str = os.getenv("DB_HOST", "localhost")
    DB_PORT: int = int(os.getenv("DB_PORT", "5432"))
    DB_NAME: str = os.getenv("DB_NAME", "stage3_validation")
    DB_USER: str = os.getenv("DB_USER", "postgres")
    DB_PASSWORD: str = os.getenv("DB_PASSWORD", "postgres")
    DB_MIN_POOL_SIZE: int = 2
    DB_MAX_POOL_SIZE: int = 10

    @property
    def database_url(self) -> str:
        """PostgreSQL connection string."""
        return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"


# Глобальный экземпляр конфигурации
config = Config()
