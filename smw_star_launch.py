"""Star Road startup, release highlights and passive hardware status notices."""

import ctypes
from pathlib import Path
import sys
import tkinter as tk


# Keep release highlights in the app. An upgrade can run without a network
# connection and must never show the notes for a newer, uninstalled version.
_NOTES = {
    "3.1.1": {
        "en": (
            "What’s new",
            "Tracker launches now use bsnes-mercury Performance by default in RetroArch.",
            "The tracker starts SNI automatically and can restart it once if it misses a running game twice.",
            "Save imports now follow RetroArch’s core and content folders.",
        ),
        "es": (
            "Novedades",
            "El tracker inicia los juegos de RetroArch con bsnes-mercury Performance de forma predeterminada.",
            "El tracker abre SNI automáticamente y puede reiniciarlo una vez si no detecta el juego en dos intentos.",
            "Al importar partidas se respetan las carpetas de núcleo y contenido de RetroArch.",
        ),
        "fr": (
            "Nouveautés",
            "Le tracker lance les jeux RetroArch avec bsnes-mercury Performance par défaut.",
            "SNI démarre automatiquement et peut redémarrer une fois si deux tentatives de détection du jeu échouent.",
            "Les sauvegardes importées suivent les dossiers de cœur et de contenu de RetroArch.",
        ),
        "de": (
            "Was ist neu?",
            "Der Tracker startet RetroArch-Spiele standardmäßig mit bsnes-mercury Performance.",
            "SNI startet automatisch. Erkennt SNI das laufende Spiel zweimal nicht, kann der Tracker SNI einmal neu starten.",
            "Der Import von Spielständen berücksichtigt die RetroArch-Ordner für Cores und Inhalte.",
        ),
        "pt-BR": (
            "Novidades",
            "O tracker inicia os jogos no RetroArch com o núcleo bsnes-mercury Performance por padrão.",
            "O SNI inicia automaticamente e pode reiniciar uma vez se não detectar o jogo em duas tentativas.",
            "A importação de partidas segue as pastas de núcleo e conteúdo do RetroArch.",
        ),
    },
    "3.1.0": {
        "en": (
            "What’s new",
            "Import test ROMs, group them by creator, and replace builds while keeping your saves.",
            "Search music, queue songs, and save playlists. Use now_playing.txt in OBS to show the current song.",
            "Game Library, My Tracker, and Settings now open faster on your first visit.",
        ),
        "es": (
            "Novedades",
            "Importa ROM de prueba, agrúpalas por creador y cambia de versión sin perder tus partidas.",
            "Busca música, añade canciones a la cola y guarda listas. Usa now_playing.txt en OBS para mostrar la canción actual.",
            "Biblioteca de juegos, Mi tracker y Configuración se abren más rápido desde la primera visita.",
        ),
        "fr": (
            "Nouveautés",
            "Importez des ROM de test, classez-les par créateur et changez de version en gardant vos sauvegardes.",
            "Recherchez des morceaux, créez une file d’attente et enregistrez vos playlists. Affichez le titre en cours dans OBS avec now_playing.txt.",
            "La bibliothèque de jeux, Mon tracker et les paramètres s’ouvrent plus vite dès la première visite.",
        ),
        "de": (
            "Was ist neu?",
            "Importiere Test-ROMs, sortiere sie nach Ersteller und behalte deine Spielstände beim Versionswechsel.",
            "Suche Musik, füge Titel zur Warteschlange hinzu und speichere Playlists. Mit now_playing.txt zeigst du den aktuellen Titel in OBS an.",
            "Spielebibliothek, Mein Tracker und Einstellungen öffnen sich schon beim ersten Aufruf schneller.",
        ),
        "pt-BR": (
            "Novidades",
            "Importe ROMs de teste, agrupe por criador e troque de versão sem perder o progresso salvo.",
            "Busque músicas, adicione faixas à fila e salve playlists. Use now_playing.txt no OBS para mostrar a música atual.",
            "Biblioteca de jogos, Meu tracker e Configurações abrem mais rápido desde o primeiro acesso.",
        ),
    },
    "3.0.1": {
        "en": (
            "What’s new",
            "The updater refreshes the purple star on existing desktop and Start menu shortcuts.",
            "The taskbar star shows a green check when tracking is connected.",
            "Setup instructions and platform choices are easier to read in light and dark mode.",
        ),
        "es": (
            "Novedades",
            "El actualizador renueva la estrella morada en los accesos directos del escritorio y del menú Inicio.",
            "La estrella de la barra de tareas muestra una marca verde cuando el seguimiento está conectado.",
            "Las instrucciones de instalación y las opciones de plataforma se leen mejor en los modos claro y oscuro.",
        ),
        "fr": (
            "Nouveautés",
            "La mise à jour actualise l’étoile violette des raccourcis existants sur le bureau et dans le menu Démarrer.",
            "Une coche verte apparaît sur l’étoile de la barre des tâches lorsque le suivi est connecté.",
            "Les instructions d’installation et le choix de la plateforme sont plus lisibles en mode clair et sombre.",
        ),
        "de": (
            "Was ist neu?",
            "Das Update aktualisiert den violetten Stern der vorhandenen Verknüpfungen auf dem Desktop und im Startmenü.",
            "Bei aktiver Verbindung erscheint ein grüner Haken auf dem Stern in der Taskleiste.",
            "Die Installationshinweise und die Plattformauswahl sind im hellen und dunklen Modus besser lesbar.",
        ),
        "pt-BR": (
            "Novidades",
            "A atualização renova a estrela roxa dos atalhos existentes na área de trabalho e no menu Iniciar.",
            "A estrela na barra de tarefas exibe uma marca verde quando o rastreamento está conectado.",
            "As instruções de instalação e as opções de plataforma estão mais legíveis nos modos claro e escuro.",
        ),
    },
    "3.0.0": {
        "en": (
            "What’s new",
            "Undo or redo changes in Customize. Open Layouts to import or export a dashboard.",
            "Setup and updates now use the Star Road theme. Follow the map to see each step.",
            "A small alert shows when your hardware disconnects or reconnects. A mint check on the star means tracking is connected.",
        ),
        "es": (
            "Novedades",
            "Usa Deshacer o Rehacer en Personalizar. Abre Diseños para importar o exportar un panel.",
            "La instalación y las actualizaciones usan el tema Star Road. Sigue el progreso en el mapa.",
            "Un aviso indica si tu dispositivo se desconecta o se vuelve a conectar. La marca verde en la estrella indica que hay conexión.",
        ),
        "fr": (
            "Nouveautés",
            "Annulez ou rétablissez vos modifications dans Personnaliser. Ouvrez Dispositions pour importer ou exporter un tableau de bord.",
            "L’installation et les mises à jour utilisent le thème Star Road. Suivez chaque étape sur la carte.",
            "Une alerte signale les déconnexions et reconnexions. Une coche verte sur l’étoile indique que le suivi est connecté.",
        ),
        "de": (
            "Was ist neu?",
            "Unter Anpassen kannst du Änderungen rückgängig machen und wiederholen. Unter Layouts kannst du dein Dashboard importieren oder exportieren.",
            "Installation und Updates verwenden das Star Road-Design. Die Karte zeigt die einzelnen Schritte.",
            "Bei einer Trennung oder Wiederverbindung erscheint ein Hinweis. Ein grüner Haken am Stern zeigt die Verbindung an.",
        ),
        "pt-BR": (
            "Novidades",
            "Desfaça ou refaça alterações em Personalizar. Abra Layouts para importar ou exportar um painel.",
            "A instalação e as atualizações agora usam o tema Star Road. Acompanhe as etapas no mapa.",
            "Um aviso indica quando o dispositivo desconecta ou reconecta. A marca verde na estrela indica que o rastreador está conectado.",
        ),
    },
}

