#| 56_libcheck: Which system libraries a Wine build's own files need, and which of them this computer lacks. Reads the files; runs nothing from the build.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

LDCONFIG_RE = re.compile(r"^\s*(\S+) \(([^)]*)\) => ", re.M)
SONAME_RE = re.compile(rb"lib[\w+-]+\.so\.\d+")
LOADER_PREFIXES = ("ld-linux", "ld64", "linux-vdso", "linux-gate")


def host_libs():
    """{32: sonames, 64: sonames} that ldconfig lists as installed, or None when there is no ldconfig."""
    for exe in (shutil.which("ldconfig"), "/sbin/ldconfig", "/usr/sbin/ldconfig"):
        if not exe or not os.access(exe, os.X_OK): continue
        try: out = subprocess.run([exe, "-p"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError): continue
        libs = {32: set(), 64: set()}
        for name, info in LDCONFIG_RE.findall(out): libs[64 if "x86-64" in info else 32].add(name)
        return libs
    return None


def elf_needed(data):
    """The shared libraries an ELF file lists as needed (its DT_NEEDED entries); [] for anything that is not a dynamic ELF file."""
    if data[:4] != b"\x7fELF" or len(data) < 64 or data[5] != 1 or data[4] not in (1, 2): return []
    is64 = data[4] == 2
    if is64: off = struct.unpack_from("<Q", data, 0x20)[0]; size, num = struct.unpack_from("<HH", data, 0x36)
    else: off = struct.unpack_from("<I", data, 0x1C)[0]; size, num = struct.unpack_from("<HH", data, 0x2A)
    loads, dyn = [], None
    for i in range(num):
        p = off + i * size
        if p + size > len(data): return []
        if is64: kind, _, o, va, _, fsz, _ = struct.unpack_from("<IIQQQQQ", data, p)
        else: kind, o, va, _, fsz, _ = struct.unpack_from("<IIIIII", data, p)
        if kind == 1: loads.append((va, o, fsz))
        elif kind == 2: dyn = (o, fsz)
    if not dyn: return []
    fmt, step = ("<qQ", 16) if is64 else ("<iI", 8)
    needed, strtab = [], None
    for p in range(dyn[0], min(dyn[0] + dyn[1], len(data)) - step + 1, step):
        tag, val = struct.unpack_from(fmt, data, p)
        if tag == 0: break
        if tag == 1: needed.append(val)
        elif tag == 5: strtab = val
    if strtab is None: return []
    base = next((o + strtab - va for va, o, fsz in loads if va <= strtab < va + fsz), None)
    if base is None: return []
    out = []
    for n in needed:
        end = data.find(b"\0", base + n)
        if end > 0: out.append(data[base + n:end].decode("ascii", "replace"))
    return out


def wine_lib_gaps(wine, libs=None):
    """{bits: (needed, optional)}: the system libraries missing for this wine's 32- and 64-bit Unix side. needed are linked into its files, optional only appear as names it may load later. {} when ldconfig can't be read or the build has neither side."""
    libs = libs or host_libs()
    if not libs: return {}
    root = os.path.dirname(os.path.dirname(os.path.realpath(wine)))
    shipped = {n for _, _, names in os.walk(root) for n in names}
    out = {}
    for bits, kind in ((64, "x86_64-unix"), (32, "i386-unix")):
        files = [f for d in (f"{root}/lib*/wine/{kind}", f"{root}/lib*/*/wine/{kind}") for pat in ("*.so", "wine") for f in glob.glob(f"{d}/{pat}")]
        if not files: continue
        need, opt = set(), set()
        for f in files:
            try:
                with open(f, "rb") as fh: data = fh.read()
            except OSError: continue
            need.update(elf_needed(data)); opt.update(m.decode() for m in SONAME_RE.findall(data))
        have = libs[bits] | shipped
        gone = lambda names: sorted(n for n in names if n not in have and not n.startswith(LOADER_PREFIXES))
        out[bits] = (gone(need), gone(opt - need))
    return out


def libs_install_command(libs, pm, bits):
    q = " ".join(f"'{l}'" if bits == 32 else f"'{l}()(64bit)'" for l in libs)
    if pm == "dnf": return f"sudo dnf install {q}"
    if pm == "apt-get": return "apt-file search -x '/(" + "|".join(re.escape(l) for l in libs) + ")$'  then sudo apt install the packages" + (" with :i386" if bits == 32 else "")
    if pm == "pacman": return f"pacman -F {' '.join(libs)}  then install the packages" + (" (lib32-...)" if bits == 32 else "")
    if pm == "zypper": return "zypper what-provides " + " ".join(f"'{l}'" for l in libs) + ("  (the -32bit packages)" if bits == 32 else "")
    return "install the packages that provide: " + ", ".join(libs)


# Libraries games need: a missing one is a warning. Everything else Wine links to serves one optional feature.
ESSENTIAL_LIBS = ("libX", "libxkb", "libwayland", "libGL", "libEGL", "libOSMesa", "libvulkan", "libfreetype", "libfontconfig", "libpulse", "libasound", "libgnutls", "libdbus", "libudev", "libSDL2")
FEATURE_LIBS = (("video playback", ("libgst", "libav", "libsw", "libv4l")), ("cameras", ("libgphoto",)), ("scanners", ("libsane",)), ("USB devices", ("libusb",)), ("ISDN", ("libcapi",)),
                ("network shares", ("libnetapi",)), ("OpenCL", ("libOpenCL",)), ("printing", ("libcups",)), ("Kerberos login", ("libkrb", "libgssapi", "libk5")), ("smart cards", ("libpcsc",)), ("packet capture", ("libpcap",)))


LD_FIND_RE = re.compile(r"find library=(\S+) \[\d+\]; searching")
LD_INIT_RE = re.compile(r"calling init: (\S+)")
SYSTEM_DIRS = ("/usr/", "/lib", "/opt/")


def elf_bits(path):
    """32 or 64 from the ELF header of a file, None when it can't be read."""
    try:
        with open(path, "rb") as f: h = f.read(5)
    except OSError: return None
    return {1: 32, 2: 64}.get(h[4]) if h[:4] == b"\x7fELF" and len(h) == 5 else None


def loaded_report(text, pm=None):
    """Lines from a run with LD_DEBUG=libs: the system libraries games need that really loaded, and every library it looked for and never found. [] when the log has no LD_DEBUG lines."""
    inits = LD_INIT_RE.findall(text)
    if not inits: return []
    names = {os.path.basename(p) for p in inits}
    by_bits = {}
    for path in dedupe(p for p in inits if p.startswith(SYSTEM_DIRS) and os.path.basename(p).startswith(ESSENTIAL_LIBS)): by_bits.setdefault(elf_bits(path), []).append(os.path.basename(path))
    rows = [f"system libraries games need that it loaded" + (f" ({b}-bit)" if b else "") + ": " + ", ".join(sorted(set(ls))) for b, ls in sorted(by_bits.items(), key=lambda kv: kv[0] or 0)]
    for n in dedupe(LD_FIND_RE.findall(text)):
        if ".so" in n and not n.startswith(LOADER_PREFIXES) and not any(b == n or b.startswith(n + ".") for b in names): rows.append(f"it looked for {n} and did not find it: {lib_install_hint(n, pm)}")
    return rows


def lib_feature(lib):
    return next((name for name, prefixes in FEATURE_LIBS if lib.startswith(prefixes)), "other features")


def lib_gap_rows(builds, pm):
    """Doctor rows for [(label, wine)]: one list of missing libraries games need (with one install command per bit width), one note for the optional ones; the same library is never named twice."""
    miss, feats, checked = {}, {}, set()
    for label, wine in builds:
        for bits, (need, opt) in wine_lib_gaps(wine).items():
            checked.add(bits)
            for lib in need + opt:
                if lib.startswith(ESSENTIAL_LIBS):
                    e = miss.setdefault(bits, {}).setdefault(lib, [False, set()]); e[0] = e[0] or lib in need; e[1].add(label)
                else: feats.setdefault(lib_feature(lib), set()).add(lib)
    rows = []
    for bits in sorted(miss, reverse=True):
        libs = sorted(miss[bits]); users = sorted({l for e in miss[bits].values() for l in e[1]})
        rows.append(("WARN" if any(e[0] for e in miss[bits].values()) else "NOTE", f"{bits}-bit system libraries missing for {', '.join(users)}: {', '.join(libs)}"))
        rows.append(("NOTE", f"to fix: {libs_install_command(libs, pm, bits)}"))
    if checked and not miss: rows.append(("OK", "the system libraries games need are installed"))
    if feats: rows.append(("NOTE", "optional parts lack libraries, which only matters if you use them: " + "; ".join(f"{f} ({', '.join(sorted(ls))})" for f, ls in feats.items())))
    return rows
