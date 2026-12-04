# -*- coding: utf-8 -*-
r"""
netflix_control.py - Netflix MASAUSTU uygulamasi (Windows) kontrol eklentisi
============================================================================

Tek dosya, kurulum yok: plugins/ klasorune birak. Eksik kutuphaneler (pyautogui, pyperclip,
pillow, pywinauto) ilk kullanimda otomatik kurulur.

NE YAPAR
  * Netflix uygulamasi kapaliysa acar (Win tusu -> "Netflix" yaz -> Enter; olmazsa AppID ve
    netflix: protokolu ile). Aciksa one getirir - ikinci kopya ASLA acilmaz.
  * Film/dizi arar ve acar:  arama simgesine basar -> arama cubugundaki ESKI YAZIYI TAMAMEN SILER
    -> yeni adi yazar (yazinin kutuda durdugunu dogrular) -> sonuclarin yuklenmesini bekler ->
    EKRANDA BOYLE BIR FILM VAR MI diye bakar:
        - varsa: o filme tiklar, acilan detay penceresindeki "Oynat"a basar;
        - yoksa: HICBIR SEY ACMAZ, "boyle bir film yok" der ve aramada cikanlari soyler.
    Fare gezdirilmez; yalnizca o tiklamayla acilan pencerenin Oynat'ina basilir (baska filmin
    onizlemesi yanlislikla acilmaz).
  * Durdur / devam ettir: ONCE durumu okur (oynuyor mu duruyor mu); zaten istenen durumdaysa
    "zaten oynatiliyor / zaten durdurulmus" der ve tusa BASMAZ.
  * Ileri / geri sar: Netflix'in +-10 sn dugmesine saniyeye gore tiklar
    (50 sn = 5 tik, 2 dakika = 12 tik, 25 sn = en yakin 30 sn = 3 tik).
  * Ses: kis / arttir / biraz arttir / biraz kis / yariya getir / %50 yap / %30'a getir / fulle /
    sonuna kadar ac / sesi kapat (mute) / sesi ac (unmute). Ses cubugu okunur ve surukle/tikla ile
    ayarlanir; okunamazsa Netflix'in yukari/asagi ok kisayollari yedek olarak kullanilir.
    Mute/unmute ve ses seviyesi de ONCE kontrol edilir: ses zaten kapaliysa "sesi kapat" tusa
    basmaz ("Ses zaten kapali"); ses zaten %50 ise "%50 yap" bir sey yapmaz.
  * Sonraki bolum, introyu atla, ozeti atla (jeneriği atla), tam ekran / tam ekrandan cik.
  * "Filmi kapat": (tam ekrandaysa dokunmaz) geri/cikis okuna basar, acik kalan detay penceresini
    carpi (X) ile kapatir -> Netflix'in arama/gozat ekranina doner.
  * "Netflix'i kapat": once filmi kapatip gozat ekranina doner, sonra pencerenin X dugmesine basar
    (olmazsa WM_CLOSE, en son Alt+F4).
  * Turkce ve Ingilizce komutlari anlar; Netflix'in Turkce ve Ingilizce arayuz adlarini okur.

NASIL CALISIR
  1. Netflix penceresini bulur, one getirir, buyutur.
  2. Ekrandaki ogeleri Windows UI Automation (UIA) ile okur, erisilebilir ADA gore tiklar
     (tam eslesme > kelime eslesmesi). Oynatici kontrolleri bir sure hareketsizlikten sonra
     gizlenir; bu yuzden her oynatici isleminden once fare hafifce oynatilip kontroller gosterilir.
  3. UIA bulamazsa  netflix_assets/<anahtar>.png  ekran goruntusu sablonu denenir.
  4. O da olmazsa (ve "keyboard_fallback": true ise) Netflix klavye kisayollari kullanilir:
     Bosluk, F, Esc, M, Sol/Sag ok (10 sn), Yukari/Asagi ok (ses), S (introyu atla).
  5. Her adim sonucunu dogrular (ses okuma, dugme ismi degisimi, pencerenin kapanmasi ...).

KOMUT ORNEKLERI (parametre: command)
  "Netflix'i ac"                         "Squid Game aç"          "Netflix'te Stranger Things izle"
  "filmi durdur" / "devam et"            "50 saniye ileri sar"    "+30 saniye"      "-40 saniye"
  "2 dakika ileri"  "30 saniye geri"     "1 dakika 30 saniye geri sar"
  "sesi kıs"  "sesi arttır"  "sesi biraz arttır"  "sesi biraz kıs"  "sesi yarıya getir"
  "sesi %50 yap"  "sesi %30'a getir"  "sesi %80'e getir"  "sesi fulle"  "sesi sonuna kadar aç"
  "sesi kapat"  "mute"  "sesi aç"        "tam ekran yap"  "tam ekrandan çık"
  "sonraki bölüm"  "introyu atla"  "özeti atla"  "filmi kapat"  "Netflix'i kapat"
  Ingilizce: "open netflix", "play Squid Game", "pause", "resume", "skip forward 30 seconds",
  "rewind 1 minute", "volume up a bit", "set volume to 40", "mute", "next episode", "skip intro",
  "full screen", "exit full screen", "close the movie", "close netflix"

  Yapilandirilmis parametreler:
  {"action": "open_title", "title": "Squid Game"}     {"action": "seek", "seconds": 50, "direction": "forward"}
  {"action": "volume", "volume_mode": "set", "level": 50}   {"action": "volume", "volume_mode": "up", "amount": "small"}
  action: auto | open_app | open_title | pause | resume | seek | volume | next_episode | skip |
          fullscreen | exit_fullscreen | close_movie | close_app | diagnose

"SES KIS" NOTU: "sesi kıs" tek basina = sesi TAMAMEN kisar (ses cubugu en sola/asagiya);
  "sesi biraz kıs" = azaltir. Bunu degistirmek icin json: {"volume_down_plain": "step"}.

DENEME SINIRI (sonsuz dongu yok)
  * Her adim (tikla + dogrula) en fazla "max_retries" (varsayilan 3) kez denenir; bir seyin
    belirmesi icin en fazla "max_polls" (5) ekran okumasi yapilir; sonra durur ve nedenini soyler.
  * Her komutun KESIN ust siniri "command_timeout" (90 sn). Dolunca islem durdurulur.
  * Durum okunamazsa (oynuyor mu, sessiz mi bilinemiyorsa) Bosluk / M gibi acma-kapama tuslarina
    KOR KORUNE basilmaz. Eski davranis icin ayarda "blind_keys": true yapin.

ONEMLI
  * Yalnizca Windows. Kullanici Netflix'te oturum acmis ve profil secmis olmali.
  * Guvenlik: fareyi ekranin SOL UST kosesine goturmek otomasyonu aninda durdurur.
  * Arayuz okunamazsa eklenti Windows'a "ekran okuyucu var" bilgisini verip tekrar dener
    (force_accessibility). Hala okunamazsa:  python netflix_control.py --diagnose
    -> netflix_ui_dump.txt dosyasi yazilir; oradaki dugme adini extra_labels'a ekle.

ISTEGE BAGLI AYAR DOSYASI (netflix_control.json, bu dosyanin yaninda)
  {"maximize_window": true, "launch_timeout": 30, "ui_timeout": 6, "play_timeout": 20,
   "max_retries": 3, "max_polls": 5, "command_timeout": 90, "blind_keys": false,
   "speed": 1.0, "seek_click_pause": 0.4, "volume_step_small": 10, "volume_step_normal": 20,
   "volume_step_big": 40, "volume_down_plain": "min", "keyboard_fallback": true,
   "force_accessibility": true, "language": "auto", "window_title_regex": "", "debug": false,
   "extra_labels": {"seek_fwd": {"xx": ["tam dugme adi"]}}}
  speed: 1.0 normal, 1.5 = daha yavas/guvenli. "=" ile baslayan etiket yalnizca ad TAMAMEN esitse eslesir.

SABLON YEDEGI (istege bagli): bir dugmenin kirpilmis ekran goruntusunu netflix_assets/<anahtar>.png
  olarak koy. Anahtarlar: search, play, pause, seek_back, seek_fwd, mute, unmute, fullscreen_enter,
  fullscreen_exit, next_episode, skip_intro, skip_recap, back_to_browse, close_modal, window_close.

TERMINALDEN:  python netflix_control.py "50 saniye ileri sar"
              python netflix_control.py --parse "sesi %30'a getir"     (calistirmadan sadece ayristirir)
              python netflix_control.py --selftest                      (ayristirici + film adi eslesme testleri)
              python netflix_control.py --diagnose
"""
from __future__ import annotations

import ctypes
import difflib
import importlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

__all__ = ["PLUGIN", "run", "parse_command"]

# ============================================================================
# 0. GENEL DURUM, AYARLAR, HATA SINIFI
# ============================================================================
try:
    _HERE = Path(__file__).resolve().parent
except NameError:  # etkilesimli kabuk
    _HERE = Path.cwd()

_CFG_FILE = _HERE / "netflix_control.json"
_ASSET_DIR = _HERE / "netflix_assets"
_DUMP_FILE = _HERE / "netflix_ui_dump.txt"

_DEFAULT_CFG: dict[str, Any] = {
    "maximize_window": True,        # pencereyi buyut (dar pencere menu adlarini gizler)
    "launch_timeout": 30,           # uygulamanin acilmasi icin en fazla saniye (TUM yontemler toplami)
    "ready_timeout": 20,            # acilistan sonra arayuzun okunabilir olmasi icin en fazla saniye
    "ui_timeout": 6,                # bir UI ogesini beklemek icin en fazla saniye
    "play_timeout": 20,             # Oynat'a basildiktan sonra oynatici gorunene kadar en fazla saniye
    "search_timeout": 12,           # arama sonuclarini beklemek icin en fazla saniye
    "max_retries": 3,               # bir adim (tikla+dogrula) icin EN FAZLA deneme sayisi
    "max_polls": 5,                 # bir seyin ekranda belirmesini beklerken en fazla ekran okuma sayisi
    "command_timeout": 90,          # tek komutun KESIN ust siniri (sn); dolunca islem durdurulur
    "blind_keys": False,            # True: durum okunamasa da Bosluk/M gibi acma-kapama tuslarina bas
    "speed": 1.0,                   # bekleme carpani (yavas PC icin 1.5-2.0)
    "seek_step_seconds": 10,        # Netflix ileri/geri dugmesinin adimi
    "seek_click_pause": 0.4,        # iki tik arasi bekleme (sn)
    "max_seek_clicks": 120,         # tek komutta en fazla tik (120 = 20 dakika)
    "volume_step_small": 10,        # "biraz arttir/kis" yuzde puani
    "volume_step_normal": 20,       # "sesi arttir" yuzde puani
    "volume_step_big": 40,          # "cok arttir" yuzde puani
    "volume_down_plain": "min",     # "sesi kıs" -> "min" (tamamen kis) | "step" (normal adim)
    "keyboard_fallback": True,      # UIA/sablon bulamazsa Netflix klavye kisayollari
    "force_accessibility": True,    # UIA bos donerse Windows'a "ekran okuyucu" bayragini bildir
    "language": "auto",             # sonuc mesaji dili: auto | tr | en
    "window_title_regex": "",       # Netflix penceresi icin ozel regex (istege bagli)
    "debug": False,
    "extra_labels": {},             # UI_LABELS'a eklenecek ek dugme adlari
}
_CFG: Optional[dict[str, Any]] = None
_LANG = "tr"
_PLAYER: Any = None
_RUN_LOCK = threading.RLock()       # iki komut ayni anda fare/klavye kullanmasin
_STATE: dict[str, Any] = {"hwnd": 0, "cls": "", "extra": [], "uia_ok": True}


