"""
Общие SQL-запросы для работы с данными валидации.

Этот модуль содержит переиспользуемые SQL-конструкции,
чтобы избежать дублирования логики в разных частях системы.
"""

# SQL CTE для получения прошедших валидацию объявлений.
#
# Бизнес-логика: AI валидация имеет приоритет над mechanical.
# - Если есть AI валидация → берём только если ai.passed = true
# - Иначе (только mechanical) → берём если mechanical.passed = true
#
# Источник: validation_results + catalog_listings + articulums
# (вместо устаревшей analytics_articulum_report)
#
# Использование:
#   from src.db.queries import PASSED_LISTINGS_CTE
#   query = PASSED_LISTINGS_CTE + "SELECT ... FROM all_passed WHERE ..."
#
PASSED_LISTINGS_CTE = """
WITH ai_passed AS (
    SELECT DISTINCT cl.avito_item_id, a.articulum, cl.price
    FROM catalog_listings cl
    JOIN validation_results vr ON cl.avito_item_id = vr.avito_item_id
    JOIN articulums a ON cl.articulum_id = a.id
    WHERE vr.validation_type = 'ai' AND vr.passed = true
),
mech_only AS (
    SELECT DISTINCT cl.avito_item_id, a.articulum, cl.price
    FROM catalog_listings cl
    JOIN validation_results vr ON cl.avito_item_id = vr.avito_item_id
    JOIN articulums a ON cl.articulum_id = a.id
    WHERE vr.validation_type = 'mechanical'
      AND vr.passed = true
      AND NOT EXISTS (
          SELECT 1 FROM validation_results ai
          WHERE ai.avito_item_id = cl.avito_item_id
          AND ai.validation_type = 'ai'
      )
),
all_passed AS (
    SELECT * FROM ai_passed
    UNION
    SELECT * FROM mech_only
)
"""

# Версия CTE только с articulum (без avito_item_id и price)
# Используется для получения списка уникальных артикулов
PASSED_ARTICULS_CTE = """
WITH ai_passed AS (
    SELECT DISTINCT a.articulum
    FROM catalog_listings cl
    JOIN validation_results vr ON cl.avito_item_id = vr.avito_item_id
    JOIN articulums a ON cl.articulum_id = a.id
    WHERE vr.validation_type = 'ai' AND vr.passed = true
),
mech_only AS (
    SELECT DISTINCT a.articulum
    FROM catalog_listings cl
    JOIN validation_results vr ON cl.avito_item_id = vr.avito_item_id
    JOIN articulums a ON cl.articulum_id = a.id
    WHERE vr.validation_type = 'mechanical'
      AND vr.passed = true
      AND NOT EXISTS (
          SELECT 1 FROM validation_results ai
          WHERE ai.avito_item_id = cl.avito_item_id
          AND ai.validation_type = 'ai'
      )
)
"""

# Версия CTE с avito_item_id и articulum (без price)
# Используется для подсчёта количества объявлений
PASSED_LISTINGS_COUNT_CTE = """
WITH ai_passed AS (
    SELECT cl.avito_item_id, a.articulum
    FROM catalog_listings cl
    JOIN validation_results vr ON cl.avito_item_id = vr.avito_item_id
    JOIN articulums a ON cl.articulum_id = a.id
    WHERE vr.validation_type = 'ai' AND vr.passed = true
),
mech_only AS (
    SELECT cl.avito_item_id, a.articulum
    FROM catalog_listings cl
    JOIN validation_results vr ON cl.avito_item_id = vr.avito_item_id
    JOIN articulums a ON cl.articulum_id = a.id
    WHERE vr.validation_type = 'mechanical'
      AND vr.passed = true
      AND NOT EXISTS (
          SELECT 1 FROM validation_results ai
          WHERE ai.avito_item_id = cl.avito_item_id
          AND ai.validation_type = 'ai'
      )
),
all_passed AS (
    SELECT * FROM ai_passed
    UNION
    SELECT * FROM mech_only
)
"""
