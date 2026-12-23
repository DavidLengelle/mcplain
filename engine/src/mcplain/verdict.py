"""Verdict: the rule registry decides the color from the alerts of every registered rule, then the lamps"""

from mcplain.capabilities import LOCAL_CAPABILITIES, Capability, belongs_to, is_request
from mcplain.config import DEFAULT_LIMITS
from mcplain.detect import language_name
from mcplain.lamps import LAMPS, LampId, lamp_states, level_for
from mcplain.models import (
    Alert,
    AnalysisResult,
    AnalysisStatus,
    Coverage,
    CoverageItem,
    CoverageKind,
    Finding,
    GrayCase,
    InvisibleCategory,
    InvisibleUnicode,
    Lamp,
    LocationKind,
    Message,
    OutsideKind,
    ServerAnalysis,
    Tool,
    UrlKind,
    Verdict,
    VerdictColor,
)
from mcplain.rules.base import RuleContext, RuleRegistry
from mcplain.rules.orange import ORANGE_RULES, cleared_dependencies
from mcplain.rules.red import RED_RULES
from mcplain.rules.text import BIDI_CONTROLS, hidden_characters, tool_texts

RULES_VERSION = "4"
SEVERITY: dict[VerdictColor, int] = {
    VerdictColor.GREEN: 0,
    VerdictColor.GRAY: 0,
    VerdictColor.ORANGE: 1,
    VerdictColor.RED: 2,
}

CODE_HIDING_CATEGORIES: frozenset[InvisibleCategory] = frozenset(
    {InvisibleCategory.BIDI_CONTROL, InvisibleCategory.TAG, InvisibleCategory.VARIATION_SELECTOR}
)
STATUS_CASES: dict[AnalysisStatus, GrayCase] = {
    AnalysisStatus.MULTIPLE_SERVERS: GrayCase.MULTIPLE_SERVERS,
    AnalysisStatus.UNSUPPORTED_LANGUAGE: GrayCase.UNSUPPORTED_LANGUAGE,
    AnalysisStatus.COMPILED: GrayCase.COMPILED,
    AnalysisStatus.NOT_A_SERVER: GrayCase.NOT_A_SERVER,
    AnalysisStatus.NO_TOOLS_FOUND: GrayCase.NO_TOOLS_FOUND,
    AnalysisStatus.ERROR: GrayCase.ERROR,
}
PARTIAL_COLORS: frozenset[VerdictColor] = frozenset({VerdictColor.ORANGE, VerdictColor.RED})
TIMEOUT_ERRORS: frozenset[str] = frozenset({"job.atelier_timeout", "fetch.timeout"})
READING_CASES: frozenset[GrayCase] = frozenset(
    {
        GrayCase.PARTIALLY_COMPILED,
        GrayCase.PARSE_ERRORS,
        GrayCase.SKIPPED_FILES,
        GrayCase.NO_TOOLS_FOUND,
        GrayCase.INCOMPLETE_TRACKING,
        GrayCase.DYNAMIC_DESCRIPTIONS,
        GrayCase.NETWORK_UNRESOLVED,
        GrayCase.UNLINKED_CODE,
    }
)
DYNAMIC_DESCRIPTION_REASON = "dynamic_description"
PARSE_ERROR_REASON = "parse_error"
COMPILED_REASON = "compiled"
LINK_LIST_NOTE = "note.mostly_documentation"
NOT_FOLLOWED_NOTE = "lamp.internet.note_not_followed"
ADDRESS_KINDS: frozenset[UrlKind] = frozenset({UrlKind.LITERAL, UrlKind.DYNAMIC})
CAVEAT_PREFIX = "caveat."
UNLINKED_CAVEAT = "caveat.unlinked_code"
UNLINKED_REASONS: tuple[str, str] = ("unlinked_code_one", "unlinked_code")
UNLINKED_TITLES: dict[frozenset[LampId], str] = {
    frozenset({LampId.INTERNET}): "gray.unlinked_code.reason_internet",
    frozenset({LampId.FILES_READ}): "gray.unlinked_code.reason_files",
    frozenset({LampId.FILES_READ, LampId.INTERNET}): "gray.unlinked_code.reason_files_internet",
}

