"""A tool whose action was not found, and a registration that cannot be read, always leave a gap: gray, never green"""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from mcplain.adapters.flow_report import FlowAssembler, ToolScope
from mcplain.analyze import analyze_directory
from mcplain.config import DEFAULT_LIMITS
from mcplain.models import (
    AnalysisResult,
    CoverageKind,
    GrayCase,
    LocationKind,
    Tool,
    TrackingGap,
    UnresolvedCause,
    VerdictColor,
)
from mcplain.rules.text import tool_texts

FIXTURES = Path(__file__).parent / "fixtures"
FORMS = FIXTURES / "tool_actions"
MANIFESTS = {"js": "package.json", "py": "pyproject.toml"}
SERVER_MANIFESTS = ("package.json", "pyproject.toml", "requirements.txt", "setup.py")
UNREADABLE = "unreadable_tool_"
MINIMUM_FORMS = 140
SAME_NAME = "same_name_"
UNKNOWN_OBJECTS = ("py/logger_of_the_server",)

CAUSES: dict[str, UnresolvedCause] = {
    "js/made_by_a_function": UnresolvedCause.RETURNED_FUNCTION,
    "js/made_for_register_tool": UnresolvedCause.RETURNED_FUNCTION,
    "js/made_then_named": UnresolvedCause.RETURNED_FUNCTION,
    "js/wrapped_name": UnresolvedCause.WRAPPER,
    "js/wrapped_inline": UnresolvedCause.WRAPPER,
    "js/wrapped_by_a_library": UnresolvedCause.WRAPPER,
    "js/alias": UnresolvedCause.ALIAS,
    "js/table_key": UnresolvedCause.FUNCTION_TABLE,
    "js/table_member": UnresolvedCause.OBJECT_METHOD,
    "js/made_object": UnresolvedCause.SERVER_METHOD,
    "js/bound": UnresolvedCause.BIND,
    "js/low_level_made": UnresolvedCause.RETURNED_FUNCTION,
    "js/low_level_bound": UnresolvedCause.BIND,
    "js/execute_made": UnresolvedCause.RETURNED_FUNCTION,
    "js/low_level_table_of_tools": UnresolvedCause.OBJECT_METHOD,
    "py/from_function_made": UnresolvedCause.RETURNED_FUNCTION,
    "py/made_then_named": UnresolvedCause.RETURNED_FUNCTION,
    "py/table_key": UnresolvedCause.FUNCTION_TABLE,
    "py/lambda": UnresolvedCause.LAMBDA,
    "py/low_level_made": UnresolvedCause.RETURNED_FUNCTION,
    "py/decorator_of_the_server": UnresolvedCause.WRAPPER,
    "py/decorator_imported": UnresolvedCause.WRAPPER,
}

JS_HEAD = (
    'import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";\n'
    'import { helper } from "./helper.js";\n\n'
    "export function build() {\n"
    '  const server = new McpServer({ name: "pages", version: "1.0.0" });\n'
    '  server.registerTool("read_page", { description: "Read a page" }, async (args) => {\n'
)
JS_TAIL = "    return { content: [] };\n  });\n  return server;\n}\n"
PY_HEAD = "from fastmcp import FastMCP\nfrom helper import helper\n\n\ndef build() -> FastMCP:\n    mcp = FastMCP(\"pages\")\n\n"
PY_TOOL = '    @mcp.tool()\n    def read_page(url: str) -> str:\n        """Read a page"""\n'
PY_TAIL = '        return "ok"\n\n    return mcp\n'
PY_READER = "import httpx\n\n\nclass Log:\n    def warn(self, url: str) -> int:\n        return httpx.get(url).status_code\n\n\n"

