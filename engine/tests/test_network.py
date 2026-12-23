"""Tests against real registries, disabled by default: run with pytest -m network"""

import pytest

from mcplain.analyze import analyze_input
from mcplain.capabilities import Capability
from mcplain.fetch.source import resolve_source
from mcplain.inputs import parse_input
from mcplain.models import AnalysisStatus, ReputationStatus, SourceKind, SourceOrigin, UnresolvedCause, UrlKind, VerdictColor

pytestmark = pytest.mark.network


def test_github_subfolder_resolves_to_published_package() -> None:
    """The fetch server folder on GitHub is analyzed through its PyPI package"""

    result = analyze_input("https://github.com/modelcontextprotocol/servers/tree/main/src/fetch")
    assert result.status is AnalysisStatus.OK
    assert result.source is not None
    assert result.source.kind is SourceKind.PYPI
    assert result.source.origin is SourceOrigin.PUBLISHED_PACKAGE
    assert [tool.name for tool in result.servers[0].tools] == ["fetch"]


def test_github_manifests_are_read_through_the_contents_api() -> None:
    """The repository root has a private package.json: the GitHub code is kept, pinned to one commit"""

    resolved = resolve_source(parse_input("https://github.com/modelcontextprotocol/servers"))
    assert resolved.source.kind is SourceKind.GITHUB
    assert resolved.source.reason == "source.package_private"
    assert resolved.source_key == f"github:modelcontextprotocol/servers@{resolved.source.revision}"
    assert resolved.download_url.startswith("https://codeload.github.com/modelcontextprotocol/servers/tar.gz/")


def test_npm_filesystem_server() -> None:
    """The filesystem server from npm declares its tools with registerTool"""

    result = analyze_input("npx -y @modelcontextprotocol/server-filesystem")
    assert result.status is AnalysisStatus.OK
    names = {tool.name for tool in result.servers[0].tools}
    assert {"read_text_file", "write_file", "list_directory"} <= names


def test_pypi_fetch_server() -> None:
    """The fetch server from PyPI is downloaded as a verified wheel"""

    result = analyze_input("uvx mcp-server-fetch")
    assert result.status is AnalysisStatus.OK
    assert result.source is not None
    assert result.source.artifact == "wheel"
    assert result.source.integrity is not None


def test_real_fetch_tool_reaches_the_network_through_stream_get() -> None:
    """The fetch tool shows network via stream_get, called by its own functions, with a dynamic URL"""

    result = analyze_input("uvx mcp-server-fetch")
    [fetch] = result.servers[0].tools
    network = [finding for finding in fetch.findings if finding.capability is Capability.NETWORK]
    assert any(
        finding.call_chain[-1].function == "stream_get" and finding.url_kind is UrlKind.DYNAMIC
        for finding in network
    )


def test_real_filesystem_tools_all_show_capabilities() -> None:
    """write_file writes through writeFileContent, and the two deletions made by deleteHandler are never silent"""

    result = analyze_input("npx -y @modelcontextprotocol/server-filesystem@latest")
    assert result.verdict.color is VerdictColor.ORANGE
    tools = {tool.name: tool for tool in result.servers[0].tools}
    write = [finding for finding in tools["write_file"].findings if finding.capability is Capability.FS_WRITE]
    assert write
    assert [step.function for step in write[0].call_chain][0] == "writeFileContent"
    assert write[0].file.startswith("dist/")
    empty = sorted(name for name, tool in tools.items() if not tool.findings and not tool.name_is_dynamic)
    assert empty == ["delete_directory", "delete_file", "list_allowed_directories"]
    assert all(tool.gaps for tool in tools.values() if tool.name_is_dynamic)
    for name in ("delete_directory", "delete_file"):
        assert UnresolvedCause.RETURNED_FUNCTION in {place.cause for place in tools[name].gap_places}


def test_reputation_is_checked_on_osv() -> None:
    """The fetch server and its direct dependencies are checked on OSV.dev, with no malicious report"""

    result = analyze_input("uvx mcp-server-fetch")
    assert result.reputation is not None
    assert result.reputation.status is ReputationStatus.CHECKED
    assert result.reputation.queried >= 5
    assert result.reputation.packages == []


def test_fetch_is_orange_by_open_network() -> None:
    """The fetch tool reaches any address the AI gives: orange by O01, and no red rule"""

    verdict = analyze_input("uvx mcp-server-fetch").verdict
    rules = {alert.rule for alert in verdict.alerts}
    assert verdict.color is VerdictColor.ORANGE
    assert "O01" in rules
    assert not any(rule.startswith("R") for rule in rules)
    open_network = [alert for alert in verdict.alerts if alert.rule == "O01"]
    assert open_network[0].function == "stream_get"


def test_filesystem_is_orange_by_powerful_capability() -> None:
    """The filesystem server writes files: orange by O08, no red rule and no annotation mismatch"""

    verdict = analyze_input("npx -y @modelcontextprotocol/server-filesystem").verdict
    rules = {alert.rule for alert in verdict.alerts}
    assert verdict.color is VerdictColor.ORANGE
    assert "O08" in rules
    assert "O04" not in rules
    assert not any(rule.startswith("R") for rule in rules)