class PluginError(Exception):
    """Kullaniciya sonuc olarak donen okunabilir hata."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


def _cfg() -> dict[str, Any]:
    global _CFG
    if _CFG is None:
        _CFG = dict(_DEFAULT_CFG)
        try:
            if _CFG_FILE.exists():
                _CFG.update(json.loads(_CFG_FILE.read_text(encoding="utf-8")))
        except Exception as exc:  # bozuk ayar dosyasi eklentiyi durdurmasin
            print(f"[netflix_control] Ayar dosyasi okunamadi: {exc}")
    return _CFG


def _dbg(msg: str) -> None:
    if _cfg().get("debug"):
        print(f"[netflix_control] {msg}")


def _retries() -> int:
    """Bir adim icin en fazla deneme sayisi (ayar: max_retries, varsayilan 3)."""
    try:
        return max(1, min(10, int(_cfg().get("max_retries", 3))))
    except (TypeError, ValueError):
        return 3


def _polls() -> int:
    """Bir seyin belirmesini beklerken en fazla ekran okuma sayisi (ayar: max_polls, varsayilan 5)."""
    try:
        return max(1, min(30, int(_cfg().get("max_polls", 5))))
    except (TypeError, ValueError):
        return 5


_DEADLINE = 0.0        # komutun kesin bitis zamani (0 = sinir yok)
_DEADLINE_SEC = 0      # (hata mesaji icin) verilen toplam sure


def _set_deadline(seconds: float) -> None:
    global _DEADLINE, _DEADLINE_SEC
    _DEADLINE_SEC = int(seconds)
    _DEADLINE = (time.time() + seconds) if seconds > 0 else 0.0


def _extend_deadline(seconds: float) -> None:
    global _DEADLINE
    if _DEADLINE:
        _DEADLINE += seconds


def _check_deadline() -> None:
    """Komutun suresi dolduysa dongu ne olursa olsun durdur (PluginError 'gave_up')."""
    if _DEADLINE and time.time() > _DEADLINE:
        raise _fail("gave_up", sec=_DEADLINE_SEC)


def _sleep(sec: float) -> None:
    """`sec` saniye x ayardaki speed carpani kadar bekle (komut suresi dolduysa durdurur)."""
    _check_deadline()
    time.sleep(max(0.0, sec * float(_cfg().get("speed", 1.0))))


def _is_failsafe(exc: BaseException) -> bool:
    return pyautogui is not None and isinstance(exc, pyautogui.FailSafeException)


# ============================================================================
# 1. SONUC MESAJLARI (Turkce + Ingilizce)
# ============================================================================
_MSG: dict[str, dict[str, str]] = {
    "tr": {
        "not_windows": "Bu eklenti yalnızca Windows'ta çalışır.",
        "deps_failed": "Gerekli kütüphaneler kurulamadı. Elle deneyin: pip install {pkgs}",
        "app_missing": ("Netflix uygulaması bulunamadı ya da açılamadı. Microsoft Store'dan Netflix'i "
                        "kurup tekrar deneyin."),
        "ui_not_ready": ("Netflix penceresi açıldı ama arayüz öğeleri okunamadı. Birkaç saniye bekleyip "
                         "tekrar deneyin; olmazsa 'diagnose' eylemini çalıştırın."),
        "not_logged_in": "Netflix'te oturum açılmamış görünüyor. Lütfen önce uygulamada giriş yapın.",
        "profile_screen": "Netflix profil seçim ekranında. Lütfen önce bir profil seçin.",
        "need_title": "Hangi film ya da diziyi açayım?",
        "need_volume": "Sesi nasıl ayarlayayım? (ör. 'sesi %50 yap', 'sesi biraz arttır', 'sesi kapat')",
        "unknown_cmd": ("Ne yapacağımı anlayamadım. Örnekler: \"Squid Game aç\", \"filmi durdur\", "
                        "\"50 saniye ileri sar\", \"sesi %30'a getir\", \"introyu atla\", \"tam ekran yap\", "
                        "\"filmi kapat\", \"Netflix'i kapat\"."),
        "app_opened": "Netflix uygulaması açık.",
        "no_player": "Şu anda oynatılan bir film/dizi yok.",
        "search_btn_missing": "Netflix'te arama düğmesi bulunamadı.",
        "search_box_missing": "Netflix'te arama çubuğu açılamadı.",
        "title_not_found": ("Netflix'te '{title}' adlı bir film/dizi bulamadım; arama sonuçlarında "
                            "yok.{hint} (Yanlış bir yapım açmamak için hiçbir şey açmadım.)"),
        "title_hint": " Aramada çıkanlar: {names}.",
        "title_failed": ("'{title}' bulundu ama {n} denemede oynatma başlatılamadı. Yanlış bir yapımı "
                         "oynatmamak için durdum. Görünen pencerelerin dökümü: {path}"),
        "title_playing": "'{title}' açıldı ve oynatılıyor.",
        "title_playing_near": ("'{want}' adıyla birebir sonuç yoktu; ekrandaki en yakın sonuç olan "
                               "'{got}' açıldı ve oynatılıyor."),
        "search_type_failed": ("'{title}' arama kutusuna yazılamadı ({n} deneme). Arama ekranını kontrol "
                               "edip tekrar söyleyin."),
        "search_no_response": ("'{title}' için arama sonuçları {sec} saniyede yüklenmedi; film var mı yok mu "
                               "anlayamadım (internet/Netflix yavaş olabilir). Biraz sonra tekrar söyleyin."),
        "gave_up": ("İşlem {sec} saniye içinde tamamlanamadı; sonsuza kadar denememek için durdurdum. "
                    "Netflix penceresini kontrol edip tekrar söyleyin."),
        "gave_up_tries": "{what} {n} denemeye rağmen gerçekleşmedi; durdurdum.",
        "state_unknown": ("{what} şu an okunamadı; yanlış tuşa basıp işi tersine çevirmemek için "
                          "hiçbir tuşa basmadım."),
        "state_unverified": "{what} yapıldı ama sonucu doğrulanamadı; tekrar basmadım.",
        "paused": "Oynatma durduruldu.",
        "already_paused": "Oynatma zaten durdurulmuş.",
        "resumed": "Oynatma devam ediyor.",
        "already_playing": "Zaten oynatılıyor.",
        "toggled_unknown": "Boşluk tuşuna basıldı (oynatma durumu okunamadığı için doğrulanamadı).",
        "playing_state": "Oynatma durumu",
        "mute_state": "Ses (sessiz) durumu",
        "vol_state": "Ses seviyesi",
        "fs_state": "Tam ekran durumu",
        "controls_missing": "{what} düğmesi bulunamadı.",
        "seek_fwd": "{sec} saniye ileri sarıldı ({n} kez ileri düğmesine basıldı).",
        "seek_back": "{sec} saniye geri sarıldı ({n} kez geri düğmesine basıldı).",
        "seek_round": " (İstenen {want} sn, Netflix 10'ar saniyelik adımlarla sardığı için en yakın değer.)",
        "seek_clamp": " (Tek komutta en fazla {n} tık atılır, bu yüzden sınırlandı.)",
        "seek_kb": " (Düğme okunamadığı için klavye okları kullanıldı.)",
        "vol_muted": "Ses kapatıldı (sessize alındı).",
        "vol_unmuted": "Ses açıldı.",
        "vol_already_muted": "Ses zaten kapalı.",
        "vol_already_unmuted": "Ses zaten açık.",
        "vol_set": "Ses %{pct} seviyesine getirildi.",
        "vol_already_set": "Ses zaten %{pct} seviyesinde.",
        "vol_already_max": "Ses zaten en yüksek seviyede.",
        "vol_already_min": "Ses zaten en düşük seviyede (%{pct}).",
        "vol_not_reached": "Ses istenen seviyeye getirilemedi (şu an %{pct}; {n} deneme yapıldı).",
        "vol_set_approx": "Ses yaklaşık %{pct} seviyesine getirildi (ses çubuğu okunamadı).",
        "vol_up": "Ses artırıldı (şu an yaklaşık %{pct}).",
        "vol_down": "Ses kısıldı (şu an yaklaşık %{pct}).",
        "vol_up_kb": "Ses artırıldı (klavye ok tuşlarıyla, düzey okunamadı).",
        "vol_down_kb": "Ses kısıldı (klavye ok tuşlarıyla, düzey okunamadı).",
        "next_ok": "Sonraki bölüme geçildi.",
        "next_missing": "'Sonraki Bölüm' düğmesi bulunamadı (bu bir film ya da dizinin son bölümü olabilir).",
        "skip_intro": "Intro atlandı.",
        "skip_recap": "Özet atlandı.",
        "skip_credits": "Jenerik atlandı.",
        "skip_other": "{what} atlandı.",
        "skip_kb": "'S' tuşuna basıldı (düğme okunamadığı için).",
        "skip_none": "Şu anda atlanacak bir intro/özet düğmesi görünmüyor.",
        "fs_on": "Tam ekrana geçildi.",
        "fs_off": "Tam ekrandan çıkıldı.",
        "fs_already_on": "Zaten tam ekran.",
        "fs_already_off": "Zaten tam ekranda değil.",
        "fs_failed": "Tam ekran durumu {n} denemede değişmedi.",
        "movie_closed": "Film kapatıldı; Netflix gözat/arama ekranına dönüldü.",
        "no_movie": "Kapatılacak açık bir film/dizi ya da detay penceresi yok.",
        "movie_unconfirmed": "Geri/çıkış düğmesine basıldı ama oynatıcının kapandığı doğrulanamadı.",
        "app_closed": "Netflix kapatıldı.",
        "app_not_running": "Netflix zaten kapalı.",
        "app_close_failed": "Netflix penceresi kapatılamadı.",
        "aborted": "Fare köşesi güvenlik önlemiyle durduruldu.",
        "diag_ok": "{n} arayüz öğesi okundu ve şuraya yazıldı: {path}",
        "failed": "Netflix {action} işlemi başarısız: {err}",
    },
    "en": {
        "not_windows": "This plugin only works on Windows.",
        "deps_failed": "Could not install the required libraries. Try manually: pip install {pkgs}",
        "app_missing": ("The Netflix app was not found or could not be opened. Install it from the "
                        "Microsoft Store and try again."),
        "ui_not_ready": ("The Netflix window opened but its UI could not be read. Wait a few seconds and "
                         "retry; otherwise run the 'diagnose' action."),
        "not_logged_in": "You do not seem to be logged in to Netflix. Please sign in inside the app first.",
        "profile_screen": "Netflix is on the profile selection screen. Please pick a profile first.",
        "need_title": "Which movie or show should I open?",
        "need_volume": "How should I change the volume? (e.g. 'set volume to 50', 'volume up a bit', 'mute')",
        "unknown_cmd": ("I could not work out what to do. Examples: \"play Squid Game\", \"pause\", "
                        "\"skip forward 50 seconds\", \"set volume to 30\", \"skip intro\", \"full screen\", "
                        "\"close the movie\", \"close Netflix\"."),
        "app_opened": "The Netflix app is open.",
        "no_player": "Nothing is playing right now.",
        "search_btn_missing": "Could not find the Netflix search button.",
        "search_box_missing": "Could not open the Netflix search box.",
        "title_not_found": ("I could not find a movie/show called '{title}' in the Netflix search "
                            "results.{hint} (I did not open anything, so a wrong title is not played.)"),
        "title_hint": " Search showed: {names}.",
        "title_failed": ("Found '{title}' but playback did not start after {n} attempts. I stopped so a "
                         "wrong title is not played. A dump of the visible windows: {path}"),
        "title_playing": "'{title}' is open and playing.",
        "title_playing_near": ("There was no exact result for '{want}'; opened the closest one on screen, "
                               "'{got}', and it is playing."),
        "search_type_failed": ("Could not type '{title}' into the search box ({n} attempts). Check the "
                               "search screen and try again."),
        "search_no_response": ("The search results for '{title}' did not load within {sec} seconds, so I "
                               "cannot tell whether it exists (Netflix or the network may be slow). Try "
                               "again in a moment."),
        "gave_up": ("The command could not finish within {sec} seconds, so I stopped instead of retrying "
                    "forever. Check the Netflix window and ask again."),
        "gave_up_tries": "{what} did not happen after {n} attempts; stopped.",
        "state_unknown": ("{what} could not be read right now; I pressed no key so I would not flip it "
                          "the wrong way."),
        "state_unverified": "{what} was changed but the result could not be verified; I did not press again.",
        "paused": "Playback paused.",
        "already_paused": "Playback was already paused.",
        "resumed": "Playback resumed.",
        "already_playing": "Already playing.",
        "toggled_unknown": "Pressed Space (the playback state could not be read, so it is unconfirmed).",
        "playing_state": "The playback state",
        "mute_state": "The mute state",
        "vol_state": "The volume level",
        "fs_state": "The full-screen state",
        "controls_missing": "The {what} button was not found.",
        "seek_fwd": "Skipped forward {sec} seconds ({n} clicks on the forward button).",
        "seek_back": "Went back {sec} seconds ({n} clicks on the back button).",
        "seek_round": " (Requested {want}s; Netflix seeks in 10-second steps, so this is the closest value.)",
        "seek_clamp": " (Limited to {n} clicks per command.)",
        "seek_kb": " (The button could not be read, so the arrow keys were used.)",
        "vol_muted": "Volume muted.",
        "vol_unmuted": "Volume unmuted.",
        "vol_already_muted": "Already muted.",
        "vol_already_unmuted": "Already unmuted.",
        "vol_set": "Volume set to {pct}%.",
        "vol_already_set": "Volume is already at {pct}%.",
        "vol_already_max": "Volume is already at maximum.",
        "vol_already_min": "Volume is already at the minimum ({pct}%).",
        "vol_not_reached": "Could not reach the requested volume (now {pct}%; {n} attempts made).",
        "vol_set_approx": "Volume set to about {pct}% (the slider could not be read).",
        "vol_up": "Volume increased (now about {pct}%).",
        "vol_down": "Volume decreased (now about {pct}%).",
        "vol_up_kb": "Volume increased (arrow keys, level not readable).",
        "vol_down_kb": "Volume decreased (arrow keys, level not readable).",
        "next_ok": "Went to the next episode.",
        "next_missing": "No 'Next Episode' button found (this may be a movie or the last episode).",
        "skip_intro": "Intro skipped.",
        "skip_recap": "Recap skipped.",
        "skip_credits": "Credits skipped.",
        "skip_other": "{what} skipped.",
        "skip_kb": "Pressed 'S' (the button could not be read).",
        "skip_none": "There is no skip intro/recap button on screen right now.",
        "fs_on": "Entered full screen.",
        "fs_off": "Left full screen.",
        "fs_already_on": "Already in full screen.",
        "fs_already_off": "Not in full screen.",
        "fs_failed": "The full-screen state did not change after {n} attempts.",
        "movie_closed": "Movie closed; back on the Netflix browse/search screen.",
        "no_movie": "There is no open movie/show or detail window to close.",
        "movie_unconfirmed": "Pressed back/exit but could not confirm that the player closed.",
        "app_closed": "Netflix closed.",
        "app_not_running": "Netflix is not running.",
        "app_close_failed": "Could not close the Netflix window.",
        "aborted": "Stopped by the mouse-corner FailSafe.",
        "diag_ok": "Read {n} UI elements and wrote them to: {path}",
        "failed": "Netflix {action} failed: {err}",
    },
}


def _t(key: str, **kw: Any) -> str:
    table = _MSG.get(_LANG) or _MSG["tr"]
    return (table.get(key) or _MSG["en"][key]).format(**kw)


def _fail(key: str, **kw: Any) -> PluginError:
    return PluginError(_t(key, **kw), key)


# ============================================================================
# 2. BAGIMLILIKLAR (tembel import + otomatik kurulum)
# ============================================================================
_REQUIRED = {"pyautogui": "pyautogui", "pyperclip": "pyperclip", "PIL": "pillow", "pywinauto": "pywinauto"}

pyautogui: Any = None
pyperclip: Any = None
_UIAElementInfo: Any = None


def _ensure_dependencies() -> None:
    missing = [pip for mod, pip in _REQUIRED.items() if importlib.util.find_spec(mod) is None]
    if not missing:
        return
    try:
        print(f"[netflix_control] Eksik paketler kuruluyor: {', '.join(missing)}")
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *missing],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        importlib.invalidate_caches()
    except Exception as exc:
        raise PluginError(_t("deps_failed", pkgs=" ".join(missing)) + f" ({exc})", "deps_failed")


def _load_libs() -> None:
    """Kutuphaneleri ilk kullanimda yukle (Windows disinda hata verir)."""
    global pyautogui, pyperclip, _UIAElementInfo
    if pyautogui is not None:
        return
    if sys.platform != "win32":
        raise _fail("not_windows")
    _ensure_dependencies()
    try:                                   # UIA ve pyautogui koordinatlari ayni olsun
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    from pywinauto.uia_element_info import UIAElementInfo  # noqa: WPS433
    import pyautogui as _pg
    import pyperclip as _pc
    # The emergency brake goes on the library, not on the call sites: this
    # plugin drives the mouse and the keyboard directly, and a brake that
    # lives in one of twenty-eight call sites is a brake that is missing
    # from the twenty-ninth. `core.guard` wraps every function that moves
    # something, so a stop engaged by the user stops this too.
    from core.guard import brake_pyautogui
    brake_pyautogui(_pg)
    _pg.FAILSAFE = True      # fare sol ust kose = acil durdurma
    _pg.PAUSE = 0.05
    pyautogui, pyperclip, _UIAElementInfo = _pg, _pc, UIAElementInfo


# ============================================================================
# 3. METIN YARDIMCILARI + UI ETIKETLERI (Turkce + Ingilizce)
# ============================================================================
_TR_MAP = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g",
                         "ç": "c", "Ç": "c", "ö": "o", "Ö": "o", "ü": "u", "Ü": "u"})


def _norm(text: str) -> str:
    """Kucuk harf, aksan temizle, tirnaklari birlestir, bosluklari sadelestir (Turkce i/I guvenli)."""
    text = (text or "").translate(_TR_MAP)
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("’", "'").replace("‘", "'").replace("…", "...")
    return re.sub(r"\s+", " ", text).strip()


def _norm_label(text: str) -> str:
    """UI adlarini karsilastirmak icin: normalle ve iki uctaki noktalama isaretlerini at."""
    return re.sub(r"^[^\w]+|[^\w]+$", "", _norm(text))


def _squash(text: str) -> str:
    """Film adi karsilastirmasi: yalniz harf/rakam (HER alfabe) ve tek bosluk; '&' -> 'and'."""
    t = _norm(text).replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[\W_]+", " ", t)).strip()


# "=" ile baslayan etiket YALNIZCA ad tamamen esitse eslesir. Etiket eklemek icin
# netflix_control.json -> extra_labels kullan (ya da bu tabloyu genislet).
UI_LABELS: dict[str, dict[str, list[str]]] = {
    "search": {  # sol/ust menudeki arama simgesi
        "en": ["search", "search icon", "=find"],
        "tr": ["ara", "arama", "arama yap", "arama simgesi"]},
    "search_box": {  # arama metin kutusu (Edit)
        "en": ["search", "titles, people, genres", "search titles, people, genres",
               "search for titles, people, genres", "movies, tv shows, people, genres"],
        "tr": ["ara", "arama", "başlıklar, kişiler, türler", "film, dizi, kişi, tür",
               "filmler, diziler, kişiler, türler", "başlık, kişi, tür", "film, dizi, kişi, tür ara"]},
    "search_clear": {
        "en": ["=clear", "clear search", "clear text", "clear search text"],
        "tr": ["=temizle", "aramayı temizle", "metni temizle", "arama metnini temizle"]},
    "play": {  # detay penceresindeki / oynaticidaki Oynat-Devam
        "en": ["play", "play now", "resume", "continue watching", "watch now", "play episode"],
        "tr": ["oynat", "şimdi oynat", "devam et", "devam ettir", "izlemeye devam et", "şimdi izle",
               "izle", "bölümü oynat"]},
    "pause": {
        "en": ["pause"], "tr": ["duraklat", "durdur"]},
    "play_toggle": {  # OYNATICIDAKI oynat/devam dugmesi (durum okumak icin; 'sonraki bolumu oynat' haric)
        "en": ["play", "resume", "play video", "resume playback"],
        "tr": ["oynat", "devam et", "devam ettir", "sürdür", "videoyu oynat"]},
    "next_episode": {
        "en": ["next episode", "play next episode", "next ep", "=next"],
        "tr": ["sonraki bölüm", "sonraki bölümü oynat", "bir sonraki bölüm", "sonraki bölüme geç",
               "=sonraki"]},
    "skip_intro": {
        "en": ["skip intro", "skip the intro", "skip opening"],
        "tr": ["introyu atla", "intro'yu atla", "girişi atla", "giriş atla", "intro atla",
               "açılışı atla", "açılış jeneriğini atla"]},
    "skip_recap": {
        "en": ["skip recap", "skip previously", "skip summary"],
        "tr": ["özeti atla", "özet atla", "önceki bölüm özetini atla", "bölüm özetini atla",
               "recap atla"]},
    "skip_credits": {
        "en": ["skip credits", "skip ending credits"],
        "tr": ["jeneriği atla", "jenerik atla", "kapanış jeneriğini atla", "bitiş jeneriğini atla"]},
    "skip_any": {
        "en": ["skip"], "tr": ["atla"]},
    "fullscreen_enter": {
        "en": ["full screen", "fullscreen", "enter full screen", "enter fullscreen"],
        "tr": ["tam ekran", "tam ekrana geç", "tam ekranı aç", "tam ekran yap", "tam ekran modu"]},
    "fullscreen_exit": {
        "en": ["exit full screen", "exit fullscreen", "leave full screen", "leave fullscreen"],
        "tr": ["tam ekrandan çık", "tam ekranı kapat", "tam ekrandan çıkış",
               "tam ekran modundan çık"]},
    "mute": {
        "en": ["mute", "mute volume"],
        "tr": ["sessize al", "sesi kapat", "sustur", "sessiz"]},
    "unmute": {
        "en": ["unmute", "unmute volume"],
        "tr": ["sesi aç", "sessizden çık", "sessiz modunu kapat"]},
    "volume_button": {
        "en": ["volume", "sound"], "tr": ["ses", "ses düzeyi", "ses seviyesi"]},
    "volume_slider": {
        "en": ["volume", "volume slider", "volume level"],
        "tr": ["ses", "ses kaydırıcısı", "ses düzeyi", "ses seviyesi", "ses denetimi"]},
    "back_to_browse": {  # oynaticinin sol ustundeki geri/cikis oku (belirgin adlar)
        "en": ["back to browse", "back to browsing", "back to home", "back to netflix",
               "return to browse"],
        "tr": ["gözat'a geri dön", "gözatmaya geri dön", "gözat sayfasına dön", "gözat ekranına dön",
               "ana sayfaya dön", "göz atmaya dön", "gözatmaya dön", "gözat'a dön", "geri dön"]},
    "back_generic": {  # yalnizca oynaticidayken ve sol ust bolgede aranir
        "en": ["=back", "=go back"], "tr": ["=geri", "=geri git", "=geri dön"]},
    "close_modal": {  # detay penceresinin carpisi (pencere basligindaki Kapat hariç tutulur)
        "en": ["=close", "=dismiss", "=x", "=close dialog"], "tr": ["=kapat", "=x"]},
    "window_close": {  # Windows pencere basligindaki X
        "en": ["=close"], "tr": ["=kapat"]},
    "whos_watching": {
        "en": ["who's watching", "who is watching"], "tr": ["kim izliyor"]},
    "password": {
        "en": ["password"], "tr": ["şifre", "parola"]},
    "not_now": {
        "en": ["=not now", "=maybe later"], "tr": ["=şimdi değil", "=daha sonra"]},
}

# Bir anahtar icin ad bu kelimeleri iceriyorsa eslesme yok sayilir
_EXCLUDES: dict[str, tuple[str, ...]] = {
    "play": ("trailer", "fragman", "preview", "onizleme", "sample", "teaser"),
    "fullscreen_enter": ("exit", "leave", "cik", "kapat", "quit", "windowed", "kucult"),
    "mute": ("unmute", "sesi ac", "sessizden"),
    "next_episode": ("download", "indir"),
    "play_toggle": ("next", "sonraki", "episode", "bolum", "trailer", "fragman", "preview", "onizleme",
                    "teaser", "sample", "download", "indir"),
}

_LABELS_N: Optional[dict[str, list[str]]] = None


def _labels(key: str) -> list[str]:
    """Bir anahtarin tum dillerdeki normalize edilmis etiketleri ('=' oneki korunur)."""
    global _LABELS_N
    if _LABELS_N is None:
        merged: dict[str, dict[str, list[str]]] = {k: {l: list(v) for l, v in d.items()}
                                                    for k, d in UI_LABELS.items()}
        for k, d in (_cfg().get("extra_labels") or {}).items():
            for lang, arr in (d or {}).items():
                merged.setdefault(k, {}).setdefault(lang, []).extend(arr)
        _LABELS_N = {}
        for k, d in merged.items():
            out: list[str] = []
            for arr in d.values():
                for s in arr:
                    n = _norm_label(s.lstrip("="))
                    if n:
                        out.append(("=" if s.startswith("=") else "") + n)
            _LABELS_N[k] = out
    return _LABELS_N.get(key, [])


_MAX_NAME_WORDS = 8  # daha uzun adlar "iceriyor" eslesmesinde yok sayilir (paragraflar)


def _score(name: str, label: str) -> int:
    """0 = eslesme yok; 100 = tam; 40-90 = etiketi tam kelime olarak iceriyor (kisa ad = yuksek puan)."""
    exact_only = label.startswith("=")
    if exact_only:
        label = label[1:]
    if not label:
        return 0
    if name == label:
        return 100
    if exact_only:
        return 0
    words = name.split()
    if not words or len(words) > _MAX_NAME_WORDS:
        return 0
    if re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", name):
        return 40 + int(50 * len(label.split()) / len(words))
    return 0


def _seek_kind(norm: str) -> str:
    """Bir dugme adi 10 sn ileri/geri dugmesi mi? 'back' | 'fwd' | ''  (TR + EN, her iki tasarim)."""
    if not norm or len(norm.split()) > 6:
        return ""
    if re.search(r"browse|gozat|episode|bolum|intro|giris|recap|ozet|credit|jenerik|menu|home|ana sayfa",
                 norm):
        return ""
    has_unit = (re.search(r"(?<!\w)10(?!\w)", norm)
                or re.search(r"second|saniye|(?<!\w)sec(?!\w)|(?<!\w)sn(?!\w)|seek|(?<!\w)on sn", norm))
    if not has_unit:
        return ""
    if re.search(r"(?<!\w)(back|backward|rewind|replay|geri|onceki)(?!\w)", norm):
        return "back"
    if re.search(r"(?<!\w)(forward|ahead|ileri|skip|sonraki)(?!\w)", norm):
        return "fwd"
    return ""


# ============================================================================
# 4. SAYI/SURE AYRISTIRMA + KOMUT AYRISTIRICI (Turkce + Ingilizce)
# ============================================================================
_NW_UNITS = {"sifir": 0, "bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7,
             "sekiz": 8, "dokuz": 9, "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
             "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
             "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
             "eighteen": 18, "nineteen": 19}
_NW_TENS = {"on": 10, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50, "altmis": 60, "yetmis": 70,
            "seksen": 80, "doksan": 90, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
            "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_NUM_RE = re.compile(r"^([+\-\u2212\u2013])?(\d+(?:\.\d+)?)$")


def _num_words(toks: list[str], i: int) -> Optional[tuple[float, int]]:
    """Yazi ile yazilmis sayi (yirmi bes, two hundred, yarim, iki bucuk): (deger, sonraki indeks)."""
    n = len(toks)
    if i >= n:
        return None
    if toks[i] in ("yarim", "half"):
        j = i + 1
        if j < n and toks[j] in ("a", "an"):
            j += 1
        return 0.5, j
    j, total, cur, got = i, 0.0, 0.0, False
    while j < n:
        t = toks[j]
        if t in _NW_UNITS:
            cur += _NW_UNITS[t]
            got = True
        elif t in _NW_TENS:
            cur += _NW_TENS[t]
            got = True
        elif t in ("yuz", "hundred"):
            total += (cur or 1) * 100
            cur = 0.0
            got = True
        elif t in ("and", "ve") and got and j + 1 < n and (toks[j + 1] in _NW_UNITS or toks[j + 1] in _NW_TENS):
            pass
        else:
            break
        j += 1
    if not got:
        return None
    val = total + cur
    if j < n and toks[j].startswith("bucuk"):
        val += 0.5
        j += 1
    return val, j


def _unit_mult(tok: str) -> int:
    """Sure biriminin saniye karsiligi (0 = birim degil)."""
    tok = tok.strip(".,;")
    if tok.startswith("saniye") or tok in ("sn", "sec", "secs", "second", "seconds", "s", "sny"):
        return 1
    if tok.startswith("dakika") or tok in ("dk", "dak", "min", "mins", "minute", "minutes", "m"):
        return 60
    if tok.startswith("saat") or tok in ("hour", "hours", "h", "hr", "hrs"):
        return 3600
    return 0


def _parse_duration(norm: str) -> tuple[int, str, bool, Optional[int]]:
    """
    Metindeki sureyi cikar. Donus: (toplam_saniye, isaret '+'/'-'/'', birimli_sure_var_mi, birimsiz_sayi)
    '1 dakika 30 saniye' -> 90 | '+30 sn' -> 30,'+' | 'iki buçuk dakika' -> 150 | '-40' -> bare 40,'-'.
    """
    s = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", norm)
    s = re.sub(r"(\d),(\d)", r"\1.\2", s)
    s = re.sub(r"(?<=\d)'\w*", "", s)
    s = re.sub(r"(\d+):(\d{2})", r"\1 dakika \2 saniye", s)
    s = re.sub(r"(?<=\d)(?=[a-z])", " ", s)
    toks = [t.strip(".,;!?'\"()") for t in s.split()]
    total, found, sign, bare = 0.0, False, "", None
    i = 0
    while i < len(toks):
        m = _NUM_RE.match(toks[i])
        val: Optional[float] = None
        j = i + 1
        if m:
            val = float(m.group(2))
            sg = {"+": "+", "-": "-", "\u2212": "-", "\u2013": "-"}.get(m.group(1) or "", "")
        else:
            nw = _num_words(toks, i)
            sg = ""
            if nw:
                val, j = nw
        if val is None:
            i += 1
            continue
        mult = _unit_mult(toks[j]) if j < len(toks) else 0
        if mult:
            total += val * mult
            found = True
            sign = sign or sg
            i = j + 1
        else:
            if m and bare is None:
                bare = int(val)
                sign = sign or sg
            i = j if m else i + 1
    return int(round(total)), sign, found, bare


# --- komut ayristirici -------------------------------------------------------
_FILLER = frozenset("""
netflix netflixte netflixten netflixi netflixe netflixde netflixin nflx uygulama uygulamayi uygulamada
uygulamasi app application window pencere pencereyi programi program
please pls lutfen bana benim icin ile ve de da ki mi mu misin musun misiniz
to on in at for my me and or it this that i want wanna would like can you could
su bu sey simdi hemen hadi haydi
film filmi filmini filme filmin filmler movie movies dizi dizisi dizisini diziyi diziye dizin show series tv
title video videoyu
izlemek istiyorum isterim istiyom et ettir edin eder edelim yap yapar yapsana
""".split())

_OPEN_VERBS = frozenset("""
ac acar acarmisin acsana acin acalim izle izlet izleyelim oynat oynatsana oynatin oynatalim baslat
baslatsana calistir aratip arat ara arar bul bulsana goster getir
play watch open launch search find show start put let lets run
""".split())
_OPEN_APP_VERBS = frozenset("ac acar acsana acin open launch start baslat baslatsana calistir run".split())
_PAUSE_WORDS = frozenset("durdur durdursana durdurun duraklat duraklatsana dur pause stop hold beklet bekle dondur".split())
_RESUME_WORDS = frozenset("devam resume continue unpause surdur surdurun oynat oynatsana oynatin play baslat start calistir".split())
_DIR_FWD = frozenset("ileri ileriye ilerle ilerlet forward forwards ahead ff fastforward".split())
_DIR_BACK = frozenset("geri geriye gerile back backward backwards rewind rw".split())
_SEEK_VERBS = frozenset("sar sarsana al alsana git gec atla atlat skip seek jump move go et yap".split())
_SES_WORDS = frozenset("ses sesi sesini sesine sesin sesimi sesim sesle sesler seslerini".split())
_SMALL_WORDS = frozenset("biraz birazcik azicik az hafif hafifce little bit slightly slight tik bitik cimdik".split())
_BIG_WORDS = frozenset("cok fazla epey bayagi much lot alot extra".split())

_TR_SUFFIX = {"a", "e", "ya", "ye", "i", "u", "yi", "yu", "in", "un", "nin", "nun", "da", "de", "ta",
              "te", "dan", "den", "tan", "ten", "la", "le", "yla", "yle", "na", "ne", "ki", "ni", "nu",
              "nda", "nde", "ndan", "nden", "dir", "dur", "tir", "tur"}
_QUOTE_RE = re.compile(r"\"([^\"]+)\"|“([^”]+)”|«([^»]+)»|(?<!\w)'([^']+)'(?!\w)|(?<!\w)‘([^’]+)’(?!\w)")


def _split_title(text: str) -> tuple[str, str]:
    """(tirnak/iki nokta ile verilen film adi, komutun geri kalani)."""
    qm = _QUOTE_RE.search(text)
    if qm:
        hint = next(g for g in qm.groups() if g)
        return hint.strip(), (text[:qm.start()] + " " + text[qm.end():]).strip()
    head, sep, tail = text.partition(":")
    if sep and tail.strip() and re.search(r"[^\W\d_]\s*$", head):
        return tail.strip(), head.strip()
    return "", text


def _tokenize(head: str) -> list[dict]:
    toks: list[dict] = []
    for chunk in head.split():
        raw = chunk.strip(",;!?()[]{}\"“”«»").rstrip(".")
        if not raw:
            continue
        n = _norm(raw)
        apos = "'" in n
        base = n.split("'")[0] if apos else n
        suffix = n.split("'", 1)[1] if apos else ""
        toks.append({"raw": raw, "n": n, "base": base, "suffix": suffix,
                     "apos": apos and suffix in _TR_SUFFIX, "apos_any": apos})
    return toks


def _is_filler(w: str) -> bool:
    return w in _FILLER or w.startswith("netflix")


def _is_pause(w: str) -> bool:
    return w in _PAUSE_WORDS or w.startswith(("durdur", "duraklat"))


def _is_resume(w: str) -> bool:
    return w in _RESUME_WORDS or w.startswith(("devam", "surdur"))


def _pct_from_text(norm: str) -> Optional[int]:
    """'%50', '50%', 'yuzde elli', '30'a', 'volume 40' -> 0..100 (yoksa None)."""
    m = re.search(r"%\s*(\d{1,3})|(\d{1,3})\s*%", norm)
    if m:
        return min(100, int(m.group(1) or m.group(2)))
    toks = re.sub(r"(?<=\d)'\w*", "", norm).replace("'", " ").split()
    for i, t in enumerate(toks):
        if t in ("yuzde", "percent") and i + 1 < len(toks):
            nw = _num_words(toks, i + 1)
            if nw:
                return min(100, int(nw[0]))
    for i, t in enumerate(toks):
        if re.fullmatch(r"\d{1,3}", t):
            return min(100, int(t))
        if t in ("percent", "yuzde") and i > 0 and re.fullmatch(r"\d{1,3}", toks[i - 1]):
            return min(100, int(toks[i - 1]))
    return None


