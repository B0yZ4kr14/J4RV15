"""
navegador.py — Navegador Web Integrado en la Interfaz HUD de JARVIS.

Permite a JARVIS o al usuario navegar por internet, realizar búsquedas
(Google, Bing, Wikipedia, DuckDuckGo), abrir cualquier página web directamente
en la pantalla del HUD, leer y analizar el texto de la página actual para responder
preguntas, hacer scroll (desplazarse), retroceder, avanzar, recargar y cerrar el navegador.
JARVIS puede utilizarlo autónomamente para consultar y mostrar información en pantalla.
"""

from __future__ import annotations

import json
import time
import unicodedata
from typing import Any, Optional
from urllib.parse import quote_plus

_NS = "navegador"


def _clean_str(s: Any) -> str:
    if not s:
        return ""
    txt = str(s).strip().lower()
    return "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn")


def _outcome():
    try:
        from core import outcome
        return outcome
    except Exception:
        return None


def _done(**facts) -> str:
    o = _outcome()
    clean = {k: v for k, v in facts.items() if v is not None and v is not False and v != ""}
    return o.done(_NS, **clean) if o else json.dumps({"status": "done", **clean}, ensure_ascii=False)


def _failed(reason: str, **facts) -> str:
    o = _outcome()
    clean = {k: v for k, v in facts.items() if v is not None and v is not False and v != ""}
    return o.failed(_NS, reason, **clean) if o else f"status=failed reason={reason}"


def _log(player, text: str) -> None:
    try:
        print(f"[Navegador] {text}")
        if player and hasattr(player, "write_log"):
            player.write_log(f"JARVIS: {text}")
    except Exception:
        pass


_COMMON_SITES = {
    "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "google": "https://www.google.com",
    "wikipedia": "https://es.wikipedia.org",
    "wiki": "https://es.wikipedia.org",
    "github": "https://github.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "reddit": "https://www.reddit.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "twitch": "https://www.twitch.tv",
    "chatgpt": "https://chatgpt.com",
    "gmail": "https://mail.google.com",
    "amazon": "https://www.amazon.com",
}


def _action_search(parameters: dict, player) -> str:
    query = str(parameters.get("query") or parameters.get("search") or parameters.get("text") or parameters.get("url") or "").strip()
    engine = str(parameters.get("engine") or "google").strip().lower()

    # Si no se pasó término, abrir la página de inicio o el motor pedido
    if not query:
        if "youtube" in engine or "yt" in engine:
            return _action_navigate({"url": "https://www.youtube.com"}, player)
        return _action_navigate({"url": "https://www.google.com"}, player)

    # Si el término es el nombre de un sitio conocido (ej: "youtube", "google")
    q_norm = _clean_str(query)
    for site, site_url in _COMMON_SITES.items():
        if q_norm in (site, f"abre {site}", f"abrir {site}", f"ir a {site}", f"ver {site}"):
            return _action_navigate({"url": site_url}, player)

    # Búsqueda directa en YouTube si se especificó ese motor
    if "youtube" in engine or "yt" in engine:
        url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
        if player and hasattr(player, "open_browser"):
            player.open_browser(url, f"YouTube: {query}")
            _log(player, f"Buscando en YouTube: '{query}' en la interfaz.")
            return _done(action="search", engine="youtube", query=query, url=url, status=f"Buscando '{query}' en YouTube en la pantalla de JARVIS.")

    if player and hasattr(player, "search_browser"):
        player.search_browser(query, engine)
        _log(player, f"Buscando en {engine.capitalize()}: '{query}' en la interfaz.")
        return _done(
            action="search",
            engine=engine,
            query=query,
            status=f"Buscando '{query}' en {engine.capitalize()} en la pantalla de JARVIS."
        )

    # Fallback to external browser if player lacks in-HUD browser
    q = quote_plus(query)
    url = f"https://www.youtube.com/results?search_query={q}" if ("youtube" in engine) else f"https://www.google.com/search?q={q}"
    import webbrowser
    webbrowser.open(url)
    return _done(action="search", url=url, status=f"Buscando '{query}' en el navegador externo.")


def _action_navigate(parameters: dict, player) -> str:
    url = str(parameters.get("url") or parameters.get("link") or parameters.get("page") or parameters.get("query") or "").strip()
    if not url:
        url = "https://www.google.com"

    u_lower = _clean_str(url)
    if u_lower in _COMMON_SITES:
        url = _COMMON_SITES[u_lower]
    elif not url.startswith(("http://", "https://", "file://", "about:")):
        if "." in url and " " not in url:
            url = "https://" + url
        else:
            cleaned_token = u_lower.replace(" ", "").replace(".com", "")
            if cleaned_token in _COMMON_SITES:
                url = _COMMON_SITES[cleaned_token]
            else:
                return _action_search({"query": url}, player)

    title = str(parameters.get("title") or url)
    if player and hasattr(player, "open_browser"):
        player.open_browser(url, title)
        _log(player, f"Navegando a: {url}")
        return _done(
            action="navigate",
            url=url,
            status=f"Abierta la página {url} en la pantalla de JARVIS."
        )

    import webbrowser
    webbrowser.open(url)
    return _done(action="navigate", url=url, status=f"Abierta {url} en el navegador.")


