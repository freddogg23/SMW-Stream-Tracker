"""Offline callback smoke test. Run in its own process with python -B tools/smoke_buttons.py.

This uses a disposable tracker database. No background workers run, file
dialogs return Cancel, and no external process or network action is allowed.
Counts describe widget callbacks, not completion of the underlying operations.
Run separately with the argument Conditional to exercise controls which start
disabled and verify teardown with a game selected and a challenge active.
"""

from collections import Counter
import gc
import json
import os
from pathlib import Path
import random
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
import traceback
import webbrowser
from unittest.mock import Mock, patch


PROJECT = Path(__file__).resolve().parents[1]


class Blocked(OSError):
    """An operation outside the scope of a UI test."""


def isolate(profile, effects):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(PROJECT))
    os.chdir(profile)
    for key in ("USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP",
                "TMPDIR", "XDG_DATA_HOME", "OneDrive", "OneDriveConsumer"):
        os.environ[key] = str(profile)
    tempfile.tempdir = str(profile)

    def check_write(path):
        if isinstance(path, int) or path in (os.devnull, ":memory:"):
            return
        if not Path(os.fsdecode(path)).resolve().is_relative_to(profile):
            raise Blocked(f"Write outside temporary profile: {path}")

    def audit(event, args):
        if (event in {"os.startfile", "os.system", "os.kill", "os.exec", "os.spawn",
                      "subprocess.Popen", "webbrowser.open", "socket.connect", "socket.bind",
                      "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
                      "socket.sendto", "socket.sendmsg",
                      "winreg.SetValue", "winreg.CreateKey", "winreg.DeleteValue",
                      "winreg.DeleteKey"}):
            effects.append(event)
            raise Blocked(event)
        if event == "open":
            path, mode, flags = args
            if flags & (os.O_CREAT | os.O_TRUNC | os.O_APPEND | os.O_WRONLY | os.O_RDWR):
                check_write(path)
        if event in {"os.remove", "os.mkdir", "os.rmdir", "os.rename", "os.chmod",
                     "os.truncate", "os.utime", "sqlite3.connect"}:
            check_write(args[0])
        if event in {"os.rename", "os.symlink", "os.link"}:
            check_write(args[1])

    sys.addaudithook(audit)

    def stub(operation, result=None):
        def call(*args, **kwargs):
            effects.append(operation)
            return result
        return call

    threading.Thread.start = stub("worker")
    threading.Thread.join = stub("join")
    webbrowser.open = webbrowser.open_new = webbrowser.open_new_tab = stub("browser", False)
    if hasattr(os, "startfile"):
        os.startfile = stub("startfile")
    import smw_twitch_credentials as credentials
    credentials.load = credentials.save = credentials.clear = stub("credentials")
    for name in ("askopenfilename", "asksaveasfilename", "askdirectory"):
        setattr(filedialog, name, stub(name, ""))
    filedialog.askopenfilenames = stub("files", ())
    simpledialog.askstring = simpledialog.askfloat = simpledialog.askinteger = stub("input")
    colorchooser.askcolor = stub("color", (None, None))
    tk.Misc.clipboard_clear = tk.Misc.clipboard_append = tk.Misc.clipboard_get = stub("clipboard", "")
    tk.Misc.grab_set = tk.Misc.grab_set_global = tk.Misc.focus_force = stub("focus")
    tk.Menu.tk_popup = tk.Menu.post = stub("native menu")
    tk.Misc.wait_window = stub("modal")
    tk.Wm.deiconify = tk.Wm.wm_deiconify = stub("map")
    original = tk.Toplevel.__init__

    def hidden(window, *args, **kwargs):
        original(window, *args, **kwargs)
        window.withdraw()

    tk.Toplevel.__init__ = hidden
    original_bind = tk.Misc.bind

    def capture(widget, sequence=None, func=None, add=None):
        if sequence == "<Button-1>" and callable(func):
            widget._smoke_click = func
        return original_bind(widget, sequence, func, add)

    tk.Misc.bind = capture


def fixture(app, profile):
    games = []
    for n in range(1, 7):
        path = profile / f"Test Game {n}.sfc"
        path.write_bytes(b"Not a ROM")
        game = dict(title=path.stem, author="Test Creator", smwc_id=str(900000 + n),
                    difficulty="Intermediate", hack_type="Kaizo", total_exits=8,
                    added_date="2023-04-11", hall_of_fame=True, smwc_rating=4.8, rom_path=str(path))
        app.stats_db.add_to_tracker(game, completed_exits=n, playtime_seconds=180)
        games.append(game)
    app.stats_db.save_custom(dict(title="Local Fixture", author="Local Creator", total_exits=4))
    app.hack_catalog = games


