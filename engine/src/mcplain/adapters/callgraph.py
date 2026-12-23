"""Approximate call graph of one package, resolved by names, used to attribute findings to tools"""

from bisect import bisect_left
from collections import deque
from dataclasses import dataclass, field, replace

from mcplain.adapters.report import SERVER, FileReport, Origin, RawCall, RawDoubt, RawFunction
from mcplain.models import TrackingGap, UnresolvedCause

type GapMark = tuple[int, TrackingGap, UnresolvedCause | None]

MAX_EXPORT_HOPS = 3
DEFAULT_EXPORT = "default"
COMMON_METHOD_NAMES: frozenset[str] = frozenset(
    {
        "add",
        "append",
        "apply",
        "bind",
        "call",
        "catch",
        "clear",
        "close",
        "concat",
        "copy",
        "count",
        "decode",
        "delete",
        "emit",
        "encode",
        "endswith",
        "entries",
        "every",
        "extend",
        "filter",
        "finally",
        "find",
        "flush",
        "forEach",
        "format",
        "get",
        "has",
        "includes",
        "index",
        "indexOf",
        "insert",
        "items",
        "join",
        "json",
        "keys",
        "lower",
        "map",
        "match",
        "on",
        "once",
        "open",
        "pop",
        "push",
        "read",
        "reduce",
        "remove",
        "replace",
        "reverse",
        "run",
        "send",
        "set",
        "setdefault",
        "shift",
        "slice",
        "some",
        "sort",
        "split",
        "start",
        "startswith",
        "stop",
        "strip",
        "test",
        "text",
        "then",
        "toString",
        "trim",
        "update",
        "upper",
        "values",
        "write",
    }
)


@dataclass(frozen=True)
class Region:
    """Class that holds a byte range of one file, optionally without the functions nested in it"""

    file: str
    start: int
    end: int
    own_body: bool = False


@dataclass(frozen=True)
class Step:
    """Class that holds one function crossed on the way to a finding"""

    function: str
    file: str
    offset: int


@dataclass(frozen=True)
class Reach:
    """Class that holds a finding reached from a root, with the functions crossed"""

    file: str
    index: int
    chain: tuple[Step, ...]


@dataclass
class Walk:
    """Class that holds what a walk reached and why it may have missed something"""

    reaches: list[Reach] = field(default_factory=list)
    gaps: set[TrackingGap] = field(default_factory=set)
    places: set[tuple[str, int, TrackingGap, UnresolvedCause | None]] = field(default_factory=set)

    def add(self, file: str, places: set[GapMark]) -> None:
        """Record gaps met in one file, with the offset and the precise cause of each"""

        for offset, gap, cause in places:
            self.gaps.add(gap)
            self.places.add((file, offset, gap, cause))


