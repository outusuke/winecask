# winecask usage

Details that `winecask --help` does not cover.

## Program folders

Many programs save next to their exe. `--dir` starts a program in its own folder and lets it write there without changing the original. Writes go to a per-prefix layer (`prefixes/NAME/overlay/`). Nothing is copied. It needs bubblewrap 0.11+ and overlayfs. Otherwise the folder is shared read-only and winecask warns that saves will fail.

Turn it on for one run (`winecask run --dir NAME game.exe`), for a saved program (`program NAME set PROG dir 1`), or for every run of a prefix (`winecask set NAME dir 1`, which also covers Open With). `--no-dir` turns it off for one run. The program can read its whole folder. An exe directly in `~` or `/` is not shared.

```
winecask dir NAME list      # what was saved, and where
winecask dir NAME recover   # copy the saved files into the real folder (what it replaces is kept for 10 minutes)
winecask dir NAME undo      # put the replaced files back and keep the saved files in the prefix again
winecask dir NAME clear     # discard them
```

`show` lists them too. The GUI has a Review button in Settings (list, copy into the folder, discard). `reset` and `remove` delete them.

## Settings

`winecask set NAME KEY VALUE` writes `~/.config/winecask/NAME.conf`. Keys: `runner`, `net`, `gpu`, `sound`, `display`, `hidraw`, `usb`, `webcam`, `print`, `compat32`, `dir`, `dxvk`, `vkd3d`, `mangohud`, `gamemode`, `sync`, `winedebug`, `winver`, `workdir`, `pre_launch`, `dll_overrides`, `share`, `share_ro`, `allow_syscall`, `setenv`. List keys take `-value` to remove.

## Wine builds

`winecask runner add FILE.tar.xz` unpacks a build you downloaded.

`winecask runner available [--all] [kron4ek|ge-proton|owner/repo]` lists downloads from GitHub releases that fit this computer. `--all` shows every file, `--page N` older releases, `--refresh` skips the one-hour cache. If GitHub can't be reached, the last list is shown. `winecask runner add kron4ek:FILE` or `runner add https://…/FILE.tar.xz` downloads and unpacks one.

Downloads run on the host, outside the sandbox, over https only. The checksum is checked when the release publishes one. Otherwise winecask says it is not verified.

Pick the build with `winecask set NAME runner BUILD` or in the GUI (Settings, Wine to use; "System Wine" is the first choice). Proton builds (`files/bin/wine`) work too. `winecask runner remove [--yes] NAME` deletes a build, unless a prefix's `runner` setting uses it (it says which). The GUI has Remove a build in the same row group.

## Saved programs

`program` and `launch` save and start programs. Each saved program can turn DXVK, VKD3D-Proton, MangoHud and GameMode on or off for itself (`program NAME set PROG mangohud 0`, or the gear button in the GUI).

- `program NAME set PROG share /games/saves` or `share_ro` shares a folder with that program only. `-/games/saves` removes it.
- `program NAME set PROG net 1` and the other sandbox switches (`gpu`, `sound`, `hidraw`, `usb`, `webcam`, `print`) do the same for one program. `default` follows the prefix again.
- A saved program can have its own display (wayland, x11), sync, Windows version and WINEDEBUG: `winecask program NAME set PROGRAM display x11`.
- `winecask program NAME import KEY` saves a program that is installed in the prefix. `winecask uninstall NAME` lists the keys.

## Menu entries

`winecask menu NAME PROGRAM` adds a saved program to the application menu (`--remove` undoes it). The GUI has a grid button for it. The entry uses the program's own icon when `wrestool` and `icotool` (the icoutils package) are installed. Otherwise it uses Wine's generic one.

The entry also appears in your file manager's Open With for the file types the prefix's registry says the program opens (Notepad: `.txt`, WordPad: `.rtf`). Run `winecask menu NAME PROGRAM` again after installing something that registers more types. `winecask open NAME PROGRAM FILE` does the same from a terminal. The program can change that one file and nothing beside it.

The entry is listed under Wine unless you set a category: `winecask program NAME set PROGRAM category game` (other, office, graphics, audiovideo, development, network, education, system).

## Other commands

- `env`: per-prefix variables.
- `clone NAME NEW`: copy a prefix with its settings, saved programs and Wine prefix, for example one that already has vcrun2022 and fonts. The copy gets its own machine id. Saved changes of program folders stay behind.
- `fonts`: copy host fonts into the prefix. Many apps ignore system fonts.
- `desktop`: open .exe and .msi files with a prefix.
- `uninstall`: list a prefix's installed programs, or run one's own uninstaller. The GUI has an Uninstall button.
- `ps`: what is running, in which prefix, for how long.
- `stop NAME|--all|--pid PID`: ask the programs to quit, kill what stays.
- `rename NAME NEW`: give a prefix a new name. Its menu entries and icons follow.
- `diagnose`: read a Wine log and list the missing DLLs and system libraries with install commands, the plugins loaded from the program's folder, and the module a crash address falls in:
  `winecask launch --debug +loaddll,err+all NAME PROG > log.txt 2>&1; winecask diagnose log.txt`
- `doctor`: check bubblewrap, ntsync, GPU, Vulkan, MangoHud, GameMode, sound, display, fonts and winetricks. It also lists the system libraries (32-bit and 64-bit) that each Wine build needs but this computer lacks, with the install command, and warns about a prefix whose Wine build is no longer installed.

## GUI

Per prefix: run and install programs (or drop a file on the window), winetricks dependencies, fonts, settings, shared folders and sandbox switches. The Components tab lists the prefix's DLL overrides (what winecfg shows under Libraries): tick several and remove them at once, change how one loads, or add one. Stop the prefix's programs first. Running programs are listed per prefix with a Stop button. Stop all in the header ends everything. The menu's "Check this computer" runs `doctor`.
