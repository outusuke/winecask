#| 40_runners: Which Wine a prefix uses, and unpacking a Wine build into ~/.local/share/winecask/runners.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

def wine_in(folder):
    for n in ("wine", "wine64"):
        p = f"{folder}/bin/{n}"
        if os.path.isfile(p) and os.access(p, os.X_OK): return p
    return None


def list_runners():
    try: names = sorted(os.listdir(RUNNERS))
    except OSError: return []
    return [n for n in names if not n.startswith(".") and wine_in(f"{RUNNERS}/{n}")]


def resolve_runner(setting):
    """-> (wine binary, folder to share read-only or None). Empty setting = wine from PATH. A build under your home needs sharing, because the home is hidden."""
    if not setting:
        w = shutil.which("wine") or shutil.which("wine64")
    else:
        c = os.path.expanduser(setting) if os.path.isabs(os.path.expanduser(setting)) else f"{RUNNERS}/{setting}"
        w = c if os.path.isfile(c) and os.access(c, os.X_OK) else wine_in(c)
    if not w: return None, None
    root = os.path.dirname(os.path.dirname(os.path.realpath(w))) if os.path.basename(os.path.dirname(w)) == "bin" else os.path.dirname(w)
    if (DATA + "/").startswith(root + "/"): root = os.path.dirname(os.path.realpath(w))      # never share a folder that holds the prefixes
    return w, (root if root.startswith(HOME + "/") else None)


def wine_audio_driver(wine):
    """Whether Wine's PulseAudio or ALSA driver is installed beside this wine; without one every program reports no sound card."""
    for w in dedupe([wine, os.path.realpath(wine)]):
        root = os.path.dirname(os.path.dirname(w))
        for d in (f"{root}/lib*/wine/*", f"{root}/lib*/*/wine/*", f"{root}/lib*/wine"):
            if glob.glob(f"{d}/winepulse.*") or glob.glob(f"{d}/winealsa.*"): return True
    return False


def wineserver_for(wine):
    s = os.path.join(os.path.dirname(wine), "wineserver")
    return s if os.access(s, os.X_OK) else shutil.which("wineserver")


def member_ok(m):
    """Plain files, folders and links that stay inside the folder; no devices, no absolute names, no '..'."""
    if m.name.startswith("/") or ".." in m.name.split("/"): return False
    if m.issym():
        t = os.path.normpath(os.path.join(os.path.dirname(m.name), m.linkname))
        return not os.path.isabs(m.linkname) and not t.startswith("..")
    if m.islnk():
        return not os.path.isabs(m.linkname) and ".." not in m.linkname.split("/")
    return m.isreg() or m.isdir()


def runner_add(archive, name=None):
    """Unpack a Wine build (wine-*.tar.xz, GE-Proton style folders with bin/wine) to RUNNERS/NAME. Nothing in it is run."""
    if not os.path.isfile(archive): die(f"no such file: {archive}")
    base = re.sub(r"\.(tar(\.[A-Za-z0-9]+)?|tgz|txz|tbz2?)$", "", os.path.basename(archive), flags=re.I)
    name = check_name(name or re.sub(r"[^A-Za-z0-9._-]", "-", base).strip("-._") or "wine")
    dest = f"{RUNNERS}/{name}"
    if os.path.lexists(dest): die(f"runner '{name}' exists; give another name")
    os.makedirs(RUNNERS, exist_ok=True)
    tmp = tempfile.mkdtemp(dir=RUNNERS, prefix=".unpack.")
    try:
        try:
            with tarfile.open(archive) as t:
                members = t.getmembers()
                bad = [m.name for m in members if not member_ok(m)]
                if bad: die(f"refusing {os.path.basename(archive)}: unsafe entry {bad[0]}")
                t.extractall(tmp, members=members, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        except tarfile.TarError as e:
            hint = "; unpack .zst with: zstd -d FILE, then add the .tar" if archive.endswith(".zst") else ""
            die(f"can't read {os.path.basename(archive)}: {e}{hint}")
        top = os.listdir(tmp)
        root = f"{tmp}/{top[0]}" if len(top) == 1 and os.path.isdir(f"{tmp}/{top[0]}") else tmp
        if not wine_in(root): die("no bin/wine in that archive; is it a Wine build?")
        os.rename(root, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return dest
