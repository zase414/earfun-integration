"""The earfun service: holds the link to the buds and puts them into Plasma.

  D-Bus     io.github.zase414.EarFun on the session bus (the tray widget and the CLI use it)
  KRunner   /runner, org.kde.krunner1 ("earfun", "game mode", "ldac", "eq rock")
  Shortcuts registered with KDE's kglobalaccel; rebind in System Settings > Shortcuts
  GameMode  game mode follows Feral GameMode while a game runs (auto_game_mode)
  BlueZ     connects when the buds connect, lets go when they leave
"""
import json
import logging
import queue
import threading
import time

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

from . import config
from . import protocol as p

log = logging.getLogger("earfun")

NAME = PATH_IFACE = "io.github.zase414.EarFun"
PATH = "/io/github/zase414/EarFun"
RUNNER_PATH, RUNNER_IFACE = "/runner", "org.kde.krunner1"
GAMEMODE = "com.feralinteractive.GameMode"
PROPS = "org.freedesktop.DBus.Properties"

# Qt key codes, for default shortcuts.
META, ALT, KEY_G = 0x10000000, 0x08000000, 0x47
SHORTCUTS = [
    ("toggle-game", "Toggle earbuds game mode", [META | ALT | KEY_G]),
    ("toggle-ldac", "Toggle earbuds LDAC", []),
    ("next-eq", "Next earbuds EQ preset", []),
    ("show-status", "Show earbuds battery", []),
]


class Error(dbus.exceptions.DBusException):
    _dbus_error_name = "io.github.zase414.EarFun.Error"


class Link(threading.Thread):
    """Owns the RFCOMM socket and runs jobs on it one at a time, off the main loop."""

    def __init__(self, cfg, on_pushed, on_lost):
        super().__init__(daemon=True, name="link")
        self.cfg, self.on_pushed, self.on_lost = cfg, on_pushed, on_lost
        self.jobs = queue.Queue()
        self.buds = None
        self.allowed = False  # BlueZ says the buds are connected

    def submit(self, job, done):
        """Run job(link) here; then done(result, error) on the main loop."""
        self.jobs.put((job, done))

    def drop(self):
        self.jobs.put((None, None))

    def connect(self):
        if not self.allowed:
            raise p.Refused("The earbuds are not connected.")
        if self.buds is None:
            log.info("opening the control channel")
            self.buds = p.Buds(self.cfg["mac"], self.cfg["channel"])
        return self.buds

    def close(self):
        if self.buds:
            log.info("closing the control channel")
            self.buds.close()
            self.buds = None

    def run(self):
        while True:
            try:
                job, done = self.jobs.get(timeout=1)
            except queue.Empty:
                self._listen()
                continue
            if job is None:
                self.close()
                continue
            try:
                result, error = job(self), None
            except Exception as e:  # handed to the caller
                result, error = None, e
                if isinstance(e, OSError):
                    self.close()
            self._listen()
            GLib.idle_add(lambda d=done, r=result, e=error: d(r, e) and False)

    def _listen(self):
        """Pick up frames the buds send unasked (battery changes, touch controls)."""
        if not self.buds:
            return
        try:
            frames = self.buds.drain()
        except OSError as e:
            log.info("control channel lost: %s", e)
            self.close()
            GLib.idle_add(lambda: self.on_lost() and False)
            return
        for cmd, payload in frames:
            GLib.idle_add(lambda c=cmd, d=payload: self.on_pushed(c, d) and False)