# Order follows the app's startup milestones, then disconnection and recovery.
_MESSAGES = {
    "en": ("Opening tracker…", "Loading game data…", "Preparing dashboard…",
           "Loading widgets…", "Ready", "Disconnected", "Reconnected"),
    "es": ("Abriendo el rastreador…", "Cargando datos de juegos…", "Preparando el panel…",
           "Cargando widgets…", "Listo", "Desconectado", "Conexión restablecida"),
    "fr": ("Ouverture du suivi…", "Chargement des données de jeu…", "Préparation du tableau de bord…",
           "Chargement des widgets…", "Prêt", "Déconnecté", "Connexion rétablie"),
    "de": ("Tracker wird geöffnet…", "Spieldaten werden geladen…", "Dashboard wird vorbereitet…",
           "Widgets werden geladen…", "Bereit", "Verbindung getrennt", "Wieder verbunden"),
    "pt-BR": ("Abrindo rastreador…", "Carregando dados dos jogos…", "Preparando o painel…",
              "Carregando widgets…", "Pronto", "Desconectado", "Reconectado"),
}


def release_notes(version, language):
    notes = _NOTES.get(version)
    if notes:
        return notes.get(language, notes["en"])
    return ()


def show_notes(app, version):
    notes = release_notes(version, app._active_language_code())
    if notes:
        app._show_stream_desk_message_dialog(
            f"{notes[0]}  ·  v{version}", "\n\n".join(notes[1:]), parent=app.root
        )


