# SPDX-License-Identifier: AGPL-3.0-only
"""letter_spec's SVG arm and quad warp, hardened: made-up drawings only, no models, no network.

Plain script: prints "n/n passed", exit 1 on failure. Usage: <python> tests/test_letter_spec_hardening.py

What is checked, and why:
  - the gate (review finding 3): render_svg and render_svg_safe hand the rasteriser ONLY svg_safe.sanitise()'s bytes,
    never what they were given (the bytes the child gets are captured and compared); render_svg refuses a drawing the
    sanitiser had to cut; hostile drawings (an external entity, @import, url(file:...), scripts, images, outside links,
    javascript:, event handlers, feImage) are refused or reach the child cleaned; an unbounded blur is clamped; and the
    cheap pre-check no longer refuses what the sanitiser keeps (a <use> of "#id" draws);
  - the work folder (finding 6): the default is a fresh private folder per process (mode 700, random name, never the
    old fixed /tmp name another account could make first); a caller's folder open to others, under a folder every
    account can write into (no sticky bit), or belonging to another account is refused, and refused on EVERY draw, not
    only when svg_available() first answered;
  - the child's limits (finding 6): set before the drawing is read, required on its command line, and they bite (a
    big filtered drawing fails under a small memory or CPU limit, a small one draws);
  - the quad warp (R4b): the flat canvas is held within CANVAS_MAX_PX for corners far outside the frame (RAM measured in
    a fresh process), the reduction keeps the letters where they were, and the corner bound is in the spec's own pixels
    (a zoomed frame's quads are not cut or lost).
"""
import os
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from transapp.worker import letter_spec as L  # noqa: E402
from transapp.worker import svg_safe  # noqa: E402

passed = failed = 0
TMP = None


