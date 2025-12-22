"""
Дедупликация объявлений Agent 1.

4 уровня дедупликации:
1. По хешу изображения (ДО модели)
2. Визуально (от модели, через duplicate_of)
3. По продавцу (ПОСЛЕ модели)
4. По тексту (от модели, низкий приоритет)

@alg: agent-1/deduplicate-by-hash
@alg: agent-1/detect-duplicates-visual
"""
from collections import defaultdict
from typing import List, Dict, Set, Any, TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from .schema import Agent1Response, ListingResult

log = structlog.get_logger(__name__)


def deduplicate_by_hash(listings: List[Any]) -> tuple[List[Any], Dict[str, List[str]]]:
    """
    Дедупликация уровня 1: по SHA256 хешу изображения.

    Выполняется ДО вызова модели для экономии токенов.
    Группирует объявления с одинаковыми хешами,
    выбирает представителя с минимальной ценой.

    Args:
        listings: Список объявлений (с image_hashes)

    Returns:
        Tuple[unique_listings, hash_groups]:
        - unique_listings: уникальные объявления (представители групп)
        - hash_groups: {avito_item_id представителя: [avito_item_id дубликатов]}

    @alg: agent-1/deduplicate-by-hash
    """
    # Группируем по хешу первого изображения
    hash_to_listings: Dict[str, List[Any]] = defaultdict(list)

    for listing in listings:
        # Получаем хеш первого изображения
        first_hash = None
        if hasattr(listing, "image_hashes") and listing.image_hashes:
            first_hash = listing.image_hashes[0]
        elif hasattr(listing, "images") and listing.images:
            first_hash = listing.images[0].image_hash if listing.images else None

        if first_hash and first_hash.strip():
            hash_to_listings[first_hash].append(listing)
        else:
            # Объявления без хеша — уникальные
            hash_to_listings[f"no_hash_{listing.avito_item_id}"].append(listing)

    # Выбираем представителя с минимальной ценой
    unique = []
    hash_groups: Dict[str, List[str]] = {}

    for hash_key, group in hash_to_listings.items():
        # Сортируем по цене (None в конец)
        group.sort(key=lambda x: x.price if x.price is not None else float("inf"))
        representative = group[0]
        unique.append(representative)

        if len(group) > 1:
            # Запоминаем дубликаты
            duplicates = [l.avito_item_id for l in group[1:]]
            hash_groups[representative.avito_item_id] = duplicates

    log.info(
        "deduplicate_by_hash_done",
        input_count=len(listings),
        unique_count=len(unique),
        duplicate_groups=len(hash_groups),
    )

    return unique, hash_groups


def apply_visual_duplicates(
    response: "Agent1Response",
) -> Dict[str, str]:
    """
    Применяет визуальную дедупликацию от модели (уровень 2).

    Модель возвращает duplicate_of для объявлений,
    которые визуально похожи на другие.

    Args:
        response: Ответ модели с duplicate_of

    Returns:
        Dict[duplicate_id: original_id] — маппинг дубликатов

    @alg: agent-1/detect-duplicates-visual
    """
    # Собираем все известные ID
    known_ids: Set[str] = {lr.avito_item_id for lr in response.listings}

    duplicate_map: Dict[str, str] = {}
    invalid_refs = 0

    for lr in response.listings:
        if lr.duplicate_of:
            # Валидация: проверяем что duplicate_of существует
            if lr.duplicate_of not in known_ids:
                log.warning(
                    "invalid_duplicate_of",
                    avito_item_id=lr.avito_item_id,
                    duplicate_of=lr.duplicate_of,
                )
                invalid_refs += 1
                continue
            duplicate_map[lr.avito_item_id] = lr.duplicate_of

    log.info(
        "apply_visual_duplicates_done",
        visual_duplicates=len(duplicate_map),
        invalid_refs=invalid_refs,
    )

    return duplicate_map


def deduplicate_by_seller(
    listings: List[Any],
    classification: Dict[str, "ListingResult"],
) -> Dict[str, List[str]]:
    """
    Дедупликация уровня 3: по продавцу.

    Один продавец + один артикул = один оригинал.
    Выбирает объявление с минимальной ценой.

    Args:
        listings: Список объявлений
        classification: Результаты классификации {avito_item_id: ListingResult}

    Returns:
        Dict[representative_id: [duplicate_ids]] — группы дубликатов
    """
    # Группируем оригиналы по продавцу
    seller_to_originals: Dict[str, List[Any]] = defaultdict(list)

    for listing in listings:
        avito_id = listing.avito_item_id
        if avito_id in classification and classification[avito_id].is_original:
            seller_name = listing.seller_name
            # Если продавец неизвестен — не дедуплицируем по этому критерию
            if not seller_name or not seller_name.strip():
                continue
            seller_to_originals[seller_name].append(listing)

    seller_groups: Dict[str, List[str]] = {}

    for seller, originals in seller_to_originals.items():
        if len(originals) > 1:
            # Сортируем по цене
            originals.sort(
                key=lambda x: x.price if x.price is not None else float("inf")
            )
            representative = originals[0]
            duplicates = [l.avito_item_id for l in originals[1:]]
            seller_groups[representative.avito_item_id] = duplicates

    log.info(
        "deduplicate_by_seller_done",
        seller_groups=len(seller_groups),
    )

    return seller_groups


def count_unique_originals(
    classification: Dict[str, "ListingResult"],
    hash_groups: Dict[str, List[str]],
    visual_duplicates: Dict[str, str],
    seller_groups: Dict[str, List[str]],
) -> int:
    """
    Подсчитывает количество уникальных оригиналов после всех уровней дедупликации.

    Args:
        classification: Результаты классификации
        hash_groups: Дубликаты по хешу
        visual_duplicates: Дубликаты визуально
        seller_groups: Дубликаты по продавцу

    Returns:
        Количество уникальных оригиналов
    """
    # Собираем все ID дубликатов
    all_duplicates: Set[str] = set()

    # Дубликаты по хешу
    for duplicates in hash_groups.values():
        all_duplicates.update(duplicates)

    # Дубликаты визуально
    all_duplicates.update(visual_duplicates.keys())

    # Дубликаты по продавцу
    for duplicates in seller_groups.values():
        all_duplicates.update(duplicates)

    # Считаем оригиналы, исключая дубликаты
    unique_count = 0
    for avito_id, result in classification.items():
        if result.is_original and avito_id not in all_duplicates:
            unique_count += 1

    log.info(
        "count_unique_originals_done",
        total_originals=sum(1 for r in classification.values() if r.is_original),
        unique_originals=unique_count,
        total_duplicates=len(all_duplicates),
    )

    return unique_count
