"""earfun: control EarFun Clip 2 earbuds.

  earfun status [--json]
  earfun game on|off|toggle
  earfun ldac on|off               (the buds restart, about 20 s)
  earfun eq flat | PRESET          e.g. earfun eq bass boost 1
  earfun eq custom                 the custom curve saved by the tray
  earfun eq G1,G2,...,G10          dB, -6..6, for 31 63 125 250 500 1k 2k 4k 8k 16k Hz
  earfun presets
  earfun auto on|off               game mode follows Feral GameMode (needs the service)
  earfun scan                      try every read, report which one drops the link
  earfun daemon                    run the service (systemd starts it; see ./manage)

With the service running, commands go through it; without it, straight to the buds.
"""
import json
import sys

from . import config
from . import protocol as p


def service():
    """The running service's D-Bus interface, or None."""
    try:
        import dbus
        bus = dbus.SessionBus()
        if not bus.name_has_owner("io.github.zase414.EarFun"):
            return None
        return dbus.Interface(bus.get_object("io.github.zase414.EarFun", "/io/github/zase414/EarFun"),
                              "io.github.zase414.EarFun")
    except Exception:
        return None


def onoff(v):
    return "?" if v is None else "on" if v else "off"


def show(s):
    if not s.get("connected", True):
        print("earbuds   not connected")
        return
    battery = " ".join(f"{side} {s[k]}%" for side, k in (("L", "left"), ("R", "right"))
                       if s.get(k) is not None) or "?"
    if s.get("case") is not None:
        battery += f"  case {s['case']}%"
    print("firmware ", s.get("firmware") or "?")
    print("battery  ", battery)
    print("game mode", onoff(s.get("game")))
    print("LDAC     ", onoff(s.get("ldac")))
    print("codec now", s.get("codec") or "?")
    if "eq" in s:
        print("EQ       ", s["eq"] or "? (the buds can't report EQ; shows what was last set)")
        print("auto game", onoff(s["auto_game_mode"]),
              "(a game is running)" if s["gaming"] else "")
    for key in ("busy", "error"):
        if s.get(key):
            print(f"{key:9}", s[key])


def direct(args):
    """Talk to the buds without the service."""
    cfg = config.load()
    if not cfg["mac"]:
        raise p.Refused("No paired EarFun Clip 2 found. Pair the earbuds, "
                        "or set EARFUN_MAC or mac in earfun.conf.")

    def buds():
        return p.Buds(cfg["mac"], cfg["channel"])

    match args:
        case ["status", *_]:
            with buds() as b:
                return p.read_state(b)
        case ["game", "on" | "off" | "toggle" as state]:
            with buds() as b:
                on = not p.switch(b.read(p.GAME)) if state == "toggle" else state == "on"
                return {"game": p.set_game(b, on)}
        case ["ldac", "on" | "off" as state]:
            with buds() as b:
                p.set_ldac(b, state == "on")
            print(f"LDAC {state} sent; the buds restart, then check 'status'")
        case ["eq", *rest]:
            spec = " ".join(rest)
            if spec.lower() == "custom":
                spec = ",".join(f"{g:g}" for g in cfg["custom_eq"])
            gains = p.eq_gains(spec)
            with buds() as b:
                p.set_eq(b, gains)
            print("sent", " ".join(f"{g:+g}" if g else "0" for g in gains), "dB")
        case ["scan"]:
            holder = []

            def connect():
                if not holder:
                    holder.append(buds())
                return holder[0]

            def drop():
                if holder:
                    holder.pop().close()
            for cmd, name, result in p.scan(connect, drop):
                print(f"{cmd:04x} {name:15} {result}")
            drop()


def via_service(svc, args):
    match args:
        case ["status", *_]:
            return json.loads(svc.GetState())
        case ["game", "on" | "off" | "toggle" as state]:
            on = not json.loads(svc.GetState())["game"] if state == "toggle" else state == "on"
            return json.loads(svc.SetGameMode(on, timeout=30))
        case ["ldac", "on" | "off" as state]:
            svc.SetLdac(state == "on", timeout=30)
            print(f"LDAC {state} sent; the buds restart, then check 'status'")
        case ["eq", *rest]:
            s = json.loads(svc.SetEq(" ".join(rest), timeout=30))
            print("EQ", s["eq"])
        case ["auto", "on" | "off" as state]:
            s = json.loads(svc.SetAutoGameMode(state == "on"))
            print("auto game mode", onoff(s["auto_game_mode"]))
        case ["scan"]:
            for cmd, name, result in svc.Scan(timeout=120):
                print(f"{int(cmd):04x} {name:15} {result}")


def main(args=None):
    args = sys.argv[1:] if args is None else args
    match args:
        case ["daemon"]:
            from . import daemon
            return daemon.main()
        case ["presets"]:
            print("\n".join(p.PRESETS))
            return
        case ["status"] | ["status", "--json"] | ["game", "on" | "off" | "toggle"] \
                | ["ldac", "on" | "off"] | ["auto", "on" | "off"] | ["scan"]:
            pass
        case ["eq", _, *_]:
            pass
        case _:
            sys.exit(__doc__)

    svc = service()
    try:
        if svc:
            result = via_service(svc, args)
        elif args[0] == "auto":
            sys.exit("Automatic game mode needs the service: ./manage install")
        else:
            result = direct(args)
    except (p.Refused, ValueError) as e:
        sys.exit(str(e))
    except OSError as e:
        sys.exit(f"Bluetooth error: {e}\nIs PairFree or the EarFun app still open?")
    except Exception as e:  # dbus.DBusException, without importing dbus here
        if type(e).__name__ != "DBusException":
            raise
        sys.exit(e.get_dbus_message())

    if args[0] == "status":
        if args[-1] == "--json":
            print(json.dumps(result))
        else:
            show(result)
    elif args[0] == "game":
        print("game mode", onoff(result["game"]))
