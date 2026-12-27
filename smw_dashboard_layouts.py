"""Named dashboard layouts. Changes stay local until the tracker saves them."""

from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog, font as tkfont
from unicodedata import normalize

from smw_dashboard import normalize_panels
import smw_star_menu as star_menu


LAYOUT_TRANSLATIONS = {
    "Layouts": ("Diseños", "Dispositions", "Layouts", "Layouts"),
    "Undo": ("Deshacer", "Annuler la modification", "Rückgängig", "Desfazer"),
    "Redo": ("Rehacer", "Rétablir", "Wiederholen", "Refazer"),
    "Import layout…": ("Importar diseño…", "Importer une disposition…", "Layout importieren…", "Importar layout…"),
    "Export layout…": ("Exportar diseño…", "Exporter la disposition…", "Layout exportieren…", "Exportar layout…"),
    "Dashboard layouts": ("Diseños del panel", "Dispositions du tableau de bord", "Dashboard-Layouts", "Layouts do painel"),
    "Choose a layout file exported by this version of SMW Stream Tracker.": (
        "Elige un archivo de diseño exportado por esta versión de SMW Stream Tracker.",
        "Choisissez un fichier de disposition exporté par cette version de SMW Stream Tracker.",
        "Wähle eine Layoutdatei aus, die mit dieser Version von SMW Stream Tracker exportiert wurde.",
        "Escolha um arquivo de layout exportado por esta versão do SMW Stream Tracker.",
    ),
    "Could not export the layout. Save it as a .json file in a writable folder.": (
        "No se pudo exportar el diseño. Guárdalo como archivo .json en una carpeta con permiso de escritura.",
        "Échec de l’exportation. Enregistrez un fichier .json dans un dossier accessible en écriture.",
        "Export fehlgeschlagen. Speichere die .json-Datei in einem Ordner mit Schreibzugriff.",
        "Não foi possível exportar o layout. Salve um arquivo .json em uma pasta com permissão de gravação.",
    ),
    "Classic": ("Clásico", "Classique", "Klassisch", "Clássico"),
    "Save as…": ("Guardar como…", "Enregistrer sous…", "Speichern unter…", "Salvar como…"),
    "Rename…": ("Cambiar nombre…", "Renommer…", "Umbenennen…", "Renomear…"),
    "Delete…": ("Eliminar…", "Supprimer…", "Löschen…", "Excluir…"),
    "Save layout": ("Guardar diseño", "Enregistrer la disposition", "Layout speichern", "Salvar layout"),
    "Rename layout": ("Cambiar nombre del diseño", "Renommer la disposition", "Layout umbenennen", "Renomear layout"),
    "Delete layout": ("Eliminar diseño", "Supprimer la disposition", "Layout löschen", "Excluir layout"),
    "Layout name": ("Nombre del diseño", "Nom de la disposition", "Layoutname", "Nome do layout"),
    "Choose a layout or type a new name.": (
        "Elige un diseño o escribe un nombre nuevo.",
        "Choisissez une disposition ou saisissez un nouveau nom.",
        "Wähle ein Layout oder gib einen neuen Namen ein.",
        "Escolha um layout ou digite um novo nome.",
    ),
    "Enter a name with 1 to 48 characters on one line.": (
        "Escribe un nombre de 1 a 48 caracteres en una sola línea.",
        "Saisissez un nom de 1 à 48 caractères sur une seule ligne.",
        "Gib einen einzeiligen Namen mit 1 bis 48 Zeichen ein.",
        "Digite um nome de 1 a 48 caracteres em uma única linha.",
    ),
    "Overwrite layout": (
        "Sobrescribir diseño", "Remplacer la disposition", "Layout überschreiben", "Sobrescrever layout",
    ),
    "Overwrite “{name}” with the current dashboard?": (
        "¿Sobrescribir «{name}» con el panel actual?",
        "Remplacer « {name} » par le tableau de bord actuel ?",
        "„{name}“ mit dem aktuellen Dashboard überschreiben?",
        "Sobrescrever “{name}” com o painel atual?",
    ),
    "Rename “{source}” to “{name}” and overwrite the existing layout?": (
        "¿Cambiar el nombre de «{source}» a «{name}» y sobrescribir el diseño existente?",
        "Renommer « {source} » en « {name} » et remplacer la disposition existante ?",
        "„{source}“ in „{name}“ umbenennen und das vorhandene Layout überschreiben?",
        "Renomear “{source}” para “{name}” e sobrescrever o layout existente?",
    ),
    "Delete the layout “{name}”?": (
        "¿Eliminar el diseño «{name}»?", "Supprimer la disposition « {name} » ?",
        "Layout „{name}“ löschen?", "Excluir o layout “{name}”?",
    ),
}


