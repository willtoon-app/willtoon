# SPDX-License-Identifier: AGPL-3.0-only
"""An SVG path's `d` -> a polyline, and points along it. Used to draw <textPath>, which librsvg 2.52 does not draw: the
letters are placed along the path here, one <text> each (see svg_safe.py). Pure Python, no dependency; a malformed `d`
gives what could be read up to the fault, never an exception.

Ported from the experiments' svgpath.py (the re-lettering test) without change of behaviour.
"""
import math
import re

_TOK = re.compile(r"([MmZzLlHhVvCcSsQqTtAa])|([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
STEPS = 24            # segments per curve


def _cubic(p0, p1, p2, p3):
    out = []
    for i in range(1, STEPS + 1):
        t = i / STEPS
        u = 1 - t
        out.append((u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return out


def _quad(p0, p1, p2):
    return _cubic(p0, (p0[0] + 2 / 3 * (p1[0] - p0[0]), p0[1] + 2 / 3 * (p1[1] - p0[1])),
                  (p2[0] + 2 / 3 * (p1[0] - p2[0]), p2[1] + 2 / 3 * (p1[1] - p2[1])), p2)


def _arc(p0, rx, ry, phi, large, sweep, p1):
    """The SVG elliptical arc (endpoint form) as points; a degenerate arc is a straight line."""
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-9 or ry < 1e-9 or (abs(p0[0] - p1[0]) < 1e-12 and abs(p0[1] - p1[1]) < 1e-12):
        return [p1]
    ph = math.radians(phi)
    c, s = math.cos(ph), math.sin(ph)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1, y1 = c * dx + s * dy, -s * dx + c * dy
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        k = math.sqrt(lam)
        rx, ry = rx * k, ry * k
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(0.0, num / den)) if den > 1e-18 else 0.0
    if bool(large) == bool(sweep):
        co = -co
    cxp, cyp = co * rx * y1 / ry, -co * ry * x1 / rx
    cx, cy = c * cxp - s * cyp + (p0[0] + p1[0]) / 2, s * cxp + c * cyp + (p0[1] + p1[1]) / 2
    a0 = math.atan2((y1 - cyp) / ry, (x1 - cxp) / rx)
    a1 = math.atan2((-y1 - cyp) / ry, (-x1 - cxp) / rx)
    da = a1 - a0
    if sweep and da < 0:
        da += 2 * math.pi
    elif not sweep and da > 0:
        da -= 2 * math.pi
    n = max(4, int(STEPS * abs(da) / (math.pi / 2)))
    out = []
    for i in range(1, n + 1):
        a = a0 + da * i / n
        ex, ey = rx * math.cos(a), ry * math.sin(a)
        out.append((c * ex - s * ey + cx, s * ex + c * ey + cy))
    return out


def flatten(d, max_points=20000):
    """`d` -> [(x, y)] of its FIRST subpath joined with the later ones (text runs along the whole path)."""
    pts = []
    cur = (0.0, 0.0)
    start = cur
    prev_ctrl = None
    prev_cmd = ""
    toks = _TOK.findall(d or "")
    i = 0
    cmd = None
    nums = []

    def take(n):
        nonlocal i
        vals = []
        while len(vals) < n and i < len(toks) and toks[i][1]:
            vals.append(float(toks[i][1]))
            i += 1
        return vals if len(vals) == n else None

    while i < len(toks) and len(pts) < max_points:
        if toks[i][0]:
            cmd = toks[i][0]
            i += 1
            if cmd in "Zz":
                if pts:
                    pts.append(start)
                cur = start
                prev_cmd = "Z"
                continue
        elif cmd is None:
            break
        elif cmd in "Zz":
            break
        up = cmd.upper()
        nums = take(_ARGS[up])
        if nums is None:
            break
        rel = cmd.islower()
        ox, oy = cur if rel else (0.0, 0.0)
        if up == "M":
            cur = (nums[0] + ox, nums[1] + oy)
            start = cur
            pts.append(cur)
            cmd = "l" if rel else "L"       # further pairs are line-tos
        elif up == "L":
            cur = (nums[0] + ox, nums[1] + oy)
            pts.append(cur)
        elif up == "H":
            cur = (nums[0] + ox, cur[1])
            pts.append(cur)
        elif up == "V":
            cur = (cur[0], nums[0] + oy)
            pts.append(cur)
        elif up == "C":
            p1, p2, p3 = (nums[0] + ox, nums[1] + oy), (nums[2] + ox, nums[3] + oy), (nums[4] + ox, nums[5] + oy)
            pts.extend(_cubic(cur, p1, p2, p3))
            prev_ctrl, cur = p2, p3
        elif up == "S":
            p1 = (2 * cur[0] - prev_ctrl[0], 2 * cur[1] - prev_ctrl[1]) if prev_cmd in "CS" and prev_ctrl else cur
            p2, p3 = (nums[0] + ox, nums[1] + oy), (nums[2] + ox, nums[3] + oy)
            pts.extend(_cubic(cur, p1, p2, p3))
            prev_ctrl, cur = p2, p3
        elif up == "Q":
            p1, p2 = (nums[0] + ox, nums[1] + oy), (nums[2] + ox, nums[3] + oy)
            pts.extend(_quad(cur, p1, p2))
            prev_ctrl, cur = p1, p2
        elif up == "T":
            p1 = (2 * cur[0] - prev_ctrl[0], 2 * cur[1] - prev_ctrl[1]) if prev_cmd in "QT" and prev_ctrl else cur
            p2 = (nums[0] + ox, nums[1] + oy)
            pts.extend(_quad(cur, p1, p2))
            prev_ctrl, cur = p1, p2
        elif up == "A":
            p1 = (nums[5] + ox, nums[6] + oy)
            pts.extend(_arc(cur, nums[0], nums[1], nums[2], nums[3] != 0, nums[4] != 0, p1))
            cur = p1
        prev_cmd = up
    return [p for p in pts if all(math.isfinite(v) for v in p)]


class Along:
    """Positions along a polyline: at(s) -> (x, y, angle in degrees) at arc length s; None past either end."""

    def __init__(self, pts):
        self.pts = pts
        self.cum = [0.0]
        for a, b in zip(pts, pts[1:]):
            self.cum.append(self.cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        self.length = self.cum[-1] if pts else 0.0

    def at(self, s):
        if len(self.pts) < 2 or s < 0 or s > self.length:
            return None
        lo, hi = 0, len(self.cum) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.cum[mid] <= s:
                lo = mid
            else:
                hi = mid
        a, b = self.pts[lo], self.pts[lo + 1]
        seg = self.cum[lo + 1] - self.cum[lo]
        t = (s - self.cum[lo]) / seg if seg > 1e-12 else 0.0
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t,
                math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])))