def _parse_volume(words: list[str], norm: str) -> dict[str, Any]:
    """Ses komutu -> {'mode': mute|unmute|open|set|up|down, 'level':int, 'amount':int, 'size':...}."""
    W = set(words)

    def has(*stems: str) -> bool:
        return any(w.startswith(stems) for w in words)

    unmute = ("unmute" in W or has("sessizden")
              or (has("sessiz") and has("cik", "kaldir", "bitir", "ac"))
              or ("geri" in W and "ac" in W))
    if unmute:
        return {"mode": "unmute"}
    up = has("arttir", "artir", "yukselt", "yuksel", "increase", "raise", "higher", "louder", "boost",
             "coskun") or "up" in W
    down = (has("azalt", "dusur", "alcalt", "decrease", "reduce", "lower", "quieter", "softer",
                "hafiflet", "kis") or "down" in W)
    small = bool(W & _SMALL_WORDS)
    big = bool(W & _BIG_WORDS)
    size = "small" if small and not big else "big" if big and not small else "normal"
    mute_kw = bool(W & {"mute", "muted", "sustur", "sessize", "sessizlestir"}) or has("sessiz", "sustur")
    off_kw = any(w in ("kapat", "kapa", "kes", "off") or w.startswith("kapat") for w in words)
    full_word = has("tamamen", "tamamiyle", "komple", "sonuna", "sonunu", "fulle", "full", "maks", "max")
    min_word = (has("minimum", "sifir") or bool(W & {"min", "lowest"})
                or ("en" in W and has("dusuk", "az")))
    max_word = "en" in W and has("yuksek", "fazla")
    half = has("yari", "yarim", "orta", "half", "middle")

    pct = _pct_from_text(norm)
    if pct is not None:
        if up or down:
            return {"mode": "down" if down and not up else "up", "amount": pct}
        return {"mode": "set", "level": pct}
    if half:
        return {"mode": "set", "level": 50}
    if min_word:
        return {"mode": "set", "level": 0}
    if full_word:
        if down:
            return {"mode": "set", "level": 0}
        if up or "ac" in W:
            return {"mode": "set", "level": 100}
        if mute_kw or off_kw:
            return {"mode": "mute"}
        return {"mode": "set", "level": 100}
    if max_word:
        return {"mode": "set", "level": 100}
    if mute_kw or (off_kw and not (up or down)):
        return {"mode": "mute"}
    if down:
        if (size == "normal" and any(w.startswith("kis") for w in words) and "daha" not in W
                and str(_cfg().get("volume_down_plain", "min")) == "min"):
            return {"mode": "down", "size": "min"}
        return {"mode": "down", "size": size}
    if up:
        return {"mode": "up", "size": size}
    if "ac" in W:
        return {"mode": "up", "size": size} if (small or big) else {"mode": "open"}
    return {}


def parse_command(text: str) -> dict[str, Any]:
    """
    Serbest metni {action, title, seconds, direction, vol, skip, hint} yapar.
    action == "" ise anlasilamadi. Eylemler: open_app, open_title, pause, resume, seek, volume,
    next_episode, skip, fullscreen, exit_fullscreen, close_movie, close_app, diagnose.
    """
    res: dict[str, Any] = {"action": "", "title": "", "seconds": 0, "direction": "", "vol": {},
                           "skip": "", "hint": ""}
    text = (text or "").strip()
    if not text:
        return res
    title_hint, head = _split_title(text)
    toks = _tokenize(head)
    words = [t["base"] for t in toks]
    norm = _norm(head)
    W = set(words)

    def has(*stems: str) -> bool:
        return any(w.startswith(stems) for w in words)

    def hasx(*exact: str) -> bool:
        return any(w in exact for w in words)

    netflix = has("netflix") or "nflx" in W
    core = [w for w in words if not _is_filler(w)]

    # 1) tanilama
    if hasx("diagnose", "diagnostic", "diagnostics", "dump", "teshis"):
        res["action"] = "diagnose"
        return res

    # 2) intro / ozet / jenerik atla
    tgt = ""
    if has("intro", "giris", "opening", "acilis"):
        tgt = "intro"
    elif has("ozet", "recap", "previously"):
        tgt = "recap"
    elif has("jeneri", "credit", "kapanis"):      # "jeneriği" -> "jenerigi" (ğ->g), kök: "jeneri"
        tgt = "credits"
    if tgt and (has("atla", "skip", "gec", "pass") or len(core) == 1):
        res.update(action="skip", skip=tgt)
        return res

    # 3) sonraki bolum
    has_next = has("sonrak", "sonrasi") or hasx("next")
    has_ep = has("bolum", "episode") or hasx("ep")
    other = [w for w in core if not (w.startswith(("sonrak", "bolum", "episode"))
                                     or w in {"next", "ep", "gec", "oynat", "ac", "git", "play", "go",
                                              "skip", "atla", "the", "a", "an", "one", "bir"})]
    if has_next and (has_ep or not other):
        res["action"] = "next_episode"
        return res

    # 4) tam ekran
    fs = (hasx("tam") and has("ekran")) or has("fullscreen") or (hasx("full") and has("screen"))
    exit_verb = has("cik", "kapat", "kucult", "exit", "leave", "kaldir", "iptal", "windowed", "normal") \
        or hasx("off")
    if (has("ekran") and has("kucult")) or (fs and exit_verb):
        res["action"] = "exit_fullscreen"
        return res
    if fs or (has("ekran") and has("buyut")):
        res["action"] = "fullscreen"
        return res

    # 5) ses
    vol_kw = (any(w in _SES_WORDS for w in words) or has("volume", "sessiz", "sessize", "sustur")
              or hasx("vol", "mute", "unmute", "louder", "quieter", "softer", "muted"))
    if vol_kw:
        res["action"] = "volume"
        res["vol"] = _parse_volume(words, norm)
        return res

    # 6) kapat: film mi uygulama mi
    close_v = (has("kapat", "kapa", "sonland", "bitir", "cikis", "close", "quit", "exit", "terk",
                   "birak", "kill") or hasx("cik", "cikin", "cikalim"))
    app_n = has("netflix", "uygulama", "program", "pencere", "application", "window") or hasx("app", "nflx")
    movie_n = has("film", "dizi", "bolum", "video", "movie", "show", "episode", "oynatici", "player", "izlem")
    geri_don = ("geri" in W and bool(W & {"don", "cik", "gel"})) or ("browse" in W and "back" in W) \
        or ("stop" in W and has("watching"))
    if close_v and app_n and not movie_n:
        res["action"] = "close_app"
        return res
    if close_v or geri_don:
        res["action"] = "close_movie"
        return res

    # 7) ileri / geri sar
    dur, sign, unit_found, bare = _parse_duration(norm)
    fwd = any(w in _DIR_FWD or w.startswith("ilerle") for w in words)
    back = any(w in _DIR_BACK for w in words)

    def seek_token(w: str) -> bool:
        return (w in _DIR_FWD or w in _DIR_BACK or w in _SEEK_VERBS or bool(_NUM_RE.match(w))
                or bool(_unit_mult(w)) or w in _NW_UNITS or w in _NW_TENS
                or w in ("yarim", "half", "bucuk", "a", "an", "yuz", "hundred"))

    only_seek = bool(core) and all(seek_token(w) for w in core)
    seek_verb = hasx("sar", "sarsana", "atla", "skip", "atlat", "seek", "jump")
    direction, seconds = "", 0
    if unit_found and (fwd or back or sign or seek_verb or only_seek):
        seconds = dur
        direction = "back" if (back and not fwd) else "fwd" if (fwd and not back) else \
            ("back" if sign == "-" else "fwd")
    elif (fwd or back) and only_seek:
        seconds = bare or 10
        direction = "back" if back and not fwd else "fwd"
    elif sign and bare and only_seek:
        seconds = bare
        direction = "back" if sign == "-" else "fwd"
    if direction:
        res.update(action="seek", seconds=int(seconds), direction=direction)
        return res

    # 8) bos "atla"/"skip" -> intro/ozet/jenerik (hangisi gorunuyorsa)
    if core and all(w in ("atla", "skip", "gec") for w in core):
        res.update(action="skip", skip="auto")
        return res

    # 9) film adi / durdur / devam / uygulamayi ac
    def cmd_like(t: dict) -> bool:
        w = t["base"]
        return _is_filler(w) or w in _OPEN_VERBS or _is_pause(w) or _is_resume(w)

    lo, hi = 0, len(toks)
    while lo < hi and cmd_like(toks[lo]):
        lo += 1
    while hi > lo and cmd_like(toks[hi - 1]):
        hi -= 1
    parts = [re.split(r"['’]", t["raw"])[0] if t["apos"] else t["raw"] for t in toks[lo:hi]]
    title = title_hint or " ".join(parts).strip()
    if _norm(title) in ("bir", "bi"):
        title = ""
    if title:
        res.update(action="open_title", title=title)
        return res
    if any(_is_pause(w) for w in words):
        res["action"] = "pause"
    elif netflix and any(w in _OPEN_APP_VERBS for w in words):
        res["action"] = "open_app"
    elif any(_is_resume(w) for w in words):
        res["action"] = "resume"
    elif netflix and all(_is_filler(w) for w in words):
        res["action"] = "open_app"
    return res


