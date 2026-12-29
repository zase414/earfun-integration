"""The EarFun Clip 2 control protocol over RFCOMM. Standard library only.

Protocol facts from PairFree's docs/earfun/PROTOCOL.md.
"""
import errno
import socket
import time

VERSION, BATTERY, CASE, CODEC = 0x1010, 0x1014, 0x1018, 0x1024
GAME, QUALITY, MULTIPOINT = 0x2030, 0x2100, 0x2140
SET_GAME, SET_EQ, SET_QUALITY = 0x2035, 0x2095, 0x2105
ON, OFF, LDAC = 2, 1, 4
CODECS = {1: "SBC", 2: "AAC", 7: "LDAC"}

HZ = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
# The only gains EarFun's sliders can produce; list index = slider position + 10.
GAINS = [-6, -5, -4, -3.5, -3, -2.5, -2, -1.5, -1, -0.5, 0,
         0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6]
# Slider positions (-10..10), as in EarFun's app.
PRESETS = {
    "flat": [0] * 10,
    "rock": [4, 5, 2, 0, 0, 1, 2, 3, 3, 2],
    "pop": [3, 4, 0, 0, 0, 0, 2, 3, 3, 3],
    "classical": [-3, -2, -1, 1, 1, 0, 1, 1, 2, 3],
    "jazz": [0, 0, 0, 1, 1, 0, 1, 2, 1, 2],
    "electronic": [1, 2, 0, 0, 2, 0, 2, 4, 6, 4],
    "hip-hop": [2, 4, 0, 0, 3, 2, 1, 7, 0, 0],
    "metal": [0, 2, 0, 2, 3, 0, 2, 4, 6, 7],
    "vocal": [0, 0, 0, 1, 4, 5, 4, 2, 0, 0],
    "bass boost 1": [2, 3, 0, 0, 0, 0, 0, 0, 0, 0],
    "bass boost 2": [3, 6, 0, 0, 0, 0, 0, 0, 0, 0],
    "bass boost 3": [4, 9, 0, 0, 0, 0, 0, 0, 0, 0],
    "bass reducer 1": [-4, -3, -2, 0, 0, 0, 0, 0, 0, 0],
    "treble boost 1": [0, 0, 0, 0, 0, 0, 0, 2, 3, 3],
    "treble boost 2": [0, 0, 0, 0, 0, 0, 0, 3, 6, 6],
    "treble reducer 1": [0, 0, 0, 0, 0, 0, 0, -2, -3, -3],
    # Not EarFun's: fitted to a measurement of the Clip 2 (dhrme.nl, AAC, left bud) to come close
    # to the Harman in-ear 2019 target. Plays about 6 dB quieter. See tools/eq_fit.py.
    "neutral": [10, 10, 2, 3, -6, -1, -10, -10, -10, 0],
}

# Reads PairFree sends on connecting to a Clip 2.
SCAN = {
    "version": VERSION, "battery": BATTERY, "case battery": CASE, "game mode": GAME,
    "codec": CODEC, "multipoint": MULTIPOINT, "prompt volume": 0x2120,
    "volume limit": 0x2320, "auto off": 0x2130, "find": 0x2050, "quality": QUALITY,
    "voice language": 0x2110, "touch actions": 0x2070, "touch off": 0x2060,
    "bass": 0x2340, "manner mode": 0x2350, "game eq": 0x2375, "dac": 0x2390,
    "balance": 0x2330,
}


def frame(cmd, payload=b""):
    checksum = (len(payload) + sum(payload)) & 0xFF
    return (b"\xef" + cmd.to_bytes(2, "big") + bytes([len(payload)]) + payload
            + bytes([checksum, 0xFE]))


def eq_gains(spec):
    """Gains in dB for a preset name or 10 comma/space separated numbers."""
    if spec.lower() in PRESETS:
        return [GAINS[p + 10] for p in PRESETS[spec.lower()]]
    try:
        wanted = [float(x) for x in spec.replace(",", " ").split()]
    except ValueError:
        raise ValueError(f"No preset '{spec}'") from None
    if len(wanted) != 10 or not all(-6 <= g <= 6 for g in wanted):
        raise ValueError("EQ needs a preset or 10 gains from -6 to 6 dB")
    return [min(GAINS, key=lambda s: abs(s - g)) for g in wanted]


def eq_frames(gains):
    """One frame per band: count, band, master, Hz x3, gain x60, Q x4096."""
    def i16(v):
        return int(v).to_bytes(2, "big", signed=True)
    master = -max(0, *gains) * 60
    return [
        frame(SET_EQ, bytes([len(HZ), n]) + i16(master)
              + int(hz * 3).to_bytes(2, "big") + i16(g * 60) + i16(0.7 * 4096))
        for n, (hz, g) in enumerate(zip(HZ, gains), 1)
    ]


