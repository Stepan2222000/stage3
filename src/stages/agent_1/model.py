"""
SiliconFlow API клиент для Agent 1.

Использует OpenAI SDK с кастомным base_url.

@alg: agent-1/call-model
"""
from typing import TYPE_CHECKING

import structlog
from openai import AsyncOpenAI, RateLimitError, APIConnectionError, APITimeoutError, APIStatusError, BadRequestError
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential_jitter,
    retry_if_exception_type,
)

if TYPE_CHECKING:
    from ...config import Config

log = structlog.get_logger(__name__)


class SiliconFlowClient:
    """
    Клиент для SiliconFlow API (Qwen2.5-VL-7B).

    @alg: agent-1/call-model
    """

    def __init__(self, config: "Config"):
        self.config = config
        self.client = AsyncOpenAI(
            api_key=config.SILICONFLOW_API_KEY,
            base_url=config.SILICONFLOW_BASE_URL,
        )
        self.model = config.AGENT1_MODEL

    def _create_retry_decorator(self):
        """Создаёт retry декоратор с параметрами из config."""
        # Исключаем BadRequestError (400) — это клиентская ошибка, retry не поможет
        def should_retry(exception):
            if isinstance(exception, BadRequestError):
                # Логируем детали BadRequestError для отладки
                log.error(
                    "bad_request_no_retry",
                    error_type=type(exception).__name__,
                    message=str(exception),
                    body=getattr(exception, 'body', None),
                )
                return False
            return isinstance(exception, (
                RateLimitError,
                APIConnectionError,
                APITimeoutError,
            ))

        return retry(
            stop=stop_after_attempt(self.config.AGENT1_RETRY_COUNT),
            wait=wait_exponential_jitter(
                initial=self.config.AGENT1_RETRY_BASE_DELAY,
                max=30,
            ),
            retry=should_retry,
        )

    async def classify(self, messages: list) -> str:
        """
        Вызов модели для классификации объявлений.

        Args:
            messages: Список сообщений (system + user с фото)

        Returns:
            JSON строка с ответом модели

        Raises:
            RateLimitError: При исчерпании retry попыток
            APIConnectionError: При проблемах с подключением
            ResponseTruncatedError: При обрезании ответа из-за max_tokens
        """
        retry_decorator = self._create_retry_decorator()

        @retry_decorator
        async def _call_api() -> str:
            log.info(
                "calling_siliconflow_api",
                model=self.model,
                messages_count=len(messages),
            )

            # NOTE: Qwen VL не поддерживает response_format=json_object
            # JSON парсится в _parse_response с очисткой markdown-обёртки
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=self.config.AGENT1_TEMPERATURE,
                max_tokens=self.config.AGENT1_MAX_TOKENS,
                top_p=self.config.AGENT1_TOP_P,
                timeout=self.config.AGENT1_MODEL_TIMEOUT,
            )

            choice = response.choices[0]
            content = choice.message.content
            finish_reason = choice.finish_reason

            log.info(
                "siliconflow_api_response_received",
                response_length=len(content) if content else 0,
                finish_reason=finish_reason,
                prompt_tokens=response.usage.prompt_tokens if response.usage else None,
                completion_tokens=response.usage.completion_tokens if response.usage else None,
                total_tokens=response.usage.total_tokens if response.usage else None,
            )

            # Проверка на обрезание ответа
            if finish_reason == "length":
                log.warning(
                    "response_truncated",
                    max_tokens=self.config.AGENT1_MAX_TOKENS,
                    response_preview=content[:200] if content else None,
                )
                raise ResponseTruncatedError(
                    f"Response truncated due to max_tokens={self.config.AGENT1_MAX_TOKENS}. "
                    "Increase AGENT1_MAX_TOKENS in config.",
                    raw_response=content,
                )

            return content or ""

        return await _call_api()


class ResponseTruncatedError(Exception):
    """Ошибка при обрезании ответа из-за лимита токенов."""

    def __init__(self, message: str, raw_response: str | None = None):
        super().__init__(message)
        self.raw_response = raw_response
