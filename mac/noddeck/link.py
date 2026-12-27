"""USB connection to the display. The protocol is described at the top of firmware/src/main.cpp.

The display never says what should happen, only what was tapped. What that means is decided here.
"""
import base64
import collections
import fcntl
import glob
import os
import queue
import re
import select
import termios
import threading
import time
import unicodedata
from datetime import datetime

from . import actions, config
from .cards import EXTRA
from .core import MAX_CARDS

PORTS = "/dev/cu.usbserial-*"
HELLO = "PONG NODDECK 1"
PING_S = 2.0
SILENCE_S = 10.0
FULL_S = 30.0          # send everything again this often, just to be safe
BYTES_PER_S = 11000    # what the cable manages at 115200 baud
ICON_PIECE = 768
COLORS = 9             # as many as the firmware knows, see SESSION_COLORS in main.cpp
ANSWER = re.compile(r"ANSWER ([0-9A-F]{8}) ([0-9a-f]{8}) ([1-9])")
JUMP = re.compile(r"JUMP ([0-9A-F]{8})")
KEY = re.compile(r"KEY ([1-9][0-9]?)")
ICON = re.compile(r"ICON\? ([0-9a-f]{8})")
PONG_KEYS = re.compile(r"PONG NODDECK 1 KEYS ([0-9]+) PAGE [0-9]+")
STORE_S = 3.0          # wait this long at most until the display has stored something
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]   # short, the number of waiting sessions stands next to it
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def log(text):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), text, flush=True)


# ---- What the display gets to see

def clean(text, size):
    """Only characters the font has, one line, at most this many bytes."""
    text = unicodedata.normalize("NFC", text)
    text = "".join(c if " " <= c <= "~" or "\u00a1" <= c <= "\u00ff" or c in EXTRA else " " for c in text)
    return " ".join(text.split()).encode()[:size].decode("utf-8", "ignore")


def field(text):
    """Line breaks become character 30, tabs separate the fields."""
    return text.replace("\t", "  ").replace("\r", "").replace("\n", "\x1e")


