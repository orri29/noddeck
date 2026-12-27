"""Knows every Claude Code session and what it is doing right now.

Everything comes from the official hooks of Claude Code (https://code.claude.com/docs/en/hooks) and its
status line. Nothing is read from the screen, and no Claude login is touched.

States:  F = asks you something   W = waits for you   L = working   G = just finished   R = idle

What you type and what Claude answers is never stored. A question lives in memory until it is answered.
"""
import os
import re
import secrets
import threading
import time

from . import cards

DONE_S = 30 * 60          # an idle session is called "done" for this long
FORGET_S = 12 * 3600      # closed terminals do not always say goodbye
LIMIT_OLD_S = 2 * 3600
MAX_SESSIONS = 27
MAX_CARDS = 6
RANK = {"F": 0, "W": 1, "L": 2, "G": 3, "R": 4}
BUNDLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}")
WINDOWS = (("five_hour", "5 hours"), ("seven_day", "Week"))


class Question:
    """An open question. The hook of Claude Code waits for as long as this is not closed."""

    def __init__(self, tool, tool_input, agent):
        self.nr = secrets.token_hex(4)
        self.tool, self.input, self.agent = tool, tool_input, agent   # agent "" = the session itself
        self.card = cards.build(tool, tool_input)
        self.answer = None                  # what to tell Claude Code
        self.closed = threading.Event()     # answered here, on the Mac, or no longer relevant
        self.delivered = threading.Event()  # the answer has left for Claude Code


class Session:
    def __init__(self, session_id):
        self.id = session_id
        self.key = re.sub(r"[^0-9A-F]", "", session_id.upper())[:8].ljust(8, "0")
        self.folder = self.title = self.auto_title = self.bundle = ""
        self.main = "R"         # what the session itself is doing: R, W or L
        self.asks = False       # there is a question the display cannot answer
        self.finished = False   # has worked since we know it
        self.last = time.time()
        self.questions = []

    @property
    def state(self):
        return "F" if self.questions or self.asks else self.main


