#!/usr/bin/env python3
"""Buzz (Nostr relay chat) channel plugin.

Connects to a Buzz relay over WebSocket, answers NIP-42 AUTH challenges with
a BIP-340-signed kind-22242 event, subscribes to kind-9 chat events tagged
``h`` with the configured channels and publishes replies as signed kind-9
events. secp256k1 / BIP-340 is implemented in pure Python below.
"""
import hashlib
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

CHAT_KIND = 9
AUTH_KIND = 22242

# ------------------------------------------------------------ secp256k1 / BIP-340
P = 2**256 - 2**32 - 977
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
     0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def point_add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0] and a[1] != b[1]:
        return None
    if a == b:
        lam = 3 * a[0] * a[0] * pow(2 * a[1], P - 2, P) % P
    else:
        lam = (b[1] - a[1]) * pow(b[0] - a[0], P - 2, P) % P
    x = (lam * lam - a[0] - b[0]) % P
    return (x, (lam * (a[0] - x) - a[1]) % P)


def point_mul(k, pt=G):
    r = None
    while k:
        if k & 1:
            r = point_add(r, pt)
        pt = point_add(pt, pt)
        k >>= 1
    return r


def lift_x(x):
    if x >= P:
        return None
    y2 = (pow(x, 3, P) + 7) % P
    y = pow(y2, (P + 1) // 4, P)
    if y * y % P != y2:
        return None
    return (x, y if y % 2 == 0 else P - y)


def tagged_hash(tag, msg):
    th = hashlib.sha256(tag.encode()).digest()
    return hashlib.sha256(th + th + msg).digest()


def _i(b):
    return int.from_bytes(b, "big")


def _b(x):
    return x.to_bytes(32, "big")


def pubkey(seckey):
    d = _i(seckey)
    if not 1 <= d < N:
        raise ValueError("secret key out of range")
    return _b(point_mul(d)[0])


def schnorr_sign(msg, seckey, aux=None):
    if aux is None:
        aux = os.urandom(32)
    d0 = _i(seckey)
    if not 1 <= d0 < N:
        raise ValueError("secret key out of range")
    pt = point_mul(d0)
    d = d0 if pt[1] % 2 == 0 else N - d0
    t = _b(d ^ _i(tagged_hash("BIP0340/aux", aux)))
    k0 = _i(tagged_hash("BIP0340/nonce", t + _b(pt[0]) + msg)) % N
    if k0 == 0:
        raise ValueError("nonce is zero")
    r = point_mul(k0)
    k = k0 if r[1] % 2 == 0 else N - k0
    e = _i(tagged_hash("BIP0340/challenge", _b(r[0]) + _b(pt[0]) + msg)) % N
    sig = _b(r[0]) + _b((k + e * d) % N)
    if not schnorr_verify(msg, _b(pt[0]), sig):
        raise ValueError("signature self-check failed")
    return sig


def schnorr_verify(msg, pub, sig):
    if len(pub) != 32 or len(sig) != 64:
        return False
    pt = lift_x(_i(pub))
    r, s = _i(sig[:32]), _i(sig[32:])
    if pt is None or r >= P or s >= N:
        return False
    e = _i(tagged_hash("BIP0340/challenge", sig[:32] + pub + msg)) % N
    rr = point_add(point_mul(s), point_mul(N - e, pt))
    return rr is not None and rr[1] % 2 == 0 and rr[0] == r


# ------------------------------------------------------------ keys / events
_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_GEN = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)


def _polymod(values):
    chk = 1
    for v in values:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for i, g in enumerate(_GEN):
            if (top >> i) & 1:
                chk ^= g
    return chk


def decode_secret(value):
    """Accept a 64-char hex key or a bech32 ``nsec1...`` key; returns 32 bytes."""
    value = value.strip()
    if len(value) == 64:
        return bytes.fromhex(value)
    s = value.lower()
    if value != s and value.upper() != value:
        raise ValueError("mixed-case nsec")
    sep = s.rfind("1")
    if s[:sep] != "nsec":
        raise ValueError("private key must be hex or nsec")
    data = [_CHARSET.index(c) for c in s[sep + 1:]]
    hrp = [ord(c) >> 5 for c in "nsec"] + [0] + [ord(c) & 31 for c in "nsec"]
    if _polymod(hrp + data) != 1:
        raise ValueError("invalid nsec checksum")
    acc = bits = 0
    out = bytearray()
    for v in data[:-6]:
        acc = (acc << 5) | v
        bits += 5
        while bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 0xFF)
    if len(out) != 32:
        raise ValueError("nsec must encode 32 bytes")
    return bytes(out)


