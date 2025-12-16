"""
Stages module.

Provides stub implementations for pipeline stages.
Will be replaced with real implementations in later stages.
"""

from .kb_check import KBCheckStub, KBCheckResult
from .avito_parser import AvitoParserStub, AvitoParserResult, AvitoListing
from .agent_1 import Agent1Stub, Agent1Result
from .web_search import WebSearchStub, WebSearchResult
from .agent_2 import Agent2Stub, Agent2Result

__all__ = [
    "KBCheckStub",
    "KBCheckResult",
    "AvitoParserStub",
    "AvitoParserResult",
    "AvitoListing",
    "Agent1Stub",
    "Agent1Result",
    "WebSearchStub",
    "WebSearchResult",
    "Agent2Stub",
    "Agent2Result",
]
