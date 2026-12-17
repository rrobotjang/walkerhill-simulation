from __future__ import annotations

import json
from pathlib import Path

from .config import Settings
from .models import Persona

ONTOLOGY_TYPES = (
    "가족·친족",
    "커플·기념일",
    "혼자 휴식",
    "친구·모임",
    "비즈니스·접대",
    "미식 방문",
    "휴식·산책 동행",
    "골프·스포츠 모임",
    "공항 이동·여행",
)

_TYPE_TO_ONTOLOGY = {
    "가족": "가족·친족",
    "커플": "커플·기념일",
    "혼자": "혼자 휴식",
    "친구": "친구·모임",
    "업무": "비즈니스·접대",
    "미식": "미식 방문",
    "웰니스": "휴식·산책 동행",
    "스포츠": "골프·스포츠 모임",
    "행사": "공항 이동·여행",
    "혜택": "미분류",
    "개발": "미분류",
}


def ontology_type_for(type_group: str) -> str:
    for prefix, ontology in _TYPE_TO_ONTOLOGY.items():
        if type_group.startswith(prefix):
            return ontology
    return "미분류"


def load_display_registry(path: Path) -> dict[str, dict]:
    """Read Hillink's display_registry.js (``window.HL_DISPLAY = {...};``) entries."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return {}
    start = text.find("{")
    if start < 0:
        return {}
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        return {}
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        return {}
    return {str(key): value for key, value in entries.items() if isinstance(value, dict)}


def display_identity(pid: str, entry: dict | None) -> tuple[str | None, str | None, str]:
    """Mirror Hillink's ``dno()`` rule: p_id wins, otherwise ``No.<no>``, else the raw id."""
    if not isinstance(entry, dict):
        return None, None, pid
    p_id = entry.get("p_id")
    p_id = p_id if isinstance(p_id, str) and p_id else None
    no = entry.get("no")
    no = no if isinstance(no, str) and no else None
    if p_id:
        return p_id, no, p_id
    if no:
        return None, no, f"No.{no}"
    return None, None, pid


class PersonaCatalog:
    def __init__(
        self,
        personas: list[Persona],
        approved_ids: set[str],
        registry: dict[str, dict] | None = None,
    ) -> None:
        self.personas = personas
        self.by_id = {p.id: p for p in personas}
        self.approved_ids = approved_ids
        self.runnable_ids = {p.id for p in personas if p.id in approved_ids and p.sim}
        self.registry = registry or {}

    def display_id_for(self, pid: str) -> str:
        persona = self.by_id.get(pid)
        if persona is not None and persona.display_id:
            return persona.display_id
        return display_identity(pid, self.registry.get(pid))[2]

    @classmethod
    def from_settings(cls, settings: Settings) -> "PersonaCatalog":
        library = json.loads(Path(settings.persona_library_path).read_text(encoding="utf-8"))
        publish = json.loads(Path(settings.persona_publish_path).read_text(encoding="utf-8"))
        approved = set((publish.get("demo_display") or {}).keys())
        registry = load_display_registry(Path(settings.persona_display_registry_path))
        rows = library.get("personas") if isinstance(library, dict) else library
        if not isinstance(rows, list):
            raise ValueError("persona_library.json has no personas list")
        
        
        personas = []
        for row in rows:
            pid = row.get("id")
            if not isinstance(pid, str):
                continue

            type_group = str(
                row.get("type_group") or row.get("type") or "미분류"
            )

            p_id, no, display_id = display_identity(
                pid, registry.get(pid)
            )

            persona = Persona(
                id=pid,
                type_group=type_group,
                ontology_type=ontology_type_for(type_group),
                sim=bool((row.get("status") or {}).get("sim")),
                demo=pid in approved,
                p_id=p_id,
                no=no,
                display_id=display_id,
                name=str(
                    row.get("name")
                    or row.get("display_name")
                    or pid
                ),
                description=(
                    str(row["description"])
                    if row.get("description") is not None
                    else None
                ),
            )

            personas.append(persona)

        return cls(
            personas=personas,
            approved_ids=approved,
            registry=registry,
        )

    def default_simulation_ids(self) -> list[str]:
        preferred = ["A02", "A04", "A05"]
        chosen = [pid for pid in preferred if pid in self.runnable_ids]
        if len(chosen) < 3:
            chosen = sorted(self.runnable_ids)[:3]
        return chosen

    def resolve_simulation_ids(self, requested: list[str]) -> list[str]:
        ids = requested or self.default_simulation_ids()
        unknown = sorted(set(ids) - set(self.by_id))
        if unknown:
            raise ValueError(f"unknown persona_ids: {unknown}")
        not_approved = sorted(set(ids) - self.approved_ids)
        if not_approved:
            raise ValueError(f"persona_ids not approved for demo execution: {not_approved}")
        if len(ids) > 11:
            raise ValueError("at most 11 personas per simulation")
        return ids

    def resolve_autonomy_ids(self, requested: list[str]) -> list[str]:
        ids = requested
        if not ids:
            raise ValueError("at least one persona is required")
        unknown = sorted(set(ids) - set(self.by_id))
        if unknown:
            raise ValueError(f"unknown persona_ids: {unknown}")
        not_approved = sorted(set(ids) - self.approved_ids)
        if not_approved:
            raise ValueError(f"persona_ids not approved for demo execution: {not_approved}")
        if len(ids) > 11:
            raise ValueError("at most 11 personas per autonomy day")
        return ids
