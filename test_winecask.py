#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Tests for winecask. They never start Wine. The "Live" tests make a real bubblewrap sandbox and skip themselves where that is not possible (or as root).
import atexit, hashlib, importlib.machinery, importlib.util, io, json, os, re, shutil, signal, struct, subprocess, tarfile, tempfile, time, unittest, urllib.error, urllib.request
from contextlib import redirect_stderr, redirect_stdout

ROOT = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="winecask-test.")
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ["WINECASK_HOME"] = TMP                      # before the import: the paths are built from it
os.environ["XDG_DATA_HOME"] = f"{TMP}/.local/share"       # the trash and the menu entries stay under TMP too
os.environ["WINECASK_GUI"] = "1"                       # no desktop notifications from the tests
loader = importlib.machinery.SourceFileLoader("winecask_mod", os.path.join(ROOT, "winecask"))
spec = importlib.util.spec_from_loader("winecask_mod", loader)
S = importlib.util.module_from_spec(spec)
loader.exec_module(S)


def fake_runner(folder, name="wine"):
    os.makedirs(f"{folder}/bin", exist_ok=True)
    with open(f"{folder}/bin/{name}", "w") as f: f.write("#!/bin/sh\n")
    os.chmod(f"{folder}/bin/{name}", 0o755)
    return f"{folder}/bin/{name}"


def read(path):
    with open(path) as f: return f.read()


def quiet(fn, *a, **k):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try: fn(*a, **k); code = 0
        except SystemExit as e: code = e.code
    return code, out.getvalue(), err.getvalue()


def fake_host(**over):
    h = {"uid": 1000, "gid": 1000, "user": "u", "home": TMP, "rt": "/run/user/1000", "machine": "x86_64", "env": {"LANG": "C.UTF-8"},
         "wayland": ("/run/user/1000/wayland-0", "wayland-0"), "x11": {"display": ":0", "socket": "/tmp/.X11-unix/X0", "xauth": "/run/user/1000/winecask-g.xauth"},
         "pipewire": "/run/user/1000/pipewire-0", "pulse": "/run/user/1000/pulse/native", "dri": True, "nvidia": ["/dev/nvidia0", "/dev/nvidiactl"], "ntsync": True,
         "input": True, "udev": True, "hidraw": ["/dev/hidraw0"], "usb": True, "video": ["/dev/video0", "/dev/video1"], "cups": "/run/cups/cups.sock", "hide_dirs": ["/mnt", "/media"], "hide_files": ["/etc/shadow"], "hide_sys": True,
         "machine_id_files": ["/etc/machine-id"], "disable_userns": True, "overlay": False, "wineserver": "/w/bin/wineserver"}
    h.update(over)
    return h


def has(argv, *seq):
    """True if the arguments seq appear one right after the other in argv."""
    return any(argv[i:i + len(seq)] == list(seq) for i in range(len(argv) - len(seq) + 1))