# ============================================================================
# 5. WINDOWS PENCERE YONETIMI (ctypes - ek bagimlilik yok)
# ============================================================================
_U32: Any = None


def _u32() -> Any:
    global _U32
    if _U32 is None:
        if sys.platform != "win32":
            raise _fail("not_windows")
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        H = wintypes.HWND
        u.IsWindowVisible.argtypes = [H]
        u.GetWindowTextLengthW.argtypes = [H]
        u.GetWindowTextW.argtypes = [H, wintypes.LPWSTR, ctypes.c_int]
        u.GetClassNameW.argtypes = [H, wintypes.LPWSTR, ctypes.c_int]
        u.IsIconic.argtypes = [H]
        u.IsZoomed.argtypes = [H]
        u.ShowWindow.argtypes = [H, ctypes.c_int]
        u.BringWindowToTop.argtypes = [H]
        u.SetForegroundWindow.argtypes = [H]
        u.GetForegroundWindow.restype = H
        u.GetWindowRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
        u.GetWindowThreadProcessId.argtypes = [H, ctypes.POINTER(wintypes.DWORD)]
        u.PostMessageW.argtypes = [H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        _U32 = u
    return _U32


def _enum_windows(titled_only: bool = True) -> list[tuple[int, str, str]]:
    """Gorunen ust duzey pencereler: (hwnd, baslik, sinif)."""
    from ctypes import wintypes
    u = _u32()
    out: list[tuple[int, str, str]] = []
    cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd: int, _lp: int) -> bool:
        try:
            if u.IsWindowVisible(hwnd):
                n = u.GetWindowTextLengthW(hwnd)
                if n > 0 or not titled_only:
                    title = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(hwnd, title, n + 1)
                    cls = ctypes.create_unicode_buffer(256)
                    u.GetClassNameW(hwnd, cls, 256)
                    out.append((int(hwnd), title.value, cls.value))
        except Exception:
            pass
        return True

    u.EnumWindows(cb_type(_cb), 0)
    return out


def _window_set() -> set[int]:
    return {h for h, _title, _cls in _enum_windows(titled_only=False)}


def _is_visible(hwnd: int) -> bool:
    try:
        return bool(_u32().IsWindowVisible(hwnd))
    except Exception:
        return False


def _is_cloaked(hwnd: int) -> bool:
    """Askiya alinmis (cloaked) UWP penceresi gorunur sayilsa da aslinda acik degildir."""
    try:
        val = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(val), ctypes.sizeof(val))
        return bool(val.value)
    except Exception:
        return False


_NF_TITLE = re.compile(r"^(?:\(\d+\)\s*)?netflix(?:\s*[•·\-–—|:].*)?$", re.IGNORECASE)
_BROWSER_HINTS = ("google chrome", "microsoft edge", "mozilla firefox", "opera", "brave", "vivaldi", "chromium")
_IGNORE_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"}


def _win_rect(hwnd: int) -> tuple[int, int, int, int]:
    from ctypes import wintypes
    rc = wintypes.RECT()
    _u32().GetWindowRect(hwnd, ctypes.byref(rc))
    return rc.left, rc.top, rc.right, rc.bottom


def _nf_windows() -> list[int]:
    """Netflix UYGULAMA pencereleri (tarayici sekmeleri, terminal ve editorler haric)."""
    custom = str(_cfg().get("window_title_regex") or "").strip()
    pattern = re.compile(custom, re.IGNORECASE) if custom else _NF_TITLE
    found: list[int] = []
    for hwnd, title, cls in _enum_windows():
        t = title.strip()
        if not pattern.match(t) or cls in _IGNORE_CLASSES:
            continue
        if not custom and any(b in t.lower() for b in _BROWSER_HINTS):
            continue
        if _is_cloaked(hwnd):
            continue
        found.append(hwnd)
    for h in list(_STATE.get("extra", [])):          # basligi farkli olan, bizim actigimiz pencere
        if h not in found and _is_visible(h) and not _is_cloaked(h):
            found.append(h)
    return found


def _main_hwnds() -> list[int]:
    """Ana Netflix penceresi (en buyugu)."""
    wins = _nf_windows()
    if len(wins) > 1:
        def area(h: int) -> int:
            l, t, r, b = _win_rect(h)
            return max(0, r - l) * max(0, b - t)
        wins = sorted(wins, key=area, reverse=True)
    return wins[:1]


def _foreground() -> int:
    try:
        return int(_u32().GetForegroundWindow() or 0)
    except Exception:
        return 0


def _focus_window(hwnd: int, maximize: bool = False) -> None:
    """Pencereyi geri yukle, istenirse buyut ve one getir (Alt hilesi odak kilidini asar)."""
    if not hwnd:
        return
    u = _u32()
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 9)                       # SW_RESTORE
    if maximize and not u.IsZoomed(hwnd):
        u.ShowWindow(hwnd, 3)                       # SW_MAXIMIZE
    for _ in range(3):
        u.keybd_event(0x12, 0, 0, 0)                # Alt basili
        u.keybd_event(0x12, 0, 2, 0)                # Alt birak
        u.BringWindowToTop(hwnd)
        u.SetForegroundWindow(hwnd)
        _sleep(0.3)
        if (u.GetForegroundWindow() or 0) == hwnd:
            break


def _is_fullscreen(hwnd: int) -> bool:
    """Pencere tum ekrani (gorev cubugu dahil) kapliyorsa tam ekrandir."""
    try:
        l, t, r, b = _win_rect(hwnd)
        sw, sh = pyautogui.size()
        return (r - l) >= sw - 2 and (b - t) >= sh - 2 and l <= 1 and t <= 1
    except Exception as exc:
        if _is_failsafe(exc):
            raise
        return False


def _wait_gone(hwnd: int, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        _check_deadline()
        if not _is_visible(hwnd) or hwnd not in _nf_windows():
            return True
        time.sleep(0.4)
    return not _is_visible(hwnd) or hwnd not in _nf_windows()


def _post_close(hwnd: int) -> None:
    _u32().PostMessageW(hwnd, 0x0010, 0, 0)         # WM_CLOSE


def _enable_screen_reader_flag() -> None:
    """Chromium/WebView tabanli uygulamalar 'ekran okuyucu var' bayragini gorunce UIA agacini acar."""
    try:
        ctypes.windll.user32.SystemParametersInfoW(0x0047, 1, None, 0x0002)   # SPI_SETSCREENREADER
    except Exception as exc:
        _dbg(f"screen-reader bayragi ayarlanamadi: {exc}")


# ============================================================================
# 6. UYGULAMAYI ACMA:  Win tusu -> "Netflix" -> Enter  (+ AppID / netflix: yedegi)
# ============================================================================
_KNOWN_APP_ID = "4DF9E0F8.Netflix_mcm4njqhnhss8!Netflix.app"


def _start_app_lookup() -> tuple[str, str]:
    """Baslat menusunde Netflix'i sor. Donus: ("found", AppID) | ("absent", "") | ("unknown", "")"""
    try:
        cmd = ("Get-StartApps | Where-Object { $_.Name -like '*Netflix*' } | "
               "Select-Object -First 1 -ExpandProperty AppID")
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, text=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            return "unknown", ""
        lines = (r.stdout or "").strip().splitlines()
        return ("found", lines[0].strip()) if lines else ("absent", "")
    except Exception:
        return "unknown", ""


def _start_by_app_id(app_id: str) -> None:
    if os.path.exists(app_id):
        os.startfile(app_id)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])


def _wait_windows(timeout: float, before: Optional[set[int]] = None) -> list[int]:
    """Netflix penceresini bekle. Basligi taninmazsa, acilistan sonra beliren buyuk pencereyi benimse."""
    end = time.time() + timeout
    while time.time() < end:
        _check_deadline()
        w = _nf_windows()
        if w:
            return w
        if before is not None:
            try:
                for hwnd, title, cls in _enum_windows(titled_only=False):
                    if hwnd in before or cls in _IGNORE_CLASSES or _is_cloaked(hwnd):
                        continue
                    l, t, r, b = _win_rect(hwnd)
                    if (r - l) >= 400 and (b - t) >= 300 and (
                            "netflix" in title.lower() or cls == "ApplicationFrameWindow"):
                        _STATE["extra"] = [hwnd]
                        return [hwnd]
            except Exception as exc:
                _dbg(f"yeni pencere taramasi basarisiz: {exc}")
        time.sleep(0.5)
    return []


def _launch_via_start_menu() -> None:
    _dbg("Win tusu ile Baslat menusunden aciliyor")
    pyautogui.press("win")
    _sleep(1.0)
    _paste("Netflix")                    # yapistirma klavye duzeninden bagimsizdir
    _sleep(1.8)
    pyautogui.press("enter")


def _launch_app() -> list[int]:
    """Uygulamayi en fazla 3 yontemle ac (Baslat menusu -> AppID -> netflix:). Toplam bekleme
    `launch_timeout` ile SINIRLIDIR (eskiden ayni pencere icin uc ayri bekleme ust uste biniyordu).
    Donus: bulunan pencereler (bulunamazsa bos liste)."""
    status, app_id = _start_app_lookup()
    if status == "absent":
        raise _fail("app_missing")       # kurulu degil: Win+yaz+Enter sadece web aramasi acar
    before = _window_set()
    slice_s = max(5.0, float(_cfg()["launch_timeout"]) / 3.0)

    def by_app_id() -> None:
        pyautogui.press("esc")
        _start_by_app_id(app_id or _KNOWN_APP_ID)

    def by_protocol() -> None:
        os.startfile("netflix:")         # type: ignore[attr-defined]   # UWP uygulamanin protokolu

    methods = [("Baslat menusu", _launch_via_start_menu), ("AppID", by_app_id), ("netflix:", by_protocol)]
    for name, fn in methods[:_retries()]:
        try:
            fn()
        except PluginError:
            raise
        except Exception as exc:
            if _is_failsafe(exc):
                raise
            _dbg(f"{name} ile acma basarisiz: {exc}")
        wins = _wait_windows(slice_s, before)
        if wins:
            return wins
        _dbg(f"{name} ile pencere gorunmedi; siradaki yontem deneniyor")
    return []


def _ensure_app() -> int:
    """Gerekirse uygulamayi ac (asla ikinci kopya degil), one getir, arayuzu okunabilir olana dek bekle."""
    wins = _nf_windows()
    launched = False
    if not wins:
        wins = _launch_app() or _nf_windows()
        launched = True
        if not wins:
            raise _fail("app_missing")
    hwnd = (_main_hwnds() or wins)[0]
    _STATE["hwnd"] = hwnd
    _focus_window(hwnd, maximize=bool(_cfg()["maximize_window"]))
    if launched:
        _sleep(3.0)                  # ilk acilis
    _wait_ready()
    _click_target("not_now", timeout=1.0, pause=0.4)
    return hwnd


def _wait_ready(timeout: Optional[float] = None) -> list["Node"]:
    """Arayuz okunabilir olana dek bekle. Hem sure (ready_timeout) hem okuma sayisi sinirlidir."""
    timeout = float(_cfg().get("ready_timeout", 20)) if timeout is None else timeout
    end = time.time() + timeout
    forced = False
    for _poll in range(_polls() * 3):
        nodes = _snapshot(_main_hwnds())
        if len(nodes) >= 8:
            _STATE["uia_ok"] = True
            if _find(nodes, "password", {"Edit"}):
                raise _fail("not_logged_in")
            if _find(nodes, "whos_watching"):
                raise _fail("profile_screen")
            return nodes
        if time.time() >= end:
            break
        if (not forced and time.time() > end - timeout * 0.6
                and _cfg().get("force_accessibility", True)):
            forced = True
            _enable_screen_reader_flag()
        _sleep(0.8)
    _STATE["uia_ok"] = False
    return []


# ============================================================================
# 7. UI AUTOMATION: UIA anlik goruntu, bul, tikla, yapistir
# ============================================================================
@dataclass
class Node:
    name: str
    norm: str
    ctype: str
    l: int
    t: int
    r: int
    b: int
    hwnd: int = 0
    idx: int = 0
    elem: Any = field(default=None, repr=False, compare=False)

    @property
    def cx(self) -> int:
        return (self.l + self.r) // 2

    @property
    def cy(self) -> int:
        return (self.t + self.b) // 2


_NAV_TYPES = {"Button", "Hyperlink", "MenuItem", "TabItem", "Group", "Custom", "Image", "ListItem"}
_BTN_TYPES = {"Button", "Hyperlink", "MenuItem", "Group", "Custom", "Text", "Image", "ListItem",
              "CheckBox", "SplitButton"}
_TILE_TYPES = {"Hyperlink", "Button", "ListItem", "Group", "Custom", "Image", "Text"}
_TYPE_RANK = {"Button": 0, "Hyperlink": 1, "MenuItem": 1, "Edit": 0, "ListItem": 2, "TabItem": 2,
              "Group": 3, "Custom": 3, "Image": 4, "Text": 5}

Region = Optional[tuple]  # (sol, ust, sag, alt) ekran pikseli


def _region(fx0: float = 0.0, fy0: float = 0.0, fx1: float = 1.0, fy1: float = 1.0) -> Callable[[], Region]:
    """Ana Netflix penceresinin bir kesri; arama aninda hesaplanir."""
    def make() -> Region:
        hw = _main_hwnds()
        if not hw:
            return None
        l, t, r, b = _win_rect(hw[0])
        w, h = r - l, b - t
        return (l + int(w * fx0), t + int(h * fy0), l + int(w * fx1), t + int(h * fy1))
    return make


R_TOP = _region(0.0, 0.0, 1.0, 0.30)
R_TOPLEFT = _region(0.0, 0.0, 0.35, 0.30)
R_LOWER = _region(0.0, 0.40, 1.0, 1.0)


def _resolve_region(region: Any) -> Region:
    return region() if callable(region) else region


def _snapshot(hwnds: list[int]) -> list[Node]:
    """Verilen pencerelerin UIA ogelerini hafif listeye cevir (gorunur + adli olanlar)."""
    _check_deadline()
    nodes: list[Node] = []
    for hwnd in hwnds:
        try:
            wl, wt, wr, wb = _win_rect(hwnd)
            root = _UIAElementInfo(hwnd)
            try:
                infos = root.descendants(cache_enable=True)   # onbellekli: cok daha hizli
            except Exception:
                infos = root.descendants()
        except Exception as exc:
            if _is_failsafe(exc):
                raise
            _dbg(f"UIA okunamadi ({hwnd}): {exc}")
            continue
        for info in infos:
            try:
                name = info.name or ""
                ctype = str(info.control_type or "")
                rc = info.rectangle
                if rc.right - rc.left < 2 or rc.bottom - rc.top < 2:
                    continue
                if not name.strip() and ctype not in ("Slider", "Edit"):
                    continue
                cx, cy = (rc.left + rc.right) // 2, (rc.top + rc.bottom) // 2
                if not (wl - 20 <= cx <= wr + 20 and wt - 20 <= cy <= wb + 20):
                    continue                                    # pencere disindaki oge
                nodes.append(Node(name, _norm_label(name), ctype, rc.left, rc.top, rc.right, rc.bottom,
                                  hwnd, len(nodes), info))
            except Exception:
                continue
    return nodes


def _in_region(n: Node, region: Region) -> bool:
    return region is None or (region[0] <= n.cx <= region[2] and region[1] <= n.cy <= region[3])


def _find(nodes: list[Node], key: str, types: Optional[set] = None, min_score: int = 40,
          region: Any = None, prefer_last: bool = False,
          skip: Optional[Callable[[Node], bool]] = None) -> Optional[Node]:
    """`key` etiketlerine en uygun oge. prefer_last: esit puanda DOM'da sonra gelen (ustteki) oge."""
    labels = _labels(key)
    excl = _EXCLUDES.get(key, ())
    reg = _resolve_region(region)
    best: Optional[Node] = None
    best_rank: Optional[tuple] = None
    for n in nodes:
        if types is not None and n.ctype not in types:
            continue
        if not _in_region(n, reg):
            continue
        if skip is not None and skip(n):
            continue
        if excl and any(e in n.norm for e in excl):
            continue
        sc = max((_score(n.norm, lb) for lb in labels), default=0)
        if sc < min_score:
            continue
        rank = (-sc, _TYPE_RANK.get(n.ctype, 9), -n.idx if prefer_last else n.t, n.l)
        if best_rank is None or rank < best_rank:
            best, best_rank = n, rank
    return best


def _find_seek(nodes: list[Node], kind: str) -> Optional[Node]:
    """10 sn ileri ('fwd') / geri ('back') dugmesi."""
    best, best_rank = None, None
    for n in nodes:
        if n.ctype not in _BTN_TYPES or _seek_kind(n.norm) != kind:
            continue
        rank = (_TYPE_RANK.get(n.ctype, 9), -n.t, n.l)
        if best_rank is None or rank < best_rank:
            best, best_rank = n, rank
    return best


def _click_xy(x: int, y: int) -> None:
    pyautogui.moveTo(x, y, duration=0.12)
    pyautogui.click()


