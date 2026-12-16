"""The LangGraph graph, the SQLite checkpointer, and the two entry points the API uses:
`run_claim(run_id, claim_id)` and `resume(run_id, decision)`. Both yield step events (used for SSE and the audit trail).
"""

import sqlite3
from collections.abc import Iterator
from functools import lru_cache

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from ..config import get_settings
from .llm import BaseLLM, MockLLM, get_llm
from .nodes import Nodes
from .state import AgentState


@lru_cache
def _checkpointer(path: str) -> SqliteSaver:
    conn = sqlite3.connect(
        path, check_same_thread=False
    )  # approvals survive a restart: state lives in this file
    return SqliteSaver(conn)


def checkpointer() -> SqliteSaver:
    s = get_settings()
    s.var_dir.mkdir(parents=True, exist_ok=True)
    return _checkpointer(str(s.var_dir / "agent_checkpoints.sqlite"))


def route(state: AgentState) -> str:
    """Conditional edge: below the investigation threshold the run ends as 'cleared'."""
    return END if state.get("cleared") else "enrich"


def build_graph(llm: BaseLLM | None = None, saver=None, vision_llm: BaseLLM | None = None):
    s = get_settings()
    if llm is None:
        llm = get_llm(s, "text")
        if vision_llm is None and s.doc_reader_mode == "vision":
            vision_llm = get_llm(s, "vision")
    n = Nodes(llm, s, vision_llm)
    g = StateGraph(AgentState)
    for name in ("score", "enrich", "doc_check", "investigate", "approve", "report"):
        g.add_node(name, getattr(n, name))
    g.add_edge(START, "score")
    g.add_conditional_edges("score", route, {"enrich": "enrich", END: END})
    g.add_edge("enrich", "doc_check")
    g.add_edge("doc_check", "investigate")
    g.add_edge("investigate", "approve")
    g.add_edge("approve", "report")
    g.add_edge("report", END)
    return g.compile(checkpointer=saver or checkpointer())


def _events(graph, inp, run_id: str) -> Iterator[dict]:
    cfg = {"configurable": {"thread_id": run_id}}
    for chunk in graph.stream(inp, cfg, stream_mode="updates"):
        for node, upd in chunk.items():
            if node == "__interrupt__":
                yield {"type": "interrupt", "payload": upd[0].value}
            else:
                yield {"type": "step", "node": node, "update": upd}


def run_claim(run_id: str, claim_id: str, llm: BaseLLM | None = None) -> Iterator[dict]:
    """Start a run. Yields {'type': 'step'|'interrupt', ...}; stops at the approval interrupt."""
    graph = build_graph(llm)
    yield from _events(graph, {"claim_id": claim_id, "trace": []}, run_id)


def resume(run_id: str, decision: dict, llm: BaseLLM | None = None) -> Iterator[dict]:
    """Continue a paused run with the human decision."""
    graph = build_graph(llm)
    yield from _events(graph, Command(resume=decision), run_id)


def final_state(run_id: str, llm: BaseLLM | None = None) -> dict:
    """The checkpointed state of a run (used for run detail and to read the outcome)."""
    return dict(build_graph(llm or MockLLM()).get_state({"configurable": {"thread_id": run_id}}).values)
