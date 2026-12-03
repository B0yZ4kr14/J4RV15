"""
Plugin — Maps: find a place from what you remember, and the fastest way there.

    "I'm looking for a fabric shop, there was a supermarket two streets away,
     somewhere around X street"                → the most likely place, shown on the map
    "the nearest pharmacy that is open now"     → the closest ones
    "fastest way to the airport" / "walk there" → directions opened, time said when known
    "open the second one" / "take me there"     → follows the last answer
    "remember X street 12 as home"              → "route home" afterwards

How it thinks: the model turns the user's words - any language, any country -
into a search plan (what is looked for, the area it is in, and every landmark
the user remembered with how far it was). The plugin then asks a map service
for the candidates and for each landmark, and ranks the candidates by how well
they fit ALL the clues together (distance to the area, distance to each
landmark). Nothing here knows a shop type, a brand, a street or a language.

Where the places come from, best first:
  1. Google Maps Platform, when the user put their own API key in the ⚙ settings
     (Places + Routes: the best data, travel time with live traffic).
  2. OpenStreetMap (free, no key): Nominatim for addresses, Overpass for places.
     Its coverage differs by country, so when it finds nothing the map is
     opened on a search that carries the user's clues instead.
Whatever answered, the result is shown in Google Maps in the browser - its
directions use the live traffic and the browser's own location.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

_NS = "maps"

PLUGIN = {
    "guarded": True,
    "job": "day",           # core/jobs: how the plugin lists and first steps group it
    "recommend": 6,         # core/recommend: a good first plugin (0-9)
    "level": "basic",
    "label": "Maps",
    "summary": ("Finds a place from whatever you remember about it - a street, a shop next "
                "to it, how far it was - and the fastest way there, in Google Maps."),
    "setup": [
        "Works right away with free OpenStreetMap data.",
        "For the best results (Google's places and live traffic) paste your own Google Maps "
        "Platform API key here, with Places API (New) and Routes API turned on.",
        "Say: \"Find the nearest pharmacy that is open now.\"",
        "Or describe what you remember: a street, a shop next to it, how far it was.",
        "Then: \"Take me there\", \"How long does it take to walk?\", \"Fastest way to the airport.\"",
    ],
    "name": "maps",
    "brief": ("MAPS: find a place from clues the user remembers (street, nearby shop, distance), "
              "nearest places of a kind, directions / fastest route / travel time, open it on the map."),
    "description": (
        "Finds PLACES on a map and the WAY to them. action='find': a place or kind of place, "
        "however the user describes it - a name, a kind ('a pharmacy', 'a fabric shop'), "
        "and any clues they remember ('around X street', 'two streets from a supermarket', "
        "'opposite the park', 'open now'). Put the user's whole request, in their own words, "
        "in `query`; the tool works out the clues itself and returns the best matches (opened "
        "on the map). action='route': directions and travel time to `destination` (from "
        "`origin`, or from where the user is when left empty), `mode` = driving / walking / "
        "transit / bicycling; 'there', 'the second one' or a saved place name work as the "
        "destination. action='open': show `pick` (a number from the last answer) or `query` on "
        "the map. action='save_place': remember `query` (an address) under `name` "
        "('home', 'work', 'mom's') for later routes; action='places' lists them. Use for "
        "'where is', 'find me a ... near', 'nearest', 'how do I get to', 'fastest way', "
        "'how long to drive to'. Not for the weather or a place's local time."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["find", "route", "open", "save_place", "places"]},
            "query": {"type": "STRING",
                      "description": "find/open: the user's request in their own words, with every clue; "
                                     "save_place: the address"},
            "destination": {"type": "STRING", "description": "route: where to (words, 'there', a number, a saved name)"},
            "origin": {"type": "STRING", "description": "route: where from; empty = where the user is now"},
            "mode": {"type": "STRING", "enum": ["driving", "walking", "transit", "bicycling"]},
            "pick": {"type": "INTEGER", "description": "open/route: the number of a place in the last answer"},
            "name": {"type": "STRING", "description": "save_place: the name to keep it under"},
        },
        "required": ["action"],
    },
}

PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "🗺  MAPS",
    "fields": [
        {"key": "google_api_key", "label": "Google Maps API key (optional)", "type": "password",
         "placeholder": "console.cloud.google.com → APIs → Places API (New) + Routes API → Credentials"},
    ],
}

_KEEP_S = 6 * 3600                  # "the second one" refers to an answer this recent
_UA_FALLBACK = "desktop-assistant-maps/1.0"
_lock = threading.Lock()
_geo_last = [0.0]
_geo_cache: dict[str, tuple[float, float, str] | None] = {}


# ── small helpers ───────────────────────────────────────────────────────────

def _outcome():
    from core import outcome
    return outcome


def _settings() -> dict:
    try:
        from memory.config_manager import get_plugin_config
        return get_plugin_config(_NS) or {}
    except Exception:
        return {}


def _google_key() -> str:
    key = str(_settings().get("google_api_key") or "").strip()
    return "" if (not key or any(w in key.upper() for w in ("PUT", "YOUR", "HERE"))) else key


def _lang() -> str:
    try:
        from core import language
        return language.current() or "en"
    except Exception:
        return "en"


def _lang_name(words: str) -> str:
    try:
        from core import language
        code = language.current() or language.reply_language(words)
        return language.name(code) if code else ""
    except Exception:
        return ""


def _ua() -> str:
    """An identifying User-Agent - OpenStreetMap's usage policy asks for one."""
    try:
        from core import cloud
        return cloud.weather_ua()
    except Exception:
        pass
    try:
        from memory.config_manager import get_assistant_name
        name = re.sub(r"[^A-Za-z0-9_-]", "", get_assistant_name() or "")
        return f"{name or 'assistant'}-maps/1.0"
    except Exception:
        return _UA_FALLBACK


