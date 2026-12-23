"""Tells where a JavaScript value comes from: a library, the language, a caller, or the code of the server"""

from bisect import bisect_left
from collections.abc import Iterator
from typing import TYPE_CHECKING

from tree_sitter import Node

from mcplain.adapters.common import node_text
from mcplain.adapters.javascript_syntax import call_arguments, class_name, property_name, unwrap
from mcplain.adapters.report import OUTSIDE, SERVER, UNDECLARED, Origin, RawCall
from mcplain.adapters.scopes import Binding, BindingKind, Names
from mcplain.adapters.settling import Settling

if TYPE_CHECKING:
    from mcplain.adapters.javascript import _JavaScriptFile

VALUE_FACT = "value"
CARRIED_FACT = "carried"
CODE_FACT = "code"
THIS = "this"
MODULE_EXPORTS = "module.exports"
DEFAULT_EXPORT = "default"
LANGUAGE_NAMES: frozenset[str] = frozenset(
    {
        "AbortController",
        "AbortSignal",
        "AggregateError",
        "Array",
        "ArrayBuffer",
        "Atomics",
        "BigInt",
        "BigInt64Array",
        "BigUint64Array",
        "Blob",
        "Boolean",
        "BroadcastChannel",
        "Buffer",
        "Bun",
        "CompressionStream",
        "CryptoKey",
        "CustomEvent",
        "DOMException",
        "DOMParser",
        "DataView",
        "Date",
        "DecompressionStream",
        "Deno",
        "Error",
        "EvalError",
        "Event",
        "EventSource",
        "EventTarget",
        "File",
        "FinalizationRegistry",
        "Float32Array",
        "Float64Array",
        "FormData",
        "Function",
        "Headers",
        "Infinity",
        "Int16Array",
        "Int32Array",
        "Int8Array",
        "Intl",
        "Iterator",
        "JSON",
        "Map",
        "Math",
        "MessageChannel",
        "MessageEvent",
        "MessagePort",
        "NaN",
        "Navigator",
        "Number",
        "Object",
        "Performance",
        "Promise",
        "Proxy",
        "RangeError",
        "ReadableStream",
        "ReferenceError",
        "Reflect",
        "RegExp",
        "Request",
        "Response",
        "Set",
        "SharedArrayBuffer",
        "String",
        "Symbol",
        "SyntaxError",
        "TextDecoder",
        "TextEncoder",
        "TransformStream",
        "TypeError",
        "URIError",
        "URL",
        "URLSearchParams",
        "Uint16Array",
        "Uint32Array",
        "Uint8Array",
        "Uint8ClampedArray",
        "WeakMap",
        "WeakRef",
        "WeakSet",
        "WebAssembly",
        "WebSocket",
        "WritableStream",
        "XMLHttpRequest",
        "__dirname",
        "__filename",
        "arguments",
        "atob",
        "btoa",
        "clearImmediate",
        "clearInterval",
        "clearTimeout",
        "console",
        "crypto",
        "decodeURI",
        "decodeURIComponent",
        "document",
        "encodeURI",
        "encodeURIComponent",
        "escape",
        "exports",
        "fetch",
        "global",
        "globalThis",
        "isFinite",
        "isNaN",
        "localStorage",
        "location",
        "module",
        "navigator",
        "parseFloat",
        "parseInt",
        "performance",
        "process",
        "queueMicrotask",
        "require",
        "self",
        "sessionStorage",
        "setImmediate",
        "setInterval",
        "setTimeout",
        "structuredClone",
        "undefined",
        "unescape",
        "window",
    }
)
CLASS_NODES: frozenset[str] = frozenset({"class_declaration", "class"})
FUNCTION_NODES: tuple[str, ...] = (
    "function_declaration",
    "generator_function_declaration",
    "method_definition",
    "arrow_function",
    "function_expression",
    "generator_function",
)
FUNCTION_SET: frozenset[str] = frozenset(FUNCTION_NODES)
BLOCK_NODES: frozenset[str] = frozenset(
    {"statement_block", "program", "for_statement", "for_in_statement", "switch_body", "catch_clause", *FUNCTION_NODES}
)
FIELD_NODES: frozenset[str] = frozenset({"field_definition", "public_field_definition"})
CALL_NODES: frozenset[str] = frozenset({"call_expression", "new_expression"})
DATA_NODES: frozenset[str] = frozenset(
    {
        "string",
        "template_string",
        "number",
        "regex",
        "true",
        "false",
        "null",
        "undefined",
        "unary_expression",
        "update_expression",
        "yield_expression",
        "meta_property",
        "import",
        "super",
        "comment",
    }
)
EMPTY_NODES: frozenset[str] = frozenset({"null", "undefined", "true", "false", "number", "string"})
LOGICAL_OPERATORS: frozenset[str] = frozenset({"||", "&&", "??"})
GROUP_NODES: frozenset[str] = frozenset(
    {"ternary_expression", "array", "object", "spread_element", "sequence_expression", "await_expression", "pair", "arguments"}
)
ASSIGNMENT_NODES: frozenset[str] = frozenset({"assignment_expression", "augmented_assignment_expression"})
PATTERN_DEFAULTS: frozenset[str] = frozenset({"assignment_pattern", "object_assignment_pattern"})
PARAMETER_NODES: frozenset[str] = frozenset({"required_parameter", "optional_parameter"})
PROPERTY_MODIFIERS: frozenset[str] = frozenset({"accessibility_modifier", "readonly", "override_modifier"})
OBJECT_MEMBER_FUNCTION = "method_definition"
CONTAINER_CALLS: frozenset[str] = frozenset({"Array", "Map", "Object", "Promise", "Proxy", "Reflect", "Set", "structuredClone"})