DEFAULT_REGISTRY = RuleRegistry()
for rule_class in RED_RULES + ORANGE_RULES:
    DEFAULT_REGISTRY.register(rule_class())


def counted_findings(server: ServerAnalysis) -> list[Finding]:
    """Return the findings that count for the verdict: server code only"""

    findings = list(server.findings)
    for tool in server.tools:
        findings.extend(tool.findings)
    return [finding for finding in findings if finding.location_kind is LocationKind.SERVER_CODE]


def network_not_followed(server: ServerAnalysis) -> list[str]:
    """Return the network libraries the server code imports and uses, but of which no request was recognized"""

    requests = [
        finding
        for finding in counted_findings(server)
        if (finding.capability is Capability.NETWORK and is_request(finding.detail, finding.url_kind in ADDRESS_KINDS))
        or finding.capability in LOCAL_CAPABILITIES
    ]
    libraries = {item.library for item in server.network_imports if item.location_kind is LocationKind.SERVER_CODE}
    return sorted(
        library
        for library in libraries
        if not any(finding.detail is not None and belongs_to(finding.detail, library) for finding in requests)
    )


def lit_lamps(findings: list[Finding]) -> frozenset[LampId]:
    """Return the lamps that the capabilities of some findings can light"""

    capabilities = {finding.capability for finding in findings}
    return frozenset(spec.lamp for spec in LAMPS if spec.capabilities & capabilities)


def unlinked_code(server: ServerAnalysis, libraries: bool) -> list[Finding]:
    """Return the server code that can light a lamp and that no tool, startup or install was seen to use"""

    return [
        finding
        for finding in counted_findings(server)
        if finding.outside is OutsideKind.NEVER_CALLED
        and not finding.shared_by_tools
        and (libraries or finding.unused_library is None)
        and lit_lamps([finding])
    ]


def incomplete_reading(result: AnalysisResult, libraries: bool) -> list[str]:
    """Return why the code could not be fully read and followed; any of them keeps the verdict from green"""

    codes = []
    servers = result.servers
    if "note.partially_compiled" in result.notes or any(server.compiled_files for server in servers):
        codes.append("caveat.partially_compiled")
    if any(error.location_kind is LocationKind.SERVER_CODE for server in servers for error in server.parse_errors):
        codes.append("caveat.parse_errors")
    if any(item.location_kind is LocationKind.SERVER_CODE for server in servers for item in server.skipped_files):
        codes.append("caveat.skipped_files")
    tools = [tool for server in servers for tool in server.tools if tool.location_kind is LocationKind.SERVER_CODE]
    if any(not server.tools for server in servers):
        codes.append("caveat.no_tools_found")
    if any(tool.gaps for tool in tools):
        codes.append("caveat.incomplete_tracking")
    if any(tool.description_is_dynamic for tool in tools):
        codes.append("caveat.dynamic_descriptions")
    if any(network_not_followed(server) for server in servers):
        codes.append("caveat.network_unresolved")
    if any(unlinked_code(server, libraries) for server in servers):
        codes.append(UNLINKED_CAVEAT)
    return codes


def unlinked_items(result: AnalysisResult, libraries: bool) -> list[CoverageItem]:
    """Return one line per server for its code with no use found: the number of places, and the first one"""

    items = []
    for server in result.servers:
        findings = unlinked_code(server, libraries)
        if not findings:
            continue
        first = min(findings, key=lambda finding: (finding.file, finding.line))
        count = len({(finding.file, finding.line) for finding in findings})
        items.append(
            CoverageItem(
                kind=CoverageKind.CODE,
                reason=UNLINKED_REASONS[min(count, 2) - 1],
                file=first.file,
                line=first.line,
                snippet=first.snippet,
                count=count,
            )
        )
    return items


