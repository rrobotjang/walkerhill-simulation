from __future__ import annotations

from scenario_world.graph import GraphBuilder, GraphStore
from scenario_world.personas import PersonaCatalog
from scenario_world.products import PRODUCTS


def test_catalog_exposes_approved_and_runnable_personas(settings):
    catalog = PersonaCatalog.from_settings(settings)
    assert "A02" in catalog.approved_ids
    assert "A02" in catalog.runnable_ids
    assert "A01" in catalog.approved_ids
    assert "A01" not in catalog.runnable_ids
    assert catalog.default_simulation_ids() == ["A02", "A04", "A05"]


def test_graph_links_persona_to_type_ontology_and_product(settings):
    catalog = PersonaCatalog.from_settings(settings)
    nodes, edges = GraphBuilder().build(catalog, PRODUCTS)
    ids = {node.id for node in nodes}
    assert "persona:A02" in ids
    assert "ontology:가족·친족" in ids
    assert "product:SANTA_PKG_2026_GRAND_HYVAA_JOULUA" in ids
    assert any(
        edge.src == "persona:A02"
        and edge.dst == "product:SANTA_PKG_2026_GRAND_HYVAA_JOULUA"
        and edge.kind == "ELIGIBLE_FOR"
        for edge in edges
    )
    assert any(
        edge.src == "type_group:가족 · 부모 동반" and edge.dst == "ontology:가족·친족"
        for edge in edges
    )


def test_graph_store_persists_and_returns_neighbors(settings):
    catalog = PersonaCatalog.from_settings(settings)
    nodes, edges = GraphBuilder().build(catalog, PRODUCTS)
    store = GraphStore(settings.db_path)
    store.initialize()
    store.replace_graph(nodes, edges)
    stats = store.stats()
    assert stats["personas"] == 63
    assert stats["products"] == len(PRODUCTS)
    neighbors = store.neighbors("persona:A02")
    assert neighbors["node"]["label"] == "No.0002"
    assert neighbors["node"]["attrs"]["persona_id"] == "A02"
    assert any(edge["kind"] == "ELIGIBLE_FOR" for edge in neighbors["edges"])
    assert store.neighbors("hotel:GRAND")["node"]["kind"] == "hotel"
    assert store.neighbors("venue:PIZZA_HILL")["node"]["kind"] == "fnb_venue"
    assert store.neighbors("venue:FOREST_PARK")["node"]["kind"] == "facility"
