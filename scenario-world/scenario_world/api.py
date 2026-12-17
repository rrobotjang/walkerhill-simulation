from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .graph import GraphBuilder, GraphStore
from .hillink import HillinkApi, HillinkClient, HillinkError
from .llm import LLMClient, LLMError
from .models import (
    AutonomyRequest,
    Interpretation,
    InterpretationRequest,
    Persona,
    Product,
    ScenarioRequest,
    SimulationRecord,
)
from .personas import PersonaCatalog
from .products import PRODUCTS
from .service import ScenarioService

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(
    settings: Settings | None = None,
    hillink_client: HillinkApi | None = None,
    llm_client: LLMClient | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    catalog = PersonaCatalog.from_settings(settings)
    store = GraphStore(settings.db_path)
    store.initialize()
    nodes, edges = GraphBuilder().build(catalog, PRODUCTS)
    store.replace_graph(nodes, edges)
    hillink = hillink_client or HillinkClient(settings.hillink_base_url, settings.hillink_timeout_s)
    if llm_client is None and settings.llm_enabled:
        llm_client = LLMClient(settings)
    service = ScenarioService(settings, catalog, store, hillink, llm_client)

    app = FastAPI(title="Walkerhill Scenario World", version="0.1.0")
    app.state.settings = settings
    app.state.catalog = catalog
    app.state.store = store
    app.state.service = service
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "hillink_base_url": settings.hillink_base_url,
            "personas_total": len(catalog.personas),
            "personas_approved": len(catalog.approved_ids),
            "personas_runnable": len(catalog.runnable_ids),
            "graph": store.stats(),
            "llm": {
                "enabled": settings.llm_enabled,
                "models": list(settings.llm_models),
                "json_models": list(settings.llm_json_models),
                "max_context": settings.llm_max_context,
            },
        }

    @app.get("/v1/personas", response_model=list[Persona])
    async def list_personas(approved_only: bool = Query(default=True)) -> list[Persona]:
        if approved_only:
            return [p for p in catalog.personas if p.id in catalog.approved_ids]
        return catalog.personas

    @app.get("/v1/products", response_model=list[Product])
    async def list_products() -> list[Product]:
        return list(PRODUCTS)

    @app.get("/v1/graph")
    async def graph(limit: int = Query(default=500, ge=1, le=5000)) -> dict[str, Any]:
        return store.snapshot(limit=limit)

    @app.get("/v1/graph/personas/{persona_id}")
    async def persona_graph(persona_id: str) -> dict[str, Any]:
        result = store.neighbors(f"persona:{persona_id}")
        if not result:
            raise HTTPException(status_code=404, detail="persona not found in graph")
        return result

    @app.get("/v1/autonomy/meta")
    async def autonomy_meta() -> dict[str, Any]:
        try:
            return await service.autonomy_meta()
        except HillinkError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/v1/autonomy")
    async def run_autonomy(request: AutonomyRequest) -> dict[str, Any]:
        try:
            return await service.simulate_autonomy(request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except LLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except HillinkError as exc:
            status_code = 422 if exc.status_code in (200, 400, 422) else 502
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @app.post("/v1/simulations", response_model=SimulationRecord)
    async def create_simulation(request: ScenarioRequest) -> SimulationRecord:
        try:
            return await service.simulate(request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/simulations", response_model=list[SimulationRecord])
    async def list_simulations(limit: int = Query(default=20, ge=1, le=100)) -> list[SimulationRecord]:
        return service.list(limit=limit)

    @app.get("/v1/simulations/{simulation_id}", response_model=SimulationRecord)
    async def get_simulation(simulation_id: str) -> SimulationRecord:
        record = service.get(simulation_id)
        if record is None:
            raise HTTPException(status_code=404, detail="simulation not found")
        return record

    @app.post(
        "/v1/simulations/{simulation_id}/interpretation",
        response_model=Interpretation,
    )
    async def interpret_simulation(
        simulation_id: str, request: InterpretationRequest
    ) -> Interpretation:
        try:
            result = await service.interpret(simulation_id, request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if result is None:
            raise HTTPException(status_code=404, detail="simulation not found")
        return result

    return app