def descendants(parent):
    for child in parent.winfo_children():
        yield child
        yield from descendants(child)


def controls(parent, tracker):
    counts = Counter()

    def add(label, command, enabled):
        key = " ".join(str(label).split())
        counts[key] += 1
        if counts[key] > 1:
            key += f" ({counts[key]})"
        return key, (widget, command, enabled)

    for widget in descendants(parent):
        if isinstance(widget, tracker.OutlinedButton):
            yield add(widget._text, widget.invoke, widget._is_enabled() and callable(widget._command))
        elif isinstance(widget, (tk.Button, ttk.Button, tk.Checkbutton, ttk.Checkbutton,
                                 tk.Radiobutton, ttk.Radiobutton)):
            yield add(widget.cget("text") or type(widget).__name__, widget.invoke,
                      str(widget.cget("state")) != "disabled")
        elif isinstance(widget, tk.Menu):
            end = widget.index("end")
            for pos in range(end + 1 if end is not None else 0):
                if widget.type(pos) in {"command", "checkbutton", "radiobutton"}:
                    label = str(widget.entrycget(pos, "label"))
                    yield add("menu " + label, lambda w=widget, i=pos: w.invoke(i),
                              widget.entrycget(pos, "state") != "disabled")
        elif isinstance(getattr(widget, "actions", None), dict):
            for key, (_, _, callback) in widget.actions.items():
                yield add("canvas " + key, callback, True)
        elif getattr(widget, "_smoke_click", None) and str(widget.cget("takefocus")) == "1":
            label = getattr(widget, "accessible_name", None)
            if not label:
                label = next((w.cget("text") for w in widget.winfo_children()
                              if isinstance(w, tk.Label)), type(widget).__name__)

            def click(w=widget):
                event = tk.Event()
                event.widget, event.x, event.y = w, 1, 1
                w._smoke_click(event)

            yield add("click " + label, click, True)


