#| 90_main: Entry point.
#| Layer rule: this fragment may use names from lower-numbered fragments (and its own) only; build.py enforces it.

USAGE = """winecask create [--runner R] [--no-init] NAME   make a prefix: settings, a private home, a Wine prefix
winecask run [options] NAME EXE                  play: controllers on, network as the prefix's net setting says
winecask launch [options] NAME PROGRAM [ARGS]    run a program saved with 'program' (ARGS replace the saved ones)
winecask open [options] NAME PROGRAM [FILE]      a saved program opens a file of yours (the Open With entry of 'menu' does this)
winecask program NAME list | add PROG EXE [ARGS] | set PROG args|workdir|dir|env|share|share_ro VALUE | set PROG net|gpu|sound|hidraw|usb|webcam|print|dxvk|vkd3d|mangohud|gamemode 0|1|default | remove PROG   saved programs of a prefix
winecask dir [--yes] NAME list | recover | clear [FOLDER]   what programs saved in their own folders (--dir): copy it into the real folder, or discard it
winecask clone NAME NEW                          copy a prefix with its settings and saved programs under a new name
winecask fonts NAME [FILE|FAMILY...]             copy font files (or host families like DejaVu) into the prefix; no argument lists them
winecask env NAME [KEY=VALUE | -KEY]             list, add or remove the prefix's environment variables
winecask import [--no-init] BOTTLE|FOLDER|FILE.tar.gz [NAME]   make a prefix from a Bottles bottle (name, folder or full backup) or a Wine prefix folder
winecask export NAME [FILE.tar.gz]               write the prefix as a Bottles full backup that Bottles can import
winecask rename NAME NEW                         give a prefix a new name; its settings, programs and menu entries follow
winecask install [--net] [--dir] NAME SETUP      run an installer: no controllers, no network unless --net; the file alone is shared
winecask uninstall NAME [KEY]                      list installed programs, or run the uninstaller of one (no network, no controllers)
winecask tricks NAME [VERB...]                   winetricks, with network (no verb: its window)
winecask winetricks install | update | remove    keep a private winetricks script, no distro package needed
winecask desktop [--default] [--remove] NAME     menu entry + .exe/.msi handler (opens files with 'run NAME')
winecask menu [--remove] NAME PROGRAM              application menu entry for a saved program
winecask gui                                     window (GTK 4 / libadwaita): prefixes, run, install, settings (no command at all opens it)
winecask self-install [--remove]                 copy winecask to ~/.local/bin and add the window to the application menu
winecask shell [--profile P] NAME                a shell inside the sandbox, to look around
winecask set NAME KEY VALUE                      net, gpu, sound, display, hidraw, usb, webcam, print, compat32, dir, dxvk, vkd3d, mangohud, gamemode, sync, winedebug, winver, workdir, pre_launch, runner, dll_overrides, share, share_ro, allow_syscall, setenv
winecask show [--profile P] NAME                 settings and the bubblewrap command that would run
winecask list | reset NAME | remove NAME         prefixes; reset deletes the Wine prefix, remove forgets it too and moves it to the trash
winecask runner list | available [--all] [--refresh] [--page N] [SOURCE]   Wine builds under ~/.local/share/winecask/runners; available lists downloads for this computer (kron4ek, ge-proton, owner/repo), kept for an hour
winecask runner add ARCHIVE|URL|SOURCE:FILE [NAME]   unpack a Wine build; a link or SOURCE:FILE is downloaded first
winecask runner remove [--yes] NAME              delete a Wine build; refused while a prefix uses it
winecask diagnose [LOGFILE]                       list the DLLs and libraries a Wine log says are missing, plugins and the module of a crash address, with install commands
winecask doctor                                  check bubblewrap, the kernel, limits and tools
--dry-run (create, run, launch, open, install, uninstall, tricks, shell) prints the bubblewrap command instead of running it; --no-wait skips waiting for Wine's background processes."""

COMMAND_FUNCS = {"create": cmd_create, "run": cmd_run, "launch": cmd_launch, "open": cmd_open, "program": cmd_program, "dir": cmd_dir, "env": cmd_env, "clone": cmd_clone, "fonts": cmd_fonts, "import": cmd_import, "export": cmd_export, "install": cmd_install, "tricks": cmd_tricks, "winetricks": cmd_winetricks, "uninstall": cmd_uninstall, "desktop": cmd_desktop, "menu": cmd_menu, "gui": cmd_gui, "self-install": cmd_self_install, "shell": cmd_shell, "ps": cmd_ps, "stop": cmd_stop, "set": cmd_set, "show": cmd_show,
                 "list": cmd_list, "rename": cmd_rename, "reset": cmd_reset, "remove": cmd_remove, "runner": cmd_runner, "diagnose": cmd_diagnose}


TRICKS_HELP = """
winetricks runs inside the sandbox with network on, on the prefix NAME. Verbs after NAME go to winetricks unchanged.
  winecask tricks NAME                         open the winetricks window (needs zenity or kdialog)
  winecask tricks NAME vcrun2022 corefonts     install runtimes/fonts
  winecask tricks NAME list-installed          what is already there
  winecask tricks NAME list                    categories (winetricks's own list)
  winecask tricks --dry-run NAME dotnet48      show the bubblewrap command only
Needs winetricks: winecask winetricks install, or the script on PATH (see: winecask doctor)."""


RUN_HELP = """
options of run, launch and open, for this run only:
  --net | --no-net    network on or off          --dir     start in the program's folder; its saves go to the prefix
  --no-dir            don't, even if dir is set
  --env KEY=VALUE     add a variable (repeat)    --sync M  auto, ntsync, esync, fsync or off
  --dxvk 0|1          DXVK DLL overrides         --vkd3d 0|1   VKD3D-Proton DLL overrides
  --mangohud 0|1      MangoHud overlay           --debug SPEC  WINEDEBUG
  --gamemode 0|1      Feral GameMode
  --no-pre            skip the prefix's pre_launch command
  --no-wait           don't wait for Wine's background processes
The prefix's pre_launch command runs inside the sandbox; if it fails the program is not started."""


def command_help(cmd):
    lines = [l for l in USAGE.splitlines() if l.startswith(f"winecask {cmd} ") or l.startswith(f"winecask {cmd}\t")]
    return "\n".join(lines or [USAGE]) + (TRICKS_HELP if cmd == "tricks" else RUN_HELP if cmd in ("run", "launch", "open") else "")


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")): cmd_gui([]); return
    if not a or a[0] in ("-h", "--help", "help"): print(USAGE); return
    if a[0] in ("-V", "--version", "version"): print(f"winecask {VERSION}"); return
    if a[0] == "doctor": sys.exit(doctor())
    if a[0] not in COMMAND_FUNCS: die(f"unknown command '{a[0]}'\n{USAGE}")
    if len(a) == 2 and a[1] in ("-h", "--help", "help"): print(command_help(a[0])); return
    r = COMMAND_FUNCS[a[0]](a[1:])
    if isinstance(r, int) and r: sys.exit(r)


if __name__ == "__main__":
    main()
