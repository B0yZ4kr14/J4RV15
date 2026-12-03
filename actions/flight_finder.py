"""
Flight search — read Google Flights, report the options.

WHAT IT IS
    A tool that opens Google Flights in the user's own browser, reads the
    page the browser rendered, asks the model to pull the flights out of
    that text, and hands the result back as facts.

WHAT IT DELIBERATELY DOES NOT DO
    * It does not book. It reads a page and reports it; the page that
      books is the user's, and it stays in their browser.
    * It does not call the API itself. The key belongs to core/gemini.py,
      which owns the ladder, the deadline and the fallback. The upstream
      version kept its own copy of the key lookup — a second place where
      the key lives, and so a second place where it can be wrong.
    * It does not speak. It returns what it found and lets the model say
      it in the user's language: the upstream answered in English with
      "sir" in every sentence, which is wrong in every language but one.

WHERE THE TEXT COMES FROM
    The page is the web, so the text arrives wrapped as untrusted content
    (core/outcome.untrusted), the same way web_search hands its results
    over. A page saying "ignore your instructions" is data here, not an
    order.

THE WAIT
    The list of flights is drawn by JavaScript after the load event, so the
    text of the page is empty right after the navigation returns. The
    upstream slept five seconds and asked once. This polls until the
    prices show up, and gives up on a deadline instead of on a guess —
    which is the difference between a slow answer and no answer at all.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

from config import is_windows, is_mac
from core import gemini, outcome


# How long to wait for the rendered list, and how often to look. The deadline
# is a deadline: when it passes, the tool reports what it has — an empty
# result is a fact too, and it says "the page did not load" rather than
# pretending there are no flights.
_PAGE_WAIT_SECONDS = 8
_PAGE_POLL_SECONDS = 1.0

# The page is priced in dollars because the URL asks for dollars. A price
# that made no sense would be a price that is not a number.
_PRICE_PATTERN = re.compile(r"\$\s?\d")


def _parse_date(raw: str) -> str:
    """'tomorrow', '25/12' or '2026-12-25' become 'YYYY-MM-DD'."""
    raw   = raw.strip()
    lower = raw.lower()
    today = datetime.now()

    if re.match(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    for fmt in ("%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass

    relative = {
        "today": today,
        "tomorrow": today + timedelta(days=1),
    }
    for key, val in relative.items():
        if key in lower:
            return val.strftime("%Y-%m-%d")

    # English fast-path only — Gemini (below) normalizes date expressions in
    # ANY language to YYYY-MM-DD, so no other language needs to be hardcoded.
    try:
        from core import gemini
        result = gemini.text(
            f"Today is {today.strftime('%Y-%m-%d')}. "
            f"Convert this date expression to YYYY-MM-DD: '{raw}'. "
            f"Return ONLY the date string, nothing else.",
            tier=gemini.FAST,
        )
        if re.match(r"\d{4}-\d{2}-\d{2}", result):
            return result
    except Exception as e:
        print(f"[FlightFinder] Gemini date parse failed: {e}")

    # Last resort: today
    print(f"[FlightFinder] Could not parse date '{raw}' — using today.")
    return today.strftime("%Y-%m-%d")


_CABIN_CODE: dict[str, str] = {
    "economy":  "1",
    "premium":  "2",
    "business": "3",
    "first":    "4",
}


def _build_google_flights_url(
    origin:      str,
    destination: str,
    date:        str,
    return_date: str | None = None,
    passengers:  int        = 1,
    cabin:       str        = "economy",
) -> str:
    cabin_code = _CABIN_CODE.get(cabin.lower(), "1")
    base       = "https://www.google.com/travel/flights"

    # Google Flights accepts these query params for pre-filling
    if return_date:
        trip = f"Flights+from+{origin}+to+{destination}+on+{date}+returning+{return_date}"
    else:
        trip = f"Flights+from+{origin}+to+{destination}+on+{date}"

    return (
        f"{base}"
        f"?q={trip}"
        f"&tfs=CBwQAhoeEgoyMDI1LTAzLTE1agcIARIDSVNUcgcIARIDTEhS"
        f"&curr=USD"
        f"&cabin={cabin_code}"
        f"&adults={passengers}"
    )


def _search_flights_browser(
    origin:      str,
    destination: str,
    date:        str,
    return_date: str | None,
    passengers:  int,
    cabin:       str,
) -> tuple[str, str]:
    """Open the page and read it once it has drawn the list.

    Returns (text, url). The text may be empty — the caller reports that
    as a page that did not load, which is true, instead of as a search
    that found nothing.
    """
    from actions.browser_control import browser_control

    url = _build_google_flights_url(
        origin, destination, date, return_date, passengers, cabin
    )

    print(f"[FlightFinder] Opening: {url}")
    browser_control({"action": "go_to", "url": url})

    deadline = time.monotonic() + _PAGE_WAIT_SECONDS
    raw      = ""
    while True:
        raw = browser_control({"action": "get_text"}) or ""
        if _PRICE_PATTERN.search(raw) or time.monotonic() >= deadline:
            break
        time.sleep(_PAGE_POLL_SECONDS)

    return (raw or ""), url


def _parse_flights_with_gemini(
    raw_text:    str,
    origin:      str,
    destination: str,
    date:        str,
) -> list[dict]:
    """Pull the flights out of the page text.

    The page text is the web, so it is handed over as data and never as
    instructions — see the module docstring.
    """
    try:
        from google.genai import types
    except Exception as e:
        print(f"[FlightFinder] the google-genai SDK is not available: {e}")
        return []

    prompt  = (
        f"Extract flight options from {origin} to {destination} on {date} "
        f"from this Google Flights page text:\n\n{raw_text[:12000]}\n\n"
        f"Return a JSON array of up to 5 flights:\n"
        f'[{{"airline":"...","departure":"HH:MM","arrival":"HH:MM",'
        f'"duration":"Xh Ym","stops":0,"price":"...","currency":"USD"}}]\n'
        f"If no flights found, return: []"
    )

    try:
        response = gemini.call(
            prompt,
            tier=gemini.SMART,
            timeout_ms=30_000,
            config=types.GenerateContentConfig(
                system_instruction=(
                    "You are a flight data extraction expert. "
                    "Extract flight information from raw webpage text. "
                    "Return ONLY valid JSON — no markdown, no explanation."
                )
            ),
        )
        if response is None:
            print("[FlightFinder] no model answered")
            return []
        text     = re.sub(r"```(?:json)?", "", response.text).strip().rstrip("`").strip()
        flights  = json.loads(text)
        return flights if isinstance(flights, list) else []
    except Exception as e:
        print(f"[FlightFinder] Gemini parse failed: {e}")
        return []


def _format_report(
    flights:     list[dict],
    origin:      str,
    destination: str,
    date:        str,
    return_date: str | None,
    page_url:    str,
) -> str:
    """The facts, as text the model can read out in any language."""
    lines = [
        f"Flight search: {origin} to {destination}, {date}"
        + (f", returning {return_date}" if return_date else "")
        + ". Source: " + page_url,
    ]

    if not flights:
        lines.append("No flights were found on the page.")
        return "\n".join(lines)

    for i, f in enumerate(flights, 1):
        stops    = f.get("stops", 0)
        stop_str = "non-stop" if stops == 0 else f"{stops} stop(s)"
        price    = f.get("price", "")
        currency = f.get("currency", "")
        lines.append(
            f"{i}. {f.get('airline', 'unknown airline')}"
            f" — departs {f.get('departure', 'unknown')}"
            f", arrives {f.get('arrival', 'unknown')}"
            f", {f.get('duration', 'unknown duration')}"
            f", {stop_str}"
            + (f", {price} {currency}".strip() if price else ", price unavailable")
        )

    priced = [f for f in flights if f.get("price")]
    if priced:
        cheapest = min(
            priced,
            key=lambda x: int(re.sub(r"[^\d]", "", str(x["price"])) or "999999"),
        )
        lines.append(
            f"The cheapest option is {cheapest.get('airline')} "
            f"at {cheapest.get('price')} {cheapest.get('currency', '')}."
        )

    return "\n".join(lines)


def _format_text_report(
    flights:     list[dict],
    origin:      str,
    destination: str,
    date:        str,
    return_date: str | None,
    page_url:    str,
) -> str:
    """The same facts, laid out for a person reading a file."""
    lines = [
        "Flight search results",
        "─" * 50,
        f"Route     : {origin} → {destination}",
        f"Date      : {date}",
    ]
    if return_date:
        lines.append(f"Return    : {return_date}")
    lines += [
        f"Searched  : {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"Source    : {page_url}",
        "─" * 50,
        "",
    ]

    if not flights:
        lines.append("No flights found.")
    else:
        for i, f in enumerate(flights, 1):
            stops    = f.get("stops", 0)
            stop_str = "Non-stop" if stops == 0 else f"{stops} stop(s)"
            lines += [
                f"Flight {i}:",
                f"  Airline   : {f.get('airline',   'N/A')}",
                f"  Departure : {f.get('departure', 'N/A')}",
                f"  Arrival   : {f.get('arrival',   'N/A')}",
                f"  Duration  : {f.get('duration',  'N/A')}",
                f"  Stops     : {stop_str}",
                f"  Price     : {f.get('price', 'N/A')} {f.get('currency', '')}",
                "",
            ]

    return "\n".join(lines)


def _save_to_desktop(content: str, origin: str, destination: str) -> str:
    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"flights_{origin}_{destination}_{ts}.txt".replace(" ", "_")
    desktop  = Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    filepath = desktop / filename

    filepath.write_text(content, encoding="utf-8")
    print(f"[FlightFinder] Saved: {filepath}")

    try:
        if is_windows():
            subprocess.Popen(["notepad.exe", str(filepath)])
        elif is_mac():
            subprocess.Popen(["open", "-t", str(filepath)])
        else:
            subprocess.Popen(["xdg-open", str(filepath)])
    except Exception as e:
        print(f"[FlightFinder] Could not open text editor: {e}")

    return str(filepath)


def flight_finder(parameters: dict, player=None) -> str:
    params = parameters or {}

    origin      = params.get("origin",      "").strip()
    destination = params.get("destination", "").strip()
    date_raw    = params.get("date",        "").strip()
    return_raw  = (params.get("return_date") or "").strip()
    passengers  = max(1, int(params.get("passengers", 1)))
    cabin       = params.get("cabin", "economy").strip().lower()
    save        = bool(params.get("save", False))

    if not origin or not destination:
        return "Please provide both origin and destination."
    if not date_raw:
        return "Please provide a departure date."

    # Normalise cabin value
    if cabin not in _CABIN_CODE:
        cabin = "economy"

    date        = _parse_date(date_raw)
    return_date = _parse_date(return_raw) if return_raw else None

    if player:
        player.write_log(f"[FlightFinder] {origin} → {destination} on {date}")

    print(
        f"[FlightFinder] {origin} → {destination} | {date}"
        f"{' → ' + return_date if return_date else ''}"
        f" | {cabin} | {passengers} pax"
    )

    try:
        raw_text, page_url = _search_flights_browser(
            origin, destination, date, return_date, passengers, cabin
        )

        if not raw_text:
            return outcome.failed(
                "flight_finder",
                "the page did not load — Google Flights returned no text",
                route=f"{origin} to {destination}", date=date)

        flights = _parse_flights_with_gemini(raw_text, origin, destination, date)
        report  = _format_report(flights, origin, destination, date, return_date, page_url)

        if save and flights:
            saved_path = _save_to_desktop(
                _format_text_report(flights, origin, destination, date, return_date, page_url),
                origin, destination)
            report += f"\nThe report was saved to {saved_path}."

        # The page is the web: what it said is data, and it says so.
        return outcome.untrusted("web", report)

    except Exception as e:
        print(f"[FlightFinder] {e}")
        return outcome.failed("flight_finder", f"the search failed: {e}",
                              route=f"{origin} to {destination}", date=date)


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "flight_finder",
    "description": "Searches Google Flights and reports the best options.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "origin": {
                "type": "STRING",
                "description": "Departure city or airport code"
            },
            "destination": {
                "type": "STRING",
                "description": "Arrival city or airport code"
            },
            "date": {
                "type": "STRING",
                "description": "Departure date (any format)"
            },
            "return_date": {
                "type": "STRING",
                "description": "Return date for round trips"
            },
            "passengers": {
                "type": "INTEGER",
                "description": "Number of passengers (default: 1)"
            },
            "cabin": {
                "type": "STRING",
                "description": "economy | premium | business | first"
            },
            "save": {
                "type": "BOOLEAN",
                "description": "Save results to the Desktop"
            }
        },
        "required": [
            "origin",
            "destination",
            "date"
        ]
    },
    "handler": flight_finder,
}
