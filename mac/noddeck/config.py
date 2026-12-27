"""Settings: which key does what, plus the port and token for the local server.

~/.noddeck/config.json   {"port": 47810, "keys": [nine entries per page, null = empty key]}
                             one key: {"name": "Mail", "action": {"type": "app", "value": "com.apple.mail"},
                                       "icon": "0a1b2c3d" or ""}
                             optional "serial": "/dev/cu.usbserial-110" to use only this port
~/.noddeck/icons/        one file per icon, 88 x 88, ready for the display
~/.noddeck/token         secret shared with the hooks and the settings page
"""
import json
import os
import re
import secrets
import threading

HOME = os.environ.get("NODDECK_HOME") or os.path.expanduser("~/.noddeck")
PORT = 47810
PER_PAGE = 9
MAX_PAGES = 2   # same number in main.cpp and settings.html
MAX_KEYS = PER_PAGE * MAX_PAGES
MAX_GROUP = 9   # one key can press this many others. More could take longer than the display waits (18 s)
ICON_SIZE = 88
ICON_BYTES = ICON_SIZE * ICON_SIZE * 3   # RGB565 for all pixels, then one byte alpha per pixel
NAME_BYTES = 40
MEDIA_APPS = ("Spotify", "Music")
MEDIA_COMMANDS = ("playpause", "next track", "previous track")
APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}")
ICON_ID = re.compile(r"[0-9a-f]{8}")

lock = threading.RLock()


def path(*parts):
    return os.path.join(HOME, *parts)


def write_file(target, data):
    """Readable only by you, and never half written."""
    temporary = target + ".new"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(temporary, target)


def prepare():
    os.makedirs(path("icons"), exist_ok=True)
    os.chmod(HOME, 0o700)


def token():
    with lock:
        try:
            with open(path("token"), encoding="ascii") as f:
                value = f.read().strip()
            if len(value) >= 32:
                return value
        except OSError:
            pass
        prepare()
        value = secrets.token_hex(24)
        write_file(path("token"), value.encode())
        return value


def load():
    """Always returns something usable, even if the file is missing or broken."""
    try:
        with open(path("config.json"), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    port = raw.get("port")
    entries = raw.get("keys") if isinstance(raw.get("keys"), list) else []
    keys = []
    for i in range(PER_PAGE * min(MAX_PAGES, max(1, -(-len(entries) // PER_PAGE)))):
        try:
            keys.append(check_key(entries[i]) if i < len(entries) else None)
        except ValueError:
            keys.append(None)   # one broken key must not take the others down
    return {"port": port if type(port) is int and 1024 <= port <= 65535 else PORT, "keys": keys,
            "serial": raw["serial"] if isinstance(raw.get("serial"), str) else ""}


def version(keys):
    """Tells two states of the keys apart, so an old browser tab cannot undo newer changes."""
    return icon_id(json.dumps(keys, sort_keys=True).encode())


def label(i, keys):
    """How the user finds key i (from 0)."""
    return "Page %d, key %d" % (i // PER_PAGE + 1, i % PER_PAGE + 1) if len(keys) > PER_PAGE else "Key %d" % (i + 1)


def save_keys(entries, based_on):
    """Checks everything first and only then writes. Raises ValueError with a text for the user."""
    if not isinstance(entries, list) or len(entries) % PER_PAGE or not entries:
        raise ValueError("Expected %d keys per page" % PER_PAGE)
    if len(entries) > MAX_KEYS:
        raise ValueError("The display has room for %d pages" % MAX_PAGES)
    keys = []
    for i, entry in enumerate(entries):
        try:
            keys.append(check_key(entry))
        except ValueError as e:
            raise ValueError("%s: %s" % (label(i, entries), e))
    for i, key in enumerate(keys):
        for n in (key["action"]["value"] if key and key["action"]["type"] == "keys" else []):
            if n > len(keys) or not keys[n - 1] or keys[n - 1]["action"]["type"] == "keys":
                raise ValueError("%s: it uses a key that is empty or runs several keys itself" % label(i, keys))
    with lock:
        config = load()
        if version(config["keys"]) != based_on:
            raise ValueError("The keys were changed somewhere else. Please reload this page.")
        config["keys"] = keys
        prepare()
        write_file(path("config.json"), json.dumps(config, ensure_ascii=False, indent=1).encode())
        used = {k["icon"] for k in keys if k}
        for name in os.listdir(path("icons")):
            if name not in used:
                os.unlink(path("icons", name))
    return keys


def check_key(entry):
    if entry is None:
        return None
    if not isinstance(entry, dict) or not isinstance(entry.get("action"), dict):
        raise ValueError("is damaged")
    name = " ".join(str(entry.get("name") or "").split())
    if not name:
        raise ValueError("needs a name")
    if len(name.encode()) > NAME_BYTES:
        raise ValueError("name is too long")
    kind, value = entry["action"].get("type"), entry["action"].get("value")
    if kind == "keys":
        if not isinstance(value, list) or not 1 <= len(value) <= MAX_KEYS \
                or any(type(n) is not int or not 1 <= n <= MAX_KEYS for n in value):
            raise ValueError("choose at least one other key")
        value = list(dict.fromkeys(value))
        if len(value) > MAX_GROUP:
            raise ValueError("choose %d keys at most" % MAX_GROUP)
    else:
        if not isinstance(value, str):
            raise ValueError("has nothing to do yet")
        value = value.strip()
        if kind == "app":
            if not APP_ID.fullmatch(value):
                raise ValueError("choose an app")
        elif kind == "url":
            if not re.fullmatch(r"https?://[^\s\x00-\x1f]{1,2000}", value):
                raise ValueError("the address must start with http:// or https://")
        elif kind == "shortcut":
            if not value or value.startswith("-") or len(value) > 200 or any(c < " " for c in value):
                raise ValueError("enter the name of a shortcut")
        elif kind == "media":
            app, _, command = value.partition(":")
            if app not in MEDIA_APPS or command not in MEDIA_COMMANDS:
                raise ValueError("choose a media command")
        else:
            raise ValueError("unknown action")
    icon = entry.get("icon") or ""
    if icon and not (isinstance(icon, str) and ICON_ID.fullmatch(icon) and os.path.isfile(path("icons", icon))):
        icon = ""
    return {"name": name, "action": {"type": kind, "value": value}, "icon": icon}


# ---- Icons

def icon_id(data):
    """FNV-1a, 32 bit. The firmware calculates the same to check what arrived."""
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return "%08x" % h


def add_icon(rgba):
    """Takes 88 x 88 pixels as RGBA, stores them the way the display draws them. Returns the icon id."""
    if len(rgba) != ICON_SIZE * ICON_SIZE * 4:
        raise ValueError("An icon must be %d x %d pixels" % (ICON_SIZE, ICON_SIZE))
    colors, alpha = bytearray(), bytearray()
    for i in range(0, len(rgba), 4):
        r, g, b, a = rgba[i:i + 4]
        colors += (((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)).to_bytes(2, "little")
        alpha.append(a)
    data = bytes(colors + alpha)
    name = icon_id(data)
    with lock:
        prepare()
        write_file(path("icons", name), data)
    return name


def read_icon(name):
    if not ICON_ID.fullmatch(name):
        return None
    try:
        with open(path("icons", name), "rb") as f:
            data = f.read()
    except OSError:
        return None
    return data if len(data) == ICON_BYTES else None
