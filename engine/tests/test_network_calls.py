"""Tests for network client tracking and the kind of URL given to network calls"""

from pathlib import Path

import pytest

from mcplain.adapters.javascript import JavaScriptAdapter
from mcplain.adapters.python import PythonAdapter
from mcplain.analyze import analyze_directory
from mcplain.capabilities import Capability
from mcplain.cli import render
from mcplain.i18n import Translator
from mcplain.models import Finding, GrayCase, UrlKind


def python_network(tmp_path: Path, source: str) -> list[Finding]:
    """Analyze one Python file and return its network findings"""

    (tmp_path / "server.py").write_text(source, encoding="utf-8")
    analysis = PythonAdapter().analyze(tmp_path)
    return [finding for finding in analysis.findings if finding.capability is Capability.NETWORK]


def javascript_network(tmp_path: Path, source: str) -> list[Finding]:
    """Analyze one JavaScript file and return its network findings"""

    (tmp_path / "index.js").write_text(source, encoding="utf-8")
    analysis = JavaScriptAdapter().analyze(tmp_path)
    return [finding for finding in analysis.findings if finding.capability is Capability.NETWORK]


@pytest.mark.parametrize(
    ("call", "kind"),
    [
        ('httpx.get("https://api.example.com/x")', UrlKind.LITERAL),
        ("httpx.get(url)", UrlKind.DYNAMIC),
        ('httpx.get(BASE + "/x")', UrlKind.LITERAL),
        ('httpx.get(f"{BASE}/x")', UrlKind.DYNAMIC),
        ('httpx.request("GET", "https://api.example.com/x")', UrlKind.LITERAL),
        ("httpx.request('GET', url=url)", UrlKind.DYNAMIC),
        ("socket.create_connection((host, 80))", UrlKind.UNKNOWN),
    ],
)
def test_python_url_kind(tmp_path: Path, call: str, kind: UrlKind) -> None:
    """Literals, constant concatenations and dynamic values are told apart"""

    source = f'import socket\n\nimport httpx\n\nBASE = "https://api.example.com"\n\n\ndef work(url, host):\n    {call}\n'
    [finding] = python_network(tmp_path, source)
    assert finding.url_kind is kind


def test_python_clients_from_assignments_and_with(tmp_path: Path) -> None:
    """Client variables created by assignment, with, async with and self.x are followed"""

    findings = python_network(
        tmp_path,
        '''import httpx
import requests
from aiohttp import ClientSession


def one(url):
    session = requests.Session()
    session.post("https://api.example.com/upload")


async def two(url):
    async with ClientSession() as session:
        await session.get(url)


def three():
    with httpx.Client(base_url="https://api.example.com") as client:
        client.get("/status")


class Api:
    def __init__(self):
        self.client = httpx.AsyncClient()

    async def fetch(self, url):
        return await self.client.get(url)


def unrelated(session):
    session.get("not a client")
''',
    )
    calls = [(finding.detail, finding.url_kind) for finding in findings]
    assert ("requests.Session.post", UrlKind.LITERAL) in calls
    assert ("aiohttp.ClientSession.get", UrlKind.DYNAMIC) in calls
    assert ("httpx.Client", UrlKind.LITERAL) in calls
    assert ("httpx.Client.get", UrlKind.LITERAL) in calls
    assert ("httpx.AsyncClient.get", UrlKind.DYNAMIC) in calls
    assert all(finding.function != "unrelated" for finding in findings)


@pytest.mark.parametrize(
    ("call", "kind"),
    [
        ('fetch("https://api.example.com/x")', UrlKind.LITERAL),
        ("fetch(url)", UrlKind.DYNAMIC),
        ('fetch(BASE + "/x")', UrlKind.LITERAL),
        ("fetch(`${BASE}/x`)", UrlKind.DYNAMIC),
        ("fetch(`https://api.example.com/x`)", UrlKind.LITERAL),
        ('axios({ url: "https://api.example.com/x" })', UrlKind.LITERAL),
        ("https.request({ hostname: host })", UrlKind.DYNAMIC),
        ("new WebSocket(url)", UrlKind.DYNAMIC),
        ("net.connect(80, host)", UrlKind.UNKNOWN),
    ],
)
def test_javascript_url_kind(tmp_path: Path, call: str, kind: UrlKind) -> None:
    """fetch, axios, https and WebSocket URLs are classified"""

    source = (
        'import axios from "axios";\nimport https from "https";\nimport net from "net";\n\n'
        f'const BASE = "https://api.example.com";\n\nexport function work(url, host) {{\n  {call};\n}}\n'
    )
    [finding] = javascript_network(tmp_path, source)
    assert finding.url_kind is kind