def fit_name(label, name, width):
    """Keep a long layout name from pushing status text out of a narrow bar."""
    font = tkfont.Font(root=label, font=label["font"])
    if font.measure(name) <= width:
        return name
    while name and font.measure(name + "…") > width:
        name = name[:-1]
    return name + "…" if name else ""


def _clean_name(value):
    if not isinstance(value, str):
        return ""
    name = normalize("NFC", value.strip())
    return name if len(name) <= 48 and name.isprintable() else ""


def _target_name(value, layouts, previous=None, *, overwrite=False):
    """Resolve equivalent names to the stored spelling, except for case-only renames."""
    name = _clean_name(value)
    if not name:
        raise ValueError("Enter a name with 1 to 48 characters on one line.")
    for key in layouts:
        if key != previous and key.casefold() == name.casefold():
            if not overwrite:
                raise ValueError("Overwriting a saved layout requires confirmation.")
            return key
    return name


def _read_layouts(saved, active, row_type, parse, default):
    """Read valid names once, keeping the first spelling for duplicate names."""
    layouts = {}
    names = {}
    if isinstance(saved, dict):
        for key, rows in saved.items():
            name = _clean_name(key)
            if name and name.casefold() not in names and isinstance(rows, row_type):
                layouts[name] = parse(rows)
                names[name.casefold()] = name

    active = _clean_name(active)
    return layouts, names.get(active.casefold(), active) or next(iter(layouts), default)


def normalize_layouts(config):
    """Migrate legacy panel settings and isolate each layout's mutable data."""
    layouts, active = _read_layouts(config.get("dashboard_layouts"), config.get("dashboard_active_layout"),
                                    list, normalize_panels, "Default")
    # Keep the flat mirror authoritative for users who also run older builds.
    current = config.get("dashboard_panels")
    if isinstance(current, list) or active not in layouts:
        layouts[active] = normalize_panels(current, config.get("dashboard_show_banner", True))
    return {"dashboard_layouts": layouts, "dashboard_active_layout": active}


def _selected(layouts, active):
    panels = normalize_panels(layouts[active])
    return {"dashboard_layouts": layouts, "dashboard_active_layout": active,
            "dashboard_panels": panels,
            "dashboard_show_banner": next(item["visible"] for item in panels if item["id"] == "banner")}


def save_layout(config, values, name=None, *, overwrite=False):
    """Done updates the active layout. Save as targets a new or confirmed name."""
    state = normalize_layouts(config)
    layouts = state["dashboard_layouts"]
    active = state["dashboard_active_layout"]
    if name is not None:
        active = _target_name(name, layouts, overwrite=overwrite)
    layouts[active] = normalize_panels(values["dashboard_panels"], values.get("dashboard_show_banner", True))
    return _selected(layouts, active)


def switch_layout(config, name):
    return _selected(normalize_layouts(config)["dashboard_layouts"], name)


def _renamed(layouts, active, name, overwrite):
    name = _target_name(name, layouts, active, overwrite=overwrite)
    if name != active and name in layouts:
        layouts[name] = layouts.pop(active)
        return layouts, name
    return {name if k == active else k: rows for k, rows in layouts.items()}, name


def _deleted(layouts, active):
    if len(layouts) == 1:
        raise ValueError("Keep at least one layout.")
    del layouts[active]
    return layouts, next(iter(layouts))


def rename_layout(config, name, *, overwrite=False):
    state = normalize_layouts(config)
    return _selected(*_renamed(state["dashboard_layouts"], state["dashboard_active_layout"], name, overwrite))


def delete_layout(config):
    state = normalize_layouts(config)
    return _selected(*_deleted(state["dashboard_layouts"], state["dashboard_active_layout"]))


def _star_values(values):
    """Keep a private copy of the geometry and only the options owned by this view."""
    layout = values.get("star_road_layout")
    result = {"star_road_layout": deepcopy(layout) if isinstance(layout, dict) else {}}
    for key, default in (("star_road_swap", False), ("star_road_sleeve", True), ("star_road_recent", False)):
        value = values.get(key)
        result[key] = value if isinstance(value, bool) else default
    return result


def _star_selected(layouts, active):
    return {"star_road_layouts": layouts, "star_road_active_layout": active, **_star_values(layouts[active])}


