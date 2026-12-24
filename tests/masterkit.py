# SPDX-License-Identifier: AGPL-3.0-only
"""Made-up master files for the import tests (tests/test_master_imports.py): ICC profiles (v2) — an RGB matrix / TRC one
(Adobe RGB 1998-like primaries), a grey TRC one (gamma 1.0), a CMYK printer one with a 2-point lut16 (made-up inks) —, flat
Photoshop PSD / PSB files, a 16-bit RGB PNG, vector-only PDFs and locked (RC4) PDFs. Nothing here is taken from a real
file."""
import struct
import zlib


def _s15(v):
    return struct.pack(">i", int(round(v * 65536)))


def _xyz(x, y, z):
    return b"XYZ " + b"\0" * 4 + _s15(x) + _s15(y) + _s15(z)


def _curv(gamma):
    return b"curv" + b"\0" * 4 + struct.pack(">IH", 1, int(round(gamma * 256))) + b"\0\0"


def _desc(text):
    a = text.encode("ascii") + b"\0"
    return b"desc" + b"\0" * 4 + struct.pack(">I", len(a)) + a + struct.pack(">II", 0, 0) + struct.pack(">HB", 0, 0) + b"\0" * 67


def _text(t):
    return b"text" + b"\0" * 4 + t.encode("ascii") + b"\0"


def _pad4(b):
    return b + b"\0" * (-len(b) % 4)


def profile(cls, space, pcs, tags):
    """tags = [(sig, data)] -> the profile's bytes."""
    n = len(tags)
    off = 128 + 4 + 12 * n
    table, body = b"", b""
    for sig, data in tags:
        data = _pad4(data)
        table += sig + struct.pack(">II", off + len(body), len(data))
        body += data
    size = off + len(body)
    head = struct.pack(">I", size) + b"lcms" + struct.pack(">I", 0x02100000) + cls + space + pcs
    head += struct.pack(">6H", 2026, 11, 30, 0, 0, 0) + b"acsp" + b"\0" * 4 + b"\0" * 4 + b"\0" * 8 + b"\0" * 8
    head += struct.pack(">I", 0) + _s15(0.9642) + _s15(1.0) + _s15(0.8249) + b"\0" * 4 + b"\0" * 16 + b"\0" * 28
    assert len(head) == 128, len(head)
    return head + struct.pack(">I", n) + table + body


D50 = (0.9642, 1.0, 0.8249)


def rgb_wide(name="Made-up wide RGB (test)"):
    """Adobe RGB (1998)-like primaries (D50-adapted), gamma 563/256."""
    g = 563 / 256
    return profile(b"mntr", b"RGB ", b"XYZ ", [
        (b"desc", _desc(name)), (b"cprt", _text("made up for tests")), (b"wtpt", _xyz(*D50)),
        (b"rXYZ", _xyz(0.60974, 0.31111, 0.01947)), (b"gXYZ", _xyz(0.20528, 0.62567, 0.06087)),
        (b"bXYZ", _xyz(0.14919, 0.06322, 0.74457)),
        (b"rTRC", _curv(g)), (b"gTRC", _curv(g)), (b"bTRC", _curv(g))])


def grey_linear(name="Made-up grey gamma 1.0 (test)"):
    return profile(b"mntr", b"GRAY", b"XYZ ", [
        (b"desc", _desc(name)), (b"cprt", _text("made up for tests")), (b"wtpt", _xyz(*D50)), (b"kTRC", _curv(1.0))])


def _srgb_to_lab(rgb):
    def lin(c):
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(float(v)) for v in rgb)
    # sRGB D50-adapted matrix (Bradford), as in the ICC sRGB profile
    x = 0.4360747 * r + 0.3850649 * g + 0.1430804 * b
    y = 0.2225045 * r + 0.7168786 * g + 0.0606169 * b
    z = 0.0139322 * r + 0.0971045 * g + 0.7141733 * b

    def f(t):
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116
    fx, fy, fz = f(x / D50[0]), f(y / D50[1]), f(z / D50[2])
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


# made-up inks: the share of red / green / blue light each one takes away at full strength
INKS = ((0.98, 0.37, 0.10), (0.05, 0.90, 0.35), (0.00, 0.08, 0.95))
K_INK = 0.94


