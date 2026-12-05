#| 86_bottles: import and export of Bottles bottles (a bottle is a Wine prefix plus a bottle.yml).
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

BOTTLES_DIRS = (f"{HOME}/.local/share/bottles/bottles", f"{HOME}/.var/app/com.usebottles.bottles/data/bottles/bottles")
BOTTLES_SYNC_IN = {"wine": "auto", "esync": "esync", "fsync": "fsync", "futex2": "fsync", "ntsync": "ntsync"}
BOTTLES_SYNC_OUT = {"esync": "esync", "fsync": "fsync"}
BOTTLE_FILES = ("system.reg", "user.reg", "userdef.reg")


def yaml_scalar(v):
    v = v.strip()
    if len(v) > 1 and v[0] == v[-1] == "'": return v[1:-1].replace("''", "'")
    if len(v) > 1 and v[0] == v[-1] == '"':
        try: return json.loads(v)
        except ValueError: return v[1:-1]
    if v == "{}": return {}
    if v == "[]": return []
    if v.lower() in ("true", "false"): return v.lower() == "true"
    return None if v in ("null", "~") else v


def parse_yaml(text):
    """The small subset bottle.yml uses: nested mappings, lists of plain values, quoted strings."""
    rows = []
    for l in text.splitlines():
        if not l.strip() or l.lstrip().startswith("#"): continue
        ind, t = len(l) - len(l.lstrip(" ")), l.strip()
        # PyYAML wraps long values onto indented lines
        if rows and ind > rows[-1][0] and re.match(r"[^:]+?:\s+\S", rows[-1][1]) and not rows[-1][1].startswith("- "): rows[-1] = (rows[-1][0], f"{rows[-1][1]} {t}")
        else: rows.append((ind, t))

    def block(i, ind):
        if i < len(rows) and rows[i][1].startswith("- "):
            out = []
            while i < len(rows) and rows[i][0] == ind and rows[i][1].startswith("- "):
                out.append(yaml_scalar(rows[i][1][2:])); i += 1
                while i < len(rows) and rows[i][0] > ind: i += 1      # fields of a list item: not needed
            return out, i
        out = {}
        while i < len(rows) and rows[i][0] >= ind:
            m = re.fullmatch(r"([^:]+?):(?:\s+(.*))?", rows[i][1])
            if rows[i][0] > ind or not m: i += 1; continue
            k, v = m[1].strip("'\""), m[2]
            i += 1
            if v: out[k] = yaml_scalar(v)
            elif i < len(rows) and (rows[i][0] > ind or (rows[i][0] == ind and rows[i][1].startswith("- "))): out[k], i = block(i, rows[i][0])
            else: out[k] = None
        return out, i
    return block(0, rows[0][0] if rows else 0)[0]


def yaml_dump(d, ind=0):
    pad, out = " " * ind, []
    for k, v in d.items():
        if isinstance(v, dict) and v: out.append(f"{pad}{k}:"); out += yaml_dump(v, ind + 2)
        elif isinstance(v, list) and v: out.append(f"{pad}{k}:"); out += [f"{pad}- {json.dumps(x)}" for x in v]
        else: out.append(f"{pad}{k}: " + ("{}" if isinstance(v, dict) else "[]" if isinstance(v, list) else json.dumps(v)))
    return out


def bottle_root(folder):
    """The folder that holds drive_c: the folder itself, or its only subfolder (how an archive unpacks)."""
    if os.path.isdir(f"{folder}/drive_c"): return folder
    subs = [e.path for e in os.scandir(folder) if e.is_dir()]
    return subs[0] if len(subs) == 1 and os.path.isdir(f"{subs[0]}/drive_c") else None


def unpack_bottle(archive, dest):
    """Unpack a Bottles full backup; entries that leave the folder, and links to absolute paths, are dropped."""
    with tarfile.open(archive) as t:
        keep = []
        for m in t.getmembers():
            p = os.path.normpath(m.name)
            if os.path.isabs(p) or p.split(os.sep)[0] == "..": die(f"{archive}: '{m.name}' points outside the archive")
            if m.isdev() or m.isfifo(): continue
            if m.issym() or m.islnk():
                to = os.path.normpath(m.linkname if m.islnk() else os.path.join(os.path.dirname(p), m.linkname))
                if os.path.isabs(m.linkname) or to.split(os.sep)[0] == "..": continue
            keep.append(m)
        t.extractall(dest, members=keep, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))


