#| 30_conf: Where a prefix lives, and reading and writing its settings file.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

def conf_path(name):
    return f"{CONF}/{name}.conf"


def prefix_root(name):
    return f"{PREFIXES}/{name}"


def private_home(name):
    """What the program sees as its home. The Wine prefix is private_home/.wine; nothing else of yours is in there."""
    return f"{prefix_root(name)}/home"


def overlay_root(name):
    return f"{prefix_root(name)}/overlay"


def undo_root(name):
    return f"{prefix_root(name)}/undo"


def overlay_dir(name, folder):
    """Where the writes to `folder` go: overlay/<hash of the path>, holding upper/ and work/."""
    return f"{overlay_root(name)}/{hashlib.sha256(folder.encode()).hexdigest()[:16]}"


def default_conf():
    return {**SCALARS, **{k: TEXT_DEFAULTS.get(k, "") for k in TEXTS}, **{k: [] for k in LISTS}, "programs": {}}


def path_ok(p):
    return os.path.isabs(p) and os.path.normpath(p) not in ("/", HOME) and "\n" not in p


def syscall_ok(n):
    return n in EXTRA_SYSCALLS or n in ALLOW_GROUPS


def list_error(key, v):
    """None if v is fine as an entry of the list setting `key`, else why not."""
    if key in ("share", "share_ro"): return None if path_ok(v) else "needs an absolute path (not / or your home)"
    if key == "allow_syscall": return None if syscall_ok(v) else f"can't be allowed here; one of {', '.join(list(ALLOW_GROUPS) + list(EXTRA_SYSCALLS))}"
    if key == "setenv":
        n = v.partition("=")[0]
        if "=" not in v or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n) or "\n" in v: return "needs NAME=value"
        if n in ENV_DENY: return f"{n} is set by winecask itself"
    return None


def parse_conf(path):
    """Plain key=value, '#' starts a comment. A line that makes no sense is reported and skipped (a typo must not silently mean something else)."""
    cfg = default_conf()
    try:
        with open(path, errors="replace") as f: lines = f.read().splitlines()
    except OSError:
        return cfg
    for n, line in enumerate(lines, 1):
        line = re.sub(r"(^|\s)#.*$", "", line).strip()
        if not line: continue
        at = f"{path}:{n}"
        k, eq, v = (x.strip() for x in line.partition("="))
        if not eq: warn(f"{at}: ignoring this line: expected key=value"); continue
        if k in LISTS:
            e = list_error(k, v)
            if e: warn(f"{at}: {k}={v} {e}, ignored")
            elif v not in cfg[k]: cfg[k].append(v)
        elif k.startswith("program.") and "." in k[8:]:
            prog, _, field = k[8:].rpartition(".")
            e = set_program(cfg, prog, field, v)
            if e: warn(f"{at}: {k}={v} {e}, ignored")
        elif k in SCALARS:
            b = parse_bool(v)
            if b is None: warn(f"{at}: {k}={v} is not 0 or 1, ignored")
            else: cfg[k] = b
        elif k in TEXTS:
            if re.fullmatch(TEXTS[k], v): cfg[k] = v
            else: warn(f"{at}: {k}={v} is not valid, ignored")
        else:
            warn(f"{at}: ignoring unknown setting '{k}'")
    for prog in [p for p, v in cfg["programs"].items() if not v["exe"]]:
        warn(f"{path}: program {prog} has no exe, ignored"); del cfg["programs"][prog]
    return cfg


def render_conf(name, cfg):
    out = [f"# winecask settings for {name}; 'winecask set {name} KEY VALUE' edits them"]
    out += [f"{k}={int(cfg[k])}" for k in SCALARS]
    out += [f"{k}={cfg[k]}" for k in TEXTS if cfg[k] and cfg[k] != TEXT_DEFAULTS.get(k)]
    out += [f"{k}={v}" for k in LISTS for v in cfg[k]]
    for n, p in cfg["programs"].items():
        out += [f"program.{n}.{k}={p[k]}" for k in PROGRAM_TEXTS if p[k]]
        out += [f"program.{n}.{k}={v}" for k in PROGRAM_LISTS for v in p[k]]
    return "\n".join(out) + "\n"