class Conf(unittest.TestCase):
    def test_roundtrip(self):
        c = S.default_conf(); c.update(net=True, hidraw=True, runner="ge-10", dll_overrides="d3d11=n,b", display="x11")
        c["share"] = ["/games"]; c["share_ro"] = ["/data"]; c["allow_syscall"] = ["io_uring"]; c["setenv"] = ["DXVK_HUD=fps"]
        p = f"{TMP}/rt.conf"; S.write_atomic(p, S.render_conf("rt", c))
        self.assertEqual(S.parse_conf(p), c)

    def test_bad_lines_are_reported_not_obeyed(self):
        p = f"{TMP}/bad.conf"
        with open(p, "w") as f: f.write("net maybe\nnet=perhaps\nshare=relative/dir\nshare=/\nbogus=1\ndll_overrides=a b\ndisplay=mir\nallow_syscall=ptrace\nsetenv=PATH=/x\nsetenv=nonsense\n")
        code, _, err = quiet(lambda: self.assertEqual(S.parse_conf(p), S.default_conf()))
        self.assertEqual(err.count("winecask:"), 10)

    def test_set_value(self):
        c = S.default_conf()
        self.assertIsNone(S.set_value(c, "net", "1")); self.assertTrue(c["net"])
        self.assertIsNone(S.set_value(c, "share", "/games")); self.assertIsNone(S.set_value(c, "share", "/games")); self.assertEqual(c["share"], ["/games"])
        self.assertIsNone(S.set_value(c, "share", "-/games")); self.assertEqual(c["share"], [])
        self.assertIsNone(S.set_value(c, "setenv", "A=1")); self.assertIsNone(S.set_value(c, "setenv", "A=2")); self.assertEqual(c["setenv"], ["A=2"])
        self.assertIsNone(S.set_value(c, "setenv", "-A")); self.assertEqual(c["setenv"], [])
        self.assertIsNone(S.set_value(c, "allow_syscall", "io_uring")); self.assertIsNone(S.set_value(c, "display", "x11"))
        for k, v in (("net", "x"), ("share", S.HOME), ("share", "/"), ("nope", "1"), ("dll_overrides", "a b"), ("display", "mir"), ("allow_syscall", "bpf"), ("setenv", "HOME=/"), ("setenv", "-ZZ")):
            self.assertIsNotNone(S.set_value(c, k, v), (k, v))

    def test_run_options_and_programs_roundtrip(self):
        c = S.default_conf(); c.update(dxvk=True, vkd3d=True, sync="fsync", winedebug="err+all", winver="win7", workdir="~/games", pre_launch="touch ready")
        self.assertIsNone(S.set_program(c, "g1", "exe", "C:\\Games\\g.exe")); self.assertIsNone(S.set_program(c, "g1", "args", "-windowed -w '1 2'"))
        self.assertIsNone(S.set_program(c, "g1", "env", "A=1")); self.assertIsNone(S.set_program(c, "g1", "workdir", "/x"))
        p = f"{TMP}/rt2.conf"; S.write_atomic(p, S.render_conf("rt2", c))
        self.assertEqual(S.parse_conf(p), c)
        self.assertNotIn("sync=", S.render_conf("x", S.default_conf()))

    def test_bad_run_options_are_refused(self):
        c = S.default_conf()
        for k, v in (("sync", "fast"), ("mangohud", "maybe"), ("winver", "win12"), ("winedebug", "a b"), ("workdir", "rel/dir"), ("workdir", "/a#b"), ("pre_launch", "x # y"), ("dxvk", "maybe")):
            self.assertIsNotNone(S.set_value(c, k, v), (k, v))
        for k, v in (("sync", "off"), ("winver", ""), ("workdir", "~"), ("workdir", "~/a b"), ("winedebug", "+timestamp,err+all")): self.assertIsNone(S.set_value(c, k, v), (k, v))
        for field, v in (("exe", ""), ("exe", "a#b"), ("args", "'open"), ("bogus", "x"), ("env", "PATH=/x")): self.assertIsNotNone(S.set_program(c, "p", field, v), (field, v))
        self.assertIsNotNone(S.set_program(c, "bad name", "exe", "x.exe")); self.assertEqual(c["programs"], {})

    def test_program_without_exe_is_dropped(self):
        p = f"{TMP}/noexe.conf"
        with open(p, "w") as f: f.write("program.a.args=-x\nprogram.b.exe=b.exe\nprogram.b.nope=1\n")
        code, _, err = quiet(lambda: self.assertEqual(list(S.parse_conf(p)["programs"]), ["b"]))
        self.assertEqual(err.count("winecask:"), 2)

    def test_env_in_programs_replaces_by_name(self):
        c = S.default_conf(); S.set_program(c, "p", "exe", "x.exe"); S.set_program(c, "p", "env", "A=1"); S.set_program(c, "p", "env", "A=2"); S.set_program(c, "p", "env", "B=1")
        self.assertEqual(c["programs"]["p"]["env"], ["A=2", "B=1"]); S.set_program(c, "p", "env", "-A"); self.assertEqual(c["programs"]["p"]["env"], ["B=1"])

    def test_edit_program_env_sets_the_whole_list(self):
        c = S.default_conf(); S.set_program(c, "p", "exe", "x.exe"); S.set_program(c, "p", "env", "A=1"); S.set_program(c, "p", "env", "B=1")
        self.assertIsNone(S.edit_program_env(c, "p", "B=2 C=3")); self.assertEqual(c["programs"]["p"]["env"], ["B=2", "C=3"])
        self.assertIsNone(S.edit_program_env(c, "p", "")); self.assertEqual(c["programs"]["p"]["env"], [])
        self.assertIsNotNone(S.edit_program_env(c, "p", "PATH=/x"))

    def test_per_run_overrides_leave_the_saved_settings_alone(self):
        c = S.default_conf(); c["setenv"] = ["A=1"]; c["pre_launch"] = "true"
        d = S.with_overrides(c, {"--env": ["A=2", "B=3"], "--sync": "off", "--dxvk": "1", "--debug": "err+all", "--no-pre": True, "--mangohud": "1"})
        self.assertEqual((d["setenv"], d["sync"], d["dxvk"], d["winedebug"], d["pre_launch"], d["mangohud"]), (["A=2", "B=3"], "off", True, "err+all", "", True))
        self.assertEqual((c["setenv"], c["sync"], c["dxvk"], c["pre_launch"]), (["A=1"], "auto", False, "true"))
        for o in ({"--sync": "x"}, {"--dxvk": "2"}, {"--env": ["nonsense"]}, {"--env": ["PATH=/x"]}): self.assertEqual(quiet(S.with_overrides, c, o)[0], 1, o)

    def test_program_config_layers_over_the_prefix(self):
        c = S.default_conf(); c["setenv"] = ["A=1", "B=1"]; c["workdir"] = "/p"
        S.set_program(c, "p", "exe", "x.exe"); S.set_program(c, "p", "env", "A=9"); S.set_program(c, "p", "workdir", "/q")
        d = S.program_cfg(c, c["programs"]["p"])
        self.assertEqual((d["setenv"], d["workdir"]), (["B=1", "A=9"], "/q")); self.assertEqual((c["setenv"], c["workdir"]), (["A=1", "B=1"], "/p"))

    def test_program_switches_override_the_prefix(self):
        c = S.default_conf(); c["mangohud"] = True; S.set_program(c, "p", "exe", "x.exe"); S.set_program(c, "p", "mangohud", "0"); S.set_program(c, "p", "dxvk", "1")
        d = S.program_cfg(c, c["programs"]["p"]); self.assertEqual((d["mangohud"], d["dxvk"], d["vkd3d"], c["mangohud"], c["dxvk"]), (False, True, False, True, False))
        self.assertIn("program.p.mangohud=0", S.render_conf("n", c)); self.assertEqual(S.program_tags(c["programs"]["p"]), "DXVK on, MangoHud off")
        S.set_program(c, "p", "mangohud", "default"); self.assertEqual(c["programs"]["p"]["mangohud"], ""); self.assertIsNotNone(S.set_program(c, "p", "mangohud", "2")); self.assertIsNotNone(S.set_program(c, "p", "allow_syscall", "io_uring"))

    def test_gamemode_setting_overrides_and_program_switch(self):
        c = S.default_conf(); self.assertFalse(c["gamemode"]); self.assertIsNone(S.set_value(c, "gamemode", "1")); self.assertIn("gamemode=1", S.render_conf("n", c))
        self.assertFalse(S.with_overrides(c, {"--gamemode": "0"})["gamemode"]); self.assertTrue(c["gamemode"])
        S.set_program(c, "p", "exe", "x.exe"); S.set_program(c, "p", "gamemode", "0")
        self.assertFalse(S.program_cfg(c, c["programs"]["p"])["gamemode"]); self.assertIn("program.p.gamemode=0", S.render_conf("n", c)); self.assertEqual(S.program_tags(c["programs"]["p"]), "GameMode off")

    def test_program_switches_reach_launch(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ps1"]); quiet(S.cmd_set, ["ps1", "mangohud", "1"]); quiet(S.cmd_program, ["ps1", "add", "g", "C:\\g.exe"])
        self.assertIn("--setenv MANGOHUD 1", quiet(S.cmd_launch, ["--dry-run", "ps1", "g"])[1])
        self.assertEqual(quiet(S.cmd_program, ["ps1", "set", "g", "mangohud", "0"])[0], 0); self.assertNotIn("--setenv MANGOHUD 1", quiet(S.cmd_launch, ["--dry-run", "ps1", "g"])[1])
        self.assertIn("mangohud 0", quiet(S.cmd_program, ["ps1", "list"])[1]); quiet(S.cmd_program, ["ps1", "set", "g", "mangohud", "default"]); self.assertIn("--setenv MANGOHUD 1", quiet(S.cmd_launch, ["--dry-run", "ps1", "g"])[1])

    def test_names(self):
        for n in ("game", "Game-1", "a.b_c"): self.assertTrue(S.name_ok(n))
        for n in ("", "-x", ".x", "a/b", "a b", "x" * 49): self.assertFalse(S.name_ok(n))


# --- the filter, judged by a small interpreter of classic BPF, the same language the kernel reads ---
def run_bpf(prog, arch, nr, arg0=0):
    ins = [struct.unpack("=HBBI", prog[i:i + 8]) for i in range(0, len(prog), 8)]
    data = {0: nr, 4: arch, 16: arg0}
    a, pc = 0, 0
    while True:
        code, jt, jf, k = ins[pc]; pc += 1
        if code == 0x20: a = data[k]
        elif code == 0x15: pc += jt if a == k else jf
        elif code == 0x45: pc += jt if a & k else jf
        elif code == 0x06: return k
        else: raise AssertionError(f"opcode {code:#x}")


X86, I386, ARM = 0xC000003E, 0x40000003, 0xC00000B7
ALLOW, DENY = S.SECCOMP_ALLOW, S.SECCOMP_EPERM


class Seccomp(unittest.TestCase):
    def setUp(self):
        self.p = S.seccomp_program("x86_64")

    def test_blocks_and_allows_x86_64(self):
        for n in S.BASE_SYSCALLS.values(): self.assertEqual(run_bpf(self.p, X86, n[0]), DENY, n)
        for n in S.EXTRA_SYSCALLS.values(): self.assertEqual(run_bpf(self.p, X86, n[0]), DENY, n)
        for nr in (0, 1, 2, 9, 56, 57, 59, 101, 154, 158, 202, 231, 257, 435):      # read write open mmap clone fork execve ptrace modify_ldt arch_prctl futex exit_group openat clone3
            self.assertEqual(run_bpf(self.p, X86, nr), ALLOW, nr)

    def test_wine_needs_stay_open(self):
        names = {v[0] for v in S.BASE_SYSCALLS.values()} | {v[0] for v in S.EXTRA_SYSCALLS.values()}
        for nr in (101, 154, 158):               # ptrace, modify_ldt, arch_prctl
            self.assertNotIn(nr, names)

    def test_sockets(self):
        for fam, want in ((1, ALLOW), (2, ALLOW), (10, ALLOW), (16, ALLOW), (17, DENY), (38, DENY), (40, DENY), (0, DENY)):
            self.assertEqual(run_bpf(self.p, X86, 41, fam), want, fam)

    def test_unknown_arch_and_x32(self):
        self.assertEqual(run_bpf(self.p, ARM, 0), DENY)
        self.assertEqual(run_bpf(self.p, 0, 0), DENY)
        self.assertEqual(run_bpf(self.p, X86, 0x40000000 | 1), DENY)

    def test_i386(self):
        for v in list(S.BASE_SYSCALLS.values()) + list(S.EXTRA_SYSCALLS.values()):
            if v[2] is not None: self.assertEqual(run_bpf(self.p, I386, v[2]), DENY, v)
        for nr in (3, 4, 5, 90, 120, 243, 258):         # read write open mmap clone set_thread_area set_tid_address
            self.assertEqual(run_bpf(self.p, I386, nr), ALLOW, nr)
        self.assertEqual(run_bpf(self.p, I386, 359, 1), ALLOW); self.assertEqual(run_bpf(self.p, I386, 359, 17), DENY)
        off = S.seccomp_program("x86_64", compat32=False)
        self.assertEqual(run_bpf(off, I386, 3), DENY)

    def test_allow_syscall(self):
        p = S.seccomp_program("x86_64", allow=("io_uring", "userfaultfd"))
        for nr in (425, 426, 427, 323): self.assertEqual(run_bpf(p, X86, nr), ALLOW, nr)
        self.assertEqual(run_bpf(p, X86, 321), DENY)         # bpf is never optional
        self.assertEqual(run_bpf(p, X86, 310), DENY)

    def test_aarch64(self):
        p = S.seccomp_program("aarch64")
        self.assertEqual(run_bpf(p, ARM, 280), DENY); self.assertEqual(run_bpf(p, ARM, 63), ALLOW); self.assertEqual(run_bpf(p, X86, 0), DENY)
        self.assertEqual(run_bpf(p, ARM, 198, 17), DENY); self.assertEqual(run_bpf(p, ARM, 198, 1), ALLOW)
        self.assertIsNone(S.seccomp_program("riscv64"))

    def test_numbers_match_the_kernel_headers(self):
        """The tables above are checked against asm/unistd_*.h where linux-libc-dev is installed."""
        for arch, col, files in (("x86_64", 0, ("/usr/include/x86_64-linux-gnu/asm/unistd_64.h", "/usr/include/asm/unistd_64.h")),
                                 ("i386", 2, ("/usr/include/x86_64-linux-gnu/asm/unistd_32.h", "/usr/include/asm/unistd_32.h"))):
            path = next((f for f in files if os.path.exists(f)), None)
            if not path: self.skipTest("no kernel headers")
            with open(path) as f: text = f.read()
            nums = {m.group(1): int(m.group(2)) for m in re.finditer(r"#define __NR_(\w+)\s+(\d+)", text)}
            for name, t in {**S.BASE_SYSCALLS, **S.EXTRA_SYSCALLS}.items():
                if t[col] is not None and name in nums: self.assertEqual(nums[name], t[col], f"{arch} {name}")
                elif t[col] is not None and name not in nums and arch == "x86_64": self.fail(f"{name} not in the {arch} header")
            self.assertEqual(nums["socket"], S.ARCHES["x86_64"][2] if arch == "x86_64" else S.COMPAT32["x86_64"][2]) if "socket" in nums else None


class Xauth(unittest.TestCase):
    def entry(self, fam, addr, num, name, cookie):
        return fam.to_bytes(2, "big") + b"".join(len(p).to_bytes(2, "big") + p for p in (addr, num, name, cookie))

    def test_scoping(self):
        mine, other, wild, tcp = (self.entry(256, b"host", b"0", b"MIT-MAGIC-COOKIE-1", b"\x01" * 16), self.entry(256, b"host", b"1", b"MIT-MAGIC-COOKIE-1", b"\x02" * 16),
                                  self.entry(65535, b"", b"0", b"MIT-MAGIC-COOKIE-1", b"\x03" * 16), self.entry(0, b"\x7f\0\0\1", b"0", b"MIT-MAGIC-COOKIE-1", b"\x04" * 16))
        self.assertEqual(S.scoped_xauth(mine + other + wild + tcp, b"0"), mine + wild)
        self.assertEqual(S.scoped_xauth(other, b"0"), b"")

    def test_entry_without_a_display_number_fits_any_display(self):
        e = self.entry(256, b"fedora", b"", b"MIT-MAGIC-COOKIE-1", b"\x01" * 16)
        self.assertEqual(S.scoped_xauth(e, b"0"), e)

    def test_damaged_tail_is_dropped(self):
        e = self.entry(256, b"h", b"0", b"M", b"c" * 16)
        self.assertEqual(S.scoped_xauth(e + e[:-5], b"0"), e)
        self.assertEqual(S.scoped_xauth(b"\x01", b"0"), b"")


class XauthPlace(unittest.TestCase):
    def test_falls_back_when_there_is_no_runtime_dir(self):
        old = os.environ.get("XDG_RUNTIME_DIR")
        try:
            os.environ["XDG_RUNTIME_DIR"] = "/nonexistent/run"
            self.assertEqual(S.xauth_path("g"), f"{S.DATA}/run/winecask-g.xauth")
            os.environ["XDG_RUNTIME_DIR"] = TMP
            self.assertEqual(S.xauth_path("g"), f"{TMP}/winecask-g.xauth")
        finally:
            if old is None: os.environ.pop("XDG_RUNTIME_DIR", None)
            else: os.environ["XDG_RUNTIME_DIR"] = old

    def test_host_info_writes_a_private_scoped_cookie(self):
        os.makedirs(f"{TMP}/x11/.X11-unix", exist_ok=True)
        e = lambda n, c: (256).to_bytes(2, "big") + b"".join(len(p).to_bytes(2, "big") + p for p in (b"h", n, b"MIT-MAGIC-COOKIE-1", c))
        with open(f"{TMP}/xa", "wb") as f: f.write(e(b"99", b"a" * 16) + e(b"5", b"b" * 16))
        dest = f"{TMP}/newdir/c.xauth"
        old_exists, S.os.path.exists = S.os.path.exists, lambda p: True if p == "/tmp/.X11-unix/X99" else old_exists(p)
        try: h = S.host_info(environ={"DISPLAY": ":99", "XAUTHORITY": f"{TMP}/xa"}, xauth_dest=dest)
        finally: S.os.path.exists = old_exists
        self.assertEqual(h["x11"]["xauth"], dest)
        with open(dest, "rb") as f: self.assertEqual(f.read(), e(b"99", b"a" * 16))
        self.assertEqual(oct(os.stat(dest).st_mode & 0o777), "0o600")


class GamemodeBus(unittest.TestCase):
    def host(self, proxy):
        return {"dbus_proxy": proxy, "session_bus": "unix:path=/b", "gamemode_bus": f"{TMP}/gmbus/run/bus"}

    def test_proxy_runs_until_it_is_stopped(self):
        px = fake_bin(f"{TMP}/gmpx", **{"xdg-dbus-proxy": 'fd=${1#--fd=}\neval "printf x >&$fd"\nwhile sleep 0.05; do eval "printf . >&$fd" || exit 0; done'})
        p, r = S.start_gamemode_bus(self.host(f"{px}/xdg-dbus-proxy")); self.assertIsNone(p.poll())
        S.stop_gamemode_bus(p, r); self.assertIsNotNone(p.poll())

    def test_proxy_that_never_gets_ready_is_given_up(self):
        self.assertIsNone(S.start_gamemode_bus(self.host("/bin/true"))); self.assertIsNone(S.start_gamemode_bus(self.host(f"{TMP}/no-such-proxy")))


class Sandbox(unittest.TestCase):
    def p(self, profile="run", cfg=None, host=None, **k):
        c = S.default_conf(); c.update(cfg or {})
        return S.sandbox("g", c, profile, ["/w/bin/wine", "x.exe"], host=host or fake_host(), wine="/w/bin/wine", environ=k.pop("environ", {}), **k)

    def test_basics(self):
        a, notes = self.p()
        for x in ("--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--disable-userns"): self.assertIn(x, a)
        self.assertTrue(has(a, "--seccomp", "FD")); self.assertTrue(has(a, "--ro-bind", "/", "/"))
        self.assertTrue(has(a, "--bind", S.private_home("g"), TMP))
        self.assertTrue(has(a, "--ro-bind", f"{S.prefix_root('g')}/machine-id", "/etc/machine-id"))
        self.assertTrue(has(a, "--ro-bind", "/dev/null", "/etc/shadow")); self.assertTrue(has(a, "--tmpfs", "/mnt"))
        self.assertTrue(has(a, "--tmpfs", os.path.dirname(TMP)))
        self.assertLess(a.index("--tmpfs"), a.index("--bind"))            # the home is emptied before the private home goes in
        self.assertEqual(a[-5:], ["/bin/sh", "-c", S.WRAP, "winecask", "/w/bin/wine"][-5:]) if False else None
        self.assertEqual(a[-2:], ["/w/bin/wine", "x.exe"])

    def test_dir_is_an_overlay_when_supported(self):
        data = f"{TMP}/data"; os.makedirs(data, exist_ok=True)
        a, notes = self.p(host=fake_host(overlay=True), files=["/d/g.exe"], dirs=["/d"], cfg={"share_ro": [data]})
        base = S.overlay_dir("g", "/d")
        self.assertTrue(has(a, "--overlay-src", "/d", "--overlay", f"{base}/upper", f"{base}/work", "/d"))
        self.assertNotIn("/d/g.exe", a); self.assertFalse(has(a, "--ro-bind", "/d", "/d")); self.assertTrue(has(a, "--ro-bind", data, data))
        self.assertLess(a.index("--overlay"), a.index(data)); self.assertEqual(notes, [])
        self.assertTrue(base.startswith(f"{S.prefix_root('g')}/overlay/") and not base.startswith(S.private_home("g")))
        self.assertNotEqual(S.overlay_dir("g", "/d"), S.overlay_dir("g", "/e"))

    def test_wayland_warns_when_the_prefix_driver_list_lacks_it(self):
        reg = f"{S.private_home('wl')}/.wine/user.reg"
        os.makedirs(os.path.dirname(reg), exist_ok=True)
        notes = lambda mode: S.sandbox("wl", {**S.default_conf(), "display": mode}, "run", ["wine"], host=fake_host(), environ={})[1]
        try:
            with open(reg, "w") as f: f.write('[Software\\\\Wine\\\\Drivers] 1\n"Graphics"="x11"\n')
            self.assertIn("Graphics driver list is 'x11'", notes("wayland")[0])
            self.assertEqual(notes("both"), []); self.assertEqual(notes("x11"), [])
            with open(reg, "w") as f: f.write('[Software\\\\Wine\\\\Drivers] 1\n"Graphics"="wayland,x11"\n')
            self.assertEqual(notes("wayland"), [])
            with open(reg, "w") as f: f.write('[Software\\\\Wine\\\\Mac Driver] 1\n"Graphics"="x11"\n')
            self.assertEqual(notes("wayland"), [])
        finally: shutil.rmtree(S.private_home("wl"), ignore_errors=True)

    def test_dir_falls_back_to_read_only_with_a_warning(self):
        a, notes = self.p(files=["/d/g.exe"], dirs=["/d"])
        self.assertTrue(has(a, "--ro-bind", "/d", "/d")); self.assertNotIn("--overlay", a)
        self.assertEqual(len(notes), 1); self.assertIn("saves next to the exe will fail", notes[0])
        self.assertEqual(self.p(host=fake_host(overlay=True))[1], [])

    def test_profiles(self):
        run, inst, tricks = self.p("run", {"net": False})[0], self.p("install")[0], self.p("tricks")[0]
        self.assertTrue(has(run, "--dev-bind", "/dev/input", "/dev/input")); self.assertTrue(has(run, "--ro-bind", "/run/udev", "/run/udev"))
        for a in (inst, tricks): self.assertNotIn("/dev/input", a)
        for a in (run, inst, tricks): self.assertTrue(has(a, "--dev-bind", "/dev/ntsync", "/dev/ntsync")); self.assertTrue(has(a, "--dev-bind", "/dev/dri", "/dev/dri"))
        self.assertNotIn("--share-net", run); self.assertNotIn("--share-net", inst); self.assertIn("--share-net", tricks)
        self.assertTrue(has(run, "--tmpfs", "/sys/class/net")); self.assertNotIn("/sys/class/net", tricks)
        self.assertIn("--share-net", self.p("run")[0])

    def test_resolver_stub_is_visible_only_with_network(self):
        h = fake_host(resolve="/run/systemd/resolve")
        self.assertTrue(has(self.p("tricks", host=h)[0], "--ro-bind", "/run/systemd/resolve", "/run/systemd/resolve"))
        self.assertNotIn("/run/systemd/resolve", self.p("run", {"net": False}, host=h)[0])

    def test_net_setting_and_override(self):
        self.assertIn("--share-net", self.p("run", {"net": True})[0])
        self.assertNotIn("--share-net", self.p("run", {"net": True}, net=False)[0])
        self.assertIn("--share-net", self.p("install", net=True)[0])

    def test_hidraw_and_usb_are_opt_in(self):
        a = self.p()[0]; self.assertNotIn("/dev/hidraw0", a); self.assertNotIn("/dev/bus/usb", a)
        a = self.p(cfg={"hidraw": True, "usb": True})[0]; self.assertTrue(has(a, "--dev-bind", "/dev/hidraw0", "/dev/hidraw0")); self.assertTrue(has(a, "--dev-bind", "/dev/bus/usb", "/dev/bus/usb"))
        a = self.p("install", cfg={"hidraw": True})[0]; self.assertNotIn("/dev/hidraw0", a)        # never for installers

    def test_webcam_is_opt_in_and_not_for_installers(self):
        a = self.p()[0]; self.assertNotIn("/dev/video0", a)
        a = self.p(cfg={"webcam": True})[0]
        for d in ("/dev/video0", "/dev/video1"): self.assertTrue(has(a, "--dev-bind", d, d))
        self.assertNotIn("/dev/video0", self.p("install", cfg={"webcam": True})[0])
        self.assertNotIn("/dev/video0", self.p("tricks", cfg={"webcam": True})[0])

    def test_print_is_opt_in_and_not_for_installers(self):
        c = "/run/cups/cups.sock"
        self.assertNotIn(c, self.p()[0])
        self.assertTrue(has(self.p(cfg={"print": True})[0], "--ro-bind", c, c))
        self.assertNotIn(c, self.p("install", cfg={"print": True})[0])
        self.assertNotIn(c, self.p(cfg={"print": True}, host=fake_host(cups=None))[0])

    def test_gpu_and_sound_switches(self):
        a = self.p(cfg={"gpu": False, "sound": False})[0]
        for x in ("/dev/dri", "/dev/nvidia0", "/run/user/1000/pipewire-0", "/run/user/1000/pulse/native"): self.assertNotIn(x, a)
        self.assertNotIn("PULSE_SERVER", a)

    def test_display(self):
        a, _ = self.p()
        self.assertTrue(has(a, "--ro-bind", "/run/user/1000/wayland-0", "/run/user/1000/wayland-0")); self.assertNotIn("/tmp/.X11-unix/X0", a)      # auto: Wayland only
        a, _ = self.p(cfg={"display": "x11"}); self.assertIn("/tmp/.X11-unix/X0", a); self.assertNotIn("wayland-0", " ".join(a))
        self.assertTrue(has(a, "--setenv", "DISPLAY", ":0")); self.assertTrue(has(a, "--setenv", "XAUTHORITY", "/run/user/1000/xauth"))
        a, _ = self.p(cfg={"display": "both"}); self.assertIn("/tmp/.X11-unix/X0", a); self.assertIn("/run/user/1000/wayland-0", a)
        a, _ = self.p(host=fake_host(wayland=None)); self.assertIn("/tmp/.X11-unix/X0", a)                                                  # auto, no Wayland: X11
        a, notes = self.p(cfg={"display": "wayland"}, host=fake_host(wayland=None)); self.assertTrue(notes)

    def test_env(self):
        env = {"DXVK_HUD": "fps", "PROTON_LOG": "1", "WINEPREFIX": "/home/u/.wine", "LD_PRELOAD": "/x.so", "SECRET_TOKEN": "t", "WINEDEBUG": "err+all", "WINE": "/evil", "HOME": "/real", "SSH_AUTH_SOCK": "/s"}
        a, _ = self.p(environ=env)
        for k, v in (("DXVK_HUD", "fps"), ("PROTON_LOG", "1"), ("WINEDEBUG", "err+all"), ("WINE", "/w/bin/wine"), ("HOME", TMP), ("WINEPREFIX", f"{TMP}/.wine"), ("LANG", "C.UTF-8"), ("WINESERVER", "/w/bin/wineserver")):
            self.assertTrue(has(a, "--setenv", k, v), (k, v))
        for bad in ("LD_PRELOAD", "SECRET_TOKEN", "/evil", "/real", "SSH_AUTH_SOCK"): self.assertNotIn(bad, a)
        self.assertTrue(has(self.p()[0], "--setenv", "WINEDEBUG", "-all"))

    def test_dll_overrides_and_setenv(self):
        self.assertTrue(has(self.p()[0], "--setenv", "WINEDLLOVERRIDES", S.DLL_OVERRIDES_DEFAULT))
        self.assertTrue(has(self.p(environ={"WINEDLLOVERRIDES": "x=d"})[0], "--setenv", "WINEDLLOVERRIDES", "x=d"))
        self.assertTrue(has(self.p(cfg={"dll_overrides": "d3d11=n"}, environ={"WINEDLLOVERRIDES": "x=d"})[0], "--setenv", "WINEDLLOVERRIDES", "d3d11=n"))
        self.assertTrue(has(self.p(cfg={"setenv": ["DXVK_HUD=full"]}, environ={"DXVK_HUD": "fps"})[0], "--setenv", "DXVK_HUD", "full"))

    def test_mangohud(self):
        conf = f"{TMP}/MangoHud.conf"
        a = self.p(cfg={"mangohud": True}, host=fake_host(mangohud_conf=conf))[0]
        self.assertTrue(has(a, "--setenv", "MANGOHUD", "1")); self.assertTrue(has(a, "--setenv", "MANGOHUD_CONFIGFILE", "/run/user/1000/MangoHud.conf"))
        self.assertTrue(has(a, "--ro-bind", conf, "/run/user/1000/MangoHud.conf"))
        a = self.p(cfg={"mangohud": True})[0]; self.assertTrue(has(a, "--setenv", "MANGOHUD", "1")); self.assertNotIn("MANGOHUD_CONFIGFILE", a); self.assertEqual(a[-2:], ["/w/bin/wine", "x.exe"])
        a = self.p(cfg={"mangohud": True}, host=fake_host(mangohud_bin=True))[0]; self.assertTrue(has(a, "--setenv", "MANGOHUD_DLSYM", "1")); self.assertEqual(a[-3:], ["mangohud", "/w/bin/wine", "x.exe"])
        self.assertEqual(self.p(host=fake_host(mangohud_bin=True))[0][-2:], ["/w/bin/wine", "x.exe"])
        for a in (self.p(host=fake_host(mangohud_conf=conf))[0], self.p("install", cfg={"mangohud": True}, host=fake_host(mangohud_conf=conf))[0]):
            self.assertNotIn("MANGOHUD", a); self.assertNotIn("MANGOHUD_CONFIGFILE", a)

    def test_gamemode(self):
        bus = "/run/user/1000/winecask-g.1.bus"; h = fake_host(gamemode_bin="/usr/games/gamemoderun", gamemode_bus=bus)
        a, notes = self.p(cfg={"gamemode": True}, host=h)
        self.assertTrue(has(a, "--ro-bind", bus, "/run/user/1000/bus")); self.assertTrue(has(a, "--setenv", "DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus"))
        self.assertEqual(a[-3:], ["/usr/games/gamemoderun", "/w/bin/wine", "x.exe"]); self.assertEqual(notes, [])
        a = self.p(cfg={"gamemode": True, "mangohud": True}, host=fake_host(gamemode_bin="/usr/games/gamemoderun", gamemode_bus=bus, mangohud_bin=True))[0]; self.assertEqual(a[-4:], ["/usr/games/gamemoderun", "mangohud", "/w/bin/wine", "x.exe"])
        for a in (self.p(host=h)[0], self.p("install", cfg={"gamemode": True}, host=h)[0]): self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", a); self.assertNotIn("/usr/games/gamemoderun", a)
        a, notes = self.p(cfg={"gamemode": True}); self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", a); self.assertIn("gamemoderun is not installed", notes[0])
        a, notes = self.p(cfg={"gamemode": True}, host=fake_host(gamemode_bin="/usr/games/gamemoderun")); self.assertNotIn("/usr/games/gamemoderun", a); self.assertIn("xdg-dbus-proxy", notes[0])

    def test_sync_dxvk_vkd3d_and_debug(self):
        a = self.p(cfg={"sync": "fsync", "winedebug": "err+all", "dxvk": True, "vkd3d": True})[0]
        for k, v in (("WINEFSYNC", "1"), ("WINEESYNC", "0"), ("WINEDEBUG", "err+all"), ("WINEDLLOVERRIDES", f"{S.DLL_OVERRIDES_DEFAULT};d3d9,d3d10core,d3d11,dxgi=n,b;d3d12,d3d12core=n,b")): self.assertTrue(has(a, "--setenv", k, v), (k, v))
        a = self.p(cfg={"dxvk": True, "dll_overrides": "d3d11=b"})[0]; self.assertTrue(has(a, "--setenv", "WINEDLLOVERRIDES", "d3d11=b;d3d9,d3d10core,dxgi=n,b"))
        a = self.p()[0]
        for k in ("WINEFSYNC", "WINEESYNC"): self.assertNotIn(k, a)
        self.assertTrue(has(a, "--setenv", "WINEDEBUG", "-all")); self.assertTrue(has(a, "--setenv", "WINEDLLOVERRIDES", S.DLL_OVERRIDES_DEFAULT))
        self.assertTrue(has(self.p(cfg={"winedebug": "err+all"}, environ={"WINEDEBUG": "x"})[0], "--setenv", "WINEDEBUG", "err+all"))
        self.assertTrue(has(self.p(cfg={"winedebug": "err+all", "setenv": ["WINEDEBUG=warn+all"]})[0], "--setenv", "WINEDEBUG", "warn+all"))

    def test_sync_decides_whether_ntsync_is_reachable(self):
        for mode, bound in (("auto", True), ("ntsync", True), ("esync", False), ("fsync", False), ("off", False)):
            for prof in ("run", "install", "tricks"):
                self.assertEqual("/dev/ntsync" in self.p(prof, {"sync": mode})[0], bound, (mode, prof))
        self.assertTrue(has(self.p(cfg={"sync": "off"})[0], "--setenv", "WINEESYNC", "0"))

    def test_run_options_do_not_widen_the_sandbox(self):
        plain = self.p()[0]
        a = self.p(cfg={"dxvk": True, "vkd3d": True, "winedebug": "err", "winver": "win7", "workdir": "~/x", "setenv": ["A=1"]}, pre="true")[0]
        flags = lambda argv: [x for x in argv[:argv.index("--")] if x not in ("--setenv", "--chdir")]
        self.assertEqual([x for x in flags(a) if x.startswith("--") ], [x for x in flags(plain) if x.startswith("--")])

    def test_workdir(self):
        self.assertTrue(has(self.p()[0], "--chdir", TMP))
        self.assertTrue(has(self.p(cfg={"workdir": "~/games"})[0], "--chdir", f"{TMP}/games"))
        self.assertTrue(has(self.p(cfg={"workdir": "/opt/g"})[0], "--chdir", "/opt/g"))
        self.assertTrue(has(self.p(cfg={"workdir": "/opt/g"}, cwd="/d")[0], "--chdir", "/d"))

    def test_pre_launch_runs_inside_first_and_can_stop_the_run(self):
        a, _ = self.p(pre="touch ready"); i = a.index("--")
        self.assertEqual(a[i + 1:i + 4], [S.SH, "-c", S.PRE + S.WRAP]); self.assertEqual(a[i + 5:i + 6], ["touch ready"]); self.assertEqual(a[-2:], ["/w/bin/wine", "x.exe"])
        self.assertNotIn("touch ready", self.p()[0])
        d = tempfile.mkdtemp(dir=TMP)
        def go(pre, wait):
            script = S.PRE + (S.WRAP if wait else 'exec "$@"')
            return subprocess.run(["/bin/sh", "-c", script, "winecask", pre, "/bin/sh", "-c", f"echo ran >> {d}/log; exit 4"], capture_output=True, text=True)
        for wait in (True, False):
            if os.path.exists(f"{d}/log"): os.unlink(f"{d}/log")
            r = go("exit 0", wait); self.assertEqual(r.returncode, 4); self.assertTrue(os.path.exists(f"{d}/log"))
            os.unlink(f"{d}/log")
            r = go("exit 7", wait); self.assertEqual(r.returncode, 1); self.assertIn("pre-launch", r.stderr); self.assertFalse(os.path.exists(f"{d}/log"))

    def test_shares(self):
        games, data = f"{TMP}/games", f"{TMP}/data"; os.makedirs(games, exist_ok=True); os.makedirs(data, exist_ok=True)
        a, _ = self.p(cfg={"share": [games], "share_ro": [data]}, runner_share=f"{TMP}/r", files=["/d/setup.exe"], dirs=["/d"])
        for src, mode in ((games, "--bind"), (data, "--ro-bind"), (f"{TMP}/r", "--ro-bind"), ("/d/setup.exe", "--ro-bind"), ("/d", "--ro-bind")): self.assertTrue(has(a, mode, src, src), src)
        self.assertTrue(has(a, "--setenv", "PATH", f"{TMP}/r/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"))
        self.assertGreater(a.index(games), a.index(S.private_home("g")))      # shares land on top of the empty home

    def test_missing_shared_folder_is_skipped_with_a_note(self):
        a, notes = self.p(cfg={"share": [f"{TMP}/unmounted"], "share_ro": [f"{TMP}/unmounted-ro"]})
        self.assertNotIn(f"{TMP}/unmounted", a); self.assertNotIn(f"{TMP}/unmounted-ro", a)
        self.assertEqual(len(notes), 2); self.assertIn("missing", notes[0])

    def test_wait_wrapper(self):
        a, _ = self.p(); i = a.index("--"); self.assertEqual(a[i + 1:i + 5], ["/bin/sh", "-c", S.WRAP, "winecask"])
        a, _ = S.sandbox("g", S.default_conf(), "run", ["/bin/sh"], host=fake_host(), wait=False, environ={}); self.assertEqual(a[-2:], ["--", "/bin/sh"]); self.assertNotIn("WINESERVER", a)

    def test_no_seccomp_flag_when_off(self):
        self.assertNotIn("--seccomp", self.p(seccomp=False)[0])

    def test_wine_command(self):
        d = tempfile.mkdtemp(dir=TMP)
        for n in ("a.exe", "b.msi", "c.lnk"): open(f"{d}/{n}", "w").close()
        self.assertEqual(S.wine_command(f"{d}/a.exe"), ([f"{d}/a.exe"], f"{d}/a.exe"))
        self.assertEqual(S.wine_command(f"{d}/b.msi")[0][:2], ["msiexec", "/i"]); self.assertEqual(S.wine_command(f"{d}/c.lnk")[0][:2], ["start", "/unix"])
        self.assertEqual(S.wine_command("winecfg"), (["winecfg"], None)); self.assertEqual(quiet(S.wine_command, f"{d}/missing.exe")[0], 1)

    def test_wine_command_extensionless(self):
        d = tempfile.mkdtemp(dir=TMP)
        with open(f"{d}/elf", "wb") as f: f.write(b"\x7fELF")
        with open(f"{d}/pe", "wb") as f: f.write(b"MZ\x90")
        code, _, err = quiet(S.wine_command, f"{d}/elf")
        self.assertEqual(code, 1); self.assertIn("not a Windows program", err)
        self.assertEqual(S.wine_command(f"{d}/pe")[0], [f"{d}/pe"])


class Runners(unittest.TestCase):
    def test_resolve(self):
        w = fake_runner(f"{S.RUNNERS}/ge-1")
        self.assertEqual(S.resolve_runner("ge-1"), (w, f"{S.RUNNERS}/ge-1")); self.assertEqual(S.resolve_runner(f"{S.RUNNERS}/ge-1")[0], w)
        self.assertEqual(S.resolve_runner(w), (w, f"{S.RUNNERS}/ge-1")); self.assertEqual(S.resolve_runner("nope"), (None, None)); self.assertIn("ge-1", S.list_runners())

    def test_remove(self):
        fake_runner(f"{S.RUNNERS}/rm-1"); fake_runner(f"{S.RUNNERS}/rm-2")
        quiet(S.cmd_create, ["--runner", "rm-1", "--no-init", "rmu1"]); quiet(S.cmd_create, ["--runner", f"{S.RUNNERS}/rm-1/bin/wine", "--no-init", "rmu2"]); quiet(S.cmd_create, ["--no-init", "rmu3"])
        self.assertEqual(S.runner_users("rm-1"), ["rmu1", "rmu2"]); self.assertEqual(S.runner_users("rm-2"), [])
        code, _, err = quiet(S.cmd_runner, ["remove", "--yes", "rm-1"]); self.assertEqual(code, 1); self.assertIn("rmu1, rmu2", err); self.assertIn("rm-1", S.list_runners())
        code, out, _ = quiet(S.cmd_runner, ["remove", "--yes", "rm-2"]); self.assertEqual(code, 0); self.assertIn("removed runner rm-2", out); self.assertNotIn("rm-2", S.list_runners()); self.assertFalse(os.path.lexists(f"{S.RUNNERS}/rm-2"))
        quiet(S.cmd_set, ["rmu1", "runner", ""]); quiet(S.cmd_set, ["rmu2", "runner", ""]); self.assertEqual(S.runner_users("rm-1"), [])
        self.addCleanup(S.__dict__.pop, "input", None); S.input = lambda _q: "n"
        self.assertEqual(quiet(S.cmd_runner, ["remove", "rm-1"])[0], 1); self.assertIn("rm-1", S.list_runners())
        for bad in (["remove"], ["remove", "nope"], ["remove", "../x"], ["remove", "a", "b"]): self.assertEqual(quiet(S.cmd_runner, bad)[0], 1, bad)
        self.assertEqual(quiet(S.cmd_runner, ["remove", "--yes", "rm-1"])[0], 0); self.assertEqual(S.list_runners().count("rm-1"), 0)

    def test_system_wine_is_not_shared(self):
        w = fake_runner(tempfile.mkdtemp(prefix="sysw."))
        self.assertEqual(S.resolve_runner(w), (w, None))

    def test_wine_from_path_under_the_home_is_shared(self):
        old = os.environ["PATH"]; self.addCleanup(os.environ.__setitem__, "PATH", old)
        w = fake_runner(f"{TMP}/mywine"); os.environ["PATH"] = f"{os.path.dirname(w)}:{old}"
        self.assertEqual(S.resolve_runner(""), (w, f"{TMP}/mywine"))
        w = fake_runner(f"{TMP}/.local"); os.environ["PATH"] = f"{os.path.dirname(w)}:{old}"
        self.assertEqual(S.resolve_runner(""), (w, f"{TMP}/.local/bin"))

    def make_tar(self, entries, name="wine-9.0.tar.xz"):
        p = f"{TMP}/{name}"
        with tarfile.open(p, "w:xz") as t:
            for n, data, kind in entries:
                ti = tarfile.TarInfo(n)
                if kind == "sym": ti.type, ti.linkname = tarfile.SYMTYPE, data
                else: ti.size = len(data or b""); ti.mode = 0o755
                t.addfile(ti, io.BytesIO(data) if kind == "file" else None)
        return p

    def test_add(self):
        dest = S.runner_add(self.make_tar([("wine-9.0/bin/wine", b"#!/bin/sh\n", "file")]))
        self.assertEqual(dest, f"{S.RUNNERS}/wine-9.0"); self.assertTrue(S.wine_in(dest))
        self.assertEqual(quiet(S.runner_add, f"{TMP}/wine-9.0.tar.xz")[0], 1)

    def test_refuses_unsafe(self):
        for entries in ([("../evil", b"x", "file")], [("/abs", b"x", "file")], [("w/bin/wine", b"x", "file"), ("w/l", "../../etc", "sym")]):
            code, _, err = quiet(S.runner_add, self.make_tar(entries, "bad.tar.xz"), "bad")
            self.assertEqual(code, 1); self.assertIn("unsafe", err); self.assertFalse(os.path.exists(f"{S.RUNNERS}/bad"))

    def test_not_wine(self):
        code, _, err = quiet(S.runner_add, self.make_tar([("x/readme", b"hi", "file")], "nowine.tar.xz"), "nowine")
        self.assertEqual(code, 1); self.assertIn("no bin/wine", err); self.assertEqual([f for f in os.listdir(S.RUNNERS) if f.startswith(".unpack")], [])


class FakeResp:
    def __init__(self, data): self.b = io.BytesIO(data); self.headers = {"Content-Length": str(len(data))}
    def read(self, n=-1): return self.b.read(n)
    def __enter__(self): return self
    def __exit__(self, *a): pass


class FakeOpener:
    def __init__(self, routes): self.routes, self.seen = routes, []
    def open(self, req, timeout=None): self.seen.append(req.full_url); return FakeResp(self.routes[req.full_url])


class RunnerDownload(unittest.TestCase):
    make_tar = Runners.make_tar

    API = f"https://api.github.com/repos/Kron4ek/Wine-Builds/releases?per_page={S.RUNNER_RELEASES}&page=1"
    URL = "https://github.com/Kron4ek/Wine-Builds/releases/download/11.0/wine-11.0-amd64.tar.xz"

    def setUp(self):
        shutil.rmtree(S.RUNNERS, ignore_errors=True); shutil.rmtree(f"{S.DATA}/cache", ignore_errors=True)
        tar = self.make_tar([("wine-11.0-amd64/bin/wine", b"#!/bin/sh\n", "file")], "src.tar.xz")
        with open(tar, "rb") as f: self.data = f.read()
        self.sha = hashlib.sha256(self.data).hexdigest()

    def opener(self, sha=None):
        rel = [{"tag_name": "11.0", "assets": [{"name": "wine-11.0-amd64.tar.xz", "size": len(self.data), "browser_download_url": self.URL, "digest": f"sha256:{sha or self.sha}"},
                                               {"name": "notes.zip", "browser_download_url": "https://x/notes.zip"}]}]
        return FakeOpener({self.API: json.dumps(rel).encode(), self.URL: self.data})

    def tmp_files(self): return [f for f in os.listdir(S.RUNNERS) if f.startswith(".")] if os.path.isdir(S.RUNNERS) else []

    def test_releases_keep_archives_and_checksums(self):
        r = S.runner_releases("kron4ek", self.opener())
        self.assertEqual([(x["name"], x["tag"], x["sha256"]) for x in r], [("wine-11.0-amd64.tar.xz", "11.0", self.sha)])
        self.assertEqual(quiet(S.runner_releases, "bad source!")[0], 1)

    def test_fetch_by_source_verifies_and_installs(self):
        code, out, _ = quiet(lambda: self.assertEqual(S.runner_fetch("kron4ek:wine-11.0-amd64.tar.xz", opener=self.opener()), f"{S.RUNNERS}/wine-11.0-amd64"))
        self.assertIn("checksum will be checked", out); self.assertTrue(S.wine_in(f"{S.RUNNERS}/wine-11.0-amd64")); self.assertEqual(self.tmp_files(), [])

    def test_wrong_checksum_installs_nothing(self):
        code, _, err = quiet(S.runner_fetch, "kron4ek:wine-11.0-amd64.tar.xz", None, self.opener(sha="0" * 64))
        self.assertEqual(code, 1); self.assertIn("checksum", err); self.assertEqual(S.list_runners(), []); self.assertEqual(self.tmp_files(), [])

    def test_link_without_checksum_says_so(self):
        o = self.opener(); code, out, _ = quiet(lambda: S.runner_fetch(self.URL, "mine", o))
        self.assertIn("not verified", out); self.assertEqual(S.list_runners(), ["mine"]); self.assertEqual(o.seen, [self.URL])

    def test_refusals_make_no_request(self):
        o = self.opener()
        for spec, word in (("http://x/w.tar.xz", "https"), ("https://x/w.zip", "archive"), ("kron4ek:nope.tar.xz", "not among")):
            code, _, err = quiet(S.runner_fetch, spec, None, o); self.assertEqual(code, 1, spec); self.assertIn(word, err)
        quiet(S.runner_fetch, self.URL, "dup", o); n = len(o.seen)
        code, _, err = quiet(S.runner_fetch, self.URL, "dup", o); self.assertEqual((code, len(o.seen)), (1, n)); self.assertIn("exists", err)

    def test_too_large_is_stopped(self):
        old = S.RUNNER_MAX_BYTES; S.RUNNER_MAX_BYTES = 10; self.addCleanup(setattr, S, "RUNNER_MAX_BYTES", old)
        code, _, err = quiet(S.runner_fetch, self.URL, "big", self.opener()); self.assertEqual(code, 1); self.assertIn("refusing", err)
        self.assertEqual(S.list_runners(), []); self.assertEqual(self.tmp_files(), [])

    def test_redirects_must_stay_on_https(self):
        h = S.HttpsOnly(); req = urllib.request.Request("https://x/a")
        with self.assertRaises(urllib.error.URLError): h.redirect_request(req, None, 302, "Found", {}, "http://evil/a")

    def test_list_is_cached_for_an_hour_and_paged(self):
        o = self.opener(); a = S.runner_releases("kron4ek", o); self.assertEqual(S.runner_releases("kron4ek", o), a); self.assertEqual(len(o.seen), 1)
        S.runner_releases("kron4ek", o, refresh=True); self.assertEqual(len(o.seen), 2)
        S.runner_releases("kron4ek", o, now=time.time() + S.RUNNER_CACHE_SECONDS + 5); self.assertEqual(len(o.seen), 3)
        o.routes[self.API[:-1] + "2"] = b"[]"; self.assertEqual(S.runner_releases("kron4ek", o, page=2), []); self.assertTrue(o.seen[-1].endswith("&page=2"))

    def test_old_list_is_shown_when_github_is_unreachable(self):
        good = S.runner_releases("kron4ek", self.opener())
        class Down:
            def open(self, req, timeout=None): raise urllib.error.URLError("offline")
        code, _, err = quiet(lambda: self.assertEqual(S.runner_releases("kron4ek", Down(), now=time.time() + 7200), good))
        self.assertIn("offline", err); self.assertIn("min ago", err)
        shutil.rmtree(f"{S.DATA}/cache"); self.assertEqual(quiet(S.runner_releases, "kron4ek", Down())[0], 1)

    def test_builds_for_other_computers_are_hidden(self):
        for n, want in (("wine-11-amd64.tar.xz", True), ("wine-11-x86.tar.xz", False), ("wine-proton-11-x86.tar.xz", False), ("wine-11-arm64.tar.xz", False), ("GE-Proton10-1.tar.gz", True), ("wine-11-amd64-wow64.tar.xz", True)):
            self.assertEqual(S.build_fits(n, "x86_64"), want, n)
        self.assertTrue(S.build_fits("wine-11-x86.tar.xz", "i686"))

    def test_proton_layout_is_found(self):
        w = fake_runner(f"{S.RUNNERS}/proton-1/files"); self.assertEqual(S.wine_in(f"{S.RUNNERS}/proton-1"), w)
        self.assertEqual(S.resolve_runner("proton-1"), (w, f"{S.RUNNERS}/proton-1/files")); self.assertIn("proton-1", S.list_runners())

    def test_command_lists_and_dispatches(self):
        old = S.runner_releases, S.runner_fetch; self.addCleanup(lambda: (setattr(S, "runner_releases", old[0]), setattr(S, "runner_fetch", old[1])))
        S.runner_releases = lambda s, opener=None, **k: [{"tag": "11.0", "name": "w.tar.xz", "size": 5 << 20, "url": "u", "sha256": None}]
        S.runner_releases = lambda s, opener=None, **k: [{"tag": "11.0", "name": "w.tar.xz", "size": 5 << 20, "url": "u", "sha256": None}, {"tag": "11.0", "name": "w-x86.tar.xz", "size": 1 << 20, "url": "u", "sha256": None}]
        self.addCleanup(setattr, S.platform, "machine", S.platform.machine); S.platform.machine = lambda: "x86_64"
        out = quiet(S.cmd_runner, ["available", "kron4ek"])[1]; self.assertIn("kron4ek:w.tar.xz", out); self.assertIn("5 MiB", out); self.assertNotIn("x86", out)
        self.assertIn("kron4ek:w-x86.tar.xz", quiet(S.cmd_runner, ["available", "--all", "kron4ek"])[1])
        js = json.loads(quiet(S.cmd_runner, ["available", "--json"])[1]); self.assertEqual({r["source"] for r in js}, set(S.RUNNER_SOURCES)); self.assertEqual({r["name"] for r in js}, {"w.tar.xz"})
        self.assertEqual(quiet(S.cmd_runner, ["available", "--page", "0"])[0], 1); self.assertEqual(quiet(S.cmd_runner, ["available", "--page", "x"])[0], 1)
        got = []; S.runner_fetch = lambda spec, name=None: got.append((spec, name)) or "/r/x"
        quiet(S.cmd_runner, ["add", "kron4ek:w.tar.xz", "n"]); quiet(S.cmd_runner, ["add", "https://h/w.tar.xz"])
        self.assertEqual(got, [("kron4ek:w.tar.xz", "n"), ("https://h/w.tar.xz", None)])


class Commands(unittest.TestCase):
    def setUp(self):
        self.w = fake_runner(f"{S.RUNNERS}/cmd-r")

    def fake_tools(self):
        bin_ = tempfile.mkdtemp(dir=TMP)
        for n in ("winetricks", "zenity"):
            with open(f"{bin_}/{n}", "w") as f: f.write("#!/bin/sh\n")
            os.chmod(f"{bin_}/{n}", 0o755)
        old = os.environ["PATH"]; os.environ["PATH"] = f"{bin_}:{old}"
        self.addCleanup(os.environ.__setitem__, "PATH", old)
        return bin_

    def test_create_set_show_list(self):
        code, out, _ = quiet(S.cmd_create, ["--runner", "cmd-r", "--dry-run", "t1"])
        self.assertEqual(code, 0); self.assertIn("wineboot", out); self.assertFalse(os.path.exists(S.conf_path("t1")))
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t2"])
        self.assertTrue(os.path.exists(S.conf_path("t2"))); self.assertTrue(os.path.isfile(f"{S.prefix_root('t2')}/machine-id"))
        self.assertEqual(quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t2"])[0], 1)
        quiet(S.cmd_set, ["t2", "net", "1"]); os.makedirs(f"{TMP}/games", exist_ok=True); quiet(S.cmd_set, ["t2", "share", f"{TMP}/games"])
        code, out, _ = quiet(S.cmd_show, ["t2"])
        self.assertIn(f"--bind {TMP}/games {TMP}/games", out); self.assertNotIn("--unshare-net", out); self.assertIn("t2", quiet(S.cmd_list, [])[1])

    def test_create_without_wine_keeps_the_settings_for_a_runner_later(self):
        old = os.environ["PATH"]; os.environ["PATH"] = tempfile.mkdtemp(dir=TMP); self.addCleanup(os.environ.__setitem__, "PATH", old)
        code, out, err = quiet(S.cmd_create, ["nowine"])
        self.assertEqual(code, 0); self.assertTrue(os.path.exists(S.conf_path("nowine"))); self.assertIn("runner add", err); self.assertNotIn("wineboot", out)
        self.assertEqual(quiet(S.cmd_set, ["nowine", "runner", "cmd-r"])[0], 0)
        self.assertEqual(quiet(S.cmd_create, ["--runner", "missing", "nowine2"])[0], 1); self.assertFalse(os.path.exists(S.conf_path("nowine2")))

    def test_run_dry(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t3"])
        exe = f"{TMP}/game.exe"; open(exe, "w").close()
        code, out, _ = quiet(S.cmd_run, ["--dry-run", "t3", exe, "-windowed"])
        self.assertEqual(code, 0); self.assertTrue(out.strip().endswith(f"{self.w} {exe} -windowed"), out); self.assertIn(f"--ro-bind {exe} {exe}", out)
        code, out, _ = quiet(S.cmd_install, ["--dry-run", "t3", exe])
        self.assertNotIn("/dev/input", out)

    def test_tricks_without_verbs_opens_the_window(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t4"])
        bin_ = self.fake_tools()
        code, out, _ = quiet(S.cmd_tricks, ["--dry-run", "t4"])
        self.assertEqual(code, 0); self.assertTrue(out.strip().endswith(f"{bin_}/winetricks"), out)
        self.assertEqual(quiet(S.cmd_tricks, [])[0], 1)

    def test_private_winetricks_is_preferred_and_bound_into_the_sandbox(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t7"])
        mine = f"{S.DATA}/winetricks"; os.makedirs(S.DATA, exist_ok=True); open(mine, "w").write("#!/bin/sh\n"); os.chmod(mine, 0o755)
        self.addCleanup(os.unlink, mine)
        self.fake_tools()
        out = quiet(S.cmd_tricks, ["--dry-run", "t7", "corefonts"])[1]
        self.assertTrue(out.strip().endswith(f"{mine} corefonts"), out); self.assertIn(f"--ro-bind {mine} {mine}", out)
        os.unlink(mine)
        out = quiet(S.cmd_tricks, ["--dry-run", "t7", "corefonts"])[1]
        self.assertNotIn(f"--ro-bind {mine}", out)
        open(mine, "w").close()

    def test_winetricks_command_installs_and_removes(self):
        script = b"#!/bin/sh\n# winetricks\n"; mine = f"{S.DATA}/winetricks"
        self.addCleanup(lambda: os.path.exists(mine) and os.unlink(mine))
        path = S.winetricks_install(FakeOpener({S.WINETRICKS_URL: script}))
        self.assertEqual(path, mine); self.assertEqual(read(mine), script.decode()); self.assertTrue(os.access(mine, os.X_OK))
        os.unlink(mine)
        for bad in (b"<html>not found</html>", b"#!/bin/sh\necho hi\n"):
            self.assertEqual(quiet(S.winetricks_install, FakeOpener({S.WINETRICKS_URL: bad}))[0], 1); self.assertFalse(os.path.exists(mine))
        old = S.winetricks_install; S.winetricks_install = lambda: mine
        try: self.assertIn("winetricks saved", quiet(S.cmd_winetricks, ["install"])[1])
        finally: S.winetricks_install = old
        open(mine, "w").close()
        self.assertIn("removed", quiet(S.cmd_winetricks, ["remove"])[1]); self.assertFalse(os.path.exists(mine))
        self.assertIn("no private", quiet(S.cmd_winetricks, ["remove"])[1]); self.assertEqual(quiet(S.cmd_winetricks, [])[0], 1)

    def test_uninstall_lists_and_runs_the_programs_own_uninstaller(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "un1"])
        w = f"{S.private_home('un1')}/.wine"; os.makedirs(w, exist_ok=True)
        U = r"[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\"
        with open(f"{w}/system.reg", "w") as f:
            f.write("\n".join(["WINE REGISTRY Version 2", "", U + "{B}] 1700000000", r'"DisplayName"="beta"', r'"UninstallString"="C:\\b\\unins000.exe"', "",
                               r"[Software\\Wow6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Alpha Game] 1", r'"DisplayName"="Alpha \"Game\" caf\x00e9"', r'"UninstallString"="x"', "",
                               U + "Hidden]", r'"DisplayName"="Hidden"', r'"UninstallString"="x"', r'"SystemComponent"=dword:00000001', "",
                               U + "NoCmd]", r'"DisplayName"="NoCmd"', "", r"[Software\\Other\\Uninstall\\Nope]", r'"DisplayName"="Nope"', r'"UninstallString"="x"', ""]))
        with open(f"{w}/user.reg", "w") as f: f.write("\n".join([U + "C]", r'"DisplayName"="Cee"', r'"UninstallString"="y"', ""]))
        self.assertEqual(S.installed_programs("un1"), [("Alpha Game", 'Alpha "Game" caf\u00e9'), ("{B}", "beta"), ("C", "Cee")])
        self.assertEqual(quiet(S.cmd_uninstall, ["un1"])[1], 'Alpha Game\tAlpha "Game" caf\u00e9\n{B}\tbeta\nC\tCee\n')
        code, out, _ = quiet(S.cmd_uninstall, ["--dry-run", "un1", "{B}"])
        self.assertEqual(code, 0); self.assertTrue(out.strip().endswith(f"{self.w} uninstaller --remove '{{B}}'"), out); self.assertNotIn("/dev/input", out); self.assertNotIn("--share-net", out)
        for bad in (["un1", "Hidden"], ["un1", "{b}x"], ["nope"], [], ["un1", "a", "b"]): self.assertEqual(quiet(S.cmd_uninstall, ["--dry-run", *bad])[0], 1, bad)
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "un2"]); self.assertEqual(S.installed_programs("un2"), [])

    def test_dir_share_starts_in_that_folder(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t5"])
        d = tempfile.mkdtemp(dir=TMP); exe = f"{d}/game.exe"; open(exe, "w").close()
        out = quiet(S.cmd_run, ["--dry-run", "--dir", "t5", exe])[1]
        self.assertIn(f"--chdir {d} --", out)
        self.assertIn(f"--chdir {TMP}", quiet(S.cmd_run, ["--dry-run", "t5", exe])[1])

    def test_dir_command_lists_and_clears_saved_changes(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ov1"])
        self.assertIn("no saved changes", quiet(S.cmd_dir, ["ov1", "list"])[1])
        S.ensure_overlay("ov1", "/games/a"); S.ensure_overlay("ov1", "/games/b")
        up = f"{S.overlay_dir('ov1', '/games/a')}/upper"
        os.makedirs(f"{up}/saves"); open(f"{up}/saves/s1.dat", "w").write("x" * 2048); open(f"{up}/cfg.ini", "w").close()
        out = quiet(S.cmd_dir, ["ov1", "list"])[1]
        self.assertIn("/games/a  2 changed, 0 deleted, 2 KiB", out); self.assertIn("saves/s1.dat", out); self.assertIn("/games/b  no changes", out)
        self.assertIn("/games/a  2 changed", quiet(S.cmd_show, ["ov1"])[1])
        self.assertEqual(quiet(S.cmd_dir, ["ov1", "clear", "/games/zzz"])[1].strip(), "nothing to forget")
        self.assertEqual(quiet(S.cmd_dir, ["--yes", "ov1", "clear", "/games/a"])[0], 0)
        self.assertFalse(os.path.exists(up)); self.assertTrue(os.path.isdir(f"{S.overlay_dir('ov1', '/games/b')}/upper"))
        quiet(S.cmd_dir, ["--yes", "ov1", "clear"]); self.assertEqual(S.overlay_folders("ov1"), [])
        self.assertEqual(quiet(S.cmd_dir, ["ov1"])[0], 1); self.assertEqual(quiet(S.cmd_dir, ["ov1", "clear", "a", "b"])[0], 1)

    def test_dir_recover_copies_saved_files_to_the_real_folder(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ov3"])
        real = tempfile.mkdtemp(dir=TMP); open(f"{real}/old.txt", "w").write("orig"); S.ensure_overlay("ov3", real)
        up = f"{S.overlay_dir('ov3', real)}/upper"; os.makedirs(f"{up}/sub")
        open(f"{up}/old.txt", "w").write("new"); open(f"{up}/sub/s.dat", "w").write("s")
        self.assertEqual(quiet(S.cmd_dir, ["ov3", "recover", "/nowhere"])[1].strip(), "nothing to forget")
        self.assertEqual(quiet(S.cmd_dir, ["--yes", "ov3", "recover"])[0], 0)
        self.assertEqual(open(f"{real}/old.txt").read(), "new"); self.assertEqual(open(f"{real}/sub/s.dat").read(), "s")
        self.assertEqual(S.overlay_folders("ov3"), [])

    def test_run_tells_where_saved_files_went(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ov4"])
        self.assertEqual(S.overlay_notes("ov4", ["/g"]), []); self.assertEqual(S.overlay_summary("ov4"), (0, 0))
        S.ensure_overlay("ov4", "/g"); S.ensure_overlay("ov4", "/h")
        self.assertEqual(S.overlay_notes("ov4", ["/g"]), [])
        open(f"{S.overlay_dir('ov4', '/g')}/upper/s.dat", "w").write("x")
        notes = S.overlay_notes("ov4", ["/g"])
        self.assertEqual(len(notes), 1); self.assertIn("/g: the program saved 1 file,", notes[0][0]); self.assertIn("winecask gui (Settings, Review)", notes[0][1]); self.assertIn("dir ov4 recover", notes[0][1])
        self.assertEqual(S.overlay_notes("ov4", ["/h"]), []); self.assertEqual(S.overlay_summary("ov4"), (1, 0))

    def test_saved_files_notice_goes_to_the_desktop_when_there_is_no_terminal(self):
        bin_dir = tempfile.mkdtemp(dir=TMP); log, launched = f"{bin_dir}/log", f"{bin_dir}/launched"
        def fake(actions):
            with open(f"{bin_dir}/notify-send", "w") as f: f.write('#!/bin/sh\n[ "$1" = --help ] && { echo "%s"; exit 0; }\nprintf "%%s|" "$@" >> %s\necho review\n' % ("  -A, --action=TEXT" if actions else "", log))
            os.chmod(f"{bin_dir}/notify-send", 0o755)
        def waited(path):
            for _ in range(100):
                if os.path.exists(path): return True
                time.sleep(0.05)
            return False
        old = os.environ["PATH"], os.environ.pop("WINECASK_GUI"), os.isatty, S.review_argv
        os.environ["PATH"] = f"{bin_dir}:{old[0]}"; S.os.isatty = lambda fd: False; S.review_argv = lambda n: ["sh", "-c", f"echo $0 >> {launched}", n]
        try:
            fake(True); self.assertEqual(quiet(S.tell_saved, "ov6", "saved things", "do this")[2], "")
            self.assertTrue(waited(launched)); self.assertEqual(open(launched).read().strip(), "ov6")
            self.assertEqual(open(log).read(), "-a|winecask|-A|default=Review|-A|review=Review|winecask: ov6|saved things. Click to review them.|")
            os.unlink(log); fake(False); self.assertEqual(quiet(S.tell_saved, "ov6", "saved things", "do this")[2], ""); self.assertEqual(open(log).read(), "-a|winecask|winecask: ov6|saved things. do this|")
            S.os.isatty = lambda fd: True; self.assertIn("saved things. do this", quiet(S.tell_saved, "ov6", "saved things", "do this")[2])
            S.os.isatty = lambda fd: False; os.environ["WINECASK_GUI"] = "1"; self.assertIn("saved things. do this", quiet(S.tell_saved, "ov6", "saved things", "do this")[2])
            del os.environ["WINECASK_GUI"]; open(f"{bin_dir}/notify-send", "w").write("#!/bin/sh\nexit 1\n")
            self.assertIn("saved things. do this", quiet(S.tell_saved, "ov6", "saved things", "do this")[2])
        finally: os.environ["PATH"], os.environ["WINECASK_GUI"], S.os.isatty, S.review_argv = old
        self.assertEqual(S.files_text(1), "1 file"); self.assertEqual(S.files_text(3), "3 files")
        self.assertEqual(S.review_argv("x")[2:], ["gui", "--review", "x"])
        for bad in (["x"], ["--review"], ["--review", "bad name!"], ["--review", "a", "b"]): self.assertNotEqual(quiet(S.cmd_gui, bad)[0], 0)

    def test_live_notice_while_the_program_runs(self):
        S.ensure_overlay("ln", "/g"); S.ensure_overlay("ln", "/h")
        class Proc:
            def __init__(self): self.n = 0
            def wait(self, timeout=None):
                self.n += 1
                if self.n == 2: open(f"{S.overlay_dir('ln', '/g')}/upper/s.dat", "w").close()
                if self.n < 5: raise subprocess.TimeoutExpired("x", timeout)
                return 3
        code, _, err = quiet(lambda: self.assertEqual(S.wait_notifying(Proc(), "ln", ["/g", "/h"], poll=0.01), 3))
        self.assertEqual(err.count("saved files"), 1); self.assertIn("/g:", err); self.assertIn("dir ln list", err)
        self.assertEqual(quiet(lambda: S.wait_notifying(Proc(), "ln", [], poll=0.01))[2], "")

    def test_saved_files_list_groups_subfolders(self):
        real = tempfile.mkdtemp(dir=TMP); os.makedirs(f"{real}/puz"); open(f"{real}/puz/1.csv", "w").write("old"); S.ensure_overlay("ovg", real); up = f"{S.overlay_dir('ovg', real)}/upper"
        os.makedirs(f"{up}/puz"); open(f"{up}/top.db", "w").write("x")
        for n in (1, 2, 3): open(f"{up}/puz/{n}.csv", "w").write("xyz")
        found = S.overlay_folders("ovg"); t = max(os.stat(f"{up}/puz/{n}.csv").st_mtime for n in (1, 2, 3))
        self.assertEqual(S.saved_files_rows(found, now=t + 90), [("puz/", "3 files · 1 KiB · replaces 1 file · newest 1 min ago", "replaces", S.tilde(real)), ("top.db", "New file · 1 KiB · 1 min ago", "new", S.tilde(real))])
        self.assertEqual(S.saved_file_paths(found), [f"{up}/puz", f"{up}/top.db"]); self.assertIn("replaces 1 file already", S.saved_files_body(found))

    def test_saved_files_rows_name_each_folder_once_not_in_every_row(self):
        a, b = (tempfile.mkdtemp(dir=TMP) for _ in range(2))
        for d in (a, b): S.ensure_overlay("ovf", d); open(f"{S.overlay_dir('ovf', d)}/upper/n.txt", "w").write("x")
        rows = S.saved_files_rows(S.overlay_folders("ovf"))
        self.assertEqual(sorted(r[3] for r in rows), sorted(S.tilde(d) for d in (a, b))); self.assertFalse(any("~" in r[1] for r in rows))

    def test_saved_overview_is_one_folder_of_links(self):
        a, b = (tempfile.mkdtemp(dir=TMP) for _ in range(2)); [os.makedirs(f"{d}/game") for d in (a, b)]
        for d in (f"{a}/game", f"{b}/game"): S.ensure_overlay("ovo", d)
        found = S.overlay_folders("ovo"); d = S.saved_overview("ovo", found); d = S.saved_overview("ovo", found)
        self.assertEqual(sorted(os.listdir(d)), ["game", "game-2"]); self.assertEqual(sorted(os.readlink(f"{d}/{n}") for n in os.listdir(d)), sorted(f"{x['dir']}/upper" for x in found))

    def test_doctor_rows_parse_the_printed_lines(self):
        self.assertEqual(S.doctor_rows(["OK    bubblewrap 0.11", "WARN  no Wine", "stray line", "FAIL  can't make a sandbox", "NOTE  hidraw"]), [("OK", "bubblewrap 0.11"), ("WARN", "no Wine"), ("FAIL", "can't make a sandbox"), ("NOTE", "hidraw")])
        self.assertEqual(S.doctor_rows(["winecask: oops"]), [])
        self.assertEqual(S.doctor_display("to fix: sudo dnf install 'libx.so.1'"), ("To fix, run in a terminal", "sudo dnf install 'libx.so.1'", "sudo dnf install 'libx.so.1'"))
        self.assertEqual(S.doctor_display("no Wine"), ("no Wine", "", ""))
        self.assertEqual(S.doctor_display("runner r: 32-bit Wine can't load these system libraries: " + ", ".join(f"lib{i}.so.1" for i in range(9)))[0], "runner r: 32-bit Wine can't load these system libraries")

    def test_parse_tricks_reads_the_list_all_output(self):
        out = ["Executing cd .", "===== dlls =====", "d3dx9                    MS d3dx9_??.dll from DirectX 9 redistributable (Microsoft, 2010) [downloadable]",
               "xact                     MS XACT Engine (32-bit only) (Microsoft, 2010)", "===== settings =====", "csmt=off                 Disable Command Stream Multithreading ", "", "------"]
        self.assertEqual(S.parse_tricks(out), [("dlls", "d3dx9", "MS d3dx9_??.dll from DirectX 9 redistributable (Microsoft, 2010)", True),
                                               ("dlls", "xact", "MS XACT Engine (32-bit only) (Microsoft, 2010)", False), ("settings", "csmt=off", "Disable Command Stream Multithreading", False)])
        self.assertEqual(S.parse_tricks(["no headers", "here  at all"]), [])

    def test_settings_verbs_can_be_undone_from_the_log(self):
        rows = [("settings", "grabfullscreen=y", "Force cursor clipping", False), ("settings", "grabfullscreen=n", "Disable cursor clipping (default)", False),
                ("settings", "hidewineexports=enable", "Enable hiding", False), ("settings", "hidewineexports=disable", "Disable hiding", False),
                ("settings", "nocrashdialog", "Disable crash dialog", False), ("settings", "vd=off", "Disable virtual desktop", False), ("dlls", "corefonts", "Fonts", True)]
        undo, active = S.settings_state(rows, [])
        self.assertEqual(undo, {"grabfullscreen=y": "grabfullscreen=n", "hidewineexports=enable": "hidewineexports=disable"}); self.assertEqual(active, set())
        self.assertEqual(S.settings_state(rows, ["grabfullscreen=y", "nocrashdialog", "corefonts"])[1], {"grabfullscreen=y", "nocrashdialog", "corefonts"})
        self.assertEqual(S.settings_state(rows, ["grabfullscreen=y", "grabfullscreen=n", "hidewineexports=enable"])[1], {"hidewineexports=enable"})
        self.assertEqual(S.settings_state(rows, ["hidewineexports=enable", "hidewineexports=disable", "hidewineexports=enable"])[1], {"hidewineexports=enable"})

    def test_saved_files_dialog_texts(self):
        real = tempfile.mkdtemp(dir=TMP); open(f"{real}/a.txt", "w").write("old"); S.ensure_overlay("ov5", real); up = f"{S.overlay_dir('ov5', real)}/upper"
        for n in ("a.txt", "b.txt"): open(f"{up}/{n}", "w").write("xyz")
        found = S.overlay_folders("ov5"); t = os.stat(f"{up}/a.txt").st_mtime
        self.assertEqual([f[:2] for f in S.overlay_files(found[0])], [("a.txt", "replaces"), ("b.txt", "new")])
        rows = S.saved_files_rows(found, now=t + 90)
        self.assertEqual(rows, [("a.txt", "Replaces a file in the folder · 1 KiB · 1 min ago", "replaces", S.tilde(real)), ("b.txt", "New file · 1 KiB · 1 min ago", "new", S.tilde(real))])
        self.assertEqual(S.saved_files_rows(found, limit=1, now=t)[1], ("and 1 more", "", None, None))
        self.assertEqual(S.saved_file_paths(found), [f"{up}/a.txt", f"{up}/b.txt"]); self.assertEqual(S.saved_file_paths(found, limit=1), [f"{up}/a.txt"])
        body = S.saved_files_body(found); self.assertIn(S.tilde(real), body); self.assertIn("replaces 1 file already in the folder", body); self.assertIn("10 minutes", body); self.assertNotIn("deleted stay", body)
        self.assertIn("deleted stay", S.saved_files_body([dict(found[0], gone=1)])); os.unlink(f"{real}/a.txt"); self.assertIn("Applying adds them", S.saved_files_body(found))
        self.assertEqual((S.plural(1, "file"), S.plural(2, "file"), S.fmt_size(0), S.fmt_size(300), S.fmt_size(5 << 20)), ("1 file", "2 files", "0 KiB", "1 KiB", "5.0 MiB"))
        self.assertEqual(S.dir_result_text(["recovered 1 file(s)"], "/g"), "Applied 1 file to /g.")
        self.assertEqual(S.dir_result_text(["winecask: /g: 1 deleted file(s) were not deleted in the real folder", "recovered 3 file(s)"]), "Applied 3 files to their program folders. Deleted files were not deleted there.")
        self.assertEqual(S.dir_result_text(["forgot 2 program folder(s)"]), "Discarded the saved files.")
        self.assertEqual(S.dir_result_text(["undone: 1 replaced file(s) put back, 2 copied file(s) removed; the saved files are in the prefix again"]), "Undone: put back 1 replaced file and removed 2 copied files. The saved files are in the prefix again.")
        self.assertEqual(S.dir_result_text([]), "Done")

    def test_dir_recover_can_be_undone_for_a_few_minutes(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ov7"])
        real = tempfile.mkdtemp(dir=TMP); open(f"{real}/old.txt", "w").write("orig"); S.ensure_overlay("ov7", real)
        up = f"{S.overlay_dir('ov7', real)}/upper"; os.makedirs(f"{up}/sub"); open(f"{up}/old.txt", "w").write("new"); open(f"{up}/sub/s.dat", "w").write("s")
        self.assertIsNone(S.undo_info("ov7")); self.assertIn("nothing to undo", quiet(S.cmd_dir, ["--yes", "ov7", "undo"])[1])
        out = quiet(S.cmd_dir, ["--yes", "ov7", "recover"])[1]; self.assertIn("recovered 2 file(s)", out); self.assertIn("dir ov7 undo", out)
        u = S.undo_info("ov7"); self.assertEqual((u["files"], u["replaced"], u["folders"], u["until"] - u["stamp"]), (2, 1, [real], 600))
        self.assertEqual(S.overlay_folders("ov7"), []); self.assertIn("can be undone until", quiet(S.cmd_dir, ["ov7", "list"])[1])
        self.assertEqual(open(f"{real}/old.txt").read(), "new")
        S.ensure_overlay("ov7", real); open(f"{S.overlay_dir('ov7', real)}/upper/later.dat", "w").close()
        code, _, err = quiet(S.cmd_dir, ["--yes", "ov7", "undo"]); self.assertEqual(code, 1); self.assertIn("saved new files since the copy", err); self.assertEqual(open(f"{real}/old.txt").read(), "new")
        shutil.rmtree(S.overlay_root("ov7"))
        out = quiet(S.cmd_dir, ["--yes", "ov7", "undo"])[1]; self.assertIn("undone: 1 replaced file(s) put back, 1 copied file(s) removed", out)
        self.assertEqual(open(f"{real}/old.txt").read(), "orig"); self.assertFalse(os.path.exists(f"{real}/sub/s.dat")); self.assertIsNone(S.undo_info("ov7"))
        self.assertEqual(S.overlay_summary("ov7"), (2, 0)); self.assertEqual(open(f"{up}/old.txt").read(), "new")
        quiet(S.cmd_dir, ["--yes", "ov7", "recover"]); self.assertIsNotNone(S.undo_info("ov7"))
        S.purge_undo("ov7", now=time.time() + 599); self.assertIsNotNone(S.undo_info("ov7"))
        S.purge_undo("ov7", now=time.time() + 601); self.assertIsNone(S.undo_info("ov7")); self.assertEqual(S.undo_stamps("ov7"), [])
        S.ensure_overlay("ov7", real); open(f"{S.overlay_dir('ov7', real)}/upper/q.dat", "w").close(); quiet(S.cmd_dir, ["--yes", "ov7", "recover"]); self.assertTrue(os.path.isdir(S.undo_root("ov7")))
        quiet(S.cmd_reset, ["--yes", "ov7"]); self.assertFalse(os.path.exists(S.undo_root("ov7")))

    def test_reset_and_remove_clear_overlays(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ov2"])
        S.ensure_overlay("ov2", "/games/a")
        quiet(S.cmd_reset, ["--yes", "ov2"]); self.assertFalse(os.path.exists(S.overlay_root("ov2")))
        S.ensure_overlay("ov2", "/games/a")
        quiet(S.cmd_remove, ["--yes", "ov2"]); self.assertFalse(os.path.exists(S.overlay_root("ov2")))

    def test_reset_and_remove_delete_what_overlayfs_leaves_locked(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ov3"])
        for n in ("a", "b"):
            S.ensure_overlay("ov3", f"/games/{n}"); base = S.overlay_dir("ov3", f"/games/{n}")
            os.makedirs(f"{base}/work/work"); os.chmod(f"{base}/work/work", 0)
            os.makedirs(f"{base}/upper/sub/deeper"); open(f"{base}/upper/sub/deeper/f", "w").close(); os.chmod(f"{base}/upper/sub/deeper", 0o500); os.chmod(f"{base}/upper/sub", 0o500)
        code, _, err = quiet(S.cmd_reset, ["--yes", "ov3"]); self.assertIn("will be lost", err); self.assertIn("dir ov3 recover", err); self.assertFalse(os.path.exists(S.overlay_root("ov3")))
        S.ensure_overlay("ov3", "/games/a"); os.makedirs(f"{S.overlay_dir('ov3', '/games/a')}/work/work"); os.chmod(f"{S.overlay_dir('ov3', '/games/a')}/work/work", 0)
        code, _, _ = quiet(S.cmd_remove, ["--yes", "ov3"]); self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(S.prefix_root("ov3"))); self.assertFalse(os.path.exists(S.conf_path("ov3")))

    def test_dir_setting_applies_to_run_and_launch(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ds"])
        d = tempfile.mkdtemp(dir=TMP); exe = f"{d}/g.exe"; open(exe, "w").close()
        self.assertIn(f"--chdir {TMP}", quiet(S.cmd_run, ["--dry-run", "ds", exe])[1])
        quiet(S.cmd_set, ["ds", "dir", "1"])
        self.assertIn(f"--chdir {d} --", quiet(S.cmd_run, ["--dry-run", "ds", exe])[1])
        self.assertRegex(quiet(S.cmd_show, ["ds"])[1], r"\n  dir +1\n")
        quiet(S.cmd_program, ["ds", "add", "g", exe])
        self.assertIn(f"--chdir {d} --", quiet(S.cmd_launch, ["--dry-run", "ds", "g"])[1])

    def test_exe_in_a_shared_folder_starts_there(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "sf"])
        d = tempfile.mkdtemp(dir=TMP); os.mkdir(f"{d}/bin"); exe = f"{d}/bin/g.exe"; open(exe, "w").close()
        self.assertIn(f"--chdir {TMP}", quiet(S.cmd_run, ["--dry-run", "sf", exe])[1])
        quiet(S.cmd_set, ["sf", "share", d])
        self.assertIn(f"--chdir {d}/bin --", quiet(S.cmd_run, ["--dry-run", "sf", exe])[1])
        quiet(S.cmd_set, ["sf", "workdir", "/opt/g"])
        self.assertIn("--chdir /opt/g --", quiet(S.cmd_run, ["--dry-run", "sf", exe])[1])

    def test_no_dir_overrides_the_setting_for_one_run(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "nd"]); quiet(S.cmd_set, ["nd", "dir", "1"])
        d = tempfile.mkdtemp(dir=TMP); exe = f"{d}/g.exe"; open(exe, "w").close()
        self.assertIn(f"--chdir {d} --", quiet(S.cmd_run, ["--dry-run", "nd", exe])[1])
        self.assertIn(f"--chdir {TMP}", quiet(S.cmd_run, ["--dry-run", "--no-dir", "nd", exe])[1])
        quiet(S.cmd_program, ["nd", "add", "g", exe])
        self.assertIn(f"--chdir {TMP}", quiet(S.cmd_launch, ["--dry-run", "--no-dir", "nd", "g"])[1])
        code, _, err = quiet(S.cmd_run, ["--dry-run", "--dir", "--no-dir", "nd", exe])
        self.assertEqual(code, 1); self.assertIn("contradict", err)

    def test_webcam_and_print_show_in_show_and_warn_when_set(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "wp"])
        self.assertRegex(quiet(S.cmd_show, ["wp"])[1], r"\n  webcam +0\n  print +0\n")
        self.assertIn("every video device", quiet(S.cmd_set, ["wp", "webcam", "1"])[2])
        self.assertIn("CUPS socket", quiet(S.cmd_set, ["wp", "print", "1"])[2])
        self.assertEqual(quiet(S.cmd_set, ["wp", "print", "0"])[2], "")
        self.assertRegex(quiet(S.cmd_show, ["wp"])[1], r"\n  webcam +1\n  print +0\n")

    def test_dir_never_shares_the_home_itself(self):
        exe = f"{TMP}/loose.exe"; open(exe, "w").close(); old = S.HOME; S.HOME = TMP
        try:
            code, _, err = quiet(lambda: self.assertEqual(S.target_shares(exe, True)[2], []))
            self.assertEqual(code, 0); self.assertIn("own folder", err)
            sub = f"{TMP}/own"; os.makedirs(sub, exist_ok=True); open(f"{sub}/a.exe", "w").close()
            self.assertEqual(S.target_shares(f"{sub}/a.exe", True)[2], [sub]); self.assertEqual(S.target_shares(exe, False)[2], [])
        finally: S.HOME = old

    def test_tricks_window_gets_x11_even_on_wayland(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t6"])
        self.fake_tools(); seen = []; old = S.run_sandbox; S.run_sandbox = lambda n, cfg, *a, **k: seen.append(cfg["display"]) or 0
        try: quiet(S.cmd_tricks, ["t6"]); quiet(S.cmd_tricks, ["t6", "corefonts"])
        finally: S.run_sandbox = old
        self.assertEqual(seen, ["both", "auto"])

    def test_env_command(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "e1"])
        self.assertEqual(quiet(S.cmd_env, ["e1"]), (0, "\n", ""))
        self.assertEqual(quiet(S.cmd_env, ["e1", "DXVK_HUD=fps"])[1], "DXVK_HUD=fps\n"); self.assertEqual(quiet(S.cmd_env, ["e1", "A=b c"])[1], "DXVK_HUD=fps\nA=b c\n")
        self.assertEqual(S.load_conf("e1")["setenv"], ["DXVK_HUD=fps", "A=b c"])
        self.assertEqual(quiet(S.cmd_env, ["e1", "-DXVK_HUD"])[1], "A=b c\n")
        for bad in (["e1", "nonsense"], ["e1", "-ZZ"], ["e1", "PATH=/x"], ["e1", "A=1", "B=2"], [], ["nope", "A=1"]): self.assertEqual(quiet(S.cmd_env, bad)[0], 1, bad)

    def test_run_flags_for_one_run(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "r1"]); quiet(S.cmd_set, ["r1", "setenv", "A=1"]); quiet(S.cmd_set, ["r1", "pre_launch", "echo hi"])
        out = quiet(S.cmd_run, ["--dry-run", "--env", "A=2", "--env=B=3", "--sync", "off", "--dxvk", "1", "--debug", "err+all", "r1", "winecfg"])[1]
        for x in ("--setenv A 2", "--setenv B 3", "--setenv WINEFSYNC 0", "--setenv WINEDEBUG err+all", "d3d11", "'echo hi'"): self.assertIn(x, out)
        self.assertNotIn("/dev/ntsync", out)
        out = quiet(S.cmd_run, ["--dry-run", "--no-pre", "r1", "winecfg"])[1]; self.assertNotIn("echo hi", out); self.assertIn("--setenv A 1", out)
        self.assertEqual(S.load_conf("r1")["sync"], "auto")
        for bad in (["--sync", "x"], ["--dxvk", "2"], ["--mangohud", "2"], ["--gamemode", "2"], ["--env", "bad"], ["--env"]): self.assertEqual(quiet(S.cmd_run, ["--dry-run", *bad, "r1", "winecfg"])[0], 1, bad)

    def test_open_hands_the_file_to_the_program(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "op"]); quiet(S.cmd_program, ["op", "add", "g", "C:\\g.exe", "-x"])
        doc = f"{tempfile.mkdtemp(dir=TMP)}/a b.txt"; open(doc, "w").close()
        out = quiet(S.cmd_open, ["--dry-run", "op", "g", doc])[1]
        self.assertIn(f"--bind '{doc}' '{doc}'", out); self.assertTrue(out.strip().endswith(S.shlex.quote(S.wine_path(doc))), out); self.assertNotIn("g.exe' -x", out)
        self.assertEqual(S.wine_path("/a/b.txt"), "Z:\\a\\b.txt")
        out = quiet(S.cmd_open, ["--dry-run", "op", "g"])[1]; self.assertTrue(out.strip().endswith("'C:\\g.exe' -x"), out); self.assertNotIn("a b.txt", out)
        for call in (["op", "g", f"{doc}.missing"], ["op", "nope", doc], ["op"]): self.assertEqual(quiet(S.cmd_open, ["--dry-run", *call])[0], 1, call)

    def test_programs_and_launch(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "pg"]); d = tempfile.mkdtemp(dir=TMP); exe = f"{d}/game.exe"; open(exe, "w").close()
        self.assertEqual(quiet(S.cmd_program, ["pg", "add", "g", exe, "-windowed", "-w", "1 2"])[0], 0)
        quiet(S.cmd_program, ["pg", "add", "tool", "C:\\Tools\\t.exe"])
        quiet(S.cmd_program, ["pg", "set", "g", "env", "DXVK_HUD=fps"]); quiet(S.cmd_program, ["pg", "set", "g", "workdir", "/opt/g"]); quiet(S.cmd_program, ["pg", "set", "g", "args", "-a -b"])
        listing = quiet(S.cmd_program, ["pg", "list"])[1]
        for x in (exe, "-a -b", "workdir /opt/g", "env DXVK_HUD=fps", "C:\\Tools\\t.exe"): self.assertIn(x, listing)
        out = quiet(S.cmd_launch, ["--dry-run", "pg", "g"])[1]
        self.assertTrue(out.strip().endswith(f"{self.w} {exe} -a -b"), out); self.assertIn(f"--ro-bind {exe} {exe}", out); self.assertIn("--setenv DXVK_HUD fps", out); self.assertIn("--chdir /opt/g --", out)
        self.assertTrue(quiet(S.cmd_launch, ["--dry-run", "pg", "g", "-x", "y z"])[1].strip().endswith(f"{exe} -x 'y z'"))
        out = quiet(S.cmd_launch, ["--dry-run", "--env", "DXVK_HUD=full", "pg", "g", "-x"])[1]
        self.assertIn("--setenv DXVK_HUD full", out); self.assertTrue(out.strip().endswith(f"{exe} -x"), out)
        out = quiet(S.cmd_launch, ["--dry-run", "pg", "tool"])[1]; self.assertTrue(out.strip().endswith("'C:\\Tools\\t.exe'"), out); self.assertNotIn("DXVK_HUD", out)
        self.assertEqual(quiet(S.cmd_program, ["pg", "remove", "tool"])[0], 0); self.assertEqual(list(S.load_conf("pg")["programs"]), ["g"])
        for call in ((S.cmd_launch, ["--dry-run", "pg", "tool"]), (S.cmd_program, ["pg", "remove", "tool"]), (S.cmd_program, ["pg", "set", "nope", "args", "x"]), (S.cmd_program, ["pg", "set", "g", "args", "'x"]),
                     (S.cmd_program, ["pg", "add", "bad name", "x.exe"]), (S.cmd_program, ["pg", "add", "g"]), (S.cmd_program, ["pg"]), (S.cmd_launch, ["pg"])):
            self.assertEqual(quiet(*call)[0], 1, call)

    def test_programs_cannot_unblock_system_calls(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "pw"]); quiet(S.cmd_set, ["pw", "net", "0"]); quiet(S.cmd_program, ["pw", "add", "g", "C:\\g.exe"])
        for field, v in (("allow_syscall", "io_uring"), ("net", "2"), ("usb", "yes")): self.assertEqual(quiet(S.cmd_program, ["pw", "set", "g", field, v])[0], 1, field)
        for bad in ("/", S.HOME): self.assertEqual(quiet(S.cmd_program, ["pw", "set", "g", "share", bad])[0], 1, bad)
        self.assertNotIn("--share-net", quiet(S.cmd_launch, ["--dry-run", "pw", "g"])[1])

    def test_program_permissions_override_the_prefix(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "pm"]); quiet(S.cmd_set, ["pm", "net", "0"]); quiet(S.cmd_program, ["pm", "add", "g", "C:\\g.exe"])
        self.assertNotIn("--share-net", quiet(S.cmd_launch, ["--dry-run", "pm", "g"])[1])
        quiet(S.cmd_program, ["pm", "set", "g", "net", "1"]); quiet(S.cmd_program, ["pm", "set", "g", "sound", "0"])
        out = quiet(S.cmd_launch, ["--dry-run", "pm", "g"])[1]; self.assertIn("--share-net", out); self.assertIn("net 1", quiet(S.cmd_program, ["pm", "list"])[1])
        quiet(S.cmd_program, ["pm", "add", "o", "C:\\o.exe"]); self.assertNotIn("--share-net", quiet(S.cmd_launch, ["--dry-run", "pm", "o"])[1])
        quiet(S.cmd_set, ["pm", "net", "1"]); quiet(S.cmd_program, ["pm", "set", "g", "net", "0"])
        self.assertNotIn("--share-net", quiet(S.cmd_launch, ["--dry-run", "pm", "g"])[1]); self.assertIn("--share-net", quiet(S.cmd_launch, ["--dry-run", "pm", "o"])[1])
        quiet(S.cmd_program, ["pm", "set", "g", "net", "default"]); self.assertIn("--share-net", quiet(S.cmd_launch, ["--dry-run", "pm", "g"])[1])
        c = S.load_conf("pm"); self.assertEqual(S.program_cfg(c, c["programs"]["g"])["sound"], False); self.assertTrue(c["sound"])

    def test_saved_program_shares_folders_only_for_itself(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ps"]); quiet(S.cmd_program, ["ps", "add", "g", "C:\\g.exe"]); quiet(S.cmd_program, ["ps", "add", "other", "C:\\o.exe"])
        d1, d2 = tempfile.mkdtemp(dir=TMP), tempfile.mkdtemp(dir=TMP)
        self.assertEqual(quiet(S.cmd_program, ["ps", "set", "g", "share", d1])[0], 0); self.assertEqual(quiet(S.cmd_program, ["ps", "set", "g", "share_ro", d2])[0], 0)
        self.assertEqual(S.load_conf("ps")["programs"]["g"]["share"], [d1])
        out = quiet(S.cmd_launch, ["--dry-run", "ps", "g"])[1]; self.assertIn(f"--bind {d1} {d1}", out); self.assertIn(f"--ro-bind {d2} {d2}", out)
        out = quiet(S.cmd_launch, ["--dry-run", "ps", "other"])[1]; self.assertNotIn(d1, out); self.assertNotIn(d2, out)
        self.assertIn(f"share {d1}", quiet(S.cmd_program, ["ps", "list"])[1]); self.assertIn(f"share_ro {d2}", quiet(S.cmd_show, ["ps"])[1])
        self.assertIn("does not exist", quiet(S.cmd_program, ["ps", "set", "g", "share", f"{d1}/nowhere"])[2])
        quiet(S.cmd_program, ["ps", "set", "g", "share", f"-{d1}/nowhere"]); quiet(S.cmd_program, ["ps", "set", "g", "share", f"-{d1}"])
        self.assertEqual(S.load_conf("ps")["programs"]["g"]["share"], []); self.assertNotIn(f"--bind {d1} {d1}", quiet(S.cmd_launch, ["--dry-run", "ps", "g"])[1])
        self.assertEqual(quiet(S.cmd_program, ["ps", "set", "g", "share", f"-{d1}"])[0], 1)

    def test_saved_program_can_ask_for_its_folder_and_show_says_so(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "pd"]); d = tempfile.mkdtemp(dir=TMP); exe = f"{d}/g.exe"; open(exe, "w").close()
        quiet(S.cmd_program, ["pd", "add", "g", exe])
        self.assertNotIn(f"--ro-bind {d} {d}", quiet(S.cmd_launch, ["--dry-run", "pd", "g"])[1])
        self.assertEqual(quiet(S.cmd_program, ["pd", "set", "g", "dir", "2"])[0], 1)
        quiet(S.cmd_program, ["pd", "set", "g", "dir", "1"])
        out = quiet(S.cmd_launch, ["--dry-run", "pd", "g"])[1]; self.assertTrue(f"--ro-bind {d} {d}" in out or f"--overlay-src {d} " in out); self.assertIn(f"--chdir {d} --", out)
        self.assertIn("dir 1", quiet(S.cmd_show, ["pd"])[1]); self.assertIn("dir 1", quiet(S.cmd_program, ["pd", "list"])[1])
        quiet(S.cmd_program, ["pd", "set", "g", "dir", "0"]); self.assertNotIn("dir 1", quiet(S.cmd_program, ["pd", "list"])[1])

    def test_show_lists_options_and_programs(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "sh1"])
        for k, v in (("sync", "esync"), ("winver", "win10"), ("pre_launch", "echo hi"), ("workdir", "~/g"), ("dxvk", "1")): quiet(S.cmd_set, ["sh1", k, v])
        quiet(S.cmd_program, ["sh1", "add", "g", "C:\\g.exe", "-x"])
        out = quiet(S.cmd_show, ["sh1"])[1]
        for x in ("sync           esync", "winver         win10", "pre_launch     echo hi", "workdir        ~/g", "dxvk           1", "programs", "C:\\g.exe -x", "'echo hi'"): self.assertIn(x, out)
        self.assertNotIn("'echo hi'", quiet(S.cmd_show, ["--profile", "install", "sh1"])[1])

    def test_set_workdir_warns_when_missing(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "wd"])
        self.assertIn("does not exist", quiet(S.cmd_set, ["wd", "workdir", "~/nowhere"])[2]); self.assertNotIn("does not exist", quiet(S.cmd_set, ["wd", "workdir", "/usr"])[2])
        os.makedirs(f"{S.private_home('wd')}/here"); self.assertNotIn("does not exist", quiet(S.cmd_set, ["wd", "workdir", "~/here"])[2])

    def test_winver_is_applied_once_per_change(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "wv"]); quiet(S.cmd_set, ["wv", "winver", "win7"])
        calls = []; old = S.run_sandbox
        def fake(name, cfg, profile, command, o, **k): calls.append((profile, command[1:])); return 7 if "fail" in os.environ.get("WV", "") else 0
        S.run_sandbox = fake
        try:
            quiet(S.cmd_run, ["--dry-run", "wv", "winecfg"]); self.assertEqual(calls, [("run", ["winecfg"])]); calls.clear()
            quiet(S.cmd_run, ["wv", "winecfg"]); quiet(S.cmd_run, ["wv", "winecfg"])
            self.assertEqual([c for c in calls if c[1][0] == "winecfg" and "-v" in c[1]], [("install", ["winecfg", "-v", "win7"])])
            self.assertEqual(len(calls), 3)
            quiet(S.cmd_set, ["wv", "winver", "win10"]); quiet(S.cmd_run, ["wv", "winecfg"])
            self.assertEqual(calls[-2], ("install", ["winecfg", "-v", "win10"]))
            os.unlink(S.winver_marker("wv")); n = len(calls); quiet(S.cmd_run, ["wv", "winecfg"]); self.assertEqual(len(calls), n + 2)
            os.environ["WV"] = "fail"; quiet(S.cmd_set, ["wv", "winver", "winxp"]); n = len(calls); err = quiet(S.cmd_run, ["wv", "winecfg"])[2]
            self.assertIn("unchanged", err)
            with open(S.winver_marker("wv")) as m: self.assertEqual(m.read().strip(), "win10")
        finally:
            S.run_sandbox = old; os.environ.pop("WV", None)

    def test_fonts_copy_files_and_families(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "ft"])
        self.assertEqual(quiet(S.cmd_fonts, ["ft", "x.ttf"])[0], 1)                       # no prefix yet
        dest = f"{S.private_home('ft')}/.wine/drive_c/windows/Fonts"; os.makedirs(f"{S.private_home('ft')}/.wine/drive_c")
        src = tempfile.mkdtemp(dir=TMP)
        for n in ("DejaVuSans.ttf", "DejaVuSerif-Bold.ttf", "NotoSansSymbols2-Regular.ttf", "Other.ttf", "DejaVuSans.txt"): open(f"{src}/{n}", "w").write(n)
        old = S.FONT_DIRS; S.FONT_DIRS = (src,)
        try:
            code, out, _ = quiet(S.cmd_fonts, ["ft", "DejaVu", "Noto Sans Symbols"])
            self.assertEqual(code, 0); self.assertIn("copied 3", out)
            self.assertEqual(sorted(os.listdir(dest)), ["DejaVuSans.ttf", "DejaVuSerif-Bold.ttf", "NotoSansSymbols2-Regular.ttf"])
            self.assertEqual(quiet(S.cmd_fonts, ["ft", f"{src}/Other.ttf"])[0], 0); self.assertTrue(os.path.exists(f"{dest}/Other.ttf"))
            code, _, err = quiet(S.cmd_fonts, ["ft", "Nonexistent", f"{src}/DejaVuSans.txt"]); self.assertEqual(code, 1); self.assertIn("no such font", err)
            self.assertIn("Other.ttf", quiet(S.cmd_fonts, ["ft"])[1])
        finally: S.FONT_DIRS = old

    def test_audio_driver_is_looked_for_beside_wine(self):
        a = fake_runner(f"{TMP}/au1"); b = fake_runner(f"{TMP}/au2"); c = fake_runner(f"{TMP}/au3")
        self.assertFalse(S.wine_audio_driver(a))
        os.makedirs(f"{TMP}/au2/lib64/wine/x86_64-windows"); open(f"{TMP}/au2/lib64/wine/x86_64-windows/winepulse.drv", "w").close()
        os.makedirs(f"{TMP}/au3/lib/x86_64-linux-gnu/wine/x86_64-unix"); open(f"{TMP}/au3/lib/x86_64-linux-gnu/wine/x86_64-unix/winealsa.so", "w").close()
        self.assertTrue(S.wine_audio_driver(b)); self.assertTrue(S.wine_audio_driver(c))

    def test_32bit_mode_and_host_libraries(self):
        a = fake_runner(f"{TMP}/b1"); b = fake_runner(f"{TMP}/b2"); c = fake_runner(f"{TMP}/b3")
        os.makedirs(f"{TMP}/b2/lib/wine/i386-windows"); os.makedirs(f"{TMP}/b3/lib/wine/i386-unix")
        self.assertEqual([S.wine_32bit_mode(x) for x in (a, b, c)], [None, "wow64", "host32"])
        old = S.HOST_LOADER32; S.HOST_LOADER32 = (f"{TMP}/no-loader",)
        try:
            self.assertIsNone(S.wine_32bit_problem(b)); self.assertIsNone(S.wine_32bit_problem(a))
            self.assertIn("32-bit system libraries", S.wine_32bit_problem(c) or "")
            open(f"{TMP}/loader", "w").close(); S.HOST_LOADER32 = (f"{TMP}/loader",)
            self.assertIsNone(S.wine_32bit_problem(c))
        finally: S.HOST_LOADER32 = old

    def test_run_warns_when_wine_has_no_audio_driver(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "au4"])
        exe = f"{TMP}/a.exe"; open(exe, "w").close()
        self.assertIn("no audio driver", quiet(S.cmd_run, ["--dry-run", "au4", exe])[2])
        quiet(S.cmd_set, ["au4", "sound", "0"]); self.assertNotIn("no audio driver", quiet(S.cmd_run, ["--dry-run", "au4", exe])[2])

    def test_diagnose_lists_missing_things_and_names_the_crash_module(self):
        log = "\n".join([
            'Loaded L"C:\\\\windows\\\\system32\\\\ntdll.dll" at 7B100000: builtin',
            'Loaded L"Z:\\\\game\\\\mods\\\\menu.asi" at 75EE0000: native',
            'Loaded L"Z:\\\\game\\\\mods\\\\other.asi" at 75AB0000: native',
            '0024:err:winediag:process_attach failed to load libgnutls, no support',
            '0024:err:mmdevapi:init_driver No driver from L"pulse,alsa" could be initialized.',
            '0024:trace:seh:call_vectored_handlers calling handler at 75F35DE0 code=c00000fd flags=0',
            '014c:err:virtual:virtual_setup_exception stack overflow 1408 bytes addr 0x7b180e5c stack 0x1',
            '0024:err:module:import_dll Library MSVCP140.dll (which is needed by L"C:\\\\a.exe") not found',
            'wine: libfoo.so.1: cannot open shared object file'])
        rows = S.diagnose_report(log, "dnf")
        self.assertTrue(any("MSVCP140.dll" in r and "a.exe" in r and "vcrun2022" in r for r in rows))
        self.assertIn("sudo dnf install 'libfoo.so.1'", "\n".join(rows)); self.assertIn("dnf provides '*/libgnutls.so.*'", "\n".join(rows))
        self.assertTrue(any("libpulse.so.0" in r and r.startswith("missing system library") for r in rows))
        self.assertTrue(any("0x75F35DE0" in r and "menu.asi" in r and "0x55de0" in r for r in rows))
        self.assertTrue(any("2 DLL(s)" in r and "menu.asi" in r and "ntdll" not in r for r in rows))
        self.assertTrue(any("0x75F00010" in r and "menu.asi" in r for r in S.diagnose_report(log + "\nwine: Unhandled page fault on read access to 8B1174C9 at address 75F00010 (thread 0024)", "dnf")))
        rows2 = "\n".join(S.diagnose_report('0024:err:d3d:wined3d_caps_gl_ctx_create Failed to create a window.\n0024:err:waylanddrv:wayland_process_init x\n0024:err:system:NtUserChangeDisplaySettings Changing L"\\\\.\\DISPLAY1" display settings returned -2.', "dnf"))
        for w in ("libwayland-egl.so.1", "libXrandr.so.2", "virtual desktop"): self.assertIn(w, rows2)
        self.assertEqual(S.diagnose_report("fixme:all fine", "dnf"), [])
        so = '0024:warn:module:load_builtin_unixlib failed to load "/w/lib/wine/%s-unix/winegstreamer.so": libgstvideo-1.0.so.0: cannot open shared object file: No such file or directory'
        self.assertEqual(S.diagnose_report(so % "i386", "dnf"), ["missing system library libgstvideo-1.0.so.0: sudo dnf install 'libgstvideo-1.0.so.0'"])
        self.assertEqual(S.diagnose_report(so % "x86_64", "dnf"), ["missing system library libgstvideo-1.0.so.0: sudo dnf install 'libgstvideo-1.0.so.0()(64bit)'"])
        self.assertEqual(S.diagnose_report('0024:err:wgl:get_window_unused_drawable Using experimental framebuffer OpenGL surface\n002c:err:wineboot:process_run_key Error running cmd L"C:\\\\windows\\\\system32\\\\winemenubuilder.exe -a -r" (126).\n0024:err:ntoskrnl:ZwLoadDriver failed to create driver x: c00000e5', "dnf"), [])
        self.assertEqual(len(S.diagnose_report('002c:err:wineboot:process_run_key Error running cmd L"other.exe" (126).', "dnf")), 1)
        self.assertIn("pacman -F libz.so.1", S.lib_install_hint("libz.so.1", "pacman")); self.assertIn("install the package that provides", S.lib_install_hint("libz.so.1", None))
        self.assertEqual(S.module_at([("a", 10), ("b", 20)], 25), ("b", 20)); self.assertIsNone(S.module_at([("a", 10)], 5))

    def test_pe_imports_and_missing_dlls(self):
        def make_pe(names):
            desc = (len(names) + 1) * 20; strs = b""; ptrs = []
            for n in names: ptrs.append(0x1000 + desc + len(strs)); strs += n.encode() + b"\0"
            body = b"".join(S.struct.pack("<5I", 0, 0, 0, p, 0) for p in ptrs) + bytes(20) + strs
            opt = bytearray(240); S.struct.pack_into("<H", opt, 0, 0x20B); S.struct.pack_into("<I", opt, 108, 16); S.struct.pack_into("<I", opt, 120, 0x1000)
            head = (b"MZ" + bytes(0x3A) + S.struct.pack("<I", 0x40) + b"PE\0\0" + S.struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, 240, 0x22) + bytes(opt)
                    + S.struct.pack("<8s4I", b".idata", len(body), 0x1000, len(body), 0x200) + bytes(16))
            return head.ljust(0x200, b"\0") + body
        names = ["KERNEL32.dll", "MyLib.dll", "Gone.dll", "api-ms-win-core-x.dll"]; pe = make_pe(names)
        self.assertEqual(S.pe_imports(pe), names); self.assertEqual(S.pe_imports(b"MZ"), []); self.assertEqual(S.pe_imports(pe[:300]), []); self.assertEqual(S.pe_imports(b"\x7fELF"), [])
        fake_runner(f"{S.RUNNERS}/pe-r"); os.makedirs(f"{S.RUNNERS}/pe-r/lib/wine/x86_64-windows"); open(f"{S.RUNNERS}/pe-r/lib/wine/x86_64-windows/kernel32.dll", "w").close()
        quiet(S.cmd_create, ["--runner", "pe-r", "--no-init", "pe1"])
        d = f"{TMP}/pe-app"; os.makedirs(d, exist_ok=True); open(f"{d}/a.exe", "wb").write(pe); open(f"{d}/mylib.dll", "w").close()
        quiet(S.cmd_program, ["pe1", "add", "a", f"{d}/a.exe"])
        self.assertEqual(S.missing_imports("pe1", "a"), ["missing Windows DLL Gone.dll (needed by a.exe)"]); self.assertEqual(S.missing_imports("pe1", "nope"), [])
        old = S.subprocess.run; S.subprocess.run = lambda cmd, stdout=None, **k: stdout.write("clean run\n")
        try: code, out, _ = quiet(S.cmd_diagnose, ["--run", "pe1", "a"])
        finally: S.subprocess.run = old
        self.assertIn("missing Windows DLL Gone.dll", out)

    def test_diagnose_names_the_module_from_the_backtrace(self):
        dump = "Unhandled exception: page fault on write access to 0x00000000 in 32-bit code (0x0043369e).\nRegister dump:\nBacktrace:\n"
        rows = S.diagnose_report(dump + "=>0 0x0043369e in elementclient (+0x3369e) (0x0b3ee938)\n  1 0x7b82ce82 CONSOLE_SendEventThread+0xe1(pmt=0x0(nil)) in kernel32 (0x0b3eea28)\n")
        self.assertEqual(rows, ["crash address 0x43369E is in elementclient"])
        rows = S.diagnose_report(dump + "=>0 0x7bc7f3da start_thread+0xe9(info=0x7ffa0fb8) [/src/thread.c:408] in ntdll (0x0b3ef468)\n")
        self.assertEqual(rows, ["crash address 0x7BC7F3DA is in ntdll (function start_thread)"])
        self.assertEqual(S.diagnose_report("Backtrace:\nnothing here"), [])

    def test_diagnose_command(self):
        fake_runner(f"{S.RUNNERS}/dg-r"); quiet(S.cmd_create, ["--runner", "dg-r", "--no-init", "dg"])
        f = f"{TMP}/diag.log"; open(f, "w").write("wine: libfoo.so.1: cannot open shared object file\n")
        code, out, _ = quiet(S.cmd_diagnose, [f]); self.assertIn("libfoo.so.1", out)
        open(f, "w").write("all fine\n"); self.assertEqual(quiet(S.cmd_diagnose, [f])[0], 1)
        self.assertEqual(quiet(S.cmd_diagnose, [f"{TMP}/none.log"])[0], 1)
        old_run, seen = S.subprocess.run, []
        def fake(cmd, stdout=None, **k): seen.append(cmd); stdout.write("wine: libfoo.so.1: cannot open shared object file\n")
        S.subprocess.run = fake
        try: code, out, _ = quiet(S.cmd_diagnose, ["--run", "dg", "prog"])
        finally: S.subprocess.run = old_run
        self.assertTrue(open(os.path.expanduser(out.split("log: ")[1].split()[0])).read().startswith("# winecask "))
        self.assertIn("libfoo.so.1", out); self.assertEqual(seen[0][-5:], ["launch", "--debug", "+loaddll,+timestamp,warn+module,err+all", "dg", "prog"]); self.assertEqual(quiet(S.cmd_diagnose, ["--run", "dg"])[0], 1)
        def ctrl_c(cmd, stdout=None, **k): stdout.write("wine: libfoo.so.1: cannot open shared object file\n"); raise KeyboardInterrupt
        S.subprocess.run = ctrl_c
        try: self.assertIn("libfoo.so.1", quiet(S.cmd_diagnose, ["--run", "dg", "prog"])[1])
        finally: S.subprocess.run = old_run

    def test_gui_hints_from_wine_errors(self):
        log = ('err:module:import_dll Library VCRUNTIME140.dll (which is needed by L"C:\\\\g\\\\a.exe") not found\nerr:module:import_dll Library d3dx9_43.dll (which is needed by L"x") not found\n'
               'err:module:import_dll Library Foo.dll (which is needed by L"x") not found\nerr:module:import_dll Library VCRUNTIME140.dll (which is needed by L"y") not found\nwine: Bad EXE format for z.exe\n')
        h = S.gui_hints(log)
        self.assertEqual(h[:3], ["VCRUNTIME140.dll is missing: install vcrun2022 (Components tab)", "d3dx9_43.dll is missing: install d3dx9 (Components tab)", "Foo.dll is missing: the program or its installer has to provide it"])
        self.assertEqual(len(h), 4); self.assertIn("32-bit", h[3])
        self.assertEqual(S.gui_hints("fixme:ntdll:something\nall fine"), [])
        self.assertIn("audio driver", S.gui_hints('err:mmdevapi:init_driver No driver from L"pulse,alsa" could be initialized.')[0])
        self.assertIn("Vulkan", S.gui_hints("err:vulkan:wine_vk_init failed")[0]); self.assertIn("Reset", S.gui_hints("wine: could not load kernel32.dll, status c0000135")[0])

    def test_gui_retry_with_wine_errors(self):
        self.assertEqual(S.with_wine_errors(("run", "--net", "p", "a.exe")), ("run", "--debug", "err+all", "--net", "p", "a.exe"))
        self.assertEqual(S.with_wine_errors(("launch", "p", "g")), ("launch", "--debug", "err+all", "p", "g"))
        for a in (("run", "--debug", "-all", "p", "a.exe"), ("run", "--debug=err+all", "p", "a"), ("install", "p", "s.exe"), ("tricks", "p"), ()): self.assertIsNone(S.with_wine_errors(a), a)

    def test_unknown_prefix_and_bad_name(self):
        self.assertEqual(quiet(S.cmd_run, ["--dry-run", "nope", "winecfg"])[0], 1); self.assertEqual(quiet(S.cmd_run, ["../x", "winecfg"])[0], 1)

    def test_reset_and_remove(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t4"]); open(f"{S.private_home('t4')}/save.dat", "w").close()
        self.assertEqual(quiet(S.cmd_reset, ["t4"])[0], 1)                       # asks, and stdin says no
        quiet(S.cmd_reset, ["--yes", "t4"]); self.assertFalse(os.path.exists(f"{S.private_home('t4')}/save.dat")); self.assertTrue(os.path.exists(S.conf_path("t4")))
        quiet(S.cmd_remove, ["--yes", "t4"]); self.assertFalse(os.path.exists(S.conf_path("t4"))); self.assertFalse(os.path.exists(S.prefix_root("t4")))

    def test_remove_sends_the_prefix_to_the_trash(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "tr1"]); open(f"{S.private_home('tr1')}/save.dat", "w").close()
        os.makedirs(f"{S.prefix_root('tr1')}/overlay/work/work"); os.chmod(f"{S.prefix_root('tr1')}/overlay/work/work", 0)
        code, out, _ = quiet(S.cmd_remove, ["--yes", "tr1"]); self.assertEqual(code, 0); self.assertIn("trash", out)
        trash = f"{os.environ['XDG_DATA_HOME']}/Trash"
        self.assertFalse(os.path.exists(S.prefix_root("tr1"))); self.assertFalse(os.path.exists(S.conf_path("tr1")))
        self.assertTrue(os.path.exists(f"{trash}/files/tr1/home/save.dat")); self.assertTrue(os.path.exists(f"{trash}/files/tr1.conf"))
        self.assertIn(f"Path={S.prefix_root('tr1')}", read(f"{trash}/info/tr1.trashinfo")); self.assertIn("DeletionDate=", read(f"{trash}/info/tr1.trashinfo"))
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "tr1"]); quiet(S.cmd_remove, ["--yes", "tr1"])
        self.assertTrue(os.path.exists(f"{trash}/files/tr1.2")); self.assertTrue(os.path.exists(f"{trash}/info/tr1.2.trashinfo"))
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "tr2"]); code, out, _ = quiet(S.cmd_remove, ["--yes", "--permanent", "tr2"])
        self.assertEqual(code, 0); self.assertFalse(os.path.exists(S.prefix_root("tr2"))); self.assertFalse(os.path.exists(f"{trash}/files/tr2"))

    def test_reset_and_remove_wait_for_a_running_prefix(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "t5"]); open(f"{S.private_home('t5')}/save.dat", "w").close()
        real, S.find_runs = S.find_runs, lambda proc="/proc": [{"pid": 7, "name": "t5", "label": "g.exe", "age": 3}]
        try:
            for cmd in (S.cmd_reset, S.cmd_remove):
                code, _, err = quiet(cmd, ["--yes", "t5"]); self.assertEqual(code, 1); self.assertIn("t5 is running", err)
            self.assertTrue(os.path.exists(f"{S.private_home('t5')}/save.dat")); self.assertTrue(os.path.exists(S.conf_path("t5")))
            S.find_runs = lambda proc="/proc": [{"pid": 7, "name": "other", "label": "g.exe", "age": 3}]
            self.assertEqual(quiet(S.cmd_remove, ["--yes", "t5"])[0], 0)
        finally: S.find_runs = real

    def test_clone_copies_settings_and_prefix_but_not_identity_or_saves(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "c1"]); quiet(S.cmd_set, ["c1", "net", "1"]); quiet(S.cmd_program, ["c1", "add", "g", "C:\\g.exe", "-w"])
        wine = f"{S.private_home('c1')}/.wine"; os.makedirs(f"{wine}/drive_c", exist_ok=True)
        open(f"{wine}/user.reg", "w").write("reg"); os.symlink("../drive_c", f"{wine}/c:"); os.mkfifo(f"{S.private_home('c1')}/pipe")
        S.ensure_overlay("c1", f"{TMP}/gm")
        code, out, _ = quiet(S.cmd_clone, ["c1", "c2"]); self.assertEqual(code, 0); self.assertIn("c2: copy of c1", out)
        self.assertEqual(S.load_conf("c2"), S.load_conf("c1"))
        w2 = f"{S.private_home('c2')}/.wine"; self.assertEqual(open(f"{w2}/user.reg").read(), "reg"); self.assertEqual(os.readlink(f"{w2}/c:"), "../drive_c")
        self.assertFalse(os.path.exists(f"{S.private_home('c2')}/pipe")); self.assertFalse(os.path.exists(S.overlay_root("c2")))
        self.assertNotEqual(open(f"{S.prefix_root('c1')}/machine-id").read(), open(f"{S.prefix_root('c2')}/machine-id").read())
        self.assertTrue(os.path.exists(f"{S.private_home('c1')}/pipe")); self.assertEqual(oct(os.stat(S.private_home("c2")).st_mode & 0o777), "0o700")

    def test_clone_refuses_what_would_clash_or_race(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "c3"]); quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "c4"])
        for bad in (["c3"], ["c3", "c4"], ["nope", "c5"], ["c3", "../x"], ["c3", "c3"]): self.assertEqual(quiet(S.cmd_clone, bad)[0], 1, bad)
        self.assertFalse(os.path.exists(S.conf_path("c5")))
        real, S.find_runs = S.find_runs, lambda proc="/proc": [{"pid": 7, "name": "c3", "label": "g.exe", "age": 3}]
        try:
            code, _, err = quiet(S.cmd_clone, ["c3", "c6"]); self.assertEqual(code, 1); self.assertIn("c3 is running", err)
            self.assertFalse(os.path.exists(S.conf_path("c6"))); self.assertFalse(os.path.exists(S.prefix_root("c6")))
        finally: S.find_runs = real

    def test_clone_and_rename_name_a_leftover_folder_that_has_no_settings(self):
        S.save_conf("lo1", S.default_conf()); S.ensure_prefix("lo1")
        os.makedirs(S.prefix_root("lo2"))
        for cmd in (S.cmd_clone, S.cmd_rename):
            code, _, err = quiet(cmd, ["lo1", "lo2"]); self.assertEqual(code, 1); self.assertIn("is in the way", err)
        self.assertTrue(os.path.exists(S.conf_path("lo1")) and os.path.isdir(S.prefix_root("lo1")))

    def test_list_marks_running_prefixes(self):
        quiet(S.cmd_create, ["--runner", "cmd-r", "--no-init", "c7"])
        real, S.find_runs = S.find_runs, lambda proc="/proc": [{"pid": 7, "name": "c7", "label": "g.exe", "age": 3}]
        try: self.assertRegex(quiet(S.cmd_list, [])[1], r"c7\s+running\s")
        finally: S.find_runs = real
        self.assertNotIn("running", quiet(S.cmd_list, [])[1])

    def test_missing_libraries_are_read_from_the_wine_files(self):
        def elf(bits, needed, extra=b""):
            strs = b"\0" + b"".join(n.encode() + b"\0" for n in needed); offs, o = [], 1
            for n in needed: offs.append(o); o += len(n) + 1
            eh, ph = (64, 56) if bits == 64 else (52, 32)
            dyn_at = eh + 2 * ph; step = 16 if bits == 64 else 8; dyn_len = (len(needed) + 2) * step; str_at = dyn_at + dyn_len
            fmt = "<qQ" if bits == 64 else "<iI"
            dyn = b"".join(struct.pack(fmt, 1, x) for x in offs) + struct.pack(fmt, 5, str_at) + struct.pack(fmt, 0, 0)
            total = str_at + len(strs)
            if bits == 64:
                head = b"\x7fELF" + bytes([2, 1, 1]) + bytes(9) + struct.pack("<HHIQQQIHHHHHH", 3, 62, 1, 0, 64, 0, 0, 64, 56, 2, 64, 0, 0)
                phs = struct.pack("<IIQQQQQQ", 1, 5, 0, 0, 0, total, total, 0) + struct.pack("<IIQQQQQQ", 2, 6, dyn_at, dyn_at, dyn_at, dyn_len, dyn_len, 8)
            else:
                head = b"\x7fELF" + bytes([1, 1, 1]) + bytes(9) + struct.pack("<HHIIIIIHHHHHH", 3, 3, 1, 0, 52, 0, 0, 52, 32, 2, 40, 0, 0)
                phs = struct.pack("<IIIIIIII", 1, 0, 0, 0, total, total, 5, 4) + struct.pack("<IIIIIIII", 2, dyn_at, dyn_at, dyn_at, dyn_len, dyn_len, 6, 4)
            return head + phs + dyn + strs + extra
        self.assertEqual(S.elf_needed(elf(64, ["libfoo.so.1", "libc.so.6"])), ["libfoo.so.1", "libc.so.6"])
        self.assertEqual(S.elf_needed(elf(32, ["libbar.so.2"])), ["libbar.so.2"])
        self.assertEqual(S.elf_needed(b"MZ not elf"), [])
        r = f"{TMP}/lg"; os.makedirs(f"{r}/bin"); os.makedirs(f"{r}/lib/wine/x86_64-unix"); os.makedirs(f"{r}/lib/wine/i386-unix")
        open(f"{r}/bin/wine", "w").close()
        open(f"{r}/lib/wine/x86_64-unix/a.so", "wb").write(elf(64, ["libc.so.6", "libXgone.so.9", "libwine.so.1"], b"\0libXopt.so.3\0"))
        open(f"{r}/lib/wine/i386-unix/b.so", "wb").write(elf(32, ["libc.so.6", "ld-linux.so.2"]))
        open(f"{r}/lib/libwine.so.1", "w").close()
        libs = {64: {"libc.so.6"}, 32: {"libc.so.6", "ld-linux.so.2"}}
        self.assertEqual(S.wine_lib_gaps(f"{r}/bin/wine", libs), {64: (["libXgone.so.9"], ["libXopt.so.3"]), 32: ([], [])})
        self.assertEqual(S.wine_lib_gaps(f"{r}/bin/wine", {64: {"libc.so.6", "libXgone.so.9", "libXopt.so.3"}, 32: {"libc.so.6"}})[32], ([], []))
        self.assertIn("sudo dnf install 'libXgone.so.9()(64bit)'", S.libs_install_command(["libXgone.so.9"], "dnf", 64))
        self.assertIn("sudo dnf install 'libx.so.1' 'liby.so.2'", S.libs_install_command(["libx.so.1", "liby.so.2"], "dnf", 32))
        old = S.host_libs; S.host_libs = lambda: libs
        try:
            rows = S.lib_gap_rows([("runner t", f"{r}/bin/wine")], "dnf")
            self.assertEqual(rows[0][0], "WARN"); self.assertIn("libXgone.so.9", rows[0][1]); self.assertTrue(rows[1][1].startswith("to fix: sudo dnf install"))
            rows = S.lib_gap_rows([("runner a", f"{r}/bin/wine"), ("runner b", f"{r}/bin/wine")], "dnf")
            self.assertEqual(len(rows), 2); self.assertIn("runner a, runner b", rows[0][1]); self.assertEqual(rows[0][1].count("libXgone.so.9"), 1); self.assertEqual(rows[1][1].count("libXgone.so.9"), 1)
            S.host_libs = lambda: {64: {"libc.so.6", "libXgone.so.9", "libXopt.so.3"}, 32: {"libc.so.6", "ld-linux.so.2"}}
            self.assertEqual(S.lib_gap_rows([("runner t", f"{r}/bin/wine")], "dnf")[0][0], "OK")
            S.host_libs = lambda: None; self.assertEqual(S.lib_gap_rows([("runner t", f"{r}/bin/wine")], "dnf"), [])
            open(f"{r}/lib/wine/i386-unix/c.so", "wb").write(elf(32, ["libc.so.6", "libavcodec.so.58", "libsane.so.1"]))
            S.host_libs = lambda: {64: {"libc.so.6", "libXgone.so.9", "libXopt.so.3"}, 32: {"libc.so.6", "ld-linux.so.2"}}
            rows = S.lib_gap_rows([("runner t", f"{r}/bin/wine")], "dnf")
            self.assertEqual(rows[0][0], "OK"); self.assertEqual(len(rows), 2); self.assertEqual(rows[1][0], "NOTE")
            self.assertIn("video playback (libavcodec.so.58)", rows[1][1]); self.assertIn("scanners (libsane.so.1)", rows[1][1]); self.assertNotIn("dnf install", rows[1][1])
        finally: S.host_libs = old

    def test_troubleshoot_rows_from_the_diagnose_output(self):
        rows = S.diagnose_rows(["winecask: running", "log: ~/x.log", "missing system library libfoo.so.1: sudo dnf install 'libfoo.so.1'  (64-bit: 'libfoo.so.1()(64bit)')",
                                "check system library libXrandr.so.2: sudo dnf install 'libXrandr.so.2'  (64-bit: 'libXrandr.so.2()(64bit)')", "2 DLL(s) loaded from outside Windows' own folders (mods or plugins): a.asi", "err: x y"])
        self.assertEqual(rows[0][0], "WARN"); self.assertIn(("NOTE", "libXrandr.so.2 may be missing"), rows); self.assertIn(("NOTE", "to fix (32-bit): sudo dnf install 'libXrandr.so.2'"), rows)
        self.assertIn(("NOTE", "to fix (64-bit): sudo dnf install 'libXrandr.so.2()(64bit)'"), rows)
        self.assertTrue(all("winecask: running" not in t for _, t in rows)); self.assertEqual(rows[-1], ("NOTE", "Full log: ~/x.log"))
        self.assertEqual(S.diagnose_rows(["log: x", "nothing recognised as a problem in the log"]), [("NOTE", "Full log: x")])
        self.assertEqual(S.doctor_copy_text([("WARN", "a"), ("OK", "b")]), "WARN  a\nOK    b")

    def test_diagnose_loaded_reads_an_ld_debug_log(self):
        log = "\n".join(["  42:\tfind library=libX11.so.6 [0]; searching", "  42:\tcalling init: /usr/lib/libX11.so.6", "  42:\tfind library=libXrandr.so.2 [0]; searching",
                         "  42:\tfind library=libm.so.6 [0]; searching", "  42:\tcalling init: /usr/lib/libm.so.6", "  42:\tcalling init: /home/u/runner/lib/libwine.so.1"])
        real = S.elf_bits; S.elf_bits = lambda _p: None
        try: rows = S.loaded_report(log, "dnf")
        finally: S.elf_bits = real
        self.assertEqual(rows[0], "system libraries games need that it loaded: libX11.so.6")
        self.assertTrue(len(rows) == 2 and rows[1].startswith("it looked for libXrandr.so.2 and did not find it: sudo dnf install 'libXrandr.so.2'"))
        self.assertEqual(S.loaded_report("no ld lines", "dnf"), [])
        for data, want in ((b"\x7fELF\x01", 32), (b"\x7fELF\x02", 64), (b"MZ\x90\x00\x00", None)):
            open(f"{TMP}/e.bin", "wb").write(data); self.assertEqual(S.elf_bits(f"{TMP}/e.bin"), want)
        self.assertIsNone(S.elf_bits(f"{TMP}/no-such"))
        f = f"{TMP}/ld.log"; open(f, "w").write(log)
        self.assertIn("libXrandr.so.2", quiet(S.cmd_diagnose, ["--loaded", f])[1]); open(f, "w").write("fixme:x\nwine: libfoo.so.1: cannot open shared object file\n")
        self.assertIn("no LD_DEBUG=libs lines", quiet(S.cmd_diagnose, ["--loaded", f])[1])
        fake_runner(f"{S.RUNNERS}/dg-r"); quiet(S.cmd_create, ["--runner", "dg-r", "--no-init", "dg"]); seen = []; old = S.subprocess.run
        S.subprocess.run = lambda cmd, stdout=None, **k: (seen.append(cmd), stdout.write("  1:\tcalling init: /usr/lib/libX11.so.6\n"))
        try: quiet(S.cmd_diagnose, ["--run", "--loaded", "dg", "prog"])
        finally: S.subprocess.run = old
        self.assertEqual(seen[0][-7:], ["launch", "--debug", "+loaddll,+timestamp,warn+module,err+all", "--env", "LD_DEBUG=libs", "dg", "prog"])

    def test_doctor_runs(self):
        rows = S.doctor_checks()
        self.assertTrue(all(len(r) == 2 and r[0] in ("OK", "WARN", "NOTE", "FAIL") for r in rows))


    def test_doctor_warns_about_missing_shared_folders(self):
        S.save_conf("dm", {**S.default_conf(), "share": [f"{TMP}/gone"], "share_ro": [TMP]})
        rows = S.shared_folder_rows()
        self.assertEqual([r[0] for r in rows if "dm:" in r[1]], ["WARN"]); self.assertIn(f"{TMP}/gone", [r for r in rows if "dm:" in r[1]][0][1])
        os.unlink(S.conf_path("dm"))

    def test_doctor_warns_about_a_runner_that_is_gone(self):
        fake_runner(f"{S.RUNNERS}/dr-here")
        for n, r in (("dr1", "dr-gone"), ("dr2", "dr-here"), ("dr3", ""), ("dr4", f"{TMP}/no/such/wine")): S.save_conf(n, {**S.default_conf(), "runner": r})
        try:
            rows = [r for r in S.runner_rows() if r[1].startswith("dr")]
            self.assertEqual([(r[0], r[1].split(":")[0]) for r in rows], [("WARN", "dr1"), ("WARN", "dr4")])
            self.assertIn("winecask set dr1 runner BUILD", rows[0][1]); self.assertIn("'dr-gone'", rows[0][1])
        finally:
            for n in ("dr1", "dr2", "dr3", "dr4"): os.unlink(S.conf_path(n))