def cmyk_corner_rgb(c, m, y, k):
    out = []
    for ch in range(3):
        v = 255.0
        for amt, ink in zip((c, m, y), INKS):
            v *= 1 - amt * ink[ch]
        v *= 1 - k * K_INK
        out.append(v)
    return out


def cmyk_print(name="Made-up CMYK inks (test)"):
    grid = 2
    clut = b""
    for c in (0, 1):
        for m in (0, 1):
            for y in (0, 1):
                for k in (0, 1):
                    L, a, b = _srgb_to_lab(cmyk_corner_rgb(c, m, y, k))
                    clut += struct.pack(">3H", max(0, min(0xFF00, int(round(L * 0xFF00 / 100)))),
                                        max(0, min(0xFFFF, int(round((a + 128) * 256)))),
                                        max(0, min(0xFFFF, int(round((b + 128) * 256)))))
    ident = b"".join(_s15(v) for v in (1, 0, 0, 0, 1, 0, 0, 0, 1))
    lut = b"mft2" + b"\0" * 4 + struct.pack(">BBBB", 4, 3, grid, 0) + ident + struct.pack(">HH", 2, 2)
    lut += struct.pack(">8H", *([0, 65535] * 4)) + clut + struct.pack(">6H", *([0, 65535] * 3))
    return profile(b"prtr", b"CMYK", b"Lab ", [
        (b"desc", _desc(name)), (b"cprt", _text("made up for tests")), (b"wtpt", _xyz(*D50)), (b"A2B0", lut)])


# ---------------------------------------------------------------- files Pillow does not write
def _ustr(s):
    return struct.pack(">I", len(s)) + s.encode("utf-16-be")


def psd(w, h, planes, mode=3, depth=8, version=1, icc=None, layers=False, merged=None, cmd_data=b""):
    """A flat PSD (or PSB with version=2): planes = list of channel byte strings (w*h each, 8-bit), raw image data.
    layers=True adds a made-up layer section with one empty layer (the composite stays the planes). merged=True / False
    adds the version-info resource (1057) saying whether the flattened picture is real (False: Maximize Compatibility off).
    cmd_data: the colour mode data (a palette for indexed, 768 bytes)."""
    head = b"8BPS" + struct.pack(">H", version) + b"\0" * 6 + struct.pack(">HIIHH", len(planes), h, w, depth, mode)
    cmd = struct.pack(">I", len(cmd_data)) + cmd_data
    res = b""
    if icc:
        res = b"8BIM" + struct.pack(">H", 1039) + b"\0\0" + struct.pack(">I", len(icc)) + icc + (b"\0" if len(icc) % 2 else b"")
    if merged is not None:
        vi = struct.pack(">I", 1) + bytes([1 if merged else 0]) + _ustr("Made-up writer") + _ustr("Made-up reader") + struct.pack(">I", 1)
        res += b"8BIM" + struct.pack(">H", 1057) + b"\0\0" + struct.pack(">I", len(vi)) + vi + (b"\0" if len(vi) % 2 else b"")
    res = struct.pack(">I", len(res)) + res
    lm = b""
    if layers == "drawn":
        # one visible layer over the whole canvas, its R, G, B planes raw and dark (alpha -1 opaque)
        chans = [(-1, b"\xff" * (w * h))] + [(c, b"\x20" * (w * h)) for c in (0, 1, 2)]
        rec = struct.pack(">iiii", 0, 0, h, w) + struct.pack(">H", len(chans))
        rec += b"".join(struct.pack(">hI", cid, 2 + len(d)) for cid, d in chans)
        rec += b"8BIMnorm" + struct.pack(">BBBB", 255, 0, 0, 0)
        name = b"\x05Layer\0\0"
        extra = struct.pack(">I", 0) + struct.pack(">I", 0) + name
        rec += struct.pack(">I", len(extra)) + extra
        li = struct.pack(">h", 1) + rec + b"".join(struct.pack(">H", 0) + d for _c, d in chans)
        li = li + b"\0" * (len(li) % 2)
        lm = struct.pack(">I", len(li)) + li + struct.pack(">I", 0)
    elif layers:
        # one layer record with 0 x 0 bounds and one channel of no data
        rec = struct.pack(">iiii", 0, 0, 0, 0) + struct.pack(">H", 1) + struct.pack(">hI", 0, 2)
        rec += b"8BIMnorm" + struct.pack(">BBBB", 255, 0, 0, 0)
        name = b"\x05Layer\0\0"
        extra = struct.pack(">I", 0) + struct.pack(">I", 0) + name
        rec += struct.pack(">I", len(extra)) + extra
        li = struct.pack(">h", 1) + rec + struct.pack(">H", 0)
        li = li + b"\0" * (len(li) % 2)
        lm = struct.pack(">I", len(li)) + li + struct.pack(">I", 0)
    if version == 2:
        lm = struct.pack(">Q", len(lm)) + lm
    else:
        lm = struct.pack(">I", len(lm)) + lm
    data = struct.pack(">H", 0) + b"".join(planes)
    return head + cmd + res + lm + data


