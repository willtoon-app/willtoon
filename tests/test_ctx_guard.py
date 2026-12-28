# SPDX-License-Identifier: AGPL-3.0-only
"""The page context guard: a page request must fit the translator model's context.

jobs._fit estimates the request (the server's tokenizer, else a bound from above; the picture's fixed cost; the reply room)
against the context the server reports (/props, else llm.ctx), minus llm.ctx_margin. Too big: first the optional context is
left out (the page's other lines, the page before, the glossary entries the page does not print), then the page's pieces are
asked in two parts in reading order (jobs._split_page), at most quarters, merged back with their ids; a quarter still too big
fails the page with a plain message. The line retry and the page re-ask go through the same guard (an optional request that
does not fit is left out, the first answer stays).

Made-up text only; stand-in model objects and a stand-in llama-server (127.0.0.1); no model, no GPU.
Usage: <python> tests/test_ctx_guard.py"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
from transapp import jobs as jobs_mod, llm as llm_mod, translate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402

check = Check()
OPTS = {"src": "ja", "dst": "en", "picture": False}
PIECES_HEAD = translate.PIECES_HEAD


def count(text):
    """The stand-in tokenizer: one token per character (predictable sizes)."""
    return len(text or "")


def unit(i, text):
    return {"id": i, "kind": "bubble", "src": text}


UNITS = [unit(i, f"これは{i}番目のとても長い台詞で、皆さんに大事なことを伝えます。") for i in range(1, 5)]

# ---------------------------------------------------------------- rough_tokens: a bound above the real count
check(translate.rough_tokens("") == 1, "rough_tokens: an empty text is one token at most")
check(translate.rough_tokens("abc" * 100) >= 100, "rough_tokens: ASCII at one token per three characters or more")
check(translate.rough_tokens("あ" * 100) >= 100, "rough_tokens: one token per Japanese character or more")
check(translate.rough_tokens("한국어" * 50) >= 150, "rough_tokens: one token per Hangul character or more")
check(translate.rough_tokens("あ" * 100) > translate.rough_tokens("a" * 100), "rough_tokens: CJK counts more than ASCII")

# ---------------------------------------------------------------- estimate_tokens
base = translate.estimate_tokens(UNITS, "ja", "en", OPTS, count=count)
check(base > translate.answer_room(UNITS), "estimate: the prompt and the reply room both count")
check(translate.estimate_tokens(UNITS, "ja", "en", OPTS, prev="P" * 500, count=count) >= base + 500,
      "estimate: the page before counts")
check(translate.estimate_tokens(UNITS, "ja", "en", OPTS, same_page="S" * 500, count=count) >= base + 500,
      "estimate: the page's other lines count")
check(translate.estimate_tokens(UNITS, "ja", "en", OPTS, prev="P" * 9000, count=count)
      == translate.estimate_tokens(UNITS, "ja", "en", OPTS, prev="P" * 2500, count=count),
      "estimate: the page before is counted as sent (its first 2,500 characters)")
pic = translate.estimate_tokens(UNITS, "ja", "en", OPTS, picture=True, count=count, picture_tokens=700)
check(pic >= base + 700, f"estimate: the picture's fixed cost counts ({pic} vs {base})")
check(translate.estimate_tokens(UNITS, "ja", "en", OPTS, retry=True, count=count) > base,
      "estimate: a retry's extra rules count")

# ---------------------------------------------------------------- printed_glossary
G = {"タロウ": "Taro", "花子": "Hanako", "これは": "This is"}
check(translate.printed_glossary(G, UNITS) == {"これは": "This is"},
      f"printed_glossary: only the entries the page prints ({translate.printed_glossary(G, UNITS)})")
check(translate.printed_glossary({}, UNITS) == {} and translate.printed_glossary(None, UNITS) == {},
      "printed_glossary: no glossary, nothing")

# ---------------------------------------------------------------- fit_context: the trim order
PREV, SAME = "前" * 2000, "同" * 2000
GLOSS = {f"名前{i}": f"Name{i}" for i in range(60)}
GLOSS["これは"] = "This is"


def est(g=GLOSS, p=PREV, s=SAME):
    return translate.estimate_tokens(UNITS, "ja", "en", OPTS, g, p, s, count=count)


full, no_same, no_prev = est(), est(s=""), est(p="", s="")
no_gloss = est(g={"これは": "This is"}, p="", s="")
check(full > no_same > no_prev > no_gloss, f"fixture: each trim step makes the request smaller "
      f"({full} > {no_same} > {no_prev} > {no_gloss})")
M = 100


def fit(n_ctx, g=GLOSS, p=PREV, s=SAME):
    return translate.fit_context(UNITS, "ja", "en", OPTS, g, p, s, n_ctx, count=count, margin=M)


f = fit(full + M)
check(f["fits"] and f["trimmed"] == [] and f["prev"] == PREV and f["same_page"] == SAME and f["glossary"] == GLOSS,
      "fit_context: a request that fits is sent as it is")
f = fit(full + M - 1)
check(f["fits"] and f["trimmed"] == ["same_page"] and f["same_page"] == "" and f["prev"] == PREV,
      f"fit_context: first the page's other lines are left out ({f.get('trimmed')})")
f = fit(no_same + M - 1)
check(f["fits"] and f["trimmed"] == ["same_page", "prev"] and f["prev"] == "" and f["glossary"] == GLOSS,
      f"fit_context: then the page before ({f.get('trimmed')})")
f = fit(no_prev + M - 1)
check(f["fits"] and f["trimmed"] == ["same_page", "prev", "glossary"] and f["glossary"] == {"これは": "This is"},
      f"fit_context: then the glossary entries the page does not print; the printed one stays ({f.get('trimmed')})")
f = fit(no_gloss + M - 1)
check(not f["fits"] and f["tokens"] == no_gloss and f["limit"] == no_gloss - 1,
      "fit_context: still too big -> fits False with the size and the limit (the caller splits)")
f = fit(no_prev + M - 1, s="")
check(f["fits"] and f["trimmed"] == ["prev", "glossary"], f"fit_context: a step with nothing to leave out is skipped "
      f"({f.get('trimmed')})")
f = fit(10 ** 6, g={"タロウ": "Taro"}, p="", s="")
check(f["fits"] and f["trimmed"] == [] and f["tokens"] <= 10 ** 6 - M, "fit_context: a big context, nothing left out")

# ---------------------------------------------------------------- halves
a, b = translate.halves(UNITS, UNITS)
check([u["id"] for u in a] == [1, 2] and [u["id"] for u in b] == [3, 4], "halves: four pieces -> 2 + 2 in reading order")
five = UNITS + [unit(5, "五番目")]
a, b = translate.halves(five, five)
check([u["id"] for u in a] == [1, 2, 3] and [u["id"] for u in b] == [4, 5], "halves: five pieces -> 3 + 2")
junk = unit(9, "ic")
mixed = [UNITS[0], junk, UNITS[1], UNITS[2], UNITS[3]]
a, b = translate.halves(mixed, UNITS)
check([u["id"] for u in a] == [1, 9, 2] and [u["id"] for u in b] == [3, 4],
      "halves: a stray piece stays with its neighbours, the asked pieces split 2 + 2")
a, b = translate.halves(UNITS[:1], UNITS[:1])
check(len(a) == 1 and b == [], "halves: one piece cannot be split")


# ---------------------------------------------------------------- jobs: the guard around real page requests
class Model:
    """A stand-in model with the guard's calls: context n_ctx, one token per character; it answers each request's pieces
    "TR<id>" unless `script` gives a reply for that request's piece ids (a tuple -> list of lines)."""
    vision = False
    mode = "external"
    picture_tokens = 768

    def __init__(self, n_ctx, margin=M, script=None):
        self.n_ctx, self.ctx_margin, self.script = n_ctx, margin, dict(script or {})
        self.requests = []

    def context_size(self):
        return self.n_ctx

    def count_tokens(self, text):
        return count(text)

    def complete(self, messages, max_tokens=2000, schema=None, name="reply", timeout=900, temperature=0.3):
        user = messages[-1]["content"]
        text = next(p["text"] for p in user if p.get("type") == "text")
        pieces = [json.loads(l) for l in text.split(PIECES_HEAD, 1)[1].splitlines() if l.strip()]
        ids = tuple(p["id"] for p in pieces)
        self.requests.append({"ids": ids, "text": text, "tokens": count(messages[0]["content"]) + count(text),
                              "max_tokens": max_tokens})
        lines = self.script.get(ids)
        if lines is None:
            lines = [{"id": p["id"], "start": p["text"][:4], "text": f"TR{p['id']} line number {p['id']} here."}
                     for p in pieces]
        return json.dumps({"lines": lines, "names": []}, ensure_ascii=False)