def _action_read(parameters: dict, player) -> str:
    if not player or not hasattr(player, "browser_get_text"):
        return _failed("El visor web no está disponible para lectura.")

    text = player.browser_get_text()
    if not text:
        # Give a small moment in case page is finishing render
        time.sleep(0.3)
        text = player.browser_get_text()

    if not text:
        return _done(
            action="read",
            text="La página no contiene texto legible o aún está cargando.",
            status="Página vacía o cargando."
        )

    # Truncate clean excerpt for LLM consumption
    excerpt = text[:3500].strip()
    lines = [l.strip() for l in excerpt.splitlines() if l.strip()]
    condensed = " \n".join(lines[:60])

    _log(player, f"Contenido web leído ({len(condensed)} caracteres).")
    return _done(
        action="read",
        content_preview=condensed,
        status="Texto de la página web extraído correctamente."
    )


def _action_scroll(parameters: dict, player) -> str:
    direction = str(parameters.get("direction") or "down").strip().lower()
    nav_cmd = "scroll_up" if direction in ("up", "arriba", "subir") else "scroll_down"

    if player and hasattr(player, "browser_nav"):
        player.browser_nav(nav_cmd)
        return _done(action="scroll", direction=direction, status=f"Página desplazada hacia {direction}.")
    return _failed("No hay navegador activo para desplazar.")


def _action_back(parameters: dict, player) -> str:
    if player and hasattr(player, "browser_nav"):
        player.browser_nav("back")
        return _done(action="back", status="Navegando a la página anterior.")
    return _failed("No hay navegador activo.")


def _action_forward(parameters: dict, player) -> str:
    if player and hasattr(player, "browser_nav"):
        player.browser_nav("forward")
        return _done(action="forward", status="Navegando a la página siguiente.")
    return _failed("No hay navegador activo.")


def _action_reload(parameters: dict, player) -> str:
    if player and hasattr(player, "browser_nav"):
        player.browser_nav("reload")
        return _done(action="reload", status="Página recargada.")
    return _failed("No hay navegador activo.")


def _action_close(parameters: dict, player) -> str:
    if player and hasattr(player, "close_browser"):
        player.close_browser()
        _log(player, "Navegador de la interfaz cerrado.")
        return _done(action="close", status="Navegador cerrado y HUD restaurado.")
    return _done(action="close", status="Navegador no estaba abierto.")


def _action_status(parameters: dict, player) -> str:
    is_open = bool(player and hasattr(player, "browser_is_open") and player.browser_is_open())
    return _done(
        action="status",
        browser_open=is_open,
        status="Navegador abierto en la pantalla de JARVIS" if is_open else "Navegador cerrado"
    )


def _action_shields(parameters: dict, player) -> str:
    enable = parameters.get("enable")
    if enable is not None:
        if isinstance(enable, str):
            enable = enable.lower() in ("true", "1", "yes", "si", "activar", "activado", "on")
        if player and hasattr(player, "browser_toggle_shields"):
            st = player.browser_toggle_shields(bool(enable))
            _log(player, f"Brave Shields {'activado' if st else 'desactivado'}.")
            return _done(action="shields", enabled=st, status=f"Brave Shields {'activado' if st else 'desactivado'}.")

    if player and hasattr(player, "browser_get_shields"):
        stats = player.browser_get_shields()
        en = stats.get("enabled", True)
        cnt = stats.get("blocked_count", 0)
        _log(player, f"Brave Shields: {'Activo' if en else 'Desactivado'} ({cnt} bloqueados).")
        return _done(
            action="shields",
            enabled=en,
            blocked_count=cnt,
            status=f"Brave Shields {'activo' if en else 'desactivado'} ({cnt} elementos publicitarios y rastreadores bloqueados)."
        )
    return _failed("Brave Shields no está disponible.")


