"""Live HUD board and desktop controls for the Spotify music plugin."""
from __future__ import annotations

import asyncio
import math
import os
import platform
import subprocess
import threading
import webbrowser
from urllib.parse import quote

from PyQt6.QtCore import QPointF, QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush, QColor, QFontMetricsF, QLinearGradient, QPainter, QPen, QPolygonF,
    QRadialGradient,
)

try:
    from plugins import _live_panels_core as lb
except ImportError:  # loaded outside the package
    import _live_panels_core as lb  # type: ignore

BG, TEXT, DIM = lb.BG, lb.TEXT, lb.DIM
SPOTIFY = (30, 215, 96)
PULSE = (112, 205, 255)
PULSE_COLORS = (
    ("ice", "ICE", (112, 205, 255)),
    ("cyan", "CYAN", (48, 225, 255)),
    ("green", "GREEN", (30, 235, 105)),
    ("violet", "VIOLET", (172, 112, 255)),
    ("amber", "AMBER", (255, 164, 48)),
    ("white", "WHITE", (245, 248, 255)),
)


def open_spotify(query: str = "") -> None:
    """Open the Spotify app URI, falling back to the authenticated web player."""
    encoded = quote(query, safe="")
    uri = f"spotify:search:{encoded}" if encoded else "spotify:"
    try:
        system = platform.system()
        if system == "Windows":
            os.startfile(uri)
        elif system == "Darwin":
            subprocess.Popen(["open", uri], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["xdg-open", uri], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        return
    except (OSError, AttributeError):
        url = "https://open.spotify.com/"
        if query:
            url += f"search/{encoded}"
        if not webbrowser.open(url, new=2):
            raise RuntimeError("could not open the Spotify app or web player")


def control(action: str) -> None:
    """Reuse JARVIS's existing cross-platform, system-wide media controls."""
    from actions import computer_settings

    functions = {
        "play_pause": computer_settings.media_play_pause,
        "stop": computer_settings.media_stop,
        "next": computer_settings.media_next,
        "previous": computer_settings.media_previous,
    }
    try:
        function = functions[action]
    except KeyError:
        raise ValueError(f"unsupported media action '{action}'") from None
    function()


class SpotifyBoard(lb.Board):
    _track_info_sig = pyqtSignal(str, str, str)

    def __init__(self, acc, parent=None):
        super().__init__(acc, parent)
        self.responsive_canvas = True
        self.query = ""
        self.status = "Choose a result in Spotify to start playback."
        self.track_title = ""
        self.track_artist = ""
        self.playback_state = "stopped"
        self.pulse_color = PULSE
        self._track_info_sig.connect(self._set_track_info)
        self._track_info_timer = QTimer(self)
        self._track_info_timer.setInterval(3000)
        self._track_info_timer.timeout.connect(self._refresh_track_info)
        self._track_info_thread: threading.Thread | None = None

    def _backdrop(self, p: QPainter) -> None:
        width, height = self.canvas_width, self.canvas_height
        horizon = height * 0.42
        p.fillRect(QRectF(0, 0, width, height), QBrush(QColor(3, 12, 10)))

        atmosphere = QRadialGradient(QPointF(width * 0.5, horizon), width * 0.62)
        atmosphere.setColorAt(0.0, QColor(*SPOTIFY, 42))
        atmosphere.setColorAt(0.52, QColor(12, 65, 39, 22))
        atmosphere.setColorAt(1.0, QColor(3, 12, 10, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(atmosphere))
        p.drawEllipse(QPointF(width * 0.5, horizon), width * 0.62, height * 0.58)

        p.setPen(Qt.PenStyle.NoPen)
        for index in range(76):
            x = ((index * 137.508) % 1.0) * width
            y = ((index * 0.61803398875 + index * index * 0.00071) % 1.0) * horizon
            alpha = 28 + (index * 31) % 72
            radius = 0.8 + (index % 3) * 0.35
            p.setBrush(QColor(*SPOTIFY, alpha) if index % 6 == 0
                       else QColor(160, 210, 180, alpha))
            p.drawEllipse(QPointF(x, y), radius, radius)

        p.setPen(QPen(QColor(*SPOTIFY, 38), 1))
        for index in range(13):
            depth = index / 12
            y = horizon + (height - horizon) * depth * depth
            p.drawLine(QPointF(0, y), QPointF(width, y))
        for index in range(17):
            p.drawLine(QPointF(width * 0.5, horizon),
                       QPointF(width * index / 16, height))

    def on_open(self) -> None:
        self._refresh_track_info()
        self._track_info_timer.start()

    def on_close(self) -> None:
        self._track_info_timer.stop()

    def _refresh_track_info(self) -> None:
        if platform.system() != "Windows":
            self._set_track_info("", "Track info is available on Windows.", "unavailable")
            return
        if self._track_info_thread and self._track_info_thread.is_alive():
            return
        self._track_info_thread = threading.Thread(
            target=self._read_track_info, daemon=True,
        )
        self._track_info_thread.start()

    def _read_track_info(self) -> None:
        try:
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager,
                GlobalSystemMediaTransportControlsSessionPlaybackStatus,
            )

            async def read_current_track() -> tuple[str, str, str]:
                manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
                sessions = manager.get_sessions()
                current = manager.get_current_session()
                if current is not None:
                    sessions = [current] + [s for s in sessions if s != current]
                if not sessions:
                    return "", "", "stopped"
                session = next(
                    (candidate for candidate in sessions
                     if candidate.get_playback_info().playback_status
                     == GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING),
                    None,
                )
                if session is None:
                    session = next(
                        (candidate for candidate in sessions
                         if candidate.get_playback_info().playback_status
                         == GlobalSystemMediaTransportControlsSessionPlaybackStatus.PAUSED),
                        sessions[0],
                    )
                playback_status = session.get_playback_info().playback_status
                if playback_status == GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING:
                    state = "playing"
                elif playback_status == GlobalSystemMediaTransportControlsSessionPlaybackStatus.PAUSED:
                    state = "paused"
                else:
                    state = "stopped"
                media = await session.try_get_media_properties_async()
                return media.title or "", media.artist or "", state

            title, artist, playback_state = asyncio.run(read_current_track())
            self._track_info_sig.emit(title, artist, playback_state)
        except Exception as exc:
            lb._once("Spotify now playing", exc)
            self._track_info_sig.emit("", "Track information unavailable.", "unavailable")

    def _set_track_info(self, title: str, artist: str, playback_state: str) -> None:
        self.track_title = title
        self.track_artist = artist
        self.playback_state = playback_state
        self.update()

    def title(self) -> tuple[str, str]:
        track = self.track_title or self.track_artist
        if track and self.track_title and self.track_artist:
            track = f"{track}  ·  {self.track_artist}"
        if not track:
            track = ("Nothing is currently playing."
                     if self.playback_state == "stopped"
                     else "Waiting for track information.")
        subtitle = f"NOW PLAYING  ·  {track}"
        font = self.font("mono", 22)
        max_width = max(120.0, self.canvas_width - 480.0)
        while track and QFontMetricsF(font).horizontalAdvance(subtitle) > max_width:
            track = track[:-2] + "…" if len(track) > 2 else ""
            subtitle = f"NOW PLAYING  ·  {track}"
        return "Spotify", subtitle

    def set_query(self, query: str) -> None:
        self.query = query
        self.update()

    def clicked(self, key: str) -> None:
        if key.startswith("glow:"):
            color_name = key.partition(":")[2]
            selected = next(
                (color for name, _label, color in PULSE_COLORS
                 if name == color_name),
                None,
            )
            if selected is not None:
                self.pulse_color = selected
                self.update()
            return
        if key == "search":
            try:
                open_spotify(self.query)
                self.status = "Opened Spotify search."
            except Exception as exc:
                lb._once("Spotify search", exc)
                self.status = f"Could not open Spotify: {type(exc).__name__}"
            self.update()
            return
        try:
            control(key)
            self.status = {
                "play_pause": "Sent play/pause to the active media player.",
                "stop": "Sent stop to the active media player.",
                "next": "Sent next-track to the active media player.",
                "previous": "Sent previous-track to the active media player.",
            }[key]
        except Exception as exc:
            lb._once("Spotify media control", exc)
            self.status = f"Media control failed: {type(exc).__name__}"
        self.update()

    def _button(self, p: QPainter, r: QRectF, label: str, key: str,
                accent=None) -> None:
        hover = self.hit(r, key)
        col = accent or self.acc
        active = key == "play_pause" and self.playback_state == "playing"
        scale = self._control_scale()
        cut = min(16.0 * scale, r.height() * 0.2)
        shape = QPolygonF([
            QPointF(r.left() + cut, r.top()),
            QPointF(r.right() - cut, r.top()),
            QPointF(r.right(), r.top() + cut),
            QPointF(r.right(), r.bottom() - cut),
            QPointF(r.right() - cut, r.bottom()),
            QPointF(r.left() + cut, r.bottom()),
            QPointF(r.left(), r.bottom() - cut),
            QPointF(r.left(), r.top() + cut),
        ])
        if hover or active:
            self.stroke(p, lambda: p.drawPolygon(shape), col,
                        2.5 if hover else 2.0, glow=True)
        p.setPen(QPen(QColor(*col, 245 if hover or active else 150),
                      2 if hover or active else 1.5))
        p.setBrush(QColor(*col, 58 if hover else 38 if active else 17))
        p.drawPolygon(shape)

        p.setPen(QPen(QColor(*col, 220 if hover or active else 90), 2))
        p.drawLine(QPointF(r.left() + cut, r.top() + 5),
                   QPointF(r.left() + cut + 42, r.top() + 5))
        p.drawLine(QPointF(r.right() - cut - 42, r.bottom() - 5),
                   QPointF(r.right() - cut, r.bottom() - 5))

        transport_button = key in {"play_pause", "stop", "previous", "next"}
        icon_y = r.center().y()
        icon_x = r.left() + min(48.0 * scale, r.width() * 0.2)
        if key == "play_pause":
            icon_size = min(18 * scale, r.height() * 0.3)
            p.setPen(QPen(QColor(*col, 245), 3 * scale))
            if active:
                p.drawLine(QPointF(icon_x - 6 * scale, icon_y - icon_size),
                           QPointF(icon_x - 6 * scale, icon_y + icon_size))
                p.drawLine(QPointF(icon_x + 6 * scale, icon_y - icon_size),
                           QPointF(icon_x + 6 * scale, icon_y + icon_size))
            else:
                p.setBrush(QColor(*col, 245))
                p.drawPolygon(QPolygonF([
                    QPointF(icon_x - 9 * scale, icon_y - icon_size),
                    QPointF(icon_x + 14 * scale, icon_y),
                    QPointF(icon_x - 9 * scale, icon_y + icon_size),
                ]))
        elif key == "stop":
            box_size = min(22 * scale, r.height() * 0.34)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(*col, 245))
            p.drawRect(QRectF(
                icon_x - box_size / 2, icon_y - box_size / 2,
                box_size,
                box_size,
            ))
        elif key == "previous":
            icon_size = min(18 * scale, r.height() * 0.3)
            icon_step = 10 * scale
            p.setPen(QPen(QColor(*col, 230), 3 * scale))
            p.drawLine(QPointF(icon_x + icon_step, icon_y - icon_size),
                       QPointF(icon_x - 3 * scale, icon_y))
            p.drawLine(QPointF(icon_x - 3 * scale, icon_y),
                       QPointF(icon_x + icon_step, icon_y + icon_size))
            p.drawLine(QPointF(icon_x + 24 * scale, icon_y - icon_size),
                       QPointF(icon_x + 11 * scale, icon_y))
            p.drawLine(QPointF(icon_x + 11 * scale, icon_y),
                       QPointF(icon_x + 24 * scale, icon_y + icon_size))
        elif key == "next":
            icon_size = min(18 * scale, r.height() * 0.3)
            icon_step = 10 * scale
            p.setPen(QPen(QColor(*col, 230), 3 * scale))
            p.drawLine(QPointF(icon_x - icon_step, icon_y - icon_size),
                       QPointF(icon_x + 3 * scale, icon_y))
            p.drawLine(QPointF(icon_x + 3 * scale, icon_y),
                       QPointF(icon_x - icon_step, icon_y + icon_size))
            p.drawLine(QPointF(icon_x - 24 * scale, icon_y - icon_size),
                       QPointF(icon_x - 11 * scale, icon_y))
            p.drawLine(QPointF(icon_x - 11 * scale, icon_y),
                       QPointF(icon_x - 24 * scale, icon_y + icon_size))

        if transport_button:
            icon_extent = {
                "play_pause": 16.0,
                "stop": 11.0,
                "previous": 24.0,
                "next": 24.0,
            }[key] * scale
            label_x = icon_x + icon_extent + 12.0 * scale
            label_font_size = max(10, int(18 * scale))
            label_font = self.font("mono", label_font_size)
            available_width = max(0.0, r.right() - label_x - 12.0 * scale)
            metrics = QFontMetricsF(label_font)
            while (label_font_size > 10
                   and metrics.horizontalAdvance(label) > available_width):
                label_font_size -= 1
                label_font = self.font("mono", label_font_size)
                metrics = QFontMetricsF(label_font)
            self.text(p, label_x, icon_y, label, label_font, TEXT,
                      align="l", valign="mid", glow=hover or active)
        else:
            self.text(p, r.center().x(), r.center().y(), label,
                      self.font("mono", min(25, max(10, int(16 * scale)))),
                      TEXT, align="c", valign="mid", glow=hover or active)

    def _control_scale(self) -> float:
        return min(1.7, 1.0 / max(self._xf()[0], 0.01))

    def animating(self) -> bool:
        return self.playback_state == "playing"

    def _draw_glow_options(self, p: QPainter, right_x: float, y: float) -> None:
        scale = min(1.0, max(0.72, (self.canvas_width - 48.0) / 390.0))
        square_size = 28.0 * scale
        spacing = 49.0 * scale
        start_x = right_x - square_size / 2 - spacing * (len(PULSE_COLORS) - 1)
        first_left = start_x - square_size / 2
        self.text(p, first_left - 12.0 * scale, y + square_size / 2,
                  "GLOW", self.font("mono", 15), DIM, align="r", valign="mid")
        for index, (name, label, color) in enumerate(PULSE_COLORS):
            x = start_x + index * spacing
            target = QRectF(x - 22 * scale, y - 11 * scale,
                            44 * scale, 50 * scale)
            hover = self.hit(target, f"glow:{name}")
            selected = self.pulse_color == color
            square = QRectF(x - square_size / 2, y - square_size / 2,
                            square_size, square_size)
            if hover or selected:
                halo = QRadialGradient(
                    QPointF(x, y), square_size * (1.25 if hover else 1.05)
                )
                halo.setColorAt(0.0, QColor(*color, 105 if hover else 82))
                halo.setColorAt(1.0, QColor(*color, 0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(halo))
                halo_radius = square_size * (1.25 if hover else 1.05)
                p.drawEllipse(QPointF(x, y), halo_radius, halo_radius)
            gradient = QLinearGradient(square.topLeft(), square.bottomRight())
            gradient.setColorAt(0.0, QColor(
                *(min(255, int(channel * 1.32) + 20) for channel in color)
            ))
            gradient.setColorAt(0.48, QColor(*color))
            gradient.setColorAt(1.0, QColor(
                *(int(channel * 0.48) for channel in color)
            ))
            p.setPen(QPen(QColor(*color, 255 if selected or hover else 190),
                          2.0 if selected or hover else 1.2))
            p.setBrush(QBrush(gradient))
            p.drawRect(square)
            p.setPen(QPen(QColor(255, 255, 255, 155 if selected or hover else 85),
                          max(1.0, scale)))
            p.drawLine(square.topLeft() + QPointF(2 * scale, 2 * scale),
                       QPointF(square.right() - 2 * scale, square.top() + 2 * scale))
            p.drawLine(QPointF(square.left() + 2 * scale, square.top() + 2 * scale),
                       QPointF(square.left() + 2 * scale, square.bottom() - 2 * scale))
            self.text(p, x, y + square_size / 2 + 12 * scale, label,
                      self.font("mono", max(8, int(11 * scale))),
                      color if selected or hover else DIM, align="c")

    def draw(self, p: QPainter, dt: float, now: float) -> None:
        width, height = self.canvas_width, self.canvas_height
        center_x = width / 2
        content_top = 175.0
        content_bottom = height - 28.0
        content_height = max(1.0, content_bottom - content_top)
        state_styles = {
            "playing": ("PLAYING", (30, 235, 105)),
            "paused": ("PAUSED", (255, 164, 48)),
            "stopped": ("STOPPED", (255, 75, 82)),
            "unavailable": ("UNAVAILABLE", DIM),
        }
        state_label, state_color = state_styles.get(
            self.playback_state, state_styles["unavailable"]
        )
        pulse = 0.5 + 0.5 * math.sin(now * 2 * math.pi * 1.35)
        pulse = pulse if self.animating() else 0.0
        radius = min(178.0, width * 0.18, content_height * 0.19) * (
            1.0 + 0.045 * pulse
        )
        record_x, record_y = center_x, content_top + content_height * 0.27
        outer_glow_radius = radius * (2.05 + 0.35 * pulse)
        record_glow = QRadialGradient(
            QPointF(record_x, record_y), outer_glow_radius
        )
        record_glow.setColorAt(0.0, QColor(*self.pulse_color, int(80 + 150 * pulse)))
        record_glow.setColorAt(0.42, QColor(*self.pulse_color, int(36 + 85 * pulse)))
        record_glow.setColorAt(0.78, QColor(*self.pulse_color, int(12 + 35 * pulse)))
        record_glow.setColorAt(1.0, QColor(*self.pulse_color, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(record_glow))
        p.drawEllipse(QPointF(record_x, record_y), outer_glow_radius, outer_glow_radius)
        if pulse:
            p.setPen(QPen(QColor(*self.pulse_color, int(60 + 150 * pulse)), 3 + 4 * pulse))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(record_x, record_y), radius * (1.12 + 0.08 * pulse),
                          radius * (1.12 + 0.08 * pulse))
        p.setPen(QPen(QColor(*SPOTIFY, int(150 + 100 * pulse)), 3))
        p.setBrush(QColor(8, 25, 18, 245))
        p.drawEllipse(QPointF(record_x, record_y), radius, radius)
        for scale in (0.78, 0.61, 0.44):
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(*SPOTIFY, 48), 1))
            p.drawEllipse(QPointF(record_x, record_y), radius * scale, radius * scale)
        dot_x, dot_y = record_x, record_y
        dot_radius = min(24.0, radius * 0.16)
        halo_radius = dot_radius * (2.3 if self.animating() else 1.8)
        halo = QRadialGradient(QPointF(dot_x, dot_y), halo_radius)
        halo.setColorAt(0.0, QColor(*state_color, 190 if self.animating() else 125))
        halo.setColorAt(0.48, QColor(*state_color, 75 if self.animating() else 40))
        halo.setColorAt(1.0, QColor(*state_color, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(dot_x, dot_y), halo_radius, halo_radius)
        dot = QRadialGradient(QPointF(dot_x - dot_radius * 0.32,
                                     dot_y - dot_radius * 0.38),
                              dot_radius * 1.3)
        dot.setColorAt(0.0, QColor(255, 255, 255, 245))
        dot.setColorAt(0.22, QColor(*state_color))
        dot.setColorAt(0.72, QColor(*(int(channel * 0.7) for channel in state_color)))
        dot.setColorAt(1.0, QColor(*(int(channel * 0.42) for channel in state_color)))
        p.setPen(QPen(QColor(*state_color, 220), 1))
        p.setBrush(QBrush(dot))
        p.drawEllipse(QPointF(dot_x, dot_y), dot_radius, dot_radius)
        palette_y = content_top + content_height * 0.025
        self._draw_glow_options(p, width - 72.0, palette_y + 7)

        state_message = {
            "playing": "PLAYING NOW",
            "paused": "PAUSED",
            "stopped": "STOPPED",
            "unavailable": "PLAYER UNAVAILABLE",
        }.get(self.playback_state, state_label)
        status_font_size = max(12, min(25, int(radius * 0.15)))
        status_font = self.font("mono", status_font_size)
        status_max_width = max(0.0, radius * 1.45)
        while (state_message
               and QFontMetricsF(status_font).horizontalAdvance(state_message) > status_max_width):
            state_message = state_message[:-2] + "…" if len(state_message) > 2 else ""
        status_width = min(
            status_max_width,
            QFontMetricsF(status_font).horizontalAdvance(state_message) + 34,
        )
        status_height = status_font_size + 20
        status_box = QRectF(
            record_x - status_width / 2,
            record_y + radius * 0.52 - status_height / 2,
            status_width,
            status_height,
        )
        p.setPen(QPen(QColor(*state_color, 150), 1.5))
        p.setBrush(QColor(2, 7, 12, 225))
        p.drawRoundedRect(status_box, 9, 9)
        self.text(p, record_x, status_box.center().y(), state_message,
                  status_font, state_color, align="c", valign="mid")

        info_width = max(0.0, width - 48)
        track = (self.track_title or self.track_artist
                 or "Nothing is currently playing.")
        track_font = self.font("display", 88)
        while track and QFontMetricsF(track_font).horizontalAdvance(track) > info_width:
            track = track[:-2] + "…" if len(track) > 2 else ""
        self.text(p, center_x, content_top + content_height * 0.48, track, track_font, TEXT,
                  align="c", valign="mid")
        artist = self.track_artist if self.track_title else ""
        artist_font = self.font("body", 50)
        while artist and QFontMetricsF(artist_font).horizontalAdvance(artist) > info_width:
            artist = artist[:-2] + "…" if len(artist) > 2 else ""
        if artist:
            self.text(p, center_x, content_top + content_height * 0.545, artist,
                      artist_font, DIM, align="c")

        self.text(p, center_x, content_top + content_height * 0.603, "SPOTIFY SEARCH",
                  self.font("mono", 26), SPOTIFY, align="c")
        query = self.query or "Search for a song, artist, album or playlist"
        query_font = self.font("display", 46)
        query_width = max(0.0, width - 48)
        while query and QFontMetricsF(query_font).horizontalAdvance(query) > query_width:
            query = query[:-2] + "…" if len(query) > 2 else ""
        self.text(p, center_x, content_top + content_height * 0.65, query, query_font, TEXT, align="c",
                  valign="mid")
        search_y = content_top + content_height * 0.70
        p.setPen(QPen(QColor(*SPOTIFY, 75), 1))
        p.drawLine(QPointF(center_x - min(620.0, width * 0.44), search_y - 9),
                   QPointF(center_x + min(620.0, width * 0.44), search_y - 9))
        control_scale = self._control_scale()
        search_height = min(60.0, content_height * 0.055 * control_scale)
        search_width = min(340.0 * control_scale, width * 0.62)
        search_button = QRectF(
            center_x - search_width / 2,
            search_y,
            search_width,
            search_height,
        )
        self._button(p, search_button, "OPEN SEARCH", "search", accent=SPOTIFY)

        row_gap = min(18.0 * control_scale, content_height * 0.025)
        controls_top = max(
            content_top + content_height * 0.75,
            search_button.bottom() + max(12.0, content_height * 0.02),
        )
        grid_width = min(780.0 * control_scale, width - 72.0)
        column_gap = min(24.0 * control_scale, grid_width * 0.04)
        button_width = (grid_width - column_gap) / 2
        footer_clearance = max(36.0, content_height * 0.045)
        available_button_height = max(
            0.0, (content_bottom - footer_clearance - controls_top - row_gap) / 2
        )
        button_height = min(
            66.0, content_height * 0.058 * control_scale, available_button_height
        )
        grid_left = center_x - grid_width / 2
        play_color = {
            "playing": (30, 235, 105),
            "paused": (255, 164, 48),
            "stopped": (255, 75, 82),
            "unavailable": DIM,
        }.get(self.playback_state, DIM)
        controls = (
            ("PREVIOUS", "previous", self.pulse_color, 0, 0),
            ("NEXT", "next", self.pulse_color, 0, 1),
            ("PLAY / PAUSE", "play_pause", play_color, 1, 0),
            ("STOP", "stop", (255, 75, 82), 1, 1),
        )
        for label, key, color, row, col in controls:
            x = grid_left + col * (button_width + column_gap)
            y = controls_top + row * (button_height + row_gap)
            self._button(
                p, QRectF(x, y, button_width, button_height),
                label, key, accent=color,
            )
        self.text(p, center_x, content_bottom - 2, self.status,
                  self.font("body", 23), DIM, align="c")


def show(player, query: str = "") -> bool:
    def setup(board):
        if query:
            board.set_query(query)

    return bool(lb._gui(
        lambda: lb._open(player, "spotify", SpotifyBoard, setup)
    ))


def close() -> None:
    lb.close_all()