root = tmp_root("ctx_guard_")
cfg = make_cfg(root, "http://127.0.0.1:9")
logs = []


def run(model, units=UNITS, glossary=None, prev="", same_page=""):
    logs.clear()
    jobs = Jobs(cfg, model, None, start=False, recover=False, log=logs.append)
    return jobs._translate_page("x", "001", units, glossary or {}, prev, OPTS, same_page=same_page)


def size(units, g=None, p="", s="", retry=False):
    return translate.estimate_tokens(units, "ja", "en", OPTS, g or {}, p, s, retry=retry, count=count)


def lines_of(res, units=UNITS):
    return [res["units"][str(u["id"])]["tr"] for u in units]


WANT = [f"TR{i} line number {i} here." for i in range(1, 5)]


def ctx_of(units):
    """The page's other lines a later part gets (jobs._split_page): the earlier part's "source -> line"."""
    return "\n".join(f"{u['src']} -> TR{u['id']} line number {u['id']} here." for u in units)

# a page that fits: one request, as before
m = Model(size(UNITS) + M)
res = run(m)
check([r["ids"] for r in m.requests] == [(1, 2, 3, 4)] and lines_of(res) == WANT,
      f"a page that fits: one request, all lines ({[r['ids'] for r in m.requests]})")
check(not any("tokens" in x for x in logs), "a page that fits: nothing logged by the guard")

