"""python3 -m noddeck run | settings | install | uninstall"""
import subprocess
import sys
import threading

from . import config, install


def run():
    from .core import Core
    from .link import Link, log
    from .server import Server
    config.prepare()
    core = Core()
    link = Link(core)
    core.changed = link.wake
    server = Server(config.load()["port"], core, link)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log("NodDeck started on port %d" % server.server_address[1])
    link.run()


def settings():
    # The token travels behind the #, browsers never send that part to a server
    subprocess.run(["/usr/bin/open", "http://127.0.0.1:%d/#%s" % (config.load()["port"], config.token())])


commands = {"run": run, "settings": settings, "install": install.install, "uninstall": install.uninstall}
if len(sys.argv) != 2 or sys.argv[1] not in commands:
    sys.exit("Usage: " + __doc__)
commands[sys.argv[1]]()
