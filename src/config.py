"""
Конфигурация системы валидации.
"""
import os
from dataclasses import dataclass
from typing import Optional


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

    # =============================================================================
    # Agent 1: SiliconFlow API (Qwen2.5-VL-7B)
    # =============================================================================
    SILICONFLOW_API_KEY: str = os.getenv("SILICONFLOW_API_KEY", "sk-paljmneusopleipsghpxanftbbzedzmonaffnbalnqoujfme")
    SILICONFLOW_BASE_URL: str = "https://api.siliconflow.com/v1"
    AGENT1_MODEL: str = "Qwen/Qwen2.5-VL-7B-Instruct"

    # Лимиты изображений
    # 10 изображений × ~800 токенов = ~8000 токенов (лимит модели 32768)
    AGENT1_MAX_IMAGES_PER_CALL: int = 10
    AGENT1_MAX_LISTINGS_PER_CALL: int = 10
    AGENT1_MAX_IMAGES_PER_LISTING: int = 1  # только первое фото

    # Ресайз изображений для экономии токенов
    # Qwen2.5-VL-7B max_seq_len=32768, каждое большое фото ~2500 токенов
    # При 448x448 → ~500 токенов, можно отправлять больше
    AGENT1_IMAGE_MAX_SIZE: int = 448
    AGENT1_IMAGE_QUALITY: int = 85  # JPEG качество (1-100)

    # Эталонные фото
    AGENT1_MIN_REFERENCE_PHOTOS: int = 1
    AGENT1_MAX_REFERENCE_PHOTOS: int = 10
    # MIN_ORIGINAL_COUNT используется глобально (строка 13)

    # API параметры
    AGENT1_MODEL_TIMEOUT: int = 300
    AGENT1_RETRY_COUNT: int = 3
    AGENT1_RETRY_BASE_DELAY: float = 5.0

    # Генерация
    AGENT1_TEMPERATURE: float = 0.2
    AGENT1_MAX_TOKENS: int = 30000
    AGENT1_TOP_P: float = 0.9

    # Логирование
    AGENT1_SAVE_RAW_RESPONSE: bool = True

    # Фильтрация самых дешёвых объявлений для расчёта min_price
    # None = все объявления, N = оставить только N самых дешёвых
    AGENT1_TOP_CHEAPEST: Optional[int] = None

    # Database (ebay_validation_info — общая БД с avito_data_scrape)
    DB_HOST: str = os.getenv("DB_HOST", "81.30.105.134")
    DB_PORT: int = int(os.getenv("DB_PORT", "5401"))
    DB_NAME: str = os.getenv("DB_NAME", "ebay_validation_info")
    DB_USER: str = os.getenv("DB_USER", "admin")
    DB_PASSWORD: str = os.getenv("DB_PASSWORD", "Password123")
    DB_MIN_POOL_SIZE: int = 2
    DB_MAX_POOL_SIZE: int = 10


    @property
    def database_url(self) -> str:
        """PostgreSQL connection string."""
        return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"


# Глобальный экземпляр конфигурации
config = Config()