_down: dict[str, float] = {}          # host -> until when it is not asked (it did not answer)
_DOWN_S = 600


def _http(url: str, *, data: bytes | None = None, headers: dict | None = None, timeout: float = 15):
    """JSON from a URL. A server that cannot be reached is skipped for ten
    minutes, so one that is down costs one wait, not one per request (a free
    map service stopped answering mid-test, 2026-11-18)."""
    host = urllib.parse.urlparse(url).netloc
    if _down.get(host, 0) > time.time():
        raise ConnectionError(f"{host} is not answering")
    hdrs = {"User-Agent": _ua(), "Accept": "application/json"}
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs)
    try:
        from core import tls
        ctx = tls.context()
    except Exception:
        ctx = None
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # Busy (429) or broken (5xx): not asked again for two minutes - asked
        # again at once, a busy server cost a second long wait (19.7 s for one
        # search, 2026-11-18). A refusal (4xx) is about the request, not the server.
        if e.code == 429 or e.code >= 500:
            _down[host] = time.time() + 120
        raise
    except (urllib.error.URLError, TimeoutError, OSError):
        _down[host] = time.time() + _DOWN_S
        raise


def _metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371000.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _say_m(m: float) -> str:
    return f"{int(round(m / 10.0) * 10)} m" if m < 1000 else f"{m / 1000:.1f} km"


def _fold(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "").casefold())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).split())


# ── state: the last answer and the saved places ─────────────────────────────

def _store() -> Path:
    from core.paths import data
    return data("memory", "maps.json")