def check(name, ok, info=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL", name, info)


def raised(fn, kind):
    try:
        fn()
    except kind as e:
        return e
    except Exception:
        return None
    return None


NS = 'xmlns="http://www.w3.org/2000/svg"'
GOOD = ('<svg %s viewBox="0 0 200 100"><text x="10" y="60" font-family="comic" font-size="40" fill="#000000">Hi</text>'
        '</svg>' % NS)
BIG = ('<svg %s viewBox="0 0 4096 4096"><defs>'
       '<filter id="b" x="-50%%" y="-50%%" width="200%%" height="200%%"><feGaussianBlur stdDeviation="100"/></filter>'
       '</defs><rect x="0" y="0" width="4096" height="4096" fill="#ffffff" filter="url(#b)"/>'
       '<text x="100" y="2000" font-family="shout" font-size="900" fill="#000" filter="url(#b)">BOOM</text></svg>' % NS)


class Capture:
    """Stands in for the rasteriser: records the bytes it would be given, draws nothing."""

    def __init__(self):
        self.got = []

    def __call__(self, data, size, timeout, work_dir_arg):
        self.got.append(bytes(data))
        return Image.new("RGBA", tuple(size), (0, 0, 0, 0))


def captured(fn):
    """Run fn with the rasteriser captured (and svg_available forced on, so this holds on any machine)."""
    cap = Capture()
    orig_draw, orig_avail = L._draw_clean, L.svg_available
    L._draw_clean = cap
    L.svg_available = lambda *a, **k: (True, "")
    try:
        try:
            out = fn()
        except Exception as e:           # noqa: BLE001 - the caller looks at what was raised
            out = e
    finally:
        L._draw_clean, L.svg_available = orig_draw, orig_avail
    return out, cap.got


# ---------------------------------------------------------------- finding 3: only the sanitiser's bytes are drawn
def test_gate_proved():
    rewritten = ('<svg %s viewBox="0 0 200 100"><title>a title</title>'
                 '<text x="10" y="60" style="fill:#c00000;font-size:40px" font-family="comic">Hi</text></svg>' % NS)
    want = svg_safe.sanitise(rewritten, (200, 100))["svg"]
    out, got = captured(lambda: L.render_svg(rewritten, (200, 100)))
    check("gate: render_svg draws", isinstance(out, Image.Image), out)
    check("gate: the child got exactly one drawing", len(got) == 1, len(got))
    check("gate: render_svg hands the child the sanitiser's bytes", got and got[0] == want, got[:1])
    check("gate: what the child got is not what render_svg was given", got and got[0] != rewritten.encode(), None)
    check("gate: style= was rewritten, <title> dropped", got and b"style=" not in got[0] and b"<title" not in got[0],
          got[:1])
    check("gate: the colour survived as a plain attribute", got and b'fill="#c00000"' in got[0], got[:1])
    # render_svg_safe: the same bytes
    out, got = captured(lambda: L.render_svg_safe(rewritten, (200, 100)))
    check("gate: render_svg_safe draws", isinstance(out, tuple) and out[0] is not None and out[1]["drawn"], out)
    check("gate: render_svg_safe hands the child the sanitiser's bytes", got and got[0] == want, got[:1])
    # a drawing that already passed the sanitiser passes again, and draws the same
    out, got = captured(lambda: L.render_svg(want, (200, 100)))
    check("gate: a sanitised drawing passes render_svg again", isinstance(out, Image.Image) and len(got) == 1, out)
    check("gate: and is verified clean", got and svg_safe.verify(got[0]) == [], got[:1])
    # an unbounded blur reaches the child clamped
    blur = ('<svg %s viewBox="0 0 200 100"><defs><filter id="b"><feGaussianBlur stdDeviation="1e9"/></filter></defs>'
            '<text x="10" y="60" font-family="comic" font-size="40" filter="url(#b)">Hi</text></svg>' % NS)
    out, got = captured(lambda: L.render_svg(blur, (200, 100)))
    check("gate: an unbounded blur is drawn", isinstance(out, Image.Image), out)
    cap = int(svg_safe.FE_CAPS["stdDeviation"])
    check("gate: the blur reaches the child clamped", got and (b'stdDeviation="%d"' % cap) in got[0]
          and b"1e9" not in got[0], got[:1])


HOSTILE = {
    "an external entity": ('<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><svg %s viewBox="0 0 200 100">'
                           '<text x="1" y="50">&e;</text></svg>' % NS),
    "an @import": ('<svg %s viewBox="0 0 200 100"><style>@import url(http://evil.invalid/a.css);</style>'
                   '<text x="1" y="50">x</text></svg>' % NS),
    "a CSS url(file:)": ('<svg %s viewBox="0 0 200 100"><text x="1" y="50" style="fill:url(file:///etc/passwd)">x'
                         '</text></svg>' % NS),
    "an outside url()": ('<svg %s viewBox="0 0 200 100"><text x="1" y="50" fill="url(http://evil.invalid/x#y)">x'
                         '</text></svg>' % NS),
    "a script": '<svg %s viewBox="0 0 200 100"><script>alert(1)</script><text x="1" y="50">x</text></svg>' % NS,
    "an image": ('<svg %s viewBox="0 0 200 100"><image href="file:///etc/passwd"/><text x="1" y="50">x</text></svg>'
                 % NS),
    "an outside <use>": ('<svg %s xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 100">'
                         '<use xlink:href="http://evil.invalid/a.svg#x"/><text x="1" y="50">x</text></svg>' % NS),
    "a javascript: link": ('<svg %s viewBox="0 0 200 100"><a href="javascript:alert(1)"><text x="1" y="50">x</text>'
                           '</a></svg>' % NS),
    "an event handler": '<svg %s viewBox="0 0 200 100" onload="alert(1)"><text x="1" y="50">x</text></svg>' % NS,
    "a foreignObject": ('<svg %s viewBox="0 0 200 100"><foreignObject><p>x</p></foreignObject>'
                        '<text x="1" y="50">x</text></svg>' % NS),
    "an feImage": ('<svg %s viewBox="0 0 200 100"><filter id="f"><feImage href="file:///etc/passwd"/></filter>'
                   '<text x="1" y="50" filter="url(#f)">x</text></svg>' % NS),
}
BAD_BYTES = (b"evil.invalid", b"file:", b"passwd", b"<script", b"@import", b"javascript", b"onload", b"<image",
             b"feImage", b"foreignObject", b"ENTITY")


def test_gate_hostile():
    for what, svg in HOSTILE.items():
        out, got = captured(lambda s=svg: L.render_svg(s, (200, 100)))
        refused = isinstance(out, L.SpecError)
        check("hostile: %s is refused or cleaned by render_svg" % what, refused or isinstance(out, Image.Image), out)
        if refused:
            check("hostile: nothing of %s reached the child" % what, got == [], got[:1])
            check("hostile: the refusal is a plain sentence", "refused" in str(out) or "never needs" in str(out), out)
        else:
            check("hostile: %s reached the child as the sanitiser wrote it" % what,
                  got and got[0] == svg_safe.sanitise(svg, (200, 100))["svg"], got[:1])
            check("hostile: nothing of %s is left in what the child got" % what,
                  got and not any(b in got[0] for b in BAD_BYTES), got[:1])
        # the lenient way: drawn without the hostile part, and the report says so
        out, got = captured(lambda s=svg: L.render_svg_safe(s, (200, 100)))
        if got:
            check("hostile: render_svg_safe gives the child no part of %s" % what,
                  not any(b in got[0] for b in BAD_BYTES) and svg_safe.verify(got[0]) == [], got[:1])
    # strict: a drawing the sanitiser had to cut is refused by render_svg, drawn in part by render_svg_safe
    cut = '<svg %s viewBox="0 0 200 100"><text x="1" y="50">x<animate attributeName="x" to="9"/></text></svg>' % NS
    out, got = captured(lambda: L.render_svg(cut, (200, 100)))
    check("strict: render_svg refuses a drawing the sanitiser cut", isinstance(out, L.SpecError) and got == [], out)
    out, got = captured(lambda: L.render_svg_safe(cut, (200, 100)))
    check("lenient: render_svg_safe draws the rest and reports the cut",
          isinstance(out, tuple) and out[1]["drawn"] and out[1]["unsafe"] and len(got) == 1, out)


def test_gate_aligned():
    use = ('<svg %s viewBox="0 0 200 100"><defs><text id="t" font-family="comic" font-size="40">Hi</text></defs>'
           '<use href="#t" x="20" y="60"/></svg>' % NS)
    check("aligned: the pre-check lets a <use> of #id through", isinstance(L.sanitize_svg(use), bytes))
    out, got = captured(lambda: L.render_svg(use, (200, 100)))
    check("aligned: render_svg draws a sanitised <use>", isinstance(out, Image.Image) and len(got) == 1, out)
    check("aligned: the <use> is still in what the child got", got and b"<use" in got[0], got[:1])
    ok, _why = L.svg_available()
    if not ok:
        check("aligned: real draws skipped without librsvg", True)
        return
    img = L.render_svg(use, (200, 100))
    check("aligned: the <use> really draws ink", (np.asarray(img)[:, :, 3] > 32).sum() > 50)
    a = np.asarray(L.render_svg(GOOD, (200, 100))).astype(int)
    b = np.asarray(L.render_svg(svg_safe.sanitise(GOOD, (200, 100))["svg"], (200, 100))).astype(int)
    check("aligned: a sanitised drawing draws the same as its source", np.abs(a - b).max() <= 1, np.abs(a - b).max())


# ---------------------------------------------------------------- finding 6: the work folder
def mode(p):
    return stat.S_IMODE(os.lstat(p).st_mode)


def test_work_folder_default():
    import getpass
    saved = dict(L._WORK)
    L._WORK.update({"dir": None, "own": None})
    try:
        d = L.work_dir()
        check("folder: the default is made", os.path.isdir(d), d)
        check("folder: the default is mode 700", mode(d) == 0o700, oct(mode(d)))
        check("folder: the default is this user's", os.lstat(d).st_uid == os.geteuid())
        check("folder: the default has a random name, not the old fixed one",
              os.path.basename(d).startswith("transapp-letter-spec-")
              and os.path.basename(d) != "transapp-letter-spec-%s" % getpass.getuser(), d)
        check("folder: the default is kept for the process", L.work_dir() == d, (L.work_dir(), d))
        for sub in ("cache", "data"):
            check("folder: %s inside is mode 700" % sub, mode(os.path.join(d, sub)) == 0o700,
                  oct(mode(os.path.join(d, sub))))
        # the old fixed name, made first and opened to all by "another account", is never used
        old = os.path.join(tempfile.gettempdir(), "transapp-letter-spec-%s" % getpass.getuser())
        made = not os.path.exists(old)
        if made:
            os.makedirs(old)
            os.chmod(old, 0o777)
        try:
            L._WORK.update({"dir": None, "own": None})
            d2 = L.work_dir()
            check("folder: a planted folder of the old name is not used", os.path.realpath(d2) != os.path.realpath(old),
                  d2)
            e = raised(lambda: L.work_dir(old), L.SvgUnavailable) if mode(old) & 0o077 else True
            check("folder: the planted folder is refused when a caller names it", e is not None, e)
        finally:
            if made:
                os.rmdir(old)
            if L._WORK["own"] and L._WORK["own"] != d:
                import shutil
                shutil.rmtree(L._WORK["own"], ignore_errors=True)
    finally:
        L._WORK.clear()
        L._WORK.update(saved)


def test_work_folder_refusals():
    base = tempfile.mkdtemp(prefix="hard-", dir=TMP)
    # a caller's missing folder is made 700
    new = os.path.join(base, "made")
    check("folder: a caller's missing folder is made", L.work_dir(new) == os.path.realpath(new), new)
    check("folder: and made mode 700", mode(new) == 0o700, oct(mode(new)))
    L.configure(work_dir=os.path.join(base, "configured"))
    check("folder: configure() makes a missing folder 700", mode(os.path.join(base, "configured")) == 0o700)
    L._WORK["dir"] = None
    # a folder open to others
    open_ = os.path.join(base, "open")
    os.makedirs(open_)
    for m in (0o770, 0o755, 0o707):
        os.chmod(open_, m)
        e = raised(lambda: L.work_dir(open_), L.SvgUnavailable)
        check("folder: a folder of mode %o is refused" % m, e is not None and "700" in str(e), e)
    ok, why = L.svg_available(open_)
    check("folder: svg_available says no, with the reason", ok is False and "700" in why, (ok, why))
    # under a folder every account can write into, without the sticky bit
    wild = os.path.join(base, "wild")
    os.makedirs(wild)
    inner = os.path.join(wild, "inner")
    os.chmod(wild, 0o777)
    try:
        e = raised(lambda: L.work_dir(inner), L.SvgUnavailable)
        check("folder: a folder under a world-writable folder is refused", e is not None and "every account" in str(e), e)
        os.chmod(wild, 0o1777)
        check("folder: with the sticky bit (as /tmp) it is accepted", L.work_dir(inner) == os.path.realpath(inner))
    finally:
        os.chmod(wild, 0o700)
    # a link is followed and its target checked; the real path is used
    target = os.path.join(base, "target")
    link = os.path.join(base, "link")
    os.makedirs(target, mode=0o700)
    os.symlink(target, link)
    check("folder: a link resolves to its private target", L.work_dir(link) == os.path.realpath(target))
    os.chmod(target, 0o777)
    check("folder: a link to an open folder is refused", raised(lambda: L.work_dir(link), L.SvgUnavailable) is not None)
    os.chmod(target, 0o700)
    # a folder of another account (simulated: this process claims another uid)
    mine = os.path.join(base, "mine")
    L.work_dir(mine)
    orig = os.geteuid
    os.geteuid = lambda: orig() + 4242
    try:
        e = raised(lambda: L.work_dir(mine), L.SvgUnavailable)
    finally:
        os.geteuid = orig
    check("folder: a folder of another account is refused", e is not None and "another account" in str(e), e)
    # refused on EVERY draw: svg_available may have said yes before the folder was opened up
    ok, _why = L.svg_available(mine)
    if ok:
        os.chmod(mine, 0o777)
        try:
            e = raised(lambda: L.render_svg(GOOD, (200, 100), work_dir_arg=mine), L.SvgUnavailable)
            check("folder: a folder opened after svg_available said yes is refused at the draw", e is not None, e)
            layer, rep = L.render_svg_safe(GOOD, (200, 100), work_dir_arg=mine)
            check("folder: render_svg_safe reports it and draws nothing",
                  layer is None and rep["status"] == "draw_failed" and any("700" in p for p in rep["problems"]),
                  rep["problems"][-1:])
        finally:
            os.chmod(mine, 0o700)
        layer, rep = L.render_svg_safe(GOOD, (200, 100), work_dir_arg=mine)
        check("folder: closed again, it draws", layer is not None and rep["drawn"], rep["status"])


# ---------------------------------------------------------------- finding 6: the child's limits
def test_child_limits():
    src = L._CHILD_SRC
    check("limits: the child sets them before it reads the drawing",
          src.index("def limit(") < src.rindex("limit(mem_mb, cpu_s, file_mb)") < src.index("sys.stdin"))
    for name in ("RLIMIT_AS", "RLIMIT_CPU", "RLIMIT_FSIZE", "RLIMIT_CORE"):
        check("limits: the child sets %s" % name, name in src, name)
    env = L._svg_env(L.work_dir(os.path.join(TMP, "envcheck")))
    check("limits: few malloc arenas and threads", env.get("MALLOC_ARENA_MAX") == "2" and env.get("RAYON_NUM_THREADS") == "2",
          env)
    check("limits: the defaults are sane", 512 <= L._CHILD_MEM_MB <= 4096 and 10 <= L._CHILD_CPU_S <= 600
          and 1 <= L._CHILD_FILE_MB <= 1024, (L._CHILD_MEM_MB, L._CHILD_CPU_S, L._CHILD_FILE_MB))
    ok, _why = L.svg_available()
    if not ok:
        check("limits: real draws skipped without librsvg", True)
        return
    d = L.work_dir(os.path.join(TMP, "limits"))
    child = L.raster_child(d)
    r = subprocess.run([L.RASTER_PY, "-I", child, "10", "10"], input=b"<svg/>", capture_output=True, timeout=60,
                       env=L._svg_env(d), cwd=d)
    check("limits: the child refuses to draw without its limits", r.returncode == 2 and not r.stdout, r.returncode)
    saved = (L._CHILD_MEM_MB, L._CHILD_CPU_S)
    try:
        L._CHILD_MEM_MB = 256
        img = L.render_svg(GOOD, (200, 100), work_dir_arg=d)
        check("limits: a small drawing draws within 256 MB", img.size == (200, 100))
        e = raised(lambda: L.render_svg(BIG, (4096, 4096), work_dir_arg=d), L.RasterError)
        check("limits: a big filtered drawing fails within 256 MB", e is not None, e)
        L._CHILD_MEM_MB = saved[0]
        L._CHILD_CPU_S = 1
        e = raised(lambda: L.render_svg(BIG, (4096, 4096), work_dir_arg=d), L.RasterError)
        check("limits: a big filtered drawing fails within 1 CPU second", e is not None, e)
    finally:
        L._CHILD_MEM_MB, L._CHILD_CPU_S = saved


# ---------------------------------------------------------------- R4b + the corner bound: the quad warp
def ink_box(layer):
    a = np.asarray(layer)[:, :, 3] > 128
    ys, xs = np.nonzero(a)
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) if len(xs) else None


