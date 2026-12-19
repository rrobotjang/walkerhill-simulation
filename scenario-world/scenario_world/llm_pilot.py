from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from .config import Settings
from .graph import GraphStore
from .llm import LLMClient, LLMError
from .models import AutonomyRequest, ScenarioRequest
from .personas import PersonaCatalog
from .products import get_runnable_product

MAX_REACT_TURNS = 4

MENU_SUPPORTED_VENUES = frozenset(
    {
        "GEUMRYONG",
        "LUX_BAR",
        "MOEGI",
        "MYONGWOLGWAN",
        "ONDAL",
        "PIZZA_HILL",
        "THE_PAVILION",
    }
)


def _parse_json_object(raw: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.DOTALL)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("llm_pilot action response must be a JSON object")
    return data


def _lookup_graph(store: GraphStore, target: str) -> dict[str, Any]:
    """Retrieve node/edge context from GraphStore for ReAct query_graph actions."""
    cleaned = target.strip()
    key = cleaned.casefold().replace(" ", "_")
    if key in {
        "all_venues",
        "venues",
        "*",
        "dining_venues",
        "dining",
        "restaurants",
        "fnb_venues",
    }:
        snap = store.snapshot(limit=200)
        dining_only = key in {"dining_venues", "dining", "restaurants", "fnb_venues"}
        kinds = {"fnb_venue"} if dining_only else {"fnb_venue", "facility", "hotel"}
        venues = [
            {
                "id": n["id"],
                "kind": n["kind"],
                "label": n["label"],
                "attrs": n["attrs"],
                "menu_supported": n["id"].removeprefix("venue:") in MENU_SUPPORTED_VENUES,
            }
            for n in snap.get("nodes", [])
            if n["kind"] in kinds
        ]
        return {"venues": venues[:30], "dining_only": dining_only}

    candidates = [cleaned]
    if ":" not in cleaned:
        candidates.extend([f"venue:{cleaned}", f"hotel:{cleaned}", f"product:{cleaned}"])
    for node_id in candidates:
        res = store.neighbors(node_id)
        if res:
            return {
                "node": res.get("node"),
                "edges": [
                    {"src": e["src"], "kind": e["kind"], "dst": e["dst"]}
                    for e in res.get("edges", [])[:20]
                ],
            }
    return {
        "error": f"node_not_found: {cleaned}",
        "hint": "Use all_venues or dining_venues first, then an exact venue ID from the result.",
    }


def _venue_targets(store: GraphStore) -> list[dict[str, Any]]:
    snap = store.snapshot(limit=200)
    return [
        {
            "id": n["id"],
            "label": n["label"],
            "kind": n["kind"],
            "menu_supported": n["id"].removeprefix("venue:") in MENU_SUPPORTED_VENUES,
            "attrs": n["attrs"],
        }
        for n in snap.get("nodes", [])
        if n["kind"] in ("fnb_venue", "facility")
    ]