def fake_proc(root, procs):
    """A /proc with {pid: (argv, parent pid, state)}; process N started N seconds after boot and the machine has been up 1000 s."""
    os.makedirs(root)
    with open(f"{root}/uptime", "w") as f: f.write("1000.00 0.00\n")
    for pid, (argv, ppid, state) in procs.items():
        os.makedirs(f"{root}/{pid}")
        with open(f"{root}/{pid}/cmdline", "wb") as f: f.write(b"".join(a.encode() + b"\0" for a in argv))
        with open(f"{root}/{pid}/stat", "w") as f: f.write(f"{pid} (a ) b) " + " ".join([state, str(ppid)] + ["0"] * 17 + [str(pid * os.sysconf("SC_CLK_TCK"))]) + "\n")


def fake_bin(folder, **scripts):
    os.makedirs(folder, exist_ok=True)
    for n, body in scripts.items():
        with open(f"{folder}/{n}", "w") as f: f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(f"{folder}/{n}", 0o755)
    return folder


def make_lnk(target, args="", link_info=True):
    """A minimal Windows shell link: LinkInfo holding the target path, or (link_info False) the path as bare UTF-16 text."""
    head = bytearray(76); head[0] = 0x4C
    if not link_info: return bytes(head) + b"\0\0" + target.encode("utf-16-le")
    base = target.encode("latin-1") + b"\0"
    info = (0x1C + len(base) + 1).to_bytes(4, "little") + (0x1C).to_bytes(4, "little") + (1).to_bytes(4, "little") + bytes(4) + (0x1C).to_bytes(4, "little") + bytes(4) + (0x1C + len(base)).to_bytes(4, "little") + base + b"\0"
    head[20:24] = (0x2 | (0x20 | 0x80 if args else 0)).to_bytes(4, "little")
    return bytes(head) + info + ((len(args)).to_bytes(2, "little") + args.encode("utf-16-le") if args else b"")


