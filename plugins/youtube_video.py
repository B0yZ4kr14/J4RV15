#youtube_video.py
import json
import re
import sys
import subprocess
from pathlib import Path
from datetime import datetime
from urllib.parse import quote_plus

try:
    import numpy  # noqa: F401 — the import IS the check as np
    _NUMPY = True
except ImportError:
    _NUMPY = False

try:
    import requests
    _REQUESTS_OK = True
except ImportError:
    _REQUESTS_OK = False

try:
    from youtube_transcript_api import YouTubeTranscriptApi
    _TRANSCRIPT_OK = True
except ImportError:
    _TRANSCRIPT_OK = False

from config import is_windows, is_mac, is_linux


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR        = _get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

_YT_VIDEO_FILTER = "EgIQAQ%3D%3D"


def _get_api_key() -> str:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["gemini_api_key"]


def _safe_print(msg: str) -> None:
    try:
        print(msg)
    except UnicodeEncodeError:
        try:
            print(msg.encode("ascii", errors="replace").decode("ascii"))
        except Exception:
            pass


def _open_url(url: str) -> None:
    try:
        if is_mac():
            subprocess.Popen(["open", url])
        elif is_linux():
            subprocess.Popen(["xdg-open", url])
        else:
            subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)
    except Exception as e:
        _safe_print(f"[YouTube] [!] open_url failed: {e}")

def _scrape_first_video_url(query: str) -> str | None:

    if not _REQUESTS_OK:
        return None

    search_url = (
        f"https://www.youtube.com/results"
        f"?search_query={quote_plus(query)}"
        f"&sp={_YT_VIDEO_FILTER}"
    )

    try:
        r    = requests.get(search_url, headers=HEADERS, timeout=10)
        html = r.text

        video_ids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', html)

        seen = set()
        for vid in video_ids:
            if vid in seen:
                continue
            seen.add(vid)

            if f'/shorts/{vid}' in html:
                continue
            return f"https://www.youtube.com/watch?v={vid}"

    except Exception as e:
        print(f"[YouTube] ⚠️ scrape_first_video_url failed: {e}")

    return None

def _extract_video_id(url: str) -> str | None:
    match = re.search(
        r"(?:v=|\/v\/|youtu\.be\/|\/embed\/|\/shorts\/)([A-Za-z0-9_-]{11})", url
    )
    return match.group(1) if match else None


def _is_valid_youtube_url(url: str) -> bool:
    return bool(re.search(r"(youtube\.com|youtu\.be)", url or ""))


def _ask_for_url(prompt_text: str = "YouTube video URL:") -> str | None:
    try:
        import tkinter as tk
        from tkinter import simpledialog

        root = tk._default_root
        if root is None:
            root = tk.Tk()
            root.withdraw()

        url = simpledialog.askstring("J.A.R.V.I.S", prompt_text, parent=root)
        return url.strip() if url else None
    except Exception as e:
        print(f"[YouTube] ⚠️ URL dialog failed: {e}")
        return None


def _get_transcript(video_id: str) -> str | None:
    if not _TRANSCRIPT_OK:
        return None
    try:
        transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
        transcript      = None

        lang_priority = ["en", "tr", "de", "fr", "es", "it", "pt", "ru", "ja", "ko", "ar", "zh"]

        try:
            transcript = transcript_list.find_manually_created_transcript(lang_priority)
        except Exception:
            pass

        if transcript is None:
            try:
                transcript = transcript_list.find_generated_transcript(lang_priority)
            except Exception:
                for t in transcript_list:
                    transcript = t
                    break

        if transcript is None:
            return None

        fetched = transcript.fetch()
        return " ".join(entry["text"] for entry in fetched)

    except Exception as e:
        print(f"[YouTube] ⚠️ Transcript fetch failed: {e}")
        return None