async def run_llm_pilot(
    request: ScenarioRequest,
    persona_ids: list[str],
    catalog: PersonaCatalog,
    store: GraphStore,
    settings: Settings,
    llm: LLMClient | None,
    max_turns: int = MAX_REACT_TURNS,
) -> dict[str, Any]:
    """Run per-persona multi-turn ReAct simulation grounded in GraphStore."""
    if not settings.llm_enabled or not settings.llm_api_key or llm is None:
        raise ValueError("llm_pilot requires SCENARIO_REPORT_LLM=1 and a configured LLM API key")

    product = get_runnable_product(request.package_id)
    plans: dict[str, Any] = {}
    visits: dict[str, Any] = {}
    total_spent = 0
    models_used: list[str] = []

    system = (
        "You are simulating a Walkerhill Hotel & Resort customer persona "
        "in a multi-turn ReAct loop. "
        "Decide ONE step at a time, grounded in persona ontology, graph links, party composition, "
        "package inclusions, and prior observations. "
        "The one-night room package is charged once per persona and included in total spend. "
        "For visit_and_spend actions, amount_krw must cover only additional spend beyond "
        "the package price. Output valid JSON only with these keys:\n"
        '- "rationale": short user-facing reason for the action; do not reveal private reasoning\n'
        '- "action": one of "query_graph", "visit_and_spend", "finish"\n'
        '- "target": node/venue id (e.g. "all_venues", "PIZZA_HILL", "FOREST_PARK")\n'
        '- "time": "HH:MM" (for visit_and_spend)\n'
        '- "detail": short action description\n'
        '- "amount_krw": integer >= 0 (0 if included in package)\n'
        '- "summary_note": string (when action is "finish")\n'
        "Graph target rule: query_graph target must be all_venues, dining_venues, "
        "or an exact id from graph.venue_targets; never invent a venue. "
        "Prefer a menu_supported venue for meal actions."
    )
    venue_targets = _venue_targets(store)

    for pid in persona_ids:
        persona = catalog.by_id[pid]
        subgraph = store.neighbors(f"persona:{pid}")
        persona_edges = [f"{e['kind']} -> {e['dst']}" for e in subgraph.get("edges", [])]

        current_time = "15:00"
        visited: list[str] = []
        scenes: list[dict[str, Any]] = []
        react_trace: list[dict[str, Any]] = []
        persona_spent = 0
        summary_note = ""
        history: list[dict[str, Any]] = []

        for turn in range(1, max_turns + 1):
            user_payload = {
                "turn": turn,
                "max_turns": max_turns,
                "persona": {
                    "id": persona.id,
                    "type_group": persona.type_group,
                    "ontology_type": persona.ontology_type,
                    "ontology_edges": persona_edges,
                },
                "package": {
                    "id": product.id,
                    "label": product.label,
                    "building": product.building,
                    "price_krw": product.price_krw,
                    "includes": list(product.includes),
                },
                "stay": {
                    "start_date": request.start_date.isoformat(),
                    "duration": request.duration,
                    "party_size": request.party_size,
                    "adult_count": request.adult_count,
                    "child_age_months": request.child_age_months,
                    "visit_purpose": request.visit_purpose,
                },
                "state": {
                    "current_time": current_time,
                    "visited_venues": visited,
                    "spent_krw": product.price_krw + persona_spent,
                },
                "graph": {"venue_targets": venue_targets},
                "history": history,
                "scenario_prompt": request.prompt,
            }
            result = await llm.chat(
                system=system,
                user=json.dumps(user_payload, ensure_ascii=False),
                temperature=0.2,
                max_tokens=800,
                json_mode=True,
            )
            models_used.append(result.model)
            try:
                step = _parse_json_object(result.text)
            except ValueError:
                result = await llm.chat(
                    system=(
                        f"{system}\nReturn exactly one complete JSON object. "
                        "Do not include markdown, comments, or prose."
                    ),
                    user=json.dumps(
                        {
                            **user_payload,
                            "format_correction": (
                                "The previous response was not a valid JSON object. "
                                "Return one complete action object."
                            ),
                        },
                        ensure_ascii=False,
                    ),
                    temperature=0,
                    max_tokens=800,
                    json_mode=True,
                )
                models_used.append(result.model)
                step = _parse_json_object(result.text)

            rationale = str(step.get("rationale") or "")
            action = str(step.get("action") or "finish").strip()
            target = str(step.get("target") or "").strip()

            if action == "query_graph":
                observation: Any = _lookup_graph(store, target or "all_venues")
            elif action == "visit_and_spend":
                venue_id = target.removeprefix("venue:")
                step_time = str(step.get("time") or current_time)
                amount = max(0, int(step.get("amount_krw") or 0))
                detail = str(step.get("detail") or venue_id)
                current_time = step_time
                visited.append(venue_id)
                persona_spent += amount
                scenes.append(
                    {
                        "turn": turn,
                        "time": step_time,
                        "venue_id": venue_id,
                        "action": detail,
                        "amount_krw": amount,
                        "reason": rationale,
                        "source": "llm_pilot",
                    }
                )
                graph_info = _lookup_graph(store, venue_id)
                observation = {
                    "recorded": True,
                    "venue_id": venue_id,
                    "time": step_time,
                    "amount_krw": amount,
                    "total_spent_krw": product.price_krw + persona_spent,
                    "graph_node": graph_info.get("node"),
                }
            elif action == "finish":
                summary_note = str(step.get("summary_note") or rationale)
                react_trace.append(
                    {
                        "turn": turn,
                        "rationale": rationale,
                        "action": "finish",
                        "target": target,
                        "observation": {"completed": True},
                    }
                )
                break
            else:
                observation = {"error": f"unsupported_action: {action}"}

            trace_entry = {
                "turn": turn,
                "rationale": rationale,
                "action": action,
                "target": target,
                "observation": observation,
            }
            react_trace.append(trace_entry)
            history.append(trace_entry)

        total_spent += persona_spent
        plans[pid] = {
            "summary": {
                "completed": True,
                "n_actions": len(scenes),
                "spent_krw": persona_spent,
                "turns": len(react_trace),
                "note": summary_note,
            },
            "scenes": scenes,
            "react_trace": react_trace,
        }
        visits[pid] = {
            "building": product.building,
            "party_size": request.party_size,
            "ontology_type": persona.ontology_type,
        }

    return {
        "engine": "llm_pilot",
        "models_used": sorted(set(models_used)),
        "plans": plans,
        "visits": visits,
        "operating_summary": {
            "engine": "llm_pilot",
            "total_personas": len(persona_ids),
            "total_spent_krw": total_spent,
        },
    }


