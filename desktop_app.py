"""
StutterPulse Closed-Loop v5.1.0 — applicazione desktop nativa Windows.

Utility diagnostica dark per analisi frametime: sessioni PRIMA/DOPO,
diagnosi locale e una sola modifica reversibile alla volta. Le diagnosi sono ipotesi
euristiche basate su correlazioni, non prove causali; la simulazione è sempre
etichettata come tale e non costituisce una misura del PC.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import hashlib
import importlib
import inspect
import json
import logging
import math
import os
import platform
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# Risoluzione percorsi risorse compatibile anche con eventuale build PyInstaller
if getattr(sys, "frozen", False):
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    RESOURCE_DIR = BASE_DIR

# Abilita nitidezza High-DPI su Windows prima di creare la finestra Tkinter
if os.name == "nt":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "StutterPulse.ClosedLoop.Desktop.4"
        )
    except Exception:
        pass

import tkinter as tk
from tkinter import filedialog, messagebox, ttk


# ---------------------------------------------------------------------------
# Import sicuri dei moduli core (con avviso chiaro se manca psutil)
# ---------------------------------------------------------------------------
try:
    from core.ab_comparator import compare_before_after
    from core.config import (
        BACKUPS_DIR,
        DATA_DIR,
        LOGS_DIR,
        THRESHOLDS,
        ensure_directories,
    )
    from core.detective import build_ai_handoff_prompt, diagnose_session
    from core.fix_engine import AVAILABLE_FIXES, ReversibleFixEngine
    from core.logger import LOG_MANAGER
    from core.presentmon_capture import CaptureSessionRunner, resolve_target_process
    from core.presentmon_setup import PRESENTMON_RELEASES_URL, check_presentmon_status
    from core.system_probe import collect_static_snapshot
except Exception as _imp_exc:  # pragma: no cover
    _err_msg = (
        "Impossibile avviare StutterPulse Desktop.\n\n"
        f"Errore di import: {type(_imp_exc).__name__}: {_imp_exc}\n\n"
        "Esegui 0_DOWNLOAD_EVERYTHING.bat oppure verifica che la libreria 'psutil' "
        "sia installata nell'ambiente .venv."
    )
    try:
        _r = tk.Tk()
        _r.withdraw()
        messagebox.showerror("StutterPulse - Errore Avvio", _err_msg)
        _r.destroy()
    except Exception:
        print(_err_msg, file=sys.stderr)
    raise SystemExit(1)


APP_VERSION = "5.1.0"
APP_VERSION_LABEL = f"v{APP_VERSION}"

# ---------------------------------------------------------------------------
# Palette dark professionale (flat, bordi 1px, nessun gradiente)
# ---------------------------------------------------------------------------
PALETTE = {
    # Strumento dark contemporaneo: grafite blu-grigio, accento pulse
    # corallo usato con parsimonia, ciano/teal per i dati.
    "title_bg": "#0d1015",
    "title_fg": "#e8ecf3",
    "title_muted": "#98a2b3",
    "banner_bg": "#151922",
    "banner_fg": "#e8ecf3",
    "banner_muted": "#98a2b3",
    "accent": "#ff5c39",
    "accent_hover": "#ff7355",
    "accent_red": "#ff5c39",
    "cyan": "#38bdf8",
    "teal": "#2dd4bf",
    "amber": "#f5b544",
    "btn_rollback": "#c93a26",
    "btn_rollback_hover": "#e04a2c",
    "btn_rollback_disabled": "#232a36",
    "surface": "#0d1015",
    "panel_bg": "#151922",
    "panel_alt": "#1a1f2a",
    "recessed": "#10141c",
    "input_bg": "#0f131b",
    "table_header": "#1a1f2a",
    "row_even": "#151922",
    "row_odd": "#121722",
    "border": "#262d3a",
    "border_soft": "#202735",
    "text": "#e8ecf3",
    "text_muted": "#98a2b3",
    "btn_prima": "#ff5c39",
    "btn_prima_hover": "#ff7355",
    "btn_dopo": "#0f766e",
    "btn_dopo_hover": "#14957f",
    "btn_neutral": "#1d2431",
    "btn_neutral_hover": "#252e3f",
    "btn_table_apply": "#ff5c39",
    "btn_table_apply_hover": "#ff7355",
    "verdict_idle": "#151922",
    "verdict_good": "#122a2c",
    "verdict_warn": "#2b2417",
    "verdict_bad": "#2d1b1d",
    "chart_bg": "#0b0e13",
    "chart_grid": "#1d2533",
    "chart_axis": "#7f8a9c",
    "chart_red": "#38bdf8",
    "chart_red_fill": "#102331",
    "chart_teal": "#2dd4bf",
    "chart_teal_fill": "#0f2b2b",
    "badge_grave": "#ff5c39",
    "badge_mod": "#b97d1e",
    "badge_fluido": "#0f766e",
    "badge_idle": "#2a3344",
    "status_bg": "#0a0d12",
    "status_fg": "#98a2b3",
    "bar_empty": "#2a3344",
    "bar_amber": "#f5b544",
    "bar_teal": "#2dd4bf",
}

MODE_OPTIONS = [
    ("Demo", "simulated"),
    ("Reale", "real"),
    ("Automatica", "auto"),
]
DEFAULT_DURATION_SEC = 30.0
MIN_DURATION_SEC = 5.0
MAX_DURATION_SEC = 180.0
RECOMMENDED_DURATION_SEC = 30.0
REAL_CAPTURE_COUNTDOWN_SEC = 5
ACTIVE_TX_STATUSES = {
    "applied", "applying", "partial", "partially_applied",
    "partial_rollback", "recovery_required", "active",
}

MODE_LABEL_TO_CODE = {lbl: code for lbl, code in MODE_OPTIONS}

FONT_UI = ("Segoe UI", 9)
FONT_UI_BOLD = ("Segoe UI", 9, "bold")
FONT_UI_SMALL = ("Segoe UI", 9)
FONT_UI_SMALL_BOLD = ("Segoe UI", 9, "bold")
FONT_MONO = ("Consolas", 9)
FONT_MONO_BOLD = ("Consolas", 9, "bold")
FONT_MONO_SMALL = ("Consolas", 9)
FONT_MONO_SMALL_BOLD = ("Consolas", 9, "bold")
FONT_HEADER = ("Segoe UI", 14, "bold")


def _optional_import(module_name: str) -> Tuple[Optional[Any], Optional[str]]:
    """Importa un modulo opzionale senza impedire l'avvio della desktop."""
    try:
        return importlib.import_module(module_name), None
    except Exception as exc:  # moduli v4 possono essere assenti in build parziali
        return None, f"{type(exc).__name__}: {exc}"


# Integrazioni opzionali: mai assunte presenti o con una firma specifica.
_debug_bundle_mod, _debug_bundle_import_error = _optional_import("core.debug_bundle")
_game_scanner_mod, _game_scanner_import_error = _optional_import("core.game_scanner")
_anticheat_mod, _anticheat_import_error = _optional_import("core.anticheat_guard")
_classifier_mod, _classifier_import_error = _optional_import("core.stutter_classifier")
_shader_mod, _shader_import_error = _optional_import("core.shader_manager")
_profiles_mod, _profiles_import_error = _optional_import("core.profiles")
_native_helper_mod, _native_helper_import_error = _optional_import("core.native_helper")
_shader_engine_mod, _shader_engine_import_error = _optional_import("core.shader_engine")
_benchmark_mod, _benchmark_import_error = _optional_import("core.benchmark_stats")
_update_mod, _update_import_error = _optional_import("core.update_manager")
_running_games_mod, _running_games_import_error = _optional_import("core.running_games")
_process_icons_mod, _process_icons_import_error = _optional_import("core.process_icons")
_i18n_mod, _i18n_import_error = _optional_import("core.i18n")
try:
    import psutil as _psutil  # type: ignore
except Exception:
    _psutil = None

# ---------------------------------------------------------------------------
# Localizzazione GUI: core.i18n se presente, fallback locale IT/EN (+ testi
# principali ES/FR/DE) per non rendere l'avvio dipendente dal modulo.
# ---------------------------------------------------------------------------
LANGUAGE_NAMES = {
    "it": "Italiano", "en": "English", "es": "Español",
    "fr": "Français", "de": "Deutsch",
}
_FALLBACK_TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "it": {
        "views": "Viste", "analysis": "Analisi", "compare": "Confronto",
        "fixes": "Correzioni", "system": "Sistema", "settings": "Impostazioni",
        "session": "Sessione", "target": "Target", "game_process": "Gioco / processo",
        "open_games": "Giochi aperti", "all_processes": "Tutti i processi",
        "installed_games": "Giochi installati", "demo": "Demo", "real": "Reale",
        "read_only": "Sola lettura", "measure": "Misura", "cancel": "Annulla",
        "frametime_analysis": "Analisi frametime", "avg_fps": "FPS medi",
        "low_1": "1% low", "avg_frametime": "Frametime medio",
        "worst_stutter": "Scatto massimo", "diagnosis": "Diagnosi",
        "mode": "Modalità", "safety": "Sicurezza", "modules": "Moduli",
        "ready": "Pronto", "blocked": "Bloccato", "unavailable": "Non disponibile",
        "checking": "Controllo", "language": "Lingua",
        "language_help": "Scegli la lingua dell'interfaccia.", "apply": "Applica",
        "search": "Cerca", "refresh": "Aggiorna", "select": "Seleziona",
        "close": "Chiudi",
        "no_open_games": "Nessun gioco aperto rilevato. Avvia il gioco e premi Aggiorna.",
        "choose_open_game": "Scegli il gioco già avviato che vuoi misurare. L'icona aiuta a riconoscerlo senza affidarsi solo al nome del processo.",
        "results": "{count} risultati", "settings_title": "Impostazioni",
        "settings_subtitle": "Personalizza StutterPulse senza modificare il gioco o Windows.",
        "current_language": "Lingua attuale", "language_saved": "Lingua salvata",
        "restart_note": "La maggior parte delle scritte si aggiorna subito. Alcuni dettagli diagnostici possono restare in italiano finché non vengono tradotti.",
        "before": "Prima", "after": "Dopo", "verdict": "Verdetto",
        "corrections_title": "Correzioni", "system_title": "Sistema e strumenti",
        "open_game_reason": "Gioco aperto rilevato",
        "minecraft_java_reason": "Minecraft rilevato dal processo Java",
    },
    "en": {
        "views": "Views", "analysis": "Analysis", "compare": "Compare",
        "fixes": "Fixes", "system": "System", "settings": "Settings",
        "session": "Session", "target": "Target", "game_process": "Game / process",
        "open_games": "Open games", "all_processes": "All processes",
        "installed_games": "Installed games", "demo": "Demo", "real": "Real",
        "read_only": "Read only", "measure": "Measure", "cancel": "Cancel",
        "frametime_analysis": "Frametime analysis", "avg_fps": "Average FPS",
        "low_1": "1% low", "avg_frametime": "Average frametime",
        "worst_stutter": "Worst stutter", "diagnosis": "Diagnosis",
        "mode": "Mode", "safety": "Safety", "modules": "Modules",
        "ready": "Ready", "blocked": "Blocked", "unavailable": "Unavailable",
        "checking": "Checking", "language": "Language",
        "language_help": "Choose the interface language.", "apply": "Apply",
        "search": "Search", "refresh": "Refresh", "select": "Select",
        "close": "Close",
        "no_open_games": "No open game detected. Start the game and press Refresh.",
        "choose_open_game": "Choose the game already running. Its icon helps you recognize it without relying only on the process name.",
        "results": "{count} results", "settings_title": "Settings",
        "settings_subtitle": "Customize StutterPulse without changing the game or Windows.",
        "current_language": "Current language", "language_saved": "Language saved",
        "restart_note": "Most labels update immediately. Some diagnostic details may remain in Italian until translated.",
        "before": "Before", "after": "After", "verdict": "Verdict",
        "corrections_title": "Fixes", "system_title": "System and tools",
        "open_game_reason": "Open game detected",
        "minecraft_java_reason": "Minecraft detected from the Java process",
    },
}
# Testi principali ES/FR/DE nel fallback; core.i18n resta la fonte completa.
_FALLBACK_TRANSLATIONS["es"] = {**_FALLBACK_TRANSLATIONS["en"],
    "views": "Vistas", "analysis": "Análisis", "compare": "Comparar",
    "fixes": "Correcciones", "system": "Sistema", "settings": "Ajustes",
    "session": "Sesión", "game_process": "Juego / proceso",
    "open_games": "Juegos abiertos", "all_processes": "Todos los procesos",
    "installed_games": "Juegos instalados", "real": "Real",
    "read_only": "Solo lectura", "measure": "Medir", "cancel": "Cancelar",
    "frametime_analysis": "Análisis de frametime", "avg_fps": "FPS medios",
    "avg_frametime": "Frametime medio", "worst_stutter": "Tirón máximo",
    "diagnosis": "Diagnóstico", "mode": "Modo", "safety": "Seguridad",
    "modules": "Módulos", "ready": "Listo", "blocked": "Bloqueado",
    "unavailable": "No disponible", "checking": "Comprobando",
    "language": "Idioma", "language_help": "Elige el idioma de la interfaz.",
    "apply": "Aplicar", "search": "Buscar", "refresh": "Actualizar",
    "select": "Seleccionar", "close": "Cerrar", "results": "{count} resultados",
    "settings_title": "Ajustes", "current_language": "Idioma actual",
    "language_saved": "Idioma guardado", "before": "Antes", "after": "Después",
    "verdict": "Veredicto", "corrections_title": "Correcciones",
    "system_title": "Sistema y herramientas"}
_FALLBACK_TRANSLATIONS["fr"] = {**_FALLBACK_TRANSLATIONS["en"],
    "views": "Vues", "analysis": "Analyse", "compare": "Comparer",
    "fixes": "Corrections", "system": "Système", "settings": "Paramètres",
    "session": "Session", "target": "Cible", "game_process": "Jeu / processus",
    "open_games": "Jeux ouverts", "all_processes": "Tous les processus",
    "installed_games": "Jeux installés", "demo": "Démo", "real": "Réel",
    "read_only": "Lecture seule", "measure": "Mesurer", "cancel": "Annuler",
    "frametime_analysis": "Analyse du frametime", "avg_fps": "FPS moyens",
    "avg_frametime": "Frametime moyen", "worst_stutter": "Saccade maximale",
    "diagnosis": "Diagnostic", "mode": "Mode", "safety": "Sécurité",
    "modules": "Modules", "ready": "Prêt", "blocked": "Bloqué",
    "unavailable": "Indisponible", "checking": "Vérification",
    "language": "Langue", "language_help": "Choisissez la langue de l'interface.",
    "apply": "Appliquer", "search": "Rechercher", "refresh": "Actualiser",
    "select": "Sélectionner", "close": "Fermer", "results": "{count} résultats",
    "settings_title": "Paramètres", "current_language": "Langue actuelle",
    "language_saved": "Langue enregistrée", "before": "Avant", "after": "Après",
    "verdict": "Verdict", "corrections_title": "Corrections",
    "system_title": "Système et outils"}
_FALLBACK_TRANSLATIONS["de"] = {**_FALLBACK_TRANSLATIONS["en"],
    "views": "Ansichten", "analysis": "Analyse", "compare": "Vergleich",
    "fixes": "Korrekturen", "system": "System", "settings": "Einstellungen",
    "session": "Sitzung", "target": "Ziel", "game_process": "Spiel / Prozess",
    "open_games": "Offene Spiele", "all_processes": "Alle Prozesse",
    "installed_games": "Installierte Spiele", "real": "Echt",
    "read_only": "Nur Lesen", "measure": "Messen", "cancel": "Abbrechen",
    "frametime_analysis": "Frametime-Analyse", "avg_fps": "Ø FPS",
    "low_1": "1% Low", "avg_frametime": "Ø Frametime",
    "worst_stutter": "Schlimmster Ruckler", "diagnosis": "Diagnose",
    "mode": "Modus", "safety": "Sicherheit", "modules": "Module",
    "ready": "Bereit", "blocked": "Blockiert", "unavailable": "Nicht verfügbar",
    "checking": "Wird geprüft", "language": "Sprache",
    "language_help": "Wählen Sie die Sprache der Oberfläche.",
    "apply": "Übernehmen", "search": "Suchen", "refresh": "Aktualisieren",
    "select": "Auswählen", "close": "Schließen", "results": "{count} Ergebnisse",
    "settings_title": "Einstellungen", "current_language": "Aktuelle Sprache",
    "language_saved": "Sprache gespeichert", "before": "Vorher", "after": "Nachher",
    "verdict": "Ergebnis", "corrections_title": "Korrekturen",
    "system_title": "System und Werkzeuge"}

# Chiavi supplementari solo GUI (status, sottotitoli, titoli comuni).
_EXTRA_TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "measure_after": {"it": "Misura dopo", "en": "Measure after", "es": "Medir después", "fr": "Mesurer après", "de": "Danach messen"},
    "checking_pc": {"it": "CONTROLLO PC…", "en": "CHECKING PC…", "es": "COMPROBANDO PC…", "fr": "VÉRIFICATION PC…", "de": "PC WIRD GEPRÜFT…"},
    "searching_games": {"it": "CERCO GIOCHI APERTI...", "en": "SEARCHING OPEN GAMES...", "es": "BUSCANDO JUEGOS...", "fr": "RECHERCHE DE JEUX...", "de": "SUCHE OFFENE SPIELE..."},
    "reading_processes": {"it": "LETTURA PROCESSI...", "en": "READING PROCESSES...", "es": "LEYENDO PROCESOS...", "fr": "LECTURE DES PROCESSUS...", "de": "PROZESSE LESEN..."},
    "scanning_games": {"it": "SCANSIONE GIOCHI...", "en": "SCANNING GAMES...", "es": "ESCANEANDO JUEGOS...", "fr": "ANALYSE DES JEUX...", "de": "SPIELE SCANNEN..."},
    "no_session": {"it": "Nessuna sessione registrata.", "en": "No session recorded.", "es": "Sin sesión registrada.", "fr": "Aucune session enregistrée.", "de": "Keine Sitzung aufgezeichnet."},
    "checking_pc_short": {"it": "Controllo del PC…", "en": "Checking PC…", "es": "Comprobando PC…", "fr": "Vérification du PC…", "de": "PC wird geprüft…"},
    "preparing": {"it": "Preparazione…", "en": "Preparing…", "es": "Preparando…", "fr": "Préparation…", "de": "Vorbereitung…"},
    "no_session_title": {"it": "Nessuna sessione", "en": "No session", "es": "Sin sesión", "fr": "Aucune session", "de": "Keine Sitzung"},
    "record_hint": {"it": "Registra una sessione per vedere frametime, spike e causa più probabile.", "en": "Record a session to see frametime, spikes and the most likely cause.", "es": "Graba una sesión para ver frametime, picos y la causa probable.", "fr": "Enregistrez une session pour voir le frametime, les pics et la cause probable.", "de": "Zeichnen Sie eine Sitzung auf, um Frametime, Spitzen und die wahrscheinliche Ursache zu sehen."},
    "view_fix": {"it": "Vedi correzione consigliata", "en": "View recommended fix", "es": "Ver corrección recomendada", "fr": "Voir la correction conseillée", "de": "Empfohlene Korrektur ansehen"},
    "repeat_measure": {"it": "Come ripetere la misura", "en": "How to repeat the measurement", "es": "Cómo repetir la medición", "fr": "Comment répéter la mesure", "de": "Messung wiederholen"},
    "safety_on": {"it": "Sola lettura attiva: nessuna impostazione viene modificata.", "en": "Read only is on: no settings will be changed.", "es": "Solo lectura activo: no se modificará ningún ajuste.", "fr": "Lecture seule active : aucun réglage ne sera modifié.", "de": "Nur Lesen ist aktiv: Es werden keine Einstellungen geändert."},
    "safety_off": {"it": "Sola lettura disattivata: le correzioni reali richiedono conferma e restano reversibili.", "en": "Read only is off: real fixes require confirmation and remain reversible.", "es": "Solo lectura desactivado: las correcciones reales requieren confirmación y son reversibles.", "fr": "Lecture seule désactivée : les corrections réelles demandent confirmation et restent réversibles.", "de": "Nur Lesen ist aus: Echte Korrekturen brauchen eine Bestätigung und bleiben umkehrbar."},
    "no_active_change": {"it": "Nessuna modifica attiva.", "en": "No active change.", "es": "Sin cambios activos.", "fr": "Aucune modification active.", "de": "Keine aktive Änderung."},
    "compare_sessions": {"it": "Confronto sessioni", "en": "Session comparison", "es": "Comparación de sesiones", "fr": "Comparaison des sessions", "de": "Sitzungsvergleich"},
    "compare_subtitle": {"it": "Stessa scena e impostazioni: PRIMA contro DOPO.", "en": "Same scene and settings: BEFORE versus AFTER.", "es": "Misma escena y ajustes: ANTES contra DESPUÉS.", "fr": "Même scène et réglages : AVANT contre APRÈS.", "de": "Gleiche Szene und Einstellungen: VORHER gegen NACHHER."},
    "session_after": {"it": "Sessione DOPO", "en": "AFTER session", "es": "Sesión DESPUÉS", "fr": "Session APRÈS", "de": "NACHHER-Sitzung"},
    "verdict_unavailable": {"it": "Confronto non disponibile", "en": "Comparison unavailable", "es": "Comparación no disponible", "fr": "Comparaison indisponible", "de": "Vergleich nicht verfügbar"},
    "fixes_subtitle": {"it": "Ipotesi ordinate per evidenza. Una modifica alla volta, sempre reversibile.", "en": "Hypotheses ranked by evidence. One change at a time, always reversible.", "es": "Hipótesis ordenadas por evidencia. Un cambio cada vez, siempre reversible.", "fr": "Hypothèses classées par preuves. Un changement à la fois, toujours réversible.", "de": "Hypothesen nach Belegen sortiert. Eine Änderung nach der anderen, immer umkehrbar."},
    "system_subtitle": {"it": "Telemetria, moduli e utility avanzate.", "en": "Telemetry, modules and advanced tools.", "es": "Telemetría, módulos y herramientas avanzadas.", "fr": "Télémétrie, modules et outils avancés.", "de": "Telemetrie, Module und erweiterte Werkzeuge."},
    "hypothesis": {"it": "IPOTESI", "en": "HYPOTHESIS", "es": "HIPÓTESIS", "fr": "HYPOTHÈSE", "de": "HYPOTHESE"},
    "evidence": {"it": "EVIDENZA / CONTROPROVA", "en": "EVIDENCE / COUNTEREVIDENCE", "es": "EVIDENCIA / CONTRAEVIDENCIA", "fr": "PREUVES / CONTRE-PREUVES", "de": "BELEGE / GEGENBELEGE"},
    "index": {"it": "INDICE", "en": "INDEX", "es": "ÍNDICE", "fr": "INDICE", "de": "INDEX"},
    "action": {"it": "AZIONE", "en": "ACTION", "es": "ACCIÓN", "fr": "ACTION", "de": "AKTION"},
    "all_processes_subtitle": {"it": "Elenco completo dei processi aperti. Usalo se il gioco non compare in Giochi aperti; evita launcher e helper.", "en": "Full list of open processes. Use it if the game is not in Open games; avoid launchers and helpers.", "es": "Lista completa de procesos abiertos. Úsala si el juego no aparece en Juegos abiertos; evita launchers y helpers.", "fr": "Liste complète des processus ouverts. Utilisez-la si le jeu n'est pas dans Jeux ouverts ; évitez launchers et helpers.", "de": "Vollständige Liste offener Prozesse. Nutzen Sie sie, wenn das Spiel nicht unter Offene Spiele steht; Launcher und Helper vermeiden."},
    "installed_subtitle": {"it": "Giochi trovati sul PC, anche se non sono aperti. Per misurare subito, avvia prima il gioco e usa Giochi aperti.", "en": "Games found on this PC, even if closed. To measure now, start the game and use Open games.", "es": "Juegos encontrados en el PC, aunque estén cerrados. Para medir ahora, inicia el juego y usa Juegos abiertos.", "fr": "Jeux trouvés sur le PC, même fermés. Pour mesurer maintenant, lancez le jeu et utilisez Jeux ouverts.", "de": "Auf dem PC gefundene Spiele, auch geschlossene. Zum Messen Spiel starten und Offene Spiele nutzen."},
    "no_processes": {"it": "Nessun processo rilevato. Premi Aggiorna.", "en": "No process detected. Press Refresh.", "es": "Sin procesos detectados. Pulsa Actualizar.", "fr": "Aucun processus détecté. Cliquez sur Actualiser.", "de": "Kein Prozess erkannt. Aktualisieren drücken."},
    "no_installed": {"it": "Nessun gioco installato rilevato dagli scanner disponibili.", "en": "No installed game detected by the available scanners.", "es": "Ningún juego instalado detectado por los escáneres disponibles.", "fr": "Aucun jeu installé détecté par les scanners disponibles.", "de": "Kein installiertes Spiel von den Scannern erkannt."},
    "no_search_results": {"it": "Nessun risultato per questa ricerca.", "en": "No results for this search.", "es": "Sin resultados para esta búsqueda.", "fr": "Aucun résultat pour cette recherche.", "de": "Keine Ergebnisse für diese Suche."},
    "process_detected": {"it": "Processo rilevato", "en": "Process detected", "es": "Proceso detectado", "fr": "Processus détecté", "de": "Prozess erkannt"},
    "stutters": {"it": "Scatti", "en": "Stutters", "es": "Tirones", "fr": "Saccades", "de": "Ruckler"},
    "waiting": {"it": "In attesa", "en": "Waiting", "es": "En espera", "fr": "En attente", "de": "Warten"},
    "recording": {"it": "Registrazione", "en": "Recording", "es": "Grabando", "fr": "Enregistrement", "de": "Aufzeichnung"},
    "demo_recording": {"it": "DEMO · registrazione", "en": "DEMO · recording", "es": "DEMO · grabando", "fr": "DÉMO · enregistrement", "de": "DEMO · Aufzeichnung"},
    "simulated_note": {"it": "Dati simulati: non sono una misura del PC.", "en": "Simulated data: not a measurement of this PC.", "es": "Datos simulados: no son una medición del PC.", "fr": "Données simulées : ce n'est pas une mesure du PC.", "de": "Simulierte Daten: keine Messung dieses PCs."},
    "no_data": {"it": "Nessun dato catturato", "en": "No data captured", "es": "Sin datos capturados", "fr": "Aucune donnée capturée", "de": "Keine Daten erfasst"},
    "no_valid_frame": {"it": "Nessun frame valido", "en": "No valid frame", "es": "Sin frames válidos", "fr": "Aucune frame valide", "de": "Kein gültiges Frame"},
    "mode_demo_hint": {"it": "Demo: dati simulati per provare l'interfaccia.", "en": "Demo: simulated data to try the interface.", "es": "Demo: datos simulados para probar la interfaz.", "fr": "Démo : données simulées pour essayer l'interface.", "de": "Demo: simulierte Daten zum Ausprobieren."},
    "mode_real_hint": {"it": "Reale: PresentMon sul processo scelto, con 5 s per tornare nel gioco.", "en": "Real: PresentMon on the chosen process, with 5 s to return to the game.", "es": "Real: PresentMon en el proceso elegido, con 5 s para volver al juego.", "fr": "Réel : PresentMon sur le processus choisi, avec 5 s pour revenir au jeu.", "de": "Echt: PresentMon für den gewählten Prozess, mit 5 s zum Zurückkehren ins Spiel."},
    "mode_auto_hint": {"it": "Automatica: PresentMon se pronto, altrimenti demo dichiarata.", "en": "Automatic: PresentMon if ready, otherwise a labelled demo.", "es": "Automática: PresentMon si está listo; si no, demo indicada.", "fr": "Automatique : PresentMon si prêt, sinon démo indiquée.", "de": "Automatisch: PresentMon wenn bereit, sonst gekennzeichnete Demo."},
    "status_tail": {"it": "diagnosi locale: indizi, non prove", "en": "local diagnosis: clues, not proof", "es": "diagnóstico local: indicios, no pruebas", "fr": "diagnostic local : indices, pas de preuves", "de": "lokale Diagnose: Hinweise, keine Beweise"},
    "hypothesis_details": {"it": "Dettagli ipotesi", "en": "Hypothesis details", "es": "Detalles de la hipótesis", "fr": "Détails de l'hypothèse", "de": "Hypothesendetails"},
    "evidence_heading": {"it": "Evidenza", "en": "Evidence", "es": "Evidencia", "fr": "Preuves", "de": "Belege"},
    "counterevidence_heading": {"it": "Controevidenze", "en": "Counterevidence", "es": "Contraevidencia", "fr": "Contre-preuves", "de": "Gegenbelege"},
    "suggested_action": {"it": "Azione suggerita", "en": "Suggested action", "es": "Acción sugerida", "fr": "Action suggérée", "de": "Empfohlene Aktion"},
    "heuristic_index_note": {"it": "Indice euristico: {value} (non è una probabilità)", "en": "Heuristic index: {value} (not a probability)", "es": "Índice heurístico: {value} (no es una probabilidad)", "fr": "Indice heuristique : {value} (ce n'est pas une probabilité)", "de": "Heuristischer Index: {value} (keine Wahrscheinlichkeit)"},
    "isolated_freeze_summary": {"it": "Il resto della misura è rimasto regolare: c'è stato un solo blocco evidente, non scatti continui.", "en": "The rest of the measurement stayed steady: there was one clear freeze, not continuous stuttering.", "es": "El resto de la medición se mantuvo estable: hubo un solo bloqueo claro, no tirones continuos.", "fr": "Le reste de la mesure est resté régulier : il y a eu un seul blocage net, pas de saccades continues.", "de": "Der Rest der Messung blieb gleichmäßig: Es gab einen deutlichen Freeze, kein ständiges Ruckeln."},
    "isolated_freeze_caution": {"it": "Non cambiare impostazioni per un solo episodio: ripeti la stessa scena e guarda se succede di nuovo nello stesso punto.", "en": "Do not change settings for a single episode: repeat the same scene and see whether it happens again at the same point.", "es": "No cambies ajustes por un solo episodio: repite la misma escena y comprueba si vuelve a ocurrir en el mismo punto.", "fr": "Ne changez pas les réglages pour un seul épisode : répétez la même scène et voyez si cela se reproduit au même endroit.", "de": "Ändern Sie wegen eines einzelnen Vorfalls keine Einstellungen: Wiederholen Sie dieselbe Szene und prüfen Sie, ob es an derselben Stelle erneut passiert."},
    "chunk_streaming_summary": {"it": "Gli scatti arrivano mentre Minecraft carica o genera chunk: disco e un core CPU si accendono soprattutto in quei momenti. La cadenza irregolare è l'effetto visibile, non la prima causa da correggere.", "en": "The stutters happen while Minecraft loads or generates chunks: disk and one CPU core become active mainly at those moments. Irregular pacing is the visible effect, not the first cause to fix.", "es": "Los tirones ocurren mientras Minecraft carga o genera chunks: el disco y un núcleo de CPU se activan sobre todo en esos momentos. La cadencia irregular es el efecto visible, no la primera causa que corregir.", "fr": "Les saccades surviennent pendant que Minecraft charge ou génère des chunks : le disque et un cœur CPU s'activent surtout à ces moments. La cadence irrégulière est l'effet visible, pas la première cause à corriger.", "de": "Die Ruckler treten auf, während Minecraft Chunks lädt oder erzeugt: Festplatte und ein CPU-Kern werden vor allem dann aktiv. Unregelmäßiges Pacing ist die sichtbare Wirkung, nicht die erste zu behebende Ursache."},
    "chunk_streaming_caution": {"it": "Prova una sola modifica manuale: abbassa di uno step la distanza di rendering oppure quella di simulazione, poi ripeti lo stesso percorso. In alternativa ripeti sopra chunk già caricati per conferma.", "en": "Try one manual change only: lower render distance or simulation distance by one step, then repeat the same route. Alternatively, repeat over already loaded chunks to confirm.", "es": "Prueba un solo cambio manual: reduce un paso la distancia de renderizado o la de simulación y repite la misma ruta. Como alternativa, repite sobre chunks ya cargados para confirmarlo.", "fr": "Essayez un seul changement manuel : réduisez d'un cran la distance d'affichage ou de simulation, puis répétez le même parcours. Sinon, répétez sur des chunks déjà chargés pour confirmer.", "de": "Testen Sie nur eine manuelle Änderung: Senken Sie Render- oder Simulationsdistanz um eine Stufe und wiederholen Sie dieselbe Strecke. Alternativ wiederholen Sie über bereits geladenen Chunks zur Bestätigung."},
    "streaming_summary": {"it": "Gli scatti coincidono con segnali di caricamento: disco e/o CPU si accendono soprattutto nei picchi. La cadenza irregolare è l'effetto visibile, non necessariamente la causa primaria.", "en": "The stutters coincide with loading signals: disk and/or CPU become active mainly during spikes. Irregular pacing is the visible effect, not necessarily the primary cause.", "es": "Los tirones coinciden con señales de carga: el disco y/o la CPU se activan sobre todo durante los picos. La cadencia irregular es el efecto visible, no necesariamente la causa principal.", "fr": "Les saccades coïncident avec des signaux de chargement : le disque et/ou le CPU s'activent surtout pendant les pics. La cadence irrégulière est l'effet visible, pas forcément la cause principale.", "de": "Die Ruckler fallen mit Ladesignalen zusammen: Festplatte und/oder CPU werden vor allem bei Spitzen aktiv. Unregelmäßiges Pacing ist die sichtbare Wirkung, nicht unbedingt die Hauptursache."},
    "streaming_caution": {"it": "Riduci una sola impostazione di streaming/texture alla volta, oppure ripeti la stessa area già caricata, poi misura di nuovo.", "en": "Reduce one streaming/texture setting at a time, or repeat the same already loaded area, then measure again.", "es": "Reduce un solo ajuste de streaming/texturas cada vez, o repite la misma zona ya cargada, y vuelve a medir.", "fr": "Réduisez un seul réglage de streaming/textures à la fois, ou répétez la même zone déjà chargée, puis mesurez à nouveau.", "de": "Senken Sie jeweils nur eine Streaming-/Textur-Einstellung oder wiederholen Sie dasselbe bereits geladene Gebiet und messen Sie erneut."},
    "cpu_bound_summary": {"it": "Durante gli scatti la CPU, spesso un solo thread, risulta il collo più evidente. È un indizio correlato, non una prova.", "en": "During the stutters the CPU, often a single thread, looks like the main bottleneck. It is a correlated clue, not proof.", "es": "Durante los tirones la CPU, a menudo un solo hilo, parece el cuello principal. Es un indicio correlacionado, no una prueba.", "fr": "Pendant les saccades, le CPU, souvent un seul thread, semble le principal goulot. C'est un indice corrélé, pas une preuve.", "de": "Während der Ruckler wirkt die CPU, oft ein einzelner Thread, als Hauptengpass. Es ist ein korrelierter Hinweis, kein Beweis."},
    "cpu_bound_caution": {"it": "Abbassa una sola impostazione che pesa sulla CPU, poi ripeti la stessa scena.", "en": "Lower one CPU-heavy setting only, then repeat the same scene.", "es": "Reduce un solo ajuste pesado para la CPU y repite la misma escena.", "fr": "Réduisez un seul réglage lourd pour le CPU, puis répétez la même scène.", "de": "Senken Sie nur eine CPU-lastige Einstellung und wiederholen Sie dieselbe Szene."},
    "gpu_bound_summary": {"it": "Durante gli scatti la GPU risulta quasi al massimo: le impostazioni possono chiedere più di quanto riesca a consegnare con cadenza regolare.", "en": "During the stutters the GPU is almost maxed out: settings may ask more than it can deliver at a steady pace.", "es": "Durante los tirones la GPU está casi al máximo: los ajustes pueden pedir más de lo que puede entregar con cadencia regular.", "fr": "Pendant les saccades, le GPU est presque au maximum : les réglages peuvent demander plus qu'il ne peut fournir régulièrement.", "de": "Während der Ruckler ist die GPU fast am Maximum: Die Einstellungen verlangen evtl. mehr, als sie gleichmäßig liefern kann."},
    "gpu_bound_caution": {"it": "Riduci risoluzione/scala o un solo effetto pesante, poi ripeti la stessa scena.", "en": "Lower resolution/render scale or one heavy effect only, then repeat the same scene.", "es": "Reduce la resolución/escala o un solo efecto pesado y repite la misma escena.", "fr": "Réduisez la résolution/l'échelle ou un seul effet lourd, puis répétez la même scène.", "de": "Senken Sie Auflösung/Renderskalierung oder nur einen schweren Effekt und wiederholen Sie dieselbe Szene."},
    "disk_io_summary": {"it": "Disco e I/O si accendono soprattutto durante gli scatti. Non è ancora chiaro se li genera il gioco o un'attività in background.", "en": "Disk and I/O become active mainly during the stutters. It is not yet clear whether the game or a background activity generates them.", "es": "El disco y la E/S se activan sobre todo durante los tirones. Aún no está claro si los genera el juego o una actividad en segundo plano.", "fr": "Le disque et les E/S s'activent surtout pendant les saccades. On ne sait pas encore si le jeu ou une activité en arrière-plan les génère.", "de": "Festplatte und I/O werden vor allem während der Ruckler aktiv. Unklar ist noch, ob Spiel oder Hintergrundaktivität sie erzeugt."},
    "disk_io_caution": {"it": "Metti in pausa download, sync e scansioni non essenziali, poi ripeti la stessa scena.", "en": "Pause non-essential downloads, syncs and scans, then repeat the same scene.", "es": "Pausa descargas, sincronizaciones y escaneos no esenciales y repite la misma escena.", "fr": "Mettez en pause téléchargements, synchronisations et analyses non essentiels, puis répétez la même scène.", "de": "Pausieren Sie nicht wesentliche Downloads, Syncs und Scans und wiederholen Sie dieselbe Szene."},
    "dpc_isr_summary": {"it": "Eventi di latenza driver (DPC/ISR) coincidono con gli scatti più che nei momenti normali, senza identificare con certezza il driver.", "en": "Driver latency events (DPC/ISR) coincide with the stutters more than in normal moments, without certainly identifying the driver.", "es": "Eventos de latencia de driver (DPC/ISR) coinciden con los tirones más que en momentos normales, sin identificar con certeza el driver.", "fr": "Des événements de latence pilote (DPC/ISR) coïncident avec les saccades plus que dans les moments normaux, sans identifier le pilote avec certitude.", "de": "Treiberlatenz-Ereignisse (DPC/ISR) fallen häufiger mit Rucklern zusammen als in normalen Momenten, ohne den Treiber sicher zu identifizieren."},
    "dpc_isr_caution": {"it": "Aggiorna o ripristina un solo driver alla volta da fonte ufficiale e rimisura.", "en": "Update or roll back one driver at a time from an official source and measure again.", "es": "Actualiza o revierte un solo driver cada vez desde una fuente oficial y vuelve a medir.", "fr": "Mettez à jour ou restaurez un seul pilote à la fois depuis une source officielle et remesurez.", "de": "Aktualisieren oder setzen Sie jeweils einen Treiber aus offizieller Quelle zurück und messen Sie erneut."},
    "audio_glitch_summary": {"it": "Interruzioni o cambi del dispositivo audio coincidono con gli scatti; possono essere causa o effetto di un blocco CPU/driver.", "en": "Audio dropouts or device changes coincide with the stutters; they may be a cause or an effect of a CPU/driver stall.", "es": "Interrupciones o cambios del dispositivo de audio coinciden con los tirones; pueden ser causa o efecto de un bloqueo de CPU/driver.", "fr": "Des coupures ou changements de périphérique audio coïncident avec les saccades ; cause ou effet d'un blocage CPU/pilote.", "de": "Audioaussetzer oder Gerätewechsel fallen mit den Rucklern zusammen; Ursache oder Wirkung eines CPU-/Treiberstillstands."},
    "audio_glitch_caution": {"it": "Prova un'uscita audio diversa e disattiva miglioramenti/audio spaziale, una prova alla volta.", "en": "Try a different audio output and disable enhancements/spatial audio, one test at a time.", "es": "Prueba otra salida de audio y desactiva mejoras/audio espacial, una prueba cada vez.", "fr": "Essayez une autre sortie audio et désactivez améliorations/audio spatial, un test à la fois.", "de": "Testen Sie einen anderen Audioausgang und deaktivieren Sie Verbesserungen/Raumklang, jeweils einen Test."},
    "network_jitter_summary": {"it": "Jitter, ping o perdita pacchetti peggiorano durante gli scatti. Riguarda il gioco online, non i picchi offline.", "en": "Jitter, ping or packet loss worsen during the stutters. This concerns online play, not offline spikes.", "es": "El jitter, el ping o la pérdida de paquetes empeoran durante los tirones. Afecta al juego online, no a picos offline.", "fr": "Jitter, ping ou perte de paquets empirent pendant les saccades. Cela concerne le jeu en ligne, pas les pics hors ligne.", "de": "Jitter, Ping oder Paketverlust verschlechtern sich während der Ruckler. Das betrifft Online-Spiel, nicht Offline-Spitzen."},
    "network_jitter_caution": {"it": "Prova cavo Ethernet o server più vicino e pausa download/upload pesanti.", "en": "Try Ethernet or a closer server and pause heavy downloads/uploads.", "es": "Prueba Ethernet o un servidor más cercano y pausa descargas/subidas pesadas.", "fr": "Essayez Ethernet ou un serveur plus proche et mettez en pause les gros téléchargements/envois.", "de": "Testen Sie Ethernet oder einen näheren Server und pausieren Sie schwere Downloads/Uploads."},
    "display_vrr_summary": {"it": "Refresh, VRR o latenza di display non risultano allineati alla cadenza dei frame durante gli scatti.", "en": "Refresh, VRR or display latency do not look aligned with frame pacing during the stutters.", "es": "El refresco, el VRR o la latencia de pantalla no parecen alineados con la cadencia durante los tirones.", "fr": "Rafraîchissement, VRR ou latence d'affichage ne semblent pas alignés sur la cadence pendant les saccades.", "de": "Bildwiederholrate, VRR oder Display-Latenz wirken während der Ruckler nicht auf die Frame-Kadenz abgestimmt."},
    "display_vrr_caution": {"it": "Verifica refresh, prova VRR attivo/disattivo e un cap appena sotto il refresh, una modifica alla volta.", "en": "Check refresh, try VRR on/off and a cap just below refresh, one change at a time.", "es": "Comprueba el refresco, prueba VRR activado/desactivado y un límite justo bajo el refresco, un cambio cada vez.", "fr": "Vérifiez le rafraîchissement, essayez VRR activé/désactivé et un cap juste sous le rafraîchissement, un changement à la fois.", "de": "Prüfen Sie die Bildrate, testen Sie VRR an/aus und ein Cap knapp darunter, jeweils eine Änderung."},
    "partial_translation_note": {"it": "Alcuni dettagli diagnostici possono restare in italiano finché non vengono tradotti.", "en": "Some diagnostic details may remain in Italian until translated.", "es": "Algunos detalles de diagnóstico pueden permanecer en italiano hasta traducirse.", "fr": "Certains détails de diagnostic peuvent rester en italien jusqu'à leur traduction.", "de": "Einige Diagnosedetails können bis zur Übersetzung auf Italienisch bleiben."},
}