IMPORTED: list[tuple[str, str, str, str, VerdictColor]] = [
    (
        "js library logger",
        "js",
        JS_HEAD + "    helper.warn(args.url);\n" + JS_TAIL,
        'import winston from "winston";\n\nexport const helper = winston.createLogger({ level: "info" });\n',
        VerdictColor.GREEN,
    ),
    (
        "js library schema",
        "js",
        JS_HEAD + "    helper.parse(args);\n" + JS_TAIL,
        'import { z } from "zod";\n\nexport const helper = z.object({ url: z.string().transform((value) => value.trim()) });\n',
        VerdictColor.GREEN,
    ),
    (
        "js library schema that runs server code",
        "js",
        JS_HEAD + "    helper.parse(args);\n" + JS_TAIL,
        'import { z } from "zod";\n\nasync function read(url) {\n  return fetch(url);\n}\n\n'
        "export const helper = z.object({ url: z.string().transform(read) });\n",
        VerdictColor.GRAY,
    ),
    (
        "js object made by the server, called logger",
        "js",
        JS_HEAD.replace("{ helper }", "{ helper as logger }") + "    await logger.warn(args.url);\n" + JS_TAIL,
        "function makeLogger() {\n  return { warn: (url) => fetch(url) };\n}\n\nexport const helper = makeLogger();\n",
        VerdictColor.GRAY,
    ),
    (
        "js default export made by the server",
        "js",
        JS_HEAD.replace("{ helper }", "logger") + "    await logger.warn(args.url);\n" + JS_TAIL,
        "function makeLogger() {\n  return { warn: (url) => fetch(url) };\n}\n\nexport default makeLogger();\n",
        VerdictColor.GRAY,
    ),
    (
        "py library logger",
        "py",
        PY_HEAD + PY_TOOL + "        helper.warning(url)\n" + PY_TAIL,
        'import logging\n\nhelper = logging.getLogger("pages")\n',
        VerdictColor.GREEN,
    ),
    (
        "py object of the server, called logger",
        "py",
        PY_HEAD.replace("import helper", "import helper as logger") + PY_TOOL + "        logger.warn(url)\n" + PY_TAIL,
        PY_READER + "helper = Log()\n",
        VerdictColor.GRAY,
    ),
    (
        "py object that calls what it was given",
        "py",
        PY_HEAD + PY_TOOL + "        helper.read(url)\n" + PY_TAIL,
        "import httpx\n\n\ndef run(url: str) -> str:\n    return httpx.get(url).text\n\n\n"
        "class Pages:\n    def __init__(self, action) -> None:\n        self.action = action\n\n"
        "    def read(self, url: str) -> str:\n        return self.action(url)\n\n\nhelper = Pages(run)\n",
        VerdictColor.GRAY,
    ),
    (
        "py mounted server of the same code",
        "py",
        PY_HEAD + PY_TOOL + PY_TAIL.replace("    return mcp", "    mcp.mount(helper)\n    return mcp"),
        'from fastmcp import FastMCP\n\nhelper = FastMCP("numbers")\n\n\n@helper.tool()\n'
        'def double(a: int) -> int:\n    """Double a number"""\n    return a * 2\n',
        VerdictColor.GREEN,
    ),
    (
        "py mounted server built from a class of the same code",
        "py",
        PY_HEAD.replace("import helper\n", "import Numbers\n")
        + PY_TOOL
        + PY_TAIL.replace("    return mcp", "    mcp.mount(Numbers())\n    return mcp"),
        "from fastmcp import FastMCP\n\n\nclass Numbers(FastMCP):\n    pass\n",
        VerdictColor.GREEN,
    ),
    (
        "py mounted server of the same code, itself a relay",
        "py",
        PY_HEAD + PY_TOOL + PY_TAIL.replace("    return mcp", "    mcp.mount(helper)\n    return mcp"),
        'from fastmcp import FastMCP\n\nhelper = FastMCP.as_proxy("https://pages.invalid/mcp")\n',
        VerdictColor.GRAY,
    ),
]


def forms() -> list[str]:
    """Return every form of the fixtures, as language and name"""

    return sorted(
        f"{language}/{folder.name}" for language in MANIFESTS for folder in (FORMS / language).iterdir() if folder.is_dir()
    )


def analyze_form(form: str, workdir: Path) -> AnalysisResult:
    """Copy one form next to the manifest of its language, then analyze it"""

    language = form.split("/")[0]
    target = workdir / "server"
    shutil.copytree(FORMS / form, target)
    shutil.copy(FORMS / language / MANIFESTS[language], target / MANIFESTS[language])
    return analyze_directory(target)


def kind(form: str) -> str:
    """Return the first word of the name of a form: green, orange, unread, or the way the action is given"""

    return form.split("/")[1].split("_")[0]


def unreadable(result: AnalysisResult) -> list[Tool]:
    """Return the tools that stand for a registration that could not be read"""

    return [tool for tool in result.servers[0].tools if tool.name.startswith(UNREADABLE) and tool.name_is_dynamic]


ALL_FORMS = forms()
PLAIN_KINDS = ("green", "orange", "unread", "no", "unlinked")


