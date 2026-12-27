"""Tests without a display. Run: cd mac && python3 -B -m unittest discover tests

Nothing here touches your own settings: every test works in a temporary folder.
"""
import json
import os
import plistlib
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

FOLDER = tempfile.mkdtemp(prefix="noddeck-test-")
os.environ["NODDECK_HOME"] = os.path.join(FOLDER, "home with space")
os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(FOLDER, "claude")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from noddeck import actions, cards, config, install, link  # noqa: E402
from noddeck.core import Core  # noqa: E402
from noddeck.server import Server  # noqa: E402

ID = "aabbccdd-0000-0000-0000-000000000001"
ASK = {"questions": [{"question": "Which size?", "header": "Size", "multiSelect": False,
                      "options": [{"label": "Small", "description": ""}, {"label": "Large", "description": ""}]}]}


def event(name, session=ID, **more):
    return dict({"hook_event_name": name, "session_id": session, "cwd": "/tmp/my-project"}, **more)


def ask(command="touch a", **more):
    return event("PermissionRequest", tool_name="Bash", tool_input={"command": command}, **more)


class Cards(unittest.TestCase):
    def kind(self, tool, **i):
        return cards.build(tool, i)["kind"]

    def test_complete_requests_get_buttons(self):
        self.assertEqual(self.kind("Bash", command="ls -la", description="List"), "e")
        self.assertEqual(self.kind("Edit", file_path="/a", old_string="x", new_string="y"), "e")
        self.assertEqual(self.kind("Write", file_path="/a", content="ä"), "e")
        card = cards.build("Bash", {"command": "rm a\nrm b"})
        self.assertEqual(card["text"], "rm a\nrm b")
        self.assertEqual([c["answer"]["behavior"] for c in card["choices"]], ["allow", "deny"])

    def test_what_cannot_be_shown_has_no_buttons(self):
        for tool, i in [("Bash", {"command": "x" * 401}), ("Bash", {"command": "echo \u0430"}),   # Cyrillic a
                        ("Bash", {"command": "ls\u200b"}), ("Bash", {"command": "a\rb"}), ("Bash", {"command": "a\x1b[2K"}),
                        ("Bash", {"command": "ls\u00ad"}), ("Bash", {"command": "ls", "surprise": 1}), ("Bash", {"command": " "}),
                        ("Bash", {}), ("Bash", {"command": 5}), ("mcp__mail__send", {"to": "x"}), ("ExitPlanMode", {"plan": "x"})]:
            card = cards.build(tool, i)
            self.assertEqual((card["kind"], card["choices"]), ("m", []), (tool, i))

    def test_sandbox_is_mentioned(self):
        hint = cards.build("Bash", {"command": "ls", "dangerouslyDisableSandbox": True, "run_in_background": True})["hint"]
        self.assertTrue("sandbox" in hint and "background" in hint)

    def test_question(self):
        card = cards.build("AskUserQuestion", ASK)
        self.assertEqual([c["text"] for c in card["choices"]], ["Small", "Large"])
        self.assertEqual(card["choices"][1]["answer"]["updatedInput"], dict(ASK, answers={"Which size?": "Large"}))
        q = ASK["questions"][0]
        told = lambda text: cards.build("AskUserQuestion", {"questions": [dict(q, options=[
            {"label": "A", "description": text}, {"label": "B", "description": ""}])]})
        self.assertIn("A: drops everything", told("drops everything")["text"])
        self.assertIn("on your Mac", told("x" * 500)["hint"])
        self.assertIn("on your Mac", told("\u4e00")["hint"])
        self.assertEqual(cards.build("AskUserQuestion", {"questions": [dict(q, question="Delete \u4e00?")]})["kind"], "m")
        for other in [{"questions": [q, q]}, {"questions": [dict(q, multiSelect=True)]}, {"questions": []}, {},
                      {"questions": [dict(q, options=q["options"][:1])]}, {"questions": [dict(q, options=[{"label": "x" * 45}] * 2)]},
                      {"questions": [dict(q, options=[{"label": "a \u4e00"}, {"label": "a \u4e01"}])]}]:
            self.assertEqual(cards.build("AskUserQuestion", other)["kind"], "m", other)


