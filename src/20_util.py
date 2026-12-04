#| 20_util: Messages, name rules, small helpers. No Wine or bubblewrap knowledge.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

def die(msg, code=1):
    print(f"winecask: {msg}", file=sys.stderr)
    sys.exit(code)


def warn(msg):
    print(f"winecask: {msg}", file=sys.stderr)


def name_ok(n):
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", n))


def rmtree_force(path):
    # overlayfs leaves work/work at mode 000, which plain rmtree skips without an error
    if os.path.islink(path): os.unlink(path); return True
    if not os.path.lexists(path): return True
    try: os.chmod(path, 0o700)
    except OSError: pass
    for root, dirs, _ in os.walk(path):
        for d in dirs:
            p = os.path.join(root, d)
            if not os.path.islink(p):
                try: os.chmod(p, 0o700)
                except OSError: pass
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.lexists(path)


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
