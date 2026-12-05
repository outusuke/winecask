# winecask

Run Windows programs with Wine inside a [bubblewrap](https://github.com/containers/bubblewrap) sandbox. Each program gets its own private home and Wine prefix. One Python file; needs `bwrap` and a Wine.

```
winecask create witcher
winecask install witcher ~/Downloads/setup.exe   # offline; only that file is visible
winecask tricks witcher vcrun2022 corefonts      # winetricks, with network
winecask run witcher 'C:\Games\Witcher\witcher.exe'
winecask gui
```

`winecask --help` lists every command. `winecask show NAME` prints a prefix's settings and the exact bubblewrap command. `winecask doctor` checks this computer, and warns about a prefix whose Wine build is no longer installed. `winecask rename NAME NEW` gives a prefix a new name; its menu entries and icons follow.

## Sandbox

- Your home is replaced by an empty one per prefix (`~/.local/share/winecask/prefixes/NAME/home`). `/mnt`, `/media`, `/srv`, `/root`, logs and secrets like `/etc/shadow` are blanked; the rest of the system is read-only.
- Own machine id, a clean environment, and a built-in syscall filter. No user namespaces inside.
- Programs you play have network by default (`winecask set NAME net 0` turns it off for a prefix); installers get none unless `--net` allows it.
- Only your display's X11 cookie is passed, not `.Xauthority`.
- Extra access is opt-in per prefix: `share` / `share_ro` folders, `dir`, `hidraw`, `usb`, `webcam`, `print`, `gamemode`, `allow_syscall`. `winecask show` lists it.

`install` gets no controllers and no network, `tricks` gets network and no controllers, `run` gets controllers and the prefix's `net` setting.

## Program folders

Many programs save next to their exe. `--dir` starts a program in its own folder and lets it write there without changing the original: writes go to a per-prefix layer (`prefixes/NAME/overlay/`), nothing is copied. It needs bubblewrap 0.11+ and overlayfs; otherwise the folder is shared read-only and winecask warns that saves will fail.

Turn it on for one run (`winecask run --dir NAME game.exe`), for a saved program (`program NAME set PROG dir 1`), or for every run of a prefix (`winecask set NAME dir 1`, which also covers Open With). `--no-dir` turns it off for one run. The program can read its whole folder; an exe directly in `~` or `/` is not shared.

```
winecask dir NAME list      # what was saved, and where
winecask dir NAME recover   # copy the saved files into the real folder (what it replaces is kept for 10 minutes)
winecask dir NAME undo      # put the replaced files back and keep the saved files in the prefix again
winecask dir NAME clear     # discard them
```

`show` lists them too, the GUI has a Review button in Settings (list, copy into the folder, discard), and `reset` and `remove` delete them.

## Settings

`winecask set NAME KEY VALUE` writes `~/.config/winecask/NAME.conf`. Keys: `runner`, `net`, `gpu`, `sound`, `display`, `hidraw`, `usb`, `webcam`, `print`, `compat32`, `dir`, `dxvk`, `vkd3d`, `mangohud`, `gamemode`, `sync`, `winedebug`, `winver`, `workdir`, `pre_launch`, `dll_overrides`, `share`, `share_ro`, `allow_syscall`, `setenv`. List keys take `-value` to remove.

Wine builds: `winecask runner add FILE.tar.xz` unpacks a build you downloaded. `winecask runner available [--all] [kron4ek|ge-proton|owner/repo]` lists downloads from GitHub releases that fit this computer (`--all`: every file, `--page N`: older releases, `--refresh`: skip the one-hour cache; if GitHub can't be reached the last list is shown); `winecask runner add kron4ek:FILE` or `runner add https://…/FILE.tar.xz` downloads and unpacks one. Downloads run on the host, outside the sandbox, over https only; the checksum is checked when the release publishes one, otherwise winecask says it is not verified. Pick the build with `winecask set NAME runner BUILD` or in the GUI (Settings, Wine to use; "System Wine" is the first choice). Proton builds (`files/bin/wine`) work too. `winecask runner remove [--yes] NAME` deletes a build, unless a prefix's `runner` setting uses it (it says which); the GUI has Remove a build in the same row group.

Other commands: `env` (per-prefix variables), `program` and `launch` (saved programs; each can turn DXVK, VKD3D-Proton, MangoHud and GameMode on or off for itself, `program NAME set PROG mangohud 0`, or from the gear button in the GUI; `program NAME set PROG share /games/saves` or `share_ro` shares a folder with that program only, `-/games/saves` removes it; `program NAME set PROG net 1` and the other sandbox switches `gpu`, `sound`, `hidraw`, `usb`, `webcam`, `print` do the same for one program, `default` follows the prefix again), `clone NAME NEW` (copy a prefix with its settings, saved programs and Wine prefix, for example one that already has vcrun2022 and fonts; it gets its own machine id, and saved changes of program folders stay behind), `fonts` (copy host fonts into the prefix; many apps ignore system fonts), `runner` (see below), `desktop` (open .exe/.msi with a prefix), `uninstall` (list a prefix's installed programs, or run one's own uninstaller; the GUI has an Uninstall button), `ps` (what is running, in which prefix, for how long), `stop NAME|--all|--pid PID` (ask the programs to quit, kill what stays), `diagnose` (read a Wine log and list the missing DLLs and system libraries with install commands, the plugins loaded from the program's folder, and the module a crash address falls in: `winecask launch --debug +loaddll,err+all NAME PROG > log.txt 2>&1; winecask diagnose log.txt`), `doctor` (check bubblewrap, the system libraries each Wine build's own files need but this computer lacks (32-bit and 64-bit) with the command to install them,, ntsync, GPU, Vulkan, MangoHud, GameMode, sound, display, fonts, winetricks).

## GUI

`winecask gui` (or just `winecask`, when a display is available) needs GTK 4 and libadwaita 1.5 (Fedora: `sudo dnf install python3-gobject gtk4 libadwaita`). Per prefix: run and install programs (or drop a file on the window), winetricks dependencies, fonts, settings, shared folders and sandbox switches. Running programs are listed per prefix with a Stop button, and Stop all in the header ends everything. The menu's "Check this computer" runs `doctor`.

![winecask GUI, Programs page](docs/gui.png)

## Install

```
sudo install -m755 winecask /usr/local/bin/
```

A saved program can be added to the application menu with `winecask menu NAME PROGRAM` (`--remove` undoes it) or the grid button in the GUI; The entry uses the program's own icon when `wrestool` and `icotool` (the icoutils package) are installed, otherwise Wine's generic one. The entry is listed under Wine unless you set `winecask program NAME set PROGRAM category game` (other, office, graphics, audiovideo, development, network, education, system). `winecask program NAME import KEY` saves a program that is installed in the prefix first (`winecask uninstall NAME` lists the keys). A saved program can have its own display (wayland, x11), sync, Windows version and WINEDEBUG: `winecask program NAME set PROGRAM display x11` (`default` follows the prefix again).

Or for your user only: `./winecask self-install` copies it to `~/.local/bin` and adds winecask to the application menu (`--remove` undoes it).

Needs Python 3.8+, `bubblewrap` and a Wine; `winetricks` is optional.

## Limits

- No D-Bus, so no portals or file chooser from inside; put needed folders in `share`. The one exception is `gamemode`: it runs the program under [GameMode](https://github.com/FeralInteractive/gamemode) and winecask starts `xdg-dbus-proxy` so the sandbox reaches the GameMode service and nothing else on your session bus (packages `gamemode` and `xdg-dbus-proxy`).
- Wayland access is all-or-nothing; X11 clients are not isolated from each other.
- No Steam, Proton or anti-cheat games.
- DXVK, VKD3D and MangoHud (OpenGL and Vulkan) are untested (the development machine has no Vulkan GPU).

This limits what a careless installer or game can reach. It is not a guarantee against determined malware, so don't run programs you know are malicious.

## Develop

`winecask` is generated from `src/`: edit the fragments, run `python3 build.py`, commit both. `python3 build.py --check` runs in CI. Tests: `python3 test_winecask.py`; the GUI tests need `xvfb-run -a env GSK_RENDERER=cairo`.

GPL-3.0-or-later.