class Sessions(unittest.TestCase):
    def setUp(self):
        self.core = Core()
        self.core.display(True)

    def state(self):
        rows = self.core.snapshot()
        return rows[0]["state"] if rows else None

    def test_life_of_a_session(self):
        steps = [(event("SessionStart"), "R"), (event("UserPromptSubmit"), "L"), (event("Stop"), "G"),
                 (event("Notification", notification_type="idle_prompt"), "W"), (event("UserPromptSubmit"), "L"),
                 (event("Interrupt"), "G"), (event("SessionEnd"), None)]
        for d, expected in steps:
            self.core.event(d)
            self.assertEqual(self.state(), expected, d["hook_event_name"])

    def test_answer_from_the_display(self):
        q = self.core.event(ask())
        self.assertEqual(self.state(), "F")
        threading.Thread(target=lambda: q.closed.wait(2) and q.delivered.set()).start()
        self.assertIsNone(self.core.answer("AABBCCDD", q.nr, "1"))
        self.assertEqual(q.answer["behavior"], "allow")
        self.assertEqual(self.state(), "L")
        self.assertIsNotNone(self.core.answer("AABBCCDD", q.nr, "1"))   # only once

    def test_wrong_answers_do_nothing(self):
        q = self.core.event(ask())
        for key, nr, k in [("AABBCCDD", "00000000", "1"), ("11111111", q.nr, "1"), ("AABBCCDD", q.nr, "3")]:
            self.assertIsNotNone(self.core.answer(key, nr, k))
        self.assertFalse(q.closed.is_set())

    def test_answered_on_the_mac(self):
        for end in [event("PostToolUse", tool_name="Bash", tool_input={"command": "touch a"}), event("Stop"),
                    event("Interrupt"), event("UserPromptSubmit"), event("SessionEnd")]:
            q = self.core.event(ask())
            self.core.event(end)
            self.assertTrue(q.closed.is_set(), end["hook_event_name"])
            self.assertIsNone(q.answer)

    def test_refused_on_the_mac(self):
        """Claude Code says nothing about a No, only that all calls of the batch are settled."""
        a = self.core.event(ask("a"))
        self.core.event(event("PostToolBatch", tool_calls=[]))
        self.assertTrue(a.closed.is_set())
        b = self.core.event(ask("b"))
        self.assertIs(self.core.snapshot()[0]["question"], b)
        c = self.core.event(ask("c", agent_id="x"))
        self.core.event(event("PostToolBatch", agent_id="x"))
        self.assertEqual((b.closed.is_set(), c.closed.is_set()), (False, True))
        c = self.core.event(ask("c", agent_id="x"))
        self.core.event(event("Stop"))
        self.assertEqual((b.closed.is_set(), c.closed.is_set(), self.state()), (True, False, "F"))
        self.core.event(event("SubagentStop", agent_id="x"))
        self.assertEqual((c.closed.is_set(), self.state()), (True, "G"))

    def test_several_questions_at_once(self):
        a, b = self.core.event(ask("a")), self.core.event(ask("b", agent_id="x"))
        self.core.event(event("PostToolUse", tool_name="Bash", tool_input={"command": "other"}))
        self.assertFalse(a.closed.is_set() or b.closed.is_set())
        self.core.event(event("PostToolUse", tool_name="Bash", tool_input={"command": "a"}))
        self.assertTrue(a.closed.is_set())
        self.core.event(event("Stop"))   # the helper in the background is still asking
        self.assertFalse(b.closed.is_set())
        self.assertEqual(self.state(), "F")

    def test_without_display_nobody_waits(self):
        q = self.core.event(ask())
        self.core.display(False)
        self.assertTrue(q.closed.is_set())
        self.assertIsNone(self.core.event(ask()))

    def test_limits(self):
        self.assertEqual(self.core.limit_rows(), [])
        reset = time.time() + 3600
        week = lambda p, r=reset: self.core.status({"rate_limits": {"seven_day": {"used_percentage": p, "resets_at": r}}})
        week(40)
        week(30)   # old number from an idle session
        self.assertEqual(self.core.limit_rows(), [("Week", 40)])
        week(2, reset + 7 * 86400)
        self.assertEqual(self.core.limit_rows(), [("Week", 2)])
        self.core.limits["seven_day"]["reset"] = 1
        self.assertEqual(self.core.limit_rows(), [("Week", -1)])

    def test_names(self):
        self.core.event(event("SessionStart"))
        self.assertEqual(self.core.snapshot()[0]["name"], "my-project")
        self.core.status({"session_id": ID, "session_name": "generated"})
        self.assertEqual(self.core.snapshot()[0]["name"], "generated")
        self.core.event(event("UserPromptSubmit", session_title="mine"))
        self.assertEqual(self.core.snapshot()[0]["name"], "mine")