def schedule_notes(app, version, directory):
    """Record a successful interactive launch locally, never during installer probes."""
    if version not in _NOTES or app.startup_check:
        return
    marker = Path(directory) / "ReleaseNotes" / (version + ".seen")
    if marker.is_file():
        return

    def remember():
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch(exist_ok=True)
        except OSError:
            # A read-only profile must not prevent the app from starting.
            pass

    if not app.config.get("first_launch_welcome_completed", False):
        # New installs already have onboarding. Notes remain in Help.
        remember()
        return

    def offer():
        if marker.is_file():
            return
        # A Tcl-only dropdown grab must also defer the release notes.
        if (getattr(app, "pending_crash_recovery", None) or app.root.tk.call("grab", "current", app.root)
                or not app.root.winfo_viewable()):
            app.root.after(2000, offer)
            return
        show_notes(app, version)
        remember()

    app.root.after(1750, offer)


def _layered_window(root, *, restore_opaque=False):
    """Tk leaves WS_EX_LAYERED enabled after restoring a window to full opacity."""
    if sys.platform != "win32":
        return False
    try:
        hwnd = ctypes.c_void_p(int(root.wm_frame(), 0))
        if not hwnd.value:
            return False
        user32 = ctypes.WinDLL("user32")
        exstyle, layered = -20, 0x80000
        style = user32.GetWindowLongW(hwnd, exstyle)
        if not style & layered:
            return False
        if restore_opaque and not root.attributes("-transparentcolor"):
            # Only undo our own temporary transparency. Retain every other
            # style, including the taskbar and window-manager preferences.
            user32.SetWindowLongW(hwnd, exstyle, style & ~layered)
        return True
    except (OSError, ValueError, tk.TclError):
        return False


