"""Process commands as pure python functions.

All the CLI logic should be handled in __main__.
"""

import glob
import logging
import os
import os.path
import pkgutil
from collections.abc import Iterable, Iterator

from pydoc_fork import settings
from pydoc_fork.inspector.custom_types import TypeLike
from pydoc_fork.inspector.module_utils import ImportTimeError, safe_import
from pydoc_fork.inspector.path_utils import _adjust_cli_sys_path, locate_file
from pydoc_fork.inspector.utils import describe, resolve
from pydoc_fork.reporter.format_page import render

LOGGER = logging.getLogger(__name__)


def document_one(
    thing: TypeLike | str,
    output_folder: str,
    force_load: bool = False,
) -> str | None:
    """Write HTML documentation to a file in the current directory."""
    try:
        the_object, name = resolve(thing, force_load)
    except (ImportError, ImportTimeError):
        LOGGER.warning("document_one failed for %s with folder %s", thing, output_folder)
        return None

    # MR
    # should go in constructor, but what? no constructor
    settings.OUTPUT_FOLDER = output_folder
    page_out = render(describe(the_object), the_object, name)
    full_path = calculate_file_name(name, output_folder)

    if full_path is None:
        return None

    with open(full_path, "w", encoding="utf-8") as file:
        file.write(page_out)
    LOGGER.info("wrote %s.html", name)
    return full_path
    # except (ImportError, ErrorDuringImport) as value:
    #     print(value)
    # return ""


def calculate_file_name(name: str, output_folder: str) -> str | None:
    """Returns name. If this was written, what would its name be. Returns None for degenerate names."""
    name = (
        name.replace("<", "")
        .replace(">", "")
        .replace(":", "")
        .replace(",", "_")
        .replace(" ", "_")
        .replace("(", "")
        .replace(")", "")
        .strip(".")
    )
    if not name:
        LOGGER.warning("Skipping degenerate module name, would produce invalid filename")
        return None
    full_path = output_folder + os.sep + name + ".html"

    return full_path


def modules_in_current() -> list[str]:
    """Convert . shortcut into list of modules"""
    current = os.getcwd()
    files = glob.glob(os.path.join(current, "*.py"))
    py_files = [os.path.basename(f)[:-3] for f in files if os.path.isfile(f)]
    # Filter out __init__.py if we only want modules? Usually __init__.py is the package itself.

    # Also look for packages (directories with __init__.py)
    folders = [f for f in os.listdir(current) if os.path.isdir(os.path.join(current, f))]
    py_folders = [f for f in folders if os.path.isfile(os.path.join(current, f, "__init__.py"))]

    found = py_files + py_folders
    LOGGER.debug("Adding these modules from current folder to document %s", found)
    return found


def write_docs_per_module(
    modules: list[str],
    output_folder: str,
    skip_if_written: bool = False,
) -> list[str]:
    """Write out HTML documentation for all modules in a directory tree."""

    requested = [m for m in modules if m != "."]
    if "." in modules:
        discovered = [m for m in modules_in_current() if m not in requested]
        modules = requested + discovered
    # This is going to handle filesystem paths, e.g. ./module/submodule.py
    # There will be ANOTHER method to handle MODULE paths, e.g. module.submodule"
    # Attempting to mix these two types is a bad idea.
    written: list[str] = []
    for module in modules:
        count_before = len(written)
        # file
        if module.lower().endswith(".py"):
            full_path = document_one(module[:-3], output_folder)
            if full_path:
                written.append(full_path)
        else:
            full_path = document_one(module, output_folder)
            if full_path:
                written.append(full_path)
            # "." needs to mean pwd... does it?
            full_paths = document_directory(".", output_folder, for_only=module)
            written.extend(full_paths)
        # Modules found through "." are best effort, only named ones must succeed.
        if module in requested and len(written) == count_before:
            settings.FAILED_MODULES.append(module)
    if not written and not settings.FAILED_MODULES:
        settings.FAILED_MODULES.append(".")
    # One pass, not ready to walk entire tree.

    third_party_written = write_docs_live_module(output_folder, 0, skip_if_written)
    written.extend(third_party_written)
    return written