def pattern_bindings(pattern: Node | None, key: str | None = None, whole: bool = True) -> Iterator[tuple[str, str | None, bool, Node | None]]:
    """Yield each name a pattern binds, the member it takes, whether it takes the whole value, and its default value"""

    if pattern is None:
        return
    if pattern.type in ("identifier", "shorthand_property_identifier_pattern"):
        name = node_text(pattern)
        if pattern.type != "identifier":
            key = name
            whole = False
        yield name, key, whole, None
        return
    if pattern.type in PATTERN_DEFAULTS:
        default = pattern.child_by_field_name("right")
        for name, member, plain, inner in pattern_bindings(pattern.child_by_field_name("left"), key, whole):
            yield name, member, plain, inner or default
        return
    if pattern.type == "pair_pattern":
        yield from pattern_bindings(
            pattern.child_by_field_name("value"), property_name(pattern.child_by_field_name("key")), False
        )
        return
    for child in pattern.named_children:
        if child.type != "comment":
            yield from pattern_bindings(child, None, False)


def function_parameters(function: Node) -> list[Node]:
    """Return the parameter nodes of a function"""

    single = function.child_by_field_name("parameter")
    if single is not None:
        return [single]
    parameters = function.child_by_field_name("parameters")
    if parameters is None:
        return []
    return [child for child in parameters.named_children if child.type != "comment"]


def parameter_labels(function: Node) -> tuple[str, ...]:
    """Return the name of each parameter of a function, or an empty text for one that takes its value apart"""

    labels = []
    for parameter in function_parameters(function):
        names = [name for name, _, whole, _ in pattern_bindings(parameter.child_by_field_name("pattern") or parameter) if whole]
        labels.append(next(iter(names), ""))
    return tuple(labels)


def callee_of(call: Node) -> Node | None:
    """Return the called expression of a call or a new expression"""

    return unwrap(call.child_by_field_name("function") or call.child_by_field_name("constructor"))