def _click_node(node: Node) -> None:
    _click_xy(node.cx, node.cy)


def _locate_template(key: str) -> Optional[tuple[int, int]]:
    """Yedek: netflix_assets/<key>.png ekranda ara."""
    p = _ASSET_DIR / f"{key}.png"
    if not p.exists():
        return None
    for kwargs in ({"confidence": 0.85, "grayscale": True}, {"grayscale": True}):
        try:
            pt = pyautogui.locateCenterOnScreen(str(p), **kwargs)
            if pt:
                return int(pt.x), int(pt.y)
        except Exception as exc:
            if _is_failsafe(exc):
                raise
            continue
    return None


def _wait_target(key: str, types: Optional[set] = None, timeout: Optional[float] = None,
                 hwnds: Optional[list[int]] = None, region: Any = None,
                 skip: Optional[Callable[[Node], bool]] = None) -> Optional[Node]:
    timeout = float(_cfg()["ui_timeout"]) if timeout is None else timeout
    end = time.time() + timeout
    for _poll in range(_polls()):
        node = _find(_snapshot(hwnds or _main_hwnds()), key, types, region=region, skip=skip)
        if node:
            return node
        if time.time() >= end:
            break
        _sleep(0.6)
    return None


def _click_target(key: str, types: Optional[set] = None, timeout: Optional[float] = None,
                  hwnds: Optional[list[int]] = None, pause: float = 0.6, region: Any = None,
                  skip: Optional[Callable[[Node], bool]] = None) -> bool:
    """UIA ile bul ve tikla; bulunamazsa sablon resmini dene. Basarida True."""
    node = _wait_target(key, types, timeout, hwnds, region, skip)
    if node:
        _dbg(f"tikliyor: {key} -> {node.ctype} {node.name!r}")
        _click_node(node)
        _sleep(pause)
        return True
    pt = _locate_template(key)
    if pt:
        _dbg(f"sablonla tikliyor: {key}")
        _click_xy(*pt)
        _sleep(pause)
        return True
    return False


def _paste(text: str, restore: bool = True) -> None:
    """Panoya kopyala + Ctrl+V (her karakter/emoji icin guvenli); sonra eski panoyu geri koy."""
    old = ""
    if restore:
        try:
            old = pyperclip.paste() or ""
        except Exception:
            old = ""
    try:
        pyperclip.copy(text)
        _sleep(0.15)
        pyautogui.hotkey("ctrl", "v")
        _sleep(0.3)
    except Exception as exc:
        if _is_failsafe(exc):
            raise
        _dbg(f"pano basarisiz, yazarak deneniyor: {exc}")
        pyautogui.write(text, interval=0.02)
    finally:
        if old:
            try:
                pyperclip.copy(old)
            except Exception:
                pass


def _range_info(node: Node) -> Optional[tuple[float, float, float]]:
    """Kaydirici (slider) icin (deger, min, max) - UIA RangeValue deseni; okunamazsa None."""
    try:
        from pywinauto.controls.uiawrapper import UIAWrapper
        rv = UIAWrapper(node.elem).iface_range_value
        return float(rv.CurrentValue), float(rv.CurrentMinimum), float(rv.CurrentMaximum)
    except Exception:
        return None


def _range_set(node: Node, value: float) -> bool:
    try:
        from pywinauto.controls.uiawrapper import UIAWrapper
        UIAWrapper(node.elem).iface_range_value.SetValue(float(value))
        return True
    except Exception:
        return False


def _edit_text(node: Node) -> Optional[str]:
    """Metin kutusunun icerigi (ValuePattern); okunamazsa None."""
    try:
        from pywinauto.controls.uiawrapper import UIAWrapper
        w = UIAWrapper(node.elem)
        try:
            return str(w.iface_value.CurrentValue or "")
        except Exception:
            return str(w.window_text() or "")
    except Exception:
        return None


def _pct_of(info: Optional[tuple[float, float, float]]) -> Optional[int]:
    if not info:
        return None
    v, mn, mx = info
    if mx <= mn:
        return None
    return int(round(max(0.0, min(1.0, (v - mn) / (mx - mn))) * 100))


def _dump_windows(hwnds: list[int], note: str = "") -> str:
    """Gorunen tum pencereleri ve `hwnds` icindeki UI ogelerini netflix_ui_dump.txt'ye yaz."""
    lines = [f"# {note}" if note else "# UI dump",
             "# Gorunen pencereler:  hwnd <TAB> sinif <TAB> baslik"]
    try:
        lines += [f"{h}\t{c}\t{t!r}" for h, t, c in _enum_windows()]
    except Exception:
        pass
    for hwnd in hwnds:
        lines += ["", f"# {hwnd} penceresinin UI ogeleri:  tur <TAB> ad <TAB> (sol, ust, sag, alt)"]
        lines += [f"{n.ctype}\t{n.name[:80]!r}\t({n.l},{n.t},{n.r},{n.b})" for n in _snapshot([hwnd])]
    try:
        _DUMP_FILE.write_text("\n".join(lines), encoding="utf-8")
    except Exception as exc:
        _dbg(f"dokum yazilamadi: {exc}")
    return str(_DUMP_FILE)


# ============================================================================
# 8. OYNATICI YARDIMCILARI
# ============================================================================
def _reveal_controls(hwnd: int) -> None:
    """Oynatici kontrolleri hareketsizlikte gizlenir: fareyi videonun uzerinde oynat (TIKLAMADAN)."""
    l, t, r, b = _win_rect(hwnd)
    x, y = (l + r) // 2, t + int((b - t) * 0.55)
    pyautogui.moveTo(x - 40, y, duration=0.08)
    pyautogui.moveTo(x + 40, y + 12, duration=0.08)
    _sleep(0.5)


def _player_snapshot(hwnd: int, reveal: bool = True) -> list[Node]:
    if reveal:
        _reveal_controls(hwnd)
    return _snapshot(_main_hwnds() or [hwnd])


_PLAYER_KEYS = ("fullscreen_enter", "fullscreen_exit", "pause", "back_to_browse")


def _in_player(nodes: list[Node]) -> bool:
    """Oynatici acik mi? (ses/oynat dugmeleri sayilmaz: detay penceresinde de bulunurlar)"""
    if _find_seek(nodes, "back") or _find_seek(nodes, "fwd"):
        return True
    return any(_find(nodes, k, _BTN_TYPES) for k in _PLAYER_KEYS)


def _require_player(hwnd: int) -> list[Node]:
    """Oynatici acik degilse 'no_player' hatasi; UIA hic okunamiyorsa klavye yedegi icin devam et."""
    nodes = _player_snapshot(hwnd)
    if not _STATE.get("uia_ok", True):
        return nodes
    if not _in_player(nodes):
        _sleep(1.0)
        nodes = _player_snapshot(hwnd)
        if not _in_player(nodes):
            raise _fail("no_player")
    return nodes


def _kb_ok() -> bool:
    return bool(_cfg().get("keyboard_fallback", True))


def _press(key: str, times: int = 1, pause: float = 0.12) -> None:
    for _ in range(times):
        pyautogui.press(key)
        _sleep(pause)


def _in_caption(n: Node, hwnd: int) -> bool:
    """Pencere basligindaki (sag ust) Kapat/Kucult dugmeleri bolgesi."""
    l, t, r, b = _win_rect(hwnd)
    return n.cy < t + 56 and n.cx > r - 190


# ============================================================================
# 9. EYLEMLER
# ============================================================================
# ---- 9.1 Film arama / acma --------------------------------------------------
# Kurallar (eski surumdeki "film var ama yok diyor" ve "rastgele film aciyor" hatalarinin cozumu):
#   1. Arama kutusuna yazilan metin OKUNUP dogrulanir (tutmadiysa en fazla max_retries deneme).
#   2. Sonuclar "oturana" kadar beklenir (eski sayfa/ana sayfa icerigi sonuc sanilmaz).
#   3. Sonuc listesinde film GERCEKTEN var mi diye bakilir; yoksa HICBIR SEY ACILMAZ ve
#      "boyle bir film yok" denir (yakin sonuc adlariyla birlikte).
#   4. Karo tiklandiktan sonra YALNIZCA o tiklamayla yeni acilan detay penceresindeki Oynat
#      dugmesine basilir. Fare hic gezdirilmez (gezdirilince baska filmin onizleme Oynat'i cikiyordu).
def _find_search_box(nodes: list[Node], hwnd: int) -> Optional[Node]:
    edits = [n for n in nodes if n.ctype in ("Edit", "ComboBox") and not _find([n], "password")]
    if not edits:
        return None
    l, t, r, b = _win_rect(hwnd)
    named = [n for n in edits if any(_score(n.norm, lb) for lb in _labels("search_box"))]
    pool = named or [n for n in edits if n.cy < t + (b - t) * 0.4]
    pool.sort(key=lambda n: (n.t, n.l))
    return pool[0] if pool else None


def _wait_search_box(hwnd: int, timeout: float) -> Optional[Node]:
    end = time.time() + timeout
    for _poll in range(_polls()):
        box = _find_search_box(_snapshot(_main_hwnds() or [hwnd]), hwnd)
        if box:
            return box
        if time.time() >= end:
            break
        _sleep(0.5)
    return None


def _open_search_box(hwnd: int) -> Node:
    box = _find_search_box(_snapshot(_main_hwnds() or [hwnd]), hwnd)
    if box:
        return box
    for attempt in range(_retries()):
        if not _click_target("search", _NAV_TYPES - {"Text"}, timeout=6 if attempt == 0 else 2,
                             pause=1.2, region=R_TOP):
            if attempt == 0:
                raise _fail("search_btn_missing")
            break
        box = _wait_search_box(hwnd, 5)
        if box:
            return box
    raise _fail("search_box_missing")


def _clear_search_text(hwnd: int, box: Node) -> None:
    """Arama kutusundaki ESKI yaziyi tamamen sil (Ctrl+A+Sil -> okuyup dogrula -> Backspace -> Temizle)."""
    _click_node(box)
    _sleep(0.3)
    for _ in range(2):
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("delete")
        _sleep(0.2)
    cur = _find_search_box(_snapshot(_main_hwnds() or [hwnd]), hwnd) or box
    txt = _edit_text(cur)
    if txt:                                         # hala yazi var: Backspace ile temizle
        pyautogui.press("end")
        pyautogui.press("backspace", presses=len(txt) + 5, interval=0.01)
        _sleep(0.2)
        txt = _edit_text(cur)
    if txt:                                         # son care: kutunun "temizle" dugmesi
        nodes = _snapshot(_main_hwnds() or [hwnd])
        clr = _find(nodes, "search_clear", _BTN_TYPES, region=R_TOP)
        if clr:
            _click_node(clr)
            _sleep(0.4)
            _click_node(cur)


# ---- film adi karsilastirma -------------------------------------------------
_MATCH_MIN = 60                      # bunun altindaki eslesmeler ASLA acilmaz
_SEASON_WORDS = frozenset("season sezon part bolum episode film movie dizi series kisim volume vol "
                          "chapter".split())


def _title_tokens(text: str) -> list[str]:
    """Karsilastirma icin sozcuk listesi: aksansiz, '&'/'ve' -> 'and', bastaki 'the' atilir."""
    toks = ["and" if t == "ve" else t for t in _squash(text).split()]
    if len(toks) > 1 and toks[0] == "the":
        toks = toks[1:]
    return toks


def _contains_seq(hay: list[str], needle: list[str]) -> bool:
    m = len(needle)
    return m > 0 and any(hay[i:i + m] == needle for i in range(len(hay) - m + 1))


def _short_name(name: str) -> str:
    """Karo adindan kullaniciya gosterilecek kisa baslik (ek bilgileri at)."""
    name = name.strip()
    if len(name.split()) > 8:
        name = re.split(r"\s*[,|\u2022\n]\s*", name, maxsplit=1)[0]
    return name.strip()[:80]


def _title_score1(q: list[str], n: list[str], prefix_only: bool = False) -> int:
    if not q or not n:
        return 0
    if n == q:
        return 0 if prefix_only else 100
    if n[:len(q)] == q:                                             # "Squid Game, Sezon 2 ..."
        return max(70, 90 - 2 * (len(n) - len(q)))
    if prefix_only:
        return 0
    if len(n) >= 2 and q[:len(n)] == n and all(t.isdigit() or t in _SEASON_WORDS for t in q[len(n):]):
        return 85                                                   # "Squid Game 2" -> "Squid Game"
    if len(q) >= 2 and _contains_seq(n, q):
        return 72
    if len(q) == 1 and len(q[0]) >= 3 and q[0] in n:
        return 62
    if len(q) >= 2 and set(q) <= set(n):
        return 64
    ratio = difflib.SequenceMatcher(None, " ".join(q), " ".join(n)).ratio()
    if ratio >= 0.86:                                               # kucuk yazim hatalari
        return 60 + int((ratio - 0.86) * 100)
    return 0


def _title_score(query: str, name: str) -> int:
    """0-100. 100 = birebir; >=80 guclu; 60-79 zayif (tek aday ise acilir); <60 = eslesme YOK."""
    q = _title_tokens(query)
    words = name.split()
    best = _title_score1(q, _title_tokens(name), prefix_only=len(words) > 14)
    if len(words) > 8:                                              # "Ad, 2021, TV-MA, 2 Sezon ..."
        seg = re.split(r"\s*[,|\u2022\n]\s*|\s[-\u2013\u2014]\s", name.strip(), maxsplit=1)[0]
        if seg and seg != name.strip():
            best = max(best, min(95, _title_score1(q, _title_tokens(seg))))
    return best


def _result_tiles(nodes: list[Node], box: Optional[Node]) -> list[Node]:
    """Arama sonuc alanindaki (arama kutusunun ALTINDAKI) film/dizi karolari."""
    out = []
    for n in nodes:
        if n.ctype not in _TILE_TYPES or not n.name.strip() or len(n.name.split()) > 40:
            continue
        if box is not None and n.cy < box.b - 5:                    # ust menu / arama kutusunun ustu
            continue
        out.append(n)
    return out


def _title_matches(nodes: list[Node], title: str, box: Optional[Node]) -> list[tuple[int, Node]]:
    out: list[tuple[int, Node]] = []
    for n in _result_tiles(nodes, box):
        if n.ctype == "Text" and (len(n.name.split()) > 8 or _NO_RESULTS_RE.search(n.norm)):
            continue        # cumle/uyari metni (ornegin 'X ile eslesen sonuc yok') film karosu degildir
        sc = _title_score(title, n.name)
        if sc >= _MATCH_MIN:
            out.append((sc, n))
    solid = [m for m in out if m[1].ctype != "Text"]                # duz metin (baslik/etiket) tiklanacak karo degil
    out = solid or out
    out.sort(key=lambda p: (-p[0], _TYPE_RANK.get(p[1].ctype, 9), p[1].t, p[1].l))
    return out


def _pick_tile(matches: list[tuple[int, Node]]) -> Optional[tuple[Node, bool]]:
    """Acilacak karo: (dugum, birebir_mi) ya da None (= 'boyle bir film yok').
    >=95 birebir; >=80 guclu eslesme; 60-79 zayif eslesme YALNIZCA tek aday varsa."""
    if not matches:
        return None
    top, node = matches[0]
    if top >= 95:
        return node, True
    if top >= 80:
        return node, False
    if len({tuple(_title_tokens(n.name)) for _sc, n in matches}) == 1:
        return node, False
    return None


_NO_RESULTS_RE = re.compile(
    r"did not have any matches|didn'?t have any matches|no matches|no results|couldn'?t find|"
    r"could not find|sonuc bulunamadi|sonuc yok|eslesen sonuc|eslesme bulunamadi")


def _no_results_shown(nodes: list[Node], box: Optional[Node]) -> bool:
    """Netflix'in 'aramanizla eslesen sonuc yok' yazisi ekranda mi?"""
    for n in nodes:
        if n.ctype in ("Text", "Group", "Custom", "Document", "Pane") and len(n.name.split()) <= 25:
            if (box is None or n.cy >= box.b - 5) and _NO_RESULTS_RE.search(n.norm):
                return True
    return False


def _near_names(title: str, nodes: list[Node], box: Optional[Node]) -> list[str]:
    """Kullaniciya 'aramada sunlar cikti' demek icin en yakin 3 sonuc adi."""
    q = _squash(title)
    seen: set[str] = set()
    scored: list[tuple[float, str]] = []
    tiles = _result_tiles(nodes, box)
    tiles = [n for n in tiles if n.ctype != "Text"] or tiles       # once gercek karolar, duz metin degil
    for n in sorted(tiles, key=lambda x: (x.t, x.l)):
        if 1 <= len(n.name.split()) <= 8 and n.name not in seen and not _NO_RESULTS_RE.search(n.norm):
            seen.add(n.name)
            scored.append((difflib.SequenceMatcher(None, q, _squash(n.name)).ratio(), n.name))
    close = [nm for r, nm in sorted(scored, key=lambda x: -x[0]) if r >= 0.5]
    return (close or [nm for _r, nm in scored])[:3]


def _reacquire_search_box(hwnd: int) -> Node:
    """Arama kutusunu yeniden bul (yazi silinince Netflix kutuyu kapatabilir); gerekirse yeniden ac."""
    return _find_search_box(_snapshot(_main_hwnds() or [hwnd]), hwnd) or _open_search_box(hwnd)


def _type_search(hwnd: int, box: Node, title: str) -> tuple[Node, frozenset]:
    """Adi kutuya yaz ve kutuda GERCEKTEN o yazinin durdugunu dogrula (en cok max_retries deneme).
    Donus: (kutu, yazmadan onceki ekranin imzasi - sonuclarin yenilenip yenilenmedigini anlamak icin)."""
    for attempt in range(_retries()):
        if attempt:
            box = _reacquire_search_box(hwnd)
        _clear_search_text(hwnd, box)
        box = _reacquire_search_box(hwnd)                      # silince kutu kapanmis olabilir
        pre = frozenset(n.name for n in _result_tiles(_snapshot(_main_hwnds() or [hwnd]), box))
        _click_node(box)
        _sleep(0.25)
        if attempt == 0:
            _paste(title)
        else:                                                  # pano yapistirma tutmadiysa tek tek yaz
            pyautogui.hotkey("ctrl", "a")
            pyautogui.press("delete")
            _sleep(0.2)
            pyautogui.write(title, interval=0.03)
        _sleep(0.5)
        cur = _find_search_box(_snapshot(_main_hwnds() or [hwnd]), hwnd) or box
        txt = _edit_text(cur)
        if txt is not None and _squash(txt) == _squash(cur.name) and _squash(title) != _squash(cur.name):
            txt = None                                         # ValuePattern yok: dönen sey kutunun ADI, icerigi degil
        if txt is None or _squash(txt) == _squash(title):
            return cur, pre
        _dbg(f"arama kutusu {txt!r} gosteriyor (deneme {attempt + 1}); yeniden yaziliyor")
        box = cur
    raise _fail("search_type_failed", title=title, n=_retries())


