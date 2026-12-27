"""What a key can do on the Mac. Free shell commands are left out on purpose."""
import glob
import os
import plistlib
import subprocess
import tempfile
import xml.parsers.expat

from . import config

APP_FOLDERS = ("/Applications", "/Applications/*", "/System/Applications", "/System/Applications/Utilities",
               os.path.expanduser("~/Applications"), os.path.expanduser("~/Applications/*"))   # web apps are in there


def run(command, timeout=5):
    r = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[:200] or "Error %d" % r.returncode)


def perform(number, keys, nested=False):
    key = keys[number - 1] if number <= len(keys) else None
    if not key:
        raise ValueError("this key is empty")
    kind, value = key["action"]["type"], key["action"]["value"]
    if kind == "app":
        run(["/usr/bin/open", "-b", value])
    elif kind == "url":
        run(["/usr/bin/open", value])
    elif kind == "shortcut":
        # Shortcuts may run for long: only wait for an early error
        p = subprocess.Popen(["/usr/bin/shortcuts", "run", value], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if p.wait(timeout=1.5) != 0:
                raise RuntimeError("shortcut not found or failed")
        except subprocess.TimeoutExpired:
            pass
    elif kind == "media":
        app, _, command = value.partition(":")
        run(["/usr/bin/osascript", "-e", 'tell application "%s" to %s' % (app, command)], 15)
    elif kind == "keys" and not nested:
        for n in value:
            perform(n, keys, True)
    else:
        raise ValueError("nothing to do")


def bring_to_front(bundle):
    if not bundle:
        raise RuntimeError("the terminal of this session is not known yet")
    run(["/usr/bin/open", "-b", bundle], 3)


# ---- Installed apps, for the settings page

def apps():
    """{app id: (name, path)}"""
    found = {}
    for folder in APP_FOLDERS:
        for path in glob.glob(os.path.join(folder, "*.app")):
            try:
                with open(os.path.join(path, "Contents/Info.plist"), "rb") as f:
                    info = plistlib.load(f)
            except (OSError, ValueError, plistlib.InvalidFileException, xml.parsers.expat.ExpatError):
                continue
            app_id = info.get("CFBundleIdentifier")
            if isinstance(app_id, str) and config.APP_ID.fullmatch(app_id):
                found.setdefault(app_id, (os.path.basename(path)[:-4], path, info.get("CFBundleIconFile")))
    return found


def dock():
    """The apps in the Dock, in its order: [{"id", "name"}]. Only reads, the Dock itself is never changed."""
    try:
        r = subprocess.run(["/usr/bin/defaults", "export", "com.apple.dock", "-"], capture_output=True, timeout=5)
        tiles = plistlib.loads(r.stdout)["persistent-apps"]
        known, found = apps(), []
        for tile in tiles:
            data = tile.get("tile-data", {})
            app_id = data.get("bundle-identifier")
            if app_id in known:
                name = str(data.get("file-label") or known[app_id][0]).replace("\u00ad", "")   # invisible hyphens
                found.append({"id": app_id, "name": name})
        return found
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired,
            plistlib.InvalidFileException, xml.parsers.expat.ExpatError):
        return []


def app_icon(app_id):
    """The icon of an installed app as PNG, or None. It stays on this Mac and on the display."""
    app = apps().get(app_id)
    if not app or not isinstance(app[2], str):
        return None
    name = os.path.basename(app[2])
    source = os.path.join(app[1], "Contents/Resources", name if name.endswith(".icns") else name + ".icns")
    if not os.path.isfile(source):
        return None
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, "icon.png")
        try:
            run(["/usr/bin/sips", "-s", "format", "png", "-Z", "256", source, "--out", target], 10)
            with open(target, "rb") as f:
                return f.read()
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            return None
