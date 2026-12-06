#| 80_doctor: Checks that the things the sandbox and Wine games lean on are there. Each check returns (status, text).
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

def read_int(path):
    try:
        with open(path) as f: return int(f.read().strip())
    except (OSError, ValueError):
        return None


def sandbox_selftest(bwrap):
    """Can this user make the sandbox at all? -> (ok, stderr)."""
    r = subprocess.run([bwrap, "--unshare-all", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "true"], capture_output=True, text=True)
    return r.returncode == 0, r.stderr.strip()


def parse_vulkaninfo(text):
    """[(device name, is a software renderer)] from 'vulkaninfo --summary'."""
    gpus, cur = [], None
    for line in text.splitlines():
        if re.fullmatch(r"\s*GPU\d+:?\s*", line): cur = {}; gpus.append(cur)
        elif cur is not None and "=" in line: k, _, v = line.partition("="); cur[k.strip()] = v.strip()
    return [(g.get("deviceName", "?"), g.get("deviceType") == "PHYSICAL_DEVICE_TYPE_CPU" or "llvmpipe" in g.get("deviceName", "").lower()) for g in gpus]


def vulkan_row():
    vi = shutil.which("vulkaninfo")
    if not vi:
        icds = sorted(os.path.basename(p) for d in VULKAN_ICD_DIRS for p in glob.glob(f"{d}/*.json"))
        if icds: return "NOTE", f"Vulkan driver files: {', '.join(icds)}; install vulkan-tools (vulkaninfo) to see whether a real GPU is behind them"
        return "WARN", "no Vulkan driver found: DXVK and VKD3D-Proton won't work (OpenGL games are fine)"
    try: out = subprocess.run([vi, "--summary"], capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError): return "NOTE", "vulkaninfo did not run: try 'vulkaninfo --summary' yourself"
    devs = parse_vulkaninfo(out)
    real = [n for n, soft in devs if not soft]
    if real: return "OK", "Vulkan GPU: " + ", ".join(real)
    if devs: return "WARN", f"Vulkan has only a software renderer ({devs[0][0]}): too slow for DXVK and VKD3D-Proton; leave them off and use OpenGL"
    return "WARN", "vulkaninfo finds no Vulkan device: DXVK and VKD3D-Proton won't work (OpenGL games are fine)"


def mangohud_row():
    layers = [p for d in VULKAN_LAYER_DIRS for p in glob.glob(f"{d}/*[Mm]ango[Hh]ud*.json")]
    if layers or shutil.which("mangohud"): return "OK", "MangoHud found: winecask set NAME mangohud 1"
    return "NOTE", "MangoHud not installed: the mangohud setting does nothing without it (package mangohud)"


def gamemode_row():
    if not gamemoderun_path(): return "NOTE", "GameMode not installed: the gamemode setting does nothing without it (package gamemode)"
    if not shutil.which("xdg-dbus-proxy"): return "NOTE", "xdg-dbus-proxy not installed: the sandbox can't reach the GameMode service without it"
    return "OK", "GameMode found: winecask set NAME gamemode 1"


def fonts_row():
    missing = [f for f in FONT_FAMILIES if not host_fonts(f)]
    if not missing: return "OK", f"fonts for 'winecask fonts': {', '.join(FONT_FAMILIES)}"
    return "WARN", f"no {', '.join(missing)} fonts on this computer: 'winecask fonts' can't copy them, and programs that ignore system fonts show missing letters (Fedora: dejavu-sans-fonts liberation-fonts google-noto-sans-symbols2-fonts)"


def winetricks_rows():
    if not winetricks_path(): return [("NOTE", "winetricks not installed: winecask tricks needs it (winecask winetricks install)")]
    rows = [("OK", "winetricks found")]
    need = [t for t in ("cabextract", "unzip") if not shutil.which(t)] + ([] if shutil.which("curl") or shutil.which("wget") else ["curl or wget"])
    if need: rows.append(("WARN", f"winetricks also needs {', '.join(need)} for most verbs"))
    if not (shutil.which("zenity") or shutil.which("kdialog")): rows.append(("NOTE", "no zenity or kdialog: the winetricks window won't open (verbs by name still work)"))
    return rows


def shared_folder_rows():
    try: names = sorted(f[:-5] for f in os.listdir(CONF) if f.endswith(".conf"))
    except OSError: return []
    rows = []
    for n in names:
        cfg = parse_conf(conf_path(n))
        owners = [(n, cfg[k]) for k in ("share", "share_ro")] + [(f"{n} program {pn}", p[k]) for pn, p in cfg["programs"].items() for k in ("share", "share_ro")]
        for who, paths in owners:
            for r in paths:
                if not os.path.exists(r): rows.append(("WARN", f"{who}: shared folder {r} is missing (drive not mounted?); it is skipped at run time, or remove it: winecask set {n} share -{r}"))
    return rows


def runner_rows():
    try: names = sorted(f[:-5] for f in os.listdir(CONF) if f.endswith(".conf"))
    except OSError: return []
    rows = []
    for n in names:
        r = parse_conf(conf_path(n))["runner"]
        if r and not resolve_runner(r)[0]: rows.append(("WARN", f"{n}: runner '{r}' is not installed (deleted by hand?); winecask runner list shows what is, then: winecask set {n} runner BUILD"))
    return rows


