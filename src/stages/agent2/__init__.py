"""Agent 2 stage (final purchase arbiter)."""

from typing import Any

__all__ = ["Agent2Analyzer", "Agent2BatchContext", "Agent2Config", "load_agent2_config"]


def __getattr__(name: str) -> Any:  # Lazy imports to avoid heavy deps at module import time.
    if name in {"Agent2Analyzer", "Agent2BatchContext"}:
        from src.stages.agent2.analyzer import Agent2Analyzer, Agent2BatchContext

        return {"Agent2Analyzer": Agent2Analyzer, "Agent2BatchContext": Agent2BatchContext}[name]
    if name in {"Agent2Config", "load_agent2_config"}:
        from src.stages.agent2.settings import Agent2Config, load_agent2_config

        return {"Agent2Config": Agent2Config, "load_agent2_config": load_agent2_config}[name]
    raise AttributeError(name)