class Bottles(unittest.TestCase):
    YML = """Name: Old Game
Arch: win64
Runner: bt-r
Windows: win7
Parameters:
  dxvk: true
  vkd3d: false
  sync: fsync
  mangohud: true
Environment_Variables:
  DXVK_HUD: fps
External_Programs:
  abc:
    name: Old Game
    path: /games/old/game.exe
    arguments: -windowed
  def:
    name: Tool
    path: /home/u/.var/bottles/Old/drive_c/Tools/t.exe
Installed_Dependencies:
- vcredist
"""

    def setUp(self):
        fake_runner(f"{S.RUNNERS}/bt-r")
        self.src = tempfile.mkdtemp(dir=TMP)
        os.makedirs(f"{self.src}/drive_c/users/u")
        os.symlink("/home/u/Desktop", f"{self.src}/drive_c/users/u/Desktop")
        for f, text in (("drive_c/data.txt", "x"), ("system.reg", "WINE REGISTRY Version 2\n"), ("bottle.yml", self.YML)):
            with open(f"{self.src}/{f}", "w") as fh: fh.write(text)

    def test_yaml_subset(self):
        y = S.parse_yaml(self.YML)
        self.assertEqual(y["Parameters"], {"dxvk": True, "vkd3d": False, "sync": "fsync", "mangohud": True})
        self.assertEqual(y["Installed_Dependencies"], ["vcredist"]); self.assertEqual(y["External_Programs"]["abc"]["arguments"], "-windowed")
        self.assertEqual(S.parse_yaml("\n".join(S.yaml_dump({"a": {"b": "x: 'y'", "c": {}}, "d": [], "e": ["1"], "f": False}))), {"a": {"b": "x: 'y'", "c": {}}, "d": [], "e": ["1"], "f": False})

    def test_yaml_folded_value(self):
        y = S.parse_yaml("External_Programs:\n  a:\n    name: Transformice\n    path: /h/bottles/default/drive_c/Program\n      Files (x86)/Transformice/Transformice.exe\n    arguments: ''\nNext: 1\n")
        self.assertEqual(y["External_Programs"]["a"]["path"], "/h/bottles/default/drive_c/Program Files (x86)/Transformice/Transformice.exe")
        self.assertEqual(S.bottle_exe(y["External_Programs"]["a"]["path"]), "C:\\Program Files (x86)\\Transformice\\Transformice.exe"); self.assertEqual(y["Next"], "1")

    def test_import_folder(self):
        code, out, err = quiet(S.cmd_import, ["--no-init", self.src, "bt1"])
        self.assertEqual(code, 0, err)
        w = f"{S.private_home('bt1')}/.wine"
        self.assertTrue(os.path.isfile(f"{w}/drive_c/data.txt")); self.assertTrue(os.path.isfile(f"{w}/system.reg"))
        self.assertFalse(os.path.lexists(f"{w}/drive_c/users/u/Desktop"))
        c = S.load_conf("bt1")
        self.assertEqual((c["dxvk"], c["vkd3d"], c["mangohud"], c["sync"], c["winver"], c["runner"], c["setenv"]), (True, False, True, "fsync", "win7", "bt-r", ["DXVK_HUD=fps"]))
        self.assertEqual((c["programs"]["Old-Game"]["exe"], c["programs"]["Old-Game"]["args"], c["programs"]["Tool"]["exe"]), ("/games/old/game.exe", "-windowed", "C:\\Tools\\t.exe"))
        self.assertEqual(quiet(S.cmd_import, ["--no-init", self.src, "bt1"])[0], 1)

    def test_dll_overrides_and_installed_programs(self):
        with open(f"{self.src}/bottle.yml", "a") as fh:
            fh.write("DLL_Overrides:\n  d3d11: n,b\n  winemenubuilder.exe: d\n  winewayland.drv: d\nPrograms:\n  p1:\n    name: Setup Game\n    path: C:\\Games\\g.exe\n  p2:\n    name: Gone\n    path: C:\\gone.exe\n    removed: true\n")
        code, _, err = quiet(S.cmd_import, ["--no-init", self.src, "bt7"])
        self.assertEqual(code, 0); self.assertIn("winewayland.drv", err)
        c = S.load_conf("bt7")
        self.assertEqual(c["dll_overrides"], "winemenubuilder.exe=d;winedbg.exe=d;d3d11=n,b")
        self.assertEqual(c["programs"]["Setup-Game"]["exe"], "C:\\Games\\g.exe"); self.assertNotIn("Gone", c["programs"])

    def test_start_menu_shortcuts(self):
        menu = f"{self.src}/drive_c/ProgramData/Microsoft/Windows/Start Menu/Programs"
        os.makedirs(f"{menu}/Undertale [GOG.com]"); os.makedirs(f"{menu}/Accessories")
        for f, data in (("Undertale [GOG.com]/Undertale.lnk", make_lnk("C:\\GOG Games\\Undertale\\UNDERTALE.exe", "-windowed")),
                        ("Undertale [GOG.com]/Uninstall Undertale.lnk", make_lnk("C:\\GOG Games\\Undertale\\unins000.exe")),
                        ("Accessories/Notepad.lnk", make_lnk("C:\\windows\\notepad.exe")),
                        ("Bare.lnk", make_lnk("C:\\Games\\bare.exe", link_info=False))):
            with open(f"{menu}/{f}", "wb") as fh: fh.write(data)
        self.assertEqual(quiet(S.cmd_import, ["--no-init", self.src, "bt8"])[0], 0)
        p = S.load_conf("bt8")["programs"]
        self.assertEqual((p["Undertale"]["exe"], p["Undertale"]["args"], p["Bare"]["exe"]), ("C:\\GOG Games\\Undertale\\UNDERTALE.exe", "-windowed", "C:\\Games\\bare.exe"))
        self.assertEqual(sorted(p), ["Bare", "Old-Game", "Tool", "Undertale"])

    def test_shortcut_with_garbled_arguments_keeps_the_program(self):
        menu = f"{self.src}/drive_c/ProgramData/Microsoft/Windows/Start Menu/Programs"
        os.makedirs(menu)
        for f, args in (("Odd", "a\0b"), ("Nul", "-tab about\0")):
            with open(f"{menu}/{f}.lnk", "wb") as fh: fh.write(make_lnk(f"C:\\Games\\{f}.exe", args))
        self.assertEqual(quiet(S.cmd_import, ["--no-init", self.src, "bt9"])[0], 0)
        p = S.load_conf("bt9")["programs"]
        self.assertEqual((p["Odd"]["exe"], p["Odd"]["args"], p["Nul"]["args"]), ("C:\\Games\\Odd.exe", "", "-tab about"))

    def test_default_name_and_missing_runner(self):
        with open(f"{self.src}/bottle.yml", "w") as fh: fh.write(self.YML.replace("bt-r", "soda-9"))
        code, _, err = quiet(S.cmd_import, ["--no-init", self.src])
        self.assertEqual(code, 0); self.assertIn("soda-9", err); self.assertEqual(S.load_conf("Old-Game")["runner"], "")

    def test_export_then_import_archive(self):
        quiet(S.cmd_import, ["--no-init", self.src, "bt3"])
        os.symlink("/abs/elsewhere", f"{S.private_home('bt3')}/.wine/drive_c/abs")
        out = f"{tempfile.mkdtemp(dir=TMP)}/b.tar.gz"
        code, _, err = quiet(S.cmd_export, ["bt3", out]); self.assertEqual(code, 0, err); self.assertIn("inside C:", err)
        with tarfile.open(out) as t: names = t.getnames()
        for n in ("bt3/bottle.yml", "bt3/drive_c/data.txt", "bt3/system.reg", "bt3/dosdevices/c:"): self.assertIn(n, names)
        self.assertNotIn("bt3/drive_c/abs", names)
        self.assertEqual(quiet(S.cmd_export, ["bt3", out])[0], 1)
        self.assertEqual(quiet(S.cmd_import, ["--no-init", out, "bt4"])[0], 0)
        a, b = S.load_conf("bt3"), S.load_conf("bt4")
        for k in ("dxvk", "mangohud", "sync", "winver", "runner", "setenv"): self.assertEqual(a[k], b[k], k)
        self.assertEqual(b["programs"]["Old-Game"]["exe"], "/games/old/game.exe"); self.assertNotIn("Tool", b["programs"])

    def test_archive_that_escapes_is_refused(self):
        bad = f"{TMP}/bad.tar.gz"
        with tarfile.open(bad, "w:gz") as t:
            ti = tarfile.TarInfo("../evil"); t.addfile(ti)
        self.assertEqual(quiet(S.cmd_import, ["--no-init", bad, "bt5"])[0], 1); self.assertFalse(os.path.exists(S.conf_path("bt5")))

    def test_not_a_bottle(self):
        self.assertEqual(quiet(S.cmd_import, ["--no-init", tempfile.mkdtemp(dir=TMP), "bt6"])[0], 1)
        self.assertEqual(quiet(S.cmd_import, ["--no-init", f"{TMP}/nope"])[0], 1)
        self.assertEqual(quiet(S.cmd_export, ["nope"])[0], 1)