def bottle_exe(path):
    """A program path from bottle.yml: C:\\... when it lies in the bottle's drive_c, anything else as it is."""
    _, sep, rest = path.partition("/drive_c/")
    return "C:\\" + rest.replace("/", "\\") if sep else path


def apply_bottle(cfg, bc, notes):
    """Copy what bottle.yml says into the prefix settings; what can't be carried over goes to notes."""
    par = bc.get("Parameters") if isinstance(bc.get("Parameters"), dict) else {}
    for k in PROGRAM_SWITCHES:
        if isinstance(par.get(k), bool): cfg[k] = par[k]
    cfg["sync"] = BOTTLES_SYNC_IN.get(str(par.get("sync")), cfg["sync"])
    if bc.get("Windows") in WINVERS: cfg["winver"] = bc["Windows"]
    env = bc.get("Environment_Variables")
    for k, v in (env.items() if isinstance(env, dict) else ()):
        e = set_value(cfg, "setenv", f"{k}={v}")
        if e: notes.append(f"environment variable {k} not copied: {e}")
    runner = str(bc.get("Runner") or "")
    if runner in list_runners(): cfg["runner"] = runner
    elif runner: notes.append(f"the bottle used wine build '{runner}', which is not installed here (winecask runner available); winecask set NAME runner BUILD picks one")
    ov = bc.get("DLL_Overrides")
    if isinstance(ov, dict) and ov:
        keep = dict(x.split("=", 1) for x in DLL_OVERRIDES_DEFAULT.split(";"))
        for k, v in ov.items():
            if str(k).lower().startswith(("winewayland", "winex11")): notes.append(f"DLL override {k} not copied: the display driver follows 'winecask set NAME display'")     # Bottles turns winewayland off for its bottles
            else: keep[k] = v
        e = set_value(cfg, "dll_overrides", ";".join(f"{k}={v}" for k, v in keep.items()))
        if e: notes.append(f"DLL overrides not copied: {e}")
    for section in ("External_Programs", "Programs"):
        progs = bc.get(section)
        for p in (progs.values() if isinstance(progs, dict) else ()):
            if not isinstance(p, dict) or not p.get("path") or p.get("removed"): continue     # Bottles keeps programs hidden from its list with removed: true
            prog = program_name(str(p.get("name") or os.path.basename(str(p["path"]))))
            if prog in cfg["programs"]: notes.append(f"program '{prog}' appears twice, the first was kept"); continue
            e = set_program(cfg, prog, "exe", bottle_exe(str(p["path"]))) or set_program(cfg, prog, "args", str(p.get("arguments") or ""))
            if e:
                cfg["programs"].pop(prog, None); notes.append(f"program '{prog}' not copied: {e}")


def lnk_target(data):
    """Target and arguments of a Windows .lnk file; (None, "") when neither can be found."""
    at = lambda o, n: int.from_bytes(data[o:o + n], "little")
    target, args = None, ""
    try:
        if len(data) < 76 or at(0, 4) != 0x4C: return None, ""
        flags, pos = at(20, 4), 76
        if flags & 1: pos += 2 + at(pos, 2)
        if flags & 2:
            if at(pos + 8, 4) & 1:
                base, suffix = pos + at(pos + 16, 4), pos + at(pos + 24, 4)
                target = (data[base:data.index(b"\0", base)] + data[suffix:data.index(b"\0", suffix)]).decode("latin-1")
            pos += at(pos, 4)
        for bit in (0x4, 0x8, 0x10, 0x20, 0x40):
            if not flags & bit: continue
            n = at(pos, 2); w = 2 if flags & 0x80 else 1
            text = data[pos + 2:pos + 2 + n * w].decode("utf-16-le" if w == 2 else "latin-1")
            if bit == 0x20: args = text.rstrip("\0")     # Wine counts the string's terminating NUL
            pos += 2 + n * w
    except (ValueError, IndexError): pass
    if not target:     # a link with only an ID list: pick the .exe path out of the raw bytes
        m = re.search(rb"[A-Za-z]\x00:\x00\\\x00(?:[^\x00]\x00)+?\.\x00e\x00x\x00e\x00", data, re.I)
        if m: target = m[0].decode("utf-16-le")
        else:
            m = re.search(rb"[A-Za-z]:\\[^\x00\r\n]+?\.exe", data, re.I)
            target = m[0].decode("latin-1") if m else None
    return target, args


