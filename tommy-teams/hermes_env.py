"""Make the Python packages that come with Hermes usable from a script that is not part of Hermes.

Hermes keeps its packages (PyYAML and the rest) in its own folder, and where that folder is has moved
between Hermes versions. need("yaml") tries this Python as it is, then Hermes' own start-up module, then
every Hermes package folder on disk, so the scripts beside this file run under whichever Python starts them."""
import glob, os, sys
HOME = os.path.expanduser("~/.hermes")
_PLACES = ("installs/*/environments/*/venv/lib/python*/site-packages", "installs/*/environments/*/lib/python*/site-packages",
           "installs/*/venv/lib/python*/site-packages", "hermes-agent/.venv/lib/python*/site-packages",
           "hermes-agent/venv/lib/python*/site-packages", "hermes-agent/.hermes/lib/python*/site-packages",
           "venv/lib/python*/site-packages", ".venv/lib/python*/site-packages", "tools/python-*/lib/python*/site-packages")


def _has(folder, module):
    return os.path.isfile(os.path.join(folder, module, "__init__.py")) or os.path.isfile(os.path.join(folder, module + ".py"))


def need(module="yaml"):
    """Import a package that comes with Hermes and return it. Stops with a plain message if it is nowhere."""
    try:
        return __import__(module)
    except ImportError:
        pass
    try:
        if os.path.join(HOME, "hermes-agent") not in sys.path:
            sys.path.insert(0, os.path.join(HOME, "hermes-agent"))
        os.environ.setdefault("HERMES_HOME", HOME)
        import hermes_bootstrap  # noqa: F401  (sets up Hermes' packages on the versions that have it)
        return __import__(module)
    except Exception:
        pass
    found = []
    for pat in _PLACES:
        found += glob.glob(os.path.join(HOME, pat))
    if not any(_has(sp, module) for sp in found):
        for root, dirs, _ in os.walk(HOME):                  # last resort: look for it, a few folders deep
            if "site-packages" in dirs:
                found.append(os.path.join(root, "site-packages"))
            skip = ("site-packages", "node_modules", ".git", "cache", "logs", "sessions", "__pycache__")
            dirs[:] = [] if root[len(HOME):].count(os.sep) >= 9 else [d for d in dirs if d not in skip]
    mine = "python%d.%d" % sys.version_info[:2]              # a folder built for this Python first, then the newest
    found = [sp for sp in dict.fromkeys(found) if _has(sp, module)]
    for sp in sorted(found, key=lambda sp: (mine in sp.split(os.sep), os.path.getmtime(sp)), reverse=True):
        sys.path.append(sp)
        try:
            return __import__(module)
        except Exception:
            sys.path.remove(sp)
            for name in [m for m in sys.modules if m == module or m.startswith(module + ".")]:
                del sys.modules[name]
    sys.exit(module + " was not found. It comes with Hermes: run this with the Python Hermes itself uses\n"
             "(the first item printed by: hermes --print-runtime-command).")
