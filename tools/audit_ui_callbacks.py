"""Offline audit of tracker UI call sites. Run with python tools/audit_ui_callbacks.py.

Read, never import, the tracker modules. Check Python signatures, Tk constructor
options and callback arity without invoking any action. Use --verbose to review
dynamic registrations that need runtime coverage. Counts refer to source
expressions and may overlap when a helper forwards a callback.
"""

import argparse
import ast
import builtins
from collections import ChainMap, Counter, defaultdict
import dis
from functools import lru_cache
import inspect
from pathlib import Path
from types import CodeType
import tkinter as tk
from tkinter import ttk


ROOT = Path(__file__).resolve().parents[1]
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
# Callback argument index, number of arguments supplied by Tk.
REGISTRATIONS = {
    "bind": (1, 1), "bind_all": (1, 1), "bind_class": (2, 1),
    "tag_bind": (2, 1), "trace_add": (1, 3), "protocol": (1, 0),
    "after": (1, None), "after_idle": (0, None),
}
COMMANDS = {
    "Button", "Checkbutton", "Radiobutton", "MarioCheckbutton", "OutlinedButton",
    "add_command", "add_checkbutton", "add_radiobutton", "configure", "config",
    "heading", "checkbox", "Scale", "Spinbox", "_button", "_action", "_control",
    "_make_action_button", "_add_path_row", "option", "button", "add_action",
    "add_mario_command", "add_mario_radio", "add_file_location_card",
    "make_quick_option", "add_header_option", "illustrated_action",
    "_request_game_mode_start", "launch",
}
# Extra parameters that eventually become commands, bindings, or traces.
FORWARDED = {
    "_make_card": ("header_action_command", 0), "_make_status_tile": ("icon_command", 1),
    "make_live_time_death_metric": ("reset_command", 0),
    "add_platform_setup_path": ("browse_command", 0),
    "protected_menu_action": ("action", 0), "_run_with_streamer_privacy_warning": ("action", 0),
    "open_from_settings": ("action", 0), "add_change_callback": ("callback", 0),
    "add_prepaint_callback": ("callback", 0), "StarRoad": ("open_details", 0),
    "_song": ("open_details", 0), "bind_title_hold": ("edit", 0),
    "build_widgets": ("edit", 0), "TestTab": ("change_platform", 1),
    "_bind_fast_vertical_scroll": ("after_scroll", 0),
    "_register_customizable_table": ("after_style", 0),
    "_render_smwcentral_home_carousel_card": ("on_ready", 0),
    "_queue_smwcentral_home_image": ("on_ready", 0),
}


def name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


@lru_cache(None)
def signature(node):
    """Build the public signature without executing annotations or defaults."""
    p = inspect.Parameter
    a = node.args
    params = []
    positional = a.posonlyargs + a.args
    for i, arg in enumerate(positional):
        kind = p.POSITIONAL_ONLY if i < len(a.posonlyargs) else p.POSITIONAL_OR_KEYWORD
        default = p.empty if i < len(positional) - len(a.defaults) else None
        params.append(p(arg.arg, kind, default=default))
    if a.vararg:
        params.append(p(a.vararg.arg, p.VAR_POSITIONAL))
    for arg, default in zip(a.kwonlyargs, a.kw_defaults):
        params.append(p(arg.arg, p.KEYWORD_ONLY, default=p.empty if default is None else None))
    if a.kwarg:
        params.append(p(a.kwarg.arg, p.VAR_KEYWORD))
    return inspect.Signature(params)


def undefined_globals(tree, path):
    # Bytecode omits deliberately unreachable compatibility code.
    known = set(dir(builtins)) | {"__file__", "__cached__", "__annotations__"}
    uses = []
    pending = [compile(tree, str(path), "exec")]
    while pending:
        code = pending.pop()
        pending.extend(c for c in code.co_consts if isinstance(c, CodeType))
        for op in dis.get_instructions(code):
            if op.opname == "STORE_GLOBAL" or (op.opname == "STORE_NAME" and code.co_name == "<module>"):
                known.add(op.argval)
            if op.opname == "LOAD_GLOBAL" or (op.opname == "LOAD_NAME" and code.co_name == "<module>"):
                uses.append((op.positions.lineno, op.argval))
    for line, symbol in uses:
        if symbol not in known:
            yield f"{path.name}:{line}: undefined global {symbol}"


def tk_options():
    """Read option names from this installation's Tk. No tracker window opens."""
    try:
        root = tk.Tk()
    except tk.TclError as error:
        print(f"Tk option checks unavailable ({error})")
        return {}
    root.withdraw()
    result = {}
    try:
        for module, widgets in (
            (tk, "Button Canvas Checkbutton Entry Frame Label Listbox Menu Radiobutton Scale Scrollbar Text"),
            (ttk, "Button Checkbutton Combobox Notebook Progressbar Radiobutton Scrollbar Treeview"),
        ):
            for widget in widgets.split():
                factory = getattr(module, widget)
                item = factory(root)
                result[factory] = set(item.keys()) | {"master", "cnf", "name", "class"}
                item.destroy()
        return result
    finally:
        root.destroy()