class JavaScriptOrigins:
    """Class that follows a value back to where it comes from inside one file"""

    def __init__(self, file: "_JavaScriptFile") -> None:
        """Index every way a name of the file receives its value"""

        self.file = file
        self.size = len(file.source.data) + 1
        self.names = Names()
        self.settling = Settling()
        self.calls = sorted(
            file.nodes["call_expression"] + file.nodes["new_expression"], key=lambda node: node.start_byte
        )
        self.call_starts = [node.start_byte for node in self.calls]
        self._index_names()
        self._index_values()

    def _bind(self, name: str, scope: tuple[int, int], kind: BindingKind, node: Node | None = None, key: str | None = None) -> None:
        """Record one way a name receives its value"""

        self.names.add(name, Binding(scope[0], scope[1], kind, node, key))

    def _scope(self, node: Node, wanted: frozenset[str]) -> tuple[int, int]:
        """Return the range of the closest node of the wanted types around a node, or the whole file"""

        current = node.parent
        while current is not None and current.type != "program":
            if current.type in wanted:
                return current.start_byte, current.end_byte
            current = current.parent
        return 0, self.size

    def _index_names(self) -> None:
        """Record imports, functions, classes and parameters"""

        whole = (0, self.size)
        for name in [*self.file.aliases, *self.file.internal]:
            self._bind(name, whole, BindingKind.IMPORT)
        for kind in FUNCTION_NODES:
            for function in self.file.nodes[kind]:
                name = function.child_by_field_name("name")
                if function.type in ("function_declaration", "generator_function_declaration") and name is not None:
                    self._bind(node_text(name), self._scope(function, BLOCK_NODES), BindingKind.FUNCTION, function)
                self._index_parameters(function)
        for definition in self.file.nodes["class_declaration"]:
            name = definition.child_by_field_name("name")
            if name is not None:
                self._bind(node_text(name), self._scope(definition, BLOCK_NODES), BindingKind.CLASS, definition)

    def _index_parameters(self, function: Node) -> None:
        """Record the names the parameters of a function bind, and the fields a TypeScript constructor declares with them"""

        scope = (function.start_byte, function.end_byte)
        for parameter in function_parameters(function):
            pattern = parameter
            default = None
            if parameter.type in PARAMETER_NODES:
                pattern = parameter.child_by_field_name("pattern") or parameter
                default = parameter.child_by_field_name("value")
            for name, _, _, inner in pattern_bindings(pattern):
                self._bind(name, scope, BindingKind.PARAMETER, function)
                for value in (default, inner):
                    if value is not None:
                        self._bind(name, scope, BindingKind.VALUE, value)
                if any(child.type in PROPERTY_MODIFIERS for child in parameter.children):
                    self._bind(f"{THIS}.{name}", self._scope(function, CLASS_NODES), BindingKind.PARAMETER, function)

    def _index_values(self) -> None:
        """Record declared variables, loop variables, caught errors, class fields and assignments"""

        for declarator in self.file.nodes["variable_declarator"]:
            pattern = declarator.child_by_field_name("name")
            value = declarator.child_by_field_name("value")
            wanted = BLOCK_NODES
            if declarator.parent is not None and declarator.parent.type == "variable_declaration":
                wanted = FUNCTION_SET
            scope = self._scope(declarator, wanted)
            if pattern is not None and self._imported(pattern):
                continue
            self._bind_pattern(pattern, value, scope)
        for loop in self.file.nodes["for_in_statement"]:
            left = loop.child_by_field_name("left")
            self._bind_pattern(left, loop.child_by_field_name("right"), (loop.start_byte, loop.end_byte), True)
        for clause in self.file.nodes["catch_clause"]:
            for name, _, _, _ in pattern_bindings(clause.child_by_field_name("parameter")):
                self._bind(name, (clause.start_byte, clause.end_byte), BindingKind.OUTSIDE)
        for kind in CLASS_NODES:
            for definition in self.file.nodes[kind]:
                body = definition.child_by_field_name("body")
                if body is None:
                    continue
                for member in body.named_children:
                    if member.type in FIELD_NODES:
                        name = property_name(member.child_by_field_name("name") or member.child_by_field_name("property"))
                        value = member.child_by_field_name("value")
                        if name is not None and value is not None:
                            scope = (definition.start_byte, definition.end_byte)
                            self._bind(f"{THIS}.{name}", scope, BindingKind.VALUE, value)
        for assignment in self.file.nodes["assignment_expression"]:
            self._index_assignment(assignment)

    def _imported(self, pattern: Node) -> bool:
        """Tell whether every name of a declaration was already read as an import of the file"""

        names = [name for name, _, _, _ in pattern_bindings(pattern)]
        return bool(names) and all(name in self.file.aliases or name in self.file.internal for name in names)

    def _bind_pattern(self, pattern: Node | None, value: Node | None, scope: tuple[int, int], element: bool = False) -> None:
        """Record the names a pattern binds to a value or to one of its parts"""

        for name, key, whole, default in pattern_bindings(pattern):
            if value is not None:
                kind = BindingKind.PART
                if whole and not element:
                    kind = BindingKind.VALUE
                self._bind(name, scope, kind, value, key)
            if default is not None:
                self._bind(name, scope, BindingKind.VALUE, default)

    def _index_assignment(self, assignment: Node) -> None:
        """Record what an assignment gives to a variable, a field or a member"""

        left = assignment.child_by_field_name("left")
        right = assignment.child_by_field_name("right")
        if left is None or right is None:
            return
        if left.type in ("identifier", "object_pattern", "array_pattern"):
            for name, key, whole, _ in pattern_bindings(left):
                kind = BindingKind.PART
                if whole:
                    kind = BindingKind.VALUE
                self._bind(name, self._visible(name, assignment.start_byte), kind, right, key)
        elif left.type == "member_expression":
            target = unwrap(left.child_by_field_name("object"))
            if target is None:
                return
            if target.type == THIS:
                self._bind(node_text(left), self._scope(assignment, CLASS_NODES), BindingKind.VALUE, right)
            elif target.type == "identifier":
                scope = self._visible(node_text(target), assignment.start_byte)
                self._bind(node_text(left), scope, BindingKind.VALUE, right)

    def _visible(self, name: str, offset: int) -> tuple[int, int]:
        """Return the range where a name used at an offset was declared"""

        found = self.named(name, offset)
        if found:
            return found[0].start, found[0].end
        return 0, self.size

    def named(self, name: str, offset: int) -> list[Binding]:
        """Return every way a name receives its value in the innermost scope that holds an offset"""

        return self.names.at(name, offset)

    def rebound(self, name: Node) -> bool:
        """Tell whether a name the call graph follows to a function is a parameter or another value where it is used"""

        for item in self.named(node_text(name), name.start_byte):
            if item.kind is BindingKind.PARAMETER or item.kind is BindingKind.PART:
                return True
            value = unwrap(item.node)
            if item.kind is BindingKind.VALUE and value is not None:
                if value.type not in FUNCTION_SET and value.type not in EMPTY_NODES:
                    return True
        return False

    def visible_functions(self, name: Node) -> list[Node]:
        """Return the functions a name holds in the innermost scope that declares it"""

        found = []
        for item in self.named(node_text(name), name.start_byte):
            value = unwrap(item.node)
            if value is not None and value.type in FUNCTION_SET and item.kind in (BindingKind.FUNCTION, BindingKind.VALUE):
                found.append(value)
        return found

    def of(self, node: Node | None) -> Origin:
        """Return where the value of an expression comes from: the server when nothing is known"""

        current = unwrap(node)
        if current is None:
            return OUTSIDE
        return self.settling.get((VALUE_FACT, current.id), lambda: self._read(current))

    def _read(self, node: Node) -> Origin:
        """Return where the value of one expression comes from, by the type of the expression"""

        kind = node.type
        if kind in DATA_NODES:
            return OUTSIDE
        if kind in ("identifier", "shorthand_property_identifier"):
            return self._name(node)
        if kind == THIS:
            return SERVER
        if kind == "binary_expression":
            operator = node.child_by_field_name("operator")
            if operator is None or node_text(operator) not in LOGICAL_OPERATORS:
                return OUTSIDE
            return self._any(node.named_children)
        if kind == "ternary_expression":
            return self._any([node.child_by_field_name("consequence"), node.child_by_field_name("alternative")])
        if kind == "pair":
            return self.of(node.child_by_field_name("value"))
        if kind in GROUP_NODES:
            return self._any(node.named_children)
        if kind in ASSIGNMENT_NODES:
            return self.of(node.child_by_field_name("right"))
        if kind in FUNCTION_SET:
            if self.code(node).outside:
                return OUTSIDE
            return SERVER
        if kind == "member_expression":
            member = property_name(node.child_by_field_name("property"))
            target = node.child_by_field_name("object")
            if member is not None:
                part = self.part(target, member)
                if part is not None:
                    return part
            return self.of(target)
        if kind == "subscript_expression":
            return self.of(node.child_by_field_name("object"))
        if kind in CALL_NODES:
            return self._result(node)
        return SERVER

    def _any(self, nodes: list[Node] | list[Node | None]) -> Origin:
        """Join the origins of several expressions"""

        found = OUTSIDE
        for child in nodes:
            found = found.join(self.of(child))
        return found

    def _name(self, node: Node) -> Origin:
        """Return where the value of a name comes from"""

        name = node_text(node)
        items = self.named(name, node.start_byte)
        if not items and name not in LANGUAGE_NAMES:
            return UNDECLARED
        found = OUTSIDE
        for item in items:
            found = found.join(self._binding(name, item))
        return found

    def _binding(self, name: str, item: Binding) -> Origin:
        """Return where the value one binding gives comes from"""

        if item.kind is BindingKind.OUTSIDE:
            return OUTSIDE
        if item.kind is BindingKind.IMPORT:
            if name in self.file.internal:
                file, member = self.file.internal[name]
                return Origin(values=frozenset({(file, member or "*")}))
            return OUTSIDE
        if item.kind is BindingKind.PARAMETER and item.node is not None:
            return self._parameter(item.node)
        if item.kind is BindingKind.PART and item.key is not None:
            part = self.part(item.node, item.key)
            if part is not None:
                return part
        if item.kind in (BindingKind.VALUE, BindingKind.PART):
            return self.of(item.node)
        return SERVER

    def _parameter(self, function: Node) -> Origin:
        """Return where the parameters of a function come from: the AI, the call it is given to, or its callers"""

        place = (function.start_byte, function.end_byte)
        if place in self.file.actions:
            return OUTSIDE
        outer = function.parent
        while outer is not None and outer.type == "parenthesized_expression":
            outer = outer.parent
        if outer is None or outer.type != "arguments" or outer.parent is None:
            return Origin(owners=frozenset({place}))
        call = outer.parent
        callee = callee_of(call)
        if callee is None or self._function_target(callee) is not None:
            return SERVER
        found = OUTSIDE
        if callee.type == "member_expression":
            found = self.of(callee.child_by_field_name("object"))
        elif callee.type not in FUNCTION_SET:
            found = self.of(callee)
        for argument in call_arguments(call):
            current = unwrap(argument)
            if current is not None and current.type not in FUNCTION_SET:
                found = found.join(self.of(current))
        return found

    def _result(self, call: Node) -> Origin:
        """Return where the result of a call comes from: a library gives its own values unless it holds code of the server"""

        callee = callee_of(call)
        if callee is None:
            return SERVER
        internal = self.file.required_internal(call)
        if internal is not None:
            return Origin(values=frozenset({(internal[0], internal[1] or "*")}))
        if callee.type in FUNCTION_SET or self._function_target(callee) is not None:
            return SERVER
        found = self.of(callee)
        arguments = call_arguments(call)
        if self._language_container(callee):
            return found.join(self._any(list(arguments)))
        for argument in arguments:
            found = found.join(self.carried(argument))
        return found

    def _language_container(self, callee: Node) -> bool:
        """Tell whether a call builds or reads a container of the language, which gives back what it holds"""

        current: Node | None = callee
        while current is not None and current.type == "member_expression":
            current = unwrap(current.child_by_field_name("object"))
        if current is None or current.type != "identifier":
            return False
        name = node_text(current)
        return name in CONTAINER_CALLS and not self.named(name, current.start_byte)

    def gives_function(self, node: Node | None) -> bool:
        """Tell whether a value written in an object may be code of the server, so that calling this member runs it"""

        current = unwrap(node)
        if current is None:
            return False
        if not self.carried(current).outside:
            return True
        if current.type in CALL_NODES:
            callee = callee_of(current)
            return callee is not None and current.type != "new_expression" and self._function_target(callee) is not None
        return current.type in ("identifier", "member_expression", "shorthand_property_identifier") and not self.of(current).outside

    def carried(self, node: Node | None) -> Origin:
        """Tell which functions of the package an expression given to a library holds, when they run code"""

        current = unwrap(node)
        if current is None or current.type in DATA_NODES:
            return OUTSIDE
        return self.settling.get((CARRIED_FACT, current.id), lambda: self._carried(current))

    def _carried(self, node: Node) -> Origin:
        """Look for functions of the package inside one expression"""

        kind = node.type
        if kind in FUNCTION_SET:
            return self.code(node)
        if kind in ("identifier", "shorthand_property_identifier"):
            return self._carried_name(node)
        if kind == "member_expression":
            target = self._function_target(node)
            if target is None:
                return OUTSIDE
            if target.file is not None:
                return Origin(wrapped=frozenset({(target.file, target.name, self.file.report.path, node.start_byte)}))
            return self._wraps(node)
        found = OUTSIDE
        if kind == "pair":
            return self.carried(node.child_by_field_name("value"))
        if kind in GROUP_NODES:
            for child in node.named_children:
                found = found.join(self.carried(child))
        elif kind in CALL_NODES:
            callee = callee_of(node)
            if callee is not None and callee.type == "member_expression":
                receiver = unwrap(callee.child_by_field_name("object"))
                if receiver is not None and receiver.type in CALL_NODES:
                    found = self.carried(receiver)
            for child in call_arguments(node):
                found = found.join(self.carried(child))
        return found

    def _carried_name(self, node: Node) -> Origin:
        """Look for functions of the package behind a name"""

        name = node_text(node)
        found = OUTSIDE
        for item in self.named(name, node.start_byte):
            value = unwrap(item.node)
            if item.kind is BindingKind.IMPORT and name in self.file.internal:
                file, member = self.file.internal[name]
                if member is not None:
                    place = (file, member, self.file.report.path, node.start_byte)
                    found = found.join(Origin(wrapped=frozenset({place})))
            elif item.kind in (BindingKind.FUNCTION, BindingKind.VALUE) and value is not None:
                if value.type in FUNCTION_SET or value.type in ("object", "array"):
                    found = found.join(self.carried(value))
        return found

    def _wraps(self, node: Node) -> Origin:
        """Return the origin of a library object given code of the package at this place"""

        return Origin(wraps=frozenset({(self.file.report.path, node.start_byte)}))

    def _function_target(self, node: Node) -> RawCall | None:
        """Return the package function an expression names, leaving out the fields of a class that hold a value"""

        target = self.file.call_target(node, node.start_byte)
        if target is not None and target.file is None and target.name not in self.file.function_names:
            return None
        return target

    def code(self, function: Node) -> Origin:
        """Return nothing when a function reaches no capability and calls only the language, a library or its own arguments"""

        return self.settling.get((CODE_FACT, function.id), lambda: self._code(function))

    def _code(self, function: Node) -> Origin:
        """Look at the findings and the calls inside a function"""

        start, end = function.start_byte, function.end_byte
        if any(start <= finding.offset < end for finding in self.file.report.findings):
            return self._wraps(function)
        for index in range(bisect_left(self.call_starts, start), len(self.calls)):
            call = self.calls[index]
            if call.start_byte >= end:
                break
            callee = callee_of(call)
            if callee is None or self._function_target(callee) is not None:
                return self._wraps(function)
            for argument in map(unwrap, call_arguments(call)):
                if argument is not None and self._function_target(argument) is not None:
                    return self._wraps(function)
            if callee.type == "member_expression":
                callee = callee.child_by_field_name("object")
            found = self.of(callee)
            inner = all(start <= first and last <= end for first, last in found.owners)
            if found.server or found.wraps or found.values or found.wrapped or not inner:
                return self._wraps(function)
        return OUTSIDE

    def part(self, target: Node | None, member: str) -> Origin | None:
        """Return where one member of an object comes from, when the object or the member is written in the file"""

        current = unwrap(target)
        if current is None:
            return None
        if current.type in ("identifier", THIS):
            found = [
                self._binding(member, item)
                for item in self.named(f"{node_text(current)}.{member}", current.start_byte)
            ]
            if found:
                joined = OUTSIDE
                for origin in found:
                    joined = joined.join(origin)
                return joined
        if current.type == THIS:
            return OUTSIDE
        if current.type == "identifier":
            named = self.named(node_text(current), current.start_byte)
            if len(named) != 1 or named[0].kind is not BindingKind.VALUE:
                return None
            current = unwrap(named[0].node)
        if current is None or current.type != "object":
            return None
        spread = OUTSIDE
        for child in current.named_children:
            if child.type == "spread_element":
                spread = spread.join(self.of(child))
            elif child.type == "pair" and property_name(child.child_by_field_name("key")) == member:
                return self.of(child.child_by_field_name("value"))
            elif child.type == "shorthand_property_identifier" and node_text(child) == member:
                return self.of(child)
            elif child.type == OBJECT_MEMBER_FUNCTION and property_name(child.child_by_field_name("name")) == member:
                return self.of(child)
        return spread

    def _export(self, statement: Node, found: dict[str, Origin]) -> None:
        """Add the values of one export statement: a default value, a renamed value, or what a library gives"""

        source = statement.child_by_field_name("source")
        value = unwrap(statement.child_by_field_name("value"))
        if value is not None and value.type not in ("identifier", *FUNCTION_NODES):
            found[DEFAULT_EXPORT] = self.of(value)
        if source is not None and self.file.internal_file(property_name(source) or "") is not None:
            return
        for clause in statement.named_children:
            if clause.type != "export_clause":
                continue
            for specifier in clause.named_children:
                name = specifier.child_by_field_name("name")
                label = property_name(specifier.child_by_field_name("alias")) or property_name(name)
                if name is None or label is None:
                    continue
                if source is not None:
                    found[label] = OUTSIDE
                elif label != node_text(name):
                    found[label] = self.of(name)

    def exports(self) -> dict[str, Origin]:
        """Return where each value of the module comes from: its variables, its exports, and the fields of its classes"""

        found: dict[str, Origin] = {}
        labels = {
            (definition.start_byte, definition.end_byte): class_name(definition)
            for kind in CLASS_NODES
            for definition in self.file.nodes[kind]
        }
        for name, item in self.names.all():
            key = self._exported_name(name, item, labels)
            if key is not None:
                found[key] = found.get(key, OUTSIDE).join(self._binding(name, item))
        for statement in self.file.nodes["export_statement"]:
            self._export(statement, found)
        return found

    def _exported_name(self, name: str, item: Binding, labels: dict[tuple[int, int], str | None]) -> str | None:
        """Return the name other files give a value: a variable, exports.name, or Class.field"""

        if name.startswith(f"{THIS}."):
            owner = labels.get((item.start, item.end))
            if owner is None:
                return None
            return f"{owner}.{name.partition('.')[2]}"
        if (item.start, item.end) != (0, self.size) or item.kind in (BindingKind.FUNCTION, BindingKind.CLASS):
            return None
        if name == MODULE_EXPORTS:
            return DEFAULT_EXPORT
        for prefix in (f"{MODULE_EXPORTS}.", "exports."):
            if name.startswith(prefix):
                return name.removeprefix(prefix)
        if "." in name:
            return None
        return name
