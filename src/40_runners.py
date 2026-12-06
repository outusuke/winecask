#| 40_runners: Which Wine a prefix uses, and unpacking a Wine build into ~/.local/share/winecask/runners.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

def wine_in(folder):
    for sub in ("bin", "files/bin"):
        for n in ("wine", "wine64"):
            p = f"{folder}/{sub}/{n}"
            if os.path.isfile(p) and os.access(p, os.X_OK): return p
    return None


def list_runners():
    try: names = sorted(os.listdir(RUNNERS))
    except OSError: return []
    return [n for n in names if not n.startswith(".") and wine_in(f"{RUNNERS}/{n}")]


def runner_users(name):
    """Prefixes whose runner setting points into the build RUNNERS/NAME."""
    root = os.path.realpath(f"{RUNNERS}/{name}")
    try: prefixes = sorted(f[:-5] for f in os.listdir(CONF) if f.endswith(".conf"))
    except OSError: return []
    users = []
    for p in prefixes:
        setting = parse_conf(conf_path(p))["runner"]
        wine = resolve_runner(setting)[0] if setting else None
        if wine and os.path.realpath(wine).startswith(root + "/"): users.append(p)
    return users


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


def wine_32bit_mode(wine):
    """'wow64' (runs 32-bit programs on 64-bit libraries alone), 'host32' (needs 32-bit system libraries) or None (no 32-bit support found)."""
    for w in dedupe([wine, os.path.realpath(wine)]):
        root = os.path.dirname(os.path.dirname(w))
        found = [glob.glob(f"{d}/{kind}") for d in (f"{root}/lib*/wine", f"{root}/lib*/*/wine") for kind in ("i386-unix", "i386-windows")]
        if found[0] or found[2]: return "host32"
        if found[1] or found[3]: return "wow64"
    return None


def host_has_32bit():
    return any(os.path.exists(p) for p in HOST_LOADER32)


def wine_32bit_problem(wine):
    if platform.machine() != "x86_64": return None
    mode = wine_32bit_mode(wine)
    if mode == "host32" and not host_has_32bit():
        return "this wine needs 32-bit system libraries for 32-bit programs and none are installed (i386, i686 or lib32 packages); install them or use a WoW64 build (winecask runner available kron4ek)"
    return None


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


def archive_name(filename):
    base = re.sub(r"\.(tar(\.[A-Za-z0-9]+)?|tgz|txz|tbz2?)$", "", os.path.basename(filename), flags=re.I)
    return re.sub(r"[^A-Za-z0-9._-]", "-", base).strip("-._") or "wine"


def runner_add(archive, name=None):
    """Unpack a Wine build (wine-*.tar.xz, GE-Proton style folders with bin/wine) to RUNNERS/NAME. Nothing in it is run."""
    if not os.path.isfile(archive): die(f"no such file: {archive}")
    name = check_name(name or archive_name(archive))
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


class HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"): raise urllib.error.URLError(f"refusing a redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def https_open(url, opener=None):
    if not url.lower().startswith("https://"): die("only https:// links are downloaded")
    req = urllib.request.Request(url, headers={"User-Agent": f"winecask/{VERSION}"})
    return (opener or urllib.request.build_opener(HttpsOnly)).open(req, timeout=30)


def release_cache(repo, page):
    return f"{DATA}/cache/releases-{repo.replace('/', '_')}-{page}.json"


