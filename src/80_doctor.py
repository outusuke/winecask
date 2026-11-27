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


def doctor_checks():
    rows = []
    bwrap, ver, dis = bwrap_features()
    if not bwrap: rows.append(("FAIL", "bubblewrap not found: install it (package bubblewrap), or set WINECASK_BWRAP"))
    else:
        rows.append(("OK", f"{ver} at {bwrap}"))
        ok, err = sandbox_selftest(bwrap)
        if ok: rows.append(("OK", "a sandbox can be made (user namespaces work)"))
        else:
            hint = " (Ubuntu 23.10+: an AppArmor profile for bwrap, or sysctl kernel.apparmor_restrict_unprivileged_userns=0)" if os.path.exists("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") else ""
            rows.append(("FAIL", f"can't make a sandbox: {err or 'unknown error'}{hint}"))
        rows.append(("OK" if dis else "WARN", "--disable-userns supported" if dis else "this bubblewrap is older than 0.8: programs inside could still create user namespaces"))
    m = platform.machine()
    rows.append(("OK" if m in ARCHES else "FAIL", f"system-call filter for {m}" if m in ARCHES else f"no system-call filter for {m}: runs would be unfiltered; winecask refuses"))
    w, _ = resolve_runner("")
    rn = list_runners()
    if w: rows.append(("OK", f"wine on PATH: {w}"))
    if rn: rows.append(("OK", f"runners: {', '.join(rn)}"))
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
    rows.append(("OK" if shutil.which("vulkaninfo") else "NOTE", "vulkaninfo found: 'vulkaninfo --summary' shows the driver" if shutil.which("vulkaninfo") else "vulkaninfo not installed (package vulkan-tools); handy when a DXVK game won't start"))
    rows.append(("OK" if shutil.which("winetricks") else "NOTE", "winetricks found" if shutil.which("winetricks") else "winetricks not installed: winecask tricks needs it"))
    if h["hidraw"]: rows.append(("NOTE", f"{len(h['hidraw'])} /dev/hidraw* device(s): pads Wine reads raw need 'winecask set NAME hidraw 1', which also exposes raw keyboards to that prefix"))
    if os.geteuid() == 0: rows.append(("FAIL", "running as root: winecask refuses; use a normal user"))
    return rows


def doctor():
    rows = doctor_checks()
    for st, text in rows: print(f"{st:5} {text}")
    return 1 if any(st == "FAIL" for st, _ in rows) else 0
