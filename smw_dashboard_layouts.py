"""Named dashboard layouts. Changes stay local until the tracker saves them."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from unicodedata import normalize

from smw_dashboard import normalize_panels


LAYOUT_TRANSLATIONS = {
    "Layouts": ("Diseños", "Dispositions", "Layouts", "Layouts"),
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


def normalize_layouts(config):
    """Migrate legacy panel settings and isolate each layout's mutable data."""
    layouts = {}
    saved = config.get("dashboard_layouts")
    names = {}
    if isinstance(saved, dict):
        for key, rows in saved.items():
            name = _clean_name(key)
            if name and name.casefold() not in names and isinstance(rows, list):
                layouts[name] = normalize_panels(rows)
                names[name.casefold()] = name

    active = _clean_name(config.get("dashboard_active_layout"))
    active = names.get(active.casefold(), active) or next(iter(layouts), "Default")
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


def rename_layout(config, name, *, overwrite=False):
    state = normalize_layouts(config)
    layouts, active = state["dashboard_layouts"], state["dashboard_active_layout"]
    name = _target_name(name, layouts, active, overwrite=overwrite)
    if name != active and name in layouts:
        layouts[name] = layouts.pop(active)
        return _selected(layouts, name)
    return _selected({name if k == active else k: rows for k, rows in layouts.items()}, name)


def delete_layout(config):
    state = normalize_layouts(config)
    layouts = state["dashboard_layouts"]
    if len(layouts) == 1:
        raise ValueError("Keep at least one layout.")
    del layouts[state["dashboard_active_layout"]]
    return _selected(layouts, next(iter(layouts)))


def ask_layout_name(app, colors, initial=""):
    """Return a validated name only after the user approves any replacement."""
    tr = app._translate_ui_text
    title = tr("Rename layout" if initial else "Save layout")
    layouts = normalize_layouts(app.config)["dashboard_layouts"]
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
    """Switch or manage the current layout without touching other settings."""
    state = normalize_layouts(app.config)
    layouts, active = state["dashboard_layouts"], state["dashboard_active_layout"]
    tr = app._translate_ui_text
    previous = getattr(button, "dashboard_layout_menu", None)
    if previous is not None:
        previous.destroy()
    menu = button.dashboard_layout_menu = tk.Menu(button, tearoff=False)
    menu.selection = tk.StringVar(master=menu, value=active)

    def choose(name):
        if name != active and not app._save_dashboard_layout(switch_layout(app.config, name)):
            menu.selection.set(active)

    def copy():
        name = ask_layout_name(app, colors)
        if name:
            app._save_dashboard_layout(save_layout(app.config, app.config, name, overwrite=True))

    def rename():
        name = ask_layout_name(app, colors, active)
        if name and name != active:
            app._save_dashboard_layout(rename_layout(app.config, name, overwrite=True))

    def remove():
        if len(layouts) > 1 and app._ask_localized_yes_no(
                tr("Delete layout"), tr("Delete the layout “{name}”?").format(name=active), parent=app.root):
            app._save_dashboard_layout(delete_layout(app.config))

    for name in layouts:
        menu.add_radiobutton(label=name, variable=menu.selection, value=name,
                             command=lambda key=name: choose(key))
    menu.add_separator()
    menu.add_command(label=tr("Save as…"), command=copy)
    menu.add_command(label=tr("Rename…"), command=rename)
    menu.add_command(label=tr("Delete…"), command=remove, state="normal" if len(layouts) > 1 else "disabled")
    app._style_stream_desk_menu_tree(menu)
    try:
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
    finally:
        menu.grab_release()
