"""
tools/configure_assistant.py — set the assistant up for one person and one place.

    python tools/configure_assistant.py                     # the defaults below
    python tools/configure_assistant.py --city "Curitiba" --airport "..."
    python tools/configure_assistant.py --show              # what is set now
    python tools/configure_assistant.py --dry-run

WHAT IT SETS, AND WHERE EACH THING LIVES
    The instructions        core/persona.py — the character's wishes. The
                           persona block is written into the conversation's
                           instruction LAST, so it overrides the stock voice
                           and nothing else: the rules about honesty, safety
                           and the untrusted-content boundary stay above it.
    The spoken language     memory/config_manager.py — "speaking_language".
                           The language of the ASSISTANT (what it speaks and
                           what it searches the news in), which is not the
                           language of the menus (core/i18n) and not the
                           language of the interface's locale.
    The clock               memory/config_manager.py — "user_tz_offset_min".
                           Without it the reminders, the routines and the
                           briefing count in UTC, which in Brazil is three
                           hours early.
    The place               memory/memory_manager.py — the identity block.
                           The identity is in EVERY instruction, so the
                           assistant knows where the person is without having
                           to look it up.
    The plugins             memory/config_manager.py — the plugin settings.
                           The plugins that need a location of their own
                           (the aircraft report and the globe) read theirs
                           from there; the globe falls back to the aircraft
                           report's, so one place is enough.

HOW IT WRITES
    Through the app's own APIs — persona.set_aspect(), update_config(),
    update_memory(), save_plugin_config(). Never by writing
    config/api_keys.json by hand: that file holds the API key, and a
    hand-written replacement is how a key gets lost.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT_APP_ROOT = HERE.parent          # the app this tool belongs to


def resolve_root(explicit: str | None) -> Path:
    """Which app is being configured.

    The tool belongs to one copy of J4RV15 but may be pointed at another:
    the installed copy at ~/.local/share/J4RV15/app has the user's key
    and the running instance, and it is the one that matters. The modules are
    imported FROM that root, because the app's own modules know where its own
    config and memory live — configuring the wrong copy is a silent no-op
    that looks like it worked.
    """
    if explicit:
        return Path(explicit).expanduser().resolve()
    if (Path.cwd() / "core" / "persona.py").is_file():
        return Path.cwd().resolve()
    return SCRIPT_APP_ROOT


APP_ROOT = resolve_root(None)


def _use(root: Path) -> None:
    """Put the chosen app's modules first on the path."""
    global APP_ROOT
    APP_ROOT = root
    path = str(root)
    if path in sys.path:
        sys.path.remove(path)
    sys.path.insert(0, path)

# ── the defaults: one person, one place ────────────────────────────────────
DEFAULTS = {
    "city": "Sete Lagoas, Minas Gerais, Brasil",
    "state": "Minas Gerais",
    "country": "Brasil",
    "airport": "Aeroporto Internacional de Belo Horizonte (Confins) — CNF",
    "language_tag": "pt-BR",
    "tz_offset_min": -180,          # America/Sao_Paulo (Brasília time, -03)
}

# The character's wishes. Each one is an ASPECT and HOW; the model reads them
# as standing orders, which is what "always speak Brazilian Portuguese" is.
PERSONA = {
    "language": (
        "sempre em português brasileiro (pt-BR), seja qual for o idioma da "
        "mensagem — pt-BR é o único idioma que fala"
    ),
    "vocabulário": (
        "o vocabulário do Brasil: 'celular' (não 'telemóvel'), 'time' (não "
        "'equipa'), 'ônibus' (não 'autocarro'), 'matemática' (não 'maths'), "
        "'parafuso' (não 'prego'), 'celular' para telemóvel, 'faturar' para "
        "render-se — mas os termos técnicos continuam em inglês, como são "
        "usados por quem trabalha com eles: Download, setup, browser, login, "
        "password, link, file, streaming, deploy, bug, script, build, server, "
        "screenshot, plugin, prompt, token; não os traduza, diga-os em inglês "
        "dentro da frase em português"
    ),
    "morada": (
        "chama-o sempre 'Sir', em inglês, exatamente com essas três letras — "
        "mesmo a falar em português; nunca 'Senhor', 'senhor', 'o senhor' nem "
        "outra forma de tratamento; 'você' é só o pronome normal do "
        "português, nunca um tratamento"
    ),
    "datas e medidas": (
        "datas no formato brasileiro (dd/mm/aaaa), medidas métricas "
        "(km/h, °C, cm), dinheiro em reais (R$) e horas de Brasília"
    ),
}


def say(text: str) -> None:
    print(text, flush=True)


def step(text: str) -> None:
    say(f"\n▶ {text}")


def ok(text: str) -> None:
    say(f"  ✓ {text}")


def warn(text: str) -> None:
    say(f"  ! {text}")