class Mirror:
    """Does the same as zeileVerarbeiten() in the firmware."""
    base, total = [], -1

    def take(self, text):
        new, valid = [], True
        for z in text.split("\n"):
            if z.startswith("PART "):
                valid = int(z[5:]) == self.total
            elif z.startswith("= "):
                a, b = map(int, z[2:].split("-"))
                new += self.base[a:b + 1]
            elif z[:2] == "S ":
                new.append(z)
            elif z[:2] in ("Q ", "A "):
                new[-1] += "\n" + z
            elif z.startswith("END "):
                if not valid or link.checksum(new) != int(z[4:]):
                    return False
                self.base, self.total = new, int(z[4:])
        return True


class Transfer(unittest.TestCase):
    def test_changes_build_the_same_list(self):
        random.seed(1)
        mirror, before, colors = Mirror(), None, {}
        rows = [{"id": str(i), "key": "%08X" % i, "state": "R", "last": 0, "name": "n%d" % i, "question": None} for i in range(27)]
        for turn in range(1500):
            for _ in range(random.randint(0, 3)):
                i = random.randrange(len(rows))
                rows[i] = dict(rows[i], state=random.choice("FWLGR"))
                if random.random() < 0.3:
                    random.shuffle(rows)
            link.share_colors(rows, colors)
            active = [colors[r["id"]] for r in rows if r["state"] != "R"]
            if len(active) <= 9:
                self.assertEqual(len(set(active)), len(active))
            blocks = link.list_blocks(rows, colors)
            self.assertTrue(mirror.take(link.list_text(blocks, before)) and mirror.base == blocks, turn)
            before = blocks


