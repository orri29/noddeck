"""Turns a question from Claude Code into a card for the display.

Kinds:  "e" = permission, Yes or No    "f" = pick one answer    "m" = please answer on the Mac

Rules:
  - A card only gets buttons if the display can show everything, complete and unchanged.
  - "Yes" always means just this once. The deck never changes your permission rules.
  - What the answers of a question mean is shown if there is room, otherwise the card says so.
  - Several questions at once, multiple choice and free text stay on the Mac.
"""
import json

TEXT_MAX = 400       # characters; the firmware measures again whether it really fits
TEXT_BYTES = 800
BUTTON_MAX = 44
LINE, LINES = 44, {2: 6, 3: 4, 4: 1}   # characters per line, lines that fit above 2, 3 or 4 buttons
REPLACE = (("\u2019", "'"), ("\u2018", "'"), ("\u2192", "->"), ("\t", "  "))
EXTRA = "\u2013\u2014\u201c\u201d\u201e\u2026"
DENIED = "The user pressed No on the desk display."


def drawable(c):
    return " " <= c <= "~" or "\u00a1" <= c <= "\u00ff" and c != "\u00ad" or c in EXTRA


def readable(text):
    """Only characters the display has. Unknown ones become "?", they never vanish silently."""
    for old, new in REPLACE:
        text = text.replace(old, new)
    return "".join(c if drawable(c) or c == "\n" else "?" for c in text)


def exact(text):
    """Can the display show this without losing anything?"""
    return all(drawable(c) or c == "\n" or c in "\u2019\u2018\u2192\t" for c in text)


def on_mac(text, hint=""):
    text = readable(str(text))
    return {"kind": "m", "title": "Please answer on your Mac",
            "text": text if len(text) <= 200 else text[:199] + "\u2026", "hint": hint, "choices": []}


def build(tool, tool_input):
    """Returns the card. Each choice carries the answer that goes back to Claude Code."""
    if not isinstance(tool_input, dict):
        return on_mac(tool)
    if tool == "AskUserQuestion":
        return question(tool_input)
    return permission(tool, tool_input)


def permission(tool, i):
    known = {
        "Bash": ({"command"}, {"description", "timeout", "run_in_background", "dangerouslyDisableSandbox"}),
        "Edit": ({"file_path", "old_string", "new_string"}, {"replace_all"}),
        "Write": ({"file_path", "content"}, set()),
        "WebFetch": ({"url"}, {"prompt"}),
        "WebSearch": ({"query"}, {"allowed_domains", "blocked_domains", "mode"}),
    }
    if tool not in known:
        return on_mac("Claude wants to use %s" % tool)
    needed, optional = known[tool]
    # An unknown field could change what happens, and the card would not show it
    if not needed <= set(i) <= needed | optional or any(not isinstance(i[n], str) for n in needed):
        return on_mac("Claude wants to use %s" % tool)
    hints = []
    if tool == "Bash":
        title, text = "Claude wants to run", i["command"]
        if i.get("dangerouslyDisableSandbox"):
            hints.append("Runs outside the sandbox")
        if i.get("run_in_background"):
            hints.append("Keeps running in the background")
    elif tool == "Edit":
        title = "Claude wants to edit"
        text = "\n".join([i["file_path"]] + ["- " + z for z in i["old_string"].split("\n")]
                         + ["+ " + z for z in i["new_string"].split("\n")])
        if i.get("replace_all"):
            hints.append("Replaces every match in the file")
    elif tool == "Write":
        title, text = "Claude wants to write", i["file_path"] + "\n" + i["content"]
    elif tool == "WebFetch":
        title, text = "Claude wants to open", i["url"]
    else:
        title, text = "Claude wants to search the web", i["query"]
    text = text.strip("\n").replace("\t", "  ")
    if not text.strip():
        return on_mac("Claude wants to use %s" % tool)
    if len(text) > TEXT_MAX or len(text.encode()) > TEXT_BYTES:
        return on_mac(text, "Too long for the display")
    if any(not drawable(c) and c != "\n" for c in text):
        return on_mac(text, "Contains characters the display cannot show")
    return {"kind": "e", "title": title, "text": text, "hint": ". ".join(hints), "choices": [
        {"k": "1", "text": "Yes", "answer": {"behavior": "allow"}},
        {"k": "2", "text": "No", "answer": {"behavior": "deny", "message": DENIED}}]}


def question(i):
    questions = i.get("questions")
    if not isinstance(questions, list) or not questions or not isinstance(questions[0], dict):
        return on_mac("Claude has a question")
    q = questions[0]
    text = q.get("question")
    if not isinstance(text, str) or not text.strip():
        return on_mac("Claude has a question")
    if len(questions) > 1:
        return on_mac(text, "%d questions at once" % len(questions))
    if q.get("multiSelect"):
        return on_mac(text, "More than one answer is possible")
    options = q.get("options")
    if not isinstance(options, list) or not 2 <= len(options) <= 4 \
            or any(not isinstance(o, dict) or not isinstance(o.get("label"), str) or o.get("preview") for o in options):
        return on_mac(text)
    labels = [o["label"] for o in options]
    shown = [readable(" ".join(label.split())) for label in labels]
    if len(readable(text)) > TEXT_MAX or len(readable(text).encode()) > TEXT_BYTES:
        return on_mac(text, "Too long for the display")
    if not exact(text) or not all(map(exact, labels)):
        return on_mac(text, "Contains characters the display cannot show")
    if len(set(shown)) != len(shown) or any(not 1 <= len(s) <= BUTTON_MAX for s in shown):
        return on_mac(text)
    full, hint = readable(text), ""
    about = ["%s: %s" % (s, " ".join(o["description"].split())) for s, o in zip(shown, options)
             if isinstance(o.get("description"), str) and o["description"].strip()]
    if about:
        lines = sum(-(-len(z) // LINE) for z in full.split("\n") + about)
        if lines <= LINES[len(options)] and all(map(exact, about)):
            full = readable("\n".join([full] + about))
        else:
            hint = "More about the answers on your Mac"
    return {"kind": "f", "title": "Claude asks", "text": full, "hint": hint, "choices": [
        {"k": str(n + 1), "text": s,
         "answer": {"behavior": "allow", "updatedInput": dict(i, answers={text: label})}}
        for n, (s, label) in enumerate(zip(shown, labels))]}


def as_output(answer):
    """The answer in the format Claude Code expects from a PermissionRequest hook."""
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": answer}}).encode()