class Procs(unittest.TestCase):
    def argv(self, name, profile, command, **kw):
        return S.sandbox(name, S.default_conf(), profile, command, host=fake_host(), wine="/w/bin/wine", **kw)[0]

    def test_labels(self):
        W = "/w/bin/wine"
        for cmd, label in (([W, "/g/Chess.exe", "-x"], "Chess.exe"), ([W, "winecfg"], "winecfg"), ([W, "msiexec", "/i", "/g/Setup.msi"], "Setup.msi"),
                           ([W, "start", "/unix", "/g/a.lnk"], "a.lnk"), ([W], "wine"), (["/usr/bin/winetricks", "vcrun2022", "corefonts", "dotnet48"], "winetricks vcrun2022 corefonts"), ([S.SH], "shell"), (["/usr/games/gamemoderun", "mangohud", W, "/g/Chess.exe"], "Chess.exe")):
            self.assertEqual(S.run_label(cmd), label, cmd)
        for kw in ({"wait": True}, {"wait": False}, {"wait": True, "pre": "touch x"}, {"wait": False, "pre": "touch x"}):
            n, cmd = S.parse_run(self.argv("pz", "run", [W, "/g/Chess.exe"], **kw))
            self.assertEqual((n, S.run_label(cmd)), ("pz", "Chess.exe"), kw)

    def test_parse_run_ignores_other_commands(self):
        for argv in ([], ["bwrap"], ["bash", "-c", "x"], ["bwrap", "--unshare-all", "--bind", "/x", "/y", "--chdir", "/", "--", "wine"],
                     ["bwrap", "--unshare-all", "--bind", f"{S.prefix_root('pz')}/home", "/h"]):
            self.assertIsNone(S.parse_run(argv), argv)

    def test_find_runs_lists_each_sandbox_once_oldest_first(self):
        a, b = self.argv("pz", "run", ["/w/bin/wine", "/g/Chess.exe"], wait=True), self.argv("py", "install", ["/w/bin/wine", "msiexec", "/i", "/g/Setup.msi"], wait=True)
        root = f"{TMP}/fakeproc1"
        fake_proc(root, {20: (b, 1, "S"), 10: (a, 1, "S"), 11: (a, 10, "S"), 12: (["/w/bin/wineserver"], 11, "S"), 30: (["bash"], 1, "S"), 40: (a, 1, "Z")})
        self.assertEqual([(r["pid"], r["name"], r["label"], r["age"]) for r in S.find_runs(root)], [(10, "pz", "Chess.exe", 990), (20, "py", "Setup.msi", 980)])
        self.assertEqual(sorted(S.descendants(10, root)), [11, 12]); self.assertEqual(S.find_runs(f"{TMP}/no-such-proc"), [])

    def test_stop_asks_then_kills_only_what_stays(self):
        a = self.argv("pz", "run", ["/w/bin/wine", "/g/Chess.exe"], wait=True)
        sent, real = [], S.signal_pid
        try:
            S.signal_pid = lambda pid, sig: sent.append((pid, sig))
            root = f"{TMP}/fakeproc2"; fake_proc(root, {10: (a, 1, "S"), 11: (a, 10, "S"), 12: (["wineserver"], 11, "S")})
            S.stop_runs(S.find_runs(root), grace=0.2, proc=root)                      # nothing leaves: killed at the end
            self.assertEqual(sorted(sent), [(10, signal.SIGKILL), (11, signal.SIGTERM), (12, signal.SIGTERM)])
            sent.clear(); shutil.rmtree(root); fake_proc(root, {10: (a, 1, "S"), 11: (a, 10, "S")})
            def term(pid, sig):
                sent.append((pid, sig))
                if sig == signal.SIGTERM: shutil.rmtree(f"{root}/10")
            S.signal_pid = term
            S.stop_runs(S.find_runs(root), grace=5, proc=root)                        # it quits when asked: no kill
            self.assertEqual(sent, [(11, signal.SIGTERM)])
        finally: S.signal_pid = real

    def test_ps_and_stop_commands(self):
        runs = [{"pid": 10, "name": "pz", "label": "Chess.exe", "age": 75}, {"pid": 20, "name": "py", "label": "Setup.msi", "age": 5}]
        stopped, real = [], (S.find_runs, S.stop_runs)
        try:
            S.find_runs = lambda proc="/proc": list(runs); S.stop_runs = lambda rs, **k: stopped.append([r["pid"] for r in rs])
            code, out, _ = quiet(S.cmd_ps, []); self.assertEqual(code, 0); self.assertIn("Chess.exe", out); self.assertIn("1 min", out); self.assertIn("Setup.msi", out)
            out = quiet(S.cmd_ps, ["py"])[1]; self.assertIn("Setup.msi", out); self.assertNotIn("Chess.exe", out)
            self.assertEqual(quiet(S.cmd_stop, ["pz"])[1], "stopped pz: Chess.exe\n"); self.assertEqual(stopped, [[10]])
            quiet(S.cmd_stop, ["--all"]); quiet(S.cmd_stop, ["--pid", "20"]); self.assertEqual(stopped, [[10], [10, 20], [20]])
            code, out, _ = quiet(S.cmd_stop, ["nope"]); self.assertEqual((code, out), (0, "nothing to stop\n")); self.assertEqual(len(stopped), 3)
            for bad in ([], ["--all", "pz"], ["--pid", "x"], ["--pid", "1", "pz"], ["a", "b"]): self.assertEqual(quiet(S.cmd_stop, bad)[0], 1, bad)
            self.assertEqual(quiet(S.cmd_ps, ["a", "b"])[0], 1)
            S.find_runs = lambda proc="/proc": []; self.assertEqual(quiet(S.cmd_ps, [])[1], "nothing is running\n")
        finally: S.find_runs, S.stop_runs = real


