from __future__ import annotations

from .models import Product

PRODUCTS: tuple[Product, ...] = (
    Product(
        id="SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
        label="Grand Hyvää · 1박",
        building="GRAND",
        price_krw=549_000,
        source="HILLINK santa_2026.py",
        runnable=True,
        includes=("ROOM_NIGHT", "BREAKFAST", "SANTA_ADMISSION", "PHOTO_ONCE", "GIFT_ONCE"),
    ),
    Product(
        id="SANTA_PKG_2026_GRAND_JOULUA",
        label="Grand Joulua · 1박",
        building="GRAND",
        price_krw=829_000,
        source="HILLINK santa_2026.py",
        runnable=True,
        includes=("ROOM_NIGHT", "BREAKFAST", "SANTA_ADMISSION", "PHOTO_ONCE", "GIFT_ONCE", "CLUB_LOUNGE", "TEA_TIME"),
    ),
    Product(
        id="SANTA_PKG_2026_VISTA_DELUXE",
        label="Vista Christmas Wishes Deluxe · 1박",
        building="VISTA",
        price_krw=597_000,
        source="HILLINK santa_2026.py",
        runnable=True,
        includes=("ROOM_NIGHT", "BREAKFAST", "SANTA_ADMISSION", "PHOTO_ONCE", "GIFT_ONCE"),
    ),
    Product(
        id="SANTA_PKG_2026_VISTA_SIGNATURE",
        label="Vista Christmas Wishes Signature · 1박",
        building="VISTA",
        price_krw=757_000,
        source="HILLINK santa_2026.py",
        runnable=True,
        includes=("ROOM_NIGHT", "BREAKFAST", "SANTA_ADMISSION", "PHOTO_ONCE", "GIFT_ONCE", "CLUB_LOUNGE", "VISTA_SAUNA"),
    ),
    Product(
        id="DOUGLAS_SOLO_CHRISTMAS_2026",
        label="Douglas Solo Christmas · 1박",
        building="DOUGLAS",
        price_krw=730_000,
        source="operator-provided 2026-12-04",
        runnable=True,
        includes=("ROOM_NIGHT", "DOUGLAS_LIGHT_BREAKFAST", "DOUGLAS_HOUR", "WELCOME_GIFT"),
    ),
    Product(
        id="BRIEF_GRAND_SANTA_NIGHT_VILLAGE",
        label="Grand Santa Night Village · 1박 (brief reference)",
        building="GRAND",
        price_krw=457_000,
        source="christmas-response-brief-v0.1.md",
        runnable=False,
    ),
    Product(
        id="BRIEF_VISTA_SANTA_NIGHT_VILLAGE",
        label="Vista Santa Night Village · 1박 (brief reference)",
        building="VISTA",
        price_krw=517_000,
        source="christmas-response-brief-v0.1.md",
        runnable=False,
    ),
    Product(
        id="BRIEF_DOUGLAS_SANTA_NIGHT_VILLAGE",
        label="Douglas Santa Night Village · 1박 (brief reference)",
        building="DOUGLAS",
        price_krw=529_000,
        source="christmas-response-brief-v0.1.md",
        runnable=False,
    ),
)

PRODUCT_BY_ID = {p.id: p for p in PRODUCTS}
RUNNABLE_PRODUCT_IDS = {p.id for p in PRODUCTS if p.runnable}

_ELIGIBILITY = {
    "가족": ("SANTA_PKG_2026_GRAND_HYVAA_JOULUA", "SANTA_PKG_2026_VISTA_DELUXE"),
    "커플": ("SANTA_PKG_2026_GRAND_JOULUA", "SANTA_PKG_2026_VISTA_SIGNATURE"),
    "혼자": ("DOUGLAS_SOLO_CHRISTMAS_2026",),
    "친구": ("SANTA_PKG_2026_GRAND_HYVAA_JOULUA", "SANTA_PKG_2026_VISTA_DELUXE"),
    "업무": ("SANTA_PKG_2026_GRAND_JOULUA",),
    "미식": ("SANTA_PKG_2026_GRAND_JOULUA",),
    "웰니스": ("SANTA_PKG_2026_VISTA_SIGNATURE",),
    "스포츠": ("SANTA_PKG_2026_GRAND_JOULUA",),
    "행사": ("SANTA_PKG_2026_GRAND_HYVAA_JOULUA",),
    "혜택": ("SANTA_PKG_2026_VISTA_DELUXE",),
    "개발": tuple(sorted(RUNNABLE_PRODUCT_IDS)),
}


def eligible_product_ids(type_group: str) -> tuple[str, ...]:
    for prefix, ids in _ELIGIBILITY.items():
        if type_group.startswith(prefix):
            return ids
    return ()


def get_runnable_product(package_id: str) -> Product:
    product = PRODUCT_BY_ID.get(package_id)
    if product is None:
        raise ValueError(f"unknown package_id: {package_id}")
    if not product.runnable:
        raise ValueError(f"package_id is a reference product, not runnable in HILLINK: {package_id}")
    return product