def not_checked(result: AnalysisResult, libraries: bool) -> list[CoverageItem]:
    """List what could not be checked in the server code: code with no use found, calls, descriptions, files, libraries"""

    items = unlinked_items(result, libraries)
    for server in result.servers:
        if not server.tools:
            items.append(CoverageItem(kind=CoverageKind.TOOLS, reason=GrayCase.NO_TOOLS_FOUND.value))
        for tool in server.tools:
            if tool.location_kind is not LocationKind.SERVER_CODE:
                continue
            for place in tool.gap_places:
                items.append(
                    CoverageItem(
                        kind=CoverageKind.CALL,
                        reason=place.gap.value,
                        name=tool.name,
                        file=place.file,
                        line=place.line,
                        snippet=place.snippet,
                        cause=place.cause,
                    )
                )
            if tool.gaps and not tool.gap_places:
                items.extend(
                    CoverageItem(kind=CoverageKind.CALL, reason=gap.value, name=tool.name, file=tool.file, line=tool.line)
                    for gap in tool.gaps
                )
            if tool.description_is_dynamic:
                items.append(
                    CoverageItem(
                        kind=CoverageKind.DESCRIPTION,
                        reason=DYNAMIC_DESCRIPTION_REASON,
                        name=tool.name,
                        file=tool.file,
                        line=tool.line,
                    )
                )
        for library in network_not_followed(server):
            imported = next(item for item in server.network_imports if item.library == library)
            items.append(
                CoverageItem(
                    kind=CoverageKind.NETWORK,
                    reason=GrayCase.NETWORK_UNRESOLVED.value,
                    name=library,
                    file=imported.file,
                    line=imported.line,
                )
            )
        for skipped in server.skipped_files:
            if skipped.location_kind is LocationKind.SERVER_CODE:
                items.append(CoverageItem(kind=CoverageKind.FILE, reason=skipped.reason, file=skipped.file))
        for error in server.parse_errors:
            if error.location_kind is LocationKind.SERVER_CODE:
                items.append(CoverageItem(kind=CoverageKind.FILE, reason=PARSE_ERROR_REASON, file=error.file, line=error.line))
        items.extend(CoverageItem(kind=CoverageKind.FILE, reason=COMPILED_REASON, file=file) for file in server.compiled_files)
    return items


def coverage(result: AnalysisResult, libraries: bool) -> Coverage:
    """Say what was checked in a server read only in part: tools fully followed, files read, and what was not checked"""

    tools = [tool for server in result.servers for tool in server.tools if tool.location_kind is LocationKind.SERVER_CODE]
    followed = [tool for tool in tools if not tool.gaps and not tool.description_is_dynamic]
    analyzed = sum(server.files_analyzed for server in result.servers)
    broken = {(index, error.file) for index, server in enumerate(result.servers) for error in server.parse_errors}
    unread = sum(len(server.skipped_files) + len(server.compiled_files) for server in result.servers)
    items = not_checked(result, libraries)
    return Coverage(
        tools_total=len(tools),
        tools_followed=len(followed),
        files_total=analyzed + unread,
        files_read=analyzed - len(broken),
        not_checked=items[: DEFAULT_LIMITS.max_coverage_items],
        not_checked_count=len(items),
    )


def caveats(result: AnalysisResult) -> list[str]:
    """Return the warnings that do not change the color"""

    if any(server.minified_files for server in result.servers):
        return ["caveat.minified_files"]
    return []


def network_domains(result: AnalysisResult) -> tuple[list[str], bool]:
    """Return the fixed hosts of network calls in server code, and whether some call has no fixed host"""

    hosts: set[str] = set()
    unknown = False
    for server in result.servers:
        for finding in counted_findings(server):
            if finding.capability is not Capability.NETWORK:
                continue
            if finding.url_host is None:
                unknown = True
            else:
                hosts.add(finding.url_host)
    return sorted(hosts), unknown