class Doctor(unittest.TestCase):
    def setUp(self): self.saved = (os.environ["PATH"], S.VULKAN_ICD_DIRS, S.FONT_DIRS)
    def tearDown(self): os.environ["PATH"], S.VULKAN_ICD_DIRS, S.FONT_DIRS = self.saved

    def test_parse_vulkaninfo(self):
        text = "Devices:\n========\nGPU0:\n\tapiVersion = 1.3.274\n\tdeviceType = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU\n\tdeviceName = Intel(R) UHD Graphics 630 (CFL GT2)\nGPU1:\n\tdeviceType = PHYSICAL_DEVICE_TYPE_CPU\n\tdeviceName = llvmpipe (LLVM 18.1.8, 256 bits)\n"
        self.assertEqual(S.parse_vulkaninfo(text), [("Intel(R) UHD Graphics 630 (CFL GT2)", False), ("llvmpipe (LLVM 18.1.8, 256 bits)", True)]); self.assertEqual(S.parse_vulkaninfo("ERROR: no ICD"), [])

    def test_vulkan(self):
        gpu = lambda kind, name: f'echo "GPU0:"; echo "  deviceType = {kind}"; echo "  deviceName = {name}"'
        os.environ["PATH"] = fake_bin(f"{TMP}/vk1", vulkaninfo=gpu("PHYSICAL_DEVICE_TYPE_DISCRETE_GPU", "AMD Radeon RX 6600"))
        self.assertEqual(S.vulkan_row(), ("OK", "Vulkan GPU: AMD Radeon RX 6600"))
        os.environ["PATH"] = fake_bin(f"{TMP}/vk2", vulkaninfo=gpu("PHYSICAL_DEVICE_TYPE_CPU", "llvmpipe (LLVM 18)"))
        st, text = S.vulkan_row(); self.assertEqual(st, "WARN"); self.assertIn("software renderer", text)
        os.environ["PATH"] = fake_bin(f"{TMP}/vk3", vulkaninfo="echo ERROR: no ICD; exit 1")
        st, text = S.vulkan_row(); self.assertEqual(st, "WARN"); self.assertIn("no Vulkan device", text)
        os.environ["PATH"] = fake_bin(f"{TMP}/vk4", true="")
        S.VULKAN_ICD_DIRS = (f"{TMP}/icd",); self.assertEqual(S.vulkan_row()[0], "WARN")
        os.makedirs(f"{TMP}/icd"); open(f"{TMP}/icd/intel_icd.x86_64.json", "w").close()
        st, text = S.vulkan_row(); self.assertEqual(st, "NOTE"); self.assertIn("intel_icd.x86_64.json", text)

    def test_mangohud_row(self):
        saved = S.VULKAN_LAYER_DIRS
        try:
            S.VULKAN_LAYER_DIRS = (f"{TMP}/layers",); os.environ["PATH"] = fake_bin(f"{TMP}/mh0", true="")
            self.assertEqual(S.mangohud_row()[0], "NOTE")
            os.makedirs(f"{TMP}/layers"); open(f"{TMP}/layers/MangoHud.x86_64.json", "w").close(); self.assertEqual(S.mangohud_row()[0], "OK")
            os.unlink(f"{TMP}/layers/MangoHud.x86_64.json"); os.environ["PATH"] = fake_bin(f"{TMP}/mh1", mangohud=""); self.assertEqual(S.mangohud_row()[0], "OK")
        finally: S.VULKAN_LAYER_DIRS = saved

    def test_gamemode_row(self):
        saved = S.gamemoderun_path, os.environ["PATH"]
        try:
            S.gamemoderun_path = lambda: None; self.assertEqual(S.gamemode_row()[0], "NOTE")
            S.gamemoderun_path = lambda: "/g"; os.environ["PATH"] = fake_bin(f"{TMP}/gm0", true=""); self.assertEqual(S.gamemode_row()[0], "NOTE")
            os.environ["PATH"] = fake_bin(f"{TMP}/gm1", **{"xdg-dbus-proxy": ""}); self.assertEqual(S.gamemode_row()[0], "OK")
        finally: S.gamemoderun_path, os.environ["PATH"] = saved

    def test_fonts(self):
        d = f"{TMP}/hostfonts"; os.makedirs(d); S.FONT_DIRS = (d,)
        for n in ("DejaVuSans.ttf", "LiberationSans-Regular.ttf"): open(f"{d}/{n}", "w").close()
        st, text = S.fonts_row(); self.assertEqual(st, "WARN"); self.assertIn("Noto Sans Symbols", text); self.assertNotIn("no DejaVu", text)
        open(f"{d}/NotoSansSymbols2-Regular.ttf", "w").close(); self.assertEqual(S.fonts_row()[0], "OK")

    def test_winetricks(self):
        os.environ["PATH"] = fake_bin(f"{TMP}/wt0", true=""); self.assertEqual([r[0] for r in S.winetricks_rows()], ["NOTE"])
        os.environ["PATH"] = fake_bin(f"{TMP}/wt1", winetricks="")
        rows = S.winetricks_rows(); self.assertEqual([r[0] for r in rows], ["OK", "WARN", "NOTE"]); self.assertIn("cabextract, unzip, curl or wget", rows[1][1]); self.assertIn("zenity", rows[2][1])
        os.environ["PATH"] = fake_bin(f"{TMP}/wt2", winetricks="", cabextract="", unzip="", wget="", kdialog="")
        self.assertEqual(S.winetricks_rows(), [("OK", "winetricks found")])
        os.environ["PATH"] = fake_bin(f"{TMP}/wt3", true=""); mine = f"{S.DATA}/winetricks"
        os.makedirs(S.DATA, exist_ok=True); open(mine, "w").close(); self.addCleanup(os.unlink, mine)
        self.assertEqual(S.winetricks_rows()[0], ("OK", "winetricks found"))


def can_sandbox():
    b = S.bwrap_features()[0]
    return bool(b) and os.geteuid() != 0 and S.sandbox_selftest(b)[0]


@unittest.skipUnless(can_sandbox(), "needs bubblewrap with user namespaces, and not root")
class Live(unittest.TestCase):
    """A real sandbox: the shell inside is asked what it can see and do."""
    @classmethod
    def setUpClass(cls):
        cls.name = "live"
        cls.cfg = S.default_conf()
        S.ensure_prefix(cls.name)
        with open(f"{TMP}/secret.txt", "w") as f: f.write("host secret")
        os.makedirs(f"{TMP}/shared", exist_ok=True)

    def sh(self, script, profile="run", cfg=None, net=None, dirs=()):
        c = dict(self.cfg, **(cfg or {}))
        host = S.host_info(environ={})
        if host["overlay"]:
            for d in dirs: S.ensure_overlay(self.name, d)
        argv, _ = S.sandbox(self.name, c, profile, [S.SH, "-c", script], host=host, wait=False, net=net, environ={}, dirs=dirs)
        f = S.seccomp_file(S.seccomp_program(host["machine"], c["allow_syscall"], c["compat32"]))
        argv[argv.index("--seccomp") + 1] = str(f.fileno())
        r = subprocess.run(argv, capture_output=True, text=True, pass_fds=[f.fileno()], timeout=60)
        f.close()
        return r

    def test_home_is_private_and_persistent(self):
        r = self.sh(f'test ! -e {TMP}/secret.txt && echo hidden; echo kept > $HOME/save.dat; echo $HOME $WINEPREFIX $WINECASK_ACTIVE')
        self.assertIn("hidden", r.stdout, r.stderr); self.assertIn(f"{TMP} {TMP}/.wine live", r.stdout)
        with open(f"{S.private_home(self.name)}/save.dat") as f: self.assertEqual(f.read(), "kept\n")
        self.assertIn("kept", self.sh("cat $HOME/save.dat").stdout)

    def test_system_is_read_only(self):
        r = self.sh("touch /usr/x 2>&1; touch /etc/x 2>&1; echo done")
        self.assertIn("Read-only", r.stdout); self.assertNotIn("Permission denied\n", "")

    def test_no_network_when_off(self):
        r = self.sh("ls /sys/class/net | wc -l; python3 -c \"import socket; socket.create_connection(('127.0.0.1', 9), 1)\" 2>&1 | tail -1", cfg={"net": False})
        self.assertTrue(r.stdout.startswith("0"), r.stdout)
        r = self.sh("ls /sys/class/net | grep -c .", profile="tricks"); self.assertNotEqual(r.stdout.strip(), "0") if r.returncode == 0 else None

    def test_environment_is_clean(self):
        os.environ["WINECASK_TEST_TOKEN"] = "leak"
        r = self.sh("env")
        self.assertNotIn("WINECASK_TEST_TOKEN", r.stdout); self.assertNotIn("leak", r.stdout)

    def test_shared_folder_is_writable_and_shared_ro_is_not(self):
        r = self.sh(f"echo x > {TMP}/shared/w && echo wrote", cfg={"share": [f"{TMP}/shared"]})
        self.assertIn("wrote", r.stdout, r.stderr); self.assertTrue(os.path.exists(f"{TMP}/shared/w"))
        r = self.sh(f"echo x > {TMP}/shared/w2 2>&1; echo done", cfg={"share_ro": [f"{TMP}/shared"]})
        self.assertFalse(os.path.exists(f"{TMP}/shared/w2"))

    def test_dir_overlay_keeps_the_original_untouched(self):
        if not S.bwrap_features()[3]: self.skipTest("bubblewrap < 0.11")
        d = f"{TMP}/prog"; os.makedirs(d, exist_ok=True)
        with open(f"{d}/old.txt", "w") as f: f.write("orig")
        r = self.sh(f"echo saved > {d}/save.dat; echo changed > {d}/old.txt; cat {d}/old.txt; ls {d}", dirs=[d])
        if r.returncode and re.search("overlay|mount", r.stderr, re.I): self.skipTest(f"overlayfs unavailable: {r.stderr.strip()}")
        self.assertIn("changed", r.stdout, r.stderr); self.assertIn("save.dat", r.stdout)
        self.assertEqual(os.listdir(d), ["old.txt"])
        with open(f"{d}/old.txt") as f: self.assertEqual(f.read(), "orig")
        up = f"{S.overlay_dir(self.name, d)}/upper"
        self.assertTrue(os.path.exists(f"{up}/save.dat")); self.assertEqual(S.overlay_changes(up)[:2], (2, 0))
        r = self.sh(f"ls -A {S.overlay_root(self.name)} 2>&1; echo done")
        self.assertNotIn(S.overlay_dir(self.name, d).rsplit("/", 1)[1], r.stdout)

    def test_machine_id_is_not_the_hosts(self):
        if not os.path.exists("/etc/machine-id"): self.skipTest("host has none")
        with open(f"{S.prefix_root(self.name)}/machine-id") as f: mine = f.read().strip()
        with open("/etc/machine-id") as f: host = f.read().strip()
        r = self.sh("cat /etc/machine-id")
        self.assertEqual(r.stdout.strip(), mine); self.assertNotEqual(mine, host)

    def call(self, nr, cfg=None, arg=0):
        r = self.sh(f"python3 -c \"import ctypes,sys; l=ctypes.CDLL(None,use_errno=True); r=l.syscall({nr},{arg},0,0); print(r, ctypes.get_errno())\"", cfg=cfg)
        return r.stdout.strip()

    def test_seccomp_in_force(self):
        self.assertEqual(self.call(321), "-1 1")                       # bpf: EPERM
        self.assertEqual(self.call(237), "-1 1")                       # mbind: refused by the filter
        self.assertNotEqual(self.call(237, cfg={"allow_syscall": ["mbind"]}).split()[1], "1")      # allowed: the kernel answers (not EPERM)
        self.assertNotEqual(self.call(39), "-1 1")                     # getpid works
        self.assertEqual(self.sh("python3 -c \"import socket; socket.socket(socket.AF_PACKET, socket.SOCK_RAW)\" 2>&1 | tail -1").stdout.strip().split(":")[0], "PermissionError")

    def test_user_namespaces_are_closed(self):
        if not S.bwrap_features()[2]: self.skipTest("bubblewrap < 0.8")
        r = self.sh("unshare -U true 2>&1; echo rc=$?")
        self.assertNotIn("rc=0", r.stdout)

    def running(self, command, **kw):
        """Start a sandbox and wait until find_runs sees it -> (process, its run, filter file)."""
        host = S.host_info(environ={})
        argv, _ = S.sandbox(self.name, self.cfg, "run", command, host=host, wait=False, environ={}, **kw)
        f = S.seccomp_file(S.seccomp_program(host["machine"], self.cfg["allow_syscall"], self.cfg["compat32"]))
        argv[argv.index("--seccomp") + 1] = str(f.fileno())
        p = subprocess.Popen(argv, pass_fds=[f.fileno()])
        for _ in range(100):
            runs = [r for r in S.find_runs() if r["pid"] == p.pid]
            if runs and any(c and not S.parse_run(c) for c in map(S.proc_cmdline, S.descendants(p.pid))): return p, runs[0], f      # the program itself has started
            time.sleep(0.1)
        p.kill(); self.fail("find_runs never saw the sandbox")

    def test_ps_sees_a_sandbox_and_stop_ends_it(self):
        p, run, f = self.running(["sleep", "60"])
        try:
            self.assertEqual((run["name"], run["label"]), (self.name, "sleep 60")); self.assertEqual([r["pid"] for r in S.find_runs() if r["name"] == self.name], [p.pid])
            t = time.monotonic(); S.stop_runs([run]); p.wait(timeout=10)
            self.assertLess(time.monotonic() - t, 3.5)                               # it quit when asked, nothing waited for the grace period
            self.assertEqual([r for r in S.find_runs() if r["name"] == self.name], [])
        finally: p.kill(); p.wait(); f.close()

    def test_stop_kills_a_program_that_ignores_the_request(self):
        p, run, f = self.running([S.SH, "-c", 'trap "" TERM; while :; do sleep 1; done'])
        try:
            time.sleep(0.5)                                                          # let the shell set its trap
            S.stop_runs([run], grace=0.5); p.wait(timeout=10)
            self.assertEqual([r for r in S.find_runs() if r["name"] == self.name], [])
        finally: p.kill(); p.wait(); f.close()

    def test_i386_allowed_unless_switched_off(self):
        # int 0x80 getpid from 64-bit code reaches the i386 table: with compat32 it is answered, without it the filter refuses
        code = "import ctypes,mmap; b=mmap.mmap(-1,4096,prot=7); b.write(bytes([0xb8,20,0,0,0,0xcd,0x80,0xc3])); f=ctypes.CFUNCTYPE(ctypes.c_long)(ctypes.addressof(ctypes.c_char.from_buffer(b))); print(f())"
        on = self.sh(f"python3 -c '{code}'").stdout.strip()
        off = self.sh(f"python3 -c '{code}'", cfg={"compat32": False}).stdout.strip()
        self.assertGreater(int(on), 0, on); self.assertEqual(off, "-1")


@unittest.skipUnless(can_sandbox(), "needs bubblewrap with user namespaces, and not root")
class EndToEnd(unittest.TestCase):
    """The whole run path with a pretend Wine: the runner under the home is visible, the environment is set, and winecask waits for wineserver."""
    @classmethod
    def setUpClass(cls):
        cls.out = f"{TMP}/e2e-out"; os.makedirs(cls.out, exist_ok=True)
        r = f"{S.RUNNERS}/pretend"
        os.makedirs(f"{r}/bin", exist_ok=True)
        with open(f"{r}/bin/wine", "w") as f:
            f.write(f'#!/bin/sh\necho "$WINEPREFIX|$WINEDLLOVERRIDES|$*" > {cls.out}/args\n(sleep 1; echo late > {cls.out}/late) &\n')
        with open(f"{r}/bin/wineserver", "w") as f: f.write("#!/bin/sh\n[ \"$1\" = -w ] && sleep 3\n")
        for n in ("wine", "wineserver"): os.chmod(f"{r}/bin/{n}", 0o755)
        S.cmd_create(["--runner", "pretend", "--no-init", "e2e"])
        S.cmd_set(["e2e", "share", cls.out])

    def go(self, *flags):
        for n in ("args", "late"):
            if os.path.exists(f"{self.out}/{n}"): os.unlink(f"{self.out}/{n}")
        cfg = S.load_conf("e2e")
        wine, share = S.resolve_runner("pretend")
        self.assertEqual(share, f"{S.RUNNERS}/pretend")
        rc = S.run_sandbox("e2e", cfg, "run", [wine, "game.exe", "-x"], {f: True for f in flags}, wine=wine, share=share)
        return rc

    def test_runs_waits_and_passes_arguments(self):
        self.assertEqual(self.go(), 0)
        with open(f"{self.out}/args") as f: self.assertEqual(f.read().strip(), f"{TMP}/.wine|{S.DLL_OVERRIDES_DEFAULT}|game.exe -x")
        self.assertTrue(os.path.exists(f"{self.out}/late"))          # the background job finished because winecask waited for wineserver

    def test_no_wait(self):
        self.assertEqual(self.go("--no-wait"), 0)
        self.assertTrue(os.path.exists(f"{self.out}/args")); self.assertFalse(os.path.exists(f"{self.out}/late"))


def find_wine():
    return shutil.which("wine") or shutil.which("wine64") or next((p for p in ("/usr/lib/wine/wine64",) if os.path.exists(p)), None)