class CallGraph:
    """Class that resolves calls by name and walks them from tool bodies"""

    def __init__(self, reports: dict[str, FileReport], max_depth: int) -> None:
        """Index functions, findings, calls and gaps of every file by name and offset"""

        self.reports = reports
        self.max_depth = max_depth
        self._names: dict[str, dict[str, list[int]]] = {}
        self._finding_order: dict[str, list[int]] = {}
        self._finding_offsets: dict[str, list[int]] = {}
        self._calls: dict[str, list[RawCall]] = {}
        self._call_offsets: dict[str, list[int]] = {}
        self._method_calls: dict[str, list[RawCall]] = {}
        self._method_offsets: dict[str, list[int]] = {}
        self._server_method_calls: dict[str, list[RawCall]] = {}
        self._gap_offsets: dict[str, list[GapMark]] = {}
        self._ranges: dict[str, list[tuple[int, int]]] = {}
        self._doubts: dict[str, list[RawDoubt]] = {}
        self._doubt_offsets: dict[str, list[int]] = {}
        self.method_names: set[str] = set()
        for path, report in reports.items():
            names: dict[str, list[int]] = {}
            for index, function in enumerate(report.functions):
                names.setdefault(function.name, []).append(index)
                if "." in function.name:
                    self.method_names.add(function.name.rsplit(".", 1)[1])
            self._names[path] = names
            order = sorted(range(len(report.findings)), key=lambda index: report.findings[index].offset)
            self._finding_order[path] = order
            self._finding_offsets[path] = [report.findings[index].offset for index in order]
            calls = sorted(report.calls, key=lambda call: call.offset)
            self._calls[path] = calls
            self._call_offsets[path] = [call.offset for call in calls]
            method_calls = sorted(report.method_calls, key=lambda call: call.offset)
            self._method_calls[path] = method_calls
            self._method_offsets[path] = [call.offset for call in method_calls]
            self._server_method_calls[path] = sorted(report.server_method_calls, key=lambda call: call.offset)
            self._gap_offsets[path] = sorted(((gap.offset, gap.gap, gap.cause) for gap in report.gaps), key=_mark_order)
            self._ranges[path] = sorted(set(report.function_ranges))
            self._doubts[path] = sorted(report.doubts, key=lambda doubt: doubt.offset)
            self._doubt_offsets[path] = [doubt.offset for doubt in self._doubts[path]]
        self.server_members = set(self.method_names)
        for report in reports.values():
            self.server_members |= report.held_members
        if any(report.fills_fields for report in reports.values()):
            for report in reports.values():
                self.server_members |= report.class_fields
        self.common_server_methods = self.method_names & COMMON_METHOD_NAMES
        self.method_names -= COMMON_METHOD_NAMES

    def function(self, file: str, index: int) -> RawFunction:
        """Return one indexed function"""

        return self.reports[file].functions[index]

    def resolve(self, file: str, call: RawCall) -> tuple[str, int] | None:
        """Find the function a call refers to, in the same file or in an imported file"""

        if call.file is None:
            return self._local(file, call.name, call.offset)[0]
        return self._exported(call.file, call.name, 0)

    def ambiguous(self, file: str, call: RawCall) -> bool:
        """Tell whether several functions with the same name could answer a call"""

        if call.file is None:
            return self._local(file, call.name, call.offset)[1]
        report = self.reports.get(call.file)
        if report is None:
            return False
        candidates = [
            index
            for index in self._names[call.file].get(call.name, [])
            if report.functions[index].module_level and not report.functions[index].overload
        ]
        return len(candidates) > 1

    def _local(self, file: str, name: str, offset: int) -> tuple[tuple[str, int] | None, bool]:
        """Find the innermost visible function with a name in one file, and tell if it is ambiguous"""

        report = self.reports.get(file)
        if report is None:
            return None, False
        best = None
        best_size = 0
        twins = 0
        for index in self._names[file].get(name, []):
            function = report.functions[index]
            if function.overload or not function.scope_start <= offset < function.scope_end:
                continue
            size = function.scope_end - function.scope_start
            if best is None or size < best_size:
                best = index
                best_size = size
                twins = 1
            elif size == best_size:
                twins += 1
        if best is None:
            return None, False
        return (file, best), twins > 1

    def _exported(self, file: str, name: str, hops: int) -> tuple[str, int] | None:
        """Find a module-level function of a file, following re-exports"""

        report = self.reports.get(file)
        if report is None:
            return None
        for index in self._names[file].get(name, []):
            if report.functions[index].module_level and not report.functions[index].overload:
                return file, index
        if hops >= MAX_EXPORT_HOPS:
            return None
        if name == DEFAULT_EXPORT and report.default_export is not None:
            return self._exported(file, report.default_export, hops + 1)
        if name in report.reexports:
            target_file, target_name = report.reexports[name]
            return self._exported(target_file, target_name, hops + 1)
        head, _, member = name.partition(".")
        if member and head in report.reexports:
            target_file, target_name = report.reexports[head]
            return self._exported(target_file, f"{target_name}.{member}", hops + 1)
        for star in report.star_exports:
            found = self._exported(star, name, hops + 1)
            if found is not None:
                return found
        return None

    def origin(self, file: str, name: str, hops: int = 0) -> Origin:
        """Tell where a value a package file exports or holds comes from: the server unless it is known to come from outside"""

        report = self.reports.get(file)
        if report is None or hops > MAX_EXPORT_HOPS:
            return SERVER
        if any(report.functions[index].module_level for index in self._names[file].get(name, [])) or name in report.classes:
            return SERVER
        if name in report.values:
            return self.settle(report.values[name], hops + 1)
        if name == DEFAULT_EXPORT and report.default_export is not None:
            return self.origin(file, report.default_export, hops + 1)
        if name in report.reexports:
            return self.origin(*report.reexports[name], hops + 1)
        if len(report.star_exports) == 1:
            return self.origin(report.star_exports[0], name, hops + 1)
        return SERVER

    def provides(self, file: str, name: str, lists: bool, hops: int = 0) -> bool:
        """Tell whether a package file holds a server under a name, or a list of tools, following re-exports"""

        report = self.reports.get(file)
        if report is None or hops > MAX_EXPORT_HOPS:
            return False
        held = report.servers
        if lists:
            held = report.tool_lists
        if name in held:
            return True
        if not lists and name in report.server_sources:
            return self.provides(*report.server_sources[name], lists, hops + 1)
        if name in report.reexports:
            return self.provides(*report.reexports[name], lists, hops + 1)
        return any(self.provides(star, name, lists, hops + 1) for star in report.star_exports)

    def settle(self, origin: Origin, hops: int = 0, called: bool = False) -> Origin:
        """Replace the values taken from other files by where they come from; a parameter of another file is the server's"""

        settled = Origin(origin.server, origin.owners, wraps=origin.wraps, undeclared=origin.undeclared)
        for file, name in origin.values:
            if called and self.resolve_class(file, RawCall(0, name, file)) is not None:
                continue
            found = self.origin(file, name, hops)
            settled = settled.join(replace(found, server=found.server or bool(found.owners), owners=frozenset()))
        for file, name, place, offset in origin.wrapped:
            call = RawCall(0, name, file)
            if self.resolve(file, call) is None:
                if self.resolve_class(file, call) is not None or self.origin(file, name, hops).outside:
                    continue
            settled = settled.join(Origin(wraps=frozenset({(place, offset)})))
        return settled

    def _known_name(self, file: str, name: str) -> bool:
        """Tell whether a package file defines, holds or passes on a name"""

        report = self.reports[file]
        return name in report.values or name in report.reexports or name in report.classes or bool(report.star_exports)

    def _value_mark(self, file: str, call: RawCall) -> GapMark | None:
        """Return the gap of a call that reaches a value of the package instead of a function, or None when it reaches no code"""

        target = call.file or file
        report = self.reports.get(target)
        if report is None or call.key is not None or call.reference:
            return None
        owner, _, member = call.name.rpartition(".")
        if not owner and self.resolve_class(file, call) is not None:
            return None
        if call.name in report.values:
            if self.settle(report.values[call.name]).outside:
                return None
            if owner:
                return call.offset, TrackingGap.UNRESOLVED_CALL, UnresolvedCause.OBJECT_METHOD
            return call.offset, TrackingGap.UNRESOLVED_CALL, UnresolvedCause.ALIAS
        if owner:
            if owner in report.classes or not self._known_name(target, owner):
                return None
            return self._doubt_mark(RawDoubt(call.offset, SERVER, member), self.origin(target, owner))
        if not self._known_name(target, call.name) and self._known_name(target, DEFAULT_EXPORT):
            return self._doubt_mark(RawDoubt(call.offset, SERVER, call.name), self.origin(target, DEFAULT_EXPORT))
        if self.origin(target, call.name).outside:
            return None
        return call.offset, TrackingGap.UNRESOLVED_CALL, UnresolvedCause.ALIAS

    def resolve_class(self, file: str, call: RawCall, hops: int = 0) -> tuple[str, str] | None:
        """Return the file and the name of a package class, following re-exports"""

        target = call.file or file
        report = self.reports.get(target)
        if report is None or hops > MAX_EXPORT_HOPS:
            return None
        if call.name in report.classes:
            return target, call.name
        if call.name == DEFAULT_EXPORT and report.default_export is not None:
            return self.resolve_class(target, RawCall(call.offset, report.default_export), hops + 1)
        if call.name in report.reexports:
            next_file, name = report.reexports[call.name]
            return self.resolve_class(next_file, RawCall(call.offset, name, next_file), hops + 1)
        for star in report.star_exports:
            found = self.resolve_class(star, RawCall(call.offset, call.name, star), hops + 1)
            if found is not None:
                return found
        return None

    def _doubt_mark(self, doubt: RawDoubt, origin: Origin) -> GapMark | None:
        """Return the gap of a doubtful call once the origin of its value is known, or None when it runs no code of the server"""

        if origin.outside:
            return None
        if doubt.member is None or origin.wraps or origin.undeclared:
            return doubt.offset, TrackingGap.UNRESOLVED_CALL, doubt.cause
        if doubt.member not in self.server_members:
            return None
        if doubt.member in COMMON_METHOD_NAMES and not origin.server:
            return None
        return doubt.offset, TrackingGap.UNRESOLVED_CALL, UnresolvedCause.OBJECT_METHOD

    def _doubts_in(self, region: Region, skipped: list[Region] | None = None) -> list[RawDoubt]:
        """Return the calls inside a region whose value may be code of the server"""

        nested = self._nested(region)
        start, end = self._between(self._doubt_offsets.get(region.file, []), region)
        return [
            doubt
            for doubt in self._doubts.get(region.file, [])[start:end]
            if not _within(nested, doubt.offset) and not _inside(skipped or [], region.file, doubt.offset)
        ]

    def _settle_doubts(self, result: Walk, regions: list[Region], skipped: list[Region]) -> None:
        """Add the gaps of doubtful calls; a parameter is not in doubt when the function that receives it was walked"""

        found = [(region.file, doubt) for region in regions for doubt in self._doubts_in(region, skipped)]
        if not found:
            return
        walked: dict[str, list[tuple[int, int]]] = {}
        for region in regions:
            walked.setdefault(region.file, []).append((region.start, region.end))
        called: set[tuple[str, int, str]] = set()
        given: list[tuple[str, RawDoubt, Origin, tuple[str, int, str]]] = []
        pending: list[tuple[str, RawDoubt, Origin]] = []
        for file, doubt in found:
            settled = self.settle(doubt.origin, called=doubt.member is None)
            left = frozenset(
                (start, end)
                for start, end in settled.owners
                if not any(first <= start and end <= last for first, last in walked[file])
            )
            wraps = frozenset(
                (place, offset)
                for place, offset in settled.wraps
                if not any(first <= offset < last for first, last in walked.get(place, []))
            )
            rest = replace(settled, owners=left, wraps=wraps)
            received = {(file, start, doubt.name or "") for start, _ in settled.owners - left}
            if doubt.given_to is not None:
                parameter = self._parameter(file, doubt)
                if parameter is not None:
                    given.append((file, doubt, rest, parameter))
                continue
            if doubt.member is None:
                called |= received
            pending.append((file, doubt, rest))
        pending.extend(self._given_doubts(given, called))
        explained = {(file, offset) for file, offset, _, _ in result.places}
        for file, doubt, origin in pending:
            mark = self._doubt_mark(doubt, origin)
            if mark is not None and (file, doubt.offset) not in explained:
                result.add(file, {mark})

    def _parameter(self, file: str, doubt: RawDoubt) -> tuple[str, int, str] | None:
        """Return the parameter that receives a value given to a package function, as file, function and name"""

        if doubt.given_to is None:
            return None
        target = self.resolve(file, doubt.given_to)
        if target is None:
            return None
        function = self.function(*target)
        if isinstance(doubt.given_as, str):
            return target[0], function.start, doubt.given_as
        if doubt.given_as >= len(function.parameters):
            return None
        return target[0], function.start, function.parameters[doubt.given_as]

    def _given_doubts(
        self, given: list[tuple[str, RawDoubt, Origin, tuple[str, int, str]]], called: set[tuple[str, int, str]]
    ) -> list[tuple[str, RawDoubt, Origin]]:
        """Return the values given to a function that calls what it receives, directly or by giving it to another one"""

        changed = True
        while changed:
            changed = False
            for file, doubt, _, parameter in given:
                if parameter not in called:
                    continue
                for start, _ in doubt.origin.owners:
                    passed = (file, start, doubt.name or "")
                    if passed not in called:
                        called.add(passed)
                        changed = True
        return [(file, doubt, origin) for file, doubt, origin, parameter in given if parameter in called]

    def _nested(self, region: Region) -> list[tuple[int, int]]:
        """Return the function ranges strictly inside a region, when only its own body counts"""

        if not region.own_body:
            return []
        return [
            (start, end)
            for start, end in self._ranges.get(region.file, [])
            if region.start <= start and end <= region.end and (start, end) != (region.start, region.end)
        ]

    def _between(self, offsets: list[int], region: Region) -> tuple[int, int]:
        """Return the slice of sorted offsets that fall inside a region"""

        return bisect_left(offsets, region.start), bisect_left(offsets, region.end)

    def _findings_in(self, region: Region, nested: list[tuple[int, int]]) -> list[int]:
        """Return the indexes of the findings inside a region"""

        offsets = self._finding_offsets.get(region.file, [])
        order = self._finding_order.get(region.file, [])
        start, end = self._between(offsets, region)
        return [index for index, offset in zip(order[start:end], offsets[start:end]) if not _within(nested, offset)]

    def _calls_in(self, region: Region, nested: list[tuple[int, int]]) -> list[RawCall]:
        """Return the calls inside a region"""

        start, end = self._between(self._call_offsets.get(region.file, []), region)
        return [call for call in self._calls.get(region.file, [])[start:end] if not _within(nested, call.offset)]

    def region_gaps(self, region: Region, skipped: list[Region] | None = None) -> set[TrackingGap]:
        """Return why calls inside one region could not be followed"""

        return {gap for _, gap, _ in self.region_gap_places(region, skipped)}

    def region_gap_places(self, region: Region, skipped: list[Region] | None = None) -> set[GapMark]:
        """Return the calls inside one region that could not be followed, as offset, reason and precise cause"""

        nested = self._nested(region)
        excluded = skipped or []
        gaps: set[GapMark] = set()
        for offset, gap, cause in self._gap_offsets.get(region.file, []):
            if region.start <= offset < region.end and not _within(nested, offset):
                if not _inside(excluded, region.file, offset):
                    gaps.add((offset, gap, cause))
        start, end = self._between(self._method_offsets.get(region.file, []), region)
        for call in self._method_calls.get(region.file, [])[start:end]:
            if call.name in self.method_names and not _within(nested, call.offset):
                if not _inside(excluded, region.file, call.offset):
                    gaps.add((call.offset, TrackingGap.UNKNOWN_TYPE, None))
        for call in self._server_method_calls.get(region.file, []):
            if not region.start <= call.offset < region.end or _within(nested, call.offset):
                continue
            if call.name in self.common_server_methods and not _inside(excluded, region.file, call.offset):
                gaps.add((call.offset, TrackingGap.UNRESOLVED_CALL, UnresolvedCause.SERVER_METHOD))
        for call in self._calls_in(region, nested):
            if _inside(excluded, region.file, call.offset):
                continue
            if self.resolve(region.file, call) is None:
                method = call.name.rsplit(".", 1)[-1]
                mark = self._value_mark(region.file, call)
                if mark is not None:
                    gaps.add(mark)
                elif "." in call.name and method in self.method_names:
                    gaps.add((call.offset, TrackingGap.UNKNOWN_TYPE, None))
            elif self.ambiguous(region.file, call):
                gaps.add((call.offset, TrackingGap.AMBIGUOUS, None))
        return gaps

    def walk(
        self,
        roots: list[Region],
        excluded: list[Region] | None = None,
        skipped_keys: frozenset[str] = frozenset(),
    ) -> Walk:
        """Return every finding reachable from the roots, nearest first, and the gaps met on the way"""

        skipped = excluded or []
        result = Walk()
        seen: set[tuple[str, int]] = set()
        visited: set[tuple[str, int]] = set()
        queue: deque[tuple[tuple[str, int], tuple[Step, ...], bool]] = deque()
        regions = list(roots)
        for root in roots:
            nested = self._nested(root)
            result.add(root.file, self.region_gap_places(root, skipped))
            for index in self._findings_in(root, nested):
                offset = self.reports[root.file].findings[index].offset
                if (root.file, index) not in seen and not _inside(skipped, root.file, offset):
                    seen.add((root.file, index))
                    result.reaches.append(Reach(root.file, index, ()))
            for call in self._calls_in(root, nested):
                if _inside(skipped, root.file, call.offset) or call.key in skipped_keys:
                    continue
                self._enqueue(root.file, call, (), visited, queue, root.own_body)
        while queue:
            target, chain, own_body = queue.popleft()
            file, index = target
            function = self.function(file, index)
            region = Region(file, function.start, function.end, own_body)
            nested = self._nested(region)
            regions.append(region)
            result.add(file, self.region_gap_places(region))
            for finding_index in self._findings_in(region, nested):
                if (file, finding_index) not in seen:
                    seen.add((file, finding_index))
                    result.reaches.append(Reach(file, finding_index, chain))
            calls = self._calls_in(region, nested)
            if len(chain) >= self.max_depth:
                deeper = [call.offset for call in calls if self._unvisited(file, call, visited)]
                if deeper:
                    result.add(file, {(deeper[0], TrackingGap.MAX_DEPTH, None)})
                continue
            for call in calls:
                self._enqueue(file, call, chain, visited, queue, own_body)
        self._settle_doubts(result, regions, skipped)
        return result

    def reach(
        self,
        roots: list[Region],
        excluded: list[Region] | None = None,
        skipped_keys: frozenset[str] = frozenset(),
    ) -> list[tuple[Region, tuple[Step, ...]]]:
        """Return the roots and every function region reachable from them, with the functions crossed"""

        skipped = excluded or []
        found: list[tuple[Region, tuple[Step, ...]]] = [(root, ()) for root in roots]
        visited: set[tuple[str, int]] = set()
        queue: deque[tuple[tuple[str, int], tuple[Step, ...], bool]] = deque()
        for root in roots:
            for call in self._calls_in(root, self._nested(root)):
                if _inside(skipped, root.file, call.offset) or call.key in skipped_keys:
                    continue
                self._enqueue(root.file, call, (), visited, queue, root.own_body)
        while queue:
            target, chain, own_body = queue.popleft()
            file, index = target
            function = self.function(file, index)
            region = Region(file, function.start, function.end, own_body)
            found.append((region, chain))
            if len(chain) >= self.max_depth:
                continue
            for call in self._calls_in(region, self._nested(region)):
                self._enqueue(file, call, chain, visited, queue, own_body)
        return found

    def _unvisited(self, file: str, call: RawCall, visited: set[tuple[str, int]]) -> bool:
        """Tell whether a call leads to a function not reached yet"""

        target = self.resolve(file, call)
        return target is not None and target not in visited

    def _enqueue(
        self,
        file: str,
        call: RawCall,
        chain: tuple[Step, ...],
        visited: set[tuple[str, int]],
        queue: deque[tuple[tuple[str, int], tuple[Step, ...], bool]],
        own_body: bool,
    ) -> None:
        """Queue the function a call refers to, once"""

        target = self.resolve(file, call)
        if target is None or target in visited:
            return
        visited.add(target)
        function = self.function(*target)
        queue.append((target, (*chain, Step(function.name, target[0], function.start)), own_body))


def _mark_order(mark: GapMark) -> tuple[int, str, str]:
    """Return a sort key for a gap mark, whose cause may be missing"""

    offset, gap, cause = mark
    if cause is None:
        return offset, gap.value, ""
    return offset, gap.value, cause.value


def _inside(regions: list[Region], file: str, offset: int) -> bool:
    """Tell whether an offset of a file falls inside one of the regions"""

    return any(region.file == file and region.start <= offset < region.end for region in regions)


def _within(ranges: list[tuple[int, int]], offset: int) -> bool:
    """Tell whether an offset falls inside one of the ranges"""

    return any(start <= offset < end for start, end in ranges)