def write_docs_live_module(
    output_folder: str,
    total_third_party: int = 0,
    skip_if_written: bool = False,
) -> list[str]:
    """Write out HTML documentation for all modules in a directory tree."""

    # This is going to handle filesystem paths, e.g. ./module/submodule.py
    # There will be ANOTHER method to handle MODULE paths, e.g. module.submodule"
    # Attempting to mix these two types is a bad idea.
    written: list[str] = []
    while settings.MENTIONED_MODULES and total_third_party <= 100:
        module = settings.MENTIONED_MODULES.pop()
        thing, name = module  # destructure it
        # should only be live modules or dot notation modules, not paths.
        full_path = calculate_file_name(name, output_folder)
        if full_path is None:
            settings.MENTIONED_MODULES.discard(module)
            continue
        if os.path.exists(full_path) and skip_if_written:
            settings.MENTIONED_MODULES.discard(module)
        else:
            actual_full_path = document_one(thing, output_folder)
            total_third_party += 1
            if actual_full_path:
                written.append(actual_full_path)
            settings.MENTIONED_MODULES.discard(module)

    # TODO: make this a param
    return written


def walk_modules(paths: Iterable[str], for_only: str = "", prefix: str = "") -> Iterator[str]:
    """Yield dotted names of modules under paths, limited to for_only and its submodules.

    Unlike pkgutil.walk_packages, this never imports packages unrelated to for_only,
    and a package that fails to import is skipped instead of ending the walk.
    """
    for _, modname, is_package in pkgutil.iter_modules(paths, prefix):
        wanted = not for_only or modname == for_only or modname.startswith(for_only + ".")
        if wanted:
            yield modname
        if is_package and (wanted or for_only.startswith(modname + ".")):
            try:
                package = safe_import(modname)
            except ImportTimeError:
                continue
            yield from walk_modules(getattr(package, "__path__", []), for_only, modname + ".")


def document_directory(
    source_directory: str,
    output_folder: str,
    for_only: str = "",
) -> list[str]:
    """Write out HTML documentation for all modules in a directory tree."""
    LOGGER.debug("document_directory: Walking packages for %s", source_directory)

    full_paths: list[str] = []
    for modname in walk_modules([source_directory], for_only):
        if modname.endswith(".__main__") or modname == "__main__":
            continue
        LOGGER.debug("document_directory: current module: %s)", modname)
        full_path = document_one(modname, output_folder)
        if full_path:
            full_paths.append(full_path)
    return full_paths


def process_path_or_dot_name(
    files: list[str],
    output_folder: str,
    overwrite_existing: bool = False,
) -> list[str]:
    """
    Generate html documentation for all modules found at paths or
    dot notation module names.

    Args:
        files:
        output_folder:
        overwrite_existing:

    Returns:
        List of successfully documented modules
    """
    LOGGER.debug("process_path_or_dot_name for %s and writing to %s", files, output_folder)

    settings.FAILED_MODULES.clear()

    if not os.path.exists(output_folder):
        os.makedirs(output_folder)

    from pydoc_fork.reporter.themes import get_theme_css

    base_style_path = locate_file("templates/style.css", __file__)
    with open(base_style_path, encoding="utf-8") as f:
        base_style = f.read()

    # Replace :root block with theme-specific variables
    import re

    theme_vars = get_theme_css(settings.THEME)
    new_style = re.sub(r":root\s*{[^}]*}", theme_vars, base_style, flags=re.MULTILINE)

    with open(os.path.join(output_folder, "style.css"), "w", encoding="utf-8") as f:
        f.write(new_style)

    _adjust_cli_sys_path()

    written = write_docs_per_module(files, output_folder, skip_if_written=not overwrite_existing)

    if settings.GENERATE_INDEX:
        from pydoc_fork.reporter.format_page import docindex, page

        index_modules = []
        unique_basenames = sorted(list(set(os.path.basename(path) for path in written)))
        for basename in unique_basenames:
            if basename in ("style.css", "index.html"):
                continue
            module_name = basename[:-5]  # remove .html
            index_modules.append({"name": module_name, "url": basename})

        index_content = docindex(index_modules)
        index_html = page("Index", index_content)
        with open(os.path.join(output_folder, "index.html"), "w", encoding="utf-8") as f:
            f.write(index_html)
        LOGGER.info("wrote index.html")
        written.append(os.path.join(output_folder, "index.html"))

    return written


# def something():
#     """ a doctest in a docstring
#     >>> something()
#     42
#     """
#     return 42

if __name__ == "__main__":
    process_path_or_dot_name(["."], output_folder="tmp")
    # process_path_or_dot_name([".\\"], output_folder="docs_api")
    # process_path_or_dot_name(["pydoc_fork"], output_folder="docs_api")
    # process_path_or_dot_name(["sys"], output_folder="docs_api")
    # process_path_or_dot_name(
    #     ["cats"], output_folder="docs_api"
    # )  # writes cats.html, even tho this isn't a module!
    # process_path_or_dot_name(["inspect"], output_folder="docs_api")