def write_atomic(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp.")
    try:
        with os.fdopen(fd, "w") as f: f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise


def die_if_taken(name):
    if os.path.exists(conf_path(name)): die(f"'{name}' exists (winecask show {name})")
    if os.path.lexists(prefix_root(name)): die(f"'{name}' has no settings but {tilde(prefix_root(name))} is in the way; move or delete it")


def load_conf(name):
    if not os.path.exists(conf_path(name)): die(f"no prefix '{name}' (winecask create {name}); winecask list shows yours")
    return parse_conf(conf_path(name))


def save_conf(name, cfg):
    write_atomic(conf_path(name), render_conf(name, cfg))


def set_value(cfg, key, value):
    """Change one setting; returns an error text or None. A list key adds the value, or removes it when it starts with '-'."""
    if key in SCALARS:
        b = parse_bool(value)
        if b is None: return f"{key} takes 0 or 1"
        cfg[key] = b
    elif key in TEXTS:
        if not re.fullmatch(TEXTS[key], value): return f"'{value}' is not valid for {key}" + (f" ({TEXT_HINTS[key]})" if key in TEXT_HINTS else "")
        cfg[key] = value
    elif key in LISTS:
        rm = value.startswith("-")
        v = value[1:] if rm else value
        if key in ("share", "share_ro"): v = os.path.abspath(os.path.expanduser(v))
        if rm:
            hit = [x for x in cfg[key] if x == v or (key == "setenv" and x.partition("=")[0] == v)]
            if not hit: return f"{v} is not in {key}"
            for x in hit: cfg[key].remove(x)
        else:
            e = list_error(key, v)
            if e: return f"'{v}' {e}"
            if key == "setenv": cfg[key] = [x for x in cfg[key] if x.partition("=")[0] != v.partition("=")[0]]
            if v not in cfg[key]: cfg[key].append(v)
    else:
        return f"unknown setting '{key}'; known: {', '.join(list(SCALARS) + list(TEXTS) + list(LISTS))}"
    return None


def set_program(cfg, prog, field, value):
    """Change one field of a saved program (made when new); a list value (env, share, share_ro) starting with '-' removes it. Returns an error text or None."""
    if not name_ok(prog): return f"'{prog}' is not a usable program name"
    if field not in PROGRAM_LISTS and field not in PROGRAM_TEXTS: return f"unknown program field '{field}'; known: {', '.join(list(PROGRAM_TEXTS) + list(PROGRAM_LISTS))}"
    p = copy.deepcopy(cfg["programs"].get(prog) or {**{k: "" for k in PROGRAM_TEXTS}, **{k: [] for k in PROGRAM_LISTS}})
    if (field in PROGRAM_SWITCHES or field in PROGRAM_PERMISSIONS or field in PROGRAM_CHOICES or field == "category") and value == "default": value = ""
    if field in PROGRAM_LISTS:
        tmp = {PROGRAM_LISTS[field]: p[field]}
        e = set_value(tmp, PROGRAM_LISTS[field], value)
        if e: return e
        p[field] = tmp[PROGRAM_LISTS[field]]
    else:
        if not re.fullmatch(PROGRAM_TEXTS[field], value): return f"'{value}' is not valid for {field}"
        if field == "args":
            try: shlex.split(value)
            except ValueError: return "has unbalanced quotes"
        p[field] = value
    cfg["programs"][prog] = p
    return None


def program_lines(cfg):
    out = []
    for n, p in cfg["programs"].items():
        out.append(f"{n:<16} {p['exe']} {p['args']}".rstrip())
        if p["workdir"]: out.append(f"{'':<16} workdir {p['workdir']}")
        out += [f"{'':<16} {k} {p[k]}" for k in (*PROGRAM_PERMISSIONS, *PROGRAM_SWITCHES, *PROGRAM_CHOICES, "category") if p[k]]
        if p["dir"] == "1": out.append(f"{'':<16} dir 1 (starts in its folder; saves there go to this prefix, the original is never changed)")
        out += [f"{'':<16} {k} {v}" for k in PROGRAM_LISTS for v in p[k]]
    return out


def program_cfg(cfg, prog):
    """The prefix settings as this saved program runs: its variables and shared folders added to the prefix's, its workdir, sandbox permissions, display, sync, Windows version, WINEDEBUG and DXVK, VKD3D and MangoHud choices instead."""
    c = copy.deepcopy(cfg)
    for k in PROGRAM_PERMISSIONS + PROGRAM_SWITCHES:
        if prog[k]: c[k] = prog[k] == "1"
    for k in PROGRAM_CHOICES:
        if prog[k]: c[k] = prog[k]
    for k, key in PROGRAM_LISTS.items():
        for v in prog[k]: set_value(c, key, v)
    if prog["workdir"]: c["workdir"] = prog["workdir"]
    return c


def with_overrides(cfg, o):
    """A copy of cfg with the per-run flags (--env, --sync, --dxvk, --vkd3d, --debug, --no-pre) applied."""
    c = copy.deepcopy(cfg)
    for flag, key in OVERRIDE_KEYS.items():
        e = set_value(c, key, o[flag]) if flag in o else None
        if e: die(f"{flag}: {e}")
    for v in o.get("--env", []):
        e = set_value(c, "setenv", v)
        if e: die(f"--env {e}")
    if o.get("--no-pre"): c["pre_launch"] = ""
    return c
