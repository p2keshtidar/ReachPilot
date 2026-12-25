"""What mappers note about a place in one word, and how people ask for it: 'Terrasse', 'barrierefrei', 'vegan', 'persische Küche'.

A fact on the map proves a wish even if the website says nothing about it, or if there is no website."""

import re

from reachpilot.embed import fold
from reachpilot.food import serves

TAGS = [
    (r"terrass|draussen|aussenplaetz|im freien|outdoor", "outdoor_seating", "Außenplätze", "outdoor seating"),
    (r"biergarten|beer garden", "biergarten", "Biergarten", "beer garden"),
    (r"rollstuhl|barrierefrei|wheelchair", "wheelchair", "barrierefrei", "wheelchair access"),
    (r"vegan", "diet:vegan", "veganes Essen", "vegan food"),
    (r"vegetar", "diet:vegetarian", "vegetarisches Essen", "vegetarian food"),
    (r"halal", "diet:halal", "Essen halal", "halal food"),
    (r"koscher|kosher", "diet:kosher", "Essen koscher", "kosher food"),
    (r"glutenfrei|gluten.free", "diet:gluten_free", "glutenfreies Essen", "gluten-free food"),
    (r"laktosefrei|lactose.free", "diet:lactose_free", "laktosefreies Essen", "lactose-free food"),
    (r"wlan|wifi|internet", "internet_access", "WLAN", "Wi-Fi"),
    (r"karte zahlen|kartenzahlung|card", "payment:cards", "Kartenzahlung", "card payment"),
    (r"mitnehmen|takeaway", "takeaway", "zum Mitnehmen", "takeaway"),
    (r"liefer|deliver", "delivery", "Lieferung", "delivery"),
    (r"reservier|reservation", "reservation", "Reservierung", "reservations"),
    (r"\bhund|\bdogs?\b", "dog", "Hunde erlaubt", "dogs allowed"),
    (r"hochstuhl|kinderstuhl|highchair", "highchair", "Hochstuhl", "high chair"),
    (r"wickel|changing table", "changing_table", "Wickeltisch", "changing table"),
    (r"klimaanlage|klimatisier|air.condition", "air_conditioning", "Klimaanlage", "air conditioning"),
    (r"live.?musik|live music", "live_music", "Livemusik", "live music"),
]
_NO = {"no", "none", "", "limited"}


def on_map(wish: str, raw: dict, i: int = 0) -> str:
    """'Karte: Außenplätze' for the wish 'mit Terrasse', or nothing. i: 0 German, 1 English."""
    low = fold(wish)
    for pattern, tag, german, english in TAGS:
        if re.search(pattern, low) and str(raw.get(tag, "")).lower() not in _NO:
            return (f"Karte: {german}", f"Map: {english}")[i]
    return serves(wish, raw) if raw.get("cuisine") else ""


def in_english(german: str) -> str:
    """'Karte: Außenplätze' -> 'Map: outdoor seating'"""
    return next((f"Map: {e}" for _, _, g, e in TAGS if german == f"Karte: {g}"), german.replace("Karte: ", "Map: ", 1))