def _scan_results(hwnd: int, title: str, box: Optional[Node], pre_sig: frozenset
                  ) -> tuple[list[tuple[int, Node]], bool, list[Node], bool]:
    """Sonuclar OTURANA kadar (en fazla search_timeout sn / 2*max_polls okuma) bekle ve film var mi bak.
    Donus: (eslesenler, 'sonuc yok' yazisi goruldu mu, son ekran okumasi, sonuclar yuklendi mi).
    'Boyle film yok' sonucuna YALNIZCA ekran gercekten degistiyse (sonuclar yuklendiyse) varilir;
    ekran hic degismediyse sonuclarin yuklenmedigi soylenir (yavas ag 'film yok' sanilmasin)."""
    end = time.time() + float(_cfg()["search_timeout"])
    prev: Optional[frozenset] = None
    stable = 0
    matches: list[tuple[int, Node]] = []
    nores = False
    loaded = False
    nodes: list[Node] = []
    for _poll in range(max(_polls() * 2, 6)):
        nodes = _snapshot(_main_hwnds() or [hwnd])
        sig = frozenset(n.name for n in _result_tiles(nodes, box))
        matches = _title_matches(nodes, title, box)
        nores = _no_results_shown(nodes, box)
        loaded = loaded or nores or (bool(sig) and sig != pre_sig)
        stable = stable + 1 if (sig and sig == prev) else 0
        prev = sig
        if matches and matches[0][0] >= 95:                  # birebir eslesme: beklemeye gerek yok
            break
        if matches and stable >= 1:                          # liste durulmus
            break
        if loaded:
            if nores and not matches:                        # Netflix "sonuc yok" diyor
                break
            if sig and stable >= 2 and not matches:          # liste durulmus ve eslesme yok
                break
        if time.time() >= end:
            break
        _sleep(0.9)
    return matches, nores, nodes, loaded


def _dismiss_modals(hwnd: int, rounds: int = 2) -> None:
    for _ in range(rounds):
        nodes = _snapshot(_main_hwnds() or [hwnd])
        btn = _find(nodes, "close_modal", _BTN_TYPES, skip=lambda n: _in_caption(n, hwnd))
        if not btn:
            return
        _click_node(btn)
        _sleep(1.0)


def _nkey(n: Node) -> tuple:
    """Bir ogenin kimligi (ad + tur + konum): 'tiklamadan once de vardi mi' karsilastirmasi icin."""
    return (n.norm, n.ctype, n.l, n.t, n.r, n.b)


def _new_play(nodes: list[Node], before: set) -> Optional[Node]:
    """Karoya tiklandiktan SONRA beliren (= acilan detay penceresine ait) Oynat dugmesi."""
    fresh = [n for n in nodes if _nkey(n) not in before]
    return _find(fresh, "play", _BTN_TYPES, prefer_last=True)


def _wait_detail(hwnd: int, before: set) -> tuple[str, Optional[Node]]:
    """Karoya tiklandiktan sonra: ('detail', oynat_dugmesi) | ('player', None) | ('none', None)."""
    for _poll in range(_polls()):
        nodes = _snapshot(_main_hwnds() or [hwnd])         # FARE OYNATILMAZ: baska filmin onizlemesi acilmasin
        play = _new_play(nodes, before)
        if play:
            return "detail", play
        if _in_player(nodes):
            return "player", None
        _sleep(0.8)
    return "none", None


def _wait_player(hwnd: int) -> bool:
    """Oynat'a basildi: oynatici gorunene kadar bekle (play_timeout sn / en az 6 okuma)."""
    end = time.time() + float(_cfg()["play_timeout"])
    for _poll in range(max(_polls(), 6)):
        _sleep(1.2)
        if _in_player(_player_snapshot(hwnd)):
            return True
        if time.time() >= end:
            break
    return False


def _opened_msg(title: str, tile: Node, exact: bool) -> str:
    if exact:
        return _t("title_playing", title=title)
    return _t("title_playing_near", want=title, got=_short_name(tile.name))


def _open_found(hwnd: int, title: str, box: Optional[Node], tile: Node, exact: bool) -> str:
    """Secilen karoya tikla -> acilan detay penceresinin Oynat'ina bas -> oynaticiyi dogrula.
    En fazla max_retries deneme; hicbir durumda baska bir filmin Oynat'ina basilmaz."""
    for attempt in range(_retries()):
        nodes0 = _snapshot(_main_hwnds() or [hwnd])
        cands = [n for _sc, n in _title_matches(nodes0, title, box) if n.norm == tile.norm]
        if not cands:                                      # karo kayboldu (sayfa degisti): tekrar bak
            _sleep(1.0)
            continue
        cur = cands[min(attempt, len(cands) - 1)]          # her denemede ayni adli siradaki ogeyi dene
        before = {_nkey(n) for n in nodes0}
        _dbg(f"sonuca tikliyor ({attempt + 1}. deneme): {cur.ctype} {cur.name!r}")
        _click_node(cur)
        _sleep(1.5)
        state, play = _wait_detail(hwnd, before)
        if state == "player":
            return _opened_msg(title, tile, exact)
        if state == "detail" and play is not None:
            for _click in range(2):                        # detaydaki Oynat'a en fazla 2 kez
                _dbg(f"Oynat: {play.name!r}")
                _click_node(play)
                if _wait_player(hwnd):
                    return _opened_msg(title, tile, exact)
                again = _new_play(_snapshot(_main_hwnds() or [hwnd]), before)
                if again is None:
                    break
                play = again
    path = _dump_windows(_main_hwnds() or [hwnd], f"'{title}' acilamadi")
    raise _fail("title_failed", title=title, n=_retries(), path=path)


def _open_title(title: str) -> str:
    hwnd = _ensure_app()
    if not _STATE.get("uia_ok", True):
        raise _fail("ui_not_ready")
    nodes = _player_snapshot(hwnd)
    if _in_player(nodes):                    # film oynuyorsa once kapat (arama ekrani icin)
        _close_movie(hwnd)
    else:
        _dismiss_modals(hwnd)
    box = _open_search_box(hwnd)
    box, pre_sig = _type_search(hwnd, box, title)
    _sleep(1.0)
    matches, nores, nodes, loaded = _scan_results(hwnd, title, box, pre_sig)
    pick = _pick_tile(matches)
    if pick is None and not loaded:          # sonuclar hic yuklenmedi: "yok" demek yanlis olur
        raise _fail("search_no_response", title=title, sec=int(float(_cfg()["search_timeout"])))
    if pick is None:                         # ekranda boyle bir film YOK -> hicbir sey acma
        near = [] if nores else _near_names(title, nodes, box)
        hint = _t("title_hint", names=", ".join(near)) if near else ""
        raise _fail("title_not_found", title=title, hint=hint)
    tile, exact = pick
    return _open_found(hwnd, title, box, tile, exact)


# ---- 9.1b Durum okuma: acma/kapama tuslarina KORU KORUNE basma --------------------------------
# Oynat/Duraklat ve Sesi kapat/ac "toggle" dugmeleridir: durum bilinmeden basilirsa ISI TERSINE CEVIRIR.
# Bu yuzden once durum okunur: (1) dugme adi, (2) ilerleme/ses cubugu degeri, (3) goruntu farki.
# Durum hic okunamazsa HICBIR TUSA BASILMAZ (ayar: "blind_keys": true ile eski davranis).
def _playback_from_buttons(nodes: list[Node]) -> Optional[str]:
    if _find(nodes, "pause", _BTN_TYPES, region=R_LOWER):
        return "playing"
    if _find(nodes, "play_toggle", _BTN_TYPES, region=R_LOWER):
        return "paused"
    return None


def _timeline_slider(nodes: list[Node], hwnd: int) -> Optional[Node]:
    """Film ilerleme cubugu: pencerenin alt yarisindaki GENIS kaydirici."""
    l, t, r, b = _win_rect(hwnd)
    width = max(1, r - l)
    cands = [n for n in nodes if n.ctype == "Slider" and (n.r - n.l) >= 0.35 * width
             and n.cy > t + (b - t) * 0.5]
    return max(cands, key=lambda n: n.r - n.l) if cands else None


def _progress_moving(hwnd: int, nodes: list[Node]) -> Optional[bool]:
    """Ilerleme cubugunun degeri ~1.6 sn icinde degisiyor mu? (okunamazsa None)"""
    s = _timeline_slider(nodes, hwnd)
    if s is None:
        return None
    first = _range_info(s)
    if first is None:
        return None
    for _ in range(2):
        _sleep(0.8)
        cur = _range_info(s)
        if cur is None:
            return None
        if abs(cur[0] - first[0]) > 1e-6:
            return True
    return False


def _frames_moving(hwnd: int) -> Optional[bool]:
    """Videonun orta bolgesinden 4 kare al: kareler degisiyorsa oynuyordur (alinamazsa None)."""
    try:
        from PIL import ImageChops, ImageStat
        l, t, r, b = _win_rect(hwnd)
        w, h = r - l, b - t
        region = (l + int(w * 0.2), t + int(h * 0.2), int(w * 0.6), int(h * 0.45))   # (sol, ust, gen, yuk)
        _sleep(0.5)                                          # kontrollerin belirme animasyonu bitsin
        prev = None
        for i in range(4):
            if i:
                _sleep(0.6)
            img = pyautogui.screenshot(region=region).convert("L").resize((96, 54))
            if prev is not None and ImageStat.Stat(ImageChops.difference(prev, img)).mean[0] > 0.6:
                return True
            prev = img
        return False
    except PluginError:
        raise
    except Exception as exc:
        if _is_failsafe(exc):
            raise
        _dbg(f"goruntu farki okunamadi: {exc}")
        return None


def _playback_state(hwnd: int, nodes: list[Node]) -> tuple[Optional[str], bool]:
    """('playing' | 'paused' | None, kesin_mi)."""
    st = _playback_from_buttons(nodes)
    if st:
        return st, True
    prog = _progress_moving(hwnd, nodes)
    if prog is True:
        return "playing", True
    frames = _frames_moving(hwnd)
    if frames is True:
        return "playing", True
    if frames is False:
        return "paused", prog is False       # iki bagimsiz kaynak de duruyor diyorsa kesin
    if prog is False:
        return "paused", False
    return None, False


def _blind_press(hwnd: int, key: str, what: str) -> str:
    """Durum okunamadi. Varsayilan: dokunma. Yalniz ayarda blind_keys=true ise TEK kez bas."""
    if _cfg().get("blind_keys") and _kb_ok():
        _focus_window(hwnd)
        pyautogui.press(key)
        return _t("state_unverified", what=what)
    raise _fail("state_unknown", what=what)


# ---- 9.2 Durdur / devam -----------------------------------------------------
def _toggle_playback(hwnd: int, nodes: list[Node], want_play: bool) -> None:
    """Durumu zaten BILDIGIMIZ icin tek bir basis yapar: dugme -> sablon -> Bosluk."""
    btn = _find(nodes, "play_toggle" if want_play else "pause", _BTN_TYPES, region=R_LOWER)
    if btn:
        _click_node(btn)
        return
    pt = _locate_template("play" if want_play else "pause")
    if pt:
        _click_xy(*pt)
        return
    if _kb_ok():
        _focus_window(hwnd)
        pyautogui.press("space")
        return
    raise _fail("controls_missing", what="Oynat/Duraklat" if _LANG == "tr" else "Play/Pause")


def _play_pause(want_play: bool) -> str:
    hwnd = _ensure_app()
    nodes = _require_player(hwnd)
    want = "playing" if want_play else "paused"
    what = _t("playing_state")
    state, sure = _playback_state(hwnd, nodes)
    if state is None:                                          # durum okunamadi: kor kurune basma
        return _blind_press(hwnd, "space", what)
    if state == want:                                          # zaten istenen durumda: tusa BASMA
        return _t("already_playing" if want_play else "already_paused")
    for _try in range(_retries()):
        _toggle_playback(hwnd, nodes, want_play)
        _sleep(0.7)
        nodes = _player_snapshot(hwnd)
        state2, sure2 = _playback_state(hwnd, nodes)
        if state2 == want:
            return _t("resumed" if want_play else "paused")
        if state2 is None or not sure2:                        # sonuc dogrulanamiyor: tekrar basip tersine cevirme
            return _t("state_unverified", what=what)
        # state2 KESIN olarak eski durumda: tik kaydedilmedi -> (en fazla max_retries kez) yeniden dene
    raise _fail("gave_up_tries", what=what, n=_retries())


# ---- 9.3 Ileri / geri sar ---------------------------------------------------
def _seek_clicks(seconds: int) -> tuple[int, int, bool, bool]:
    """(tik sayisi, gercek saniye, yuvarlandi mi, sinirlandi mi)."""
    step = max(1, int(_cfg().get("seek_step_seconds", 10)))
    n = int(seconds / step + 0.5)
    if seconds > 0 and n < 1:
        n = 1
    mx = max(1, int(_cfg().get("max_seek_clicks", 120)))
    clamped = n > mx
    n = min(n, mx)
    actual = n * step
    return n, actual, (actual != seconds and not clamped), clamped


def _click_repeat(x: int, y: int, n: int, pause: float) -> None:
    """Ayni dugmeye n kez tikla; her tikta 1 px oynat ki oynatici kontrolleri gizlenmesin."""
    pyautogui.moveTo(x, y, duration=0.12)
    for i in range(n):
        if i:
            pyautogui.moveTo(x + (i % 2), y)
        pyautogui.click()
        _sleep(pause)


def _seek(direction: str, seconds: int) -> str:
    seconds = max(1, int(seconds))
    n, actual, rounded, clamped = _seek_clicks(seconds)
    hwnd = _ensure_app()
    nodes = _require_player(hwnd)
    kind = "back" if direction == "back" else "fwd"
    pause = float(_cfg().get("seek_click_pause", 0.4))
    btn = _find_seek(nodes, kind)
    extra = ""
    if btn:
        _click_repeat(btn.cx, btn.cy, n, pause)
    else:
        pt = _locate_template("seek_back" if kind == "back" else "seek_fwd")
        if pt:
            _click_repeat(pt[0], pt[1], n, pause)
        elif _kb_ok():
            _focus_window(hwnd)
            _press("left" if kind == "back" else "right", n, 0.18)
            extra = _t("seek_kb")
        else:
            raise _fail("controls_missing", what="10 sn geri" if kind == "back" and _LANG == "tr"
                        else "10 sn ileri" if _LANG == "tr" else "Seek")
    msg = _t("seek_back" if kind == "back" else "seek_fwd", sec=actual, n=n)
    if rounded:
        msg += _t("seek_round", want=seconds)
    if clamped:
        msg += _t("seek_clamp", n=n)
    return msg + extra


# ---- 9.4 Ses ----------------------------------------------------------------
def _volume_slider(nodes: list[Node], anchor: Optional[Node], hwnd: int) -> Optional[Node]:
    """Ses kaydiricisi: adi 'ses/volume' olan Slider; yoksa ses dugmesine en yakin kisa Slider."""
    l, t, r, b = _win_rect(hwnd)
    width = max(1, r - l)
    lab = _labels("volume_slider")
    sliders = [n for n in nodes if n.ctype == "Slider"]
    named = [n for n in sliders if any(_score(n.norm, x) for x in lab)]
    pool = named or sliders
    pool = [n for n in pool if (n.r - n.l) < 0.4 * width or (n.b - n.t) > (n.r - n.l)]   # ilerleme cubugunu ele
    if not pool:        # Slider turu yoksa: adi ses olan uzun-ince bir oge
        pool = [n for n in nodes if any(_score(n.norm, x) for x in lab)
                and n.ctype not in ("Button", "Hyperlink", "MenuItem")
                and (((n.r - n.l) >= 3 * max(1, n.b - n.t)) or ((n.b - n.t) >= 3 * max(1, n.r - n.l)))]
    if anchor is not None:
        pool = [n for n in pool if abs(n.cx - anchor.cx) + abs(n.cy - anchor.cy) < 450]
        pool.sort(key=lambda n: abs(n.cx - anchor.cx) + abs(n.cy - anchor.cy))
    return pool[0] if pool else None


def _slider_point(s: Node, pct: float, overshoot: int = 0) -> tuple[int, int]:
    pct = max(0.0, min(100.0, pct))
    if (s.r - s.l) >= (s.b - s.t):                         # yatay: soldan saga
        x = s.l + (s.r - s.l) * pct / 100.0
        x += overshoot if pct >= 50 else -overshoot
        return int(max(s.l - overshoot, min(s.r + overshoot, x))), s.cy
    y = s.b - (s.b - s.t) * pct / 100.0                    # dikey: asagidan yukari
    y += -overshoot if pct >= 50 else overshoot
    return s.cx, int(max(s.t - overshoot, min(s.b + overshoot, y)))


def _drag_slider(s: Node, pct: int) -> None:
    """Uc degerlerde (0/100) cubugu sonuna SURUKLE, digerlerinde ilgili noktaya tikla."""
    if pct in (0, 100):
        pyautogui.moveTo(s.cx, s.cy, duration=0.1)
        pyautogui.mouseDown()
        ex, ey = _slider_point(s, pct, overshoot=14)
        pyautogui.moveTo(ex, ey, duration=0.25)
        pyautogui.mouseUp()
    else:
        _click_xy(*_slider_point(s, pct))
    _sleep(0.5)


def _kb_volume(hwnd: int, target: Optional[int], direction: str, step: int) -> None:
    """Netflix'in Yukari/Asagi ok kisayollari (yaklasik; her basis ~%10 varsayilir)."""
    _focus_window(hwnd)
    if target is not None:
        _press("down", 11, 0.08)
        _press("up", int(round(target / 10.0)), 0.08)
    else:
        _press("up" if direction == "up" else "down", max(1, int(round(step / 10.0))), 0.1)


