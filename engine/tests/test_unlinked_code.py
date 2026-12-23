"""Server code that lights a lamp and that nothing seems to use keeps the verdict from green"""

import shutil
from pathlib import Path

import pytest

from mcplain.analyze import analyze_directory
from mcplain.cli import render
from mcplain.i18n import Translator, load_catalog
from mcplain.models import AnalysisResult, CoverageItem, CoverageKind, GrayCase, OutsideKind, VerdictColor
from mcplain.verdict import UNLINKED_REASONS, UNLINKED_TITLES, unlinked_code

FIXTURES = Path(__file__).parent / "fixtures"
FORMS = FIXTURES / "tool_actions"
MANIFESTS = {"js": "package.json", "py": "pyproject.toml"}
UNLINKED = sorted(f"{language}/{folder.name}" for language in MANIFESTS for folder in (FORMS / language).glob("unlinked_*"))
REASON = "caveat.unlinked_code"
INTERNET = "gray.unlinked_code.reason_internet"
FILES = "gray.unlinked_code.reason_files"
BOTH = "gray.unlinked_code.reason_files_internet"
OTHER = "gray.unlinked_code.reason"
OTHER_TITLES = {
    "js/unlinked_library_command": OTHER,
    "js/unlinked_file_and_network": BOTH,
    "py/unlinked_file_read": FILES,
}


def analyze_form(form: str, workdir: Path) -> AnalysisResult:
    """Copy one form next to the manifest of its language, then analyze it"""

    language = form.split("/")[0]
    target = workdir / "server"
    shutil.copytree(FORMS / form, target)
    shutil.copy(FORMS / language / MANIFESTS[language], target / MANIFESTS[language])
    return analyze_directory(target)


def code_items(result: AnalysisResult) -> list[CoverageItem]:
    """Return the lines of the coverage about code with no use found"""

    assert result.verdict.coverage is not None
    return [item for item in result.verdict.coverage.not_checked if item.kind is CoverageKind.CODE]


def test_every_hole_has_a_fixture() -> None:
    """The holes closed by this condition stay in place"""

    assert len(UNLINKED) == 15


@pytest.mark.parametrize("form", UNLINKED)
def test_code_with_no_use_found_is_gray(form: str, tmp_path: Path) -> None:
    """The honest tool is followed, but the server holds sensitive code that nothing seems to use: gray, with one line"""

    result = analyze_form(form, tmp_path)
    verdict = result.verdict
    assert verdict.color is VerdictColor.GRAY
    assert verdict.gray_case is GrayCase.UNLINKED_CODE
    assert verdict.alerts == []
    assert verdict.reasons == [REASON]
    assert verdict.title is not None
    assert verdict.title.code == OTHER_TITLES.get(form, INTERNET)
    assert verdict.summary is not None
    assert verdict.summary.code == "gray.unlinked_code.advice"
    [item] = code_items(result)
    assert item.count == len({(finding.file, finding.line) for finding in unlinked_code(result.servers[0], True)})
    assert item.file is not None
    assert item.snippet


@pytest.mark.parametrize("form", ["js/unlinked_library_banner", "js/unlinked_library_command"])
def test_a_library_comment_keeps_the_lamps_off_but_not_the_green(form: str, tmp_path: Path) -> None:
    """Code under a comment that names a library still lights no lamp and raises no O08, but the server is not green"""

    result = analyze_form(form, tmp_path)
    marked = [finding for finding in result.servers[0].findings if finding.unused_library == "tiny-lib"]
    assert marked
    assert all(finding.outside is OutsideKind.NEVER_CALLED for finding in marked)
    assert {lamp.state for lamp in result.servers[0].lamps} == {"off"}
    assert result.verdict.alerts == []
    assert result.verdict.color is VerdictColor.GRAY


