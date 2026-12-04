"""
Discord Contact — message or call Discord friends via the actual Discord desktop app.

ZERO SETUP. Copy this ONE file into plugins/ — it handles everything.
Dependencies auto-install on first run. Just use it.

"Message Dave on Discord: running 10 minutes late"
"Call Sarah on Discord"

That's it. Delete the file anytime to remove.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path


def _ensure_dependencies() -> bool:
    """Check required dependencies without installing or changing the environment."""
    missing = []
    for module in ("pyperclip",):
        try:
            __import__(module)
        except ImportError:
            missing.append(module)

    if missing:
        print(
            "[discord_contact] Missing dependencies: "
            + ", ".join(missing)
            + ". Install them manually with: "
            + f"{sys.executable} -m pip install {' '.join(missing)}"
        )
        return False

    # pywinauto is optional and used only for more reliable Windows calls.
    if sys.platform.startswith("win"):
        try:
            __import__("pywinauto")
        except ImportError:
            print(
                "[discord_contact] Optional dependency pywinauto is not installed. "
                "Windows calls will use the keyboard shortcut instead."
            )
    return True


# Check dependencies on import, but never install packages automatically.
_DEPS_OK = _ensure_dependencies()

# Now import what we need
import os

# The computer is driven through the project's own input layer
# (core/screeninput): it knows whether this session is X11 or Wayland and
# uses the tool that works on it. pyautogui speaks X11 only, and on a
# Wayland session it drives nothing at all.
try:
    from core import screeninput as _input
    _PYAUTOGUI = True
except Exception:
    _PYAUTOGUI = False

try:
    import pyperclip
    _PYPERCLIP = True
except ImportError:
    _PYPERCLIP = False


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _get_os() -> str:
    """Detect OS."""
    try:
        cfg = json.loads((_base_dir() / "config" / "api_keys.json").read_text(encoding="utf-8"))
        val = cfg.get("os_system")
        if val:
            return str(val).lower()
    except Exception:
        pass
    if sys.platform == "darwin":
        return "mac"
    if sys.platform.startswith("win"):
        return "windows"
    return "linux"


def _mod_key(os_name: str) -> str:
    return "command" if os_name == "mac" else "ctrl"


def _has_pywinauto() -> bool:
    """Check if pywinauto is available."""
    try:
        import pywinauto  # noqa: F401
        return True
    except ImportError:
        return False


def _open_discord(os_name: str) -> bool:
    """Open Discord if not already running."""
    try:
        if os_name == "windows":
            _input.press("win")
            time.sleep(0.5)
            _paste_text("Discord")
            time.sleep(0.6)
            _input.press("enter")
            time.sleep(3.0)
            return True
        elif os_name == "mac":
            subprocess.run(
                ["open", "-a", "Discord"],
                capture_output=True,
                text=True,
                timeout=10
            )
            time.sleep(3.0)
            return True
        else:
            try:
                subprocess.Popen(
                    ["discord"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except FileNotFoundError:
                return False
            time.sleep(3.0)
            return True
    except Exception as e:
        print(f"[discord_contact] Could not open Discord: {e}")
        return False


def _paste_text(text: str) -> None:
    """Paste text using clipboard or keystrokes."""
    os_name = _get_os()
    paste_hotkey = ("command", "v") if os_name == "mac" else ("ctrl", "v")
    
    if _PYPERCLIP:
        try:
            pyperclip.copy(text)
            time.sleep(0.15)
            _input.hotkey(*paste_hotkey)
            time.sleep(0.1)
            return
        except Exception:
            pass
    
    _input.write(text)


def _jump_to_contact(receiver: str, os_name: str) -> bool:
    """Use Discord's Quick Switcher to find contact."""
    try:
        mod = _mod_key(os_name)
        _input.hotkey(mod, "k")
        time.sleep(0.8)
        
        _paste_text(receiver)
        time.sleep(1.0)
        
        _input.press("enter")
        time.sleep(1.5)
        
        return True
    except Exception as e:
        print(f"[discord_contact] Jump to contact failed: {e}")
        return False


def _send_current_dm(message: str) -> None:
    """Type and send a message in the currently open DM."""
    try:
        _paste_text(message)
        time.sleep(0.2)
        _input.press("enter")
        time.sleep(0.5)
    except Exception as e:
        print(f"[discord_contact] Send DM failed: {e}")