class Keys(unittest.TestCase):
    def key(self, kind, value, **more):
        return dict({"name": "x", "action": {"type": kind, "value": value}, "icon": ""}, **more)

    def test_good_and_bad(self):
        good = [("app", "com.apple.mail"), ("url", "https://example.com/?a=1"), ("shortcut", "Good night"),
                ("media", "Spotify:next track"), ("keys", [1, 2])]
        for kind, value in good:
            self.assertEqual(config.check_key(self.key(kind, value))["action"]["value"], value)
        bad = [("app", "-a Terminal"), ("app", ""), ("url", "file:///etc/passwd"), ("url", "javascript:alert(1)"), ("url", "https://a b"),
               ("shortcut", "--help"), ("shortcut", ""), ("media", 'Spotify" to quit --:playpause'), ("media", "Finder:playpause"),
               ("keys", [0]), ("keys", [19]), ("keys", []), ("keys", [True]), ("shell", "ls"), ("app", None)]
        for kind, value in bad:
            with self.assertRaises(ValueError, msg=(kind, value)):
                config.check_key(self.key(kind, value))
        for name in ("", " ", None, "x" * 41):
            with self.assertRaises(ValueError):
                config.check_key(self.key("app", "a", name=name))

    def test_save_and_load(self):
        rgba = bytes([255, 0, 0, 128]) * 88 * 88
        icon, unused = config.add_icon(rgba), config.add_icon(bytes(len(rgba)))
        keys = [self.key("app", "com.apple.mail", icon=icon), self.key("keys", [1])] + [None] * 7
        first = config.version(config.load()["keys"])
        config.save_keys(keys, first)
        with self.assertRaises(ValueError):
            config.save_keys([None] * 9, first)   # an old browser tab
        now = config.version(keys)
        self.assertEqual(config.load()["keys"], keys)
        self.assertIsNone(config.read_icon(unused))
        data = config.read_icon(icon)
        self.assertEqual((len(data), data[:2], data[-1], config.icon_id(data)), (config.ICON_BYTES, b"\x00\xf8", 128, icon))
        for wrong in ([None] * 8, [self.key("keys", [2])] + [None] * 8, [self.key("keys", [1])] + [None] * 8):
            with self.assertRaises(ValueError):
                config.save_keys(wrong, now)
        self.assertEqual(config.load()["keys"], keys)   # nothing changed
        two = [None] * 9 + [self.key("app", "a"), self.key("keys", [10])] + [None] * 7
        config.save_keys(two, now)
        self.assertEqual(config.load()["keys"], two)
        now = config.version(two)
        with self.assertRaisesRegex(ValueError, "Page 2, key 3"):
            config.save_keys(two[:11] + [self.key("keys", [18])] + [None] * 6, now)   # points to an empty key
        for size in (0, 10, 27):
            with self.assertRaises(ValueError):
                config.save_keys([None] * size, now)
        config.write_file(config.path("config.json"), b"broken")
        self.assertEqual(config.load()["keys"], [None] * 9)

    def test_lines_for_the_display(self):
        lines = link.key_lines([self.key("app", "a", name="Mail\t1", icon="0a1b2c3d")] + [None] * 8).split("\n")
        self.assertEqual((lines[0], lines[1], lines[-1]), ("K 1 0a1b2c3d\tMail 1", "K 2 -\t", "KEND 1"))
        lines = link.key_lines([self.key("app", "a", name="\u041c\u0443\u0437"), self.key("app", "a", name="U\u0308b")] + [None] * 7)
        self.assertEqual(lines.split("\n")[:2], ["K 1 -\tKey 1", "K 2 -\t\u00dcb"])


class Dock(unittest.TestCase):
    def read(self, output):
        installed = {"com.a": ("A", "/A.app", None), "com.b": ("B", "/B.app", None)}
        with mock.patch.object(actions, "apps", return_value=installed), \
                mock.patch.object(actions.subprocess, "run", return_value=mock.Mock(stdout=output)):
            return actions.dock()

    def test_order_names_and_unknown_apps(self):
        tile = lambda i, name: {"tile-data": {"bundle-identifier": i, "file-label": name}}
        tiles = [tile("com.b", "Bild\u00adschirm"), tile("com.gone", "Gone"), {"tile-type": "spacer-tile"}, tile("com.a", "")]
        self.assertEqual(self.read(plistlib.dumps({"persistent-apps": tiles})),
                         [{"id": "com.b", "name": "Bildschirm"}, {"id": "com.a", "name": "A"}])

    def test_unreadable_dock_is_just_empty(self):
        for output in (b"", b"nonsense", b"<plist><dict>", plistlib.dumps({}), plistlib.dumps({"persistent-apps": [1]})):
            self.assertEqual(self.read(output), [])


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = Core()
        cls.link = link.Link(cls.core)
        cls.server = Server(0, cls.core, cls.link)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        install.write_scripts(cls.port)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, path, body=None, **headers):
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), headers=headers,
                                   data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(r, timeout=5) as a:
                return a.status, a.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def hook(self, d, seconds="5", **env):
        return subprocess.Popen([install.hook_file(), seconds], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                env=dict(env, __CFBundleIdentifier="com.example.term")), json.dumps(d).encode()

    def test_only_with_token_and_right_host(self):
        t = {"X-Deck-Token": config.token()}
        self.assertEqual(self.call("/api/state")[0], 403)
        self.assertEqual(self.call("/hook", event("Stop"))[0], 403)
        self.assertEqual(self.call("/api/state", Host="evil.example", **t)[0], 403)
        self.assertEqual(self.call("/", Host="evil.example")[0], 403)
        self.assertEqual(self.call("/api/state", **t)[0], 200)
        self.assertNotIn(config.token().encode(), self.call("/")[1])
        self.assertEqual(self.call("/api/icon?id=../token", **t)[0], 404)
        self.assertEqual(self.call("/api/keys", {"keys": 5}, **t)[0], 400)

    def test_hook_script(self):
        self.core.display(True)
        p, data = self.hook(ask())
        p.stdin.write(data)
        p.stdin.close()
        for _ in range(100):
            rows = self.core.snapshot()
            if rows and rows[0]["question"]:
                break
            time.sleep(0.02)
        self.assertIsNone(self.core.answer("AABBCCDD", rows[0]["question"].nr, "2"))
        self.assertEqual(json.loads(p.stdout.read())["hookSpecificOutput"]["decision"]["behavior"], "deny")
        self.assertEqual(p.wait(), 0)
        self.assertEqual(self.core.bundle_of("AABBCCDD"), "com.example.term")
        p.stdout.close()

    def test_hook_that_is_cancelled(self):
        self.core.display(True)
        p, data = self.hook(ask(session_id="cc000000-1"))
        p.stdin.write(data)
        p.stdin.close()
        time.sleep(0.5)
        subprocess.run(["/usr/bin/pkill", "-P", str(p.pid)])   # only the curl of this very script
        p.wait()
        p.stdout.close()
        time.sleep(0.5)
        self.assertTrue(all(not r["question"] for r in self.core.snapshot() if r["id"] == "cc000000-1"))

    def test_scripts_do_not_wait_and_big_events_are_fast(self):
        self.core.display(True)
        for d, env in [(ask(session_id="dd000000-1"), {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}),
                       (event("PostToolUse", tool_name="Read", tool_response="x" * 3000000), {})]:
            begin = time.time()
            p, data = self.hook(d, **env)
            self.assertEqual((p.communicate(data)[0], p.returncode), (b"", 0))
            self.assertLess(time.time() - begin, 0.9)
        self.assertFalse(any(r["id"] == "dd000000-1" for r in self.core.snapshot()))

    def test_silent_when_the_service_is_off(self):
        install.write_scripts(1)
        try:
            p, data = self.hook(event("Stop"))
            self.assertEqual((p.communicate(data)[0], p.returncode), (b"", 0))
        finally:
            install.write_scripts(self.port)