class LaunchCard:
    """Paint startup milestones synchronously without running the application event loop."""

    def __init__(self, root, asset_dir, version, colors, *, language="en", light=False):
        from PIL import Image, ImageTk

        self.root = root
        self.colors = colors
        self.window = None
        self.saved_alpha = None
        self.restore_opaque = False
        self.language = language
        scale = min(2.75, max(1, root.winfo_fpixels("1i") / 96))
        width = min(int(564*scale), int(root.winfo_screenwidth()*.8))
        height = width // 5
        unit = width / 564
        filename = "star_road_banner_light.png" if light else "star_road_banner.png"
        with Image.open(Path(asset_dir) / filename) as banner:
            self.brand = ImageTk.PhotoImage(
                banner.resize((width, height), Image.Resampling.LANCZOS), master=root
            )
        with Image.open(Path(asset_dir) / "smw_stream_tracker_icon.png") as icon:
            edge = max(16, round(24*unit))
            self.star = ImageTk.PhotoImage(icon.resize((edge, edge), Image.Resampling.LANCZOS), master=root)
        try:
            self.saved_alpha = root.attributes("-alpha")
            self.restore_opaque = self.saved_alpha == 1 and not _layered_window(root)
            root.attributes("-alpha", 0)
            win = self.window = tk.Toplevel(root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(background=colors["window"], highlightthickness=max(1, round(unit)),
                          highlightbackground=colors["border_strong"])
            total = height + round(unit * 77)
            screen = tk.Canvas(win, width=width, height=total, bd=0, highlightthickness=0,
                               background=colors["window"])
            screen.pack()
            screen.create_image(0, 0, image=self.brand, anchor="nw")
            self.canvas = screen
            self.pad = round(28*unit)
            self.gap = (width - 2*self.pad)/4
            self.y = height + round(unit * 12)
            self.u = unit
            self.caption = screen.create_text(self.pad, height + round(unit*50), anchor="w",
                fill=colors["text_strong"], font=("Segoe UI", -round(14*unit), "bold"))
            screen.create_text(width-self.pad, height + round(unit*50), anchor="e",
                text="v"+version, fill=colors["purple"], font=("Segoe UI", -round(13*unit)))
            self.draw(0)
            win.geometry(f"+{(root.winfo_screenwidth()-width)//2}+{(root.winfo_screenheight()-total)//2}")
            win.deiconify()
            win.lift()
            win.update_idletasks()
        except Exception:
            self.close()
            raise

    def draw(self, stage, page=""):
        c, p, scale = self.canvas, self.colors, self.u
        c.delete("progress")
        caption = f"{page}…" if page else _MESSAGES.get(self.language, _MESSAGES["en"])[stage]
        c.itemconfigure(self.caption, text=caption)
        for i in range(4):
            x = self.pad+self.gap*i
            c.create_line(x, self.y, x+self.gap, self.y, tags="progress",
                          width=max(2, round(3*scale)),
                          fill=p["green"] if i<stage else p["border_strong"])
        for i in range(5):
            x = self.pad+self.gap*i
            r = round(5*scale)
            if i == stage:
                c.create_image(x, self.y, image=self.star, tags="progress")
            else:
                c.create_oval(x-r, self.y-r, x+r, self.y+r, tags="progress",
                              fill=p["green"] if i<stage else p["surface_alt"],
                              outline=p["green"] if i<stage else p["scroll"], width=max(1, round(scale)))
        if self.window.winfo_ismapped():
            self.window.lift()
            self.window.update_idletasks()

    def close(self):
        try:
            if self.saved_alpha is not None:
                self.root.attributes("-alpha", self.saved_alpha)
                if self.restore_opaque:
                    _layered_window(self.root, restore_opaque=True)
        finally:
            if self.window is not None:
                self.window.destroy()
                self.window = None


def launch_stage(root, stage, language="en", *, page=""):
    card = getattr(root, "_star_launch", None)
    if card is not None:
        try:
            card.language = language
            card.draw(stage, page)
        except tk.TclError:
            # A window manager may already have closed the temporary window.
            pass


class HardwareNotices:
    """Report sustained connection transitions without interrupting play."""

    def __init__(self, app, palette):
        self.app = app
        self.root = app.root
        self.palette = palette
        self.platform = ""
        self.connected_once = False
        self.lost = False
        self.pending = self.timeout = self.card = None

    def observe(self, platform, connected, *, uncertain=False):
        if platform != self.platform:
            self.clear()
            self.platform = platform
        if connected:
            if self.pending is not None:
                self.root.after_cancel(self.pending)
                self.pending = None
            if uncertain:
                return  # Wait for the device itself before announcing recovery.
            self.connected_once = True
            if self.lost:
                self.lost = False
                self.show(True)
        elif self.connected_once and not self.lost and self.pending is None:
            # A fast refresh, ROM swap, or a single incomplete sample is quiet.
            self.pending = self.root.after(3700 if uncertain else 1750, self._lost)

    def _lost(self):
        self.pending = None
        self.lost = True
        self.show(False)

    def clear(self):
        if self.pending is not None:
            self.root.after_cancel(self.pending)
            self.pending = None
        self.connected_once = self.lost = False
        self.dismiss()

    def dismiss(self, _event=None):
        if self.timeout is not None:
            self.root.after_cancel(self.timeout)
            self.timeout = None
        if self.card is not None:
            self.card.destroy()
            self.card = None

    def show(self, online):
        self.dismiss()
        if not self.root.winfo_viewable():
            return
        p, px = self.palette, self.app._ui_px
        accent = p["green"] if online else p["red"]
        text = _MESSAGES.get(self.app._active_language_code(), _MESSAGES["en"])[6 if online else 5]
        bg = p["surface_alt"]
        frame = self.card = tk.Frame(self.root, bg=bg, highlightthickness=px(1),
                                     highlightbackground=accent, cursor="hand2")
        tk.Label(frame, text="●", font=("Segoe UI", 12), bg=bg, fg=accent).pack(
            side="left", padx=(px(12), px(7)))
        tk.Label(frame, text=f"{self.platform}  ·  {text}", bg=bg, fg=p["text_strong"],
                 font=("Segoe UI", 10, "bold"), justify="left",
                 wraplength=max(80, self.root.winfo_width()-px(110))).pack(
            side="left", pady=px(10))
        tk.Label(frame, text="×", font=("Segoe UI", 14), bg=bg, fg=p["muted"]).pack(
            side="left", padx=px(12))
        for target in (frame, *frame.winfo_children()):
            target.bind("<Button-1>", self.dismiss)
        frame.place(relx=1, x=-px(14), y=px(14), anchor="ne")
        frame.lift()
        self.timeout = self.root.after(4500, self.dismiss)
