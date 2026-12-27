"""Everything together: the real service, the real firmware in the simulator, the real hook script.

Build the simulator first (sh firmware/sim/build.sh), then: python3 -B tests/end_to_end.py <folder for pictures>
"""
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
MAC = os.path.dirname(HERE)
SIM = os.path.join(os.path.dirname(MAC), "firmware/sim/build/sim")
OUT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else tempfile.mkdtemp()
WORK = tempfile.mkdtemp(prefix="sd-")
os.environ.update(NODDECK_HOME=WORK + "/home", CLAUDE_CONFIG_DIR=WORK + "/claude", NODDECK_PORT=WORK + "/port")
sys.path.insert(0, MAC)
from noddeck import config, install, link  # noqa: E402

PORT = 47911
os.makedirs(OUT, exist_ok=True)
os.makedirs(WORK + "/flash")


class Program:
    """Runs something and remembers its lines."""

    def __init__(self, *command):
        self.lines = []
        self.p = subprocess.Popen(command, cwd=MAC, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        threading.Thread(target=lambda: [self.lines.append(z.rstrip()) for z in self.p.stdout], daemon=True).start()

    def say(self, text):
        self.p.stdin.write(text + "\n")
        self.p.stdin.flush()

    def wait(self, pattern, start=0, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            for z in self.lines[start:]:
                if re.search(pattern, z):
                    return z
            time.sleep(0.01)
        raise SystemExit("MISSING: %s\n%s" % (pattern, "\n".join(self.lines[-25:])))


def picture(name):
    n = len(sim.lines)
    sim.say("SHOT %s/raw" % WORK)
    sim.wait("^SHOT", n)
    raw = open(WORK + "/raw", "rb").read()
    rows = bytearray()
    for y in range(480):
        rows.append(0)
        for (v,) in struct.iter_unpack("<H", raw[y * 960:(y + 1) * 960]):
            rows += bytes(((v >> 11) * 255 // 31, (v >> 5 & 63) * 255 // 63, (v & 31) * 255 // 31))
    piece = lambda kind, d: struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d))
    with open("%s/%s.png" % (OUT, name), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + piece(b"IHDR", struct.pack(">IIBBBBB", 480, 480, 8, 2, 0, 0, 0))
                + piece(b"IDAT", zlib.compress(bytes(rows))) + piece(b"IEND", b""))


def hook(name, number, folder="project", seconds="60", **more):
    d = dict({"hook_event_name": name, "session_id": "%08x-0000" % (0xA0000000 + number), "cwd": "/tmp/" + folder}, **more)
    p = subprocess.Popen([install.hook_file(), seconds], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    p.stdin.write(json.dumps(d))
    p.stdin.close()
    if seconds == "60" and name != "PermissionRequest":
        p.wait()
        p.stdout.close()
    return p


def decision(p):
    text = p.stdout.read()
    p.stdout.close()
    p.wait()
    return json.loads(text)["hookSpecificOutput"]["decision"] if text else None


def ok(text):
    print("ok  " + text)


def paint(r, g, b):
    return bytes(v for y in range(88) for x in range(88)
                 for v in ((r, g, b, 255) if 8 <= x < 80 and 8 <= y < 80 else (0, 0, 0, 0)))


config.prepare()
config.write_file(config.path("config.json"), json.dumps({"port": PORT}).encode())
install.write_scripts(PORT)
sim = Program(SIM, WORK + "/port", WORK + "/flash")
sim.wait("DECK READY")
service = Program("/usr/bin/python3", "-B", "-u", "-m", "noddeck", "run")
try:
    service.wait("Display connected")
    sim.wait("PONG")
    time.sleep(0.5)
    sim.say("PAGE 2")
    picture("1-no-keys")
    ok("display found, no keys yet")

    names = ["Mail", "Browser", "Notes", "Good night", "A rather long key name", "Play"]
    keys = [{"name": n, "action": {"type": "shortcut", "value": "does not exist %d" % i}, "icon": config.add_icon(paint(40 * i, 200 - 30 * i, 90))}
            for i, n in enumerate(names)] + [None] * 3
    keys += [None] * 4 + [dict(keys[0], name="Second page", icon=config.add_icon(paint(250, 250, 0)))] + [None] * 4
    version = config.version(config.load()["keys"])
    n, begin = len(sim.lines), time.time()
    subprocess.run(["/usr/bin/curl", "-sf", "-H", "@" + config.path("header"), "-d", json.dumps({"keys": keys, "version": version}),
                    "http://127.0.0.1:%d/api/keys" % PORT], check=True, stdout=subprocess.DEVNULL)
    for k in filter(None, keys):
        sim.wait("ICON\\? " + k["icon"], n)
    while len(os.listdir(WORK + "/flash/icons") if os.path.isdir(WORK + "/flash/icons") else []) < 7:
        if time.time() - begin > 40:
            raise SystemExit("icons missing\n" + "\n".join(sim.lines[-20:]))
        time.sleep(0.1)
    ok("seven icons on two pages arrived after %.1f s" % (time.time() - begin))
    time.sleep(0.3)
    picture("2-keys")
    n = len(sim.lines)
    sim.say("TAP 1")
    sim.wait("^KEY 1", n)
    service.wait("Key 1: shortcut not found")
    n = len(sim.lines)
    sim.say("TAP 9")
    time.sleep(0.3)
    assert not any(z.startswith("KEY 9") for z in sim.lines[n:])
    ok("a key reports to the Mac, an empty one does nothing")

    sim.say("PAGE 3")
    time.sleep(0.6)
    picture("2-second-page")
    n = len(sim.lines)
    sim.say("TAP 5")
    sim.wait("^KEY 14", n)
    service.wait("Key 14: shortcut not found")
    ok("a key on the second page reports its own number")

    sim.say("PAGE 1")
    for i, (folder, last) in enumerate([("web-shop", "UserPromptSubmit"), ("garden-planner", "Stop"), ("api", None), ("notes", "Interrupt")]):
        hook("SessionStart", i, folder)
        if last:
            hook("UserPromptSubmit", i, folder)
            hook(last, i, folder)
    subprocess.run([install.status_file()], text=True, input=json.dumps({"session_id": "a0000000-0000", "session_name": "Fix the checkout", "rate_limits": {
        "five_hour": {"used_percentage": 42, "resets_at": time.time() + 999}, "seven_day": {"used_percentage": 71, "resets_at": time.time() + 9999}}}))
    time.sleep(2.5)
    times = []
    for i in range(8):
        n, begin = len(sim.lines), time.time()
        hook("Stop" if i % 2 else "UserPromptSubmit", 1, "garden-planner")
        sim.wait("^SHOWN", n)
        times.append((time.time() - begin) * 1000)
        time.sleep(0.15)
    ok("hook to finished picture: %.0f ms on average, %.0f at most (simulator)" % (sum(times) / 8, max(times)))
    hook("UserPromptSubmit", 1, "garden-planner")
    time.sleep(1)
    picture("3-sessions")

    p = hook("PermissionRequest", 1, tool_name="Bash", tool_input={"command": "npm install\nnpm test", "description": "x"})
    n = len(sim.lines)
    sim.wait("^SHOWN", max(0, n - 2))
    time.sleep(1)
    picture("4-asks")
    sim.say("SESSION 1")
    time.sleep(1)
    picture("5-permission")
    sim.say("CHOICE 1")
    assert decision(p) == {"behavior": "allow"}
    ok("Yes on the display allows the command")

    p = hook("PermissionRequest", 1, tool_name="Edit", tool_input={"file_path": "/tmp/a.py", "old_string": "x = 1", "new_string": "x = 2"})
    time.sleep(1.5)
    sim.say("SESSION 1")
    time.sleep(1)
    sim.say("CHOICE 2")
    assert decision(p)["behavior"] == "deny"
    ok("No on the display refuses")

    ask = {"questions": [{"question": "Which database should I use?", "header": "DB", "multiSelect": False,
                          "options": [{"label": x, "description": ""} for x in ("SQLite", "PostgreSQL", "MySQL")]}]}
    p = hook("PermissionRequest", 0, tool_name="AskUserQuestion", tool_input=ask)
    time.sleep(1.5)
    sim.say("SESSION 1")
    time.sleep(1)
    picture("6-question")
    sim.say("CHOICE 2")
    assert decision(p)["updatedInput"]["answers"] == {"Which database should I use?": "PostgreSQL"}
    ok("picking an answer works")

    p = hook("PermissionRequest", 0, tool_name="Bash", tool_input={"command": "x" * 900})
    time.sleep(1.5)
    sim.say("SESSION 1")
    time.sleep(1)
    picture("7-on-your-mac")
    n = len(sim.lines)
    sim.say("CHOICE 1")
    time.sleep(0.3)
    assert not any(z.startswith("ANSWER") for z in sim.lines[n:])
    hook("PostToolBatch", 0)
    assert decision(p) is None
    ok("too long: no buttons, and answered on the Mac the hook lets go")

    # Display restarts: icons must come from its own memory this time
    sim.say("QUIT")
    service.wait("disconnected")
    n = len(service.lines)
    sim = Program(SIM, WORK + "/port", WORK + "/flash")
    service.wait("Display connected", n, 45)
    time.sleep(1.5)
    assert not any("ICON?" in z for z in sim.lines), sim.lines
    sim.say("PAGE 2")
    time.sleep(1)
    picture("8-after-restart")
    ok("after a restart keys and icons are back without sending them again")
    assert not any("OVERFLOW" in z or z == "RESEND" for z in sim.lines)
    assert not any("Traceback" in z for z in service.lines), service.lines
    print("ALL GOOD, pictures in " + OUT)
finally:
    service.p.terminate()
    sim.p.terminate()