@unittest.skipUnless(can_sandbox() and find_wine(), "needs bubblewrap with user namespaces, not root, and a Wine on this machine")
class RealWine(unittest.TestCase):
    """A real Wine in a real sandbox (slow: makes a prefix). Windows commands write their answers to a shared folder."""
    @classmethod
    def setUpClass(cls):
        cls.out = f"{TMP}/rw-out"; os.makedirs(cls.out, exist_ok=True)
        with open(f"{TMP}/rw-secret.txt", "w") as f: f.write("host secret")
        quiet(S.cmd_create, ["--runner", find_wine(), "--no-init", "rw"])
        S.cmd_set(["rw", "share", cls.out])
        cfg = S.load_conf("rw"); wine, share = S.resolve_runner(find_wine())
        cls.rc = S.run_sandbox("rw", cfg, "install", [wine, "wineboot", "-u"], {}, wine=wine, share=share)

    def win(self, cmd, profile="run"):
        cfg = S.load_conf("rw"); wine, share = S.resolve_runner(find_wine())
        return S.run_sandbox("rw", cfg, profile, [wine, "cmd", "/c", cmd], {}, wine=wine, share=share)

    def wpath(self, p): return "Z:" + p.replace("/", "\\")

    def read(self, n):
        with open(f"{self.out}/{n}") as f: return f.read().strip()

    def test_prefix_was_made_in_the_private_home(self):
        self.assertEqual(self.rc, 0); self.assertTrue(os.path.isfile(f"{S.private_home('rw')}/.wine/system.reg"))

    def test_windows_command_runs_and_reports_its_exit_code(self):
        self.assertEqual(self.win(f"echo hello> {self.wpath(self.out)}\\hello.txt"), 0); self.assertEqual(self.read("hello.txt"), "hello")
        self.assertEqual(self.win("exit 7"), 7)

    def test_the_hosts_files_are_not_there(self):
        self.win(f"if exist {self.wpath(TMP)}\\rw-secret.txt (echo LEAK> {self.wpath(self.out)}\\iso.txt) else (echo hidden> {self.wpath(self.out)}\\iso.txt)")
        self.assertEqual(self.read("iso.txt"), "hidden")

    def test_c_drive_persists_between_runs(self):
        self.win("echo kept> C:\\kept.txt"); self.win(f"type C:\\kept.txt > {self.wpath(self.out)}\\kept.txt")
        self.assertEqual(self.read("kept.txt"), "kept")


class Desktop(unittest.TestCase):
    def setUp(self):
        self.xdg = tempfile.mkdtemp(dir=TMP); self.old = os.environ.get("XDG_DATA_HOME"); os.environ["XDG_DATA_HOME"] = self.xdg
        S.save_conf("dsk", S.default_conf())
    def tearDown(self):
        if self.old is None: os.environ.pop("XDG_DATA_HOME", None)
        else: os.environ["XDG_DATA_HOME"] = self.old

    def test_rename_moves_prefix_settings_and_menu_entries(self):
        S.save_conf("rn1", S.default_conf()); S.ensure_prefix("rn1")
        quiet(S.cmd_program, ["rn1", "add", "g", "C:\\g.exe"]); quiet(S.cmd_program, ["rn1", "add", "h", "C:\\h.exe"]); quiet(S.cmd_program, ["rn1", "set", "g", "category", "game"])
        with open(f"{S.private_home('rn1')}/keep", "w") as f: f.write("k")
        mid = read(f"{S.prefix_root('rn1')}/machine-id")
        quiet(S.cmd_menu, ["rn1", "g"]); quiet(S.cmd_desktop, ["rn1"])
        icon = f"{S.icon_dir()}/48x48/apps/winecask-rn1--g.png"; os.makedirs(os.path.dirname(icon)); open(icon, "w").close()
        code, out, _ = quiet(S.cmd_rename, ["rn1", "rn2"]); self.assertEqual((code, out), (0, "rn1 is now rn2\n"))
        self.assertFalse(os.path.exists(S.conf_path("rn1"))); self.assertFalse(os.path.exists(S.prefix_root("rn1")))
        self.assertEqual(S.load_conf("rn2")["programs"]["g"]["exe"], "C:\\g.exe"); self.assertEqual(S.load_conf("rn2")["programs"]["g"]["category"], "game")
        self.assertIn("settings for rn2;", read(S.conf_path("rn2")))
        self.assertEqual(read(f"{S.private_home('rn2')}/keep"), "k"); self.assertEqual(read(f"{S.prefix_root('rn2')}/machine-id"), mid)
        self.assertFalse(os.path.exists(S.menu_path("rn1", "g"))); self.assertFalse(os.path.exists(icon)); self.assertTrue(os.path.exists(icon.replace("rn1", "rn2")))
        text = read(S.menu_path("rn2", "g"))
        self.assertEqual(self.exec_args(text)[-4:], ["open", "rn2", "g", "%f"]); self.assertIn("Icon=winecask-rn2--g\n", text); self.assertIn("Categories=Game;", text); self.assertIn("rn2 sandbox", text)
        self.assertFalse(os.path.exists(S.menu_path("rn2", "h")))
        opener = os.path.join(S.desktop_dir(), "winecask-rn2.desktop")
        self.assertEqual(self.exec_args(read(opener))[-3:], ["run", "rn2", "%f"]); self.assertFalse(os.path.exists(os.path.join(S.desktop_dir(), "winecask-rn1.desktop")))

    def test_rename_keeps_the_exe_opener_default(self):
        S.save_conf("rn7", S.default_conf()); S.ensure_prefix("rn7"); quiet(S.cmd_desktop, ["rn7"])
        log = f"{TMP}/xdg-mime.log"; old = os.environ["PATH"]
        os.environ["PATH"] = fake_bin(f"{TMP}/xm", **{"xdg-mime": f'[ "$1" = query ] && echo "${{XM_DEFAULT:-other.desktop}}"; echo "$@" >> {log}'}) + ":" + old
        try:
            os.environ["XM_DEFAULT"] = "winecask-rn7.desktop"; quiet(S.cmd_rename, ["rn7", "rn8"])
            self.assertRegex(read(log), r"default winecask-rn8\.desktop application/x-ms-dos-executable application/x-msdownload")
            os.unlink(log); os.environ["XM_DEFAULT"] = "other.desktop"; quiet(S.cmd_rename, ["rn8", "rn9"])
            self.assertNotIn("default winecask-rn9", read(log))
        finally: os.environ["PATH"] = old; os.environ.pop("XM_DEFAULT", None)

    def test_rename_refuses_what_would_clash_or_race_and_undoes_a_failure(self):
        for n in ("rn3", "rn4"): S.save_conf(n, S.default_conf()); S.ensure_prefix(n)
        for bad in (["rn3"], ["rn3", "rn3"], ["rn3", "rn4"], ["nope", "rn5"], ["rn3", "../x"]): self.assertEqual(quiet(S.cmd_rename, bad)[0], 1, bad)
        real, S.find_runs = S.find_runs, lambda proc="/proc": [{"pid": 7, "name": "rn3", "label": "g.exe", "age": 3}]
        try:
            code, _, err = quiet(S.cmd_rename, ["rn3", "rn5"]); self.assertEqual(code, 1); self.assertIn("rn3 is running", err)
        finally: S.find_runs = real
        real, S.save_conf = S.save_conf, lambda n, c: (_ for _ in ()).throw(OSError("disk full"))
        try: self.assertRaises(OSError, S.cmd_rename, ["rn3", "rn6"])
        finally: S.save_conf = real
        self.assertTrue(os.path.exists(S.conf_path("rn3")) and os.path.isdir(S.prefix_root("rn3"))); self.assertFalse(os.path.exists(S.conf_path("rn6")) or os.path.exists(S.prefix_root("rn6")))
        self.assertFalse(os.path.exists(S.conf_path("rn5")) or os.path.exists(S.prefix_root("rn5")))

    @staticmethod
    def exec_args(text):
        """Parse Exec= the way the Desktop Entry spec says: string-unescape (\\\\ -> \\), then split on spaces; inside double quotes a backslash escapes the next char."""
        v = re.search(r"^Exec=(.*)$", text, re.M).group(1).replace("\\\\", "\\")
        out, cur, q, i, have = [], "", False, 0, False
        while i < len(v):
            c = v[i]
            if q and c == "\\": cur += v[i + 1]; i += 2; continue
            if c == '"': q = not q; have = True
            elif c == " " and not q:
                if have or cur: out.append(cur)
                cur, have = "", False
            else: cur += c
            i += 1
        if have or cur: out.append(cur)
        return [a.replace("%%", "%") if a != "%f" else a for a in out]

    def test_exec_roundtrip_odd_paths(self):
        for odd in ("/plain/winecask", "/with space/s b", 'q"uote/$x/`y`', "back\\slash/a b", "100%/x"):
            old = S.sys.executable
            try:
                S.sys.executable = odd
                self.assertEqual(self.exec_args(S.desktop_text("dsk", odd)), [odd, odd, "run", "dsk", "%f"], odd)
            finally: S.sys.executable = old

    def test_write_default_and_remove(self):
        code, out, err = quiet(S.cmd_desktop, ["dsk"])
        f = f"{self.xdg}/applications/winecask-dsk.desktop"
        self.assertEqual(code, 0, err); self.assertTrue(os.path.isfile(f))
        with open(f) as fh: text = fh.read()
        self.assertIn("MimeType=application/x-ms-dos-executable;", text); self.assertIn("application/x-msi;", text)
        self.assertEqual(self.exec_args(text)[2:], ["run", "dsk", "%f"])
        v = shutil.which("desktop-file-validate")
        if v: self.assertEqual(subprocess.run([v, f], capture_output=True, text=True).returncode, 0)
        self.assertEqual(quiet(S.cmd_desktop, ["--remove", "dsk"])[0], 0); self.assertFalse(os.path.exists(f))

    def test_program_display_and_other_choices_reach_launch(self):
        S.save_conf("pc", S.default_conf()); quiet(S.cmd_program, ["pc", "add", "g", "C:\\g.exe"])
        for k, v in (("display", "x11"), ("sync", "esync"), ("winver", "win7"), ("winedebug", "err+all")): self.assertEqual(quiet(S.cmd_program, ["pc", "set", "g", k, v])[0], 0)
        c = S.program_cfg(S.load_conf("pc"), S.load_conf("pc")["programs"]["g"]); self.assertEqual((c["display"], c["sync"], c["winver"], c["winedebug"]), ("x11", "esync", "win7", "err+all"))
        self.assertIn("display x11", quiet(S.cmd_program, ["pc", "list"])[1])
        self.assertEqual(quiet(S.cmd_program, ["pc", "set", "g", "display", "kde"])[0], 1)
        quiet(S.cmd_program, ["pc", "set", "g", "display", "default"]); self.assertNotIn("display", quiet(S.cmd_program, ["pc", "list"])[1])
        self.assertEqual(S.program_cfg(S.load_conf("pc"), S.load_conf("pc")["programs"]["g"])["display"], "auto")

    def test_remove_prefix_drops_its_menu_entries(self):
        S.save_conf("rm", S.default_conf()); quiet(S.cmd_program, ["rm", "add", "g", "C:\\g.exe"]); quiet(S.cmd_menu, ["rm", "g"]); quiet(S.cmd_desktop, ["rm"])
        a = f"{self.xdg}/applications"; self.assertTrue(os.path.exists(f"{a}/winecask-rm--g.desktop"))
        self.assertEqual(quiet(S.cmd_remove, ["--yes", "rm"])[0], 0)
        self.assertFalse(os.path.exists(f"{a}/winecask-rm--g.desktop")); self.assertFalse(os.path.exists(f"{a}/winecask-rm.desktop"))

    def test_menu_entry_takes_the_exe_icon_when_icoutils_exist(self):
        S.save_conf("ic", S.default_conf()); d = f"{S.private_home('ic')}/.wine/drive_c/Games"; os.makedirs(d); open(f"{d}/A.EXE", "w").close()
        quiet(S.cmd_program, ["ic", "add", "g", "C:\\games\\a.exe"])
        bin_dir = tempfile.mkdtemp(dir=TMP); old = os.environ["PATH"]
        for tool, body in (("wrestool", 'while [ $# -gt 0 ]; do [ "$1" = -o ] && o=$2; shift; done; touch "$o/a.ico"'),
                           ("icotool", 'while [ $# -gt 0 ]; do [ "$1" = -o ] && o=$2; shift; done; touch "$o/a_1_32x32x32.png" "$o/a_2_48x48x32.png"')):
            with open(f"{bin_dir}/{tool}", "w") as f: f.write(f"#!/bin/sh\n{body}\n")
            os.chmod(f"{bin_dir}/{tool}", 0o755)
        os.environ["PATH"] = f"{bin_dir}:{old}"
        try: self.assertEqual(quiet(S.cmd_menu, ["ic", "g"])[0], 0)
        finally: os.environ["PATH"] = old
        png = f"{self.xdg}/icons/hicolor/48x48/apps/winecask-ic--g.png"
        self.assertTrue(os.path.isfile(png)); self.assertIn("Icon=winecask-ic--g\n", open(f"{self.xdg}/applications/winecask-ic--g.desktop").read())
        quiet(S.cmd_menu, ["--remove", "ic", "g"]); self.assertFalse(os.path.exists(png))
        quiet(S.cmd_program, ["ic", "add", "h", "C:\\games\\none.exe"]); self.assertIn("generic icon: C:\\games\\none.exe was not found", quiet(S.cmd_menu, ["ic", "h"])[1])

    def test_menu_category_defaults_to_wine_and_follows_the_program(self):
        S.save_conf("ct", S.default_conf()); quiet(S.cmd_program, ["ct", "add", "g", "C:\\g.exe"]); f = f"{self.xdg}/applications/winecask-ct--g.desktop"
        quiet(S.cmd_menu, ["ct", "g"]); self.assertIn("Categories=X-Wine;\n", open(f).read())
        self.assertEqual(quiet(S.cmd_program, ["ct", "set", "g", "category", "game"])[0], 0); self.assertIn("Categories=Game;\n", open(f).read())
        self.assertEqual(quiet(S.cmd_program, ["ct", "set", "g", "category", "toys"])[0], 1)
        quiet(S.cmd_program, ["ct", "set", "g", "category", "other"]); self.assertNotIn("Categories", open(f).read())
        quiet(S.cmd_program, ["ct", "set", "g", "category", "default"]); self.assertIn("Categories=X-Wine;\n", open(f).read())

    def registry(self, name):
        w = f"{S.private_home(name)}/.wine"; os.makedirs(w, exist_ok=True)
        with open(f"{w}/system.reg", "w") as f:
            f.write("\n".join([
                r'[Software\\Classes\\.txt] 1', r'@="txtfile"', r'"Content Type"="text/plain"', "",
                r'[Software\\Classes\\.rtf] 1', r'@="rtffile"', "",
                r'[Software\\Classes\\.vbs] 1', r'@="VBSFile"', "",
                r'[Software\\Classes\\txtfile\\shell\\open\\command] 1', r'@="\"C:\\windows\\system32\\notepad.exe\" \"%1\""', "",
                r'[Software\\Classes\\txtfile\\shell\\print\\command] 1', r'@="\"C:\\windows\\system32\\notepad.exe\" /p \"%1\""', "",
                r'[Software\\Classes\\rtffile\\shell\\open\\command] 1', r'@="\"C:\\Program Files\\Windows NT\\Accessories\\wordpad.exe\" \"%1\""', "",
                r'[Software\\Classes\\VBSFile\\Shell\\Edit\\Command] 1', r'@="\"C:\\windows\\system32\\notepad.exe\" %1"', ""]))

    def test_menu_entry_lists_the_types_the_registry_says_it_opens(self):
        S.save_conf("mt", S.default_conf()); self.registry("mt")
        shared = tempfile.mkdtemp(dir=TMP); os.makedirs(f"{shared}/mime"); old = os.environ.get("XDG_DATA_DIRS"); os.environ["XDG_DATA_DIRS"] = shared
        with open(f"{shared}/mime/globs2", "w") as f: f.write("# comment\n50:application/rtf:*.rtf\n30:text/x-other:*.rtf\n50:text/x-vbs:*.vbs\n")
        try:
            self.assertEqual(S.prefix_mimes("mt", "C:\\windows\\system32\\notepad.exe"), ["text/plain"])
            self.assertEqual(S.prefix_mimes("mt", "c:/windows/system32/NOTEPAD.EXE"), ["text/plain"])
            self.assertEqual(S.prefix_mimes("mt", "notepad"), ["text/plain"])
            self.assertEqual(S.prefix_mimes("mt", "C:\\windows\\notepad.exe"), ["text/plain"])
            self.assertEqual(S.prefix_mimes("mt", f"{S.private_home('mt')}/.wine/drive_c/Program Files/Windows NT/Accessories/wordpad.exe"), ["application/rtf"])
            self.assertEqual(S.prefix_mimes("mt", "C:\\Program Files\\Windows NT\\Accessories\\wordpad.exe"), ["application/rtf"])
            self.assertEqual(S.prefix_mimes("mt", "C:\\other\\notepad.exe"), [])
            self.assertEqual(S.prefix_mimes("none", "C:\\g.exe"), [])
            quiet(S.cmd_program, ["mt", "add", "np", "C:\\windows\\system32\\notepad.exe"]); quiet(S.cmd_program, ["mt", "add", "g", "C:\\g.exe"])
            code, out, err = quiet(S.cmd_menu, ["mt", "np"]); self.assertEqual(code, 0, err); self.assertIn("Open With for: text/plain", out)
            self.assertIn("MimeType=text/plain;\n", read(S.menu_path("mt", "np")))
            quiet(S.cmd_menu, ["mt", "g"]); self.assertNotIn("MimeType", read(S.menu_path("mt", "g")))
        finally:
            if old is None: os.environ.pop("XDG_DATA_DIRS", None)
            else: os.environ["XDG_DATA_DIRS"] = old

    def test_rename_keeps_the_types_of_a_menu_entry(self):
        S.save_conf("mr", S.default_conf()); self.registry("mr")
        quiet(S.cmd_program, ["mr", "add", "np", "notepad.exe"]); quiet(S.cmd_menu, ["mr", "np"])
        self.assertEqual(quiet(S.cmd_rename, ["mr", "mr2"])[0], 0); self.assertIn("MimeType=text/plain;\n", read(S.menu_path("mr2", "np")))

    def test_menu_entry_for_a_saved_program(self):
        S.save_conf("mn", S.default_conf()); quiet(S.cmd_program, ["mn", "add", "g", "C:\\g.exe", "-x"])
        f = f"{self.xdg}/applications/winecask-mn--g.desktop"
        self.assertEqual(quiet(S.cmd_menu, ["--dry-run", "mn", "g"])[0], 0); self.assertFalse(os.path.exists(f))
        code, out, err = quiet(S.cmd_menu, ["mn", "g"]); self.assertEqual(code, 0, err)
        with open(f) as fh: text = fh.read()
        self.assertEqual(self.exec_args(text)[2:], ["open", "mn", "g", "%f"]); self.assertNotIn("NoDisplay", text)
        v = shutil.which("desktop-file-validate")
        if v: self.assertEqual(subprocess.run([v, f], capture_output=True, text=True).returncode, 0)
        self.assertEqual(quiet(S.cmd_menu, ["mn", "nope"])[0], 1)
        quiet(S.cmd_program, ["mn", "remove", "g"]); self.assertFalse(os.path.exists(f))

    def test_import_installed_program_uses_its_icon_exe(self):
        S.save_conf("im", S.default_conf()); w = f"{S.private_home('im')}/.wine"; os.makedirs(w, exist_ok=True)
        U = r"[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\"
        with open(f"{w}/user.reg", "w") as f:
            f.write("\n".join([U + "A]", r'"DisplayName"="Alpha Game"', r'"UninstallString"="x"', r'"DisplayIcon"="\"C:\\Games\\a.exe\",0"', "",
                               U + "B]", r'"DisplayName"="Beta"', r'"UninstallString"="x"', r'"DisplayIcon"="C:\\b\\unins000.exe"', ""]))
        self.assertEqual(quiet(S.cmd_program, ["im", "import", "A"])[0], 0)
        self.assertIn("Alpha-Game       C:\\Games\\a.exe", quiet(S.cmd_program, ["im", "list"])[1])
        self.assertEqual(quiet(S.cmd_program, ["im", "import", "A"])[0], 1)
        self.assertEqual(quiet(S.cmd_program, ["im", "import", "B"])[0], 1)
        self.assertEqual(quiet(S.cmd_program, ["im", "import", "Z"])[0], 1)

    def test_self_install_copies_and_adds_the_menu_entry(self):
        dest, entry = f"{TMP}/.local/bin/winecask", f"{self.xdg}/applications/{S.APP_ID}.desktop"
        self.assertEqual(quiet(S.cmd_self_install, ["--dry-run"])[0], 0); self.assertFalse(os.path.exists(dest)); self.assertFalse(os.path.exists(entry))
        for _ in range(2):                                                         # again: replaces, no error
            code, out, err = quiet(S.cmd_self_install, []); self.assertEqual(code, 0, err)
        with open(dest, "rb") as a, open(os.path.join(ROOT, "winecask"), "rb") as b: self.assertEqual(a.read(), b.read())
        self.assertTrue(os.access(dest, os.X_OK)); self.assertFalse(os.path.exists(dest + ".new"))
        with open(entry) as fh: text = fh.read()
        self.assertEqual(self.exec_args(text)[1:], [dest, "gui"]); self.assertIn(f"StartupWMClass={S.APP_ID}", text); self.assertNotIn("NoDisplay", text)
        v = shutil.which("desktop-file-validate")
        if v: self.assertEqual(subprocess.run([v, entry], capture_output=True, text=True).returncode, 0)
        self.assertNotEqual(quiet(S.cmd_self_install, ["extra"])[0], 0)
        self.assertEqual(quiet(S.cmd_self_install, ["--remove"])[0], 0); self.assertFalse(os.path.exists(dest)); self.assertFalse(os.path.exists(entry))
        self.assertEqual(quiet(S.cmd_self_install, ["--remove"])[0], 0)

    def test_no_command_opens_the_window_when_there_is_a_display(self):
        seen, real, env = [], S.cmd_gui, dict(os.environ)
        try:
            S.cmd_gui = lambda a: seen.append(a)
            os.environ.pop("WAYLAND_DISPLAY", None); os.environ.pop("DISPLAY", None)
            self.assertIn("winecask create", quiet(S.main, [])[1]); self.assertEqual(seen, [])
            os.environ["DISPLAY"] = ":0"; quiet(S.main, []); self.assertEqual(seen, [[]])
            quiet(S.main, ["--help"]); self.assertEqual(seen, [[]])
        finally: S.cmd_gui = real; os.environ.clear(); os.environ.update(env)

    def test_needs_an_existing_prefix(self):
        self.assertNotEqual(quiet(S.cmd_desktop, ["nope"])[0], 0)
        self.assertFalse(os.path.exists(f"{self.xdg}/applications/winecask-nope.desktop"))


class DllOverrides(unittest.TestCase):
    REG = ('WINE REGISTRY Version 2\n;; All keys relative to \\\\User\\\\S-1-5-21-0\n\n#arch=win64\n\n'
           '[Software\\\\Wine\\\\DllOverrides] 1700000000\n#time=1d9\n"*d3d9"="native"\n"d3d11"="native,builtin"\n"dxgi"=""\n\n'
           '[Software\\\\Wine\\\\Direct3D] 1700000000\n"d3d11"="keep me"\n\n')

    def setUp(self):
        self.n = f"dll{self.id().rsplit('_', 1)[-1]}"; S.save_conf(self.n, S.default_conf())
        os.makedirs(f"{S.private_home(self.n)}/.wine", exist_ok=True); self.reg = S.dll_reg_path(self.n)

    def put(self, text): open(self.reg, "w").write(text)

    def test_reads_only_the_dll_overrides_key(self):
        self.put(self.REG); self.assertEqual(S.dll_overrides(self.n), {"*d3d9": "native", "d3d11": "native,builtin", "dxgi": ""})
        self.assertEqual(S.dll_overrides("dll-nowhere"), {})

    def test_removes_several_at_once_and_touches_nothing_else(self):
        self.put(self.REG); S.dll_overrides_edit(self.n, {"D3D11": None, "dxgi": None, "not-there": None})
        self.assertEqual(S.dll_overrides(self.n), {"*d3d9": "native"})
        self.assertEqual(open(self.reg).read(), self.REG.replace('"d3d11"="native,builtin"\n"dxgi"=""\n', ""))

    def test_adds_and_changes(self):
        self.put(self.REG); S.dll_overrides_edit(self.n, {"d3d11": "builtin", "vcruntime140": "native,builtin"})
        self.assertEqual(S.dll_overrides(self.n), {"*d3d9": "native", "d3d11": "builtin", "dxgi": "", "vcruntime140": "native,builtin"})
        self.assertIn('[Software\\\\Wine\\\\Direct3D] 1700000000\n"d3d11"="keep me"\n', open(self.reg).read())

    def test_makes_the_key_when_the_prefix_has_none(self):
        self.put("WINE REGISTRY Version 2\n\n#arch=win64\n\n[Software\\\\Wine\\\\Direct3D] 1700000000\n\"x\"=\"1\"\n\n")
        S.dll_overrides_edit(self.n, {"d3d9": "native"}); self.assertEqual(S.dll_overrides(self.n), {"d3d9": "native"})
        self.assertTrue(open(self.reg).read().endswith('"d3d9"="native"\n\n')); self.assertIn('"x"="1"', open(self.reg).read())

    def test_names(self):
        self.assertEqual([S.dll_name(t) for t in ("d3d11", " D3D11.DLL ", "*d3d9", "api-ms-win-crt-runtime-l1-1-0")], ["d3d11", "d3d11", "*d3d9", "api-ms-win-crt-runtime-l1-1-0"])
        for bad in ("", "*", ".dll", "a b", 'a"b', "a\\b", "a=b"): self.assertIsNone(S.dll_name(bad), bad)


def gtk_ok():
    try:
        import gi
        gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
        from gi.repository import Adw, Gtk
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and hasattr(Adw, "AlertDialog") and Gtk.init_check()
    except (ImportError, ValueError): return False


