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
WINE_DEBUG_DEFAULT = "-all"                      # Wine's own logging costs frame time; set WINEDEBUG to get it back
DLL_OVERRIDES_DEFAULT = "winemenubuilder.exe=d"  # no menu entries or file associations written (they'd only land in the private home)

# Files and folders of the host the program never sees (the home is hidden anyway; these are outside it).
HIDE_DIRS = ("/mnt", "/media", "/srv", "/root", "/var/tmp", "/var/log", "/var/mail", "/var/spool/mail", "/var/lib/docker", "/var/lib/machines")
HIDE_FILES = ("/etc/shadow", "/etc/shadow-", "/etc/gshadow", "/etc/sudoers", "/etc/ssh/ssh_host_*_key", "/etc/ssl/private/*")
HIDE_SYS = "/sys/devices/virtual/dmi/id"       # serial numbers of the machine

# Prefix settings (key=value files in ~/.config/winecask/NAME.conf).
SCALARS = {"net": False, "gpu": True, "sound": True, "hidraw": False, "usb": False, "compat32": True}
LISTS = ("share", "share_ro", "allow_syscall", "setenv")
TEXTS = {"runner": r"[^\n]*", "dll_overrides": r"[A-Za-z0-9_.,=;*-]*", "display": r"auto|wayland|x11|both"}
TEXT_DEFAULTS = {"display": "auto"}
SETTINGS_HELP = {
    "net": "0/1: network while playing (installs have none, winetricks has it)",
    "gpu": "0/1: GPU devices (/dev/dri, NVIDIA)",
    "sound": "0/1: PipeWire / PulseAudio sockets",
    "hidraw": "0/1: /dev/hidraw* for pads that Wine reads raw (PlayStation, Switch...). Also exposes raw keyboards: only for games you trust",
    "usb": "0/1: /dev/bus/usb (USB devices, dongles). Everything on the bus is reachable",
    "compat32": "0/1: allow 32-bit (i386) code; needed by 32-bit Wine builds and old 32-bit games",
    "share": "folder shared read-write: winecask set NAME share /games   (a value starting with - removes it)",
    "share_ro": "folder shared read-only",
    "allow_syscall": "let one blocked system call through (userfaultfd, io_uring, mbind...)",
    "setenv": "NAME=value for this prefix",
    "runner": "a name under ~/.local/share/winecask/runners, a folder or a wine binary; empty = wine from PATH",
    "dll_overrides": "WINEDLLOVERRIDES, e.g. d3d11=n,b;winemenubuilder.exe=d",
    "display": "auto (Wayland if there is one, else X11) | wayland | x11 | both",
}

# What the doctor compares against.
MAP_COUNT_WANT = 1048576        # vm.max_map_count; some games crash below it
NOFILE_WANT = 524288            # hard open-file limit esync wants
