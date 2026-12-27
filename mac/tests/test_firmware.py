"""The real firmware in the simulator, with a finger. Skipped if the simulator is not built."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from noddeck import link  # noqa: E402

SIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../firmware/sim/build/sim")
YES = "FINGER 130 360"


def message(nr):
    block = ["S AABBCCDD F1\tjust now\tx", "Q AABBCCDD %s e\tClaude wants to run\ttouch %s\t" % (nr, nr), "A 1\tYes", "A 2\tNo"]
    total = 0
    for b in "".join(block).encode():
        total = (total * 31 + b) & 0xFFFF
    return "\n".join(["LIST"] + block + ["END %d" % (total + 1 & 0xFFFF)])


@unittest.skipUnless(os.path.exists(SIM), "simulator not built")
class Finger(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="sd-")
        self.p = subprocess.Popen([SIM, folder + "/port", folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.lines = []
        threading.Thread(target=lambda: self.lines.extend(iter(self.p.stdout.readline, "")), daemon=True).start()
        while not any("DECK READY" in z for z in self.lines):
            time.sleep(0.05)
        self.cable = os.open(folder + "/port", os.O_RDONLY | os.O_NOCTTY)   # unread, it would fill up and block
        threading.Thread(target=self.empty, daemon=True).start()

    def empty(self):
        try:
            while os.read(self.cable, 4096):
                pass
        except OSError:
            pass

    def tearDown(self):
        self.p.kill()
        self.p.wait()

    def say(self, text, pause=0.1):
        self.p.stdin.write("PING\n" + text + "\n")
        self.p.stdin.flush()
        time.sleep(pause)

    def answers(self):
        return [z.split()[2] for z in self.lines if z.startswith("ANSWER")]

    def open_card(self):
        self.say(message("aaaaaaaa"), 0.5)
        self.say("SESSION 1", 1.3)

    def keys(self, names):
        self.say("\n".join(["K %d -\t%s" % (i + 1, n) for i, n in enumerate(names)] + ["KEND %d" % (len(names) // 9)]), 0.3)

    def swipe(self, start, end):
        for i in range(6):
            self.say("FINGER %d 250" % (start + (end - start) * i // 5), 0.03)
        self.say("FINGER UP", 0.6)

    def place(self):
        self.say("PING", 0.15)
        return [z.split()[-1] for z in self.lines if z.startswith("PONG")][-1]

    def pressed(self):
        return [z.strip() for z in self.lines if z.startswith("KEY")]

    def test_two_pages_of_keys(self):
        self.keys(["a"] + [""] * 8 + ["b"] + [""] * 8)
        places = [self.place()]
        for start, end in [(400, 80)] * 3 + [(80, 400)]:   # the third swipe hits the end
            self.swipe(start, end)
            places.append(self.place())
        self.assertEqual(places, ["1", "2", "3", "3", "2"])
        self.assertEqual(self.pressed(), [])               # a swipe is not a tap
        self.say("TAP 1")
        self.say("PAGE 3", 0.6)
        self.say("TAP 1")
        self.say("TAP 2")                                  # empty
        self.assertEqual(self.pressed(), ["KEY 1", "KEY 10"])
        self.keys(["a"] + [""] * 8)                        # second page removed while it is open
        self.assertEqual(self.place(), "2")
        self.say("PAGE 3", 0.4)
        self.assertEqual(self.place(), "2")

    def test_lost_and_damaged_keys_are_noticed(self):
        def key(name):
            return {"name": name, "icon": "", "action": {}}

        def total():
            self.say("PING", 0.15)
            return int([link.PONG_KEYS.fullmatch(z.strip()) for z in self.lines if z.startswith("PONG")][-1][1])

        text = link.key_lines([key("Caf\u00e9")] + [None] * 8 + [key("b")] + [None] * 8)
        right = link.checksum(text.split("\n")[:-1])
        self.say(text, 0.3)
        self.assertEqual(total(), right)
        self.assertIn("DONE KEYS", [z.strip() for z in self.lines])
        self.say(text.replace("KEND 2", "KEND x"), 0.3)     # damaged: nothing may be thrown away
        self.assertEqual(total(), right)
        changed = text.replace("\tb", "\tc")
        self.say(changed.replace("K 10 ", "K ?0 "), 0.3)    # this line did not arrive
        self.assertNotEqual(total(), link.checksum(changed.split("\n")[:-1]))
        self.say(changed, 0.3)
        self.assertEqual(total(), link.checksum(changed.split("\n")[:-1]))

    def test_tap_answers(self):
        self.open_card()
        self.say(YES)
        self.say("FINGER UP", 0.3)
        self.assertEqual(self.answers(), ["aaaaaaaa"])

    def test_finger_never_answers_the_next_question(self):
        self.open_card()
        self.say(YES)
        self.say("FINGER UP", 1.4)          # answer is on its way, but the question was settled on the Mac
        self.say(message("bbbbbbbb"), 0.2)
        self.say("AFAIL aaaaaaaa", 2.2)     # after 2.5 s the display swaps the card
        self.say(YES, 0.8)                  # down before, up after
        self.say("FINGER UP", 0.3)
        self.assertEqual(self.answers(), ["aaaaaaaa"])
        time.sleep(1.5)                     # reading time is over, now it counts
        self.say(YES)
        self.say("FINGER UP", 0.3)
        self.assertEqual(self.answers(), ["aaaaaaaa", "bbbbbbbb"])


if __name__ == "__main__":
    unittest.main()