def run(profile):
    random.seed(42)
    effects = []
    isolate(profile, effects)
    import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker

    def notice(*args, **kwargs):
        effects.append("prompt")
        return False

    tracker.TrackerApp._install_localized_messageboxes = lambda self: None
    tracker.TrackerApp._show_localized_info = tracker.TrackerApp._ask_localized_yes_no = notice
    tracker.TrackerApp._streamer_privacy_warning_is_suppressed = lambda *args: True
    tracker.TrackerApp._find_optional_software_executable = lambda *args: None
    for key in tracker._ORIGINAL_MESSAGEBOX_FUNCTIONS:
        setattr(messagebox, key, notice)

    root = tk.Tk()
    root.withdraw()
    errors = []
    results = Counter()
    section, item = "Startup", "initialization"

    def exception(cls, value, tb):
        if issubclass(cls, Blocked):
            effects.append(str(value))
            return
        errors.append((section, item, str(value)))
        print(f"ERROR {section} / {item}", flush=True)
        traceback.print_exception(cls, value, tb)

    def perform(title, command):
        nonlocal item
        item = title
        try:
            command()
            root.update()
        except Exception:
            exception(*sys.exc_info())

    def record(result, key):
        results[result] += 1
        print(json.dumps([section, key, result, sorted(set(effects))], ensure_ascii=False), flush=True)
        effects.clear()

    def overlays():
        return [w for w in descendants(root) if isinstance(w, (tk.Toplevel, tracker.InAppOverlayDialog))]

    def cleanup(keep=None):
        for win in reversed(overlays()):
            if win is not keep and win.winfo_exists():
                win.destroy()
        page = getattr(app, "active_in_app_page", None)
        if page is not None and page is not keep:
            page._return_to_settings_section = None
            app._close_in_app_page()
        if keep is root or keep is None:
            if app.dashboard_editor:
                app.dashboard_editor.cancel()
            app._exit_compact_mode()
        app.game_library_launching = False
        root.update()

    def prepare(name, opener):
        cleanup()
        if name == "Welcome":
            app.config["first_launch_welcome_completed"] = False
        opener()
        root.update()
        if name == "Dashboard":
            return root
        if name in {"Edit Dashboard", "Classic editor"}:
            # Exercise Undo/Redo on one unsaved edit.
            editor = app.dashboard_editor
            if getattr(editor, "star_road", False):
                editor._toggle("queue")
            else:
                editor._visible("queue", False)
            return app.dashboard_editor.bar
        if name == "Dashboard widgets":
            return app.dashboard_editor.add_button
        if name == "Layouts":
            return next(w for w in descendants(root) if hasattr(w, "dashboard_layout_menu"))
        if name == "Compact":
            return app._compact_view.frame
        if name == "Twitch":
            return app.live_music.dialog
        if name == "Library":
            widgets = app.game_library_widgets
            notebook = widgets["library_tabs"]
            for tab in notebook.tabs():
                notebook.select(tab)
                root.update()
            return app.game_library_dialog
        if name in {"Custom", "Tracker"}:
            select_first(app.custom_hacks_widgets if name == "Custom" else app.tracker_list_widgets)
        dialogs = overlays()
        if dialogs:
            return dialogs[-1]
        return getattr(app, "active_in_app_page", None)

    def select_first(widgets):
        tree = widgets["tree"]
        rows = tree.get_children()
        if rows:
            tree.selection_set(rows[0])
            tree.focus(rows[0])

    def edit_tracker():
        app.open_my_tracker()
        root.update()
        select_first(app.tracker_list_widgets)
        app._edit_tracker_record()

    def edit_custom():
        app.open_custom_hacks()
        root.update()
        select_first(app.custom_hacks_widgets)
        app._edit_custom_hack()

    def card():
        app.open_fxpak_sd_card_browser()
        row = dict(title="Sample", path="/Fixture/Sample.sfc", folder="/Fixture",
                   filename="Sample.sfc", format="SFC")
        app._finish_fxpak_sd_scan([row], "Simulated", "/Fixture")
        select_first(app.fxpak_sd_widgets)

    def complete():
        app.worker = Mock(game_finished=True, thread=None, config=app.config.copy())
        app.complete_in_spreadsheet()

    def widgets():
        app._edit_dashboard()
        app.dashboard_editor.add_button.invoke()

    def classic():
        app.config["dashboard_star_road"] = False
        app._edit_dashboard()

    def layouts():
        dict(controls(root, tracker))["Layouts"][1]()

    def music_fixture():
        app.music_identifier_source_refresh_thread = None
        app._apply_music_identifier_source_scan(
            [dict(label="Test Device", token="fixture", capture_type="device")],
            [], saved_token="", previous_tokens=set(), announce=False,
        )
        app.music_identifier_last_result = dict(
            title="Test Result", smwcentral_url="https://example.invalid/",
            track_url="https://example.invalid/fixture",
        )
        app._set_music_identifier_running_ui(False)
        app._set_music_identifier_learning_buttons(True)

    def test(name, opener):
        nonlocal section, item
        section, item = name, "open"
        print(f"Testing {name}", flush=True)
        host = prepare(name, opener)
        if host is None:
            record("unavailable", item)
            return
        actions = dict(controls(host, tracker))
        if name in {"Dashboard widgets", "Layouts"}:
            actions = {k: v for k, v in actions.items() if k.startswith("menu ")}
        if name == "Settings":
            for key in sorted(actions, key=lambda k: k == "click Music"):
                _, command, _ = actions[key]
                if key.startswith("click "):
                    perform(key, command)
                    record("invoked", key)
            music_fixture()
            actions = {k: v for k, v in controls(host, tracker) if not k.startswith("click ")}
        def priority(key):
            if key == "Later" or (name == "MiSTer" and key == "Close"):
                return -1
            if key in {"Cancel", "Close", "Done", "Save Settings", "Set Up Later", "Full dashboard",
                       "Cancel Selection", "Refresh SD Card", "Refresh Sources"}:
                return 3
            if key in {"Start Full Setup", "Find & Set Up MiSTer", "App Setup..."}:
                return 2
            if key.startswith("menu ") and key.split(" ", 1)[1] in tracker.APP_LANGUAGE_LABELS.values():
                return 4
            return 0

        for key in sorted(actions, key=priority):
            item = key
            if key == "menu Exit":
                # Invoke this after the last other case, as it destroys Tk.
                continue
            widget, command, enabled = actions[key]
            if not widget.winfo_exists():
                if host is None or not host.winfo_exists():
                    host = prepare(name, opener)
                    if host is not None and name == "Settings":
                        for label, (_, click, _) in list(controls(host, tracker)):
                            if label.startswith("click "):
                                click()
                        dict(controls(host, tracker))["click Music"][1]()
                        music_fixture()
                        root.update()
                if host is None:
                    record("unavailable", key)
                    continue
                current = dict(controls(host, tracker))
                if key not in current:
                    record("unavailable", key)
                    continue
                widget, command, enabled = current[key]
            if name == "MiSTer" and actions[key][2] and not widget._is_enabled():
                # A blocked connection worker cannot finish. Reopen its dialog
                # in the normal initial state for each remaining action.
                app._mister_setup_busy = False
                host = prepare(name, opener)
                widget, command, enabled = dict(controls(host, tracker))[key]
            if name == "Tracker" and key == "Remove Selected" and app.tracker_list_records:
                app._toggle_tracker_remove_checkbox(next(iter(app.tracker_list_records)))
            if name == "Settings" and key == "Wrong Match":
                music_fixture()
            if isinstance(widget, tracker.OutlinedButton):
                enabled = widget._is_enabled() and callable(widget._command)
            if not enabled:
                record("disabled", key)
                continue
            effects.clear()
            perform(key, command)
            record("invoked", key)
            if app.app_language != "en":
                app._set_app_language("en")
                root.update()
            if host is root or host.winfo_exists():
                cleanup(host)
        if name == "Layouts" and host is not None and host.winfo_exists():
            host.dashboard_layout_menu.destroy()
            del host.dashboard_layout_menu

    def dashboard():
        app.config["dashboard_star_road"] = True
        app.stream_dashboard_resize_callback()
        board = getattr(app, "_star_road", None)
        if board is not None and not board.actions:
            with patch.object(app.main_canvas, "winfo_width", return_value=1280), \
                 patch.object(app.main_canvas, "winfo_height", return_value=900):
                board.resize()
                root.update()

    def conditional():
        nonlocal section
        from smw_dashboard_layouts import save_layout, save_star_layout

        def hit(key, host=root):
            _, command, enabled = dict(controls(host, tracker))[key]
            assert enabled, key
            effects.clear()
            perform(key, command)
            record("invoked", key)

        section = "Active game"
        app._remember_last_launched_hack(app.hack_catalog[0])
        app._launch_catalog_game = Mock(return_value=True)
        app.live_music.state = {"song": {"title": "Simulated", "submission_id": "1234"}}
        app.live_music.line.set("Simulated")
        app.worker = Mock(thread=None, config=app.config.copy())
        app.live_music.game.current = Mock(return_value=app.live_music.state["song"])
        app._open_smwcentral_music_player = Mock()
        root.update()
        hit("Play")
        hit("Play (2)")
        assert app._open_smwcentral_music_player.call_count == 2
        app.worker = None
        hit("Replay Recent Hack")

        section = "Saved layout"
        app.config.update(save_layout(app.config, app.config, "Demo Layout"))
        app.config.update(save_star_layout(app.config, app.config, "Second Layout"))
        layouts()
        hit("menu Delete…")
        for w in list(descendants(root)):
            if hasattr(w, "dashboard_layout_menu"):
                w.dashboard_layout_menu.destroy()
                del w.dashboard_layout_menu
        root.update()

        section = "Selected download"
        app.open_hack_downloader()
        root.update()
        app.downloader_preview_games = [
            dict(app.hack_catalog[0], download_url="https://example.invalid/test.zip", _downloader_row_key="1")
        ]
        app._toggle_downloader_select_all()
        hit("Download & Patch Selected")
        # Simulate the worker entering its cancellable stage without downloading.
        app.downloader_thread = Mock()
        app.downloader_thread.is_alive.return_value = True
        app.downloader_widgets["cancel_button"].configure(state="normal")
        app.downloader_cancel_event.clear()
        hit("Cancel Download", app.downloader_widgets["cancel_button"].master)
        assert app.downloader_cancel_event.is_set()
        app.downloader_thread = None
        app._close_hack_downloader()
        root.update()

        section = "Active game modes"
        app.hot_potato_queue = [dict(game) for game in app.hack_catalog]
        app.hot_potato_index = 0
        app.hot_potato_active = True
        app._set_active_game_mode_session("Hot Potato")
        for action in ("Rotate Now", "Hack Complete", "Stop Hot Potato"):
            app.hot_potato_rotating = False
            hit(action, app.stream_dashboard_mode_controls_host)
            app._cancel_hot_potato_rotation_wait()
        app._finish_hot_potato()
        app._game_mode_ready_hacks = Mock(return_value=[dict(g, total_exits=102) for g in app.hack_catalog])
        app._open_mario_kaizo_challenge()
        root.update()
        hit("Start Challenge")
        hit("Hack Completed", app.stream_dashboard_mode_controls_host)
        hit("Skip Hack", app.stream_dashboard_mode_controls_host)
        assert app.config["mario_kaizo_challenge_active"]
        assert app.config["mario_kaizo_challenge_current_index"] == 2
        app.shutdown()

    try:
        app = tracker.TrackerApp(root, startup_check=True)
        root.report_callback_exception = exception
        root.update()
        fixture(app, profile)
        tracker.rom_testing.TestLibrary(tracker.APP_DATA_DIR).add(profile / "Test Game 1.sfc")
        if sys.argv[1:] == ["Conditional"]:
            conditional()
            print("Summary", dict(results), "exceptions", len(errors), flush=True)
            return int(bool(errors))
        cases = [
            ("Settings", app._open_settings_dialog),
            ("Overview", app.open_stats_overview),
            ("Tracker", app.open_my_tracker),
            ("Custom", app.open_custom_hacks),
            ("Add Unmoderated", lambda: app._edit_custom_hack(new_record=True)),
            ("Library", app.open_game_library),
            ("Modes", app._open_game_modes_page),
            ("SMW Central", app._open_smwcentral_page),
            ("Catalog", app.open_smwcentral_catalog_browser),
            ("Downloads", app.open_hack_downloader),
            ("SD Card", card),
            ("Diagnostics", app.open_diagnostics),
            ("Setup", app.open_setup_health_check),
            ("Read Me", app.open_readme_dialog),
            ("OBS", app.open_obs_settings_dialog),
            ("OBS widget", app.open_obs_widget_setup),
            ("OBS guided", app.open_guided_obs_text_setup),
            ("OBS chooser", app.open_guided_obs_setup_chooser),
            ("LiveSplit", app.open_livesplit_obs_setup_guide),
            ("Twitch", lambda: app.live_music.open(tracker.MarioCheckbutton)),
            ("Spreadsheet", app.open_spreadsheet_settings),
            ("Google Sheets", app.open_google_sheets_sync),
            ("Google import", app.open_google_sheet_link_import),
            ("New tracker row", app._add_tracker_record),
            ("Edit tracker row", edit_tracker),
            ("Edit Unmoderated", edit_custom),
            ("Game details", lambda: app.open_hack_details(app.hack_catalog[0])),
            ("MiSTer", app.open_mister_setup),
            ("RetroAchievements", app.open_retroachievements_setup),
            ("About", app.open_about_dialog),
            ("Account", app.open_smwcentral_account),
            ("Privacy", lambda: app._show_streamer_privacy_warning("test", "Test", "Test")),
            ("Updates", lambda: app._show_update_dialog("Test", "Test", {"version": "0.0.1"})),
            ("Playlist", app._open_mario_kaizo_playlist_curator),
            *[(title, command) for title, _, _, command, *_ in app._game_mode_definitions()
              if title != "Play Random Hack"],
            ("Edit Dashboard", app._edit_dashboard),
            ("Dashboard widgets", widgets),
            ("Layouts", layouts),
            ("Classic editor", classic),
            ("Compact", app._toggle_compact_mode),
            ("Dashboard", dashboard),
            ("Language", app._open_language_page),
            ("Completion", complete),
            ("Welcome", app._offer_first_launch_welcome),
        ]
        for name, opener in cases:
            if len(sys.argv) > 1 and name not in sys.argv[1:]:
                continue
            try:
                test(name, opener)
            except Exception:
                exception(*sys.exc_info())
            finally:
                if name == "Completion":
                    app.worker = None
                gc.collect()
        if len(sys.argv) == 1 or "Dashboard" in sys.argv[1:]:
            section, item = "Dashboard", "menu Exit"
            cleanup()
            effects.clear()
            dict(controls(app.custom_menu_bar, tracker))[item][1]()
            record("invoked", item)
        print("Summary", dict(results), "exceptions", len(errors), flush=True)
        for error in errors:
            print(error, flush=True)
        return int(bool(errors))
    finally:
        if tk._default_root is root:
            root.destroy()


if __name__ == "__main__":
    build = PROJECT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build, prefix="button-smoke-") as folder:
        try:
            status = run(Path(folder).resolve())
        finally:
            os.chdir(PROJECT)
            # Release SQLite handles before Windows removes the database.
            gc.collect()
    raise SystemExit(status)
