# SPDX-License-Identifier: AGPL-3.0-only
"""One gate for whole-picture work in the server process.

A page of `limits.max_page_mp` (64 megapixels) takes a quarter of a gigabyte once decoded, and the server process is
shared by every person it serves. So the few steps that hold a whole decoded page in the server process take a place at
this gate first, and there are `limits.picture_work` places (default 1): the flattening of a drawn page for the .cbz
download (`draw.export_page`). Their peaks then never add up, however many people ask at once. (The reading step's crops
and the page picture sent with a translation request are never made in this process: `translate.read_messages` and
`translate.picture_part` take a `make`, the decode child, `pageimport.page_pictures`, which waits for the import lock.)

The gate serves in turn (first come, first served), so a long download that takes the place page after page does not
keep a project's run waiting behind it for long. A download an API client asked for waits at most WAIT seconds and is
then answered 503 `busy`; a download the browser opened (a link, which cannot show an answer) and a project's run wait
as long as it takes. The downloads wait in threads of their own (server.DOWNLOAD_THREADS), not the shared pool.

(The drawing layer check, `draw.check_png`, holds no decoded page — it reads the PNG's rows as a stream — so it does not
take a place.)

After each step the freed memory is given back to the system (`give_back`): these steps run in different threads (the
downloads' and each project's run), and on Linux each thread's allocator keeps what it freed for itself, so without it a
page's worth stays with every thread that ever flattened or read one (measured at 64 MP: two downloads at once peaked at
1.1 GB against 0.57 GB for one; given back, 0.66 GB).
"""
import collections
import contextlib
import sys
import threading
import time

WAIT = 30.0   # seconds an API client's download waits for a place before it is answered 503 busy
BUSY = "the server is busy with another page; try again in a moment"


class Busy(RuntimeError):
    """No place at the gate within the wait: the server answers 503 {"error": BUSY, "code": "busy"}. (Not a ValueError
    or OSError, so no caller takes it for a damaged picture and goes on without the page.)"""
    code, status = "busy", 503

    def __init__(self, msg=BUSY):
        super().__init__(msg)


class Gone(Busy):
    """The client of a download went away while its .cbz waited for a place or was being made: the build stops, as
    nobody is there to get it (a Busy, so every caller that gives a place back or closes a file on Busy does so)."""

    def __init__(self, msg="the client of this download went away"):
        super().__init__(msg)


LOOK = 0.5   # seconds between looks at a waiter's gone() while it waits for a place


class Gate:
    """A bounded semaphore that serves its waiters in the order they came."""

    def __init__(self, places=1):
        self._cv = threading.Condition()
        self._places = max(1, int(places))
        self._taken = 0
        self._line = collections.deque()

    @property
    def places(self):
        return self._places

    def resize(self, places):
        with self._cv:
            self._places = max(1, int(places))
            self._cv.notify_all()

    @contextlib.contextmanager
    def held(self, wait=None, gone=None):
        """Hold one place for the block. wait = seconds (a request: Busy when no place came in time) or None (as long as
        it takes); gone = a function that is true once the one waiting is no longer wanted (a download whose client went
        away: Gone, looked at every LOOK seconds)."""
        me = object()
        end = None if wait is None else time.monotonic() + max(0.0, float(wait))
        with self._cv:
            self._line.append(me)
            try:
                while self._line[0] is not me or self._taken >= self._places:
                    if gone is not None and gone():
                        raise Gone()
                    left = None if end is None else end - time.monotonic()
                    if left is not None and left <= 0:
                        raise Busy()
                    self._cv.wait(left if gone is None else LOOK if left is None else min(left, LOOK))
            except BaseException:
                self._line.remove(me)
                self._cv.notify_all()   # the one behind may be first in line now
                raise
            self._line.popleft()
            self._taken += 1
            self._cv.notify_all()       # the next in line may take a place that is still free
        try:
            yield
        finally:
            with self._cv:
                self._taken -= 1
                self._cv.notify_all()
            give_back()

    def state(self):
        """(places taken, waiting): for the tests."""
        with self._cv:
            return self._taken, len(self._line)


def _trimmer():
    """The C library's malloc_trim (glibc), or None where there is none (another system, musl)."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        import ctypes
        fn = ctypes.CDLL(None).malloc_trim   # the process's own symbols, the C library's among them
    except (OSError, AttributeError):
        return None
    fn.argtypes = [ctypes.c_size_t]
    fn.restype = ctypes.c_int
    return fn


_TRIM = _trimmer()


def give_back():
    """Hand the memory freed by a whole-picture step back to the system (glibc keeps it per thread otherwise)."""
    if _TRIM is not None:
        try:
            _TRIM(0)
        except Exception:   # noqa: BLE001 - a nicety: never a reason for a step to fail
            pass


GATE = Gate(1)


def configure(cfg):
    """Set the number of places from `limits.picture_work` (the server's Jobs do this at start)."""
    lim = (cfg or {}).get("limits") or {}
    try:
        n = int(lim.get("picture_work") or 1)
    except (TypeError, ValueError):
        n = 1
    GATE.resize(n)


def held(wait=None, gone=None):
    """`with picture_gate.held(): …` around work that holds a whole decoded page (see the module's text)."""
    return GATE.held(wait, gone)
