"""Autivo-Symbol (weiße Felge auf blauem Grund) für Apps und PWA als PNG erzeugen – ohne Bildbibliothek.

Aufruf aus dem Projektordner:  .venv/Scripts/python.exe apps/scripts/bilder.py
Erzeugt: static/app/* (Web-App), apps/assets/*, Android-Symbole + Startbild, iOS-Symbol + Startbild.
"""
import math
import shutil
import struct
import sys
import zlib
from pathlib import Path

BLAU = (31, 95, 174)
DUNKEL = (23, 74, 136)
WEISS = (255, 255, 255)
WURZEL = Path(__file__).resolve().parents[2]


def png(pfad, w, h, pixel):
    roh = b"".join(b"\x00" + bytes(pixel[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    Path(pfad).parent.mkdir(parents=True, exist_ok=True)
    Path(pfad).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(roh, 9)) + chunk(b"IEND", b""))


def felge(cx, cy, s):
    """Liegt der Punkt (relativ zur Mitte, in Bildbreiten) auf der weißen Felge? s = Größe des Symbols."""
    d = math.hypot(cx, cy) / s
    if 0.27 <= d <= 0.36 or d <= 0.085:
        return True
    if 0.085 < d < 0.27:
        w = math.atan2(cy, cx)
        for k in range(5):
            a = -math.pi / 2 + k * 2 * math.pi / 5
            diff = (w - a + math.pi) % (2 * math.pi) - math.pi
            if abs(math.sin(diff)) * d < 0.028 and math.cos(diff) > 0:
                return True
    return False


def farbe(x, y, s=1.0, form="quadrat", grund=True):
    """x, y in [0, 1]. form: quadrat | abgerundet | rund. grund=False: nur das weiße Symbol (transparent)."""
    if form == "abgerundet":
        r = 0.2
        dx, dy = max(abs(x - 0.5) - (0.5 - r), 0), max(abs(y - 0.5) - (0.5 - r), 0)
        if dx * dx + dy * dy > r * r:
            return None
    elif form == "rund" and math.hypot(x - 0.5, y - 0.5) > 0.5:
        return None
    if felge(x - 0.5, y - 0.5, s):
        return WEISS
    if not grund:
        return None
    return tuple(int(BLAU[i] * (1 - y) + DUNKEL[i] * y) for i in range(3))


def bild(pfad, g, ss=2, **art):
    px = bytearray(g * g * 4)
    for y in range(g):
        for x in range(g):
            r = gg = b = a = 0
            for sy in range(ss):
                for sx in range(ss):
                    f = farbe((x + (sx + .5) / ss) / g, (y + (sy + .5) / ss) / g, **art)
                    if f:
                        r += f[0]; gg += f[1]; b += f[2]; a += 255
            if a:
                k = a // 255
                px[(y * g + x) * 4:(y * g + x) * 4 + 4] = bytes((r // k, gg // k, b // k, a // (ss * ss)))
    png(pfad, g, g, px)


def startbild(pfad, g, anteil=0.22):
    """Großes Startbild (iOS): blauer Verlauf, Symbol in der Mitte. Schnell: Hintergrund zeilenweise, Symbol nur im Kasten."""
    px = bytearray(g * g * 4)
    for y in range(g):
        t = y / g
        zeile = bytes(tuple(int(BLAU[i] * (1 - t) + DUNKEL[i] * t) for i in range(3)) + (255,)) * g
        px[y * g * 4:(y + 1) * g * 4] = zeile
    k = int(g * anteil)
    x0 = (g - k) // 2
    for y in range(k):
        for x in range(k):
            if felge((x + .5) / k - .5, (y + .5) / k - .5, 1.0):
                i = ((x0 + y) * g + x0 + x) * 4
                px[i:i + 4] = bytes(WEISS + (255,))
    png(pfad, g, g, px)


def main():
    st = WURZEL / "static" / "app"
    bild(st / "icon-192.png", 192, ss=3, form="abgerundet")
    bild(st / "icon-512.png", 512, form="abgerundet")
    bild(st / "icon-maskable-512.png", 512, s=0.78)
    bild(st / "apple-touch-icon.png", 180, ss=3)
    bild(st / "favicon-32.png", 32, ss=4, form="abgerundet")
    shutil.copy(st / "icon-192.png", WURZEL / "apps" / "www" / "icon-192.png")
    bild(WURZEL / "apps" / "assets" / "icon-1024.png", 1024)
    bild(WURZEL / "apps" / "assets" / "icon-foreground-1024.png", 1024, s=0.78)

    res = WURZEL / "apps" / "android" / "app" / "src" / "main" / "res"
    if res.is_dir():
        for name, dichte in (("mdpi", 1), ("hdpi", 1.5), ("xhdpi", 2), ("xxhdpi", 3), ("xxxhdpi", 4)):
            ordner = res / f"mipmap-{name}"
            bild(ordner / "ic_launcher.png", int(48 * dichte), ss=3, form="abgerundet")
            bild(ordner / "ic_launcher_round.png", int(48 * dichte), ss=3, form="rund")
            # Vordergrund für adaptive Symbole: 108 dp, Symbol in der sicheren Mitte (66 dp)
            bild(ordner / "ic_launcher_foreground.png", int(108 * dichte), ss=2, s=0.6, grund=False)
        for alt in res.glob("drawable*/splash.png"):
            alt.unlink()
        for leer in res.glob("drawable-*"):
            if leer.is_dir() and not any(leer.iterdir()):
                leer.rmdir()
    ios = WURZEL / "apps" / "ios" / "App" / "App" / "Assets.xcassets"
    if ios.is_dir():
        bild(ios / "AppIcon.appiconset" / "AppIcon-512@2x.png", 1024)  # ohne Transparenz (App Store)
        sp = ios / "Splash.imageset"
        startbild(sp / "splash-2732x2732.png", 2732)
        for n in ("splash-2732x2732-1.png", "splash-2732x2732-2.png"):
            shutil.copy(sp / "splash-2732x2732.png", sp / n)
    print("Bilder erzeugt.")


if __name__ == "__main__":
    sys.exit(main())