def apply_shortcuts(cfg, root):
    """Bottles lists programs from Start Menu shortcuts without writing them to bottle.yml; save those too."""
    menus = [f"{root}/drive_c/ProgramData/Microsoft/Windows/Start Menu/Programs", *sorted(glob.glob(f"{root}/drive_c/users/*/AppData/Roaming/Microsoft/Windows/Start Menu/Programs"))]
    for menu in menus:
        for d, _, files in sorted(os.walk(menu)):
            for f in sorted(files):
                if not f.lower().endswith(".lnk") or "uninstall" in f.lower(): continue
                try:
                    with open(f"{d}/{f}", "rb") as fh: exe, args = lnk_target(fh.read(1 << 20))
                except OSError: continue
                if not exe or not exe.lower().endswith(".exe") or re.search(r"[\x00-\x1f]", exe) or re.match(r"[A-Za-z]:\\windows\\", exe, re.I): continue
                if re.search(r"[\x00-\x1f]", args): args = ""     # a misread arguments field would crash the launch
                prog = program_name(f[:-4])
                if prog in cfg["programs"] or any(p["exe"].lower() == exe.lower() for p in cfg["programs"].values()): continue
                if set_program(cfg, prog, "exe", exe) or set_program(cfg, prog, "args", args): cfg["programs"].pop(prog, None)


def cmd_import(a):
    o, a = parse_args(a, ("--no-init",))
    if len(a) not in (1, 2): die("usage: winecask import [--no-init] BOTTLE|FOLDER|BACKUP.tar.gz [NAME]   (a Bottles bottle by name, a bottle or Wine prefix folder, or a Bottles full backup)")
    src = a[0]
    if os.sep not in src:
        src = next((f"{d}/{src}" for d in BOTTLES_DIRS if os.path.isdir(f"{d}/{src}")), src)
    if not os.path.exists(src): die(f"no bottle, folder or backup '{a[0]}'")
    with tempfile.TemporaryDirectory(prefix="winecask-import-") as tmp:
        if os.path.isfile(src): unpack_bottle(src, tmp); src = tmp
        root = bottle_root(src) if os.path.isdir(src) else None
        if not root: die(f"{a[0]} is not a bottle or Wine prefix (no drive_c folder)")
        try:
            with open(f"{root}/bottle.yml", errors="replace") as f: bc = parse_yaml(f.read())
        except OSError: bc = {}
        name = check_name(a[1] if len(a) == 2 else program_name(str(bc.get("Name") or os.path.basename(os.path.normpath(root)))))
        if os.path.exists(conf_path(name)): die(f"'{name}' exists (winecask show {name}); give another NAME")
        cfg, notes = default_conf(), []
        if not bc: notes.append("no bottle.yml: settings left at their defaults")
        apply_bottle(cfg, bc, notes)
        apply_shortcuts(cfg, root)
        try:
            save_conf(name, cfg); ensure_prefix(name)
            dst = f"{private_home(name)}/.wine"
            os.makedirs(dst, exist_ok=True)
            skip_abs_links = lambda d, names: [n for n in names if os.path.islink(f"{d}/{n}") and os.path.isabs(os.readlink(f"{d}/{n}"))]     # Wine's folder links to the old home; Wine remakes them
            shutil.copytree(f"{root}/drive_c", f"{dst}/drive_c", symlinks=True, ignore=skip_abs_links)
            for f in BOTTLE_FILES:
                if os.path.isfile(f"{root}/{f}"): shutil.copy2(f"{root}/{f}", f"{dst}/{f}")
        except BaseException:
            rmtree_force(prefix_root(name))
            if os.path.exists(conf_path(name)): os.unlink(conf_path(name))
            raise
    print(f"imported {a[0]} as {name} ({len(cfg['programs'])} saved program(s)), prefix {tilde(private_home(name))}/.wine")
    for n in notes: warn(n)
    if o.get("--no-init"): return
    if not resolve_runner(cfg["runner"])[0]: warn(f"no wine to update the prefix with; later: winecask run {name} wineboot -u"); return
    rc = prefix_run(name, "install", ["wineboot", "-u"], o, cfg=cfg)
    if rc: warn(f"wineboot ended with status {rc}; the prefix may still be fine (winecask run {name} winecfg)")


