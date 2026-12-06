#| 85_commands: The winecask commands. Each takes the arguments after its name.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

def need_bwrap():
    b = bwrap_features()[0]
    if not b: die("bubblewrap not found: install it (package bubblewrap), or set WINECASK_BWRAP; winecask doctor checks the rest")
    return b


def need_wine(cfg):
    wine, share = resolve_runner(cfg["runner"])
    if not wine:
        die(f"runner '{cfg['runner']}' not found (winecask runner list)" if cfg["runner"] else "no wine on PATH: install one, or winecask runner add ARCHIVE and winecask set NAME runner RUNNER")
    return wine, share


def ensure_prefix(name):
    """The private home and the machine id this prefix shows instead of the host's."""
    os.makedirs(private_home(name), mode=0o700, exist_ok=True)
    mid = f"{prefix_root(name)}/machine-id"
    if not os.path.exists(mid): write_atomic(mid, os.urandom(16).hex() + "\n", 0o444)


def ensure_overlay(name, folder):
    """The upper and work folders for `folder`, and a note of which folder they belong to."""
    base = overlay_dir(name, folder)
    for sub in ("upper", "work"): os.makedirs(f"{base}/{sub}", mode=0o700, exist_ok=True)
    if not os.path.exists(f"{base}/path"): write_atomic(f"{base}/path", folder + "\n")


def overlay_changes(upper):
    """-> (changed files, deleted entries, bytes, a few relative names) of an upper folder. A deletion is a 0:0 character device."""
    files = gone = size = 0; names = []
    for root, dirs, fs in os.walk(upper):
        for n in dirs + fs:
            p = os.path.join(root, n)
            try: st = os.lstat(p)
            except OSError: continue
            if stat.S_ISCHR(st.st_mode) and st.st_rdev == 0: gone += 1
            elif stat.S_ISREG(st.st_mode): files += 1; size += st.st_size
            else: continue
            names.append(os.path.relpath(p, upper) + (" (deleted)" if stat.S_ISCHR(st.st_mode) else ""))
    return files, gone, size, sorted(names)


def overlay_folders(name):
    """The program folders of this prefix that have an overlay: [{"folder", "dir", "files", "gone", "size", "names"}]."""
    out = []
    try: keys = sorted(os.listdir(overlay_root(name)))
    except OSError: return out
    for k in keys:
        base = f"{overlay_root(name)}/{k}"
        try:
            with open(f"{base}/path") as f: folder = f.read().strip()
        except OSError: continue
        files, gone, size, names = overlay_changes(f"{base}/upper")
        out.append({"folder": folder, "dir": base, "files": files, "gone": gone, "size": size, "names": names})
    return out


def overlay_summary(name):
    """(saved files, deleted entries) over all program folders of the prefix."""
    f = overlay_folders(name)
    return sum(x["files"] for x in f), sum(x["gone"] for x in f)


def overlay_files(x):
    """(relative name, new | replaces | deleted, bytes, mtime) of every change in one program folder's overlay."""
    up = f"{x['dir']}/upper"; out = []
    for root, dirs, fs in os.walk(up):
        for n in dirs + fs:
            p = os.path.join(root, n)
            try: st = os.lstat(p)
            except OSError: continue
            rel = os.path.relpath(p, up)
            if stat.S_ISCHR(st.st_mode) and st.st_rdev == 0: out.append((rel, "deleted", 0, st.st_mtime))
            elif stat.S_ISREG(st.st_mode): out.append((rel, "replaces" if os.path.isfile(os.path.join(x["folder"], rel)) else "new", st.st_size, st.st_mtime))
    return sorted(out)


def undo_stamps(name):
    try: return sorted(int(d) for d in os.listdir(undo_root(name)) if d.isdigit())
    except OSError: return []


def purge_undo(name, now=None):
    for s in undo_stamps(name):
        if s < (now or time.time()) - UNDO_MINUTES * 60: rmtree_force(f"{undo_root(name)}/{s}")


def undo_info(name):
    """The last copy that can still be undone, or None: {"stamp", "files", "replaced", "folders", "until"}."""
    purge_undo(name); stamps = undo_stamps(name)
    if not stamps: return None
    b = f"{undo_root(name)}/{stamps[-1]}"; files = replaced = 0; folders = []
    for k in sorted(os.listdir(b)):
        if k.endswith(".replaced"): replaced += sum(len(fs) for _, _, fs in os.walk(f"{b}/{k}")); continue
        files += overlay_changes(f"{b}/{k}/upper")[0]
        try:
            with open(f"{b}/{k}/path") as f: folders.append(f.read().strip())
        except OSError: pass
    return {"stamp": stamps[-1], "files": files, "replaced": replaced, "folders": folders, "until": stamps[-1] + UNDO_MINUTES * 60}


def files_text(n):
    return f"{n} file" + ("" if n == 1 else "s")


def review_argv(name):
    return [sys.executable, os.path.realpath(__file__), "gui", "--review", name]


# Waits in the background for a click on the notification, then runs the rest of the arguments; a dismissed notification prints nothing.
NOTIFY_SH = '( a=$(notify-send -a winecask -A default=Review -A review=Review "$1" "$2"); case "$a" in default|review) shift 2; exec "$@";; esac ) &'