def runner_releases(source, opener=None, page=1, refresh=False, now=None):
    """Archives of one page of releases of a source (a name of RUNNER_SOURCES or owner/repo): [{tag, name, size, url, sha256 or None}]. A list is reused for an hour; if GitHub can't be reached the last one is shown."""
    repo = RUNNER_SOURCES.get(source, source)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo): die(f"'{source}' is not a source; one of {', '.join(RUNNER_SOURCES)}, or owner/repo")
    cache, now = release_cache(repo, page), time.time() if now is None else now
    def saved():
        with open(cache) as f: return json.load(f), now - os.path.getmtime(cache)
    if not refresh:
        try:
            out, age = saved()
            if 0 <= age < RUNNER_CACHE_SECONDS: return out
        except (OSError, ValueError): pass
    try:
        with https_open(f"https://api.github.com/repos/{repo}/releases?per_page={RUNNER_RELEASES}&page={page}", opener) as r: data = json.load(r)
    except (OSError, ValueError) as e:
        try:
            out, age = saved()
            warn(f"can't reach GitHub for {repo} ({e}); showing the list saved {int(age // 60)} min ago")
            return out
        except (OSError, ValueError):
            die(f"can't list {repo}: {e}" + ("; GitHub may be limiting requests, try again later" if getattr(e, "code", 0) == 403 else ""))
    out = []
    for rel in data:
        for a in rel.get("assets", []):
            d = a.get("digest") or ""
            if re.search(RUNNER_ARCHIVE_RE, a.get("name", ""), re.I):
                out.append({"tag": rel.get("tag_name", ""), "name": a["name"], "size": a.get("size", 0), "url": a["browser_download_url"], "sha256": d[7:] if d.startswith("sha256:") else None})
    try: write_atomic(cache, json.dumps(out))
    except OSError: pass
    return out


def build_fits(name, machine):
    """False for builds made for another kind of computer (32-bit x86 or ARM on an x86_64 machine); archives that name no architecture pass."""
    if machine == "x86_64": return not re.search(r"arm64|aarch64|x86([-.]|$)", name)
    return True


def runner_fetch(spec, name=None, opener=None):
    """Download a Wine build (an https link, or SOURCE:FILE as 'winecask runner available' prints it) and unpack it like runner_add. Runs on the host, outside the sandbox."""
    sha = None
    if "://" in spec:
        url, fname = spec, os.path.basename(urllib.parse.urlparse(spec).path)
    else:
        src, _, fname = spec.partition(":")
        hit = [a for a in runner_releases(src, opener) if a["name"] == fname]
        if not hit: die(f"{fname} is not among the latest releases of {src} (winecask runner available {src})")
        url, sha = hit[0]["url"], hit[0]["sha256"]
    if not re.search(RUNNER_ARCHIVE_RE, fname, re.I): die("that link is not a .tar.xz, .tar.gz or .tar.bz2 archive")
    name = check_name(name or archive_name(fname))
    if os.path.lexists(f"{RUNNERS}/{name}"): die(f"runner '{name}' exists; give another name")
    print(f"downloading {url}\n" + ("the checksum will be checked" if sha else "no checksum is published for it: the download is not verified"), flush=True)
    os.makedirs(RUNNERS, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=RUNNERS, prefix=".dl.")
    try:
        h, n, step = hashlib.sha256(), 0, 0
        with os.fdopen(fd, "wb") as f:
            try:
                with https_open(url, opener) as r:
                    total = int(r.headers.get("Content-Length") or 0)
                    if total > RUNNER_MAX_BYTES: die(f"the download is {total >> 20} MiB; refusing more than {RUNNER_MAX_BYTES >> 20} MiB")
                    while True:
                        b = r.read(1 << 20)
                        if not b: break
                        n += len(b)
                        if n > RUNNER_MAX_BYTES: die("the download is too large, stopped")
                        f.write(b); h.update(b)
                        if total and n * 10 // total > step: step = n * 10 // total; print(f"{step * 10}%", flush=True)
            except OSError as e:
                die(f"download failed: {e}")
        if sha and h.hexdigest() != sha: die("the download does not match its published checksum; nothing was installed")
        return runner_add(tmp, name)
    finally:
        try: os.unlink(tmp)
        except OSError: pass


def winetricks_path():
    mine = f"{DATA}/winetricks"
    return mine if os.path.isfile(mine) else shutil.which("winetricks")


def winetricks_install(opener=None):
    """Runs on the host, outside the sandbox."""
    try:
        with https_open(WINETRICKS_URL, opener) as r: data = r.read(WINETRICKS_MAX_BYTES + 1)
    except OSError as e:
        die(f"download failed: {e}")
    if len(data) > WINETRICKS_MAX_BYTES or not data.startswith(b"#!") or b"winetricks" not in data[:4096]: die("that download is not the winetricks script; nothing was installed")
    path = f"{DATA}/winetricks"
    write_atomic(path, data.decode("utf-8", "replace"), 0o755)
    return path