def bottle_yml(name, cfg):
    runner = cfg["runner"] if "/" not in cfg["runner"] else ""
    par = {k: cfg[k] for k in PROGRAM_SWITCHES}
    par["sync"] = BOTTLES_SYNC_OUT.get(cfg["sync"], "wine")
    ext, skipped = {}, 0
    for prog, p in cfg["programs"].items():
        if re.match(r"[A-Za-z]:", p["exe"]): skipped += 1; continue     # a path inside the bottle depends on where Bottles puts it
        ext[hashlib.sha1(f"{name}/{prog}".encode()).hexdigest()[:8]] = {"name": prog, "executable": os.path.basename(p["exe"]), "path": p["exe"], "arguments": p["args"]}
    now = time.strftime("%Y-%m-%d %H:%M:%S.000000")
    d = {"Name": name, "Arch": "win64" if os.path.isdir(f"{private_home(name)}/.wine/drive_c/windows/syswow64") else "win32", "Runner": runner or "sys-wine",
         "Path": name, "Custom_Path": False, "Environment": "Custom", "Creation_Date": now, "Update_Date": now, "Versioning": False,
         "Windows": cfg["winver"] or "win10", "Parameters": par, "Environment_Variables": dict(e.partition("=")[::2] for e in cfg["setenv"]),
         "External_Programs": ext, "Installed_Dependencies": []}
    return "\n".join(yaml_dump(d)) + "\n", skipped


def cmd_export(a):
    if len(a) not in (1, 2): die("usage: winecask export NAME [FILE.tar.gz]   (a Bottles full backup: Bottles' Import takes it; default ./NAME.tar.gz)")
    name = check_name(a[0]); cfg = load_conf(name)
    wine = f"{private_home(name)}/.wine"
    if not os.path.isdir(f"{wine}/drive_c"): die(f"the prefix of {name} isn't made yet (winecask run {name} winecfg)")
    if any(r["name"] == name for r in find_runs()): die(f"{name} is running; stop it first (winecask stop {name})")
    dest = a[1] if len(a) == 2 else f"{name}.tar.gz"
    if os.path.isdir(dest): dest = f"{dest}/{name}.tar.gz"
    if os.path.exists(dest): die(f"{dest} exists; give another file name")
    text, skipped = bottle_yml(name, cfg)

    def clean(ti):
        if ti.issym() and os.path.isabs(ti.linkname): return None
        ti.uid = ti.gid = 0; ti.uname = ti.gname = ""
        return ti
    part = dest + ".part"
    try:
        with tarfile.open(part, "w:gz") as t:
            data = text.encode()
            ti = tarfile.TarInfo(f"{name}/bottle.yml"); ti.size, ti.mtime, ti.mode = len(data), int(time.time()), 0o644
            t.addfile(ti, io.BytesIO(data))
            t.add(f"{wine}/drive_c", f"{name}/drive_c", filter=clean)
            for f in BOTTLE_FILES:
                if os.path.isfile(f"{wine}/{f}"): t.add(f"{wine}/{f}", f"{name}/{f}", filter=clean)
            link = tarfile.TarInfo(f"{name}/dosdevices/c:"); link.type, link.linkname, link.mtime = tarfile.SYMTYPE, "../drive_c", int(time.time())
            t.addfile(link)
        os.replace(part, dest)
    finally:
        if os.path.exists(part): os.unlink(part)
    print(f"exported {name} to {dest}")
    if skipped: warn(f"{skipped} saved program(s) inside C: are not listed in bottle.yml; add them in Bottles")
    if os.path.isdir(overlay_root(name)) and os.listdir(overlay_root(name)): warn(f"saves kept for program folders are not included (winecask dir {name} list)")