def test_quad_zoomed_frame():
    f = L.frame_for([100, 100, 300, 160], 800, 1200)
    s = f["scale"]
    check("zoomed: the frame is zoomed (scale > 1)", s > 1, s)
    fw, fh = f["size"]
    for name, x0 in (("left", 0.05), ("right", 0.60)):
        q = [[x0 * fw, 0.40 * fh], [(x0 + 0.30) * fw, 0.40 * fh], [(x0 + 0.30) * fw, 0.60 * fh], [x0 * fw, 0.60 * fh]]
        layer, log = L.render_spec({"face": "comic", "letter_height_px": 0.10 * fh, "lines": ["QUAD"], "quad": q}, f)
        box = ink_box(layer)
        qb = (q[0][0] / s, q[0][1] / s, q[2][0] / s, q[2][1] / s)
        check("zoomed: the %s quad draws" % name, box is not None, log)
        if box:
            check("zoomed: the %s quad's ink lies inside its corners" % name,
                  box[0] >= qb[0] - 2 and box[1] >= qb[1] - 2 and box[2] <= qb[2] + 2 and box[3] <= qb[3] + 2, (box, qb))
        # quad_size_px is in the spec's own pixels: the corners were not pulled in
        check("zoomed: the %s quad keeps its size" % name,
              abs(log["quad_size_px"][0] - 0.30 * fw) <= 2 and abs(log["quad_size_px"][1] - 0.20 * fh) <= 2,
              (log["quad_size_px"], 0.30 * fw, 0.20 * fh))