class Service(dbus.service.Object):
    def __init__(self, session, system, cfg):
        super().__init__(session, PATH)
        self.session, self.system, self.cfg = session, system, cfg
        self.state = {
            "connected": False, "link": False, "busy": None, "error": None,
            "firmware": None, "left": None, "right": None, "case": None,
            "game": None, "ldac": None, "codec": None, "multipoint": None,
            "eq": None, "eq_gains": None, "custom_eq": cfg["custom_eq"],
            "auto_game_mode": cfg["auto_game_mode"], "gaming": False,
        }
        self.auto_owned = False   # game mode was turned on by a game starting
        self.auto_hold = False    # don't auto-switch again until the next game starts/ends
        self.low_warned = False
        self.notification = 0
        self.link = Link(cfg, self._pushed, self._lost)
        self.link.start()
        self.runner = Runner(self, session)
        self._watch_bluez()
        self._watch_gamemode()
        self._register_shortcuts()
        GLib.timeout_add_seconds(max(60, int(cfg["poll_minutes"] * 60)), self._poll)

    # --- state ---------------------------------------------------------

    def update(self, **changes):
        before = dict(self.state)
        self.state.update(changes)
        if self.state != before:
            self.StateChanged(self.json())
        self._check_battery()

    def json(self):
        return json.dumps(self.state)

    def _check_battery(self):
        limit = self.cfg["low_battery"]
        levels = [v for v in (self.state["left"], self.state["right"]) if v is not None]
        if not limit or not levels or not self.state["connected"]:
            return
        low = min(levels) <= limit
        if low and not self.low_warned:
            self.notify("Earbuds battery low", self.battery_text(), "battery-caution-symbolic")
        self.low_warned = low

    def battery_text(self):
        s = self.state
        parts = [f"{side} {s[key]}%" for side, key in (("L", "left"), ("R", "right"))
                 if s[key] is not None]
        if s["case"] is not None:
            parts.append(f"case {s['case']}%")
        return " · ".join(parts) or "battery unknown"

    # --- actions; done(error or None) runs on the main loop ------------

    def refresh(self, done=None):
        def finished(result, error):
            if error:
                self.update(link=self.link.buds is not None, error=str(error))
            else:
                busy = self.state["busy"]
                self.update(link=True, error=None, busy=None, **result)
                if busy:
                    self.osd("audio-headphones-symbolic", "Earbuds back: " + ("LDAC on" if result["ldac"] else "LDAC off"))
                self._auto_game()
            if done:
                done(error)
        self.link.submit(lambda link: p.read_state(link.connect()), finished)

    def set_game(self, on, done=None, feedback=False, manual=True):
        if manual:
            self.auto_owned, self.auto_hold = False, True

        def finished(result, error):
            if error:
                self.update(error=str(error))
                if feedback:
                    self.notify("Game mode not changed", str(error), "audio-headset-symbolic")
            else:
                self.update(game=result, error=None, link=True)
                if feedback:
                    self.osd("audio-headset-symbolic", "Game mode " + ("on" if result else "off"))
            if done:
                done(error)
        self.link.submit(lambda link: p.set_game(link.connect(), on), finished)

    def set_ldac(self, on, done=None, feedback=False):
        def job(link):
            p.set_ldac(link.connect(), on)
            link.close()  # the buds restart

        def finished(result, error):
            if error:
                self.update(error=str(error))
                if feedback:
                    self.notify("LDAC not changed", str(error), "audio-headphones-symbolic")
            else:
                self.update(ldac=on, error=None, link=False,
                            busy="Restarting to turn LDAC " + ("on" if on else "off"))
                GLib.timeout_add_seconds(60, self._end_busy)
                if feedback:
                    self.osd("audio-headphones-symbolic", self.state["busy"])
            if done:
                done(error)
        self.link.submit(job, finished)

    def set_eq(self, spec, done=None, feedback=False):
        """spec: a preset name, "custom" (the saved custom curve), or 10 gains in dB."""
        spec = spec.strip()
        if spec.lower() == "custom":
            spec = ",".join(f"{g:g}" for g in self.cfg["custom_eq"])
        try:
            gains = p.eq_gains(spec)
        except ValueError as e:
            if done:
                done(e)
            return
        name = spec.lower() if spec.lower() in p.PRESETS else "custom"
        if name == "custom" and gains != self.cfg["custom_eq"]:
            self.cfg["custom_eq"] = gains
            config.save("custom_eq", ",".join(f"{g:g}" for g in gains))

        def finished(result, error):
            if error:
                self.update(error=str(error))
                if feedback:
                    self.notify("EQ not changed", str(error), "view-media-equalizer-symbolic")
            else:
                self.update(eq=name, eq_gains=gains, custom_eq=self.cfg["custom_eq"],
                            error=None, link=True)
                if feedback:
                    self.osd("view-media-equalizer-symbolic", "EQ: " + name)
            if done:
                done(error)
        self.link.submit(lambda link: p.set_eq(link.connect(), gains), finished)

    def next_eq(self, feedback=True):
        names = list(p.PRESETS) + ["custom"]
        current = self.state["eq"]
        nxt = names[(names.index(current) + 1) % len(names)] if current in names else names[0]
        self.set_eq(nxt, feedback=feedback)

    def set_auto_game_mode(self, on):
        config.save("auto_game_mode", "yes" if on else "no")
        self.cfg["auto_game_mode"] = on
        self.update(auto_game_mode=on)
        self.auto_hold = False
        self._auto_game()

    def _end_busy(self):
        if self.state["busy"]:
            self.update(busy=None)
        return False

    def _poll(self):
        if self.state["connected"] and not self.state["busy"]:
            self.refresh()
        return True

    # --- feedback ------------------------------------------------------

    def osd(self, icon, text):
        """The same popup Plasma shows for volume and brightness changes."""
        try:
            obj = self.session.get_object("org.kde.plasmashell", "/org/kde/osdService")
            obj.showText(icon, text, dbus_interface="org.kde.osdService",
                         reply_handler=lambda *a: None,
                         error_handler=lambda e: log.debug("osd: %s", e))
        except dbus.DBusException as e:
            log.debug("osd: %s", e)

    def notify(self, summary, body, icon="audio-headphones-symbolic"):
        def stored(nid):
            self.notification = int(nid)
        try:
            obj = self.session.get_object("org.freedesktop.Notifications",
                                          "/org/freedesktop/Notifications")
            obj.Notify("EarFun Clip 2", dbus.UInt32(self.notification), icon, summary, body,
                       dbus.Array([], signature="s"), dbus.Dictionary({}, signature="sv"), -1,
                       dbus_interface="org.freedesktop.Notifications",
                       reply_handler=stored, error_handler=lambda e: log.debug("notify: %s", e))
        except dbus.DBusException as e:
            log.debug("notify: %s", e)

    # --- BlueZ ---------------------------------------------------------

    def _watch_bluez(self):
        suffix = "/dev_" + self.cfg["mac"].replace(":", "_")

        def changed(iface, props, _invalidated, path=None):
            if iface == "org.bluez.Device1" and path.endswith(suffix) and "Connected" in props:
                self._bluetooth(bool(props["Connected"]))

        self.system.add_signal_receiver(changed, "PropertiesChanged", PROPS, "org.bluez",
                                        path_keyword="path")
        try:
            manager = dbus.Interface(self.system.get_object("org.bluez", "/"),
                                     "org.freedesktop.DBus.ObjectManager")
            for path, ifaces in manager.GetManagedObjects().items():
                dev = ifaces.get("org.bluez.Device1")
                if dev and str(dev.get("Address", "")).upper() == self.cfg["mac"]:
                    self._bluetooth(bool(dev.get("Connected", False)))
        except dbus.DBusException as e:
            log.warning("BlueZ not reachable: %s", e)

    def _bluetooth(self, connected):
        log.info("buds %s", "connected" if connected else "disconnected")
        self.link.allowed = connected
        if connected:
            self.update(connected=True)
            # The buds need a moment before they answer on the control channel.
            GLib.timeout_add_seconds(4, lambda: self.refresh() and False)
        else:
            self.link.drop()
            self.update(connected=False, link=False)

    def _pushed(self, cmd, payload):
        log.debug("pushed %04x %s", cmd, payload.hex())
        if cmd == p.BATTERY:
            self.update(**p.parse_battery(payload))
        elif cmd == p.CASE and payload:
            self.update(case=payload[0])
        elif cmd == p.GAME and payload:
            self.update(game=p.switch(payload))

    def _lost(self):
        self.update(link=False)

    # --- Feral GameMode ------------------------------------------------

    def _watch_gamemode(self):
        def changed(iface, props, _invalidated):
            if iface == GAMEMODE and "ClientCount" in props:
                self._gaming(int(props["ClientCount"]) > 0)

        self.session.add_signal_receiver(changed, "PropertiesChanged", PROPS, GAMEMODE,
                                         "/com/feralinteractive/GameMode")
        try:
            if self.session.name_has_owner(GAMEMODE):
                obj = self.session.get_object(GAMEMODE, "/com/feralinteractive/GameMode")
                self._gaming(int(obj.Get(GAMEMODE, "ClientCount", dbus_interface=PROPS)) > 0)
        except dbus.DBusException as e:
            log.debug("gamemode: %s", e)

    def _gaming(self, gaming):
        if gaming != self.state["gaming"]:
            log.info("GameMode %s", "active" if gaming else "inactive")
            self.auto_hold = False
            self.update(gaming=gaming)
            self._auto_game()

    def _auto_game(self):
        s = self.state
        if self.auto_hold or not s["connected"] or not s["link"] or s["busy"]:
            return
        want = s["gaming"] and s["auto_game_mode"]
        if want and s["game"] is False:
            self.auto_hold = True  # one try per game start
            if s["ldac"]:
                self.notify("Game started", "Earbuds game mode stays off: LDAC is on.", "audio-headset-symbolic")
                return

            def done(error):
                self.auto_owned = error is None
            self.set_game(True, done, feedback=True, manual=False)
        elif not want and self.auto_owned and s["game"]:
            self.auto_hold = True

            def done(error):
                self.auto_owned = False
            self.set_game(False, done, feedback=True, manual=False)

    # --- global shortcuts ----------------------------------------------

    def _register_shortcuts(self):
        try:
            kga = dbus.Interface(self.session.get_object("org.kde.kglobalaccel", "/kglobalaccel"),
                                 "org.kde.KGlobalAccel")
            for action, label, keys in SHORTCUTS:
                ident = dbus.Array(["earfun", action, "EarFun Clip 2", label], signature="s")
                kga.doRegister(ident)
                keys = dbus.Array(keys, signature="i")
                kga.setShortcut(ident, keys, dbus.UInt32(1))  # the default
                kga.setShortcut(ident, keys, dbus.UInt32(2))  # present; keeps what the user set
            component = kga.getComponent("earfun")
        except dbus.DBusException as e:
            log.warning("global shortcuts unavailable: %s", e)
            return
        self.session.add_signal_receiver(self._shortcut, "globalShortcutPressed",
                                         "org.kde.kglobalaccel.Component",
                                         "org.kde.kglobalaccel", component)

    def _shortcut(self, _component, action, _timestamp):
        log.info("shortcut %s", action)
        self.run_action(action)

    def run_action(self, action):
        """Shortcut and KRunner actions, with OSD/notification feedback."""
        s = self.state
        if action == "show-status":
            if s["connected"]:
                self.osd("audio-headphones-symbolic", self.battery_text())
            else:
                self.osd("audio-headphones-symbolic", "Earbuds not connected")
        elif action == "toggle-game":
            self.set_game(not s["game"], feedback=True)
        elif action in ("game-on", "game-off"):
            self.set_game(action == "game-on", feedback=True)
        elif action == "toggle-ldac":
            self.set_ldac(not s["ldac"], feedback=True)
        elif action in ("ldac-on", "ldac-off"):
            self.set_ldac(action == "ldac-on", feedback=True)
        elif action == "next-eq":
            self.next_eq()
        elif action.startswith("eq:"):
            self.set_eq(action[3:], feedback=True)
        elif action == "toggle-auto":
            self.set_auto_game_mode(not s["auto_game_mode"])
            self.osd("audio-headset-symbolic", "Automatic game mode " + ("on" if s["auto_game_mode"] else "off"))

    # --- D-Bus API -----------------------------------------------------

    def _reply(self, ok, err):
        return lambda error: err(Error(str(error))) if error else ok(self.json())

    @dbus.service.signal(PATH_IFACE, signature="s")
    def StateChanged(self, state):
        pass

    @dbus.service.method(PATH_IFACE, out_signature="s")
    def GetState(self):
        return self.json()

    @dbus.service.method(PATH_IFACE, out_signature="as")
    def Presets(self):
        return list(p.PRESETS)

    @dbus.service.method(PATH_IFACE, out_signature="s", async_callbacks=("ok", "err"))
    def Refresh(self, ok, err):
        self.refresh(self._reply(ok, err))

    @dbus.service.method(PATH_IFACE, in_signature="b", out_signature="s",
                         async_callbacks=("ok", "err"))
    def SetGameMode(self, on, ok, err):
        self.set_game(bool(on), self._reply(ok, err))

    @dbus.service.method(PATH_IFACE, in_signature="b", out_signature="s",
                         async_callbacks=("ok", "err"))
    def SetLdac(self, on, ok, err):
        self.set_ldac(bool(on), self._reply(ok, err))

    @dbus.service.method(PATH_IFACE, in_signature="s", out_signature="s",
                         async_callbacks=("ok", "err"))
    def SetEq(self, spec, ok, err):
        self.set_eq(str(spec), self._reply(ok, err))

    @dbus.service.method(PATH_IFACE, in_signature="b", out_signature="s")
    def SetAutoGameMode(self, on):
        self.set_auto_game_mode(bool(on))
        return self.json()

    @dbus.service.method(PATH_IFACE, in_signature="s")
    def Run(self, action):
        """Run a shortcut action by name, with OSD feedback (toggle-game, next-eq, ...)."""
        self.run_action(str(action))

    @dbus.service.method(PATH_IFACE, out_signature="a(qss)", async_callbacks=("ok", "err"))
    def Scan(self, ok, err):
        def job(link):
            return list(p.scan(link.connect, link.close))
        self.link.submit(job, lambda result, error: err(Error(str(error))) if error else ok(result))