def _vol_step(spec: dict) -> int:
    if spec.get("amount") is not None:
        return max(1, min(100, int(spec["amount"])))
    return int({"small": _cfg().get("volume_step_small", 10),
                "big": _cfg().get("volume_step_big", 40)}.get(spec.get("size", "normal"),
                                                              _cfg().get("volume_step_normal", 20)))


def _volume_controls(nodes: list[Node]) -> tuple[Optional[Node], Optional[Node]]:
    return (_find(nodes, "mute", _BTN_TYPES, region=R_LOWER),
            _find(nodes, "unmute", _BTN_TYPES, region=R_LOWER))


def _volume_slider_now(hwnd: int, nodes: list[Node]) -> tuple[Optional[Node], Optional[Node], list[Node]]:
    """Fareyi ses simgesine getirip (kaydirici acilir) ses kaydiricisini bul.
    Donus: (kaydirici, ses simgesi, yeni ekran okumasi)."""
    mute_b, unmute_b = _volume_controls(nodes)
    anchor = mute_b or unmute_b or _find(nodes, "volume_button", _BTN_TYPES, region=R_LOWER)
    if anchor:                                         # fareyi ses simgesine getir: kaydirici acilir
        pyautogui.moveTo(anchor.cx, anchor.cy, duration=0.15)
        _sleep(0.7)
    nodes2 = _snapshot(_main_hwnds() or [hwnd])
    return _volume_slider(nodes2, anchor, hwnd), anchor, nodes2


def _mute_state(hwnd: int, nodes: list[Node]) -> tuple[Optional[str], Optional[int], bool]:
    """('muted' | 'unmuted' | None, ses_yuzdesi, kesin_mi).
    Once 'Sessize al' / 'Sesi ac' dugmesinin ADINA bakar; yoksa ses cubugunu okur (%0 = sessiz)."""
    mute_b, unmute_b = _volume_controls(nodes)
    if unmute_b and not mute_b:
        return "muted", None, True
    if mute_b and not unmute_b:
        return "unmuted", None, True
    slider, _anchor, _nodes2 = _volume_slider_now(hwnd, nodes)
    pct = _pct_of(_range_info(slider)) if slider is not None else None
    if pct is not None:
        return ("muted" if pct == 0 else "unmuted"), pct, False
    return None, None, False


def _click_mute_toggle(hwnd: int, nodes: list[Node], want_mute: bool) -> None:
    """Durum zaten dogrulandi: tek bir basis (dugme -> sablon -> M tusu)."""
    mute_b, unmute_b = _volume_controls(nodes)
    btn = mute_b if want_mute else unmute_b
    if btn:
        _click_node(btn)
        return
    pt = _locate_template("mute" if want_mute else "unmute")
    if pt:
        _click_xy(*pt)
        return
    if _kb_ok():
        _focus_window(hwnd)
        pyautogui.press("m")
        return
    raise _fail("controls_missing", what="Ses" if _LANG == "tr" else "Volume")


def _do_mute(hwnd: int, nodes: list[Node], mode: str) -> str:
    """mute / unmute / open. ONCE durum okunur; zaten istenen durumdaysa HICBIR TUSA BASILMAZ."""
    what = _t("mute_state")
    state, _pct, sure = _mute_state(hwnd, nodes)
    if state is None:                                  # ne dugme adi ne ses cubugu okunabildi
        return _blind_press(hwnd, "m", what)
    if mode == "mute":
        if state == "muted":
            return _t("vol_already_muted")
        if not sure:                                   # dugme adi yok, yalniz cubuk var: cubugu sifira cek
            _do_volume_level(hwnd, nodes, {"mode": "set", "level": 0})
            return _t("vol_muted")
        want, msg = "muted", _t("vol_muted")
    else:                                              # unmute / open
        if state == "unmuted":
            if mode == "open":                         # "sesi ac" ama ses zaten acik -> yuksalt
                return _do_volume_level(hwnd, nodes, {"mode": "up", "size": "normal"})
            return _t("vol_already_unmuted")
        if not sure:                                   # dugme adi yok, cubuk %0: cubugu yukari al (sesi acar)
            _do_volume_level(hwnd, nodes, {"mode": "up", "size": "normal"})
            return _t("vol_unmuted")
        want, msg = "unmuted", _t("vol_unmuted")
    for _try in range(_retries()):
        _click_mute_toggle(hwnd, nodes, mode == "mute")
        _sleep(0.7)
        nodes = _player_snapshot(hwnd)
        st2, _p2, _s2 = _mute_state(hwnd, nodes)
        if st2 == want:
            return msg
        if st2 is None:                                # sonuc okunamiyor: tekrar basip tersine cevirme
            return _t("state_unverified", what=what)
        # hala eski durumda: tik kaydedilmedi -> (en fazla max_retries kez) yeniden dene
    raise _fail("gave_up_tries", what=what, n=_retries())


def _set_slider_verified(slider: Node, target: int) -> Optional[int]:
    """Kaydiriciyi hedefe getir; her denemeden sonra OKUYUP dogrula (en fazla max_retries deneme)."""
    final: Optional[int] = None
    for _try in range(_retries()):
        _drag_slider(slider, target)
        info = _range_info(slider)
        final = _pct_of(info)
        if final is None or abs(final - target) <= 6:
            return final
        if info and _range_set(slider, info[1] + (info[2] - info[1]) * target / 100.0):
            _sleep(0.3)                                # tik tam oturmadiysa UIA ile duzelt
            final = _pct_of(_range_info(slider))
            if final is not None and abs(final - target) <= 6:
                return final
    return final


def _do_volume_level(hwnd: int, nodes: list[Node], spec: dict) -> str:
    mode = spec.get("mode")
    step = _vol_step(spec)
    size = spec.get("size")
    target: Optional[int] = None
    if mode == "set":
        target = max(0, min(100, int(spec.get("level", 0))))
    elif mode == "down" and size == "min":
        target = 0
    slider, anchor, nodes2 = _volume_slider_now(hwnd, nodes)
    if slider is None:
        if not _kb_ok():
            raise _fail("controls_missing", what="Ses çubuğu" if _LANG == "tr" else "Volume slider")
        _kb_volume(hwnd, target, "up" if mode == "up" else "down", step)
        if target is not None:
            return _t("vol_set_approx", pct=target)
        return _t("vol_up_kb" if mode == "up" else "vol_down_kb")
    cur = _pct_of(_range_info(slider))
    _, unmute_now = _volume_controls(nodes2)
    muted = bool(unmute_now)
    # --- ZATEN istenen durumda mi? (oyleyse hicbir seye dokunma) ---------------------------------
    if muted and (target == 0 or mode == "down"):
        return _t("vol_already_muted")
    if target is None:
        if cur is None:                                # bagil degisim ama mevcut deger okunamadi
            if not _kb_ok():
                raise _fail("controls_missing", what="Ses çubuğu" if _LANG == "tr" else "Volume slider")
            _kb_volume(hwnd, None, "up" if mode == "up" else "down", step)
            return _t("vol_up_kb" if mode == "up" else "vol_down_kb")
        if mode == "up" and cur >= 98 and not muted:
            return _t("vol_already_max")
        if mode == "down" and cur <= 2:
            return _t("vol_already_min", pct=cur)
        target = max(0, min(100, cur + step if mode == "up" else cur - step))
    elif cur is not None and not muted and abs(cur - target) <= 2:
        return _t("vol_already_set" if target > 0 else "vol_already_min", pct=cur)
    if unmute_now and target > 0:                      # sessizdeyken ses acilacaksa once sesi ac
        _click_node(unmute_now)
        _sleep(0.6)
        if anchor:
            pyautogui.moveTo(anchor.cx, anchor.cy, duration=0.15)
            _sleep(0.6)
        slider = _volume_slider(_snapshot(_main_hwnds() or [hwnd]), anchor, hwnd) or slider
    final = _set_slider_verified(slider, target)
    if final is not None and abs(final - target) > 6:
        raise _fail("vol_not_reached", pct=final, n=_retries())
    shown = final if final is not None else target
    if spec.get("mode") == "set" or spec.get("size") == "min":
        return _t("vol_set", pct=shown)
    return _t("vol_up" if mode == "up" else "vol_down", pct=shown)


def _do_volume(spec: dict) -> str:
    if not spec:
        raise _fail("need_volume")
    hwnd = _ensure_app()
    nodes = _require_player(hwnd)
    mode = spec.get("mode")
    if mode in ("mute", "unmute", "open"):
        return _do_mute(hwnd, nodes, mode)
    return _do_volume_level(hwnd, nodes, spec)


# ---- 9.5 Sonraki bolum / atla / tam ekran -----------------------------------
def _next_episode() -> str:
    hwnd = _ensure_app()
    nodes = _require_player(hwnd)
    btn = _find(nodes, "next_episode", _BTN_TYPES, prefer_last=True)
    if btn:
        _click_node(btn)
        return _t("next_ok")
    pt = _locate_template("next_episode")
    if pt:
        _click_xy(*pt)
        return _t("next_ok")
    raise _fail("next_missing")


def _skip(kind: str) -> str:
    hwnd = _ensure_app()
    nodes = _require_player(hwnd)
    order = {"intro": ["skip_intro", "skip_recap"], "recap": ["skip_recap", "skip_intro"],
             "credits": ["skip_credits"],
             "auto": ["skip_intro", "skip_recap", "skip_credits", "skip_any"]}.get(kind or "auto",
                                                                                 ["skip_any"])
    for key in order:
        btn = _find(nodes, key, _BTN_TYPES, prefer_last=True)
        if btn:
            _click_node(btn)
            names = {"skip_intro": "skip_intro", "skip_recap": "skip_recap",
                     "skip_credits": "skip_credits"}
            if key in names:
                return _t(names[key])
            return _t("skip_other", what=btn.name)
        pt = _locate_template(key)
        if pt:
            _click_xy(*pt)
            return _t(key) if key in ("skip_intro", "skip_recap", "skip_credits") else _t("skip_other", what=key)
    if not _STATE.get("uia_ok", True) and _kb_ok():
        _focus_window(hwnd)
        pyautogui.press("s")
        return _t("skip_kb")
    return _t("skip_none")


def _fs_is_on(hwnd: int, nodes: list[Node]) -> bool:
    """Tam ekran mi? Once dugme adi ('Tam ekrandan cik' varsa tam ekrandir), yoksa pencere boyutu."""
    if _find(nodes, "fullscreen_exit", _BTN_TYPES):
        return True
    if _find(nodes, "fullscreen_enter", _BTN_TYPES):
        return False
    return _is_fullscreen(hwnd)


def _fullscreen(enter: bool) -> str:
    hwnd = _ensure_app()
    nodes = _require_player(hwnd)
    if _fs_is_on(hwnd, nodes) == enter:                # zaten istenen durumda: tusa BASMA
        return _t("fs_already_on" if enter else "fs_already_off")
    for attempt in range(_retries()):
        btn = _find(nodes, "fullscreen_enter" if enter else "fullscreen_exit", _BTN_TYPES)
        pt = _locate_template("fullscreen_enter" if enter else "fullscreen_exit") if not btn else None
        if btn and attempt == 0:
            _click_node(btn)
        elif pt and attempt == 0:
            _click_xy(*pt)
        elif _kb_ok():                                 # durum zaten dogrulandi (istenenin tersi): tek tus guvenli
            _focus_window(hwnd)
            pyautogui.press("f" if enter else "esc")
        elif btn:
            _click_node(btn)
        else:
            raise _fail("controls_missing", what=(("Tam ekran" if enter else "Tam ekrandan çık")
                                                  if _LANG == "tr" else
                                                  ("Full screen" if enter else "Exit full screen")))
        _sleep(1.2)
        nodes = _player_snapshot(hwnd)
        if _fs_is_on(hwnd, nodes) == enter:
            return _t("fs_on" if enter else "fs_off")
    raise _fail("fs_failed", n=_retries())


# ---- 9.6 Filmi / uygulamayi kapat -------------------------------------------
def _close_movie(hwnd: int) -> str:
    """Oynaticinin geri/cikis okuna bas, kalan detay penceresini carpi (X) ile kapat.
    Donus: 'closed' | 'none' (kapatilacak bir sey yoktu) | 'unconfirmed'."""
    acted = False
    for _attempt in range(_retries()):
        nodes = _player_snapshot(hwnd)
        if _in_player(nodes):
            acted = True
            back = (_find(nodes, "back_to_browse", _BTN_TYPES)
                    or _find(nodes, "back_generic", _BTN_TYPES, region=R_TOPLEFT))
            if back:
                _click_node(back)
            else:
                pt = _locate_template("back_to_browse")
                if pt:
                    _click_xy(*pt)
                elif _kb_ok():
                    _focus_window(hwnd)
                    pyautogui.hotkey("alt", "left")       # Windows uygulamalarinda geri gitme
                    _sleep(0.8)
                    pyautogui.press("esc")
                else:
                    break
            _sleep(2.0)
            continue
        modal = _find(nodes, "close_modal", _BTN_TYPES, skip=lambda n: _in_caption(n, hwnd))
        if modal:
            acted = True
            _click_node(modal)
            _sleep(1.2)
            continue
        if _STATE.get("uia_ok", True) is False and _kb_ok():
            _focus_window(hwnd)
            pyautogui.press("esc")
            return "unconfirmed"
        break
    nodes = _player_snapshot(hwnd, reveal=False)
    if _in_player(nodes):
        return "unconfirmed"
    return "closed" if acted else "none"


def _do_close_movie() -> str:
    wins = _main_hwnds()
    if not wins:
        return _t("app_not_running")                   # kapalıyken sadece kapatmak için uygulamayı açma
    hwnd = wins[0]
    _focus_window(hwnd)
    state = _close_movie(hwnd)
    return {"closed": _t("movie_closed"), "none": _t("no_movie"),
            "unconfirmed": _t("movie_unconfirmed")}[state]


def _do_close_app() -> str:
    wins = _main_hwnds()
    if not wins:
        return _t("app_not_running")
    hwnd = wins[0]
    _focus_window(hwnd)
    try:
        _close_movie(hwnd)                             # once gozat/arama ekranina don
    except PluginError as exc:
        if exc.code == "gave_up":                      # sure doldu: sessizce yutma, dur
            raise
    if _is_fullscreen(hwnd):                           # tam ekranda pencere X'i gorunmez
        nodes = _snapshot([hwnd])
        ex = _find(nodes, "fullscreen_exit", _BTN_TYPES)
        if ex:
            _click_node(ex)
        else:
            pyautogui.press("esc")
        _sleep(1.2)
    l, t, r, b = _win_rect(hwnd)
    nodes = _snapshot([hwnd])
    btn = _find(nodes, "window_close", _BTN_TYPES, region=(r - 190, t - 5, r + 5, t + 56))
    if btn:
        _click_node(btn)
    else:
        pt = _locate_template("window_close")
        if pt:
            _click_xy(*pt)
        else:
            _click_xy(r - 22, t + 16)                  # sag ust kose: standart X konumu
    if _wait_gone(hwnd, 5):
        return _t("app_closed")
    _dbg("X dugmesi etki etmedi; WM_CLOSE gonderiliyor")
    _post_close(hwnd)
    if _wait_gone(hwnd, 3):
        return _t("app_closed")
    _focus_window(hwnd)
    pyautogui.hotkey("alt", "f4")
    if _wait_gone(hwnd, 3):
        return _t("app_closed")
    raise _fail("app_close_failed")


# ---- 9.7 Tanilama -----------------------------------------------------------
def _diagnose() -> str:
    """Netflix penceresinin tum UIA ogelerini netflix_ui_dump.txt'ye yaz (etiket ayari icin)."""
    _ensure_app()
    wins = _main_hwnds()
    nodes = _snapshot(wins)
    path = _dump_windows(wins, "diagnose")
    extra = ["", "# Etiket cozumleme (ana pencere):  anahtar -> ilk eslesen oge (ya da -)"]
    for key in sorted(UI_LABELS):
        hit = _find(nodes, key)
        extra.append(f"{key}\t{(hit.ctype + ' ' + repr(hit.name[:60])) if hit else '-'}")
    for kind in ("back", "fwd"):
        hit = _find_seek(nodes, kind)
        extra.append(f"seek_{kind}\t{(hit.ctype + ' ' + repr(hit.name[:60])) if hit else '-'}")
    extra.append(f"in_player\t{_in_player(nodes)}")
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(extra))
    except Exception:
        pass
    return _t("diag_ok", n=len(nodes), path=path)


# ============================================================================
# 10. EKLENTI TANIMI VE GIRIS NOKTASI
# ============================================================================
PLUGIN = {
    "guarded": True,
    "name": "netflix_control",
    "description": (
        "Netflix DESKTOP-APP controller for Windows. USE THIS TOOL WHENEVER the user wants anything done "
        "in Netflix: open the Netflix app, search for and open/play a movie or show by name, pause or "
        "resume playback, skip forward or back by N seconds/minutes (clicks the +/-10s buttons), change the "
        "volume (louder, quieter, set to a percentage, half, full, mute, unmute), go to the next episode, "
        "skip the intro or recap, enter/exit full screen, close the current movie (back to the search "
        "screen) or close the Netflix app. "
        "Typical requests (Turkish or English): \"Netflix'i aç\", \"Squid Game aç\", \"filmi durdur\", "
        "\"devam et\", \"50 saniye ileri sar\", \"2 dakika geri\", \"sesi %30'a getir\", \"sesi biraz arttır\", "
        "\"sesi fulle\", \"sesi kapat\", \"sonraki bölüm\", \"introyu atla\", \"özeti atla\", \"tam ekran yap\", "
        "\"filmi kapat\", \"Netflix'i kapat\", \"play Stranger Things\", \"rewind 30 seconds\". "
        "The tool opens the Netflix Windows app by itself if it is not running. The user must already be "
        "logged in and have a profile selected. Prefer the structured parameters; alternatively put the "
        "user's raw request into 'command'. "
        "The tool already checks the current state itself (already playing / already muted / title really "
        "on screen) and retries a few times on its own. If it returns a message saying something was not "
        "found, is already done, or failed, REPORT that message to the user and do NOT call the tool again "
        "for the same request unless the user asks again."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "command": {
                "type": "STRING",
                "description": "Free-form user request in Turkish or English. Used when the structured "
                               "parameters are not given (action 'auto', the default)."},
            "action": {
                "type": "STRING",
                "enum": ["auto", "open_app", "open_title", "pause", "resume", "seek", "volume",
                         "next_episode", "skip", "fullscreen", "exit_fullscreen", "close_movie",
                         "close_app", "diagnose"],
                "description": "'open_title' search+open a movie/show; 'seek' skip forward/back; 'volume' "
                               "change volume; 'skip' skip intro/recap; 'close_movie' leave the player "
                               "and return to the search screen; 'close_app' close Netflix."},
            "title": {"type": "STRING", "description": "Movie or show name (for open_title)."},
            "seconds": {"type": "INTEGER",
                        "description": "How many seconds to skip (for seek). 2 minutes = 120."},
            "direction": {"type": "STRING", "enum": ["forward", "back"],
                          "description": "Seek direction (for seek)."},
            "volume_mode": {"type": "STRING",
                            "enum": ["up", "down", "set", "mute", "unmute", "max", "min"],
                            "description": "For action 'volume'. 'set' needs 'level'. 'down' with no "
                                           "amount and size 'min' turns the volume all the way down."},
            "level": {"type": "INTEGER", "description": "Target volume 0-100 (volume_mode 'set')."},
            "amount": {"type": "STRING",
                       "description": "For volume 'up'/'down': 'small', 'normal', 'big' or a percentage "
                                      "number such as '15'."},
            "skip_kind": {"type": "STRING", "enum": ["auto", "intro", "recap", "credits"],
                          "description": "What to skip (action 'skip')."},
        },
        "required": [],
    },
}

