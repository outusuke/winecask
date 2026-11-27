#| 90_main: Entry point.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

USAGE = """winecask create [--runner R] [--no-init] NAME   make a prefix: settings, a private home, a Wine prefix
winecask run [--net|--no-net] [--dir] NAME EXE   play: controllers on, network as the prefix's net setting says
winecask install [--net] [--dir] NAME SETUP      run an installer: no controllers, no network unless --net; the file alone is shared
winecask tricks NAME [VERB...]                   winetricks, with network (no verb: its window)
winecask desktop [--default] [--remove] NAME     menu entry + .exe/.msi handler (opens files with 'run NAME')
winecask gui                                     window (GTK 4 / libadwaita): prefixes, run, install, settings
winecask shell [--profile P] NAME                a shell inside the sandbox, to look around
winecask set NAME KEY VALUE                      net, gpu, sound, display, hidraw, usb, compat32, runner, dll_overrides, share, share_ro, allow_syscall, setenv
winecask show [--profile P] NAME                 settings and the bubblewrap command that would run
winecask list | reset NAME | remove NAME         prefixes; reset deletes the Wine prefix, remove forgets it too
winecask runner list | add ARCHIVE [NAME]        Wine builds under ~/.local/share/winecask/runners
winecask doctor                                  check bubblewrap, the kernel, limits and tools
--dry-run (create, run, install, tricks, shell) prints the bubblewrap command instead of running it; --no-wait skips waiting for Wine's background processes."""

COMMAND_FUNCS = {"create": cmd_create, "run": cmd_run, "install": cmd_install, "tricks": cmd_tricks, "desktop": cmd_desktop, "gui": cmd_gui, "shell": cmd_shell, "set": cmd_set, "show": cmd_show,
                 "list": cmd_list, "reset": cmd_reset, "remove": cmd_remove, "runner": cmd_runner}


TRICKS_HELP = """
winetricks runs inside the sandbox with network on, on the prefix NAME. Verbs after NAME go to winetricks unchanged.
  winecask tricks NAME                         open the winetricks window (needs zenity or kdialog)
  winecask tricks NAME vcrun2022 corefonts     install runtimes/fonts
  winecask tricks NAME list-installed          what is already there
  winecask tricks NAME list                    categories (winetricks's own list)
  winecask tricks --dry-run NAME dotnet48      show the bubblewrap command only
Needs the winetricks script on PATH (see: winecask doctor)."""


def command_help(cmd):
    lines = [l for l in USAGE.splitlines() if l.startswith(f"winecask {cmd} ") or l.startswith(f"winecask {cmd}\t")]
    return "\n".join(lines or [USAGE]) + (TRICKS_HELP if cmd == "tricks" else "")


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ("-h", "--help", "help"): print(USAGE); return
    if a[0] in ("-V", "--version", "version"): print(f"winecask {VERSION}"); return
    if a[0] == "doctor": sys.exit(doctor())
    if a[0] not in COMMAND_FUNCS: die(f"unknown command '{a[0]}'\n{USAGE}")
    if len(a) == 2 and a[1] in ("-h", "--help", "help"): print(command_help(a[0])); return
    r = COMMAND_FUNCS[a[0]](a[1:])
    if isinstance(r, int) and r: sys.exit(r)


if __name__ == "__main__":
    main()
