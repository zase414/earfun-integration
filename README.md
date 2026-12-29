# earfun-integration

KDE Plasma controls for **EarFun Clip 2** earbuds: battery for each bud and the case, game mode, LDAC, EQ presets and a custom 10-band equalizer, from the system tray, KRunner, global shortcuts or a terminal. Game mode can also switch on by itself while a game runs (Feral GameMode).

> Hobby project. Not affiliated with, endorsed by or supported by EarFun. "EarFun" is a trademark of its owner and is used here only to say which earbuds this works with. It talks to the earbuds over an undocumented protocol: use at your own risk.

## Needs

- Linux with BlueZ, the earbuds paired
- KDE Plasma 6 (tested on 6.8, Fedora 44)
- Python 3.10+ with `python3-dbus` and `python3-gobject` (Fedora; on Debian/Ubuntu: `python3-dbus python3-gi`)
- Optional: `gamemode`, for automatic game mode

The terminal tool (`bin/earfun`) also works without KDE. With only Python and no `python3-dbus`, set `EARFUN_MAC` to the earbuds' address, since it can't look them up in BlueZ.

## Use

```sh
git clone <this repo> ~/.local/share/earfun-integration
cd ~/.local/share/earfun-integration
./manage install    # symlinks into ~/.local, starts a systemd user service
./manage uninstall  # removes all of it again
```

On a first install the tray widget shows up after the next login (`./manage preview` opens it in a window meanwhile). After editing the widget, `./manage reload` reloads it in the tray without restarting Plasma.

Then: the tray icon, Alt+Space `earfun`, Meta+Alt+G toggles game mode (rebind in System Settings > Shortcuts), or `earfun status` (with `~/.local/bin` on your `PATH`). Settings, all optional, go in `earfun.conf` next to `manage` (see `earfun/config.py`).

Protocol notes from PairFree's `docs/earfun/PROTOCOL.md`.

## License

MIT No Attribution ([LICENSE](LICENSE)).