def _clock_minutes(value: str) -> int:
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise LLMError(f"LLM ReAct returned an invalid time: {value!r}")
    hours, minutes = (int(part) for part in value.split(":"))
    return hours * 60 + minutes


def _intervention_effect(intervention: str) -> str:
    return {
        "none": "No operator intervention.",
        "wine_fair_1300": (
            "A notice announces the Forest Park wine fair at 13:00; it is available from 13:00."
        ),
        "pool_check": "The indoor pool is closed for inspection from 16:00 through 18:59.",
        "pizzahill_full": "Pizza Hill is fully booked from 17:30 through 20:29.",
    }[intervention]


def _action_block_reason(
    intervention: str,
    target: str,
    label: str,
    action_time: str,
    service_window: str | None,
) -> str | None:
    minute = _clock_minutes(action_time)
    target_key = target.casefold().replace(" ", "_")
    label_key = label.casefold()

    if intervention == "pool_check" and (
        target_key == "pool" or "수영장" in label_key or "pool" in label_key
    ):
        if 16 * 60 <= minute < 19 * 60:
            return "The indoor pool is closed for inspection during this time."
    if intervention == "pizzahill_full" and (
        target_key == "pizza_hill" or "피자힐" in label_key or "pizza hill" in label_key
    ):
        if 17 * 60 + 30 <= minute < 20 * 60 + 30:
            return "Pizza Hill is fully booked during this time."
    if intervention == "wine_fair_1300" and (
        target_key in {"wine_fair", "wine_fair_1300"} or "와인페어" in label_key
    ):
        if minute < 13 * 60:
            return "The Forest Park wine fair notice starts at 13:00."

    if service_window == "seasonal":
        return "The graph only marks this facility as seasonal; today's availability is unknown."
    if isinstance(service_window, str):
        match = re.fullmatch(r"(\d{2}:\d{2})-(\d{2}:\d{2})", service_window)
        if match:
            start = _clock_minutes(match.group(1))
            end = _clock_minutes(match.group(2))
            is_open = start <= minute < end if start < end else minute >= start or minute < end
            if not is_open:
                return f"The graph lists service hours as {service_window}."
    return None


