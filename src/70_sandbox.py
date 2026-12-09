#| 70_sandbox: Turns a prefix, a profile and a command into the bubblewrap command line. Pure: nothing runs, nothing is read but the arguments.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

# Run the program, then wait until Wine's own processes are gone: a launcher that starts the game and exits must not take the game with it.
WRAP = '"$@"; rc=$?; [ -n "$WINESERVER" ] && [ -x "$WINESERVER" ] && "$WINESERVER" -w; exit $rc'
SH = "/bin/sh"
# The pre-launch command is $1; if it fails nothing else starts.
PRE = '/bin/sh -c "$1" winecask-pre || { echo "winecask: the pre-launch command failed, nothing was started" >&2; exit 1; }; shift; '


def passed_env(environ):
    out = {}
    for k in sorted(environ):
        if k in ENV_DENY or "\n" in environ[k]: continue
        if k in PASS_NAMES or k.startswith(PASS_PREFIXES): out[k] = environ[k]
    return out


def gamemode_on(cfg, profile, host):
    return bool(cfg["gamemode"]) and profile == "run" and bool(host.get("gamemode_bin") and host.get("gamemode_bus"))


def native_first(ov, dlls):
    """WINEDLLOVERRIDES text ov plus `dlls=n,b` for the DLLs it doesn't already mention."""
    named = {d for part in ov.split(";") for d in part.partition("=")[0].split(",")}
    new = [d for d in dlls if d not in named]
    return ";".join(x for x in (ov, f"{','.join(new)}=n,b") if x) if new else ov


def display_choice(cfg, host):
    """-> (use wayland, use x11, notes). auto: Wayland if the session has it, X11 only when there is nothing else."""
    d, notes = cfg["display"], []
    wl = d in ("wayland", "both") or (d == "auto" and bool(host.get("wayland")))
    x = d in ("x11", "both") or (d == "auto" and not wl)
    if wl and not host.get("wayland"): notes.append("no Wayland session here; no window will show (winecask set NAME display x11)"); wl = False
    if x and not host.get("x11"): notes.append("no X11 display here; no window will show"); x = False
    return wl, x, notes


GRAPHICS_RE = re.compile(r'"Graphics"="([^"]*)"$', re.I)


def graphics_drivers(name):
    """The Graphics driver list saved in the prefix's user.reg, or None when it has none."""
    try:
        with open(f"{private_home(name)}/.wine/user.reg", errors="replace") as f: lines = f.read().splitlines()
    except OSError: return None
    inside = False
    for line in lines:
        if line.startswith("["): inside = line.lower().startswith("[software\\\\wine\\\\drivers]")
        elif inside:
            m = GRAPHICS_RE.match(line)
            if m: return m[1]
    return None


def sandbox_env(name, cfg, host, *, wine, runner_share, wl, x, environ, wait, hud=False, gm=False):
    rt, home = host["rt"], host["home"]
    path = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    if runner_share: path = f"{runner_share}/bin:{path}"
    env = {"HOME": home, "USER": host["user"], "LOGNAME": host["user"], "PATH": path, "XDG_RUNTIME_DIR": rt, "WINEPREFIX": f"{home}/.wine",
           "WINECASK_ACTIVE": name, **host.get("env", {})}
    if wl: env["WAYLAND_DISPLAY"] = host["wayland"][1]; env["XDG_SESSION_TYPE"] = "wayland"
    if x: env["DISPLAY"] = host["x11"]["display"]; env["XDG_SESSION_TYPE"] = env.get("XDG_SESSION_TYPE", "x11")
    if x and host["x11"].get("xauth"): env["XAUTHORITY"] = f"{rt}/xauth"
    if cfg["sound"] and host.get("pulse"): env["PULSE_SERVER"] = f"unix:{rt}/pulse/native"
    env.update(passed_env(environ))
    if hud:
        env["MANGOHUD"] = "1"; env["MANGOHUD_DLSYM"] = "1"
        if host.get("mangohud_conf"): env["MANGOHUD_CONFIGFILE"] = f"{rt}/MangoHud.conf"
    if gm: env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={rt}/bus"
    if cfg["winedebug"]: env["WINEDEBUG"] = cfg["winedebug"]
    env.setdefault("WINEDEBUG", WINE_DEBUG_DEFAULT)
    env.update(SYNC_ENV.get(cfg["sync"], {}))
    ov = cfg["dll_overrides"] or environ.get("WINEDLLOVERRIDES", "") or DLL_OVERRIDES_DEFAULT
    if "\n" not in ov:
        if cfg["dxvk"]: ov = native_first(ov, DXVK_DLLS)
        if cfg["vkd3d"]: ov = native_first(ov, VKD3D_DLLS)
        env["WINEDLLOVERRIDES"] = ov
    if wine:
        env["WINE"] = wine
        ws = host.get("wineserver")
        if ws and wait: env["WINESERVER"] = ws
    env.update(dict(e.partition("=")[::2] for e in cfg["setenv"]))
    return env