_ACTIONS = {"open_app", "open_title", "pause", "resume", "seek", "volume", "next_episode", "skip",
            "fullscreen", "exit_fullscreen", "close_movie", "close_app", "diagnose"}

_ACTION_ALIASES = {
    "open": "open_app", "launch": "open_app", "start": "open_app", "open_netflix": "open_app",
    "play": "open_title", "watch": "open_title", "search": "open_title", "find": "open_title",
    "play_title": "open_title", "open_movie": "open_title", "open_show": "open_title",
    "stop": "pause", "pause_video": "pause", "hold": "pause",
    "continue": "resume", "unpause": "resume", "play_pause": "resume",
    "forward": "seek", "ff": "seek", "seek_forward": "seek", "skip_forward": "seek",
    "back": "seek", "rewind": "seek", "seek_back": "seek", "skip_back": "seek", "seek_backward": "seek",
    "vol": "volume", "volume_up": "volume", "volume_down": "volume", "volume_set": "volume",
    "mute": "volume", "unmute": "volume", "louder": "volume", "quieter": "volume",
    "next": "next_episode", "next_ep": "next_episode",
    "skip_intro": "skip", "skip_recap": "skip", "skip_credits": "skip",
    "full_screen": "fullscreen", "enter_fullscreen": "fullscreen",
    "leave_fullscreen": "exit_fullscreen", "exit_full_screen": "exit_fullscreen",
    "close": "close_movie", "exit_player": "close_movie", "stop_watching": "close_movie",
    "quit": "close_app", "exit_app": "close_app", "close_netflix": "close_app", "exit": "close_app",
    "debug": "diagnose",
}


def _first(params: dict, *names: str) -> str:
    for n in names:
        v = params.get(n)
        if v not in (None, ""):
            return str(v).strip()
    return ""


def _detect_lang(text: str) -> str:
    t = (text or "")
    if re.search(r"[ığüşöçİĞÜŞÖÇ]", t):
        return "tr"
    n = set(_norm(t).replace("'", " ").split())
    tr_hits = n & {"ac", "kapat", "sesi", "ses", "ileri", "geri", "sar", "saniye", "dakika", "film", "dizi",
                   "izle", "oynat", "durdur", "devam", "sonraki", "bolum", "atla", "ekran", "tam", "biraz",
                   "arttir", "kis", "yap", "getir"}
    en_hits = n & {"open", "close", "play", "pause", "resume", "volume", "forward", "rewind", "back",
                   "seconds", "minute", "minutes", "next", "episode", "skip", "screen", "full", "mute",
                   "unmute", "louder", "quieter", "set", "watch", "netflix"}
    if en_hits and not tr_hits:
        return "en"
    return "tr"


def _volume_from_params(mode: str, level: str, amount: str, raw_volume: str) -> dict[str, Any]:
    mode = (mode or "").lower()
    if raw_volume and not level and not mode:
        if re.fullmatch(r"\d{1,3}%?", raw_volume):
            level = raw_volume.rstrip("%")
        else:
            mode = raw_volume.lower()
    spec: dict[str, Any] = {}
    if mode in ("max", "full"):
        spec = {"mode": "set", "level": 100}
    elif mode in ("min", "zero"):
        spec = {"mode": "set", "level": 0}
    elif mode == "set" or (not mode and level):
        if level:
            spec = {"mode": "set", "level": max(0, min(100, int(float(level))))}
    elif mode in ("mute", "unmute", "open"):
        spec = {"mode": mode}
    elif mode in ("up", "down"):
        spec = {"mode": mode}
        if amount and re.fullmatch(r"\d{1,3}", amount):
            spec["amount"] = int(amount)
        else:
            spec["size"] = amount if amount in ("small", "normal", "big", "min") else "normal"
    return spec


def run(parameters: Optional[dict] = None, player: Any = None, session_memory: Any = None) -> str:
    """Eklenti giris noktasi. Her zaman kullaniciya gosterilebilir bir metin dondurur."""
    global _PLAYER, _LANG
    params = dict(parameters or {})
    _PLAYER = player

    command = _first(params, "command", "request", "query")
    action = _first(params, "action").lower().replace("-", "_").replace(" ", "_") or "auto"
    title = _first(params, "title", "name", "movie", "show", "film", "dizi")
    seconds_s = _first(params, "seconds", "duration")
    direction = _first(params, "direction").lower()
    vol_mode = _first(params, "volume_mode", "mode")
    level = _first(params, "level", "percent")
    amount = _first(params, "amount").lower()
    raw_volume = _first(params, "volume").lower()
    skip_kind = _first(params, "skip_kind", "kind").lower()

    cfg_lang = str(_cfg().get("language", "auto")).lower()
    _LANG = cfg_lang if cfg_lang in ("tr", "en") else _detect_lang(command or title or " ".join(
        [vol_mode, direction, action]))

    # eylem takma adlarindan gelen ipuclari
    if action in ("mute", "unmute", "volume_up", "volume_down", "louder", "quieter"):
        vol_mode = vol_mode or {"volume_up": "up", "louder": "up", "volume_down": "down",
                                "quieter": "down"}.get(action, action)
    if action in ("rewind", "back", "seek_back", "skip_back", "seek_backward"):
        direction = direction or "back"
    if action in ("forward", "ff", "seek_forward", "skip_forward"):
        direction = direction or "forward"
    if action in ("skip_intro", "skip_recap", "skip_credits"):
        skip_kind = skip_kind or action.split("_", 1)[1]
    action = _ACTION_ALIASES.get(action, action)

    seconds = 0
    if seconds_s:
        try:
            seconds = abs(int(float(seconds_s)))
            if seconds_s.strip().startswith("-") and not direction:
                direction = "back"
        except ValueError:
            seconds = 0
    vol = _volume_from_params(vol_mode, level, amount, raw_volume) if action in ("volume", "auto") else {}

    # Serbest metin yalnizca bosluklari doldurur: acik parametreler her zaman onceliklidir
    if command:
        p = parse_command(command)
        if action in ("auto", ""):
            action = p["action"] or ("open_title" if title else "")
        if action == "open_title":
            title = title or p["title"]
        elif action == "seek":
            seconds = seconds or int(p["seconds"] or 0)
            direction = direction or ("back" if p["direction"] == "back" else "forward" if p["direction"] else "")
        elif action == "volume":
            vol = vol or p["vol"]
        elif action == "skip":
            skip_kind = skip_kind or p["skip"]
    elif action == "auto":
        action = "open_title" if title else ""

    # --- dogrulama ----------------------------------------------------------
    if action not in _ACTIONS:
        return _t("unknown_cmd")
    if action == "open_title" and not title:
        return _t("need_title")
    if action == "volume" and not vol:
        return _t("need_volume")
    if action == "seek":
        seconds = seconds or 10
        direction = "back" if direction in ("back", "backward", "rewind", "geri") else "forward"
    if action == "skip":
        skip_kind = skip_kind if skip_kind in ("intro", "recap", "credits") else "auto"

    # --- calistirma ---------------------------------------------------------
    with _RUN_LOCK:
        try:
            _load_libs()
            _set_deadline(float(_cfg().get("command_timeout", 90)))   # KESIN ust sinir: sonsuz dongu olmaz
            if action == "seek":                                      # uzun sarmalar mesru olarak daha uzun surer
                _extend_deadline(_seek_clicks(seconds)[0]
                                 * (float(_cfg().get("seek_click_pause", 0.4))
                                    * float(_cfg().get("speed", 1.0)) + 0.35))
            result = _dispatch(action, title, seconds, direction, vol, skip_kind)
        except PluginError as exc:
            result = str(exc)
        except Exception as exc:
            if _is_failsafe(exc):
                result = _t("aborted")
            else:
                result = _t("failed", action=action, err=f"{type(exc).__name__}: {exc}")
                _dbg(result)
        finally:
            _set_deadline(0)

    if player is not None:
        try:
            player.write_log(f"[netflix_control] {result}")
        except Exception:
            pass
    return result


def _dispatch(action: str, title: str, seconds: int, direction: str, vol: dict, skip_kind: str) -> str:
    if action == "close_app":
        return _do_close_app()
    if action == "close_movie":
        return _do_close_movie()
    if action == "diagnose":
        return _diagnose()
    if action == "open_app":
        _ensure_app()
        return _t("app_opened")
    if action == "open_title":
        return _open_title(title)
    if action == "pause":
        return _play_pause(False)
    if action == "resume":
        return _play_pause(True)
    if action == "seek":
        return _seek("back" if direction == "back" else "fwd", seconds)
    if action == "volume":
        return _do_volume(vol)
    if action == "next_episode":
        return _next_episode()
    if action == "skip":
        return _skip(skip_kind)
    if action == "fullscreen":
        return _fullscreen(True)
    if action == "exit_fullscreen":
        return _fullscreen(False)
    return _t("unknown_cmd")


# ============================================================================
# 11. KOMUT SATIRI VE KENDI KENDINI TEST
# ============================================================================
_PARSE_CASES: list[tuple[str, dict]] = [
    ("Netflix'i aç", {"action": "open_app"}),
    ("open netflix", {"action": "open_app"}),
    ("Netflix'te Squid Game aç", {"action": "open_title", "title": "Squid Game"}),
    ("Squid Game'i izle", {"action": "open_title", "title": "Squid Game"}),
    ("Stranger Things oynat", {"action": "open_title", "title": "Stranger Things"}),
    ("play The Witcher", {"action": "open_title", "title": "The Witcher"}),
    ("Geri Dönüş filmini aç", {"action": "open_title", "title": "Geri Dönüş"}),
    ("Back to the Future'ı aç", {"action": "open_title", "title": "Back to the Future"}),
    ("Netflix'te \"Kurtlar Vadisi\" aç", {"action": "open_title", "title": "Kurtlar Vadisi"}),
    ("filmi durdur", {"action": "pause"}), ("durdur", {"action": "pause"}), ("pause", {"action": "pause"}),
    ("dur", {"action": "pause"}),
    ("devam et", {"action": "resume"}), ("oynat", {"action": "resume"}), ("resume", {"action": "resume"}),
    ("50 saniye ileri sar", {"action": "seek", "direction": "fwd", "seconds": 50}),
    ("+10 saniye", {"action": "seek", "direction": "fwd", "seconds": 10}),
    ("+30 saniye", {"action": "seek", "direction": "fwd", "seconds": 30}),
    ("-10 saniye", {"action": "seek", "direction": "back", "seconds": 10}),
    ("-40 saniye", {"action": "seek", "direction": "back", "seconds": 40}),
    ("2 dakika ileri", {"action": "seek", "direction": "fwd", "seconds": 120}),
    ("30 saniye geri", {"action": "seek", "direction": "back", "seconds": 30}),
    ("30sn geri sar", {"action": "seek", "direction": "back", "seconds": 30}),
    ("geri sar", {"action": "seek", "direction": "back", "seconds": 10}),
    ("1 dakika 30 saniye ileri sar", {"action": "seek", "direction": "fwd", "seconds": 90}),
    ("iki dakika geri sar", {"action": "seek", "direction": "back", "seconds": 120}),
    ("yarım dakika ileri sar", {"action": "seek", "direction": "fwd", "seconds": 30}),
    ("skip forward 30 seconds", {"action": "seek", "direction": "fwd", "seconds": 30}),
    ("rewind 1 minute", {"action": "seek", "direction": "back", "seconds": 60}),
    ("sesi kıs", {"action": "volume", "vol": {"mode": "down", "size": "min"}}),
    ("sesi biraz kıs", {"action": "volume", "vol": {"mode": "down", "size": "small"}}),
    ("sesi arttır", {"action": "volume", "vol": {"mode": "up", "size": "normal"}}),
    ("sesi biraz arttır", {"action": "volume", "vol": {"mode": "up", "size": "small"}}),
    ("sesi yarıya getir", {"action": "volume", "vol": {"mode": "set", "level": 50}}),
    ("sesi %50 yap", {"action": "volume", "vol": {"mode": "set", "level": 50}}),
    ("sesi fulle", {"action": "volume", "vol": {"mode": "set", "level": 100}}),
    ("sesi sonuna kadar aç", {"action": "volume", "vol": {"mode": "set", "level": 100}}),
    ("sesi %30'a getir", {"action": "volume", "vol": {"mode": "set", "level": 30}}),
    ("sesi %80'e getir", {"action": "volume", "vol": {"mode": "set", "level": 80}}),
    ("sesi kapat", {"action": "volume", "vol": {"mode": "mute"}}),
    ("sesi tamamen kapat", {"action": "volume", "vol": {"mode": "mute"}}),
    ("mute", {"action": "volume", "vol": {"mode": "mute"}}),
    ("sesi aç", {"action": "volume", "vol": {"mode": "open"}}),
    ("unmute", {"action": "volume", "vol": {"mode": "unmute"}}),
    ("volume 40", {"action": "volume", "vol": {"mode": "set", "level": 40}}),
    ("turn the volume up a bit", {"action": "volume", "vol": {"mode": "up", "size": "small"}}),
    ("sonraki bölüm", {"action": "next_episode"}), ("bir sonraki bölüme geç", {"action": "next_episode"}),
    ("next episode", {"action": "next_episode"}),
    ("Next in Fashion'ı aç", {"action": "open_title", "title": "Next in Fashion"}),
    ("introyu atla", {"action": "skip", "skip": "intro"}), ("özeti atla", {"action": "skip", "skip": "recap"}),
    ("skip intro", {"action": "skip", "skip": "intro"}), ("jeneriği atla", {"action": "skip", "skip": "credits"}),
    ("atla", {"action": "skip", "skip": "auto"}),
    ("tam ekran yap", {"action": "fullscreen"}), ("tam ekrandan çık", {"action": "exit_fullscreen"}),
    ("exit full screen", {"action": "exit_fullscreen"}), ("fullscreen", {"action": "fullscreen"}),
    ("filmi kapat", {"action": "close_movie"}), ("close the movie", {"action": "close_movie"}),
    ("kapat", {"action": "close_movie"}), ("geri çık", {"action": "close_movie"}),
    ("Netflix'i kapat", {"action": "close_app"}), ("uygulamayı kapat", {"action": "close_app"}),
    ("Netflix'ten çık", {"action": "close_app"}), ("close netflix", {"action": "close_app"}),
]


# (aranan ad, ekrandaki karo adi, en az puan, en cok puan)   -> 0,59 = ASLA acilmaz
_TITLE_CASES: list[tuple[str, str, int, int]] = [
    ("Squid Game", "Squid Game", 100, 100),
    ("squid game", "SQUID GAME", 100, 100),
    ("Squid Game", "Squid Game: Sezon 2", 70, 90),
    ("Squid Game 2", "Squid Game", 85, 85),
    ("The Witcher", "Witcher", 100, 100),
    ("Witcher", "The Witcher", 100, 100),
    ("Law and Order", "Law & Order", 100, 100),
    ("Kurtlar Vadisi", "Kurtlar Vadisi Pusu", 70, 90),
    ("Geri Dönüş", "Geri Donus", 100, 100),
    ("오징어 게임", "오징어 게임", 100, 100),                       # Latin olmayan alfabe de eslesir
    ("Squid Game", "Squid Game, 2021, TV-MA, 2 Sezon, Gerilim, Aksiyon, Siddet, Hayatta Kalma, Kore", 95, 95),
    ("Stranger Thinks", "Stranger Things", 60, 100),                # kucuk yazim hatasi
    ("Squid Game", "Stranger Things", 0, 59),                       # ilgisiz film ASLA eslesmez
    ("Squid Game", "Money Heist", 0, 59),
    ("Dark", "Squid Game", 0, 59),
    ("Dark Matter", "Dark", 0, 59),                                 # baska yapim (kisa ad) eslesmez
    ("Love", "Is It Cake", 0, 59),
    ("Netflix", "", 0, 0),
]


def _selftest() -> int:
    bad = 0
    for text, want in _PARSE_CASES:
        got = parse_command(text)
        ok = all(got.get(k) == v for k, v in want.items())
        if not ok:
            bad += 1
            print(f"HATA: {text!r}\n   beklenen {want}\n   bulunan  { {k: got.get(k) for k in want} }")
    print(f"{len(_PARSE_CASES) - bad}/{len(_PARSE_CASES)} ayristirici testi gecti")
    tbad = 0
    for query, name, lo, hi in _TITLE_CASES:
        sc = _title_score(query, name)
        if not lo <= sc <= hi:
            tbad += 1
            print(f"HATA (film adi): aranan {query!r} / ekranda {name!r} -> puan {sc}, beklenen {lo}-{hi}")
    print(f"{len(_TITLE_CASES) - tbad}/{len(_TITLE_CASES)} film adi eslesme testi gecti")
    return 1 if (bad or tbad) else 0


if __name__ == "__main__":
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
    elif argv[0] == "--parse":            # yalnizca ayristir, calistirma
        print(json.dumps(parse_command(" ".join(argv[1:])), ensure_ascii=False, indent=2))
    elif argv[0] == "--selftest":
        sys.exit(_selftest())
    elif argv[0] == "--diagnose":
        print(run({"action": "diagnose"}))
    else:
        print(run({"command": " ".join(argv)}))