def definitions(node):
    """Include local helpers under if/try/for, stopping at nested scopes."""
    found = {}
    pending = list(reversed(node.body))
    while pending:
        item = pending.pop()
        if isinstance(item, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            found[item.name] = item
        elif isinstance(item, (ast.stmt, ast.ExceptHandler, ast.match_case)):
            pending.extend(reversed(list(ast.iter_child_nodes(item))))
    return found


class Audit(ast.NodeVisitor):
    def __init__(self, trees, options):
        self.options = options
        self.counts = Counter()
        self.errors = []
        self.dynamic = []
        self.modules = {mod: definitions(tree) for mod, tree in trees.items()}
        self.classes = {k: v for members in self.modules.values()
                        for k, v in members.items() if isinstance(v, ast.ClassDef)}
        self.methods = {cls: definitions(body) for cls, body in self.classes.items()}
        self.fields = defaultdict(set)
        self.instances = defaultdict(set)
        self.aliases = {}
        for cls, body in self.classes.items():
            for stmt in body.body:
                if isinstance(stmt, ast.Assign):
                    for key in stmt.targets:
                        self.fields[cls].add(name(key))
                        if name(stmt.value) in self.classes:
                            self.aliases[cls, name(key)] = name(stmt.value)
            for n in ast.walk(body):
                if isinstance(n, ast.Attribute) and name(n.value) == "self" and isinstance(n.ctx, ast.Store):
                    self.fields[cls].add(n.attr)
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call):
                    for target in n.targets:
                        if (isinstance(target, ast.Attribute) and name(target.value) == "self"
                                and name(n.value.func) in self.classes):
                            self.instances[cls, target.attr].add(name(n.value.func))
        for mod, tree in trees.items():
            self.path = ROOT / (mod + ".py")
            self.counts["modules"] += 1
            self.errors.extend(undefined_globals(tree, self.path))
            self.cls = None
            self.scope = ChainMap({}, self.modules[mod])
            self.visit(tree)

    def visit_Import(self, node):
        for alias in node.names:
            if alias.name in self.modules:
                self.scope[alias.asname or alias.name] = self.modules[alias.name]

    def visit_ImportFrom(self, node):
        members = self.modules.get(node.module, {})
        for alias in node.names:
            if alias.name in members:
                self.scope[alias.asname or alias.name] = members[alias.name]

    def visit_ClassDef(self, node):
        previous, self.cls = self.cls, node.name
        self.generic_visit(node)
        self.cls = previous

    def visit_FunctionDef(self, node):
        params = node.args.args + node.args.posonlyargs + node.args.kwonlyargs
        self.scope = self.scope.new_child({arg.arg: None for arg in params})
        if not isinstance(node, ast.Lambda):
            self.scope.update(definitions(node))
            # A menu or a dashboard may select a callback by row index later.
            index = {"_game_mode_definitions": 3, "_game_mode_dashboard_control_definitions": 1,
                     "_release_actions": 1}.get(node.name)
            if index is not None:
                for stmt in ast.walk(node):
                    if isinstance(stmt, ast.Return) and stmt.value is not None:
                        self.action_table(stmt.value, index)
        self.generic_visit(node)
        self.scope = self.scope.parents

    visit_AsyncFunctionDef = visit_Lambda = visit_FunctionDef

    def action_table(self, table, index):
        for row in ast.walk(table):
            if isinstance(row, ast.Tuple) and len(row.elts) > index:
                if isinstance(row.elts[index], (ast.Attribute, ast.Lambda, ast.Name)):
                    self.callback(row.elts[index], 0, "action table entries")

    def visit_Assign(self, node):
        # Settings and the compact dashboard save rows for a later layout pass.
        for key in node.targets:
            if isinstance(key, ast.Name):
                if key.id.endswith("_settings_groups") or key.id == "shortcuts":
                    self.action_table(node.value, 2 if key.id == "shortcuts" else 1)
                elif key.id == "platform_setup_actions" or (
                        self.cls == "StarRoad" and key.id == "action" and isinstance(node.value, ast.IfExp)):
                    self.action_table(node.value, 2)
                elif key.id == "page_refresh" and isinstance(node.value, ast.Call):
                    source = node.value.func
                    if isinstance(source, ast.Attribute) and isinstance(source.value, ast.Dict):
                        self.scope[key.id] = source.value.values
                if isinstance(node.value, (ast.Lambda, ast.Tuple, ast.List, ast.IfExp)):
                    self.scope[key.id] = node.value
                elif isinstance(node.value, ast.Call) and name(node.value.func) in self.classes:
                    self.scope[key.id] = name(node.value.func)
        self.generic_visit(node)

    def visit_For(self, node):
        self.loop_callbacks(node.target, node.iter)
        self.generic_visit(node)

    def visit_ListComp(self, node):
        self.scope = self.scope.new_child()
        for generator in node.generators:
            self.loop_callbacks(generator.target, generator.iter)
        self.generic_visit(node)
        self.scope = self.scope.parents

    def loop_callbacks(self, keys, rows):
        if (isinstance(rows, ast.Call) and name(rows.func) == "enumerate" and rows.args
                and isinstance(keys, ast.Tuple)):
            keys, rows = keys.elts[-1], rows.args[0]
        if isinstance(rows, ast.Name):
            rows = self.scope.get(rows.id)
        if isinstance(keys, ast.Tuple) and isinstance(rows, (ast.Tuple, ast.List)):
            for i, key in enumerate(keys.elts):
                if isinstance(key, ast.Name) and key.id in {
                        "command", "cmd", "action", "action_command", "handler", "callback"}:
                    self.scope[key.id] = [row.elts[i] for row in rows.elts
                                          if isinstance(row, ast.Tuple) and len(row.elts) > i]

    def method(self, cls, attr):
        if cls in self.classes:
            if attr in self.methods[cls]:
                return self.methods[cls][attr]
            for base in self.classes[cls].bases:
                target = self.method(name(base), attr)
                if target:
                    return target
        return None

    def resolve(self, node):
        """Return the target and whether the receiver is passed implicitly."""
        if isinstance(node, ast.Lambda):
            return node, False
        if isinstance(node, ast.Name):
            target = self.scope.get(node.id)
            if isinstance(target, ast.ClassDef):
                return self.method(target.name, "__init__"), True
            if isinstance(target, FUNCTION):
                return target, False
        if isinstance(node, ast.Attribute):
            receiver = name(node.value)
            source = self.scope.get(receiver)
            if isinstance(source, dict):
                target = source.get(node.attr)
                if isinstance(target, ast.ClassDef):
                    return self.method(target.name, "__init__"), True
                return target, False
            bound = receiver not in self.classes
            cls = source if isinstance(source, str) else receiver
            if receiver == "self":
                cls = self.cls
            elif receiver in ("app", "probe_app"):
                cls = "TrackerApp"
            elif isinstance(node.value, ast.Attribute):
                owner = name(node.value.value)
                owner = self.cls if owner == "self" else "TrackerApp" if owner == "app" else owner
                candidates = self.instances.get((owner, receiver), ())
                cls = next(iter(candidates)) if len(candidates) == 1 else None
                if (owner, receiver) == ("StarRoad", "editor"):
                    cls = "StarRoadEditor"
            if (cls, node.attr) in self.aliases:
                return self.method(self.aliases[cls, node.attr], "__init__"), True
            target = self.method(cls, node.attr)
            if target:
                decorators = {name(d) for d in target.decorator_list}
                return target, ("classmethod" in decorators or (bound and "staticmethod" not in decorators))
            if cls in self.classes and node.attr not in self.fields[cls]:
                if not self.classes[cls].bases and cls != "EditorToolbar":
                    self.errors.append(f"{self.location(node)}: unknown {cls} member {node.attr}")
        return None, False

    def location(self, node):
        return f"{self.path.name}:{node.lineno}"

    def check(self, node, args, kwargs, category, partial=False, resolved=None):
        target, bound = resolved or self.resolve(node)
        if not target:
            return {}
        self.counts[category] += 1
        sig = signature(target)
        try:
            bind = sig.bind_partial if partial else sig.bind
            return bind(*([None] if bound else []), *args, **kwargs).arguments
        except TypeError as error:
            self.errors.append(f"{self.location(node)}: {category} {ast.unparse(node)[:90]}: {error}")
            return {}

    def callback(self, node, argc, category):
        value = self.scope.get(name(node)) if isinstance(node, ast.Name) else None
        resolved = self.resolve(node)
        if isinstance(value, list) and value:
            self.scope = self.scope.new_child({node.id: None})
            for item in value:
                self.callback(item, argc, "action table entries")
            self.scope = self.scope.parents
        elif isinstance(value, ast.IfExp):
            self.scope = self.scope.new_child({node.id: None})
            self.callback(value, argc, category)
            self.scope = self.scope.parents
        elif isinstance(node, ast.IfExp):
            self.callback(node.body, argc, category)
            self.callback(node.orelse, argc, category)
        elif isinstance(node, ast.Constant) and node.value in (None, ""):
            return
        elif resolved[0]:
            self.check(node, [None] * argc, {}, category, resolved=resolved)
        elif self.cls == "EditorToolbar" and isinstance(node, ast.Attribute) and name(node.value) == "self":
            # Shared toolbar commands must work with either editor.
            for editor in ("DashboardEditor", "StarRoadEditor"):
                target = self.method(editor, node.attr)
                if target:
                    self.check(node, [None] * argc, {}, category, resolved=(target, True))
                else:
                    self.errors.append(f"{self.location(node)}: unknown {editor} member {node.attr}")
        elif isinstance(node, ast.Attribute) and node.attr in {
                "destroy", "focus_set", "focus_force", "grab_set", "xview", "yview"}:
            factory = tk.Text if node.attr in {"xview", "yview"} else tk.Frame
            self.counts["Tk method callbacks"] += 1
            try:
                inspect.signature(getattr(factory, node.attr)).bind(None, *([None] * argc))
            except TypeError as error:
                self.errors.append(f"{self.location(node)}: {ast.unparse(node)}: {error}")
        else:
            if isinstance(node, ast.Call):
                factory = self.resolve(node.func)[0]
                if isinstance(factory, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    targets = [r.value for r in factory.body if isinstance(r, ast.Return)]
                    if len(targets) == 1:
                        result = targets[0]
                        if isinstance(result, ast.Name):
                            result = definitions(factory).get(result.id)
                        if isinstance(result, FUNCTION):
                            self.check(node, [None] * argc, {}, category, resolved=(result, False))
                            return
            self.dynamic.append(f"{self.location(node)}: {category} {ast.unparse(node)[:100]}")

    def visit_Call(self, node):
        f = node.func
        key = name(f)
        kwargs = {k.arg: k.value for k in node.keywords if k.arg}
        star = next((i for i, a in enumerate(node.args) if isinstance(a, ast.Starred)), len(node.args))
        partial = len(kwargs) != len(node.keywords) or star < len(node.args)
        args = node.args[:star]
        values = self.check(f, args, kwargs, "Python calls", partial)
        if key == "_make_action_button":
            self.counts["action button factory calls"] += 1
            if "command" not in values:
                self.errors.append(f"{self.location(f)}: could not verify action button command")
        factory = None
        if isinstance(f, ast.Attribute) and name(f.value) in ("tk", "ttk"):
            module = tk if name(f.value) == "tk" else ttk
            factory = getattr(module, key, None)
            if isinstance(factory, type):
                self.counts["Tk constructors"] += 1
                try:
                    sig = inspect.signature(factory)
                    (sig.bind_partial if partial else sig.bind)(*args, **kwargs)
                except TypeError as error:
                    self.errors.append(f"{self.location(f)}: {ast.unparse(f)}: {error}")
        elif key == "MarioCheckbutton":
            factory = tk.Checkbutton
        if factory in self.options:
            self.counts["Tk option lists"] += 1
            for arg in kwargs:
                if arg.rstrip("_") not in self.options[factory]:
                    self.errors.append(f"{self.location(f)}: {key}: unexpected Tk option {arg}")
        if key in REGISTRATIONS and isinstance(f, ast.Attribute):
            index, argc = REGISTRATIONS[key]
            if len(args) > index or "func" in kwargs:
                self.counts["event/timer registrations"] += 1
            if len(args) > index:
                if argc is None:
                    argc = len(args) - index - 1
                self.callback(args[index], argc, "event/timer callbacks")
            elif "func" in kwargs:
                self.callback(kwargs["func"], argc or 0, "event/timer callbacks")
        if key in COMMANDS:
            cmd = values.get("command", kwargs.get("command"))
            if cmd is not None:
                self.counts["command registrations"] += 1
                self.callback(cmd, int(key == "Scale"), "commands")
        if key in FORWARDED:
            param, argc = FORWARDED[key]
            if param in values:
                self.callback(values[param], argc, "forwarded callbacks")
        if key == "_watch" and len(args) >= 2:
            self.callback(args[-1], 3, "forwarded callbacks")
        if key in {"_install_game_title_tree_overlay", "_install_shared_difficulty_tree_pills",
                   "_build_non_smw_game_library_tab"}:
            for param, argc in (("double_click", 0), ("context_click", 1),
                                ("select_platform", 1), ("launch_selected", 0)):
                if param in values:
                    self.callback(values[param], argc, "forwarded callbacks")
        self.generic_visit(node)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    trees = {p.stem: ast.parse(p.read_text(encoding="utf-8-sig"), str(p))
             for p in sorted(ROOT.glob("[sS][mM][wW]*.py"))}
    audit = Audit(trees, tk_options())
    if args.verbose:
        for line in audit.dynamic:
            print(line)
    for issue in sorted(set(audit.errors)):
        print(issue)
    for key, count in audit.counts.items():
        print(f"{key}: {count}")
    print(f"Dynamic expressions at registration or forwarding sites: {len(audit.dynamic)}")
    print(f"Issues: {len(set(audit.errors))}")
    return int(bool(audit.errors))


if __name__ == "__main__":
    raise SystemExit(main())
