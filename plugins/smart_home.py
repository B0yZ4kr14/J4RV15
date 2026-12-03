"""
Plugin — Smart home: every smart device the user has, by voice.

    "turn off everything in the living room"     "set the AC to 23"
    "close the bedroom curtains halfway"          "start the vacuum"
    "is the front door locked?"                   "what's the temperature in the kids' room?"
    "plug for the heater off" / "dim the kitchen lights to 30%"

Two ways in, both optional, both read at run time:
  • Home Assistant (a URL and a long-lived token): everything Home Assistant
    already controls - thousands of brands and protocols (Zigbee, Matter,
    Wi-Fi, Bluetooth, IR) - with its rooms and its services.
  • Tuya / Smart Life cloud: every device of the user's Tuya project (lights,
    plugs, air conditioners, curtains, vacuums, sensors...). The keys of the
    Smart light plugin are used when these are left empty.

Nothing here names a device, a brand, a room or a language. What exists is
read from the user's own system each time (cached for a few minutes), and what
each device CAN do is read from the system too (Home Assistant's services and
their fields, Tuya's function list with ranges). The model maps the request -
in any language - onto those, and every command is checked against them before
it is sent; the state is read back afterwards to say what is really true.

Locks, alarms and doors that open the home are never changed without the user
confirming on screen (core/confirm), whatever the request said.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

_NS = "smart_home"
_LIGHT_NS = "home_assistant"            # the Smart light plugin's Tuya keys, used when ours are empty
_REGIONS = ("eu", "us", "eu-w", "us-e", "in", "sg", "cn")
_CACHE_S = 300

PLUGIN = {
    "guarded": True,
    "job": "control",       # core/jobs: how the plugin lists and first steps group it
    "recommend": 5,
    "level": "advanced",
    "label": "Smart home",
    "summary": ("All your smart devices by voice - lights, plugs, air conditioner, curtains, "
                "vacuum, locks, sensors - through Home Assistant or your Tuya / Smart Life account."),
    "setup": [
        "Home Assistant: paste its address (e.g. http://homeassistant.local:8123) and a long-lived "
        "access token (Home Assistant → your profile → Security → Long-lived access tokens).",
        "Tuya / Smart Life: the same Access ID, Secret and data centre as the Smart light plugin "
        "(leave empty to use those), and the ID of any one of your devices.",
        "Press CONNECT & TEST, then say: \"What devices do I have?\", \"Turn off everything in "
        "the living room\", \"Set the AC to 23\".",
    ],
    "name": "smart_home",
    "brief": ("ALL the user's SMART HOME DEVICES (Home Assistant / Tuya): lights, plugs, AC, "
              "heating, curtains, vacuum, locks, sensors - control them, read their state, list them."),
    "description": (
        "Controls and reads ALL the user's SMART HOME DEVICES - lights, plugs and switches, air "
        "conditioners and heating, fans, curtains and blinds, vacuums, TVs and speakers, locks, "
        "alarms, sensors (temperature, humidity, doors, motion) - through their Home Assistant or "
        "their Tuya / Smart Life account. action='control': do what the user asked; put their "
        "whole request in their own words in `request` (devices, rooms, 'everything', values). "
        "action='status': read the state ('is the door locked', 'temperature in the bedroom', "
        "'what is on'), the question in `request`. action='list': which devices and rooms there "
        "are. Several devices and rooms in one request are fine. Locks, alarms and doors are "
        "confirmed by the user on screen first."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["control", "status", "list"]},
            "request": {"type": "STRING", "description": "the user's request in their own words"},
        },
        "required": ["action"],
    },
}

PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "🏠  SMART HOME",
    "fields": [
        {"key": "ha_url", "label": "Home Assistant address", "type": "text",
         "placeholder": "http://homeassistant.local:8123"},
        {"key": "ha_token", "label": "Home Assistant long-lived token", "type": "password",
         "placeholder": "Profile → Security → Long-lived access tokens → Create"},
        {"key": "tuya_api_key", "label": "Tuya Access ID (empty = Smart light's)", "type": "password",
         "placeholder": "iot.tuya.com → Cloud → your project → Access ID"},
        {"key": "tuya_api_secret", "label": "Tuya Access Secret (empty = Smart light's)", "type": "password",
         "placeholder": "iot.tuya.com → Cloud → your project → Access Secret"},
        {"key": "tuya_region", "label": "Tuya data centre", "type": "choice",
         "options": list(_REGIONS), "default": "eu"},
        {"key": "tuya_device_id", "label": "Any one Tuya device ID (empty = Smart light's)", "type": "text",
         "placeholder": "iot.tuya.com → Devices → any device → Device ID"},
    ],
    "action": {"label": "CONNECT & TEST", "run": lambda values: _test(values or {})},
}

_lock = threading.Lock()
_cache: dict = {"t": 0.0, "devices": [], "errors": []}


def _outcome():
    from core import outcome
    return outcome


def _cfg(override: dict | None = None) -> dict:
    try:
        from memory.config_manager import get_plugin_config
        mine = get_plugin_config(_NS) or {}
        light = get_plugin_config(_LIGHT_NS) or {}
    except Exception:
        mine, light = {}, {}
    mine = {**mine, **{k: v for k, v in (override or {}).items() if v}}

    def real(v) -> str:
        v = str(v or "").strip()
        return "" if any(t in v.upper() for t in ("PUT_", "YOUR_", "_HERE")) else v
    return {
        "ha_url": real(mine.get("ha_url")).rstrip("/"),
        "ha_token": real(mine.get("ha_token")),
        "tuya_api_key": real(mine.get("tuya_api_key")) or real(light.get("api_key")),
        "tuya_api_secret": real(mine.get("tuya_api_secret")) or real(light.get("api_secret")),
        "tuya_region": real(mine.get("tuya_region")) or real(light.get("region")) or "eu",
        "tuya_device_id": real(mine.get("tuya_device_id")) or real(light.get("device_id")),
    }


def _language_name(words: str) -> str:
    try:
        from core import language
        code = language.current() or language.reply_language(words)
        return language.name(code) if code else ""
    except Exception:
        return ""


# ── Home Assistant ──────────────────────────────────────────────────────────

class HomeAssistant:
    """Home Assistant's REST API with the user's long-lived token."""

    # Home Assistant's own security domains: changing them is always confirmed.
    SECURE_DOMAINS = ("lock", "alarm_control_panel")
    SECURE_CLASSES = ("door", "garage", "gate")          # cover device classes that open the home

    def __init__(self, url: str, token: str):
        self.url, self.token = url, token
        self._services: dict | None = None

    def _call(self, method: str, path: str, body=None, timeout: float = 10):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        ctx = None
        if self.url.startswith("https"):
            try:
                from core import tls
                ctx = tls.context()
            except Exception:
                ctx = None
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            raw = r.read().decode("utf-8")
        try:
            return json.loads(raw)
        except ValueError:
            return raw

    def devices(self) -> list[dict]:
        states = self._call("GET", "/api/states") or []
        areas: dict[str, str] = {}
        try:
            tpl = "{% for s in states %}{{ s.entity_id }}\t{{ area_name(s.entity_id) or '' }}\n{% endfor %}"
            text = self._call("POST", "/api/template", {"template": tpl})
            for line in str(text or "").splitlines():
                eid, _, area = line.partition("\t")
                if eid.strip():
                    areas[eid.strip()] = area.strip()
        except Exception as e:
            print(f"[smart_home] areas: {type(e).__name__}")
        out = []
        for s in states:
            eid = str(s.get("entity_id") or "")
            if "." not in eid:
                continue
            a = s.get("attributes") or {}
            out.append({"id": "ha:" + eid, "name": str(a.get("friendly_name") or eid),
                        "kind": eid.split(".", 1)[0] + (f"/{a['device_class']}" if a.get("device_class") else ""),
                        "area": areas.get(eid, ""), "state": _ha_state_line(s)})
        return out

    def services(self) -> dict[str, dict]:
        if self._services is None:
            got = self._call("GET", "/api/services") or []
            self._services = {d["domain"]: d.get("services") or {} for d in got if isinstance(d, dict) and d.get("domain")}
        return self._services

    def capabilities(self, eid: str) -> dict:
        domain = eid.split(".", 1)[0]
        svc = self.services().get(domain) or {}
        return {name: sorted((info.get("fields") or {}).keys()) for name, info in svc.items()}

    def state(self, eid: str) -> dict:
        return self._call("GET", f"/api/states/{urllib.parse.quote(eid)}") or {}

    def run(self, eid: str, service: str, data: dict) -> None:
        domain, _, name = service.partition(".")
        self._call("POST", f"/api/services/{domain}/{name}", {"entity_id": eid, **data})

    def is_secure(self, eid: str, service: str) -> bool:
        domain = eid.split(".", 1)[0]
        if domain in self.SECURE_DOMAINS or service.partition(".")[0] in self.SECURE_DOMAINS:
            return True
        if domain == "cover":
            try:
                return str((self.state(eid).get("attributes") or {}).get("device_class") or "") in self.SECURE_CLASSES
            except Exception:
                return True
        return False


def _ha_state_line(s: dict) -> str:
    a = s.get("attributes") or {}
    bits = [str(s.get("state"))]
    for k in ("unit_of_measurement",):
        if a.get(k):
            bits[0] += f" {a[k]}"
    for k in ("brightness", "color_temp_kelvin", "rgb_color", "temperature", "current_temperature",
              "hvac_mode", "fan_mode", "current_position", "volume_level", "media_title", "percentage"):
        if a.get(k) not in (None, "", []):
            bits.append(f"{k}={a[k]}")
    return ", ".join(bits)[:160]


# ── Tuya cloud ──────────────────────────────────────────────────────────────

class Tuya:
    """Every device of the user's Tuya IoT project (tinytuya.Cloud)."""

    def __init__(self, cfg: dict):
        import tinytuya
        self.cloud = tinytuya.Cloud(apiRegion=cfg["tuya_region"], apiKey=cfg["tuya_api_key"],
                                    apiSecret=cfg["tuya_api_secret"], apiDeviceID=cfg["tuya_device_id"])
        if getattr(self.cloud, "error", None):
            raise RuntimeError(f"Tuya: {self.cloud.error}")
        self._fn: dict[str, list] = {}

    @staticmethod
    def _ok(resp) -> dict:
        if isinstance(resp, dict) and resp.get("success") is False:
            raise RuntimeError(f"Tuya: {resp.get('msg') or resp.get('code')}")
        if isinstance(resp, dict) and resp.get("Error"):
            raise RuntimeError(f"Tuya: {resp.get('Error')} {resp.get('Payload') or ''}".strip())
        return resp if isinstance(resp, dict) else {}

    def devices(self) -> list[dict]:
        got = self.cloud.getdevices(verbose=False)
        if not isinstance(got, list):
            self._ok(got)
            return []
        out = [{"id": "tuya:" + d["id"], "name": str(d.get("name") or d["id"]),
                "kind": str(d.get("product_name") or d.get("category") or ""), "area": "", "state": ""}
               for d in got if isinstance(d, dict) and d.get("id")]
        def fill(d: dict) -> None:            # what each is doing now, as Home Assistant rows show it
            try:
                st = self.status(d["id"].split(":", 1)[1])
                d["state"] = ", ".join(f"{k}={v}" for k, v in list(st.items())[:4])[:160]
            except Exception:
                pass
        # Side by side: one after another, a home of 30 devices waited ~10 s.
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(fill, out[:40]))
        return out

    def _spec(self, dev: str) -> dict:
        """What the device can be told (functions) and what it reports
        (status, with each value's scale and unit) - from its specification,
        else its function list."""
        if dev not in self._fn:
            try:
                resp = self._ok(self.cloud.cloudrequest(f"/v1.0/iot-03/devices/{dev}/specification"))
            except Exception:
                resp = {}
            if not (resp.get("result") or {}).get("functions"):
                resp = self._ok(self.cloud.getfunctions(dev))
            result = resp.get("result") or {}

            def parse(items) -> list[dict]:
                out = []
                for f in items or []:
                    try:
                        values = json.loads(f.get("values") or "{}")
                    except ValueError:
                        values = {}
                    out.append({"code": f.get("code"), "type": f.get("type"), "values": values})
                return out
            self._fn[dev] = {"functions": parse(result.get("functions")),
                             "status": {s["code"]: s["values"] for s in parse(result.get("status"))}}
        return self._fn[dev]

    def functions(self, dev: str) -> list[dict]:
        return self._spec(dev)["functions"]

    def status(self, dev: str) -> dict:
        """The device's state, each number in its real unit (a power reading of
        1169 with scale 1 is 116.9 W), long blobs left out."""
        resp = self._ok(self.cloud.getstatus(dev))
        try:
            spec = self._spec(dev)["status"]
        except Exception:
            spec = {}
        out = {}
        for i in resp.get("result") or []:
            if not (isinstance(i, dict) and "code" in i):
                continue
            v, s = i.get("value"), spec.get(i["code"]) or {}
            if isinstance(v, (int, float)) and not isinstance(v, bool) and s.get("scale"):
                v = round(v / (10 ** int(s["scale"])), int(s["scale"]))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and s.get("unit"):
                v = f"{v} {s['unit']}"
            if len(str(v)) > 80:
                continue
            out[i["code"]] = v
        return out

    def send(self, dev: str, commands: list[dict]) -> None:
        self._ok(self.cloud.sendcommand(dev, {"commands": commands}))

    @staticmethod
    def fit(fn: dict, value):
        """`value` made valid for this function, or raise ValueError."""
        kind, v = str(fn.get("type") or "").lower(), fn.get("values") or {}
        if kind == "boolean":
            if isinstance(value, str):
                value = value.strip().lower() in ("true", "on", "1", "yes")
            return bool(value)
        if kind == "integer":
            n = int(round(float(value)))
            lo, hi = int(v.get("min", n)), int(v.get("max", n))
            return max(lo, min(hi, n))
        if kind == "enum":
            options = [str(x) for x in v.get("range") or []]
            if str(value) not in options:
                raise ValueError(f"{fn['code']} is one of {options}")
            return str(value)
        if kind == "json":
            if isinstance(value, str):
                value = json.loads(value)
            if not isinstance(value, dict):
                raise ValueError(f"{fn['code']} takes an object")
            fixed = {}
            for k, x in value.items():
                rng = v.get(k) if isinstance(v.get(k), dict) else {}
                n = int(round(float(x)))
                fixed[k] = max(int(rng.get("min", n)), min(int(rng.get("max", n)), n))
            return fixed
        return str(value)