class Core:
    def __init__(self, changed=lambda: None):
        self.lock = threading.RLock()
        self.sessions = {}
        self.limits = {}
        self.changed = changed       # called whenever the display should look again
        self.connected = False       # set by the USB link; without a display no hook has to wait

    # ---- What Claude Code reports

    def event(self, d, bundle=""):
        """Takes one hook event. Returns a Question if Claude Code should wait for the display."""
        name, session_id = d.get("hook_event_name"), d.get("session_id")
        if not isinstance(name, str) or not isinstance(session_id, str) or not 1 <= len(session_id) <= 100:
            return None
        waiting = None
        with self.lock:
            if name == "SessionEnd":
                gone = self.sessions.pop(session_id, None)
                if gone:
                    self._close(gone)
            else:
                s = self._session(session_id, d, bundle)
                waiting = self._apply(s, name, d)
        self.changed()
        return waiting

    def _session(self, session_id, d, bundle):
        s = self.sessions.get(session_id)
        if not s:
            s = self.sessions[session_id] = Session(session_id)
            while any(o is not s and o.key == s.key for o in self.sessions.values()):
                s.key = secrets.token_hex(4).upper()
        if isinstance(d.get("cwd"), str) and not s.folder:
            s.folder = os.path.basename(d["cwd"].rstrip("/")) or "/"
        if isinstance(d.get("session_title"), str):
            s.title = d["session_title"]
        if BUNDLE.fullmatch(bundle or ""):
            s.bundle = bundle
        return s

    def _apply(self, s, name, d):
        agent = str(d.get("agent_id") or "")   # a helper inside the session, "" = the session itself
        if name == "PermissionRequest":
            s.last = time.time()
            if not self.connected:
                s.asks = True
                return None
            tool_input = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
            q = Question(str(d.get("tool_name"))[:100], tool_input, agent)
            s.questions.append(q)
            return q
        if name == "Notification":
            kind = d.get("notification_type")
            if kind == "idle_prompt" and s.main == "R":
                s.main = "W"
            elif kind in ("permission_prompt", "elicitation_dialog", "elicitation_url_dialog"):
                s.asks = True
            return None
        # Claude Code does not report a click on Yes or No on the Mac. But whatever comes next settles it.
        s.asks = False
        if name in ("PostToolUse", "PostToolUseFailure", "PermissionDenied"):
            for q in [q for q in s.questions if q.agent == agent and q.tool == d.get("tool_name")
                      and (q.tool == "AskUserQuestion" or q.input == d.get("tool_input"))]:
                self._close(s, q)
        elif name in ("PostToolBatch", "SubagentStop", "UserPromptSubmit", "Stop", "StopFailure"):
            # All tool calls of this agent are settled, also the ones refused on the Mac
            for q in [q for q in s.questions if q.agent == agent]:
                self._close(s, q)
        elif name == "Interrupt":
            self._close(s)
        if name in ("Stop", "StopFailure", "Interrupt"):
            s.main, s.finished, s.last = "R", True, time.time()
        elif name != "SessionStart" and not agent:
            self._working(s)
        return None

    @staticmethod
    def _working(s):
        s.main, s.finished, s.last = "L", True, time.time()

    @staticmethod
    def _close(s, question=None):
        for q in [question] if question else list(s.questions):
            if q in s.questions:
                s.questions.remove(q)
            q.closed.set()

    def drop(self, question):
        """Claude Code hung up: the question was cancelled or took too long. It may still be open on the Mac."""
        with self.lock:
            for s in self.sessions.values():
                if question in s.questions:
                    self._close(s, question)
                    s.asks = True
        self.changed()

    def display(self, connected):
        """Display plugged in or gone. Without it nobody can answer, so no hook keeps waiting."""
        with self.lock:
            self.connected = connected
            if not connected:
                for s in self.sessions.values():
                    s.asks = s.asks or bool(s.questions)
                    self._close(s)

    def status(self, d):
        """Input of the status line: the generated title and the limits."""
        limits, now = d.get("rate_limits"), time.time()
        with self.lock:
            s = self.sessions.get(d.get("session_id"))
            if s and isinstance(d.get("session_name"), str):
                s.auto_title = d["session_name"]
            for window, _ in WINDOWS:
                w = limits.get(window) if isinstance(limits, dict) else None
                try:
                    percent, reset = float(w["used_percentage"]), float(w["resets_at"])
                except (KeyError, TypeError, ValueError):
                    continue
                old = self.limits.get(window)
                # An idle session still reports old numbers: within one window usage only goes up
                if not old or reset > old["reset"] + 60 or percent >= old["percent"] and reset > old["reset"] - 60:
                    self.limits[window] = {"percent": percent, "reset": reset, "seen": now}
        self.changed()

    # ---- What the display wants to know

    def limit_rows(self):
        """[(label, percent)], percent -1 = not known right now. Empty = no subscription limits."""
        now, rows = time.time(), []
        with self.lock:
            for window, label in WINDOWS:
                w = self.limits.get(window)
                if w:
                    fresh = now < w["reset"] and now - w["seen"] < LIMIT_OLD_S
                    rows.append((label, max(0, min(100, round(w["percent"]))) if fresh else -1))
        return rows

    def snapshot(self):
        """The sessions in display order, most urgent first."""
        now = time.time()
        with self.lock:
            for i in [i for i, s in self.sessions.items() if now - s.last > FORGET_S and not s.questions]:
                del self.sessions[i]
            rows = []
            for s in self.sessions.values():
                state = s.state
                if state == "R" and s.finished and now - s.last < DONE_S:
                    state = "G"
                rows.append({"id": s.id, "key": s.key, "state": state, "last": s.last,
                             "name": s.title or s.auto_title or s.folder or "Claude Code",
                             "question": s.questions[0] if s.questions else None})
        rows.sort(key=lambda r: (RANK[r["state"]], -r["last"]))
        return rows[:MAX_SESSIONS]

    # ---- What was tapped

    def answer(self, key, nr, k):
        """Passes a tap on. Returns None if Claude Code has it, otherwise the reason."""
        with self.lock:
            found = [(s, q) for s in self.sessions.values() if s.key == key for q in s.questions if q.nr == nr]
            if len(found) != 1:
                return "the question is no longer open"
            s, q = found[0]
            choice = [c for c in q.card["choices"] if c["k"] == k]
            if len(choice) != 1:
                return "this answer was not offered"
            q.answer = choice[0]["answer"]
            self._close(s, q)          # each question can only be answered once
            if not q.agent:
                self._working(s)
        if not q.delivered.wait(3):
            return "Claude Code did not take the answer"
        self.changed()
        return None

    def bundle_of(self, key):
        with self.lock:
            return next((s.bundle for s in self.sessions.values() if s.key == key), "")
