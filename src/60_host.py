#| 60_host: Looks at the machine: which sockets and devices exist, who the user is. The only part, besides running things, that touches the system.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

FAMILY_LOCAL, FAMILY_WILD = 256, 65535


def read_xauth(data):
    """Entries of an Xauthority file as (family, address, number, name, cookie). A damaged tail is dropped."""
    out, i = [], 0
    try:
        while i + 2 <= len(data):
            fam = int.from_bytes(data[i:i + 2], "big"); i += 2
            parts = []
            for _ in range(4):
                n = int.from_bytes(data[i:i + 2], "big"); i += 2
                if i + n > len(data): raise IndexError
                parts.append(data[i:i + n]); i += n
            out.append((fam, *parts))
    except IndexError:
        pass
    return out


def scoped_xauth(data, number):
    """Only the cookies for display `number` (bytes; an entry with no number fits any display, as Mutter writes them), in Xauthority format; b'' if there are none. The rest of your cookies stay out of the sandbox."""
    out = b""
    for fam, addr, num, name, cookie in read_xauth(data):
        if num in (number, b"") and fam in (FAMILY_LOCAL, FAMILY_WILD):
            out += fam.to_bytes(2, "big") + b"".join(len(p).to_bytes(2, "big") + p for p in (addr, num, name, cookie))
    return out


def bwrap_features():
    """(path or None, version text, whether this bubblewrap knows --disable-userns, whether it knows --overlay)."""
    b = os.environ.get("WINECASK_BWRAP") or shutil.which("bwrap")
    if not b: return None, "", False, False
    try:
        v = subprocess.run([b, "--version"], capture_output=True, text=True).stdout.strip()
        h = subprocess.run([b, "--help"], capture_output=True, text=True)
        t = h.stdout + h.stderr
        return b, v, "--disable-userns" in t, "--overlay-src" in t
    except OSError:
        return None, "", False, False


def gamemoderun_path():
    return shutil.which("gamemoderun") or shutil.which("gamemoderun", path="/usr/games")


def host_info(environ=None, xauth_dest=None, bus_dest=None):
    """Everything the sandbox builder needs to know about this machine, as a plain dict (tests make their own). xauth_dest: where to write the scoped X cookie. bus_dest: where the filtered session bus socket for GameMode goes."""
    env = os.environ if environ is None else environ
    uid = os.getuid()
    rt = env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    h = {"uid": uid, "gid": os.getgid(), "user": env.get("USER") or env.get("LOGNAME") or "user", "home": HOME, "rt": rt, "machine": platform.machine(), "env": {}}
    h["env"] = {k: env[k] for k in ENV_KEEP if k in env and "\n" not in env[k]}
    wd = env.get("WAYLAND_DISPLAY", "")
    wp = wd if wd.startswith("/") else f"{rt}/{wd}"
    h["wayland"] = (wp, os.path.basename(wp)) if wd and os.path.exists(wp) else None
    m = re.fullmatch(r":(\d+)(\.\d+)?", env.get("DISPLAY", ""))
    xs = f"/tmp/.X11-unix/X{m.group(1)}" if m else None
    h["x11"] = None
    if xs and os.path.exists(xs):
        h["x11"] = {"display": f":{m.group(1)}", "socket": xs, "xauth": None}
        xa = env.get("XAUTHORITY") or f"{HOME}/.Xauthority"
        if xauth_dest and os.path.isfile(xa):
            try:
                with open(xa, "rb") as f: cookies = scoped_xauth(f.read(), m.group(1).encode())
            except OSError:
                cookies = b""
            if cookies:
                os.makedirs(os.path.dirname(xauth_dest), mode=0o700, exist_ok=True)
                fd = os.open(xauth_dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as f: f.write(cookies)
                h["x11"]["xauth"] = xauth_dest
    h["pipewire"] = f"{rt}/pipewire-0" if os.path.exists(f"{rt}/pipewire-0") else None
    h["pulse"] = f"{rt}/pulse/native" if os.path.exists(f"{rt}/pulse/native") else None
    h["dri"] = os.path.isdir("/dev/dri")
    h["nvidia"] = sorted(glob.glob("/dev/nvidia*"))
    h["ntsync"] = os.path.exists("/dev/ntsync")
    h["input"] = os.path.isdir("/dev/input")
    h["udev"] = os.path.isdir("/run/udev")
    h["hidraw"] = sorted(glob.glob("/dev/hidraw*"))
    h["usb"] = os.path.isdir("/dev/bus/usb")
    h["video"] = sorted(glob.glob("/dev/video*"))
    xc = env.get("XDG_CONFIG_HOME") or f"{HOME}/.config"
    h["mangohud_conf"] = f"{xc}/MangoHud/MangoHud.conf" if os.path.isfile(f"{xc}/MangoHud/MangoHud.conf") else None
    h["mangohud_bin"] = bool(shutil.which("mangohud"))
    bus = env.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path={rt}/bus"
    m = re.match(r"unix:path=([^,]+)", bus)
    h["session_bus"] = bus if not m or os.path.exists(m.group(1)) else None
    h["dbus_proxy"] = shutil.which("xdg-dbus-proxy")
    h["gamemode_bin"] = gamemoderun_path()
    h["gamemode_bus"] = bus_dest if h["dbus_proxy"] and h["session_bus"] else None
    h["cups"] = "/run/cups/cups.sock" if os.path.exists("/run/cups/cups.sock") else None
    h["hide_dirs"] = [d for d in HIDE_DIRS if os.path.isdir(d) and not os.path.islink(d) and not HOME.startswith(d + "/") and d != HOME]
    h["hide_files"] = sorted({f for p in HIDE_FILES for f in glob.glob(p) if os.path.isfile(f)})
    h["resolve"] = "/run/systemd/resolve" if os.path.isdir("/run/systemd/resolve") else None
    h["hide_sys"] = os.path.isdir(HIDE_SYS)
    h["machine_id_files"] = [p for p in ("/etc/machine-id", "/var/lib/dbus/machine-id") if os.path.isfile(p) and not os.path.islink(p)]
    f = bwrap_features()
    h["disable_userns"], h["overlay"] = f[2], f[3]
    return h


def host_fonts(query):
    """Font files on this computer: the file itself, or those whose name starts with a family such as DejaVu."""
    if os.path.isfile(query): return [query] if query.lower().endswith(FONT_EXTS) else []
    key, out = re.sub(r"[^a-z0-9]", "", query.lower()), []
    for d in FONT_DIRS:
        for root, _, files in os.walk(d, followlinks=True):
            out += [os.path.join(root, n) for n in sorted(files) if n.lower().endswith(FONT_EXTS) and re.sub(r"[^a-z0-9]", "", n.lower()).startswith(key)]
    return out
