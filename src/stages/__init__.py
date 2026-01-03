"""Stages for orchestrator."""
# Пакеты будут добавлены по мере реализации волн:
# - kb_check (W1)
# - avito_parser (W2)
# - agent_1 (W3)
# - web_search (W4)
# - agent_2 (W5)

# Пока доступен только avito_data_scrape
from .avito_data_scrape.local.controller import Controller

__all__ = [
    "Controller",
]
