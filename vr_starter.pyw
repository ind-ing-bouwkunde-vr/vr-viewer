# -*- coding: utf-8 -*-
"""
QR2VR
-----------------
Kies een map met je VR-pagina's (HTML) en klik op Start.
De app start zelf een lokale webserver en een beveiligde tunnel en toont
de https-link en een QR-code die je met de Meta Quest scant.

Tunnel: standaard een Cloudflare-snellink (geen account nodig). Wie een vaste
link wil (bv. een afgedrukte QR-code), kiest ngrok met een gratis account.

Werkt als gewone app (GitHub-download) en als Microsoft Store-app (MSIX).
Werkt met enkel de standaardbibliotheek van Python. Is pywebview geïnstalleerd (zoals in de
installatieversie), dan krijgt de app een eigen venster; anders opent Edge er een.
De interface zelf staat in de map 'venster'.
"""

import base64
import csv
import email.utils
import gzip
import hashlib
import hmac
import html as html_lib
import json
import random
import secrets
import socket
import struct
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

APP_NAME = "QR2VR"
APP_VERSION = "4.0.1"

# Alles wat de app bewaart, staat in de gebruikersmap (AppData\Local).
# Een Store-app (MSIX) mag niet in zijn eigen installatiemap schrijven.
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "VRViewerStarter")
SETTINGS_FILE = os.path.join(DATA_DIR, "instellingen.json")
NGROK_CONFIG = os.path.join(DATA_DIR, "ngrok.yml")

NGROK_ZIP_URL = "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip"
NGROK_DOWNLOAD_PAGE = "https://ngrok.com/download"
NGROK_TOKEN_PAGE = "https://dashboard.ngrok.com/get-started/your-authtoken"
NGROK_SIGNUP_PAGE = "https://dashboard.ngrok.com/signup"
NGROK_DOMAIN_PAGE = "https://dashboard.ngrok.com/domains"

# Cloudflare-snellink: gratis, zonder account. Eén apart programma (cloudflared.exe, ±55 MB).
CLOUDFLARED_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
CLOUDFLARED_PAGE = "https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
CF_EXE = "cloudflared.exe" if os.name == "nt" else "cloudflared"

# updatemelding
REPO = "ind-ing-bouwkunde-vr/vr-viewer"
RELEASES_API = "https://api.github.com/repos/{}/releases/latest".format(REPO)
RELEASES_PAGE = "https://github.com/{}/releases/latest".format(REPO)
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW

HTML_EXT = (".html", ".htm")
MODEL_EXT = (".glb", ".gltf")
MAX_DEPTH = 3  # hoe diep de app in submappen zoekt


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource_dir():
    # PyInstaller zet meegeleverde bestanden (zoals 'voorbeeld') in _MEIPASS
    return getattr(sys, "_MEIPASS", app_dir())


def example_dir():
    for base in (resource_dir(), app_dir()):
        p = os.path.join(base, "voorbeeld")
        if os.path.isdir(p):
            return p
    return None


def load_settings():
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(data):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def version_tuple(v):
    """'v3.10.2' -> (3, 10, 2). Onleesbare stukken tellen als 0."""
    out = []
    for part in str(v).strip().lstrip("vV").split(".")[:3]:
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits) if digits else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out)


def is_store_app():
    # Store-apps staan in ...\WindowsApps\ en worden door de Microsoft Store zelf bijgewerkt
    return "windowsapps" in sys.executable.lower().replace("/", "\\")


def latest_release():
    """Geeft het nieuwste versienummer op GitHub terug, of None (geen internet, enz.)."""
    req = urllib.request.Request(RELEASES_API, headers={"Accept": "application/vnd.github+json",
                                                        "User-Agent": "QR2VR/" + APP_VERSION})
    with urllib.request.urlopen(req, timeout=6) as r:
        data = json.loads(r.read().decode("utf-8"))
    if data.get("draft") or data.get("prerelease"):
        return None
    return (data.get("tag_name") or "").strip() or None


def cloudflare_url(lines):
    """Zoekt de trycloudflare-link in de meldingen van cloudflared."""
    for line in lines:
        i = line.find(".trycloudflare.com")
        if i == -1:
            continue
        j = line.rfind("https://", 0, i)
        if j == -1:
            continue
        host = line[j + 8:i]
        if host and all(ch.isalnum() or ch == "-" for ch in host) and host != "api":
            return "https://" + host + ".trycloudflare.com"
    return None


def scan_folder(folder):
    """Geeft (html-bestanden, 3D-modellen) terug als relatieve paden, ook uit submappen."""
    html, models = [], []
    folder = os.path.abspath(folder)
    base_depth = folder.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "_")) and d.lower() != "node_modules")
        if root.rstrip(os.sep).count(os.sep) - base_depth >= MAX_DEPTH:
            dirs[:] = []
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(root, f), folder).replace(os.sep, "/")
            low = f.lower()
            if low.endswith(HTML_EXT):
                html.append(rel)
            elif low.endswith(MODEL_EXT):
                models.append(rel)
    html.sort(key=lambda p: (p.count("/"), p.lower()))
    return html, models


# ======================================================================== QR-CODE (zonder extra bibliotheken)
# Gebaseerd op het algoritme van Project Nayuki (MIT). Bytemodus, foutcorrectie M of L, versie 1-40.