async def _run_autonomy_persona_plan(
    *,
    persona_id: str,
    intervention: str,
    intervention_label: str,
    request: AutonomyRequest,
    catalog: PersonaCatalog,
    store: GraphStore,
    llm: LLMClient,
    models_used: list[str],
) -> dict[str, Any]:
    persona = catalog.by_id[persona_id]
    subgraph = store.neighbors(f"persona:{persona_id}")
    persona_edges = [
        f"{edge['kind']} -> {edge['dst']}" for edge in subgraph.get("edges", [])
    ]
    intervention_context = {
        "id": intervention,
        "label": intervention_label,
        "effect": _intervention_effect(intervention),
    }
    venue_targets = _venue_targets(store)
    system = (
        "You are a ReAct agent simulating one independent hotel autonomy day. "
        "Use only the supplied persona, graph facts, prompt, and intervention. "
        "First use query_graph when venue details or opening hours are needed. "
        "Do not invent availability, schedules, or prices. "
        "Use amount_krw=0 as an unknown-price sentinel, but never describe a missing "
        "price as free or zero-cost. "
        "Menu items are supplied by a downstream official-catalog forecast, not by the graph. "
        "For a menu_supported venue, record the visit and do not claim that menu data is "
        "unavailable; the deterministic forecast assigns menu quantities. "
        "Never schedule a venue during a graph service closure or an intervention closure. "
        "For each turn return exactly one JSON object with these keys: rationale, action, "
        "target, time, detail, amount_krw, summary_note. "
        "action must be query_graph, visit_and_spend, or finish. "
        "query_graph target must be all_venues, dining_venues, or an exact id from "
        "graph.venue_targets; never invent a venue. "
        "Prefer a menu_supported venue for meal actions. "
        "Use HH:MM local time in non-decreasing order. "
        "Do not claim that simulated actions are bookings."
    )
    current_time = "12:00"
    visited: list[str] = []
    history: list[dict[str, Any]] = []
    log: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []
    blocked_actions: list[dict[str, Any]] = []
    spent_krw = 0
    replay_event_stream: list[dict[str, Any]] = []
    summary_note = ""
    completed = False

    for turn in range(1, MAX_REACT_TURNS + 1):
        user_payload = {
            "turn": turn,
            "max_turns": MAX_REACT_TURNS,
            "persona": {
                "id": persona.id,
                "type_group": persona.type_group,
                "ontology_type": persona.ontology_type,
                "ontology_edges": persona_edges,
            },
            "mode": request.mode,
            "seed": request.seed,
            "scenario_prompt": request.prompt,
            "intervention": intervention_context,
            "graph": {"venue_targets": venue_targets},
            "state": {"current_time": current_time, "visited_venues": visited},
            "history": history,
        }
        result = await llm.chat(
            system=system,
            user=json.dumps(user_payload, ensure_ascii=False),
            temperature=0.2,
            max_tokens=800,
            json_mode=True,
        )
        models_used.append(result.model)
        try:
            step = _parse_json_object(result.text)
        except ValueError as exc:
            raise LLMError(
                f"LLM ReAct returned invalid action JSON for {persona_id}: {exc}"
            ) from exc

        rationale = str(step.get("rationale") or "")
        action = str(step.get("action") or "").strip()
        target = str(step.get("target") or "").strip()
        if action == "finish":
            summary_note = str(step.get("summary_note") or rationale)
            trace = {
                "turn": turn,
                "rationale": rationale,
                "action": action,
                "target": target,
                "observation": {"completed": True},
            }
            react_trace.append(trace)
            completed = True
            break
        if action not in {"query_graph", "visit_and_spend"}:
            raise LLMError(f"LLM ReAct returned unsupported action {action!r} for {persona_id}")

        if action == "query_graph":
            observation = _lookup_graph(store, target or "all_venues")
        else:
            time_value = str(step.get("time") or current_time)
            action_minute = _clock_minutes(time_value)
            if action_minute < _clock_minutes(current_time):
                raise LLMError(
                    f"LLM ReAct returned out-of-order time {time_value!r} for {persona_id}"
                )
            amount = step.get("amount_krw", 0)
            if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                raise LLMError(
                    f"LLM ReAct returned invalid amount_krw for {persona_id}: {amount!r}"
                )

            detail = str(step.get("detail") or target)
            is_wine_fair = intervention == "wine_fair_1300" and (
                target.casefold().replace(" ", "_") in {"wine_fair", "wine_fair_1300"}
                or "와인페어" in detail.casefold()
            )
            graph_info = {} if is_wine_fair else _lookup_graph(store, target)
            node = graph_info.get("node") if isinstance(graph_info, dict) else None
            if is_wine_fair:
                location = "FOREST_PARK"
                venue_label = "포레스트 파크 와인페어"
                domain = "식음"
                service_window = "09:00-21:00"
            elif isinstance(node, dict) and node.get("kind") in {"fnb_venue", "facility"}:
                location = str(node.get("id", "")).removeprefix("venue:")
                venue_label = str(node.get("label") or location)
                attrs = node.get("attrs") if isinstance(node.get("attrs"), dict) else {}
                domain = str(attrs.get("domain") or node.get("kind") or "체류")
                service_window = attrs.get("service_window")
            else:
                observation = {"error": f"venue_not_found: {target}"}
                trace = {
                    "turn": turn,
                    "rationale": rationale,
                    "action": action,
                    "target": target,
                    "observation": observation,
                }
                react_trace.append(trace)
                history.append(trace)
                continue

            block_reason = _action_block_reason(
                intervention, target, venue_label, time_value, service_window
            )
            if block_reason:
                blocked = {
                    "time": time_value,
                    "target": target,
                    "reason": block_reason,
                }
                blocked_actions.append(blocked)
                observation = {"blocked": True, **blocked}
            else:
                action_type = "WINE_FAIR" if is_wine_fair else "visit_and_spend"
                charge: int | dict[str, Any] = (
                    {"krw": amount, "status": "LLM estimate"} if amount else 0
                )
                state_before = {
                "location": visited[-1] if visited else "UNKNOWN",
                "current_time": current_time,
                "spent_krw": spent_krw,
                "visited_venues": list(visited),
                }
                log.append(
                    {
                        "t": time_value,
                        "act": action_type,
                        "loc": location,
                        "label": detail or venue_label,
                        "why": rationale,
                        "charge": charge,
                        "source": "llm_react",
                        "domain": domain,
                        "evidence": [str(node.get("id"))] if isinstance(node, dict) else [],
                    }
                )
                current_time = time_value
                visited.append(location)
                spent_krw += amount
                state_after = {
                "location": location,
                "current_time": current_time,
                "spent_krw": spent_krw,
                "visited_venues": list(visited),
                }
                replay_event_stream.append(
                {
                    "event_id": f"EVT_{request.mode}_{persona_id}_{turn:03d}",
                    "round": turn,
                    "timestamp": time_value,
                    "mode": request.mode,
                    "trigger": action_type,
                    "state_snapshot_before": state_before,
                    "state_snapshot_after": state_after,
                    "api_call_record": {
                        "llm_raw_response": json.dumps(
                            step,
                            ensure_ascii=False,
                        ),
                        "model": result.model,
                    },
                    "invariant_check_result": "RECORDED",
                 }
                )
                observation = {
                    "recorded": True,
                    "venue_id": location,
                    "time": time_value,
                    "amount_krw": amount,
                    "graph_node": node,
                }

        trace = {
            "turn": turn,
            "rationale": rationale,
            "action": action,
            "target": target,
            "observation": observation,
        }
        react_trace.append(trace)
        history.append(trace)

    return {
        "visit": {
            "stay": None,
            "building": None,
            "party_size": 1,
            "party_size_basis": "one_simulated_persona",
            "phase": "autonomy_day",
            "rel": persona.ontology_type,
        },
        "log": log,
        "summary": {
            "n_actions": len(log),
            "spent_krw": spent_krw,
            "spend_basis": "llm_estimate_unverified",
            "completed": completed,
            "note": summary_note,
        },
        "react_trace": react_trace,
        "blocked_actions": blocked_actions,
        "replay_event_stream": replay_event_stream,
    }


