"""
_gods_eye_view.py — Tactical 3D Geospatial Reconnaissance Viewport for JARVIS.

Integrates CesiumJS 3D engine with Shadowbroker OSINT telemetry:
- Optical Scope with vignette lens feathering
- Top Secret KH-11 reconnaissance satellite HUD styling
- 3D flight vectors, spy satellite orbits, and CCTV/ALPR camera pins
- Tactical visual presets: NORMAL, FLIR (Thermal), NVG (Night Vision), CRT Terminal
- Mounts directly into JARVIS's HUD via QWebEngineView + QWebChannel
"""

from __future__ import annotations

import json
import math
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QPointF, QRect, Qt, QTimer, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QWidget

try:
    from plugins import _planet_view as pv
except ImportError:
    import _planet_view as pv  # type: ignore

_reported: set = set()


def _once(where: str, exc: BaseException) -> None:
    key = f"{where}:{type(exc).__name__}"
    if key not in _reported:
        _reported.add(key)
        try:
            print(f"[gods_eye] {where}: {type(exc).__name__}: {exc}")
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# HTML / CesiumJS 3D Tactical Interface Template
# ─────────────────────────────────────────────────────────────────────────────

_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no">
<title>GOD'S EYE VIEW — TACTICAL 3D RECON</title>
<script src="https://cesium.com/downloads/cesiumjs/releases/1.120/Build/Cesium/Cesium.js"></script>
<link href="https://cesium.com/downloads/cesiumjs/releases/1.120/Build/Cesium/Widgets/widgets.css" rel="stylesheet">
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; }
  html, body { width: 100%; height: 100%; overflow: hidden; background: #03070b; font-family: 'Consolas', 'Courier New', monospace; color: #a4c9db; }

  #cesiumContainer {
    position: absolute;
    top: 0; left: 0; width: 100%; height: 100%;
    z-index: 1;
    transition: filter 0.3s ease;
  }

  /* Optical Scope Vignette Mask */
  #scopeOverlay {
    position: absolute;
    top: 0; left: 0; width: 100%; height: 100%;
    z-index: 5;
    pointer-events: none;
    background: radial-gradient(ellipse 70% 80% at 50% 50%, rgba(0,0,0,0) 65%, rgba(3,7,11,0.85) 88%, rgba(3,7,11,0.98) 100%);
  }

  /* Visual Post-Processing Filters */
  body.mode-flir #cesiumContainer {
    filter: contrast(180%) brightness(115%) invert(100%) hue-rotate(180deg) saturate(180%);
  }
  body.mode-flir #scopeOverlay {
    background: radial-gradient(ellipse 70% 80% at 50% 50%, rgba(20,5,0,0) 65%, rgba(40,10,0,0.88) 88%, rgba(25,5,0,0.98) 100%);
  }

  body.mode-nvg #cesiumContainer {
    filter: contrast(160%) brightness(130%) sepia(100%) hue-rotate(85deg) saturate(350%);
  }
  body.mode-nvg #scopeOverlay {
    background: radial-gradient(ellipse 70% 80% at 50% 50%, rgba(0,25,5,0) 65%, rgba(0,20,5,0.9) 88%, rgba(0,15,3,0.99) 100%);
  }

  body.mode-crt #cesiumContainer {
    filter: contrast(140%) brightness(110%) sepia(30%) hue-rotate(150deg);
  }
  body.mode-crt::after {
    content: " ";
    position: absolute; top: 0; left: 0; bottom: 0; right: 0;
    background: linear-gradient(rgba(18, 16, 16, 0) 50%, rgba(0, 0, 0, 0.25) 50%), linear-gradient(90deg, rgba(255, 0, 0, 0.06), rgba(0, 255, 0, 0.02), rgba(0, 0, 255, 0.06));
    z-index: 20; background-size: 100% 3px, 6px 100%; pointer-events: none;
  }

  /* HUD Graphics & Framing */
  .hud-element { position: absolute; z-index: 10; pointer-events: auto; }

  /* Header */
  .header-left { top: 22px; left: 26px; }
  .header-title {
    font-size: 20px; font-weight: 800; letter-spacing: 5px; color: #eaf6ff;
    display: flex; align-items: center; gap: 10px;
    text-shadow: 0 0 10px rgba(56, 214, 255, 0.6);
  }
  .header-title span.globe-icon { color: #38d6ff; animation: pulse 2s infinite; }
  .header-sub { font-size: 10px; letter-spacing: 3px; color: #5b7f94; margin-top: 4px; }
  .header-security {
    font-size: 11px; letter-spacing: 1.5px; color: #38d6ff; margin-top: 14px;
    background: rgba(3, 15, 25, 0.7); padding: 4px 8px; border-left: 2px solid #38d6ff; display: inline-block;
  }
  .header-status { font-size: 13px; font-weight: 700; color: #22e38c; margin-top: 5px; }

  /* Top Center Live Pill */
  .top-center {
    top: 20px; left: 50%; transform: translateX(-50%);
    display: flex; flex-direction: column; align-items: center; gap: 6px;
  }
  .live-pill {
    background: rgba(3, 14, 24, 0.85); border: 1px solid rgba(56, 214, 255, 0.35);
    border-radius: 4px; padding: 5px 14px; font-size: 11px; letter-spacing: 1.5px;
    color: #eaf6ff; display: flex; align-items: center; gap: 8px;
    box-shadow: 0 4px 15px rgba(0,0,0,0.5);
  }
  .dot-live { width: 7px; height: 7px; border-radius: 50%; background: #22e38c; box-shadow: 0 0 8px #22e38c; }
  .pill-sync { font-size: 9px; letter-spacing: 2px; color: #38d6ff; text-transform: uppercase; }

  /* Reticle Center Marks */
  .center-reticle {
    position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
    width: 60px; height: 60px; pointer-events: none; z-index: 6;
  }
  .reticle-corner { position: absolute; width: 12px; height: 12px; border: 1.5px solid rgba(56, 214, 255, 0.5); }
  .reticle-tl { top: 0; left: 0; border-right: none; border-bottom: none; }
  .reticle-tr { top: 0; right: 0; border-left: none; border-bottom: none; }
  .reticle-bl { bottom: 0; left: 0; border-right: none; border-top: none; }
  .reticle-br { bottom: 0; right: 0; border-left: none; border-top: none; }
  .reticle-cross {
    position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
    width: 6px; height: 6px; background: rgba(56, 214, 255, 0.7); border-radius: 50%;
  }

  /* Telemetry Corners */
  .telemetry-bl {
    bottom: 24px; left: 30px; font-size: 11px; letter-spacing: 1.2px; line-height: 1.6;
    color: #7296ab; background: rgba(3, 10, 18, 0.7); padding: 8px 12px;
    border-left: 2px solid #38d6ff; border-radius: 2px;
  }
  .telemetry-bl b { color: #eaf6ff; font-weight: 600; }

  .telemetry-br {
    bottom: 24px; right: 30px; text-align: right; font-size: 11px; letter-spacing: 1.2px;
    line-height: 1.6; color: #7296ab; background: rgba(3, 10, 18, 0.7); padding: 8px 12px;
    border-right: 2px solid #38d6ff; border-radius: 2px;
  }
  .telemetry-br b { color: #eaf6ff; font-weight: 600; }

  /* Tactical Controls Panel (Right) */
  .panel-right {
    top: 90px; right: 26px; width: 230px;
    background: rgba(3, 12, 20, 0.85); border: 1px solid rgba(56, 214, 255, 0.28);
    border-radius: 6px; padding: 14px; backdrop-filter: blur(10px);
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.6);
  }
  .panel-title {
    font-size: 11px; font-weight: 700; letter-spacing: 2px; color: #38d6ff;
    padding-bottom: 8px; border-bottom: 1px solid rgba(56, 214, 255, 0.2); margin-bottom: 12px;
    display: flex; justify-content: space-between; align-items: center;
  }
  .control-group { margin-bottom: 12px; }
  .control-label { font-size: 10px; letter-spacing: 1.2px; color: #8ba8bb; margin-bottom: 5px; display: flex; justify-content: space-between; }
  .btn-row { display: flex; gap: 5px; margin-top: 4px; }
  .btn-tac {
    flex: 1; background: rgba(8, 24, 38, 0.8); border: 1px solid rgba(56, 214, 255, 0.3);
    color: #b7d6e8; padding: 5px 8px; font-size: 10px; font-family: inherit;
    cursor: pointer; border-radius: 3px; transition: all 0.2s;
  }
  .btn-tac:hover { background: rgba(56, 214, 255, 0.25); color: #fff; }
  .btn-tac.active { background: #38d6ff; color: #03070b; font-weight: bold; border-color: #38d6ff; }

  .slider-tac {
    width: 100%; -webkit-appearance: none; height: 4px; background: rgba(56, 214, 255, 0.25);
    border-radius: 2px; outline: none; margin-top: 4px;
  }
  .slider-tac::-webkit-slider-thumb {
    -webkit-appearance: none; width: 12px; height: 12px; border-radius: 50%;
    background: #38d6ff; cursor: pointer; box-shadow: 0 0 6px #38d6ff;
  }

  /* Bottom Controls Dock */
  .dock-bottom {
    bottom: 24px; left: 50%; transform: translateX(-50%);
    background: rgba(3, 14, 24, 0.9); border: 1px solid rgba(56, 214, 255, 0.3);
    border-radius: 8px; padding: 6px 16px; display: flex; align-items: center; gap: 14px;
  }
  .dock-btn {
    background: transparent; border: none; color: #9bbcd0; font-family: inherit; font-size: 11px;
    letter-spacing: 1.5px; cursor: pointer; display: flex; align-items: center; gap: 6px;
    padding: 4px 8px; border-radius: 4px; transition: all 0.2s;
  }
  .dock-btn:hover { color: #38d6ff; background: rgba(56, 214, 255, 0.1); }
  .dock-btn.active { color: #22e38c; font-weight: bold; }

  /* Cesium Chrome Cleared */
  .cesium-viewer-bottom, .cesium-viewer-toolbar, .cesium-viewer-animationContainer, .cesium-viewer-timelineContainer { display: none !important; }

  @keyframes pulse {
    0% { transform: scale(1); opacity: 1; }
    50% { transform: scale(1.1); opacity: 0.7; }
    100% { transform: scale(1); opacity: 1; }
  }
</style>
</head>
<body class="mode-normal">

<div id="cesiumContainer"></div>
<div id="scopeOverlay"></div>

<!-- Reticle Center -->
<div class="center-reticle">
  <div class="reticle-corner reticle-tl"></div>
  <div class="reticle-corner reticle-tr"></div>
  <div class="reticle-corner reticle-bl"></div>
  <div class="reticle-corner reticle-br"></div>
  <div class="reticle-cross"></div>
</div>

<!-- Header -->
<div class="hud-element header-left">
  <div class="header-title">
    <span class="globe-icon">◉</span> OJO DE DIOS // JARVIS
  </div>
  <div class="header-sub">SISTEMA TÁCTICO GEOESPACIAL // RECONOCIMIENTO GLOBAL</div>
  <div class="header-security">ALTO SECRETO // JARVIS OSINT // KH11-RECON</div>
  <div class="header-status" id="statusSummary">MODO VISUAL NORMAL — VIGILANCIA ACTIVA</div>
</div>

<!-- Top Center Live Pill -->
<div class="hud-element top-center">
  <div class="live-pill">
    <div class="dot-live"></div>
    <span>FEEDS OSINT EN VIVO // ALPR · ADS-B · TLE · AIS</span>
  </div>
  <div class="pill-sync" id="syncStatus">SENSORES EN TIEMPO REAL CONECTADOS</div>
</div>

<!-- Telemetry Bottom Left -->
<div class="hud-element telemetry-bl">
  <div>MGRS: <b id="mgrsText">14R PU 2090 4883</b></div>
  <div>COORD: <b id="coordsText">30°15'44.75"N 097°44'35.48"W</b></div>
  <div>HORA ZULU: <b id="zuluText">00:00:00Z</b></div>
</div>

<!-- Telemetry Bottom Right -->
<div class="hud-element telemetry-br">
  <div>GSD: <b id="gsdText">0.33M</b> &nbsp; NIIRS: <b id="niirsText">6.5</b></div>
  <div>ALT: <b id="altText">420M</b> &nbsp; SOL: <b id="sunText">+22.4° EL</b></div>
  <div>OBJETIVOS EN VISTA: <b id="targetCount">0 ACTIVOS</b></div>
</div>

<!-- Right Control Panel -->
<div class="hud-element panel-right">
  <div class="panel-title">
    <span>PANTALLA TÁCTICA</span>
    <span style="font-size: 8px; color: #22e38c;">EN VIVO 60 FPS</span>
  </div>

  <div class="control-group">
    <div class="control-label"><span>PRESETS VISUALES</span></div>
    <div class="btn-row">
      <button class="btn-tac active" onclick="setVisualMode('normal')">NORM</button>
      <button class="btn-tac" onclick="setVisualMode('flir')">TÉRMICA</button>
      <button class="btn-tac" onclick="setVisualMode('nvg')">NOCTURNA</button>
      <button class="btn-tac" onclick="setVisualMode('crt')">CRT</button>
    </div>
  </div>

  <div class="control-group">
    <div class="control-label">
      <span>SUAVIZADO DE LENTE</span>
      <span id="featherVal">12%</span>
    </div>
    <input type="range" class="slider-tac" id="featherSlider" min="2" max="30" value="12" oninput="updateFeather(this.value)">
  </div>

  <div class="control-group">
    <div class="control-label"><span>CAPAS TÁCTICAS</span></div>
    <div class="btn-row">
      <button class="btn-tac active" id="btnMil" onclick="toggleLayer('military')">MILITAR</button>
      <button class="btn-tac active" id="btnSat" onclick="toggleLayer('satellites')">SATÉLITES</button>
    </div>
    <div class="btn-row">
      <button class="btn-tac active" id="btnCctv" onclick="toggleLayer('cctv')">CCTV/ALPR</button>
      <button class="btn-tac active" id="btnJam" onclick="toggleLayer('jamming')">GUERRA EL.</button>
    </div>
  </div>

  <div class="control-group" style="margin-bottom: 0;">
    <div class="control-label"><span>PERSPECTIVA DE CÁMARA</span></div>
    <div class="btn-row">
      <button class="btn-tac" onclick="tiltCamera(-30)">INCLINAR ARRIBA</button>
      <button class="btn-tac" onclick="tiltCamera(30)">INCLINAR ABAJO</button>
    </div>
    <div class="btn-row">
      <button class="btn-tac" onclick="rotateCamera(-45)">↺ 45°</button>
      <button class="btn-tac" onclick="rotateCamera(45)">↻ 45°</button>
    </div>
  </div>
</div>

<!-- Dock Bottom -->
<div class="hud-element dock-bottom">
  <button class="dock-btn" onclick="resetToHome()">⌂ REINICIAR</button>
  <button class="dock-btn" id="btnCockpit" onclick="toggleCockpit()">✈ CABINA [C]</button>
  <button class="dock-btn active" id="btnDetect" onclick="toggleDetection()">⛶ DETECTAR [D]</button>
  <button class="dock-btn active" id="btnHud" onclick="toggleHud()">🎖 TELEMETRÍA [H]</button>
  <button class="dock-btn" onclick="toggleScope()">◎ LENTE</button>
  <button class="dock-btn" onclick="closeView()" style="color: #ff5a5a;">✕ CERRAR [ESC]</button>
</div>

<script>
let viewer = null;
let pyBridge = null;
let currentMode = 'normal';
let scopeVisible = true;
let entities = {};
let layerStates = { military: true, satellites: true, cctv: true, jamming: true };
let homeLat = 30.2747;
let homeLon = -97.7404;

function initCesium() {
  // Use Cesium World Imagery & OSM Buildings
  viewer = new Cesium.Viewer('cesiumContainer', {
    imageryProvider: new Cesium.ArcGisMapServerImageryProvider({
      url: 'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer'
    }),
    terrainProvider: new Cesium.EllipsoidTerrainProvider(),
    baseLayerPicker: false,
    geocoder: false,
    homeButton: false,
    sceneModePicker: false,
    navigationHelpButton: false,
    animation: false,
    timeline: false,
    fullscreenButton: false,
    infoBox: false,
    selectionIndicator: false,
    shadows: false
  });

  viewer.scene.globe.enableLighting = true;
  viewer.scene.globe.depthTestAgainstTerrain = false;

  // Add OSM 3D Buildings globally (Free, keyless)
  try {
    Cesium.createOsmBuildingsAsync().then(tileset => {
      viewer.scene.primitives.add(tileset);
    }).catch(e => console.log('OSM Buildings fallback:', e));
  } catch(e) {}

  // Initial Camera at Austin Capitol
  flyTo(homeLat, homeLon, 1200, 0, -40);

  // Update Telemetry on Camera Move
  viewer.camera.changed.addEventListener(updateCameraTelemetry);
  setInterval(updateClock, 1000);
}

function flyTo(lat, lon, alt, headingDeg, pitchDeg) {
  if (!viewer) return;
  viewer.camera.flyTo({
    destination: Cesium.Cartesian3.fromDegrees(lon, lat, alt || 1500),
    orientation: {
      heading: Cesium.Math.toRadians(headingDeg || 0),
      pitch: Cesium.Math.toRadians(pitchDeg || -45),
      roll: 0.0
    },
    duration: 1.8
  });
}

function updateCameraTelemetry() {
  if (!viewer) return;
  const carto = viewer.camera.positionCartographic;
  const lat = Cesium.Math.toDegrees(carto.latitude);
  const lon = Cesium.Math.toDegrees(carto.longitude);
  const alt = Math.round(carto.height);

  const latHemi = lat >= 0 ? 'N' : 'S';
  const lonHemi = lon >= 0 ? 'E' : 'W';
  const latDMS = `${Math.abs(lat).toFixed(4)}°${latHemi}`;
  const lonDMS = `${Math.abs(lon).toFixed(4)}°${lonHemi}`;

  document.getElementById('coordsText').innerText = `${latDMS} ${lonDMS}`;
  document.getElementById('altText').innerText = `${alt >= 10000 ? (alt/1000).toFixed(1) + 'KM' : alt + 'M'}`;

  // Synthetic NIIRS based on altitude
  let niirs = (9.0 - Math.log10(Math.max(100, alt)) * 1.5).toFixed(1);
  niirs = Math.max(3.0, Math.min(8.8, niirs));
  document.getElementById('niirsText').innerText = niirs;
  document.getElementById('gsdText').innerText = `${Math.max(0.1, (alt / 1500 * 0.35)).toFixed(2)}M`;
}

function updateClock() {
  const now = new Date();
  document.getElementById('zuluText').innerText = now.toISOString().substring(11, 19) + 'Z';
}

function setVisualMode(mode) {
  currentMode = mode;
  document.body.className = `mode-${mode}`;
  document.querySelectorAll('.btn-row .btn-tac').forEach(b => {
    b.classList.toggle('active', b.innerText.toLowerCase() === (mode === 'normal' ? 'norm' : mode));
  });
  if (pyBridge) pyBridge.onModeChanged(mode);
}

function updateFeather(val) {
  document.getElementById('featherVal').innerText = val + '%';
  const overlay = document.getElementById('scopeOverlay');
  if (overlay && scopeVisible) {
    overlay.style.background = `radial-gradient(ellipse 70% 80% at 50% 50%, rgba(0,0,0,0) ${100 - val*2}%, rgba(3,7,11,0.85) ${100 - val}%, rgba(3,7,11,0.98) 100%)`;
  }
}

function toggleScope() {
  scopeVisible = !scopeVisible;
  document.getElementById('scopeOverlay').style.display = scopeVisible ? 'block' : 'none';
}

function toggleLayer(layer) {
  layerStates[layer] = !layerStates[layer];
  const btnMap = { military: 'btnMil', satellites: 'btnSat', cctv: 'btnCctv', jamming: 'btnJam' };
  const btn = document.getElementById(btnMap[layer]);
  if (btn) btn.classList.toggle('active', layerStates[layer]);

  // Update visibility of entities
  for (const id in entities) {
    if (entities[id].category === layer) {
      entities[id].cesiumEntity.show = layerStates[layer];
    }
  }
}

function tiltCamera(deltaDeg) {
  if (!viewer) return;
  const currentPitch = viewer.camera.pitch;
  const newPitch = Cesium.Math.clamp(currentPitch + Cesium.Math.toRadians(deltaDeg), -Math.PI / 2, 0);
  viewer.camera.setView({
    orientation: { heading: viewer.camera.heading, pitch: newPitch, roll: 0 }
  });
}

function rotateCamera(deltaDeg) {
  if (!viewer) return;
  viewer.camera.rotate(Cesium.Cartesian3.UNIT_Z, Cesium.Math.toRadians(deltaDeg));
}

function resetToHome() {
  flyTo(homeLat, homeLon, 1200, 0, -45);
}

function closeView() {
  if (pyBridge) pyBridge.onCloseRequested();
}

let hudVisible = true;
let detectionEnabled = true;
let inCockpit = false;

function toggleHud() {
  hudVisible = !hudVisible;
  document.querySelectorAll('.hud-element:not(.dock-bottom)').forEach(el => {
    el.style.display = hudVisible ? '' : 'none';
  });
  const btn = document.getElementById('btnHud');
  if (btn) btn.classList.toggle('active', hudVisible);
}

function toggleDetection() {
  detectionEnabled = !detectionEnabled;
  for (const id in entities) {
    if (entities[id].cesiumEntity && entities[id].cesiumEntity.label) {
      entities[id].cesiumEntity.label.show = detectionEnabled;
    }
  }
  const btn = document.getElementById('btnDetect');
  if (btn) btn.classList.toggle('active', detectionEnabled);
}

function toggleCockpit() {
  if (inCockpit) {
    viewer.trackedEntity = undefined;
    inCockpit = false;
    document.getElementById('statusSummary').innerText = 'TACTICAL SURVEILLANCE ACTIVE';
    const btn = document.getElementById('btnCockpit');
    if (btn) btn.classList.remove('active');
    resetToHome();
  } else {
    let target = null;
    for (const id in entities) {
      if (id.startsWith('mil_') && entities[id].cesiumEntity) {
        target = entities[id].cesiumEntity;
        break;
      }
    }
    if (target) {
      viewer.trackedEntity = target;
      inCockpit = true;
      document.getElementById('statusSummary').innerText = 'COCKPIT CHASE INTERCEPT — LOCKED';
      const btn = document.getElementById('btnCockpit');
      if (btn) btn.classList.add('active');
    }
  }
}

window.addEventListener('keydown', function(e) {
  if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
  if (e.key === '1') setVisualMode('normal');
  else if (e.key === '2') setVisualMode('flir');
  else if (e.key === '3') setVisualMode('nvg');
  else if (e.key === '4') setVisualMode('crt');
  else if (e.key.toLowerCase() === 'h') toggleHud();
  else if (e.key.toLowerCase() === 'd') toggleDetection();
  else if (e.key.toLowerCase() === 'c') toggleCockpit();
  else if (e.key === 'Escape') closeView();
});

// ── Batch Entity Renderer ───────────────────────────────────────────────────

function syncTelemetry(data) {
  if (!viewer || !data) return;
  let totalCount = 0;

  // 1. Military Flights
  if (data.military && Array.isArray(data.military)) {
    data.military.forEach(ac => {
      totalCount++;
      const eid = 'mil_' + ac.id;
      const pos = Cesium.Cartesian3.fromDegrees(ac.lon, ac.lat, Math.max(100, ac.alt_m || 2000));
      if (!entities[eid]) {
        const ent = viewer.entities.add({
          position: pos,
          point: { pixelSize: 8, color: Cesium.Color.fromCssColorString('#38d6ff'), outlineColor: Cesium.Color.BLACK, outlineWidth: 1.5 },
          label: {
            text: `✈ ${ac.callsign} [${ac.type}]\n${ac.alt_m}m · ${ac.speed_kmh}km/h`,
            font: '10px monospace',
            fillColor: Cesium.Color.fromCssColorString('#eaf6ff'),
            backgroundColor: Cesium.Color.fromCssColorString('rgba(3,12,20,0.85)'),
            showBackground: true,
            horizontalOrigin: Cesium.HorizontalOrigin.LEFT,
            pixelOffset: new Cesium.Cartesian2(12, -4)
          }
        });
        entities[eid] = { category: 'military', cesiumEntity: ent };
      } else {
        entities[eid].cesiumEntity.position = pos;
        entities[eid].cesiumEntity.show = layerStates.military;
      }
    });
  }

  // 2. Spy Satellites
  if (data.satellites && Array.isArray(data.satellites)) {
    data.satellites.forEach(sat => {
      totalCount++;
      const eid = 'sat_' + sat.norad;
      const pos = Cesium.Cartesian3.fromDegrees(sat.lon, sat.lat, sat.alt_km * 1000);
      if (!entities[eid]) {
        const ent = viewer.entities.add({
          position: pos,
          point: { pixelSize: 10, color: Cesium.Color.fromCssColorString('#22e38c'), outlineColor: Cesium.Color.WHITE, outlineWidth: 2 },
          label: {
            text: `🛰 ${sat.name}\nALT: ${sat.alt_km}km · ${sat.type}`,
            font: '11px monospace',
            fillColor: Cesium.Color.fromCssColorString('#22e38c'),
            backgroundColor: Cesium.Color.fromCssColorString('rgba(3,12,20,0.85)'),
            showBackground: true,
            horizontalOrigin: Cesium.HorizontalOrigin.LEFT,
            pixelOffset: new Cesium.Cartesian2(14, -4)
          }
        });
        entities[eid] = { category: 'satellites', cesiumEntity: ent };
      } else {
        entities[eid].cesiumEntity.position = pos;
        entities[eid].cesiumEntity.show = layerStates.satellites;
      }
    });
  }

  // 3. CCTV / ALPR Nodes
  if (data.cctv && Array.isArray(data.cctv)) {
    data.cctv.forEach((cam, i) => {
      totalCount++;
      const eid = 'cam_' + i;
      const pos = Cesium.Cartesian3.fromDegrees(cam.lon, cam.lat, 25);
      if (!entities[eid]) {
        const ent = viewer.entities.add({
          position: pos,
          cylinder: { length: 50, topRadius: 4, bottomRadius: 0, material: Cesium.Color.fromCssColorString('rgba(34,227,140,0.7)') },
          label: {
            text: `[CAM] ${cam.name}\nSTATUS: ${cam.status}`,
            font: '10px monospace',
            fillColor: Cesium.Color.fromCssColorString('#ffffff'),
            backgroundColor: Cesium.Color.fromCssColorString('rgba(3,15,25,0.85)'),
            showBackground: true,
            horizontalOrigin: Cesium.HorizontalOrigin.CENTER,
            pixelOffset: new Cesium.Cartesian2(0, -32)
          }
        });
        entities[eid] = { category: 'cctv', cesiumEntity: ent };
      }
    });
  }

  // 4. Earthquakes
  if (data.earthquakes && Array.isArray(data.earthquakes)) {
    data.earthquakes.forEach(eq => {
      totalCount++;
      const eid = 'eq_' + eq.id;
      const pos = Cesium.Cartesian3.fromDegrees(eq.lon, eq.lat, 0);
      if (!entities[eid]) {
        const ent = viewer.entities.add({
          position: pos,
          point: { pixelSize: Math.max(6, Math.round(eq.mag * 2.5)), color: Cesium.Color.fromCssColorString('#ff4757'), outlineColor: Cesium.Color.WHITE, outlineWidth: 1.5 },
          label: {
            text: `[QUAKE M${eq.mag}] ${eq.place}`,
            font: '10px monospace',
            fillColor: Cesium.Color.fromCssColorString('#ff6b81'),
            backgroundColor: Cesium.Color.fromCssColorString('rgba(3,10,18,0.85)'),
            showBackground: true,
            horizontalOrigin: Cesium.HorizontalOrigin.LEFT,
            pixelOffset: new Cesium.Cartesian2(10, -4)
          }
        });
        entities[eid] = { category: 'earthquakes', cesiumEntity: ent };
      }
    });
  }

  document.getElementById('targetCount').innerText = `${totalCount} ACTIVE`;
}

// ── Qt WebChannel Link ──────────────────────────────────────────────────────

window.onload = function() {
  initCesium();
  if (typeof QWebChannel !== 'undefined') {
    new QWebChannel(qt.webChannelTransport, function(channel) {
      pyBridge = channel.objects.bridge;
      if (pyBridge) pyBridge.onWebLoaded();
    });
  }
};
</script>
</body>
</html>
"""


# ─────────────────────────────────────────────────────────────────────────────
# Python-side WebChannel Bridge
# ─────────────────────────────────────────────────────────────────────────────

class _GodsEyeBridge(QObject):
    web_loaded = pyqtSignal()
    close_requested = pyqtSignal()
    mode_changed = pyqtSignal(str)

    @pyqtSlot()
    def onWebLoaded(self):
        self.web_loaded.emit()

    @pyqtSlot()
    def onCloseRequested(self):
        self.close_requested.emit()

    @pyqtSlot(str)
    def onModeChanged(self, mode: str):
        self.mode_changed.emit(mode)


# ─────────────────────────────────────────────────────────────────────────────
# The GodsEyeWidget
# ─────────────────────────────────────────────────────────────────────────────

class GodsEyeWidget(QWidget):
    """The God's Eye tactical 3D viewport combining Cesium and Shadowbroker OSINT."""
    closed = pyqtSignal()

    def __init__(self, shadowbroker_engine, accent: str = "#38d6ff", parent: Optional[QWidget] = None, use_official: bool = False):
        super().__init__(parent)
        self.engine = shadowbroker_engine
        self.accent = accent
        self.use_official = use_official
        self.lat = 30.2747
        self.lon = -97.7404
        self.alt = 1200.0
        self.mode = "normal"
        self.scope_feather = 12

        self.setMinimumSize(480, 320)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)

        # WebEngine setup
        self.view = QWebEngineView(self)
        self.view.settings().setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        self.view.settings().setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        self.view.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        self.view.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)

        # WebChannel
        self.channel = QWebChannel(self)
        self.bridge = _GodsEyeBridge()
        self.bridge.web_loaded.connect(self._on_web_loaded)
        self.bridge.close_requested.connect(self.close_view)
        self.channel.registerObject("bridge", self.bridge)
        self.view.page().setWebChannel(self.channel)

        if use_official:
            self.view.load(QUrl("http://localhost:4173/"))
        else:
            self.view.setHtml(_HTML_TEMPLATE, QUrl("https://cesium.com/"))

        # Periodic OSINT telemetry update timer
        self.telemetry_timer = QTimer(self)
        self.telemetry_timer.setInterval(4000)
        self.telemetry_timer.timeout.connect(self._sync_telemetry)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.view.setGeometry(0, 0, self.width(), self.height())

    def _on_web_loaded(self):
        self.telemetry_timer.start()
        self.fly_to(self.lat, self.lon, self.alt)
        self._sync_telemetry()

    def fly_to(self, lat: float, lon: float, alt: float = 1400.0, heading: float = 0.0, pitch: float = -42.0, location_name: str = ""):
        self.lat, self.lon, self.alt = lat, lon, alt
        if location_name:
            self.location_name = location_name
        js = f"flyTo({lat}, {lon}, {alt}, {heading}, {pitch});"
        self.view.page().runJavaScript(js)

    def set_mode(self, mode: str):
        mode = mode.lower()
        if mode in ("normal", "flir", "nvg", "crt"):
            self.mode = mode
            self.view.page().runJavaScript(f"setVisualMode('{mode}');")

    def set_feather(self, val: int):
        self.scope_feather = max(2, min(30, val))
        self.view.page().runJavaScript(f"updateFeather({self.scope_feather});")

    def toggle_cockpit(self):
        self.view.page().runJavaScript("toggleCockpit();")

    def toggle_detection(self):
        self.view.page().runJavaScript("toggleDetection();")

    def toggle_hud(self):
        self.view.page().runJavaScript("toggleHud();")

    def dispatch_gev_action(self, action: str, args: Optional[dict] = None):
        """Dispatches an action directly to window.__runGevAction if available."""
        args_json = json.dumps(args or {})
        action_json = json.dumps(action)
        js = f"if (typeof window.__runGevAction === 'function') {{ window.__runGevAction({action_json}, {args_json}); }}"
        self.view.page().runJavaScript(js)

    def _sync_telemetry(self):
        """Fetch OSINT feeds in background and send JSON to Cesium."""
        def fetch_worker():
            try:
                mil_flights = self.engine.military_flights(self.lat, self.lon, radius_nm=300.0)
                spy_sats = self.engine.spy_satellites(self.lat, self.lon)
                cctv = self.engine.traffic_cameras(self.lat, self.lon, radius_km=50.0)
                quakes = self.engine.earthquakes(min_mag=3.0)
                return {
                    "military": mil_flights,
                    "satellites": spy_sats,
                    "cctv": cctv,
                    "earthquakes": quakes
                }
            except Exception as e:
                _once("fetch_telemetry", e)
                return None

        def done_callback(payload):
            if payload:
                data_json = json.dumps(payload)
                self.view.page().runJavaScript(f"syncTelemetry({data_json});")

        threading.Thread(target=lambda: done_callback(fetch_worker()), daemon=True).start()

    def close_view(self):
        self.telemetry_timer.stop()
        self.hide()
        self.closed.emit()


# ─────────────────────────────────────────────────────────────────────────────
# HUD Mounting
# ─────────────────────────────────────────────────────────────────────────────

_view: Optional[GodsEyeWidget] = None


class _HostWatch(QObject):
    def __init__(self, view: GodsEyeWidget, host: QWidget):
        super().__init__(host)
        self.view = view
        self.host = host

    def eventFilter(self, obj, ev) -> bool:
        try:
            if ev.type() in (QEvent.Type.Resize, QEvent.Type.Show) and not sip.isdeleted(self.view):
                self.view.setGeometry(self.host.rect())
                self.view.raise_()
        except Exception as exc:
            _once("host resize", exc)
        return False


def find_host(player) -> Optional[QWidget]:
    win = getattr(player, "_win", None) if player is not None else None
    host = getattr(win, "_hud_cam_stack", None)
    if isinstance(host, QWidget) and not sip.isdeleted(host):
        return host
    return None


def ensure_view(player, engine, accent: str = "#38d6ff", use_official: bool = False) -> Optional[GodsEyeWidget]:
    global _view
    try:
        if _view is not None and sip.isdeleted(_view):
            _view = None
        win = getattr(player, "_win", None) if player is not None else None
        if win is not None:
            try:
                # If camera stream was active, stop it so webcam does not overwrite HUD
                if hasattr(win, "stop_camera_stream"):
                    win.stop_camera_stream()
                # Ensure HUD stack is at index 0 (the HUD area)
                hud_stack = getattr(win, "_hud_cam_stack", None)
                if hud_stack is not None and hasattr(hud_stack, "currentIndex") and hud_stack.currentIndex() != 0:
                    hud_stack.setCurrentIndex(0)
            except Exception:
                pass
        host = find_host(player)
        if _view is None:
            _view = GodsEyeWidget(engine, accent, host, use_official=use_official)
            if host is not None:
                host.installEventFilter(_HostWatch(_view, host))
                _view.setGeometry(host.rect())
            else:
                _view.setWindowTitle("JARVIS — GOD'S EYE VIEW")
                _view.resize(1100, 720)
        _view.show()
        _view.raise_()
        return _view
    except Exception as exc:
        _once("ensure_view", exc)
        return None
