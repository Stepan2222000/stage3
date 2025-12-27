"""
Этапы (stages) обработки в orchestrator.

Каждый этап соответствует волне (Wave) в pipeline:
- avito_parser: Волна 3 — парсинг Avito объявлений
- agent_1: Волна 4 — классификация оригинал/подделка (TODO)
- web_search: Волна 5 — поиск цен США и веса (TODO)
- agent_2: Волна 6 — финальное решение (TODO)
"""

from .avito_parser import (
    expand_smart_articles,
    build_article_mapping,
    collect_articles_with_prices,
    call_avito_module,
    group_results_back,
)

__all__ = [
    # Волна 3: Avito Parser
    "expand_smart_articles",
    "build_article_mapping",
    "collect_articles_with_prices",
    "call_avito_module",
    "group_results_back",
]
