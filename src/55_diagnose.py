#| 55_diagnose: Reads a Wine log and lists what failed: missing DLLs and system libraries, the module a crash address falls in, plugins loaded from the program's folder.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

LOADED_RE = re.compile(r'Loaded L?"([^"]+)" at ([0-9A-Fa-f]+): (\w+)')
MISSING_DLL_RE = re.compile(r'Library (\S+?\.dll)(?: \(which is needed by ([^)]*)\))? not found', re.I)
MISSING_SO_RE = re.compile(r"([\w.+-]+\.so[\w.]*): cannot open shared object file")
FAILED_LIB_RE = re.compile(r"failed to load (lib[\w+-]+)", re.I)
NO_DRIVER_RE = re.compile(r"No driver from (\S+) could be initialized")
CRASH_ADDR_RE = re.compile(r"Unhandled (?:exception 0x[0-9a-f]+|page fault on \w+ access to [0-9A-Fa-f]+) at address (?:0x)?([0-9A-Fa-f]+)")
GL_FAIL_RE = re.compile(r"Failed to get a GL context|Failed to create a window|no driver could be loaded", re.I)
MODE_FAIL_RE = re.compile(r"NtUserChangeDisplaySettings .* returned -2")
BACKTRACE_RE = re.compile(r"^Backtrace:\s*\n=>\d+ 0x([0-9A-Fa-f]+) (?:(\S+?)\+0x[0-9A-Fa-f]+\(.*?\) )?(?:\[[^\]]*\] )?in (\S+)", re.M)
HANDLER_RE = re.compile(r"calling handler at ([0-9A-Fa-f]+)")
ERR_RE = re.compile(r"^\S*?err:(\S+?):(\S+) (.*)$", re.M)
AUDIO_LIBS = ("libpulse.so.0", "libasound.so.2")
UNIXLIB_RE = re.compile(r'/(i386|x86_64)-unix/[^"\s]*": ([\w.+-]+\.so[\w.]*): cannot open')
HARMLESS_ERRS = (("wineboot:process_run_key", "winemenubuilder"), ("ntoskrnl:ZwLoadDriver", ""), ("wgl:get_window_unused_drawable", ""),    # err: lines most Wine runs print and that break nothing
                 ("d3d:wined3d_swapchain_resize_buffers", ""), ("dbghelp_msc:codeview_process_info", ""))


def package_manager():
    return next((m for m in ("dnf", "apt-get", "pacman", "zypper") if shutil.which(m)), None)


def lib_install_hint(lib, pm, bits=None):
    """A command that finds or installs the package holding system library `lib` (a soname like libgnutls.so.30, or a bare name like libgnutls); 32-bit programs need the 32-bit package."""
    versioned = ".so." in lib
    name = lib if ".so" in lib else f"{lib}.so"
    if pm == "dnf" and versioned and bits:
        return f"sudo dnf install '{lib}'" if bits == 32 else f"sudo dnf install '{lib}()(64bit)'"
    if pm == "dnf":
        return f"sudo dnf install '{lib}'  (64-bit: '{lib}()(64bit)')" if versioned else f"dnf provides '*/{name}.*'  then install the .i686 one for 32-bit programs"
    if pm == "apt-get": return f"apt-file search -x '/{re.escape(name)}'  then sudo apt install PACKAGE:i386 for 32-bit programs"
    if pm == "pacman": return f"pacman -F {name}  (32-bit programs: the lib32- package)"
    if pm == "zypper": return f"zypper what-provides '{name}'  (32-bit programs: the -32bit package)"
    return f"install the package that provides {lib}"


def module_at(mods, addr):
    """The loaded module with the highest base at or below addr: (name, base) or None. The log has no sizes, so this is the closest one, not a proof."""
    below = [(b, n) for n, b in mods if b <= addr]
    return (max(below)[1], max(below)[0]) if below else None


def dll_row(dll, who=""):
    verb = next((v for p, v in DLL_VERBS if dll.lower().startswith(p)), None)
    return f"missing Windows DLL {dll}" + (f" (needed by {who})" if who else "") + (f": winecask tricks NAME {verb}" if verb else "")


def pe_imports(data):
    """The DLL names a Windows program lists in its import table; [] for anything that is not a readable PE file."""
    try:
        if data[:2] != b"MZ": return []
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe:pe + 4] != b"PE\0\0": return []
        nsec, size_opt = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
        opt = pe + 24; magic = struct.unpack_from("<H", data, opt)[0]
        if magic not in (0x10B, 0x20B): return []
        rva = struct.unpack_from("<I", data, opt + (112 if magic == 0x20B else 96) + 8)[0]
        secs = [struct.unpack_from("<4I", data, opt + size_opt + 40 * i + 8) for i in range(nsec)]
        def off(r): return next(raw + r - va for vsize, va, rsize, raw in secs if va <= r < va + max(vsize, rsize))
        names, p = [], off(rva) if rva else None
        while p is not None:
            name = struct.unpack_from("<I", data, p + 12)[0]
            if not name: break
            q = off(name); names.append(data[q:data.index(b"\0", q)].decode("ascii", "replace")); p += 20
        return names
    except (struct.error, StopIteration, ValueError): return []


def wine_dll_names(wine):
    """Lowercase file names of the Windows DLLs this Wine build brings along."""
    names = set()
    for w in dedupe([wine, os.path.realpath(wine)]):
        root = os.path.dirname(os.path.dirname(w))
        for d in (f"{root}/lib*/wine", f"{root}/lib*/*/wine"):
            names.update(re.sub(r"\.so$", "", os.path.basename(f).lower()) for f in glob.glob(f"{d}/*-windows/*") + glob.glob(f"{d}/*"))
    return names