def _load() -> dict:
    try:
        return json.loads(_store().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(doc: dict) -> None:
    try:
        path = _store()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:
        print(f"[maps] not kept: {type(e).__name__}")


def _last_places() -> list[dict]:
    doc = _load()
    if time.time() - float(doc.get("t") or 0) > _KEEP_S:
        return []
    return list(doc.get("last") or [])


def _remember_answer(places: list[dict]) -> None:
    doc = _load()
    doc["last"], doc["t"] = places[:5], time.time()
    _save(doc)


def _saved() -> dict[str, str]:
    return dict(_load().get("saved") or {})


def _home_area() -> str:
    """The city the user told the assistant (memory identity.city), else ''."""
    try:
        from memory.memory_manager import load_memory
        city = (load_memory().get("identity") or {}).get("city") or {}
        value = city.get("value") if isinstance(city, dict) else city
        return str(value or "").strip()
    except Exception:
        return ""


# ── the plan: the user's words → what to look for ───────────────────────────

def _plan(query: str) -> dict | None:
    from core import gemini
    lang = _lang_name(query)
    home = _home_area()
    prompt = (
        "You turn a person's request for a PLACE into a map search plan. They may remember only "
        "clues: a street or area, a shop or landmark next to it, how far it was, what is opposite. "
        "Work out every clue.\n"
        f'Request: "{query}"\n'
        + (f"The person lives in or near: {home} (use it only when the request names no area).\n" if home else "")
        + "`words`: 1-4 words such places carry in their NAME, or that a person there types into a "
        "map search, in the LOCAL language of that area, most typical first (a brand or a name when "
        "one was said). `tags`: OpenStreetMap key:value such places carry (amenity:pharmacy, "
        "shop:fabric, shop:supermarket, ...).\n"
        "Return ONLY minified JSON:\n"
        '{"target": {"words": [...], "tags": [...]}, '
        '"area": "the area to search, as typed into a map: street, neighbourhood, district, city, '
        'country - most specific first; empty when none was said", '
        '"area_alternatives": ["the same area spelled as it probably really is, if a name looks '
        'misheard or misspelled"], '
        '"landmarks": [{"words": [...], "tags": [...], "max_m": the largest distance in metres '
        "between the place and this landmark the clue allows ('next to' 60, 'one street away' 150, "
        "'two streets away' 300, 'a few minutes walk' 500), \"clue\": \"the clue in the user's "
        'words"}], '
        '"radius_m": how far from the area centre to look (a street 400, a neighbourhood 1200, '
        'a district 3000, a city 15000), '
        '"near_user": true when they mean near themselves ("nearest", "around here") and named no area, '
        '"open_now": true when they want it open now, '
        '"map_search": "the whole request as ONE line a person would type into a map search, in the '
        'local language, the landmark included as a near-clue"}\n'
        "EVERY clue about something else nearby (a shop, a building, a park, a stop, a brand next "
        "to it or some streets away) MUST be one landmark - leaving one out loses the clue that "
        "finds the place. The area itself (the street or district it is on) is never a landmark. "
        + (f"The person speaks {lang}; `words` are in the local language of the AREA." if lang else ""))
    plan = None
    for _ in range(2):                                 # a reply that does not parse is asked again
        plan = gemini.as_json(prompt, tier=gemini.SMART, default=None)
        if isinstance(plan, dict) and isinstance(plan.get("target"), (dict, str)) and plan["target"]:
            break
        plan = None
    if not plan:
        return None

    def place(d) -> dict:
        """One place of the plan, in the shapes small models also write:
        {"words": [...]} / {"PLACE": {...}} / {"PLACE": "X"} / "X"."""
        if isinstance(d, str):
            d = {"words": [d]}
        d = d if isinstance(d, dict) else {}
        if not d.get("words") and not d.get("tags"):
            inner = next((v for v in d.values() if isinstance(v, (dict, str)) and v), None)
            if isinstance(inner, dict):
                d = {**d, **inner}
            elif inner and inner is not d.get("clue"):
                d = {**d, "words": [inner]}
        if isinstance(d.get("words"), str):
            d["words"] = [d["words"]]
        words = [" ".join(str(w).split())[:60] for w in (d.get("words") or []) if str(w).strip()][:4]
        tags = [str(t).strip() for t in (d.get("tags") or [])
                if re.fullmatch(r"[a-z][a-z0-9_:]{0,40}:[\w-]{1,40}", str(t).strip())][:4]
        return {**d, "words": words, "tags": tags}
    plan["target"] = place(plan["target"])
    plan["landmarks"] = [place(lm) for lm in (plan.get("landmarks") or []) if isinstance(lm, dict)
                         and (lm.get("words") or lm.get("tags"))][:3]
    return plan if plan["target"]["words"] or plan["target"]["tags"] else None


# ── providers ───────────────────────────────────────────────────────────────

def _place(name, address, lat, lng, url="", kind="", rating=None, source="") -> dict:
    return {"name": str(name or "")[:120], "address": str(address or "")[:200],
            "lat": round(float(lat), 6), "lng": round(float(lng), 6),
            "url": str(url or ""), "kind": str(kind or "")[:60],
            "rating": rating, "source": source}


class Google:
    """Places API (New) and Routes API with the user's own key."""
    PLACES = "https://places.googleapis.com/v1/places:searchText"
    ROUTES = "https://routes.googleapis.com/directions/v2:computeRoutes"

    def __init__(self, key: str):
        self.key = key

    def search(self, text: str, center: tuple[float, float] | None = None, radius: float = 2000,
               open_now: bool = False, limit: int = 20) -> list[dict]:
        body: dict = {"textQuery": text, "languageCode": _lang(), "pageSize": max(1, min(limit, 20))}
        if center:
            body["locationBias"] = {"circle": {"center": {"latitude": center[0], "longitude": center[1]},
                                               "radius": float(max(50, min(radius, 50000)))}}
        if open_now:
            body["openNow"] = True
        doc = _http(self.PLACES, data=json.dumps(body).encode(), headers={
            "Content-Type": "application/json", "X-Goog-Api-Key": self.key,
            "X-Goog-FieldMask": ("places.displayName,places.formattedAddress,places.location,"
                                 "places.googleMapsUri,places.primaryTypeDisplayName,places.rating")})
        out = []
        for p in doc.get("places") or []:
            loc = p.get("location") or {}
            if "latitude" not in loc:
                continue
            out.append(_place((p.get("displayName") or {}).get("text"), p.get("formattedAddress"),
                              loc["latitude"], loc["longitude"], p.get("googleMapsUri"),
                              (p.get("primaryTypeDisplayName") or {}).get("text"), p.get("rating"),
                              "google"))
        return out

    def geocode(self, text: str) -> tuple[float, float, str] | None:
        hits = self.search(text, limit=1)
        return (hits[0]["lat"], hits[0]["lng"], hits[0]["address"] or hits[0]["name"]) if hits else None

    def route(self, origin: str, destination: str, mode: str) -> dict | None:
        travel = {"driving": "DRIVE", "walking": "WALK", "transit": "TRANSIT",
                  "bicycling": "BICYCLE"}.get(mode, "DRIVE")
        body: dict = {"origin": {"address": origin}, "destination": {"address": destination},
                      "travelMode": travel, "languageCode": _lang(), "computeAlternativeRoutes": True}
        if travel == "DRIVE":
            body["routingPreference"] = "TRAFFIC_AWARE"
        doc = _http(self.ROUTES, data=json.dumps(body).encode(), headers={
            "Content-Type": "application/json", "X-Goog-Api-Key": self.key,
            "X-Goog-FieldMask": "routes.duration,routes.staticDuration,routes.distanceMeters,routes.description"})
        routes = doc.get("routes") or []
        if not routes:
            return None

        def secs(v) -> int:
            try:
                return int(float(str(v or "0").rstrip("s")))
            except ValueError:
                return 0
        best = min(routes, key=lambda r: secs(r.get("duration")))
        return {"seconds": secs(best.get("duration")), "usual_seconds": secs(best.get("staticDuration")),
                "metres": int(best.get("distanceMeters") or 0), "via": str(best.get("description") or ""),
                "alternatives": len(routes) - 1}


class OSM:
    """OpenStreetMap, free and keyless. Photon (komoot's search over OSM: fast,
    forgives spelling, finds places by the words in their names) first;
    Nominatim for an address Photon does not know (at most one a second,
    cached); Overpass (places by their tags) only when the words found nothing
    - the public Overpass servers are often too busy to answer in time."""
    PHOTON = "https://photon.komoot.io/api/"
    OVERPASS = "https://overpass-api.de/api/interpreter"

    @staticmethod
    def _nominatim_base() -> str:
        try:
            from core import cloud
            return cloud.geocoder_base()      # the relay may name another (Nominatim's policy)
        except Exception:
            return "https://nominatim.openstreetmap.org"

    @staticmethod
    def _bbox(center: tuple[float, float], metres: float) -> str:
        lat, lng = center
        dlat = metres / 111320.0
        dlng = metres / (111320.0 * max(0.05, math.cos(math.radians(lat))))
        return f"{lng - dlng:.6f},{lat - dlat:.6f},{lng + dlng:.6f},{lat + dlat:.6f}"

    @staticmethod
    def _from_photon(f: dict) -> dict | None:
        pr, geo = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or []
        if len(geo) != 2:
            return None
        addr = ", ".join(x for x in (" ".join(y for y in (pr.get("street"), pr.get("housenumber")) if y),
                                      pr.get("district") or pr.get("locality"), pr.get("city")) if x)
        return _place(pr.get("name") or pr.get("osm_value"), addr, geo[1], geo[0], "",
                      pr.get("osm_value"), None, "osm")

    def _photon(self, params: dict) -> list[dict]:
        # Photon names places in a few languages only; "default" is the local name.
        params = {**params, "lang": _lang() if _lang() in ("en", "de", "fr", "it") else "default"}
        url = self.PHOTON + "?" + urllib.parse.urlencode(params, doseq=True)
        try:
            doc = _http(url, timeout=12)
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise
            time.sleep(1.0)                  # busy: once more, a moment later
            _down.pop(urllib.parse.urlparse(url).netloc, None)
            doc = _http(url, timeout=12)
        return [p for p in (self._from_photon(f) for f in doc.get("features") or []) if p]

    @staticmethod
    def _alike(a: str, b: str) -> float:
        import difflib
        return difflib.SequenceMatcher(None, _fold(a), _fold(b)).ratio()

    def _named(self, hits: list[dict], want: str) -> dict | None:
        """The hit whose own name is the place asked for - a search for "X
        street, Y district" otherwise answers with Y's centre (measured)."""
        best = max(hits, key=lambda h: self._alike(h["name"], want), default=None)
        return best if best and self._alike(best["name"], want) >= 0.72 else None

    def geocode(self, text: str) -> tuple[float, float, str] | None:
        key = _fold(text)
        if key in _geo_cache:
            return _geo_cache[key]
        got = None
        parts = [p.strip() for p in text.split(",") if p.strip()]
        try:
            hits = self._photon({"q": text, "limit": 6})
            hit = self._named(hits, parts[0]) if len(parts) > 1 else (hits[0] if hits else None)
            if not hit and len(parts) > 1:
                # Look for the first part (the street) inside the rest (the district).
                wider = self.geocode(", ".join(parts[1:]))
                if wider:
                    hit = self._named(self._photon({"q": parts[0], "limit": 6,
                                                    "bbox": self._bbox(wider[:2], 6000)}), parts[0])
            if hit:
                got = (hit["lat"], hit["lng"], ", ".join(x for x in (hit["name"], hit["address"]) if x))
        except Exception as e:
            print(f"[maps] photon: {type(e).__name__}")
        if not got:
            hits = self._nominatim({"q": text, "limit": 1})
            got = (hits[0]["lat"], hits[0]["lng"], hits[0]["address"]) if hits else None
        _geo_cache[key] = got
        return got

    def _nominatim(self, params: dict) -> list[dict]:
        """Nominatim search, at most one request a second (its usage policy)."""
        with _lock:
            wait = 1.1 - (time.time() - _geo_last[0])
            if wait > 0:
                time.sleep(wait)
            _geo_last[0] = time.time()
        url = f"{self._nominatim_base()}/search?" + urllib.parse.urlencode(
            {**params, "format": "jsonv2", "addressdetails": 1, "accept-language": _lang()})
        out = []
        for h in _http(url, timeout=12) or []:
            a = h.get("address") or {}
            street = " ".join(x for x in (a.get("road") or a.get("pedestrian"), a.get("house_number")) if x)
            town = a.get("city") or a.get("town") or a.get("village") or ""
            addr = ", ".join(x for x in (street, a.get("suburb") or a.get("city_district"), town) if x)
            try:
                out.append(_place(h.get("name") or h.get("type"), addr or h.get("display_name", ""),
                                  float(h["lat"]), float(h["lon"]), "", h.get("type"), None, "osm"))
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def search(self, spec: dict, center: tuple[float, float], radius: float) -> list[dict]:
        box = self._bbox(center, max(100.0, min(radius, 30000.0)))
        out: dict[tuple, dict] = {}
        photon_failed = False
        for word in spec.get("words") or []:
            for params in ({"q": word, "bbox": box, "limit": 25},
                           {"q": word, "bbox": box, "limit": 25, "osm_tag": spec.get("tags")}
                           if spec.get("tags") else None):
                if not params:
                    continue
                try:
                    for p in self._photon(params):
                        out.setdefault((round(p["lat"], 5), round(p["lng"], 5)), p)
                except Exception as e:
                    print(f"[maps] photon: {type(e).__name__}")
                    photon_failed = True
        if photon_failed:
            # The same words through Nominatim, limited to the area (slower: one a second).
            for word in (spec.get("words") or [])[:2]:
                try:
                    for p in self._nominatim({"q": word, "viewbox": box, "bounded": 1, "limit": 30}):
                        out.setdefault((round(p["lat"], 5), round(p["lng"], 5)), p)
                except Exception as e:
                    print(f"[maps] nominatim: {type(e).__name__}")
        # Photon forgives spelling, so a word search also brings near-misses (a
        # gift shop for "farmacia", measured): keep what is of the asked kind or
        # carries one of the words in its name.
        kinds = {_fold(t.rpartition(":")[2]) for t in spec.get("tags") or []}
        words = [_fold(w) for w in spec.get("words") or [] if w]
        fits = [p for p in out.values()
                if _fold(p["kind"]) in kinds or any(w in _fold(p["name"]) for w in words)]
        if not fits and spec.get("tags"):
            fits = self._overpass(spec["tags"], center, radius)
        return fits

    def _overpass(self, tags: list, center: tuple[float, float], radius: float) -> list[dict]:
        r = int(max(50, min(radius, 20000)))
        lat, lng = center
        parts = []
        for tag in tags:
            k, _, v = str(tag).rpartition(":")
            if re.fullmatch(r"[a-z][a-z0-9_:]{0,40}", k) and re.fullmatch(r"[\w-]{1,40}", v):
                parts.append(f'nwr(around:{r},{lat},{lng})["{k}"="{v}"];')
        if not parts:
            return []
        q = f"[out:json][timeout:5];({''.join(parts)});out center tags 80;"
        try:
            doc = _http(self.OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(), timeout=6)
        except Exception as e:
            print(f"[maps] overpass: {type(e).__name__}")
            return []
        out = []
        for e in doc.get("elements") or []:
            c = e.get("center") or e
            if "lat" not in c:
                continue
            t = e.get("tags") or {}
            addr = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber"),
                                         t.get("addr:suburb") or t.get("addr:district")) if x)
            kind = next((t[k.rpartition(":")[0]] for k in tags if t.get(k.rpartition(":")[0])), "")
            out.append(_place(t.get("name") or t.get("brand") or kind, addr, c["lat"], c["lon"],
                              "", kind, None, "osm"))
        return out


