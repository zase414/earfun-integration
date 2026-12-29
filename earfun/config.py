"""Settings, read from earfun.conf next to this package (optional, git-ignored)."""
import configparser
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "earfun.conf"

DEFAULTS = {
    # Empty: use the paired device whose name starts with "EarFun Clip 2".
    "mac": "",
    "channel": "1",
    # Turn the buds' game mode on while Feral GameMode is active (a game runs).
    "auto_game_mode": "yes",
    # Warn when either bud drops to this % or lower; 0 turns it off.
    "low_battery": "15",
    # Minutes between battery reads while connected.
    "poll_minutes": "5",
    # The "custom" EQ: 10 gains in dB, 31.5 Hz to 16 kHz (the tray's sliders write this).
    "custom_eq": "0,0,0,0,0,0,0,0,0,0",
}


def load():
    cp = configparser.ConfigParser()
    cp.read_dict({"earfun": DEFAULTS})
    cp.read(FILE)
    s = cp["earfun"]
    return {
        "mac": (os.environ.get("EARFUN_MAC") or s["mac"] or find_mac() or "").upper(),
        "channel": int(os.environ.get("EARFUN_CHANNEL", s["channel"])),
        "auto_game_mode": s.getboolean("auto_game_mode"),
        "low_battery": s.getint("low_battery"),
        "poll_minutes": s.getfloat("poll_minutes"),
        "custom_eq": [float(x) for x in s["custom_eq"].replace(",", " ").split()],
    }


def find_mac(name="EarFun Clip 2"):
    """The address of a paired device with that name, asked of BlueZ; None if none."""
    try:
        import dbus
        manager = dbus.Interface(dbus.SystemBus().get_object("org.bluez", "/"),
                                 "org.freedesktop.DBus.ObjectManager")
        found = []
        for ifaces in manager.GetManagedObjects().values():
            dev = ifaces.get("org.bluez.Device1")
            if dev and dev.get("Paired") and str(dev.get("Name", "")).startswith(name):
                found.append((not dev.get("Connected"), str(dev["Address"])))
        return min(found)[1] if found else None  # connected ones first
    except Exception:
        return None


def save(key, value):
    """Write one setting to earfun.conf, keeping the others."""
    cp = configparser.ConfigParser()
    cp.read(FILE)
    if not cp.has_section("earfun"):
        cp.add_section("earfun")
    cp["earfun"][key] = value
    with open(FILE, "w") as f:
        cp.write(f)