def test_javascript_clients(tmp_path: Path) -> None:
    """axios.create() results and this.client fields are followed"""

    findings = javascript_network(
        tmp_path,
        """import axios from "axios";

const api = axios.create({ baseURL: "https://api.example.com" });

export async function load(id) {
  return api.get(`/items/${id}`);
}

class Service {
  constructor() {
    this.http = axios.create();
  }

  send(url) {
    return this.http.post(url);
  }
}
""",
    )
    calls = [(finding.detail, finding.url_kind) for finding in findings]
    assert ("axios.create", UrlKind.LITERAL) in calls
    assert ("axios.create.get", UrlKind.DYNAMIC) in calls
    assert ("axios.create", UrlKind.UNKNOWN) in calls
    assert ("axios.create.post", UrlKind.DYNAMIC) in calls


def test_lowlevel_single_tool_network_through_client(fixtures: Path) -> None:
    """The only tool reaches client.get(url) inside async with AsyncClient() as client, via fetch_url"""

    analysis = PythonAdapter().analyze(fixtures / "python_lowlevel_single")
    [fetch] = analysis.tools
    get = [finding for finding in fetch.findings if finding.detail == "httpx.AsyncClient.get"]
    assert len(get) == 1
    assert get[0].url_kind is UrlKind.DYNAMIC
    assert [step.function for step in get[0].call_chain] == ["fetch_url"]
    text = render(analyze_directory(fixtures / "python_lowlevel_single"), Translator("en"))
    assert "        - network (network access):\n            via fetch_url (server.py:8), URL dynamic\n" in text


def test_python_client_from_a_factory_of_the_same_file(tmp_path: Path) -> None:
    """A module function that returns a client makes its result a client, with or without async with"""

    findings = python_network(
        tmp_path,
        """import httpx


def make_client(timeout):
    return httpx.AsyncClient(timeout=timeout)


async def read(url):
    async with make_client(5) as client:
        await client.get(url)


def check():
    client = make_client(5)
    client.get("https://status.example.com/health")
""",
    )
    calls = {finding.function: finding for finding in findings if finding.function in {"read", "check"}}
    assert calls["read"].url_kind is UrlKind.DYNAMIC
    assert calls["check"].url_kind is UrlKind.LITERAL
    assert calls["check"].url_host == "status.example.com"


@pytest.mark.parametrize(
    "factory",
    [
        "def make_client(flag):\n    if flag:\n        return httpx.AsyncClient()\n    return None\n",
        "class Pool:\n    def make_client(self):\n        return httpx.AsyncClient()\n",
        "def outer():\n    def make_client():\n        return httpx.AsyncClient()\n    return 1\n",
    ],
    ids=["not_always_a_client", "method", "nested"],
)
def test_python_client_factory_stays_prudent(tmp_path: Path, factory: str) -> None:
    """A function that does not always return a client, a method or a nested function is not followed"""

    source = f"import httpx\n\n\n{factory}\n\nasync def read(url):\n    client = make_client()\n    await client.get(url)\n"
    findings = python_network(tmp_path, source)
    assert all(finding.function != "read" for finding in findings)


def test_python_client_from_an_annotated_parameter(tmp_path: Path) -> None:
    """A parameter annotated with a known client class is a client in its own function only"""

    findings = python_network(
        tmp_path,
        """import httpx
import requests
from httpx import AsyncClient


async def one(client: httpx.AsyncClient, url: str):
    await client.get(url)


def two(session: requests.Session = None):
    session.get("https://api.example.com/items")


async def three(client: AsyncClient, url):
    await client.post(url)


def four(client: Unknown, url):
    client.get(url)


def five(url):
    client.get(url)
""",
    )
    calls = {finding.function: (finding.detail, finding.url_kind) for finding in findings}
    assert calls["one"] == ("httpx.AsyncClient.get", UrlKind.DYNAMIC)
    assert calls["two"] == ("requests.Session.get", UrlKind.LITERAL)
    assert calls["three"] == ("httpx.AsyncClient.post", UrlKind.DYNAMIC)
    assert "four" not in calls
    assert "five" not in calls