_DIAGNOSIS_TITLE_TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "Stabilizzazione iniziale": {"en": "Initial stabilization", "es": "Estabilización inicial", "fr": "Stabilisation initiale", "de": "Anfängliche Stabilisierung"},
    "Disco gioco pieno + I/O": {"en": "Game disk full + I/O", "es": "Disco del juego lleno + E/S", "fr": "Disque du jeu plein + E/S", "de": "Spieldatenträger voll + I/O"},
    "Nessuna causa chiara": {"en": "No clear cause", "es": "Sin causa clara", "fr": "Aucune cause claire", "de": "Keine klare Ursache"},
    "Causa non chiara": {"en": "Unclear cause", "es": "Causa no clara", "fr": "Cause incertaine", "de": "Unklare Ursache"},
    "Nessuna sessione": {"en": "No session", "es": "Sin sesión", "fr": "Aucune session", "de": "Keine Sitzung"},
    "Confronto demo": {"en": "Demo comparison", "es": "Comparación demo", "fr": "Comparaison démo", "de": "Demo-Vergleich"},
    "Confronto non conclusivo": {"en": "Inconclusive comparison", "es": "Comparación no concluyente", "fr": "Comparaison non concluante", "de": "Vergleich nicht eindeutig"},
    "Miglioramento rilevato": {"en": "Improvement detected", "es": "Mejora detectada", "fr": "Amélioration détectée", "de": "Verbesserung erkannt"},
    "Regressione rilevata": {"en": "Regression detected", "es": "Regresión detectada", "fr": "Régression détectée", "de": "Verschlechterung erkannt"},
    "Nessuna differenza chiara": {"en": "No clear difference", "es": "Sin diferencia clara", "fr": "Aucune différence claire", "de": "Kein klarer Unterschied"},
    "Singolo blocco isolato": {"en": "Single isolated freeze", "es": "Un solo bloqueo aislado", "fr": "Blocage isolé unique", "de": "Einzelner isolierter Freeze"},
    "Blocco isolato": {"en": "Isolated freeze", "es": "Bloqueo aislado", "fr": "Blocage isolé", "de": "Isolierter Freeze"},
    "Freeze isolato": {"en": "Isolated freeze", "es": "Bloqueo aislado", "fr": "Blocage isolé", "de": "Isolierter Freeze"},
    "Caricamento chunk/streaming": {"en": "Chunk loading/streaming", "es": "Carga de chunks/streaming", "fr": "Chargement de chunks/streaming", "de": "Chunk-Laden/Streaming"},
    "Caricamento aree/streaming": {"en": "Area loading/streaming", "es": "Carga de zonas/streaming", "fr": "Chargement de zones/streaming", "de": "Gebietsladen/Streaming"},
    "Caricamento asset/aree (streaming)": {"en": "Asset/area loading (streaming)", "es": "Carga de assets/zonas (streaming)", "fr": "Chargement d'assets/zones (streaming)", "de": "Asset-/Gebietsladen (Streaming)"},
    "CPU / singolo thread": {"en": "CPU / single thread", "es": "CPU / un solo hilo", "fr": "CPU / un seul thread", "de": "CPU / einzelner Thread"},
    "GPU satura": {"en": "GPU saturated", "es": "GPU saturada", "fr": "GPU saturé", "de": "GPU gesättigt"},
    "GPU/VRAM sotto pressione": {"en": "GPU/VRAM under pressure", "es": "GPU/VRAM bajo presión", "fr": "GPU/VRAM sous pression", "de": "GPU/VRAM unter Druck"},
    "Disco / I/O saturo": {"en": "Disk / I/O saturated", "es": "Disco / E/S saturado", "fr": "Disque / E/S saturé", "de": "Festplatte / I/O gesättigt"},
    "Latenza driver (DPC/ISR)": {"en": "Driver latency (DPC/ISR)", "es": "Latencia de driver (DPC/ISR)", "fr": "Latence pilote (DPC/ISR)", "de": "Treiberlatenz (DPC/ISR)"},
    "Audio / dispositivo": {"en": "Audio / device", "es": "Audio / dispositivo", "fr": "Audio / périphérique", "de": "Audio / Gerät"},
    "Rete: jitter/perdita": {"en": "Network: jitter/loss", "es": "Red: jitter/pérdida", "fr": "Réseau : jitter/perte", "de": "Netzwerk: Jitter/Verlust"},
    "Display / VRR / refresh": {"en": "Display / VRR / refresh", "es": "Pantalla / VRR / refresco", "fr": "Affichage / VRR / rafraîchissement", "de": "Display / VRR / Bildrate"},
    "Frame pacing instabile": {"en": "Unstable frame pacing", "es": "Cadencia de frames inestable", "fr": "Cadence d'images instable", "de": "Instabile Frame-Kadenz"},
}


def available_ui_languages() -> List[Tuple[str, str]]:
    """Restituisce [(codice, nome nativo)] da core.i18n o fallback."""
    raw = getattr(_i18n_mod, "AVAILABLE_LANGUAGES", None) if _i18n_mod else None
    result: List[Tuple[str, str]] = []
    try:
        if isinstance(raw, dict):
            iterable = raw.items()
        else:
            iterable = raw or []
        for item in iterable:
            if isinstance(item, dict):
                code = str(item.get("code") or "").strip().lower()
                name = str(item.get("native_name") or item.get("name") or LANGUAGE_NAMES.get(code, code))
            elif isinstance(item, (list, tuple)) and item:
                code = str(item[0]).strip().lower()
                name = str(item[1]) if len(item) > 1 else LANGUAGE_NAMES.get(code, code)
            else:
                code = str(item).strip().lower()
                name = LANGUAGE_NAMES.get(code, code)
            if code in LANGUAGE_NAMES and code not in {c for c, _ in result}:
                result.append((code, name))
    except Exception:
        result = []
    return result or [(code, LANGUAGE_NAMES[code]) for code in ("it", "en", "es", "fr", "de")]


def normalize_ui_language(value: Any) -> str:
    func = _module_callable(_i18n_mod, "normalize_language")
    if func is not None:
        try:
            code = str(func(value)).strip().lower()
            if code in LANGUAGE_NAMES:
                return code
        except Exception:
            pass
    text = str(value or "").strip().lower().replace("_", "-")
    aliases = {name.lower(): code for code, name in LANGUAGE_NAMES.items()}
    aliases.update({"italian": "it", "spanish": "es", "french": "fr", "german": "de"})
    if text in aliases:
        return aliases[text]
    primary = text.split("-", 1)[0]
    return primary if primary in LANGUAGE_NAMES else "it"


def translate_ui(key: str, language: Optional[str] = None, **fmt: Any) -> str:
    code = normalize_ui_language(language or "it")
    func = _module_callable(_i18n_mod, "translate")
    if func is not None:
        try:
            text = func(key, code, **fmt)
            if isinstance(text, str) and text and text != key:
                return text
        except Exception:
            pass
    extra = _EXTRA_TRANSLATIONS.get(key, {})
    text = extra.get(code) or _FALLBACK_TRANSLATIONS.get(code, {}).get(key)
    if text is None:
        text = extra.get("it") or _FALLBACK_TRANSLATIONS["it"].get(key, key)
    if fmt:
        try:
            return text.format(**fmt)
        except Exception:
            return text
    return text


def load_ui_language() -> str:
    func = _module_callable(_i18n_mod, "load_language")
    if func is not None:
        try:
            return normalize_ui_language(func())
        except Exception:
            pass
    return "it"


def save_ui_language(code: str) -> str:
    normalized = normalize_ui_language(code)
    func = _module_callable(_i18n_mod, "save_language")
    if func is not None:
        return normalize_ui_language(func(normalized))
    return normalized


def translate_diagnosis_title(title: Any, language: Optional[str] = None) -> str:
    """Traduce solo titoli comuni noti; gli altri restano invariati."""
    text = str(title or "")
    code = normalize_ui_language(language or "it")
    prefix = ""
    body = text
    if body.lower().startswith("demo:"):
        prefix, body = "Demo: ", body.split(":", 1)[1].strip()
    # Riconosci anche una traduzione precedente per rendere idempotente il cambio.
    canonical = body
    for italian, variants in _DIAGNOSIS_TITLE_TRANSLATIONS.items():
        if body == italian or body in variants.values():
            canonical = italian
            break
    translated = canonical if code == "it" else _DIAGNOSIS_TITLE_TRANSLATIONS.get(canonical, {}).get(code, canonical)
    return prefix + translated


