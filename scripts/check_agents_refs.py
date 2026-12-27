"""Check that the code names AGENTS.md cites in backticks exist in the tree.

Also checks docs/DESIGN.md's "Feature mechanics" section, moved out of AGENTS.md and equally binding.
`module.NAME` (also `pkg.module.NAME`, `Class.method`): when `module` names a Python module, package or class in the repo,
`NAME` must be defined in it (a def, class, assignment or attribute at any depth, read with ast). `path/to/file.py` must
exist. A bare `UPPER_CASE` name must be assigned somewhere. Spans whose first part is not code (`meta.x`, `payload.x`,
`ctx.x`) are skipped. Prints `agents refs PASS` or every missing name, then exits 1.
"""
import ast
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TREES = ("hermes_muse", "dashboard", "scripts")
SPAN = re.compile(r"`([^`\n]+)`")
DOTTED = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
CONST = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
PATH = re.compile(r"^[\w./-]+\.py$")
FILES = re.compile(r"\.(lock|json|md|db|js|mjs|yml)$")  # file names such as `install.lock`, not code
# Not Muse code: Hermes config keys and source paths, and read-command entry names (`fence.COMMANDS` keys).
NOT_CODE = {"cron.allow_agent_scheduling", "cron.wrap_response", "cron/scheduler_delivery.py",
            "tools/deferral.py", "tools/schema_sanitizer.py",  # Hermes source files
            "MUSE_CARD_CSS"}  # a JS constant in ui/directive.js; this script only indexes Python
NOT_CODE_PREFIX = ("google.", "himalaya.", "reminders.")


def names(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            out.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            out.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            out.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.arg):
            out.add(node.arg)
    return out


def index():
    modules, classes, everything = {}, {}, set()
    for top in TREES:
        for path in (ROOT / top).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
            found = names(tree)
            everything |= found
            stem = path.parent.name if path.name == "__init__.py" else path.stem
            modules.setdefault(stem, set()).update(found)
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    classes.setdefault(node.name, set()).update(names(node))
            if path.name == "__init__.py":  # a package also exposes its submodules
                modules[stem].update(p.stem for p in path.parent.glob("*.py"))
                modules[stem].update(p.name for p in path.parent.iterdir() if p.is_dir())
    return modules, classes, everything


def check(text):
    modules, classes, everything = index()
    missing = set()
    for span in SPAN.findall(text):
        span = span.strip().rstrip("()")
        if span in NOT_CODE or span.startswith(NOT_CODE_PREFIX):
            continue
        if PATH.match(span):
            here = (ROOT / span, ROOT / "hermes_muse" / span) if "/" in span else ()
            if not any(p.is_file() for p in here) and not ("/" not in span and any(ROOT.rglob(span))):
                missing.add(span)
        elif FILES.search(span):
            continue
        elif DOTTED.match(span):
            parts = span.split(".")
            for i in range(len(parts) - 1):  # host.sessions.caller: look `caller` up in the deepest known part
                owner = parts[-2 - i]
                scope = modules.get(owner, set()) | classes.get(owner, set())
                if scope:
                    if parts[-1] not in scope:
                        missing.add(span)
                    break
        elif CONST.match(span) and span not in everything and not hasattr(os, span):
            missing.add(span)
    return sorted(missing)


def selftest():
    good = "`check_agents_refs.check` `check_agents_refs.CONST` `scripts/check_agents_refs.py` `meta.whatever` `SPAN`"
    bad = "`check_agents_refs.nope` `scripts/nope.py` `NOT_DEFINED_ANYWHERE`"
    assert check(good) == [], check(good)
    assert check(bad) == ["NOT_DEFINED_ANYWHERE", "check_agents_refs.nope", "scripts/nope.py"], check(bad)


if __name__ == "__main__":
    selftest()
    design = (ROOT / "docs" / "DESIGN.md").read_text(encoding="utf-8")
    moved = design[design.find("## Feature mechanics (moved from AGENTS.md"):] if "## Feature mechanics (moved" in design else ""
    missing = check((ROOT / "AGENTS.md").read_text(encoding="utf-8") + moved)  # the moved section is binding too
    for name in missing:
        print(f"AGENTS.md (or its moved DESIGN.md section) cites `{name}`, which is not in the tree")
    print("agents refs " + ("FAIL" if missing else "PASS"))
    sys.exit(1 if missing else 0)