def normalize_star_layouts(config):
    """Adopt existing Star Road options without importing or modifying any classic grids."""
    layouts, active = _read_layouts(config.get("star_road_layouts"), config.get("star_road_active_layout"),
                                    dict, _star_values, "Star Road")
    if active not in layouts:
        layouts[active] = _star_values(config)
    return _star_selected(layouts, active)


def save_star_layout(config, values, name=None, *, overwrite=False):
    state = normalize_star_layouts(config)
    layouts, active = state["star_road_layouts"], state["star_road_active_layout"]
    if name is not None:
        active = _target_name(name, layouts, overwrite=overwrite)
    layouts[active] = _star_values({**state, **values})
    return _star_selected(layouts, active)


def switch_star_layout(config, name):
    return _star_selected(normalize_star_layouts(config)["star_road_layouts"], name)


def rename_star_layout(config, name, *, overwrite=False):
    state = normalize_star_layouts(config)
    return _star_selected(*_renamed(state["star_road_layouts"], state["star_road_active_layout"], name, overwrite))


def delete_star_layout(config):
    state = normalize_star_layouts(config)
    return _star_selected(*_deleted(state["star_road_layouts"], state["star_road_active_layout"]))


_FORMAT = "SMWStreamTracker.Layout"
_MAX_BYTES = 64 * 1024


def _share_values(values, star):
    """Only widget geometry, visibility and display options may cross PCs."""
    if star:
        from smw_star_layout import normalize_layout
        result = _star_values(values)
        result["star_road_layout"] = normalize_layout(result["star_road_layout"])
        return result
    return {"dashboard_panels": normalize_panels(values.get("dashboard_panels"),
                                               values.get("dashboard_show_banner", True))}


def export_layout_file(path, config, star):
    """Never include profile, layout names, game data or machine settings."""
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("Expected .json")
    if star:
        source = normalize_star_layouts(config)
    else:
        saved = normalize_layouts(config)
        source = {"dashboard_panels": saved["dashboard_layouts"][saved["dashboard_active_layout"]]}
    data = {"format": _FORMAT, "version": 1, "style": "star_road" if star else "classic",
            "layout": _share_values(source, star)}
    payload = json.dumps(data, indent=2, allow_nan=False).encode("utf-8")
    if len(payload) > _MAX_BYTES:
        raise ValueError("Layout too large")
    # Leave a previous export intact if saving fails.
    out = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with out:
            out.write(payload)
        os.replace(out.name, path)
    except OSError:
        Path(out.name).unlink(missing_ok=True)
        raise


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate layout field")
    return result


def import_layout_file(path):
    with Path(path).open("rb") as source:
        raw = source.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("Layout too large")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_fields)
    if (not isinstance(data, dict) or set(data) != {"format", "version", "style", "layout"}
            or data["format"] != _FORMAT or type(data["version"]) is not int or data["version"] != 1
            or data["style"] not in ("star_road", "classic") or not isinstance(data["layout"], dict)):
        raise ValueError("Unsupported layout")
    star = data["style"] == "star_road"
    layout = _share_values(data["layout"], star)
    # Internal preferences can be migrated or repaired. A shared file must
    # match the export schema exactly, including booleans versus integers.
    if json.dumps(layout, sort_keys=True) != json.dumps(data["layout"], sort_keys=True, allow_nan=False):
        raise ValueError("Invalid layout fields")
    return star, layout


def _share_dialog(app, colors, *, importing, star):
    tr = app._translate_ui_text
    title = tr("Import layout…" if importing else "Export layout…")
    options = dict(parent=app.root, title=title, defaultextension=".json",
                   filetypes=[(tr("Dashboard layouts"), "*.json")])
    if importing:
        path = filedialog.askopenfilename(**options)
        if not path:
            return
        try:
            star, layout = import_layout_file(path)
            if star and getattr(app, "_star_road", None) is None:
                raise ValueError("Star Road unavailable")
        except (OSError, ValueError, RecursionError):
            app._show_localized_error(title, tr("Choose a layout file exported by this version of SMW Stream Tracker."),
                                      parent=app.root)
            return
        name = ask_layout_name(app, colors, star=star)
        if name:
            if star:
                app._set_star_road(True, **save_star_layout(app.config, layout, name, overwrite=True))
            else:
                app._save_dashboard_layout(save_layout(app.config, layout, name, overwrite=True))
    else:
        filename = "SMW-Star-Road.json" if star else "SMW-Classic.json"
        path = filedialog.asksaveasfilename(**options, initialfile=filename)
        if path:
            try:
                export_layout_file(path, app.config, star)
            except (OSError, ValueError):
                app._show_localized_error(title, tr("Could not export the layout. Save it as a .json file in a writable folder."),
                                          parent=app.root)


