"""Mock stages for orchestrator."""
from .kb_check import MockKBCheck
from .avito_parser import MockAvitoParser
from .agent_1 import MockAgent1
from .web_search import MockWebSearch
from .agent_2 import MockAgent2

__all__ = [
    "MockKBCheck",
    "MockAvitoParser",
    "MockAgent1",
    "MockWebSearch",
    "MockAgent2",
]