def _call_supported(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Chiama func passando solo i kwargs dichiarati (o tutti se accetta **kwargs)."""
    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return func(*args, **kwargs)
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return func(*args, **kwargs)
    return func(*args, **{k: v for k, v in kwargs.items() if k in params})


def _module_callable(module: Optional[Any], *names: str) -> Optional[Callable[..., Any]]:
    if module is None:
        return None
    for name in names:
        candidate = getattr(module, name, None)
        if callable(candidate):
            return candidate
    return None


def _finite_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if isinstance(value, bool):
            return default
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


# Fallback locale usato solo se core.running_games manca o non riconosce un
# eseguibile inequivocabile. Java generico non basta: serve l'indizio Minecraft
# nella cmdline, che resta interna e non viene mostrata né esportata.
KNOWN_RUNNING_GAME_PROCESSES = {
    "robloxplayerbeta.exe": "Roblox",
    "robloxplayer.exe": "Roblox",
    "minecraft.windows.exe": "Minecraft",
    "minecraft.exe": "Minecraft",
    "fortniteclient-win64-shipping.exe": "Fortnite",
    "cs2.exe": "Counter-Strike 2",
    "valorant-win64-shipping.exe": "VALORANT",
    "gta5.exe": "Grand Theft Auto V",
    "rdr2.exe": "Red Dead Redemption 2",
    "cyberpunk2077.exe": "Cyberpunk 2077",
    "eldenring.exe": "ELDEN RING",
    "witcher3.exe": "The Witcher 3",
    "bg3.exe": "Baldur's Gate 3",
    "bg3_dx11.exe": "Baldur's Gate 3",
    "apex_legends.exe": "Apex Legends",
    "rocketleague.exe": "Rocket League",
    "deadbydaylight-win64-shipping.exe": "Dead by Daylight",
    "destiny2.exe": "Destiny 2",
    "warframe.x64.exe": "Warframe",
    "pathofexile.exe": "Path of Exile",
    "pathofexile2.exe": "Path of Exile 2",
    "dota2.exe": "Dota 2",
    "league of legends.exe": "League of Legends",
    "overwatch.exe": "Overwatch 2",
    "cod.exe": "Call of Duty",
    "modernwarfare.exe": "Call of Duty",
    "blackops6.exe": "Call of Duty: Black Ops 6",
    "helldivers2.exe": "HELLDIVERS 2",
    "starfield.exe": "Starfield",
    "fallout4.exe": "Fallout 4",
    "skyrimse.exe": "Skyrim Special Edition",
    "hogwartslegacy.exe": "Hogwarts Legacy",
    "b1-win64-shipping.exe": "Black Myth: Wukong",
    "ffxiv_dx11.exe": "FINAL FANTASY XIV",
    "wow.exe": "World of Warcraft",
    "tslgame.exe": "PUBG: BATTLEGROUNDS",
    "r5apex.exe": "Apex Legends",
    "rainbowsix.exe": "Rainbow Six Siege",
    "rainbowsix_vulkan.exe": "Rainbow Six Siege",
}


def _process_cmdline_text(process: Dict[str, Any]) -> str:
    raw = process.get("cmdline") or process.get("_cmdline") or ""
    if isinstance(raw, (list, tuple)):
        return " ".join(str(part) for part in raw).lower()
    return str(raw).lower()


def _minecraft_java_icon_path() -> str:
    """Icona Minecraft dal launcher ufficiale; javaw.exe mostrerebbe Java."""
    candidates = []
    for env_name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env_name, "").strip()
        if base:
            candidates.extend([
                Path(base) / "Minecraft Launcher" / "MinecraftLauncher.exe",
                Path(base) / "Programs" / "Minecraft Launcher" / "MinecraftLauncher.exe",
                Path(base) / "Microsoft" / "WindowsApps" / "Microsoft.4297127D64EC6_8wekyb3d8bbwe" / "MinecraftLauncher.exe",
            ])
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return ""

def normalize_running_game(
    item: Dict[str, Any],
    process_by_pid: Optional[Dict[int, Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Normalizza l'API running_games senza fidarsi ciecamente dei tipi."""
    if not isinstance(item, dict):
        return None
    pid_raw = item.get("pid")
    try:
        pid = int(pid_raw) if pid_raw is not None and not isinstance(pid_raw, bool) else None
    except (TypeError, ValueError):
        pid = None
    process = (process_by_pid or {}).get(pid or -1, {})
    process_name = str(
        item.get("process_name") or item.get("exe_name") or item.get("process")
        or process.get("name") or ""
    ).strip()
    if not process_name:
        return None
    exe_path = str(item.get("exe_path") or process.get("exe_path") or process.get("exe") or "")
    icon_path = str(item.get("icon_path") or exe_path or "")
    display_hint = str(item.get("name") or item.get("title") or "").lower()
    if process_name.lower() in {"javaw.exe", "java.exe"} and (
        str(item.get("source") or "") == "minecraft_java" or "minecraft" in display_hint
    ):
        # L'icona di javaw.exe e' quella Java: usa il launcher Minecraft se
        # presente, altrimenti monogramma M, piu' riconoscibile.
        icon_path = _minecraft_java_icon_path()
    memory_mb = _finite_float(item.get("memory_mb", process.get("memory_mb")), None)
    confidence = _finite_float(item.get("confidence"), None)
    name = str(item.get("name") or item.get("title") or Path(process_name).stem).strip()
    return {
        "name": name or Path(process_name).stem,
        "process_name": process_name,
        "pid": pid,
        "exe_path": exe_path,
        "icon_path": icon_path,
        "source": str(item.get("source") or "processo"),
        "confidence": confidence,
        "reason": str(item.get("reason") or ""),
        "memory_mb": memory_mb,
    }


def fallback_detect_running_games(
    processes: Iterable[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Riconosce solo giochi noti aperti; non promuove launcher/helper generici."""
    games: List[Dict[str, Any]] = []
    for process in processes or []:
        if not isinstance(process, dict):
            continue
        process_name = str(process.get("name") or process.get("process_name") or "").strip()
        key = process_name.lower()
        display = KNOWN_RUNNING_GAME_PROCESSES.get(key)
        reason = "Processo di gioco noto"
        if display is None and key in {"javaw.exe", "java.exe"}:
            cmdline = _process_cmdline_text(process)
            if "minecraft" in cmdline or "net.minecraft" in cmdline:
                display = "Minecraft Java"
                reason = "Minecraft rilevato dal processo Java"
        if display is None:
            continue
        normalized = normalize_running_game({
            "name": display,
            "process_name": process_name,
            "pid": process.get("pid"),
            "exe_path": process.get("exe_path") or process.get("exe") or "",
            "icon_path": process.get("icon_path") or process.get("exe_path") or process.get("exe") or "",
            "source": "fallback",
            "confidence": 0.95,
            "reason": reason,
            "memory_mb": process.get("memory_mb"),
        })
        if normalized:
            games.append(normalized)
    games.sort(key=lambda g: (-(g.get("memory_mb") or 0), g["name"].lower(), g.get("pid") or 0))
    return games


def detect_running_games_with_fallback(
    processes: List[Dict[str, Any]],
    detector: Optional[Callable[..., Any]] = None,
) -> List[Dict[str, Any]]:
    """Usa core.running_games se presente; integra solo match noti inequivocabili."""
    process_by_pid: Dict[int, Dict[str, Any]] = {}
    for process in processes or []:
        try:
            if process.get("pid") is not None:
                process_by_pid[int(process["pid"])] = process
        except Exception:
            continue
    detected: List[Dict[str, Any]] = []
    if detector is None:
        module = _running_games_mod
        if module is None:
            # Un secondo tentativo permette di usare il modulo aggiunto in una
            # build aggiornata senza rendere obbligatoria la sua presenza.
            module, _error = _optional_import("core.running_games")
        detector = _module_callable(module, "detect_running_games")
    if detector is not None:
        try:
            result = detector(processes)
            if isinstance(result, dict):
                result = result.get("games") or result.get("items") or []
            if isinstance(result, list):
                for item in result:
                    normalized = normalize_running_game(item, process_by_pid)
                    if normalized:
                        detected.append(normalized)
        except Exception:
            detected = []
    # Se il detector è assente/rotto, o perde Roblox/Minecraft, il fallback
    # exact-match evita il falso "zero giochi" senza inventare altri processi.
    seen = {(g.get("pid"), g["process_name"].lower()) for g in detected}
    for game in fallback_detect_running_games(processes):
        key = (game.get("pid"), game["process_name"].lower())
        if key not in seen:
            detected.append(game)
            seen.add(key)
    detected.sort(key=lambda g: (
        -(g.get("confidence") or 0), -(g.get("memory_mb") or 0),
        g["name"].lower(), g.get("pid") or 0,
    ))
    return detected


def _valid_icon_png(value: Any) -> Optional[bytes]:
    """Accetta solo PNG piccoli e plausibili restituiti dal modulo icone."""
    if not isinstance(value, (bytes, bytearray)):
        return None
    data = bytes(value)
    if len(data) < 24 or len(data) > 512 * 1024:
        return None
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    return data


def fetch_process_icon_png(path: str, size: int = 24) -> Optional[bytes]:
    """Wrapper worker-safe per core.process_icons; nessuna PhotoImage qui."""
    if not path:
        return None
    module = _process_icons_mod
    if module is None:
        module, _error = _optional_import("core.process_icons")
    getter = _module_callable(module, "get_process_icon_png")
    if getter is None:
        return None
    try:
        return _valid_icon_png(getter(path, size))
    except Exception:
        return None


def _redact_text(value: Any, max_len: int = 4000) -> str:
    """Rimuove home, utente, hostname e percorsi assoluti da testi esportabili."""
    text = str(value or "")
    replacements: List[Tuple[str, str]] = []
    try:
        replacements.append((str(Path.home()), "<HOME>"))
    except Exception:
        pass
    for env_name, token in (
        ("USERNAME", "<UTENTE>"),
        ("USER", "<UTENTE>"),
        ("COMPUTERNAME", "<PC>"),
        ("HOSTNAME", "<PC>"),
    ):
        raw = os.environ.get(env_name, "").strip()
        if len(raw) >= 2:
            replacements.append((raw, token))
    for raw, token in sorted(replacements, key=lambda item: len(item[0]), reverse=True):
        text = re.sub(re.escape(raw), token, text, flags=re.IGNORECASE)
    # Percorsi Windows e POSIX: conserva solo un segnaposto, non nomi di cartelle.
    text = re.sub(r"(?i)\b[A-Z]:\\(?:[^\\\s\"'<>|]+\\?)+", "<PERCORSO>", text)
    text = re.sub(r"(?<![\w])/(?:home|Users|tmp|var|opt)/[^\s\"'<>]+", "<PERCORSO>", text)
    text = re.sub(r"(?i)(password|token|secret|api[_-]?key)\s*[:=]\s*[^\s,;]+", r"\1=<RIMOSSO>", text)
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(password|passwd|token|secret|api[_-]?key|credential|argv|cwd|locals|username|hostname|home|path|dir|exe_path|install)"
)


def _redact_object(value: Any, *, depth: int = 0, max_items: int = 80) -> Any:
    """Copia JSON-safe e limitata, senza percorsi, argv, locals o segreti."""
    if depth > 5:
        return "<troncato>"
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Path):
        return "<PERCORSO>"
    if isinstance(value, str):
        return _redact_text(value, 1000)
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key, item in list(value.items())[:max_items]:
            key_text = str(key)
            if _SENSITIVE_KEY_RE.search(key_text):
                # Il nome processo è utile e non è un percorso; il resto resta fuori.
                if key_text.lower() in {"process_name", "exe_name", "application"}:
                    out[key_text] = _redact_text(item, 160)
                else:
                    out[key_text] = "<RIMOSSO>"
            else:
                out[key_text] = _redact_object(item, depth=depth + 1, max_items=max_items)
        if len(value) > max_items:
            out["_truncated_keys"] = len(value) - max_items
        return out
    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        out_list = [_redact_object(item, depth=depth + 1, max_items=max_items) for item in seq[:max_items]]
        if len(seq) > max_items:
            out_list.append({"_truncated_items": len(seq) - max_items})
        return out_list
    return _redact_text(value, 500)


def _is_simulated_session(session: Optional[Dict[str, Any]]) -> bool:
    if not session:
        return False
    mode = str(session.get("mode") or session.get("capture_mode") or "").lower()
    source = str(session.get("source") or session.get("data_source") or "").lower()
    return bool(
        session.get("simulated")
        or session.get("is_simulated")
        or mode in {"simulated", "simulation", "demo"}
        or "simulat" in source
        or "demo" in source
    )


def capture_quality_warnings(duration_sec: float, summary: Optional[Dict[str, Any]] = None) -> List[str]:
    """Avvisi onesti su durata e numerosità, soprattutto per lo 0,1% low."""
    warnings: List[str] = []
    if duration_sec < 10:
        warnings.append("Cattura molto breve: utile solo come controllo rapido, non per un verdetto A/B.")
    elif duration_sec < RECOMMENDED_DURATION_SEC:
        warnings.append("Cattura breve: per confronti più stabili usa almeno 30 s nella stessa scena.")
    if summary:
        frames = _finite_float(
            summary.get("valid_frames", summary.get("frame_count", summary.get("frames"))), None
        )
        if frames is not None:
            if frames < 100:
                warnings.append("Meno di 100 frame validi: anche l'1% low è instabile.")
            elif frames < 1000:
                warnings.append("Meno di 1.000 frame validi: lo 0,1% low è dominato da pochi frame.")
        adequacy = summary.get("sample_adequacy") or summary.get("confidence") or summary.get("quality")
        if isinstance(adequacy, dict):
            for key in ("warnings", "notes"):
                raw = adequacy.get(key)
                if isinstance(raw, list):
                    warnings.extend(str(item) for item in raw[:3])
    return warnings


def downsample_series(series: Iterable[Dict[str, Any]], max_points: int = 900) -> List[Dict[str, Any]]:
    """Riduce i punti del grafico conservando il picco di ogni bucket."""
    points = [dict(p) for p in (series or []) if isinstance(p, dict)]
    if max_points <= 0 or len(points) <= max_points:
        return points
    bucket_size = math.ceil(len(points) / max_points)
    reduced: List[Dict[str, Any]] = []
    for start in range(0, len(points), bucket_size):
        bucket = points[start : start + bucket_size]
        peak = max(bucket, key=lambda p: _finite_float(p.get("ft_ms"), 0.0) or 0.0)
        reduced.append(dict(peak))
    return reduced


def validate_process_name(raw: str) -> Tuple[Optional[str], Optional[str]]:
    """Accetta un nome eseguibile, non percorsi, wildcard o argomenti."""
    name = str(raw or "").strip().strip('"')
    if not name:
        return None, None
    if any(ch in name for ch in ('\\', '/', '*', '?', ':', '<', '>', '|', '"')) or ".." in name:
        return None, "Inserisci solo il nome del processo, per esempio Cyberpunk2077.exe, senza percorso."
    if os.name == "nt" and not name.lower().endswith(".exe"):
        return None, "Il nome processo Windows deve terminare con .exe."
    if len(name) > 128 or any(ord(ch) < 32 for ch in name):
        return None, "Nome processo non valido."
    return name, None


def _transaction_is_real_active(tx: Dict[str, Any]) -> bool:
    status = str(tx.get("status") or "").lower()
    return status in ACTIVE_TX_STATUSES and not bool(tx.get("dry_run")) and status != "simulated"


def _transaction_suspends_process(tx: Dict[str, Any]) -> bool:
    fix_id = str(tx.get("fix_id") or "").lower()
    backup = tx.get("backup_state") or tx.get("backup") or {}
    return "suspend" in fix_id or bool(
        isinstance(backup, dict)
        and (backup.get("suspended_processes") or backup.get("suspended_pids") or backup.get("process_suspended"))
    )


# ---------------------------------------------------------------------------
# Helpers puri (facili da testare anche senza GUI)
# ---------------------------------------------------------------------------
def _apply_windows_dark_caption(hwnd_root: tk.Tk) -> None:
    """Applica barra titolo scura Windows 11 (#16171b) mantenendo Snap e Alt+Tab nativi."""
    if os.name != "nt":
        return
    try:
        hwnd_root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(hwnd_root.winfo_id())
        if not hwnd:
            hwnd = hwnd_root.winfo_id()
        dwmapi = ctypes.windll.dwmapi
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        # DWMWA_CAPTION_COLOR = 35 (formato COLORREF 0x00BBGGRR -> #16171b => 0x001b1716)
        cap_color = ctypes.c_int(0x001B1716)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap_color), ctypes.sizeof(cap_color))
        # DWMWA_TEXT_COLOR = 36 (#e2e0d8 => 0x00d8e0e2)
        txt_color = ctypes.c_int(0x00D8E0E2)
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(txt_color), ctypes.sizeof(txt_color))
    except Exception:
        pass


def shorten_gpu_name(name: str, max_len: int = 22) -> str:
    if not name:
        return "N/D"
    s = name.strip()
    s = re.sub(r"^NVIDIA\s+GeForce\s+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+Laptop\s+GPU$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\(R\)|\(TM\)", "", s)
    s = re.sub(r"\s+Graphics$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"Virtual\s+Display\s+Adapter", "VDA", s, flags=re.IGNORECASE)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if len(s) > max_len:
        return s[: max_len - 1].rstrip() + "…"
    return s


def classify_gpus(gpus: List[Dict[str, Any]]) -> Tuple[str, str, Optional[str]]:
    """Separa GPU dedicata, GPU integrata ed eventuale adattatore virtuale (es. Parsec VDA)."""
    dedicated: List[str] = []
    integrated: List[str] = []
    virtual: List[str] = []
    other: List[str] = []

    for g in gpus:
        raw = str(g.get("name", "")).strip()
        low = raw.lower()
        short = shorten_gpu_name(raw)
        if any(k in low for k in ("parsec", "virtual", "citrix", "iddsample", "spacedesk", "mirage")):
            virtual.append(short)
        elif any(k in low for k in ("nvidia", "rtx", "gtx", "radeon rx")):
            dedicated.append(short)
        elif any(k in low for k in ("intel", "iris", "uhd", "hd graphics", "radeon(tm)")):
            integrated.append(short)
        else:
            other.append(short)

    primary_list = dedicated + other + integrated
    gpu1 = primary_list[0] if len(primary_list) >= 1 else "N/D"
    rem = primary_list[1:]
    gpu2 = rem[0] if len(rem) >= 1 else "—"
    virt = virtual[0] if virtual else None
    return gpu1, gpu2, virt


def format_cpu_short(cpu_info: Dict[str, Any]) -> str:
    proc = str(cpu_info.get("processor") or "").strip()
    phys = cpu_info.get("physical_cores")
    logi = cpu_info.get("logical_cores")
    m = re.search(r"Family\s+\d+.*?Model\s+(\d+)", proc, flags=re.IGNORECASE)
    if "Intel" in proc and phys and logi:
        return f"Intel {phys}C/{logi}T"
    if "AMD" in proc and phys and logi:
        return f"AMD {phys}C/{logi}T"
    if proc and len(proc) <= 22:
        return proc
    if phys and logi:
        return f"{phys} Core / {logi} Thread"
    if m:
        return f"x64 Mod.{m.group(1)}"
    return "x64 CPU"


def format_os_short(os_info: Dict[str, Any]) -> str:
    sys_name = str(os_info.get("system") or "OS")
    rel = str(os_info.get("release") or "")
    ver = str(os_info.get("version") or "")
    if sys_name.lower() == "windows":
        build = ver.split(".")[-1] if "." in ver else ver
        if rel == "11" or (build.isdigit() and int(build) >= 22000):
            return f"WIN 11 {build}" if build else "WIN 11"
        return f"WIN {rel} {build}".strip()
    return f"{sys_name.upper()} {rel}".strip()


def block_bar(pct: float, total_blocks: int = 10) -> str:
    clamped = max(0.0, min(100.0, float(pct)))
    filled = int(round((clamped / 100.0) * total_blocks))
    return "[" + ("■" * filled) + ("□" * (total_blocks - filled)) + "]"


def short_action_button_label(culprit: Dict[str, Any]) -> Tuple[str, bool]:
    """Restituisce (etichetta_compatta, auto_applicable) per la colonna Azione."""
    rf = culprit.get("recommended_fix") or {}
    fix_id = str(rf.get("fix_id") or "")
    auto = bool(rf.get("auto_applicable", False))
    params = rf.get("params") or {}

    if auto:
        if fix_id == "set_high_performance_power_plan":
            return "APPLICA: Prestazioni Elevate", True
        if fix_id == "suspend_noncritical_suspect":
            pname = str(params.get("process_name") or "processo")
            if len(pname) > 14:
                pname = pname[:13] + "…"
            return f"APPLICA: Pausa {pname}", True
        if fix_id == "lower_suspect_process_priority":
            pname = str(params.get("process_name") or "processo")
            if len(pname) > 13:
                pname = pname[:12] + "…"
            return f"APPLICA: Priorita' {pname}", True
        if fix_id == "disable_game_dvr_capture":
            return "APPLICA: Stop Game DVR", True
        if fix_id == "set_gpu_high_perf_for_app":
            return "APPLICA: Forza GPU dedicata", True
        return "APPLICA: Fix reversibile", True

    if is_isolated_freeze_diagnosis(None, culprit):
        return "MANUALE: Ripeti la misura", False
    if fix_id == "manual_repeat_after_warmup":
        return "MANUALE: Ripeti dopo warmup", False
    if fix_id == "manual_streaming_settings_check":
        # Wording chunk solo personalizzazione Minecraft (identificazione,
        # non diagnosi): per ogni altro gioco asset/aree.
        minecraft = bool(
            culprit.get("is_minecraft")
            or str(params.get("game") or "").lower() == "minecraft"
            or "chunk" in str(culprit.get("short_name") or "").lower()
        )
        return ("MANUALE: Streaming/chunk" if minecraft
                else "MANUALE: Streaming asset/aree"), False
    _universal_actions = {
        "manual_cpu_bound_settings_check": "MANUALE: Impostazioni CPU",
        "manual_cpu_load_check": "MANUALE: Carico CPU",
        "manual_gpu_bound_settings_check": "MANUALE: Impostazioni GPU",
        "manual_vram_settings": "MANUALE: Texture/VRAM",
        "manual_disk_io_saturation_check": "MANUALE: Disco/I/O",
        "manual_disk_io_check": "MANUALE: Disco/I/O",
        "manual_dpc_isr_driver_check": "MANUALE: Driver DPC/ISR",
        "manual_audio_device_check": "MANUALE: Audio/dispositivo",
        "manual_network_jitter_check": "MANUALE: Rete/jitter",
        "manual_display_vrr_refresh_check": "MANUALE: Display/VRR",
        "manual_present_mode_check": "MANUALE: Display/VRR",
        "manual_cooling_check": "MANUALE: Raffreddamento",
        "manual_ram_check": "MANUALE: RAM/background",
        "manual_close_background_app": "MANUALE: Chiudi background",
        "manual_background_process_check": "MANUALE: Processo background",
        "manual_overlay_capture_check": "MANUALE: Overlay/cattura",
        "manual_power_plan_check": "MANUALE: Piano energetico",
        "manual_gpu_routing_check": "MANUALE: Assegnazione GPU",
        "manual_shader_cache_check": "MANUALE: Cache shader",
        "manual_repeat_verify_loading": "MANUALE: Ripeti la misura",
    }
    if fix_id in _universal_actions:
        return _universal_actions[fix_id], False
    if fix_id == "manual_free_disk_space":
        return "MANUALE: Libera 40-50 GB", False
    if fix_id == "set_gpu_high_perf_for_app":
        return "MANUALE: Forza GPU dedicata", False
    return "MANUALE: Dettagli azione", False


def is_isolated_freeze_diagnosis(
    diagnosis: Optional[Dict[str, Any]],
    top: Optional[Dict[str, Any]] = None,
) -> bool:
    """Riconosce le chiavi/titoli del core per un singolo freeze isolato."""
    diag = diagnosis if isinstance(diagnosis, dict) else {}
    plain = diag.get("plain_diagnosis") if isinstance(diag.get("plain_diagnosis"), dict) else {}
    classification = diag.get("classification") if isinstance(diag.get("classification"), dict) else {}
    values = [
        diag.get("id"), diag.get("classification_id"), diag.get("headline"),
        plain.get("id"), plain.get("title"),
        classification.get("id"), classification.get("key"),
        classification.get("label"), classification.get("title"),
    ]
    if isinstance(top, dict):
        values.extend([
            top.get("id"), top.get("key"), top.get("short_name"),
            top.get("title"), top.get("plain_title"),
        ])
        fix = top.get("recommended_fix") if isinstance(top.get("recommended_fix"), dict) else {}
        values.append(fix.get("fix_id"))
    markers = (
        "isolated_freeze", "isolated freeze", "single_freeze", "single freeze",
        "singolo blocco", "blocco isolato", "freeze isolato",
        "un solo blocco", "one isolated freeze",
    )
    for value in values:
        normalized = str(value or "").strip().lower().replace("-", "_")
        if normalized and any(marker in normalized or marker in normalized.replace("_", " ") for marker in markers):
            return True
    return False


def is_traversal_streaming_diagnosis(
    diagnosis: Optional[Dict[str, Any]],
    top: Optional[Dict[str, Any]] = None,
) -> bool:
    """Riconosce diagnosi streaming/chunk senza confonderla col sintomo pacing."""
    diag = diagnosis if isinstance(diagnosis, dict) else {}
    plain = diag.get("plain_diagnosis") if isinstance(diag.get("plain_diagnosis"), dict) else {}
    classification = diag.get("classification") if isinstance(diag.get("classification"), dict) else {}
    values = [
        plain.get("title"), classification.get("primary_type"),
        classification.get("id"), classification.get("key"),
    ]
    if isinstance(top, dict):
        values.extend([top.get("id"), top.get("category"), top.get("short_name")])
        fix = top.get("recommended_fix") if isinstance(top.get("recommended_fix"), dict) else {}
        values.append(fix.get("fix_id"))
    markers = (
        "traversal_streaming", "traversal streaming", "caricamento chunk",
        "caricamento aree", "caricamento asset", "chunk/streaming",
        "aree/streaming", "asset/aree",
        "manual_streaming_settings_check",
    )
    return any(
        marker in str(value or "").strip().lower().replace("-", "_")
        or marker in str(value or "").strip().lower().replace("_", " ")
        for value in values for marker in markers
    )


# Categorie universali detective/classifier -> (titolo IT, chiave summary,
# chiave caution). Identificazione gioco/icona non entra nella diagnosi.
_UNIVERSAL_DIAGNOSIS_TEXT: Dict[str, Tuple[str, str, str]] = {
    "cpu_bound_or_single_thread": ("CPU / singolo thread", "cpu_bound_summary", "cpu_bound_caution"),
    "gpu_bound_or_saturation": ("GPU satura", "gpu_bound_summary", "gpu_bound_caution"),
    "disk_io_saturation": ("Disco / I/O saturo", "disk_io_summary", "disk_io_caution"),
    "dpc_isr_driver_latency": ("Latenza driver (DPC/ISR)", "dpc_isr_summary", "dpc_isr_caution"),
    "audio_glitch_or_device": ("Audio / dispositivo", "audio_glitch_summary", "audio_glitch_caution"),
    "network_jitter_or_packet_loss": ("Rete: jitter/perdita", "network_jitter_summary", "network_jitter_caution"),
    "display_vrr_or_refresh_mismatch": ("Display / VRR / refresh", "display_vrr_summary", "display_vrr_caution"),
}
_UNIVERSAL_ID_ALIASES: Dict[str, str] = {
    "cpu_single_core_correlation": "cpu_bound_or_single_thread",
    "cpu_core_correlation": "cpu_bound_or_single_thread",
    "vram_spillover": "gpu_bound_or_saturation",
    "disk_io_correlated": "disk_io_saturation",
    "suboptimal_present_mode": "display_vrr_or_refresh_mismatch",
}


def universal_diagnosis_key(
    diagnosis: Optional[Dict[str, Any]] = None,
    top: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Categoria universale da culprit/classification, difensivo sulle chiavi."""
    candidates: List[Any] = []
    if isinstance(top, dict):
        candidates.extend([
            top.get("classifier_type"), top.get("universal_category"),
            top.get("id"), top.get("category"),
        ])
        candidates.extend(top.get("classifier_types") or [])
    diag = diagnosis if isinstance(diagnosis, dict) else {}
    classification = diag.get("classification")         if isinstance(diag.get("classification"), dict) else {}
    # La classification primaria vale solo se il top non dichiara altro:
    # altrimenti un culprit diverso erediterebbe label della primaria.
    if not any(str(c or "").strip() for c in candidates):
        candidates.append(classification.get("primary_type"))
    for candidate in candidates:
        key = str(candidate or "").strip().lower()
        if key in _UNIVERSAL_DIAGNOSIS_TEXT:
            return key
        if key in _UNIVERSAL_ID_ALIASES:
            return _UNIVERSAL_ID_ALIASES[key]
        if key.endswith("_disk_low_space_io"):
            return "disk_io_saturation"
    return None


def inspector_diagnosis_text(
    diagnosis: Optional[Dict[str, Any]],
    top: Optional[Dict[str, Any]] = None,
    language: Optional[str] = None,
) -> Tuple[str, str, str]:
    """Testo semplice per inspector: niente gergo tecnico in Analisi."""
    diag = diagnosis if isinstance(diagnosis, dict) else {}
    plain = diag.get("plain_diagnosis") if isinstance(diag.get("plain_diagnosis"), dict) else {}
    title = str(plain.get("title") or "")
    summary = str(plain.get("summary") or "")
    caution = str(plain.get("caution") or "")
    if top:
        if not title:
            title = str(top.get("short_name") or top.get("title") or "Causa non chiara")
        if not summary:
            summary = str(top.get("plain_summary") or "")
        if top.get("plain_recommendation") and (
                not caution
                or top.get("id") in ("session_warmup",)
                or is_isolated_freeze_diagnosis(diag, top)
                or is_traversal_streaming_diagnosis(diag, top)
                or universal_diagnosis_key(diag, top)):
            caution = str(top.get("plain_recommendation"))
    technical = ("baseline", "lift", "campioni", "spike_presence", "heuristic")
    if any(word in summary.lower() for word in technical):
        summary = "È l'indizio più forte nella misura, non una prova assoluta."
    if any(word in caution.lower() for word in technical):
        caution = "Prova una sola correzione reversibile e misura di nuovo nella stessa scena."
    if is_traversal_streaming_diagnosis(diag, top):
        profile = diag.get("game_profile") if isinstance(diag.get("game_profile"), dict) else {}
        # Chunk solo se Minecraft identificato (flag/profilo), mai dal solo
        # wording chunk ereditato: gioco generico = asset/aree.
        minecraft = bool(
            (isinstance(top, dict) and top.get("is_minecraft"))
            or "minecraft" in " ".join(str(value or "") for value in (
                profile.get("name"), profile.get("display_name"),
                diag.get("game_name"), diag.get("target_app"),
            )).lower()
        )
        if not minecraft and "chunk" in (title + " " + summary + " " + caution).lower():
            title, summary, caution = "", "", ""
        if not title or title.lower() in {
            "traversal / streaming", "traversal/streaming", "frame pacing instabile",
        }:
            title = ("Caricamento chunk/streaming" if minecraft
                     else "Caricamento asset/aree (streaming)")
        if normalize_ui_language(language or "it") != "it" or not summary:
            summary = translate_ui(
                "chunk_streaming_summary" if minecraft else "streaming_summary", language
            )
        if normalize_ui_language(language or "it") != "it" or not caution:
            caution = translate_ui(
                "chunk_streaming_caution" if minecraft else "streaming_caution", language
            )
    universal_key = universal_diagnosis_key(diag, top)
    if universal_key and not is_traversal_streaming_diagnosis(diag, top):
        uni_title, summary_key, caution_key = _UNIVERSAL_DIAGNOSIS_TEXT[universal_key]
        # Titolo generico della categoria; in italiano conserva summary/
        # caution specifiche del detective se presenti e senza gergo.
        if not title or title.lower() in {
                "causa non chiara", "nessuna causa chiara", universal_key}:
            title = uni_title
        elif isinstance(top, dict) and top.get("short_name"):
            title = str(top.get("short_name"))
        if normalize_ui_language(language or "it") != "it" or not summary:
            summary = translate_ui(summary_key, language)
        if normalize_ui_language(language or "it") != "it" or not caution:
            caution = translate_ui(caution_key, language)
    if is_isolated_freeze_diagnosis(diag, top):
        # Wording prudente: descrive solo il pattern dichiarato dal core,
        # senza attribuire una causa (chunk, GC, disco...) non dimostrata.
        if not title or title.lower() in {
            "isolated_freeze", "single_freeze", "causa non chiara", "nessuna causa chiara",
            "freeze isolato", "blocco isolato", "singolo blocco",
        }:
            title = "Singolo blocco isolato"
        if not summary:
            summary = translate_ui("isolated_freeze_summary", language)
        if not caution:
            caution = translate_ui("isolated_freeze_caution", language)
    return (
        title or "Nessuna causa chiara",
        summary or "La sessione non basta per accusare una sola causa.",
        caution or "Ripeti la stessa scena prima di modificare qualcosa.",
    )


def dark_dialog_geometry(
    requested_width: int,
    requested_height: int,
    root_width: int,
    root_height: int,
    root_x: int = 0,
    root_y: int = 0,
    screen_width: Optional[int] = None,
    screen_height: Optional[int] = None,
    margin: int = 16,
) -> Tuple[int, int, int, int]:
    """Geometria dialogo sempre dentro finestra principale e schermo."""
    root_width = max(320, int(root_width or 960))
    root_height = max(320, int(root_height or 600))
    screen_width = max(root_width, int(screen_width or root_width))
    screen_height = max(root_height, int(screen_height or root_height))
    margin = max(8, int(margin))
    max_width = max(280, min(root_width, screen_width) - margin * 2)
    max_height = max(260, min(root_height, screen_height) - margin * 2)
    width = max(280, min(int(requested_width or 720), max_width))
    height = max(260, min(int(requested_height or 460), max_height))
    # Centrato sulla finestra principale, poi limitato allo schermo visibile.
    x = int(root_x) + (root_width - width) // 2
    y = int(root_y) + (root_height - height) // 2
    x = max(margin, min(x, max(margin, screen_width - width - margin)))
    y = max(margin, min(y, max(margin, screen_height - height - margin)))
    return width, height, x, y


def static_snapshot_to_initial_rows(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Ipotesi preliminari dallo snapshot: non sono ancora correlate agli spike."""
    rows: List[Dict[str, Any]] = []
    disks = snapshot.get("disks", [])
    sys_disk = next(
        (d for d in disks if str(d.get("mountpoint", "")).upper().startswith("C:") or d.get("mountpoint") == "/"),
        None,
    )
    if sys_disk:
        free_gb = float(sys_disk.get("free_gb", 999.0))
        used_pct = float(sys_disk.get("used_pct", 0.0))
        total_gb = float(sys_disk.get("total_gb", 0.0))
        if free_gb < THRESHOLDS.disk_free_critical_gb or used_pct >= THRESHOLDS.disk_usage_critical_pct:
            rows.append({
                "id": "pre_ssd_saturation",
                "short_name": f"Disco {sys_disk['mountpoint']} quasi pieno ({used_pct:.1f}%)",
                "title": f"Disco di sistema quasi pieno ({free_gb:.2f} GB liberi / {used_pct:.1f}%)",
                "confidence": 45,
                "evidence": [
                    f"{free_gb:.2f} GB liberi su {total_gb:.2f} GB. Da solo non prova che il disco causi stutter.",
                    "Esegui PRIMA e verifica se I/O o attese disco coincidono davvero con i picchi.",
                ],
                "recommended_fix": {
                    "fix_id": "manual_free_disk_space",
                    "params": {"target_free_gb": 50},
                    "title": "Valuta di liberare spazio sul disco di sistema",
                    "why": "Può aiutare cache e file temporanei, ma non è una correzione garantita dello stutter.",
                    "auto_applicable": False,
                },
            })

    power = snapshot.get("power_plan") or {}
    p_guid = str(power.get("guid") or "").lower()
    p_name = str(power.get("name") or "")
    is_high_perf = (
        p_guid in ("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "e9a42b02-d5df-448d-aa00-03f14749eb61")
        or any(k in p_name.lower() for k in ("elevat", "high", "ultimate"))
    )
    if power.get("supported") and p_guid and not is_high_perf:
        rows.append({
            "id": "pre_power_plan",
            "short_name": f"Piano energetico: {p_name or 'Bilanciato'}",
            "title": f"Piano energetico Windows non in Prestazioni Elevate ({p_name or p_guid})",
            "confidence": 30,
            "evidence": [
                f"Piano attivo: '{p_name}'. Su alcuni sistemi può influenzare latenza e consumi; su portatile può anche aumentare calore.",
                "È un test reversibile, da verificare A/B; non è una causa accertata.",
            ],
            "recommended_fix": {
                "fix_id": "set_high_performance_power_plan",
                "params": {},
                "title": "Attiva piano 'Prestazioni elevate'",
                "why": "Prova reversibile da confrontare nella stessa scena; effetto non garantito.",
                "auto_applicable": True,
            },
        })

    gpus = snapshot.get("gpus") or []
    g1, g2, virt = classify_gpus(gpus)
    real_gpu_count = sum(
        1 for gpu in gpus
        if not any(k in str(gpu.get("name", "")).lower() for k in ("parsec", "virtual", "citrix", "iddsample", "spacedesk", "mirage"))
    )
    if real_gpu_count >= 2:
        desc = f"{g1} + {g2}" + (f" + adattatore virtuale {virt}" if virt else "")
        rows.append({
            "id": "pre_hybrid_gpu",
            "short_name": "Configurazione multi-GPU",
            "title": f"Rilevate {real_gpu_count} GPU non virtuali",
            "confidence": 25,
            "evidence": [
                f"{desc}. La presenza di più GPU non prova un instradamento errato.",
                "Verifica quale GPU usa davvero il processo prima di modificare la preferenza.",
            ],
            "recommended_fix": {
                "fix_id": "set_gpu_high_perf_for_app",
                "params": {"exe_path": ""},
                "title": "Forza GPU dedicata per il gioco",
                "why": "Imposta la preferenza GPU per l'eseguibile scelto; modifica reversibile, effetto da verificare.",
                "auto_applicable": False,
            },
        })

    rows.sort(key=lambda r: int(r.get("confidence", 0)), reverse=True)
    return rows


def _sanitized_recent_events(max_events: int = 250, max_bytes: int = 512_000) -> List[Dict[str, Any]]:
    """Ultimi eventi JSONL redatti; mai log grezzi o crash con variabili locali."""
    candidates: List[Path] = []
    for attr in ("jsonl_log_path", "events_path", "event_log_path"):
        raw = getattr(LOG_MANAGER, attr, None)
        if raw:
            candidates.append(Path(raw))
    session_dir = getattr(LOG_MANAGER, "session_dir", None)
    if session_dir:
        candidates.append(Path(session_dir) / "events.jsonl")
    for path in candidates:
        try:
            if not path.is_file() or path.is_symlink():
                continue
            size = path.stat().st_size
            with path.open("rb") as fh:
                if size > max_bytes:
                    fh.seek(size - max_bytes)
                    fh.readline()
                lines = fh.read(max_bytes).decode("utf-8", errors="replace").splitlines()
            events: List[Dict[str, Any]] = []
            for line in lines[-max_events:]:
                try:
                    parsed = json.loads(line)
                except Exception:
                    continue
                if isinstance(parsed, dict):
                    events.append(_redact_object(parsed, max_items=40))
            return events
        except Exception:
            continue
    return []


def _sanitized_crash_summaries(limit: int = 5) -> List[Dict[str, Any]]:
    """Solo tipo/messaggio redatti dei crash recenti; niente locals/argv/percorsi."""
    summaries: List[Dict[str, Any]] = []
    try:
        paths = sorted(
            list(LOGS_DIR.rglob("crash_report_*.json")) + list(LOGS_DIR.rglob("error_snapshot_*.json")),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )[:limit]
    except Exception:
        return summaries
    for path in paths:
        try:
            if path.is_symlink() or path.stat().st_size > 2_000_000:
                continue
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            exc = data.get("exception") if isinstance(data, dict) else {}
            if not isinstance(exc, dict):
                exc = {}
            summaries.append({
                "timestamp_utc": _redact_text(data.get("timestamp_utc"), 80),
                "source": _redact_text(data.get("source"), 120),
                "exception_type": _redact_text(exc.get("type"), 160),
                "exception_message": _redact_text(exc.get("message"), 1000),
            })
        except Exception:
            continue
    return summaries


def create_desktop_debug_bundle(
    fix_engine: ReversibleFixEngine,
    before_session: Optional[Dict[str, Any]],
    after_session: Optional[Dict[str, Any]],
    diagnosis: Optional[Dict[str, Any]],
    ab_report: Optional[Dict[str, Any]],
    dest_path: Optional[Path] = None,
) -> Path:
    """
    Crea un bundle diagnostico redatto.

    Preferisce core.debug_bundle quando disponibile. Il fallback include solo
    allowlist: riepiloghi, eventi/crash redatti e metadati transazione minimi.
    Non include log grezzi, CSV, percorsi utente, argv o variabili locali.
    """
    ensure_directories()
    if dest_path is None:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        dest_path = LOGS_DIR / f"StutterPulse_Debug_{stamp}_{uuid.uuid4().hex[:8]}.zip"
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    transactions: List[Dict[str, Any]] = []
    try:
        for tx in list(fix_engine.list_transactions())[:20]:
            if not isinstance(tx, dict):
                continue
            transactions.append({
                "tx_id": _redact_text(tx.get("tx_id"), 120),
                "fix_id": _redact_text(tx.get("fix_id"), 120),
                "fix_name": _redact_text(tx.get("fix_name"), 200),
                "status": _redact_text(tx.get("status"), 80),
                "dry_run": bool(tx.get("dry_run")),
                "created_at": _redact_text(tx.get("created_at") or tx.get("timestamp"), 80),
            })
    except Exception:
        transactions = []

    def _session_summary(session: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not session:
            return {}
        metrics = session.get("metrics") if isinstance(session.get("metrics"), dict) else {}
        return {
            "simulated": _is_simulated_session(session),
            "mode": _redact_text(session.get("mode") or session.get("capture_mode"), 80),
            "duration_sec": _finite_float(session.get("duration_sec")),
            "process_name": _redact_text(session.get("process_name") or session.get("selected_app"), 160),
            "summary": _redact_object(metrics.get("summary") or {}),
            "frame_pacing": _redact_object(metrics.get("frame_pacing") or {}),
            "spike_pattern": _redact_object(metrics.get("spike_pattern") or {}),
            "quality_warnings": capture_quality_warnings(
                _finite_float(session.get("duration_sec"), 0.0) or 0.0,
                metrics.get("summary") if isinstance(metrics.get("summary"), dict) else None,
            ),
        }

    state_dump = {
        "exported_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds"),
        "app_version": APP_VERSION,
        "privacy": "Bundle redatto: niente log grezzi, percorsi utente, argv, variabili locali o segreti.",
        "platform": _redact_text(platform.platform(), 240),
        "python": platform.python_version(),
        "transactions": transactions,
        "before": _session_summary(before_session),
        "after": _session_summary(after_session),
        "diagnosis": _redact_object({
            "headline": (diagnosis or {}).get("headline"),
            "classification": (diagnosis or {}).get("classification"),
            "anticheat_guard": (diagnosis or {}).get("anticheat_guard"),
            "culprits": [
                {
                    "id": item.get("id"),
                    "title": item.get("title"),
                    "confidence": item.get("confidence"),
                    "evidence": (item.get("evidence") or [])[:4],
                    "counter_evidence": (item.get("counter_evidence") or [])[:4],
                }
                for item in ((diagnosis or {}).get("culprits") or [])[:12]
                if isinstance(item, dict)
            ],
        }),
        "ab_report": _redact_object({
            "verdict": (ab_report or {}).get("verdict"),
            "verdict_text": (ab_report or {}).get("verdict_text"),
            "comparability": (ab_report or {}).get("comparability"),
            "deltas": (ab_report or {}).get("deltas"),
        }),
    }


    external = _module_callable(
        _debug_bundle_mod,
        "create_debug_bundle",
        "build_debug_bundle",
        "export_debug_bundle",
        "create_bundle",
    )
    if external is not None:
        try:
            result = _call_supported(
                external,
                output_dir=dest_path.parent,
                logs_dir=LOGS_DIR,
                session_dir=getattr(LOG_MANAGER, "session_dir", None),
                app_state=state_dump,
                manifest_path=RESOURCE_DIR / "PARTS_MANIFEST.json",
                roots=[BASE_DIR, RESOURCE_DIR, LOGS_DIR, dest_path.parent],
                # Alias per eventuali firme alternative.
                fix_engine=fix_engine,
                before_session=before_session,
                after_session=after_session,
                diagnosis=diagnosis,
                ab_report=ab_report,
                dest_path=dest_path,
                output_path=dest_path,
                path=dest_path,
                redact=True,
                redacted=True,
                include_raw_logs=False,
                app_version=APP_VERSION,
            )
            raw_result_path = result.get("path") if isinstance(result, dict) else result
            result_path = Path(raw_result_path) if raw_result_path else dest_path
            if result_path.is_file():
                if result_path.resolve() != dest_path.resolve():
                    result_path.replace(dest_path)
                return dest_path
        except Exception:
            # Fallback locale redatto: un modulo opzionale non deve bloccare l'export.
            pass

    manifest_info: Dict[str, Any] = {}
    manifest = RESOURCE_DIR / "PARTS_MANIFEST.json"
    try:
        if manifest.is_file() and not manifest.is_symlink() and manifest.stat().st_size <= 1_000_000:
            parsed_manifest = json.loads(manifest.read_text(encoding="utf-8"))
            if isinstance(parsed_manifest, dict):
                manifest_info = {
                    "version": _redact_text(parsed_manifest.get("version"), 80),
                    "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
                }
    except Exception:
        manifest_info = {}

    tmp_path = dest_path.with_name(f".{dest_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "READ_ME_PRIVACY.txt",
                "Bundle diagnostico redatto di StutterPulse 5.1.0.\n"
                "Non contiene log grezzi, CSV, percorsi utente, argv, variabili locali o segreti.\n"
                "Controlla comunque il contenuto prima di condividerlo.\n",
            )
            zf.writestr("app_state_snapshot.json", json.dumps(state_dump, indent=2, ensure_ascii=False))
            zf.writestr(
                "recent_events_redacted.json",
                json.dumps(_sanitized_recent_events(), indent=2, ensure_ascii=False),
            )
            zf.writestr(
                "recent_crashes_redacted.json",
                json.dumps(_sanitized_crash_summaries(), indent=2, ensure_ascii=False),
            )
            if manifest_info:
                zf.writestr("manifest_info.json", json.dumps(manifest_info, indent=2, ensure_ascii=False))
        tmp_path.replace(dest_path)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            pass
    return dest_path


def _nice_max_ms(series: List[Dict[str, Any]], min_ceil: float = 140.0) -> float:
    peak = max((float(p.get("ft_ms", 0.0)) for p in series), default=0.0)
    if peak <= min_ceil * 0.9:
        return min_ceil
    # Arrotonda al multiplo di 20ms o 40ms superiore per tacche pulite
    step = 40.0 if peak > 160.0 else 20.0
    return float(((int(peak * 1.12) // int(step)) + 1) * int(step))


# ---------------------------------------------------------------------------
# Widget flat personalizzato: pulsante nitido senza bevel/arrotondamenti AI
# ---------------------------------------------------------------------------
class FlatButton(tk.Button):
    def __init__(
        self,
        master: tk.Widget,
        text: str,
        command: Any = None,
        bg: str = PALETTE["btn_neutral"],
        fg: str = PALETTE["text"],
        hover_bg: Optional[str] = None,
        border_color: str = PALETTE["border"],
        font: Tuple[Any, ...] = FONT_MONO_SMALL_BOLD,
        padx: int = 12,
        pady: int = 5,
        **kwargs: Any,
    ) -> None:
        self._base_bg = bg
        self._hover_bg = hover_bg or bg
        self._base_fg = fg
        self._border_color = border_color
        super().__init__(
            master,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=self._hover_bg,
            activeforeground=fg,
            disabledforeground="#667085",
            relief="flat",
            bd=0,
            highlightthickness=2,
            highlightbackground=border_color,
            highlightcolor=PALETTE["btn_prima"],
            takefocus=True,
            font=font,
            padx=padx,
            pady=pady,
            cursor="hand2",
            **kwargs,
        )
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)

    def _on_enter(self, _evt: Any) -> None:
        if str(self["state"]) != "disabled":
            self.configure(bg=self._hover_bg)

    def _on_leave(self, _evt: Any) -> None:
        if str(self["state"]) != "disabled":
            self.configure(bg=self._base_bg)

    def _on_focus_in(self, _evt: Any) -> None:
        if str(self["state"]) != "disabled":
            self.configure(bg=self._hover_bg, highlightbackground=PALETTE["btn_prima"])

    def _on_focus_out(self, _evt: Any) -> None:
        self.configure(bg=self._base_bg, highlightbackground=self._border_color)

    def set_palette(self, bg: str, fg: str, hover_bg: str, border_color: Optional[str] = None) -> None:
        self._base_bg = bg
        self._hover_bg = hover_bg
        self._base_fg = fg
        cfg: Dict[str, Any] = {"bg": bg, "fg": fg, "activebackground": hover_bg, "activeforeground": fg}
        if border_color:
            self._border_color = border_color
            cfg["highlightbackground"] = border_color
            cfg["highlightcolor"] = PALETTE["btn_prima"]
        self.configure(**cfg)


# ---------------------------------------------------------------------------
# Widget Oscilloscopio Frametime nativo (Canvas flat ad alto contrasto)
# ---------------------------------------------------------------------------
class FrametimeChart(tk.Frame):
    def __init__(
        self,
        master: tk.Widget,
        title: str,
        line_color: str,
        fill_color: str,
        is_after: bool = False,
    ) -> None:
        super().__init__(master, bg=PALETTE["panel_bg"], padx=16, pady=13, highlightthickness=1, highlightbackground=PALETTE["border"])
        self.title = title
        self.line_color = line_color
        self.fill_color = fill_color
        self.is_after = is_after

        self._series: List[Dict[str, Any]] = []
        self._summary: Dict[str, Any] = {}
        self._ref_summary: Optional[Dict[str, Any]] = None
        self._deltas: Optional[Dict[str, Any]] = None
        self._language = "it"
        self._status_key = "no_data"
        self._status_msg: str = translate_ui("no_data", self._language)
        self._max_scale_override: Optional[float] = None
        self._simulated = False
        self._resize_after_id: Optional[str] = None
        self._last_canvas_size: Tuple[int, int] = (0, 0)

        # Header riga grafico (titolo + badge punteggio)
        hdr = tk.Frame(self, bg=PALETTE["panel_bg"])
        hdr.pack(fill="x", pady=(0, 3))
        self.title_lbl = tk.Label(
            hdr,
            text=title,
            bg=PALETTE["panel_bg"],
            fg=PALETTE["text"],
            font=("Segoe UI", 11, "bold"),
        )
        self.title_lbl.pack(side="left")

        self.badge_lbl = tk.Label(
            hdr,
            text=translate_ui("waiting", self._language),
            bg=PALETTE["badge_idle"],
            fg="#e8ecf3",
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=3,
        )
        self.badge_lbl.pack(side="right")

        # Canvas oscilloscopio
        self.canvas = tk.Canvas(
            self,
            bg=PALETTE["chart_bg"],
            height=72,
            highlightthickness=1,
            highlightbackground=PALETTE["chart_bg"],
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        # Recessed KPI strip sotto il grafico
        self.kpi_frame = tk.Frame(
            self,
            bg=PALETTE["recessed"],
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
        )
        self.kpi_frame.pack(fill="x", pady=(6, 0))
        self.quality_lbl = tk.Label(
            self,
            text="",
            bg=PALETTE["panel_bg"],
            fg=PALETTE["text_muted"],
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
            wraplength=360,
        )
        self.quality_lbl.pack(fill="x", pady=(3, 0))

        self.kpi_title_labels: List[tk.Label] = []
        self.kpi_labels: List[tk.Label] = []
        self.kpi_delta_labels: List[tk.Label] = []
        self.kpi_frame.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="kpi")
        titles = ("FPS medi", "1% low", "Frametime medio", "Scatto massimo")
        for idx, ttl in enumerate(titles):
            cell = tk.Frame(self.kpi_frame, bg=PALETTE["recessed"], padx=9, pady=8)
            cell.grid(row=0, column=idx, sticky="nsew")
            if idx > 0:
                tk.Frame(cell, bg=PALETTE["border"], width=1).place(relx=0, rely=0.08, relheight=0.84, x=-9)
            title_lbl = tk.Label(
                cell, text=ttl.upper(), bg=PALETTE["recessed"],
                fg=PALETTE["text_muted"], font=("Segoe UI", 8, "bold"),
                anchor="w", justify="left", wraplength=110,
            )
            title_lbl.pack(anchor="w", fill="x")
            self.kpi_title_labels.append(title_lbl)
            cell.bind(
                "<Configure>",
                lambda e, lbl=title_lbl: lbl.configure(
                    wraplength=max(58, e.width - 20)),
            )
            val = tk.Label(cell, text="--", bg=PALETTE["recessed"], fg=PALETTE["text"],
                           font=("Consolas", 12, "bold"), anchor="w")
            val.pack(anchor="w", fill="x", pady=(2, 0))
            self.kpi_labels.append(val)

    def set_language(self, language: str) -> None:
        self._language = normalize_ui_language(language)
        title_key = "session_after" if self.is_after else "frametime_analysis"
        self.title = translate_ui(title_key, self._language)
        try:
            self.title_lbl.configure(text=self.title)
            for label, key in zip(
                self.kpi_title_labels,
                ("avg_fps", "low_1", "avg_frametime", "worst_stutter"),
            ):
                # KPI tedeschi lunghi: abbreviazioni nel fallback/core restano
                # leggibili e il wrap esistente evita tagli a 960 px.
                compact = {
                    "de": {"avg_fps": "Ø FPS", "avg_frametime": "Ø FRAMETIME"},
                    "fr": {"avg_fps": "FPS MOY.", "avg_frametime": "FRAMETIME MOY."},
                    "es": {"avg_fps": "FPS MEDIOS", "avg_frametime": "FRAMETIME MEDIO"},
                }.get(self._language, {})
                label.configure(text=compact.get(key, translate_ui(key, self._language).upper()))
        except Exception:
            pass
        if self._status_key:
            self._status_msg = translate_ui(self._status_key, self._language)
        if not self._series:
            try:
                self.badge_lbl.configure(text=translate_ui("waiting", self._language))
            except Exception:
                pass
        self.redraw()

    def _on_canvas_configure(self, event: Any) -> None:
        size = (int(getattr(event, "width", 0)), int(getattr(event, "height", 0)))
        if size == self._last_canvas_size:
            return
        self._last_canvas_size = size
        if self._resize_after_id:
            try:
                self.after_cancel(self._resize_after_id)
            except Exception:
                pass
        self._resize_after_id = self.after(90, self._redraw_after_resize)
        try:
            self.quality_lbl.configure(wraplength=max(220, size[0] - 8))
        except Exception:
            pass

    def _redraw_after_resize(self) -> None:
        self._resize_after_id = None
        if self.winfo_exists():
            self.redraw()

    def set_waiting_message(self, msg: str, simulated: bool = False) -> None:
        self._status_key = ""
        self._status_msg = msg
        self._series = []
        self._simulated = bool(simulated)
        badge = translate_ui("demo_recording" if simulated else "recording", self._language)
        self.badge_lbl.configure(text=badge, bg=PALETTE["btn_prima"])
        self.quality_lbl.configure(
            text=translate_ui("simulated_note", self._language) if simulated else ""
        )
        self.redraw()

    def clear(self, msg: Optional[str] = None) -> None:
        self._series = []
        self._summary = {}
        self._deltas = None
        self._simulated = False
        self._status_key = "no_data" if msg is None else ""
        self._status_msg = translate_ui("no_data", self._language) if msg is None else msg
        self.quality_lbl.configure(text="")
        self.badge_lbl.configure(text=translate_ui("waiting", self._language), bg=PALETTE["badge_idle"])
        for lbl in self.kpi_labels:
            lbl.configure(text="--", fg=PALETTE["text"])
        self.redraw()

    def set_data(
        self,
        series: List[Dict[str, Any]],
        summary: Dict[str, Any],
        deltas: Optional[Dict[str, Any]] = None,
        shared_max_ms: Optional[float] = None,
        simulated: bool = False,
        duration_sec: Optional[float] = None,
    ) -> None:
        self._series = downsample_series(series or [], max_points=900)
        self._summary = summary or {}
        self._simulated = bool(simulated)
        self._deltas = deltas
        self._max_scale_override = shared_max_ms
        self._status_key = "no_valid_frame"
        self._status_msg = translate_ui("no_valid_frame", self._language)

        score = int(_finite_float(summary.get("stutter_score"), 0.0) or 0)
        grade = str(summary.get("grade", "N/A")).replace("STUTTER ", "")
        if score <= 15:
            bg_c = PALETTE["badge_fluido"]
        elif score <= 70:
            bg_c = PALETTE["badge_mod"]
        else:
            bg_c = PALETTE["badge_grave"]
        prefix = "Demo · " if self._simulated else ""
        self.badge_lbl.configure(text=f"{prefix}{translate_ui('stutters', self._language)} {score}/100 · {grade}", bg=bg_c)
        warnings = capture_quality_warnings(duration_sec or 0.0, summary)
        if self._simulated:
            warnings.insert(0, translate_ui("simulated_note", self._language))
        self.quality_lbl.configure(text=" ".join(warnings[:2]))

        avg_fps = summary.get("avg_fps", "--")
        f1 = summary.get("fps_1pct_low", "--")
        avg_ft = summary.get("avg_frametime_ms", "--")
        mx = summary.get("max_frametime_ms", "--")
        if self.is_after and deltas:
            d_avg = (_finite_float(deltas.get("avg_fps_pct"), 0.0) or 0.0)
            d_1 = (_finite_float(deltas.get("fps_1pct_low_pct"), 0.0) or 0.0)
            d_mx = (_finite_float(deltas.get("max_frametime_ms_diff"), 0.0) or 0.0)
            texts = [
                (f"{avg_fps}  {d_avg:+.1f}%", PALETTE["teal"] if d_avg >= 0 else PALETTE["accent"]),
                (f"{f1}  {d_1:+.1f}%", PALETTE["teal"] if d_1 >= 0 else PALETTE["accent"]),
                (f"{avg_ft} ms", PALETTE["text"]),
                (f"{mx} ms  {d_mx:+.1f}", PALETTE["teal"] if d_mx <= 0 else PALETTE["accent"]),
            ]
        else:
            texts = [
                (f"{avg_fps}", PALETTE["text"]),
                (f"{f1}", PALETTE["text"]),
                (f"{avg_ft} ms", PALETTE["text"]),
                (f"{mx} ms", PALETTE["accent"] if (_finite_float(mx, 0.0) or 0.0) >= 50 else PALETTE["text"]),
            ]
        for lbl, (txt, col) in zip(self.kpi_labels, texts):
            lbl.configure(text=txt, fg=col)
        self.redraw()

    def set_shared_scale(self, max_ms: float) -> None:
        self._max_scale_override = max_ms
        self.redraw()

    def redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        w = max(120, c.winfo_width())
        h = max(100, c.winfo_height())

        pad_l, pad_r, pad_t, pad_b = 44, 14, 18, 24
        pw = max(10, w - pad_l - pad_r)
        ph = max(10, h - pad_t - pad_b)

        max_ms = self._max_scale_override or _nice_max_ms(self._series, 60.0)
        if max_ms <= 0:
            max_ms = 140.0

        # Tacche orizzontali (0, 25%, 50%, 75%, 100%)
        for i in range(5):
            frac = i / 4.0
            y = pad_t + ph - frac * ph
            val_ms = int(round(max_ms * frac))
            c.create_line(pad_l, y, pad_l + pw, y, fill=PALETTE["chart_grid"], dash=(2, 3))
            c.create_text(
                pad_l - 6,
                y,
                text=f"{val_ms}ms",
                fill=PALETTE["chart_axis"],
                font=("Consolas", 8),
                anchor="e",
            )

        if self._simulated:
            c.create_text(
                pad_l + pw - 6,
                pad_t + 8,
                text="DEMO — " + translate_ui("simulated_note", self._language).upper(),
                fill=PALETTE["amber"],
                font=FONT_MONO_SMALL_BOLD,
                anchor="e",
            )
        if not self._series:
            c.create_text(
                pad_l + pw / 2,
                pad_t + ph / 2,
                text=self._status_msg,
                fill=PALETTE["text_muted"],
                font=FONT_MONO_SMALL,
            )
            c.create_text(pad_l, h - 8, text="0s", fill=PALETTE["chart_axis"], font=("Consolas", 8), anchor="w")
            return

        times = [(_finite_float(p.get("t"), idx * 0.016) or 0.0) for idx, p in enumerate(self._series)]
        t_min = times[0]
        t_max = max(times[-1], t_min + 0.1)
        t_span = t_max - t_min

        # Tacche asse X
        for i in range(6):
            frac = i / 5.0
            x = pad_l + frac * pw
            t_lbl = frac * t_span
            c.create_line(x, pad_t, x, pad_t + ph, fill=PALETTE["chart_grid"])
            c.create_text(
                x,
                pad_t + ph + 11,
                text=f"{t_lbl:.1f}s" if t_lbl >= 0.05 else "0s",
                fill=PALETTE["chart_axis"],
                font=("Consolas", 8),
                anchor="center" if 0 < i < 5 else ("w" if i == 0 else "e"),
            )

        coords: List[float] = []
        peak_pt: Optional[Tuple[float, float, float]] = None
        for idx, p in enumerate(self._series):
            t_val = times[idx]
            ft = max(0.0, _finite_float(p.get("ft_ms"), 0.0) or 0.0)
            x = pad_l + ((t_val - t_min) / t_span) * pw
            y = pad_t + ph - (min(ft, max_ms) / max_ms) * ph
            coords.extend([x, y])
            if peak_pt is None or ft > peak_pt[2]:
                peak_pt = (x, y, ft)

        if len(coords) >= 4:
            # Riempimento sottile sotto la curva
            poly = [pad_l, pad_t + ph] + coords + [coords[-2], pad_t + ph]
            c.create_polygon(poly, fill=self.fill_color, outline="")
            c.create_line(coords, fill=self.line_color, width=1.8, joinstyle="round")
            # Spike: punti corallo sobri, senza glow.
            for j in range(0, len(coords), 2):
                ft = max(0.0, _finite_float(self._series[j // 2].get("ft_ms"), 0.0) or 0.0)
                if ft >= 33.0:
                    x, y = coords[j], coords[j + 1]
                    c.create_oval(x - 2.5, y - 2.5, x + 2.5, y + 2.5,
                                  fill=PALETTE["accent"], outline=PALETTE["chart_bg"], width=1)

        # Etichetta picco massimo (stile callout squadrato della reference)
        if peak_pt and (peak_pt[2] >= 35.0 or (not self.is_after and peak_pt[2] >= 25.0)):
            px, py, pval = peak_pt
            label_txt = f"{pval:.2f} ms"
            tx = px + 8 if px < (pad_l + pw - 74) else px - 72
            ty = max(pad_t + 8, min(pad_t + ph - 14, py - 2))
            c.create_rectangle(tx - 2, ty - 8, tx + 62, ty + 8, fill=PALETTE["panel_alt"], outline=PALETTE["border_soft"])
            c.create_text(tx + 30, ty, text=label_txt, fill=PALETTE["text"], font=FONT_MONO_SMALL_BOLD)

        if self._simulated:
            c.create_rectangle(pad_l, pad_t, pad_l + pw, pad_t + ph, outline=PALETTE["amber"], width=2)
        # Linea base 0ms
        c.create_line(pad_l, pad_t + ph, pad_l + pw, pad_t + ph, fill=PALETTE["border_soft"])


# ---------------------------------------------------------------------------
# Applicazione Desktop Principale
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Stato moduli: capability oneste per la GUI
# ---------------------------------------------------------------------------
MODULE_STATE_LABELS = {
    "ready": "PRONTO",
    "blocked": "BLOCCATO",
    "unsupported": "NON DISPONIBILE",
    "checking": "CONTROLLO",
}
WORKSPACE_VIEWS = ("analysis", "compare", "fixes", "system", "settings")


def _module_row(key: str, name: str, state: str, detail: str) -> Dict[str, str]:
    if state not in MODULE_STATE_LABELS:
        state = "blocked"
    return {
        "key": key,
        "name": name,
        "state": state,
        "label": MODULE_STATE_LABELS[state],
        "detail": str(detail or "")[:120],
    }


def build_module_status_rows(
    pm_status: Optional[Dict[str, Any]] = None,
    module_probe: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """Traduce capability core in stati onesti per la GUI.

    ``ready`` significa utilizzabile ora; un modulo importabile ma senza
    backend/binario/chiave resta ``unsupported`` o ``blocked``, mai pronto.
    """
    pm = pm_status if isinstance(pm_status, dict) else {}
    probe = module_probe if isinstance(module_probe, dict) else {}
    rows: List[Dict[str, str]] = []

    if pm.get("ready_for_real_capture"):
        rows.append(_module_row("presentmon", "PresentMon", "ready", "Cattura reale disponibile"))
    elif pm.get("executable_found"):
        reasons = pm.get("blocking_reasons") or []
        detail = str(reasons[0]) if reasons else "Trovato, ma cattura non pronta"
        rows.append(_module_row("presentmon", "PresentMon", "blocked", detail))
    elif probe.get("checked"):
        rows.append(_module_row("presentmon", "PresentMon", "unsupported", "Eseguibile non incluso o non trovato"))
    else:
        rows.append(_module_row("presentmon", "PresentMon", "checking", "Verifica in corso"))

    native = probe.get("native_helper") if isinstance(probe.get("native_helper"), dict) else {}
    if native.get("found"):
        rows.append(_module_row("etw", "Helper ETW", "ready", "Binario locale trovato; eventi da provare"))
    elif probe.get("checked"):
        detail = str(native.get("detail") or "Binario helper non incluso")
        rows.append(_module_row("etw", "Helper ETW", "unsupported", detail))
    else:
        rows.append(_module_row("etw", "Helper ETW", "checking", "Verifica in corso"))

    shader = probe.get("shader") if isinstance(probe.get("shader"), dict) else {}
    caps = shader.get("capabilities") if isinstance(shader.get("capabilities"), dict) else {}
    if caps.get("verified") and caps.get("can_create_pipeline") and caps.get("can_write_driver_cache"):
        rows.append(_module_row("shader", "Shader", "ready", "Backend PSO/cache verificato"))
    elif probe.get("checked"):
        limitations = caps.get("limitations") or []
        detail = str(limitations[0]) if limitations else "Inventario disponibile; precompilazione non disponibile"
        rows.append(_module_row("shader", "Shader", "unsupported", detail))
    else:
        rows.append(_module_row("shader", "Shader", "checking", "Verifica in corso"))

    benchmark = probe.get("benchmark") if isinstance(probe.get("benchmark"), dict) else {}
    if benchmark.get("ready"):
        rows.append(_module_row("benchmark", "Benchmark", "ready", "Run ripetute e comparabilità attive"))
    elif probe.get("checked"):
        rows.append(_module_row("benchmark", "Benchmark", "blocked", str(benchmark.get("detail") or "Modulo non disponibile")))
    else:
        rows.append(_module_row("benchmark", "Benchmark", "checking", "Verifica in corso"))

    update = probe.get("update") if isinstance(probe.get("update"), dict) else {}
    if update.get("ready"):
        rows.append(_module_row("update", "Aggiornamenti", "ready", "Verifica firma configurata; rete automatica off"))
    elif probe.get("checked"):
        rows.append(_module_row("update", "Aggiornamenti", "blocked", str(update.get("detail") or "Chiave pubblica mancante")))
    else:
        rows.append(_module_row("update", "Aggiornamenti", "checking", "Verifica in corso"))
    return rows


def overlay_launch_spec(
    base_dir: Path,
    *,
    python_executable: Optional[str] = None,
    frozen: bool = False,
    input_path: Optional[Path] = None,
    demo: bool = True,
) -> Dict[str, Any]:
    """Specifica sicura per overlay opzionale; nessun import del modulo."""
    script = Path(base_dir) / "overlay_app.py"
    overlay_exe = Path(base_dir) / "StutterPulseOverlay.exe"
    try:
        script_present = script.is_file() and not script.is_symlink()
        exe_present = overlay_exe.is_file() and not overlay_exe.is_symlink()
    except OSError:
        script_present = False
        exe_present = False
    if frozen:
        if not exe_present:
            return {
                "present": script_present,
                "state": "blocked" if script_present else "unsupported",
                "detail": "Eseguibile overlay non incluso nella build",
                "command": [],
            }
        command = [str(overlay_exe)]
    else:
        if not script_present and not exe_present:
            return {"present": False, "state": "unsupported", "detail": "Overlay non incluso", "command": []}
        if script_present:
            executable = python_executable or sys.executable
            command = [executable, str(script)]
        else:
            command = [str(overlay_exe)]
    if input_path is not None:
        command.extend(["--input", str(input_path)])
    elif demo:
        command.append("--demo")
    return {
        "present": True,
        "state": "ready",
        "detail": "Overlay opzionale disponibile",
        "command": command,
        "cwd": str(Path(base_dir)),
    }


def build_overlay_samples(session: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Campioni overlay dall'ultima cattura; simulazione sempre etichettata."""
    if not isinstance(session, dict):
        return []
    metrics = session.get("metrics") if isinstance(session.get("metrics"), dict) else {}
    series = metrics.get("chart_series") if isinstance(metrics.get("chart_series"), list) else []
    simulated = _is_simulated_session(session)
    now = time.time()
    samples: List[Dict[str, Any]] = []
    for point in series[-240:]:
        if not isinstance(point, dict):
            continue
        frametime = _finite_float(point.get("avg_ft_ms") or point.get("ft_ms"))
        if frametime is None or not 0.1 <= frametime <= 10000:
            continue
        peak = _finite_float(point.get("max_ft_ms"), frametime) or frametime
        samples.append({
            "timestamp": now + len(samples) * 0.25,
            "frametime_ms": round(frametime, 2),
            "fps": round(1000.0 / frametime, 1),
            "spike": peak >= max(25.0, frametime * 1.8),
            "spike_severity": round(min(100.0, max(0.0, peak - frametime)), 1),
            "source": "simulazione" if simulated else "cattura",
            "demo": simulated,
        })
    return samples


class StutterPulseDesktopApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"StutterPulse Closed-Loop {APP_VERSION_LABEL}")
        self.root.configure(bg=PALETTE["surface"])
        self.root.minsize(960, 600)
        try:
            screen_w = int(self.root.winfo_screenwidth())
            screen_h = int(self.root.winfo_screenheight())
        except Exception:
            screen_w, screen_h = 1366, 768
        width = max(960, min(1220, screen_w - 32))
        height = max(600, min(760, screen_h - 64))
        self.root.geometry(f"{width}x{height}")

        ico = RESOURCE_DIR / "ui" / "stutterpulse.ico"
        if ico.exists() and os.name == "nt":
            try:
                self.root.iconbitmap(str(ico))
            except Exception:
                pass
        _apply_windows_dark_caption(self.root)

        ensure_directories()
        self.session_dir = LOG_MANAGER.init(session_prefix="desktop")
        self.fix_engine = ReversibleFixEngine()
        self.capture_runner = CaptureSessionRunner()

        self.ui_queue: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self._busy = False
        self._operation_name = ""
        self._worker_thread: Optional[threading.Thread] = None
        self._cancel_event = threading.Event()
        self._cancel_requested = False
        self._close_pending = False
        self._closing = False
        self._poll_after_id: Optional[str] = None
        self._countdown_after_id: Optional[str] = None
        self._countdown_remaining = 0
        self._countdown_kind = ""
        self._pending_capture: Optional[Callable[[], None]] = None
        self._capture_deadline: Optional[float] = None
        self._capture_total_sec: float = DEFAULT_DURATION_SEC
        self._capture_kind: str = ""
        self._mutating_controls: List[tk.Widget] = []
        self._table_action_buttons: List[tk.Widget] = []
        self._rollback_available = False
        self._transactions_cache: List[Dict[str, Any]] = []

        # Stato sessione corrente
        self.static_snapshot: Dict[str, Any] = {}
        self.pm_status: Dict[str, Any] = {}
        self.before_session: Optional[Dict[str, Any]] = None
        self.after_session: Optional[Dict[str, Any]] = None
        self.diagnosis: Optional[Dict[str, Any]] = None
        self.ab_report: Optional[Dict[str, Any]] = None
        self.table_rows: List[Dict[str, Any]] = []
        self.selected_game: Optional[Dict[str, Any]] = None
        self.known_games: List[Dict[str, Any]] = []
        self.known_running_games: List[Dict[str, Any]] = []
        self.known_processes: List[Dict[str, Any]] = []
        # PNG estratti in worker; PhotoImage create e conservate solo in UI.
        self._process_icon_png_cache: Dict[str, Optional[bytes]] = {}
        self._process_icon_image_cache: Dict[str, tk.PhotoImage] = {}
        self._icon_fetch_generation = 0
        self._icon_result_queue: "queue.Queue[Tuple[str, Optional[bytes]]]" = queue.Queue()
        self._icon_fetch_inflight: set = set()
        self._icon_callbacks: Dict[str, List[Callable[[str], None]]] = {}
        self._icon_poll_scheduled = False
        self.anticheat_report: Optional[Dict[str, Any]] = None
        self.classification: Optional[Dict[str, Any]] = None
        self.shader_state: Dict[str, Any] = {}
        self.module_probe: Dict[str, Any] = {}
        self._overlay_process: Optional[subprocess.Popen] = None

        # Variabili UI
        self.mode_var = tk.StringVar(value=MODE_OPTIONS[0][0])
        self.duration_var = tk.StringVar(value=str(int(DEFAULT_DURATION_SEC)))
        self.process_var = tk.StringVar(value="")
        self.dry_run_var = tk.BooleanVar(value=True)
        self.language = load_ui_language()
        self.language_var = tk.StringVar(value=self.language)
        self._i18n_widgets: List[Tuple[tk.Widget, str, str]] = []
        self.status_right_var = tk.StringVar(value=translate_ui("checking_pc", self.language))
        self.overlay_var = tk.BooleanVar(value=False)

        self._build_layout()
        self._bind_shortcuts()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_after_id = self.root.after(80, self._poll_queue)
        # La finestra compare subito; snapshot/PresentMon/transazioni sono in worker.
        self.root.after(30, self._refresh_initial_state)

    # ------------------------------------------------------------------
    # Layout professionale dark: top bar, sidebar viste, workspace,
    # inspector. Nessun wizard: le viste sono strumenti, non passaggi.
    # ------------------------------------------------------------------
    def _show_view(self, view: str) -> None:
        if view not in WORKSPACE_VIEWS:
            view = "analysis"
        self._current_view = view
        frame = self.view_frames.get(view)
        if frame is not None:
            frame.tkraise()
        for key, button in self.view_buttons.items():
            if key == view:
                button.set_palette(PALETTE["panel_alt"], PALETTE["text"],
                                   PALETTE["panel_alt"], PALETTE["panel_alt"])
            else:
                button.set_palette(PALETTE["title_bg"], PALETTE["text_muted"],
                                   PALETTE["panel_bg"], PALETTE["title_bg"])

    def _toggle_tools(self, show: Optional[bool] = None) -> None:
        # Compatibilità interna: gli strumenti sono la vista Sistema.
        self._show_view("system" if show is not False else "analysis")

    def _tr(self, key: str, **fmt: Any) -> str:
        return translate_ui(key, getattr(self, "language", "it"), **fmt)

    def _register_i18n(self, widget: tk.Widget, key: str, transform: str = "") -> tk.Widget:
        self._i18n_widgets.append((widget, key, transform))
        self._set_i18n_widget(widget, key, transform)
        return widget

    def _set_i18n_widget(self, widget: tk.Widget, key: str, transform: str = "") -> None:
        text = self._tr(key)
        if transform == "upper":
            text = text.upper()
        elif transform == "measure":
            text = f"●  {text}"
        elif transform == "cancel":
            text = f"■  {text}"
        try:
            widget.configure(text=text)
        except Exception:
            pass

    def _apply_language(self, code: str, save: bool = True) -> str:
        """Applica subito la lingua ai widget registrati; idempotente."""
        normalized = normalize_ui_language(code)
        self.language = normalized
        if hasattr(self, "language_var"):
            self.language_var.set(normalized)
        saved = True
        if save:
            try:
                save_ui_language(normalized)
            except Exception:
                saved = False
        # Registro principale: top bar, sidebar, titoli, inspector, impostazioni.
        alive: List[Tuple[tk.Widget, str, str]] = []
        for widget, key, transform in list(getattr(self, "_i18n_widgets", [])):
            try:
                if widget.winfo_exists():
                    alive.append((widget, key, transform))
                    self._set_i18n_widget(widget, key, transform)
            except Exception:
                continue
        self._i18n_widgets = alive
        # Grafici/KPI e pulsanti con stato.
        for chart in (getattr(self, "chart_before", None), getattr(self, "chart_after", None)):
            if chart is not None:
                try:
                    chart.set_language(normalized)
                except Exception:
                    pass
        if hasattr(self, "btn_mode_demo"):
            self.btn_mode_demo.configure(text=self._tr("demo"))
            self.btn_mode_real.configure(text=self._tr("real"))
            self._paint_mode_buttons()
        if hasattr(self, "dry_check"):
            self.dry_check.configure(text=self._tr("read_only"))
            self._paint_dry_run_box()
        if hasattr(self, "btn_cancel"):
            self.btn_cancel.configure(text=f"■  {self._tr('cancel')}")
        if hasattr(self, "btn_prima"):
            self.btn_prima.configure(text=f"{self._tr('measure')} {self._tr('before').lower()}")
            self.btn_dopo.configure(text=self._tr("measure_after"))
        # Impostazioni: selezione, lingua attuale e conferma salvataggio.
        language_name = dict(available_ui_languages()).get(normalized, LANGUAGE_NAMES[normalized])
        if hasattr(self, "settings_current_lbl"):
            self.settings_current_lbl.configure(
                text=f"{self._tr('current_language')}: {language_name} ({normalized.upper()})"
            )
        if hasattr(self, "settings_saved_lbl"):
            self.settings_saved_lbl.configure(
                text=(f"✓ {self._tr('language_saved')}" if saved else self._tr("restart_note"))
            )
        if hasattr(self, "settings_language_buttons"):
            for lang_code, button in self.settings_language_buttons.items():
                selected = lang_code == normalized
                button.set_palette(
                    PALETTE["panel_alt"] if selected else PALETTE["recessed"],
                    PALETTE["text"] if selected else PALETTE["text_muted"],
                    PALETTE["panel_alt"],
                    PALETTE["cyan"] if selected else PALETTE["border"],
                )
        # Titolo diagnosi comune e stati principali, senza tradurre dettagli.
        if hasattr(self, "verdict_title"):
            try:
                self.verdict_title.configure(
                    text=translate_diagnosis_title(self.verdict_title.cget("text"), normalized)
                )
            except Exception:
                pass
        if hasattr(self, "compare_title"):
            try:
                self.compare_title.configure(
                    text=translate_diagnosis_title(self.compare_title.cget("text"), normalized)
                )
            except Exception:
                pass
        if hasattr(self, "verdict_line1") and not getattr(self, "before_session", None):
            self.verdict_title.configure(text=self._tr("no_session_title"))
            self.verdict_line1.configure(text=self._tr("record_hint"))
            self.verdict_line2.configure(text="")
        if hasattr(self, "status_right_var"):
            current_status = self.status_right_var.get()
            status_map = {
                "PRONTO": self._tr("ready").upper(),
                "READY": self._tr("ready").upper(),
                "BEREIT": self._tr("ready").upper(),
                "CONTROLLO PC…": self._tr("checking_pc"),
                "CHECKING PC…": self._tr("checking_pc"),
            }
            if current_status in status_map:
                self.status_right_var.set(status_map[current_status])
            elif not getattr(self, "_busy", False):
                self.status_right_var.set(self._tr("ready").upper())
        self._adjust_header_for_language()
        if hasattr(self, "btn_primary_measure"):
            self._render_workspace_state()
            self._update_status_bar()
        return normalized

    def _adjust_header_for_language(self) -> None:
        """Colonne top bar più larghe per FR/DE/ES senza tagliare il target."""
        header = getattr(self, "header_frame", None)
        if header is None:
            return
        long_labels = self.language in {"es", "fr", "de"}
        widths = {
            0: 112, 1: 178, 2: 96 if long_labels else 100,
            3: 110 if long_labels else 112, 4: 82, 5: 50,
            6: 94 if long_labels else 96, 7: 94,
        }
        try:
            for column, minsize in widths.items():
                header.grid_columnconfigure(column, minsize=minsize)
            font = ("Segoe UI", 8, "bold")
            self.btn_games_main.configure(font=font, padx=6)
            self.btn_processes.configure(font=("Segoe UI", 8), padx=6)
            self.dry_check.configure(font=font)
        except Exception:
            pass

    def _set_mode_label(self, label: str) -> None:
        if self._busy:
            return
        self.mode_var.set(label)
        self._paint_mode_buttons()
        self._render_workspace_state()

    def _paint_mode_buttons(self) -> None:
        if not hasattr(self, "btn_mode_demo"):
            return
        selected = self.mode_var.get()
        for button, label in ((self.btn_mode_demo, "Demo"), (self.btn_mode_real, "Reale")):
            if selected == label:
                button.set_palette(PALETTE["panel_alt"], PALETTE["text"],
                                   PALETTE["panel_alt"], PALETTE["border"])
            else:
                button.set_palette(PALETTE["recessed"], PALETTE["text_muted"],
                                   PALETTE["panel_bg"], PALETTE["border"])
        if hasattr(self, "mode_hint_lbl"):
            if selected.startswith("Automatica"):
                self.mode_hint_lbl.configure(text=self._tr("mode_auto_hint"))
            elif selected == "Reale":
                self.mode_hint_lbl.configure(text=self._tr("mode_real_hint"))
            else:
                self.mode_hint_lbl.configure(text=self._tr("mode_demo_hint"))

    def _on_root_configure(self, event: Any) -> None:
        if event.widget is not self.root:
            return
        compact = int(event.width) < 1060
        if compact == getattr(self, "_compact_layout", None):
            return
        self._compact_layout = compact
        try:
            self.body.grid_columnconfigure(0, minsize=132 if compact else 152)
            self.analysis_view.grid_columnconfigure(1, minsize=258 if compact else 296)
            self.compare_view.grid_columnconfigure(1, minsize=258 if compact else 296)
            # La top bar è a griglia: il campo target si restringe senza
            # schiacciare pulsanti, titolo o sottotitolo.
            self.workspace_hint_lbl.configure(wraplength=96 if compact else 126)
            self.header_meta_lbl.configure(wraplength=96 if compact else 126)
            if compact:
                self.inspector_details.pack_forget()
                self.inspector_modules.pack_forget()
            else:
                if not self.inspector_details.winfo_ismapped():
                    self.inspector_details.pack(fill="x")
                if not self.inspector_modules.winfo_ismapped():
                    self.inspector_modules.pack(fill="x")
        except Exception:
            pass

    def _build_layout(self) -> None:
        self._current_view = "analysis"
        self._compact_layout = None
        self.view_frames: Dict[str, tk.Frame] = {}
        self.view_buttons: Dict[str, FlatButton] = {}

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        try:
            style.configure("StutterPulse.TCombobox", fieldbackground=PALETTE["input_bg"],
                            background=PALETTE["panel_alt"], foreground=PALETTE["text"],
                            arrowcolor=PALETTE["text_muted"], bordercolor=PALETTE["border"],
                            lightcolor=PALETTE["border"], darkcolor=PALETTE["border"],
                            insertcolor=PALETTE["text"], padding=4)
            style.map("StutterPulse.TCombobox",
                      fieldbackground=[("disabled", PALETTE["recessed"]), ("readonly", PALETTE["input_bg"])],
                      foreground=[("disabled", PALETTE["text_muted"])],
                      selectbackground=[("readonly", PALETTE["input_bg"])],
                      selectforeground=[("readonly", PALETTE["text"])])
            style.configure("StutterPulse.Vertical.TScrollbar", background=PALETTE["panel_alt"],
                            troughcolor=PALETTE["recessed"], bordercolor=PALETTE["border"],
                            arrowcolor=PALETTE["text_muted"], relief="flat", borderwidth=0)
            style.map("StutterPulse.Vertical.TScrollbar",
                      background=[("active", PALETTE["btn_neutral_hover"]),
                                  ("pressed", PALETTE["btn_neutral_hover"])],
                      troughcolor=[("active", PALETTE["recessed"])],
                      arrowcolor=[("active", PALETTE["text"])])
        except Exception:
            pass

        # --- Top bar: identità, target, modalità, registrazione ---
        # Griglia con colonne minime esplicite: a 960 px il campo processo
        # assorbe la riduzione, mentre titolo/sottotitolo e pulsanti restano
        # interamente visibili anche con scaling Windows.
        header = tk.Frame(self.root, bg=PALETTE["title_bg"], height=80,
                          highlightthickness=1, highlightbackground=PALETTE["border"])
        self.header_frame = header
        header.pack(fill="x")
        header.pack_propagate(False)
        header.grid_rowconfigure(0, weight=1, minsize=78)
        header.grid_columnconfigure(0, minsize=112)
        header.grid_columnconfigure(1, weight=1, minsize=178)
        header.grid_columnconfigure(2, minsize=96)
        header.grid_columnconfigure(3, minsize=110)
        header.grid_columnconfigure(4, minsize=82)
        header.grid_columnconfigure(5, minsize=50)
        header.grid_columnconfigure(6, minsize=94)
        header.grid_columnconfigure(7, minsize=94)

        brand = tk.Frame(header, bg=PALETTE["title_bg"])
        brand.grid(row=0, column=0, sticky="nsew", padx=(10, 6), pady=10)
        pulse = tk.Canvas(brand, width=24, height=30, bg=PALETTE["title_bg"],
                          highlightthickness=0, bd=0)
        pulse.pack(side="left", padx=(0, 4), pady=13)
        pulse.create_line(1, 17, 6, 17, 9, 17, 13, 4, 17, 26, 20, 17, 23, 17,
                          fill=PALETTE["accent"], width=2.5, capstyle="round", joinstyle="round")
        title_box = tk.Frame(brand, bg=PALETTE["title_bg"])
        title_box.pack(side="left", pady=7)
        tk.Label(title_box, text="StutterPulse", bg=PALETTE["title_bg"], fg=PALETTE["text"],
                 font=("Segoe UI", 11, "bold"), anchor="w").pack(anchor="w")
        tk.Label(title_box, text=f"Frame analysis  ·  {APP_VERSION_LABEL}",
                 bg=PALETTE["title_bg"], fg=PALETTE["text_muted"],
                 font=("Segoe UI", 8), anchor="w").pack(anchor="w", pady=(2, 0))

        target = tk.Frame(header, bg=PALETTE["title_bg"])
        target.grid(row=0, column=1, sticky="nsew", padx=(4, 8), pady=10)
        self.target_label = tk.Label(target, text="GIOCO / PROCESSO", bg=PALETTE["title_bg"],
                 fg=PALETTE["text_muted"], font=("Segoe UI", 8, "bold"), anchor="w")
        self.target_label.pack(anchor="w", pady=(2, 4))
        self._register_i18n(self.target_label, "game_process", "upper")
        self.proc_entry = ttk.Combobox(
            target, textvariable=self.process_var, values=[], width=24,
            style="StutterPulse.TCombobox", font=("Consolas", 8),
        )
        self.proc_entry.pack(fill="x", ipady=5)
        self.proc_entry.bind("<<ComboboxSelected>>", lambda _e: self._on_process_selected())
        self.proc_entry.bind("<KeyRelease>", lambda _e: self._render_workspace_state())

        self.btn_games_main = FlatButton(
            header, text="Giochi aperti", command=self._on_open_games,
            bg=PALETTE["btn_neutral"], fg=PALETTE["text"], hover_bg=PALETTE["btn_neutral_hover"],
            border_color=PALETTE["border"], font=("Segoe UI", 8, "bold"), padx=8, pady=8,
        )
        self.btn_games_main.grid(row=0, column=2, sticky="ew", padx=(0, 6), pady=20)
        self._register_i18n(self.btn_games_main, "open_games")
        self.btn_processes = FlatButton(
            header, text="Tutti i processi", command=self._on_list_processes,
            bg=PALETTE["btn_neutral"], fg=PALETTE["text"], hover_bg=PALETTE["btn_neutral_hover"],
            border_color=PALETTE["border"], font=("Segoe UI", 8), padx=8, pady=8,
        )
        self.btn_processes.grid(row=0, column=3, sticky="ew", padx=(0, 10), pady=20)
        self._register_i18n(self.btn_processes, "all_processes")

        mode_box = tk.Frame(header, bg=PALETTE["recessed"], highlightthickness=1,
                            highlightbackground=PALETTE["border"])
        mode_box.grid(row=0, column=4, sticky="ew", pady=21)
        self.btn_mode_demo = FlatButton(
            mode_box, text="Demo", command=lambda: self._set_mode_label("Demo"),
            bg=PALETTE["recessed"], fg=PALETTE["text_muted"], hover_bg=PALETTE["panel_bg"],
            border_color=PALETTE["recessed"], font=("Segoe UI", 8, "bold"), padx=6, pady=6,
        )
        self.btn_mode_demo.pack(side="left", expand=True, fill="x")
        self._register_i18n(self.btn_mode_demo, "demo")
        self.btn_mode_real = FlatButton(
            mode_box, text="Reale", command=lambda: self._set_mode_label("Reale"),
            bg=PALETTE["recessed"], fg=PALETTE["text_muted"], hover_bg=PALETTE["panel_bg"],
            border_color=PALETTE["recessed"], font=("Segoe UI", 8, "bold"), padx=6, pady=6,
        )
        self.btn_mode_real.pack(side="left", expand=True, fill="x")
        self._register_i18n(self.btn_mode_real, "real")

        dur_box = tk.Frame(header, bg=PALETTE["title_bg"])
        dur_box.grid(row=0, column=5, sticky="ew", padx=(8, 2), pady=20)
        self.dur_spin = tk.Spinbox(
            dur_box, from_=int(MIN_DURATION_SEC), to=int(MAX_DURATION_SEC), increment=5,
            textvariable=self.duration_var, width=3, bg=PALETTE["input_bg"], fg=PALETTE["text"],
            buttonbackground=PALETTE["panel_alt"], relief="flat", bd=0, highlightthickness=1,
            highlightbackground=PALETTE["border"], font=("Consolas", 10), justify="center",
            insertbackground=PALETTE["text"],
        )
        self.dur_spin.pack(side="left", ipady=5)
        tk.Label(dur_box, text="s", bg=PALETTE["title_bg"], fg=PALETTE["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left", padx=(3, 0), pady=7)

        self.dry_check = tk.Checkbutton(
            header, text="Sola lettura", variable=self.dry_run_var,
            command=self._on_dry_run_changed, bg=PALETTE["title_bg"], fg=PALETTE["teal"],
            activebackground=PALETTE["title_bg"], activeforeground=PALETTE["teal"],
            selectcolor=PALETTE["input_bg"], font=("Segoe UI", 8, "bold"), relief="flat", bd=0,
            highlightthickness=2, highlightbackground=PALETTE["title_bg"],
            highlightcolor=PALETTE["cyan"], takefocus=True, cursor="hand2", padx=0,
        )
        self.dry_check.grid(row=0, column=6, sticky="ew", padx=(6, 8), pady=20)
        self._register_i18n(self.dry_check, "read_only")

        measure_slot = tk.Frame(header, bg=PALETTE["title_bg"], width=104, height=42)
        measure_slot.grid(row=0, column=7, sticky="ew", padx=(0, 10), pady=18)
        measure_slot.grid_propagate(False)
        self.btn_primary_measure = FlatButton(
            measure_slot, text="●  Misura", command=self._on_primary_measure,
            bg=PALETTE["accent"], fg="#ffffff", hover_bg=PALETTE["accent_hover"],
            border_color=PALETTE["accent"], font=("Segoe UI", 10, "bold"), padx=12, pady=8,
        )
        self.btn_primary_measure.pack(fill="x")
        self._register_i18n(self.btn_primary_measure, "measure", "measure")
        self.btn_cancel = FlatButton(
            measure_slot, text="■  Annulla", command=self._on_cancel_operation,
            bg=PALETTE["panel_alt"], fg=PALETTE["accent"], hover_bg=PALETTE["btn_neutral_hover"],
            border_color=PALETTE["border"], font=("Segoe UI", 10, "bold"), padx=12, pady=8,
        )

        self._register_i18n(self.btn_cancel, "cancel", "cancel")

        # --- Corpo: sidebar + workspace ---
        self.body = tk.Frame(self.root, bg=PALETTE["surface"])
        self.body.pack(fill="both", expand=True)
        self.body.grid_columnconfigure(0, weight=0, minsize=152)
        self.body.grid_columnconfigure(1, weight=1)
        self.body.grid_rowconfigure(0, weight=1)

        sidebar = tk.Frame(self.body, bg=PALETTE["title_bg"], padx=10, pady=14,
                           highlightthickness=1, highlightbackground=PALETTE["border"])
        sidebar.grid(row=0, column=0, sticky="nsew")
        self.views_label = tk.Label(sidebar, text="VISTE", bg=PALETTE["title_bg"], fg=PALETTE["text_muted"],
                 font=("Segoe UI", 8, "bold"), anchor="w")
        self.views_label.pack(fill="x", padx=8, pady=(0, 8))
        self._register_i18n(self.views_label, "views", "upper")
        for key, text in (("analysis", "Analisi"), ("compare", "Confronto"),
                          ("fixes", "Correzioni"), ("system", "Sistema"),
                          ("settings", "Impostazioni")):
            button = FlatButton(
                sidebar, text=text, command=lambda view=key: self._show_view(view),
                bg=PALETTE["title_bg"], fg=PALETTE["text_muted"], hover_bg=PALETTE["panel_bg"],
                border_color=PALETTE["title_bg"], font=("Segoe UI", 9, "bold"),
                padx=10, pady=8, anchor="w",
            )
            button.pack(fill="x", pady=(0, 4))
            self.view_buttons[key] = button
            self._register_i18n(button, key)
        tk.Frame(sidebar, bg=PALETTE["border"], height=1).pack(fill="x", pady=(14, 12))
        self.session_label = tk.Label(sidebar, text="SESSIONE", bg=PALETTE["title_bg"], fg=PALETTE["text_muted"],
                 font=("Segoe UI", 8, "bold"), anchor="w")
        self.session_label.pack(fill="x", padx=8, pady=(0, 5))
        self._register_i18n(self.session_label, "session", "upper")
        self.workspace_hint_lbl = tk.Label(
            sidebar, text=self._tr("no_session"), bg=PALETTE["title_bg"],
            fg=PALETTE["text_muted"], font=("Segoe UI", 8), justify="left", anchor="nw",
            wraplength=126,
        )
        self.workspace_hint_lbl.pack(fill="x", padx=8)
        self.header_meta_lbl = tk.Label(
            sidebar, text=self._tr("checking_pc_short"), bg=PALETTE["title_bg"], fg=PALETTE["text_muted"],
            font=("Segoe UI", 8), justify="left", anchor="sw", wraplength=126,
        )
        self.header_meta_lbl.pack(side="bottom", fill="x", padx=8)

        workspace = tk.Frame(self.body, bg=PALETTE["surface"])
        workspace.grid(row=0, column=1, sticky="nsew")
        workspace.grid_columnconfigure(0, weight=1)
        workspace.grid_rowconfigure(0, weight=1)
        for key in WORKSPACE_VIEWS:
            frame = tk.Frame(workspace, bg=PALETTE["surface"], padx=14, pady=14)
            frame.grid(row=0, column=0, sticky="nsew")
            self.view_frames[key] = frame
        self.analysis_view = self.view_frames["analysis"]
        self.compare_view = self.view_frames["compare"]
        self.fixes_view = self.view_frames["fixes"]
        self.system_view = self.view_frames["system"]
        self.settings_view = self.view_frames["settings"]

        self._build_analysis_view()
        self._build_compare_view()
        self._build_fixes_view()
        self._build_system_view()
        self._build_settings_view()

        status_bar = tk.Frame(self.root, bg=PALETTE["status_bg"], height=28,
                              highlightthickness=1, highlightbackground=PALETTE["border"])
        status_bar.pack(fill="x", side="bottom")
        status_bar.pack_propagate(False)
        self.status_left_lbl = tk.Label(
            status_bar, text=self._tr("preparing"), bg=PALETTE["status_bg"], fg=PALETTE["status_fg"],
            font=("Segoe UI", 8), anchor="w", padx=14, pady=4,
        )
        self.status_left_lbl.pack(side="left", fill="x", expand=True)
        tk.Label(status_bar, textvariable=self.status_right_var, bg=PALETTE["status_bg"],
                 fg=PALETTE["text"], font=("Segoe UI", 8, "bold"), padx=14, pady=4).pack(side="right")

        self.root.bind("<Configure>", self._on_root_configure, add="+")
        self._show_view("analysis")
        self._paint_mode_buttons()
        self._paint_dry_run_box()
        self._mutating_controls = [
            self.btn_rollback, self.mode_menu, self.dur_spin, self.proc_entry,
            self.btn_processes, self.btn_games_main, self.dry_check, self.btn_prima,
            self.btn_dopo, self.btn_export, self.btn_refresh, self.btn_games,
            self.btn_anticheat, self.btn_shader, self.btn_profiles, self.btn_ai_prompt,
            self.btn_open_logs, self.btn_primary_measure, self.btn_modules_refresh,
            self.btn_mode_demo, self.btn_mode_real, self.btn_primary_fix,
        ]
        self._apply_language(self.language, save=False)
        self._set_busy(True, self._tr("checking_pc"))

    def _section_label(self, parent: tk.Widget, text: str) -> tk.Label:
        label = tk.Label(parent, text=text, bg=parent.cget("bg"), fg=PALETTE["text_muted"],
                         font=("Segoe UI", 8, "bold"), anchor="w")
        label.pack(fill="x", pady=(0, 6))
        return label

    def _build_analysis_view(self) -> None:
        view = self.analysis_view
        view.grid_columnconfigure(0, weight=1)
        view.grid_columnconfigure(1, weight=0, minsize=296)
        view.grid_rowconfigure(0, weight=1)
        self.chart_before = FrametimeChart(
            view, title="Analisi frametime", line_color=PALETTE["cyan"],
            fill_color=PALETTE["chart_red_fill"], is_after=False,
        )
        self.chart_before.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        inspector = tk.Frame(view, bg=PALETTE["panel_bg"], padx=16, pady=14,
                             highlightthickness=1, highlightbackground=PALETTE["border"])
        inspector.grid(row=0, column=1, sticky="nsew")
        self.verdict_card = inspector
        self.inspector_diagnosis_label = self._section_label(inspector, "DIAGNOSI")
        self._register_i18n(self.inspector_diagnosis_label, "diagnosis", "upper")
        self.verdict_title = tk.Label(
            inspector, text=self._tr("no_session_title"), bg=PALETTE["panel_bg"], fg=PALETTE["text"],
            font=("Segoe UI", 14, "bold"), anchor="w", justify="left", wraplength=262,
        )
        self.verdict_title.pack(fill="x")
        self.verdict_line1 = tk.Label(
            inspector,
            text=self._tr("record_hint"),
            bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"], font=("Segoe UI", 9),
            anchor="w", justify="left", wraplength=262,
        )
        self.verdict_line1.pack(fill="x", pady=(5, 0))
        self.verdict_line2 = tk.Label(
            inspector, text="", bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"],
            font=("Segoe UI", 8), anchor="w", justify="left", wraplength=262,
        )
        self.verdict_line2.pack(fill="x", pady=(5, 0))
        inspector.bind(
            "<Configure>",
            lambda e: [w.configure(wraplength=max(200, e.width - 34))
                       for w in (self.verdict_title, self.verdict_line1, self.verdict_line2,
                                 self.mode_hint_lbl, self.safety_hint_lbl, self.banner_lbl)],
        )
        self.btn_primary_fix = FlatButton(
            inspector, text=self._tr("view_fix"), command=lambda: self._show_view("fixes"),
            bg=PALETTE["teal"], fg="#06231f", hover_bg="#5eead4",
            border_color=PALETTE["teal"], font=("Segoe UI", 9, "bold"), padx=12, pady=7,
        )

        self.inspector_details = tk.Frame(inspector, bg=PALETTE["panel_bg"])
        self.inspector_details.pack(fill="x")
        self.inspector_mode_sep = tk.Frame(self.inspector_details, bg=PALETTE["border"], height=1)
        self.inspector_mode_sep.pack(fill="x", pady=(16, 12))
        self.inspector_mode_label = self._section_label(self.inspector_details, "MODALITÀ")
        self._register_i18n(self.inspector_mode_label, "mode", "upper")
        self.mode_hint_lbl = tk.Label(
            self.inspector_details, text="", bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"],
            font=("Segoe UI", 8), justify="left", anchor="w", wraplength=262,
        )
        self.mode_hint_lbl.pack(fill="x")
        tk.Frame(self.inspector_details, bg=PALETTE["border"], height=1).pack(fill="x", pady=(14, 12))
        self.inspector_safety_label = self._section_label(self.inspector_details, "SICUREZZA")
        self._register_i18n(self.inspector_safety_label, "safety", "upper")
        self.safety_hint_lbl = tk.Label(
            self.inspector_details, text=self._tr("safety_on"),
            bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"], font=("Segoe UI", 8),
            justify="left", anchor="w", wraplength=262,
        )
        self.safety_hint_lbl.pack(fill="x")
        banner_row = tk.Frame(self.inspector_details, bg=PALETTE["panel_bg"])
        banner_row.pack(fill="x", pady=(8, 0))
        self.banner = banner_row
        self.banner_square = tk.Frame(banner_row, bg=PALETTE["teal"], width=8, height=8)
        self.banner_square.pack(side="left", anchor="n", pady=4)
        self.banner_lbl = tk.Label(
            banner_row, text=self._tr("no_active_change"), bg=PALETTE["panel_bg"],
            fg=PALETTE["text_muted"], font=("Segoe UI", 8), justify="left", anchor="w",
            wraplength=240,
        )
        self.banner_lbl.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.btn_rollback = FlatButton(
            inspector, text="Rollback ultima modifica", command=self._on_rollback_click,
            bg=PALETTE["btn_rollback"], fg="#ffffff", hover_bg=PALETTE["btn_rollback_hover"],
            border_color=PALETTE["btn_rollback"], font=("Segoe UI", 9, "bold"), padx=12, pady=7,
        )
        self.btn_rollback.configure(state="disabled")
        self.inspector_modules = tk.Frame(inspector, bg=PALETTE["panel_bg"])
        self.inspector_modules.pack(fill="x")
        tk.Frame(self.inspector_modules, bg=PALETTE["border"], height=1).pack(fill="x", pady=(16, 12))
        self.inspector_modules_label = self._section_label(self.inspector_modules, "MODULI")
        self._register_i18n(self.inspector_modules_label, "modules", "upper")
        self.inspector_module_labels: Dict[str, tk.Label] = {}
        for key, name in (("presentmon", "PresentMon"), ("etw", "Helper ETW"),
                          ("shader", "Shader"), ("benchmark", "Benchmark")):
            row = tk.Frame(self.inspector_modules, bg=PALETTE["panel_bg"])
            row.pack(fill="x", pady=2)
            tk.Label(row, text=name, bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"],
                     font=("Segoe UI", 8), anchor="w").pack(side="left")
            lbl = tk.Label(row, text="… CONTROLLO", bg=PALETTE["panel_bg"],
                           fg=PALETTE["text_muted"], font=("Segoe UI", 8, "bold"), anchor="e")
            lbl.pack(side="right")
            self.inspector_module_labels[key] = lbl

    def _build_compare_view(self) -> None:
        view = self.compare_view
        view.grid_columnconfigure(0, weight=1)
        view.grid_columnconfigure(1, weight=0, minsize=296)
        view.grid_rowconfigure(1, weight=1)
        head = tk.Frame(view, bg=PALETTE["surface"])
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        self.compare_head_title = tk.Label(head, text="Confronto sessioni", bg=PALETTE["surface"], fg=PALETTE["text"],
                 font=("Segoe UI", 14, "bold"))
        self.compare_head_title.pack(side="left")
        self._register_i18n(self.compare_head_title, "compare_sessions")
        self.compare_head_subtitle = tk.Label(head, text="Stessa scena e impostazioni: PRIMA contro DOPO.",
                 bg=PALETTE["surface"], fg=PALETTE["text_muted"],
                 font=("Segoe UI", 8))
        self.compare_head_subtitle.pack(side="left", padx=(12, 0), pady=(5, 0))
        self._register_i18n(self.compare_head_subtitle, "compare_subtitle")
        self.btn_dopo = FlatButton(
            head, text=self._tr("measure_after"), command=self._on_capture_after,
            bg=PALETTE["teal"], fg="#06231f", hover_bg="#5eead4",
            border_color=PALETTE["teal"], font=("Segoe UI", 9, "bold"), padx=12, pady=6,
        )
        self.btn_dopo.pack(side="right")
        self.btn_prima = FlatButton(
            head, text=f"{self._tr('measure')} {self._tr('before').lower()}", command=self._on_capture_before,
            bg=PALETTE["btn_neutral"], fg=PALETTE["text"], hover_bg=PALETTE["btn_neutral_hover"],
            border_color=PALETTE["border"], font=("Segoe UI", 9, "bold"), padx=12, pady=6,
        )
        self.btn_prima.pack(side="right", padx=(0, 8))
        self.chart_after = FrametimeChart(
            view, title="Sessione DOPO", line_color=PALETTE["teal"],
            fill_color=PALETTE["chart_teal_fill"], is_after=True,
        )
        self.chart_after.grid(row=1, column=0, sticky="nsew", padx=(0, 12))
        panel = tk.Frame(view, bg=PALETTE["panel_bg"], padx=16, pady=14,
                         highlightthickness=1, highlightbackground=PALETTE["border"])
        panel.grid(row=1, column=1, sticky="nsew")
        self.verdict_label = self._section_label(panel, "VERDETTO")
        self._register_i18n(self.verdict_label, "verdict", "upper")
        self.compare_title = tk.Label(
            panel, text=self._tr("verdict_unavailable"), bg=PALETTE["panel_bg"], fg=PALETTE["text"],
            font=("Segoe UI", 13, "bold"), justify="left", anchor="w", wraplength=262,
        )
        self.compare_title.pack(fill="x")
        self.compare_line = tk.Label(
            panel, text="Registra PRIMA, applica al massimo una correzione, poi registra DOPO nella stessa scena.",
            bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"], font=("Segoe UI", 9),
            justify="left", anchor="w", wraplength=262,
        )
        self.compare_line.pack(fill="x", pady=(6, 0))
        self.btn_verdict = FlatButton(
            panel, text="Dettagli confronto", command=self._open_verdict_dialog,
            bg=PALETTE["btn_neutral"], fg=PALETTE["text"], hover_bg=PALETTE["btn_neutral_hover"],
            border_color=PALETTE["border"], font=("Segoe UI", 9, "bold"), padx=12, pady=7,
        )

    def _build_fixes_view(self) -> None:
        view = self.fixes_view
        head = tk.Frame(view, bg=PALETTE["surface"])
        head.pack(fill="x", pady=(0, 10))
        self.fixes_title_lbl = tk.Label(head, text="Correzioni", bg=PALETTE["surface"], fg=PALETTE["text"],
                 font=("Segoe UI", 14, "bold"))
        self.fixes_title_lbl.pack(side="left")
        self._register_i18n(self.fixes_title_lbl, "corrections_title")
        self.fixes_subtitle_lbl = tk.Label(head, text="Ipotesi ordinate per evidenza. Una modifica alla volta, sempre reversibile.",
                 bg=PALETTE["surface"], fg=PALETTE["text_muted"],
                 font=("Segoe UI", 8))
        self.fixes_subtitle_lbl.pack(side="left", padx=(12, 0), pady=(5, 0))
        self._register_i18n(self.fixes_subtitle_lbl, "fixes_subtitle")
        self.context_lbl = tk.Label(
            view, text="In attesa di una sessione. Le ipotesi sono indizi, non prove causali.",
            bg=PALETTE["surface"], fg=PALETTE["text_muted"], font=("Segoe UI", 8),
            anchor="w", justify="left", wraplength=900,
        )
        self.context_lbl.pack(fill="x", pady=(0, 10))
        view.bind("<Configure>", lambda e: self.context_lbl.configure(wraplength=max(320, e.width - 30)))
        table_box = tk.Frame(view, bg=PALETTE["panel_bg"], highlightthickness=1,
                             highlightbackground=PALETTE["border"])
        table_box.pack(fill="both", expand=True)
        self._col_specs = [(0, "#", 36, 0), (1, "IPOTESI", 190, 1),
                           (2, "EVIDENZA / CONTROPROVA", 340, 2),
                           (3, "INDICE", 104, 0), (4, "AZIONE", 168, 0)]
        tbl_header = tk.Frame(table_box, bg=PALETTE["table_header"])
        tbl_header.pack(fill="x")
        self.table_header_labels: List[tk.Label] = []
        for col_i, col_title, min_w, weight in self._col_specs:
            tbl_header.grid_columnconfigure(col_i, minsize=min_w, weight=weight)
            header_label = tk.Label(tbl_header, text=col_title, bg=PALETTE["table_header"],
                     fg=PALETTE["text_muted"], font=("Segoe UI", 7, "bold"),
                     anchor="w", padx=10, pady=8)
            header_label.grid(row=0, column=col_i, sticky="ew")
            self.table_header_labels.append(header_label)
        for header_label, key in zip(self.table_header_labels[1:], ("hypothesis", "evidence", "index", "action")):
            self._register_i18n(header_label, key)
        body_wrap = tk.Frame(table_box, bg=PALETTE["row_even"])
        body_wrap.pack(fill="both", expand=True)
        self.table_canvas = tk.Canvas(body_wrap, bg=PALETTE["row_even"],
                                      highlightthickness=0, bd=0)
        self.table_scroll = ttk.Scrollbar(
            body_wrap, orient="vertical", command=self.table_canvas.yview,
            style="StutterPulse.Vertical.TScrollbar",
        )
        self.table_inner = tk.Frame(self.table_canvas, bg=PALETTE["row_even"])
        self._table_win_id = self.table_canvas.create_window((0, 0), window=self.table_inner, anchor="nw")
        self.table_canvas.configure(yscrollcommand=self.table_scroll.set)
        self.table_canvas.pack(side="left", fill="both", expand=True)
        self.table_scroll.pack(side="right", fill="y")
        self.table_inner.bind("<Configure>",
                              lambda _e: self.table_canvas.configure(scrollregion=self.table_canvas.bbox("all")))
        self.table_canvas.bind("<Configure>",
                               lambda e: self.table_canvas.itemconfigure(self._table_win_id, width=e.width))
        self.table_canvas.bind_all("<MouseWheel>", self._on_table_mousewheel)

    def _build_system_view(self) -> None:
        view = self.system_view
        head = tk.Frame(view, bg=PALETTE["surface"])
        head.pack(fill="x", pady=(0, 12))
        self.system_title_lbl = tk.Label(head, text="Sistema e strumenti", bg=PALETTE["surface"], fg=PALETTE["text"],
                 font=("Segoe UI", 14, "bold"))
        self.system_title_lbl.pack(side="left")
        self._register_i18n(self.system_title_lbl, "system_title")
        self.system_subtitle_lbl = tk.Label(head, text="Telemetria, moduli e utility avanzate.",
                 bg=PALETTE["surface"], fg=PALETTE["text_muted"],
                 font=("Segoe UI", 8))
        self.system_subtitle_lbl.pack(side="left", padx=(12, 0), pady=(5, 0))
        self._register_i18n(self.system_subtitle_lbl, "system_subtitle")
        canvas = tk.Canvas(view, bg=PALETTE["surface"], highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(view, orient="vertical", command=canvas.yview,
                               style="StutterPulse.Vertical.TScrollbar")
        content = tk.Frame(canvas, bg=PALETTE["surface"])
        win = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        content.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        content.grid_columnconfigure((0, 1), weight=1, uniform="system")

        left = tk.Frame(content, bg=PALETTE["panel_bg"], padx=16, pady=14,
                        highlightthickness=1, highlightbackground=PALETTE["border"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        right = tk.Frame(content, bg=PALETTE["panel_bg"], padx=16, pady=14,
                         highlightthickness=1, highlightbackground=PALETTE["border"])
        right.grid(row=0, column=1, sticky="nsew")

        tele_head = tk.Frame(left, bg=PALETTE["panel_bg"])
        tele_head.pack(fill="x")
        tk.Label(tele_head, text="TELEMETRIA PC", bg=PALETTE["panel_bg"],
                 fg=PALETTE["text_muted"], font=("Segoe UI", 7, "bold")).pack(side="left")
        self.btn_refresh = FlatButton(
            tele_head, text=self._tr("refresh"), command=self._refresh_hardware_only,
            bg=PALETTE["btn_neutral"], fg=PALETTE["text"], hover_bg=PALETTE["btn_neutral_hover"],
            border_color=PALETTE["border"], font=("Segoe UI", 8, "bold"), padx=9, pady=4,
        )
        self.btn_refresh.pack(side="right")
        self._register_i18n(self.btn_refresh, "refresh")
        self.tele_vals: Dict[str, tk.Label] = {}
        for key, label_text in (("gpu1", "Scheda video"), ("gpu2", "Grafica integrata"),
                                ("cpu", "Processore"), ("ram", "Memoria RAM"),
                                ("disk", "Disco di sistema"), ("plan", "Piano energetico")):
            row = tk.Frame(left, bg=PALETTE["panel_bg"])
            row.pack(fill="x", pady=3)
            tk.Label(row, text=label_text, bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"],
                     font=("Segoe UI", 8), width=17, anchor="w").pack(side="left")
            val = tk.Label(row, text="—", bg=PALETTE["panel_bg"], fg=PALETTE["text"],
                           font=("Consolas", 8), anchor="w")
            val.pack(side="left", fill="x", expand=True)
            self.tele_vals[key] = val
        self.disk_bar_lbl = tk.Label(left, text="", bg=PALETTE["panel_bg"],
                                     fg=PALETTE["text_muted"], font=("Consolas", 8, "bold"),
                                     anchor="w")
        self.disk_bar_lbl.pack(fill="x", pady=(4, 14))

        modules_head = tk.Frame(left, bg=PALETTE["panel_bg"])
        modules_head.pack(fill="x")
        self.system_modules_label = tk.Label(modules_head, text="MODULI", bg=PALETTE["panel_bg"],
                 fg=PALETTE["text_muted"], font=("Segoe UI", 7, "bold"))
        self.system_modules_label.pack(side="left")
        self._register_i18n(self.system_modules_label, "modules", "upper")
        self.btn_modules_refresh = FlatButton(
            modules_head, text="Controlla", command=self._refresh_hardware_only,
            bg=PALETTE["btn_neutral"], fg=PALETTE["text"], hover_bg=PALETTE["btn_neutral_hover"],
            border_color=PALETTE["border"], font=("Segoe UI", 8, "bold"), padx=9, pady=4,
        )
        self.btn_modules_refresh.pack(side="right")
        self.module_status_labels: Dict[str, tk.Label] = {}
        for key, name in (("presentmon", "PresentMon"), ("etw", "Helper ETW"), ("shader", "Shader"),
                          ("benchmark", "Benchmark"), ("update", "Aggiornamenti")):
            row = tk.Frame(left, bg=PALETTE["panel_bg"])
            row.pack(fill="x", pady=3)
            tk.Label(row, text=name, bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"],
                     font=("Segoe UI", 8), width=17, anchor="w").pack(side="left")
            lbl = tk.Label(row, text="… CONTROLLO", bg=PALETTE["panel_bg"],
                           fg=PALETTE["text_muted"], font=("Segoe UI", 8, "bold"), anchor="w")
            lbl.pack(side="left")
            self.module_status_labels[key] = lbl

        self.system_tools_label = self._section_label(right, "STRUMENTI")
        self._register_i18n(self.system_tools_label, "system", "upper")
        tools_grid = tk.Frame(right, bg=PALETTE["panel_bg"])
        tools_grid.pack(fill="x")
        tools_grid.grid_columnconfigure((0, 1), weight=1, uniform="tools")
        specs = [
            ("btn_games", "Giochi installati", self._on_scan_games),
            ("btn_anticheat", "Controllo anti-cheat", self._on_anticheat_check),
            ("btn_shader", "Shader e cache", self._on_shader_tools),
            ("btn_profiles", "Profili salvati", self._on_show_profiles),
            ("btn_ai_prompt", "Copia richiesta AI", self._on_copy_ai_prompt),
            ("btn_open_logs", "Apri i log", self._on_open_logs),
            ("btn_export", "Esporta report ZIP", self._on_export_zip),
        ]
        for idx, (attr, text, command) in enumerate(specs):
            button = FlatButton(
                tools_grid, text=text, command=command, bg=PALETTE["btn_neutral"],
                fg=PALETTE["text"], hover_bg=PALETTE["btn_neutral_hover"],
                border_color=PALETTE["border"], font=("Segoe UI", 8), padx=8, pady=7,
            )
            button.grid(row=idx // 2, column=idx % 2, sticky="ew",
                        padx=(0 if idx % 2 == 0 else 8, 0), pady=(0, 8))
            setattr(self, attr, button)
            if attr == "btn_games":
                self._register_i18n(button, "installed_games")
        tk.Frame(right, bg=PALETTE["border"], height=1).pack(fill="x", pady=(8, 12))
        self._section_label(right, "OVERLAY E MODALITÀ")
        self.overlay_check = tk.Checkbutton(
            right, text="Overlay in gioco (opzionale)", variable=self.overlay_var,
            command=self._on_overlay_toggled, bg=PALETTE["panel_bg"], fg=PALETTE["text"],
            activebackground=PALETTE["panel_bg"], activeforeground=PALETTE["text"],
            selectcolor=PALETTE["input_bg"], font=("Segoe UI", 9), relief="flat", bd=0,
            highlightthickness=2, highlightbackground=PALETTE["panel_bg"],
            highlightcolor=PALETTE["cyan"], takefocus=True, cursor="hand2", anchor="w",
        )
        self.overlay_check.pack(fill="x", pady=(0, 10))
        mode_row = tk.Frame(right, bg=PALETTE["panel_bg"])
        mode_row.pack(fill="x")
        tk.Label(mode_row, text="Modalità avanzata", bg=PALETTE["panel_bg"],
                 fg=PALETTE["text_muted"], font=("Segoe UI", 8)).pack(side="left")
        self.mode_menu = tk.OptionMenu(
            mode_row, self.mode_var, *[lbl for lbl, _ in MODE_OPTIONS],
            command=lambda _v: self._paint_mode_buttons(),
        )
        self.mode_menu.configure(
            bg=PALETTE["input_bg"], fg=PALETTE["text"], activebackground=PALETTE["panel_alt"],
            activeforeground=PALETTE["text"], relief="flat", bd=0, highlightthickness=1,
            highlightbackground=PALETTE["border"], font=("Segoe UI", 8), width=16, anchor="w",
        )
        self.mode_menu["menu"].configure(
            bg=PALETTE["panel_alt"], fg=PALETTE["text"],
            activebackground=PALETTE["accent"], activeforeground="#ffffff", font=("Segoe UI", 8),
        )
        self.mode_menu.pack(side="right")


    def _build_settings_view(self) -> None:
        view = self.settings_view
        view.grid_columnconfigure(0, weight=1)
        view.grid_rowconfigure(1, weight=1)
        head = tk.Frame(view, bg=PALETTE["surface"])
        head.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.settings_title_lbl = tk.Label(
            head, text=self._tr("settings_title"), bg=PALETTE["surface"],
            fg=PALETTE["text"], font=("Segoe UI", 14, "bold"), anchor="w",
        )
        self.settings_title_lbl.pack(anchor="w")
        self._register_i18n(self.settings_title_lbl, "settings_title")
        self.settings_subtitle_lbl = tk.Label(
            head, text=self._tr("settings_subtitle"), bg=PALETTE["surface"],
            fg=PALETTE["text_muted"], font=("Segoe UI", 9), anchor="w",
            justify="left", wraplength=760,
        )
        self.settings_subtitle_lbl.pack(anchor="w", pady=(3, 0))
        self._register_i18n(self.settings_subtitle_lbl, "settings_subtitle")

        panel = tk.Frame(
            view, bg=PALETTE["panel_bg"], padx=18, pady=16,
            highlightthickness=1, highlightbackground=PALETTE["border"],
        )
        panel.grid(row=1, column=0, sticky="nsew")
        panel.grid_columnconfigure(0, weight=1)
        self.settings_language_label = tk.Label(
            panel, text=self._tr("language"), bg=PALETTE["panel_bg"],
            fg=PALETTE["text"], font=("Segoe UI", 11, "bold"), anchor="w",
        )
        self.settings_language_label.grid(row=0, column=0, sticky="ew")
        self._register_i18n(self.settings_language_label, "language")
        self.settings_language_help = tk.Label(
            panel, text=self._tr("language_help"), bg=PALETTE["panel_bg"],
            fg=PALETTE["text_muted"], font=("Segoe UI", 9), anchor="w",
            justify="left", wraplength=720,
        )
        self.settings_language_help.grid(row=1, column=0, sticky="ew", pady=(3, 14))
        self._register_i18n(self.settings_language_help, "language_help")

        choices = tk.Frame(panel, bg=PALETTE["panel_bg"])
        choices.grid(row=2, column=0, sticky="ew")
        choices.grid_columnconfigure((0, 1), weight=1, uniform="languages")
        self.settings_language_buttons: Dict[str, FlatButton] = {}
        for idx, (code, native_name) in enumerate(available_ui_languages()):
            selected = code == self.language
            button = FlatButton(
                choices, text=f"{native_name}  ·  {code.upper()}",
                command=lambda lang=code: self._apply_language(lang, save=True),
                bg=PALETTE["panel_alt"] if selected else PALETTE["recessed"],
                fg=PALETTE["text"] if selected else PALETTE["text_muted"],
                hover_bg=PALETTE["panel_alt"],
                border_color=PALETTE["cyan"] if selected else PALETTE["border"],
                font=("Segoe UI", 10, "bold"), padx=14, pady=10, anchor="w",
            )
            button.grid(
                row=idx // 2, column=idx % 2, sticky="ew",
                padx=(0 if idx % 2 == 0 else 10, 0), pady=(0, 10),
            )
            self.settings_language_buttons[code] = button

        footer = tk.Frame(panel, bg=PALETTE["panel_bg"])
        footer.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        footer.grid_columnconfigure(0, weight=1)
        self.settings_current_lbl = tk.Label(
            footer, text="", bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"],
            font=("Segoe UI", 9), anchor="w",
        )
        self.settings_current_lbl.grid(row=0, column=0, sticky="ew")
        self.btn_apply_language = FlatButton(
            footer, text=self._tr("apply"),
            command=lambda: self._apply_language(self.language_var.get(), save=True),
            bg=PALETTE["accent"], fg="#ffffff", hover_bg=PALETTE["accent_hover"],
            border_color=PALETTE["accent"], font=("Segoe UI", 9, "bold"),
            padx=16, pady=7,
        )
        self.btn_apply_language.grid(row=0, column=1, sticky="e", padx=(12, 0))
        self._register_i18n(self.btn_apply_language, "apply")
        self.settings_saved_lbl = tk.Label(
            panel, text="", bg=PALETTE["panel_bg"], fg=PALETTE["teal"],
            font=("Segoe UI", 9, "bold"), anchor="w",
        )
        self.settings_saved_lbl.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        self.settings_note_lbl = tk.Label(
            panel, text=self._tr("restart_note"), bg=PALETTE["panel_bg"],
            fg=PALETTE["text_muted"], font=("Segoe UI", 8), anchor="w",
            justify="left", wraplength=760,
        )
        self.settings_note_lbl.grid(row=5, column=0, sticky="ew", pady=(6, 0))
        self._register_i18n(self.settings_note_lbl, "restart_note")
        self.settings_partial_lbl = tk.Label(
            panel, text=self._tr("partial_translation_note"), bg=PALETTE["panel_bg"],
            fg=PALETTE["text_muted"], font=("Segoe UI", 8), anchor="w",
            justify="left", wraplength=760,
        )
        self.settings_partial_lbl.grid(row=6, column=0, sticky="ew", pady=(3, 0))
        self._register_i18n(self.settings_partial_lbl, "partial_translation_note")
        panel.bind(
            "<Configure>",
            lambda e: [
                w.configure(wraplength=max(280, e.width - 40))
                for w in (
                    self.settings_language_help, self.settings_note_lbl,
                    self.settings_partial_lbl,
                )
            ],
        )

    def _bind_shortcuts(self) -> None:
        self.root.bind_all("<Control-Key-1>", lambda _e: self._on_capture_before())
        self.root.bind_all("<Control-Key-2>", lambda _e: self._on_capture_after())
        self.root.bind_all("<Control-e>", lambda _e: self._on_export_zip())
        self.root.bind_all("<Control-r>", lambda _e: self._on_rollback_click())
        self.root.bind_all("<F5>", lambda _e: self._refresh_hardware_only())
        self.root.bind_all("<Control-o>", lambda _e: self._toggle_overlay_from_shortcut())
        self.root.bind_all("<Escape>", lambda _e: self._on_cancel_operation())

    def _on_table_mousewheel(self, event: Any) -> None:
        if self._closing:
            return
        try:
            widget = self.root.winfo_containing(event.x_root, event.y_root)
            if widget is None or not str(widget).startswith(str(self.table_canvas)):
                return
            delta = int(getattr(event, "delta", 0) or 0)
            if delta:
                self.table_canvas.yview_scroll(int(-delta / 120) or (-1 if delta > 0 else 1), "units")
            elif getattr(event, "num", None) == 4:
                self.table_canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                self.table_canvas.yview_scroll(1, "units")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Aggiornamenti UI da stato core/
    # ------------------------------------------------------------------
    def _paint_dry_run_box(self) -> None:
        if self.dry_run_var.get():
            self.dry_check.configure(text=self._tr("read_only"), fg=PALETTE["teal"],
                                     activeforeground=PALETTE["teal"])
            if hasattr(self, "safety_hint_lbl"):
                self.safety_hint_lbl.configure(
                    text=self._tr("safety_on"))
        else:
            self.dry_check.configure(text=self._tr("read_only"), fg=PALETTE["amber"],
                                     activeforeground=PALETTE["amber"])
            if hasattr(self, "safety_hint_lbl"):
                self.safety_hint_lbl.configure(
                    text=self._tr("safety_off"))

    def _on_dry_run_changed(self) -> None:
        if self._busy:
            # Il controllo è disabilitato, ma una scorciatoia non deve aggirarlo.
            self.dry_run_var.set(True)
            self._paint_dry_run_box()
            return
        if not self.dry_run_var.get():
            ok = messagebox.askyesno(
                "Permettere modifiche reali?",
"Se togli questa protezione, le correzioni confermate modificheranno davvero piano energetico, "
                "priorità/processi o impostazioni Windows, secondo l'azione scelta.\n\n"
                "StutterPulse deve salvare un backup prima della modifica, ma nessun rollback "
                "è una garanzia assoluta se il PC o il processo si interrompono.\n\n"
                "Vuoi permettere modifiche reali?",
                icon="warning",
                parent=self.root,
            )
            if not ok:
                self.dry_run_var.set(True)
        self._paint_dry_run_box()
        self._update_status_bar()
        self._update_banner()

    # Compatibilità con eventuali chiamate interne precedenti.
    def _toggle_dry_run(self) -> None:
        self.dry_run_var.set(not self.dry_run_var.get())
        self._on_dry_run_changed()


    def _collect_module_probe(self) -> Dict[str, Any]:
        """Capability v5 senza avviare helper, compilare shader o usare rete."""
        probe: Dict[str, Any] = {"checked": True}

        native: Dict[str, Any] = {"found": False, "detail": "Binario helper non incluso"}
        if _native_helper_mod is None:
            native["detail"] = "Modulo helper ETW non disponibile"
        else:
            try:
                identity = _native_helper_mod.find_native_helper(BASE_DIR)
                if identity is not None:
                    native = {"found": True, "detail": "Binario locale trovato", "sha256": identity.sha256}
                else:
                    native["detail"] = "Binario helper non trovato sotto radice applicazione"
            except Exception as exc:
                native["detail"] = f"Helper non utilizzabile: {type(exc).__name__}"
        probe["native_helper"] = native

        shader: Dict[str, Any] = {"capabilities": {}, "gate": "closed"}
        if _shader_engine_mod is not None:
            try:
                backend = _shader_engine_mod.WindowsGuardedBackend()
                caps = backend.capabilities()
                shader["capabilities"] = caps.normalized() if hasattr(caps, "normalized") else {}
                # Gate: verificare che il backend non accetti input non validi
                gate = "open" if getattr(backend, "gate_pass", lambda: False)() else "closed"
                shader["gate"] = gate
            except Exception:
                shader["capabilities"] = {"limitations": ["Backend shader non verificabile"]}
                shader["gate"] = "closed"
        else:
            shader["capabilities"] = {"limitations": ["Motore shader non disponibile"]}
        probe["shader"] = shader

        probe["benchmark"] = {
            "ready": bool(_benchmark_mod is not None and callable(getattr(_benchmark_mod, "compare_repeated_runs", None))),
            "detail": "Modulo benchmark non disponibile",
        }

        update: Dict[str, Any] = {"ready": False, "detail": "Chiave pubblica aggiornamenti mancante", "installed_version": None, "can_rollback": False}
        if _update_mod is not None:
            try:
                key_candidates = [
                    RESOURCE_DIR / "packaging" / "update_public_key.pem",
                    BASE_DIR / "update_public_key.pem",
                ]
                key_path = next((path for path in key_candidates if path.is_file() and not path.is_symlink()), None)
                _update_mod.load_public_key(public_key_path=key_path)
                manager = _update_mod.UpdateManager(
                    DATA_DIR / "updates", current_version=APP_VERSION,
                    public_key_path=key_path,
                )
                status = manager.status()
                update = {
                    "ready": True,
                    "detail": "Firma configurata",
                    "installed_version": status.get("installed_version"),
                    "can_rollback": bool(status.get("can_rollback")),
                }
            except Exception as exc:
                code = getattr(exc, "code", "")
                update["detail"] = (
                    "Chiave pubblica aggiornamenti mancante"
                    if code == "missing_public_key"
                    else "Aggiornamenti non configurati in modo sicuro"
                )
        probe["update"] = update
        probe["overlay"] = overlay_launch_spec(
            BASE_DIR, frozen=bool(getattr(sys, "frozen", False))
        )
        return probe

    def _render_workspace_state(self) -> None:
        """Aggiorna sidebar/inspector/moduli senza imporre un percorso."""
        if not hasattr(self, "btn_primary_measure"):
            return
        active_fix = bool(self._active_transactions())
        self.btn_primary_measure.configure(text=f"●  {self._tr('measure_after' if active_fix else 'measure')}")
        process = self.process_var.get().strip()
        if self._busy:
            hint = "Operazione in corso."
        elif self.after_session:
            hint = "Sessioni PRIMA e DOPO disponibili in Confronto."
        elif active_fix:
            hint = "Correzione attiva: registra DOPO nella stessa scena."
        elif self.before_session:
            hint = "Sessione PRIMA registrata. Diagnosi in Analisi, ipotesi in Correzioni."
        elif process:
            hint = f"{self._tr('target')}: {process}"
        else:
            hint = self._tr("no_session")
        self.workspace_hint_lbl.configure(text=hint)

        state_colors = {
            "ready": PALETTE["teal"],
            "blocked": PALETTE["accent"],
            "unsupported": PALETTE["text_muted"],
            "checking": PALETTE["amber"],
        }
        symbols = {"ready": "●", "blocked": "■", "unsupported": "○", "checking": "…"}
        for row in build_module_status_rows(self.pm_status, self.module_probe):
            label = self.module_status_labels.get(row["key"])
            if label is not None:
                label.configure(text=f"{symbols[row['state']]} {self._tr({'ready':'ready','blocked':'blocked','unsupported':'unavailable','checking':'checking'}[row['state']]).upper()}",
                                fg=state_colors[row["state"]])
            inspector_label = getattr(self, "inspector_module_labels", {}).get(row["key"])
            if inspector_label is not None:
                # Show detailed description in inspector
                detail_map = {
                    "presentmon": "Cattura reale disponibile" if row["state"] == "ready" else row.get("detail", ""),
                    "etw": "Helper ETW disponibile" if row["state"] == "ready" else row.get("detail", ""),
                    "shader": "Backend PSO/cache verificato" if row["state"] == "ready" else row.get("detail", ""),
                    "benchmark": "Run ripetute attive" if row["state"] == "ready" else row.get("detail", ""),
                    "update": "Firma configurata" if row["state"] == "ready" else row.get("detail", ""),
                }
                detail = detail_map.get(row["key"], row.get("detail", ""))
                inspector_label.configure(text=f"{symbols[row['state']]} {detail}",
                                          fg=state_colors[row["state"]])

        overlay = self.module_probe.get("overlay") if isinstance(self.module_probe, dict) else None
        if not isinstance(overlay, dict):
            overlay = overlay_launch_spec(BASE_DIR, frozen=bool(getattr(sys, "frozen", False)))
        overlay_running = bool(self._overlay_process is not None and self._overlay_process.poll() is None)
        if overlay_running:
            self.overlay_var.set(True)
            self.overlay_check.configure(state="normal", text="Overlay attivo")
        elif overlay.get("state") == "ready":
            self.overlay_var.set(False)
            self.overlay_check.configure(state="normal", text="Overlay in gioco (opzionale)")
        else:
            self.overlay_var.set(False)
            self.overlay_check.configure(
                state="disabled",
                text="Overlay non incluso" if not overlay.get("present") else "Overlay non avviabile",
            )

    def _on_primary_measure(self) -> None:
        if self._busy or self._closing:
            return
        if self._active_transactions() and self.before_session:
            self._show_view("compare")
            self._on_capture_after()
        else:
            self._show_view("analysis")
            self._on_capture_before()

    def _toggle_overlay_from_shortcut(self) -> None:
        if str(self.overlay_check.cget("state")) == "disabled":
            return
        self.overlay_var.set(not self.overlay_var.get())
        self._on_overlay_toggled()

    def _on_overlay_toggled(self) -> None:
        if self.overlay_var.get():
            samples = build_overlay_samples(self.after_session or self.before_session)
            input_path: Optional[Path] = None
            if samples:
                try:
                    ensure_directories()
                    input_path = DATA_DIR / "overlay.json"
                    tmp_path = DATA_DIR / "overlay.json.tmp"
                    tmp_path.write_text(
                        json.dumps({"schema_version": "5.1", "samples": samples}),
                        encoding="utf-8",
                    )
                    tmp_path.replace(input_path)
                except Exception:
                    input_path = None
            spec = overlay_launch_spec(
                BASE_DIR, frozen=bool(getattr(sys, "frozen", False)),
                input_path=input_path, demo=input_path is None,
            )
            if spec.get("state") != "ready" or not spec.get("command"):
                self.overlay_var.set(False)
                messagebox.showinfo(
                    "Overlay non disponibile",
                    str(spec.get("detail") or "Overlay non incluso in questa build."),
                    parent=self.root,
                )
                self._render_workspace_state()
                return
            try:
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                self._overlay_process = subprocess.Popen(
                    list(spec["command"]),
                    cwd=str(spec.get("cwd") or BASE_DIR),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
                self.status_right_var.set("OVERLAY AVVIATO")
            except Exception as exc:
                self._overlay_process = None
                self.overlay_var.set(False)
                messagebox.showerror(
                    "Overlay non avviato",
                    f"Impossibile avviare l'overlay opzionale: {type(exc).__name__}: {exc}",
                    parent=self.root,
                )
        else:
            self._stop_overlay()
            self.status_right_var.set("OVERLAY CHIUSO")
        self._render_workspace_state()

    def _stop_overlay(self) -> None:
        process = self._overlay_process
        self._overlay_process = None
        if process is None or process.poll() is not None:
            return
        try:
            process.terminate()
            process.wait(timeout=2)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass

    def _collect_probe_state(self) -> Dict[str, Any]:
        """Probe potenzialmente lento: da eseguire solo in worker."""
        snapshot = collect_static_snapshot()
        pm_status = check_presentmon_status()
        try:
            transactions = list(self.fix_engine.list_transactions())
        except Exception:
            transactions = []
        return {
            "static_snapshot": snapshot if isinstance(snapshot, dict) else {},
            "pm_status": pm_status if isinstance(pm_status, dict) else {},
            "transactions": [tx for tx in transactions if isinstance(tx, dict)],
            "module_probe": self._collect_module_probe(),
        }

    def _apply_probe_state(self, payload: Dict[str, Any]) -> None:
        self.static_snapshot = payload.get("static_snapshot") or {}
        self.pm_status = payload.get("pm_status") or {}
        self._transactions_cache = payload.get("transactions") or []
        if isinstance(payload.get("module_probe"), dict):
            self.module_probe = payload["module_probe"]
        self._render_header_and_telemetry()
        self._update_banner()
        self._update_status_bar()
        if not self.diagnosis:
            self._render_detective_table(static_snapshot_to_initial_rows(self.static_snapshot))

    def _refresh_initial_state(self) -> None:
        if self._closing:
            return
        # Il layout nasce busy per non accettare input prima del probe; il
        # primo worker deve poter partire da quello stato iniziale.
        self._busy = False
        self._start_worker(
            "RILEVAMENTO PC",
            lambda _cancel: self._collect_probe_state(),
            "probe_done",
            status_text=self._tr("checking_pc"),
        )

    def _refresh_hardware_only(self) -> None:
        if self._busy or self._closing:
            return
        self._start_worker(
            "AGGIORNAMENTO TELEMETRIA",
            lambda _cancel: self._collect_probe_state(),
            "probe_done",
            status_text="AGGIORNAMENTO...",
        )

    def _render_header_and_telemetry(self) -> None:
        snap = self.static_snapshot
        pm = self.pm_status
        os_short = format_os_short(snap.get("os") or {})
        pm_ready = bool(pm.get("ready_for_real_capture"))
        pm_found = bool(pm.get("executable_found"))
        pm_txt = "PRONTO" if pm_ready else ("TROVATO, NON PRONTO" if pm_found else "MANCANTE")
        adm_txt = "SI" if (snap.get("is_admin") or pm.get("is_admin")) else "NO"
        self.header_meta_lbl.configure(
            text=f"{os_short}\nPresentMon: {pm_txt.lower()}\nAdmin: {adm_txt.lower()}"
        )

        gpu1, gpu2, virt = classify_gpus(snap.get("gpus") or [])
        self.tele_vals["gpu1"].configure(text=gpu1)
        self.tele_vals["gpu2"].configure(text=f"{gpu2} / V:{virt}" if virt else gpu2)
        self.tele_vals["cpu"].configure(text=format_cpu_short(snap.get("cpu") or {}))

        mem = snap.get("memory") or {}
        total_ram = _finite_float(mem.get("total_gb"))
        used_ram = _finite_float(mem.get("used_pct"), 0.0) or 0.0
        if total_ram:
            self.tele_vals["ram"].configure(text=f"{total_ram:.2f} GB ({used_ram:.1f}%)")

        disks = snap.get("disks") or []
        sys_disk = next(
            (d for d in disks if isinstance(d, dict) and (str(d.get("mountpoint", "")).upper().startswith("C:") or d.get("mountpoint") == "/")),
            None,
        )
        if sys_disk:
            free_gb = _finite_float(sys_disk.get("free_gb"), 0.0) or 0.0
            total_gb = _finite_float(sys_disk.get("total_gb"), 0.0) or 0.0
            pct = _finite_float(sys_disk.get("used_pct"), 0.0) or 0.0
            self.tele_vals["disk"].configure(text=f"{free_gb:.1f}/{total_gb:.0f} GB liberi · {pct:.0f}% usato")
            col = PALETTE["accent_red"] if pct >= 90.0 else (PALETTE["bar_amber"] if pct >= 78.0 else PALETTE["bar_teal"])
            self.disk_bar_lbl.configure(text=f"{block_bar(pct, 10)} {pct:.1f}% usato", fg=col)

        plan = snap.get("power_plan") or {}
        plan_name = str(plan.get("name") or "N/D")
        if len(plan_name) > 22:
            plan_name = plan_name[:21] + "…"
        self.tele_vals["plan"].configure(text=plan_name)

    def _active_transactions(self) -> List[Dict[str, Any]]:
        return [tx for tx in self._transactions_cache if _transaction_is_real_active(tx)]

    def _suspended_transactions(self) -> List[Dict[str, Any]]:
        return [tx for tx in self._active_transactions() if _transaction_suspends_process(tx)]

    def _update_banner(self) -> None:
        actives = self._active_transactions()
        self._rollback_available = bool(actives)
        if actives:
            latest = actives[0]
            suspended = any(_transaction_suspends_process(tx) for tx in actives)
            warning = " · processo in pausa" if suspended else ""
            self.banner_square.configure(bg=PALETTE["accent_red"])
            self.banner_lbl.configure(
                text=f"Modifica attiva: {latest.get('fix_name') or latest.get('fix_id') or 'correzione'}{warning}. Backup salvato.",
                fg=PALETTE["badge_grave"],
            )
            self.btn_rollback.configure(text="Rollback ultima modifica")
            self.btn_rollback.pack(fill="x", pady=(12, 0))
            self.btn_rollback.set_palette(
                bg=PALETTE["btn_rollback"],
                fg="#ffffff",
                hover_bg=PALETTE["btn_rollback_hover"],
                border_color=PALETTE["btn_rollback"],
            )
        else:
            self.banner_square.configure(bg=PALETTE["teal"])
            self.banner_lbl.configure(text=self._tr("no_active_change"), fg=PALETTE["text_muted"])
            self.btn_rollback.pack_forget()
            self.btn_rollback.set_palette(
                bg=PALETTE["btn_rollback_disabled"],
                fg=PALETTE["text_muted"],
                hover_bg=PALETTE["btn_rollback_disabled"],
                border_color=PALETTE["border"],
            )
        self._apply_busy_states()

    def _update_status_bar(self) -> None:
        pm_txt = self._tr("ready").lower() if self.pm_status.get("ready_for_real_capture") else (
            self._tr("blocked").lower() if self.pm_status.get("executable_found") else self._tr("unavailable").lower()
        )
        dry_txt = self._tr("read_only").lower() if self.dry_run_var.get() else self._tr("safety_off")
        simulated = _is_simulated_session(self.before_session) or _is_simulated_session(self.after_session)
        sim_txt = " · dati demo" if simulated else ""
        self.status_left_lbl.configure(
            text=(
                f"PresentMon: {pm_txt} · {dry_txt} · {self._tr('fixes').lower()}: {len(self._active_transactions())}"
                f"{sim_txt} · {self._tr('status_tail')}"
            )
        )
        self._render_workspace_state()

    def _update_context_label(self) -> None:
        parts: List[str] = []
        classification = self.classification or (self.diagnosis or {}).get("classification") or {}
        if isinstance(classification, dict) and classification:
            primary = classification.get("primary_type") or classification.get("primary") or classification.get("type")
            score = classification.get("primary_score", classification.get("score", classification.get("confidence")))
            if primary:
                parts.append(f"Classificazione probabile: {primary}" + (f" (indice {score})" if score is not None else ""))
            if classification.get("uncertainty"):
                parts.append(str(classification["uncertainty"]))
        guard = self.anticheat_report or (self.diagnosis or {}).get("anticheat_guard") or {}
        if isinstance(guard, dict) and guard:
            light = str(guard.get("traffic_light") or guard.get("risk_level") or "UNKNOWN").upper()
            names = guard.get("detected_names") or guard.get("detections") or []
            if isinstance(names, list) and names:
                rendered = ", ".join(str(item.get("name") if isinstance(item, dict) else item) for item in names[:4])
            else:
                rendered = "nessuno noto rilevato"
            parts.append(f"Anti-cheat: {light} — {rendered}; assenza di rilevamento non equivale a sicurezza garantita")
        if self.selected_game:
            parts.append(f"Gioco selezionato: {self.selected_game.get('name') or self.selected_game.get('title') or 'profilo locale'}")
        if not parts:
            parts.append("Classificazione e anti-cheat: in attesa di cattura o controllo manuale.")
        parts.append("Gli indici non sono probabilità e la correlazione non dimostra la causa.")
        self.context_lbl.configure(text=" · ".join(parts))

    def _render_verdict(self) -> None:
        ab = self.ab_report
        if not ab:
            self.btn_verdict.pack_forget()
            return

        verdict = str(ab.get("verdict") or "").upper()
        simulated = _is_simulated_session(self.before_session) or _is_simulated_session(self.after_session)
        comparability = ab.get("comparability") if isinstance(ab.get("comparability"), dict) else {}
        comparable = comparability.get("comparable", ab.get("comparable", True))
        if simulated:
            bg_c = PALETTE["verdict_warn"]
            head = "Confronto demo"
        elif comparable is False or verdict in {"INCONCLUSIVE", "NOT_COMPARABLE", "INSUFFICIENT_DATA"}:
            bg_c = PALETTE["verdict_warn"]
            head = "Confronto non conclusivo"
        elif verdict == "IMPROVED":
            bg_c = PALETTE["verdict_good"]
            head = "Miglioramento rilevato"
        elif verdict == "REGRESSION":
            bg_c = PALETTE["verdict_bad"]
            head = "Regressione rilevata"
        else:
            bg_c = PALETTE["verdict_warn"]
            head = "Nessuna differenza chiara"

        b_s = ab.get("before", {}).get("summary", {}) if isinstance(ab.get("before"), dict) else {}
        a_s = ab.get("after", {}).get("summary", {}) if isinstance(ab.get("after"), dict) else {}
        if simulated:
            l1 = "Dati simulati: non provano nulla sul PC."
        elif verdict == "IMPROVED":
            l1 = "Gli scatti peggiori sono diminuiti nella stessa scena. Ripeti una volta per essere più sicuro."
        elif verdict == "REGRESSION":
            l1 = "Gli scatti sono aumentati. Ti conviene annullare l'ultima modifica."
        else:
            l1 = "La differenza non è abbastanza chiara. Ripeti la stessa scena prima di decidere."
        l2 = (f"0,1% low:  {b_s.get('fps_01pct_low', '--')} → {a_s.get('fps_01pct_low', '--')} FPS · "
              f"indice scatti: {b_s.get('stutter_score', '--')} → {a_s.get('stutter_score', '--')}")
        head = translate_diagnosis_title(head, self.language)
        self.verdict_title.configure(text=head)
        self.verdict_line1.configure(text=l1)
        self.verdict_line2.configure(text=l2)
        self.compare_title.configure(text=head)
        self.compare_line.configure(text=l1 + "\n\n" + l2)
        self.btn_primary_fix.pack_forget()
        self.btn_verdict.pack(fill="x", pady=(14, 0))

    def _render_detective_table(self, rows: List[Dict[str, Any]]) -> None:
        self.table_rows = [row for row in rows if isinstance(row, dict)]
        self._table_action_buttons = []
        for child in list(self.table_inner.winfo_children()):
            child.destroy()

        if not self.table_rows:
            tk.Label(
                self.table_inner,
                text="Nessuna ipotesi abbastanza supportata. Questo non esclude stutter o cause non misurate.",
                bg=PALETTE["row_even"],
                fg=PALETTE["text_muted"],
                font=("Segoe UI", 9),
                anchor="w",
                justify="left",
                wraplength=720,
                padx=12,
                pady=14,
            ).pack(fill="x")
            if self.before_session and not self.ab_report:
                title, summary, caution = inspector_diagnosis_text(self.diagnosis, language=self.language)
                simulated = _is_simulated_session(self.before_session)
                self.verdict_title.configure(text=translate_diagnosis_title(("Demo: " if simulated else "") + title, self.language))
                self.verdict_line1.configure(text=summary)
                self.verdict_line2.configure(
                    text="Dati simulati: serve una sessione reale per decidere." if simulated else caution)
                self.btn_primary_fix.pack_forget()
            self._apply_busy_states()
            return

        for idx, item in enumerate(self.table_rows, 1):
            row_bg = PALETTE["row_even"] if idx % 2 == 1 else PALETTE["row_odd"]
            rf = tk.Frame(self.table_inner, bg=row_bg)
            rf.pack(fill="x")
            for col_i, _, min_w, weight in self._col_specs:
                rf.grid_columnconfigure(col_i, minsize=min_w, weight=weight)

            tk.Label(
                rf, text=f"{idx:02d}", bg=row_bg, fg=PALETTE["text_muted"],
                font=("Consolas", 8, "bold"), anchor="w", padx=10, pady=9,
            ).grid(row=0, column=0, sticky="w")

            short_t = translate_diagnosis_title(
                str(item.get("short_name") or item.get("title") or "Ipotesi"),
                self.language)
            tk.Label(
                rf, text=short_t, bg=row_bg, fg=PALETTE["text"],
                font=("Segoe UI", 8, "bold"), anchor="w", justify="left",
                wraplength=176, padx=10, pady=9,
            ).grid(row=0, column=1, sticky="ew")

            evidence = item.get("evidence") or []
            counter = item.get("counter_evidence") or item.get("counterevidence") or []
            ev_txt = str(evidence[0]) if isinstance(evidence, list) and evidence else str(item.get("title") or "")
            if isinstance(counter, list) and counter:
                ev_txt += f" Controprova: {counter[0]}"
            tk.Label(
                rf, text=ev_txt, bg=row_bg, fg=PALETTE["text"],
                font=("Segoe UI", 8), anchor="w", justify="left",
                wraplength=330, padx=10, pady=9,
            ).grid(row=0, column=2, sticky="ew")

            conf = int(max(0.0, min(100.0, _finite_float(item.get("confidence"), 0.0) or 0.0)))
            c_col = PALETTE["accent_red"] if conf >= 70 else (PALETTE["bar_amber"] if conf >= 45 else PALETTE["bar_teal"])
            tk.Label(
                rf, text=f"{block_bar(conf, 8)} {conf}", bg=row_bg, fg=c_col,
                font=("Consolas", 8, "bold"), anchor="w", padx=10, pady=9,
            ).grid(row=0, column=3, sticky="w")

            btn_txt, is_auto = short_action_button_label(item)
            action_wrap = tk.Frame(rf, bg=row_bg, padx=8, pady=4)
            action_wrap.grid(row=0, column=4, sticky="ew")
            b = FlatButton(
                action_wrap,
                text=btn_txt,
                command=lambda row_data=item: self._on_apply_row_action(row_data),
                bg=PALETTE["btn_table_apply"] if is_auto else PALETTE["btn_neutral"],
                fg="#ffffff" if is_auto else PALETTE["text"],
                hover_bg=PALETTE["btn_table_apply_hover"] if is_auto else PALETTE["btn_neutral_hover"],
                border_color=PALETTE["accent"] if is_auto else PALETTE["border"],
                font=("Segoe UI", 8, "bold"),
                padx=6,
                pady=3,
            )
            b.pack(fill="x")
            self._table_action_buttons.append(b)
            tk.Frame(self.table_inner, bg=PALETTE["border_soft"], height=1).pack(fill="x")
        if self.before_session and not self.ab_report and self.table_rows:
            top = self.table_rows[0]
            title, summary, caution = inspector_diagnosis_text(self.diagnosis, top, language=self.language)
            simulated = _is_simulated_session(self.before_session)
            self.verdict_title.configure(text=translate_diagnosis_title(("Demo: " if simulated else "") + title, self.language))
            self.verdict_line1.configure(text=summary)
            self.verdict_line2.configure(
                text="Dati simulati: serve una sessione reale per decidere." if simulated else caution)
            btn_txt, _is_auto = short_action_button_label(top)
            if top.get("id") == "session_warmup" or is_isolated_freeze_diagnosis(self.diagnosis, top):
                self.btn_primary_fix.configure(
                    text=self._tr("repeat_measure"),
                    command=lambda: self._show_view("fixes"))
            else:
                main_btn_txt = self._tr("view_fix") if btn_txt.upper().startswith("MANUALE") else btn_txt
                self.btn_primary_fix.configure(
                    text=main_btn_txt, command=lambda row_data=top: self._on_apply_row_action(row_data))
            self.btn_primary_fix.pack(fill="x", pady=(14, 0), after=self.verdict_line2)
        self._apply_busy_states()

    # ------------------------------------------------------------------
    # Controllo stato occupato e polling coda thread
    # ------------------------------------------------------------------
    def _apply_busy_states(self) -> None:
        """Unico punto che decide abilitazione di tutti i controlli mutanti."""
        for widget in list(self._mutating_controls) + list(self._table_action_buttons):
            try:
                if not widget.winfo_exists():
                    continue
                if widget is getattr(self, "btn_rollback", None):
                    widget.configure(state="normal" if (not self._busy and self._rollback_available) else "disabled")
                elif widget is getattr(self, "proc_entry", None):
                    widget.configure(state="disabled" if self._busy else "normal")
                else:
                    widget.configure(state="disabled" if self._busy else "normal")
            except Exception:
                continue
        try:
            if self._busy:
                self.btn_primary_measure.pack_forget()
                self.btn_cancel.configure(state="normal")
                self.btn_cancel.pack(fill="x")
            else:
                self.btn_cancel.pack_forget()
                self.btn_primary_measure.pack(fill="x")
        except Exception:
            pass

    def _set_busy(self, busy: bool, status_text: str = "PRONTO") -> None:
        if status_text == "PRONTO":
            status_text = self._tr("ready").upper()
        self._busy = bool(busy)
        if not busy:
            self._operation_name = ""
            self._capture_deadline = None
            self._cancel_requested = False
        self._apply_busy_states()
        self.status_right_var.set(status_text)
        self._render_workspace_state()

    def _start_worker(
        self,
        operation_name: str,
        work: Callable[[threading.Event], Any],
        done_event: str,
        *,
        status_text: Optional[str] = None,
    ) -> bool:
        """Avvia un solo worker; il risultato torna esclusivamente via coda UI."""
        if self._busy or self._closing:
            return False
        self._cancel_event = threading.Event()
        self._cancel_requested = False
        self._operation_name = operation_name
        self._set_busy(True, status_text or f"{operation_name}...")
        cancel_event = self._cancel_event

        def _runner() -> None:
            try:
                payload = work(cancel_event)
                if cancel_event.is_set():
                    self.ui_queue.put(("cancelled", operation_name))
                else:
                    self.ui_queue.put((done_event, payload))
            except Exception as exc:
                try:
                    LOG_MANAGER.log_event(
                        "stutterpulse.desktop",
                        logging.ERROR,
                        f"Errore operazione {operation_name}: {type(exc).__name__}",
                        {"operation": operation_name},
                        exc_info=True,
                    )
                except Exception:
                    pass
                self.ui_queue.put(("error", f"{operation_name}: {type(exc).__name__}: {exc}"))

        self._worker_thread = threading.Thread(
            target=_runner,
            daemon=True,
            name=f"StutterPulse-{operation_name[:32]}",
        )
        self._worker_thread.start()
        return True

    def _request_cancel(self) -> bool:
        """Annulla countdown o chiede cooperativamente l'arresto al core."""
        if self._countdown_after_id:
            try:
                self.root.after_cancel(self._countdown_after_id)
            except Exception:
                pass
            self._countdown_after_id = None
            self._pending_capture = None
            self._set_busy(False, "CATTURA ANNULLATA")
            chart = self.chart_before if self._countdown_kind == "PRIMA" else self.chart_after
            chart.clear("Cattura annullata prima dell'avvio")
            self._countdown_kind = ""
            return True
        if not self._busy:
            return False
        self._cancel_requested = True
        # Non marcare come annullato un fix/rollback che non può fermarsi:
        # il suo risultato deve aggiornare banner e transazioni.
        if "CATTURA" in self._operation_name.upper():
            self._cancel_event.set()
        supported = False
        for method_name in ("cancel", "request_cancel", "stop", "request_stop", "abort"):
            method = getattr(self.capture_runner, method_name, None)
            if callable(method):
                try:
                    self._cancel_event.set()
                    _call_supported(method, cancel_event=self._cancel_event)
                    supported = True
                    break
                except Exception:
                    continue
        self.status_right_var.set(
            "ANNULLAMENTO RICHIESTO..." if supported else "ATTESA FINE OPERAZIONE..."
        )
        try:
            self.btn_cancel.configure(state="disabled")
        except Exception:
            pass
        return supported

    def _on_cancel_operation(self) -> None:
        if not self._busy:
            return
        supported = self._request_cancel()
        if not supported and not self._countdown_after_id:
            messagebox.showinfo(
                "Annullamento non immediato",
                "Questa operazione non espone un arresto sicuro. StutterPulse attenderà "
                "la sua conclusione per non lasciare catture, fix o rollback a metà.",
                parent=self.root,
            )

    def _poll_queue(self) -> None:
        try:
            if self._closing:
                return
            if self._busy and self._capture_deadline is not None and not self._countdown_after_id:
                rem = max(0.0, self._capture_deadline - time.monotonic())
                elapsed = max(0.0, self._capture_total_sec - rem)
                self.status_right_var.set(
                    f"{self._capture_kind}: {elapsed:.0f}s / {self._capture_total_sec:.0f}s"
                )
            # Limita il lavoro per tick: la UI resta reattiva anche con eventi accumulati.
            for _ in range(20):
                try:
                    evt, payload = self.ui_queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle_worker_event(str(evt), payload)
                except Exception as exc:
                    try:
                        LOG_MANAGER.log_event(
                            "stutterpulse.desktop",
                            logging.ERROR,
                            f"Errore gestione evento UI {evt}: {type(exc).__name__}",
                            {"event": str(evt)},
                            exc_info=True,
                        )
                    except Exception:
                        pass
                    self._set_busy(False, "ERRORE UI")
                    if not self._closing:
                        messagebox.showerror(
                            "StutterPulse — Errore interfaccia",
                            f"Evento {evt}: {type(exc).__name__}: {exc}",
                            parent=self.root,
                        )
        finally:
            if not self._closing:
                try:
                    self._poll_after_id = self.root.after(100, self._poll_queue)
                except Exception:
                    self._poll_after_id = None

    def _finish_operation(self, status_text: str) -> None:
        self._worker_thread = None
        self._set_busy(False, status_text)
        if self._close_pending:
            self._close_pending = False
            self.root.after(30, self._on_close)

    def _handle_worker_event(self, evt: str, payload: Any) -> None:
        if evt == "error":
            self._finish_operation("ERRORE")
            if not self._closing:
                messagebox.showerror("StutterPulse — Errore operazione", str(payload), parent=self.root)
            self._update_status_bar()
            return

        if evt == "cancelled":
            self._finish_operation("OPERAZIONE ANNULLATA")
            self._update_status_bar()
            return

        if evt == "probe_done":
            self._apply_probe_state(payload if isinstance(payload, dict) else {})
            self._finish_operation("PRONTO")
            return

        if evt == "before_done":
            before_sess, diagnosis = payload
            self.before_session = before_sess if isinstance(before_sess, dict) else {}
            self.diagnosis = diagnosis if isinstance(diagnosis, dict) else {}
            self.classification = self.diagnosis.get("classification") if isinstance(self.diagnosis.get("classification"), dict) else None
            self.anticheat_report = self.diagnosis.get("anticheat_guard") if isinstance(self.diagnosis.get("anticheat_guard"), dict) else self.anticheat_report
            if isinstance(self.before_session.get("static_snapshot"), dict):
                self.static_snapshot = self.before_session["static_snapshot"]
            if isinstance(self.before_session.get("presentmon_status"), dict):
                self.pm_status = self.before_session["presentmon_status"]
            self.after_session = None
            self.ab_report = None
            bm = self.before_session.get("metrics") if isinstance(self.before_session.get("metrics"), dict) else {}
            duration = _finite_float(self.before_session.get("duration_sec"), self._capture_total_sec)
            self.chart_before.set_data(
                bm.get("chart_series") or [],
                bm.get("summary") or {},
                simulated=_is_simulated_session(self.before_session),
                duration_sec=duration,
            )
            self.chart_after.clear("Applica una sola modifica, poi esegui DOPO nella stessa scena")
            self._render_header_and_telemetry()
            self._render_verdict()
            self._render_detective_table(self.diagnosis.get("culprits") or [])
            self._update_context_label()
            self._update_banner()
            self._update_status_bar()
            self._finish_operation("SIMULAZIONE PRIMA OK" if _is_simulated_session(self.before_session) else "CATTURA PRIMA OK")
            return

        if evt == "after_done":
            after_sess, ab, probe = payload
            self.after_session = after_sess if isinstance(after_sess, dict) else {}
            self.ab_report = ab if isinstance(ab, dict) else {}
            if isinstance(probe, dict):
                self.static_snapshot = probe.get("static_snapshot") or self.static_snapshot
                self.pm_status = probe.get("pm_status") or self.pm_status
                self._transactions_cache = probe.get("transactions") or self._transactions_cache
            bm = (self.before_session or {}).get("metrics") if isinstance((self.before_session or {}).get("metrics"), dict) else {}
            am = self.after_session.get("metrics") if isinstance(self.after_session.get("metrics"), dict) else {}
            shared_max = max(
                _nice_max_ms(bm.get("chart_series") or [], 60.0),
                _nice_max_ms(am.get("chart_series") or [], 60.0),
            )
            self.chart_before.set_shared_scale(shared_max)
            duration = _finite_float(self.after_session.get("duration_sec"), self._capture_total_sec)
            self.chart_after.set_data(
                am.get("chart_series") or [],
                am.get("summary") or {},
                deltas=self.ab_report.get("deltas") if isinstance(self.ab_report.get("deltas"), dict) else None,
                shared_max_ms=shared_max,
                simulated=_is_simulated_session(self.after_session),
                duration_sec=duration,
            )
            self._render_header_and_telemetry()
            self._render_verdict()
            self._update_context_label()
            self._update_banner()
            self._update_status_bar()
            verdict = str(self.ab_report.get("verdict") or "NON CONCLUSIVO").upper()
            if _is_simulated_session(self.before_session) or _is_simulated_session(self.after_session):
                verdict = "SIMULAZIONE"
            self._finish_operation(f"A/B: {verdict}")
            return

        if evt in {"fix_applied", "rollback_done", "shader_done"}:
            result, probe = payload if isinstance(payload, tuple) and len(payload) == 2 else (payload, {})
            if isinstance(probe, dict):
                self._apply_probe_state(probe)
            labels = {
                "fix_applied": ("FIX REGISTRATO", "Modifica registrata"),
                "rollback_done": ("ROLLBACK COMPLETATO", "Rollback completato"),
                "shader_done": ("SHADER COMPLETATO", "Operazione shader completata"),
            }
            status_text, title = labels[evt]
            self._finish_operation(status_text)
            if isinstance(result, dict):
                summary = result.get("summary") or result.get("rollback_result") or result.get("message") or "Operazione completata."
                dry = bool(result.get("dry_run"))
                extra = "\n\nDRY-RUN: nessuna modifica reale è stata applicata." if dry else ""
                if result.get("tx_id"):
                    extra += f"\nTransazione: {result['tx_id']}"
                if not self._closing:
                    messagebox.showinfo(title, f"{summary}{extra}", parent=self.root)
            return

        if evt == "export_done":
            out_path = Path(payload)
            self._finish_operation("ZIP REDATTO ESPORTATO")
            if not self._closing and messagebox.askyesno(
                "Bundle diagnostico esportato",
                f"File creato:\n{out_path}\n\nÈ redatto, ma controllalo prima di condividerlo.\n"
                "Vuoi aprire la cartella che lo contiene?",
                parent=self.root,
            ):
                self._reveal_path(out_path)
            return

        if evt == "processes_done":
            self.known_processes = [item for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []
            names = sorted({str(item.get("name")) for item in self.known_processes if item.get("name")})
            self.proc_entry.configure(values=names)
            self._finish_operation(f"{len(names)} PROCESSI")
            self._show_process_dialog()
            return

        if evt == "running_games_done":
            payload = payload if isinstance(payload, dict) else {}
            self.known_processes = [
                item for item in payload.get("processes") or [] if isinstance(item, dict)
            ]
            self.known_running_games = [
                item for item in payload.get("games") or [] if isinstance(item, dict)
            ]
            names = sorted({str(item.get("name")) for item in self.known_processes if item.get("name")})
            self.proc_entry.configure(values=names)
            self._finish_operation(f"{len(self.known_running_games)} GIOCHI APERTI")
            self._show_running_games_dialog()
            return

        if evt == "games_done":
            self.known_games = [item for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []
            self._finish_operation(f"{len(self.known_games)} GIOCHI")
            self._show_games_dialog()
            return

        if evt == "anticheat_done":
            self.anticheat_report = payload if isinstance(payload, dict) else {}
            self._update_context_label()
            self._finish_operation("ANTI-CHEAT CONTROLLATO")
            self._show_anticheat_dialog()
            return

        if evt == "shader_state_done":
            self.shader_state = payload if isinstance(payload, dict) else {}
            self._finish_operation("SHADER CONTROLLATO")
            self._show_shader_dialog()
            return

        if evt == "profiles_done":
            profiles = [item for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []
            self._finish_operation(f"{len(profiles)} PROFILI")
            self._show_profiles_dialog(profiles)
            return

        # Evento sconosciuto: non lasciare mai l'app bloccata in busy.
        self._finish_operation("EVENTO SCONOSCIUTO")
        try:
            LOG_MANAGER.log_event(
                "stutterpulse.desktop", logging.WARNING,
                f"Evento worker sconosciuto ignorato: {evt}", {"event": evt},
            )
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Azioni utente
    # ------------------------------------------------------------------
    def _parse_duration(self) -> float:
        value = _finite_float(self.duration_var.get().strip())
        if value is None:
            value = DEFAULT_DURATION_SEC
        value = max(MIN_DURATION_SEC, min(MAX_DURATION_SEC, value))
        self.duration_var.set(str(int(round(value))))
        return float(round(value))

    def _selected_mode(self) -> str:
        return MODE_LABEL_TO_CODE.get(self.mode_var.get(), "simulated")

    def _on_process_selected(self) -> None:
        name = self.process_var.get().strip().lower()
        for game in self.known_games:
            exe = str(game.get("exe_name") or game.get("primary_exe") or game.get("executable") or "").lower()
            if exe and exe == name:
                self.selected_game = game
                self._update_context_label()
                self._render_workspace_state()
                return

    def _restart_as_admin(self) -> bool:
        """Riapre StutterPulse elevato tramite UAC; non eleva in silenzio."""
        if os.name != "nt":
            return False
        bat = BASE_DIR / "3_START_APP_ADMIN.bat"
        if not bat.is_file():
            return False
        try:
            result = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", str(bat), None, str(BASE_DIR), 1
            )
        except Exception:
            return False
        if int(result) <= 32:
            return False
        self.root.after(300, self._on_close)
        return True

    def _validated_capture_inputs(self) -> Optional[Tuple[float, str, Optional[str]]]:
        duration = self._parse_duration()
        mode = self._selected_mode()
        process_name, error = validate_process_name(self.process_var.get())
        if error:
            messagebox.showwarning("Processo non valido", error, parent=self.root)
            self.proc_entry.focus_set()
            return None
        if mode in {"real", "auto"} and not process_name:
            messagebox.showwarning(
                "Seleziona il processo del gioco",
                "Per una cattura reale o automatica indica il processo esatto del gioco, "
                "per esempio Cyberpunk2077.exe. Puoi sceglierlo con Giochi aperti o Tutti i processi.\n\n"
                "Senza processo, PresentMon potrebbe misurare un altro programma.",
                parent=self.root,
            )
            self.proc_entry.focus_set()
            return None
        if process_name and (mode == "real" or (mode == "auto" and self.pm_status.get("ready_for_real_capture"))):
            target = resolve_target_process(process_name)
            if target.get("found") is False:
                messagebox.showwarning(
                    "Gioco non trovato",
                    f"Non trovo {process_name} in esecuzione.\n\n"
                    "Apri il gioco, entra nella scena da misurare e poi premi Misura. "
                    "Se il gioco si è riavviato, scegli di nuovo il processo con Giochi aperti.",
                    parent=self.root,
                )
                self.proc_entry.focus_set()
                return None
        if mode == "real" and os.name == "nt" and not self.pm_status.get("is_admin"):
            choice = messagebox.askyesnocancel(
                "Serve Amministratore per la misura vera",
                "PresentMon usa il tracing ETW di Windows: senza Amministratore "
                "(o gruppo Performance Log Users) si chiude subito con codice 6 e non crea dati.\n\n"
                "Sì: riapri StutterPulse come Amministratore (Windows chiederà conferma UAC).\n"
                "No: prova comunque senza Amministratore.\n"
                "Annulla: non misurare.",
                icon="warning",
                parent=self.root,
            )
            if choice is None:
                return None
            if choice:
                if not self._restart_as_admin():
                    messagebox.showwarning(
                        "Riavvio non riuscito",
                        "Chiudi StutterPulse e avvia 3_START_APP_ADMIN.bat, poi accetta la richiesta UAC.",
                        parent=self.root,
                    )
                return None
        if mode == "real" and not self.pm_status.get("ready_for_real_capture"):
            reasons = self.pm_status.get("blocking_reasons") or []
            detail = "\n".join(f"- {reason}" for reason in reasons[:4]) if isinstance(reasons, list) else ""
            messagebox.showwarning(
                "PresentMon non è pronto",
                "La cattura reale non può partire in modo affidabile.\n\n"
                f"{detail or 'Controlla eseguibile PresentMon e privilegi amministratore.'}\n\n"
                "Puoi usare la simulazione per provare l'interfaccia, ma non misura il PC.",
                parent=self.root,
            )
            return None
        if mode == "auto" and not self.pm_status.get("ready_for_real_capture"):
            if not messagebox.askyesno(
                "Auto userà la simulazione",
                "PresentMon non risulta pronto: la modalità Auto potrebbe produrre dati simulati.\n\n"
                "Vuoi continuare sapendo che non sarà una misura reale del PC?",
                icon="warning",
                parent=self.root,
            ):
                return None
        if duration < RECOMMENDED_DURATION_SEC:
            warnings = capture_quality_warnings(duration)
            if not messagebox.askyesno(
                "Cattura breve",
                "\n".join(warnings)
                + "\n\nPer un confronto A/B usa almeno 30 s, stessa scena e stesse impostazioni. "
                "Vuoi continuare comunque?",
                icon="warning",
                parent=self.root,
            ):
                return None
        return duration, mode, process_name

    def _selected_game_path(self) -> Optional[str]:
        if not self.selected_game:
            return None
        for key in ("install_dir", "install_path", "game_dir", "path", "folder"):
            value = self.selected_game.get(key)
            if value:
                return str(value)
        exe_path = self.selected_game.get("exe_path") or self.selected_game.get("primary_exe_path")
        if exe_path:
            return str(Path(str(exe_path)).parent)
        return None

    def _diagnose_with_optional_context(self, session: Dict[str, Any], process_name: Optional[str]) -> Dict[str, Any]:
        game_dir = self._selected_game_path()
        # Non fornire al guard una lista costruita col solo processo del gioco:
        # verrebbe scambiata per l'elenco completo dei processi attivi. Con None
        # il guard usa lo snapshot reale (psutil) o dichiara i dati incompleti.
        diagnosis = _call_supported(
            diagnose_session,
            session,
            game_profile=self.selected_game,
            game_dir=game_dir,
            active_process_names=None,
        )
        if not isinstance(diagnosis, dict):
            diagnosis = {"headline": "Diagnosi non disponibile", "culprits": []}

        # Classificazione e anti-cheat sono integrazioni prudenti: se il core li
        # ha già prodotti non vengono ricalcolati; se mancano, si prova l'API.
        if not isinstance(diagnosis.get("classification"), dict):
            classify = _module_callable(_classifier_mod, "classify_stutter", "classify_session")
            if classify is not None:
                try:
                    classification = _call_supported(
                        classify,
                        session,
                        game_profile=self.selected_game,
                        anticheat_report=diagnosis.get("anticheat_guard") or self.anticheat_report,
                    )
                    if isinstance(classification, dict):
                        diagnosis["classification"] = classification
                except Exception:
                    diagnosis.setdefault("classification_error", "Classificazione non disponibile")
        if not isinstance(diagnosis.get("anticheat_guard"), dict):
            evaluate = _module_callable(_anticheat_mod, "evaluate_anticheat_safety", "evaluate_safety")
            if evaluate is not None:
                try:
                    report = _call_supported(
                        evaluate,
                        game_dir=game_dir,
                        target_app=process_name,
                        active_process_names=None,
                        game_profile=self.selected_game,
                    )
                    if isinstance(report, dict):
                        diagnosis["anticheat_guard"] = report
                except Exception:
                    diagnosis.setdefault("anticheat_error", "Controllo anti-cheat non disponibile")
        return diagnosis

    def _run_capture_worker(
        self,
        *,
        kind: str,
        duration: float,
        mode: str,
        process_name: Optional[str],
        cancel_event: threading.Event,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        scenario = "stutter_demo" if kind == "PRIMA" else "smooth_demo"
        session = _call_supported(
            self.capture_runner.run_capture,
            duration_sec=duration,
            mode=mode,
            process_name=process_name,
            simulated_scenario=scenario,
            session_label=f"desktop_{kind.lower()}",
            game_path=self._selected_game_path(),
            game_dir=self._selected_game_path(),
            game_profile=self.selected_game,
            cancel_event=cancel_event,
            stop_event=cancel_event,
        )
        if cancel_event.is_set():
            raise RuntimeError("Cattura annullata")
        if not isinstance(session, dict):
            raise RuntimeError("Il motore di cattura non ha restituito una sessione valida")
        diagnosis = self._diagnose_with_optional_context(session, process_name) if kind == "PRIMA" else {}
        return session, diagnosis

    def _begin_capture(self, kind: str, duration: float, mode: str, process_name: Optional[str]) -> None:
        simulated_expected = mode == "simulated" or (
            mode == "auto" and not self.pm_status.get("ready_for_real_capture")
        )
        chart = self.chart_before if kind == "PRIMA" else self.chart_after
        chart.set_waiting_message(
            f"{'Simulazione' if simulated_expected else 'Cattura'} {kind} in corso ({duration:.0f}s)...",
            simulated=simulated_expected,
        )
        self._capture_total_sec = duration
        self._capture_kind = kind
        self._capture_deadline = time.monotonic() + duration

        if kind == "PRIMA":
            def work(cancel_event: threading.Event) -> Any:
                return self._run_capture_worker(
                    kind=kind, duration=duration, mode=mode,
                    process_name=process_name, cancel_event=cancel_event,
                )
            self._start_worker("CATTURA PRIMA", work, "before_done", status_text=f"PRIMA: 0s / {duration:.0f}s")
            return

        before_ref = self.before_session or {}
        actives = self._active_transactions()
        latest_tx = actives[0] if actives else None

        def work_after(cancel_event: threading.Event) -> Any:
            after_session, _ = self._run_capture_worker(
                kind=kind, duration=duration, mode=mode,
                process_name=process_name, cancel_event=cancel_event,
            )
            full_tx = latest_tx
            if latest_tx and latest_tx.get("tx_id"):
                try:
                    loaded = self.fix_engine.load_transaction(str(latest_tx["tx_id"]))
                    if isinstance(loaded, dict):
                        full_tx = loaded
                except Exception:
                    full_tx = latest_tx
            ab = _call_supported(
                compare_before_after,
                before_ref,
                after_session,
                applied_tx=full_tx,
                save_to_disk=True,
            )
            if not isinstance(ab, dict):
                ab = {"verdict": "INCONCLUSIVE", "verdict_text": "Confronto non disponibile."}
            # Storico profilo solo per misure reali: una demo non deve diventare storia del gioco.
            if (
                self.selected_game
                and not _is_simulated_session(before_ref)
                and not _is_simulated_session(after_session)
            ):
                record = _module_callable(_profiles_mod, "record_ab_result", "record_result")
                if record is not None:
                    try:
                        game_id = str(
                            self.selected_game.get("game_id")
                            or self.selected_game.get("id")
                            or self.selected_game.get("name")
                            or process_name
                            or "gioco"
                        )
                        _call_supported(
                            record,
                            game_id,
                            ab,
                            fix_label=str((full_tx or {}).get("fix_name") or ""),
                            stutter_type=str((self.classification or {}).get("primary_type") or ""),
                            display_name=self.selected_game.get("name"),
                            exe_name=process_name or "",
                            install_dir=self._selected_game_path() or "",
                            anticheat_names=(self.anticheat_report or {}).get("detected_names"),
                        )
                    except Exception:
                        pass
            return after_session, ab, self._collect_probe_state()

        self._start_worker("CATTURA DOPO", work_after, "after_done", status_text=f"DOPO: 0s / {duration:.0f}s")

    def _start_capture_with_countdown(self, kind: str, duration: float, mode: str, process_name: Optional[str]) -> None:
        # Countdown solo quando può partire una misura reale: dà tempo di tornare nel gioco.
        needs_countdown = mode == "real" or (
            mode == "auto" and bool(self.pm_status.get("ready_for_real_capture"))
        )
        if not needs_countdown:
            self._begin_capture(kind, duration, mode, process_name)
            return
        self._pending_capture = lambda: self._begin_capture(kind, duration, mode, process_name)
        self._countdown_kind = kind
        self._countdown_remaining = REAL_CAPTURE_COUNTDOWN_SEC
        self._set_busy(True, f"PARTENZA {kind} TRA {self._countdown_remaining}s")
        chart = self.chart_before if kind == "PRIMA" else self.chart_after
        chart.set_waiting_message(
            f"Torna nel gioco: cattura {kind} tra {self._countdown_remaining} s. ANNULLA o Esc per fermare."
        )
        self._countdown_after_id = self.root.after(1000, self._countdown_tick)

    def _countdown_tick(self) -> None:
        if self._closing or not self._pending_capture:
            self._countdown_after_id = None
            return
        self._countdown_remaining -= 1
        if self._countdown_remaining > 0:
            self.status_right_var.set(f"PARTENZA TRA {self._countdown_remaining}s — TORNA NEL GIOCO")
            self._countdown_after_id = self.root.after(1000, self._countdown_tick)
            return
        pending = self._pending_capture
        self._pending_capture = None
        self._countdown_after_id = None
        self._countdown_kind = ""
        self._set_busy(False, "AVVIO CATTURA...")
        pending()

    def _on_capture_before(self) -> None:
        if self._busy or self._closing:
            return
        inputs = self._validated_capture_inputs()
        if inputs is None:
            return
        duration, mode, process_name = inputs
        self._start_capture_with_countdown("PRIMA", duration, mode, process_name)

    def _on_capture_after(self) -> None:
        if self._busy or self._closing:
            return
        if not self.before_session:
            messagebox.showinfo(
                "Esegui prima PRIMA",
                "Fai prima la misura iniziale nella stessa scena "
                "e con le stesse impostazioni che userai per DOPO.",
                parent=self.root,
            )
            return
        inputs = self._validated_capture_inputs()
        if inputs is None:
            return
        duration, mode, process_name = inputs
        before = self.before_session
        before_duration = _finite_float(before.get("duration_sec"))
        before_process = str(before.get("process_name") or before.get("selected_app") or "")
        mismatches: List[str] = []
        if before_duration and abs(before_duration - duration) > max(2.0, before_duration * 0.15):
            mismatches.append(f"durata diversa ({before_duration:.0f}s contro {duration:.0f}s)")
        if before_process and process_name and before_process.lower() != process_name.lower():
            mismatches.append(f"processo diverso ({before_process} contro {process_name})")
        if _is_simulated_session(before) != (mode == "simulated"):
            mismatches.append("una cattura è simulata e l'altra no")
        if mismatches and not messagebox.askyesno(
            "Confronto potenzialmente non comparabile",
            "PRIMA e DOPO differiscono per: " + "; ".join(mismatches) + ".\n\n"
            "Il risultato potrebbe essere non conclusivo. Vuoi continuare comunque?",
            icon="warning",
            parent=self.root,
        ):
            return
        if not self._active_transactions() and not _is_simulated_session(before):
            if not messagebox.askyesno(
                "Nessuna modifica reale attiva",
                "Non risulta una modifica reale attiva da verificare. Puoi comunque misurare "
                "la variabilità naturale, ma non attribuire differenze a un fix.\n\nContinuare?",
                icon="warning",
                parent=self.root,
            ):
                return
        self._start_capture_with_countdown("DOPO", duration, mode, process_name)

    def _fix_is_allowed_by_anticheat(self, fix_id: str, params: Dict[str, Any]) -> Tuple[bool, str]:
        """Fail-closed per azioni invasive quando il guard è disponibile/rosso."""
        invasive = any(token in fix_id.lower() for token in ("suspend", "priority", "shader", "scskiller", "inject", "hook"))
        guard = self.anticheat_report or (self.diagnosis or {}).get("anticheat_guard")
        is_allowed = _module_callable(_anticheat_mod, "is_fix_allowed")
        if is_allowed is not None and isinstance(guard, dict) and guard:
            try:
                result = _call_supported(is_allowed, fix_id, params, guard)
                if isinstance(result, dict):
                    return bool(result.get("allowed")), str(result.get("reason") or result.get("message") or "")
                return bool(result), ""
            except Exception:
                if invasive:
                    return False, "Il controllo anti-cheat non è riuscito: azione invasiva bloccata per prudenza."
        if isinstance(guard, dict):
            light = str(guard.get("traffic_light") or guard.get("risk_level") or "").upper()
            if invasive and light in {"RED", "HIGH", "BLOCKED"}:
                return False, "Anti-cheat rilevato o rischio alto: azione invasiva bloccata."
            if invasive and light in {"", "UNKNOWN", "YELLOW", "MEDIUM"}:
                return False, (
                    "Stato anti-cheat non verificato: esegui il controllo ANTI-CHEAT e, "
                    "se il gioco lo usa, non sospendere processi né precompilare shader con tool esterni."
                )
        elif invasive:
            return False, "Stato anti-cheat sconosciuto: azione invasiva bloccata finché non lo verifichi."
        return True, ""

    def _apply_fix_in_worker(self, fix_id: str, params: Dict[str, Any], dry_run: bool) -> None:
        def work(_cancel: threading.Event) -> Any:
            tx = _call_supported(
                self.fix_engine.apply_fix,
                fix_id=fix_id,
                params=params,
                dry_run=dry_run,
                anticheat_report=self.anticheat_report or (self.diagnosis or {}).get("anticheat_guard"),
                guard_report=self.anticheat_report or (self.diagnosis or {}).get("anticheat_guard"),
                game_profile=self.selected_game,
                target_app=self.process_var.get().strip() or None,
                target_process=self.process_var.get().strip() or None,
                user_confirmed=True,
            )
            return tx, self._collect_probe_state()

        self._start_worker(
            "SIMULAZIONE FIX" if dry_run else "APPLICAZIONE FIX REALE",
            work,
            "fix_applied",
            status_text="DRY-RUN FIX..." if dry_run else "APPLICAZIONE FIX...",
        )

    def _on_apply_row_action(self, item: Dict[str, Any]) -> None:
        if self._busy or self._closing:
            return
        rf = item.get("recommended_fix") if isinstance(item.get("recommended_fix"), dict) else {}
        fix_id = str(rf.get("fix_id") or "")
        params = dict(rf.get("params") or {}) if isinstance(rf.get("params"), dict) else {}
        auto = bool(rf.get("auto_applicable", False))
        dry_run = bool(self.dry_run_var.get())

        if "shader" in fix_id.lower() or "scskiller" in fix_id.lower():
            self._on_shader_tools()
            return

        if auto and fix_id in AVAILABLE_FIXES:
            allowed, reason = self._fix_is_allowed_by_anticheat(fix_id, params)
            if not allowed:
                messagebox.showwarning("Azione bloccata per sicurezza", reason, parent=self.root)
                return
            if self._active_transactions() and not dry_run:
                messagebox.showwarning(
                    "Una modifica è già attiva",
                    "Per attribuire correttamente l'effetto, applica una sola modifica alla volta. "
                    "Esegui DOPO oppure fai rollback prima di applicarne un'altra.",
                    parent=self.root,
                )
                return
            evidence = item.get("evidence") if isinstance(item.get("evidence"), list) else []
            counter = item.get("counter_evidence") if isinstance(item.get("counter_evidence"), list) else []
            mode_txt = (
                "Protezione attiva: nessuna modifica reale"
                if dry_run else
                "DRY-RUN OFF: modifica REALE, con backup e rollback"
            )
            details = (
                f"Ipotesi: {item.get('title')}\n"
                f"Indice euristico: {item.get('confidence', '--')} (non è una probabilità)\n\n"
                f"Azione: {rf.get('title')}\n"
                f"Motivo: {rf.get('why')}\n"
                f"Modalità: {mode_txt}\n"
            )
            if evidence:
                details += "\nEvidenza:\n" + "\n".join(f"- {entry}" for entry in evidence[:4])
            if counter:
                details += "\nControevidenze:\n" + "\n".join(f"- {entry}" for entry in counter[:3])
            details += "\n\nApplicare questa singola modifica?"
            if not messagebox.askyesno(
                "Conferma fix reversibile",
                details,
                icon="warning" if not dry_run else "question",
                parent=self.root,
            ):
                return
            self._apply_fix_in_worker(fix_id, params, dry_run)
            return

        if fix_id == "manual_free_disk_space":
            if messagebox.askyesno(
                "Azione manuale: spazio disco",
                f"{item.get('title')}\n\n"
                "Liberare spazio può aiutare cache e aggiornamenti, ma non garantisce la fine dello stutter. "
                "Non eliminare file di sistema o cartelle che non riconosci.\n\n"
                "Aprire le impostazioni Archiviazione di Windows?",
                parent=self.root,
            ) and os.name == "nt":
                try:
                    os.startfile("ms-settings:storagesense")  # type: ignore[attr-defined]
                except Exception:
                    pass
            return

        if fix_id == "set_gpu_high_perf_for_app":
            self._open_gpu_routing_dialog(dry_run)
            return

        self._show_hypothesis_details_dialog(item)

    def _make_dialog(self, title: str, width: int = 720, height: int = 460) -> tk.Toplevel:
        win = tk.Toplevel(self.root)
        win.title(title)
        win.configure(bg=PALETTE["surface"])
        win.transient(self.root)
        try:
            self.root.update_idletasks()
            root_w = int(self.root.winfo_width())
            root_h = int(self.root.winfo_height())
            screen_w = int(self.root.winfo_screenwidth())
            screen_h = int(self.root.winfo_screenheight())
            root_x = int(self.root.winfo_rootx())
            root_y = int(self.root.winfo_rooty())
            if root_w <= 1 or root_h <= 1:
                raise ValueError("root geometry not ready")
        except Exception:
            root_w, root_h, screen_w, screen_h, root_x, root_y = 960, 600, 1366, 768, 0, 0
        width, height, x, y = dark_dialog_geometry(
            width, height, root_w, root_h, root_x, root_y, screen_w, screen_h,
        )
        win.minsize(min(width, 520), min(height, 340))
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.bind("<Escape>", lambda _e: win.destroy())
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        return win

    def _show_hypothesis_details_dialog(self, item: Dict[str, Any]) -> tk.Toplevel:
        """Dettagli ipotesi dark, centrati e scrollabili (niente messagebox)."""
        existing = getattr(self, "_hypothesis_details_dialog", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.destroy()
        except Exception:
            pass

        rf = item.get("recommended_fix") if isinstance(item.get("recommended_fix"), dict) else {}
        evidence = item.get("evidence") if isinstance(item.get("evidence"), list) else []
        counter = item.get("counter_evidence") if isinstance(item.get("counter_evidence"), list) else []
        if not counter and isinstance(item.get("counterevidence"), list):
            counter = item["counterevidence"]
        sections = [
            self._tr("heuristic_index_note", value=item.get("confidence", "--")),
        ]
        if evidence:
            sections.append(
                f"{self._tr('evidence_heading')}\n" +
                "\n".join(f"• {entry}" for entry in evidence)
            )
        if counter:
            sections.append(
                f"{self._tr('counterevidence_heading')}\n" +
                "\n".join(f"• {entry}" for entry in counter)
            )
        if rf.get("title"):
            action = f"{self._tr('suggested_action')}: {rf['title']}"
            if rf.get("why"):
                action += f"\n{rf['why']}"
            sections.append(action)
        body_text = "\n\n".join(sections)
        heading = str(item.get("title") or item.get("short_name") or self._tr("hypothesis_details"))

        win = self._make_dialog(self._tr("hypothesis_details"), 760, 560)
        self._hypothesis_details_dialog = win
        win.configure(bg=PALETTE["panel_bg"])
        win.resizable(True, True)
        try:
            win.grab_set()
        except Exception:
            pass

        outer = tk.Frame(
            win, bg=PALETTE["panel_bg"], padx=18, pady=16,
            highlightthickness=1, highlightbackground=PALETTE["border"],
        )
        outer.pack(fill="both", expand=True)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(2, weight=1)

        eyebrow = tk.Label(
            outer, text=self._tr("hypothesis_details").upper(),
            bg=PALETTE["panel_bg"], fg=PALETTE["cyan"],
            font=("Segoe UI", 8, "bold"), anchor="w",
        )
        eyebrow.grid(row=0, column=0, sticky="ew")
        heading_label = tk.Label(
            outer, text=heading, bg=PALETTE["panel_bg"], fg=PALETTE["text"],
            font=("Segoe UI", 14, "bold"), anchor="w", justify="left",
            wraplength=680,
        )
        heading_label.grid(row=1, column=0, sticky="ew", pady=(4, 12))

        text_frame = tk.Frame(
            outer, bg=PALETTE["recessed"], highlightthickness=1,
            highlightbackground=PALETTE["border"],
        )
        text_frame.grid(row=2, column=0, sticky="nsew")
        text_frame.grid_columnconfigure(0, weight=1)
        text_frame.grid_rowconfigure(0, weight=1)
        details = tk.Text(
            text_frame, wrap="word", bg=PALETTE["recessed"],
            fg=PALETTE["text"], insertbackground=PALETTE["text"],
            selectbackground=PALETTE["panel_alt"], selectforeground=PALETTE["text"],
            font=("Segoe UI", 10), relief="flat", bd=0,
            padx=14, pady=12, spacing1=2, spacing3=6,
            highlightthickness=0, takefocus=True,
        )
        details.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            text_frame, orient="vertical", command=details.yview,
            style="StutterPulse.Vertical.TScrollbar",
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        details.configure(yscrollcommand=scrollbar.set)
        details.insert("1.0", body_text)
        details.configure(state="disabled")

        footer = tk.Frame(outer, bg=PALETTE["panel_bg"])
        footer.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        close_button = FlatButton(
            footer, text=self._tr("close"), command=win.destroy,
            bg=PALETTE["btn_prima"], fg="#ffffff",
            hover_bg=PALETTE["btn_prima_hover"], border_color=PALETTE["accent"],
            font=("Segoe UI", 9, "bold"), padx=22, pady=7,
        )
        close_button.pack(side="right")

        def _resize_heading(event: Any) -> None:
            try:
                heading_label.configure(wraplength=max(240, int(event.width) - 4))
            except Exception:
                pass

        outer.bind("<Configure>", _resize_heading)
        for sequence in ("<Escape>", "<Return>", "<KP_Enter>"):
            win.bind(sequence, lambda _e: win.destroy())
            details.bind(sequence, lambda _e: win.destroy())
            close_button.bind(sequence, lambda _e: win.destroy())
        win.after_idle(close_button.focus_set)
        return win

    def _open_gpu_routing_dialog(self, dry_run: bool) -> None:
        if self._busy:
            return
        win = self._make_dialog("Preferenza GPU per un gioco", 680, 300)
        win.resizable(True, False)
        frame = tk.Frame(win, bg=PALETTE["surface"], padx=16, pady=14)
        frame.pack(fill="both", expand=True)
        tk.Label(
            frame,
            text=(
                "Scegli l'eseguibile del gioco. La preferenza GPU di Windows è reversibile, "
                "ma va applicata solo se hai verificato che il gioco usa la GPU sbagliata."
            ),
            bg=PALETTE["surface"], fg=PALETTE["text"], font=FONT_UI,
            justify="left", wraplength=630,
        ).pack(anchor="w", pady=(0, 10))
        initial = ""
        if self.selected_game:
            initial = str(self.selected_game.get("exe_path") or self.selected_game.get("primary_exe_path") or "")
        path_var = tk.StringVar(value=initial)
        row = tk.Frame(frame, bg=PALETTE["surface"])
        row.pack(fill="x", pady=(0, 12))
        entry = tk.Entry(
            row, textvariable=path_var, bg=PALETTE["input_bg"], fg=PALETTE["text"],
            relief="flat", highlightthickness=2, highlightbackground=PALETTE["border"],
            highlightcolor=PALETTE["btn_prima"], font=FONT_MONO_SMALL,
        )
        entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))

        def browse() -> None:
            chosen = filedialog.askopenfilename(
                parent=win,
                title="Scegli eseguibile del gioco",
                filetypes=[("Eseguibile Windows", "*.exe")],
            )
            if chosen:
                path_var.set(chosen)

        FlatButton(row, text="SFOGLIA...", command=browse, padx=8, pady=3).pack(side="left")
        buttons = tk.Frame(frame, bg=PALETTE["surface"])
        buttons.pack(fill="x", side="bottom")

        def open_windows_graphics() -> None:
            if os.name == "nt":
                try:
                    os.startfile("ms-settings:display-advancedgraphics")  # type: ignore[attr-defined]
                except Exception:
                    pass

        FlatButton(buttons, text="IMPOSTAZIONI WINDOWS", command=open_windows_graphics, padx=10, pady=4).pack(side="left")
        FlatButton(buttons, text="ANNULLA", command=win.destroy, padx=10, pady=4).pack(side="right", padx=(8, 0))

        def apply_gpu() -> None:
            exe = path_var.get().strip().strip('"')
            path = Path(exe)
            if not exe or path.suffix.lower() != ".exe" or not path.is_file():
                messagebox.showwarning("Eseguibile non valido", "Scegli un file .exe esistente.", parent=win)
                entry.focus_set()
                return
            mode = "DRY-RUN: nessuna modifica reale." if dry_run else "MODIFICA REALE con backup e rollback."
            if not messagebox.askyesno(
                "Conferma preferenza GPU",
                f"Impostare la GPU ad alte prestazioni per {path.name}?\n\n{mode}",
                icon="warning" if not dry_run else "question",
                parent=win,
            ):
                return
            win.destroy()
            self._apply_fix_in_worker("set_gpu_high_perf_for_app", {"exe_path": str(path)}, dry_run)

        FlatButton(
            buttons, text="APPLICA", command=apply_gpu,
            bg=PALETTE["btn_prima"], fg="#ffffff", hover_bg=PALETTE["btn_prima_hover"],
            padx=12, pady=4,
        ).pack(side="right")
        entry.focus_set()
        win.grab_set()

    def _on_rollback_click(self) -> None:
        if self._busy or self._closing:
            return
        actives = self._active_transactions()
        if not actives:
            messagebox.showinfo("Nessun rollback", "Non risulta una modifica reale attiva.", parent=self.root)
            return
        latest = actives[0]
        suspended = _transaction_suspends_process(latest)
        if not messagebox.askyesno(
            "Conferma rollback",
            f"Ripristinare lo stato precedente a:\n{latest.get('fix_name') or latest.get('fix_id') or 'modifica'}?\n\n"
            + ("Il processo in pausa verrà ripreso se l'identità corrisponde ancora.\n\n" if suspended else "")
            + "Se il rollback non riesce completamente, StutterPulse lo segnalerà e conserverà la transazione.",
            icon="warning",
            parent=self.root,
        ):
            return
        self._start_rollback_worker()

    def _start_rollback_worker(self) -> bool:
        def work(_cancel: threading.Event) -> Any:
            rollback = getattr(self.fix_engine, "rollback_last", None)
            if not callable(rollback):
                raise RuntimeError("Rollback non disponibile nel motore fix")
            result = _call_supported(rollback)
            return result, self._collect_probe_state()

        return self._start_worker(
            "ROLLBACK", work, "rollback_done", status_text="ROLLBACK IN CORSO..."
        )

    def _on_export_zip(self) -> None:
        if self._busy or self._closing:
            return
        default_name = (
            f"StutterPulse_Debug_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}_"
            f"{uuid.uuid4().hex[:6]}.zip"
        )
        chosen = filedialog.asksaveasfilename(
            parent=self.root,
            title="Esporta bundle diagnostico redatto",
            initialdir=str(LOGS_DIR),
            initialfile=default_name,
            defaultextension=".zip",
            filetypes=[("Archivio ZIP", "*.zip")],
        )
        if not chosen:
            return
        if not messagebox.askyesno(
            "Bundle redatto",
            "Lo ZIP contiene riepiloghi, eventi e crash redatti. Non dovrebbe contenere "
            "log grezzi, percorsi utente, argv, variabili locali o segreti.\n\n"
            "Controllalo comunque prima di condividerlo. Creare il file?",
            parent=self.root,
        ):
            return
        before, after, diagnosis, ab = self.before_session, self.after_session, self.diagnosis, self.ab_report

        def work(_cancel: threading.Event) -> str:
            out = create_desktop_debug_bundle(
                fix_engine=self.fix_engine,
                before_session=before,
                after_session=after,
                diagnosis=diagnosis,
                ab_report=ab,
                dest_path=Path(chosen),
            )
            return str(out)

        self._start_worker("ESPORTAZIONE ZIP", work, "export_done", status_text="ESPORTAZIONE ZIP...")

    # ------------------------------------------------------------------
    # Processi, giochi, anti-cheat, shader e profili (API opzionali)
    # ------------------------------------------------------------------
    def _collect_processes(self, include_cmdline: bool = False) -> List[Dict[str, Any]]:
        """Raccoglie processi in worker.

        La cmdline serve solo al rilevamento giochi (es. Minecraft Java) e
        viene rimossa prima di conservare/mostrare l'elenco processi.
        """
        processes: List[Dict[str, Any]] = []
        if _psutil is not None:
            attrs = ["pid", "name", "exe", "memory_info"]
            if include_cmdline:
                attrs.append("cmdline")
            try:
                for proc in _psutil.process_iter(attrs):
                    try:
                        info = proc.info
                        name = str(info.get("name") or "").strip()
                        if not name:
                            continue
                        memory_mb = None
                        memory_info = info.get("memory_info")
                        if memory_info is not None:
                            memory_mb = round(float(memory_info.rss) / (1024 * 1024), 1)
                        exe_path = str(info.get("exe") or "")
                        item: Dict[str, Any] = {
                            "pid": info.get("pid"),
                            "name": name,
                            "process_name": name,
                            "exe_path": exe_path,
                            "icon_path": exe_path,
                            "memory_mb": memory_mb,
                        }
                        if include_cmdline:
                            cmdline = info.get("cmdline") or []
                            item["cmdline"] = [str(part) for part in cmdline] if isinstance(cmdline, (list, tuple)) else str(cmdline)
                        processes.append(item)
                    except Exception:
                        continue
            except Exception:
                processes = []
        if not processes:
            # Fallback dai campioni/snapshot, senza inventare processi.
            raw = self.static_snapshot.get("processes") or self.static_snapshot.get("top_processes") or []
            if isinstance(raw, list):
                for item in raw:
                    if isinstance(item, dict) and item.get("name"):
                        copied = dict(item)
                        copied.setdefault("process_name", copied.get("name"))
                        copied.setdefault("exe_path", copied.get("exe") or "")
                        copied.setdefault("icon_path", copied.get("exe_path") or "")
                        if not include_cmdline:
                            copied.pop("cmdline", None)
                            copied.pop("_cmdline", None)
                        processes.append(copied)
                    elif isinstance(item, str):
                        processes.append({
                            "name": item, "process_name": item,
                            "exe_path": "", "icon_path": "", "memory_mb": None,
                        })
        processes.sort(key=lambda item: (str(item.get("name", "")).lower(), int(item.get("pid") or 0)))
        return processes[:1500]

    @staticmethod
    def _sanitize_processes(processes: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        clean: List[Dict[str, Any]] = []
        for process in processes or []:
            if not isinstance(process, dict):
                continue
            item = dict(process)
            item.pop("cmdline", None)
            item.pop("_cmdline", None)
            clean.append(item)
        return clean

    def _on_open_games(self) -> None:
        if self._busy or self._closing:
            return

        def work(_cancel: threading.Event) -> Dict[str, Any]:
            processes = self._collect_processes(include_cmdline=True)
            games = detect_running_games_with_fallback(processes)
            return {
                "processes": self._sanitize_processes(processes),
                "games": games,
            }

        self._start_worker(
            "GIOCHI APERTI", work, "running_games_done",
            status_text=self._tr("searching_games"),
        )

    def _on_list_processes(self) -> None:
        if self._busy or self._closing:
            return
        self._start_worker(
            "TUTTI I PROCESSI",
            lambda _cancel: self._sanitize_processes(self._collect_processes()),
            "processes_done",
            status_text=self._tr("reading_processes"),
        )

    # --- Icone processo: estrazione in thread, PhotoImage solo in UI ---
    def _queue_icon_fetch(self, paths: Iterable[str], on_ready: Callable[[str], None]) -> None:
        missing: List[str] = []
        for path in dict.fromkeys(str(p) for p in paths if p):
            if path in self._process_icon_png_cache:
                on_ready(path)
            else:
                self._icon_callbacks.setdefault(path, []).append(on_ready)
                if path not in self._icon_fetch_inflight:
                    self._icon_fetch_inflight.add(path)
                    missing.append(path)
        if missing:
            def fetch() -> None:
                for path in missing:
                    self._icon_result_queue.put((path, fetch_process_icon_png(path, 24)))

            threading.Thread(target=fetch, daemon=True, name="StutterPulse-Icone").start()
        if self._icon_callbacks and not self._icon_poll_scheduled:
            self._icon_poll_scheduled = True
            try:
                self.root.after(40, self._poll_icon_results)
            except Exception:
                self._icon_poll_scheduled = False

    def _poll_icon_results(self) -> None:
        self._icon_poll_scheduled = False
        if self._closing:
            return
        for _ in range(80):
            try:
                path, png = self._icon_result_queue.get_nowait()
            except queue.Empty:
                break
            self._process_icon_png_cache[path] = png
            self._icon_fetch_inflight.discard(path)
            for callback in self._icon_callbacks.pop(path, []):
                try:
                    callback(path)
                except Exception:
                    pass
        if self._icon_callbacks:
            self._icon_poll_scheduled = True
            self.root.after(40, self._poll_icon_results)

    def _make_icon_label(
        self, parent: tk.Widget, item: Dict[str, Any], bg: str,
    ) -> tk.Frame:
        name = str(item.get("name") or item.get("process_name") or "?").strip()
        initial = next((ch.upper() for ch in name if ch.isalnum()), "•")
        box = tk.Frame(
            parent, width=36, height=36, bg=PALETTE["panel_alt"],
            highlightthickness=1, highlightbackground=PALETTE["border"],
        )
        box.pack_propagate(False)
        label = tk.Label(
            box, text=initial, bg=PALETTE["panel_alt"], fg=PALETTE["teal"],
            font=("Segoe UI", 12, "bold"), anchor="center",
        )
        label.pack(fill="both", expand=True, padx=2, pady=2)
        path = str(item.get("icon_path") or item.get("exe_path") or "")
        if not path:
            return box

        def apply_icon(icon_path: str) -> None:
            if icon_path != path or not label.winfo_exists():
                return
            png = self._process_icon_png_cache.get(path)
            if not png:
                return
            try:
                image = self._process_icon_image_cache.get(path)
                if image is None:
                    image = tk.PhotoImage(data=png)
                    self._process_icon_image_cache[path] = image
                label.configure(image=image, text="")
                # Riferimento esplicito oltre alla cache dell'app.
                label._sp_icon_image = image  # type: ignore[attr-defined]
            except Exception:
                pass

        self._queue_icon_fetch([path], apply_icon)
        return box

    def _selection_details(self, item: Dict[str, Any], kind: str) -> str:
        parts: List[str] = []
        process_name = str(item.get("process_name") or "")
        display_name = str(item.get("name") or "")
        if process_name and process_name.lower() != display_name.lower():
            parts.append(process_name)
        if item.get("pid") is not None:
            parts.append(f"PID {item['pid']}")
        memory = _finite_float(item.get("memory_mb"), None)
        if memory is not None:
            parts.append(f"{memory:.0f} MB" if memory >= 100 else f"{memory:.1f} MB")
        if kind == "running":
            reason = str(item.get("reason") or "").strip()
            if reason:
                reason_map = {
                    "Gioco aperto rilevato": self._tr("open_game_reason"),
                    "Processo di gioco noto": self._tr("open_game_reason"),
                    "Minecraft rilevato dal processo Java": self._tr("minecraft_java_reason"),
                }
                parts.append(reason_map.get(reason, reason))
        elif kind == "installed":
            for key in ("launcher", "source", "engine"):
                if item.get(key):
                    parts.append(str(item[key]))
        return "  ·  ".join(parts) or self._tr("process_detected")

    def _show_selection_dialog(
        self,
        *,
        title: str,
        subtitle: str,
        items: List[Dict[str, Any]],
        kind: str,
        empty_text: str,
        on_choose: Callable[[Dict[str, Any]], None],
        secondary_buttons: Optional[List[Tuple[str, Callable[[tk.Toplevel], None]]]] = None,
    ) -> None:
        win = self._make_dialog(title, 780, 560)
        frame = tk.Frame(win, bg=PALETTE["surface"], padx=16, pady=14)
        frame.pack(fill="both", expand=True)
        tk.Label(
            frame, text=title, bg=PALETTE["surface"], fg=PALETTE["text"],
            font=("Segoe UI", 14, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            frame, text=subtitle, bg=PALETTE["surface"], fg=PALETTE["text_muted"],
            font=("Segoe UI", 9), justify="left", anchor="w", wraplength=720,
        ).pack(fill="x", pady=(3, 12))

        search_row = tk.Frame(frame, bg=PALETTE["surface"])
        search_row.pack(fill="x", pady=(0, 10))
        tk.Label(
            search_row, text=self._tr("search"), bg=PALETTE["surface"], fg=PALETTE["text_muted"],
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", padx=(0, 8))
        search_var = tk.StringVar()
        search = tk.Entry(
            search_row, textvariable=search_var, bg=PALETTE["input_bg"], fg=PALETTE["text"],
            insertbackground=PALETTE["text"], relief="flat", highlightthickness=2,
            highlightbackground=PALETTE["border"], highlightcolor=PALETTE["cyan"],
            font=("Segoe UI", 10),
        )
        search.pack(side="left", fill="x", expand=True, ipady=6)
        count_lbl = tk.Label(
            search_row, text="", bg=PALETTE["surface"], fg=PALETTE["text_muted"],
            font=("Segoe UI", 8), width=18, anchor="e",
        )
        count_lbl.pack(side="left", padx=(10, 0))

        list_wrap = tk.Frame(
            frame, bg=PALETTE["panel_bg"], highlightthickness=1,
            highlightbackground=PALETTE["border"],
        )
        list_wrap.pack(fill="both", expand=True)
        canvas = tk.Canvas(list_wrap, bg=PALETTE["panel_bg"], highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(
            list_wrap, orient="vertical", command=canvas.yview,
            style="StutterPulse.Vertical.TScrollbar",
        )
        inner = tk.Frame(canvas, bg=PALETTE["panel_bg"])
        inner_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(inner_id, width=e.width))

        state: Dict[str, Any] = {
            "visible": [], "rows": [], "selected": 0, "after": None,
        }
        max_rows = 180

        def paint_selection() -> None:
            for idx, row in enumerate(state["rows"]):
                bg = PALETTE["panel_alt"] if idx == state["selected"] else PALETTE["panel_bg"]
                border = PALETTE["cyan"] if idx == state["selected"] else PALETTE["border_soft"]
                try:
                    row.configure(bg=bg, highlightbackground=border)
                    for child in row.winfo_children():
                        if isinstance(child, tk.Frame):
                            child.configure(bg=bg)
                            for grandchild in child.winfo_children():
                                if isinstance(grandchild, tk.Label) and not getattr(grandchild, "_sp_icon_image", None):
                                    # Non toccare il riquadro icona/monogramma.
                                    if grandchild.cget("text") and len(str(grandchild.cget("text"))) > 1:
                                        grandchild.configure(bg=bg)
                        elif isinstance(child, tk.Label) and len(str(child.cget("text"))) > 1:
                            child.configure(bg=bg)
                except Exception:
                    pass

        def select_index(index: int, *, scroll: bool = False) -> None:
            if not state["rows"]:
                return
            state["selected"] = max(0, min(index, len(state["rows"]) - 1))
            paint_selection()
            if scroll:
                try:
                    row = state["rows"][state["selected"]]
                    total = max(1, inner.winfo_height())
                    canvas.yview_moveto(max(0.0, min(1.0, row.winfo_y() / total)))
                except Exception:
                    pass

        def choose(_event: Any = None) -> None:
            visible = state["visible"]
            if not visible:
                return
            item = visible[state["selected"]]
            win.destroy()
            on_choose(item)

        def bind_row(widget: tk.Widget, index: int) -> None:
            widget.bind("<Button-1>", lambda _e, i=index: select_index(i))
            widget.bind("<Double-Button-1>", lambda _e, i=index: (select_index(i), choose()))
            widget.bind("<MouseWheel>", on_mousewheel)
            widget.bind("<Button-4>", on_mousewheel)
            widget.bind("<Button-5>", on_mousewheel)
            for child in widget.winfo_children():
                bind_row(child, index)

        def on_mousewheel(event: Any) -> None:
            delta = int(getattr(event, "delta", 0) or 0)
            if delta:
                canvas.yview_scroll(int(-delta / 120) or (-1 if delta > 0 else 1), "units")
            elif getattr(event, "num", None) == 4:
                canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(1, "units")

        canvas.bind("<MouseWheel>", on_mousewheel)
        canvas.bind("<Button-4>", on_mousewheel)
        canvas.bind("<Button-5>", on_mousewheel)
        inner.bind("<MouseWheel>", on_mousewheel)

        def render() -> None:
            state["after"] = None
            for child in inner.winfo_children():
                child.destroy()
            query = search_var.get().strip().lower()
            filtered = []
            for item in items:
                haystack = " ".join(str(item.get(key) or "") for key in (
                    "name", "process_name", "pid", "launcher", "source", "engine",
                )).lower()
                if not query or query in haystack:
                    filtered.append(item)
            visible = filtered[:max_rows]
            state["visible"] = visible
            state["rows"] = []
            state["selected"] = 0
            if len(filtered) > max_rows:
                count_lbl.configure(text=f"{len(filtered)} · primi {max_rows}")
            else:
                count_lbl.configure(text=self._tr("results", count=len(filtered)))
            select_button.configure(state="normal" if visible else "disabled")

            if not visible:
                empty = tk.Frame(inner, bg=PALETTE["panel_bg"], padx=24, pady=36)
                empty.pack(fill="both", expand=True)
                pulse = tk.Canvas(empty, width=72, height=28, bg=PALETTE["panel_bg"],
                                  highlightthickness=0, bd=0)
                pulse.pack()
                pulse.create_line(2, 16, 24, 16, 32, 16, 40, 4, 49, 24, 56, 16, 70, 16,
                                  fill=PALETTE["accent"], width=2.5,
                                  capstyle="round", joinstyle="round")
                tk.Label(
                    empty,
                    text=empty_text if not query else self._tr("no_search_results"),
                    bg=PALETTE["panel_bg"], fg=PALETTE["text"],
                    font=("Segoe UI", 11, "bold"), justify="center", wraplength=560,
                ).pack(pady=(8, 0))
                return

            for idx, item in enumerate(visible):
                row = tk.Frame(
                    inner, bg=PALETTE["panel_bg"], padx=12, pady=8,
                    highlightthickness=1, highlightbackground=PALETTE["border_soft"],
                )
                row.pack(fill="x", padx=8, pady=(8 if idx == 0 else 0, 6))
                icon = self._make_icon_label(row, item, PALETTE["panel_bg"])
                icon.pack(side="left", padx=(0, 12))
                texts = tk.Frame(row, bg=PALETTE["panel_bg"])
                texts.pack(side="left", fill="x", expand=True)
                tk.Label(
                    texts, text=str(item.get("name") or item.get("process_name") or self._tr("process_detected")),
                    bg=PALETTE["panel_bg"], fg=PALETTE["text"],
                    font=("Segoe UI", 10, "bold"), anchor="w",
                ).pack(fill="x")
                tk.Label(
                    texts, text=self._selection_details(item, kind),
                    bg=PALETTE["panel_bg"], fg=PALETTE["text_muted"],
                    font=("Segoe UI", 8), anchor="w",
                ).pack(fill="x", pady=(2, 0))
                state["rows"].append(row)
                bind_row(row, idx)
            paint_selection()
            canvas.yview_moveto(0)

        def schedule_render(*_args: Any) -> None:
            if state["after"]:
                try:
                    win.after_cancel(state["after"])
                except Exception:
                    pass
            state["after"] = win.after(120, render)

        buttons = tk.Frame(frame, bg=PALETTE["surface"])
        buttons.pack(fill="x", pady=(12, 0))
        for label, callback in secondary_buttons or []:
            FlatButton(
                buttons, text=label,
                command=lambda cb=callback: cb(win),
                bg=PALETTE["btn_neutral"], fg=PALETTE["text"],
                hover_bg=PALETTE["btn_neutral_hover"], border_color=PALETTE["border"],
                font=("Segoe UI", 8, "bold"), padx=10, pady=6,
            ).pack(side="left", padx=(0, 8))
        select_button = FlatButton(
            buttons, text=self._tr("select"), command=choose,
            bg=PALETTE["accent"], fg="#ffffff", hover_bg=PALETTE["accent_hover"],
            border_color=PALETTE["accent"], font=("Segoe UI", 9, "bold"), padx=14, pady=6,
        )
        select_button.pack(side="right")
        FlatButton(
            buttons, text=self._tr("cancel"), command=win.destroy,
            bg=PALETTE["btn_neutral"], fg=PALETTE["text"],
            hover_bg=PALETTE["btn_neutral_hover"], border_color=PALETTE["border"],
            font=("Segoe UI", 9), padx=12, pady=6,
        ).pack(side="right", padx=(0, 8))

        search_var.trace_add("write", schedule_render)
        win.bind("<Return>", choose)
        win.bind("<Down>", lambda _e: select_index(state["selected"] + 1, scroll=True))
        win.bind("<Up>", lambda _e: select_index(state["selected"] - 1, scroll=True))
        render()
        search.focus_set()
        win.grab_set()

    def _choose_running_or_process(self, item: Dict[str, Any]) -> None:
        process_name = str(item.get("process_name") or item.get("name") or "")
        if not process_name:
            return
        self.process_var.set(process_name)
        exe_path = str(item.get("exe_path") or "")
        self.selected_game = {
            "name": str(item.get("name") or Path(process_name).stem),
            "exe_name": process_name,
            "exe_path": exe_path,
            "icon_path": str(item.get("icon_path") or exe_path),
            "install_dir": str(Path(exe_path).parent) if exe_path else "",
            "launcher": str(item.get("source") or "processo"),
            "pid": item.get("pid"),
        }
        self._update_context_label()
        self._render_workspace_state()
        self.proc_entry.focus_set()

    def _show_running_games_dialog(self) -> None:
        def reopen(action: Callable[[], None]) -> Callable[[tk.Toplevel], None]:
            def callback(win: tk.Toplevel) -> None:
                win.destroy()
                self.root.after(30, action)
            return callback

        self._show_selection_dialog(
            title=self._tr("open_games"),
            subtitle=self._tr("choose_open_game"),
            items=self.known_running_games,
            kind="running",
            empty_text=self._tr("no_open_games"),
            on_choose=self._choose_running_or_process,
            secondary_buttons=[
                (self._tr("refresh"), reopen(self._on_open_games)),
                (self._tr("all_processes"), reopen(self._on_list_processes)),
                (self._tr("installed_games"), reopen(self._on_scan_games)),
            ],
        )

    def _show_process_dialog(self) -> None:
        items = []
        for proc in self.known_processes:
            process_name = str(proc.get("name") or proc.get("process_name") or "")
            if not process_name:
                continue
            items.append({
                "name": process_name,
                "process_name": process_name,
                "pid": proc.get("pid"),
                "exe_path": str(proc.get("exe_path") or proc.get("exe") or ""),
                "icon_path": str(proc.get("icon_path") or proc.get("exe_path") or proc.get("exe") or ""),
                "memory_mb": proc.get("memory_mb"),
            })
        self._show_selection_dialog(
            title=self._tr("all_processes"),
            subtitle=self._tr("all_processes_subtitle"),
            items=items,
            kind="process",
            empty_text=self._tr("no_processes"),
            on_choose=self._choose_running_or_process,
            secondary_buttons=[
                (self._tr("refresh"), lambda win: (win.destroy(), self.root.after(30, self._on_list_processes))),
                (self._tr("open_games"), lambda win: (win.destroy(), self.root.after(30, self._on_open_games))),
            ],
        )

    def _on_scan_games(self) -> None:
        if self._busy or self._closing:
            return
        scan = _module_callable(_game_scanner_mod, "scan_installed_games", "scan_games", "list_installed_games")
        if scan is None:
            messagebox.showinfo(
                "Scanner giochi non disponibile",
                "Il modulo scanner non è presente o non si è avviato. Puoi selezionare il gioco da Giochi aperti o Tutti i processi.",
                parent=self.root,
            )
            return

        def work(_cancel: threading.Event) -> List[Dict[str, Any]]:
            result = _call_supported(scan)
            if isinstance(result, dict):
                for key in ("games", "installed_games", "items", "results"):
                    if isinstance(result.get(key), list):
                        return [item for item in result[key] if isinstance(item, dict)]
                return []
            if isinstance(result, list):
                return [item for item in result if isinstance(item, dict)]
            return []

        self._start_worker("SCANSIONE GIOCHI", work, "games_done", status_text="SCANSIONE GIOCHI...")

    def _show_games_dialog(self) -> None:
        items: List[Dict[str, Any]] = []
        for game in self.known_games:
            exe_name = str(
                game.get("exe_name") or game.get("primary_exe")
                or game.get("executable") or ""
            )
            exe_path = str(game.get("exe_path") or game.get("primary_exe_path") or "")
            if not exe_name and exe_path:
                exe_name = Path(exe_path).name
            items.append({
                **game,
                "name": str(game.get("name") or game.get("title") or game.get("display_name") or "Gioco"),
                "process_name": exe_name,
                "pid": None,
                "exe_path": exe_path,
                "icon_path": str(game.get("icon_path") or exe_path),
                "memory_mb": None,
                "_installed_game": game,
            })

        def choose(item: Dict[str, Any]) -> None:
            game = item.get("_installed_game") if isinstance(item.get("_installed_game"), dict) else item
            self.selected_game = game
            exe = str(item.get("process_name") or "")
            if exe:
                self.process_var.set(exe)
            self._update_context_label()
            self._render_workspace_state()
            self.proc_entry.focus_set()

        self._show_selection_dialog(
            title=self._tr("installed_games"),
            subtitle=self._tr("installed_subtitle"),
            items=items,
            kind="installed",
            empty_text=self._tr("no_installed"),
            on_choose=choose,
            secondary_buttons=[
                (self._tr("refresh"), lambda win: (win.destroy(), self.root.after(30, self._on_scan_games))),
                (self._tr("open_games"), lambda win: (win.destroy(), self.root.after(30, self._on_open_games))),
            ],
        )

    def _on_anticheat_check(self) -> None:
        if self._busy or self._closing:
            return
        evaluate = _module_callable(_anticheat_mod, "evaluate_anticheat_safety", "evaluate_safety")
        if evaluate is None:
            messagebox.showwarning(
                "Controllo anti-cheat non disponibile",
                "Il modulo anti-cheat non è disponibile. Tratta lo stato come sconosciuto: "
                "niente sospensione processi o tool shader esterni con giochi online.",
                parent=self.root,
            )
            return
        process_name, error = validate_process_name(self.process_var.get())
        if error:
            messagebox.showwarning("Processo non valido", error, parent=self.root)
            return
        game_dir = self._selected_game_path()
        selected = self.selected_game

        def work(_cancel: threading.Event) -> Dict[str, Any]:
            # Lista processi non fornita: il guard usa lo snapshot reale dei
            # processi attivi e, se non disponibile, resta UNKNOWN (mai GREEN).
            result = _call_supported(
                evaluate,
                game_dir=game_dir,
                target_app=process_name,
                active_process_names=None,
                game_profile=selected,
            )
            return result if isinstance(result, dict) else {"traffic_light": "UNKNOWN", "detections": []}

        self._start_worker("CONTROLLO ANTI-CHEAT", work, "anticheat_done", status_text="ANTI-CHEAT...")

    def _show_anticheat_dialog(self) -> None:
        guard = self.anticheat_report or {}
        light = str(guard.get("traffic_light") or guard.get("risk_level") or "UNKNOWN").upper()
        detections = guard.get("detections") or guard.get("detected_names") or []
        has_detections = isinstance(detections, list) and bool(detections)
        lines = [
            f"Stato: {light}",
            "",
            (
                "Anti-cheat noto rilevato: niente hook, injection o modifiche al processo "
                "del gioco o dell'anti-cheat."
                if has_detections else
                "Un esito senza rilevamenti significa solo che nessun anti-cheat noto è stato trovato "
                "con i controlli disponibili. Non è una garanzia e non autorizza hook, injection o "
                "modifiche al processo del gioco."
            ),
        ]
        if has_detections:
            lines.append("\nRilevamenti:")
            for item in detections[:20]:
                if isinstance(item, dict):
                    lines.append(f"- {item.get('name') or item.get('type') or item} {item.get('evidence') or ''}".strip())
                else:
                    lines.append(f"- {item}")
        else:
            lines.append("\nNessun anti-cheat noto rilevato.")
        for key in ("reason", "message", "recommendation", "notes"):
            if guard.get(key):
                lines.append(f"\n{guard[key]}")
        messagebox.showinfo("Controllo anti-cheat", "\n".join(lines), parent=self.root)

    def _collect_shader_state(self) -> Dict[str, Any]:
        state: Dict[str, Any] = {"caches": [], "scskiller": {}, "safety": {}, "errors": []}
        detect = _module_callable(_shader_mod, "detect_shader_caches", "list_shader_caches", "find_shader_caches")
        if detect is not None:
            try:
                caches = _call_supported(
                    detect,
                    game_profile=self.selected_game,
                    target_app=self.process_var.get().strip() or None,
                )
                if isinstance(caches, list):
                    state["caches"] = [item for item in caches if isinstance(item, dict)]
            except Exception as exc:
                state["errors"].append(f"Cache: {type(exc).__name__}: {exc}")
        find_tool = _module_callable(_shader_mod, "find_scskiller", "detect_scskiller")
        if find_tool is not None:
            try:
                tool = _call_supported(find_tool)
                state["scskiller"] = tool if isinstance(tool, dict) else {"found": bool(tool)}
            except Exception as exc:
                state["errors"].append(f"SCSKiller: {type(exc).__name__}: {exc}")
        evaluate = _module_callable(
            _shader_mod,
            "evaluate_shader_precompile_safety",
            "evaluate_precompile_safety",
            "evaluate_shader_safety",
        )
        if evaluate is not None:
            gpu_names = [
                str(gpu.get("name"))
                for gpu in (self.static_snapshot.get("gpus") or [])
                if isinstance(gpu, dict) and gpu.get("name")
            ]
            classification = (self.classification or {}).get("primary_type")
            try:
                safety = _call_supported(
                    evaluate,
                    gpu_names=gpu_names,
                    anticheat_report=self.anticheat_report or (self.diagnosis or {}).get("anticheat_guard"),
                    stutter_classification=classification,
                    classification=classification,
                    game_profile=self.selected_game,
                )
                state["safety"] = safety if isinstance(safety, dict) else {}
            except Exception as exc:
                state["errors"].append(f"Sicurezza shader: {type(exc).__name__}: {exc}")
        return state

    def _on_shader_tools(self) -> None:
        if self._busy or self._closing:
            return
        if _shader_mod is None:
            messagebox.showinfo(
                "Strumenti shader non disponibili",
                "Il modulo shader non è presente o non si è avviato. Non cancellare cache a mano "
                "mentre gioco o launcher sono aperti.",
                parent=self.root,
            )
            return
        self._start_worker(
            "CONTROLLO SHADER",
            lambda _cancel: self._collect_shader_state(),
            "shader_state_done",
            status_text="CONTROLLO SHADER...",
        )

    def _show_shader_dialog(self) -> None:
        state = self.shader_state or {}
        caches = [item for item in state.get("caches") or [] if isinstance(item, dict)]
        safety = state.get("safety") if isinstance(state.get("safety"), dict) else {}
        tool = state.get("scskiller") if isinstance(state.get("scskiller"), dict) else {}
        win = self._make_dialog("Cache shader e precompilazione", 780, 560)
        frame = tk.Frame(win, bg=PALETTE["surface"], padx=14, pady=12)
        frame.pack(fill="both", expand=True)
        allowed = safety.get("allowed")
        if allowed is None:
            allowed = safety.get("safe", safety.get("precompile_allowed"))
        safety_text = (
            "Precompilazione esterna: consentita dai controlli disponibili, ma mai garantita."
            if allowed is True else
            "Precompilazione esterna: non autorizzata o stato non verificato. Con anti-cheat non usarla."
        )
        tool_found = bool(tool.get("found") or tool.get("path") or tool.get("executable"))
        tk.Label(
            frame,
            text=(
                "Cancellare una cache shader forza una ricompilazione e può peggiorare temporaneamente "
                "lo stutter. Fallo solo a gioco e launcher chiusi, con backup/quarantena e una cache alla volta.\n\n"
                f"{safety_text}\nSCSKiller rilevato: {'sì' if tool_found else 'no'} "
                "(StutterPulse non lo esegue automaticamente)."
            ),
            bg=PALETTE["surface"], fg=PALETTE["text"], font=FONT_UI,
            justify="left", wraplength=740,
        ).pack(anchor="w", pady=(0, 10))
        if state.get("errors"):
            tk.Label(
                frame,
                text="Avvisi: " + " · ".join(str(item) for item in state["errors"][:3]),
                bg=PALETTE["surface"], fg=PALETTE["badge_grave"], font=FONT_UI_SMALL,
                justify="left", wraplength=740,
            ).pack(anchor="w", pady=(0, 8))
        list_wrap = tk.Frame(frame, bg=PALETTE["input_bg"], highlightthickness=1, highlightbackground=PALETTE["border"])
        list_wrap.pack(fill="both", expand=True)
        listbox = tk.Listbox(
            list_wrap, bg=PALETTE["input_bg"], fg=PALETTE["text"],
            selectbackground=PALETTE["btn_prima"], selectforeground="#ffffff",
            font=FONT_MONO_SMALL, relief="flat", bd=0, activestyle="none",
        )
        scrollbar = ttk.Scrollbar(list_wrap, orient="vertical", command=listbox.yview)
        listbox.configure(yscrollcommand=scrollbar.set)
        listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        for cache in caches:
            name = cache.get("name") or cache.get("vendor") or cache.get("kind") or "Cache shader"
            size = cache.get("size_mb", cache.get("size_gb", cache.get("bytes")))
            files = cache.get("file_count", cache.get("files"))
            path = cache.get("path") or cache.get("cache_path") or ""
            details = []
            if size is not None:
                details.append(f"dimensione {size}")
            if files is not None:
                details.append(f"file {files}")
            listbox.insert("end", f"{name} — {' · '.join(details)} — {path}")
        if caches:
            listbox.selection_set(0)
        else:
            listbox.insert("end", "Nessuna cache shader nota rilevata.")

        def selected_cache() -> Optional[Dict[str, Any]]:
            selection = listbox.curselection()
            if not selection or not caches:
                return None
            return caches[int(selection[0])]

        def run_cache_action(dry_run: bool) -> None:
            cache = selected_cache()
            if cache is None:
                return
            cache_path = str(cache.get("path") or cache.get("cache_path") or "")
            if not cache_path:
                messagebox.showwarning("Cache non valida", "Il modulo shader non ha fornito un percorso.", parent=win)
                return
            action = _module_callable(
                _shader_mod,
                "backup_and_clear_cache",
                "quarantine_cache",
                "clear_shader_cache",
                "backup_and_quarantine_cache",
            )
            if action is None:
                messagebox.showinfo("Azione non disponibile", "Il modulo shader non espone una pulizia sicura.", parent=win)
                return
            if dry_run:
                prompt = (
                    "Eseguire una simulazione DRY-RUN su questa cache?\n\n"
                    "Non devono essere cancellati o spostati file."
                )
            else:
                prompt = (
                    "MODIFICA REALE sulla cache shader selezionata.\n\n"
                    "Confermi che gioco e launcher sono chiusi e che accetti una ricompilazione "
                    "temporaneamente più lenta? Deve essere creato un backup/quarantena ripristinabile."
                )
            if not messagebox.askyesno(
                "Conferma cache shader", prompt,
                icon="warning" if not dry_run else "question", parent=win,
            ):
                return
            if not dry_run and not messagebox.askyesno(
                "Ultima conferma",
                "Procedere davvero con una sola cache? Se il backup non è verificabile, l'operazione deve fermarsi.",
                icon="warning", parent=win,
            ):
                return
            win.destroy()

            def work(_cancel: threading.Event) -> Any:
                result = _call_supported(
                    action,
                    cache_path,
                    cache_path=cache_path,
                    dry_run=dry_run,
                    require_backup=True,
                    quarantine=True,
                    allow_unverified_process_check=False,
                    game_profile=self.selected_game,
                    target_app=self.process_var.get().strip() or None,
                )
                if isinstance(result, dict):
                    result.setdefault("dry_run", dry_run)
                    result.setdefault("summary", result.get("message") or "Operazione cache completata.")
                else:
                    result = {"ok": bool(result), "dry_run": dry_run, "summary": "Operazione cache completata."}
                return result, self._collect_probe_state()

            self._start_worker(
                "CACHE SHADER DRY-RUN" if dry_run else "CACHE SHADER REALE",
                work,
                "shader_done",
                status_text="CACHE SHADER...",
            )

        def restore_cache() -> None:
            restore = _module_callable(
                _shader_mod,
                "restore_shader_cache",
                "restore_cache_backup",
                "restore_quarantined_cache",
            )
            if restore is None:
                messagebox.showinfo(
                    "Ripristino non disponibile",
                    "Il modulo shader non espone un ripristino guidato. Non spostare cartelle a mano "
                    "mentre gioco o launcher sono aperti.",
                    parent=win,
                )
                return
            if not messagebox.askyesno(
                "Ripristina cache shader",
                "Ripristinare l'ultimo backup/quarantena disponibile a gioco e launcher chiusi?",
                icon="warning", parent=win,
            ):
                return
            win.destroy()

            def work(_cancel: threading.Event) -> Any:
                result = _call_supported(restore, dry_run=False)
                if not isinstance(result, dict):
                    result = {"ok": bool(result), "summary": "Ripristino cache completato."}
                return result, self._collect_probe_state()

            self._start_worker("RIPRISTINO CACHE SHADER", work, "shader_done", status_text="RIPRISTINO SHADER...")

        buttons = tk.Frame(frame, bg=PALETTE["surface"])
        buttons.pack(fill="x", pady=(10, 0))
        FlatButton(buttons, text="CHIUDI", command=win.destroy, padx=10, pady=4).pack(side="right", padx=(8, 0))
        FlatButton(
            buttons, text="PULIZIA REALE", command=lambda: run_cache_action(False),
            bg=PALETTE["btn_rollback"], fg="#ffffff", hover_bg=PALETTE["btn_rollback_hover"],
            padx=10, pady=4,
        ).pack(side="right", padx=(8, 0))
        FlatButton(
            buttons, text="SIMULA PULIZIA", command=lambda: run_cache_action(True),
            bg=PALETTE["btn_prima"], fg="#ffffff", hover_bg=PALETTE["btn_prima_hover"],
            padx=10, pady=4,
        ).pack(side="right", padx=(8, 0))
        FlatButton(buttons, text="RIPRISTINA BACKUP", command=restore_cache, padx=10, pady=4).pack(side="left")
        listbox.focus_set()
        win.grab_set()

    def _on_show_profiles(self) -> None:
        if self._busy or self._closing:
            return
        list_profiles = _module_callable(_profiles_mod, "list_profiles", "load_profiles")
        if list_profiles is None:
            messagebox.showinfo("Profili non disponibili", "Il modulo profili non è presente o non si è avviato.", parent=self.root)
            return

        def work(_cancel: threading.Event) -> List[Dict[str, Any]]:
            result = _call_supported(list_profiles)
            if isinstance(result, dict):
                for key in ("profiles", "items", "results"):
                    if isinstance(result.get(key), list):
                        return [item for item in result[key] if isinstance(item, dict)]
                return [result]
            return [item for item in result if isinstance(item, dict)] if isinstance(result, list) else []

        self._start_worker("LETTURA PROFILI", work, "profiles_done", status_text="PROFILI...")

    def _show_profiles_dialog(self, profiles: List[Dict[str, Any]]) -> None:
        win = self._make_dialog("Profili e storico A/B", 760, 520)
        frame = tk.Frame(win, bg=PALETTE["surface"], padx=14, pady=12)
        frame.pack(fill="both", expand=True)
        tk.Label(
            frame,
            text="Lo storico è utile solo se scena, impostazioni e durata erano comparabili. Le simulazioni non vengono registrate come misure reali.",
            bg=PALETTE["surface"], fg=PALETTE["text"], font=FONT_UI,
            justify="left", wraplength=720,
        ).pack(anchor="w", pady=(0, 8))
        text = tk.Text(
            frame, bg=PALETTE["input_bg"], fg=PALETTE["text"], font=FONT_MONO_SMALL,
            relief="flat", highlightthickness=1, highlightbackground=PALETTE["border"],
            wrap="word", padx=10, pady=8,
        )
        text.pack(fill="both", expand=True)
        if not profiles:
            text.insert("end", "Nessun profilo salvato.")
        for profile in profiles:
            name = profile.get("display_name") or profile.get("name") or profile.get("game_id") or "Gioco"
            text.insert("end", f"{name}\n")
            history = profile.get("history") or profile.get("ab_history") or profile.get("results") or []
            if isinstance(history, list) and history:
                for entry in history[-8:]:
                    if isinstance(entry, dict):
                        text.insert(
                            "end",
                            f"  {entry.get('timestamp') or entry.get('created_at') or ''} "
                            f"{entry.get('verdict') or ''} {entry.get('fix_label') or ''}\n",
                        )
            best = profile.get("best_result") or profile.get("best")
            if best:
                text.insert("end", f"  Miglior risultato registrato: {_redact_text(best, 300)}\n")
            text.insert("end", "\n")
        text.configure(state="disabled")
        FlatButton(frame, text="CHIUDI", command=win.destroy, padx=12, pady=4).pack(anchor="e", pady=(10, 0))
        text.focus_set()
        win.grab_set()

    def _on_copy_ai_prompt(self) -> None:
        if self._busy or self._closing:
            return
        if not self.before_session or not self.diagnosis:
            messagebox.showinfo(
                "Prompt non ancora pronto",
                "Esegui prima PRIMA per generare un riepilogo diagnostico.",
                parent=self.root,
            )
            return
        prompt_txt = str(self.diagnosis.get("ai_handoff_prompt") or "")
        if not prompt_txt:
            try:
                prompt_txt = str(build_ai_handoff_prompt(self.before_session, self.diagnosis))
            except Exception as exc:
                messagebox.showerror("Prompt non disponibile", f"{type(exc).__name__}: {exc}", parent=self.root)
                return
        prompt_txt = _redact_text(prompt_txt, max_len=20000)
        if _is_simulated_session(self.before_session):
            prompt_txt = "ATTENZIONE: dati simulati, non una misura del PC.\n\n" + prompt_txt
        if not messagebox.askyesno(
            "Copia prompt diagnostico",
            "Il prompt verrà redatto per percorsi, utente e segreti evidenti, ma controllalo "
            "prima di incollarlo in un servizio esterno. StutterPulse non invia nulla automaticamente.\n\nCopiare?",
            parent=self.root,
        ):
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(prompt_txt)
        self.root.update_idletasks()
        self.status_right_var.set("PROMPT REDATTO COPIATO")

    def _on_open_logs(self) -> None:
        if self._busy or self._closing:
            return
        target = self.session_dir if self.session_dir and self.session_dir.exists() else LOGS_DIR
        self._reveal_path(target)

    def _open_verdict_dialog(self) -> None:
        if not self.ab_report:
            messagebox.showinfo(
                "Verifica A/B non disponibile",
                "Esegui PRIMA e DOPO nella stessa scena, con stesse impostazioni e almeno 30 s.",
                parent=self.root,
            )
            return
        ab = self.ab_report
        b_s = ab.get("before", {}).get("summary", {}) if isinstance(ab.get("before"), dict) else {}
        a_s = ab.get("after", {}).get("summary", {}) if isinstance(ab.get("after"), dict) else {}
        d = ab.get("deltas") if isinstance(ab.get("deltas"), dict) else {}
        simulated = _is_simulated_session(self.before_session) or _is_simulated_session(self.after_session)
        comparability = ab.get("comparability") if isinstance(ab.get("comparability"), dict) else {}
        lines = []
        if simulated:
            lines.append("SIMULAZIONE: non è un verdetto sul PC reale.\n")
        lines.extend([
            f"Esito: {ab.get('action_recommendation') or ab.get('verdict') or 'Non conclusivo'}",
            str(ab.get("verdict_text") or "Ripeti il confronto per ridurre l'effetto della variabilità naturale."),
            "",
            f"Avg FPS: {b_s.get('avg_fps', '--')} -> {a_s.get('avg_fps', '--')} ({(_finite_float(d.get('avg_fps_pct'), 0.0) or 0.0):+.1f}%)",
            f"1% Low: {b_s.get('fps_1pct_low', '--')} -> {a_s.get('fps_1pct_low', '--')} ({(_finite_float(d.get('fps_1pct_low_pct'), 0.0) or 0.0):+.1f}%)",
            f"0.1% Low: {b_s.get('fps_01pct_low', '--')} -> {a_s.get('fps_01pct_low', '--')} ({(_finite_float(d.get('fps_01pct_low_pct'), 0.0) or 0.0):+.1f}%)",
            f"Picco max: {b_s.get('max_frametime_ms', '--')} ms -> {a_s.get('max_frametime_ms', '--')} ms",
            f"Indice euristico: {b_s.get('stutter_score', '--')}/100 -> {a_s.get('stutter_score', '--')}/100",
        ])
        if comparability:
            lines.append(f"\nComparabilità: {_redact_text(comparability, 800)}")
        lines.append("\nUna sola coppia PRIMA/DOPO non dimostra causalità: ripeti nella stessa scena.")
        messagebox.showinfo("Report confronto A/B", "\n".join(lines), parent=self.root)

    @staticmethod
    def _reveal_path(path: Path) -> None:
        try:
            if os.name == "nt":
                if path.is_file():
                    subprocess.Popen(["explorer", "/select,", str(path)])
                else:
                    os.startfile(str(path))  # type: ignore[attr-defined]
            else:
                webbrowser.open(str(path.parent if path.is_file() else path))
        except Exception:
            pass

    def _destroy_now(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._stop_overlay()
        for after_id in (self._poll_after_id, self._countdown_after_id):
            if after_id:
                try:
                    self.root.after_cancel(after_id)
                except Exception:
                    pass
        self._poll_after_id = None
        self._countdown_after_id = None
        try:
            self.root.unbind_all("<MouseWheel>")
        except Exception:
            pass
        try:
            close_engine = getattr(self.fix_engine, "close", None)
            if callable(close_engine):
                close_engine()
        except Exception:
            pass
        try:
            LOG_MANAGER.shutdown()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def _on_close(self) -> None:
        if self._closing:
            return
        if self._countdown_after_id:
            self._request_cancel()
            # Dopo l'annullamento del countdown ricontrolla eventuali modifiche attive.
            self.root.after(30, self._on_close)
            return
        if self._busy:
            choice = messagebox.askyesnocancel(
                "Operazione in corso",
                f"È in corso: {self._operation_name or 'un’operazione'}.\n\n"
                "Sì: richiedi annullamento sicuro e chiudi a operazione conclusa.\n"
                "No: resta aperto.\n"
                "Annulla: chiudi comunque (sconsigliato: cattura, fix o rollback possono restare incompleti).",
                icon="warning",
                parent=self.root,
            )
            if choice is False:
                return
            if choice is True:
                self._close_pending = True
                self._request_cancel()
                self.status_right_var.set("CHIUSURA DOPO OPERAZIONE...")
                return
            if not messagebox.askyesno(
                "Chiudere comunque?",
                "Il worker potrebbe continuare brevemente in background e una modifica potrebbe "
                "restare attiva o incompleta. Chiudere comunque?",
                icon="warning",
                parent=self.root,
            ):
                return
            self._destroy_now()
            return

        suspended = self._suspended_transactions()
        if suspended:
            choice = messagebox.askyesnocancel(
                "Processo in pausa",
                "Una modifica attiva ha messo in pausa un processo.\n\n"
                "Sì: esegui rollback e poi chiudi.\n"
                "No: resta aperto.\n"
                "Annulla: chiudi lasciando il processo in pausa (sconsigliato).",
                icon="warning",
                parent=self.root,
            )
            if choice is False:
                return
            if choice is True:
                self._close_pending = True
                if not self._start_rollback_worker():
                    self._close_pending = False
                return
            if not messagebox.askyesno(
                "Lasciare il processo in pausa?",
                "Il processo potrebbe restare bloccato finché non lo riprendi manualmente o riavvii il PC. Chiudere?",
                icon="warning",
                parent=self.root,
            ):
                return
        elif self._active_transactions():
            if not messagebox.askyesno(
                "Modifica reale ancora attiva",
                "Una modifica reale è ancora attiva e il rollback resterà disponibile al prossimo avvio "
                "se la transazione è integra. Chiudere senza rollback?",
                icon="warning",
                parent=self.root,
            ):
                return
        self._destroy_now()


def main() -> int:
    root = tk.Tk()
    try:
        StutterPulseDesktopApp(root)
        root.mainloop()
        return 0
    except Exception as exc:
        safe_error = _redact_text(
            f"{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}",
            max_len=12000,
        )
        try:
            ensure_directories()
            crash_path = LOGS_DIR / f"desktop_crash_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.txt"
            crash_path.write_text(
                f"StutterPulse {APP_VERSION} — crash redatto\n\n{safe_error}\n",
                encoding="utf-8",
            )
        except Exception:
            pass
        try:
            messagebox.showerror(
                "StutterPulse — Errore critico",
                "L'applicazione si è fermata. È stato salvato un report redatto nei log.\n\n"
                + _redact_text(f"{type(exc).__name__}: {exc}", 800),
                parent=root,
            )
        except Exception:
            print(_redact_text(f"{type(exc).__name__}: {exc}", 800), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