# ── the catalogue ───────────────────────────────────────────────────────────

def _backends(cfg: dict) -> tuple[dict, list[str]]:
    out, errors = {}, []
    if cfg["ha_url"] and cfg["ha_token"]:
        out["ha"] = HomeAssistant(cfg["ha_url"], cfg["ha_token"])
    if cfg["tuya_api_key"] and cfg["tuya_api_secret"] and cfg["tuya_device_id"]:
        try:
            out["tuya"] = Tuya(cfg)
        except ImportError:
            errors.append("Tuya needs the tinytuya library (pip install tinytuya)")
        except Exception as e:
            errors.append(str(e)[:160])
    return out, errors


def _catalogue(fresh: bool = False) -> tuple[dict, list[dict], list[str]]:
    with _lock:
        if not fresh and time.time() - _cache["t"] < _CACHE_S and _cache.get("backends"):
            return _cache["backends"], _cache["devices"], _cache["errors"]
        backends, errors = _backends(_cfg())
        devices = []
        for name, b in backends.items():
            try:
                devices += b.devices()
            except Exception as e:
                errors.append(f"{'Home Assistant' if name == 'ha' else 'Tuya'}: {type(e).__name__}: {str(e)[:120]}")
        _cache.update(t=time.time() if devices else 0.0, backends=backends, devices=devices, errors=errors)
        return backends, devices, errors