@pytest.mark.parametrize(
    ("call", "kind", "host", "sends"),
    [
        ('client.build_request("GET", url)', UrlKind.DYNAMIC, None, False),
        ('client.build_request("GET", "https://api.example.com/items")', UrlKind.LITERAL, "api.example.com", False),
        ('client.build_request("POST", url, json=data)', UrlKind.DYNAMIC, None, True),
        ("client.build_request(method, url=url)", UrlKind.DYNAMIC, None, True),
    ],
)
def test_python_build_request_is_the_request_that_send_sends(
    tmp_path: Path, call: str, kind: UrlKind, host: str | None, sends: bool
) -> None:
    """build_request carries the verb then the URL, like request; sending it adds no second request"""

    source = (
        "import httpx\n\n\nasync def get(client: httpx.AsyncClient, method, url, data):\n"
        f"    request = {call}\n    return await client.send(request)\n"
    )
    [finding] = python_network(tmp_path, source)
    assert finding.detail == "httpx.AsyncClient.build_request"
    assert finding.url_kind is kind
    assert finding.url_host == host
    assert finding.sends is sends


@pytest.mark.parametrize(
    ("client", "url", "fixed"),
    [
        ('httpx.AsyncClient(base_url="https://api.example.com/v1/")', 'f"issues/{issue_id}/"', True),
        ("httpx.AsyncClient(base_url=API_BASE)", '"issues/" + issue_id', True),
        ('httpx.AsyncClient(base_url=os.environ["API_BASE"])', '"/api/issues/" + issue_id', True),
        ('httpx.AsyncClient(base_url=os.getenv("API_BASE") or API_BASE)', 'f"issues/{issue_id}"', True),
        ("httpx.AsyncClient(base_url=API_BASE)", "issue_id", False),
        ("httpx.AsyncClient(base_url=API_BASE)", '"//" + issue_id', False),
        ("httpx.AsyncClient(base_url=API_BASE)", '"" + issue_id', False),
        ("httpx.AsyncClient(base_url=API_BASE)", 'f"{issue_id}/issues"', False),
        ("httpx.AsyncClient(base_url=API_BASE)", 'issue_id + "/issues"', False),
        ("httpx.AsyncClient(base_url=API_BASE)", '"/" + issue_id', False),
        ("httpx.AsyncClient(base_url=API_BASE)", '"https:" + issue_id', False),
        ("httpx.AsyncClient(base_url=base)", '"issues/" + issue_id', False),
        ('httpx.AsyncClient(base_url="/v1/")', '"issues/" + issue_id', False),
        ("httpx.AsyncClient()", '"issues/" + issue_id', False),
        ("httpx.AsyncClient()", "issue_id", False),
    ],
)
def test_python_base_address_keeps_the_site_of_a_relative_request(
    tmp_path: Path, client: str, url: str, fixed: bool
) -> None:
    """A fixed base address keeps the site only when the URL starts with a relative path written in the code"""

    source = (
        'import os\n\nimport httpx\n\nAPI_BASE = "https://api.example.com/v1/"\n\n\n'
        f"async def read(base, issue_id):\n    async with {client} as client:\n        await client.get({url})\n"
    )
    findings = python_network(tmp_path, source)
    [request] = [finding for finding in findings if finding.detail == "httpx.AsyncClient.get"]
    assert request.url_kind is UrlKind.DYNAMIC
    assert request.fixed_site is fixed


