#| 75_procs: Finds the programs running in winecask sandboxes and stops them. The host's /proc sees inside every sandbox's pid namespace; nothing is asked of Wine.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

def proc_cmdline(pid, proc="/proc"):
    try:
        with open(f"{proc}/{pid}/cmdline", "rb") as f: data = f.read()
    except OSError: return []
    return [a.decode(errors="replace") for a in data.split(b"\0")[:-1]]


def proc_stat(pid, proc="/proc"):
    """(state, parent pid, start time in clock ticks) or None."""
    try:
        with open(f"{proc}/{pid}/stat") as f: s = f.read()
        r = s[s.rindex(")") + 2:].split()
        return r[0], int(r[1]), int(r[19])
    except (OSError, ValueError, IndexError): return None


def parse_run(argv):
    """(prefix name, command inside) when argv is a bubblewrap command winecask built for a prefix, else None."""
    if len(argv) < 3 or argv[1] != "--unshare-all": return None
    name = None
    for i, a in enumerate(argv[:-1]):
        m = re.fullmatch(re.escape(PREFIXES) + r"/([^/]+)/home", argv[i + 1]) if a == "--bind" else None
        if m: name = m.group(1); break
    for i, a in enumerate(argv):
        if name and a == "--chdir" and argv[i + 2:i + 3] == ["--"]: return name, argv[i + 3:]
    return None


def run_label(cmd):
    """What the person would call the program: game.exe, winecfg, winetricks vcrun2022."""
    c = list(cmd)
    if c == [SH]: return "shell"
    if c[:2] == [SH, "-c"] and c[3:4] == ["winecask"]: c = c[5:] if c[2].startswith(PRE) else c[4:]
    while c and os.path.basename(c[0]) in ("gamemoderun", "mangohud"): c = c[1:]
    if not c: return "?"
    first = os.path.basename(c[0])
    if first not in ("wine", "wine64"): return " ".join([first] + c[1:3])
    a = c[3:4] if c[1:2] == ["msiexec"] else c[3:] if c[1:3] == ["start", "/unix"] else c[1:]
    return os.path.basename(a[0].replace("\\", "/")) or a[0] if a else first


def fmt_age(s):
    return f"{s} s" if s < 60 else f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60} min"


def find_runs(proc="/proc"):
    """The sandboxes running now, oldest first: [{"pid", "name", "label", "age" (seconds)}]. A sandbox is two bwrap processes, parent and child; only the parent is listed."""
    try: pids = sorted(int(p) for p in os.listdir(proc) if p.isdigit())
    except OSError: return []
    found = {}
    for pid in pids:
        parsed, st = parse_run(proc_cmdline(pid, proc)), proc_stat(pid, proc)
        if parsed and st and st[0] != "Z": found[pid] = (parsed, st)
    try:
        with open(f"{proc}/uptime") as f: up = float(f.read().split()[0])
    except (OSError, ValueError, IndexError): up = 0.0
    tick = os.sysconf("SC_CLK_TCK")
    runs = [(st[2], {"pid": pid, "name": n, "label": run_label(cmd), "age": max(0, int(up - st[2] / tick))}) for pid, ((n, cmd), st) in found.items() if st[1] not in found]
    return [r for _, r in sorted(runs, key=lambda x: x[0])]


def descendants(pid, proc="/proc"):
    kids = {}
    try: pids = [int(p) for p in os.listdir(proc) if p.isdigit()]
    except OSError: return []
    for p in pids:
        st = proc_stat(p, proc)
        if st: kids.setdefault(st[1], []).append(p)
    out, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), []): out.append(c); todo.append(c)
    return out


def signal_pid(pid, sig):
    try: os.kill(pid, sig)
    except OSError: pass


def run_alive(run, proc="/proc"):
    parsed, st = parse_run(proc_cmdline(run["pid"], proc)), proc_stat(run["pid"], proc)
    return bool(parsed and st and st[0] != "Z" and parsed[0] == run["name"])


def stop_runs(runs, grace=4.0, proc="/proc"):
    """Ask everything inside each sandbox to quit; after `grace` seconds kill the sandbox (it dies with its bubblewrap)."""
    for r in runs:
        for p in descendants(r["pid"], proc): signal_pid(p, signal.SIGTERM)
    end = time.monotonic() + grace
    while time.monotonic() < end and any(run_alive(r, proc) for r in runs): time.sleep(0.1)
    for r in runs:
        if run_alive(r, proc): signal_pid(r["pid"], signal.SIGKILL)
