#| 87_gui: GTK4 / libadwaita window over the same commands. gi is imported only when 'winecask gui' runs; slow jobs run as winecask child processes.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

GUI_TOOLS = (("winecfg", "Wine settings"), ("explorer", "File explorer"), ("regedit", "Registry editor"), ("taskmgr", "Task manager"), ("control", "Control panel"), ("start cmd", "Command prompt"))
GUI_SWITCHES = (("net", "Network while playing", "Off keeps the program offline; installers never get it"),
                ("dir", "Start programs in their own folder", "Saves there go to this prefix and the originals are never changed; a program can read its whole folder (Open With uses it too)"),
                ("gpu", "GPU", "Direct rendering (OpenGL, Vulkan)"), ("sound", "Sound", "PipeWire / PulseAudio"),
                ("hidraw", "Raw HID devices", "Some controllers need it (/dev/hidraw*)"), ("usb", "USB devices", "Wider than hidraw: only if a device needs it"),
                ("webcam", "Webcams", "Every video device (/dev/video*) while playing"), ("print", "Printing", "Gives the program your CUPS socket"),
                ("compat32", "32-bit programs", "Allow i386 code on 64-bit Wine"))
GUI_URL = "https://github.com/outusuke/winecask"
GUI_EXTS = ("exe", "msi", "bat", "cmd", "lnk")
GUI_DISPLAYS = ("auto", "wayland", "x11", "both")
GUI_DEPS = (("Core fonts", "Arial, Times New Roman, Courier...", "corefonts", None),
            ("Visual C++ 2015-2022", "Needed by many games and apps", "vcrun2022", None),
            (".NET Framework 4.8", "Large download, takes a while", "dotnet48", None),
            ("DXVK", "Direct3D 9-11 over Vulkan (needs a Vulkan GPU); turns the DXVK option on", "dxvk", "dxvk"),
            ("VKD3D-Proton", "Direct3D 12 over Vulkan (needs a Vulkan GPU); turns its option on", "vkd3d", "vkd3d"))
GUI_RUN_SWITCHES = (("dxvk", "DXVK", "Direct3D 9-11 over Vulkan; the DLLs must be in the prefix (winetricks dxvk)"),
                    ("vkd3d", "VKD3D-Proton", "Direct3D 12 over Vulkan; the DLLs must be in the prefix"),
                    ("mangohud", "MangoHud", "Performance overlay for OpenGL and Vulkan games; needs MangoHud installed on this computer"),
                    ("gamemode", "GameMode", "Performance mode while it runs; needs gamemode and xdg-dbus-proxy installed, and lets the program reach the GameMode service"))
def runner_choices(current):
    """-> (labels, values, selected index) of the Wine build list: System Wine first, installed builds, then a custom setting that is neither."""
    system, names = resolve_runner("")[0], list_runners()
    same = bool(current and system and os.path.realpath(resolve_runner(current)[0] or "") == os.path.realpath(system))
    custom = [current] if current and not same and current not in names else []
    labels = [f"System Wine ({tilde(system)})" if system else "System Wine (not found)"] + names + [f"Custom: {tilde(c)}" for c in custom]
    values = [""] + names + custom
    return labels, values, 0 if not current or same else values.index(current)


def runner_status(current):
    wine = resolve_runner(current)[0]
    return f"Using {tilde(wine)}" if wine else "Wine not found: install Wine on this computer, or add or download a build below"


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def fmt_size(b):
    return f"{b / 1048576:.1f} MiB" if b >= 1048576 else f"{max(1, b // 1024) if b else 0} KiB"


SAVED_KINDS = {"new": ("New file", "document-new-symbolic"), "replaces": ("Replaces a file in the folder", "document-edit-symbolic"),
               "deleted": ("Deleted by the program, stays in the folder", "user-trash-symbolic")}


DOCTOR_ICONS = {"OK": "object-select-symbolic", "NOTE": "dialog-information-symbolic", "WARN": "dialog-warning-symbolic", "FAIL": "dialog-error-symbolic"}


def doctor_rows(lines):
    """[(OK | NOTE | WARN | FAIL, text)] from the lines 'winecask doctor' printed."""
    return [(m[1], m[2]) for m in (re.match(r"(OK|NOTE|WARN|FAIL)\s+(.*)", l) for l in lines) if m]


def doctor_copy_text(rows):
    return "\n".join(f"{st:<4}  {text}" for st, text in rows)


def doctor_display(text):
    """(title, subtitle, command) for one Doctor row: a long list moves under its heading, an install command gets its own copyable row."""
    m = re.match(r"to (fix|add): (.*)", text)
    if m: return f"To {m[1]}, run in a terminal", m[2], m[2]
    head, sep, tail = text.rpartition(": ")
    return (head, tail, "") if sep and len(text) > 90 else (text, "", "")


DIAGNOSE_WARN = ("missing ", "no audio driver", "crash address", "Wine could not", "the program asked")


def diagnose_rows(lines):
    """[(WARN | NOTE, text)] from what 'winecask diagnose --run' printed after its 'log:' line; install commands become their own 'to fix:' rows."""
    at = max((i for i, l in enumerate(lines) if l.startswith("log: ")), default=-1)
    rows = []
    for l in lines[at + 1:]:
        l = l.strip()
        m = re.match(r"check system library (\S+?): (.*)", l)
        if m:
            rows.append(("NOTE", f"{m[1]} may be missing"))
            cmd, alt = m[2].split("  ")[0], re.search(r"\(64-bit: (.+?)\)$", m[2])
            if cmd.startswith(("sudo ", "apt-file ", "pacman ", "zypper ", "dnf ")):
                if alt: rows.append(("NOTE", f"to fix (64-bit): sudo dnf install {alt[1]}"))
                rows.append(("NOTE", f"to fix (32-bit): {cmd}" if alt else f"to fix: {cmd}"))
        elif l and not l.startswith("nothing recognised"):
            rows.append(("WARN" if l.startswith(DIAGNOSE_WARN) else "NOTE", l))
    if at >= 0: rows.append(("NOTE", f"Full log: {lines[at][5:].strip()}"))
    return rows


def edit_program_env(cfg, prog, text):
    keep = text.split(); gone = {v.partition("=")[0] for v in cfg["programs"][prog]["env"]} - {t.partition("=")[0] for t in keep}
    for v in [f"-{k}" for k in sorted(gone)] + keep:
        e = set_program(cfg, prog, "env", v)
        if e: return e


def program_tags(p):
    """Short text for a saved program's own DXVK, VKD3D and MangoHud choices, e.g. 'MangoHud on'."""
    names = {k: title for k, title, _s in GUI_RUN_SWITCHES}
    tags = [f"{names[k]} {'on' if p[k] == '1' else 'off'}" for k in PROGRAM_SWITCHES if p[k]]
    tags += [f"{k} {'on' if p[k] == '1' else 'off'}" for k in PROGRAM_PERMISSIONS if p[k]]
    return ", ".join(tags + [f"{k} {p[k]}" for k in PROGRAM_CHOICES if p[k]])


def saved_groups(found, now=None):
    """[(title, detail, kind, path, folder)] for the Review list: everything inside a subfolder is one entry, so thousands of files stay a short list."""
    now = now or time.time(); out = []
    for x in found:
        tops = {}
        for item in overlay_files(x): tops.setdefault(item[0].split("/", 1)[0], []).append(item)
        folder = tilde(x["folder"])
        for top, items in tops.items():
            path = f"{x['dir']}/upper/{top}"
            if len(items) == 1 and items[0][0] == top:
                _, kind, size, mtime = items[0]
                parts = [SAVED_KINDS[kind][0]] + ([fmt_size(size)] if kind != "deleted" else []) + [f"{fmt_age(max(0, int(now - mtime)))} ago"]
                out.append((top, " · ".join(parts), kind, path, folder)); continue
            kinds = [i[1] for i in items]; saved = [i for i in items if i[1] != "deleted"]
            kind = "replaces" if "replaces" in kinds else "new" if "new" in kinds else "deleted"
            parts = ([plural(len(saved), "file"), fmt_size(sum(i[2] for i in saved))] if saved else []) + ([f"replaces {plural(kinds.count('replaces'), 'file')}"] if "replaces" in kinds else [])
            parts += ([f"{kinds.count('deleted')} deleted"] if "deleted" in kinds else []) + [f"newest {fmt_age(max(0, int(now - max(i[3] for i in items))))} ago"]
            out.append((top + "/", " · ".join(parts), kind, path, folder))
    return out


def saved_files_rows(found, limit=200, now=None):
    """[(name, detail, kind, folder)] for the list in the Review window."""
    rows = [g[:3] + g[4:] for g in saved_groups(found, now)]
    return rows[:limit] + ([(f"and {len(rows) - limit} more", "", None, None)] if len(rows) > limit else [])


def saved_file_paths(found, limit=200):
    """Where each row of saved_files_rows is kept on this computer, in the same order."""
    return [g[3] for g in saved_groups(found)][:limit]


def saved_overview(name, found):
    """One folder with a link to each program folder's saved files, so Show files opens a single window."""
    d = f"{prefix_root(name)}/saved-files"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    for x in found:
        base = os.path.basename(x["folder"].rstrip("/")) or "folder"; n, k = base, 2
        while os.path.lexists(f"{d}/{n}"): n = f"{base}-{k}"; k += 1
        os.symlink(f"{x['dir']}/upper", f"{d}/{n}")
    return d


def saved_files_body(found):
    replaces = sum(1 for x in found for i in overlay_files(x) if i[1] == "replaces")
    text = ("Programs started in their own folder changed these files. The real folders stay untouched until you apply them. "
            + (f"Applying replaces {plural(replaces, 'file')} already in the folder; you can undo for {UNDO_MINUTES} minutes." if replaces else f"Applying adds them to the folder; you can undo it for {UNDO_MINUTES} minutes.")
            + (" Files the program deleted stay in the folder." if any(x["gone"] for x in found) else ""))
    return f"{tilde(found[0]['folder'])}\n\n{text}" if len(found) == 1 else text


def undo_text(u):
    where = ", ".join(tilde(f) for f in u["folders"])
    return f"{plural(u['files'], 'file')} applied to {where}. {plural(u['replaced'], 'replaced file')} kept until {time.strftime('%H:%M', time.localtime(u['until']))}. Undo puts the replaced files back and returns the saved files to the prefix."


def dir_result_text(lines, folder=None):
    t = "\n".join(lines)
    m, g, u = re.search(r"recovered (\d+) file", t), re.search(r"forgot (\d+) program folder", t), re.search(r"undone: (\d+) replaced file\(s\) put back, (\d+) copied", t)
    if m: out = f"Applied {plural(int(m[1]), 'file')} to " + (tilde(folder) if folder else "their program folders") + "."
    elif g: out = "Discarded the saved files."
    elif u: return f"Undone: put back {plural(int(u[1]), 'replaced file')} and removed {plural(int(u[2]), 'copied file')}. The saved files are in the prefix again."
    else: return "Done"
    return out + (" Deleted files were not deleted there." if "not deleted in the real folder" in t else "")


def dir_choice_text(overlay):
    return "Start in the program's folder (saves there go to this prefix; the original is never changed)" if overlay else "Start in the program's folder (shared read-only: saves there fail, bubblewrap 0.11 is needed)"


GUI_RUN_TEXTS = (("winedebug", "WINEDEBUG (empty: -all)"), ("workdir", "Start folder (/path or ~/folder)"), ("pre_launch", "Command to run in the sandbox before each run"))


GUI_HINTS = ((r"Bad EXE format", "This looks like a 32-bit program: turn on '32-bit programs' (Sandbox tab)"),
             (r"err:font|[Cc]ould not find font", "Font trouble: Components tab, 'Fonts from this computer'"),
             (r"Read-only file system", "The program tried to write somewhere read-only: share that folder read and write (Sandbox tab, Folders)"),
             (r"vkCreateInstance|VK_ERROR_INCOMPATIBLE_DRIVER|[Ff]ailed to (load|create) [Vv]ulkan|err:vulkan", "Vulkan is not working here: turn DXVK and VKD3D-Proton off (Settings tab); 'winecask doctor' checks the driver"),
             (r"No driver from .*could be initialized|Failed to load driver L?.pulse", "Wine has no audio driver: install the audio part of your Wine (the package that provides winepulse.drv)"),
             (r"could not load kernel32|failed to open .*\\.wine", "The Wine prefix looks broken: Reset it (Settings tab, Danger)"))


def gui_hints(text):
    """What to try, from Wine's own error lines: [str]."""
    out = []
    for m in re.finditer(r"Library (\S+?)\.dll\b[^\n]*not found", text, re.I):
        n = m.group(1).lower()
        verb = next((v for p, v in DLL_VERBS if n.startswith(p)), None)
        out.append(f"{m.group(1)}.dll is missing: " + (f"install {verb} (Components tab)" if verb else "the program or its installer has to provide it"))
    out += [h for rx, h in GUI_HINTS if re.search(rx, text)]
    return dedupe(out)[:6]


def with_wine_errors(args):
    """The arguments of a failed run or launch, again with Wine's error messages on; None when that would change nothing."""
    if args[:1] not in (("run",), ("launch",)) or any(a.startswith("--debug") for a in args): return None
    return (args[0], "--debug", "err+all") + tuple(args[1:])


def gui_prefixes():
    try: return sorted(f[:-5] for f in os.listdir(CONF) if f.endswith(".conf"))
    except OSError: return []


def parse_tricks(lines):
    cat, out = "", []
    for l in lines:
        h = re.match(r"=+ (\w+) =+$", l.strip())
        if h: cat = h[1]; continue
        m = cat and re.match(r"(\S+)\s+(.*?)\s*(\[downloadable\])?\s*$", l)
        if m: out.append((cat, m[1], m[2], bool(m[3])))
    return out


def verb_log(name):
    """The winetricks verbs run in this prefix, oldest first, from the log winetricks keeps inside it (a reset deletes it)."""
    try:
        with open(f"{private_home(name)}/.wine/winetricks.log", errors="replace") as f: return [w[0] for w in (l.split() for l in f) if w]
    except OSError: return []


def installed_verbs(name):
    return set(verb_log(name))


SETTING_OFF = ("default", "off", "disable", "disabled", "n", "no", "0", "auto")


def settings_state(rows, log):
    """-> (undo, active): the verb that puts a settings verb back to its default, and the settings verbs in effect (the last one logged per key wins)."""
    groups = {}
    for cat, verb, desc, _dl in rows:
        if cat == "settings" and "=" in verb: groups.setdefault(verb.partition("=")[0], []).append((verb, desc))
    undo, base = {}, set()
    for members in groups.values():
        back = next((v for v, d in members if "(default)" in d), None) or next((v for v, _d in members if v.partition("=")[2].lower() in SETTING_OFF), None)
        if back: base.add(back); undo.update({v: back for v, _d in members if v != back})
    active = set()
    for v in log:
        key = v.partition("=")[0]
        if "=" in v and key in groups: active = {a for a in active if a.partition("=")[0] != key}
        if v not in base: active.add(v)
    return undo, active


DLL_MODES = (("native,builtin", "Native, then built-in"), ("builtin,native", "Built-in, then native"), ("native", "Native"), ("builtin", "Built-in"), ("", "Disabled"))
DLL_SECTION = re.compile(r"\[Software\\\\Wine\\\\DllOverrides\](?: \d+)?\s*$", re.I)
DLL_NAME = re.compile(r"\*?[a-z0-9_.-]+")


def dll_name(text):
    n = text.strip().lower()
    if n.endswith(".dll"): n = n[:-4]
    return n if DLL_NAME.fullmatch(n) else None


def dll_reg_path(name):
    return f"{private_home(name)}/.wine/user.reg"


def dll_overrides(name):
    found, inside = {}, False
    try:
        with open(dll_reg_path(name), errors="replace") as f: lines = f.read().splitlines()
    except OSError: return found
    for line in lines:
        if line.startswith("["): inside = bool(DLL_SECTION.match(line))
        elif inside:
            m = REG_STRING.match(line)
            if m: found[reg_unescape(m[1])] = reg_unescape(m[2])
    return dict(sorted(found.items()))


def dll_overrides_edit(name, changes):
    # changes maps dll to a mode, or to None to delete it; Wine rewrites user.reg when its last program exits, so the prefix must be stopped
    path, esc = dll_reg_path(name), lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
    with open(path, "rb") as f: lines = f.read().decode("utf-8", "surrogateescape").split("\n")
    want = {k.lower(): v for k, v in changes.items()}
    out, inside, end, seen = [], False, None, set()
    for line in lines:
        if line.startswith("["):
            inside = bool(DLL_SECTION.match(line))
            if inside: end = len(out) + 1
        elif inside and line.strip():
            m = REG_STRING.match(line); key = m and reg_unescape(m[1]).lower()
            if key in want:
                seen.add(key)
                if want[key] is None: continue
                line = f'"{m[1]}"="{esc(want[key])}"'
            end = len(out) + 1
        out.append(line)
    new = [f'"{esc(k)}"="{esc(v)}"' for k, v in want.items() if v is not None and k not in seen]
    if new and end is not None: out[end:end] = new
    elif new:
        while out and not out[-1].strip(): out.pop()
        out += ["", f"[Software\\\\Wine\\\\DllOverrides] {int(time.time())}", *new, "", ""]
    tmp = f"{path}.winecask-tmp"
    with open(tmp, "wb") as f: f.write("\n".join(out).encode("utf-8", "surrogateescape"))
    os.chmod(tmp, os.stat(path).st_mode & 0o777); os.replace(tmp, path)


def gui_argv(*args):
    return [sys.executable, os.path.realpath(__file__), *args]


