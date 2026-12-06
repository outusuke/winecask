#| 10_tables: Declarative policy: profiles, blocked system calls, which host variables reach Wine, the settings schema. Data only.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

# What each kind of run is given. net: True / False, or "conf" = the prefix's net setting. input: game controllers and keyboards via /dev/input.
PROFILES = {
    "install": {"ntsync": True, "input": False, "net": False, "doc": "installers and first start: no controllers, no network unless --net"},
    "run":     {"ntsync": True, "input": True,  "net": "conf", "doc": "playing: controllers on, network as the prefix's net setting says"},
    "tricks":  {"ntsync": True, "input": False, "net": True,  "doc": "winetricks: needs the network to download"},
}

# System calls the sandboxed program may not make (they fail with EPERM). Columns: x86_64, aarch64, i386.
BASE_SYSCALLS = {
    "kexec_load": (246, 104, 283), "kexec_file_load": (320, 294, None), "perf_event_open": (298, 241, 336), "bpf": (321, 280, 357),
    "syslog": (103, 116, 103), "uselib": (134, None, 86), "acct": (163, 89, 51), "quotactl": (179, 60, 131),
    "add_key": (248, 217, 286), "keyctl": (250, 219, 288), "request_key": (249, 218, 287),
    "open_by_handle_at": (304, 265, 342), "name_to_handle_at": (303, 264, 341),
}
# Blocked too, but a prefix may allow them one by one (allow_syscall=NAME; io_uring stands for its three calls).
EXTRA_SYSCALLS = {
    "userfaultfd": (323, 282, 374), "process_vm_readv": (310, 270, 347), "process_vm_writev": (311, 271, 348), "kcmp": (312, 272, 349), "pidfd_getfd": (438, 438, 438),
    "mbind": (237, 235, 274), "get_mempolicy": (239, 236, 275), "set_mempolicy": (238, 237, 276), "migrate_pages": (256, 238, 294), "move_pages": (279, 239, 317),
    "io_uring_setup": (425, 425, 425), "io_uring_enter": (426, 426, 426), "io_uring_register": (427, 427, 427),
    "open_tree": (428, 428, 428), "move_mount": (429, 429, 429), "fsopen": (430, 430, 430), "fsconfig": (431, 431, 431), "fsmount": (432, 432, 432), "fspick": (433, 433, 433), "mount_setattr": (442, 442, 442),
}
ALLOW_GROUPS = {"io_uring": ("io_uring_setup", "io_uring_enter", "io_uring_register")}
# Only these socket families may be created (64-bit calls and the i386 'socket' call): unix, inet, inet6, netlink. Wine needs nothing else.
SOCKET_FAMILIES = (1, 2, 10, 16)
# Machine -> (audit arch, column in the tables above, number of the 'socket' call). i386 code on x86_64 is allowed unless compat32=0.
ARCHES = {"x86_64": (0xC000003E, 0, 41), "aarch64": (0xC00000B7, 1, 198)}
COMPAT32 = {"x86_64": (0x40000003, 2, 359)}

# Host variables that reach the program (they only tune Wine, DXVK, VKD3D, Proton shims, Mesa/NVIDIA offload and the overlay; no paths to the home, no tokens).
PASS_NAMES = ("WINEDEBUG", "WINEESYNC", "WINEFSYNC", "WINENTSYNC", "WINE_LARGE_ADDRESS_AWARE", "WINE_CPU_TOPOLOGY", "STAGING_SHARED_MEMORY", "STAGING_WRITECOPY",
              "MANGOHUD", "ENABLE_VKBASALT", "mesa_glthread", "DRI_PRIME", "LIBGL_ALWAYS_SOFTWARE", "VK_ICD_FILENAMES", "VK_DRIVER_FILES", "SDL_GAMECONTROLLERCONFIG",
              "SDL_JOYSTICK_HIDAPI", "SDL_VIDEODRIVER")