async def run_autonomy_llm_react(
    request: AutonomyRequest,
    persona_ids: list[str],
    catalog: PersonaCatalog,
    store: GraphStore,
    settings: Settings,
    llm: LLMClient | None,
    interventions: dict[str, Any],
) -> dict[str, Any]:
    if not settings.llm_enabled or not settings.llm_api_key or llm is None:
        raise LLMError(
            "LLM ReAct requires SCENARIO_REPORT_LLM=1 and a configured LLM API key."
        )
    intervention_label = interventions.get(request.intervention)
    if not isinstance(intervention_label, str):
        raise LLMError(
            f"HILLINK autonomy metadata does not define intervention {request.intervention!r}."
        )
    notice_times = {
        "wine_fair_1300": "13:00",
        "pool_check": "16:00",
        "pizzahill_full": "17:30",
    }

    models_used: list[str] = []
    semaphore = asyncio.Semaphore(3)

    async def run_persona(persona_id: str) -> tuple[str, dict[str, Any], dict[str, Any] | None]:
        async with semaphore:
            baseline = None
            if request.compare and request.intervention != "none":
                baseline = await _run_autonomy_persona_plan(
                    persona_id=persona_id,
                    intervention="none",
                    intervention_label=str(interventions.get("none", "No intervention")),
                    request=request,
                    catalog=catalog,
                    store=store,
                    llm=llm,
                    models_used=models_used,
                )
            current = await _run_autonomy_persona_plan(
                persona_id=persona_id,
                intervention=request.intervention,
                intervention_label=intervention_label,
                request=request,
                catalog=catalog,
                store=store,
                llm=llm,
                models_used=models_used,
            )
            return persona_id, current, baseline

    persona_runs = await asyncio.gather(*(run_persona(pid) for pid in persona_ids))
    personas: dict[str, Any] = {}
    baseline_results: dict[str, Any] = {}
    comparisons: dict[str, Any] = {}
    stories: dict[str, Any] = {}
    traces: dict[str, Any] = {}
    for persona_id, current, baseline in persona_runs:
        personas[persona_id] = current
        traces[persona_id] = {"current": current["react_trace"]}
        if baseline is None:
            continue
        baseline_results[persona_id] = {
            "log": baseline["log"],
            "summary": baseline["summary"],
            "replay_event_stream": baseline["replay_event_stream"],
        }
        traces[persona_id]["baseline"] = baseline["react_trace"]
        before = {(row["act"], row["loc"]) for row in baseline["log"]}
        after = {(row["act"], row["loc"]) for row in current["log"]}
        new_actions = sorted(after - before)
        cancelled_actions = sorted(before - after)
        if new_actions and cancelled_actions:
            classification = "행동 교체"
        elif new_actions:
            classification = "새 행동 선택"
        elif cancelled_actions:
            classification = "기존 행동 취소"
        else:
            classification = "원래 일정 유지"
        comparisons[persona_id] = {
            "cls": classification,
            "new": [list(action) for action in new_actions],
            "cancelled": [list(action) for action in cancelled_actions],
            "reason": (
                "LLM ReAct 기준으로 개입 전후의 선택을 비교했다."
                if new_actions or cancelled_actions
                else "개입 전후 선택한 행동이 같다."
            ),
        }
        stories[persona_id] = {
            "cls": classification,
            "before": baseline["log"],
            "notice": {
                "t": notice_times[request.intervention],
                "text": intervention_label,
            },
            "steps": [
                {
                    "kind": "선택",
                    "t": row["t"],
                    "label": row["label"],
                    "why": row["why"],
                    "charge": row["charge"],
                }
                for row in current["log"]
                if (row["act"], row["loc"]) in new_actions
            ],
            "considered": [],
            "blocked": current["blocked_actions"],
        }

    intervention_effect = _intervention_effect(request.intervention)
    return {
        "mode": request.mode,
        "personas": personas,
        "notices": [
            *([intervention_label] if request.intervention != "none" else []),
            "LLM-generated spend amounts are estimates, not verified prices or charges.",
        ],
        "interaction": None,
        "inputs_sha": None,
        "engine": {
            "version": "scenario_world_llm_react_v1",
            "llm_backend": "Scenario World LLM ReAct",
            "models_used": sorted(set(models_used)),
            "execution_mode": "LLM_SIMULATED_NOT_HILLINK_EXECUTION",
            "seed": request.seed,
        },
        "intervention": {"id": request.intervention, "label": intervention_label},
        "compare": comparisons,
        "baseline": baseline_results,
        "stories": stories,
        "react_trace": traces,
        "scenario_prompt": request.prompt,
        "intervention_effect": intervention_effect,
    }