# the page before left out, the request still whole
m = Model(size(UNITS, p=PREV) + M - 1)
res = run(m, prev=PREV)
check([r["ids"] for r in m.requests] == [(1, 2, 3, 4)] and "The page before" not in m.requests[0]["text"]
      and lines_of(res) == WANT, "too big with the page before: sent once without it")
check(any("sent without the page before" in x for x in logs), "the trim is logged")

# a page asked in halves: two requests in reading order, merged with ids, every line once
m = Model(size(UNITS[:2], s=ctx_of(UNITS[:2])) + M)
res = run(m)
check([r["ids"] for r in m.requests] == [(1, 2), (3, 4)],
      f"too big even without context: asked in two parts, reading order ({[r['ids'] for r in m.requests]})")
check(lines_of(res) == WANT and sorted(res["units"]) == ["1", "2", "3", "4"],
      "the parts merged: every piece has its own line, none lost or doubled")
check("TR1 line number 1 here." in m.requests[1]["text"] and "already translated" in m.requests[1]["text"],
      "the second part gets the first part's lines as the page's other lines (context)")
check(all(r["tokens"] + translate.answer_room([u for u in UNITS if u["id"] in r["ids"]]) <= m.n_ctx - M
          for r in m.requests), "each part's request fits under the context minus the margin")
check(any("asked in two parts" in x for x in logs), "the split is logged")

# a page asked in quarters
m = Model(size(UNITS[:1], s=ctx_of(UNITS[:1])) + M)
res = run(m)
check([r["ids"] for r in m.requests] == [(1,), (2,), (3,), (4,)],
      f"halves too big too: quarters, in order ({[r['ids'] for r in m.requests]})")
check(lines_of(res) == WANT, "quarters merged: every line on its own piece")

# a quarter still too big: a plain failure, no request sent
m = Model(size(UNITS[:1]) + M - 1)
try:
    run(m)
    check(False, "a quarter too big must fail the page")
except RuntimeError as e:
    check("four parts" in str(e) and "llm.ctx" in str(e) and "001" in str(e),
          f"a quarter too big: the page fails with a plain message ({str(e)[:90]}…)")
check(m.requests == [], "a page that cannot fit sends nothing (no half page stored)")

# one piece alone too big: it cannot be split
m = Model(size(UNITS[:1]) + M - 1)
try:
    run(m, units=UNITS[:1])
    check(False, "one piece too big must fail")
except RuntimeError as e:
    check("four parts" in str(e), "one piece too big: the same plain failure")

# eight pieces: quarters of two; a ninth level is never tried
EIGHT = [unit(i, f"台詞{i}は少し長めの一文で、話の続きを伝えます。") for i in range(1, 9)]
m = Model(size(EIGHT[:2], s=ctx_of(EIGHT[:2])) + M)
res = run(m, units=EIGHT)
check([r["ids"] for r in m.requests] == [(1, 2), (3, 4), (5, 6), (7, 8)],
      f"eight pieces: four requests of two ({[r['ids'] for r in m.requests]})")
check([res["units"][str(i)]["tr"] for i in range(1, 9)] == [f"TR{i} line number {i} here." for i in range(1, 9)],
      "eight pieces merged in order")
m = Model(size(EIGHT[:1], s=ctx_of(EIGHT[:1])) + M)
try:
    run(m, units=EIGHT)
    check(False, "eighths are never tried")
except RuntimeError as e:
    check("four parts" in str(e), "past quarters the page fails (at most one more split after the halves)")