def sign_event(seckey, kind, tags, content, created_at=None, aux=None):
    pub = pubkey(seckey).hex()
    ts = int(created_at if created_at is not None else time.time())
    ser = json.dumps([0, pub, ts, kind, tags, content], separators=(",", ":"), ensure_ascii=False)
    eid = hashlib.sha256(ser.encode()).digest()
    return {"id": eid.hex(), "pubkey": pub, "created_at": ts, "kind": kind, "tags": tags,
            "content": content, "sig": schnorr_sign(eid, seckey, aux).hex()}


def verify_event(ev):
    ser = json.dumps([0, ev["pubkey"], ev["created_at"], ev["kind"], ev["tags"], ev["content"]],
                     separators=(",", ":"), ensure_ascii=False)
    eid = hashlib.sha256(ser.encode()).digest()
    return eid.hex() == ev["id"] and schnorr_verify(eid, bytes.fromhex(ev["pubkey"]),
                                                    bytes.fromhex(ev["sig"]))


def tag_value(ev, name):
    for t in ev.get("tags") or []:
        if isinstance(t, list) and len(t) >= 2 and t[0] == name:
            return t[1]
    return None


def parse_event(ev, own_pub=None):
    """kind-9 event -> (sender, chat, text, id, thread) or None."""
    if not isinstance(ev, dict) or ev.get("kind") != CHAT_KIND:
        return None
    chat, text = tag_value(ev, "h"), ev.get("content")
    if not chat or not text or ev.get("pubkey") == own_pub:
        return None
    thread = None
    for t in ev.get("tags") or []:
        if isinstance(t, list) and len(t) >= 4 and t[0] == "e" and t[3] in ("root", "reply"):
            thread = t[1]
    return ev["pubkey"], chat, text, ev.get("id"), thread


def message_tags(chat, thread=None):
    tags = [["h", chat]]
    if thread:
        tags.append(["e", thread, "", "root"])
    return tags


class Buzz(ac.Channel):
    name = "buzz"
    max_len = 8000

    def __init__(self):
        self.stop_ev = threading.Event()
        self.ws = None
        self.seen = set()

    def start(self):
        self.relay = ac.env("BUZZ_RELAY_URL", required=True)
        try:
            self.seckey = decode_secret(ac.env("BUZZ_PRIVATE_KEY", required=True))
            self.pub = pubkey(self.seckey).hex()
        except ValueError as e:
            raise ac.RpcError(-32000, "BUZZ_PRIVATE_KEY invalid: %s" % e)
        self.channels = [c.strip() for c in (ac.env("BUZZ_CHANNELS") or "").split(",") if c.strip()]
        raw_tag = ac.env("BUZZ_AUTH_TAG")
        self.auth_tag = json.loads(raw_tag) if raw_tag else None
        ac.start_thread(ac.reconnect_loop, self.connect_once, self.stop_ev, "buzz")

    def auth_event(self, challenge):
        tags = [["relay", self.relay], ["challenge", challenge]]
        if self.auth_tag:
            tags.append(self.auth_tag)
        return sign_event(self.seckey, AUTH_KIND, tags, "")

    def subscription(self):
        f = {"kinds": [CHAT_KIND], "since": int(time.time())}
        if self.channels:
            f["#h"] = self.channels
        return ["REQ", "lumin", f]

    def connect_once(self):
        self.ws = ac.WebSocket.connect(self.relay)
        self.ws.send_text(json.dumps(self.subscription()))
        while not self.stop_ev.is_set():
            raw = self.ws.recv_text()
            if raw is None:
                return
            self.handle(json.loads(raw))

    def handle(self, msg):
        if not isinstance(msg, list) or not msg:
            return
        if msg[0] == "AUTH" and len(msg) > 1:
            self.ws.send_text(json.dumps(["AUTH", self.auth_event(msg[1])]))
            # Relays that rejected the REQ pre-auth need it re-sent.
            self.ws.send_text(json.dumps(self.subscription()))
        elif msg[0] == "EVENT" and len(msg) > 2:
            ev = msg[2]
            if not isinstance(ev, dict) or ev.get("id") in self.seen or not verify_event(ev):
                return
            self.seen.add(ev["id"])
            p = parse_event(ev, self.pub)
            if p:
                ac.emit_inbound(p[0], p[1], p[2], message_id=p[3], thread=p[4])
        elif msg[0] == "OK" and len(msg) > 2 and not msg[2]:
            ac.log("buzz: relay rejected %s: %s" % (msg[1], msg[3] if len(msg) > 3 else ""), "warn")

    def send(self, target, text, thread=None):
        if self.ws is None:
            raise ac.RpcError(-32000, "buzz: not connected")
        ev = sign_event(self.seckey, CHAT_KIND, message_tags(target, thread), text)
        self.ws.send_text(json.dumps(["EVENT", ev]))
        return ev["id"]

    def stop(self):
        self.stop_ev.set()
        if self.ws:
            self.ws.close()


if __name__ == "__main__":
    ac.run(Buzz())