def test_quad_reduction_keeps_place():
    w, h = 400, 200
    raw = {"face": "comic", "letter_height_px": 30, "lines": ["HELLO"],
           "quad": [[60, 50], [340, 70], [330, 150], [70, 140]]}
    spec = L._norm_spec(raw)
    spec["_quad_limit"] = (-w, -h, 2.0 * w, 2.0 * h)
    ss = L._ss_for(w, h)
    k = float(ss)
    full, log_full = L._with_quad(dict(spec), k, w, h, ss)
    saved = L.CANVAS_MAX_PX
    L.CANVAS_MAX_PX = 30_000
    try:
        small, log_small = L._with_quad(dict(spec), k, w, h, ss)
    finally:
        L.CANVAS_MAX_PX = saved
    check("reduce: a full-size warp is not reduced", "quad_reduced" not in log_full, log_full.get("quad_reduced"))
    check("reduce: a canvas past the cap is reduced, and the log says so", 0 < log_small.get("quad_reduced", 1) < 1,
          log_small.get("quad_reduced"))
    a, b = ink_box(full), ink_box(small)
    check("reduce: the letters stay where they were", a and b and max(abs(x - y) for x, y in zip(a, b)) <= 3, (a, b))
    check("reduce: the drawn letter height is reported the same",
          log_full["letter_height_drawn_px"] == log_small["letter_height_drawn_px"],
          (log_full["letter_height_drawn_px"], log_small["letter_height_drawn_px"]))