def sandbox(name, cfg, profile, command, *, host, wine=None, runner_share=None, files=(), dirs=(), docs=(), net=None, environ=None, seccomp_fd="FD", wait=True, bwrap="bwrap", seccomp=True, cwd=None, pre=None):
    """-> (argv, notes). command: the program and its arguments (wine ..., winetricks ..., or a shell). seccomp_fd: the number of the open filter file. pre: a shell command run first, inside."""
    p = PROFILES[profile]
    environ = os.environ if environ is None else environ
    home, rt = host["home"], host["rt"]
    on = net if net is not None else (cfg["net"] if p["net"] == "conf" else p["net"])
    wl, x, notes = display_choice(cfg, host)
    if wl and not x:
        g = graphics_drivers(name)
        if g is not None and "wayland" not in g.lower():
            notes.append(f"this prefix's Graphics driver list is '{g}', so Wine never tries Wayland: winecask run {name} reg add 'HKCU\\Software\\Wine\\Drivers' /v Graphics /t REG_SZ /d wayland,x11 /f")
    a = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    if on: a.append("--share-net")
    if host.get("disable_userns"): a += ["--unshare-user", "--disable-userns"]
    if seccomp: a += ["--seccomp", str(seccomp_fd)]
    a += ["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run"]
    a += ["--perms", "0700", "--dir", rt]
    if on and host.get("resolve"): a += ["--ro-bind", host["resolve"], host["resolve"]]      # /etc/resolv.conf points here on systemd-resolved hosts
    if not on: a += ["--tmpfs", "/sys/class/net"]                      # the host's network interface names stay unseen
    if host.get("hide_sys"): a += ["--tmpfs", HIDE_SYS]
    # The real home and the other places a user keeps things are replaced by empty directories.
    for d in host.get("hide_dirs", []): a += ["--tmpfs", d]
    parent = os.path.dirname(home)
    a += ["--tmpfs", parent if parent != "/" else home]
    a += ["--bind", private_home(name), home]
    for f in host.get("hide_files", []): a += ["--ro-bind", "/dev/null", f]
    for f in host.get("machine_id_files", []): a += ["--ro-bind", f"{prefix_root(name)}/machine-id", f]
    # Devices.
    if cfg["gpu"]:
        if host.get("dri"): a += ["--dev-bind", "/dev/dri", "/dev/dri"]
        for d in host.get("nvidia", []): a += ["--dev-bind", d, d]
    if p["ntsync"] and host.get("ntsync") and cfg["sync"] in SYNC_DEVICE: a += ["--dev-bind", "/dev/ntsync", "/dev/ntsync"]
    if p["input"]:
        if host.get("input"): a += ["--dev-bind", "/dev/input", "/dev/input"]
        if host.get("udev"): a += ["--ro-bind", "/run/udev", "/run/udev"]
        if cfg["hidraw"]:
            for d in host.get("hidraw", []): a += ["--dev-bind", d, d]
        if cfg["webcam"]:
            for d in host.get("video", []): a += ["--dev-bind", d, d]
        if cfg["usb"] and host.get("usb"): a += ["--dev-bind", "/dev/bus/usb", "/dev/bus/usb"]
    # Sockets.
    if wl: a += ["--ro-bind", host["wayland"][0], f"{rt}/{host['wayland'][1]}"]
    if x:
        a += ["--ro-bind", host["x11"]["socket"], host["x11"]["socket"]]
        if host["x11"].get("xauth"): a += ["--ro-bind", host["x11"]["xauth"], f"{rt}/xauth"]
        else: notes.append("X11 with no cookie of yours for this display: the program may be refused")
    if p["input"] and cfg["print"] and host.get("cups"): a += ["--ro-bind", host["cups"], host["cups"]]
    if cfg["sound"]:
        if host.get("pipewire"): a += ["--ro-bind", host["pipewire"], f"{rt}/pipewire-0"]
        if host.get("pulse"): a += ["--ro-bind", host["pulse"], f"{rt}/pulse/native"]
    # Shared folders and files, last, so they land on top of the empty home.
    ov = [d for d in dedupe(dirs)] if host.get("overlay") else []
    if dirs and not ov: notes.append("this bubblewrap has no --overlay (needs 0.11 or newer): the program's folder is read-only, so saves next to the exe will fail")
    for d in ov: a += ["--overlay-src", d, "--overlay", f"{overlay_dir(name, d)}/upper", f"{overlay_dir(name, d)}/work", d]
    inside = lambda f: any(f == d or f.startswith(d.rstrip("/") + "/") for d in ov)
    present = [r for r in dedupe(cfg["share_ro"] + cfg["share"]) if os.path.exists(r)]
    for r in dedupe(cfg["share_ro"] + cfg["share"]):
        if r not in present: notes.append(f"shared folder {r} is missing (drive not mounted?); starting without it")
    ro = ([runner_share] if runner_share else []) + [r for r in cfg["share_ro"] if r in present] + [f for f in files if not inside(f)] + [d for d in dirs if d not in ov]
    for r in dedupe(ro): a += ["--ro-bind", r, r]
    for r in cfg["share"]:
        if r in present: a += ["--bind", r, r]
    for f in dedupe(docs): a += ["--bind", f, f]      # only the file the person picked, not its folder
    hud = bool(cfg["mangohud"]) and profile == "run"
    if hud and host.get("mangohud_conf"): a += ["--ro-bind", host["mangohud_conf"], f"{rt}/MangoHud.conf"]
    gm = gamemode_on(cfg, profile, host)
    if gm: a += ["--ro-bind", host["gamemode_bus"], f"{rt}/bus"]
    elif cfg["gamemode"] and profile == "run":
        notes.append("gamemode is on but gamemoderun is not installed (package gamemode); starting without it" if not host.get("gamemode_bin")
                     else "gamemode is on but xdg-dbus-proxy or a D-Bus session bus is missing (winecask doctor); starting without it")
    env = sandbox_env(name, cfg, host, wine=wine, runner_share=runner_share, wl=wl, x=x, environ=environ, wait=wait, hud=hud, gm=gm)
    for k in sorted(env): a += ["--setenv", k, env[k]]
    wd = cfg["workdir"]
    a += ["--chdir", cwd or (home + wd[1:] if wd.startswith("~") else wd) or home, "--"]
    if pre: a += [SH, "-c", PRE + (WRAP if wait else 'exec "$@"'), "winecask", pre]
    else: a += [SH, "-c", WRAP, "winecask"] if wait else []
    a += ([host["gamemode_bin"]] if gm else []) + (["mangohud"] if hud and host.get("mangohud_bin") else []) + list(command)
    return a, notes