# ── finding ────────────────────────────────────────────────────────────────

def _geocode_area(prov, plan: dict) -> tuple[tuple[float, float] | None, str, float]:
    """The area's centre, the name it was found under and the radius to use.
    A street that cannot be found falls back to the wider area around it (the
    radius grows with it), so a misremembered street still finds the district."""
    radius = float(plan.get("radius_m") or 1500)
    tried = []
    for text in [plan.get("area")] + list(plan.get("area_alternatives") or []):
        text = " ".join(str(text or "").split())
        if not text or text in tried:
            continue
        tried.append(text)
        got = prov.geocode(text)
        if got:
            return (got[0], got[1]), got[2] or text, radius
    for text in tried[:1]:
        parts = [p.strip() for p in text.split(",") if p.strip()]
        while len(parts) > 1:
            parts = parts[1:]
            radius = max(radius * 2.5, 1500)
            got = prov.geocode(", ".join(parts))
            if got:
                return (got[0], got[1]), got[2] or ", ".join(parts), radius
    return None, "", radius


def _rank(cands: list[dict], center: tuple[float, float] | None, radius: float,
          landmarks: list[tuple[dict, list[dict]]]) -> list[dict]:
    for c in cands:
        here = (c["lat"], c["lng"])
        score, why = 0.0, []
        if center:
            d = _metres(here, center)
            c["from_area_m"] = d
            score += d / max(radius, 1.0)
        for lm, spots in landmarks:
            if not spots:
                continue                     # nothing to measure against: the clue cannot help
            near = min(spots, key=lambda s: _metres(here, (s["lat"], s["lng"])))
            d = _metres(here, (near["lat"], near["lng"]))
            want = float(lm.get("max_m") or 300)
            score += 2.0 * max(0.0, d - want) / want
            why.append(f"{_say_m(d)} from {near['name'] or (lm['words'] or [''])[0]}")
        c["score"], c["why"] = score, "; ".join(why)
    return sorted(cands, key=lambda c: c["score"])


