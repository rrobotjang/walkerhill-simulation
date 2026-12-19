from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .config import Settings
from .graph import GraphStore
from .hillink import HillinkApi, HillinkError
from .interpretation import generate_interpretation
from .llm import LLMClient
from .llm_pilot import (
    run_autonomy_llm_react,
    run_autonomy_llm_react_hillink,
    run_llm_pilot,
)
from .models import (
    AutonomyRequest,
    Interpretation,
    InterpretationRequest,
    ScenarioRequest,
    SimulationRecord,
)
from .personas import PersonaCatalog
from .products import get_runnable_product
from .report import generate_report
from .replay_adapter import convert_autonomy_to_replay
from .replay import replay_scenario
from .sales_forecast import (
    estimate_autonomy_sales_volume,
    estimate_sales_volume,
    reconcile_autonomy_forecast,
)
from .scenario import build_autonomy_payload, build_visit_payload


def _money_krw(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def _include_room_price(
    response: dict[str, Any],
    request: ScenarioRequest,
    persona_ids: list[str],
) -> dict[str, Any]:
    product = get_runnable_product(request.package_id)
    plans = response.get("plans")
    if not isinstance(plans, dict):
        return response

    summaries: list[dict[str, Any]] = []
    for persona_id in persona_ids:
        plan = plans.get(persona_id)
        if not isinstance(plan, dict) or not isinstance(plan.get("summary"), dict):
            continue
        summary = plan["summary"]
        if summary.get("spend_includes_room_price") is not True:
            additional_spend = _money_krw(summary.get("spent_krw"))
            summary["additional_spend_krw"] = additional_spend
            summary["room_price_krw"] = product.price_krw
            summary["spend_includes_room_price"] = additional_spend is not None
            summary["spend_basis"] = (
                "room_package_reference_price_plus_simulated_additional_spend"
            )
            summary["spent_krw"] = (
                product.price_krw + additional_spend
                if additional_spend is not None
                else None
            )
        summaries.append(summary)

    if summaries and isinstance(response.get("operating_summary"), dict):
        operating_summary = response["operating_summary"]
        all_spend_known = (
            len(summaries) == len(persona_ids)
            and all(
                _money_krw(summary.get("additional_spend_krw")) is not None
                for summary in summaries
            )
        )
        operating_summary["room_price_total_krw"] = product.price_krw * len(summaries)
        operating_summary["additional_spend_krw"] = (
            sum(summary["additional_spend_krw"] for summary in summaries)
            if all_spend_known
            else None
        )
        operating_summary["total_spent_krw"] = (
            sum(summary["spent_krw"] for summary in summaries)
            if all_spend_known
            else None
        )
        operating_summary["spend_basis"] = (
            "room_package_reference_price_plus_simulated_additional_spend"
        )

    return response


class ScenarioService:
    def __init__(
        self,
        settings: Settings,
        catalog: PersonaCatalog,
        store: GraphStore,
        hillink: HillinkApi,
        llm: LLMClient | None = None,
    ) -> None:
        self.settings = settings
        self.catalog = catalog
        self.store = store
        self.hillink = hillink
        self.llm = llm

    async def simulate(self, request: ScenarioRequest) -> SimulationRecord:
        persona_ids = self.catalog.resolve_simulation_ids(request.persona_ids)
        hillink_request = build_visit_payload(request, persona_ids)
        now = datetime.now(timezone.utc)
        record = SimulationRecord(
            id=f"sim_{uuid4().hex[:12]}",
            status="running",
            request=request,
            hillink_request=hillink_request,
            created_at=now,
            updated_at=now,
        )
        self.store.save_simulation(record)
        try:
            if request.judgment_mode == "llm_pilot":
                response = await run_llm_pilot(
                    request, persona_ids, self.catalog, self.store, self.settings, self.llm
                )
            else:
                response = await self.hillink.run_visit(hillink_request)
            response = _include_room_price(response, request, persona_ids)
            response["sales_forecast"] = await estimate_sales_volume(
                request,
                persona_ids,
                response,
                self.catalog,
                self.settings,
                self.llm,
            )
            report = await generate_report(
                request, persona_ids, response, self.settings, self.llm
            )
            record.status = "completed"
            record.hillink_response = response
            record.report_markdown = report.markdown
            record.report_source = report.source
            record.report_model = report.model
        except HillinkError as exc:
            record.status = "failed"
            record.error = str(exc)
        except Exception as exc:
            record.status = "failed"
            record.error = f"{type(exc).__name__}: {exc}"
        record.updated_at = datetime.now(timezone.utc)
        self.store.save_simulation(record)
        return record

    async def autonomy_meta(self) -> dict[str, Any]:
        return await self.hillink.autonomy_meta()

    async def simulate_autonomy(self, request: AutonomyRequest) -> dict[str, Any]:
        persona_ids = self.catalog.resolve_autonomy_ids(request.persona_ids)
        if request.engine == "llm_react":
            meta = await self.hillink.autonomy_meta()
            interventions = meta.get("interventions")
            if not isinstance(interventions, dict):
                raise HillinkError("HILLINK autonomy metadata is missing interventions")
            response = await run_autonomy_llm_react(
                request,
                persona_ids,
                self.catalog,
                self.store,
                self.settings,
                self.llm,
                interventions,
            )
        elif request.engine == "llm_react_hillink":
            meta = await self.hillink.autonomy_meta()
            interventions = meta.get("interventions")
            if not isinstance(interventions, dict):
                raise HillinkError("HILLINK autonomy metadata is missing interventions")

            payload = build_autonomy_payload(request, persona_ids)
            preview_payload = {
                key: payload[key]
                for key in ("personas", "intervention", "seed")
                if key in payload
            }
            preview = await self.hillink.autonomy_preview(preview_payload)
            initial_states = preview.get("personas")
            if not isinstance(initial_states, dict):
                raise HillinkError("HILLINK Preview response is missing persona states")

            plan = await run_autonomy_llm_react_hillink(
                request,
                persona_ids,
                self.catalog,
                self.store,
                self.settings,
                self.llm,
                interventions,
                initial_states,
            )
            payload["external_intents"] = plan["external_intents"]
            response = await self.hillink.run_autonomy(payload)

            response["react_trace"] = plan["react_trace"]
            response["blocked_actions"] = plan["blocked_actions"]
            engine = response.get("engine")
            if not isinstance(engine, dict):
                engine = {}
                response["engine"] = engine
            engine["models_used"] = plan["models_used"]
            engine["llm_backend"] = "Scenario World GLM ReAct"
            engine["execution_mode"] = "HILLINK_EXECUTED_EXTERNAL_GLM_PLAN"
        else:
            payload = build_autonomy_payload(request, persona_ids)
            response = await self.hillink.run_autonomy(payload)
        response["sales_forecast"] = await estimate_autonomy_sales_volume(
            request,
            persona_ids,
            response,
            self.catalog,
            self.settings,
            self.llm,
        )
        reconciled = reconcile_autonomy_forecast(
            response,
            response["sales_forecast"],
        )

        if request.engine != "llm_react":
            reconciled["replay"] = {
                "status": "not_available",
                "reason": "Replay event streams are emitted by the llm_react engine.",
            }
            return reconciled

        replay_results: dict[str, Any] = {}

        for branch in ("current", "baseline"):
            branch_personas = (
                reconciled.get("personas")
                if branch == "current"
                else reconciled.get("baseline")
            )

            has_events = (
                isinstance(branch_personas, dict)
                and any(
                    isinstance(persona, dict)
                    and isinstance(persona.get("replay_event_stream"), list)
                    and len(persona["replay_event_stream"]) > 0
                    for persona in branch_personas.values()
                )
            )

            if not has_events:
                replay_results[branch] = {
                    "status": "not_available",
                    "reason": f"No Replay events found for branch={branch!r}.",
                }
                continue

            try:
                replay_document = convert_autonomy_to_replay(
                    reconciled,
                    branch=branch,
                )
                replay_results[branch] = replay_scenario(replay_document)
            except Exception as exc:
                replay_results[branch] = {
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                }

        reconciled["replay"] = replay_results
        return reconciled

    def get(self, simulation_id: str) -> SimulationRecord | None:
        return self.store.get_simulation(simulation_id)

    def list(self, limit: int = 20) -> list[SimulationRecord]:
        return self.store.list_simulations(limit)

    async def interpret(
        self, simulation_id: str, request: InterpretationRequest
    ) -> Interpretation | None:
        record = self.store.get_simulation(simulation_id)
        if record is None:
            return None
        if record.status != "completed" or record.hillink_response is None:
            raise ValueError("interpretation requires a completed simulation")
        return await generate_interpretation(
            record, self.catalog, request, self.settings, self.llm
        )