def _backend_of(backends: dict, dev_id: str):
    kind, _, raw = dev_id.partition(":")
    return backends.get(kind), raw


# ── the model ───────────────────────────────────────────────────────────────

def _pick(request: str, devices: list[dict]) -> dict | None:
    """Stage 1: which devices the request is about."""
    from core import gemini
    rows = "\n".join(f"{d['id']} | {d['name']} | {d['kind']} | {d['area']} | {d['state']}" for d in devices[:800])
    prompt = (
        "A person speaks to their smart home. Pick the devices their request is about.\n"
        f'Request: "{request}"\n'
        "Devices (id | name | kind | room | state now):\n" + rows + "\n"
        "Names and rooms may be in any language and the request may say them differently "
        "('the lamp', 'everything in the living room', 'the AC'). When the request names a ROOM, "
        "only devices in that room (or whose name says that room) - never a device with no room. "
        "'All' with a KIND and no room ('all the lights') means every device of that kind - go "
        "through EVERY row, also those with no room and those from another system (a bulb is a "
        "light whatever its row is called). Only choose ids from the list.\n"
        'Return ONLY minified JSON: {"ids": ["..."], "unclear": "a short question when it truly '
        'cannot be told which device is meant, else empty"}')
    got = None
    for _ in range(2):                       # a reply that does not parse is asked again
        got = gemini.as_json(prompt, tier=gemini.SMART, default=None)
        if isinstance(got, dict):
            break
    if not isinstance(got, dict):
        return None
    known = {d["id"] for d in devices}
    got["ids"] = [i for i in (got.get("ids") or []) if i in known][:20]
    return got