def gray_case(result: AnalysisResult, reasons: list[str]) -> GrayCase:
    """Return the first reason of a gray verdict: the status, then nothing to read, then the first caveat"""

    case = STATUS_CASES.get(result.status)
    if case is GrayCase.ERROR and result.error is not None and result.error.code in TIMEOUT_ERRORS:
        return GrayCase.TIMEOUT
    if case is GrayCase.NOT_A_SERVER and LINK_LIST_NOTE in result.notes:
        return GrayCase.LINK_LIST
    if case is not None:
        return case
    known = {item.value for item in GrayCase}
    for reason in reasons:
        name = reason.removeprefix(CAVEAT_PREFIX)
        if name in known:
            return GrayCase(name)
    return GrayCase.NOTHING_ANALYZABLE


def headline(result: AnalysisResult, verdict: Verdict, unknown_network: bool) -> tuple[Message, Message]:
    """Return the title and the sentence of a verdict: the plain texts of the first alert, or those of its color"""

    if verdict.alerts:
        first = verdict.alerts[0]
        title = first.title or f"rule.{first.rule}.plain_title"
        return (
            Message(code=title, params=dict(first.params)),
            Message(code=f"rule.{first.rule}.plain_found", params=dict(first.params)),
        )
    if verdict.color is VerdictColor.GRAY and verdict.gray_case is not None:
        params: dict[str, str] = {}
        if verdict.gray_case is GrayCase.UNSUPPORTED_LANGUAGE:
            params["language"] = language_name(result.language)
        if verdict.gray_case is GrayCase.NETWORK_UNRESOLVED:
            libraries = sorted({library for server in result.servers for library in network_not_followed(server)})
            params["library"] = ", ".join(libraries)
        if verdict.gray_case is GrayCase.UNLINKED_CODE:
            lamps = lit_lamps([finding for server in result.servers for finding in unlinked_code(server, True)])
            title = UNLINKED_TITLES.get(lamps, "gray.unlinked_code.reason")
            return Message(code=title), Message(code="gray.unlinked_code.advice")
        prefix = f"gray.{verdict.gray_case.value}"
        return Message(code=f"{prefix}.reason", params=params), Message(code=f"{prefix}.advice", params=params)
    title = Message(code="verdict.green.title")
    if unknown_network:
        return title, Message(code="verdict.green.summary_network")
    if verdict.contacted_domains:
        domains = ", ".join(verdict.contacted_domains)
        return title, Message(code="verdict.green.summary_domains", params={"domains": domains})
    return title, Message(code="verdict.green.summary")


def compute_verdict(result: AnalysisResult, registry: RuleRegistry = DEFAULT_REGISTRY) -> Verdict:
    """Red if a red rule fires, else orange if an orange rule fires, else gray if the reading is not complete, else green"""

    alerts: list[Alert] = []
    contexts = [RuleContext(result, server) for server in result.servers] or [RuleContext(result, None)]
    for context in contexts:
        for rule in registry.rules():
            alerts.extend(rule.evaluate(context))
    alerts.sort(key=lambda alert: -SEVERITY[alert.color])
    verdict = Verdict(
        color=VerdictColor.GREEN,
        alerts=alerts,
        rules_version=RULES_VERSION,
        rules_count=len(registry.rules()),
        cleared=cleared_dependencies(result),
    )
    if alerts:
        verdict.color = alerts[0].color
    reasons: list[str] = []
    if result.status is not AnalysisStatus.OK:
        reasons.append(f"status.{result.status.value}")
    elif not result.servers or all(server.files_analyzed == 0 for server in result.servers):
        reasons.append("nothing_analyzable")
    libraries = not alerts
    reading = incomplete_reading(result, libraries)
    reasons.extend(reading)
    if not alerts and reasons:
        verdict.color = VerdictColor.GRAY
        verdict.gray_case = gray_case(result, reasons)
        if verdict.gray_case in READING_CASES and result.servers:
            verdict.coverage = coverage(result, libraries)
    if verdict.color in PARTIAL_COLORS and reading:
        verdict.coverage = coverage(result, libraries)
    unknown = False
    if verdict.color is VerdictColor.GREEN:
        domains, unknown = network_domains(result)
        verdict.contacted_domains = domains
        reasons.append("no_alert")
        if unknown:
            reasons.append("green.network_partly")
        elif domains:
            reasons.append("green.network")
    reasons.extend(caveats(result))
    verdict.reasons = reasons
    verdict.title, verdict.summary = headline(result, verdict, unknown)
    return verdict


