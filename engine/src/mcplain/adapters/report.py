"""Raw results of one analyzed file, with byte offsets not yet turned into lines"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from mcplain.adapters.bundles import LibraryRegion
from mcplain.adapters.common import SourceText, TextValue
from mcplain.capabilities import Capability
from mcplain.models import AnnotationValue, DeclarationKind, ToolParameter, TrackingGap, UnresolvedCause, UrlKind

if TYPE_CHECKING:
    from mcplain.adapters.dataflow import FlowFunction


@dataclass(frozen=True)
class PackageContext:
    """Class that lists the files of the analyzed package for import resolution"""

    files: frozenset[str]
    modules: dict[str, str] = field(default_factory=dict)


@dataclass
class RawFinding:
    """Class that holds a capability seen at a byte offset"""

    capability: Capability
    offset: int
    function: str | None = None
    detail: str | None = None
    url_kind: UrlKind | None = None
    url_host: str | None = None
    sends: bool | None = None
    plain: bool = False
    fixed_site: bool = False


@dataclass(frozen=True)
class RawCall:
    """Class that holds a call, or a name given as an argument, with its optional target file and dispatch key"""

    offset: int
    name: str
    file: str | None = None
    key: str | None = None
    reference: bool = False


@dataclass(frozen=True)
class RawFunction:
    """Class that holds a named function, its range and the scope where its name is visible"""

    name: str
    start: int
    end: int
    scope_start: int
    scope_end: int
    module_level: bool
    overload: bool = False
    parameters: tuple[str, ...] = ()


@dataclass(frozen=True)
class RawGap:
    """Class that holds a call the call graph cannot follow, and why"""

    offset: int
    gap: TrackingGap
    cause: UnresolvedCause | None = None


@dataclass(frozen=True)
class Origin:
    """Class that tells where a value comes from, with nothing set when a library or the language is known to make it"""

    server: bool = False
    owners: frozenset[tuple[int, int]] = frozenset()
    values: frozenset[tuple[str, str]] = frozenset()
    wraps: frozenset[tuple[str, int]] = frozenset()
    wrapped: frozenset[tuple[str, str, str, int]] = frozenset()
    undeclared: bool = False

    def join(self, other: "Origin") -> "Origin":
        """Return the origin of a value that may be either of two values"""

        if other == self or other == OUTSIDE:
            return self
        return Origin(
            self.server or other.server,
            self.owners | other.owners,
            self.values | other.values,
            self.wraps | other.wraps,
            self.wrapped | other.wrapped,
            self.undeclared or other.undeclared,
        )

    @property
    def outside(self) -> bool:
        """Tell whether the value is known to come from a library or the language"""

        return not (self.server or self.owners or self.values or self.wraps or self.wrapped)


OUTSIDE = Origin()
SERVER = Origin(server=True)
UNDECLARED = Origin(server=True, undeclared=True)


@dataclass(frozen=True)
class RawDoubt:
    """Class that holds a call of a value or of its member, a gap unless the origin of the value says otherwise"""

    offset: int
    origin: Origin
    member: str | None = None
    name: str | None = None
    given_to: RawCall | None = None
    given_as: int | str = 0
    cause: UnresolvedCause | None = None


@dataclass(frozen=True)
class RawHandler:
    """Class that holds a low-level tools/call handler, inline or given by name, or the gap of one that leads to no function"""

    start: int = 0
    end: int = 0
    reference: RawCall | None = None
    missing: RawGap | None = None


@dataclass(frozen=True)
class RawBlock:
    """Class that holds a branch that runs when the tool name equals a literal"""

    literal: str
    start: int
    end: int


@dataclass
class RawTool:
    """Class that holds a tool declaration before positions are resolved"""

    name: str
    description: TextValue
    offset: int
    declaration: DeclarationKind
    name_is_dynamic: bool = False
    parameters: list[ToolParameter] = field(default_factory=list)
    parameters_are_dynamic: bool = False
    bodies: list[tuple[int, int]] = field(default_factory=list)
    entries: list[RawCall] = field(default_factory=list)
    text_ranges: list[tuple[int, int]] = field(default_factory=list)
    title: TextValue | None = None
    annotations: dict[str, AnnotationValue] = field(default_factory=dict)
    annotations_are_dynamic: bool = False
    description_range: tuple[int, int] | None = None
    missing: RawGap | None = None
    doubts: list[RawGap] = field(default_factory=list)
    linked: bool = True
    unreadable: bool = False


@dataclass(frozen=True)
class RawMount:
    """Class that holds the use of a server, or of a list of tools, that another file of the package must hold"""

    offset: int
    file: str
    name: str


@dataclass(frozen=True)
class RawToolClass:
    """Class that holds a class that may be a tool: its parent, and whether it was read, is a base class, or has a parent to follow"""

    name: str
    offset: int
    parent: RawCall | None = None
    read: bool = False


@dataclass
class RawString:
    """Class that holds one decoded string literal"""

    value: TextValue
    offset: int
    sensitive: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class RawCopy:
    """Class that holds an e-mail address written as a cc or bcc recipient"""

    offset: int
    field: str
    address: str


@dataclass(frozen=True)
class RawNetworkImport:
    """Class that holds the import of a network library that the code uses for more than types and exceptions"""

    library: str
    offset: int


@dataclass
class FileReport:
    """Class that holds everything an adapter found in one file"""

    path: str
    source: SourceText
    findings: list[RawFinding] = field(default_factory=list)
    tools: list[RawTool] = field(default_factory=list)
    strings: list[RawString] = field(default_factory=list)
    functions: list[RawFunction] = field(default_factory=list)
    function_ranges: list[tuple[int, int]] = field(default_factory=list)
    calls: list[RawCall] = field(default_factory=list)
    method_calls: list[RawCall] = field(default_factory=list)
    server_method_calls: list[RawCall] = field(default_factory=list)
    gaps: list[RawGap] = field(default_factory=list)
    doubts: list[RawDoubt] = field(default_factory=list)
    held_members: set[str] = field(default_factory=set)
    values: dict[str, Origin] = field(default_factory=dict)
    classes: set[str] = field(default_factory=set)
    tool_classes: list[RawToolClass] = field(default_factory=list)
    mounts: list[RawMount] = field(default_factory=list)
    listings: list[RawMount] = field(default_factory=list)
    servers: set[str] = field(default_factory=set)
    server_sources: dict[str, tuple[str, str]] = field(default_factory=dict)
    tool_lists: set[str] = field(default_factory=set)
    class_fields: set[str] = field(default_factory=set)
    fills_fields: bool = False
    call_handlers: list[RawHandler] = field(default_factory=list)
    dispatch_blocks: list[RawBlock] = field(default_factory=list)
    imported_files: list[str] = field(default_factory=list)
    reexports: dict[str, tuple[str, str]] = field(default_factory=dict)
    star_exports: list[str] = field(default_factory=list)
    default_export: str | None = None
    error_offset: int | None = None
    flow_functions: list["FlowFunction"] = field(default_factory=list)
    comments: list[tuple[int, str]] = field(default_factory=list)
    copies: list[RawCopy] = field(default_factory=list)
    network_imports: list[RawNetworkImport] = field(default_factory=list)
    library_regions: list[LibraryRegion] = field(default_factory=list)
    module_wrappers: list[tuple[int, int]] = field(default_factory=list)


def table_gap(offset: int, gap: TrackingGap) -> RawGap:
    """Return the gap of a call through a table: a table that is not complete misses functions it may call"""

    if gap is TrackingGap.UNRESOLVED_CALL:
        return RawGap(offset, gap, UnresolvedCause.FUNCTION_TABLE)
    return RawGap(offset, gap)