def _plan(request: str, chosen: list[dict], backends: dict) -> dict | None:
    """Stage 2: the commands, from what each chosen device can really do."""
    from core import gemini
    blocks = []
    for d in chosen:
        b, raw = _backend_of(backends, d["id"])
        try:
            if isinstance(b, HomeAssistant):
                caps = json.dumps(b.capabilities(raw), ensure_ascii=False)
                blocks.append(f'{d["id"]} ({d["name"]}, {d["kind"]}, now: {d["state"]})\n'
                              f'  services {{service: [data fields]}}: {caps[:1500]}')
            elif isinstance(b, Tuya):
                fns = [{"code": f["code"], "type": f["type"], "values": f["values"]} for f in b.functions(raw)]
                now = b.status(raw)
                blocks.append(f'{d["id"]} ({d["name"]}, {d["kind"]})\n  now: {json.dumps(now, ensure_ascii=False)[:600]}\n'
                              f'  functions: {json.dumps(fns, ensure_ascii=False)[:1800]}')
        except Exception as e:
            blocks.append(f'{d["id"]} ({d["name"]}) - its abilities could not be read: {type(e).__name__}')
    prompt = (
        "Turn a person's smart home request into commands, using ONLY what each device can do.\n"
        f'Request: "{request}"\n'
        "Devices:\n" + "\n".join(blocks) + "\n"
        "For a Home Assistant device (id starting ha:) a command is "
        '{"id": "...", "service": "domain.service from its list", "data": {field: value}} '
        "(brightness_pct 0-100, rgb_color [r,g,b], color_temp_kelvin for white light - warm about "
        "2700, neutral 4000, cool 6500 -, color_name only a CSS colour name, temperature, "
        "position 0-100, volume_level 0-1 ... only fields its service lists).\n"
        "For a Tuya device (id starting tuya:) a command is "
        '{"id": "...", "tuya": [{"code": "function code", "value": a value within its range}]} '
        "(mind the ranges: a 10-1000 brightness means 50% = 500; a white temperature runs from warm "
        "at its min to cool at its max; a colour object uses its own h/s/v ranges).\n"
        "Put a device in `already` (and leave it out of the commands) ONLY when its own 'now' "
        "clearly shows it is already as asked; when unsure, send the command - sending it twice "
        "does no harm.\n"
        'Return ONLY minified JSON: {"commands": [...], "already": ["..."], '
        '"risky": true when any command unlocks, opens a door or gate, disarms an alarm, could '
        'be dangerous (a heater or oven left on), or switches OFF a plug, socket or power switch '
        'whose name does not say what it powers (it may feed this computer, a fridge or the '
        'internet), "say": "what will be done, in English, short"}')
    for _ in range(2):                       # a reply that does not parse is asked again
        got = gemini.as_json(prompt, tier=gemini.SMART, default=None)
        if isinstance(got, dict):
            return got
    return None