def _summarize_with_gemini(transcript: str, video_url: str) -> str:
    from google.genai import types
    from core import gemini

    max_chars = 80000
    truncated = transcript[:max_chars] + ("..." if len(transcript) > max_chars else "")
    # A whole transcript can be 80k characters, hence the long deadline — but a
    # deadline there is, and the ladder in core/gemini.py picks the model.
    response = gemini.call(
        f"Please summarize this YouTube video transcript:\n\n{truncated}",
        tier=gemini.SMART,
        timeout_ms=60_000,
        config=types.GenerateContentConfig(
            system_instruction=(
                "You are JARVIS, an AI assistant. "
                "Summarize YouTube video transcripts clearly and concisely. "
                "Structure: 1-sentence overview, then 3-5 key points. "
                "Be direct. Address the user as 'sir'. "
                "Match the language of the transcript."
            )
        )
    )
    if response is None:
        return "I couldn't reach Gemini to summarise that transcript, sir."
    return (response.text or "").strip()


def _save_summary(content: str, video_url: str) -> str:
    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"youtube_summary_{ts}.txt"
    desktop  = Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    filepath = desktop / filename

    header = (
        f"JARVIS — YouTube Summary\n"
        f"{'─' * 50}\n"
        f"URL    : {video_url}\n"
        f"Date   : {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        f"{'─' * 50}\n\n"
    )
    filepath.write_text(header + content, encoding="utf-8")

    try:
        if is_windows():
            subprocess.Popen(["notepad.exe", str(filepath)])
        elif is_mac():
            subprocess.Popen(["open", "-t", str(filepath)])
        else:
            subprocess.Popen(["xdg-open", str(filepath)])
    except Exception as e:
        print(f"[YouTube] ⚠️ Could not open text editor: {e}")

    return str(filepath)


def _scrape_video_info(video_id: str) -> dict:
    if not _REQUESTS_OK:
        return {}
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        r    = requests.get(url, headers=HEADERS, timeout=12)
        html = r.text
        info = {}

        for key, pattern in [
            ("title",    r'"title":\{"runs":\[\{"text":"([^"]+)"'),
            ("channel",  r'"ownerChannelName":"([^"]+)"'),
            ("views",    r'"viewCount":"(\d+)"'),
            ("duration", r'"lengthSeconds":"(\d+)"'),
            ("likes",    r'"label":"([0-9,]+ likes)"'),
        ]:
            match = re.search(pattern, html)
            if match:
                raw = match.group(1)
                if key == "views":
                    info[key] = f"{int(raw):,}"
                elif key == "duration":
                    secs = int(raw)
                    info[key] = f"{secs // 60}:{secs % 60:02d}"
                else:
                    info[key] = raw

        return info
    except Exception as e:
        print(f"[YouTube] ⚠️ Info scrape failed: {e}")
        return {}


def _scrape_trending(region: str = "TR", max_results: int = 8) -> list[dict]:
    if not _REQUESTS_OK:
        return []
    url = f"https://www.youtube.com/feed/trending?gl={region.upper()}"
    try:
        r    = requests.get(url, headers=HEADERS, timeout=12)
        html = r.text

        titles   = re.findall(r'"title":\{"runs":\[\{"text":"([^"]+)"\}\]', html)
        channels = re.findall(r'"ownerText":\{"runs":\[\{"text":"([^"]+)"', html)

        results, seen = [], set()
        for i, title in enumerate(titles):
            if title in seen or len(title) < 5:
                continue
            seen.add(title)
            channel = channels[i] if i < len(channels) else "Unknown"
            results.append({"rank": len(results) + 1, "title": title, "channel": channel})
            if len(results) >= max_results:
                break

        return results
    except Exception as e:
        print(f"[YouTube] ⚠️ Trending scrape failed: {e}")
        return []