def internet_domains(server: ServerAnalysis) -> list[str] | None:
    """Return the domains a server reaches when every network call of its counted code has a fixed host, else None"""

    calls = [finding for finding in counted_findings(server) if finding.capability is Capability.NETWORK]
    if not calls or any(finding.url_host is None for finding in calls):
        return None
    return sorted({finding.url_host for finding in calls if finding.url_host is not None})


def text_is_hidden(tool: Tool) -> bool:
    """Tell whether a name, title or description of a tool holds invisible characters the text rules report"""

    for item in tool_texts(tool):
        red, lone = hidden_characters(item.text)
        if red or lone:
            return True
    return False


def can_hide_text(item: InvisibleUnicode) -> bool:
    """Tell whether invisible characters can hide text: the bidi controls R01 counts, tags or variation selectors"""

    if item.category is InvisibleCategory.BIDI_CONTROL:
        return any(int(label.removeprefix("U+"), 16) in BIDI_CONTROLS for label in item.codepoints)
    return item.category in CODE_HIDING_CATEGORIES


def code_hides_text(server: ServerAnalysis, tool: str | None) -> bool:
    """Tell whether counted code outside the tool texts holds bidi controls, tags or variation selectors not written as escapes"""

    return any(
        item.location_kind is LocationKind.SERVER_CODE
        and not item.in_description
        and not item.escaped
        and can_hide_text(item)
        and (tool is None or item.tool == tool)
        for item in server.invisible_unicode
    )


def _lamps(capabilities: set[Capability], red_rules: set[str], hidden: bool) -> list[Lamp]:
    """Build the six lamps from what was found"""

    return [Lamp(id=lamp, state=state, rules=rules) for lamp, state, rules in lamp_states(capabilities, red_rules, hidden)]


def attach_lamps(result: AnalysisResult) -> None:
    """Set the lamps and fixed domains of each server, and the lamps and level of each tool, from the counted code"""

    alerts = result.verdict.alerts
    red_rules = {alert.rule for alert in alerts if alert.color is VerdictColor.RED}
    for server in result.servers:
        tools = [tool for tool in server.tools if tool.location_kind is LocationKind.SERVER_CODE]
        capabilities = {finding.capability for finding in counted_findings(server) if finding.unused_library is None}
        server.network_not_followed = network_not_followed(server)
        if server.network_not_followed:
            capabilities.add(Capability.NETWORK)
        hidden = code_hides_text(server, None) or any(text_is_hidden(tool) for tool in tools)
        server.lamps = _lamps(capabilities, red_rules, hidden)
        for lamp in server.lamps:
            if lamp.id is LampId.INTERNET and server.network_not_followed:
                lamp.note = NOT_FOLLOWED_NOTE
        server.internet_domains = internet_domains(server)
        if server.network_not_followed:
            server.internet_domains = None
        for tool in server.tools:
            attached = [alert for alert in alerts if alert.tool is not None and alert.tool == tool.name]
            tool_red = {alert.rule for alert in attached if alert.color is VerdictColor.RED}
            orange = any(alert.color is VerdictColor.ORANGE for alert in attached)
            tool_capabilities = {
                finding.capability for finding in tool.findings if finding.location_kind is LocationKind.SERVER_CODE
            }
            tool_hidden = text_is_hidden(tool) or code_hides_text(server, tool.name)
            tool.lamps = _lamps(tool_capabilities, tool_red, tool_hidden)
            tool.level = level_for(bool(tool_red), orange)


def apply_verdict(result: AnalysisResult, registry: RuleRegistry = DEFAULT_REGISTRY) -> AnalysisResult:
    """Compute and attach the verdict, then the lamps it lights"""

    result.verdict = compute_verdict(result, registry)
    attach_lamps(result)
    return result


def has_lamps(result: AnalysisResult) -> bool:
    """Tell whether every server and every tool of a result carries its six lamps"""

    return all(server.lamps and all(tool.lamps for tool in server.tools) for server in result.servers)
