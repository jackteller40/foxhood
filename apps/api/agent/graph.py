"""The main agent loop as an explicit LangGraph StateGraph.

With a policy (main agent):
    START -> route -> agent --(tool calls)--> gate --(any "ask")--> approval (interrupt) --> tools -> agent
                                          \\--(none)------------------------------> tools -> agent
          agent --(final answer)--> check --> END
    `route` asks Jev (agent/tool_router.py) which tool groups this question needs; the model is shown only
    those plus a small core, and every tool once it loads a skill or if the router can't decide.
    `check` compares the answer with this turn's what-if results (agent/direction_check.py); if a
    direction is stated backwards it asks the model for one rewrite, which replaces the answer.
Without a policy (subagents): agent -> tools -> agent ... -> END

The LLM decides every step; the policy decides whether each requested tool may run."""
from __future__ import annotations

import asyncio
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

from agent import direction_check, features, tool_router
from agent.permissions import Decision, Policy
from agent.prompts import BUDGET_NOTE
from agent.tracing import content_to_text, emit_live, record_event

MAX_TOOL_ROUNDS = 15


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    tool_rounds: int
    tool_calls_used: int
    gate: list[dict]      # policy decision for each pending tool call
    approvals: dict       # tool_call_id -> {"approved": bool, "by": str, "note": str}
    checked: bool         # the direction check already asked for its one rewrite this turn
    allowed_tools: list[str] | None   # this turn's tool names from the router; None = all


def final_text(messages: list) -> str:
    """Text of the agent's final answer (last AI message with text)."""
    for m in reversed(messages):
        if isinstance(m, AIMessage):
            text = content_to_text(m.content).strip()
            if text:
                return text
            if m.tool_calls:
                return "I hit my tool budget before finishing. Try a narrower question."
    return "(no answer)"


def _log_permission(entry: dict, status: str, extra: dict | None = None) -> None:
    record_event("permission", entry["name"], status=status,
                 input={"args": entry["args"], "rule": entry["rule"]},
                 output={"reason": entry["reason"], **(extra or {})})