def _handle_play(parameters: dict, player) -> str:
    query = str(parameters.get("query") or parameters.get("url") or parameters.get("search") or "").strip()
    clean_q = query.lower().strip()
    if not query or clean_q in ("youtube", "abrir youtube", "abre youtube", "inicio"):
        if player and hasattr(player, "open_browser"):
            player.open_browser("https://www.youtube.com", "YouTube")
            return "Abriendo YouTube en la pantalla de JARVIS."
        elif not query:
            return "Por favor indica qué video o tema deseas reproducir."

    browser_mode = bool(parameters.get("browser", False)) or str(parameters.get("target", "")).lower() == "browser"

    if player and hasattr(player, "write_log"):
        player.write_log(f"[YouTube] Reproduciendo: {query}")

    # Extract video ID from URL or search query
    video_id = _extract_video_id(query)
    target_for_embed = video_id or query

    if not video_id and not _is_valid_youtube_url(query):
        scraped = _scrape_first_video_url(query)
        if scraped:
            scraped_id = _extract_video_id(scraped)
            if scraped_id:
                target_for_embed = scraped_id

    # 1. In-HUD embedded WebEngine player (no 403 Forbidden, 100% reliable)
    if not browser_mode and player and hasattr(player, "play_youtube_embed"):
        player.play_youtube_embed(target_for_embed, title=query)
        _safe_print(f"[YouTube] > Reproduciendo en HUD de JARVIS: {target_for_embed} ('{query}')")
        return f"Reproduciendo '{query}' directamente en la pantalla de JARVIS."

    # 2. Try show_video if available
    can_hud_play = bool(player and hasattr(player, "show_video"))
    if not browser_mode and can_hud_play:
        v_url, a_url, title, err = "", "", "", ""
        try:
            from actions.video_player import _resolve_youtube
            v_url, a_url, title, err = _resolve_youtube(query)
        except Exception:
            pass
        if v_url:
            display_title = title or query
            player.show_video(v_url, display_title, muted=False, audio_source=a_url)
            return f"Reproduciendo '{display_title}' directamente en la interfaz de JARVIS."

    # 3. Fallback to browser if requested or HUD unavailable
    _safe_print(f"[YouTube] > Abriendo en navegador externo para: {query}")
    video_url = query if _is_valid_youtube_url(query) else _scrape_first_video_url(query)
    if video_url:
        _open_url(video_url)
        return f"Reproduciendo '{query}' en el navegador."

    fallback_url = (
        f"https://www.youtube.com/results"
        f"?search_query={quote_plus(query)}"
        f"&sp={_YT_VIDEO_FILTER}"
    )
    _open_url(fallback_url)
    return f"Abriendo búsqueda de YouTube en el navegador para: {query}"


def _handle_stop(parameters: dict, player) -> str:
    if player and hasattr(player, "browser_is_open") and player.browser_is_open():
        player.close_browser()
        return "Video cerrado de la interfaz."
    if player and hasattr(player, "stop_video"):
        player.stop_video()
        return "Video detenido y cerrado de la interfaz."
    return "No hay reproductor activo para detener."


def _handle_pause(parameters: dict, player) -> str:
    if player and hasattr(player, "browser_is_open") and player.browser_is_open():
        player.browser_nav("pause_video")
        return "Video pausado."
    if player and hasattr(player, "pause_video"):
        player.pause_video(True)
        return "Video pausado."
    return "No hay reproductor activo para pausar."


def _handle_resume(parameters: dict, player) -> str:
    if player and hasattr(player, "browser_is_open") and player.browser_is_open():
        player.browser_nav("play_video")
        return "Video reanudado."
    if player and hasattr(player, "pause_video"):
        player.pause_video(False)
        return "Video reanudado."
    return "No hay reproductor activo para reanudar."


def _handle_mute(parameters: dict, player) -> str:
    if player and hasattr(player, "browser_is_open") and player.browser_is_open():
        player.browser_nav("mute_video")
        return "Sonido del video silenciado."
    if player and hasattr(player, "set_video_muted"):
        player.set_video_muted(True)
        return "Sonido del video silenciado."
    return "No hay reproductor activo."


def _handle_unmute(parameters: dict, player) -> str:
    if player and hasattr(player, "browser_is_open") and player.browser_is_open():
        player.browser_nav("unmute_video")
        return "Sonido del video activado."
    if player and hasattr(player, "set_video_muted"):
        player.set_video_muted(False)
        return "Sonido del video activado."
    return "No hay reproductor activo."


# ── Plugin settings (⚙ SETUP → PLUGIN SETTINGS) ─────────────────────────────
_NS = "youtube_video"

PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "▶️  YOUTUBE",
    "fields": [
        {"key": "trending_region", "label": "Trending region (country code)",
         "type": "text", "default": "TR", "placeholder": "TR / US / GB / DE …"},
        {"key": "save_summaries", "label": "Always save video summaries to the Desktop",
         "type": "toggle", "default": False},
    ],
}


def _setting(key: str, default=""):
    """One stored value, or `default`. Never raises: a plugin that cannot read
    its own config still has to run."""
    try:
        from memory.config_manager import get_plugin_setting
        val = get_plugin_setting(_NS, key, default)
    except Exception:
        return default
    return default if val in (None, "") else val


def _handle_summarize(parameters: dict, player, speak) -> str:
    if not _TRANSCRIPT_OK:
        return "youtube-transcript-api is not installed. Run: pip install youtube-transcript-api"

    url = _ask_for_url("Please paste the YouTube video URL:")
    if not url:
        return "No URL provided, sir. Summary cancelled."
    if not _is_valid_youtube_url(url):
        return "That doesn't appear to be a valid YouTube URL, sir."

    video_id = _extract_video_id(url)
    if not video_id:
        return "Could not extract video ID from that URL, sir."

    if player:
        player.write_log(f"[YouTube] Summarizing: {url}")
    if speak:
        speak("Fetching the transcript now, sir. One moment.")

    transcript = _get_transcript(video_id)
    if not transcript:
        return "I couldn't retrieve a transcript for that video, sir."

    if speak:
        speak("Transcript retrieved. Generating summary now.")

    try:
        summary = _summarize_with_gemini(transcript, url)
    except Exception as e:
        return f"Summary generation failed, sir: {e}"

    if speak:
        speak(summary)

    _save = parameters.get("save")
    save  = bool(_setting("save_summaries", False)) if _save is None else bool(_save)
    if save:
        saved_path = _save_summary(summary, url)
        return f"Summary complete and saved to Desktop: {saved_path}"

    return summary


def _handle_get_info(parameters: dict, player, speak) -> str:
    url = parameters.get("url", "").strip()
    if not url:
        url = _ask_for_url("Please paste the YouTube video URL:")
    if not url or not _is_valid_youtube_url(url):
        return "Please provide a valid YouTube URL, sir."

    video_id = _extract_video_id(url)
    if not video_id:
        return "Could not extract video ID, sir."

    if player:
        player.write_log(f"[YouTube] Getting info: {url}")

    info = _scrape_video_info(video_id)
    if not info:
        return "Could not retrieve video information, sir."

    lines = [
        f"{key.capitalize()}: {info[key]}"
        for key in ("title", "channel", "views", "duration", "likes")
        if key in info
    ]
    result = "\n".join(lines)

    if speak:
        speak(f"Here's the video info, sir. {result.replace(chr(10), '. ')}")

    return result


def _handle_trending(parameters: dict, player, speak) -> str:
    # "TR" used to be hardcoded here, which is only correct for one country.
    region = (parameters.get("region")
              or str(_setting("trending_region", "TR"))).strip().upper() or "TR"

    if player:
        player.write_log(f"[YouTube] Trending: {region}")

    trending = _scrape_trending(region=region, max_results=8)
    if not trending:
        return f"Could not fetch trending videos for region {region}, sir."

    lines  = [f"Top trending videos in {region}:"]
    lines += [f"{v['rank']}. {v['title']} — {v['channel']}" for v in trending]
    result = "\n".join(lines)

    if speak:
        top3   = trending[:3]
        spoken = "Here are the top trending videos, sir. " + ". ".join(
            f"Number {v['rank']}: {v['title']} by {v['channel']}" for v in top3
        )
        speak(spoken)

    return result

