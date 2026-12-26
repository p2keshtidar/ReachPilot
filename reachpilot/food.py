"""What a kitchen serves. The map notes it in English ('persian'), people say it in many ways and with typing errors ('persiches Resturant').

A wish for a kitchen narrows the search itself: whoever asks for a Persian restaurant does not want the forty nearest restaurants of any kind."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cached_property, lru_cache

from reachpilot.embed import fold

# word as in "Persisches Restaurant" | values on the map | other words for it | words in a name that give it away
_TABLE = """
Italienisch | italian italian_pizza pizza pinsa pasta sicilian | italiener trattoria osteria ristorante | trattoria osteria ristorante
Persisch | persian iranian | perser iraner iranisch | persi iran teheran shiraz isfahan
Türkisch | turkish kebab pide lahmacun anatolian döner | tuerke tuerken anatolisch | istanbul ankara anatolien
Griechisch | greek gyros souvlaki | grieche griechen | akropolis hellas kreta athen delphi
Indisch | indian punjabi tandoori | inder | bombay punjab maharadja maharaja ganesha
Chinesisch | chinese cantonese szechuan sichuan dim_sum dimsum hotpot | chinese chinesen | peking shanghai china mandarin
Japanisch | japanese sushi ramen izakaya udon | japaner | tokyo
Thailändisch | thai | thai thailaender | thai bangkok siam
Vietnamesisch | vietnamese pho | vietnamese vietnamesen | hanoi saigon
Koreanisch | korean bibimbap | koreaner | seoul
Asiatisch | asian chinese thai vietnamese japanese korean indonesian malaysian noodle noodles sushi ramen wok | asiate asiaten | asia
Indonesisch | indonesian balinese | balinesisch | bali
Mongolisch | mongolian | mongole | mongol
Nepalesisch | nepalese nepali himalayan | | nepal himalaya
Tibetisch | tibetan | | tibet
Pakistanisch | pakistani | | pakistan
Sri-lankisch | sri_lankan | ceylonesisch tamilisch | ceylon
Afghanisch | afghan | afghane | kabul afghan
Usbekisch | uzbek | | samarkand
Arabisch | arab arabic lebanese syrian iraqi egyptian palestinian yemeni middle_eastern shawarma falafel | araber |
Orientalisch | oriental middle_eastern arab lebanese syrian persian turkish moroccan afghan israeli | | orient
Libanesisch | lebanese | libanese libanesen | beirut libanon
Syrisch | syrian | syrer | damaskus aleppo
Irakisch | iraqi | | bagdad
Ägyptisch | egyptian | aegypter | kairo
Marokkanisch | moroccan | marokkaner | marrakesch marokko
Tunesisch | tunisian | | tunis
Israelisch | israeli | |
Jüdisch | jewish kosher israeli | |
Kurdisch | kurdish | | kurdistan
Äthiopisch | ethiopian eritrean | aethiopier | äthiop addis
Eritreisch | eritrean ethiopian | eritreer | asmara eritrea
Afrikanisch | african ethiopian eritrean west_african nigerian sudanese somali ghanaian senegalese | | afrika
Georgisch | georgian | georgier | tiflis tbilisi georgien
Armenisch | armenian | | armenien
Russisch | russian | russe russen |
Ukrainisch | ukrainian | | ukrain
Polnisch | polish | |
Tschechisch | czech bohemian | boehmisch | boehm
Slowakisch | slovak | |
Ungarisch | hungarian | ungar | budapest puszta
Rumänisch | romanian | |
Bulgarisch | bulgarian | |
Kroatisch | croatian dalmatian balkan | kroate kroaten dalmatinisch | dalmatien adria zagreb
Serbisch | serbian balkan | |
Bosnisch | bosnian balkan | |
Albanisch | albanian balkan | |
Jugoslawisch | yugoslavian balkan croatian serbian bosnian | jugoslawe |
Spanisch | spanish tapas paella basque | spanier | tapas bodega
Portugiesisch | portuguese | portugiese portugiesen | lissabon lisboa
Französisch | french | franzose franzosen | brasserie
Elsässisch | alsatian tarte_flambee flammkuchen | elsaesser | elsass
Belgisch | belgian | |
Niederländisch | dutch | hollaendisch |
Britisch | british english fish_and_chips | englisch |
Irisch | irish | |
Skandinavisch | scandinavian swedish danish norwegian finnish | |
Schwedisch | swedish | |
Dänisch | danish | |
Mexikanisch | mexican tex-mex tacos burrito | mexikaner | mexic taco
Amerikanisch | american diner burger steak_house barbecue | | diner
Südamerikanisch | latin_american brazilian argentinian peruvian colombian venezuelan chilean | lateinamerikanisch |
Argentinisch | argentinian | argentinier | argentin
Brasilianisch | brazilian | brasilianer | brasil rodizio
Peruanisch | peruvian | |
Kubanisch | cuban | kubaner | havanna
Karibisch | caribbean cuban jamaican | |
Hawaiianisch | hawaiian poke | |
Deutsch | german regional local bavarian swabian franconian schnitzel traditional hessian palatine saxon | gutbuergerlich hausmannskost |
Regional | regional local german bavarian swabian franconian hessian | heimisch |
Hessisch | hessian regional | apfelwein aepfelwein | apfelwein
Bayerisch | bavarian | bayrisch |
Schwäbisch | swabian | maultaschen |
Fränkisch | franconian | |
Pfälzisch | palatine palatinate | |
Österreichisch | austrian viennese tyrolean | oesterreicher |
Schweizerisch | swiss fondue raclette | schweizer |
Mediterran | mediterranean italian greek spanish | |
International | international fusion european | |
Pizza | pizza italian_pizza pinsa | pizzen | pizz
Burger | burger | hamburger | burger
Steak | steak_house steak argentinian grill | steaks steakhaus steakhaeuser steakhouse steakhouses | steak
Fisch | fish seafood fish_and_chips | meeresfruechte | fischhaus fischrestaurant fischhalle
Sushi | sushi | | sushi
Ramen | ramen | | ramen
Döner | kebab döner doner | kebab kebap doener | döner kebab kebap
Falafel | falafel | | falafel
Nudel | noodle noodles ramen udon pho | nudeln nudelsuppe | nudel
Suppen | soup | suppe | suppe
Flammkuchen | tarte_flambee flammkuchen | | flammkuchen
Schnitzel | schnitzel escalope german austrian | | schnitzel
Hähnchen | chicken fried_chicken grilled_chicken wings | hendl chicken | hähnchen chicken
Grill | barbecue grill steak_house | bbq barbecue |
Crêpes | crepe crepes | crepe | crepe
Waffel | waffle | waffeln | waffel
Tapas | tapas spanish | | tapas
Fondue | fondue swiss raclette | raclette | fondue
Poke | poke bowl bowls hawaiian | bowl bowls | poke
"""


@dataclass(frozen=True)
class Kitchen:
    word: str
    tags: tuple[str, ...]
    said: tuple[str, ...]
    names: tuple[str, ...]

    @cached_property
    def key(self) -> str:
        return fold(self.word)

    @cached_property
    def describes(self) -> bool:
        """'persisch' is a word that bends: persisches Restaurant, persische Küche. 'Sushi' does not."""
        return self.key != "fisch" and self.key.endswith(("isch", "deutsch", "regional", "mediterran", "international"))


def _read(table: str) -> list[Kitchen]:
    rows = [[x.strip() for x in line.split("|")] for line in table.strip().splitlines()]
    return [Kitchen(r[0], tuple(r[1].lower().split()), tuple(r[2].split()), tuple(r[3].split())) for r in rows]


KITCHENS = _read(_TABLE)
_BENT = re.compile(r"(?:(?<=isch|tsch|onal|rran)|(?<=ich|ish))e[rsnm]?$")
_EATING = re.compile(  # places and words for food: 'persische Küche', 'italienisch essen'
    r"^(?:restaurant|lokal|gaststaett|gasthaus|gasthof|gastro|wirtshaus|wirtschaft|imbiss|cafe|bistro|kneipe|bar$|bars$|lieferdienst|lieferservice|"
    r"bringdienst|kueche|essen|speise|spezialitaet|gericht|buffet|catering|partyservice|abendessen|mittag|dinner|lunch|takeaway|foodtruck|laden|laeden|haus)"
)
_NO = ("kein", "keine", "keinen", "nicht", "ohne", "statt", "ausser")
_GENDER = {"imbiss": "er", "lieferdienst": "er", "lieferservice": "er", "gaststaette": "e", "bar": "e", "kneipe": "e"}
_AMENITY = {"imbiss": "fast_food|restaurant", "cafe": "cafe|restaurant", "bar": "bar|pub|cafe|restaurant", "kneipe": "pub|bar|restaurant"}
_QUICK = {"pizza", "burger", "sushi", "ramen", "doener", "falafel", "nudel", "suppen", "haehnchen", "crepes", "waffel", "poke", "fisch"}


def _alike(word: str, right: str) -> bool:
    return word == right or (len(right) >= 6 and word[:1] == right[:1] and SequenceMatcher(None, word, right).ratio() >= 0.86)


def _is_eating(word: str) -> bool:
    low = fold(word)
    return bool(_EATING.match(low)) or _alike(re.sub(r"s$", "", low), "restaurant")


def _which(word: str) -> Kitchen | None:
    """'persiches' -> Persisch, 'Italiener' -> Italienisch, 'Pizzen' -> Pizza. The best spelling wins."""
    low = fold(word)
    base = _BENT.sub("", low)
    exact = next((k for k in KITCHENS if base == k.key or low in k.said or base in k.said or low.removesuffix("s") == k.key), None)
    exact = exact or next((k for k in KITCHENS if not k.describes for x in (k.key, *k.said) if low.startswith(x) and _is_eating(low[len(x) :])), None)
    if exact or not base.endswith(("isch", "ich", "ish")) or len(base) < 6:
        return exact
    close = [(SequenceMatcher(None, base, k.key).ratio(), k) for k in KITCHENS if k.describes and base[:1] == k.key[:1]]
    best = max(close, key=lambda x: x[0], default=(0.0, None))
    return best[1] if best[0] >= 0.86 else None


def is_food_word(word: str) -> bool:
    """'italienisch' and 'Resturant' are used up once the search knows it is about an Italian restaurant."""
    return any(_which(w) or _is_eating(w) for w in word.split())


def kitchens_in(text: str, freely: bool = True) -> list[Kitchen]:
    """freely: the person wants to eat, so 'italienisch' alone is enough. Otherwise the word has to stand in front of a place:
    'Wir verkaufen Olivenöl an italienische Restaurants'."""
    words = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", text)
    out: list[Kitchen] = []
    for i, word in enumerate(words):
        before, after = [fold(w) for w in words[max(0, i - 2) : i]], words[i + 1] if i + 1 < len(words) else ""
        first, _, rest = word.partition("-")
        joined = bool(rest) and _is_eating(rest)  # "Sushi-Restaurants"
        found = _which(first if joined else word)
        if not found or any(w in _NO for w in before[-1:]):
            continue
        bent = found.describes and _BENT.search(fold(word))
        placed = joined or (_is_eating(after) if found.describes else fold(after).startswith("restaurant"))
        other = bent and after[:1].isupper() and not placed  # "eine türkische Familie sucht ein Restaurant"
        bare = fold(word).startswith("deutsch") and not placed and len(words) > 2  # "die Karte auf Deutsch"
        if (placed or freely) and not other and not bare and found not in out:
            out.append(found)
    return out


_DIETS = {"vegan": "veganes Essen", "vegetar": "vegetarisches Essen", "halal": "Essen halal", "koscher": "koscheres Essen"}
_DIETS |= {"glutenfrei": "glutenfreies Essen", "laktosefrei": "laktosefreies Essen"}


def is_diet(word: str) -> bool:
    return any(fold(word).startswith(stem) for stem in _DIETS)


def diets_in(industries: list[str], text: str) -> list[str]:
    """'Einer von uns isst vegan' is a need, wherever it stands in the sentence. 'vegan oder vegetarisch' is one need."""
    found = [need for stem, need in _DIETS.items() if stem in fold(text)] if any(_place_in(i) for i in industries) else []
    return [" oder ".join(found)] if len(found) > 1 and re.search(r"\boder\b", text) else found


def _place_in(industry: str) -> str:
    """'Restaurant' of 'Persisches Restaurant', empty for a bakery."""
    last = re.split(r"[\s-]+", industry.strip())[-1]
    return last if _is_eating(last) and not re.match(r"kueche|essen|speise|laden|haus$|catering|partyservice", fold(last)) else ""


def kitchen_of(industry: str) -> Kitchen | None:
    """The kitchen a kind of place names itself: 'Persisches Restaurant', 'Sushi-Restaurant'."""
    parts = re.split(r"[\s-]+", industry.strip())
    return _which(" ".join(parts[:-1])) if len(parts) > 1 and _place_in(industry) else None


def called(kitchen: Kitchen, place: str) -> str:
    """'Persisches Restaurant', 'Persischer Imbiss', 'Sushi-Restaurant'."""
    if not kitchen.describes:
        return f"{kitchen.word}-{place}"
    return f"{kitchen.word}{_GENDER.get(fold(place), 'es')} {place}"


def narrowed(industries: list[str], text: str, freely: bool = True) -> list[str]:
    """Restaurant + 'persiches Resturant' = Persisches Restaurant. Kinds that have nothing to do with food stay as they are."""
    if not any(_place_in(i) and not kitchen_of(i) for i in industries):
        return industries
    wanted = kitchens_in(text, freely)[:4]
    if not wanted:
        return industries
    out = []
    for industry in industries:
        place = _place_in(industry)
        out += [industry] if not place or kitchen_of(industry) else [called(k, place) for k in wanted]
    return list(dict.fromkeys(out))


@lru_cache(maxsize=200)
def rules(industry: str) -> tuple[str, ...]:
    """The questions for the map. A name that gives the kitchen away counts too, because every third entry lacks the kind of food."""
    kitchen, place = kitchen_of(industry), fold(_place_in(industry))
    if not kitchen:
        return ()
    kinds = next((v for k, v in _AMENITY.items() if place.startswith(k)), "restaurant|pub|biergarten|cafe|bar")
    if kitchen.key in _QUICK and "fast_food" not in kinds:
        kinds += "|fast_food"
    where = f'["amenity"~"^({kinds})$"]'
    out = [f'{where}["cuisine"~"(^|;) ?({"|".join(kitchen.tags)}) ?(;|$)",i]']
    if kitchen.names:  # only at the start of a word: "Fantasia" is not Asian and "Miranda" not Persian
        out.append(f'{where}["name"~"(^|[^a-zäöüß])({"|".join(kitchen.names)})",i]')
    return tuple(out)


def _values(raw: dict) -> list[str]:
    return [v.strip().lower().replace(" ", "_") for v in re.split(r"[;,]", str(raw.get("cuisine") or "")) if v.strip()]


def on_the_menu(raw: dict, english: bool = False) -> str:
    """'persisch, international' from cuisine=persian;international. Empty if the map does not say it."""
    if english:
        return ", ".join(dict.fromkeys(v.replace("_", " ") for v in _values(raw)[:4]))
    first = {k.key: k for k in KITCHENS} | {k.tags[0]: k for k in reversed(KITCHENS)}
    more = {"coffee_shop": "Kaffee", "ice_cream": "Eis", "cake": "Kuchen", "breakfast": "Frühstück", "sandwich": "Sandwiches", "kebab": "Döner"}
    more |= {"noodle": "Nudeln", "waffle": "Waffeln", "bakery": "Backwaren", "brunch": "Brunch", "tea": "Tee", "salad": "Salate"}
    words = [more.get(v) or (first[v].word if v in first else "") for v in _values(raw)]
    words = list(dict.fromkeys(w for w in words if w))[:4]
    return ", ".join(w.lower() if fold(w).endswith(("isch", "tsch", "onal", "rran")) else w for w in words)


@lru_cache(maxsize=2000)
def _asked(criterion: str) -> tuple[Kitchen, ...]:
    return tuple(kitchens_in(criterion))


def serves(criterion: str, raw: dict) -> str:
    """The proof on the map that a wish such as 'persische Küche' is met, in German. Empty if the map does not say so."""
    kitchens = _asked(criterion)
    values = _values(raw) if kitchens else []
    met = next((k for k in kitchens if any(t in v for t in k.tags for v in values)), None)
    if not met:
        return ""
    menu, word = on_the_menu(raw), met.word.lower() if met.describes else met.word
    return f"Karte: {menu}" if word.lower() in menu.lower() else f"Karte: {', '.join(x for x in (word, menu) if x)}"