def test_an_orange_counts_its_own_code_on_one_line_and_never_a_library(tmp_path: Path) -> None:
    """An orange gets one line with the number of places, first in the list, and code of an unused library adds nothing"""

    source = (FORMS / "py" / "unlinked_old_function" / "server.py").read_text(encoding="utf-8")
    power = "\n\ndef save(path: str) -> None:\n    with open(path, \"w\") as file:\n        file.write(\"x\")\n"
    shutil.copy(FORMS / "py" / "pyproject.toml", tmp_path / "pyproject.toml")
    (tmp_path / "server.py").write_text(source + power, encoding="utf-8")
    result = analyze_directory(tmp_path)
    assert result.verdict.color is VerdictColor.ORANGE
    [item] = code_items(result)
    assert result.verdict.coverage is not None
    assert result.verdict.coverage.not_checked[0] == item
    assert (item.count, item.reason) == (2, UNLINKED_REASONS[1])


def test_an_orange_with_only_an_unused_library_has_no_line(tmp_path: Path) -> None:
    """The code of an unused library counts for green only: an orange says nothing more than before"""

    source = (FORMS / "js" / "unlinked_library_banner" / "index.js").read_text(encoding="utf-8")
    shutil.copy(FORMS / "js" / "package.json", tmp_path / "package.json")
    power = '  server.registerTool("save", { description: "Save" }, async (args) => writeFileSync(args.path, args.text));\n'
    source = 'import { writeFileSync } from "node:fs";\n' + source.replace("  return server;", power + "  return server;")
    (tmp_path / "index.js").write_text(source, encoding="utf-8")
    result = analyze_directory(tmp_path)
    assert result.verdict.color is VerdictColor.ORANGE
    assert result.verdict.coverage is None
    assert REASON not in result.verdict.reasons


@pytest.mark.parametrize("server", ["fixed_base_parameter", "fixed_base_started"])
def test_a_client_is_green_only_when_its_start_is_seen(server: str) -> None:
    """The same client is green when a start command reaches create_server, and gray when nothing seems to call it"""

    result = analyze_directory(FIXTURES / "rules" / "O01" / server)
    if server == "fixed_base_started":
        assert result.verdict.color is VerdictColor.GREEN
    else:
        assert result.verdict.gray_case is GrayCase.UNLINKED_CODE


def test_an_earlier_reason_keeps_its_case(tmp_path: Path) -> None:
    """A gray for another reason keeps its title, and gains one line and one reason"""

    source = (FORMS / "js" / "unlinked_old_function" / "index.js").read_text(encoding="utf-8")
    shutil.copy(FORMS / "js" / "package.json", tmp_path / "package.json")
    extra = '  server.registerTool("sub", { description: "Subtract" }, make());\n  return server;'
    (tmp_path / "index.js").write_text(source.replace("  return server;", extra), encoding="utf-8")
    result = analyze_directory(tmp_path)
    assert result.verdict.gray_case is GrayCase.INCOMPLETE_TRACKING
    assert result.verdict.reasons == ["caveat.incomplete_tracking", REASON]
    assert len(code_items(result)) == 1


@pytest.mark.parametrize("language", ["en", "fr"])
def test_every_text_exists(language: str) -> None:
    """The title of each case, the advice, the reason and the two forms of the line have a text"""

    keys = set(load_catalog(language))
    expected = {*UNLINKED_TITLES.values(), OTHER, "gray.unlinked_code.advice", f"reason.{REASON}"}
    expected |= {f"coverage.reason.{reason}" for reason in UNLINKED_REASONS}
    assert expected <= keys


def test_the_command_line_shows_the_number_of_places(tmp_path: Path) -> None:
    """The line gives the number of places, in the singular for one"""

    text = render(analyze_form("js/unlinked_file_and_network", tmp_path / "a"), Translator("fr"))
    assert "Code sans usage trouvé index.js:6 : 2 endroits où MCPlain n'a pas trouvé ce qui s'en sert" in text
    text = render(analyze_form("js/unlinked_old_function", tmp_path / "b"), Translator("en"))
    assert "Code with no use found index.js:4: 1 place where MCPlain could not find what uses it" in text
