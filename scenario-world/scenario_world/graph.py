from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import GraphEdge, GraphNode, Persona, Product, SimulationRecord
from .personas import ONTOLOGY_TYPES, PersonaCatalog
from .products import eligible_product_ids

VENUE_LABELS = {
    "ROOM_NIGHT": "객실 1박",
    "BREAKFAST": "조식",
    "SANTA_ADMISSION": "산타빌리지 입장",
    "PHOTO_ONCE": "기념 사진 1회",
    "GIFT_ONCE": "기념품 1회",
    "CLUB_LOUNGE": "클럽 라운지",
    "TEA_TIME": "티 타임",
    "VISTA_SAUNA": "비스타 사우나",
}

HOTELS: tuple[tuple[str, str], ...] = (
    ("GRAND", "그랜드 워커힐 서울"),
    ("VISTA", "비스타 워커힐 서울"),
    ("DOUGLAS", "더글라스 하우스"),
)

FNB_VENUES: tuple[tuple[str, str, str, str], ...] = (
    ("THE_BUFFET", "더뷔페", "GRAND", "07:00-21:30"),
    ("PIZZA_HILL", "피자힐", "RESORT", "11:30-21:30"),
    ("MYONGWOLGWAN", "명월관", "RESORT", "11:30-21:30"),
    ("ONDAL", "온달", "GRAND", "11:30-21:30"),
    ("GEUMRYONG", "금룡", "GRAND", "11:30-21:30"),
    ("MOEGI", "모에기", "VISTA", "11:30-21:30"),
    ("THE_PAVILION", "더파빌리온", "GRAND", "09:00-22:00"),
    ("LUX_BAR", "럭스바", "VISTA", "18:00-01:00"),
    ("LE_PASSAGE", "르파사쥬", "GRAND", "08:00-21:00"),
    ("ROOM_MEAL", "인룸 다이닝", "RESORT", "07:00-23:00"),
    ("GRAND_CLUB_LOUNGE", "그랜드 클럽 라운지", "GRAND", "07:00-21:00"),
    ("DOUGLAS_LOUNGE", "더글라스 라운지", "DOUGLAS", "07:00-21:00"),
)

FACILITIES: tuple[tuple[str, str, str, str], ...] = (
    ("POOL", "실내 수영장", "VISTA", "06:00-21:30"),
    ("SAUNA", "사우나", "GRAND", "06:00-22:00"),
    ("RIVERPARK", "리버파크", "RESORT", "seasonal"),
    ("SKYARD", "스카이야드", "VISTA", "09:00-22:00"),
    ("FOREST_PARK", "포레스트 파크", "RESORT", "09:00-21:00"),
    ("TENNEZ_PARK", "테네즈 파크", "RESORT", "09:00-18:00"),
    ("THEATRE_OF_LIGHT", "빛의 시어터", "RESORT", "10:00-19:00"),
    ("WALKEE", "워키 프로그램", "RESORT", "09:00-18:00"),
    ("KIDSCLUB", "키즈클럽", "GRAND", "09:00-20:00"),
    ("GOLF_CLUB", "골프클럽", "RESORT", "06:00-23:00"),
)


class GraphStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def initialize(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS nodes (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    label TEXT NOT NULL,
                    attrs_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS edges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    src TEXT NOT NULL,
                    dst TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    attrs_json TEXT NOT NULL,
                    UNIQUE(src, dst, kind)
                );
                CREATE TABLE IF NOT EXISTS simulations (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    hillink_request_json TEXT NOT NULL,
                    hillink_response_json TEXT,
                    report_markdown TEXT,
                    report_source TEXT,
                    report_model TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src);
                CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst);
                """
            )
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(simulations)")}
            for column in ("report_source", "report_model"):
                if column not in columns:
                    conn.execute(f"ALTER TABLE simulations ADD COLUMN {column} TEXT")

    def replace_graph(self, nodes: list[GraphNode], edges: list[GraphEdge]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM edges")
            conn.execute("DELETE FROM nodes")
            conn.executemany(
                "INSERT INTO nodes(id, kind, label, attrs_json) VALUES (?, ?, ?, ?)",
                [(n.id, n.kind, n.label, json.dumps(n.attrs, ensure_ascii=False)) for n in nodes],
            )
            conn.executemany(
                "INSERT OR IGNORE INTO edges(src, dst, kind, attrs_json) VALUES (?, ?, ?, ?)",
                [(e.src, e.dst, e.kind, json.dumps(e.attrs, ensure_ascii=False)) for e in edges],
            )

    def stats(self) -> dict[str, int]:
        with self._connect() as conn:
            nodes = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
            edges = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            personas = conn.execute("SELECT COUNT(*) FROM nodes WHERE kind = 'persona'").fetchone()[0]
            products = conn.execute("SELECT COUNT(*) FROM nodes WHERE kind = 'product'").fetchone()[0]
            ontology = conn.execute("SELECT COUNT(*) FROM nodes WHERE kind = 'ontology_type'").fetchone()[0]
        return {
            "nodes": nodes,
            "edges": edges,
            "personas": personas,
            "products": products,
            "ontology_types": ontology,
        }

    def snapshot(self, limit: int = 500) -> dict[str, Any]:
        with self._connect() as conn:
            node_rows = conn.execute(
                "SELECT id, kind, label, attrs_json FROM nodes ORDER BY kind, id LIMIT ?", (limit,)
            ).fetchall()
            edge_rows = conn.execute(
                "SELECT src, dst, kind, attrs_json FROM edges ORDER BY src, dst, kind LIMIT ?", (limit,)
            ).fetchall()
        return {
            "nodes": [
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "label": row["label"],
                    "attrs": json.loads(row["attrs_json"]),
                }
                for row in node_rows
            ],
            "edges": [
                {
                    "src": row["src"],
                    "dst": row["dst"],
                    "kind": row["kind"],
                    "attrs": json.loads(row["attrs_json"]),
                }
                for row in edge_rows
            ],
            "stats": self.stats(),
        }

    def neighbors(self, node_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            node = conn.execute(
                "SELECT id, kind, label, attrs_json FROM nodes WHERE id = ?", (node_id,)
            ).fetchone()
            if node is None:
                return {}
            edges = conn.execute(
                """
                SELECT src, dst, kind, attrs_json FROM edges
                WHERE src = ? OR dst = ?
                ORDER BY kind, src, dst
                """,
                (node_id, node_id),
            ).fetchall()
            ids = {node_id}
            for row in edges:
                ids.add(row["src"])
                ids.add(row["dst"])
            placeholders = ",".join("?" for _ in ids)
            nodes = conn.execute(
                f"SELECT id, kind, label, attrs_json FROM nodes WHERE id IN ({placeholders}) ORDER BY kind, id",
                tuple(ids),
            ).fetchall()
        return {
            "node": {
                "id": node["id"],
                "kind": node["kind"],
                "label": node["label"],
                "attrs": json.loads(node["attrs_json"]),
            },
            "nodes": [
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "label": row["label"],
                    "attrs": json.loads(row["attrs_json"]),
                }
                for row in nodes
            ],
            "edges": [
                {
                    "src": row["src"],
                    "dst": row["dst"],
                    "kind": row["kind"],
                    "attrs": json.loads(row["attrs_json"]),
                }
                for row in edges
            ],
        }

    def save_simulation(self, record: SimulationRecord) -> None:
        payload = record.model_dump(mode="json")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO simulations(
                    id, status, request_json, hillink_request_json, hillink_response_json,
                    report_markdown, report_source, report_model, error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status,
                    request_json = excluded.request_json,
                    hillink_request_json = excluded.hillink_request_json,
                    hillink_response_json = excluded.hillink_response_json,
                    report_markdown = excluded.report_markdown,
                    report_source = excluded.report_source,
                    report_model = excluded.report_model,
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                (
                    record.id,
                    record.status,
                    json.dumps(payload["request"], ensure_ascii=False),
                    json.dumps(payload["hillink_request"], ensure_ascii=False),
                    json.dumps(payload["hillink_response"], ensure_ascii=False)
                    if payload["hillink_response"] is not None
                    else None,
                    record.report_markdown,
                    record.report_source,
                    record.report_model,
                    record.error,
                    record.created_at.isoformat(),
                    record.updated_at.isoformat(),
                ),
            )

    def get_simulation(self, simulation_id: str) -> SimulationRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM simulations WHERE id = ?", (simulation_id,)).fetchone()
        if row is None:
            return None
        return SimulationRecord(
            id=row["id"],
            status=row["status"],
            request=json.loads(row["request_json"]),
            hillink_request=json.loads(row["hillink_request_json"]),
            hillink_response=json.loads(row["hillink_response_json"])
            if row["hillink_response_json"]
            else None,
            report_markdown=row["report_markdown"],
            report_source=row["report_source"],
            report_model=row["report_model"],
            error=row["error"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def list_simulations(self, limit: int = 20) -> list[SimulationRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM simulations ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [record for row in rows if (record := self.get_simulation(row["id"])) is not None]


class GraphBuilder:
    def build(self, catalog: PersonaCatalog, products: tuple[Product, ...]) -> tuple[list[GraphNode], list[GraphEdge]]:
        nodes: dict[str, GraphNode] = {}
        edges: list[GraphEdge] = []

        def node(item: GraphNode) -> None:
            nodes.setdefault(item.id, item)

        def edge(src: str, dst: str, kind: str, **attrs: Any) -> None:
            edges.append(GraphEdge(src=src, dst=dst, kind=kind, attrs=attrs))

        node(GraphNode(id="scenario:christmas_2026", kind="scenario", label="2026 Christmas package"))
        node(GraphNode(id="engine:hillink_m4_c01", kind="engine", label="HILLINK m4_c01 visit engine"))
        edge("scenario:christmas_2026", "engine:hillink_m4_c01", "RUNS_ON")

        for hotel_id, hotel_label in HOTELS:
            node(GraphNode(id=f"hotel:{hotel_id}", kind="hotel", label=hotel_label))
            edge("scenario:christmas_2026", f"hotel:{hotel_id}", "HAS_HOTEL")

        for venue_id, label, building, window in FNB_VENUES:
            node(
                GraphNode(
                    id=f"venue:{venue_id}",
                    kind="fnb_venue",
                    label=label,
                    attrs={"building": building, "service_window": window},
                )
            )
            if building in ("GRAND", "VISTA", "DOUGLAS"):
                edge(f"hotel:{building}", f"venue:{venue_id}", "HAS_VENUE")

        for facility_id, label, building, window in FACILITIES:
            node(
                GraphNode(
                    id=f"venue:{facility_id}",
                    kind="facility",
                    label=label,
                    attrs={"building": building, "service_window": window},
                )
            )
            if building in ("GRAND", "VISTA", "DOUGLAS"):
                edge(f"hotel:{building}", f"venue:{facility_id}", "HAS_VENUE")

        for ontology in (*ONTOLOGY_TYPES, "미분류"):
            node(
                GraphNode(
                    id=f"ontology:{ontology}",
                    kind="ontology_type",
                    label=ontology,
                    attrs={"source": "proposal §2.8 customer-type taxonomy"},
                )
            )

        for product in products:
            node(
                GraphNode(
                    id=f"product:{product.id}",
                    kind="product",
                    label=product.label,
                    attrs={
                        "building": product.building,
                        "price_krw": product.price_krw,
                        "source": product.source,
                        "runnable": product.runnable,
                    },
                )
            )
            edge("scenario:christmas_2026", f"product:{product.id}", "TARGETS")
            edge(f"product:{product.id}", f"hotel:{product.building}", "LOCATED_AT")
            for component in product.includes:
                venue_id = f"venue:{component}"
                node(GraphNode(id=venue_id, kind="venue", label=VENUE_LABELS.get(component, component)))
                edge(f"product:{product.id}", venue_id, "INCLUDES")

        for persona in catalog.personas:
            self._add_persona(persona, nodes, edge, node)

        return list(nodes.values()), edges

    def _add_persona(
        self,
        persona: Persona,
        nodes: dict[str, GraphNode],
        edge: Any,
        node: Any,
    ) -> None:
        pid = f"persona:{persona.id}"
        type_id = f"type_group:{persona.type_group}"
        ontology_id = f"ontology:{persona.ontology_type}"
        display_id = persona.display_id or persona.id
        node(
            GraphNode(
                id=pid,
                kind="persona",
                label=display_id,
                attrs={
                    "persona_id": persona.id,
                    "p_id": persona.p_id,
                    "no": persona.no,
                    "display_id": display_id,
                    "type_group": persona.type_group,
                    "ontology_type": persona.ontology_type,
                    "approved": persona.demo,
                    "runnable": persona.sim,
                    "source": persona.source,
                },
            )
        )
        node(GraphNode(id=type_id, kind="type_group", label=persona.type_group))
        node(GraphNode(id=ontology_id, kind="ontology_type", label=persona.ontology_type))
        edge(pid, type_id, "HAS_TYPE")
        edge(type_id, ontology_id, "MAPS_TO")
        for product_id in eligible_product_ids(persona.type_group):
            edge(pid, f"product:{product_id}", "ELIGIBLE_FOR", basis="type_group + visit purpose")