def tell_saved(name, text, hint):
    """A desktop notification when nobody is looking at a terminal (started from a menu or file manager), one you can click to review; otherwise a plain line."""
    if os.isatty(2) or os.environ.get("WINECASK_GUI") or not shutil.which("notify-send"): warn(f"{text}. {hint}"); return
    try:
        if "--action" in subprocess.run(["notify-send", "--help"], capture_output=True, text=True, timeout=5).stdout:
            subprocess.run(["sh", "-c", NOTIFY_SH, "sh", f"winecask: {name}", f"{text}. Click to review them.", *review_argv(name)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, timeout=5)
            return
        if subprocess.run(["notify-send", "-a", "winecask", f"winecask: {name}", f"{text}. {hint}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5).returncode == 0: return
    except (OSError, subprocess.TimeoutExpired): pass
    warn(f"{text}. {hint}")


def overlay_notes(name, dirs):
    """After a run: (what happened, what to do) for each program folder that holds saved changes."""
    return [(f"{tilde(x['folder'])}: the program saved {files_text(x['files'])}" + (f" and deleted {files_text(x['gone'])}" if x["gone"] else "") + ", kept in the prefix; the folder is unchanged",
             f"To copy or discard them: winecask gui (Settings, Review), or winecask dir {name} recover | clear")
            for x in overlay_folders(name) if x["folder"] in dirs and (x["files"] or x["gone"])]


def wait_notifying(p, name, dirs, poll=LIVE_POLL):
    """Wait for p; the first time a program folder gains saved changes while it runs, say so."""
    seen = {x["folder"]: (x["files"], x["gone"]) for x in overlay_folders(name)} if dirs else None
    told = set()
    while True:
        try: return p.wait(timeout=poll)
        except subprocess.TimeoutExpired:
            if seen is None: continue
            for x in overlay_folders(name):
                f = x["folder"]
                if f in dirs and f not in told and (x["files"], x["gone"]) != seen.get(f, (0, 0)):
                    told.add(f); tell_saved(name, f"{tilde(f)}: the program saved files; they go to the prefix, not the folder", f"winecask gui (Settings, Review), or winecask dir {name} list | recover")


def overlay_line(o):
    n = f"{o['files']} changed, {o['gone']} deleted" if o["files"] or o["gone"] else "no changes"
    return f"{o['folder']}  {n}, {o['size'] // 1024} KiB in {tilde(o['dir'])}/upper"


def run_path(name, ext):
    """Where a file of one run is written on the host: the runtime dir, or a private folder of ours where there is no usable one (containers, plain SSH logins)."""
    rt = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return f"{rt if os.access(rt, os.W_OK) else DATA + '/run'}/winecask-{name}.{ext}"


def xauth_path(name):
    return run_path(name, "xauth")


def start_gamemode_bus(host):
    """Run xdg-dbus-proxy so the sandbox reaches GameMode and nothing else on your session bus. -> (process, pipe to close when done) or None."""
    sock = host["gamemode_bus"]
    os.makedirs(os.path.dirname(sock), mode=0o700, exist_ok=True)
    r, w = os.pipe()
    try: p = subprocess.Popen([host["dbus_proxy"], f"--fd={w}", host["session_bus"], sock, "--filter", f"--talk={GAMEMODE_NAME}"], pass_fds=[w], stdin=subprocess.DEVNULL)
    except OSError:
        os.close(r); os.close(w); return None
    os.close(w)
    if select.select([r], [], [], 5)[0] and os.read(r, 1) == b"x": return p, r
    os.close(r); p.kill(); p.wait(); return None


def stop_gamemode_bus(p, r):
    os.close(r)
    try: p.wait(timeout=3)
    except subprocess.TimeoutExpired: p.kill(); p.wait()


def run_sandbox(name, cfg, profile, command, o, *, wine=None, share=None, files=(), dirs=(), docs=(), wait=True, cwd=None, pre=None):
    """Build the bubblewrap command for the prefix and run it (or print it for --dry-run). Returns the exit status."""
    if os.environ.get("WINECASK_ACTIVE"): die("already inside an winecask sandbox")
    dry = o.get("--dry-run")
    if os.geteuid() == 0 and not dry: die("won't run as root: Wine and the sandbox are meant for a normal user")
    bwrap = need_bwrap() if not dry else (bwrap_features()[0] or "bwrap")
    xauth = None if dry else xauth_path(name)
    host = host_info(xauth_dest=xauth, bus_dest=run_path(name, f"{os.getpid()}.bus"))
    host["wineserver"] = wineserver_for(wine) if wine else None
    proxy = None
    if gamemode_on(cfg, profile, host) and not dry:
        proxy = start_gamemode_bus(host)
        if not proxy: host["gamemode_bus"] = None
    net = True if o.get("--net") else False if o.get("--no-net") else None
    prog = seccomp_program(host["machine"], cfg["allow_syscall"], cfg["compat32"])
    if prog is None: die(f"no system-call filter for {host['machine']}; refusing to run unfiltered")
    if not dry: ensure_prefix(name)
    if host.get("overlay") and not dry:
        for d in dedupe(dirs): ensure_overlay(name, d)
    argv, notes = sandbox(name, cfg, profile, command, host=host, wine=wine, runner_share=share, files=files, dirs=dirs, docs=docs, net=net, wait=wait and not o.get("--no-wait"), bwrap=bwrap, cwd=cwd, pre=pre)
    for n in notes: warn(n)
    if dry:
        print(shlex.join(argv)); return 0
    f = seccomp_file(prog)
    argv[argv.index("--seccomp") + 1] = str(f.fileno())
    try:
        p = subprocess.Popen(argv, pass_fds=[f.fileno()])
        try: return wait_notifying(p, name, dirs) if host.get("overlay") else p.wait()
        except KeyboardInterrupt:
            p.terminate(); return p.wait()
    finally:
        f.close()
        if proxy: stop_gamemode_bus(*proxy)
        if xauth and os.path.exists(xauth): os.unlink(xauth)
        if host.get("overlay") and dirs:
            for n in overlay_notes(name, dirs): tell_saved(name, *n)


WIN_EXTS = (".exe", ".msi", ".lnk", ".bat", ".cmd", ".com")


def is_pe(path):
    try:
        with open(path, "rb") as f: return f.read(2) == b"MZ"
    except OSError: return False


def wine_command(arg):
    """What Wine is asked to run for ARG -> (arguments after the wine binary, host file to share or None).
    A file on disk is run by its kind; anything else is a Windows command name (winecfg, notepad, explorer)."""
    if "/" in arg or os.path.isfile(arg):
        if not os.path.isfile(arg): die(f"no such file: {arg}")
        p = os.path.abspath(arg)
        ext = os.path.splitext(p)[1].lower()
        if ext not in WIN_EXTS and not is_pe(p): die(f"{arg} is not a Windows program (no MZ header); Linux binaries run outside Wine")
        if ext == ".msi": return ["msiexec", "/i", p], p
        if ext == ".lnk": return ["start", "/unix", p], p
        return [p], p
    return [arg], None


def winver_marker(name):
    return f"{private_home(name)}/.wine/.winecask-winver"


def apply_winver(name, cfg, wine, share):
    """Set the Windows version through winecfg once per change; the marker lives in the prefix, so a reset forgets it too."""
    want = cfg["winver"]
    try:
        with open(winver_marker(name)) as f:
            if f.read().strip() == want: return
    except OSError: pass
    rc = run_sandbox(name, cfg, "install", [wine, "winecfg", "-v", want], {}, wine=wine, share=share)
    if rc: warn(f"winecfg -v {want} ended with status {rc}; the Windows version is unchanged")
    else: write_atomic(winver_marker(name), want + "\n")


def start_folder(cfg, files, dirs):
    # Windows starts a program in its own folder; games that load files by relative path break from the private home.
    if dirs: return dirs[0]
    if cfg["workdir"] or not files: return None
    d = os.path.dirname(files[0])
    for r in cfg["share"] + cfg["share_ro"]:
        if os.path.isdir(r) and (d == r or d.startswith(r.rstrip("/") + "/")): return d
    return None


def prefix_run(name, profile, wine_args, o, files=(), dirs=(), cfg=None, docs=()):
    cfg = cfg or load_conf(name)
    wine, share = need_wine(cfg)
    if profile == "run" and cfg["sound"] and not wine_audio_driver(wine): warn(f"{wine} has no audio driver (no winepulse or winealsa beside it): programs will say there is no sound card; install the audio part of your Wine, the package that provides winepulse.drv")
    if profile == "run" and wine_32bit_problem(wine): warn(f"{wine}: {wine_32bit_problem(wine)}")
    if cfg["winver"] and not o.get("--dry-run"): apply_winver(name, cfg, wine, share)
    return run_sandbox(name, cfg, profile, [wine] + wine_args, o, wine=wine, share=share, files=files, dirs=dirs, docs=docs, cwd=start_folder(cfg, files, dirs),
                       pre=cfg["pre_launch"] if profile == "run" else None)


def want_dir(o, saved):
    if o.get("--dir") and o.get("--no-dir"): die("--dir and --no-dir contradict each other")
    return bool(o.get("--dir") or (saved and not o.get("--no-dir")))


def target_shares(arg, dir_share):
    cmd, f = wine_command(arg)
    d = os.path.dirname(f) if f and dir_share else None
    if d in ("/", HOME): warn(f"{arg} is directly in {d}: its folder is not shared, that would show the program all of it; put the exe in its own folder"); d = None
    return cmd, ([f] if f else []), ([d] if d else [])


def cmd_create(a):
    o, a = parse_args(a, ("--no-init", "--dry-run"), ("--runner",))
    if len(a) != 1: die("usage: winecask create [--runner R] [--no-init] NAME")
    name = check_name(a[0])
    if os.path.exists(conf_path(name)): die(f"'{name}' exists (winecask show {name})")
    cfg = default_conf(); cfg["runner"] = o.get("--runner", "")
    wine = resolve_runner(cfg["runner"])[0]
    if not wine and cfg["runner"]: need_wine(cfg)      # a mistyped --runner is still an error
    if not o.get("--dry-run"): save_conf(name, cfg); ensure_prefix(name)
    print(f"{name}: wine {wine or '(none yet)'}, prefix {tilde(private_home(name))}/.wine" + ("" if o.get("--dry-run") else f", settings {tilde(conf_path(name))}"))
    if not wine:
        warn(f"no wine on PATH, so the prefix is made on its first run: install one, or winecask runner add ARCHIVE and winecask set {name} runner RUNNER")
        return
    if o.get("--no-init"): return
    rc = prefix_run(name, "install", ["wineboot", "-u"], o, cfg=cfg)      # make the prefix now, offline, so the first real run isn't slow and silent
    if rc: warn(f"wineboot ended with status {rc}; the prefix may still be fine (winecask run {name} winecfg)")


def cmd_run(a):
    o, a = parse_args(a, *RUN_FLAGS)
    if len(a) < 2: die("usage: winecask run [options] NAME PROGRAM.exe|COMMAND [args]   (winecask run --help lists the options)")
    name = check_name(a[0])
    cfg = with_overrides(load_conf(name), o)
    cmd, files, dirs = target_shares(a[1], want_dir(o, cfg["dir"]))
    sys.exit(prefix_run(name, "run", cmd + a[2:], o, files, dirs, cfg=cfg))


def cmd_launch(a):
    o, a = parse_args(a, *RUN_FLAGS)
    if len(a) < 2: die("usage: winecask launch [options] NAME PROGRAM [args]   (a program saved with 'winecask program'; args given here replace the saved ones)")
    name = check_name(a[0])
    cfg = load_conf(name)
    prog = cfg["programs"].get(a[1])
    if not prog: die(f"no program '{a[1]}' in {name} (winecask program {name} list)")
    cmd, files, dirs = target_shares(prog["exe"], want_dir(o, prog["dir"] == "1" or cfg["dir"]))
    sys.exit(prefix_run(name, "run", cmd + (a[2:] or shlex.split(prog["args"])), o, files, dirs, cfg=with_overrides(program_cfg(cfg, prog), o)))


def wine_path(p):
    return "Z:" + p.replace("/", "\\")


def cmd_open(a):
    o, a = parse_args(a, *RUN_FLAGS)
    if len(a) < 2: die("usage: winecask open [options] NAME PROGRAM [FILE]   (a saved program opens a file of yours; without a file it starts like launch)")
    name = check_name(a[0])
    cfg = load_conf(name)
    prog = cfg["programs"].get(a[1])
    if not prog: die(f"no program '{a[1]}' in {name} (winecask program {name} list)")
    docs = [os.path.abspath(f) for f in a[2:]]
    for f in docs:
        if not os.path.isfile(f): die(f"no such file: {f}")
    cmd, files, dirs = target_shares(prog["exe"], want_dir(o, prog["dir"] == "1" or cfg["dir"]))
    args = [wine_path(f) for f in docs] or shlex.split(prog["args"])
    sys.exit(prefix_run(name, "run", cmd + args, o, files, dirs, cfg=with_overrides(program_cfg(cfg, prog), o), docs=docs))


def cmd_install(a):
    o, a = parse_args(a, ("--net", "--dry-run", "--dir", "--no-wait"))
    if len(a) < 2: die("usage: winecask install [--net] [--dir] NAME SETUP.exe|.msi [args]")
    name = check_name(a[0])
    if not os.path.isfile(a[1]): die(f"no such file: {a[1]}")
    cmd, files, dirs = target_shares(a[1], o.get("--dir"))
    if dirs: warn(f"the installer can see the whole folder {dirs[0]}; it is never changed")
    sys.exit(prefix_run(name, "install", cmd + a[2:], o, files, dirs))


def dir_undo(name, yes):
    stamps = undo_stamps(name)
    if not stamps: print("nothing to undo"); return
    if any(r["name"] == name for r in find_runs()): die(f"{name} is running; stop it first (winecask stop {name})")
    b = f"{undo_root(name)}/{stamps[-1]}"; todo = []
    for k in sorted(k for k in os.listdir(b) if not k.endswith(".replaced")):
        with open(f"{b}/{k}/path") as f: folder = f.read().strip()
        here = f"{overlay_root(name)}/{k}"
        if os.path.exists(here) and overlay_changes(f"{here}/upper")[:2] != (0, 0): die(f"{folder}: the program saved new files since the copy; copy or discard those first")
        todo.append((k, folder, here))
    if not confirm(f"undo the last copy: put the replaced files back in {len(todo)} program folder(s), remove the files it added, and keep the saved files in the prefix again?", yes): die("not undone")
    back = removed = 0
    for k, folder, here in todo:
        up = f"{b}/{k}/upper"
        for root, _, fs in os.walk(up):
            for f in fs:
                src = os.path.join(root, f)
                if not stat.S_ISREG(os.lstat(src).st_mode): continue
                rel = os.path.relpath(src, up); dest = os.path.join(folder, rel); old = os.path.join(b, f"{k}.replaced", rel)
                if os.path.isfile(old): shutil.copy2(old, dest); back += 1
                else:
                    try: os.unlink(dest); removed += 1
                    except OSError: pass
        rmtree_force(here); os.makedirs(overlay_root(name), mode=0o700, exist_ok=True); os.rename(f"{b}/{k}", here)
    rmtree_force(b)
    print(f"undone: {back} replaced file(s) put back, {removed} copied file(s) removed; the saved files are in the prefix again")


def cmd_dir(a):
    usage = "usage: winecask dir [--yes] NAME list | recover [FOLDER] | clear [FOLDER] | undo   (what programs saved in their own folders through --dir; recover copies the saved files into the real folder and keeps what it replaced for a few minutes, undo reverts the last recover, clear discards them; nothing else touches the originals)"
    o, a = parse_args(a, ("--yes",))
    if len(a) < 2 or a[1] not in ("list", "recover", "clear", "undo") or len(a) > (2 if a[1] in ("list", "undo") else 3): die(usage)
    name = check_name(a[0]); load_conf(name); purge_undo(name)
    if a[1] == "undo": dir_undo(name, o.get("--yes")); return
    found = overlay_folders(name)
    if a[1] == "list":
        for x in found:
            print(overlay_line(x))
            for n in x["names"][:20]: print(f"    {n}")
            if len(x["names"]) > 20: print(f"    ... and {len(x['names']) - 20} more")
        if not found: print("no saved changes in program folders")
        u = undo_info(name)
        if u: print(f"last copy can be undone until {time.strftime('%H:%M', time.localtime(u['until']))}: {u['files']} file(s) copied, {u['replaced']} replaced (winecask dir {name} undo)")
        return
    if len(a) == 3: found = [x for x in found if x["folder"] == os.path.abspath(a[2])]
    if not found: print("nothing to forget"); return
    if any(r["name"] == name for r in find_runs()): die(f"{name} is running; stop it first (winecask stop {name})")
    if a[1] == "recover":
        n = sum(x["files"] for x in found); bundle = f"{undo_root(name)}/{int(time.time())}"
        if not confirm(f"copy {n} saved file(s) into {len(found)} real program folder(s), overwriting files of the same name (they are kept for {UNDO_MINUTES} minutes, winecask dir {name} undo), then forget the saved changes?", o.get("--yes")): die("not copied")
        for x in found:
            up = f"{x['dir']}/upper"; key = os.path.basename(x["dir"])
            for root, _, fs in os.walk(up):
                for f in fs:
                    src = os.path.join(root, f)
                    if not stat.S_ISREG(os.lstat(src).st_mode): continue
                    rel = os.path.relpath(src, up); dest = os.path.join(x["folder"], rel)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    if os.path.isfile(dest):
                        keep = f"{bundle}/{key}.replaced/{rel}"; os.makedirs(os.path.dirname(keep), exist_ok=True); shutil.copy2(dest, keep)
                    shutil.copy2(src, dest)
            if x["gone"]: warn(f"{x['folder']}: {x['gone']} deleted file(s) were not deleted in the real folder")
            os.makedirs(bundle, exist_ok=True); os.rename(x["dir"], f"{bundle}/{key}")
        print(f"recovered {n} file(s)"); print(f"undo within {UNDO_MINUTES} minutes: winecask dir {name} undo"); return
    if not confirm(f"discard the saved changes of {len(found)} program folder(s) of {name}?", o.get("--yes")): die("not deleted")
    for x in found: rmtree_force(x["dir"])
    print(f"forgot {len(found)} program folder(s)")


UNINSTALL_KEY = re.compile(r"\[Software\\\\(?:Wow6432Node\\\\)?Microsoft\\\\Windows\\\\CurrentVersion\\\\Uninstall\\\\(.+?)\](?: \d+)?$", re.I)
REG_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"="((?:[^"\\]|\\.)*)"$')
REG_DWORD = re.compile(r'"((?:[^"\\]|\\.)*)"=dword:([0-9a-fA-F]{8})$')


def reg_unescape(s):
    return re.sub(r"\\x([0-9a-fA-F]{4})|\\(.)", lambda m: chr(int(m[1], 16)) if m[1] else m[2], s)


def uninstall_entries(name):
    """{key: {value name: value}} of the Uninstall keys in this prefix's registry files; Wine is not started."""
    found = {}
    for f in ("system.reg", "user.reg"):
        try:
            with open(f"{private_home(name)}/.wine/{f}", errors="replace") as fh: lines = fh.read().splitlines()
        except OSError: continue
        cur = None
        for line in lines:
            m = UNINSTALL_KEY.match(line)
            if m: cur = found.setdefault(reg_unescape(m[1]), {})
            elif line.startswith("["): cur = None
            elif cur is not None:
                s, d = REG_STRING.match(line), REG_DWORD.match(line)
                if s: cur[reg_unescape(s[1])] = reg_unescape(s[2])
                elif d: cur[reg_unescape(d[1])] = int(d[2], 16)
    return found


def installed_programs(name):
    """[(key, name)] of the programs that registered an uninstaller in this prefix, by name."""
    return sorted(((k, v["DisplayName"]) for k, v in uninstall_entries(name).items() if v.get("DisplayName") and v.get("UninstallString") and not v.get("SystemComponent")), key=lambda x: (x[1].lower(), x[0]))


def installed_exe(entry):
    """The program file an installed program's DisplayIcon points at, or "" when it names none (or only its uninstaller)."""
    v = entry.get("DisplayIcon", "").strip()
    v = v[1:].split('"')[0] if v.startswith('"') else re.sub(r",-?\d+$", "", v)
    return v if v.lower().endswith(".exe") and not re.search(r"unins", re.split(r"[\\/]", v)[-1].lower()) else ""


def program_name(s):
    return re.sub(r"[^A-Za-z0-9._-]", "-", s)[:48].lstrip("-._") or "program"


def cmd_uninstall(a):
    o, a = parse_args(a, ("--dry-run",))
    if len(a) not in (1, 2): die("usage: winecask uninstall [--dry-run] NAME [KEY]   (no KEY lists what is installed: key, then name)")
    name = check_name(a[0]); load_conf(name)
    progs = installed_programs(name)
    if len(a) == 1:
        if not progs: warn(f"no installed programs registered in {name}")
        for k, n in progs: print(f"{k}\t{n}")
        return
    if a[1] not in {k for k, _ in progs}: die(f"no installed program with key '{a[1]}' in {name} (winecask uninstall {name} lists them)")
    sys.exit(prefix_run(name, "install", ["uninstaller", "--remove", a[1]], o))


def cmd_tricks(a):
    o, a = parse_args(a, ("--dry-run",))
    if not a: die("usage: winecask tricks NAME [VERB...]   (e.g. vcrun2022 corefonts; no verb opens the winetricks window)")
    name = check_name(a[0])
    wt = winetricks_path()
    if not wt: die("winetricks not found: winecask winetricks install (or install the package), then try again")
    if len(a) == 1 and not (shutil.which("zenity") or shutil.which("kdialog")): die("the winetricks window needs zenity or kdialog installed")
    cfg = load_conf(name)
    if len(a) == 1 and cfg["display"] == "auto": cfg["display"] = "both"      # winetricks opens its window only when DISPLAY is set
    wine, share = need_wine(cfg)
    # the sandbox home is empty, so a private copy has to be bound in
    sys.exit(run_sandbox(name, cfg, "tricks", [wt] + a[1:], o, wine=wine, share=share, files=[wt] if wt.startswith(DATA + "/") else ()))


def cmd_winetricks(a):
    if a in (["install"], ["update"]): print(f"winetricks saved to {tilde(winetricks_install())} (downloaded over https, not checked against a checksum)")
    elif a == ["remove"]:
        p = f"{DATA}/winetricks"
        if os.path.isfile(p): os.unlink(p); print(f"removed {tilde(p)}")
        else: print("no private winetricks")
    else: die("usage: winecask winetricks install | update | remove   (a private copy of the winetricks script, so no distro package and no system Wine)")


DESKTOP_MIMES = "application/x-ms-dos-executable;application/x-msdownload;application/x-msi;application/vnd.microsoft.portable-executable;"


def desktop_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "applications")


def desktop_quote(s):
    """One Exec argument per the Desktop Entry spec (reserved chars -> double quotes, then backslash escapes)."""
    s = s.replace("%", "%%")
    if not s or any(c in s for c in ' \t\n"\'\\><~|&;$*?#()`'):
        s = '"' + "".join("\\" + c if c in '"`$\\' else c for c in s) + '"'
    return s


def desktop_text(name, script):
    ex = f"{desktop_quote(sys.executable)} {desktop_quote(script)} run {desktop_quote(name)} %f".replace("\\", "\\\\")   # the key's own string escaping
    return (f"[Desktop Entry]\nType=Application\nName=winecask: {name}\nComment=Run Windows programs in the {name} sandbox\n"
            f"Exec={ex}\nTerminal=false\nNoDisplay=true\nCategories=Utility;\nMimeType={DESKTOP_MIMES}\nStartupNotify=true\n")


def cmd_desktop(a):
    o, a = parse_args(a, ("--remove", "--default", "--dry-run"))
    if len(a) != 1: die("usage: winecask desktop [--default] [--remove] [--dry-run] NAME   (menu entry that opens .exe/.msi in the prefix)")
    name = check_name(a[0])
    if not os.path.exists(conf_path(name)): die(f"no prefix '{name}' (winecask create {name})")
    path = os.path.join(desktop_dir(), f"winecask-{name}.desktop")
    if o.get("--remove"):
        if os.path.exists(path): os.unlink(path); print(f"removed {tilde(path)}")
        if shutil.which("update-desktop-database"): subprocess.run(["update-desktop-database", desktop_dir()], check=False)
        return
    text = desktop_text(name, os.path.realpath(__file__))
    if o.get("--dry-run"): print(f"# {path}\n{text}", end=""); return
    os.makedirs(desktop_dir(), exist_ok=True)
    write_atomic(path, text)
    print(f"wrote {tilde(path)}")
    if shutil.which("update-desktop-database"): subprocess.run(["update-desktop-database", desktop_dir()], check=False)
    if o.get("--default"):
        if not shutil.which("xdg-mime"): warn("xdg-mime not found: set the default app for .exe in your file manager")
        else:
            for m in DESKTOP_MIMES.strip(";").split(";"): subprocess.run(["xdg-mime", "default", os.path.basename(path), m], check=False)
            print(f".exe/.msi now open with {name}")
    else: print(f"to make double-click use it: winecask desktop --default {name}")


def menu_path(name, prog):
    return os.path.join(desktop_dir(), f"winecask-{name}--{prog}.desktop")


def icon_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "icons", "hicolor")


def icon_files(name, prog):
    return glob.glob(f"{icon_dir()}/*/apps/winecask-{name}--{prog}.png")


def host_exe(name, exe):
    """Where a saved program's file is on the host: a C: path is looked up in the prefix, ignoring case like Windows does; None if it is not there."""
    m = re.match(r"[Cc]:[\\/](.*)", exe)
    if not m: return exe if os.path.isfile(exe) else None
    cur = f"{private_home(name)}/.wine/drive_c"
    for part in re.split(r"[\\/]+", m[1]):
        try: hit = next((e for e in os.listdir(cur) if e.lower() == part.lower()), None)
        except OSError: return None
        if hit is None: return None
        cur = f"{cur}/{hit}"
    return cur if os.path.isfile(cur) else None


def install_icon(name, prog, exe):
    """Pulls the program's own icon out of its .exe (needs icoutils) into the user's icon theme; returns (icon name, why it is the generic "wine" one or "")."""
    src = host_exe(name, exe)
    if not src: return "wine", f"{exe} was not found on this computer or in the prefix"
    if not (shutil.which("wrestool") and shutil.which("icotool")): return "wine", "wrestool and icotool are missing (install icoutils)"
    with tempfile.TemporaryDirectory() as tmp:
        run = lambda *c: subprocess.run(c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode
        run("wrestool", "-x", "-t", "14", "-o", tmp, src)
        icos = sorted(glob.glob(f"{tmp}/*.ico"))
        if not icos: return "wine", f"{os.path.basename(src)} has no icon wrestool can read"
        if run("icotool", "-x", "-o", tmp, icos[0]): return "wine", "icotool could not convert its icon"
        sized = [(int(m[1]), f) for f in glob.glob(f"{tmp}/*.png") if (m := re.search(r"_(\d+)x\d+x\d+\.png$", f)) and int(m[1]) <= 256]
        if not sized: return "wine", "its icon has no size up to 256 pixels"
        size, png = max(sized)
        dest = f"{icon_dir()}/{size}x{size}/apps/winecask-{name}--{prog}.png"
        os.makedirs(os.path.dirname(dest), exist_ok=True); shutil.copyfile(png, dest)
    if shutil.which("gtk-update-icon-cache"): subprocess.run(["gtk-update-icon-cache", "-q", "-t", icon_dir()], check=False)
    return f"winecask-{name}--{prog}", ""


def program_desktop_text(name, prog, script, icon="wine", category="", mimes=()):
    ex = f"{desktop_quote(sys.executable)} {desktop_quote(script)} open {desktop_quote(name)} {desktop_quote(prog)} %f".replace("\\", "\\\\")
    cat = PROGRAM_CATEGORIES.get(category, "X-Wine")
    cats = f"Categories={cat};\n" if cat else ""
    types = f"MimeType={';'.join(mimes)};\n" if mimes else ""
    return f"[Desktop Entry]\nType=Application\nName={prog}\nComment=Runs in the {name} sandbox\nExec={ex}\nIcon={icon}\nTerminal=false\n{cats}{types}StartupNotify=true\n"


def class_entries(name):
    out = {}
    for f in ("system.reg", "user.reg"):
        try: fh = open(f"{private_home(name)}/.wine/{f}", errors="replace")
        except OSError: continue
        with fh:
            cur = None
            for line in fh:
                if line.startswith("["):
                    m = re.match(r"\[Software\\\\Classes\\\\(.+?)\](?: \d+)?\s*$", line, re.I)
                    k = m[1].replace("\\\\", "\\").lower() if m else ""
                    keep = k.endswith("\\shell\\open\\command") or (k.startswith(".") and "\\" not in k)
                    cur = out.setdefault(k, {}) if keep else None
                elif cur is not None:
                    m = re.match(r'(@|"[^"]+")="(.*)"\s*$', line)
                    if m: cur["" if m[1] == "@" else m[1][1:-1]] = re.sub(r"\\(.)", r"\1", m[2])
    return out


def host_mimes():
    dirs = [os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    best = {}
    for d in dirs:
        try: fh = open(f"{d}/mime/globs2", errors="replace")
        except OSError: continue
        with fh:
            for line in fh:
                w, _, rest = line.partition(":")
                t, _, g = rest.strip().partition(":")
                g = g.split(":")[0].lower()
                if w.isdigit() and g.startswith("*.") and int(w) > best.get(g[1:], (-1,))[0]: best[g[1:]] = (int(w), t)
    return {e: v[1] for e, v in best.items()}


def prefix_mimes(name, exe):
    keys = class_entries(name)
    drive = f"{private_home(name)}/.wine/drive_c/".lower()

    def plain(p):
        p = p.lower().replace("\\", "/")
        if p.startswith(drive): p = "c:/" + p[len(drive):]
        return re.sub(r"^(c:/windows)/(?:system32|syswow64)/", r"\1/", p)      # Wine keeps notepad in both folders
    want = plain(exe)

    def opens(cmd):
        m = re.match(r'\s*(?:"([^"]*)"|(\S+))', cmd)
        got = plain((m[1] or m[2]) if m else "")
        return got == want or ("/" not in want and got.rsplit("/", 1)[-1] in (want, want + ".exe"))
    # only the open verb: the print and edit verbs name the same programs
    ids = {k.split("\\")[0] for k, v in keys.items() if k.endswith("\\shell\\open\\command") and opens(v.get("", ""))}
    found, system = set(), None
    for k, v in keys.items():
        if not k.startswith(".") or v.get("", "").lower() not in ids: continue
        t = v.get("Content Type", "").lower()
        if "/" not in t:
            system = host_mimes() if system is None else system
            t = system.get(k, "")
        if t: found.add(t)
    return sorted(found)


def drop_menu_entry(name, prog):
    path = menu_path(name, prog)
    for f in icon_files(name, prog): os.unlink(f)
    if not os.path.exists(path): return None
    os.unlink(path)
    if shutil.which("update-desktop-database"): subprocess.run(["update-desktop-database", desktop_dir()], check=False)
    return path


def cmd_menu(a):
    o, a = parse_args(a, ("--remove", "--dry-run"))
    if len(a) != 2: die("usage: winecask menu [--remove] [--dry-run] NAME PROGRAM   (application menu entry for a saved program, see 'winecask program')")
    name = check_name(a[0]); cfg = load_conf(name)
    if o.get("--remove"):
        gone = drop_menu_entry(name, a[1])
        if gone: print(f"removed {tilde(gone)}")
        return
    if a[1] not in cfg["programs"]: die(f"no program '{a[1]}' in {name} (winecask program {name} list)")
    path, script = menu_path(name, a[1]), os.path.realpath(__file__)
    cat = cfg["programs"][a[1]]["category"]
    mimes = prefix_mimes(name, cfg["programs"][a[1]]["exe"])
    if o.get("--dry-run"): print(f"# {path}\n{program_desktop_text(name, a[1], script, category=cat, mimes=mimes)}", end=""); return
    icon, why = install_icon(name, a[1], cfg["programs"][a[1]]["exe"])
    text = program_desktop_text(name, a[1], script, icon, cat, mimes)
    os.makedirs(desktop_dir(), exist_ok=True)
    write_atomic(path, text)
    print(f"wrote {tilde(path)}")
    if mimes: print(f"Open With for: {', '.join(mimes)}")
    if why: print(f"generic icon: {why}")
    if shutil.which("update-desktop-database"): subprocess.run(["update-desktop-database", desktop_dir()], check=False)


def app_desktop_text(script):
    ex = f"{desktop_quote(sys.executable)} {desktop_quote(script)} gui".replace("\\", "\\\\")
    return (f"[Desktop Entry]\nType=Application\nName=winecask\nComment=Run Windows programs with Wine in a bubblewrap sandbox\nExec={ex}\nIcon=wine\n"
            f"Terminal=false\nCategories=Game;Emulator;\nStartupWMClass={APP_ID}\nStartupNotify=true\n")


def cmd_self_install(a):
    o, a = parse_args(a, ("--remove", "--dry-run"))
    if a: die("usage: winecask self-install [--remove] [--dry-run]   (copies winecask to ~/.local/bin and adds the GUI to the application menu)")
    dest = f"{HOME}/.local/bin/winecask"
    entry = os.path.join(desktop_dir(), f"{APP_ID}.desktop")
    src = os.path.realpath(__file__)
    if o.get("--remove"):
        for p in (dest, entry):
            if os.path.lexists(p): os.unlink(p); print(f"removed {tilde(p)}")
    else:
        text = app_desktop_text(dest)
        if o.get("--dry-run"): print(f"copy {src} to {dest}\n# {entry}\n{text}", end=""); return
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.realpath(dest) != src:
            shutil.copyfile(src, dest + ".new"); os.chmod(dest + ".new", 0o755); os.replace(dest + ".new", dest)
        os.makedirs(desktop_dir(), exist_ok=True)
        write_atomic(entry, text)
        print(f"copied winecask to {tilde(dest)}\nadded winecask to the application menu ({tilde(entry)})")
        if os.path.dirname(dest) not in os.environ.get("PATH", "").split(":"): print(f"{tilde(os.path.dirname(dest))} is not on your PATH; the menu entry works without it")
    if shutil.which("update-desktop-database"): subprocess.run(["update-desktop-database", desktop_dir()], check=False)


def cmd_shell(a):
    o, a = parse_args(a, ("--dry-run", "--net"), ("--profile",))
    if len(a) != 1: die("usage: winecask shell [--profile install|run|tricks] [--net] NAME   (a shell inside the sandbox, to look around)")
    name = check_name(a[0])
    profile = o.get("--profile", "run")
    if profile not in PROFILES: die(f"profile: one of {', '.join(PROFILES)}")
    cfg = load_conf(name)
    wine, share = resolve_runner(cfg["runner"])
    sys.exit(run_sandbox(name, cfg, profile, [SH], o, wine=wine, share=share, wait=False))


def workdir_on_host(name, w):
    """Where a workdir is on the host: paths under the home are in the private home."""
    w = HOME + w[1:] if w.startswith("~") else w
    return private_home(name) + w[len(HOME):] if w == HOME or w.startswith(HOME + "/") else w


def cmd_clone(a):
    if len(a) != 2: die("usage: winecask clone NAME NEW   (copies the settings, saved programs and the Wine prefix under a new name; saved changes of program folders stay behind)")
    name, new = check_name(a[0]), check_name(a[1])
    cfg = load_conf(name)
    die_if_taken(new)
    need_stopped(name)
    # a socket or pipe in the home would hang or fail the copy
    plain = lambda src, dst: shutil.copy2(src, dst) if stat.S_ISREG(os.lstat(src).st_mode) else None
    try:
        if os.path.isdir(private_home(name)): shutil.copytree(private_home(name), private_home(new), symlinks=True, copy_function=plain)
        ensure_prefix(new)
        save_conf(new, cfg)
    except BaseException:
        rmtree_force(prefix_root(new))
        if os.path.exists(conf_path(new)): os.unlink(conf_path(new))
        raise
    print(f"{new}: copy of {name}, prefix {tilde(private_home(new))}/.wine, settings {tilde(conf_path(new))}")


def cmd_env(a):
    if not a or len(a) > 2: die("usage: winecask env NAME [KEY=VALUE | -KEY]   (no argument lists; -KEY removes one)")
    name = check_name(a[0])
    cfg = load_conf(name)
    if len(a) == 2:
        err = set_value(cfg, "setenv", a[1])
        if err: die(err)
        save_conf(name, cfg)
    print("\n".join(cfg["setenv"]))


def cmd_program(a):
    usage = "usage: winecask program NAME list | add PROG EXE [ARGS...] | set PROG args|workdir|dir|env|share|share_ro VALUE | set PROG net|gpu|sound|hidraw|usb|webcam|print|dxvk|vkd3d|mangohud|gamemode 0|1|default | set PROG display|sync|winver|winedebug VALUE|default | set PROG category other|game|utility|office|graphics|audiovideo|development|network|education|system|default | remove PROG | import KEY"
    if len(a) < 2: die(usage)
    name = check_name(a[0]); verb, rest = a[1], a[2:]
    cfg = load_conf(name)
    if verb == "list" and not rest:
        print("\n".join(program_lines(cfg))); return
    if verb == "add" and len(rest) >= 2:
        err = set_program(cfg, rest[0], "exe", rest[1]) or set_program(cfg, rest[0], "args", shlex.join(rest[2:]))
    elif verb == "set" and len(rest) >= 3:
        err = None if rest[0] in cfg["programs"] else f"no program '{rest[0]}' (winecask program {name} list)"
        err = err or set_program(cfg, rest[0], rest[1], " ".join(rest[2:]))
    elif verb == "remove" and len(rest) == 1:
        err = None if cfg["programs"].pop(rest[0], None) else f"no program '{rest[0]}'"
        if not err: drop_menu_entry(name, rest[0])
    elif verb == "import" and len(rest) == 1:
        title = dict(installed_programs(name)).get(rest[0])
        if not title: die(f"no installed program with key '{rest[0]}' in {name} (winecask uninstall {name} lists them)")
        exe = installed_exe(uninstall_entries(name)[rest[0]])
        if not exe: die(f"'{title}' did not record which file starts it; use: winecask program {name} add PROG EXE")
        prog = program_name(title)
        if prog in cfg["programs"]: die(f"'{prog}' is already saved in {name}")
        err = set_program(cfg, prog, "exe", exe)
        if not err: print(prog)
    else: die(usage)
    if err: die(err)
    save_conf(name, cfg)
    if verb == "set" and rest[1] in ("share", "share_ro") and not rest[2].startswith("-") and not os.path.isdir(os.path.expanduser(rest[2])): warn(f"{rest[2]} does not exist (yet); bubblewrap fails while a shared folder is missing")
    if verb == "set" and rest[1] == "category" and os.path.exists(menu_path(name, rest[0])): cmd_menu([name, rest[0]])


def cmd_fonts(a):
    if not a: die("usage: winecask fonts NAME [FILE|FAMILY...]   (copies font files, or every font of a family such as DejaVu, into the prefix; no argument lists them)")
    name = check_name(a[0]); load_conf(name)
    drive = f"{private_home(name)}/.wine/drive_c"
    dest = f"{drive}/windows/Fonts"
    if not os.path.isdir(drive): die(f"the prefix of {name} isn't made yet (winecask run {name} winecfg)")
    if len(a) == 1:
        print("\n".join(sorted(os.listdir(dest))) if os.path.isdir(dest) else ""); return
    n = 0
    for q in a[1:]:
        found = host_fonts(q)
        if not found: warn(f"{q}: no such font file or family on this computer")
        os.makedirs(dest, exist_ok=True)
        for src in found: shutil.copyfile(src, f"{dest}/{os.path.basename(src)}"); n += 1
    print(f"copied {n} font file(s) into the prefix")
    if not n: sys.exit(1)


def default_for_exe(entry):
    if not shutil.which("xdg-mime"): return False
    r = subprocess.run(["xdg-mime", "query", "default", "application/x-ms-dos-executable"], capture_output=True, text=True, check=False)
    return r.stdout.strip() == entry


def move_menu_entries(name, new, cfg):
    """Re-points the application menu entries (one per saved program, and the .exe opener) at the new name, keeping each program's icon."""
    script = os.path.realpath(__file__)
    for prog, p in cfg["programs"].items():
        old = menu_path(name, prog)
        if not os.path.exists(old): continue
        icons = icon_files(name, prog)
        for f in icons: os.rename(f, os.path.join(os.path.dirname(f), f"winecask-{new}--{prog}.png"))
        write_atomic(menu_path(new, prog), program_desktop_text(new, prog, script, f"winecask-{new}--{prog}" if icons else "wine", p["category"], prefix_mimes(new, p["exe"])))
        os.unlink(old)
    old, path = os.path.join(desktop_dir(), f"winecask-{name}.desktop"), os.path.join(desktop_dir(), f"winecask-{new}.desktop")
    if os.path.exists(old):
        was_default = default_for_exe(os.path.basename(old))
        write_atomic(path, desktop_text(new, script)); os.unlink(old)
        if was_default: subprocess.run(["xdg-mime", "default", os.path.basename(path), *DESKTOP_MIMES.strip(";").split(";")], check=False)
    if shutil.which("update-desktop-database"): subprocess.run(["update-desktop-database", desktop_dir()], check=False)
    if shutil.which("gtk-update-icon-cache") and os.path.isdir(icon_dir()): subprocess.run(["gtk-update-icon-cache", "-q", "-t", icon_dir()], check=False)


def cmd_rename(a):
    if len(a) != 2: die("usage: winecask rename NAME NEW   (moves the prefix and its settings to a new name and re-points its menu entries; stop its programs first)")
    name, new = check_name(a[0]), check_name(a[1])
    cfg = load_conf(name)
    if name == new: die("that is already its name")
    die_if_taken(new)
    need_stopped(name)
    moved = os.path.isdir(prefix_root(name))
    if moved: os.rename(prefix_root(name), prefix_root(new))
    try:
        save_conf(new, cfg)
        os.unlink(conf_path(name))
    except BaseException:
        if os.path.exists(conf_path(new)): os.unlink(conf_path(new))
        if moved: os.rename(prefix_root(new), prefix_root(name))
        raise
    try: move_menu_entries(name, new, cfg)
    except OSError as e: warn(f"the menu entries still name {name}: {e}; winecask menu --remove {name} PROGRAM, then winecask menu {new} PROGRAM")
    print(f"{name} is now {new}")


def cmd_ps(a):
    if len(a) > 1: die("usage: winecask ps [NAME]   (the programs running in winecask sandboxes now)")
    name = check_name(a[0]) if a else None
    runs = [r for r in find_runs() if name in (None, r["name"])]
    if not runs: print("nothing is running"); return
    print(f"{'PREFIX':<20} {'PID':<8} {'RUNNING':<10} PROGRAM")
    for r in runs: print(f"{r['name']:<20} {r['pid']:<8} {fmt_age(r['age']):<10} {r['label']}")


def cmd_stop(a):
    usage = "usage: winecask stop NAME | --all | --pid PID   (asks the programs to quit, then kills what is left; unsaved work is lost)"
    o, a = parse_args(a, ("--all",), ("--pid",))
    try: pid = int(o["--pid"]) if "--pid" in o else None
    except ValueError: die(usage)
    if bool(o.get("--all")) + (pid is not None) + len(a) != 1: die(usage)
    name = check_name(a[0]) if a else None
    runs = [r for r in find_runs() if o.get("--all") or r["name"] == name or r["pid"] == pid]
    if not runs: print("nothing to stop"); return
    stop_runs(runs)
    for r in runs: print(f"stopped {r['name']}: {r['label']}")


def cmd_set(a):
    if len(a) < 3: die("usage: winecask set NAME KEY VALUE   (winecask show NAME lists the keys)")
    name = check_name(a[0])
    cfg = load_conf(name)
    err = set_value(cfg, a[1], " ".join(a[2:]))
    if err: die(err)
    if a[1] in ("share", "share_ro") and not a[2].startswith("-") and not os.path.isdir(os.path.expanduser(a[2])): warn(f"{a[2]} does not exist (yet); bubblewrap fails while a shared folder is missing")
    if a[1] == "workdir" and cfg["workdir"] and not os.path.isdir(workdir_on_host(name, cfg["workdir"])): warn(f"{cfg['workdir']} does not exist (yet); bubblewrap fails while the start folder is missing")
    if a[1] == "webcam" and cfg["webcam"]: warn("webcam=1 lets this prefix use every video device (webcams, capture cards)")
    if a[1] == "print" and cfg["print"]: warn("print=1 gives this prefix your CUPS socket: it can print and see print jobs")
    if a[1] == "hidraw" and cfg["hidraw"]: warn("hidraw=1 also lets this prefix read every raw keyboard and mouse; use it only for games you trust")
    save_conf(name, cfg)


def cmd_show(a):
    o, a = parse_args(a, (), ("--profile",))
    if len(a) != 1: die("usage: winecask show [--profile install|run|tricks] NAME")
    name = check_name(a[0])
    cfg = load_conf(name)
    profile = o.get("--profile", "run")
    if profile not in PROFILES: die(f"profile: one of {', '.join(PROFILES)}")
    wine, share = resolve_runner(cfg["runner"])
    print(f"{name}  private home {tilde(private_home(name))}")
    print(f"  runner         {cfg['runner'] or '(wine from PATH)'} -> {wine or 'NOT FOUND'}")
    for k in SCALARS: print(f"  {k:<14} {int(cfg[k])}")
    for k in TEXTS:
        if k != "runner" and cfg[k]: print(f"  {k:<14} {cfg[k]}")
    for k in LISTS:
        for v in cfg[k]: print(f"  {k:<14} {v}")
    if cfg["programs"]: print("  programs\n" + "\n".join(f"    {l}" for l in program_lines(cfg)))
    host = host_info(bus_dest=run_path(name, "bus")); host["wineserver"] = wineserver_for(wine) if wine else None
    print(f"  dir overlay    {'yes: --dir makes the program folder writable, the original stays unchanged' if host['overlay'] else 'no (needs bubblewrap 0.11): --dir shares the folder read-only'}")
    for x in overlay_folders(name): print(f"    {overlay_line(x)}")
    argv, notes = sandbox(name, cfg, profile, [wine or "wine", "WINE-ARGS"], host=host, wine=wine, runner_share=share, pre=cfg["pre_launch"] if profile == "run" else None)
    print(f"\nprofile {profile}: {PROFILES[profile]['doc']}")
    print(shlex.join(argv))
    for n in notes: warn(n)


def cmd_list(a):
    try: names = sorted(f[:-5] for f in os.listdir(CONF) if f.endswith(".conf"))
    except OSError: names = []
    if not names: print("no prefixes yet: winecask create NAME"); return
    running = {r["name"] for r in find_runs()}
    for n in names:
        cfg = parse_conf(conf_path(n))
        state = "running" if n in running else "prefix ready" if os.path.isdir(private_home(n) + "/.wine") else "prefix not made yet"
        print(f"{n:<20} {state:<20} runner {cfg['runner'] or '(PATH)'}")


def cmd_diagnose(a):
    o, a = parse_args(a, ("--run", "--loaded"))
    run, loaded = o.get("--run"), o.get("--loaded")
    if run and len(a) < 2 or not run and len(a) > 1: die("usage: winecask diagnose [--loaded] [LOGFILE]  |  winecask diagnose --run [--loaded] NAME PROGRAM [args]   (--run starts the program once with a debug log; close it to see what failed; --loaded also lists the system libraries it really loaded, from an LD_DEBUG=libs log, which is big; no file: read the log from standard input)")
    if run:
        check_name(a[0]); pre = missing_imports(a[0], a[1]); fd, path = tempfile.mkstemp(prefix=f"winecask-{a[0]}-", suffix=".log")
        print(f"running {a[1]} with a debug log; close it when done (winecask stop {a[0]} if it hangs)", flush=True)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(diagnose_header(a[0])) + "\n"); f.flush()
            try: subprocess.run([sys.executable, os.path.realpath(__file__), "launch", "--debug", "+loaddll,+timestamp,warn+module,err+all", *(["--env", "LD_DEBUG=libs"] if loaded else []), *a], stdout=f, stderr=subprocess.STDOUT)
            except KeyboardInterrupt: pass
        a = [path]; print(f"log: {tilde(path)}")
    try:
        with (open(a[0], errors="replace") if a else sys.stdin) as f: text = f.read()
    except OSError as e: die(f"can't read {a[0]}: {e}")
    rows = diagnose_report(text, package_manager())
    if run: known = {r.lower().split(": ")[0].split(" (")[0] for r in rows}; rows = [r for r in pre if r.lower().split(": ")[0].split(" (")[0] not in known] + rows
    if loaded: rows += loaded_report(text, package_manager()) or ["no LD_DEBUG=libs lines in this log; make one with: winecask diagnose --run --loaded NAME PROGRAM"]
    if not rows and run: print("nothing recognised as a problem in the log"); return
    if not rows: die("nothing recognised in that log; make one with: winecask diagnose --run NAME PROGRAM")
    print("\n".join(rows))


def need_stopped(name):
    if any(r["name"] == name for r in find_runs()): die(f"{name} is running; stop it first (winecask stop {name})")


def warn_unsaved_overlay(name):
    for x in overlay_folders(name):
        if x["files"] or x["gone"]: warn(f"{tilde(x['folder'])}: {files_text(x['files'])} saved by programs will be lost (copy them first: winecask dir {name} recover)")


def confirm(q, yes):
    if yes: return True
    try: return input(f"{q} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError: return False


def cmd_reset(a):
    o, a = parse_args(a, ("--yes",))
    if len(a) != 1: die("usage: winecask reset [--yes] NAME   (deletes the Wine prefix, everything saved in its private home and in program folders; settings stay)")
    name = check_name(a[0]); load_conf(name); need_stopped(name)
    warn_unsaved_overlay(name)
    if not confirm(f"delete everything in {tilde(private_home(name))} and the saved changes in program folders?", o.get("--yes")): die("not deleted")
    left = [p for p in (private_home(name), overlay_root(name), undo_root(name)) if not rmtree_force(p)]
    if left: die(f"could not delete {', '.join(tilde(p) for p in left)}")


def cmd_remove(a):
    o, a = parse_args(a, ("--yes", "--permanent"))
    if len(a) != 1: die("usage: winecask remove [--yes] [--permanent] NAME   (forget the prefix and its settings: they go to the trash, or are deleted for good with --permanent)")
    name = check_name(a[0]); load_conf(name); need_stopped(name)
    warn_unsaved_overlay(name)
    perm = o.get("--permanent")
    if not confirm(f"delete {tilde(prefix_root(name))} and the settings of {name} for good?" if perm else f"move {tilde(prefix_root(name))} and the settings of {name} to the trash?", o.get("--yes")): die("not removed")
    cfg = load_conf(name)
    if not perm:
        try:
            if os.path.lexists(prefix_root(name)): trash_path(prefix_root(name))
        except OSError as e: die(f"could not move {tilde(prefix_root(name))} to the trash ({e.strerror or e}); nothing was removed. --permanent deletes it for good")
    for prog in cfg["programs"]: drop_menu_entry(name, prog)
    if os.path.exists(os.path.join(desktop_dir(), f"winecask-{name}.desktop")): cmd_desktop(["--remove", name])
    if perm and not rmtree_force(prefix_root(name)): die(f"could not delete all of {tilde(prefix_root(name))}; the settings of {name} are kept, so remove can be run again")
    try: trash_path(conf_path(name)) if not perm else os.unlink(conf_path(name))
    except OSError as e: die(f"{tilde(prefix_root(name))} is in the trash but the settings of {name} could not be ({e.strerror or e}); remove can be run again")
    print(f"removed {name}" + ("" if perm else " (moved to the trash)"))


def cmd_runner(a):
    if a[:1] == ["list"] or not a:
        rn = list_runners()
        print("\n".join(rn) if rn else "no runners: winecask runner add wine-X.tar.xz [NAME]")
    elif a[0] == "add" and 2 <= len(a) <= 3:
        link = "://" in a[1] or (":" in a[1] and not os.path.exists(a[1]))
        print((runner_fetch if link else runner_add)(a[1], a[2] if len(a) == 3 else None))
    elif a[0] == "available":
        o, rest = parse_args(a[1:], ("--json", "--all", "--refresh"), ("--page",))
        if len(rest) > 1 or not o.get("--page", "1").isdigit() or o.get("--page") == "0": die("usage: winecask runner available [--all] [--refresh] [--page N] [--json] [SOURCE]")
        items = []
        for s in rest or RUNNER_SOURCES:
            try: items += [{**r, "source": s} for r in runner_releases(s, page=int(o.get("--page", "1")), refresh=bool(o.get("--refresh"))) if o.get("--all") or build_fits(r["name"], platform.machine())]
            except SystemExit:
                if rest: raise
        if o.get("--json"): print(json.dumps(items))
        for r in [] if o.get("--json") else items: print(f"{r['source']}:{r['name']:<54} {r['size'] >> 20:>5} MiB  {r['tag']}")
    elif a[0] == "remove":
        o, rest = parse_args(a[1:], ("--yes",))
        if len(rest) != 1: die("usage: winecask runner remove [--yes] NAME")
        name = check_name(rest[0])
        if name not in list_runners(): die(f"no runner '{name}' (winecask runner list)")
        users = runner_users(name)
        if users: die(f"runner '{name}' is used by {', '.join(users)}; change it first (winecask set NAME runner OTHER)")
        if not confirm(f"delete the Wine build {tilde(RUNNERS)}/{name}?", o.get("--yes")): die("not deleted")
        path = f"{RUNNERS}/{name}"
        if os.path.islink(path): os.unlink(path)
        else: shutil.rmtree(path)
        print(f"removed runner {name}")
    else: die("usage: winecask runner list | available [--all] [--refresh] [--page N] [SOURCE] | add ARCHIVE|URL|SOURCE:FILE [NAME] | remove [--yes] NAME")
