"""Preview bundles of the assistant's real state.

A preview is what the harness shows an agent before it acts: a truthful
snapshot of the thing the agent is about to change. For the assistant that
thing is its own state — is it running, is the brake on, what can it do, what
did it do.

WHAT THIS IS NOT
    It is not a screenshot. The assistant's window is a Qt surface, and
    scraping it would give a picture of a picture. Everything in a bundle is
    read from the assistant's own modules and files, so what the agent sees is
    the state, not a rendering of the state.

THE PROTOCOL
    Bundles follow `preview-bundle/v1` (the shared protocol of the
    CLI-Anything harnesses): a manifest, a summary, and artifacts. The
    producer is this CLI (`cli-anything-j4rv15 preview ...`); the reader is
    `cli-hub previews ...`, which only looks.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..utils import j4rv15_backend
from . import catalog, session

PROTOCOL_VERSION = "preview-bundle/v1"
SOFTWARE = "j4rv15"

RECIPES = {
    "quick": "The assistant's state: running, brake, counts.",
    "full": "Everything the quick recipe has, plus the catalogue and the audit tail.",
}


def preview_root() -> Path:
    """Where the bundles live: `$XDG_STATE_HOME/j4rv15/harness/previews`."""
    return session.state_root() / "harness" / "previews"


def _bundle_id(recipe: str, payload: bytes) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    digest = hashlib.sha256(payload).hexdigest()[:8]
    return f"{stamp}_{digest}_{recipe}"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def capture(app_root: Path, backend: j4rv15_backend.Backend, recipe: str = "quick",
            command: str = "") -> dict[str, Any]:
    """Publish a preview bundle of the assistant's real state."""
    if recipe not in RECIPES:
        raise ValueError(f"unknown recipe '{recipe}'; known: {', '.join(sorted(RECIPES))}")

    status = backend.status()
    brake = backend.brake_status()
    artifacts: list[dict[str, Any]] = []

    def artifact(name: str, kind: str, data: Any) -> Any:
        artifacts.append(
            {"artifact_id": name, "role": name, "kind": kind, "path": f"artifacts/{name}.json"}
        )
        return data

    status_data = artifact("status", "json", status)
    brake_data = artifact("brake", "json", brake)

    catalog_data = None
    audit_data = None
    if recipe == "full":
        catalog_data = artifact("catalog", "json", catalog.load_catalog(app_root))
        audit_data = artifact("audit", "json", backend.audit(limit=20))

    summary = {
        "software": SOFTWARE,
        "recipe": recipe,
        "created_at": _now(),
        "running": status.get("running", False),
        "pids": status.get("pids", []),
        "brake_engaged": brake.get("stopped", False),
        "tool_count": (catalog_data or {}).get("counts", {}).get("total"),
        "audit_entries": len(audit_data or []),
        "session": session.summary(),
    }
    artifact("summary", "json", summary)

    payload = json.dumps(summary, sort_keys=True).encode("utf-8")
    bundle_id = _bundle_id(recipe, payload)
    bundle_dir = preview_root() / bundle_id
    bundle_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / "artifacts").mkdir(exist_ok=True)

    for name, data in (
        ("status", status_data),
        ("brake", brake_data),
        ("catalog", catalog_data),
        ("audit", audit_data),
    ):
        if data is None:
            continue
        (bundle_dir / "artifacts" / f"{name}.json").write_text(
            json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
        )

    manifest = {
        "protocol_version": PROTOCOL_VERSION,
        "bundle_id": bundle_id,
        "bundle_kind": "capture",
        "software": SOFTWARE,
        "recipe": recipe,
        "status": "ok",
        "created_at": _now(),
        "generator": {
            "entry_point": "cli-anything-j4rv15",
            "harness_version": _version(),
            "command": command or "cli-anything-j4rv15 preview capture",
            "backend": "the assistant's own modules",
        },
        "source": {
            "app_root": str(app_root),
            "project_fingerprint": "sha256:" + hashlib.sha256(str(app_root).encode()).hexdigest()[:16],
            "session_id": bundle_id,
        },
        "context": {
            "running": status.get("running", False),
            "brake_engaged": brake.get("stopped", False),
        },
        "metrics": {
            "tools": summary.get("tool_count"),
            "audit_entries": summary.get("audit_entries"),
        },
        "artifacts": artifacts,
        "summary_path": "artifacts/summary.json",
    }
    (bundle_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (bundle_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return {"bundle_id": bundle_id, "path": str(bundle_dir), "manifest": manifest, "summary": summary}


def _version() -> str:
    try:
        from .. import __version__

        return __version__
    except Exception:  # noqa: BLE001
        return "0.0.0"


def list_bundles() -> list[dict[str, Any]]:
    """Every bundle published so far, newest first.

    The order is by when the bundle was WRITTEN, not by its name: the id
    carries a timestamp with second resolution, so two bundles published in
    the same second would otherwise be ordered by their hash — which says
    nothing about which came first.
    """
    root = preview_root()
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    directories = []
    for directory in root.iterdir():
        if not directory.is_dir():
            continue
        try:
            mtime = directory.stat().st_mtime
        except OSError:
            mtime = 0.0
        directories.append((mtime, directory.name, directory))
    for mtime, name, directory in sorted(directories, reverse=True):
        manifest_path = directory / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append(
            {
                "bundle_id": manifest.get("bundle_id", name),
                "recipe": manifest.get("recipe", ""),
                "created_at": manifest.get("created_at", ""),
                "written_at": mtime,
                "path": str(directory),
            }
        )
    return out


def latest() -> dict[str, Any] | None:
    bundles = list_bundles()
    return bundles[0] if bundles else None


def status() -> dict[str, Any]:
    """A cheap introspection call: what was published, and when."""
    bundles = list_bundles()
    return {
        "protocol_version": PROTOCOL_VERSION,
        "bundles": len(bundles),
        "last": bundles[0] if bundles else None,
        "recipes": {name: RECIPES[name] for name in sorted(RECIPES)},
        "root": str(preview_root()),
    }