def _turn_start(messages: list) -> int:
    """Index of this turn's question (the last human message)."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return i
    return 0


def build_graph(model, tools: list, system_prompt: str, max_tool_rounds: int = MAX_TOOL_ROUNDS,
                policy: Policy | None = None, checkpointer=None, route_tools: bool = True):
    model_with_tools = model.bind_tools(tools)
    tools_by_name = {t.name: t for t in tools}

    async def route_node(state: AgentState, config: RunnableConfig) -> dict:
        if not route_tools:
            return {"allowed_tools": None}
        said = [content_to_text(m.content) for m in state["messages"] if isinstance(m, HumanMessage)]
        r = await tool_router.choose(said, set(tools_by_name))
        record_event("router", "tool_router", status="narrowed" if r.allowed is not None else "all_tools",
                     input={"question": said[-1][:400] if said else ""},
                     output={"reason": r.reason, "scores": r.scores, "ms": r.ms, "input_tokens": r.input_tokens,
                             "offered": sorted(r.allowed) if r.allowed is not None else "all",
                             "hidden": sorted(set(tools_by_name) - r.allowed) if r.allowed is not None else []})
        return {"allowed_tools": sorted(r.allowed) if r.allowed is not None else None}

    def _bound(state: AgentState):
        allowed = state.get("allowed_tools")
        if not allowed:
            return model_with_tools
        turn = state["messages"][_turn_start(state["messages"]):]
        if any(c["name"] == "load_skill" for m in turn if isinstance(m, AIMessage) for c in m.tool_calls):
            return model_with_tools        # playbooks call for many tools: widen to all once a skill loads
        return model.bind_tools([t for t in tools if t.name in set(allowed)])

    async def agent_node(state: AgentState, config: RunnableConfig) -> dict:
        over_budget = state.get("tool_rounds", 0) >= max_tool_rounds
        prompt = system_prompt + (BUDGET_NOTE if over_budget else "")
        response = await _bound(state).ainvoke([SystemMessage(prompt), *state["messages"]], config)
        return {"messages": [response]}

    async def gate_node(state: AgentState, config: RunnableConfig) -> dict:
        used = state.get("tool_calls_used", 0)
        gate = []
        for call in state["messages"][-1].tool_calls:
            if used >= policy.max_tool_calls:
                d = Decision("deny", "budget", f"Tool-call budget of {policy.max_tool_calls} per run reached.")
            else:
                d = await asyncio.to_thread(policy.check, call["name"], call["args"])  # may look up a ticker
            used += 1
            entry = {"id": call["id"], "name": call["name"], "args": call["args"],
                     "action": d.action, "rule": d.rule, "reason": d.reason}
            gate.append(entry)
            if d.action == "deny":
                _log_permission(entry, "denied")
            elif d.action == "ask":
                _log_permission(entry, "pending")
        return {"gate": gate, "approvals": {}, "tool_calls_used": used}

    async def approval_node(state: AgentState, config: RunnableConfig) -> dict:
        asks = [g for g in state.get("gate") or [] if g["action"] == "ask"]
        # Pauses the run here. On resume, interrupt() returns the payload passed to Command(resume=...).
        response = interrupt({
            "kind": "approval_required",
            "requests": [{"id": g["id"], "tool": g["name"], "args": g["args"], "reason": g["reason"]} for g in asks],
        })
        response = response if isinstance(response, dict) else {}
        decisions, by = response.get("decisions") or {}, response.get("by", "user")
        approvals = {}
        for g in asks:
            d = decisions.get(g["id"]) or {}
            ok = bool(d.get("approved"))
            approvals[g["id"]] = {"approved": ok, "by": by, "note": d.get("note")}
            _log_permission(g, "approved" if ok else "rejected", {"by": by, "note": d.get("note")})
        return {"approvals": approvals}

    async def tools_node(state: AgentState, config: RunnableConfig) -> dict:
        last = state["messages"][-1]
        cfg = {k: v for k, v in config.items() if k != "run_id"}  # each tool gets its own run id
        gate = {g["id"]: g for g in state.get("gate") or []} if policy else {}
        approvals = state.get("approvals") or {}

        async def run_one(call: dict) -> ToolMessage:
            g = gate.get(call["id"])
            if g and g["action"] == "deny":
                return ToolMessage(content=f"DENIED by policy ({g['rule']}): {g['reason']} "
                                           "Do not retry or work around this; tell the user.",
                                   tool_call_id=call["id"], name=call["name"], status="error")
            if g and g["action"] == "ask" and not (approvals.get(call["id"]) or {}).get("approved"):
                return ToolMessage(content="NOT APPROVED: the user declined this action, so it was not "
                                           "performed. Do not retry; tell the user it wasn't done.",
                                   tool_call_id=call["id"], name=call["name"], status="error")
            tool = tools_by_name.get(call["name"])
            if tool is None:
                return ToolMessage(content=f"Error: unknown tool '{call['name']}'.",
                                   tool_call_id=call["id"], name=call["name"], status="error")
            try:
                result = await tool.ainvoke(call["args"], config=cfg)
                return ToolMessage(content=content_to_text(result) or "(empty result)",
                                   tool_call_id=call["id"], name=call["name"])
            except Exception as e:  # send the error back to the model instead of crashing the run
                return ToolMessage(content=f"Error: {type(e).__name__}: {e}",
                                   tool_call_id=call["id"], name=call["name"], status="error")

        results = await asyncio.gather(*(run_one(c) for c in last.tool_calls))
        return {"messages": list(results), "tool_rounds": state.get("tool_rounds", 0) + 1}

    async def check_node(state: AgentState, config: RunnableConfig) -> dict:
        if not features.enabled(features.DIRECTION_CHECK) or state.get("checked"):
            return {}
        problems = direction_check.check(state["messages"])
        if not problems:
            if direction_check.simulator_results(state["messages"]):
                record_event("check", "direction_check", status="ok", output={"contradictions": []})
            return {}
        last = state["messages"][-1]
        emit_live({"type": "revise", "reason": "A what-if direction was stated backwards; rewriting."})
        fix = HumanMessage(direction_check.correction_prompt(problems))
        rewrite = await model.ainvoke([SystemMessage(system_prompt), *state["messages"], fix], config)
        remaining = direction_check.contradictions(content_to_text(rewrite.content),
                                                   direction_check.simulator_results(state["messages"]))
        record_event("check", "direction_check", status="corrected" if not remaining else "still_wrong",
                     input={"answer_before": content_to_text(last.content)},
                     output={"contradictions": problems, "after_rewrite": remaining})
        # Same id: replaces the answer in the thread, so the wrong version never reaches history.
        return {"messages": [AIMessage(content=rewrite.content, id=last.id)], "checked": True}

    def route(state: AgentState) -> str:
        last = state["messages"][-1]
        if getattr(last, "tool_calls", None) and state.get("tool_rounds", 0) < max_tool_rounds:
            return "next"
        return "check" if policy is not None else END

    def route_after_gate(state: AgentState) -> str:
        return "approval" if any(g["action"] == "ask" for g in state.get("gate") or []) else "tools"

    g = StateGraph(AgentState)
    g.add_node("agent", agent_node)
    g.add_node("tools", tools_node)
    if policy is not None:
        g.add_node("route", route_node)
        g.add_edge(START, "route")
        g.add_edge("route", "agent")
    else:
        g.add_edge(START, "agent")
    if policy is not None:
        g.add_node("gate", gate_node)
        g.add_node("approval", approval_node)
        g.add_node("check", check_node)
        g.add_conditional_edges("agent", route, {"next": "gate", "check": "check"})
        g.add_edge("check", END)
        g.add_conditional_edges("gate", route_after_gate, {"approval": "approval", "tools": "tools"})
        g.add_edge("approval", "tools")
    else:
        g.add_conditional_edges("agent", route, {"next": "tools", END: END})
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer)