#| 87_gui: GTK4 / libadwaita window over the same commands. gi is imported only when 'winecask gui' runs; slow jobs run as winecask child processes.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

GUI_TOOLS = (("winecfg", "Wine settings"), ("explorer", "File explorer"), ("regedit", "Registry editor"), ("taskmgr", "Task manager"), ("notepad", "Notepad"))
GUI_SWITCHES = (("net", "Network while playing", "Off keeps the program offline; installers never get it"),
                ("gpu", "GPU", "Direct rendering (OpenGL, Vulkan)"), ("sound", "Sound", "PipeWire / PulseAudio"),
                ("hidraw", "Raw HID devices", "Some controllers need it (/dev/hidraw*)"), ("usb", "USB devices", "Wider than hidraw: only if a device needs it"),
                ("compat32", "32-bit programs", "Allow i386 code on 64-bit Wine"))
GUI_DISPLAYS = ("auto", "wayland", "x11", "both")


def gui_prefixes():
    try: return sorted(f[:-5] for f in os.listdir(CONF) if f.endswith(".conf"))
    except OSError: return []


def gui_argv(*args):
    return [sys.executable, os.path.realpath(__file__), *args]


def gui_load():
    """-> (Adw, Window class). Dies with a hint when GTK 4 / libadwaita 1.5 are missing."""
    try:
        import gi
        gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
        from gi.repository import Adw, Gio, GLib, Gtk
    except (ImportError, ValueError) as e:
        die(f"the GUI needs PyGObject, GTK 4 and libadwaita ({e}); Fedora: sudo dnf install python3-gobject gtk4 libadwaita")
    if not hasattr(Adw, "AlertDialog"): die("the GUI needs libadwaita 1.5 or newer")

    class Window(Adw.ApplicationWindow):
        def __init__(self, app):
            super().__init__(application=app, title="winecask", default_width=980, default_height=720)
            self.cur, self.loading, self.busy, self.rows = None, False, 0, {}
            self.toasts = Adw.ToastOverlay()
            self.plist = Gtk.ListBox(css_classes=["navigation-sidebar"]); self.plist.connect("row-selected", self.on_select)
            add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New prefix"); add.connect("clicked", self.on_new)
            self.spinner = Gtk.Spinner()
            bar = Adw.HeaderBar(); bar.pack_start(add); bar.pack_end(self.spinner)
            side = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=self.plist, vexpand=True)); side.add_top_bar(bar)
            self.log_view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False, top_margin=6, left_margin=8)
            self.expander = Gtk.Expander(label="Output", child=Gtk.ScrolledWindow(child=self.log_view, min_content_height=150), margin_start=12, margin_end=12, margin_bottom=6)
            self.stack = Gtk.Stack()
            self.stack.add_named(self.build_page(), "page")
            self.stack.add_named(Adw.StatusPage(title="No prefixes yet", description="Press + to make one", icon_name="applications-games-symbolic"), "empty")
            body = Adw.ToolbarView(content=self.stack); body.add_top_bar(Adw.HeaderBar()); body.add_bottom_bar(self.expander)
            self.content_page = Adw.NavigationPage.new(body, "winecask")
            split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage.new(side, "Prefixes"), content=self.content_page)
            self.toasts.set_child(split); self.set_content(self.toasts)
            self.refresh()

        # ---- page
        def action_row(self, group, title, subtitle, label, fn):
            row = Adw.ActionRow(title=title, subtitle=subtitle); b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b: fn()); row.add_suffix(b); group.add(row); return row

        def build_page(self):
            page = Adw.PreferencesPage()
            g = Adw.PreferencesGroup(title="Programs"); page.add(g)
            self.info = Adw.ActionRow(title="Prefix"); g.add(self.info)
            self.action_row(g, "Run a program", "Controllers on, network as set below", "Choose…", lambda: self.pick("Run a program", lambda p: self.job("run", self.cur, p)))
            self.action_row(g, "Install a program", "Offline, and only that file is visible", "Choose…", lambda: self.pick("Choose a setup file", lambda p: self.job("install", self.cur, p)))
            self.tricks = Adw.EntryRow(title="Winetricks verbs, uses the network (e.g. vcrun2022 corefonts)", show_apply_button=True)
            self.tricks.connect("apply", self.on_tricks); g.add(self.tricks)
            self.action_row(g, "Winetricks window", "Pick runtimes and fonts to install; uses the network", "Open", lambda: self.job("tricks", self.cur))
            self.menu = Adw.SwitchRow(title="Open .exe and .msi files with this prefix", subtitle="Adds an entry for your file manager's Open With")
            self.menu.connect("notify::active", self.on_menu); g.add(self.menu)
            g = Adw.PreferencesGroup(title="Tools"); page.add(g)
            for cmd, title in GUI_TOOLS: self.action_row(g, title, cmd, "Open", lambda c=cmd: self.job("run", self.cur, c))
            g = Adw.PreferencesGroup(title="Sandbox", description="What the program may use"); page.add(g)
            for key, title, sub in GUI_SWITCHES:
                r = Adw.SwitchRow(title=title, subtitle=sub); r.connect("notify::active", self.on_switch, key); g.add(r); self.rows[key] = r
            self.display = Adw.ComboRow(title="Display", subtitle="Wayland, X11 (with a scoped cookie), either, or both", model=Gtk.StringList.new(list(GUI_DISPLAYS)))
            self.display.connect("notify::selected", self.on_display); g.add(self.display)
            g = Adw.PreferencesGroup(title="Danger"); page.add(g)
            self.action_row(g, "Reset", "Delete the Wine prefix and the program's saved data; settings stay", "Reset…", lambda: self.confirm("Reset", "reset", False))
            self.action_row(g, "Remove", "Reset, then forget this prefix and its settings", "Remove…", lambda: self.confirm("Remove", "remove", True))
            return page

        # ---- list and selection
        def refresh(self, select=None):
            names = gui_prefixes(); keep = select or self.cur
            while (r := self.plist.get_row_at_index(0)) is not None: self.plist.remove(r)
            for n in names:
                ready = os.path.isdir(private_home(n) + "/.wine")
                self.plist.append(Adw.ActionRow(title=n, subtitle="ready" if ready else "prefix not made yet", name=n))
            if not names: self.cur = None; self.stack.set_visible_child_name("empty"); return
            self.stack.set_visible_child_name("page")
            i = names.index(keep) if keep in names else 0
            self.plist.select_row(self.plist.get_row_at_index(i))

        def on_select(self, _lb, row):
            if row is None: return
            self.cur = row.get_name(); self.content_page.set_title(self.cur)
            cfg = load_conf(self.cur); self.loading = True
            try:
                for k, r in self.rows.items(): r.set_active(bool(cfg[k]))
                self.display.set_selected(GUI_DISPLAYS.index(cfg["display"]) if cfg["display"] in GUI_DISPLAYS else 0)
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

        def on_menu(self, row, _p):
            if self.loading or not self.cur: return
            self.job("desktop", *(("--default",) if row.get_active() else ("--remove",)), self.cur)

        def on_tricks(self, row):
            verbs = row.get_text().split()
            if verbs and self.cur: self.job("tricks", self.cur, *verbs)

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

        def confirm(self, label, cmd, forget):
            if not self.cur: return
            n = self.cur
            d = Adw.AlertDialog(heading=f"{label} {n}?", body=f"This deletes {tilde(prefix_root(n) if forget else private_home(n))}. It cannot be undone.")
            d.add_response("cancel", "Cancel"); d.add_response("go", label); d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
            d.choose(self, None, lambda dl, res: dl.choose_finish(res) == "go" and self.job(cmd, "--yes", n, then=self.refresh))

        def pick(self, title, cb):
            f = Gtk.FileFilter(name="Windows programs")
            for s in ("exe", "msi", "bat", "cmd", "lnk"): f.add_suffix(s)
            a = Gtk.FileFilter(name="All files"); a.add_pattern("*")
            fs = Gio.ListStore.new(Gtk.FileFilter); fs.append(f); fs.append(a)
            d = Gtk.FileDialog(title=title, filters=fs)
            def done(dl, res):
                try: gf = dl.open_finish(res)
                except GLib.Error: return
                if gf.get_path() and self.cur: cb(gf.get_path())
            d.open(self, None, done)

        # ---- jobs: run winecask itself, stream its output into the log
        def toast(self, text): self.toasts.add_toast(Adw.Toast(title=text))

        def log(self, text):
            buf = self.log_view.get_buffer(); buf.insert(buf.get_end_iter(), text)
            self.log_view.scroll_to_iter(buf.get_end_iter(), 0, False, 0, 0)

        def job(self, *args, then=None):
            self.log(f"$ winecask {' '.join(args)}\n"); self.expander.set_expanded(True)
            try: p = Gio.Subprocess.new(gui_argv(*args), Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
            except GLib.Error as e: self.toast(str(e)); return
            self.busy += 1; self.spinner.start()
            out = Gio.DataInputStream.new(p.get_stdout_pipe())
            def end(pr, res):
                pr.wait_finish(res); self.busy -= 1
                if not self.busy: self.spinner.stop()
                rc = pr.get_exit_status()
                self.toast(f"{args[0]} finished" if rc == 0 else f"{args[0]} failed (status {rc}), see Output")
                if then: then()
            def line(stream, res):
                try: text, _n = stream.read_line_finish_utf8(res)
                except GLib.Error: text = None
                if text is None: p.wait_async(None, end); return
                self.log(text + "\n"); stream.read_line_async(GLib.PRIORITY_DEFAULT, None, line)
            out.read_line_async(GLib.PRIORITY_DEFAULT, None, line)

    return Adw, Window


def cmd_gui(a):
    if a: die("usage: winecask gui   (a window to make prefixes, run and install programs, and change sandbox settings)")
    Adw, Window = gui_load()
    app = Adw.Application(application_id="org.winecask.Gui")
    app.connect("activate", lambda ap: (ap.props.active_window or Window(ap)).present())
    sys.exit(app.run([sys.argv[0]]))