def ago(moment):
    minutes = int((time.time() - moment) // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return "%d min ago" % minutes
    return "%d h ago" % (minutes // 60)


def time_line():
    now = datetime.now()
    return "TIME %s|%s|%d %s" % (now.strftime("%H:%M"), DAYS[now.weekday()], now.day, MONTHS[now.month - 1])


def limit_line(rows):
    return "LIMIT" + "".join("\t%d|%s" % (percent, label) for label, percent in rows[:2])


def key_lines(keys):
    lines = ["K %d %s\t%s" % (i + 1, k["icon"] or "-" if k else "-", (clean(k["name"], 40) or "Key %d" % (i + 1)) if k else "")
             for i, k in enumerate(keys)]
    return "\n".join(lines + ["KEND %d" % (len(keys) // config.PER_PAGE)])


def icon_lines(name, data):
    pieces = ["I %s %d %s" % (name, i, base64.b64encode(data[i:i + ICON_PIECE]).decode())
              for i in range(0, len(data), ICON_PIECE)]
    return pieces + ["IEND %s" % name]


def share_colors(rows, colors):
    """Gives each active session a color (1 to 9), remembered in colors {id: color}.

    A session keeps its color while it is active. An idle one keeps it until another session needs it. Colors
    are only used twice if more than nine sessions are active, and then a finished one shares first."""
    active = [r["id"] for r in rows if r["state"] != "R"]
    done = {r["id"] for r in rows if r["state"] == "G"}
    taken = [0] * (COLORS + 1)
    for i in active:
        if i in colors:
            taken[colors[i]] += 1 if i in done else 3
    for i in active:
        if i not in colors:
            known = list(colors.values())   # longest unused first
            c = min(range(1, COLORS + 1), key=lambda c: (taken[c], known.index(c) + 1 if c in known else 0))
            taken[c] += 1 if i in done else 3
            colors[i] = c
    for i in [i for i in reversed(list(colors)) if i not in active]:
        if taken[colors[i]]:
            del colors[i]
        else:
            taken[colors[i]] = 1
    for i in active:
        colors[i] = colors.pop(i)   # to the end: just used


def list_blocks(rows, colors):
    """The lines for each session, one block per session."""
    blocks, shown = [], 0
    for r in rows:
        color = colors.get(r["id"], 0) if r["state"] != "R" else 0
        lines = ["S %s %s%d\t%s\t%s" % (r["key"], r["state"], color, ago(r["last"]),
                                        clean(r["name"], 68) or "Claude Code")]
        q = r["question"]
        if q and shown < MAX_CARDS:
            shown += 1
            card = q.card
            lines.append("Q %s %s %s\t%s\t%s\t%s" % (r["key"], q.nr, card["kind"], field(card["title"]),
                                                     field(card["text"]), field(card["hint"])))
            lines += ["A %s\t%s" % (c["k"], field(c["text"])) for c in card["choices"]]
        blocks.append("\n".join(lines))
    return blocks


def checksum(blocks):
    """Depends on the order too. Same calculation as sumOn() in the firmware."""
    total = 0
    for block in blocks:
        part = 0
        for b in block.replace("\n", "").encode():
            part = (part * 31 + b) & 0xFFFF
        total = (total * 31 + part + 1) & 0xFFFF
    return total


def list_text(blocks, before=None):
    """The message with all sessions. If the display already knows the list before, only what changed goes over
    the cable: "= 3-7" means places 3 to 7 from before follow here unchanged. The checksum always covers the
    whole list. If it does not match, the display drops everything and asks for the full list with RESEND."""
    lines = ["LIST"] + blocks
    if before:
        place = {b: i for i, b in enumerate(before)}
        lines = ["PART %d" % checksum(before)]
        first = last = None
        for b in blocks + [None]:
            i = place.get(b)
            if first is not None and i != last + 1:
                lines.append("= %d-%d" % (first, last))
                first = None
            if i is not None:
                first, last = (i if first is None else first), i
            elif b is not None:
                lines.append(b)
    return "\n".join(lines + ["END %d" % checksum(blocks)])


# ---- Connection

def open_port(port):
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)   # no second program at the same time
        a = termios.tcgetattr(fd)
        a[0] = a[1] = a[3] = 0
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[4] = a[5] = termios.B115200
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIOFLUSH)
        return fd
    except Exception:
        os.close(fd)
        raise


def send(fd, text):
    rest = (text + "\n").encode()
    end = time.monotonic() + 3
    while rest:
        if time.monotonic() > end:
            raise OSError("the display does not accept anything")
        if select.select([], [fd], [], 0.5)[1]:
            rest = rest[os.write(fd, rest):]


class Link:
    def __init__(self, core):
        self.core = core
        self.colors = {}
        self.replies = collections.deque()
        self.key_jobs, self.session_jobs = queue.Queue(), queue.Queue()
        self.look = self.keys_changed = False
        self.pipe_out, self.pipe_in = os.pipe()
        os.set_blocking(self.pipe_out, False)
        os.set_blocking(self.pipe_in, False)
        self.connected = False

    def _ring(self):
        try:
            os.write(self.pipe_in, b"1")
        except BlockingIOError:
            pass   # it is already ringing

    def wake(self):
        self.look = True
        self._ring()

    def reload_keys(self):
        self.keys_changed = True
        self._ring()

    def _reply(self, text):
        self.replies.append(text)
        self._ring()

    # Two threads, so a slow key does not hold up an answer

    def _work_keys(self):
        while True:
            n = self.key_jobs.get()
            try:
                actions.perform(n, config.load()["keys"])
                log("Key %d: ok" % n)
                self._reply("OK %d" % n)
            except Exception as e:   # one broken key must not stop the service
                log("Key %d: %s" % (n, e))
                self._reply("FAIL %d" % n)

    def _work_sessions(self):
        while True:
            job, tapped = self.session_jobs.get()
            reason = "took too long" if time.monotonic() - tapped > 3 else None
            try:
                if len(job) == 3:
                    reason = reason or self.core.answer(*job)
                elif not reason:
                    actions.bring_to_front(self.core.bundle_of(job[0]))
            except Exception as e:
                reason = str(e)
            what = "Answer" if len(job) == 3 else "Jump"
            log("%s for %s: %s" % (what, job[0], reason or "ok"))
            self._reply("%s%s %s" % (what[0], "FAIL" if reason else "OK", job[1] if len(job) == 3 else job[0]))

    def serve(self, fd):
        """Runs until the display is gone. Returns True if it was ours."""
        known, buffer = False, b""
        last_ping = full_at = free_at = 0.0
        shown = None              # the list the display has, None = unknown
        look = again = False
        icons = collections.deque()
        # While the display stores something in its flash it can miss what we send. So nothing but PING goes out
        # until it says DONE. waiting = what we expect, hold = give up waiting then
        waiting, hold, retries = None, 0.0, collections.Counter()
        keys_sum, keys_at, keys_bad = None, 0.0, 0
        resends = []
        heard = time.monotonic()
        self.replies.clear()
        try:
            while True:
                now = time.monotonic()
                if now - last_ping >= PING_S:
                    send(fd, "PING")
                    if known:
                        send(fd, time_line() + "\n" + limit_line(self.core.limit_rows()))
                        look = True
                    last_ping = now
                if now - heard > SILENCE_S:
                    return known
                if waiting and now >= hold:
                    lost, waiting = waiting, None
                    if lost != "KEYS" and retries[lost] < 3:   # not even the end of the icon arrived
                        retries[lost] += 1
                        picture = config.read_icon(lost)
                        icons.extend(icon_lines(lost, picture) if picture else [])
                free = known and not waiting
                if free and self.keys_changed:
                    self.keys_changed = False
                    icons.clear()
                    retries.clear()
                    text = key_lines(config.load()["keys"])
                    send(fd, text)
                    keys_sum, keys_at = checksum(text.split("\n")[:-1]), now
                    waiting, hold, free = "KEYS", now + STORE_S, False
                while self.replies and free:
                    reply = self.replies.popleft()
                    send(fd, reply)
                    if reply.startswith("AOK"):
                        # The key now says "sent". If the new list was faster than this receipt, that would
                        # stay, so the list follows once more.
                        again = look = True
                        free_at = max(free_at, now + 0.3)
                if self.look:
                    self.look, look = False, True
                if free and look and now >= free_at:
                    look = False
                    rows = self.core.snapshot()
                    share_colors(rows, self.colors)
                    blocks = list_blocks(rows, self.colors)
                    full = shown is None or now - full_at > FULL_S
                    if full or again or blocks != shown:
                        text = list_text(blocks, None if full else shown)
                        send(fd, text)
                        full_at = now if full else full_at
                        shown, again = blocks, False
                        free_at = now + len(text.encode()) / BYTES_PER_S
                elif free and icons and now >= free_at:
                    # Icons in small pieces, so a question never has to wait for a picture
                    piece = icons.popleft()
                    send(fd, piece)
                    free_at = now + (len(piece) + 1) / BYTES_PER_S
                    if piece.startswith("IEND "):
                        waiting, hold = piece[5:], now + STORE_S
                busy = known and not waiting and (look or icons)
                pause = min(0.5, max(0.0, free_at - time.monotonic())) if busy else 0.5
                ready = select.select([fd, self.pipe_out], [], [], pause)[0]
                if self.pipe_out in ready:
                    try:
                        os.read(self.pipe_out, 4096)
                    except BlockingIOError:
                        pass
                if fd not in ready:
                    continue
                data = os.read(fd, 1024)
                if not data:
                    return known
                buffer = (buffer + data)[-4096:]
                while b"\n" in buffer:
                    raw, buffer = buffer.split(b"\n", 1)
                    line = raw.decode("ascii", "replace").strip()
                    if line.startswith(HELLO):
                        heard = time.monotonic()
                        if not known:
                            known = self.connected = self.keys_changed = look = True
                            self.core.display(True)
                            last_ping = 0.0   # clock and limits right away
                            log("Display connected")
                        has = PONG_KEYS.fullmatch(line)
                        if has and keys_sum is not None and not waiting and not self.keys_changed:
                            if int(has[1]) == keys_sum:
                                keys_bad = 0
                            elif now - keys_at > min(60, 2.5 * 2 ** keys_bad):   # bad cable: less and less often
                                keys_bad += 1
                                self.keys_changed = True
                                log("The keys arrived damaged, sending them again")
                    elif not known:
                        continue
                    elif line.startswith("DECK READY"):   # it has restarted and forgotten everything
                        shown, look, self.keys_changed, waiting = None, True, True, None
                    elif line.startswith("DONE "):
                        if line[5:] == waiting:
                            waiting = None
                    elif line == "RESEND":
                        log("The list arrived damaged, sending it again")
                        shown, look = None, True
                        resends = [t for t in resends if time.monotonic() - t < 5] + [time.monotonic()]
                        if len(resends) > 2:   # bad cable: do not fire nonstop
                            free_at = time.monotonic() + 2
                    elif KEY.fullmatch(line):
                        self.key_jobs.put(int(KEY.fullmatch(line)[1]))
                    elif JUMP.fullmatch(line):
                        self.session_jobs.put((JUMP.fullmatch(line).groups(), time.monotonic()))
                    elif ANSWER.fullmatch(line):
                        self.session_jobs.put((ANSWER.fullmatch(line).groups(), time.monotonic()))
                    elif ICON.fullmatch(line):
                        name = ICON.fullmatch(line)[1]
                        picture = config.read_icon(name)
                        if picture and "IEND " + name not in icons:
                            icons.extend(icon_lines(name, picture))
        except OSError as e:   # unplugged, or the Mac went to sleep
            log("Connection lost: %s" % e)
            return known
        finally:
            self.connected = False
            self.core.display(False)

    def run(self):
        threading.Thread(target=self._work_keys, daemon=True).start()
        threading.Thread(target=self._work_sessions, daemon=True).start()
        # Other devices use the same port names, 3D printers for example. Opening the port may disturb them, so an
        # unknown one is only tried once each time it is plugged in.
        ours, strangers = set(), set()
        while True:
            ports = glob.glob(os.environ.get("NODDECK_PORT") or config.load()["serial"] or PORTS)
            strangers &= set(ports)
            for port in sorted(set(ports) - strangers):
                known = False
                try:
                    fd = open_port(port)
                    try:
                        known = self.serve(fd)
                    finally:
                        os.close(fd)
                except (OSError, termios.error) as e:   # in use by another program: try again later
                    log("%s: %s" % (port, e))
                    time.sleep(10)
                    continue
                if known:
                    ours.add(port)
                    log("%s: disconnected" % port)
                elif port not in ours:
                    strangers.add(port)
                    log("%s: no NodDeck, leaving it alone until it is plugged in again" % port)
            time.sleep(1)