def _maps_url(p: dict) -> str:
    """Google's own link when Google found it; else the place's name and
    address (the map opens on its card, as a person searching would see it),
    or its coordinates when it has no name."""
    if p.get("url"):
        return p["url"]
    has_name = p.get("name") and p.get("name") != p.get("kind")
    q = f"{p['name']}, {p['address']}" if has_name and p.get("address") else f"{p['lat']},{p['lng']}"
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(q)


def _search_url(text: str) -> str:
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(text)


def _open(url: str) -> bool:
    try:
        return bool(webbrowser.open(url, new=2))
    except Exception:
        return False


def _panel(player, title: str, places: list[dict], note: str = "") -> None:
    if not player:
        return
    lines = []
    for i, p in enumerate(places[:5], 1):
        extra = f" — {p['why']}" if p.get("why") else ""
        lines.append(f"{i}. {p['name']}\n   {p['address']}{extra}")
    if any(p.get("source") == "osm" for p in places):
        lines.append("\nPlaces © OpenStreetMap contributors (ODbL)")
    if note:
        lines.append(note)
    try:
        player.show_content(title, "\n".join(lines))
    except Exception:
        pass


def _find(query: str, player) -> str:
    out = _outcome()
    query = " ".join(str(query or "").split())
    if not query:
        return out.failed("maps", "say what place to find")
    plan = _plan(query)
    if not plan:
        _open(_search_url(query))
        return out.unverified("maps", "the request could not be worked out; the map was opened "
                              "on a search for the words as said", opened="Google Maps")
    target = plan["target"]
    landmarks_plan = plan["landmarks"]
    key = _google_key()
    prov = Google(key) if key else OSM()
    what = (target["words"] or [query])[0]
    # What the map's own search is given when this plugin cannot answer: the
    # place, the landmark it is near and the area - Google's search reads "near".
    fallback_text = " ".join(str(plan.get("map_search") or "").split()) or \
        " ".join(x for x in (what, str(plan.get("area") or "")) if x.strip())

    try:
        center, area_name, radius = _geocode_area(prov, plan) if plan.get("area") else (None, "", 0.0)
    except Exception as e:
        print(f"[maps] area: {type(e).__name__}: {e}")
        center, area_name, radius = None, "", 0.0
    if not center and not plan.get("area"):
        home = _home_area()
        if home and not plan.get("near_user"):
            try:
                got = prov.geocode(home)
            except Exception:
                got = None
            if got:
                center, area_name, radius = (got[0], got[1]), got[2], max(radius, 15000.0)
    if not center and (not key or not plan.get("area")):
        # Nothing to search around: the map's own search knows where the
        # browser is ("nearest pharmacy").
        _open(_search_url(fallback_text or query))
        return out.done("maps", opened="Google Maps", searched=fallback_text or query,
                        note="no area was said, so the map searches around the user's own location")

    try:
        search_r = radius + max([float(lm.get("max_m") or 0) for lm in landmarks_plan] or [0])
        if key:
            text = what if center or not plan.get("area") else f"{what} {plan['area']}"
            cands = prov.search(text, center, search_r or 5000, bool(plan.get("open_now")))
        else:
            cands = prov.search(target, center, search_r)
        if center and radius:
            cands = [c for c in cands if _metres((c["lat"], c["lng"]), center) <= search_r * 1.5] or cands
        lms = []
        for lm in (landmarks_plan if cands else []):      # nothing found: no landmark to measure
            spot_center = center or ((cands[0]["lat"], cands[0]["lng"]) if cands else None)
            if not spot_center:
                lms.append((lm, []))
                continue
            span = search_r + float(lm.get("max_m") or 300)
            if key:
                spots = prov.search((lm["words"] or [""])[0], spot_center, span) if lm["words"] else []
            else:
                spots = prov.search(lm, spot_center, span)
            lms.append((lm, spots))
    except Exception as e:
        print(f"[maps] search: {type(e).__name__}: {e}")
        _open(_search_url(fallback_text or query))
        return out.unverified("maps", f"the map service did not answer ({type(e).__name__}); the map "
                              "was opened on a search for it instead", opened="Google Maps",
                              searched=fallback_text)

    if not cands:
        _open(_search_url(fallback_text or query))
        return out.unverified("maps", "no such place is in the map data around there; the map was "
                              "opened on a search for it", searched=fallback_text, area=area_name,
                              opened="Google Maps")

    ranked = _rank(cands, center, radius or 1500.0, lms)[:5]
    _remember_answer(ranked)
    best = ranked[0]
    _open(_maps_url(best))
    _panel(player, what[:48], ranked)
    missing = [lm.get("clue") or lm["words"][0] for lm, spots in lms if not spots]
    fits = [f"{_say_m(best['from_area_m'])} from {area_name.split(',')[0]}"
            if best.get("from_area_m") is not None and area_name else "", best.get("why") or ""]
    facts = {"best": f"{best['name']}, {best['address']}".strip(", "),
             "fits": "; ".join(f for f in fits if f),
             "others": "; ".join(f"{i}: {p['name']}" for i, p in enumerate(ranked[1:4], 2)),
             "opened": "Google Maps"}
    if missing:
        facts["not_checked"] = ("these clues could not be checked, the map data has no "
                                f"such landmark there: {', '.join(missing)}")
    return out.done("maps", **{k: v for k, v in facts.items() if v})