RAM_CHILD = r'''
import resource, sys
sys.path.insert(0, sys.argv[1])
sys.dont_write_bytecode = True
from transapp.worker import letter_spec as L
r0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
spec = {"face": "comic", "letter_height_px": 60, "lines": ["HELLO"],
        "quad": [[-1e5, -1e5], [1e5, -1e5], [1e5, 1e5], [-1e5, 1e5]]}
layer, log = L.render_spec(spec, (int(sys.argv[2]), int(sys.argv[3])))
print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - r0) // 1024, log.get("quad_reduced"))
'''


def test_quad_ram():
    """Corners 1e5 px out on a 4000 x 4000 frame and on a webtoon strip: before the cap the flat canvas was 9 x the
    drawing canvas (+1.2 GB measured); held within CANVAS_MAX_PX it is about +370 MB. Each in a fresh process."""
    for w, h in ((4000, 4000), (800, 20000)):
        r = subprocess.run([sys.executable, "-c", RAM_CHILD, ROOT, str(w), str(h)], capture_output=True, text=True,
                           timeout=300)
        parts = (r.stdout.strip().split() or ["-1", "None"])
        grew = int(parts[0]) if parts[0].lstrip("-").isdigit() else -1
        check("ram: a far-out quad on a %dx%d frame draws" % (w, h), r.returncode == 0 and grew >= 0,
              r.stderr[-300:])
        check("ram: and stays under 600 MB (was +1.2 GB)", 0 <= grew <= 600, grew)
        check("ram: the warp canvas was reduced", parts[1] not in ("None", ""), parts)


def main():
    global TMP
    sys.dont_write_bytecode = True
    TMP = tempfile.mkdtemp(prefix="ls37-hard-")
    try:
        for fn in (test_gate_proved, test_gate_hostile, test_gate_aligned, test_work_folder_default,
                   test_work_folder_refusals, test_child_limits, test_quad_zoomed_frame, test_quad_reduction_keeps_place,
                   test_quad_ram):
            fn()
    finally:
        import shutil
        for root, dirs, _files in os.walk(TMP):
            for x in dirs:
                p = os.path.join(root, x)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
        shutil.rmtree(TMP, ignore_errors=True)
    print("%d/%d passed" % (passed, passed + failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