def gui_load():
    """-> (Adw, Window class). Dies with a hint when GTK 4 / libadwaita 1.5 are missing."""
    try:
        import gi
        gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
        from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango
    except (ImportError, ValueError) as e:
        die(f"the GUI needs PyGObject, GTK 4 and libadwaita ({e}); Fedora: sudo dnf install python3-gobject gtk4 libadwaita")
    if not hasattr(Adw, "AlertDialog"): die("the GUI needs libadwaita 1.5 or newer")

    class Window(Adw.ApplicationWindow):
        def __init__(self, app):
            super().__init__(application=app, title="winecask", default_width=980, default_height=720)
            self.cur, self.loading, self.busy, self.rows = None, False, 0, {}
            self.runs, self.run_rows, self.prefix_rows = [], {}, {}
            self.last_run = {"dir": False, "net": False, "env": ""}
            self.toasts = Adw.ToastOverlay()
            self.plist = Gtk.ListBox(css_classes=["navigation-sidebar"]); self.plist.connect("row-selected", self.on_select)
            add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New prefix"); add.connect("clicked", self.on_new)
            self.spinner = Gtk.Spinner()
            menu = Gio.Menu(); menu.append("Check this computer", "win.doctor"); menu.append("About winecask", "win.about")
            bar = Adw.HeaderBar(); bar.pack_start(add); bar.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu")); bar.pack_end(self.spinner)
            doctor = Gio.SimpleAction.new("doctor", None); doctor.connect("activate", lambda *_: self.job("doctor")); self.add_action(doctor)
            about = Gio.SimpleAction.new("about", None); about.connect("activate", lambda *_: self.about_dialog().present(self)); self.add_action(about)
            side = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=self.plist, vexpand=True)); side.add_top_bar(bar)
            self.log_view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False, top_margin=6, left_margin=8)
            copy = Gtk.Button(label="Copy", css_classes=["flat"], tooltip_text="Copy the output"); copy.connect("clicked", self.on_copy)
            head = Gtk.Box(spacing=12); head.append(Gtk.Label(label="Output")); head.append(copy)
            self.expander = Gtk.Expander(label_widget=head, expanded=False, visible=False, child=Gtk.ScrolledWindow(child=self.log_view, min_content_height=150), margin_start=12, margin_end=12, margin_bottom=6)
            self.stack = Gtk.Stack()
            self.stack.add_named(self.build_page(), "page")
            self.stack.add_named(Adw.StatusPage(title="No prefixes yet", description="Press + to make one", icon_name="applications-games-symbolic"), "empty")
            self.switcher = Adw.ViewSwitcher(stack=self.views, policy=Adw.ViewSwitcherPolicy.WIDE)
            self.stop_label = Adw.ButtonContent(icon_name="process-stop-symbolic", label="Stop all")
            self.stop_all = Gtk.Button(child=self.stop_label, visible=False, css_classes=["destructive-action"], tooltip_text="Stop every running program")
            self.stop_all.connect("clicked", lambda _b: self.stop_all_dialog())
            top = Adw.HeaderBar(title_widget=self.switcher); top.pack_end(self.stop_all)
            body = Adw.ToolbarView(content=self.stack); body.add_top_bar(top); body.add_bottom_bar(self.expander)
            self.content_page = Adw.NavigationPage.new(body, "winecask")
            split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage.new(side, "Prefixes"), content=self.content_page)
            self.toasts.set_child(split); self.set_content(self.toasts)
            drop = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY); drop.connect("drop", self.on_drop); self.add_controller(drop)
            self.refresh(); self.poll()
            GLib.timeout_add_seconds(2, self.poll)

        # ---- page
        def action_row(self, group, title, subtitle, label, fn):
            row = Adw.ActionRow(title=title, subtitle=subtitle); b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b: fn()); row.add_suffix(b); row.button = b; (group.add_row if isinstance(group, Adw.ExpanderRow) else group.add)(row); return row

        def collapsed(self, page, title, subtitle):
            r = Adw.ExpanderRow(title=title, subtitle=subtitle); self.group(page, "").add(r); return r

        def group(self, page, title, description=None):
            g = Adw.PreferencesGroup(title=title, description=description or ""); page.add(g); return g

        def switch_rows(self, g, keys):
            for key, title, sub in (x for x in GUI_SWITCHES + GUI_RUN_SWITCHES if x[0] in keys):
                r = Adw.SwitchRow(title=title, subtitle=sub); r.connect("notify::active", self.on_switch, key); g.add(r); self.rows[key] = r

        def build_page(self):
            self.views = Adw.ViewStack()
            progs, comps, sets, box = (Adw.PreferencesPage() for _ in range(4))
            for pg, name, title, icon in ((progs, "programs", "Programs", "applications-games-symbolic"), (comps, "components", "Components", "system-software-install-symbolic"),
                                          (sets, "settings", "Settings", "emblem-system-symbolic"), (box, "sandbox", "Sandbox", "security-high-symbolic")):
                self.views.add_titled_with_icon(pg, name, title, icon)

            self.run_group = self.group(progs, "Running", "Programs running in this prefix now"); self.run_group.set_visible(False)
            g = self.group(progs, "Run")
            self.action_row(g, "Run a program", "Controllers on; options in the next step. You can also drop a file on this window", "Choose…", lambda: self.pick("Run a program", self.run_dialog))
            self.action_row(g, "Install a program", "Offline, and only that file is visible", "Choose…", lambda: self.pick("Choose a setup file", lambda p: self.job("install", self.cur, p)))
            self.action_row(g, "Uninstall a program", "Programs installed in this prefix, with their own uninstallers; offline", "Choose…", self.uninstall_dialog)
            self.prog_group = self.group(progs, "Saved programs", "Run by name with: winecask launch NAME PROGRAM")
            self.prog_rows = []
            self.prog_add = Adw.ActionRow(title="Save a program", subtitle="Pick an .exe; arguments and variables per program: winecask program"); b = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b: self.pick("Choose a program", self.on_prog_add)); self.prog_add.add_suffix(b); self.prog_group.add(self.prog_add)
            self.prog_inst = Adw.ActionRow(title="Save an installed program", subtitle="Programs installed in this prefix"); b = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b: self.import_dialog()); self.prog_inst.add_suffix(b); self.prog_group.add(self.prog_inst)
            g = self.group(progs, "Files")
            self.info = Adw.ActionRow(title="Prefix folder", subtitle_selectable=True); g.add(self.info)
            b = Gtk.Button(label="Open", valign=Gtk.Align.CENTER, tooltip_text="Open the prefix folder in your file manager")
            b.connect("clicked", lambda _b: self.open_prefix()); self.info.add_suffix(b)
            self.action_row(g, "Browse files", "Open this prefix's C: drive in your file manager", "Open", self.open_files)
            self.action_row(g, "Files saved by programs", "Files programs saved while running in their own folder. Review them, then apply or discard them", "Review…", self.overlay_dialog)
            tools = self.collapsed(progs, "Wine tools", "Wine's own programs, run inside this prefix")
            for cmd, title in GUI_TOOLS: self.action_row(tools, title, cmd, "Open", lambda c=cmd: self.job("run", self.cur, *c.split()))

            g = self.group(comps, "Dependencies", "Installed into this prefix; downloads use the network")
            self.dep_rows = {}
            for title, sub, verb, opt in GUI_DEPS:
                r = self.action_row(g, title, sub, "Install", lambda v=verb, o=opt: self.install_dep(v, o))
                tick = Gtk.Image(icon_name="object-select-symbolic", visible=False, tooltip_text="Installed in this prefix"); r.add_prefix(tick); self.dep_rows[verb] = (r.button, tick)
            g = self.collapsed(comps, "Fonts", "Fixes missing letters and symbols")
            self.action_row(g, "Fonts from this computer", f"Copies {', '.join(FONT_FAMILIES)}", "Copy", lambda: self.job("fonts", self.cur, *FONT_FAMILIES))
            self.action_row(g, "Font files", "Add your own .ttf, .otf or .ttc files", "Choose…", self.pick_fonts)
            g = self.dll_group = self.collapsed(comps, "DLL overrides", "The list winecfg calls Libraries; tick several to remove them at once")
            self.dll_rows, self.dll_checks, self.dll_picks = [], {}, {}
            self.dll_all = Gtk.Button(label="Select all", valign=Gtk.Align.CENTER, css_classes=["flat"]); self.dll_all.connect("clicked", self.on_dll_all)
            self.dll_remove = Gtk.Button(label="Remove", valign=Gtk.Align.CENTER, css_classes=["destructive-action"]); self.dll_remove.connect("clicked", self.on_dll_remove)
            self.dll_bar = Adw.ActionRow(title="Remove several at once"); self.dll_bar.add_suffix(self.dll_all); self.dll_bar.add_suffix(self.dll_remove)
            self.dll_mode = Adw.ComboRow(title="Load order for a new one", model=Gtk.StringList.new([t for _v, t in DLL_MODES]))
            self.dll_add = Adw.EntryRow(title="Add a DLL, e.g. d3d11", show_apply_button=True); self.dll_add.connect("apply", self.on_dll_add)
            for r in (self.dll_bar, self.dll_mode, self.dll_add): g.add_row(r)
            g.connect("notify::expanded", lambda r, _p: r.get_expanded() and self.fill_dlls())
            g = self.collapsed(comps, "Winetricks", "Anything else winetricks offers; uses the network")
            self.tricks_group, self.tricks_rows, self.setting_rows = g, None, []
            g.connect("notify::expanded", lambda r, _p: r.get_expanded() and self.tricks_ready())
            self.tricks = Adw.EntryRow(title="Verbs, e.g. vcrun2022 corefonts", show_apply_button=True)
            self.tricks.connect("apply", self.on_tricks); g.add_row(self.tricks)
            self.action_row(g, "Browse all verbs", "Search winetricks's list and install one", "Browse…", self.browse_tricks)
            self.action_row(g, "Winetricks window", "Pick runtimes and fonts from a list", "Open", lambda: self.job("tricks", self.cur, then=self.mark_deps))

            g = self.group(sets, "Prefix")
            self.action_row(g, "Rename", "Gives this prefix a new name; its menu entries follow. Stop its programs first", "Rename…", self.rename_dialog)
            self.menu = Adw.SwitchRow(title="Open .exe and .msi files with this prefix", subtitle="Adds an entry for your file manager's Open With")
            self.menu.connect("notify::active", self.on_menu); g.add(self.menu)

            build = self.group(sets, "Wine build", "Builds you add live under ~/.local/share/winecask/runners")
            self.runner_values = [""]
            self.runner_row = Adw.ComboRow(title="Wine to use", use_subtitle=True, model=Gtk.StringList.new(["System Wine"]))
            self.runner_row.set_list_factory(self.full_name_factory(self.runner_row))
            self.runner_row.connect("notify::selected", self.on_runner); build.add(self.runner_row)
            self.runner_info = Adw.ActionRow(title="Wine binary"); build.add(self.runner_info)
            more = Adw.ExpanderRow(title="Manage builds", subtitle="Add one from a file, download one, or remove one"); build.add(more)
            self.action_row(more, "Add a build from a file", "A Wine build archive (.tar.xz, .tar.gz, .tar.bz2) you downloaded; it appears in the list above", "Choose…", self.pick_runner)
            self.action_row(more, "Download a build", "Pick one from a list (Kron4ek, GE-Proton) or paste a link; uses the network", "Download…", self.download_runner)
            self.action_row(more, "Remove a build", "Delete a build you added or downloaded; refused while a prefix uses it", "Remove…", self.remove_runner)
            wine, launch = self.group(sets, "Wine", "Used on every run (winecask run has flags for a single run)"), self.group(sets, "Start")
            self.winver = Adw.ComboRow(title="Windows version", subtitle="Applied through winecfg before the next run", model=Gtk.StringList.new(["(default)", *WINVERS]))
            self.winver.connect("notify::selected", self.on_winver); wine.add(self.winver)
            self.switch_rows(wine, ("dxvk", "vkd3d", "mangohud", "gamemode"))
            adv = Adw.ExpanderRow(title="Advanced", subtitle="Synchronization and Wine debug output"); wine.add(adv)
            self.sync = Adw.ComboRow(title="Synchronization", subtitle="esync, fsync and off also keep /dev/ntsync out of the sandbox", model=Gtk.StringList.new(list(SYNC_MODES)))
            self.sync.connect("notify::selected", self.on_sync); adv.add_row(self.sync)
            self.texts = {}
            for key, title in GUI_RUN_TEXTS:
                r = Adw.EntryRow(title=title, show_apply_button=True); r.connect("apply", self.on_text, key); (adv.add_row if key == "winedebug" else launch.add)(r); self.texts[key] = r
            self.env_group = self.collapsed(sets, "Environment variables", "NAME=value, for every run of this prefix")
            self.env_rows = []
            self.env_add = Adw.EntryRow(title="Add NAME=value", show_apply_button=True); self.env_add.connect("apply", self.on_env_add); self.env_group.add_row(self.env_add)
            g = self.group(sets, "Danger")
            self.action_row(g, "Reset", "Start over: deletes the Wine prefix, installed programs and everything saved here. Settings are kept", "Reset…", lambda: self.confirm("Reset", "reset", False))
            self.action_row(g, "Remove", "Moves this prefix and its settings to the trash", "Remove…", lambda: self.confirm("Remove", "remove", True))

            self.switch_rows(self.group(box, "Access", "What the program may use"), ("net", "gpu", "sound", "dir"))
            g = self.group(box, "Display")
            self.display = Adw.ComboRow(title="Display", subtitle="Wayland, X11 (with a scoped cookie), either, or both", model=Gtk.StringList.new(list(GUI_DISPLAYS)))
            self.display.connect("notify::selected", self.on_display); g.add(self.display)
            self.folder_group = self.group(box, "Folders", "Your own folders the program can see; the rest of your home stays hidden")
            self.folder_rows = []
            self.folder_add = Adw.ActionRow(title="Share a folder", subtitle="You choose read only or read and write"); b = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b: self.pick_folder()); self.folder_add.add_suffix(b); self.folder_group.add(self.folder_add)
            self.switch_rows(self.group(box, "Devices and compatibility", "Each one widens what the sandbox lets through"), ("hidraw", "usb", "webcam", "print", "compat32"))
            return self.views

        # ---- list and selection
        def refresh(self, select=None):
            names = gui_prefixes(); keep = select or self.cur
            while (r := self.plist.get_row_at_index(0)) is not None: self.plist.remove(r)
            self.prefix_rows = {}
            for n in names:
                self.prefix_rows[n] = Adw.ActionRow(title=n, subtitle=self.prefix_subtitle(n), name=n); self.plist.append(self.prefix_rows[n])
            self.switcher.set_visible(bool(names))
            if not names: self.cur = None; self.stack.set_visible_child_name("empty"); return
            self.stack.set_visible_child_name("page")
            i = names.index(keep) if keep in names else 0
            self.plist.select_row(self.plist.get_row_at_index(i))

        def prefix_subtitle(self, n):
            k = sum(1 for r in self.runs if r["name"] == n)
            return ("ready" if os.path.isdir(private_home(n) + "/.wine") else "prefix not made yet") + (f", {k} running" if k else "")

        def on_select(self, _lb, row):
            if row is None: return
            self.cur = row.get_name(); self.content_page.set_title(self.cur)
            cfg = load_conf(self.cur); self.loading = True
            try:
                for k, r in self.rows.items(): r.set_active(bool(cfg[k]))
                self.display.set_selected(GUI_DISPLAYS.index(cfg["display"]) if cfg["display"] in GUI_DISPLAYS else 0)
                self.sync.set_selected(SYNC_MODES.index(cfg["sync"]))
                self.winver.set_selected(WINVERS.index(cfg["winver"]) + 1 if cfg["winver"] else 0)
                for k, r in self.texts.items(): r.set_text(cfg[k])
                self.fill_runners(cfg["runner"]); self.fill_env(cfg); self.fill_dlls(); self.fill_programs(cfg); self.fill_folders(cfg); self.mark_deps(); self.fill_running()
                self.menu.set_active(os.path.exists(os.path.join(desktop_dir(), f"winecask-{self.cur}.desktop")))
                self.info.set_subtitle(f"{tilde(private_home(self.cur))}/.wine, runner {cfg['runner'] or '(PATH)'}")
            finally: self.loading = False

        # ---- settings
        def set_conf(self, key, value):
            if self.loading or not self.cur: return
            cfg = load_conf(self.cur); e = set_value(cfg, key, value)
            if e: self.toast(e)
            else: save_conf(self.cur, cfg)

        def on_switch(self, row, _p, key): self.set_conf(key, "1" if row.get_active() else "0")
        def on_display(self, row, _p): self.set_conf("display", GUI_DISPLAYS[row.get_selected()])

        def on_sync(self, row, _p): self.set_conf("sync", SYNC_MODES[row.get_selected()])
        def on_runner(self, row, _p):
            if self.loading or not self.cur: return
            i = row.get_selected(); v = self.runner_values[i] if i < len(self.runner_values) else ""
            self.set_conf("runner", v); self.runner_info.set_subtitle(runner_status(v)); self.info.set_subtitle(f"{tilde(private_home(self.cur))}/.wine, runner {v or '(PATH)'}")

        def full_name_factory(self, combo):
            f = Gtk.SignalListItemFactory()
            def setup(_f, item):
                box = Gtk.Box(spacing=12)
                box.append(Gtk.Label(xalign=0, hexpand=True, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=48))
                tick = Gtk.Image(icon_name="object-select-symbolic"); box.append(tick)
                combo.connect("notify::selected", lambda *_: tick.set_visible(item.get_position() == combo.get_selected()))
                item.set_child(box)
            def bind(_f, item):
                box = item.get_child(); box.get_first_child().set_label(item.get_item().get_string())
                box.get_last_child().set_visible(item.get_position() == combo.get_selected())
            f.connect("setup", setup); f.connect("bind", bind)
            return f

        def whole_value_factory(self, row):
            # The default value label ellipsizes next to a long subtitle; this one never does.
            f = Gtk.SignalListItemFactory()
            f.connect("setup", lambda _f, item: item.set_child(Gtk.Label()))
            f.connect("bind", lambda _f, item: item.get_child().set_label(item.get_item().get_string()))
            row.set_factory(f); row.set_list_factory(self.full_name_factory(row))

        def fill_runners(self, current):
            labels, self.runner_values, sel = runner_choices(current)
            self.runner_row.set_model(Gtk.StringList.new(labels)); self.runner_row.set_selected(sel)
            self.runner_info.set_subtitle(runner_status(current))

        def reload_runners(self):
            if not self.cur: return
            self.loading = True
            try: self.fill_runners(load_conf(self.cur)["runner"])
            finally: self.loading = False

        def pick_runner(self):
            f = Gtk.FileFilter(name="Wine builds")
            for s in ("tar.xz", "tar.gz", "tar.bz2", "tgz", "txz"): f.add_suffix(s)
            fs = Gio.ListStore.new(Gtk.FileFilter); fs.append(f)
            def done(dl, res):
                try: gf = dl.open_finish(res)
                except GLib.Error: return
                if gf.get_path(): self.job("runner", "add", gf.get_path(), then=self.reload_runners)
            Gtk.FileDialog(title="Choose a Wine build archive", filters=fs).open(self, None, done)

        def remove_runner(self):
            names = list_runners()
            if not names: self.toast("No Wine builds to remove"); return
            d = Adw.Dialog(title="Remove a Wine build", content_width=480)
            tv = Adw.ToolbarView(); tv.add_top_bar(Adw.HeaderBar())
            lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], margin_top=12, margin_bottom=12, margin_start=12, margin_end=12, valign=Gtk.Align.START)
            for n in names:
                r = Adw.ActionRow(title=n, subtitle=tilde(f"{RUNNERS}/{n}")); b = Gtk.Button(label="Remove…", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, n=n: self.remove_runner_named(n, d)); r.add_suffix(b); lst.append(r)
            sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True); sc.set_child(lst); tv.set_content(sc); d.set_child(tv); d.present(self)

        def remove_runner_named(self, name, dialog=None):
            users = runner_users(name)
            if users: self.toast(f"{name} is used by {', '.join(users)}; pick another Wine there first"); return
            d = Adw.AlertDialog(heading=f"Remove {name}?", body=f"This deletes {tilde(RUNNERS)}/{name}. It cannot be undone.")
            d.add_response("cancel", "Cancel"); d.add_response("go", "Remove"); d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
            def chosen(dl, res):
                if dl.choose_finish(res) != "go": return
                if dialog: dialog.close()
                self.job("runner", "remove", "--yes", name, then=self.reload_runners)
            d.choose(self, None, chosen)

        def build_runner_dialog(self):
            d = Adw.Dialog(title="Download a Wine build", content_width=560, content_height=640)
            tv = Adw.ToolbarView(); tv.add_top_bar(Adw.HeaderBar())
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
            box.append(Gtk.Label(label="Downloaded on this computer, outside the sandbox. The checksum is checked when the source publishes one.", wrap=True, xalign=0, css_classes=["dim-label"]))
            self.rl_search = Gtk.SearchEntry(placeholder_text="Filter, e.g. 11.16, staging or proton"); box.append(self.rl_search)
            self.rl_status = Gtk.Label(label="Loading the list…", css_classes=["dim-label"], wrap=True); box.append(self.rl_status)
            self.rl_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], visible=False)
            self.rl_list.set_filter_func(self.runner_match)
            self.rl_search.connect("search-changed", lambda _e: self.rl_list.invalidate_filter())
            sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER); sc.set_child(self.rl_list); box.append(sc)
            self.rl_more = Gtk.Button(label="Show older versions", halign=Gtk.Align.CENTER, visible=False); self.rl_more.connect("clicked", lambda _b: self.load_runner_page(self.rl_page + 1)); box.append(self.rl_more)
            other = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
            e = Adw.EntryRow(title="Or paste a link (https://…tar.xz)", show_apply_button=True); e.connect("apply", lambda r: self.runner_get(r.get_text().strip(), d)); other.append(e); box.append(other)
            tv.set_content(box); d.set_child(tv); self.rl_dialog = d; self.rl_rows = []; self.rl_items = []; self.rl_page = 1
            return d

        def runner_match(self, row):
            return self.rl_search.get_text().strip().lower() in (row.get_title() + " " + row.get_subtitle()).lower()

        def show_runner_list(self, items, problem=None):
            for r, _b, _s in self.rl_rows: self.rl_list.remove(r)
            self.rl_rows = []; have = list_runners()
            for it in items:
                spec = f"{it['source']}:{it['name']}"
                r = Adw.ActionRow(title=it["name"], subtitle=f"{it['tag']} · {it['size'] >> 20} MiB · {it['source']}", title_lines=1)
                b = Gtk.Button(label="Installed" if archive_name(it["name"]) in have else "Download", valign=Gtk.Align.CENTER, sensitive=archive_name(it["name"]) not in have)
                b.connect("clicked", lambda _b, sp=spec: self.runner_get(sp, self.rl_dialog)); r.add_suffix(b); self.rl_list.append(r); self.rl_rows.append((r, b, spec))
            self.rl_list.set_visible(bool(items)); self.rl_status.set_visible(not items)
            self.rl_status.set_label(problem or ("Nothing found for this computer" if not items else ""))

        def runner_page_done(self, page, items, problem):
            if page == 1: self.rl_items = []
            self.rl_items += items
            if items: self.rl_page = page
            if page > 1 and (problem or not items): self.toast(problem or "No older versions")
            self.rl_more.set_visible(bool(items) or (page > 1 and bool(problem))); self.rl_more.set_sensitive(True)
            self.show_runner_list(self.rl_items, None if self.rl_items else problem)

        def load_runner_page(self, page):
            d = self.rl_dialog; self.rl_more.set_sensitive(False)
            try: p = Gio.Subprocess.new(gui_argv("runner", "available", "--json", "--page", str(page)), Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
            except GLib.Error as e: self.runner_page_done(page, [], str(e)); return
            def done(pr, res):
                try: _ok, out, err = pr.communicate_utf8_finish(res); items = json.loads(out) if out.strip() else []
                except (GLib.Error, ValueError) as e: err, items = str(e), []
                last = (err.strip().splitlines() or [""])[-1]
                if self.rl_dialog is d: self.runner_page_done(page, items, last or ("Could not load the list" if not items and page == 1 else None))
            p.communicate_utf8_async(None, None, done)

        def download_runner(self):
            self.build_runner_dialog().present(self); self.load_runner_page(1)

        def runner_get(self, spec, dialog=None):
            if not spec: return
            if dialog: dialog.close()
            bar = Gtk.ProgressBar(show_text=True, text="Starting…", margin_top=6)
            d = Adw.AlertDialog(heading="Downloading Wine build", body=spec.partition(":")[2] or os.path.basename(spec)); d.set_extra_child(bar)
            d.add_response("hide", "Hide"); d.set_close_response("hide"); shown = {"on": True}; d.connect("closed", lambda _d: shown.update(on=False))
            def progress(text):
                m = re.fullmatch(r"(\d+)%", text.strip())
                if m: bar.set_fraction(int(m[1]) / 100); bar.set_text(f"{m[1]}%")
            def done():
                if shown["on"]: d.force_close()
                self.reload_runners()
            d.present(self); self.job("runner", "add", spec, then=done, on_line=progress)

        def doctor_dialog(self, rows, title="Doctor", fine="Everything looks fine"):
            lst = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
            for st, text in rows:
                head, sub, cmd = doctor_display(text)
                r = Adw.ActionRow(title=head, subtitle=sub, use_markup=False, subtitle_selectable=bool(sub))
                r.add_prefix(Gtk.Image(icon_name=DOCTOR_ICONS[st]))
                if cmd:
                    b = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"], tooltip_text="Copy the command")
                    b.connect("clicked", lambda _b, c=cmd: (self.get_clipboard().set(c), self.toast("Command copied"))); r.add_suffix(b)
                if text.startswith("Full log: "):
                    b = Gtk.Button(label="Open", valign=Gtk.Align.CENTER, css_classes=["flat"])
                    b.connect("clicked", lambda _b, t=text: self.open_path(os.path.expanduser(t[len("Full log: "):]))); r.add_suffix(b)
                lst.append(r)
            bad = sum(1 for st, _ in rows if st in ("WARN", "FAIL"))
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
            box.append(Gtk.Label(label=f"{plural(bad, 'thing')} to look at" if bad else fine, xalign=0, css_classes=["heading"]))
            box.append(Gtk.ScrolledWindow(child=lst, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
            bar = Adw.HeaderBar(); cp = Gtk.Button(label="Copy all", tooltip_text="Copy everything shown here as text")
            cp.connect("clicked", lambda _b: (self.get_clipboard().set(doctor_copy_text(rows)), self.toast("Copied"))); bar.pack_start(cp)
            tv = Adw.ToolbarView(content=box); tv.add_top_bar(bar)
            Adw.Dialog(title=title, content_width=680, content_height=560, child=tv).present(self)

        def on_winver(self, row, _p): self.set_conf("winver", "" if row.get_selected() == 0 else WINVERS[row.get_selected() - 1])
        def on_text(self, row, key): self.set_conf(key, row.get_text().strip())

        def trash(self, fn):
            b = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"]); b.connect("clicked", lambda _b: fn()); return b

        def fill_env(self, cfg):
            for r in self.env_rows + [self.env_add]: self.env_group.remove(r)
            self.env_rows = []
            for v in cfg["setenv"]:
                k, _, val = v.partition("=")
                r = Adw.EntryRow(title="NAME=value", text=v, show_apply_button=True); r.connect("apply", self.on_env_edit, k); r.add_suffix(self.trash(lambda k=k: self.on_env_del(k)))
                self.env_group.add_row(r); self.env_rows.append(r)
            self.env_group.add_row(self.env_add)

        def on_env_edit(self, row, key):
            if not self.cur: return
            cfg = load_conf(self.cur); new = row.get_text().strip()
            e = set_value(cfg, "setenv", new)
            # renamed: the old name has to go, or both would stay
            if not e and new.partition("=")[0] != key: e = set_value(cfg, "setenv", "-" + key)
            if e: self.toast(e); return
            save_conf(self.cur, cfg); self.fill_env(cfg)

        def on_env_add(self, row):
            if not self.cur: return
            cfg = load_conf(self.cur); e = set_value(cfg, "setenv", row.get_text().strip())
            if e: self.toast(e); return
            save_conf(self.cur, cfg); row.set_text(""); self.fill_env(cfg)

        def on_env_del(self, key):
            if not self.cur: return
            cfg = load_conf(self.cur); set_value(cfg, "setenv", "-" + key); save_conf(self.cur, cfg); self.fill_env(cfg)

        def fill_dlls(self):
            for r in self.dll_rows + [self.dll_bar, self.dll_mode, self.dll_add]: self.dll_group.remove(r)
            self.dll_rows, self.dll_checks, self.dll_picks = [], {}, {}
            found = dll_overrides(self.cur) if self.cur else {}
            for dll, mode in found.items():
                chk = Gtk.CheckButton(valign=Gtk.Align.CENTER); chk.connect("toggled", lambda _c: self.dll_selected())
                r = Adw.ActionRow(title=dll, use_markup=False, activatable_widget=chk)
                values = [v for v, _t in DLL_MODES]; mode = mode.replace(" ", "")
                if mode not in values: values.append(mode)
                pick = Gtk.DropDown(model=Gtk.StringList.new([dict(DLL_MODES).get(v, v) for v in values]), selected=values.index(mode), valign=Gtk.Align.CENTER)
                pick.connect("notify::selected", lambda d, _p, k=dll, vs=values: self.dll_edit(self.cur, {k: vs[d.get_selected()]}, refill=False))
                r.add_prefix(chk); r.add_suffix(pick); self.dll_group.add_row(r); self.dll_rows.append(r); self.dll_checks[dll] = chk; self.dll_picks[dll] = pick
            for r in (self.dll_bar, self.dll_mode, self.dll_add): self.dll_group.add_row(r)
            self.dll_bar.set_visible(bool(found)); self.dll_selected()

        def dll_selected(self):
            n = sum(c.get_active() for c in self.dll_checks.values())
            self.dll_bar.set_subtitle(f"{n} selected" if n else "Nothing selected")
            self.dll_remove.set_sensitive(bool(n)); self.dll_all.set_label("Select none" if n and n == len(self.dll_checks) else "Select all")

        def on_dll_all(self, _b):
            on = not all(c.get_active() for c in self.dll_checks.values())
            for c in self.dll_checks.values(): c.set_active(on)

        def dll_edit(self, name, changes, refill=True):
            if any(r["name"] == name for r in self.runs): self.toast(f"stop the programs running in {name} first"); return None
            if not os.path.exists(dll_reg_path(name)): self.toast("The prefix is not made yet; run or install something first"); return None
            old = dll_overrides(name)
            try: dll_overrides_edit(name, changes)
            except OSError as e: self.toast(str(e)); return None
            if refill and name == self.cur: self.fill_dlls()
            return old

        def on_dll_remove(self, _b):
            gone = [d for d, c in self.dll_checks.items() if c.get_active()]
            old = self.cur and gone and self.dll_edit(self.cur, dict.fromkeys(gone))
            if old is None or not gone: return
            n, back = self.cur, {d: old[d] for d in gone if d in old}
            self.toast(f"Removed {plural(len(back), 'DLL override')}", "Undo", lambda: self.dll_edit(n, back))

        def on_dll_add(self, row):
            dll = dll_name(row.get_text())
            if not dll: self.toast("use a DLL name such as d3d11"); return
            if self.cur and self.dll_edit(self.cur, {dll: DLL_MODES[self.dll_mode.get_selected()][0]}) is not None: row.set_text("")

        def fill_programs(self, cfg):
            for r in self.prog_rows + [self.prog_add, self.prog_inst]: self.prog_group.remove(r)
            self.prog_rows = []
            for n, p in cfg["programs"].items():
                r = Adw.ActionRow(title=n, subtitle="\n".join(x for x in (f"{p['exe']} {p['args']}".strip(), program_tags(p)) if x), use_markup=False)
                run = Gtk.Button(label="Run", valign=Gtk.Align.CENTER); run.connect("clicked", lambda _b, n=n: self.job("launch", self.cur, n))
                opts = Gtk.Button(icon_name="emblem-system-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Options for this program", css_classes=["flat"]); opts.connect("clicked", lambda _b, n=n: self.program_dialog(n))
                pin = Gtk.ToggleButton(icon_name="view-app-grid-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Show in the application menu", css_classes=["flat"], active=os.path.exists(menu_path(self.cur, n)))
                pin.connect("toggled", lambda b, n=n: self.job("menu", *(() if b.get_active() else ("--remove",)), self.cur, n))
                r.add_suffix(run); r.add_suffix(pin); r.add_suffix(opts); r.add_suffix(self.trash(lambda n=n: self.on_prog_del(n)))
                self.prog_group.add(r); self.prog_rows.append(r)
            self.prog_group.add(self.prog_add); self.prog_group.add(self.prog_inst)

        def fill_folders(self, cfg):
            for r in self.folder_rows + [self.folder_add]: self.folder_group.remove(r)
            self.folder_rows = []
            for key, label in (("share_ro", "read only"), ("share", "read and write")):
                for p in cfg[key]:
                    r = Adw.ActionRow(title=os.path.basename(p) or p, subtitle=f"{tilde(p)}, {label}", use_markup=False)
                    if key == "share": r.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
                    r.add_suffix(self.trash(lambda k=key, p=p: self.on_folder_del(k, p)))
                    self.folder_group.add(r); self.folder_rows.append(r)
            self.folder_group.add(self.folder_add)

        def on_folder_add(self, path, writable):
            if not self.cur: return
            cfg = load_conf(self.cur); e = set_value(cfg, "share" if writable else "share_ro", path)
            if e: self.toast(e); return
            set_value(cfg, "share_ro" if writable else "share", "-" + path)
            save_conf(self.cur, cfg); self.fill_folders(cfg)

        def on_folder_del(self, key, path):
            if not self.cur: return
            cfg = load_conf(self.cur); set_value(cfg, key, "-" + path); save_conf(self.cur, cfg); self.fill_folders(cfg)

        def pick_folder(self):
            def done(dl, res):
                try: gf = dl.select_folder_finish(res)
                except GLib.Error: return
                if gf.get_path() and self.cur: self.folder_dialog(gf.get_path())
            Gtk.FileDialog(title="Choose a folder to share").select_folder(self, None, done)

        def folder_dialog(self, path):
            d = Adw.AlertDialog(heading=f"Share {os.path.basename(path) or path}?", body=f"{tilde(path)}\nRead and write lets the program change and delete files in it.")
            d.add_response("cancel", "Cancel"); d.add_response("rw", "Read and write"); d.add_response("ro", "Read only")
            d.set_response_appearance("rw", Adw.ResponseAppearance.DESTRUCTIVE); d.set_response_appearance("ro", Adw.ResponseAppearance.SUGGESTED)
            d.set_default_response("ro"); d.set_close_response("cancel")
            d.choose(self, None, lambda dl, res: (r := dl.choose_finish(res)) in ("ro", "rw") and self.on_folder_add(path, r == "rw"))

        def drive_c(self):
            d = f"{private_home(self.cur)}/.wine/drive_c" if self.cur else ""
            return d if os.path.isdir(d) else None

        def open_files(self):
            d = self.drive_c()
            if not d: self.toast("The prefix is not made yet; run or install something first"); return
            def done(fl, res):
                try: fl.launch_finish(res)
                except GLib.Error as e: self.toast(str(e))
            Gtk.FileLauncher.new(Gio.File.new_for_path(d)).launch(self, None, done)

        def open_prefix(self):
            d = f"{private_home(self.cur)}/.wine" if self.cur else ""
            if os.path.isdir(d): self.open_path(d)
            else: self.toast("The prefix is not made yet; run or install something first")

        def open_path(self, d):
            def done(fl, res):
                try: fl.launch_finish(res)
                except GLib.Error as e: self.toast(str(e))
            Gtk.FileLauncher.new(Gio.File.new_for_path(d)).launch(self, None, done)

        def on_drop(self, _t, f, _x, _y):
            path = f.get_path() if isinstance(f, Gio.File) else None
            if not path or not self.cur: return False
            if path.rsplit(".", 1)[-1].lower() not in GUI_EXTS: self.toast("Drop a Windows program (.exe, .msi, .bat, .cmd or .lnk)"); return False
            self.run_dialog(path); return True

        def on_prog_add(self, path): self.save_program(path, {"dir": False, "env": ""})

        def save_program(self, path, opts):
            cfg = load_conf(self.cur)
            name = program_name(os.path.splitext(os.path.basename(path))[0])
            e = set_program(cfg, name, "exe", path) or set_program(cfg, name, "dir", "1" if opts["dir"] else "0")
            for tok in opts["env"].split(): e = e or set_program(cfg, name, "env", tok)
            if e: self.toast(e); return
            save_conf(self.cur, cfg); self.fill_programs(cfg); self.toast(f"Saved as {name}")

        def set_program_field(self, name, field, value):
            cfg = load_conf(self.cur); e = set_program(cfg, name, field, value)
            if e: self.toast(e); return
            save_conf(self.cur, cfg); self.fill_programs(cfg)
            if field == "category" and os.path.exists(menu_path(self.cur, name)): self.job("menu", self.cur, name)

        def on_program_env(self, name, text):
            cfg = load_conf(self.cur); e = edit_program_env(cfg, name, text)
            if e: self.toast(e); return
            save_conf(self.cur, cfg); self.fill_programs(cfg)

        def program_dialog(self, name):
            cfg = load_conf(self.cur); p = cfg["programs"].get(name)
            if not p: return
            g = Adw.PreferencesGroup(title="Only for this program", description="Same as prefix follows the prefix's setting"); page = Adw.PreferencesPage(); page.add(g)
            args = Adw.EntryRow(title="Arguments", text=p["args"], show_apply_button=True); args.connect("apply", lambda r: self.set_program_field(name, "args", r.get_text().strip())); g.add(args)
            for key, title, sub in (x for x in GUI_RUN_SWITCHES if x[0] in PROGRAM_SWITCHES):
                row = Adw.ComboRow(title=title, subtitle=sub, model=Gtk.StringList.new([f"Same as prefix ({'on' if cfg[key] else 'off'})", "On", "Off"]), selected=("", "1", "0").index(p[key]))
                self.whole_value_factory(row)
                row.connect("notify::selected", lambda r, _p, key=key: self.set_program_field(name, key, ("", "1", "0")[r.get_selected()])); g.add(row)
            perms = Adw.ExpanderRow(title="Sandbox permissions", subtitle="Same as prefix follows the prefix's setting"); g.add(perms)
            for key, title in (("net", "Network"), ("gpu", "GPU"), ("sound", "Sound"), ("hidraw", "Raw controllers"), ("usb", "USB devices"), ("webcam", "Webcams"), ("print", "Printing")):
                row = Adw.ComboRow(title=title, subtitle=SETTINGS_HELP[key].partition(": ")[2], model=Gtk.StringList.new([f"Same as prefix ({'on' if cfg[key] else 'off'})", "On", "Off"]), selected=("", "1", "0").index(p[key]))
                self.whole_value_factory(row)
                row.connect("notify::selected", lambda r, _p, key=key: self.set_program_field(name, key, ("", "1", "0")[r.get_selected()])); perms.add_row(row)
            for key, title, vals in (("display", "Display", GUI_DISPLAYS), ("sync", "Synchronization", SYNC_MODES), ("winver", "Windows version", WINVERS)):
                row = Adw.ComboRow(title=title, model=Gtk.StringList.new([f"Same as prefix ({cfg[key] or 'default'})", *vals]), selected=vals.index(p[key]) + 1 if p[key] in vals else 0)
                row.connect("notify::selected", lambda r, _p, key=key, vals=vals: self.set_program_field(name, key, "" if r.get_selected() == 0 else vals[r.get_selected() - 1])); g.add(row)
            cats = list(PROGRAM_CATEGORIES)
            row = Adw.ComboRow(title="Menu category", subtitle="Where its application menu entry is listed", model=Gtk.StringList.new(["Wine (default)", *(PROGRAM_CATEGORIES[c] or "Other" for c in cats)]), selected=cats.index(p["category"]) + 1 if p["category"] else 0)
            self.whole_value_factory(row)
            row.connect("notify::selected", lambda r, _p: self.set_program_field(name, "category", "" if r.get_selected() == 0 else cats[r.get_selected() - 1])); g.add(row)
            for key, title in (("winedebug", "WINEDEBUG"), ("workdir", "Start in folder")):
                row = Adw.EntryRow(title=title, text=p[key], show_apply_button=True)
                row.connect("apply", lambda r, key=key: self.set_program_field(name, key, r.get_text().strip())); g.add(row)
            env = Adw.EntryRow(title="Environment (NAME=value NAME2=value)", text=" ".join(p["env"]), show_apply_button=True)
            env.connect("apply", lambda r: self.on_program_env(name, r.get_text())); g.add(env)
            tr = Adw.ActionRow(title="Troubleshoot", subtitle="Runs it once with a debug log and lists what failed; close the program to see the result")
            tb = Gtk.Button(label="Run", valign=Gtk.Align.CENTER); tb.connect("clicked", lambda b: self.run_troubleshoot(b, name)); tr.add_suffix(tb); g.add(tr)
            body = Adw.ToolbarView(content=page); body.add_top_bar(Adw.HeaderBar())
            Adw.Dialog(title=name, content_width=480, child=body).present(self)

        def run_troubleshoot(self, btn, name):
            btn.set_sensitive(False); btn.set_label("Running…")
            self.job("diagnose", "--run", self.cur, name, then=lambda: (btn.set_sensitive(True), btn.set_label("Run")))

        def on_prog_del(self, name):
            cfg = load_conf(self.cur); cfg["programs"].pop(name, None); save_conf(self.cur, cfg); drop_menu_entry(self.cur, name); self.fill_programs(cfg)

        def on_menu(self, row, _p):
            if self.loading or not self.cur: return
            self.job("desktop", *(("--default",) if row.get_active() else ("--remove",)), self.cur)

        def mark_deps(self):
            have = installed_verbs(self.cur) if self.cur else set()
            for verb, (button, tick) in self.dep_rows.items():
                tick.set_visible(verb in have); button.set_label("Reinstall" if verb in have else "Install")
            self.fill_settings()

        # ---- running programs
        def poll(self):
            self.show_runs(find_runs()); return True

        def run_sub(self, r): return f"running {fmt_age(r['age'])}, pid {r['pid']}"

        def show_runs(self, runs):
            changed = [(r["pid"], r["name"]) for r in runs] != [(r["pid"], r["name"]) for r in self.runs]
            self.runs = runs
            self.stop_all.set_visible(bool(runs)); self.stop_label.set_label(f"Stop all ({len(runs)})")
            for n, row in self.prefix_rows.items(): row.set_subtitle(self.prefix_subtitle(n))
            if changed: self.fill_running()
            for r in runs:
                if r["pid"] in self.run_rows: self.run_rows[r["pid"]].set_subtitle(self.run_sub(r))

        def fill_running(self):
            for r in self.run_rows.values(): self.run_group.remove(r)
            self.run_rows = {}
            for r in (x for x in self.runs if x["name"] == self.cur):
                row = Adw.ActionRow(title=r["label"], subtitle=self.run_sub(r), use_markup=False)
                b = Gtk.Button(label="Stop", valign=Gtk.Align.CENTER, css_classes=["destructive-action"]); b.connect("clicked", lambda _b, p=r["pid"]: self.do_stop("--pid", str(p)))
                row.add_suffix(b); self.run_group.add(row); self.run_rows[r["pid"]] = row
            self.run_group.set_visible(bool(self.run_rows))

        def do_stop(self, *args): self.job("stop", *args, then=self.poll)

        def stop_all_dialog(self):
            runs = list(self.runs)
            if not runs: return
            lines = [f"{r['label']} ({r['name']})" for r in runs[:8]] + ([f"and {len(runs) - 8} more"] if len(runs) > 8 else [])
            d = Adw.AlertDialog(heading=f"Stop {len(runs)} program{'s' if len(runs) != 1 else ''}?", body="\n".join(lines) + "\n\nThey are asked to quit, then killed. Unsaved work is lost.")
            d.add_response("cancel", "Cancel"); d.add_response("stop", "Stop all"); d.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE); d.set_close_response("cancel")
            d.choose(self, None, lambda dl, res: dl.choose_finish(res) == "stop" and self.do_stop("--all"))

        def load_tricks(self, name, then, quiet=False):
            if self.tricks_rows: then(); return
            try: p = Gio.Subprocess.new(gui_argv("tricks", name, "list-all"), Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
            except GLib.Error as e: self.toast(str(e)); return
            def done(pr, res):
                try: _ok, out, _err = pr.communicate_utf8_finish(res)
                except GLib.Error as e: self.toast(str(e)); return
                self.tricks_rows = parse_tricks((out or "").splitlines())
                if self.tricks_rows: then()
                elif not quiet: self.toast("winetricks gave no list, see winecask doctor")
            if not quiet: self.toast("Loading the winetricks list…")
            p.communicate_utf8_async(None, None, done)

        def browse_tricks(self):
            if not self.cur: return
            name = self.cur
            self.load_tricks(name, lambda: self.tricks_dialog(name, self.tricks_rows))

        def tricks_ready(self):
            if self.cur and self.tricks_rows is None: self.tricks_rows = []; self.load_tricks(self.cur, self.fill_settings, quiet=True)
            else: self.fill_settings()

        def fill_settings(self):
            for r in self.setting_rows: self.tricks_group.remove(r)
            self.setting_rows = []
            if not self.cur or not self.tricks_rows: return
            n = self.cur; undo, active = settings_state(self.tricks_rows, verb_log(n))
            for cat, verb, desc, _dl in self.tricks_rows:
                if cat != "settings" or verb not in active: continue
                r = Adw.ActionRow(title=verb, subtitle=desc if verb in undo else f"{desc} (winetricks has no undo for this)", use_markup=False)
                r.add_prefix(Gtk.Image(icon_name="object-select-symbolic", tooltip_text="Applied in this prefix"))
                if verb in undo:
                    b = Gtk.Button(label="Disable", valign=Gtk.Align.CENTER, tooltip_text=f"Runs {undo[verb]}")
                    b.connect("clicked", lambda _b, v=undo[verb]: self.job("tricks", n, v, then=self.mark_deps)); r.add_suffix(b)
                self.tricks_group.add_row(r); self.setting_rows.append(r)

        def tricks_dialog(self, name, rows):
            log = verb_log(name); have = set(log); undo, active = settings_state(rows, log); data = {}; cats = list(dict.fromkeys(c for c, *_ in rows))
            find = Gtk.SearchEntry(placeholder_text="Search", hexpand=True)
            pick = Gtk.DropDown(model=Gtk.StringList.new(["All", *(c.capitalize() for c in cats)]))
            lst = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
            d = Adw.Dialog(title="Winetricks", content_width=680, content_height=640)
            for cat, verb, desc, dl in rows:
                r = Adw.ActionRow(title=verb, subtitle=desc if dl or cat == "settings" else f"{desc} (you provide the installer)", use_markup=False)
                on = verb in (active if cat == "settings" else have); back = undo.get(verb) if on else None
                if on: r.add_prefix(Gtk.Image(icon_name="object-select-symbolic", tooltip_text="Applied in this prefix" if cat == "settings" else "Installed in this prefix"))
                b = Gtk.Button(label="Disable" if back else "Apply" if cat == "settings" else "Reinstall" if on else "Install", valign=Gtk.Align.CENTER, tooltip_text=f"Runs {back}" if back else None)
                b.connect("clicked", lambda _b, v=back or verb: (d.close(), self.job("tricks", name, v, then=self.mark_deps)))
                r.add_suffix(b); lst.append(r); data[r] = (cat, f"{verb} {desc}".lower())
            def shown(r):
                cat, text = data[r]; i = pick.get_selected()
                return (i == 0 or cats[i - 1] == cat) and find.get_text().strip().lower() in text
            lst.set_filter_func(shown)
            for w, sig in ((find, "search-changed"), (pick, "notify::selected")): w.connect(sig, lambda *_: lst.invalidate_filter())
            top = Gtk.Box(spacing=8); top.append(find); top.append(pick)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
            box.append(top); box.append(Gtk.ScrolledWindow(child=lst, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
            tv = Adw.ToolbarView(content=box); tv.add_top_bar(Adw.HeaderBar()); d.set_child(tv); d.present(self)

        def on_tricks(self, row):
            verbs = row.get_text().split()
            if verbs and self.cur: self.job("tricks", self.cur, *verbs, then=self.mark_deps)

        def install_dep(self, verb, option):
            if not self.cur: return
            n = self.cur
            def enable():
                cfg = load_conf(n); set_value(cfg, option, "1"); save_conf(n, cfg)
                if self.cur == n:
                    self.loading = True
                    try: self.rows[option].set_active(True)
                    finally: self.loading = False
            self.job("tricks", n, verb, ok=enable if option else None, then=self.mark_deps)

        def pick_fonts(self):
            f = Gtk.FileFilter(name="Fonts")
            for s in ("ttf", "otf", "ttc"): f.add_suffix(s)
            fs = Gio.ListStore.new(Gtk.FileFilter); fs.append(f)
            def done(dl, res):
                try: files = dl.open_multiple_finish(res)
                except GLib.Error: return
                paths = [files.get_item(i).get_path() for i in range(files.get_n_items())]
                if paths and self.cur: self.job("fonts", self.cur, *paths)
            Gtk.FileDialog(title="Choose font files", filters=fs).open_multiple(self, None, done)

        def about_dialog(self):
            return Adw.AboutDialog(application_name="winecask", version=VERSION, license_type=Gtk.License.GPL_3_0, developer_name="outusuke",
                                   website=GUI_URL, issue_url=f"{GUI_URL}/issues", comments="Run Windows programs with Wine in a bubblewrap sandbox: one private home and Wine prefix per program")

        def on_copy(self, _b):
            b = self.log_view.get_buffer(); self.get_clipboard().set(b.get_text(b.get_start_iter(), b.get_end_iter(), False)); self.toast("Output copied")

        def run_flags(self, opts):
            """-> (flags for winecask run, error text or None) from the run dialog's choices."""
            flags = (["--dir"] if opts["dir"] else []) + (["--net"] if opts["net"] else [])
            for tok in opts["env"].split():
                e = set_value(default_conf(), "setenv", tok)
                if e: return [], e
                flags += ["--env", tok]
            return flags, None

        def run_dialog(self, path):
            if not self.cur: return
            d = Adw.AlertDialog(heading=f"Run {os.path.basename(path)}", body="Options for this run only")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            dirs = Gtk.CheckButton(label=dir_choice_text(bwrap_features()[3]), active=self.last_run["dir"])
            net = Gtk.CheckButton(label="Allow network", active=self.last_run["net"])
            env = Gtk.Entry(placeholder_text="NAME=value NAME2=value (optional)", text=self.last_run["env"], activates_default=True)
            for w in (dirs, net, env): box.append(w)
            d.set_extra_child(box)
            d.add_response("cancel", "Cancel"); d.add_response("save", "Save as program"); d.add_response("run", "Run")
            d.set_response_appearance("run", Adw.ResponseAppearance.SUGGESTED); d.set_default_response("run")
            def done(dl, res):
                r = dl.choose_finish(res)
                if r not in ("run", "save"): return
                self.last_run = {"dir": dirs.get_active(), "net": net.get_active(), "env": env.get_text().strip()}
                flags, e = self.run_flags(self.last_run)
                if e: self.toast(e); return
                if r == "run": self.job("run", *flags, self.cur, path)
                else: self.save_program(path, self.last_run)
            d.choose(self, None, done)

        # ---- dialogs
        def on_new(self, _b):
            e = Gtk.Entry(placeholder_text="name, e.g. witcher", activates_default=True)
            d = Adw.AlertDialog(heading="New prefix", body="A private home and a Wine prefix. Letters, digits, - and _ .", extra_child=e)
            d.add_response("cancel", "Cancel"); d.add_response("create", "Create")
            d.set_response_appearance("create", Adw.ResponseAppearance.SUGGESTED); d.set_default_response("create")
            d.choose(self, None, lambda dl, res: dl.choose_finish(res) == "create" and self.make_prefix(e.get_text().strip()))

        def make_prefix(self, name):
            if not name_ok(name): self.toast("use letters, digits, - and _ only"); return False
            if os.path.exists(conf_path(name)): self.toast(f"'{name}' exists"); return False
            self.job("create", name, then=lambda: self.refresh(name)); self.refresh(name); return True

        def rename_dialog(self):
            if not self.cur: return
            n = self.cur
            e = Gtk.Entry(text=n, activates_default=True)
            d = Adw.AlertDialog(heading=f"Rename {n}", body="Letters, digits, - and _ .", extra_child=e)
            d.add_response("cancel", "Cancel"); d.add_response("go", "Rename")
            d.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED); d.set_default_response("go")
            d.choose(self, None, lambda dl, res: dl.choose_finish(res) == "go" and self.rename_prefix(n, e.get_text().strip()))

        def rename_prefix(self, name, new):
            if new == name: return False
            if not name_ok(new): self.toast("use letters, digits, - and _ only"); return False
            if os.path.exists(conf_path(new)) or os.path.lexists(prefix_root(new)): self.toast(f"'{new}' exists"); return False
            if any(r["name"] == name for r in self.runs): self.toast(f"stop the programs running in {name} first"); return False
            self.job("rename", name, new, ok=lambda: self.refresh(new)); return True

        def confirm(self, label, cmd, forget, verb=None, text=None):
            if not self.cur: return
            n = self.cur
            d = Adw.AlertDialog(heading=f"{label} {n}?", body=f"{text} {n}. It cannot be undone." if text else f"This moves {tilde(prefix_root(n))} and its settings to the trash; restore them from there if you change your mind." if forget else f"This deletes {tilde(prefix_root(n) if forget else private_home(n))}" + ("" if forget else " and the saved changes in program folders") + ". It cannot be undone.")
            d.add_response("cancel", "Cancel"); d.add_response("go", label); d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
            d.choose(self, None, lambda dl, res: dl.choose_finish(res) == "go" and self.job(cmd, "--yes", n, *([verb] if verb else []), then=self.refresh))

        def overlay_dialog(self):
            if not self.cur: return
            n = self.cur; found = [x for x in overlay_folders(n) if x["files"] or x["gone"]]
            if not found:
                u = undo_info(n)
                if not u: self.toast("No files saved by programs yet"); return
                d = Adw.AlertDialog(heading="Undo the last apply?", body=undo_text(u)); d.add_response("close", "Close"); d.add_response("undo", "Undo apply")
                d.set_default_response("close"); d.set_close_response("close")
                d.choose(self, None, lambda dl, res: dl.choose_finish(res) == "undo" and self.job("dir", "--yes", n, "undo", then=self.refresh)); return
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12); lst = prev = None; rows = saved_files_rows(found)
            paths = saved_file_paths(found)
            for i, (title, sub, kind, folder) in enumerate(rows):
                if lst is None or (len(found) > 1 and folder and folder != prev):
                    if len(found) > 1: box.append(Gtk.Label(label=folder, xalign=0, wrap=True, css_classes=["heading"]))
                    lst = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE); box.append(lst); prev = folder
                r = Adw.ActionRow(title=title, subtitle=sub, use_markup=False)
                if kind: r.add_prefix(Gtk.Image(icon_name=SAVED_KINDS[kind][1]))
                if kind in ("new", "replaces"):
                    b = Gtk.Button(icon_name="document-open-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Open this folder" if title.endswith("/") else "Open this file", css_classes=["flat"])
                    b.connect("clicked", lambda _b, p=paths[i]: self.open_path(p)); r.add_suffix(b)
                lst.append(r)
            d = Adw.AlertDialog(heading=f"Files saved by programs in {n}", body=saved_files_body(found))
            d.set_extra_child(Gtk.ScrolledWindow(child=box, propagate_natural_height=True, max_content_height=280, hscrollbar_policy=Gtk.PolicyType.NEVER))
            d.add_response("close", "Close"); d.add_response("show", "Show files"); d.add_response("clear", "Discard changes"); d.add_response("recover", "Apply changes")
            d.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE); d.set_response_appearance("recover", Adw.ResponseAppearance.SUGGESTED)
            d.set_default_response("close"); d.set_close_response("close")
            folder = found[0]["folder"] if len(found) == 1 else None
            def report(lines):
                undo = ("Undo", lambda: self.job("dir", "--yes", n, "undo", then=self.refresh)) if "recovered" in "".join(lines) else ()
                self.toast(dir_result_text(lines, folder), *undo, extra=("Open folder", lambda: self.open_path(folder)) if folder and undo else None)
            def done(dl, res):
                r = dl.choose_finish(res)
                if r == "show": self.open_path(f"{found[0]['dir']}/upper" if len(found) == 1 else saved_overview(n, found))
                if r in ("clear", "recover"): self.job("dir", "--yes", n, r, then=self.refresh, report=report)
            d.choose(self, None, done)

        def uninstall_dialog(self):
            if not self.cur: return
            n = self.cur; progs = installed_programs(n)
            if not progs: self.toast("No installed programs found in this prefix"); return
            lst = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.SINGLE)
            for key, title in progs: lst.append(Adw.ActionRow(title=title, subtitle=key, use_markup=False))
            lst.select_row(lst.get_row_at_index(0))
            d = Adw.AlertDialog(heading=f"Uninstall a program from {n}", body="The program's own uninstaller runs inside the sandbox, offline.")
            d.set_extra_child(Gtk.ScrolledWindow(child=lst, propagate_natural_height=True, max_content_height=280, hscrollbar_policy=Gtk.PolicyType.NEVER))
            d.add_response("close", "Close"); d.add_response("go", "Uninstall"); d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
            d.set_default_response("close"); d.set_close_response("close")
            def done(dl, res):
                row = lst.get_selected_row()
                if dl.choose_finish(res) == "go" and row: self.job("uninstall", n, progs[row.get_index()][0], then=self.refresh)
            d.choose(self, None, done)

        def import_dialog(self):
            if not self.cur: return
            n = self.cur; progs = installed_programs(n)
            if not progs: self.toast("No installed programs found in this prefix"); return
            lst = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.SINGLE)
            for key, title in progs: lst.append(Adw.ActionRow(title=title, subtitle=key, use_markup=False))
            lst.select_row(lst.get_row_at_index(0))
            d = Adw.AlertDialog(heading=f"Save an installed program from {n}", body="It is added to Saved programs, where it can be shown in the application menu.")
            d.set_extra_child(Gtk.ScrolledWindow(child=lst, propagate_natural_height=True, max_content_height=280, hscrollbar_policy=Gtk.PolicyType.NEVER))
            d.add_response("close", "Close"); d.add_response("go", "Save"); d.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)
            d.set_default_response("go"); d.set_close_response("close")
            def done(dl, res):
                row = lst.get_selected_row()
                if dl.choose_finish(res) == "go" and row: self.job("program", n, "import", progs[row.get_index()][0], then=lambda: self.fill_programs(load_conf(n)))
            d.choose(self, None, done)

        def show_review(self, name):
            row = self.prefix_rows.get(name)
            if not row: self.toast(f"No prefix named {name}"); return
            self.plist.select_row(row); self.overlay_dialog()

        def pick(self, title, cb):
            f = Gtk.FileFilter(name="Windows programs")
            for s in GUI_EXTS: f.add_suffix(s)
            a = Gtk.FileFilter(name="All files"); a.add_pattern("*")
            fs = Gio.ListStore.new(Gtk.FileFilter); fs.append(f); fs.append(a)
            d = Gtk.FileDialog(title=title, filters=fs)
            def done(dl, res):
                try: gf = dl.open_finish(res)
                except GLib.Error: return
                if gf.get_path() and self.cur: cb(gf.get_path())
            d.open(self, None, done)

        # ---- jobs: run winecask itself, stream its output into the log
        def toast(self, text, button=None, then=None, extra=None):
            t = Adw.Toast(title=text)
            if extra:
                box = Gtk.Box(spacing=12); box.append(Gtk.Label(label=text, wrap=True, xalign=0, hexpand=True)); b = Gtk.Button(label=extra[0], css_classes=["flat"])
                b.connect("clicked", lambda _b: (extra[1](), t.dismiss())); box.append(b); t.set_custom_title(box)
            if button: t.set_button_label(button); t.set_timeout(10); t.connect("button-clicked", lambda _t: then())
            self.toasts.add_toast(t)

        def log(self, text):
            self.expander.set_visible(True); buf = self.log_view.get_buffer(); buf.insert(buf.get_end_iter(), text)
            if buf.get_line_count() > LOG_MAX_LINES + 500: buf.delete(buf.get_start_iter(), buf.get_iter_at_line(buf.get_line_count() - LOG_MAX_LINES))
            self.log_view.scroll_to_iter(buf.get_end_iter(), 0, False, 0, 0)

        def job(self, *args, then=None, ok=None, report=None, on_line=None):
            self.log(f"$ winecask {' '.join(args)}\n")
            try: p = Gio.Subprocess.new(gui_argv(*args), Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
            except GLib.Error as e: self.toast(str(e)); then and then(); return
            self.busy += 1; self.spinner.start()
            n0 = self.cur; before = overlay_summary(n0) if n0 and args[0] in ("run", "launch") else None
            out = Gio.DataInputStream.new(p.get_stdout_pipe()); seen = []; live = {"on": before is not None, "told": False}
            def saved_toast():
                self.toast("The program saved files in its folder; they are kept in the prefix", "Review…", self.overlay_dialog)
            def tick():
                if live["on"] and not live["told"] and n0 == self.cur:
                    after = overlay_summary(n0)
                    if after != before: live["told"] = True; saved_toast()
                return live["on"]
            if before is not None: GLib.timeout_add_seconds(LIVE_POLL, tick)
            def end(pr, res):
                pr.wait_finish(res); self.busy -= 1; live["on"] = False
                if not self.busy: self.spinner.stop()
                rc = pr.get_exit_status()
                if rc and args[0] == "run" and "--dir" not in args: self.log("hint: if the program can't find its own files, run it again with 'Start in the program's folder'\n")
                for h in gui_hints("\n".join(seen)) if args[0] in ("run", "launch", "install") else []: self.log(f"hint: {h}\n")
                again = with_wine_errors(args) if rc else None
                trouble = args[:2] == ("diagnose", "--run")
                retry = args[0] in ("run", "launch") and any(a.startswith("--debug") for a in args)
                rows = doctor_rows(seen) if args[0] == "doctor" else diagnose_rows(seen) if trouble else diagnose_rows(diagnose_report("\n".join(seen), package_manager())) if retry else []
                if rows or trouble and rc == 0: self.doctor_dialog(rows, "Troubleshoot", "No problems recognised") if trouble or retry else self.doctor_dialog(rows)
                elif again: self.toast(f"{args[0]} failed (status {rc}), see Output", "Troubleshoot", lambda: self.job(*again))
                elif args[0] == "dir" and rc == 0: (report or (lambda lines: self.toast(dir_result_text(lines))))(seen)
                else: self.toast({("runner", "add"): "Wine build added", ("runner", "remove"): "Wine build removed"}.get(args[:2], f"{args[0]} finished") if rc == 0 else f"{args[0]} failed (status {rc}), see Output")
                if (rc or trouble or any(a.startswith("--debug") for a in args)) and not rows: self.expander.set_expanded(True)
                after = overlay_summary(n0) if before is not None else None
                if after and after != before and n0 == self.cur and not live["told"]: saved_toast()
                if ok and rc == 0: ok()
                if then: then()
                self.poll()
            def line(stream, res):
                try: text, _n = stream.read_line_finish_utf8(res)
                except GLib.Error: text = None
                if text is None: p.wait_async(None, end); return
                self.log(text + "\n")
                seen.append(text)
                if len(seen) > 20000: del seen[:5000]   # keep the tail: a crash lands at the end of a long debug log
                if on_line: on_line(text)
                stream.read_line_async(GLib.PRIORITY_DEFAULT, None, line)
            out.read_line_async(GLib.PRIORITY_DEFAULT, None, line)

    return Adw, Window


def cmd_gui(a):
    if a[:1] == ["--review"] and len(a) == 2: check_name(a[1])
    elif a: die("usage: winecask gui [--review NAME]   (a window to make prefixes, run and install programs, and change sandbox settings; --review opens the files a prefix's programs saved)")
    Adw, Window = gui_load()
    from gi.repository import Gio
    os.environ["WINECASK_GUI"] = "1"
    def command_line(ap, cl):
        args = cl.get_arguments()[1:]
        w = ap.props.active_window or Window(ap); w.present()
        if args[:1] == ["--review"] and len(args) == 2: w.show_review(args[1])
        return 0
    app = Adw.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
    app.connect("command-line", command_line)
    sys.exit(app.run([sys.argv[0]] + a))