# ── routes ─────────────────────────────────────────────────────────────────

def _resolve(where: str, pick) -> tuple[str, dict | None]:
    """A destination as an address and the place it came from: a number from
    the last answer, 'there' (the last answer's first), a saved name, or the
    words themselves."""
    last = _last_places()
    try:
        n = int(pick) if pick not in (None, "") else 0
    except (TypeError, ValueError):
        n = 0
    if n:
        if not 1 <= n <= len(last):
            return "", None                  # "the second one" with no such answer
        p = last[n - 1]
        return f"{p['lat']},{p['lng']}", p
    words = " ".join(str(where or "").split())
    m = re.fullmatch(r"\D*(\d{1,2})\D*", words)
    if m and len(words) <= 20:
        if not (last and 1 <= int(m.group(1)) <= len(last)):
            return "", None                  # "the second one" with no such answer
        p = last[int(m.group(1)) - 1]
        return f"{p['lat']},{p['lng']}", p
    saved = _saved()
    for name, addr in saved.items():
        if words and _fold(name) == _fold(words):
            return addr, None
    for name, addr in saved.items():
        if words and _fold(name) in _fold(words).split():
            return addr, None
    if (not words or len(words) <= 12) and last:
        return f"{last[0]['lat']},{last[0]['lng']}", last[0]      # "there", "take me there"
    return words, None