# the dup-id repair (20d640f) inside a part: the first half's reply splits piece 1 over two id-1 lines and gives piece 2
# none; it is asked again once (same reply), then the two pieces alone; a piece that gets nothing then keeps its two halves
# put together, with the mark. Merged with the second half
SPLIT = [{"id": 1, "start": "これは1番目", "text": "TR1 first half."}, {"id": 1, "start": "皆さんに大事", "text": "TR1 second half."}]
m = Model(size(UNITS[:2], s=ctx_of(UNITS[:2])) + M, script={(1, 2): SPLIT})
res = run(m)
asked = [r["ids"] for r in m.requests]
check(asked.count((1, 2)) >= 2 and (3, 4) in asked, f"a repeated id inside a part: that part asked again ({asked})")
check(res["units"]["1"]["tr"] == WANT[0] and res["units"]["2"]["tr"] == WANT[1] and not res["units"]["1"].get("faults"),
      f"the split piece and the one left out: asked alone, whole ({res['units']['1']})")
check(all(r["tokens"] + r["max_tokens"] <= m.n_ctx - M for r in m.requests), "… under the limit too")
m = Model(size(UNITS[:2], s=ctx_of(UNITS[:2])) + M, script={(1, 2): SPLIT, (1,): [{"id": 1, "start": "", "text": ""}]})
res = run(m)
check(res["units"]["1"]["tr"] == "TR1 first half. TR1 second half." and res["units"]["1"].get("faults") == ["joined"],
      f"the split piece, nothing to be had alone: joined back and marked ({res['units']['1']})")
check(res["units"]["3"]["tr"] == WANT[2] and res["units"]["4"]["tr"] == WANT[3], "the other part's lines are untouched")
check(sorted(res["units"]) == ["1", "2", "3", "4"], "every id once in the merged page")

# a redo of lines by hand (same_page given) keeps its redo rules when the guard leaves same_page out
m = Model(size(UNITS[:2]) + M + 50)
res = run(m, units=UNITS[:2], same_page="他" * 2000)
check([r["ids"] for r in m.requests] == [(1, 2)] and "already translated" not in m.requests[0]["text"],
      "a redo whose other lines do not fit: sent without them, once")
check(lines_of(res, UNITS[:2]) == WANT[:2], "the redo's lines come back")

# the line retry goes through the guard: an empty line is asked again with the other lines as context, trimmed to fit
EMPTY2 = [{"id": 1, "start": "これは1", "text": "TR1 line number 1 here."}, {"id": 2, "start": "これは2", "text": ""}]
need = max(size(UNITS[:2]), size(UNITS[1:2], retry=True))
m = Model(need + M, script={(1, 2): EMPTY2})
res = run(m, units=UNITS[:2])
asked = [r["ids"] for r in m.requests]
check((2,) in asked and res["units"]["2"]["tr"] == WANT[1], f"a line retry still runs under the guard ({asked})")
check(all(r["tokens"] + r["max_tokens"] <= m.n_ctx - M for r in m.requests),
      "every request, the retry too, under the limit with its reply room")
retry_text = next(r["text"] for r in m.requests if r["ids"] == (2,))
with_ctx = size(UNITS[1:2], s=ctx_of(UNITS[:1]), retry=True)
check(("already translated" in retry_text) == (with_ctx <= need),
      f"the retry carries the other line only when it fits ({with_ctx} vs {need})")

# a retry that cannot fit even alone: not asked, the first answer and its mark stay, logged
m = Model(size(UNITS[:2]) + M, script={(1, 2): EMPTY2})
if size(UNITS[1:2], retry=True) > size(UNITS[:2]):
    res = run(m, units=UNITS[:2])
    check([r["ids"] for r in m.requests] == [(1, 2)] and res["units"]["2"]["tr"] == ""
          and any("not asked again" in x for x in logs), "a retry too big even alone: left out, logged, nothing lost")
else:
    check(False, "fixture: the retry's rules make one line's retry larger than the two-line page")

# two bad lines whose retry fits only one at a time: asked in two parts, both fixed
EMPTY12 = [{"id": 1, "start": "これは1", "text": ""}, {"id": 2, "start": "これは2", "text": ""}]
need = max(size(UNITS[:2]), size(UNITS[:1], retry=True), size(UNITS[1:2], retry=True))
m = Model(need + M, script={(1, 2): EMPTY12})
res = run(m, units=UNITS[:2])
asked = [r["ids"] for r in m.requests]
check(asked[:1] == [(1, 2)] and (1,) in asked and (2,) in asked and lines_of(res, UNITS[:2]) == WANT[:2],
      f"a retry too big for two lines: asked line by line, both fixed ({asked})")

