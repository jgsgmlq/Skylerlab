"""The imports under ``app/`` and the direction each one may go in (ADR 0014; `docs/目标结构.md` §2).

A module takes a side: the base, the tables, the pipeline, one of the five domains, or none of them (the HTTP
layer and the entry points are not judged). ``violations()`` names every import that goes the wrong way.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

# Lowest first. A domain may use the domains before it, and the base and the tables.
DOMAINS = ("collect", "knowledge", "research", "studio", "me")
JUDGED = ("base", "models", "pipeline", *DOMAINS)

# The entry points and the assembly: they may import anything.
TOP = {
    "app",
    "app.main",
    "app.__main__",
    "app.container",
    "app.registration",
    "app.kbcli",
    "app.migrate",
    "app.migrate_topics",
}

# The HTTP layer, the response shapes and the texts: nobody's, not judged.
NOBODY = TOP | {"app.serializers", "app.prompts", "app.services"}  # services/ itself has no code

# Files that are still in the old places (services/ or the top level), by the domain they belong to. They shrink
# as batches B5 to B8 move them into their packages: a domain that has moved is a package of its own name,
# ``app.collect`` and so on. The ``router.py`` of a domain is its HTTP layer: it composes an answer from whatever
# the page asks for, so like ``app/api/`` it is on no side. A module on no side is an error here, not a silent pass.
OLD_DOMAINS = {
    "app.taxonomy": "knowledge",
    "app.services.kb": "knowledge",
    "app.services.signal": "knowledge",
    "app.services.knowledge": "knowledge",
    "app.services.docs": "knowledge",
    "app.services.research": "research",
    "app.services.research_topics": "research",
    "app.services.synthesis": "research",
    "app.services.migrate_topics": "research",
    "app.services.reviews": "studio",
    "app.services.imports": "studio",
    "app.services.conversations": "me",
    "app.services.tutor": "me",
    "app.services.trails": "me",
    "app.services.dashboard": "me",
}


ROUTER = re.compile(r"[a-z]+/router\.py")  # the HTTP layer of a domain package, e.g. collect/router.py


def module_name(path: Path) -> str:
    parts = list(path.relative_to(APP.parent).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


FILES = sorted(path for path in APP.rglob("*.py") if "__pycache__" not in path.parts)
MODULES = {module_name(path) for path in FILES}


def layer(module: str) -> str:
    """The side a module is on: ``base``, ``models``, ``pipeline``, a domain, or ``""`` when it is not judged."""
    if module in NOBODY or module.startswith(("app.api", "app.schemas")):
        return ""
    if module.endswith(".router") or ".router." in module:
        return ""
    for domain in DOMAINS:
        if module == f"app.{domain}" or module.startswith(f"app.{domain}."):
            return domain
    if module == "app.base" or module.startswith("app.base."):
        return "base"
    if module == "app.models" or module.startswith("app.models."):
        return "models"
    if module == "app.pipeline" or module.startswith("app.pipeline."):
        return "pipeline"
    for name, domain in OLD_DOMAINS.items():
        if module == name or module.startswith(name + "."):
            return domain
    if module.startswith("app.services.slides"):
        return "studio"  # slides/ stays as it is until B8
    raise LookupError(f"{module} is on no side: name it in tests/architecture.py")


def _resolve(name: str) -> str | None:
    parts = name.split(".")
    for cut in range(len(parts), 0, -1):
        candidate = ".".join(parts[:cut])
        if candidate in MODULES:
            return candidate
    return None


def imports_of(path: Path) -> list[tuple[str, int]]:
    """Every module inside the app that ``path`` imports, wherever in the file the import stands."""
    found: list[tuple[str, int]] = []
    me = module_name(path)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            # `from app.pipeline import tools` is an import of the module tools; anything else is of app.pipeline
            names = [
                f"{node.module}.{alias.name}" if _resolve(f"{node.module}.{alias.name}") else node.module
                for alias in node.names
            ]
        else:
            continue
        for name in names:
            target = _resolve(name)
            if target is not None and target != me and not target.startswith(me + "."):
                found.append((target, node.lineno))
    return found


def against(importer: str, imported: str) -> bool:
    """Whether the import goes the wrong way for the two modules' sides."""
    a, b = layer(importer), layer(imported)
    if a not in JUDGED:
        return False
    if (
        b not in JUDGED
    ):  # the HTTP layer and the entry points are nobody's to import from below; the top is the container
        return a == "base" and imported in TOP and imported != "app"
    if a == "base" and b not in ("base", "models"):
        return True
    if a == "models" and b not in ("base", "models"):
        return True
    if a in DOMAINS and (b == "pipeline" or (b in DOMAINS and DOMAINS.index(b) > DOMAINS.index(a))):
        return True
    return False


def violations() -> set[str]:
    """Every import that goes the wrong way, as ``importer -> imported``."""
    found = set()
    for path in FILES:
        if not layer(module_name(path)):
            continue
        for target, _line in imports_of(path):
            if against(module_name(path), target):
                found.add(f"{module_name(path)} -> {target}")
    return found


def commits_in_routers() -> set[tuple[str, str]]:
    """Every ``session.commit()`` in a router (under ``app/api/`` and each domain's ``router.py``), as
    ``(module, function)``. A router hands over to a service and returns its model; the commit belongs to the
    service."""
    found = set()
    for path in sorted(APP.rglob("*.py")):
        relative = path.relative_to(APP).as_posix()
        if not (relative.startswith("api/") or ROUTER.fullmatch(relative)) or "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(function):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "commit"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "session"
                ):
                    found.add((f"app.{relative.removesuffix('.py').replace('/', '.')}", function.name))
    return found
