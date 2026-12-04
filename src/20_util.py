#| 20_util: Messages, name rules, small helpers. No Wine or bubblewrap knowledge.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

def die(msg, code=1):
    print(f"winecask: {msg}", file=sys.stderr)
    sys.exit(code)


def warn(msg):
    print(f"winecask: {msg}", file=sys.stderr)


def name_ok(n):
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", n))


def unlock_tree(path):
    # overlayfs leaves work/work at mode 000, which plain rmtree skips without an error
    try: os.chmod(path, 0o700)
    except OSError: pass
    for root, dirs, _ in os.walk(path):
        for d in dirs:
            p = os.path.join(root, d)
            if not os.path.islink(p):
                try: os.chmod(p, 0o700)
                except OSError: pass


def rmtree_force(path):
    if os.path.islink(path): os.unlink(path); return True
    if not os.path.lexists(path): return True
    unlock_tree(path)
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.lexists(path)


def trash_path(path):
    """Move a file or folder into the user's trash (the freedesktop layout, so a file manager can restore it). Raises OSError when it can't, e.g. the trash is on another disk."""
    root = os.path.join(os.environ.get("XDG_DATA_HOME") or f"{HOME}/.local/share", "Trash")
    for d in ("files", "info"): os.makedirs(f"{root}/{d}", mode=0o700, exist_ok=True)
    base = os.path.basename(path.rstrip("/")); name, n = base, 1
    while True:
        if not os.path.lexists(f"{root}/files/{name}"):
            try: fd = os.open(f"{root}/info/{name}.trashinfo", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600); break
            except FileExistsError: pass
        n += 1; name = f"{base}.{n}"
    with os.fdopen(fd, "w") as f: f.write(f"[Trash Info]\nPath={urllib.parse.quote(os.path.abspath(path))}\nDeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
    try:
        if os.path.isdir(path) and not os.path.islink(path): unlock_tree(path)
        os.rename(path, f"{root}/files/{name}")
    except OSError:
        os.unlink(f"{root}/info/{name}.trashinfo"); raise


def check_name(n):
    if not name_ok(n): die(f"'{n}' is not a usable name (letters, digits, . _ - ; at most 48 characters, no leading symbol)")
    return n


def parse_bool(v):
    v = v.strip().lower()
    return True if v in ("1", "true", "yes", "on") else False if v in ("0", "false", "no", "off") else None


def tilde(p):
    return "~/" + p[len(HOME) + 1:] if p.startswith(HOME + "/") else p


def dedupe(xs):
    seen, out = set(), []
    for x in xs:
        if x not in seen: seen.add(x); out.append(x)
    return out


def parse_args(args, bools=(), values=(), lists=()):
    """Leading flags only (up to '--' or the first word). Returns ({flag: True | value | [values]}, rest); a flag in lists may repeat."""
    a, o = list(args), {}
    while a and a[0].startswith("-"):
        f = a.pop(0)
        if f == "--": break
        k, eq, v = f.partition("=")
        if f in bools: o[f] = True
        elif k in values or k in lists:
            if not eq:
                if not a: die(f"{k} needs a value")
                v = a.pop(0)
            if k in lists: o.setdefault(k, []).append(v)
            else: o[k] = v
        else: die(f"unknown option {f}")
    return o, a