def _hillink_action_code(
    location: str,
    detail: str,
    rationale: str,
    intervention: str,
    time_value: str,
    is_wine_fair: bool = False,
) -> str | None:
    """Translate a validated Scenario World intent into a HILLINK action."""
    key = location.strip().upper()
    text = f"{detail} {rationale}".casefold()

    # 와인페어는 GLM의 명시적인 이벤트 의도 검증을 통과한 경우에만 허용
    if is_wine_fair and intervention == "wine_fair_1300":
        return "wine_fair"

    # 식당은 식사 의도와 시간대를 함께 검증
    meal_words = ("점심", "저녁", "식사", "런치", "디너", "meal", "lunch", "dinner", "dining")
    dinner_words = ("저녁", "디너", "dinner", "supper")
    is_meal = any(word in text for word in meal_words)

    restaurant_actions = {
        "GEUMRYONG": "lunch_geumryong",
        "ONDAL": "lunch_ondal",
        "MOEGI": "lunch_moegi",
        "MYONGWOLGWAN": "lunch_myongwol",
        "PIZZA_HILL": "lunch_pizzahill",
    }

    if key in restaurant_actions:
        if not is_meal:
            return None
        hour, minute = map(int, time_value.split(":"))
        is_dinner = (
            any(word in text for word in dinner_words)
            or hour >= 17
        )
        return "dinner" if is_dinner else restaurant_actions[key]

    if key == "THE_PAVILION":
        if is_meal:
            hour, _ = map(int, time_value.split(":"))
            return "dinner" if hour >= 17 or any(
                word in text for word in dinner_words
            ) else "lunch_cafe"
        return "cafe"

    if key == "LE_PASSAGE":
        if is_meal:
            hour, _ = map(int, time_value.split(":"))
            return "dinner" if hour >= 17 or any(
                word in text for word in dinner_words
            ) else "lunch_bakery"
        return "bakery"

    if key == "ROOM_MEAL":
        if not is_meal:
            return None
        hour, _ = map(int, time_value.split(":"))
        return "dinner" if hour >= 17 or any(
            word in text for word in dinner_words
        ) else "lunch_room"

    direct = {
        "POOL": "pool",
        "SAUNA": "sauna",
        "SKYARD": "footbath",
        "FOREST_WALK": "forest_walk",
        "GARDEN_WALK": "garden_walk",
        "RIVERPARK": "riverpark",
        "FITNESS": "fitness",
        "GRAND_CLUB_LOUNGE": "lounge",
        "LUX_BAR": "luxbar",
        "CAFE": "cafe",
        "BAKERY": "bakery",
        "LOUNGE": "lounge",
        "LIBRARY": "library",
        "THEATRE": "theatre",
        "NIGHT_FOOTBATH": "night_footbath",
        "NIGHT_WALK": "night_walk",
        "FOREST_PARK": "forest_walk",
    }
    return direct.get(key)