def switch(p):
    return None if not p else p[0] == ON


class Buds:
    """One RFCOMM control link. Frames that arrive unasked are kept in `pushed`."""

    def __init__(self, mac, channel=1):
        self.buf = b""
        self.pushed = []
        for attempt in range(8):
            self.sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM,
                                      socket.BTPROTO_RFCOMM)
            self.sock.settimeout(5)
            try:
                self.sock.connect((mac, channel))
                return
            except OSError as e:
                self.sock.close()
                # The kernel keeps the channel busy for a moment after a close.
                if e.errno != errno.EBUSY or attempt == 7:
                    raise
                time.sleep(1)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.sock.close()

    def _next_frame(self):
        while True:
            start = self.buf.find(b"\xef")
            self.buf = self.buf[start:] if start >= 0 else b""
            if len(self.buf) < 4 or len(self.buf) < self.buf[3] + 6:
                return None
            end = self.buf[3] + 6
            payload = self.buf[4:end - 2]
            cmd = int.from_bytes(self.buf[1:3], "big")
            if self.buf[:end] == frame(cmd, payload):
                self.buf = self.buf[end:]
                return cmd, payload
            self.buf = self.buf[1:]

    def _recv(self, timeout):
        """Read what arrives within timeout; False if nothing did."""
        self.sock.settimeout(max(timeout, 0.001))
        try:
            data = self.sock.recv(1024)
        except TimeoutError:
            return False
        if not data:
            raise ConnectionResetError("the buds closed the channel")
        self.buf += data
        return True

    def send(self, data):
        self.sock.sendall(data)
        time.sleep(0.05)

    def read(self, cmd, timeout=1.5):
        """The payload of the answer to a read, or None if the buds stay silent."""
        self.send(frame(cmd))
        deadline = time.monotonic() + timeout
        while True:
            while got := self._next_frame():
                if got[0] == cmd:
                    return got[1]
                self.pushed.append(got)
            left = deadline - time.monotonic()
            if left <= 0 or not self._recv(left):
                return None

    def drain(self, timeout=0.0):
        """Collect frames the buds sent on their own; returns and clears them."""
        while self._recv(timeout):
            timeout = 0
        while got := self._next_frame():
            self.pushed.append(got)
        out, self.pushed = self.pushed, []
        return out


def read_state(b):
    """Everything the buds can report, as a dict (values None when unknown)."""
    version, battery, case = b.read(VERSION), b.read(BATTERY), b.read(CASE)
    game, quality, codec = b.read(GAME), b.read(QUALITY), b.read(CODEC)
    multipoint = b.read(MULTIPOINT)
    state = {
        "firmware": version.decode("ascii", "replace") if version else None,
        "game": switch(game),
        "ldac": None if not quality else bool(quality[0] & LDAC),
        "codec": CODECS.get(codec[0], f"unknown ({codec[0]})") if codec else None,
        "multipoint": switch(multipoint),
        "case": case[0] if case else None,
    }
    state.update(parse_battery(battery))
    return state


def parse_battery(payload):
    if payload and len(payload) == 2:
        return {"left": payload[0], "right": payload[1]}
    return {"left": None, "right": None}


class Refused(Exception):
    """The buds, or EarFun's own rules, don't allow the change."""


def set_game(b, on):
    if on:
        q = b.read(QUALITY)
        if q and q[0] & LDAC:
            raise Refused("LDAC is on, and EarFun doesn't allow game mode with it. "
                          "Turn LDAC off first (the buds restart).")
    b.send(frame(SET_GAME, bytes([ON if on else OFF])))
    time.sleep(0.5)
    now = switch(b.read(GAME))
    if now != on:
        raise Refused("The buds did not confirm the change.")
    return now


def set_ldac(b, on):
    """The buds restart after this, so the link drops."""
    if on and switch(b.read(MULTIPOINT)):
        raise Refused("Multipoint is on, and it can't be combined with LDAC.")
    b.send(frame(SET_QUALITY, bytes([LDAC if on else 0])))
    time.sleep(0.3)


def set_eq(b, gains):
    for f in eq_frames(gains):
        b.send(f)
    time.sleep(0.3)


def scan(connect, drop):
    """Try every read; yields (cmd, name, result). Reconnects when a read drops the link."""
    for name, cmd in SCAN.items():
        try:
            r = connect().read(cmd)
            result = "no reply" if r is None else r.hex() or "(empty)"
        except OSError as e:
            result = f"LINK DROPPED: {e}"
            drop()
            time.sleep(2)
        yield cmd, name, result