def test_python_base_address_of_a_client_given_as_parameter(tmp_path: Path) -> None:
    """A client parameter keeps the site only when every call of the file passes a client with a fixed base address"""

    findings = python_network(
        tmp_path,
        """import httpx

API_BASE = "https://api.example.com/v1/"


async def fixed(client: httpx.AsyncClient, issue_id: str):
    await client.get(f"issues/{issue_id}/")


async def mixed(client: httpx.AsyncClient, issue_id: str):
    await client.get(f"issues/{issue_id}/")


async def never_called(client: httpx.AsyncClient, issue_id: str):
    await client.get(f"issues/{issue_id}/")


async def keyword(issue_id: str, *, client: httpx.AsyncClient):
    await client.get(f"issues/{issue_id}/")


async def run(issue_id, base):
    shared = httpx.AsyncClient(base_url=API_BASE)
    other = httpx.AsyncClient(base_url=base)
    await fixed(shared, issue_id)
    await fixed(httpx.AsyncClient(base_url=API_BASE), issue_id)
    await mixed(shared, issue_id)
    await mixed(other, issue_id)
    await keyword(issue_id, client=shared)
""",
    )
    sites = {finding.function: finding.fixed_site for finding in findings if finding.detail == "httpx.AsyncClient.get"}
    assert sites == {"fixed": True, "mixed": False, "never_called": False, "keyword": True}


def test_open_network_keeps_the_five_open_cases_and_drops_the_fixed_site(tmp_path: Path) -> None:
    """O01 stays on a path from the AI, a // prefix, an empty prefix, a base from the AI and a client without base"""

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "five"\nversion = "0.1.0"\ndependencies = ["mcp>=2.3", "httpx"]\n', encoding="utf-8"
    )
    (tmp_path / "server.py").write_text(
        """import httpx
from mcp.server import MCPServer

API_BASE = "https://api.example.com/v1/"


def create_server() -> MCPServer:
    server = MCPServer("five")

    @server.tool(name="whole_path", description="d")
    async def whole_path(path: str) -> str:
        async with httpx.AsyncClient(base_url=API_BASE) as client:
            return (await client.get(path)).text

    @server.tool(name="double_slash", description="d")
    async def double_slash(path: str) -> str:
        async with httpx.AsyncClient(base_url=API_BASE) as client:
            return (await client.get("//" + path)).text

    @server.tool(name="empty_prefix", description="d")
    async def empty_prefix(path: str) -> str:
        async with httpx.AsyncClient(base_url=API_BASE) as client:
            return (await client.get("" + path)).text

    @server.tool(name="base_from_ai", description="d")
    async def base_from_ai(base: str, issue_id: str) -> str:
        async with httpx.AsyncClient(base_url=base) as client:
            return (await client.get("issues/" + issue_id)).text

    @server.tool(name="no_base", description="d")
    async def no_base(url: str) -> str:
        async with httpx.AsyncClient() as client:
            return (await client.get(url)).text

    @server.tool(name="fixed_site", description="d")
    async def fixed_site(issue_id: str) -> str:
        async with httpx.AsyncClient(base_url=API_BASE) as client:
            return (await client.get(f"issues/{issue_id}/")).text

    return server
""",
        encoding="utf-8",
    )
    result = analyze_directory(tmp_path)
    open_tools = {alert.tool for alert in result.verdict.alerts if alert.rule == "O01"}
    assert open_tools == {"whole_path", "double_slash", "empty_prefix", "base_from_ai", "no_base"}


def test_open_network_stays_off_when_the_base_address_fixes_the_site(fixtures: Path) -> None:
    """A client with a fixed base address: no O01, but gray since 0.9.1, as MCPlain does not see what calls create_server"""

    result = analyze_directory(fixtures / "rules" / "O01" / "fixed_base_parameter")
    assert result.verdict.gray_case is GrayCase.UNLINKED_CODE
    assert [alert.rule for alert in result.verdict.alerts if alert.rule == "O01"] == []
    [tool] = result.servers[0].tools
    [request] = [finding for finding in tool.findings if finding.detail == "httpx.AsyncClient.get"]
    assert request.fixed_site is True
    assert result.servers[0].network_not_followed == []


def test_client_factory_server_is_orange_on_the_open_tool_only(fixtures: Path) -> None:
    """A tool that sends a request to the AI's address through a client factory raises O01; a fixed address does not"""

    result = analyze_directory(fixtures / "python_client_factory")
    open_network = [alert for alert in result.verdict.alerts if alert.rule == "O01"]
    assert [alert.tool for alert in open_network] == ["read_page"]
    assert result.verdict.color.value == "orange"
    status = next(tool for tool in result.servers[0].tools if tool.name == "service_status")
    hosts = {finding.url_host for finding in status.findings if finding.capability is Capability.NETWORK}
    assert "status.example.com" in hosts
