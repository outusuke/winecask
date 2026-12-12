# winecask

Runs Windows programs with Wine inside a [bubblewrap](https://github.com/containers/bubblewrap) sandbox. Each prefix has its own private home and Wine prefix. One Python file. Needs `bwrap` and a Wine.

```
winecask create witcher
winecask install witcher ~/Downloads/setup.exe   # offline; only that file is visible
winecask tricks witcher vcrun2022 corefonts      # winetricks, with network
winecask run witcher 'C:\Games\Witcher\witcher.exe'
winecask gui
```

## Install

```
sudo install -m755 winecask /usr/local/bin/
```

For your user only: `./winecask self-install` copies it to `~/.local/bin` and adds winecask to the application menu (`--remove` undoes it).

Needs Python 3.8+, `bubblewrap` and a Wine. `winetricks` is optional.

## Usage

`winecask --help` lists every command. `winecask show NAME` prints a prefix's settings and the exact bubblewrap command. `winecask doctor` checks this computer.

`winecask set NAME KEY VALUE` changes a setting, stored in `~/.config/winecask/NAME.conf`. Saved programs, program folders (`--dir`), Wine builds, menu entries and the other commands are in [docs/usage.md](docs/usage.md).

`winecask gui` (or just `winecask`, when a display is available) needs GTK 4 and libadwaita 1.5. On Fedora: `sudo dnf install python3-gobject gtk4 libadwaita`.

![winecask GUI, Programs page](docs/gui.png)

## Sandbox

- Your home is replaced by an empty one per prefix (`~/.local/share/winecask/prefixes/NAME/home`). `/mnt`, `/media`, `/srv`, `/root`, logs and secrets like `/etc/shadow` are blanked. The rest of the system is read-only.
- Own machine id, a clean environment, and a built-in syscall filter. No user namespaces inside.
- Programs you play have network by default (`winecask set NAME net 0` turns it off for a prefix). Installers get none unless `--net` allows it.
- Only your display's X11 cookie is passed, not `.Xauthority`.
- Extra access is opt-in per prefix: `share` / `share_ro` folders, `dir`, `hidraw`, `usb`, `webcam`, `print`, `gamemode`, `allow_syscall`. `winecask show` lists it.
- `--dir` lets a program write to its own folder without changing the original. The program can read the whole folder.

`install` gets no controllers and no network. `tricks` gets network and no controllers. `run` gets controllers and the prefix's `net` setting.

## Limits

- No D-Bus, so no portals or file chooser from inside. To give a program a folder, share it. The one exception is `gamemode`: winecask starts `xdg-dbus-proxy` so the sandbox reaches the [GameMode](https://github.com/FeralInteractive/gamemode) service and nothing else on your session bus (packages `gamemode` and `xdg-dbus-proxy`).
- Wayland access is all-or-nothing. X11 clients are not isolated from each other.
- `runner add` downloads run on the host, outside the sandbox, over https only. The checksum is checked only when the release publishes one.
- No Steam, Proton-only or anti-cheat games.
- DXVK, VKD3D and MangoHud are untested (the development machine has no Vulkan GPU).

This limits what a careless installer or game can reach. It is not a guarantee against determined malware. Don't run programs you know are malicious.

## Develop

`winecask` is generated from `src/`. Edit the fragments, run `python3 build.py`, commit both. CI runs `python3 build.py --check`.

Tests: `python3 test_winecask.py`. The GUI tests need `xvfb-run -a env GSK_RENDERER=cairo`.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