def _route(p: dict, player) -> str:
    out = _outcome()
    mode = str(p.get("mode") or "driving").lower()
    if mode not in ("driving", "walking", "transit", "bicycling"):
        mode = "driving"
    dest, place = _resolve(p.get("destination") or p.get("query") or "", p.get("pick"))
    if not dest:
        last = _last_places()
        return out.failed("maps", f"the last answer has {len(last)} place(s); say which, or where to"
                          if p.get("pick") or last else "say where to")
    origin, _ = _resolve(p.get("origin") or "", None) if p.get("origin") else ("", None)
    params = {"api": "1", "destination": dest, "travelmode": mode}
    if origin:
        params["origin"] = origin
    url = "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(params)
    _open(url)
    name = (place or {}).get("name") or dest
    key = _google_key()
    if key and origin:
        try:
            r = Google(key).route(origin, dest, mode)
        except Exception as e:
            print(f"[maps] route: {type(e).__name__}: {e}")
            r = None
        if r and r["seconds"]:
            late = r["seconds"] - r["usual_seconds"] if r["usual_seconds"] else 0
            facts = {"to": name, "takes": f"{round(r['seconds'] / 60)} min", "distance": _say_m(r["metres"]),
                     "via": r["via"], "opened": "Google Maps directions"}
            if late >= 300:
                facts["traffic"] = f"{round(late / 60)} min slower than usual"
            return out.done("maps", **{k: v for k, v in facts.items() if v})
    return out.done("maps", to=name, mode=mode, opened="Google Maps directions",
                    note=("the fastest way with live traffic is shown there"
                          + ("" if origin else ", from where the user is now")))