def _checked(cmds: list, backends: dict, allowed: set[str]) -> tuple[list[tuple], list[str]]:
    """Commands that exist on the device and fit its ranges; the rest named."""
    ok, bad = [], []
    for c in cmds if isinstance(cmds, list) else []:
        if not isinstance(c, dict) or c.get("id") not in allowed:
            bad.append(f"unknown device {c.get('id') if isinstance(c, dict) else c}")
            continue
        b, raw = _backend_of(backends, c["id"])
        try:
            if isinstance(b, HomeAssistant):
                service = str(c.get("service") or "")
                domain, _, name = service.partition(".")
                fields = (b.services().get(domain) or {}).get(name)
                if fields is None:
                    raise ValueError(f"{service} is not a service")
                allowed_fields = set((fields.get("fields") or {}).keys())
                data = {k: v for k, v in (c.get("data") or {}).items()
                        if not allowed_fields or k in allowed_fields}
                ok.append(("ha", c["id"], raw, service, data))
            elif isinstance(b, Tuya):
                fns = {f["code"]: f for f in b.functions(raw)}
                tc = []
                for item in c.get("tuya") or []:
                    fn = fns.get(str(item.get("code")))
                    if not fn:
                        raise ValueError(f"{item.get('code')} is not a function of it")
                    tc.append({"code": fn["code"], "value": Tuya.fit(fn, item.get("value"))})
                if tc:
                    ok.append(("tuya", c["id"], raw, tc, None))
        except Exception as e:
            bad.append(f"{c.get('id')}: {e}")
    return ok, bad