_ACTIONS = {
    "search":     _action_search,
    "buscar":     _action_search,
    "navigate":   _action_navigate,
    "navegar":    _action_navigate,
    "open":       _action_navigate,
    "abrir":      _action_navigate,
    "ir":         _action_navigate,
    "read":       _action_read,
    "leer":       _action_read,
    "scroll":     _action_scroll,
    "desplazar":  _action_scroll,
    "bajar":      _action_scroll,
    "subir":      lambda p, pl: _action_scroll({"direction": "up"}, pl),
    "back":       _action_back,
    "atras":      _action_back,
    "forward":    _action_forward,
    "adelante":   _action_forward,
    "reload":     _action_reload,
    "recargar":   _action_reload,
    "close":      _action_close,
    "cerrar":     _action_close,
    "status":     _action_status,
    "estado":     _action_status,
    "shields":    _action_shields,
    "shield":     _action_shields,
    "adblock":    _action_shields,
    "bloqueador": _action_shields,
    "anuncios":   _action_shields,
    "publicidad": _action_shields,
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    parameters = parameters if isinstance(parameters, dict) else {}
    action = _clean_str(parameters.get("action") or "search")

    if not action:
        if parameters.get("query"):
            action = "search"
        elif parameters.get("url"):
            action = "navigate"
        else:
            action = "search"

    handler = _ACTIONS.get(action)
    if not handler:
        import difflib
        matches = difflib.get_close_matches(action, list(_ACTIONS.keys()), n=1, cutoff=0.6)
        handler = _ACTIONS.get(matches[0], _action_search) if matches else _action_search

    try:
        return handler(parameters, player)
    except Exception as exc:
        _log(player, f"Error en acción '{action}': {exc}")
        return _failed(f"Error en navegador: {exc}")


PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "🌐  NAVEGADOR // WEB BROWSER",
    "fields": [
        {"key": "default_engine", "label": "Motor de búsqueda predeterminado", "type": "choice",
         "options": ["google", "duckduckgo", "bing", "wikipedia"], "default": "google"},
        {"key": "homepage", "label": "Página de inicio", "type": "text", "default": "https://www.google.com"},
        {"key": "brave_shields", "label": "Bloqueador de anuncios Brave Shields", "type": "bool", "default": True}
    ]
}


PLUGIN = {
    "guarded": True,
    "name": "navegador",
    "description": (
        "Navegador web integrado en la interfaz/HUD de JARVIS con escudo Brave Shields incorporado. "
        "Permite a JARVIS navegar por internet, realizar búsquedas en Google, Bing, DuckDuckGo o Wikipedia, "
        "abrir cualquier página web directamente en la pantalla de la aplicación SIN PUBLICIDAD (bloquea anuncios, "
        "banners, popups y rastreadores invasivos estilo Brave, e incluye auto-skipper de anuncios de YouTube), "
        "leer y analizar el texto de la página actual para responder al usuario, hacer scroll (desplazarse), "
        "navegar atrás/adelante, recargar, controlar los escudos de privacidad (shields) y cerrar el visor web. "
        "JARVIS puede usarlo de forma autónoma para investigar información y mostrársela al usuario en pantalla, "
        "o por comando directo del usuario. "
        "Usa esta herramienta cuando el usuario pida en español o cualquier idioma: "
        "'abre el navegador', 'busca en google...', 'navega a...', 'busca en internet...', 'búscalo tú mismo', "
        "'baja la página', 'qué dice la página', 'lee la página', 'cierra el navegador', "
        "'bloquea los anuncios', 'activa/desactiva los escudos de publicidad', 'cuántos anuncios bloqueaste', etc."
    ),
    "brief": "Navegador web con Brave Shields: navegación sin anuncios, búsquedas, lectura de páginas y auto-skip YouTube.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": [
                    "search", "navigate", "read", "scroll",
                    "back", "forward", "reload", "close", "status", "shields"
                ],
                "description": (
                    "Acción a ejecutar en el navegador integrado: "
                    "'search' (buscar un tema en internet y mostrarlo en la interfaz); "
                    "'navigate' (abrir una URL o sitio web específico en la interfaz sin anuncios); "
                    "'read' (leer y extraer el texto de la página web actual en pantalla); "
                    "'scroll' (desplazar la página arriba o abajo); "
                    "'back' (ir a la página anterior); "
                    "'forward' (ir a la página siguiente); "
                    "'reload' (recargar página); "
                    "'close' (cerrar el navegador de la interfaz y volver al HUD); "
                    "'status' (ver si el navegador está activo); "
                    "'shields' (consultar estadísticas o activar/desactivar el bloqueador de anuncios Brave Shields)."
                )
            },
            "query": {
                "type": "STRING",
                "description": "Término de búsqueda, pregunta o tema a investigar (ej: 'últimas noticias de la NASA', 'precio del bitcoin', 'receta de paella')."
            },
            "url": {
                "type": "STRING",
                "description": "URL o dominio de la página a abrir (ej: 'https://es.wikipedia.org', 'github.com', 'elmundo.es')."
            },
            "engine": {
                "type": "STRING",
                "enum": ["google", "duckduckgo", "bing", "wikipedia", "youtube"],
                "description": "Motor de búsqueda para 'search' (por defecto: 'google')."
            },
            "direction": {
                "type": "STRING",
                "enum": ["down", "up"],
                "description": "Dirección para 'scroll': 'down' (bajar) o 'up' (subir)."
            },
            "enable": {
                "type": "BOOLEAN",
                "description": "Para acción 'shields': true para activar el bloqueo de anuncios, false para desactivarlo."
            }
        },
        "required": []
    },
    "run": run
}
