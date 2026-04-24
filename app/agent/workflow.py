from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agent.nodes import execute_node, plan_node, replan_node, summarize_node
from app.agent.state import AgentState

_workflow: Any | None = None


def route_step(state: AgentState) -> str:
    if not state["plan_steps"]:
        return "summarize"
    if state["current_step_index"] >= len(state["plan_steps"]):
        return "summarize"
    return "execute"


def route_after_execute(state: AgentState) -> str:
    max_retries = int(state["agent_config"].get("max_retries", 3))
    if state.get("current_error"):
        if state["replan_count"] < max_retries:
            return "replan"
        return "summarize"
    if state["current_step_index"] >= len(state["plan_steps"]):
        return "summarize"
    return "execute"


def build_workflow() -> Any:
    graph = StateGraph(AgentState)
    graph.add_node("plan", plan_node)
    graph.add_node("execute", execute_node)
    graph.add_node("replan", replan_node)
    graph.add_node("summarize", summarize_node)

    graph.add_edge(START, "plan")
    graph.add_conditional_edges(
        "plan",
        route_step,
        {
            "execute": "execute",
            "summarize": "summarize",
        },
    )
    graph.add_conditional_edges(
        "execute",
        route_after_execute,
        {
            "execute": "execute",
            "replan": "replan",
            "summarize": "summarize",
        },
    )
    graph.add_conditional_edges(
        "replan",
        route_step,
        {
            "execute": "execute",
            "summarize": "summarize",
        },
    )
    graph.add_edge("summarize", END)
    return graph.compile()


def get_workflow() -> Any:
    global _workflow
    if _workflow is None:
        _workflow = build_workflow()
    return _workflow


__all__ = ["build_workflow", "get_workflow", "route_after_execute", "route_step"]