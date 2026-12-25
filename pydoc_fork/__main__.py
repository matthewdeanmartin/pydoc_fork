# noinspection PyPep8
"""pydoc_fork
A fork of pydoc that is optimized for generating html documentation in a CI context.
Exits with 1 if a requested package could not be documented.

Usage:
  pydoc_fork <package>... [options]
  pydoc_fork (-h | --help)
  pydoc_fork --version

Options:
  -h --help                    Show this screen.
  -v --version                 Show version.
  --quiet                      No printing or logging.
  --verbose                    Crank up the logging.
  --config <config>            pyproject.toml, other toml file, or folder with a pyproject.toml.
  --theme <theme>              Theme selection (classic, light, dark).
  --project_name <name>        Project name for headings.
  --no_index                   Do not generate an index.html file.
  --document_internals         respect underscore or __all__ private
  --prefer_docs_python_org     link to python.org or generate own stdlib docs
  -o --output <folder>         where to write files [default: docs]
"""

# TODO: implement this
#   pydoc_fork dot_notation <importable>... [--output=<folder>] [--document_internals]
#   pydoc_fork source_path <path>... [--output=<folder>] [--document_internals]

import logging
import sys

import docopt

from pydoc_fork import commands, settings
from pydoc_fork.__about__ import __version__
from pydoc_fork.settings import load_config

LOGGER = logging.getLogger(__name__)
LOGGERS: list[logging.Logger] = []


def main() -> int:
    """Get the args object from command parameters"""
    arguments = docopt.docopt(__doc__, version=f"pydoc_fork {__version__}")
    config_path = arguments.get("--config")
    if config_path:
        load_config(config_path)

    LOGGER.debug("Invoking with docopts: %s", arguments)
    output_folder = arguments["--output"]

    # TODO: add lists of packages
    package = arguments["<package>"] or []
    if arguments.get("--quiet"):
        logging.getLogger("pydoc_fork").setLevel(logging.CRITICAL + 1)
    if arguments.get("--document_internals"):
        settings.DOCUMENT_INTERNALS = arguments["--document_internals"]
    if arguments.get("--prefer_docs_python_org"):
        settings.PREFER_DOCS_PYTHON_ORG = arguments["--prefer_docs_python_org"]
    if arguments.get("--theme"):
        settings.THEME = arguments["--theme"]
    if arguments.get("--project_name"):
        settings.PROJECT_NAME = arguments["--project_name"]
    if arguments.get("--no_index"):
        settings.GENERATE_INDEX = False

    if arguments.get("--verbose"):
        # root logger, all modules
        for root in ("pydoc_fork", "__main__"):
            logger = logging.getLogger(root)
            logger.setLevel(logging.DEBUG)
            handler = logging.StreamHandler()
            handler.setLevel(logging.DEBUG)
            log_format = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            formatter = logging.Formatter(log_format)
            handler.setFormatter(formatter)
            logger.addHandler(handler)
            LOGGERS.append(logger)

    commands.process_path_or_dot_name(
        package,
        output_folder=output_folder,
    )
    if settings.FAILED_MODULES:
        LOGGER.error("Could not document: %s", ", ".join(settings.FAILED_MODULES))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
