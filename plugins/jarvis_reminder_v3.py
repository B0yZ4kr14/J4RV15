"""
JARVIS Reminder — persistent reminders with a desktop task popup and spoken alert.

Copy this file into Mark57/plugins/ and restart JARVIS.

Example:
  "Remind me to call Mami on WhatsApp in 10 minutes."

The AI should call this plugin with:
  {"action":"create","task":"Call Mami on WhatsApp","delay_seconds":600}

Other actions:
  {"action":"list"}
  {"action":"cancel","reminder_id":"..."}
  {"action":"snooze","reminder_id":"...","delay_seconds":300}

Reminders are stored in plugins/reminders.json (or the plugin folder if needed).
The background checker runs while the Mark57 process is running. Due reminders
are shown in a desktop popup and spoken using Windows SAPI on Windows.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

_LOCK = threading.RLock()
_STOP = threading.Event()
_WORKER_STARTED = False
_POLL_SECONDS = 1.0
PLUGIN_DIR = Path(__file__).resolve().parent
DATA_FILE = PLUGIN_DIR / "reminders.json"


def _load() -> list[dict]:
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        items = data.get("reminders", []) if isinstance(data, dict) else []
        return [x for x in items if isinstance(x, dict)]
    except FileNotFoundError:
        return []
    except Exception as exc:
        print(f"[jarvis_reminder] Could not read reminders: {exc}")
        return []


def _save(items: list[dict]) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = DATA_FILE.with_suffix(".json.tmp")
    temp.write_text(json.dumps({"reminders": items}, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, DATA_FILE)


def _speak(message: str) -> None:
    """Use Windows built-in speech; safely fall back to the Mark57 log."""
    if platform.system() == "Windows":
        # SAPI is built into Windows; no Python package or API key is needed.
        escaped = message.replace("'", "''")
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Speak('{escaped}')"
        )
        try:
            subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return
        except Exception as exc:
            print(f"[jarvis_reminder] Speech failed: {exc}")
    print(f"[JARVIS REMINDER] {message}")


def _show_popup(task: str, reminder_id: str) -> None:
    """Show a small native desktop window. It runs separately from the scheduler."""
    def show():
        try:
            import tkinter as tk
            root = tk.Tk()
            root.title("JARVIS Reminder")
            root.attributes("-topmost", True)
            root.resizable(False, False)
            root.configure(bg="#101820")
            root.geometry("420x190")
            title = tk.Label(root, text="JARVIS REMINDER", font=("Segoe UI", 11, "bold"),
                             fg="#54d6ff", bg="#101820")
            title.pack(pady=(18, 8))
            message = tk.Label(root, text="Kamilo, sir, it's time for your task.",
                               font=("Segoe UI", 13, "bold"), fg="white", bg="#101820")
            message.pack(pady=4)
            detail = tk.Label(root, text=task, font=("Segoe UI", 11), fg="#d4e2ea",
                              bg="#101820", wraplength=370, justify="center")
            detail.pack(pady=8)
            button = tk.Button(root, text="Dismiss", command=root.destroy,
                               bg="#176b87", fg="white", activebackground="#2386a5",
                               relief="flat", padx=18, pady=6)
            button.pack(pady=(4, 12))
            root.bind("<Return>", lambda _event: root.destroy())
            root.mainloop()
        except Exception as exc:
            print(f"[jarvis_reminder] Popup unavailable: {exc}. Task: {task}")
    threading.Thread(target=show, name=f"reminder-popup-{reminder_id}", daemon=True).start()


def _deliver(reminder: dict) -> None:
    task = str(reminder.get("task", "your task"))
    message = f"Kamilo, sir, it's time for your task: {task}"
    _show_popup(task, str(reminder.get("id", "")))
    _speak(message)


def _scheduler() -> None:
    while not _STOP.is_set():
        now = time.time()
        due = []
        with _LOCK:
            items = _load()
            changed = False
            for item in items:
                if item.get("status") == "pending":
                    try:
                        if float(item.get("due_at", 0)) <= now:
                            item["status"] = "delivered"
                            item["delivered_at"] = now
                            due.append(dict(item))
                            changed = True
                    except (TypeError, ValueError):
                        item["status"] = "error"
                        changed = True
            if changed:
                _save(items)
        for item in due:
            _deliver(item)
        _STOP.wait(_POLL_SECONDS)


def _start_worker() -> None:
    global _WORKER_STARTED
    with _LOCK:
        if not _WORKER_STARTED:
            thread = threading.Thread(target=_scheduler, name="jarvis-reminder-scheduler", daemon=True)
            thread.start()
            _WORKER_STARTED = True


def _format_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().strftime("%a %b %d, %I:%M:%S %p")


# Start the scheduler as soon as Mark57 imports the plugin, so saved reminders
# resume after a restart without requiring another reminder command.
_start_worker()


PLUGIN = {
    "guarded": True,
    "name": "jarvis_reminder",
    "description": (
        "Create, list, cancel, and snooze persistent reminders. "
        "For 'remind me to call Mami on WhatsApp in 10 minutes', call action=create, "
        "task='Call Mami on WhatsApp', delay_seconds=600. "
        "At the due time JARVIS displays the exact task in a desktop popup and announces it aloud. "
        "Use delay_seconds for relative times; use remind_at as a local ISO datetime for exact times."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["create", "list", "cancel", "snooze"],
                "description": "Create a reminder, list pending reminders, cancel one, or snooze one.",
            },
            "task": {
                "type": "STRING",
                "description": "The complete task text to display and speak when the reminder is due.",
            },
            "delay_seconds": {
                "type": "INTEGER",
                "description": "Seconds from now until the reminder. Example: 10 minutes = 600.",
            },
            "remind_at": {
                "type": "STRING",
                "description": "Optional local ISO datetime, e.g. 2026-10-03T17:30:00. Use instead of delay_seconds.",
            },
            "reminder_id": {
                "type": "STRING",
                "description": "ID returned when the reminder was created; required for cancel and snooze.",
            },
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action", "create")).strip().lower()
    _start_worker()

    if action == "create":
        task = str(params.get("task", "")).strip()
        if not task:
            return "What task should I remind you about?"
        remind_at = params.get("remind_at")
        try:
            if remind_at:
                due = datetime.fromisoformat(str(remind_at)).astimezone().timestamp()
            else:
                delay = float(params.get("delay_seconds", 0))
                if delay <= 0:
                    return "Please specify a reminder time in the future."
                due = time.time() + delay
        except (TypeError, ValueError, OverflowError):
            return "I couldn't understand that reminder time. Please try again."
        if due <= time.time():
            return "That time has already passed. Please choose a future time."
        reminder_id = uuid.uuid4().hex[:8]
        item = {
            "id": reminder_id,
            "task": task,
            "due_at": due,
            "due_local": _format_time(due),
            "created_at": time.time(),
            "status": "pending",
        }
        with _LOCK:
            items = _load()
            items.append(item)
            _save(items)
        return f"Certainly, Kamilo, sir. I'll remind you to {task} at {_format_time(due)}. Reminder ID: {reminder_id}."

    if action == "list":
        with _LOCK:
            items = _load()
        pending = [x for x in items if x.get("status") == "pending"]
        if not pending:
            return "You have no pending reminders, Kamilo, sir."
        lines = [f"{x.get('id')} — {x.get('task')} — {_format_time(float(x.get('due_at', 0)))}"
                 for x in sorted(pending, key=lambda x: float(x.get("due_at", 0)))]
        return "Your pending reminders, Kamilo, sir:\n" + "\n".join(lines)

    if action in ("cancel", "snooze"):
        reminder_id = str(params.get("reminder_id", "")).strip()
        if not reminder_id:
            return "Please specify the reminder ID. I can list your reminders."
        with _LOCK:
            items = _load()
            target = next((x for x in items if str(x.get("id")) == reminder_id and x.get("status") == "pending"), None)
            if target is None:
                return f"I couldn't find a pending reminder with ID {reminder_id}."
            if action == "cancel":
                target["status"] = "cancelled"
                _save(items)
                return f"Reminder cancelled: {target.get('task')}."
            try:
                delay = float(params.get("delay_seconds", 300))
                if delay <= 0:
                    return "Snooze duration must be greater than zero."
                target["due_at"] = time.time() + delay
                target["due_local"] = _format_time(target["due_at"])
                _save(items)
                return f"Snoozed: {target.get('task')} until {_format_time(target['due_at'])}."
            except (TypeError, ValueError):
                return "I couldn't understand the snooze duration."

    return "I can create, list, cancel, or snooze reminders."