async def run_autonomy_llm_react_hillink(
    request: AutonomyRequest,
    persona_ids: list[str],
    catalog: PersonaCatalog,
    store: GraphStore,
    settings: Settings,
    llm: LLMClient | None,
    interventions: dict[str, Any],
    initial_states: dict[str, Any],
) -> dict[str, Any]:
    """Generate external HILLINK intents from GLM ReAct; does not simulate execution."""
    if not settings.llm_enabled or not settings.llm_api_key or llm is None:
        raise LLMError(
            "GLM-to-HILLINK requires SCENARIO_REPORT_LLM=1 and a configured LLM API key."
        )

    intervention_label = interventions.get(request.intervention)
    if not isinstance(intervention_label, str):
        raise LLMError(
            f"HILLINK autonomy metadata does not define intervention {request.intervention!r}."
        )

    if not isinstance(initial_states, dict):
        raise LLMError("HILLINK Preview did not return persona initial states.")
    for pid in persona_ids:
        state = initial_states.get(pid)
        start_time = state.get("start_time") if isinstance(state, dict) else None
        if not isinstance(start_time, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", start_time):
            raise LLMError(f"HILLINK Preview returned no valid start_time for {pid}.")

    external_intents: dict[str, list[dict[str, str]]] = {}
    traces: dict[str, list[dict[str, Any]]] = {}
    blocked_actions: dict[str, list[dict[str, Any]]] = {}
    models_used: list[str] = []
    semaphore = asyncio.Semaphore(3)

    system = (
        "You are a ReAct planner proposing actions for a hotel guest. "
        "Use only the supplied persona, graph facts, prompt and intervention. "
        "Use query_graph before selecting a venue when details are needed. "
        "Return exactly one JSON object with rationale, action, target, time, "
        "detail, amount_krw, summary_note. action must be query_graph, "
        "visit_and_spend, or finish. Use exact graph venue IDs. "
        "Use local HH:MM times in non-decreasing order. "
        "Never invent venues or claim that an action has been executed. "
        "amount_krw is ignored by the execution system."
    )

    async def plan_persona(pid: str) -> tuple[str, list[dict[str, str]], list[dict[str, Any]], list[dict[str, Any]]]:
        async with semaphore:
            persona = catalog.by_id[pid]
            subgraph = store.neighbors(f"persona:{pid}")
            persona_edges = [
                f"{edge['kind']} -> {edge['dst']}"
                for edge in subgraph.get("edges", [])
            ]
            history: list[dict[str, Any]] = []
            intents: list[dict[str, str]] = []
            trace_items: list[dict[str, Any]] = []
            blocked: list[dict[str, Any]] = []
            current_time = initial_states[pid]["start_time"]
            visited: list[str] = []
            intervention_context = {
                "id": request.intervention,
                "label": intervention_label,
                "effect": _intervention_effect(request.intervention),
            }

            for turn in range(1, MAX_REACT_TURNS + 1):
                user_payload = {
                    "turn": turn,
                    "max_turns": MAX_REACT_TURNS,
                    "persona": {
                        "id": persona.id,
                        "type_group": persona.type_group,
                        "ontology_type": persona.ontology_type,
                        "ontology_edges": persona_edges,
                    },
                    "mode": request.mode,
                    "seed": request.seed,
                    "scenario_prompt": request.prompt,
                    "intervention": intervention_context,
                    "graph": {"venue_targets": _venue_targets(store)},
                    "state": {
                        "current_time": current_time,
                        "visited_venues": visited,
                    },
                    "history": history,
                }
                result = await llm.chat(
                    system=system,
                    user=json.dumps(user_payload, ensure_ascii=False),
                    temperature=0.2,
                    max_tokens=800,
                    json_mode=True,
                )
                models_used.append(result.model)
                try:
                    step = _parse_json_object(result.text)
                except ValueError as exc:
                    raise LLMError(
                        f"Invalid GLM action JSON for {pid}: {exc}"
                    ) from exc

                rationale = str(step.get("rationale") or "")[:500]
                action = str(step.get("action") or "").strip()
                target = str(step.get("target") or "").strip()

                if action == "finish":
                    trace = {
                        "turn": turn,
                        "rationale": rationale,
                        "action": action,
                        "target": target,
                        "observation": {"completed": True},
                    }
                    trace_items.append(trace)
                    break

                if action == "query_graph":
                    observation = _lookup_graph(store, target or "all_venues")
                elif action == "visit_and_spend":
                    time_value = str(step.get("time") or current_time)
                    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", time_value):
                        raise LLMError(f"Invalid GLM time {time_value!r} for {pid}")
                    if _clock_minutes(time_value) < _clock_minutes(current_time):
                        raise LLMError(
                            f"GLM returned out-of-order time {time_value!r} for {pid}"
                        )

                    detail = str(step.get("detail") or target)
                    is_wine_fair = request.intervention == "wine_fair_1300" and (
                        target.casefold().replace(" ", "_") in {"wine_fair", "wine_fair_1300"}
                        or "와인페어" in detail.casefold()
                    )
                    graph_info = {} if is_wine_fair else _lookup_graph(store, target)
                    node = graph_info.get("node") if isinstance(graph_info, dict) else None

                    if is_wine_fair:
                        location = "FOREST_PARK"
                        venue_label = "포레스트 파크 와인페어"
                        service_window = "09:00-21:00"
                    elif isinstance(node, dict) and node.get("kind") in {"fnb_venue", "facility"}:
                        location = str(node.get("id", "")).removeprefix("venue:")
                        venue_label = str(node.get("label") or location)
                        attrs = node.get("attrs") if isinstance(node.get("attrs"), dict) else {}
                        service_window = attrs.get("service_window")
                    else:
                        observation = {"error": f"venue_not_found: {target}"}
                        trace = {
                            "turn": turn,
                            "rationale": rationale,
                            "action": action,
                            "target": target,
                            "observation": observation,
                        }
                        trace_items.append(trace)
                        history.append(trace)
                        continue

                    block_reason = _action_block_reason(
                        request.intervention, target, venue_label, time_value, service_window
                    )
                    if block_reason:
                        blocked_item = {
                            "time": time_value,
                            "target": target,
                            "reason": block_reason,
                        }
                        blocked.append(blocked_item)
                        observation = {"blocked": True, **blocked_item}
                    else:
                        option = _hillink_action_code(
                            location,
                            detail,
                            rationale,
                            request.intervention,
                            time_value,
                            is_wine_fair=is_wine_fair,
                        )
                        if option is None:
                            blocked_item = {
                                "time": time_value,
                                "target": target,
                                "reason": f"No verified HILLINK action mapping for {location}.",
                            }
                            blocked.append(blocked_item)
                            observation = {"blocked": True, **blocked_item}
                        else:
                            intents.append({
                                "option": option,
                                "at": time_value,
                                "why": rationale[:120],
                            })
                            current_time = time_value
                            visited.append(location)
                            observation = {
                                "intent_created": True,
                                "venue_id": location,
                                "time": time_value,
                                "hillink_option": option,
                            }
                else:
                    raise LLMError(
                        f"GLM returned unsupported action {action!r} for {pid}"
                    )

                trace = {
                    "turn": turn,
                    "rationale": rationale,
                    "action": action,
                    "target": target,
                    "observation": observation,
                }
                trace_items.append(trace)
                history.append(trace)

            return pid, intents, trace_items, blocked

    results = await asyncio.gather(*(plan_persona(pid) for pid in persona_ids))
    for pid, intents, trace_items, blocked in results:
        external_intents[pid] = intents
        traces[pid] = trace_items
        blocked_actions[pid] = blocked

    return {
        "external_intents": external_intents,
        "react_trace": traces,
        "blocked_actions": blocked_actions,
        "models_used": sorted(set(models_used)),
    }
