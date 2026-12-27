"""Sets everything up and removes it again.

Changes on your Mac:
  ~/.noddeck/                                  program, settings, token, log
  ~/Library/LaunchAgents/io.github.noddeck.plist   starts it with your Mac
  ~/.claude/settings.json                          our hooks and the status line, a copy is kept next to it
"""
import glob
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import time

from . import config

LABEL = "io.github.noddeck"
AGENT = os.path.expanduser("~/Library/LaunchAgents/%s.plist" % LABEL)
EVENTS = ("SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "PermissionDenied",
          "PostToolBatch", "SubagentStop", "Notification", "Stop", "StopFailure", "Interrupt", "SessionEnd")
QUESTION_S = 3600   # this long a question stays open on the display


def claude_settings():
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json")


def hook_file():
    return config.path("hook.sh")


def status_file():
    return config.path("statusline.sh")


def write_scripts(port, status_before=""):
    """Small shell scripts, so nothing slows Claude Code down. If the service is off, they stay silent."""
    header = shlex.quote(config.path("header"))
    config.write_file(config.path("header"), ("X-Deck-Token: %s\nContent-Type: application/json\n"
                                              % config.token()).encode())
    curl = "/usr/bin/curl -q -sf --noproxy '*' --connect-timeout 1 -H 'Expect:' -H @%s" % header
    url = "http://127.0.0.1:%d" % port
    hook = """#!/bin/sh
# NodDeck: tells the local service what this Claude Code session is doing.
# $1 = seconds to wait for an answer
# Scripts (claude -p) have nobody to ask. Claude Code refuses there right away, so do not make them wait.
case "${CLAUDE_CODE_ENTRYPOINT:-}" in sdk*) [ "${1:-2}" -gt 2 ] && exit 0 ;; esac
%s -m "${1:-2}" -H "X-Deck-App: ${__CFBundleIdentifier:-}" --data-binary @- %s/hook 2>/dev/null
exit 0
""" % (curl, url)
    status = """#!/bin/sh
# NodDeck: passes title and limits on, then runs your own status line.
input=$(cat)
printf '%%s' "$input" | %s -m 1 -o /dev/null --data-binary @- %s/status >/dev/null 2>&1 &
""" % (curl, url)
    if status_before:
        status += "printf '%%s' \"$input\" | /bin/sh -c %s\n" % shlex.quote(status_before)
    for target, text in ((hook_file(), hook), (status_file(), status)):
        config.write_file(target, text.encode())
        os.chmod(target, 0o700)


def is_ours(hook):
    return isinstance(hook, dict) and hook_file() in str(hook.get("command"))


def without_ours(settings):
    """Removes our entries and leaves everything else exactly as it is."""
    settings = json.loads(json.dumps(settings))
    hooks = settings.get("hooks")
    if isinstance(hooks, dict):
        for event in list(hooks):
            if not isinstance(hooks[event], list):
                continue
            groups = []
            for group in hooks[event]:
                if isinstance(group, dict) and isinstance(group.get("hooks"), list) \
                        and any(is_ours(h) for h in group["hooks"]):
                    group["hooks"] = [h for h in group["hooks"] if not is_ours(h)]
                    if not group["hooks"]:
                        continue
                groups.append(group)
            if groups or not hooks[event]:
                hooks[event] = groups
            else:
                del hooks[event]
        if not hooks:
            del settings["hooks"]
    line = settings.get("statusLine")
    if isinstance(line, dict) and status_file() in str(line.get("command")):
        before = status_before()
        if before:
            settings["statusLine"] = before
        else:
            del settings["statusLine"]
    return settings


def status_before():
    """Your own status line from before. If our note is gone, look it up in the copies of your settings."""
    if os.path.exists(config.path("statusline_before.json")):
        return read_json(config.path("statusline_before.json"))
    for copy in sorted(glob.glob(glob.escape(os.path.realpath(claude_settings())) + ".bak-noddeck-*"), reverse=True):
        try:
            line = (read_json(copy) or {}).get("statusLine")
        except (OSError, ValueError, AttributeError):
            continue
        if not (isinstance(line, dict) and status_file() in str(line.get("command"))):
            return line
    return None


def with_ours(settings):
    settings = without_ours(settings)
    hooks = settings.setdefault("hooks", {})
    command = shlex.quote(hook_file())
    for event in EVENTS:
        hooks.setdefault(event, []).append({"hooks": [{"type": "command", "command": command + " 2", "timeout": 5}]})
    hooks.setdefault("PermissionRequest", []).append({"hooks": [
        {"type": "command", "command": "%s %d" % (command, QUESTION_S), "timeout": QUESTION_S + 5}]})
    settings["statusLine"] = dict(settings.get("statusLine") or {}, type="command", command=shlex.quote(status_file()))
    return settings


def read_json(target):
    try:
        with open(target, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def save_settings(settings):
    target = os.path.realpath(claude_settings())   # it may be a link into a dotfiles folder
    if os.path.exists(target):
        shutil.copy2(target, "%s.bak-noddeck-%s" % (target, time.strftime("%Y%m%d-%H%M%S")))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    config.write_file(target, (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode())


def connect_claude(port):
    settings = read_json(claude_settings())   # a broken file raises here, before anything is changed
    if settings is None:
        settings = {}
    if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
        raise ValueError("%s has an unexpected format" % claude_settings())
    clean = without_ours(settings)
    before = clean.get("statusLine")
    config.write_file(config.path("statusline_before.json"), json.dumps(before).encode())
    write_scripts(port, before.get("command", "") if isinstance(before, dict) else "")
    save_settings(with_ours(settings))


def disconnect_claude():
    settings = read_json(claude_settings())
    if isinstance(settings, dict) and without_ours(settings) != settings:
        save_settings(without_ours(settings))


def service(*command):
    return subprocess.run(["/bin/launchctl", *command], capture_output=True, text=True)


def install():
    config.prepare()
    program = config.path("app", "noddeck")
    source = os.path.dirname(os.path.abspath(__file__))
    if os.path.realpath(source) != os.path.realpath(program):
        shutil.rmtree(program, ignore_errors=True)
        shutil.copytree(source, program, ignore=shutil.ignore_patterns("__pycache__"))
    connect_claude(config.load()["port"])
    domain = "gui/%d" % os.getuid()
    os.makedirs(os.path.dirname(AGENT), exist_ok=True)
    with open(AGENT, "wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": ["/usr/bin/python3", "-m", "noddeck", "run"],
                       "WorkingDirectory": config.path("app"), "RunAtLoad": True, "KeepAlive": True,
                       "ThrottleInterval": 10, "ProcessType": "Interactive",
                       "StandardOutPath": config.path("log.txt"), "StandardErrorPath": config.path("log.txt")}, f)
    service("bootout", "%s/%s" % (domain, LABEL))
    for _ in range(10):
        r = service("bootstrap", domain, AGENT)
        if r.returncode == 0:
            break
        time.sleep(0.5)   # the old one is still shutting down
    else:
        sys.exit("The service did not start: " + r.stderr.strip())
    print("Done. Plug in the display, new Claude Code sessions will show up by themselves.")
    print("Choose your keys:  sh install.sh settings")


def uninstall():
    disconnect_claude()
    service("bootout", "gui/%d/%s" % (os.getuid(), LABEL))
    if os.path.exists(AGENT):
        os.unlink(AGENT)
    print("Removed. Your keys are still in %s, delete that folder if you no longer need them." % config.HOME)