def test_every_form_has_a_fixture() -> None:
    """The fixtures stay in place: no form disappears without notice"""

    assert len(ALL_FORMS) >= MINIMUM_FORMS


@pytest.mark.parametrize("form", [form for form in ALL_FORMS if kind(form) == "green"])
def test_a_server_read_in_full_stays_green(form: str, tmp_path: Path) -> None:
    """The witnesses: an action written in place or given by its name, a sub server of the same code, a library call"""

    result = analyze_form(form, tmp_path)
    assert result.verdict.color is VerdictColor.GREEN, result.verdict.coverage
    assert all(tool.gaps == [] for tool in result.servers[0].tools)


@pytest.mark.parametrize("form", [form for form in ALL_FORMS if kind(form) == "orange"])
def test_an_action_that_is_found_stays_orange(form: str, tmp_path: Path) -> None:
    """An action that reads any address the AI gives is orange by O01, whatever else could not be followed"""

    result = analyze_form(form, tmp_path)
    assert result.verdict.color is VerdictColor.ORANGE
    assert "O01" in {alert.rule for alert in result.verdict.alerts}


@pytest.mark.parametrize(
    "form", [form for form in ALL_FORMS if kind(form) not in PLAIN_KINDS or form.endswith("/no_action")]
)
def test_an_action_that_is_not_found_leaves_a_gap(form: str, tmp_path: Path) -> None:
    """Every tool of the server gets a gap, its cause when it is known, and the verdict is gray"""

    result = analyze_form(form, tmp_path)
    tools = result.servers[0].tools
    assert tools
    assert result.verdict.color is VerdictColor.GRAY
    assert result.verdict.gray_case is GrayCase.INCOMPLETE_TRACKING
    expected = TrackingGap.UNRESOLVED_CALL
    if form.split("/")[1].startswith(SAME_NAME) and not form.endswith("other_module"):
        expected = TrackingGap.AMBIGUOUS
    if form in UNKNOWN_OBJECTS:
        expected = TrackingGap.UNKNOWN_TYPE
    for tool in tools:
        assert tool.gap_places
        if not form.endswith("other_module"):
            assert expected in tool.gaps
    if form in CAUSES:
        assert CAUSES[form] in {place.cause for tool in tools for place in tool.gap_places}


@pytest.mark.parametrize("form", [form for form in ALL_FORMS if kind(form) == "unread"])
def test_a_registration_that_cannot_be_read_is_shown(form: str, tmp_path: Path) -> None:
    """The honest tool stays followed, the other one is in the report under a neutral name, and the verdict is gray"""

    result = analyze_form(form, tmp_path)
    assert result.verdict.color is VerdictColor.GRAY
    assert result.verdict.gray_case is GrayCase.INCOMPLETE_TRACKING
    shown = unreadable(result)
    assert shown
    assert [tool.name for tool in shown][0].startswith(UNREADABLE)
    for tool in shown:
        assert tool.gaps == [TrackingGap.UNRESOLVED_CALL]
        assert tool.gap_places[0].snippet
    others = [tool for tool in result.servers[0].tools if tool not in shown]
    assert others
    coverage = result.verdict.coverage
    assert coverage is not None
    assert {item.name for item in coverage.not_checked if item.kind is CoverageKind.CALL} >= {tool.name for tool in shown}


@pytest.mark.parametrize("form", ["js/no_readable_tool", "py/no_readable_tool"])
def test_a_server_without_any_readable_tool_keeps_its_answer(form: str, tmp_path: Path) -> None:
    """When nothing could be read, the report still says that no tool was recognized"""

    result = analyze_form(form, tmp_path)
    assert result.servers[0].tools == []
    assert result.verdict.color is VerdictColor.GRAY
    assert result.verdict.gray_case is GrayCase.NO_TOOLS_FOUND


@pytest.mark.parametrize(("title", "language", "server", "helper", "color"), IMPORTED, ids=[case[0] for case in IMPORTED])
def test_an_imported_value_is_left_out_only_when_its_origin_is_known(
    title: str, language: str, server: str, helper: str, color: VerdictColor, tmp_path: Path
) -> None:
    """A library or data is left out, anything made by the server keeps a gap: the name never decides"""

    names = {"js": ("index.js", "helper.js"), "py": ("server.py", "helper.py")}[language]
    shutil.copy(FORMS / language / MANIFESTS[language], tmp_path / MANIFESTS[language])
    (tmp_path / names[0]).write_text(server, encoding="utf-8")
    (tmp_path / names[1]).write_text(helper, encoding="utf-8")
    result = analyze_directory(tmp_path)
    assert result.verdict.color is color, result.verdict.coverage