def doctor_checks():
    rows = []
    bwrap, ver, dis, ovl = bwrap_features()
    if not bwrap: rows.append(("FAIL", "bubblewrap not found: install it (package bubblewrap), or set WINECASK_BWRAP"))
    else:
        rows.append(("OK", f"{ver} at {bwrap}"))
        ok, err = sandbox_selftest(bwrap)
        if ok: rows.append(("OK", "a sandbox can be made (user namespaces work)"))
        else:
            hint = " (Ubuntu 23.10+: an AppArmor profile for bwrap, or sysctl kernel.apparmor_restrict_unprivileged_userns=0)" if os.path.exists("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") else ""
            rows.append(("FAIL", f"can't make a sandbox: {err or 'unknown error'}{hint}"))
        rows.append(("OK" if dis else "WARN", "--disable-userns supported" if dis else "this bubblewrap is older than 0.8: programs inside could still create user namespaces"))
        rows.append(("OK" if ovl else "WARN", "--overlay supported: program folders can be writable without changing the original" if ovl else "this bubblewrap is older than 0.11: --dir shares the program's folder read-only, so saves next to the exe fail"))
    m = platform.machine()
    rows.append(("OK" if m in ARCHES else "FAIL", f"system-call filter for {m}" if m in ARCHES else f"no system-call filter for {m}: runs would be unfiltered; winecask refuses"))
    w, _ = resolve_runner("")
    rn = list_runners()
    if w: rows.append(("OK", f"wine on PATH: {w}"))
    if w and not wine_audio_driver(w): rows.append(("WARN", "wine has no audio driver (no winepulse or winealsa beside it): programs will say there is no sound card; install the audio part of your Wine, the package that provides winepulse.drv"))
    if rn: rows.append(("OK", f"runners: {', '.join(rn)}"))
    if platform.machine() == "x86_64":
        builds = []
        for label, path in ([("wine on PATH", w)] if w else []) + [(f"runner {r}", resolve_runner(r)[0]) for r in rn]:
            mode, bad = wine_32bit_mode(path), wine_32bit_problem(path)
            if bad: rows.append(("WARN", f"{label}: {bad}"))
            elif mode == "wow64": rows.append(("OK", f"{label}: WoW64, 32-bit programs need no 32-bit system libraries"))
            elif mode == "host32": rows.append(("OK", f"{label}: 32-bit system libraries found for 32-bit programs"))
            else: rows.append(("NOTE", f"{label}: no 32-bit support found; 32-bit programs won't start (use a WoW64 build)"))
            builds.append((label, path))
        rows += lib_gap_rows(builds, package_manager())
    if not w and not rn: rows.append(("WARN", "no Wine: install your distribution's wine, or: winecask runner add wine-X.tar.xz"))
    h = host_info()
    rows.append(("OK" if h["wayland"] or h["x11"] else "WARN", "display: " + ", ".join(k for k in ("wayland", "x11") if h[k]) if h["wayland"] or h["x11"] else "no Wayland or X11 session visible to winecask"))
    rows.append(("OK" if h["pipewire"] or h["pulse"] else "WARN", "sound: " + ", ".join(k for k in ("pipewire", "pulse") if h[k]) if h["pipewire"] or h["pulse"] else "no PipeWire or PulseAudio socket: no sound"))
    rows.append(("OK" if h["ntsync"] else "WARN", "/dev/ntsync present" if h["ntsync"] else f"no /dev/ntsync (kernel {platform.release()}): needs Linux 6.14+ and 'sudo modprobe ntsync'; Wine falls back to fsync/esync, a bit slower"))
    mc = read_int("/proc/sys/vm/max_map_count")
    if mc is not None: rows.append(("OK" if mc >= MAP_COUNT_WANT else "WARN", f"vm.max_map_count = {mc}" + ("" if mc >= MAP_COUNT_WANT else f" (some games crash below {MAP_COUNT_WANT}: sudo sysctl -w vm.max_map_count={MAP_COUNT_WANT})")))
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    rows.append(("OK" if hard >= NOFILE_WANT else "WARN", f"open-file hard limit = {hard}" + ("" if hard >= NOFILE_WANT else f" (esync wants {NOFILE_WANT})")))
    gpu = h["dri"] or h["nvidia"]
    rows.append(("OK" if gpu else "WARN", "GPU devices present" if gpu else "no /dev/dri or /dev/nvidia*: no GPU for DXVK/VKD3D"))
    rows.append(vulkan_row())
    rows.append(mangohud_row())
    rows.append(gamemode_row())
    rows.append(fonts_row())
    rows += winetricks_rows()
    rows += shared_folder_rows()
    rows += runner_rows()
    if h["hidraw"]: rows.append(("NOTE", f"{len(h['hidraw'])} /dev/hidraw* device(s): pads Wine reads raw need 'winecask set NAME hidraw 1', which also exposes raw keyboards to that prefix"))
    if h["video"]: rows.append(("NOTE", f"{len(h['video'])} /dev/video* device(s): webcams need 'winecask set NAME webcam 1'"))
    if os.geteuid() == 0: rows.append(("FAIL", "running as root: winecask refuses; use a normal user"))
    return rows


def doctor():
    rows = doctor_checks()
    for st, text in rows: print(f"{st:5} {text}")
    return 1 if any(st == "FAIL" for st, _ in rows) else 0