def _execute(cmds: list[tuple], backends: dict, names: dict) -> str:
    out = _outcome()
    done, failed = [], []
    for kind, dev_id, raw, what, data in cmds:
        b = backends[kind]
        try:
            if kind == "ha":
                b.run(raw, what, data or {})
            else:
                b.send(raw, what)
            done.append(dev_id)
        except Exception as e:
            failed.append(f"{names.get(dev_id, dev_id)}: {type(e).__name__}: {str(e)[:100]}")
    time.sleep(1.5)
    now = []
    for dev_id in done:
        b, raw = _backend_of(backends, dev_id)
        try:
            if isinstance(b, HomeAssistant):
                now.append(f"{names.get(dev_id, dev_id)}: {_ha_state_line(b.state(raw))}")
            else:
                st = b.status(raw)
                now.append(f"{names.get(dev_id, dev_id)}: " + ", ".join(f"{k}={v}" for k, v in list(st.items())[:6]))
        except Exception:
            now.append(f"{names.get(dev_id, dev_id)}: sent (state not read back)")
    _cache["t"] = 0.0                                  # states changed
    if failed and not done:
        return out.failed("smart_home", "; ".join(failed))
    facts = {"now": " | ".join(now)}
    if failed:
        facts["failed"] = "; ".join(failed)
    return out.done("smart_home", **facts)


# ── the tool ────────────────────────────────────────────────────────────────

def _not_set() -> str:
    return _outcome().failed(
        "smart_home", "no smart home is connected yet: open this plugin's settings and add a Home "
        "Assistant address and token, or Tuya keys, then press Connect & Test")


def _list(devices: list[dict]) -> str:
    rooms: dict[str, list[str]] = {}
    for d in devices:
        rooms.setdefault(d["area"] or "no room", []).append(f"{d['name']} ({d['kind'].split('/')[0]}: {d['state'] or '?'})")
    lines = [f"{room}: {', '.join(items[:25])}" for room, items in rooms.items()]
    return _outcome().done("smart_home", devices=len(devices), by_room=" || ".join(lines)[:3500])