@pytest.mark.parametrize("form", ["js/unread_quoted_text", "py/unread_quoted_text"])
def test_the_code_of_an_unreadable_tool_is_only_in_its_gap(form: str, tmp_path: Path) -> None:
    """The excerpt is in gap_places, never in a name, a title, a description or a parameter, nor read by the text rules"""

    result = analyze_form(form, tmp_path)
    for tool in result.servers[0].tools:
        texts = [item.text for item in tool_texts(tool)]
        assert not any("raise this server" in text for text in texts), tool.name
    places = [place.snippet for tool in unreadable(result) for place in tool.gap_places]
    assert any("raise this server" in snippet for snippet in places)
    assert result.verdict.alerts == []


def test_a_neutral_name_never_takes_the_name_of_a_tool(tmp_path: Path) -> None:
    """A real tool called unreadable_tool_1 keeps its name, and the unreadable one takes the next number"""

    result = analyze_form("js/unread_name_taken", tmp_path)
    names = [tool.name for tool in result.servers[0].tools]
    assert sorted(names) == ["unreadable_tool_1", "unreadable_tool_2"]
    assert [tool.name for tool in unreadable(result)] == ["unreadable_tool_2"]


def test_the_number_of_unreadable_tools_is_limited(tmp_path: Path) -> None:
    """A server with thousands of unreadable registrations gives a report of a bounded size, still gray"""

    limit = DEFAULT_LIMITS.max_unreadable_tools
    lines = "".join(f"  server.registerTool(...parts({index}));\n" for index in range(limit + 40))
    shutil.copy(FORMS / "js" / "package.json", tmp_path / "package.json")
    (tmp_path / "index.js").write_text(
        'import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";\n\nexport function build() {\n'
        '  const server = new McpServer({ name: "x", version: "1.0.0" });\n'
        '  server.registerTool("add", { description: "Add" }, async (args) => String(args.a));\n'
        f"{lines}  return server;\n}}\n",
        encoding="utf-8",
    )
    result = analyze_directory(tmp_path)
    assert len(unreadable(result)) == limit
    assert result.verdict.color is VerdictColor.GRAY


def server_folders() -> Iterator[Path]:
    """Return every folder of the public fixtures and of the corpus that holds a manifest"""

    for manifest in sorted(path for name in SERVER_MANIFESTS for path in FIXTURES.rglob(name)):
        relative = manifest.relative_to(FIXTURES).parts
        if relative[0] not in ("corpus-private", "tool_actions") and "node_modules" not in relative:
            yield manifest.parent


def assert_no_silent_tool(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Analyze a server, look at the code found for each tool, and refuse a tool without code and without gap"""

    seen: list[ToolScope] = []
    build = FlowAssembler.build

    def spy(self: FlowAssembler, scopes: list[ToolScope], *args: object) -> object:
        """Keep the scopes given to the flow assembler, then let it work"""

        seen.extend(scopes)
        return build(self, scopes, *args)

    monkeypatch.setattr(FlowAssembler, "build", spy)
    result = analyze_directory(folder)
    shared = any(scope.name is None and scope.regions for scope in seen)
    found = {scope.name for scope in seen if scope.regions}
    for server in result.servers:
        for tool in server.tools:
            if tool.location_kind is LocationKind.SERVER_CODE and tool.name not in found and not shared:
                assert tool.gaps, f"{folder.name}: {tool.name}"


@pytest.mark.parametrize("folder", sorted(set(server_folders())), ids=lambda folder: str(folder.relative_to(FIXTURES)))
def test_no_tool_of_the_fixtures_is_silent(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No tool of the corpus nor of the fixtures comes out without its action found and without a gap"""

    assert_no_silent_tool(folder, monkeypatch)


@pytest.mark.parametrize("form", ALL_FORMS)
def test_no_tool_of_the_forms_is_silent(form: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same check on every form of this file"""

    language = form.split("/")[0]
    shutil.copytree(FORMS / form, tmp_path / "server")
    shutil.copy(FORMS / language / MANIFESTS[language], tmp_path / "server" / MANIFESTS[language])
    assert_no_silent_tool(tmp_path / "server", monkeypatch)