# ── the tool ───────────────────────────────────────────────────────────────

def run(parameters: dict, player=None, session_memory=None) -> str:
    out = _outcome()
    p = parameters or {}
    action = str(p.get("action") or "find").strip().lower()
    try:
        if action == "find":
            return _find(p.get("query") or p.get("destination") or "", player)
        if action == "route":
            return _route(p, player)
        if action == "open":
            where, place = _resolve(p.get("query") or "", p.get("pick"))
            if not where:
                return out.failed("maps", "say what to show")
            _open(_maps_url(place) if place else _search_url(where))
            return out.done("maps", shown=(place or {}).get("name") or where, opened="Google Maps")
        if action == "save_place":
            name = " ".join(str(p.get("name") or "").split())[:40]
            addr = " ".join(str(p.get("query") or p.get("destination") or "").split())[:200]
            if not name or not addr:
                return out.failed("maps", "a place needs a name and an address")
            if _fold(addr) in ("there", "here") or len(addr) <= 3:
                last = _last_places()
                if last:
                    addr = f"{last[0]['lat']},{last[0]['lng']}"
            doc = _load()
            saved = dict(doc.get("saved") or {})
            saved[name] = addr
            doc["saved"] = saved
            _save(doc)
            return out.done("maps", saved=name, address=addr)
        if action == "places":
            saved = _saved()
            return out.done("maps", saved_places="; ".join(f"{k}: {v}" for k, v in saved.items()) or "none yet")
        return out.failed("maps", f"there is no action {action!r}")
    except Exception as e:                                          # noqa: BLE001
        print(f"[maps] {action}: {type(e).__name__}: {e}")
        return out.failed("maps", f"{type(e).__name__}: {e}")