def run(parameters: dict, player=None, session_memory=None) -> str:
    out = _outcome()
    p = parameters or {}
    action = str(p.get("action") or "control").strip().lower()
    request = " ".join(str(p.get("request") or "").split())[:600]
    try:
        backends, devices, errors = _catalogue()
        if not backends:
            return out.failed("smart_home", "; ".join(errors)) if errors else _not_set()
        if not devices:
            return out.failed("smart_home", "; ".join(errors) or "the connected systems list no devices")
        if action == "list":
            return _list(devices)
        if not request:
            return out.ask("smart_home", "What should I do, and with which device?")
        picked = _pick(request, devices)
        if picked is None:
            return out.failed("smart_home", "the request could not be matched to a device just now")
        if not picked["ids"]:
            return out.ask("smart_home", picked.get("unclear") or "Which device do you mean?",
                           devices=", ".join(d["name"] for d in devices[:40]))
        names = {d["id"]: d["name"] for d in devices}
        chosen = [d for d in devices if d["id"] in picked["ids"]]

        if action == "status":
            lines = []
            for d in chosen:
                b, raw = _backend_of(backends, d["id"])
                try:
                    if isinstance(b, HomeAssistant):
                        lines.append(f"{d['name']}: {_ha_state_line(b.state(raw))}")
                    else:
                        st = b.status(raw)
                        lines.append(f"{d['name']}: " + ", ".join(f"{k}={v}" for k, v in list(st.items())[:8]))
                except Exception as e:
                    lines.append(f"{d['name']}: not read ({type(e).__name__})")
            return out.done("smart_home", state=" | ".join(lines))

        plan = _plan(request, chosen, backends)
        if plan is None:
            return out.failed("smart_home", "the commands could not be worked out just now")
        cmds, bad = _checked(plan.get("commands"), backends, set(picked["ids"]))
        already = [names.get(str(a), str(a)) for a in plan.get("already") or []][:10]
        if not cmds:
            if already:
                return out.done("smart_home", already=", ".join(already))
            return out.failed("smart_home", "none of the devices can do that" + (f" ({'; '.join(bad)})" if bad else ""))

        secure = any(kind == "ha" and backends["ha"].is_secure(raw, what) for kind, _, raw, what, _ in cmds)
        if secure or plan.get("risky") is True:
            from core import confirm
            detail = str(plan.get("say") or request)[:200]
            try:
                from core.i18n import t as _t
                title = _t("Smart home") if callable(_t) else "Smart home"
            except Exception:
                title = "Smart home"
            return confirm.request(key="smart_home", title=title, detail=detail,
                                   run=lambda: _execute(cmds, backends, names))
        result = _execute(cmds, backends, names)
        if already or bad:
            extra = (f" already: {', '.join(already)}." if already else "") + \
                    (f" not done: {'; '.join(bad)}." if bad else "")
            result = result + extra
        return result
    except Exception as e:                                          # noqa: BLE001
        return out.failed("smart_home", f"{type(e).__name__}: {str(e)[:200]}")


def _test(values: dict):
    """The settings tab's CONNECT & TEST: (ok, message)."""
    backends, errors = _backends(_cfg(values))
    if not backends:
        return False, "; ".join(errors) or "Add a Home Assistant address and token, or Tuya keys."
    found = []
    for name, b in backends.items():
        try:
            found.append(f"{'Home Assistant' if name == 'ha' else 'Tuya'}: {len(b.devices())} devices")
        except urllib.error.HTTPError as e:
            errors.append(f"{'Home Assistant' if name == 'ha' else 'Tuya'}: refused ({e.code})"
                          + (" - check the token" if e.code == 401 else ""))
        except Exception as e:
            errors.append(f"{'Home Assistant' if name == 'ha' else 'Tuya'}: {type(e).__name__}: {str(e)[:120]}")
    _cache["t"] = 0.0
    if found:
        return True, "Connected ✓ — " + "; ".join(found) + (f" ({'; '.join(errors)})" if errors else "")
    return False, "; ".join(errors)