def ask_layout_name(app, colors, initial="", *, star=False):
    """Return a validated name only after the user approves any replacement."""
    tr = app._translate_ui_text
    title = tr("Rename layout" if initial else "Save layout")
    layouts = (normalize_star_layouts(app.config)["star_road_layouts"] if star
               else normalize_layouts(app.config)["dashboard_layouts"])
    prompt = tr("Layout name" if initial else "Choose a layout or type a new name.")
    choices = () if initial else tuple(layouts)
    value = initial
    while True:
        value = app._ask_stream_desk_string(title, prompt, initialvalue=value, parent=app.root,
                                            choices=choices)
        if value is None:
            return None
        try:
            name = _target_name(value, layouts, initial, overwrite=True)
        except ValueError as error:
            app._show_localized_error(title, tr(str(error)), parent=app.root)
            continue
        if name in layouts and name != initial:
            message = (tr("Rename “{source}” to “{name}” and overwrite the existing layout?")
                       if initial else tr("Overwrite “{name}” with the current dashboard?"))
            if not app._ask_localized_yes_no(tr("Overwrite layout"),
                                             message.format(source=initial, name=name), parent=app.root):
                return None
        return name


def show_layout_menu(app, button, colors):
    """Switch views explicitly, keeping all management actions in the current view."""
    classic = normalize_layouts(app.config)
    road = normalize_star_layouts(app.config)
    tr = app._translate_ui_text
    previous = getattr(button, "dashboard_layout_menu", None)
    if previous is not None:
        previous.destroy()
    menu = button.dashboard_layout_menu = tk.Menu(button, tearoff=False)
    view = getattr(app, "_star_road", None)
    star = view is not None and bool(view.winfo_manager())
    # The same name may exist in both lists. Printable layout names cannot
    # collide with one prefixed by this control character.
    prefix = "\x01"
    if star:
        layouts, active = road["star_road_layouts"], road["star_road_active_layout"]
        save, relabel, delete = save_star_layout, rename_star_layout, delete_star_layout
    else:
        layouts, active = classic["dashboard_layouts"], classic["dashboard_active_layout"]
        save, relabel, delete = save_layout, rename_layout, delete_layout
    selected = prefix + active if star else active
    menu.selection = tk.StringVar(master=menu, value=selected)

    def apply(values, target_star=star):
        ok = app._set_star_road(True, **values) if target_star else app._save_dashboard_layout(values)
        if not ok:
            menu.selection.set(selected)

    def choose(name, target_star):
        if target_star != star or name != active:
            switch = switch_star_layout if target_star else switch_layout
            apply(switch(app.config, name), target_star)

    def copy():
        name = ask_layout_name(app, colors, star=star)
        if name:
            apply(save(app.config, app.config, name, overwrite=True))

    def rename():
        name = ask_layout_name(app, colors, active, star=star)
        if name and name != active:
            apply(relabel(app.config, name, overwrite=True))

    def remove():
        if len(layouts) > 1 and app._ask_localized_yes_no(
                tr("Delete layout"), tr("Delete the layout “{name}”?").format(name=active), parent=app.root):
            apply(delete(app.config))

    status = "disabled" if app._game_mode_session_is_active() else "normal"
    if view is not None:
        for name in road["star_road_layouts"]:
            menu.add_radiobutton(label=name, variable=menu.selection, value=prefix + name,
                                 accelerator="" if name == "Star Road" else "Star Road",
                                 command=lambda key=name: choose(key, True), state=status)
        menu.add_separator()
    for name in classic["dashboard_layouts"]:
        menu.add_radiobutton(label=name, variable=menu.selection, value=name,
                             accelerator=tr("Classic") if view is not None else "",
                             command=lambda key=name: choose(key, False))
    menu.add_separator()
    menu.add_command(label=tr("Save as…"), command=copy)
    menu.add_command(label=tr("Rename…"), command=rename)
    menu.add_command(label=tr("Delete…"), command=remove, state="normal" if len(layouts) > 1 else "disabled")
    menu.add_separator()
    menu.add_command(label=tr("Import layout…"), state=status,
                     command=lambda: _share_dialog(app, colors, importing=True, star=star))
    menu.add_command(label=tr("Export layout…"), command=lambda: _share_dialog(app, colors, importing=False, star=star))
    app._style_stream_desk_menu_tree(menu)
    try:
        star_menu.popup(menu, button.winfo_rootx(), button.winfo_rooty() + button.winfo_height(), colors)
    finally:
        menu.grab_release()