def missing_imports(name, prog):
    """Rows for the DLLs a saved program imports that are not in its own folder, the prefix's Windows folders or Wine's own DLLs; [] when there is nothing to check."""
    cfg = load_conf(name); p = cfg["programs"].get(prog); wine = resolve_runner(cfg["runner"])[0]
    if not p or not wine or not os.path.isfile(p["exe"]): return []
    try:
        with open(p["exe"], "rb") as f: data = f.read(1 << 26)
    except OSError: return []
    have = wine_dll_names(wine)
    for d in (os.path.dirname(p["exe"]), *(f"{private_home(name)}/.wine/drive_c/windows/{s}" for s in ("system32", "syswow64"))):
        try: have.update(n.lower() for n in os.listdir(d))
        except OSError: pass     # no such folder yet
    who = os.path.basename(p["exe"])
    return [dll_row(n, who) for n in dedupe(pe_imports(data)) if not n.lower().startswith(("api-ms-", "ext-ms-")) and n.lower() not in have]


def diagnose_header(name):
    """Lines for the top of a troubleshoot log, so the log alone says which Wine, host and settings it came from."""
    cfg = load_conf(name); wine = resolve_runner(cfg["runner"])[0]
    try: ver = subprocess.Popen([wine, "--version"], stdout=subprocess.PIPE, text=True).communicate()[0].strip() if wine else ""
    except OSError: ver = ""
    on = lambda k: "on" if cfg[k] else "off"
    return [f"# winecask {VERSION}, prefix {name}",
            f"# wine: {ver or 'unknown'} ({tilde(wine) if wine else 'not found'}), 32-bit: {(wine_32bit_mode(wine) if wine else None) or 'none'}",
            f"# host: {os.uname().sysname} {os.uname().release} {os.uname().machine}",
            f"# display {cfg['display'] or 'default'}, sync {cfg['sync'] or 'default'}, windows {cfg['winver'] or 'default'}, DXVK {on('dxvk')}, VKD3D {on('vkd3d')}, MangoHud {on('mangohud')}, GameMode {on('gamemode')}",
            "# ---"]


def diagnose_report(text, pm=None):
    """Lines saying what in a Wine log failed and what to install; [] when nothing is recognised."""
    out, mods, natives = [], [], []
    for m in LOADED_RE.finditer(text):
        path = m.group(1).replace("\\\\", "\\")
        mods.append((path.rsplit("\\", 1)[-1], int(m.group(2), 16)))
        if m.group(3) == "native" and not path.lower().startswith("c:\\windows"): natives.append(path)
    for m in MISSING_DLL_RE.finditer(text):
        out.append(dll_row(m.group(1), m.group(2) and m.group(2).strip('L"')))
    libs = dedupe(MISSING_SO_RE.findall(text) + FAILED_LIB_RE.findall(text))
    for m in NO_DRIVER_RE.finditer(text):
        tried = m.group(1).strip('L"')
        out.append(f"no audio driver started (tried {tried}): Wine could not load its audio libraries; check " + ", ".join(AUDIO_LIBS))
        libs += [l for l in AUDIO_LIBS if l not in libs]
    bits = {lib: 32 if arch == "i386" else 64 for arch, lib in UNIXLIB_RE.findall(text)}
    for lib in dedupe(libs): out.append(f"missing system library {lib}: {lib_install_hint(lib, pm, bits.get(lib))}")
    addrs = [int(a, 16) for a in CRASH_ADDR_RE.findall(text)]
    if "stack overflow" in text:
        handlers = [h.upper() for h in HANDLER_RE.findall(text)]
        if handlers: addrs.append(int(max(set(handlers), key=handlers.count), 16))
    bt = BACKTRACE_RE.search(text)
    if bt: out.append(f"crash address 0x{int(bt[1], 16):X} is in {bt[3]}" + (f" (function {bt[2]})" if bt[2] else ""))
    for a in dedupe(addrs):
        hit = module_at(mods, a) if not bt or a != int(bt[1], 16) else None
        if hit: out.append(f"crash address 0x{a:X} is {a - hit[1]:#x} bytes past the start of {hit[0]} (the nearest module loaded below it; the log has no sizes)")
    hint = []
    if GL_FAIL_RE.search(text):
        wl = "waylanddrv" in text or "winewayland" in text
        out.append("Wine could not open a window or an OpenGL context: usually a 32-bit graphics library is missing" + (" (the Wayland driver needs libwayland-egl)" if wl else ""))
        hint += ["libGL.so.1", "libEGL.so.1"] + (["libwayland-egl.so.1", "libwayland-client.so.0", "libxkbcommon.so.0"] if wl else ["libX11.so.6"])
    if MODE_FAIL_RE.search(text):
        out.append("the program asked for a screen mode Wine refused: the 32-bit libXrandr may be missing, or run it in a virtual desktop: winecask run NAME explorer /desktop=game,1280x720 PROGRAM")
        hint.append("libXrandr.so.2")
    for lib in dedupe(hint): out.append(f"check system library {lib}: {lib_install_hint(lib, pm)}")
    if natives: out.append(f"{len(natives)} DLL(s) loaded from outside Windows' own folders (mods or plugins): " + ", ".join(dedupe(p.rsplit("\\", 1)[-1] for p in natives)))
    errs = {}
    for ch, fn, msg in ERR_RE.findall(text):
        if any(f"{ch}:{fn}" == k and n in msg for k, n in HARMLESS_ERRS): continue
        errs[f"{ch}:{fn} {msg}"[:150]] = errs.get(f"{ch}:{fn} {msg}"[:150], 0) + 1
    for e, n in sorted(errs.items(), key=lambda kv: -kv[1])[:8]: out.append(f"err: {e}" + (f" (x{n})" if n > 1 else ""))
    return out
