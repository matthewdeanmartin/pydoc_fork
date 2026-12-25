"""End to end checks for bugs that mocked argument parsing did not catch."""

import json
import logging
import sys

import pytest

import pydoc_fork.__main__ as main_module
from pydoc_fork import commands, settings
from pydoc_fork.inspector.utils import getdoc
from pydoc_fork.reporter import format_module
from pydoc_fork.reporter.format_class import docclass
from pydoc_fork.reporter.format_routine import docroutine
from pydoc_fork.reporter.formatter_html import html_repr, module_package_link


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    """Run in an empty folder and put back every global the CLI changes."""
    for name in (
        "PREFER_DOCS_PYTHON_ORG",
        "DOCUMENT_INTERNALS",
        "SKIP_MODULES",
        "ONLY_NAMED_AND_SUBS",
        "THEME",
        "CUSTOM_TEMPLATES",
        "GENERATE_INDEX",
        "PROJECT_NAME",
        "OUTPUT_FOLDER",
    ):
        monkeypatch.setattr(settings, name, getattr(settings, name))
    monkeypatch.setattr(settings, "MENTIONED_MODULES", set())
    monkeypatch.setattr(settings, "FAILED_MODULES", [])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    modules_before = set(sys.modules)
    logger = logging.getLogger("pydoc_fork")
    level = logger.level
    logger.setLevel(logging.WARNING)  # other tests may leave --verbose on
    yield
    logger.setLevel(level)
    for name in set(sys.modules) - modules_before:
        if name.startswith("regress_"):
            del sys.modules[name]


def run_cli(monkeypatch, *args, expected=0):
    monkeypatch.setattr(sys, "argv", ["pydoc_fork", *args])
    assert main_module.main() == expected


def make_package(folder, name, source=""):
    (folder / name).mkdir()
    (folder / name / "__init__.py").write_text(source, encoding="utf-8")


@pytest.mark.parametrize("config", ["conf", "conf/pyproject.toml"])
def test_config_option_is_applied(tmp_path, monkeypatch, config):
    make_package(tmp_path, "regress_config")
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf" / "pyproject.toml").write_text(
        '[tool.pydoc_fork]\nPROJECT_NAME = "Cats & Dogs"\n', encoding="utf-8"
    )

    run_cli(monkeypatch, "regress_config", "--output", "out", "--config", config)

    assert "Cats &amp; Dogs" in (tmp_path / "out" / "index.html").read_text(encoding="utf-8")
    assert settings.DOCUMENT_INTERNALS is False


def test_output_defaults_to_docs(tmp_path, monkeypatch):
    make_package(tmp_path, "regress_default")
    run_cli(monkeypatch, "regress_default")
    assert (tmp_path / "docs" / "regress_default.html").exists()


def test_quiet_silences_warnings(monkeypatch, caplog):
    run_cli(monkeypatch, "regress_missing", "--quiet", expected=1)
    assert not caplog.records


def test_one_missing_module_fails_the_run(tmp_path, monkeypatch, caplog):
    make_package(tmp_path, "regress_found")

    run_cli(monkeypatch, "regress_found", "regress_missing", expected=1)

    assert (tmp_path / "docs" / "regress_found.html").exists()
    assert "Could not document: regress_missing" in caplog.text
    run_cli(monkeypatch, "regress_found")


def test_current_folder_tolerates_broken_modules(tmp_path, monkeypatch):
    run_cli(monkeypatch, ".", expected=1)
    (tmp_path / "regress_broken.py").write_text("raise ValueError('broken')", encoding="utf-8")
    make_package(tmp_path, "regress_works")
    run_cli(monkeypatch, ".")


def test_unrelated_packages_are_not_imported(tmp_path):
    make_package(tmp_path, "regress_pkg")
    make_package(tmp_path / "regress_pkg", "sub")
    make_package(tmp_path, "regress_pkg_other", "raise ValueError('should not be imported')")

    assert list(commands.walk_modules([str(tmp_path)], "regress_pkg")) == ["regress_pkg", "regress_pkg.sub"]
    assert list(commands.walk_modules([str(tmp_path)], "regress_pkg.sub")) == ["regress_pkg.sub"]
    assert "regress_pkg_other" not in sys.modules


def test_broken_package_does_not_end_the_walk(tmp_path):
    make_package(tmp_path, "regress_a", "raise ValueError('broken')")
    make_package(tmp_path, "regress_b")
    assert list(commands.walk_modules([str(tmp_path)])) == ["regress_a", "regress_b"]


def test_source_on_another_drive(monkeypatch):
    def no_relative_path(*_):
        raise ValueError("path is on mount 'c:', start on mount 'd:'")

    monkeypatch.setattr(format_module.os.path, "relpath", no_relative_path)
    assert "json/__init__.py" in format_module.docmodule(json)


def test_signature_runtime_error(monkeypatch):
    def explode(_):
        raise RuntimeError("no signature")

    monkeypatch.setattr("pydoc_fork.reporter.format_routine.inspect.signature", explode)
    assert "(...)" in docroutine(run_cli, "run_cli")


def test_repr_shows_twenty_items():
    assert html_repr(list(range(20))).endswith("19]")
    assert html_repr(list(range(21))).endswith("...]")


def test_submodule_is_queued_under_its_full_name():
    module_package_link(("decoder", "json", False, 0))
    assert {name for _, name in settings.MENTIONED_MODULES} == {"json.decoder"}


class Base:
    def method(self):
        """Inherited text"""


class Child(Base):
    def method(self):
        return 1


def test_docstring_is_inherited():
    assert getdoc(Child.method) == "Inherited text"


@pytest.mark.skipif(sys.version_info < (3, 14), reason="annotations are evaluated at definition time")
def test_class_with_type_checking_only_annotation(tmp_path, monkeypatch):
    source = "class Lazy:\n    def __init__(self, value: OnlyForTypeChecking): ...\n"
    make_package(tmp_path, "regress_lazy", source)
    run_cli(monkeypatch, "regress_lazy")
    assert "Lazy" in (tmp_path / "docs" / "regress_lazy.html").read_text(encoding="utf-8")


def test_class_attribute_that_cannot_be_read():
    class Meta(type):
        def __getattribute__(cls, name):
            if name == "hidden":
                raise AttributeError(name)
            return super().__getattribute__(name)

    class Odd(metaclass=Meta):
        hidden = 42

    assert "42" in docclass(Odd)