_QR_ECC = {  # codewoorden foutcorrectie per blok, per versie (index 0 ongebruikt)
    "L": (-1, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28,
          30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "M": (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28,
          28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
}
_QR_BLOCKS = {
    "L": (-1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17,
          18, 19, 19, 20, 21, 22, 24, 25),
    "M": (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29,
          31, 33, 35, 37, 38, 40, 43, 45, 47, 49),
}
_QR_FORMAT = {"L": 1, "M": 0}


def _gf_mul(x, y):
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    res = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            res[j] = _gf_mul(res[j], root)
            if j + 1 < degree:
                res[j] ^= res[j + 1]
        root = _gf_mul(root, 0x02)
    return res


def _rs_remainder(data, divisor):
    res = [0] * len(divisor)
    for b in data:
        factor = b ^ res.pop(0)
        res.append(0)
        for i, coef in enumerate(divisor):
            res[i] ^= _gf_mul(coef, factor)
    return res


def _raw_modules(ver):
    n = (16 * ver + 128) * ver + 64
    if ver >= 2:
        na = ver // 7 + 2
        n -= (25 * na - 10) * na - 55
        if ver >= 7:
            n -= 36
    return n


def _data_codewords(ver, ecl):
    return _raw_modules(ver) // 8 - _QR_ECC[ecl][ver] * _QR_BLOCKS[ecl][ver]


def qr_matrix(text, ecl="M"):
    """Geeft een vierkante lijst van lijsten met True (zwart) / False (wit) terug, zonder witte rand."""
    data = text.encode("utf-8")
    for ver in range(1, 41):
        cc = 8 if ver <= 9 else 16
        if 4 + cc + 8 * len(data) <= _data_codewords(ver, ecl) * 8:
            break
    else:
        raise ValueError("Tekst te lang voor een QR-code")
    bits = []

    def put(val, n):
        bits.extend((val >> i) & 1 for i in range(n - 1, -1, -1))

    put(4, 4)
    put(len(data), cc)
    for b in data:
        put(b, 8)
    cap = _data_codewords(ver, ecl) * 8
    put(0, min(4, cap - len(bits)))
    put(0, (-len(bits)) % 8)
    pad = 0xEC
    while len(bits) < cap:
        put(pad, 8)
        pad ^= 0xEC ^ 0x11
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

    # foutcorrectie en verweven
    nblocks, ecclen = _QR_BLOCKS[ecl][ver], _QR_ECC[ecl][ver]
    raw = _raw_modules(ver) // 8
    nshort = nblocks - raw % nblocks
    shortlen = raw // nblocks
    div = _rs_divisor(ecclen)
    blocks, k = [], 0
    for i in range(nblocks):
        dat = words[k:k + shortlen - ecclen + (0 if i < nshort else 1)]
        k += len(dat)
        ecc = _rs_remainder(dat, div)
        if i < nshort:
            dat = dat + [0]
        blocks.append(dat + ecc)
    final = []
    for i in range(len(blocks[0])):
        for j, blk in enumerate(blocks):
            if i != shortlen - ecclen or j >= nshort:
                final.append(blk[i])

    size = ver * 4 + 17
    mod = [[False] * size for _ in range(size)]
    fun = [[False] * size for _ in range(size)]

    def setf(x, y, dark):
        mod[y][x] = dark
        fun[y][x] = True

    for i in range(size):
        setf(6, i, i % 2 == 0)
        setf(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size:
                    setf(x, y, max(abs(dx), abs(dy)) not in (2, 4))
    if ver > 1:
        na = ver // 7 + 2
        step = (ver * 8 + na * 3 + 5) // (na * 4 - 4) * 2
        pos = [6] + sorted(size - 7 - i * step for i in range(na - 1))
        last = len(pos) - 1
        for i in range(len(pos)):
            for j in range(len(pos)):
                if (i == 0 and j == 0) or (i == 0 and j == last) or (i == last and j == 0):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        setf(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)

    def draw_format(mask):
        d = _QR_FORMAT[ecl] << 3 | mask
        rem = d
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        b = (d << 10 | rem) ^ 0x5412
        bit = lambda i: (b >> i) & 1 == 1  # noqa: E731
        for i in range(6):
            setf(8, i, bit(i))
        setf(8, 7, bit(6))
        setf(8, 8, bit(7))
        setf(7, 8, bit(8))
        for i in range(9, 15):
            setf(14 - i, 8, bit(i))
        for i in range(8):
            setf(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            setf(8, size - 15 + i, bit(i))
        setf(8, size - 8, True)

    draw_format(0)
    if ver >= 7:
        rem = ver
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        b = ver << 12 | rem
        for i in range(18):
            dark = (b >> i) & 1 == 1
            a, c = size - 11 + i % 3, i // 3
            setf(a, c, dark)
            setf(c, a, dark)

    # datamodules in zigzag plaatsen
    i, right = 0, size - 1
    total = len(final) * 8
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if ((right + 1) & 2) == 0 else vert
                if not fun[y][x] and i < total:
                    mod[y][x] = (final[i >> 3] >> (7 - (i & 7))) & 1 == 1
                    i += 1
        right -= 2

    masks = (
        lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
        lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
        lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
        lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
    )

    def apply(m):
        f = masks[m]
        for y in range(size):
            for x in range(size):
                if not fun[y][x] and f(x, y):
                    mod[y][x] = not mod[y][x]

    def penalty():
        p = 0
        lines = [mod[y] for y in range(size)] + [[mod[y][x] for y in range(size)] for x in range(size)]
        for line in lines:
            run, prev = 0, None
            for v in line:
                if v == prev:
                    run += 1
                else:
                    if run >= 5:
                        p += run - 2
                    run, prev = 1, v
            if run >= 5:
                p += run - 2
            s = "".join("1" if v else "0" for v in line)
            p += 40 * (s.count("10111010000") + s.count("00001011101"))
        for y in range(size - 1):
            for x in range(size - 1):
                c = mod[y][x]
                if c == mod[y][x + 1] == mod[y + 1][x] == mod[y + 1][x + 1]:
                    p += 3
        dark = sum(sum(r) for r in mod)
        p += abs(dark * 100 // (size * size) - 50) // 5 * 10
        return p

    best, best_p = 0, None
    for m in range(8):
        apply(m)
        draw_format(m)
        pen = penalty()
        if best_p is None or pen < best_p:
            best, best_p = m, pen
        apply(m)          # terugdraaien (xor)
    apply(best)
    draw_format(best)
    return mod


def qr_png(matrix, path, scale=12, border=4):
    """Bewaart de QR-code als PNG (zwart-wit), met enkel de standaardbibliotheek."""
    import zlib
    n = len(matrix)
    side = (n + 2 * border) * scale
    rows = []
    for y in range(side):
        my = y // scale - border
        line = bytearray([0])
        for x in range(side):
            mx = x // scale - border
            dark = 0 <= mx < n and 0 <= my < n and matrix[my][mx]
            line.append(0 if dark else 255)
        rows.append(bytes(line))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 0, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


# ======================================================================== SAMEN (gedeeld)
# Dit blok staat identiek in server.py (Ponte_VR). Pas het op beide plaatsen aan.

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
GZIP_EXT = {".html", ".htm", ".js", ".mjs", ".css", ".json", ".glb", ".gltf", ".svg", ".txt", ".csv", ".obj", ".bin"}
LOG_FIELDS = ["duur_s", "gevoel", "voorinstelling", "beweeg", "draai", "snelheid", "vignet", "zweef", "ring", "samen", "pagina", "toestel"]
_GZ_CACHE = {}
_GZ_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()


def is_websocket(handler):
    return "websocket" in handler.headers.get("Upgrade", "").lower()


class WSConn:
    """Minimale WebSocket-verbinding (RFC 6455), enkel tekstberichten."""

    def __init__(self, handler):
        self.rfile = handler.rfile
        self.sock = handler.connection
        self.wlock = threading.Lock()
        self.closed = False
        self.sock.settimeout(90)          # de viewer stuurt elke 25 s een teken van leven

    def _read(self, n):
        data = self.rfile.read(n)
        if data is None or len(data) < n:
            raise EOFError
        return data

    def recv(self):
        """Volgend tekstbericht, of None als de verbinding dicht is."""
        parts = bytearray()
        try:
            while True:
                b0, b1 = self._read(2)
                fin, op = b0 & 0x80, b0 & 0x0F
                n = b1 & 0x7F
                if n == 126:
                    n = struct.unpack(">H", self._read(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", self._read(8))[0]
                if n > (1 << 20):
                    return None
                mask = self._read(4) if b1 & 0x80 else b"\0\0\0\0"
                data = bytearray(self._read(n)) if n else bytearray()
                for i in range(n):
                    data[i] ^= mask[i & 3]
                if op == 0x8:                 # sluiten
                    return None
                if op == 0x9:                 # ping -> pong
                    self._frame(0xA, bytes(data))
                    continue
                if op == 0xA:
                    continue
                parts += data
                if fin:
                    return parts.decode("utf-8", "replace")
        except (EOFError, OSError, ValueError):
            return None

    def _frame(self, op, payload):
        n = len(payload)
        if n < 126:
            head = struct.pack(">BB", 0x80 | op, n)
        elif n < 65536:
            head = struct.pack(">BBH", 0x80 | op, 126, n)
        else:
            head = struct.pack(">BBQ", 0x80 | op, 127, n)
        with self.wlock:
            if self.closed:
                return
            try:
                self.sock.sendall(head + payload)
            except OSError:
                self.closed = True

    def send(self, obj):
        self._frame(0x1, json.dumps(obj, separators=(",", ":")).encode("utf-8"))

    def close(self):
        if not self.closed:
            self._frame(0x8, b"")
            self.closed = True


class SamenRelay:
    """Eén klas per server. De docent stuurt de toestand en zijn positie; de studenten volgen.
    De studenten zien ook elkaar, en de docent kan zich aanmelden met de docent-QR (sleutel)."""

    def __init__(self, pin=None):
        rnd = random.SystemRandom()
        self.pin = pin or "%04d" % rnd.randint(0, 9999)
        # lange, geheime sleutel voor de docent-QR: wie die code scant, is meteen docent
        self.sleutel = "".join(rnd.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(12))
        self.lock = threading.Lock()
        self.clients = {}      # WSConn -> {"id", "rol", "naam"}
        self.state = None      # laatste toestand van de docent
        self.pose = None       # laatste positie en aanwijsstraal van de docent
        self.nr = 0

    # ---- verbinding
    def handle(self, handler):
        key = handler.headers.get("Sec-WebSocket-Key")
        if not key:
            handler.send_error(400, "WebSocket verwacht")
            return
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        handler.send_response(101, "Switching Protocols")
        handler.send_header("Upgrade", "websocket")
        handler.send_header("Connection", "Upgrade")
        handler.send_header("Sec-WebSocket-Accept", accept)
        handler.end_headers()
        handler.close_connection = True
        conn, info = WSConn(handler), None
        try:
            while True:
                txt = conn.recv()
                if txt is None:
                    break
                try:
                    msg = json.loads(txt)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if info is None:
                    if msg.get("t") == "hallo":
                        info = self._join(conn, msg)
                    continue
                self._on_message(conn, info, msg)
        finally:
            conn.close()
            if info:
                self._leave(conn, info)

    def _join(self, conn, msg):
        reden = ""
        with self.lock:
            self.nr += 1
            rol = msg.get("rol") if msg.get("rol") in ("docent", "student") else "student"
            if rol == "docent" and str(msg.get("pin", "")).strip() not in (self.pin, self.sleutel):
                rol, reden = "student", ("Verkeerde PIN of verlopen docent-QR: je bent verbonden als student. "
                                         "Scan de docent-QR opnieuw (die verandert bij elke start van de app).")
            naam = str(msg.get("naam") or "").strip()[:24]
            if not naam:
                naam = "Docent" if rol == "docent" else "Student %d" % self.nr
            info = {"id": self.nr, "rol": rol, "naam": naam}
            self.clients[conn] = info
            state, pose = self.state, self.pose
        conn.send({"t": "welkom", "id": info["id"], "rol": rol, "naam": naam, "reden": reden})
        if rol == "student":
            if state is not None:
                conn.send({"t": "toestand", "s": state})
            if pose is not None:
                conn.send(pose)
        self._send_list()
        return info

    def _leave(self, conn, info):
        with self.lock:
            self.clients.pop(conn, None)
            if not any(i["rol"] == "docent" for i in self.clients.values()):
                self.pose = None
        if info["rol"] == "student":
            self._send_all({"t": "weg", "id": info["id"]})
        self._send_list()

    def _on_message(self, conn, info, msg):
        t = msg.get("t")
        if info["rol"] == "docent":
            if t == "toestand" and isinstance(msg.get("s"), dict):
                with self.lock:
                    self.state = msg["s"]
                self._send_to("student", {"t": "toestand", "s": msg["s"]})
            elif t == "pose":
                pose = {"t": "pose", "p": msg.get("p"), "y": msg.get("y"), "h": msg.get("h"),
                        "e": msg.get("e"), "hit": bool(msg.get("hit")), "f": msg.get("f")}
                with self.lock:
                    self.pose = pose
                self._send_to("student", pose)
            elif t == "roep":
                self._send_to("student", {"t": "roep"})
        elif t == "pose":
            # naar de docent én naar de andere studenten: zo zien de studenten elkaar ook
            self._send_all({"t": "spose", "id": info["id"], "naam": info["naam"],
                            "p": msg.get("p"), "y": msg.get("y"), "f": msg.get("f")}, skip=conn)

    # ---- versturen
    def _send_to(self, rol, obj):
        with self.lock:
            targets = [c for c, i in self.clients.items() if i["rol"] == rol]
        for c in targets:
            c.send(obj)

    def _send_all(self, obj, skip=None):
        with self.lock:
            targets = [c for c in self.clients if c is not skip]
        for c in targets:
            c.send(obj)

    def _send_list(self):
        with self.lock:
            studenten = [{"id": i["id"], "naam": i["naam"]} for i in self.clients.values() if i["rol"] == "student"]
            docent = any(i["rol"] == "docent" for i in self.clients.values())
            targets = list(self.clients)
        for c in targets:
            c.send({"t": "lijst", "studenten": studenten, "docent": docent})

    def counts(self):
        with self.lock:
            rollen = [i["rol"] for i in self.clients.values()]
        return rollen.count("docent"), rollen.count("student")


def _cors(handler):
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "ngrok-skip-browser-warning, content-type")
    handler.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")


def send_ping(handler, relay):
    """GET /ping: laat het startportaal (GitHub Pages) zien dat deze server aan staat."""
    docent, studenten = relay.counts()
    body = json.dumps({"ok": True, "samen": {"docent": docent > 0, "studenten": studenten}}).encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    _cors(handler)
    handler.end_headers()
    handler.wfile.write(body)


def send_preflight(handler):
    """OPTIONS: toestemming voor het portaal om /ping op te vragen."""
    handler.send_response(204)
    _cors(handler)
    handler.send_header("Access-Control-Max-Age", "86400")
    handler.end_headers()


def send_gzip(handler):
    """Stuurt een bestand gecomprimeerd. Geeft False terug als de gewone weg moet."""
    if "gzip" not in handler.headers.get("Accept-Encoding", ""):
        return False
    path = handler.translate_path(handler.path)
    if os.path.isdir(path):
        if not handler.path.split("?", 1)[0].endswith("/"):
            return False
        path = os.path.join(path, "index.html")
    if not os.path.isfile(path) or os.path.splitext(path)[1].lower() not in GZIP_EXT:
        return False
    st = os.stat(path)
    ims = handler.headers.get("If-Modified-Since")
    if ims:
        try:
            if email.utils.parsedate_to_datetime(ims).timestamp() >= int(st.st_mtime):
                handler.send_response(304)
                handler.send_header("Last-Modified", handler.date_time_string(st.st_mtime))
                handler.end_headers()
                return True
        except (TypeError, ValueError, OverflowError, IndexError):
            pass
    key = (path, st.st_mtime_ns, st.st_size)
    with _GZ_LOCK:
        data = _GZ_CACHE.get(key)
    if data is None:
        with open(path, "rb") as f:
            data = gzip.compress(f.read(), 6)
        with _GZ_LOCK:
            if len(_GZ_CACHE) > 24:
                _GZ_CACHE.clear()
            _GZ_CACHE[key] = data
    handler.send_response(200)
    handler.send_header("Content-Type", handler.guess_type(path))
    handler.send_header("Content-Encoding", "gzip")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Last-Modified", handler.date_time_string(st.st_mtime))
    handler.send_header("Vary", "Accept-Encoding")
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(data)
    return True


def write_log(handler, folder):
    """POST /log: een regel per VR-sessie in vr_log.csv (puntkomma's, opent rechtstreeks in Excel)."""
    try:
        n = int(handler.headers.get("Content-Length") or 0)
        if n > 8000:
            handler.send_error(413)
            return
        data = json.loads(handler.rfile.read(n) or b"{}")
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        handler.send_error(400)
        return
    row = [time.strftime("%Y-%m-%d %H:%M:%S")] + [str(data.get(k, ""))[:80].replace("\n", " ") for k in LOG_FIELDS]
    path = os.path.join(folder, "vr_log.csv")
    try:
        with _LOG_LOCK:
            new = not os.path.exists(path)
            with open(path, "a", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f, delimiter=";")
                if new:
                    w.writerow(["tijd"] + LOG_FIELDS)
                w.writerow(row)
    except OSError:
        handler.send_error(500)
        return
    handler.send_response(204)
    handler.end_headers()

# ======================================================================== einde SAMEN

# Eén Samen-relais voor de hele app: de docent-PIN blijft gelijk zolang de app open is.
RELAY = SamenRelay()


class QuietHandler(SimpleHTTPRequestHandler):
    extensions_map = dict(SimpleHTTPRequestHandler.extensions_map)
    extensions_map.update({
        ".glb": "model/gltf-binary",
        ".gltf": "model/gltf+json",
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".wasm": "application/wasm",
    })

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        # Altijd de nieuwste versie tonen, maar een ongewijzigd bestand niet opnieuw versturen
        # (304). Samen met gzip spaart dat veel van het gratis ngrok-dataverkeer.
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    # Het hoofdadres toont een startpagina met alle modellen (grote knoppen voor de Quest).
    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/":
            return self.send_start_page()
        if path == "/samen":                       # Samen-modus: docent leidt, studenten kijken mee
            if is_websocket(self):
                return RELAY.handle(self)
            self.send_error(426, "Gebruik een WebSocket")
            return None
        if path == "/ping":                        # startportaal: staat deze server aan?
            return send_ping(self, RELAY)
        if send_gzip(self):
            return None
        return super().do_GET()

    def do_OPTIONS(self):
        return send_preflight(self)

    def do_POST(self):
        # /log: na elke VR-sessie een regel in vr_log.csv in je modellenmap (comfort en misselijkheid)
        if urllib.parse.urlsplit(self.path).path == "/log":
            return write_log(self, self.directory)
        self.send_error(404)
        return None

    def do_HEAD(self):
        if urllib.parse.urlsplit(self.path).path == "/":
            return self.send_start_page(head_only=True)
        return super().do_HEAD()

    def list_directory(self, path):
        # geen lijst van alle bestanden in je map tonen aan wie de link heeft
        self.send_error(404, "Niet gevonden")
        return None

    def send_start_page(self, head_only=False):
        body = start_page_html(self.directory).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head_only:
            self.wfile.write(body)


def page_title(folder, rel):
    """Titel van een VR-pagina: de <title> uit het bestand, anders een nette bestandsnaam."""
    try:
        with open(os.path.join(folder, rel), "r", encoding="utf-8", errors="ignore") as f:
            head = f.read(6000)
        low = head.lower()
        a = low.find("<title>")
        b = low.find("</title>", a)
        if a != -1 and b != -1:
            t = html_lib.unescape(head[a + 7:b]).strip()
            if t:
                return t
    except Exception:
        pass
    name = os.path.splitext(rel.split("/")[-1])[0]
    for suffix in ("-vr", "_vr", " vr"):
        if name.lower().endswith(suffix):
            name = name[:-len(suffix)]
    name = name.replace("-", " ").replace("_", " ").strip() or rel
    return name[:1].upper() + name[1:]


def start_page_html(folder):
    """De startpagina op de bril: grote knoppen, want je mikt met een controller."""
    items = []
    for m in model_list(folder):
        sub = m["rel"].rsplit("/", 1)[0].replace("/", " › ") if "/" in m["rel"] else ""
        if sub.replace("-", " ").replace("_", " ").lower() == m["titel"].lower():
            sub = ""
        items.append(
            '<a href="/{href}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="{icoon}"/></svg>'
            '<span><b>{titel}</b><small>{sub}</small></span></a>'.format(
                href=urllib.parse.quote(m["rel"]), icoon=ICOON[m["soort"]], titel=html_lib.escape(m["titel"]),
                sub=html_lib.escape("Kijkt door je echte omgeving heen" if m["soort"] == "AR" and not sub else sub)))
    if not items:
        items.append("<p>Er staan nog geen VR-pagina’s in deze map.</p>")
    return """<!doctype html>
<html lang="nl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kies een model</title>
<style>
 *{{box-sizing:border-box}} body{{margin:0;background:#eff4f1;color:#10261f;font:500 18px/1.35 Figtree,system-ui,sans-serif}}
 header{{background:#fff;border-bottom:1px solid #d5dfda;padding:22px 32px}} h1{{margin:0;font-size:32px;font-weight:700}}
 header p{{margin:4px 0 0;color:#4d635b;font-size:19px}}
 main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,400px),1fr));gap:18px;padding:26px 32px 40px}}
 a{{display:grid;grid-template-columns:112px 1fr;align-items:center;min-height:120px;background:#fff;color:inherit;
    text-decoration:none;border:2px solid #d5dfda;border-radius:14px;overflow:hidden;transition:border-color .15s}}
 a:hover,a:focus-visible{{border-color:#0d5b4b;outline:0}} a:active{{background:#dcebe5}}
 svg{{width:100%;height:100%;padding:30px;background:#dcebe5;fill:none;stroke:#0d5b4b;stroke-width:1.5;
     stroke-linecap:round;stroke-linejoin:round}}
 span{{padding:16px 20px;min-width:0}} b{{display:block;font-size:23px;font-weight:650;line-height:1.2}}
 small{{display:block;color:#4d635b;font-size:17px;margin-top:4px}} small:empty{{display:none}}
</style></head><body>
<header><h1>Kies een model</h1><p>Open een model en druk daarna op Start VR of Start AR.</p></header>
<main>{items}</main>
</body></html>""".format(items="\n".join(items))


# ======================================================================== KERN (alles behalve het venster)

ICOON = {
    "VR": "M4 7.5h16A1.5 1.5 0 0 1 21.5 9v6a1.5 1.5 0 0 1-1.500 1.500h-4.200L13 14.300h-2l-2.800 2.200H4A1.500 1.500 0 0 1 2.500 15V9A1.500 1.500 0 0 1 4 7.500z",
    "AR": "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M12 7.500l4 2.200v4.600l-4 2.200-4-2.200V9.700zM8 9.700l4 2.200 4-2.200M12 11.900v4.600",
}
_SOORT = {}


def page_kind(folder, rel):
    """'AR' als de pagina een AR-sessie start, anders 'VR'. Leest enkel begin en einde van grote bestanden."""
    path = os.path.join(folder, rel)
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        if key not in _SOORT:
            with open(path, "rb") as f:
                data = f.read(3000000)
                if st.st_size > 6000000:
                    f.seek(-3000000, os.SEEK_END)
                    data += f.read()
                else:
                    data += f.read()
            _SOORT[key] = "AR" if b"immersive-ar" in data and b"immersive-vr" not in data else "VR"
        return _SOORT[key]
    except OSError:
        return "VR"


def model_list(folder):
    if not folder or not os.path.isdir(folder):
        return []
    out = []
    for rel in scan_folder(folder)[0]:
        out.append({"rel": rel, "titel": page_title(folder, rel), "soort": page_kind(folder, rel),
                    "plek": rel.replace("/", " › ")})
    return out


class Kern:
    """Doet het werk: map, webserver, tunnel, links en QR-codes. Het venster vraagt enkel staat() op."""

    def __init__(self):
        self.settings = load_settings()
        if self.settings.get("tunnel") not in ("cloudflare", "ngrok"):
            # wie al een vast ngrok-adres had (afgedrukte QR-code), blijft bij ngrok
            self.settings["tunnel"] = "ngrok" if self.settings.get("vast_adres") else "cloudflare"
        self.wacht = threading.Condition()
        self.nr = 1                  # stijgt bij elke wijziging, zodat het venster meteen kan volgen
        self.werk = threading.RLock()
        self.server = None
        self.port = None
        self.tunnel_proc = None
        self.tunnel_output = []
        self.tunnel_kind = None      # het soort tunnel van de huidige sessie
        self.public_url = None
        self.fase = "uit"            # uit, download, server, tunnel, verbinden, aan
        self.voortgang = None
        self.bezig = ""              # 'ngrok' tijdens het downloaden van ngrok
        self.lokaal = False
        self.vraag = None
        self.melding = None
        self.keuze = ""              # gekozen model; leeg = startpagina
        self.update = None
        self.dialogen = Dialogen()
        self.venster = ""
        self.laatst_gezien = time.time()
        self.dicht = threading.Event()
        folder = self.settings.get("map", "")
        self.map = folder if folder and os.path.isdir(folder) else ""
        self.modellen = model_list(self.map)
        threading.Thread(target=self.volg_map, daemon=True).start()
        if not is_store_app():
            threading.Thread(target=self.check_update, daemon=True).start()

    # ---------- staat voor het venster ----------
    def wijzig(self, **velden):
        with self.wacht:
            for k, v in velden.items():
                setattr(self, k, v)
            self.nr += 1
            self.wacht.notify_all()

    def staat(self):
        link, docentlink = self.qr_target(), self.docent_target()
        docent, studenten = RELAY.counts()
        voorbeeld = example_dir()
        return {
            "nr": self.nr, "versie": APP_VERSION, "map": self.map, "modellen": self.modellen, "keuze": self.keuze,
            "is_voorbeeld": bool(voorbeeld and self.map == voorbeeld), "heeft_voorbeeld": bool(voorbeeld),
            "fase": self.fase, "voortgang": self.voortgang, "lokaal": self.lokaal,
            "link": link, "qr": ["".join("1" if d else "0" for d in rij) for rij in qr_matrix(link)] if link else None,
            "docent_qr": ["".join("1" if d else "0" for d in rij) for rij in qr_matrix(docentlink)] if docentlink else None,
            "samen": bool(self.settings.get("qr_samen")), "pin": RELAY.pin, "docent": docent, "studenten": studenten,
            "tunnel": self.settings["tunnel"], "tunnel_nu": self.tunnel_kind if self.fase != "uit" else None,
            "cloudflared": bool(self.find_cloudflared()), "ngrok": bool(self.find_ngrok()), "bezig": self.bezig,
            "token": bool(self.settings.get("token_ingesteld")), "adres": self.settings.get("vast_adres", ""),
            "vraag": {k: v for k, v in self.vraag.items() if k != "doe"} if self.vraag else None,
            "melding": self.melding, "update": self.update, "venster": self.venster,
        }

    def wacht_op(self, nr, tot=20):
        """Wacht tot er iets verandert (of tot er een bril bijkomt) en geef dan de nieuwe staat."""
        eind, telling = time.time() + tot, RELAY.counts()
        with self.wacht:
            while self.nr == nr and RELAY.counts() == telling and time.time() < eind and not self.dicht.is_set():
                self.wacht.wait(1)
        return self.staat()

    def meld(self, tekst, soort="ok"):
        self.wijzig(melding={"id": time.time(), "tekst": tekst, "soort": soort})

    def stel_vraag(self, titel, tekst, knoppen, doe=None, details=""):
        """knoppen: [(sleutel, tekst)]; de eerste is de hoofdknop. doe(sleutel) loopt na het antwoord."""
        self.wijzig(vraag={"id": time.time(), "titel": titel, "tekst": tekst, "details": details,
                           "knoppen": knoppen, "doe": doe})

    def antwoord(self, id=None, keuze=""):
        v = self.vraag
        if not v or v["id"] != id:
            return
        self.wijzig(vraag=None)
        if v["doe"]:
            v["doe"](keuze)

    # ---------- map ----------
    def kies_map(self, pad=None):
        if pad is None:
            pad = self.dialogen.map(self.map or os.path.expanduser("~"))
        if not pad:
            return
        pad = os.path.normpath(os.path.expanduser(str(pad).strip().strip('"')))
        if not os.path.isdir(pad):
            return self.meld("Deze map bestaat niet.", "fout")
        self.zet_map(pad)
        self.settings["map"] = pad
        save_settings(self.settings)

    def zet_map(self, pad):
        if self.server:
            self.server.map = pad    # de link blijft dezelfde, enkel de inhoud wisselt
        self.wijzig(map=pad, modellen=model_list(pad), keuze="")

    def voorbeeld(self):
        # niet bewaren: na een update van de app verandert de installatiemap
        if example_dir():
            self.zet_map(example_dir())

    def vernieuw(self):
        nieuw = model_list(self.map)
        weg = self.keuze and self.keuze not in [m["rel"] for m in nieuw]
        self.wijzig(modellen=nieuw, keuze="" if weg else self.keuze)

    def volg_map(self):
        # een nieuw bestand in de map verschijnt vanzelf in de lijst
        while not self.dicht.wait(4):
            try:
                if model_list(self.map) != self.modellen:
                    self.vernieuw()
            except Exception:
                pass

    def open_map(self):
        if self.map and hasattr(os, "startfile"):
            os.startfile(self.map)

    # ---------- links ----------
    def kies(self, rel=""):
        if not rel or rel in [m["rel"] for m in self.modellen]:
            self.wijzig(keuze=rel)

    def qr_target(self):
        """De link voor de studenten: het gekozen model, eventueel meteen in Samen."""
        if self.fase != "aan" or not self.public_url:
            return None
        if not self.keuze:
            return self.public_url + "/"
        link = "{}/{}".format(self.public_url, urllib.parse.quote(self.keuze))
        return link + "?samen=student" if self.settings.get("qr_samen") else link

    def docent_target(self):
        """De link voor de docent: het gekozen model, meteen als docent aangemeld (met de geheime sleutel)."""
        if self.fase != "aan" or not self.public_url or not self.keuze:
            return None
        return "{}/{}?samen=docent&sleutel={}".format(self.public_url, urllib.parse.quote(self.keuze), RELAY.sleutel)

    def zet_samen(self, aan=False):
        self.settings["qr_samen"] = bool(aan)
        save_settings(self.settings)
        self.wijzig()

    def bewaar_qr(self):
        link = self.qr_target()
        if not link:
            return
        naam = "startpagina" if not self.keuze else os.path.splitext(self.keuze.rsplit("/", 1)[-1])[0]
        pad = self.dialogen.bewaar("qr-" + naam + ".png")
        if not pad:
            return
        try:
            qr_png(qr_matrix(link), pad, scale=16)
        except OSError as e:
            return self.stel_vraag("Bewaren lukte niet", str(e), [("ok", "Sluiten")])
        if self.tunnel_kind == "ngrok" and self.settings.get("vast_adres"):
            self.meld("QR-code bewaard. Je adres is vast, dus je kunt hem afdrukken.")
        else:
            self.stel_vraag("Deze code werkt tot je op Stop klikt",
                            "De QR-code is bewaard, maar een snellink verandert bij elke start. Wil je een code "
                            "afdrukken en ophangen, kies dan een vaste link.", [("ok", "Begrepen")])

    def test_lokaal(self):
        # werkt ook zonder tunnel: dan start enkel de webserver op deze computer
        if not self.map:
            return self.meld("Kies eerst een map.", "fout")
        with self.werk:
            if not self.server and not self.start_server():
                return
        self.wijzig(lokaal=True)
        webbrowser.open("http://localhost:{}/{}".format(self.port, urllib.parse.quote(self.keuze)))

    # ---------- soort link ----------
    def zet_tunnel(self, soort="cloudflare"):
        if soort not in ("cloudflare", "ngrok"):
            return
        self.settings["tunnel"] = soort
        save_settings(self.settings)
        self.wijzig()

    def find_cloudflared(self):
        for c in (os.path.join(DATA_DIR, CF_EXE), os.path.join(app_dir(), CF_EXE)):
            if os.path.isfile(c):
                return c
        return shutil.which("cloudflared")

    def find_ngrok(self):
        for c in (self.settings.get("ngrok_pad", ""), os.path.join(DATA_DIR, "ngrok.exe"),
                  os.path.join(app_dir(), "ngrok.exe")):
            if c and os.path.isfile(c):
                return c
        return shutil.which("ngrok")

    def haal(self, url, doel, minstens):
        """Downloadt een bestand met voortgang. Werpt een fout als het onvolledig is."""
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = doel + ".download"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "QR2VR"})
            with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
                totaal, klaar, vorige = int(r.headers.get("Content-Length") or 0), 0, -1
                while True:
                    stuk = r.read(256 * 1024)
                    if not stuk:
                        break
                    f.write(stuk)
                    klaar += len(stuk)
                    pct = int(klaar * 100 / totaal) if totaal else None
                    if pct != vorige:
                        vorige = pct
                        self.wijzig(voortgang=pct)
            if totaal and klaar != totaal:
                raise IOError("download onvolledig ({} van {} bytes)".format(klaar, totaal))
            if klaar < minstens:
                raise IOError("het gedownloade bestand is te klein")
            os.replace(tmp, doel)
        finally:
            self.wijzig(voortgang=None)
            try:
                os.remove(tmp)
            except OSError:
                pass

    def download_cloudflared(self):
        doel = os.path.join(DATA_DIR, CF_EXE)
        self.wijzig(fase="download")
        try:
            self.haal(CLOUDFLARED_URL, doel, 1024 * 1024)
            if os.name != "nt":
                os.chmod(doel, 0o755)
        except Exception as e:  # geen internet, proxy, virusscanner, ...
            self.wijzig(fase="uit")

            def doe(k):
                if k == "opnieuw":
                    self.start()
                elif k == "pagina":
                    webbrowser.open(CLOUDFLARED_PAGE)
            self.stel_vraag("Downloaden lukte niet",
                            "De app heeft eenmalig het gratis programma cloudflared nodig. Controleer je internet en "
                            "probeer opnieuw. Je kunt het ook zelf downloaden en cloudflared.exe in deze map zetten: "
                            + DATA_DIR, [("opnieuw", "Probeer opnieuw"), ("pagina", "Downloadpagina openen"),
                                         ("ok", "Sluiten")], doe, str(e))
            return
        if self.fase == "download":
            self.wijzig(fase="uit")
            self.start()

    # ---------- ngrok ----------
    def ngrok_cmd(self, exe, *args):
        cmd = [exe] + list(args)
        # eigen config in de datamap; een eerder ingestelde (standaard) config blijft ook werken
        if os.path.isfile(NGROK_CONFIG):
            cmd += ["--config", NGROK_CONFIG]
        return cmd

    def download_ngrok(self):
        if self.bezig:
            return
        self.wijzig(bezig="ngrok")
        zpad = os.path.join(DATA_DIR, "ngrok.zip")
        try:
            self.haal(NGROK_ZIP_URL, zpad, 100 * 1024)
            with zipfile.ZipFile(zpad) as z:
                z.extract("ngrok.exe", DATA_DIR)
            os.remove(zpad)
        except Exception as e:
            self.stel_vraag("Downloaden lukte niet", "Download ngrok zelf via ngrok.com en kies het bestand met "
                            "‘Ik heb ngrok al’.", [("pagina", "Naar ngrok.com"), ("ok", "Sluiten")],
                            lambda k: k == "pagina" and webbrowser.open(NGROK_DOWNLOAD_PAGE), str(e))
        finally:
            self.wijzig(bezig="")

    def kies_ngrok(self):
        p = self.dialogen.programma()
        if p and os.path.isfile(p):
            self.settings["ngrok_pad"] = os.path.normpath(p)
            save_settings(self.settings)
            self.wijzig()

    def zet_token(self, token=""):
        exe = self.find_ngrok()
        delen = str(token).strip().split()
        if not exe or not delen:
            return self.meld("Plak eerst je authtoken.", "fout")
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            # werkt ook als je het hele commando plakt: de token is het laatste woord
            r = subprocess.run([exe, "config", "add-authtoken", delen[-1], "--config", NGROK_CONFIG],
                               capture_output=True, text=True, creationflags=NO_WINDOW, timeout=30)
            fout = "" if r.returncode == 0 else (r.stderr or r.stdout or "onbekende fout")
        except Exception as e:
            fout = str(e)
        if fout:
            return self.stel_vraag("Authtoken bewaren lukte niet", "Kopieer de token opnieuw van je "
                                   "ngrok-dashboard en probeer nog eens.", [("ok", "Sluiten")], None, fout[-600:])
        self.settings["token_ingesteld"] = True
        save_settings(self.settings)
        self.meld("Authtoken bewaard. Dit hoef je maar één keer te doen.")

    def zet_adres(self, adres=""):
        waarde = str(adres).strip().lower()
        for prefix in ("https://", "http://"):
            if waarde.startswith(prefix):
                waarde = waarde[len(prefix):]
        waarde = waarde.split("/")[0].strip()
        if waarde and ("." not in waarde or " " in waarde):
            return self.meld("Dat is geen geldig adres. Het ziet er zo uit: jouw-naam.ngrok-free.app", "fout")
        if waarde:
            self.settings["vast_adres"] = waarde
        else:
            self.settings.pop("vast_adres", None)
        save_settings(self.settings)
        self.meld("Vast adres bewaard." if waarde else "Vast adres verwijderd.")

    def kill_other_ngrok(self):
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/IM", "ngrok.exe", "/F"], capture_output=True,
                               creationflags=NO_WINDOW, timeout=15)
            else:
                subprocess.run(["pkill", "-x", "ngrok"], capture_output=True, timeout=15)
        except Exception:
            pass

    def pagina(self, welke=""):
        url = {"account": NGROK_SIGNUP_PAGE, "token": NGROK_TOKEN_PAGE, "adres": NGROK_DOMAIN_PAGE,
               "update": RELEASES_PAGE}.get(welke)
        if url:
            webbrowser.open(url)

    # ---------- start en stop ----------
    def start(self):
        with self.werk:
            if self.fase != "uit":
                return
            if not self.map or not os.path.isdir(self.map):
                return self.meld("Kies eerst een map.", "fout")
            kind = self.settings["tunnel"]
            if kind == "ngrok":
                exe = self.find_ngrok()
                if not exe:
                    return self.meld("Zet eerst ngrok klaar bij Soort link.", "fout")
            else:
                exe = self.find_cloudflared()
                if not exe:
                    # eerste keer: eenmalig downloaden en daarna vanzelf starten
                    self.fase = "download"
                    threading.Thread(target=self.download_cloudflared, daemon=True).start()
                    return self.wijzig()
            self.wijzig(fase="server", melding=None, vraag=None)
            if not self.server and not self.start_server():
                return self.wijzig(fase="uit")
            self.tunnel_output, self.tunnel_kind = [], kind
            if kind == "ngrok":
                cmd, env = self.ngrok_cmd(exe, *self.tunnel_args()), None
            else:
                cmd, env = self.cloudflared_cmd(exe)
            try:
                proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
            except Exception as e:
                self.stop()
                return self.stel_vraag("Starten lukte niet", "{} kon niet starten.".format(
                    "ngrok" if kind == "ngrok" else "cloudflared"), [("ok", "Sluiten")], None, str(e))
            self.tunnel_proc = proc
            self.wijzig(fase="tunnel")
            threading.Thread(target=self.read_tunnel, args=(proc,), daemon=True).start()
            threading.Thread(target=self.wait_for_ngrok if kind == "ngrok" else self.wait_for_cloudflare,
                             args=(proc,), daemon=True).start()

    def cloudflared_cmd(self, exe):
        # Eigen 'thuismap' voor cloudflared: zo stoort een eventueel bestaand cloudflared-configbestand
        # van de gebruiker niet (snellinks werken niet als er een config.yml is).
        home = os.path.join(DATA_DIR, "cloudflared-home")
        os.makedirs(home, exist_ok=True)
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        return [exe, "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:{}".format(self.port)], env

    def tunnel_args(self):
        args = ["http", str(self.port), "--log", "stdout"]
        domain = self.settings.get("vast_adres")
        if domain:
            if self.settings.get("ngrok_oude_vlag"):
                args += ["--domain", domain]  # oudere ngrok-versies
            else:
                args += ["--url", "https://" + domain]
        return args

    def start_server(self):
        # webserver: alleen op deze computer bereikbaar, de tunnel maakt de rest
        for port in range(8000, 8020):
            try:
                self.server = KlasServer(("127.0.0.1", port), ModelHandler)
            except OSError:
                continue
            self.server.map = self.map
            self.port = port
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            return True
        self.stel_vraag("Geen vrije poort", "De poorten 8000 tot 8019 zijn allemaal in gebruik. Sluit andere "
                        "programma’s en probeer opnieuw.", [("ok", "Sluiten")])
        return False

    def stop_server(self):
        if self.server:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None

    def stop(self):
        with self.werk:
            proc, self.tunnel_proc = self.tunnel_proc, None
            self.fase = "uit"
            if proc:
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            self.stop_server()
            self.wijzig(public_url=None, lokaal=False)

    def read_tunnel(self, proc):
        try:
            for line in proc.stdout:
                self.tunnel_output.append(line.strip())
                if len(self.tunnel_output) > 200:
                    self.tunnel_output.pop(0)
        except Exception:
            pass
        proc.wait()
        # viel de tunnel weg terwijl de les bezig was? Zeg het, in plaats van een dode link te tonen
        if self.tunnel_proc is proc and self.fase == "aan":
            self.stop()
            self.stel_vraag("De verbinding viel weg", "De link werkt niet meer. Controleer je internet en start "
                            "opnieuw. Met een snellink krijg je dan een nieuwe QR-code.",
                            [("start", "Start opnieuw"), ("ok", "Sluiten")], lambda k: k == "start" and self.start())

    def url_from_log(self):
        # ngrok schrijft zelf de link in zijn meldingen: ... msg="started tunnel" ... url=https://...
        for line in list(self.tunnel_output):
            if "started tunnel" in line and "url=https://" in line:
                return line.split("url=", 1)[1].split()[0].strip('"')
        return None

    def api_addr_from_log(self):
        # het adres van ngrok's eigen webpagina (4040, of 4041/4042 als 4040 bezet is)
        for line in list(self.tunnel_output):
            if "starting web service" in line and "addr=" in line:
                return line.split("addr=", 1)[1].split()[0].strip('"')
        return None

    def wait_for_cloudflare(self, proc):
        """Wacht tot cloudflared een link gaf én verbonden is met Cloudflare (pas dan werkt de link)."""
        deadline, url = time.time() + 45, None
        while time.time() < deadline and self.tunnel_proc is proc:
            lines = list(self.tunnel_output)
            if not url:
                url = cloudflare_url(lines)
                if url:
                    self.wijzig(fase="verbinden")
            if url and any("Registered tunnel connection" in ln for ln in lines):
                # Cloudflare heeft nog een paar seconden nodig om de nieuwe naam overal bekend te maken
                time.sleep(3)
                return self.on_url(url, proc)
            if proc.poll() is not None:
                break
            time.sleep(0.4)
        if url and proc.poll() is None:
            # link bestaat maar de verbindingsmelding kwam niet: toch tonen, meestal werkt hij wel
            return self.on_url(url, proc)
        self.on_tunnel_failed(proc)

    def wait_for_ngrok(self, proc):
        deadline = time.time() + 25
        while time.time() < deadline and self.tunnel_proc is proc:
            url = self.url_from_log()
            if url:
                return self.on_url(url, proc)
            if proc.poll() is not None:
                break
            addr = self.api_addr_from_log()
            if addr:
                try:
                    with urllib.request.urlopen("http://{}/api/tunnels".format(addr), timeout=2) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    for t in data.get("tunnels", []):
                        if t.get("public_url", "").startswith("https://"):
                            return self.on_url(t["public_url"], proc)
                except Exception:
                    pass
            time.sleep(0.5)
        self.on_tunnel_failed(proc)

    def on_url(self, url, proc):
        if self.tunnel_proc is proc:
            self.wijzig(public_url=url.rstrip("/"), fase="aan")

    def on_tunnel_failed(self, proc):
        if self.tunnel_proc is not proc:
            return
        out = "\n".join(self.tunnel_output[-15:])
        low, kind = out.lower(), self.tunnel_kind
        self.stop()
        sluit = ("ok", "Sluiten")
        opnieuw = lambda k: k == "start" and self.start()
        if kind == "cloudflare":
            if "429" in out or "too many requests" in low:
                self.stel_vraag("Even wachten", "Cloudflare kreeg te veel nieuwe links kort na elkaar. Probeer over "
                                "een minuut opnieuw.", [("start", "Probeer opnieuw"), sluit], opnieuw)
            elif ("failed to request quick tunnel" in low or "no such host" in low or "dial tcp" in low
                  or "timeout" in low or "i/o" in low or not out.strip()):
                def doe(k):
                    if k == "ngrok":
                        self.zet_tunnel("ngrok")
                    else:
                        opnieuw(k)
                self.stel_vraag("De snellink lukte niet", "Er is geen internet, of dit netwerk blokkeert Cloudflare. "
                                "Dat gebeurt soms op een streng beveiligd schoolnetwerk. Probeer de hotspot van je "
                                "gsm, of gebruik een vaste link via ngrok.",
                                [("start", "Probeer opnieuw"), ("ngrok", "Overstappen op ngrok"), sluit], doe, out[-900:])
            else:
                self.stel_vraag("De snellink lukte niet", "Hieronder staan de laatste meldingen van cloudflared.",
                                [("start", "Probeer opnieuw"), sluit], opnieuw, out[-900:])
            return
        if "unknown flag" in low and "--url" in low and not self.settings.get("ngrok_oude_vlag"):
            # oudere ngrok kent --url nog niet: opnieuw proberen met --domain
            self.settings["ngrok_oude_vlag"] = True
            save_settings(self.settings)
            self.start()
        elif "ERR_NGROK_4018" in out or "authtoken" in low:
            self.settings["token_ingesteld"] = False
            save_settings(self.settings)
            self.stel_vraag("ngrok vraagt je authtoken", "Vul je authtoken in bij Soort link en start opnieuw.",
                            [("link", "Naar Soort link"), sluit])
        elif "ERR_NGROK_108" in out or "ERR_NGROK_334" in out or "already online" in low or "simultaneous" in low:
            def doe_kill(k):
                if k == "kill":
                    self.kill_other_ngrok()
                    time.sleep(1.5)
                    self.start()
            self.stel_vraag("ngrok draait nog ergens anders", "Misschien van een vorige keer, of in een "
                            "terminalvenster. Gebruik je hetzelfde account op een andere computer, stop het dan daar.",
                            [("kill", "Stop de andere ngrok hier"), sluit], doe_kill)
        elif self.settings.get("vast_adres") and "domain" in low:
            self.stel_vraag("ngrok aanvaardt je vaste adres niet", "Kijk {} na in je ngrok-dashboard en pas het aan "
                            "bij Soort link.".format(self.settings.get("vast_adres")),
                            [("link", "Naar Soort link"), sluit], None, out[-600:])
        else:
            self.stel_vraag("ngrok gaf geen link", "Hieronder staan de laatste meldingen van ngrok.",
                            [("start", "Probeer opnieuw"), sluit], opnieuw, out[-900:] or "(geen)")

    # ---------- updates ----------
    def check_update(self):
        try:
            tag = latest_release()
        except Exception:
            return  # geen internet of GitHub onbereikbaar: gewoon niets tonen
        if tag and version_tuple(tag) > version_tuple(APP_VERSION) and self.settings.get("update_later") != tag:
            self.wijzig(update=tag.lstrip("vV"))
            self.update_tag = tag

    def update_later(self):
        self.settings["update_later"] = getattr(self, "update_tag", "")
        save_settings(self.settings)
        self.wijzig(update=None)

    def afsluiten(self):
        self.dicht.set()


class KlasServer(ThreadingHTTPServer):
    daemon_threads = True
    # op Windows zou een tweede programma anders dezelfde poort kunnen openen
    allow_reuse_address = os.name != "nt"
    map = ""


class ModelHandler(QuietHandler):
    """De webserver voor de bril. Leest de map bij elk verzoek, zodat je tijdens de les kunt wisselen."""

    def __init__(self, request, client_address, server):
        super().__init__(request, client_address, server, directory=server.map)


# ======================================================================== VENSTER

class Dialogen:
    """Vensters van Windows om een map of bestand te kiezen: via pywebview, anders via tkinter."""

    def __init__(self):
        self.window = None
        self.slot = threading.Lock()

    def _tk(self, doe):
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return doe(filedialog, root)
        finally:
            root.destroy()

    def _toon(self, web, met_tk):
        if not self.slot.acquire(blocking=False):
            return None              # er staat al een venster open
        try:
            if self.window:
                r = web(self.window)
                return (r if isinstance(r, str) else r[0]) if r else None
            return self._tk(met_tk) or None
        finally:
            self.slot.release()

    def map(self, begin):
        return self._toon(lambda w: w.create_file_dialog(20, directory=begin),
                          lambda fd, root: fd.askdirectory(parent=root, initialdir=begin, title="Kies je map met VR-modellen"))

    def programma(self):
        return self._toon(lambda w: w.create_file_dialog(10, file_types=("Programma (*.exe)",)),
                          lambda fd, root: fd.askopenfilename(parent=root, title="Kies ngrok.exe",
                                                              filetypes=[("Programma's", "*.exe")]))

    def bewaar(self, naam):
        return self._toon(lambda w: w.create_file_dialog(30, save_filename=naam, file_types=("Afbeelding (*.png)",)),
                          lambda fd, root: fd.asksaveasfilename(parent=root, defaultextension=".png", initialfile=naam,
                                                                filetypes=[("PNG-afbeelding", "*.png")]))


ACTIES = ("kies_map", "voorbeeld", "vernieuw", "open_map", "kies", "zet_samen", "bewaar_qr", "test_lokaal",
          "zet_tunnel", "download_ngrok", "kies_ngrok", "zet_token", "zet_adres", "pagina", "start", "stop",
          "antwoord", "update_later", "afsluiten")
VENSTER_MAP = "venster"


class VensterHandler(SimpleHTTPRequestHandler):
    """Geeft de interface aan het venster op deze computer. Dit is een andere poort dan die van de modellen:
    wie de link of QR-code heeft, kan hier niet bij."""
    kern, sleutel = None, ""

    def log_message(self, fmt, *args):
        pass

    def eigen(self):
        # enkel deze computer, en enkel via het juiste adres (geen andere website die meelift)
        return self.headers.get("Host") == "127.0.0.1:{}".format(self.server.server_address[1])

    def geef(self, data, soort, code=200):
        self.send_response(code)
        self.send_header("Content-Type", soort)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_HEAD(self):
        self.send_error(405)

    def do_GET(self):
        bestand = {"/": "index.html", "/venster.css": "venster.css", "/venster.js": "venster.js",
                   "/figtree.woff2": "figtree.woff2", "/logo.png": "logo.png"}.get(self.path.split("?")[0])
        if not self.eigen() or not bestand:
            return self.send_error(404)
        soort = {"html": "text/html; charset=utf-8", "css": "text/css; charset=utf-8", "png": "image/png",
                 "js": "text/javascript; charset=utf-8", "woff2": "font/woff2"}[bestand.rsplit(".", 1)[1]]
        with open(os.path.join(resource_dir(), VENSTER_MAP, bestand), "rb") as f:
            self.geef(f.read(), soort)

    def do_POST(self):
        if not self.eigen() or not hmac.compare_digest(self.headers.get("X-Sleutel", ""), self.sleutel):
            return self.send_error(403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(n) or b"{}") if 0 <= n < 20000 else None
        except ValueError:
            data = None
        naam = self.path[len("/doe/"):] if self.path.startswith("/doe/") else ""
        if not isinstance(data, dict) or not (naam in ACTIES or naam == "staat"):
            return self.send_error(400)
        self.kern.laatst_gezien = time.time()
        try:
            if naam == "staat":
                uit = self.kern.wacht_op(data.get("nr", 0))
            else:
                getattr(self.kern, naam)(**data)
                uit = self.kern.staat()
            self.geef(json.dumps(uit).encode("utf-8"), "application/json")
        except TypeError:
            self.send_error(400)
        except (ConnectionError, OSError):
            pass


def heeft_webview2():
    """Staat Microsoft Edge WebView2 op deze computer? (standaard in Windows 11 en bijna elke Windows 10)"""
    try:
        import winreg
    except ImportError:
        return False
    code = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for tak, pad in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node" + "\\" + code),
                     (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + code), (winreg.HKEY_CURRENT_USER, "Software\\" + code)):
        try:
            with winreg.OpenKey(tak, pad) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def in_webview(kern, url):
    """Een echt programmavenster. Geeft False terug als dat hier niet kan."""
    if not heeft_webview2():
        return False
    try:
        import webview
        w = webview.create_window(APP_NAME, url, width=1100, height=760, min_size=(720, 560),
                                  background_color="#EFF4F1")
        kern.dialogen.window = w
        w.events.closing += lambda: kern.dicht.set()

        def bewaak():
            kern.dicht.wait()
            try:
                w.destroy()
            except Exception:
                pass
        threading.Thread(target=bewaak, daemon=True).start()
        kern.venster = "webview"
        webview.start(gui="edgechromium", storage_path=os.path.join(DATA_DIR, "venster"), private_mode=False)
        return True
    except Exception as e:
        kern.dialogen.window = None
        noteer("webview lukte niet: {!r}".format(e))
        return kern.laatst_gezien > kern.begin  # het venster was er al: niet nog eens openen


def in_edge(kern, url):
    """Edge in een eigen venster zonder adresbalk."""
    for basis in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        exe = os.path.join(os.environ.get(basis, ""), "Microsoft", "Edge", "Application", "msedge.exe")
        if os.environ.get(basis) and os.path.isfile(exe):
            break
    else:
        return False
    try:
        proc = subprocess.Popen([exe, "--app=" + url, "--window-size=1100,760", "--no-first-run",
                                 "--no-default-browser-check", "--user-data-dir=" + os.path.join(DATA_DIR, "edge")])
    except OSError:
        return False
    kern.venster = "edge"
    begin = time.time()
    while proc.poll() is None and not kern.dicht.wait(0.5):
        pass
    if time.time() - begin < 5 and not kern.dicht.is_set():
        return wacht_op_venster(kern)  # Edge gaf het venster door aan een ander proces
    return True


def wacht_op_venster(kern):
    """Zonder eigen proces weten we niet wanneer het venster sluit: stop als het een tijd niets meer vraagt."""
    while not kern.dicht.wait(5):
        stil = time.time() - kern.laatst_gezien
        if stil > (3600 if kern.fase != "uit" else 120):
            break
    return True


def in_browser(kern, url):
    kern.venster = "browser"
    webbrowser.open(url)
    return wacht_op_venster(kern)


def noteer(tekst):
    """Kort logboek om een probleem met het venster te kunnen nakijken."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(os.path.join(DATA_DIR, "venster.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + tekst + "\n")
    except OSError:
        pass


def main():
    kern = Kern()
    kern.begin = kern.laatst_gezien
    VensterHandler.kern, VensterHandler.sleutel = kern, secrets.token_urlsafe(24)
    ui = KlasServer(("127.0.0.1", 0), VensterHandler)
    threading.Thread(target=ui.serve_forever, daemon=True).start()
    # de sleutel staat achter een #, dat stuurt een browser nooit mee over het netwerk
    url = "http://127.0.0.1:{}/#{}".format(ui.server_address[1], VensterHandler.sleutel)
    if "--zonder-venster" in sys.argv:       # voor tests
        print(url, flush=True)
        kern.dicht.wait()
    else:
        for toon in (in_webview, in_edge, in_browser):
            if toon(kern, url):
                break
    noteer("gesloten ({}, venster gezien: {})".format(kern.venster, kern.laatst_gezien > kern.begin))
    kern.dicht.set()
    kern.stop()
    ui.shutdown()


if __name__ == "__main__":
    main()