def show() -> None:
    """What is set right now."""
    from core import persona
    from memory import config_manager as CM
    from memory import memory_manager as MM

    say("=== o que está configurado ===")
    say("\npersona (as instruções):")
    items = persona.load()
    if not items:
        say("  (vazia)")
    for item in items:
        say(f"  • {item['aspect']}: {item['how']}")

    data = CM.load_api_keys()
    say(f"\nidioma falado       : {data.get('speaking_language') or '(não definido)'}")
    offset = data.get("user_tz_offset_min")
    say(f"fuso do utilizador  : {offset} min"
        + (f"  ({_tz_label(int(offset))})" if offset is not None else "  (não definido)"))
    say(f"nome do assistente   : {data.get('assistant_name') or 'JARVIS'}")
    say(f"voz                 : {data.get('voice_name') or '(a predefinida)'}")

    memory = MM.load_memory()
    identity = memory.get("identity", {}) or {}
    say("\nidentidade (entra em cada instrução):")
    if not identity:
        say("  (vazia)")
    for key, entry in identity.items():
        value = entry.get("value") if isinstance(entry, dict) else entry
        say(f"  • {key}: {value}")

    plugin_config = data.get("plugin_config") or {}
    say("\ndefinições dos plugins:")
    if not plugin_config:
        say("  (nenhuma)")
    for namespace, values in sorted(plugin_config.items()):
        for key, value in values.items():
            say(f"  • {namespace}.{key} = {value}")


def _tz_label(minutes: int) -> str:
    sign = "+" if minutes >= 0 else "-"
    minutes = abs(minutes)
    return f"UTC{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def apply(city: str, state: str, country: str, airport: str,
          language_tag: str, tz_offset_min: int, dry: bool) -> None:
    from core import persona
    from memory import config_manager as CM
    from memory import memory_manager as MM

    step("As instruções (a persona)")
    for aspect, how in PERSONA.items():
        if dry:
            say(f"  · {aspect}: {how}")
            continue
        items, replaced = persona.set_aspect(aspect, how)
        ok(f"{aspect}" + (f" (substituindo: {replaced['how'][:40]}…)" if replaced else ""))
        note = persona.cut_notice(aspect, how)
        if note:
            warn(f"{aspect}: {note}")
    if dry:
        ok(f"{len(PERSONA)} aspectos definidos")

    step("O idioma falado")
    if dry:
        say(f"  · speaking_language = {language_tag}")
    else:
        CM.save_speaking_language(language_tag)
        ok(f"o assistente fala {language_tag}")

    step("O relógio")
    if dry:
        say(f"  · user_tz_offset_min = {tz_offset_min}")
    else:
        CM.update_config(user_tz_offset_min=int(tz_offset_min))
        ok(f"as horas são as de Brasília ({_tz_label(int(tz_offset_min))})")

    step("O lugar e o aeroporto")
    identity = {
        "city": city,
        "state": state,
        "country": country,
        "airport": airport,
    }
    if dry:
        for key, value in identity.items():
            say(f"  · identity.{key} = {value}")
    else:
        MM.update_memory({"identity": identity})
        for key, value in identity.items():
            ok(f"{key}: {value}")

    step("A localização dos plugins")
    location = city
    for namespace in ("aircraft_report", "planet-watch"):
        if dry:
            say(f"  · {namespace}.location = {location}")
            continue
        try:
            CM.save_plugin_config(namespace, {"location": location})
            ok(f"{namespace}: {location}")
        except Exception as e:
            warn(f"{namespace}: {e}")

    step("O país, para as notícias")
    try:
        from core import region
        country_code = region.home_country()
        say(f"  país lido do sistema: {country_code or '(desconhecido)'}")
        if not country_code:
            warn("o sistema não diz onde o utilizador vive — as notícias "
                 "usarão o país do pedido")
    except Exception as e:
        warn(f"o país não pôde ser lido: {e}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Set the assistant up for one person and one place.")
    parser.add_argument("--root", default=None,
                        help="the app to configure (default: the app this tool "
                             "belongs to, or the one in the current folder)")
    parser.add_argument("--city", default=DEFAULTS["city"])
    parser.add_argument("--state", default=DEFAULTS["state"])
    parser.add_argument("--country", default=DEFAULTS["country"])
    parser.add_argument("--airport", default=DEFAULTS["airport"])
    parser.add_argument("--language", dest="language_tag",
                        default=DEFAULTS["language_tag"],
                        help="the language the assistant speaks")
    parser.add_argument("--tz-offset", dest="tz_offset_min", type=int,
                        default=DEFAULTS["tz_offset_min"],
                        help="minutes from UTC (Brasília is -180)")
    parser.add_argument("--show", action="store_true",
                        help="print what is set and change nothing")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    _use(resolve_root(args.root))
    if args.show:
        show()
        return 0

    say("=== a configurar o JARVIS ===")
    say(f"    app: {APP_ROOT}")
    apply(args.city, args.state, args.country, args.airport,
          args.language_tag, args.tz_offset_min, args.dry_run)
    if args.dry_run:
        say("\n(dry run — nada foi alterado)")
        return 0
    say("\n=== como ficou ===")
    show()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