# an unguarded stand-in (no context_size): the page is asked as before
class Bare:
    vision = False

    def __init__(self):
        self.asked = 0

    def complete(self, messages, **kw):
        self.asked += 1
        return json.dumps({"lines": [{"id": 1, "start": "これは1", "text": "TR1 line number 1 here."}], "names": []})


bm = Bare()
logs.clear()
Jobs(cfg, bm, None, start=False, recover=False, log=logs.append)._translate_page("x", "001", UNITS[:1], {}, "", OPTS)
check(bm.asked == 1, "a model without the guard's calls is asked as before")


# ---------------------------------------------------------------- llm.Llm: /props, /tokenize, the fallbacks
class Srv:
    def __init__(self, props=True, tokenize=True, n_ctx=16384):
        self.calls = []
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                me.calls.append(self.path)
                if self.path == "/props" and props:
                    return self._send(200, {"default_generation_settings": {"n_ctx": n_ctx}})
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                me.calls.append(self.path)
                if self.path == "/tokenize" and tokenize:
                    return self._send(200, {"tokens": list(range((len(body.get("content", "")) + 1) // 2))})
                return self._send(404, {"error": "not found"})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


def llm_for(url, **over):
    c = make_cfg(root, url)
    c["llm"].update(over)
    return llm_mod.Llm(c)


s = Srv()
L = llm_for(s.url + "/v1")
check(L.context_size() == 16384, f"context_size: llama-server's /props n_ctx, not the configured 32768 ({L.context_size()})")
check(L.context_size() == 16384 and s.calls.count("/props") == 1, "context_size: asked once, then remembered")
check(L.count_tokens("abcd") == 2 and L.count_tokens("abcd") == 2 and s.calls.count("/tokenize") == 1,
      "count_tokens: the server's /tokenize (root of a /v1 URL), cached per text")
check(L.picture_tokens == 768 and L.ctx_margin == 2400, "defaults: picture 768 tokens, margin 2,400")
s.stop()

s = Srv(props=False, tokenize=False)
L = llm_for(s.url, ctx=20000)
check(L.context_size() == 20000, "no /props: the configured llm.ctx")
n1 = L.count_tokens("あいう")
n2 = L.count_tokens("かきく")
check(n1 == translate.rough_tokens("あいう") and n2 == translate.rough_tokens("かきく") and s.calls.count("/tokenize") == 1,
      "no /tokenize: the bound, and the endpoint is not asked again")
s.stop()

L = llm_for("http://127.0.0.1:9", ctx="")
check(L.context_size() is None, "an external endpoint with neither /props nor llm.ctx: not known (no guard)")
L = llm_for("http://127.0.0.1:9", llama_fields=False, ctx=12000)
check(L.context_size() == 12000 and L.count_tokens("abc") == translate.rough_tokens("abc"),
      "an OpenAI-style endpoint (no llama fields): llm.ctx and the bound, no llama-server route asked")
L = llm_for("http://127.0.0.1:9", ctx_margin=0, picture_tokens=300)
check(L.ctx_margin == 0 and L.picture_tokens == 300, "llm.ctx_margin = 0 and llm.picture_tokens are honoured")

# an unusable number never raises, it counts as "not given".
for bad in (float("inf"), float("nan"), 1e400, -5, 0, "big", True, None):
    s = Srv(n_ctx=bad)
    L = llm_for(s.url, ctx="")
    try:
        got = L.context_size()
    except Exception as e:  # noqa: BLE001
        got = "raised " + type(e).__name__
    check(got is None, f"context_size: /props n_ctx = {bad!r} -> not known, no exception ({got!r})")
    s.stop()
s = Srv(n_ctx=float("inf"))
L = llm_for(s.url, ctx=20000)
check(L.context_size() == 20000, "context_size: an infinite /props n_ctx falls back to llm.ctx")
s.stop()
for bad in ("big", float("inf"), float("nan"), [], {}, True, -5):
    L = llm_for("http://127.0.0.1:9", ctx_margin=bad, picture_tokens=bad, ctx=bad)
    try:
        got = (L.ctx_margin, L.picture_tokens, L.context_size())
    except Exception as e:  # noqa: BLE001
        got = "raised " + type(e).__name__
    check(got == (2400, 768, None), f"config value {bad!r}: the defaults, no exception ({got!r})")
L = llm_for("http://127.0.0.1:9", ctx_margin="1200", picture_tokens="300", ctx="12000")
check((L.ctx_margin, L.picture_tokens, L.context_size()) == (1200, 300, 12000), "numbers written as text are read")

check("{page}" in jobs_mod.PAGE_TOO_LONG and "{n_ctx}" in jobs_mod.PAGE_TOO_LONG, "the failure message names the page "
      "and the context")
check.done()