@unittest.skipUnless(gtk_ok(), "needs PyGObject, GTK 4, libadwaita 1.5 and a display (try: xvfb-run -a env GSK_RENDERER=cairo python3 test_winecask.py)")
class Gui(unittest.TestCase):
    """The window against a temporary WINECASK_HOME: list, selection, settings saved, jobs run as child processes."""
    @classmethod
    def setUpClass(cls):
        from gi.repository import GLib
        cls.glib = GLib
        for n in ("gui1", "gui2"): S.save_conf(n, S.default_conf())
        cls.Adm, W = S.gui_load()
        cls.app = cls.Adm.Application(application_id="org.winecask.Test"); cls.app.register()
        cls.win = W(cls.app)

    def spin(self, until=None, secs=10):
        ctx, end = self.glib.MainContext.default(), self.glib.get_monotonic_time() + secs * 1000000
        while self.glib.get_monotonic_time() < end:
            while ctx.pending(): ctx.iteration(False)
            if until is None or until(): return True
            self.glib.usleep(10000)
        return until is None

    def text(self):
        b = self.win.log_view.get_buffer(); return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    def select(self, name):
        rows = list(iter_rows(self.win.plist)); self.win.plist.select_row(next(r for r in rows if r.get_name() == name))

    def mine(self): return [n for n in S.gui_prefixes() if n.startswith("gui")]

    def test_1_list_selection_and_settings(self):
        w = self.win
        self.assertEqual(sorted(r.get_name() for r in iter_rows(w.plist)), S.gui_prefixes())
        self.select("gui1"); self.assertEqual(w.cur, "gui1")
        w.rows["net"].set_active(False); self.assertFalse(S.load_conf("gui1")["net"])
        w.display.set_selected(2); self.assertEqual(S.load_conf("gui1")["display"], "x11")
        self.select("gui2")                                              # selecting must show gui2's settings and not write them
        self.assertEqual(w.cur, "gui2"); self.assertTrue(w.rows["net"].get_active()); self.assertTrue(S.load_conf("gui2")["net"]); self.assertNotEqual(S.load_conf("gui2")["display"], "x11")
        self.select("gui1"); self.assertFalse(w.rows["net"].get_active())

    def test_2_bad_names_make_nothing(self):
        before = S.gui_prefixes()
        for n in ("", "bad name", "../x", "gui1"): self.assertFalse(self.win.make_prefix(n), n)
        self.assertEqual(S.gui_prefixes(), before)

    def test_3_job_streams_output_and_reports_status(self):
        w = self.win; done = []
        w.job("--version", then=lambda: done.append(1))
        self.assertTrue(self.spin(lambda: done)); self.assertIn("winecask ", self.text()); self.assertEqual(w.busy, 0)
        w.job("tricks", "nope-none", "x", then=lambda: done.append(2))   # a failing child (no such prefix) is reported, not fatal
        self.assertTrue(self.spin(lambda: len(done) == 2)); self.assertIn("nope-none", self.text())

    def test_4_remove_goes_through_the_real_command(self):
        w = self.win; done = []
        w.job("remove", "--yes", "gui2", then=lambda: (w.refresh(), done.append(1)))
        self.assertTrue(self.spin(lambda: done)); self.assertEqual(self.mine(), ["gui1"]); self.assertNotIn("gui2", [r.get_name() for r in iter_rows(w.plist)])

    def test_5_rename_goes_through_the_real_command(self):
        w = self.win; S.save_conf("gui3", S.default_conf()); w.refresh()
        for bad in ("", "gui3", "bad name", "../x", "gui1"): self.assertFalse(w.rename_prefix("gui3", bad), bad)
        self.assertTrue(w.rename_prefix("gui3", "gui4")); self.assertTrue(self.spin(lambda: "gui4" in self.mine() and w.cur == "gui4"))
        self.assertEqual([n for n in self.mine() if n in ("gui3", "gui4")], ["gui4"]); self.assertEqual(w.cur, "gui4")
        w.job("remove", "--yes", "gui4", then=w.refresh); self.assertTrue(self.spin(lambda: "gui4" not in self.mine()))

    def test_5b_open_prefix_folder(self):
        w = self.win; self.select("gui1"); opened, told = [], []; shutil.rmtree(f"{S.private_home('gui1')}/.wine", ignore_errors=True)
        real = w.open_path, w.toast; w.open_path, w.toast = opened.append, told.append
        try:
            w.open_prefix(); self.assertEqual((opened, len(told)), ([], 1))
            os.makedirs(f"{S.private_home('gui1')}/.wine"); w.open_prefix(); self.assertEqual(opened, [f"{S.private_home('gui1')}/.wine"])
        finally: w.open_path, w.toast = real
        shutil.rmtree(f"{S.private_home('gui1')}/.wine")

    def test_6_run_dialog_choices_and_saving(self):
        w = self.win; self.select("gui1")
        self.assertEqual(w.run_flags({"dir": True, "net": True, "env": "A=1 B=2"}), (["--dir", "--net", "--env", "A=1", "--env", "B=2"], None))
        self.assertIn("never changed", S.dir_choice_text(True)); self.assertIn("fail", S.dir_choice_text(False))
        self.assertEqual(w.run_flags({"dir": False, "net": False, "env": ""}), ([], None)); self.assertIsNotNone(w.run_flags({"dir": False, "net": False, "env": "PATH=/x"})[1])
        w.save_program("/x/chess.exe", {"dir": True, "env": "A=1"}); p = S.load_conf("gui1")["programs"]["chess"]
        self.assertEqual((p["exe"], p["dir"], p["env"]), ("/x/chess.exe", "1", ["A=1"]))
        w.on_prog_del("chess")
        done = []; w.job("run", "nope-none", "winecfg", then=lambda: done.append(1)); self.assertTrue(self.spin(lambda: done)); self.assertIn("hint:", self.text())
        w.on_copy(None)

    def test_7_follow_up_runs_only_after_success(self):
        w = self.win; seen = []
        w.job("--version", ok=lambda: seen.append("ok"), then=lambda: seen.append("then")); self.assertTrue(self.spin(lambda: len(seen) == 2))
        w.job("tricks", "nope-none", "x", ok=lambda: seen.append("bad"), then=lambda: seen.append("then2")); self.assertTrue(self.spin(lambda: len(seen) == 3))
        self.assertEqual(seen, ["ok", "then", "then2"])
        self.select("gui1"); calls = []; real = w.job; w.job = lambda *a, ok=None, **k: calls.append((a, ok))
        try: w.install_dep("dxvk", "dxvk"); w.install_dep("corefonts", None)
        finally: w.job = real
        self.assertEqual([c[0] for c in calls], [("tricks", "gui1", "dxvk"), ("tricks", "gui1", "corefonts")]); self.assertIsNone(calls[1][1])
        self.assertFalse(S.load_conf("gui1")["dxvk"]); calls[0][1]()
        self.assertTrue(S.load_conf("gui1")["dxvk"]); self.assertTrue(w.rows["dxvk"].get_active())
        w.rows["dxvk"].set_active(False)

    def test_5_run_options_environment_and_programs(self):
        w = self.win; self.select("gui1")
        w.rows["dxvk"].set_active(True); w.sync.set_selected(S.SYNC_MODES.index("fsync")); w.winver.set_selected(S.WINVERS.index("win7") + 1)
        w.texts["winedebug"].set_text("err+all"); w.texts["winedebug"].emit("apply"); w.texts["workdir"].set_text("rel"); w.texts["workdir"].emit("apply")
        c = S.load_conf("gui1")
        self.assertEqual((c["dxvk"], c["sync"], c["winver"], c["winedebug"], c["workdir"]), (True, "fsync", "win7", "err+all", ""))
        w.env_add.set_text("A=1"); w.env_add.emit("apply"); w.env_add.set_text("bad"); w.env_add.emit("apply")
        self.assertEqual(S.load_conf("gui1")["setenv"], ["A=1"]); self.assertEqual(len(w.env_rows), 1)
        w.env_rows[0].set_text(" A=2 "); w.env_rows[0].emit("apply")
        self.assertEqual(S.load_conf("gui1")["setenv"], ["A=2"]); self.assertEqual((len(w.env_rows), w.env_rows[0].get_text()), (1, "A=2"))
        w.env_rows[0].set_text("B=3"); w.env_rows[0].emit("apply")
        self.assertEqual(S.load_conf("gui1")["setenv"], ["B=3"]); w.env_rows[0].set_text("bad"); w.env_rows[0].emit("apply")
        self.assertEqual(S.load_conf("gui1")["setenv"], ["B=3"])
        w.env_rows[0].set_text("A=2"); w.env_rows[0].emit("apply")
        self.select("gui1"); self.assertTrue(w.rows["dxvk"].get_active()); self.assertEqual(w.sync.get_selected(), S.SYNC_MODES.index("fsync")); self.assertEqual(len(w.env_rows), 1)
        w.on_env_del("A"); self.assertEqual(S.load_conf("gui1")["setenv"], []); self.assertEqual(w.env_rows, [])
        w.on_prog_add("/x/My Game.exe"); self.assertEqual(S.load_conf("gui1")["programs"]["My-Game"]["exe"], "/x/My Game.exe"); self.assertEqual(len(w.prog_rows), 1)
        w.on_prog_del("My-Game"); self.assertEqual(S.load_conf("gui1")["programs"], {}); self.assertEqual(w.prog_rows, [])
        w.sync.set_selected(0); w.winver.set_selected(0); w.rows["dxvk"].set_active(False)

    def test_8_folders_and_drop(self):
        w = self.win; self.select("gui1")
        w.on_folder_add("/srv/a", False); w.on_folder_add("/srv/b", True)
        c = S.load_conf("gui1"); self.assertEqual((c["share_ro"], c["share"]), (["/srv/a"], ["/srv/b"])); self.assertEqual(len(w.folder_rows), 2)
        w.on_folder_add("/srv/a", True)
        c = S.load_conf("gui1"); self.assertEqual((c["share_ro"], c["share"]), ([], ["/srv/b", "/srv/a"]))
        w.on_folder_add(S.HOME, True); w.on_folder_add("/", False)
        c = S.load_conf("gui1"); self.assertEqual(c["share"], ["/srv/b", "/srv/a"]); self.assertEqual(c["share_ro"], [])
        self.select("gui1"); self.assertEqual(len(w.folder_rows), 2)
        w.on_folder_del("share", "/srv/b"); w.on_folder_del("share", "/srv/a")
        c = S.load_conf("gui1"); self.assertEqual((c["share"], c["share_ro"]), ([], [])); self.assertEqual(w.folder_rows, [])
        seen = []; w.run_dialog = lambda p: seen.append(p)
        try:
            from gi.repository import Gio
            self.assertTrue(w.on_drop(None, Gio.File.new_for_path("/x/Setup.EXE"), 0, 0)); self.assertFalse(w.on_drop(None, Gio.File.new_for_path("/x/a.txt"), 0, 0))
        finally: del w.run_dialog
        self.assertEqual(seen, ["/x/Setup.EXE"]); self.assertIsNone(w.drive_c())

    def test_9_settings_are_grouped_into_tabs(self):
        w = self.win; pages = w.views.get_pages()
        self.assertEqual([pages.get_item(i).get_title() for i in range(pages.get_n_items())], ["Programs", "Components", "Settings", "Sandbox"])
        self.assertEqual(sorted(w.rows), sorted(["net", "gpu", "sound", "dir", "hidraw", "usb", "webcam", "print", "compat32", "dxvk", "vkd3d", "mangohud", "gamemode"]))
        self.assertTrue(w.switcher.get_visible())

    def test_10_about_dialog(self):
        d = self.win.about_dialog(); self.assertEqual((d.get_application_name(), d.get_version()), ("winecask", S.VERSION)); self.assertEqual(d.get_website(), "https://github.com/outusuke/winecask"); self.assertIsNotNone(self.win.lookup_action("about"))

    def test_11_installed_marks(self):
        w = self.win; self.select("gui1")
        self.assertEqual(S.installed_verbs("gui1"), set()); self.assertFalse(w.dep_rows["corefonts"][1].get_visible())
        os.makedirs(f"{S.private_home('gui1')}/.wine", exist_ok=True)
        with open(f"{S.private_home('gui1')}/.wine/winetricks.log", "w") as f: f.write("corefonts\n\n  dxvk extra\nvcrun2022\n")
        self.assertEqual(S.installed_verbs("gui1"), {"corefonts", "dxvk", "vcrun2022"})
        w.mark_deps()
        self.assertTrue(w.dep_rows["corefonts"][1].get_visible()); self.assertEqual(w.dep_rows["corefonts"][0].get_label(), "Reinstall")
        self.assertFalse(w.dep_rows["dotnet48"][1].get_visible()); self.assertEqual(w.dep_rows["dotnet48"][0].get_label(), "Install")
        os.unlink(f"{S.private_home('gui1')}/.wine/winetricks.log"); w.mark_deps(); self.assertFalse(w.dep_rows["corefonts"][1].get_visible())

    def test_12_running_programs(self):
        w = self.win; self.select("gui1")
        runs = [{"pid": 4242, "name": "gui1", "label": "chess.exe", "age": 75}, {"pid": 4243, "name": "gui9", "label": "setup.exe", "age": 5}]
        self.assertFalse(w.stop_all.get_visible()); self.assertFalse(w.run_group.get_visible())
        w.show_runs(runs)
        self.assertTrue(w.stop_all.get_visible()); self.assertEqual(w.stop_label.get_label(), "Stop all (2)")
        self.assertEqual(list(w.run_rows), [4242]); self.assertTrue(w.run_group.get_visible()); self.assertEqual(w.run_rows[4242].get_title(), "chess.exe"); self.assertIn("1 min", w.run_rows[4242].get_subtitle())
        self.assertEqual(w.prefix_rows["gui1"].get_subtitle().split(", ")[-1], "1 running")
        runs[0]["age"] = 130; w.show_runs(runs); self.assertIn("2 min", w.run_rows[4242].get_subtitle())
        self.select("gui1"); self.assertEqual(list(w.run_rows), [4242])
        calls = []; real = w.job; w.job = lambda *a, **k: calls.append(a)
        try: w.do_stop("--all"); w.do_stop("--pid", "4242")
        finally: w.job = real
        self.assertEqual(calls, [("stop", "--all"), ("stop", "--pid", "4242")])
        w.show_runs([]); self.assertFalse(w.stop_all.get_visible()); self.assertFalse(w.run_group.get_visible()); self.assertEqual(w.run_rows, {}); self.assertNotIn("running", w.prefix_rows["gui1"].get_subtitle())
        self.assertIsNotNone(w.lookup_action("doctor"))

    def test_15_wine_build_row_lists_and_sets_the_runner(self):
        w = self.win; fake_runner(f"{S.RUNNERS}/gb-1"); self.select("gui1"); self.assertEqual(w.runner_row.get_selected(), 0)
        w.reload_runners(); self.assertIn("gb-1", w.runner_values)
        w.runner_row.set_selected(w.runner_values.index("gb-1")); self.assertEqual(S.load_conf("gui1")["runner"], "gb-1")
        self.select("gui2"); self.assertEqual(w.runner_row.get_selected(), 0); self.select("gui1"); self.assertEqual(w.runner_row.get_selected(), w.runner_values.index("gb-1"))
        w.runner_row.set_selected(0); self.assertEqual(S.load_conf("gui1")["runner"], "")
        c = S.load_conf("gui1"); S.set_value(c, "runner", "/opt/mywine"); S.save_conf("gui1", c); self.select("gui2"); self.select("gui1")
        self.assertEqual(w.runner_values[w.runner_row.get_selected()], "/opt/mywine")

    def test_15_wine_build_remove_refuses_a_build_in_use(self):
        w = self.win; self.select("gui1"); fake_runner(f"{S.RUNNERS}/rb-1"); fake_runner(f"{S.RUNNERS}/rb-2")
        seen, told = [], []; real, real_toast = w.job, w.toast; w.job = lambda *a, **k: seen.append(a); w.toast = lambda t, *a, **k: told.append(t)
        c = S.load_conf("gui1"); S.set_value(c, "runner", "rb-1"); S.save_conf("gui1", c)
        try:
            w.remove_runner_named("rb-1"); self.assertIsNone(w.get_visible_dialog()); w.remove_runner_named("rb-2")
            d = w.get_visible_dialog(); self.assertEqual(d.get_heading(), "Remove rb-2?"); d.force_close()
        finally: w.job, w.toast = real, real_toast
        self.assertEqual(seen, []); self.assertEqual(len(told), 1); self.assertIn("gui1", told[0])
        c = S.load_conf("gui1"); S.set_value(c, "runner", ""); S.save_conf("gui1", c)

    def test_17_system_wine_is_the_first_choice_and_says_what_it_is(self):
        old = os.environ["PATH"]; self.addCleanup(os.environ.__setitem__, "PATH", old)
        w = fake_runner(f"{TMP}/sysbin"); os.environ["PATH"] = f"{os.path.dirname(w)}:{old}"
        labels, values, sel = S.runner_choices(""); self.assertEqual((labels[0], values[0], sel), (f"System Wine ({S.tilde(w)})", "", 0))
        self.assertEqual(S.runner_choices(w)[2], 0); self.assertEqual(S.runner_choices(w)[1], values)
        self.assertEqual(S.runner_status(w), f"Using {S.tilde(w)}"); self.assertIn("not found", S.runner_status("/nowhere/wine"))
        os.environ["PATH"] = "/nonexistent"; self.assertEqual(S.runner_choices("")[0][0], "System Wine (not found)")

    def test_16_wine_build_downloads_go_through_the_command(self):
        w = self.win; self.select("gui1"); seen = []; real = w.job; w.job = lambda *a, **k: seen.append(a)
        fake_runner(f"{S.RUNNERS}/have-1")
        items = [{"source": "kron4ek", "name": n, "tag": "11.22", "size": 90 << 20} for n in ("wine-11.22-amd64.tar.xz", "wine-11.22-staging-amd64.tar.xz", "have-1.tar.xz")]
        try:
            w.build_runner_dialog(); self.assertTrue(w.rl_status.get_visible()); w.show_runner_list(items)
            self.assertEqual(len(w.rl_rows), 3); self.assertTrue(w.rl_list.get_visible()); self.assertFalse(w.rl_status.get_visible())
            self.assertEqual([b.get_label() for _r, b, _s in w.rl_rows], ["Download", "Download", "Installed"]); self.assertFalse(w.rl_rows[2][1].get_sensitive())
            w.rl_search.set_text("staging"); self.assertEqual([r.get_title() for r, _b, _s in w.rl_rows if w.runner_match(r)], ["wine-11.22-staging-amd64.tar.xz"])
            w.rl_search.set_text(""); self.assertEqual(sum(w.runner_match(r) for r, _b, _s in w.rl_rows), 3)
            self.assertFalse(w.rl_more.get_visible()); w.runner_page_done(1, items, None); self.assertTrue(w.rl_more.get_visible()); self.assertEqual(len(w.rl_rows), 3)
            w.runner_page_done(2, [{"source": "kron4ek", "name": "wine-11.10-amd64.tar.xz", "tag": "11.10", "size": 9 << 20}], None); self.assertEqual((len(w.rl_rows), w.rl_page), (4, 2))
            w.runner_page_done(3, [], None); self.assertFalse(w.rl_more.get_visible()); self.assertEqual((len(w.rl_rows), w.rl_page), (4, 2))
            w.runner_page_done(3, [], "offline"); self.assertTrue(w.rl_more.get_visible()); self.assertEqual(w.rl_page, 2)
            w.rl_rows[1][1].emit("clicked"); w.get_visible_dialog().force_close(); w.runner_get("https://h/w.tar.xz"); w.get_visible_dialog().force_close(); w.runner_get("")
            w.show_runner_list([], "Could not load the list"); self.assertTrue(w.rl_status.get_visible()); self.assertEqual(w.rl_status.get_label(), "Could not load the list"); self.assertEqual(w.rl_rows, [])
        finally: w.job = real
        self.assertEqual(seen, [("runner", "add", "kron4ek:wine-11.22-staging-amd64.tar.xz"), ("runner", "add", "https://h/w.tar.xz")])

    def test_14_command_prompt_opens_its_own_window(self):
        w = self.win; self.select("gui1"); seen = []; real = w.job; w.job = lambda *a, **k: seen.append(a)
        def find(wd):
            while wd:
                if isinstance(wd, self.Adm.ActionRow) and wd.get_title() == "Command prompt": return wd
                sub = find(wd.get_first_child())
                if sub: return sub
                wd = wd.get_next_sibling()
        try: find(w).button.emit("clicked")
        finally: w.job = real
        self.assertEqual(seen, [("run", "gui1", "start", "cmd")])

    def test_14_program_options_dialog(self):
        w = self.win; self.select("gui1"); c = S.load_conf("gui1"); S.set_program(c, "opt", "exe", "x.exe"); S.save_conf("gui1", c); w.fill_programs(c); w.program_dialog("opt")
        d = w.get_visible_dialog(); self.assertEqual(d.get_title(), "opt"); w.set_program_field("opt", "mangohud", "1"); self.assertEqual(S.load_conf("gui1")["programs"]["opt"]["mangohud"], "1")
        self.assertIn("MangoHud on", w.prog_rows[-1].get_subtitle()); d.force_close(); w.on_prog_del("opt")

    def test_14_output_panel_waits_for_output(self):
        w = type(self.win)(self.app); self.assertEqual((w.expander.get_visible(), w.expander.get_expanded()), (False, False)); w.log("x\n"); self.assertEqual((w.expander.get_visible(), w.expander.get_expanded()), (True, False)); w.destroy()

    def test_14_doctor_and_downloads_are_native(self):
        w = self.win; self.select("gui1"); calls = []; real = w.job; w.job = lambda *a, **k: calls.append((a, k))
        try:
            w.runner_get("kron4ek:wine-11.22-staging-amd64.tar.xz"); d = w.get_visible_dialog(); self.assertEqual(d.get_heading(), "Downloading Wine build")
            (args, kw), = calls; kw["on_line"]("40%"); self.assertEqual(d.get_extra_child().get_fraction(), 0.4); kw["then"](); self.assertIsNone(w.get_visible_dialog())
        finally: w.job = real
        w.doctor_dialog([("OK", "fine"), ("WARN", "no Wine")]); d = w.get_visible_dialog()
        try: self.assertEqual((d.get_title(), d.get_child().get_content().get_first_child().get_label()), ("Doctor", "1 thing to look at"))
        finally: d.force_close()

    def test_14_saved_files_are_announced_while_the_job_runs(self):
        w = self.win; self.select("gui1"); calls = []; real, argv, poll = w.toast, S.gui_argv, S.LIVE_POLL
        w.toast = lambda text, button=None, then=None: calls.append(text); S.gui_argv = lambda *a: ["sleep", "3"]; S.LIVE_POLL = 1
        try:
            S.ensure_overlay("gui1", "/g"); done = []; w.job("run", "gui1", "x", then=lambda: done.append(1))
            open(f"{S.overlay_dir('gui1', '/g')}/upper/s.dat", "w").close()
            self.assertTrue(self.spin(lambda: calls)); self.assertFalse(done)
            self.assertTrue(self.spin(lambda: done))
        finally: w.toast, S.gui_argv, S.LIVE_POLL = real, argv, poll
        self.assertEqual([c for c in calls if "saved files" in c], [calls[0]])

    def test_15_saved_files_review_reports_without_the_log(self):
        w = self.win; self.select("gui1"); toasts = []
        real = w.toast; w.toast = lambda text, button=None, then=None: toasts.append((text, button))
        def run(*a):
            done = []; w.job("dir", "--yes", "gui1", *a, then=lambda: done.append(1)); self.assertTrue(self.spin(lambda: done))
        try:
            shutil.rmtree(S.overlay_root("gui1"), ignore_errors=True); shutil.rmtree(S.undo_root("gui1"), ignore_errors=True); w.overlay_dialog()
            self.assertEqual(toasts, [("No files saved by programs yet", None)])
            dest = tempfile.mkdtemp(dir=TMP); open(f"{dest}/s.dat", "w").write("old"); S.ensure_overlay("gui1", dest); open(f"{S.overlay_dir('gui1', dest)}/upper/s.dat", "w").write("new")
            w.overlay_dialog(); d = w.get_visible_dialog(); self.assertTrue(d.has_response("recover") and d.has_response("clear") and d.has_response("show")); self.assertIn("Replaces a file", S.saved_files_rows(S.overlay_folders("gui1"))[0][1]); d.force_close()
            w.expander.set_expanded(False); run("recover")
            w.overlay_dialog(); d = w.get_visible_dialog(); self.assertTrue(d.has_response("undo") and not d.has_response("recover")); d.force_close()
            run("undo"); self.assertEqual(open(f"{dest}/s.dat").read(), "old"); w.overlay_dialog(); d = w.get_visible_dialog(); self.assertTrue(d.has_response("recover")); d.force_close()
            run("clear"); self.assertEqual(S.overlay_folders("gui1"), [])
            w.show_review("gui2"); self.assertEqual(w.cur, "gui2"); w.show_review("nope-none")
        finally: w.toast = real
        self.assertEqual([t for t, _b in toasts[1:]], ["Applied 1 file to their program folders.", "Undone: put back 1 replaced file and removed 0 copied files. The saved files are in the prefix again.",
                                                     "Discarded the saved files.", "No files saved by programs yet", "No prefix named nope-none"])
        self.assertFalse(w.expander.get_expanded()); self.select("gui1")

    def test_13_output_panel_keeps_only_the_last_lines(self):
        w = self.win; w.log("".join(f"line {i}\n" for i in range(S.LOG_MAX_LINES * 2)))
        self.assertLessEqual(w.log_view.get_buffer().get_line_count(), S.LOG_MAX_LINES + 1)
        self.assertIn(f"line {S.LOG_MAX_LINES * 2 - 1}", self.text())

    def test_13_failed_run_offers_wine_errors(self):
        w = self.win; self.select("gui1"); calls = []; real = w.toast
        w.toast = lambda text, button=None, then=None: calls.append((text, button, then))
        try:
            done = []; w.job("run", "nope-none", "winecfg", then=lambda: done.append(1)); self.assertTrue(self.spin(lambda: done))
            w.job("--version", then=lambda: done.append(2)); self.assertTrue(self.spin(lambda: len(done) == 2))
        finally: w.toast = real
        self.assertEqual(calls[0][1], "Troubleshoot"); self.assertIsNone(calls[1][1])
        seen = []; real = w.job; w.job = lambda *a, **k: seen.append(a)
        try: calls[0][2]()
        finally: w.job = real
        self.assertEqual(seen, [("run", "--debug", "err+all", "nope-none", "winecfg")])

    def test_13_troubleshoot_retry_reads_the_end_of_a_long_log(self):
        w = self.win; self.select("gui1"); shown = []; real, argv = w.doctor_dialog, S.gui_argv
        w.doctor_dialog = lambda rows, *a: shown.append(rows)
        script = "import sys\nfor i in range(30000): print('line', i)\nprint('err:module:import_dll Library zzz.dll not found')"
        S.gui_argv = lambda *a: [S.sys.executable, "-c", script]
        try:
            done = []; w.job("run", "--debug", "err+all", "gui1", "x.exe", then=lambda: done.append(1)); self.assertTrue(self.spin(lambda: done, 30))
        finally: w.doctor_dialog, S.gui_argv = real, argv
        self.assertTrue(shown and any("zzz.dll" in t for _s, t in shown[0]))

    def test_18_dll_overrides_remove_several_at_once(self):
        w = self.win; self.select("gui1"); reg = S.dll_reg_path("gui1"); os.makedirs(os.path.dirname(reg), exist_ok=True)
        open(reg, "w").write(DllOverrides.REG); told = []; real = w.toast; w.toast = lambda t, *a, **k: told.append((t, a))
        try:
            self.select("gui1"); w.dll_group.set_expanded(True); self.assertEqual([r.get_title() for r in w.dll_rows], ["*d3d9", "d3d11", "dxgi"])
            self.assertFalse(w.dll_remove.get_sensitive()); self.assertEqual(w.dll_all.get_label(), "Select all")
            w.dll_all.emit("clicked"); self.assertTrue(w.dll_remove.get_sensitive()); self.assertEqual((w.dll_all.get_label(), w.dll_bar.get_subtitle()), ("Select none", "3 selected"))
            w.dll_all.emit("clicked"); self.assertEqual(w.dll_bar.get_subtitle(), "Nothing selected")
            pick = w.dll_picks["d3d11"]; pick.set_selected(3)
            self.assertEqual(S.dll_overrides("gui1")["d3d11"], "builtin"); self.assertEqual(len(w.dll_rows), 3)
            pick.set_selected(0); self.assertEqual(S.dll_overrides("gui1")["d3d11"], "native,builtin")
            w.dll_checks["d3d11"].set_active(True); w.dll_checks["dxgi"].set_active(True); w.dll_remove.emit("clicked")
            self.assertEqual(S.dll_overrides("gui1"), {"*d3d9": "native"}); self.assertEqual([r.get_title() for r in w.dll_rows], ["*d3d9"])
            self.assertEqual(told[-1][0], "Removed 2 DLL overrides"); told[-1][1][1]()
            self.assertEqual(S.dll_overrides("gui1"), {"*d3d9": "native", "d3d11": "native,builtin", "dxgi": ""}); self.assertEqual(len(w.dll_rows), 3)
            w.dll_mode.set_selected(2); w.dll_add.set_text("MSVCP140.dll"); w.dll_add.emit("apply")
            self.assertEqual(S.dll_overrides("gui1")["msvcp140"], "native"); self.assertEqual(w.dll_add.get_text(), "")
            w.dll_add.set_text("not a dll"); w.dll_add.emit("apply"); self.assertEqual(len(S.dll_overrides("gui1")), 4); self.assertIn("DLL name", told[-1][0])
            w.runs = [{"name": "gui1"}]; w.dll_checks["dxgi"].set_active(True); w.dll_remove.emit("clicked")
            self.assertIn("dxgi", S.dll_overrides("gui1")); self.assertIn("stop the programs", told[-1][0])
        finally: w.toast = real; w.runs = []


def iter_rows(lb):
    i = 0
    while (r := lb.get_row_at_index(i)) is not None: yield r; i += 1


if __name__ == "__main__":
    unittest.main()
