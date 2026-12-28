"""Runs while the container is built: copy only what the program needs, and list the licence of every part.

The build fails when a part under the GPL, LGPL or AGPL would get in that is not our own program.
"""

import json
import re
import shutil
import subprocess
import sys
import sysconfig
from importlib.metadata import distributions
from pathlib import Path

OUT = Path(sys.argv[-1])
APP = Path("/app")
OURS = "scitex-courier"
LIBRARY = Path(sysconfig.get_path("stdlib"))
# readline and gdbm are under the GPL, parts of xz too; the others are only not needed
NOT_NEEDED = ("readline", "_gdbm", "_dbm", "_lzma", "_curses", "_curses_panel", "_sqlite3", "_tkinter")
LEFT_OUT = ("site-packages", "__pycache__", "test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3")
COPYLEFT = re.compile(r"\b[AL]?GPL|GNU .*General Public", re.IGNORECASE)


def ask(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def replace_libgcc():
    """The wheel of cryptography brings libgcc_s (GPL with an exception). LLVM's libunwind does the same work."""
    for bundled in APP.glob("cryptography.libs/libgcc_s*"):
        shutil.copyfile("/usr/lib/libunwind.so.1", bundled)


def copy(path):
    target = OUT / path.relative_to("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, target)  # follows links: the content under the name that is asked for


def libraries(program):
    """The shared libraries that a program or module loads, all the way down."""
    found = subprocess.run(["ldd", str(program)], capture_output=True, text=True).stdout
    return {Path(word) for word in re.findall(r"(/\S+)", found)}


def system_part(path):
    """Name, version and licence of the Alpine package that a file comes from."""
    package = ask("apk", "info", "--who-owns", str(path)).split(" is owned by ")[1].strip()
    name, version, release = package.rsplit("-", 2)
    licence = ask("apk", "info", "--license", name).split("license:")[1].split("\n\n")[0].strip()
    return name, {"version": f"{version}-{release}", "licence": licence}


def python_part(distribution):
    facts = distribution.metadata
    licence = facts["License-Expression"] or facts["License"]
    if not licence:
        kinds = [c.rpartition(" :: ")[2] for c in facts.get_all("Classifier", []) if c.startswith("License ::")]
        licence = ", ".join(kinds)
    return facts["Name"].lower(), {"version": distribution.version, "licence": licence}


def main():
    replace_libgcc()
    interpreter = Path("/usr/bin/python3").resolve()
    files = {Path("/usr/bin/python3")}
    for path in LIBRARY.rglob("*"):
        inside = path.relative_to(LIBRARY).parts
        if path.is_file() and not set(inside) & set(LEFT_OUT) and path.name.split(".")[0] not in NOT_NEEDED:
            files.add(path)
    modules = [p for p in files | set(APP.rglob("*")) if ".so" in p.name] + [interpreter]
    loaded = set().union(*(libraries(module) for module in modules))
    loaded = {path for path in loaded if not path.is_relative_to(APP)}
    for path in files | loaded:
        copy(path)
    shutil.copytree(APP, OUT / "app", ignore=shutil.ignore_patterns("__pycache__", "bin"))

    parts = dict(system_part(path.resolve()) for path in loaded | {interpreter})
    parts |= dict([system_part("/usr/lib/libunwind.so.1")])
    parts |= dict(python_part(d) for d in distributions(path=[str(APP)]))
    (OUT / "licences.json").write_text(json.dumps(dict(sorted(parts.items())), indent=2) + "\n")
    print((OUT / "licences.json").read_text())
    wrong = [n for n, p in parts.items() if n != OURS and (not p["licence"] or COPYLEFT.search(p["licence"]))]
    if wrong:
        sys.exit(f"not allowed in this container, or without a licence: {', '.join(wrong)}")
    (OUT / "data").mkdir()


if __name__ == "__main__":
    main()
