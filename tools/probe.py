"""Find the buds' control channel: python3 tools/probe.py AA:BB:CC:DD:EE:FF

Asks SDP for Serial Port channels, then tries a few known requests on each.
"""
import re, socket, struct, sys, time

mac = sys.argv[1]


def spp_channels(mac):
    """Ask the buds over SDP which RFCOMM channels carry Serial Port."""
    s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
    s.settimeout(5)
    s.connect((mac, 1))
    query = bytes.fromhex("3503191101" "0200" "35050a0000ffff")
    data, cont, tid = b"", b"\0", 1
    while True:
        params = query + cont
        s.send(struct.pack(">BHH", 6, tid, len(params)) + params)
        r = s.recv(4096)
        if r[0] != 7:
            raise OSError(f"SDP error: {r.hex()}")
        n = struct.unpack(">H", r[5:7])[0]
        data += r[7:7 + n]
        cont = r[7 + n:]
        tid += 1
        if cont[:1] in (b"", b"\0"):
            break
    s.close()
    print("SDP:", data.hex())
    return sorted({m[0] for m in re.findall(rb"\x19\x00\x03\x08(.)", data, re.S)})


PROBES = {
    "idle":            b"",
    "earfun version":  bytes.fromhex("ef10100000fe"),
    "earfun gamemode": bytes.fromhex("ef20300000fe"),
    "gaia version":    bytes.fromhex("ff040000000a0309"),
}

channels = spp_channels(mac)
print("SP channels:", channels)
for ch in channels:
    for name, data in PROBES.items():
        s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        s.settimeout(4)
        t = time.monotonic()
        try:
            s.connect((mac, ch))
            t = time.monotonic()
            if data:
                s.send(data)
            r = s.recv(256)
            res = "reply " + r.hex() if r else "CLOSED by buds"
        except TimeoutError:
            res = "stayed open, no reply"
        except OSError as e:
            res = f"error: {e}"
        finally:
            s.close()
        print(f"ch {ch:2} {name:16} {time.monotonic() - t:4.1f}s  {res}")
        time.sleep(2)