def png16_rgb(w, h, fill):
    """A 16-bit RGB PNG: fill(x, y) -> (r, g, b) in 0..65535."""
    raw = b""
    for y in range(h):
        raw += b"\0" + b"".join(struct.pack(">3H", *fill(x, y)) for x in range(w))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 16, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


PAD = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")


def rc4(key, data):
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) % 256
        s[i], s[j] = s[j], s[i]
    out = bytearray()
    i = j = 0
    for b in data:
        i = (i + 1) % 256
        j = (j + s[i]) % 256
        s[i], s[j] = s[j], s[i]
        out.append(b ^ s[(s[i] + s[j]) % 256])
    return bytes(out)


def encrypted_pdf(user_pw=b"", owner_pw=b"owner", perms=-64):
    """A one-page vector PDF under the standard security handler, revision 2 (RC4, 40-bit key): user_pw empty = it opens
    without a password but carries copy / print restrictions (an owner password); else it needs the password."""
    import hashlib
    upad, opad = (user_pw + PAD)[:32], (owner_pw + PAD)[:32]
    o = rc4(hashlib.md5(opad).digest()[:5], upad)
    fid = hashlib.md5(b"made-up test file").digest()
    key = hashlib.md5(upad + o + struct.pack("<i", perms) + fid).digest()[:5]
    u = rc4(key, PAD)
    cs = b"4 w 20 20 555 802 re S 0.5 g 100 100 200 150 re f"
    okey = hashlib.md5(key + struct.pack("<I", 4)[:3] + b"\0\0").digest()[:10]
    ecs = rc4(okey, cs)
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << >> >>",
            b"<< /Length %d >>\nstream\n" % len(ecs) + ecs + b"\nendstream",
            b"<< /Filter /Standard /V 1 /R 2 /O <" + o.hex().encode() + b"> /U <" + u.hex().encode() + b"> /P "
            + str(perms).encode() + b" >>"]
    out = b"%PDF-1.4\n"
    offs = []
    for i, b in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + b + b"\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{v:010d} 00000 n \n".encode() for v in offs)
    out += (b"trailer\n<< /Size 6 /Root 1 0 R /Encrypt 5 0 R /ID [<" + fid.hex().encode() + b"> <" + fid.hex().encode()
            + b">] >>\nstartxref\n" + str(x).encode() + b"\n%%EOF\n")
    return out


def vector_pdf(pages, crop=None):
    """A PDF of vector-only pages: pages = [(width_pt, height_pt)]. Each page: a black frame, a filled grey box, a line."""
    objs = []

    def add(b):
        objs.append(b)
        return len(objs)
    cat = add(None)
    pages_id = add(None)
    kids = []
    for w, h in pages:
        cs = (f"4 w 20 20 {w - 40} {h - 40} re S 0.5 g {w * 0.3} {h * 0.3} {w * 0.3} {h * 0.2} re f "
              f"0 g 1 w 30 {h * 0.8} m {w - 30} {h * 0.9} l S").encode()
        c = add(b"<< /Length %d >>\nstream\n" % len(cs) + cs + b"\nendstream")
        box = f" /CropBox [{' '.join(str(v) for v in crop)}]" if crop else ""
        p = add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {w} {h}]{box} /Contents {c} 0 R /Resources << >> >>".encode())
        kids.append(p)
    objs[cat - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
    objs[pages_id - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>").encode()
    out = b"%PDF-1.4\n"
    offs = []
    for i, b in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + b + b"\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root {cat} 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return out