class Runner(dbus.service.Object):
    """KRunner (Alt+Space): 'earfun', 'game mode', 'ldac', 'eq rock'."""

    BRAND = ("earfun", "earbuds", "buds")
    HIGH, MODERATE = 70, 50  # KRunner category relevance

    def __init__(self, service, bus):
        super().__init__(bus, RUNNER_PATH)
        self.service = service

    @dbus.service.method(RUNNER_IFACE, out_signature="a(sss)")
    def Actions(self):
        return dbus.Array([], signature="(sss)")

    @dbus.service.method(RUNNER_IFACE, in_signature="s", out_signature="a(sssida{sv})")
    def Match(self, query):
        out = dbus.Array([], signature="(sssida{sv})")
        q = " ".join(str(query).lower().split())
        words = q.split(" ")
        brand = len(words[0]) >= 3 and any(b.startswith(words[0]) for b in self.BRAND)
        rest = " ".join(words[1:]) if brand else q
        cat = self.HIGH if brand else self.MODERATE
        s = self.service.state

        def add(mid, text, sub, icon, relevance=0.9):
            out.append((mid, text, icon, cat, relevance,
                        dbus.Dictionary({"subtext": sub}, signature="sv")))

        def wants(word, min_len=3):
            return rest.startswith(word) or (len(rest) >= min_len and word.startswith(rest)) \
                or (brand and not rest)

        if not s["connected"]:
            if brand:
                add("show-status", "EarFun Clip 2 not connected", "Connect the earbuds first",
                    "audio-headphones-symbolic")
            return out
        if brand and (not rest or wants("status") or wants("battery")):
            add("show-status", "EarFun Clip 2: " + self.service.battery_text(),
                f"game mode {onoff(s['game'])} · LDAC {onoff(s['ldac'])} · {s['codec'] or '?'}",
                "audio-headphones-symbolic", 1.0)
        if wants("game mode", 4) or (brand and wants("game")):
            target = "on" if rest.endswith(" on") else "off" if rest.endswith(" off") \
                else ("off" if s["game"] else "on")
            add(f"game-{target}", f"Turn earbuds game mode {target}",
                "Low latency; not available with LDAC", "audio-headset-symbolic")
            if brand or "auto" in rest:
                add("toggle-auto", f"Turn automatic game mode {'off' if s['auto_game_mode'] else 'on'}",
                    "Game mode follows Feral GameMode while a game runs", "audio-headset-symbolic", 0.6)
        if wants("ldac"):
            target = "on" if rest.endswith(" on") else "off" if rest.endswith(" off") \
                else ("off" if s["ldac"] else "on")
            sub = "The earbuds restart (about 20 s)"
            if target == "on" and s["multipoint"]:
                sub = "Not possible while multipoint is on (turn it off in EarFun's app)"
            add(f"ldac-{target}", f"Turn LDAC {target}", sub, "audio-headphones-symbolic", 0.8)
        if rest.startswith("eq") or (brand and rest and "eq".startswith(rest)):
            name = rest[2:].strip()
            for preset in list(p.PRESETS) + ["custom"]:
                if not name or name in preset:
                    current = " (current)" if preset == s["eq"] else ""
                    add(f"eq:{preset}", f"EQ: {preset}{current}", "Earbuds equalizer preset",
                        "view-media-equalizer-symbolic", 0.85 if preset.startswith(name) else 0.7)
        return out

    @dbus.service.method(RUNNER_IFACE, in_signature="ss")
    def Run(self, match_id, _action_id):
        self.service.run_action(str(match_id))


def onoff(v):
    return "?" if v is None else "on" if v else "off"


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    DBusGMainLoop(set_as_default=True)
    session, system = dbus.SessionBus(), dbus.SystemBus()
    cfg = config.load()
    if not cfg["mac"]:
        # A clean exit, so systemd doesn't keep restarting it.
        log.error("No paired EarFun Clip 2 found. Pair the earbuds, or set mac in "
                  "earfun.conf, then: systemctl --user restart earfun")
        return
    name = dbus.service.BusName(NAME, session, do_not_queue=True)  # noqa: F841 (keeps the name)
    Service(session, system, cfg)
    log.info("running for %s", cfg["mac"])
    GLib.MainLoop().run()