class Setup(unittest.TestCase):
    MINE = {"model": "opus", "statusLine": {"type": "command", "command": "echo \"it's $(cat | wc -c)\"", "padding": 2},
            "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}], "PreToolUse": []}}

    def put(self, settings):
        os.makedirs(os.path.dirname(install.claude_settings()), exist_ok=True)
        with open(install.claude_settings(), "w") as f:
            json.dump(settings, f)

    def test_leaves_no_trace(self):
        config.prepare()
        for before in (self.MINE, {}, {"model": "opus"}):
            self.put(before)
            install.connect_claude(47810)
            install.connect_claude(47810)   # an update must not add everything twice
            now = install.read_json(install.claude_settings())
            for name in install.EVENTS + ("PermissionRequest",):
                self.assertEqual(sum(install.is_ours(h) for g in now["hooks"][name] for h in g["hooks"]), 1, name)
            if before is self.MINE:
                self.assertEqual(now["hooks"]["Stop"][0], self.MINE["hooks"]["Stop"][0])
                self.assertEqual(now["statusLine"]["padding"], 2)
                out = subprocess.run(["/bin/sh", "-c", now["statusLine"]["command"]], input=b'{"a": 1}', capture_output=True).stdout
                self.assertEqual(out.split(), [b"it's", b"8"])   # your own status line still works
            install.disconnect_claude()
            self.assertEqual(install.read_json(install.claude_settings()), before)

    def test_status_line_survives_a_deleted_folder(self):
        config.prepare()
        self.put(self.MINE)
        install.connect_claude(47810)
        os.unlink(config.path("statusline_before.json"))
        install.disconnect_claude()
        self.assertEqual(install.read_json(install.claude_settings()), self.MINE)

    def test_broken_settings_stay_untouched(self):
        self.put({})
        with open(install.claude_settings(), "w") as f:
            f.write("{ broken")
        with self.assertRaises(ValueError):
            install.connect_claude(47810)
        with open(install.claude_settings()) as f:
            self.assertEqual(f.read(), "{ broken")


if __name__ == "__main__":
    unittest.main()