_ACTION_MAP = {
    "play":           _handle_play,
    "reproducir":     _handle_play,
    "ver":            _handle_play,
    "stop":           _handle_stop,
    "detener":        _handle_stop,
    "cerrar":         _handle_stop,
    "pause":          _handle_pause,
    "pausar":         _handle_pause,
    "resume":         _handle_resume,
    "reanudar":       _handle_resume,
    "continuar":      _handle_resume,
    "mute":           _handle_mute,
    "silenciar":      _handle_mute,
    "unmute":         _handle_unmute,
    "activar_sonido": _handle_unmute,
    "summarize":      _handle_summarize,
    "resumir":        _handle_summarize,
    "get_info":       _handle_get_info,
    "info":           _handle_get_info,
    "trending":       _handle_trending,
    "tendencias":     _handle_trending,
}


def youtube_video(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
    speak=None,
) -> str:
    params = parameters or {}
    action = params.get("action", "play").lower().strip()

    if player and hasattr(player, "write_log"):
        player.write_log(f"[YouTube] Action: {action}")
    _safe_print(f"[YouTube] > Action: {action}  Params: {params}")

    handler = _ACTION_MAP.get(action)
    if handler is None:
        return (
            f"Unknown YouTube action: '{action}'. "
            "Available: play, stop, pause, resume, mute, unmute, summarize, get_info, trending."
        )

    try:
        if action in ("play", "reproducir", "ver", "stop", "detener", "cerrar", "pause", "pausar", "resume", "reanudar", "continuar", "mute", "silenciar", "unmute", "activar_sonido"):
            return handler(params, player) or "Done."
        return handler(params, player, speak) or "Done."
    except Exception as e:
        _safe_print(f"[YouTube] [!] Error in {action}: {e}")
        return f"YouTube {action} failed, sir: {e}"


# ── Plugin entry point (auto-discovered by core/plugin_loader.py) ────────────

def _speaker(player):
    """The `speak` channel, plugin-side."""
    fn = getattr(player, "request_say", None) if player is not None else None
    if not callable(fn):
        return None

    def speak(text: str) -> None:
        try:
            fn(text)
        except Exception:
            pass

    return speak


def run(parameters: dict, player=None, session_memory=None) -> str:
    return youtube_video(parameters, player=player, speak=_speaker(player))


# ── Plugin declaration (auto-discovered by core/plugin_loader.py) ───────────
PLUGIN = {
    "guarded": True,
    "name": "youtube_video",
    "description": (
        "Controla YouTube y reproduce videos directamente en la pantalla/interfaz HUD de JARVIS. "
        "Permite buscar y reproducir cualquier video musical, canción, tráiler o clip directamente en la pantalla integrada "
        "con audio de alta fidelidad, así como pausar, reanudar, detener/cerrar el video, silenciar o activar sonido. "
        "Usa esta herramienta cuando el usuario diga en español o cualquier idioma: "
        "'reproduce el video...', 'pon la canción...', 'pon en youtube...', 'detén el video', 'pausa el video', 'saca el video', etc."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["play", "stop", "pause", "resume", "mute", "unmute", "summarize", "get_info", "trending"],
                "description": "Acción a ejecutar: 'play' (reproducir video en la interfaz de JARVIS), 'stop' (detener y cerrar video), 'pause' (pausar), 'resume' (continuar), 'mute' (silenciar), 'unmute' (activar sonido), 'summarize' (resumen de texto), 'get_info' (metadatos), 'trending' (videos en tendencia)."
            },
            "query": {
                "type": "STRING",
                "description": "Nombre, título, artista o tema a reproducir (ej: 'AC/DC Back in Black', 'Dune trailer oficial', 'musica para concentrarse')."
            },
            "url": {
                "type": "STRING",
                "description": "Enlace directo de YouTube si el usuario lo proporcionó."
            },
            "muted": {
                "type": "BOOLEAN",
                "description": "True para reproducir silenciado, False para reproducir con audio (por defecto False)."
            },
            "browser": {
                "type": "BOOLEAN",
                "description": "True solo si el usuario pide explícitamente abrir en el navegador web externo en vez de la interfaz de JARVIS."
            },
            "save": {
                "type": "BOOLEAN",
                "description": "Guardar resumen en el Bloc de Notas (solo para summarize)."
            },
            "region": {
                "type": "STRING",
                "description": "Código de país para tendencias (ej: 'ES', 'MX', 'US', 'TR')."
            }
        },
        "required": []
    },
}
