"""
Генерация промптов для Agent 1.

Промпт на русском языке, zero-shot (без примеров).
JSON Schema инъецируется в system prompt для structured output.
"""
import json
from typing import List, Any, TYPE_CHECKING

from .schema import Agent1Response

if TYPE_CHECKING:
    from ..avito_data_scrape.container.app.models import Listing, Image


# Генерируем JSON Schema один раз при импорте модуля
_RESPONSE_SCHEMA = Agent1Response.model_json_schema()


def build_system_prompt() -> str:
    """
    Генерирует system prompt для Agent 1.

    Включает JSON Schema для structured output.
    SiliconFlow поддерживает только {"type": "json_object"},
    поэтому схема инъецируется в промпт.

    Returns:
        System prompt с JSON Schema инструкциями
    """
    schema_str = json.dumps(_RESPONSE_SCHEMA, indent=2, ensure_ascii=False)

    return f"""Ты эксперт по автозапчастям. Анализируй фотографии объявлений с Avito и определяй оригинальность товара.

ВАЖНО: Отвечай ТОЛЬКО валидным JSON объектом. Никакого текста вне JSON!

Твой ответ ДОЛЖЕН СТРОГО соответствовать этой JSON Schema:

{schema_str}

КРИТИЧЕСКИЕ ТРЕБОВАНИЯ:
1. Возвращай ТОЛЬКО JSON объект, без markdown-разметки, без ```json
2. Все поля обязательны (listings, reference_photos)
3. avito_item_id — строка с ID объявления из входных данных
4. is_original и is_new — только true или false
5. duplicate_of — null или строка avito_item_id
6. reference_photos — фото только от оригинальных объявлений"""


def build_user_prompt(listings_data: List[dict]) -> List[dict]:
    """
    Генерирует user prompt с изображениями.

    Args:
        listings_data: Список объявлений с подготовленными фото
            [{"avito_item_id": "...", "title": "...", "price": ..., "images": [...]}]

    Returns:
        Список content блоков для user message
    """
    content: List[dict] = []

    # Текстовая часть промпта
    text_prompt = """## Задача

Классифицируй каждое объявление:
- is_original: true (OEM оригинал) или false (подделка/aftermarket)
- is_new: true (новое) или false (б/у)
- reason: краткое обоснование (1-2 предложения)
- duplicate_of: ID оригинального объявления, если это визуальный дубликат (или null)

## Критерии OEM (оригинал)

- Фирменная упаковка производителя (Toyota, Denso, Bosch, BMW, Mercedes...)
- Видна маркировка OEM
- Новое состояние
- Качественное фото реального товара

## Критерии FAKE (подделка)

- Маркетинговое фото (белый фон, рекламные надписи)
- Refurbished / Used / Б/У
- Aftermarket бренд (Febest, Zekkert, CTR, SAT, Masuma...)
- Безымянная упаковка
- Дефекты качества

## Эталонные фото

Выбери 1-10 лучших фото ОРИГИНАЛОВ для эталона:
- Видно конструктив запчасти
- Хорошее качество съёмки
- Разные ракурсы предпочтительны

## Объявления для анализа

"""

    content.append({"type": "text", "text": text_prompt})

    # Добавляем объявления с фото
    for listing in listings_data:
        # Заголовок объявления
        listing_header = f"\n### Объявление: {listing['avito_item_id']}\n"
        listing_header += f"Название: {listing.get('title', 'N/A')}\n"
        listing_header += f"Цена: {listing.get('price', 'N/A')} руб.\n"
        listing_header += f"Продавец: {listing.get('seller_name', 'N/A')}\n"

        # Описание (ограничиваем 1000 символов для экономии токенов)
        description = listing.get('description') or 'Нет описания'
        if len(description) > 1000:
            description = description[:1000] + "..."
        listing_header += f"Описание: {description}\n"

        # Характеристики
        characteristics = listing.get('characteristics', {})
        if characteristics:
            listing_header += "Характеристики:\n"
            for key, value in characteristics.items():
                listing_header += f"  - {key}: {value}\n"

        content.append({"type": "text", "text": listing_header})

        # Добавляем изображения
        for img in listing.get("images", []):
            content.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{img['base64']}",
                    "detail": "high"
                }
            })

    # Напоминание (формат уже в system prompt)
    content.append({
        "type": "text",
        "text": "\n\nВАЖНО: Отвечай ТОЛЬКО JSON объектом согласно схеме из system prompt."
    })

    return content


def build_messages(listings_data: List[dict]) -> List[dict]:
    """
    Собирает полный список messages для API.

    Args:
        listings_data: Подготовленные объявления с Base64 фото

    Returns:
        Список messages для chat.completions.create()
    """
    return [
        {"role": "system", "content": build_system_prompt()},
        {"role": "user", "content": build_user_prompt(listings_data)},
    ]