PASS_PREFIXES = ("DXVK_", "VKD3D_", "PROTON_", "MANGOHUD_", "__GL_", "__NV_", "__VK_", "__GLX_", "RADV_", "MESA_")
# Host variables that always reach the program, for language and terminal.
ENV_KEEP = ("LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "LC_MESSAGES", "LC_TIME", "LC_NUMERIC", "LC_COLLATE", "LC_MONETARY", "TERM", "COLORTERM", "TZ", "XDG_CURRENT_DESKTOP")
# winecask decides these itself; neither the host nor the setenv setting can change them.
ENV_DENY = ("HOME", "USER", "LOGNAME", "PATH", "XDG_RUNTIME_DIR", "WINEPREFIX", "WINESERVER", "WINELOADER", "WINEDLLPATH", "WINE", "WINEARCH", "LD_PRELOAD", "LD_LIBRARY_PATH", "WINECASK_ACTIVE")
GAMEMODE_NAME = "com.feralinteractive.GameMode"
WINE_DEBUG_DEFAULT = "-all"                      # Wine's own logging costs frame time; set WINEDEBUG to get it back
DLL_OVERRIDES_DEFAULT = "winemenubuilder.exe=d;winedbg.exe=d"  # no menu entries (they'd only land in the private home); a crash just ends, no Wine debugger

# Files and folders of the host the program never sees (the home is hidden anyway; these are outside it).
HIDE_DIRS = ("/mnt", "/media", "/srv", "/root", "/var/tmp", "/var/log", "/var/mail", "/var/spool/mail", "/var/lib/docker", "/var/lib/machines")
HIDE_FILES = ("/etc/shadow", "/etc/shadow-", "/etc/gshadow", "/etc/sudoers", "/etc/ssh/ssh_host_*_key", "/etc/ssl/private/*")
HIDE_SYS = "/sys/devices/virtual/dmi/id"       # serial numbers of the machine

# Prefix settings (key=value files in ~/.config/winecask/NAME.conf).
SCALARS = {"net": True, "gpu": True, "sound": True, "hidraw": False, "usb": False, "compat32": True, "webcam": False, "print": False, "dir": False, "dxvk": False, "vkd3d": False, "mangohud": False, "gamemode": False}
LISTS = ("share", "share_ro", "allow_syscall", "setenv")
SYNC_MODES = ("auto", "ntsync", "esync", "fsync", "off")
WINVERS = ("win11", "win10", "win81", "win8", "win7", "vista", "win2008r2", "win2008", "win2003", "winxp", "win2k", "winme", "win98", "win95", "nt40")
# '#' is left out of the free-text values below: it starts a comment in the settings file.
WORKDIR_RE = r"(?:~?/[^\n#]*|~)?"
TEXTS = {"runner": r"[^\n]*", "dll_overrides": r"[A-Za-z0-9_.,=;*-]*", "display": r"auto|wayland|x11|both", "sync": "|".join(SYNC_MODES),
         "winedebug": r"[A-Za-z0-9_,+-]*", "winver": f"(?:{'|'.join(WINVERS)})?", "workdir": WORKDIR_RE, "pre_launch": r"[^\n#]*"}
TEXT_DEFAULTS = {"display": "auto", "sync": "auto"}
TEXT_HINTS = {"display": "auto, wayland, x11 or both", "sync": ", ".join(SYNC_MODES), "winver": ", ".join(WINVERS), "workdir": "an absolute path, or ~/ for the private home"}
# sync=esync|fsync|off also keep /dev/ntsync out of the sandbox: Wine 11 uses ntsync whenever the device is reachable, with no variable to turn it off.
SYNC_ENV = {"ntsync": {"WINEESYNC": "0", "WINEFSYNC": "0"}, "esync": {"WINEESYNC": "1", "WINEFSYNC": "0"},
            "fsync": {"WINEESYNC": "0", "WINEFSYNC": "1"}, "off": {"WINEESYNC": "0", "WINEFSYNC": "0"}}
SYNC_DEVICE = ("auto", "ntsync")
DXVK_DLLS = ("d3d9", "d3d10core", "d3d11", "dxgi")
VKD3D_DLLS = ("d3d12", "d3d12core")
# Saved programs (program.NAME.FIELD=value lines of the settings file). Their list fields add to the prefix's list (env is setenv).
PROGRAM_LISTS = {"env": "setenv", "share": "share", "share_ro": "share_ro"}
PROGRAM_SWITCHES = ("dxvk", "vkd3d", "mangohud", "gamemode")
PROGRAM_PERMISSIONS = ("net", "gpu", "sound", "hidraw", "usb", "webcam", "print")     # kept apart from the switches: Bottles has no such settings
PROGRAM_CHOICES = {"display": r"(?:auto|wayland|x11|both)?", "sync": f"(?:{'|'.join(SYNC_MODES)})?", "winver": TEXTS["winver"], "winedebug": TEXTS["winedebug"]}
PROGRAM_CATEGORIES = {"other": "", "game": "Game", "utility": "Utility", "office": "Office", "graphics": "Graphics", "audiovideo": "AudioVideo", "development": "Development", "network": "Network", "education": "Education", "system": "System"}
PROGRAM_TEXTS = {"exe": r"[^\n#]+", "args": r"[^\n#]*", "workdir": WORKDIR_RE, "dir": r"[01]?", **{k: r"[01]?" for k in PROGRAM_SWITCHES + PROGRAM_PERMISSIONS}, **PROGRAM_CHOICES, "category": f"(?:{'|'.join(PROGRAM_CATEGORIES)})?"}
# Per-run flags of run and launch: (switches, flags with a value, flags that may repeat).
RUN_FLAGS = (("--net", "--no-net", "--dry-run", "--dir", "--no-dir", "--no-wait", "--no-pre"), ("--sync", "--dxvk", "--vkd3d", "--mangohud", "--gamemode", "--debug"), ("--env",))
OVERRIDE_KEYS = {"--sync": "sync", "--dxvk": "dxvk", "--vkd3d": "vkd3d", "--mangohud": "mangohud", "--gamemode": "gamemode", "--debug": "winedebug"}
SETTINGS_HELP = {
    "net": "0/1: network while playing, on by default (installs have none, winetricks has it)",
    "gpu": "0/1: GPU devices (/dev/dri, NVIDIA)",
    "sound": "0/1: PipeWire / PulseAudio sockets",
    "hidraw": "0/1: /dev/hidraw* for pads that Wine reads raw (PlayStation, Switch...). Also exposes raw keyboards: only for games you trust",
    "usb": "0/1: /dev/bus/usb (USB devices, dongles). Everything on the bus is reachable",
    "webcam": "0/1: /dev/video* (webcams, capture cards) while playing. Every video device on the machine is reachable",
    "print": "0/1: the CUPS socket (/run/cups/cups.sock) while playing: the program can use your printers and list their jobs",
    "compat32": "0/1: allow 32-bit (i386) code; needed by 32-bit Wine builds and old 32-bit games",
    "dir": "0/1: programs start in their own folder (like --dir on every run). Saves there go to this prefix and the originals are never changed; the program can read the whole folder",
    "dxvk": "0/1: DXVK DLL overrides (d3d9, d3d10core, d3d11, dxgi = native,builtin); the DLLs must be in the prefix (winecask tricks NAME dxvk)",
    "vkd3d": "0/1: VKD3D-Proton DLL overrides (d3d12, d3d12core = native,builtin); the DLLs must be in the prefix",
    "mangohud": "0/1: MangoHud overlay while playing (OpenGL and Vulkan games); your MangoHud.conf is used when there is one",
    "gamemode": "0/1: run under Feral GameMode while playing; the program can reach only the GameMode service of your session bus (needs gamemode and xdg-dbus-proxy)",
    "share": "folder shared read-write: winecask set NAME share /games   (a value starting with - removes it)",
    "share_ro": "folder shared read-only",
    "allow_syscall": "let one blocked system call through (userfaultfd, io_uring, mbind...)",
    "setenv": "NAME=value for this prefix",
    "runner": "a name under ~/.local/share/winecask/runners, a folder or a wine binary; empty = wine from PATH",
    "dll_overrides": "WINEDLLOVERRIDES, e.g. d3d11=n,b;winemenubuilder.exe=d",
    "display": "auto (Wayland if there is one, else X11) | wayland | x11 | both",
    "sync": "auto | ntsync | esync | fsync | off; all but auto and ntsync keep /dev/ntsync out of the sandbox",
    "winedebug": "WINEDEBUG, e.g. err+all or +timestamp (empty: -all)",
    "winver": "Windows version Wine reports, set through winecfg before the next run: win11, win10, win7, winxp...",
    "workdir": "where programs start: an absolute path, or ~/ for the private home (it must exist in the sandbox)",
    "pre_launch": "shell command run inside the sandbox before every 'run'; if it fails nothing starts",
}

UNDO_MINUTES = 10                # how long a copy of saved files into a program folder can be undone
LOG_MAX_LINES = 5000             # the Output panel keeps this many lines; a +all debug log would otherwise grow without end
LIVE_POLL = 5                    # seconds between looks at the saved changes of a running program

# Wine builds you can download: short name -> GitHub owner/repo (any other owner/repo works too).
RUNNER_SOURCES = {"kron4ek": "Kron4ek/Wine-Builds", "ge-proton": "GloriousEggroll/proton-ge-custom"}
RUNNER_RELEASES = 12                 # releases per page of the download list
RUNNER_CACHE_SECONDS = 3600          # how long a downloaded list is reused
RUNNER_MAX_BYTES = 3 << 30
RUNNER_ARCHIVE_RE = r"\.(tar\.(xz|gz|bz2)|tgz|txz|tbz2?)$"
WINETRICKS_URL = "https://raw.githubusercontent.com/Winetricks/winetricks/master/src/winetricks"
WINETRICKS_MAX_BYTES = 8 << 20

# Fonts: what "copy host fonts" copies into a prefix, and where it looks.
FONT_FAMILIES = ("DejaVu", "Noto Sans Symbols", "Liberation")
FONT_EXTS = (".ttf", ".otf", ".ttc")
APP_ID = "org.winecask.Gui"
VULKAN_LAYER_DIRS = ("/usr/share/vulkan/implicit_layer.d", "/etc/vulkan/implicit_layer.d", "/usr/local/share/vulkan/implicit_layer.d")
VULKAN_ICD_DIRS = ("/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d", "/usr/local/share/vulkan/icd.d")
FONT_DIRS = ("/usr/share/fonts", "/usr/local/share/fonts", f"{HOME}/.local/share/fonts", f"{HOME}/.fonts")

DLL_VERBS = (("vcruntime140", "vcrun2022"), ("msvcp140", "vcrun2022"), ("api-ms-win-crt", "vcrun2022"), ("msvcr120", "vcrun2013"), ("msvcp120", "vcrun2013"), ("msvcr110", "vcrun2012"),
                 ("msvcp110", "vcrun2012"), ("msvcr100", "vcrun2010"), ("msvcp100", "vcrun2010"), ("msvcr90", "vcrun2008"), ("d3dx9_", "d3dx9"), ("d3dx10", "d3dx10"), ("d3dx11", "d3dx11_43"),
                 ("d3dcompiler_47", "d3dcompiler_47"), ("mscoree", "dotnet48"))

# What the doctor compares against.
HOST_LOADER32 = ("/lib/ld-linux.so.2", "/lib32/ld-linux.so.2", "/usr/lib/ld-linux.so.2", "/usr/lib32/ld-linux.so.2", "/lib/i386-linux-gnu/ld-linux.so.2", "/usr/lib/i386-linux-gnu/ld-linux.so.2")
MAP_COUNT_WANT = 1048576        # vm.max_map_count; some games crash below it
NOFILE_WANT = 524288            # hard open-file limit esync wants