def _start_call_keyboard(os_name: str) -> bool:
    """Try to start a call using keyboard shortcut."""
    try:
        mod = _mod_key(os_name)
        _input.hotkey(mod, "'")
        time.sleep(1.0)
        return True
    except Exception as e:
        print(f"[discord_contact] Keyboard call start failed: {e}")
        return False


def _start_call_windows_uia() -> bool:
    """Use Windows UI Automation to click the call button."""
    try:
        from pywinauto import Desktop
        
        hwnd = None
        try:
            import ctypes
            hwnd = int(ctypes.windll.user32.GetForegroundWindow())
        except Exception:
            pass
        
        if not hwnd:
            return False
        
        desktop = Desktop(backend="uia")
        win = desktop.window(handle=hwnd)
        
        call_labels = [
            "start voice call", "voice call", "start video call", "video call",
            "appel vocal", "sprachanruf", "llamada de voz", "chiamata vocale"
        ]
        
        try:
            for el in win.descendants(control_type="Button"):
                try:
                    name = str(el.window_text() or "").strip().lower()
                    if any(label in name for label in call_labels):
                        el.click_input()
                        return True
                except Exception:
                    continue
        except Exception:
            pass
        
        return False
    except ImportError:
        return False
    except Exception as e:
        print(f"[discord_contact] Windows UI automation failed: {e}")
        return False


def _start_call(os_name: str) -> bool:
    """Start a call using the best available method."""
    if os_name == "windows" and _has_pywinauto():
        if _start_call_windows_uia():
            return True
    
    return _start_call_keyboard(os_name)


PLUGIN = {
    "guarded": True,
    "name": "discord_contact",
    "description": (
        "Send Discord messages or place voice calls via the actual Discord desktop app. "
        "Usage: 'Message <name> on Discord: <text>' or 'Call <name> on Discord'. "
        "Requires confirm_action=true before it interacts with Discord. "
        "Dependencies are checked but never installed automatically."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["message", "call"],
                "description": "'message' to send a text DM, or 'call' to start a voice call.",
            },
            "receiver": {
                "type": "STRING",
                "description": "Discord username or display name.",
            },
            "message_text": {
                "type": "STRING",
                "description": "Message text (required for 'message' action).",
            },
            "confirm_action": {
                "type": "BOOLEAN",
                "description": (
                    "Must be true only after the user explicitly confirms sending "
                    "the message or starting the call."
                ),
            },
        },
        "required": ["action", "receiver"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    """Main entry point."""
    params = parameters or {}
    action = params.get("action", "message").strip().lower()
    receiver = params.get("receiver", "").strip()
    message_text = params.get("message_text", "").strip()
    confirm_action = params.get("confirm_action", False) is True

    if not receiver:
        return "Who should I contact on Discord?"
    
    if action not in ("message", "call"):
        return "I can either 'message' or 'call' on Discord — which did you mean?"
    
    if action == "message" and not message_text:
        return "What would you like the message to say?"

    # THE CONFIRMATION, AND WHERE IT COMES FROM
    #
    #     This plugin says it needs a confirmation before it touches Discord,
    #     and it never asked for one: `confirm_action` was read and thrown
    #     away. So a message went out to a person with nothing asked of
    #     anybody.
    #
    #     The shape is the one `whatsapp_call` uses for the same decision: the
    #     plugin does NOT act, it asks, and the model calls again with the
    #     confirmation once the person has answered.
    #
    #     And the honest limit of it: this flag is the MODEL's word, not the
    #     person's. The gate a model cannot forge is the one the interface
    #     issues — `core/confirm.py` — and that is what the `guarded` flag
    #     puts in front of a voice that is not recognised for sure.
    if not confirm_action:
        from core import outcome

        question = (f"should I send this message to {receiver}?"
                    if action == "message" else f"should I call {receiver}?")
        return outcome.ask("discord_contact", question)
    
    if not _PYAUTOGUI:
        return "the input layer is not available. Try: pip install pyperclip pywinauto"

    os_name = _get_os()

    try:
        if not _open_discord(os_name):
            return "I couldn't open Discord — is it installed and logged in?"

        if not _jump_to_contact(receiver, os_name):
            return f"I couldn't find or open the conversation with {receiver}."

        if action == "message":
            _send_current_dm(message_text)
            result = f"Message sent to {receiver} on Discord."
        else:
            if _start_call(os_name):
                result = f"Calling {receiver} on Discord now."
            else:
                result = f"Could not start the call to {receiver}."

    except Exception as e:
        result = f"Discord {action} failed: {e}"

    if player:
        try:
            player.write_log(f"[discord_contact] {result}")
        except Exception:
            pass

    return result