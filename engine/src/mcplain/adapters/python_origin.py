"""Tells where a Python value comes from: a library, the language, a caller, or the code of the server"""

import builtins
from bisect import bisect_left
from collections.abc import Iterator
from typing import TYPE_CHECKING

from tree_sitter import Node

from mcplain.adapters.common import node_text
from mcplain.adapters.python_syntax import dotted_parts
from mcplain.adapters.report import OUTSIDE, SERVER, UNDECLARED, Origin, RawCall
from mcplain.adapters.scopes import Binding, BindingKind, Names
from mcplain.adapters.settling import Settling

if TYPE_CHECKING:
    from mcplain.adapters.python import _PythonFile

VALUE_FACT = "value"
CARRIED_FACT = "carried"
CODE_FACT = "code"
BUILTIN_NAMES: frozenset[str] = frozenset(dir(builtins)) | {"__file__", "__path__"}
SELF_NAMES: frozenset[str] = frozenset({"self", "cls"})
FUNCTION_NODES: frozenset[str] = frozenset({"function_definition", "lambda"})
REFERENCES: frozenset[str] = frozenset({"identifier", "attribute"})
DATA_NODES: frozenset[str] = frozenset(
    {
        "string",
        "concatenated_string",
        "integer",
        "float",
        "true",
        "false",
        "none",
        "ellipsis",
        "comparison_operator",
        "not_operator",
        "unary_operator",
        "comment",
        "slice",
        "yield",
    }
)
EMPTY_NODES: frozenset[str] = frozenset({"none", "true", "false", "integer", "float", "string"})
GROUP_NODES: frozenset[str] = frozenset(
    {
        "list",
        "tuple",
        "set",
        "dictionary",
        "expression_list",
        "parenthesized_expression",
        "await",
        "list_splat",
        "dictionary_splat",
        "binary_operator",
        "boolean_operator",
        "conditional_expression",
    }
)
COMPREHENSION_NODES: frozenset[str] = frozenset(
    {"list_comprehension", "set_comprehension", "dictionary_comprehension", "generator_expression"}
)
LOOP_NODES: frozenset[str] = frozenset({"for_statement", "for_in_clause"})
PATTERN_NODES: frozenset[str] = frozenset(
    {"pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern", "tuple", "list", "as_pattern_target"}
)
CONTAINER_CALLS: frozenset[str] = frozenset(
    {
        "dict",
        "enumerate",
        "filter",
        "getattr",
        "iter",
        "list",
        "map",
        "max",
        "min",
        "next",
        "reversed",
        "set",
        "sorted",
        "tuple",
        "vars",
        "zip",
    }
)


def pattern_names(pattern: Node | None, whole: bool = True) -> Iterator[tuple[str, bool]]:
    """Yield each name or field a target binds, and whether it takes the whole value"""

    if pattern is None:
        return
    if pattern.type in REFERENCES:
        yield node_text(pattern), whole
        return
    if pattern.type in PATTERN_NODES:
        single = pattern.type == "as_pattern_target"
        for child in pattern.named_children:
            yield from pattern_names(child, whole and single)


def parameter_names(function: Node) -> list[tuple[str, Node | None]]:
    """Return the parameters of a function or a lambda, each with its default value"""

    found: list[tuple[str, Node | None]] = []
    parameters = function.child_by_field_name("parameters")
    if parameters is None:
        return found
    for child in parameters.named_children:
        name: Node | None = child
        if child.type in ("default_parameter", "typed_default_parameter"):
            name = child.child_by_field_name("name")
        while name is not None and name.type in ("typed_parameter", "list_splat_pattern", "dictionary_splat_pattern"):
            name = next(iter(name.named_children), None)
        if name is not None and name.type == "identifier":
            found.append((node_text(name), child.child_by_field_name("value")))
    return found


class PythonOrigins:
    """Class that follows a value back to where it comes from inside one file"""

    def __init__(self, file: "_PythonFile") -> None:
        """Index every way a name of the file receives its value"""

        self.file = file
        self.size = len(file.source.data) + 1
        self.names = Names()
        self.settling = Settling()
        self.calls = file.nodes["call"]
        self.call_starts = [node.start_byte for node in self.calls]
        self._index_names()
        self._index_values()

    def _bind(self, name: str, scope: tuple[int, int], kind: BindingKind, node: Node | None = None) -> None:
        """Record one way a name receives its value"""

        self.names.add(name, Binding(scope[0], scope[1], kind, node))

    def _scope(self, node: Node, wanted: frozenset[str] = FUNCTION_NODES) -> tuple[int, int]:
        """Return the range of the closest node of the wanted types around a node, or the whole file"""

        current = node.parent
        while current is not None:
            if current.type in wanted:
                return current.start_byte, current.end_byte
            current = current.parent
        return 0, self.size

    def _class_body(self, node: Node) -> Node | None:
        """Return the class whose body directly holds a statement or a definition"""

        current = node.parent
        while current is not None and current.type not in FUNCTION_NODES:
            if current.type == "class_definition":
                return current
            current = current.parent
        return None

    def _index_names(self) -> None:
        """Record imports, functions, classes and parameters"""

        for name in self.file.aliases:
            self._bind(name, (0, self.size), BindingKind.IMPORT)
        for definition in self.file.nodes["function_definition"]:
            name = definition.child_by_field_name("name")
            if name is not None and self._class_body(definition) is None:
                self._bind(node_text(name), self._scope(definition), BindingKind.FUNCTION, definition)
        for definition in self.file.nodes["class_definition"]:
            name = definition.child_by_field_name("name")
            if name is not None:
                self._bind(node_text(name), self._scope(definition), BindingKind.CLASS, definition)
        for function in self.file.nodes["function_definition"] + self.file.nodes["lambda"]:
            scope = (function.start_byte, function.end_byte)
            for name, default in parameter_names(function):
                self._bind(name, scope, BindingKind.PARAMETER, function)
                if default is not None:
                    self._bind(name, scope, BindingKind.VALUE, default)

    def _index_values(self) -> None:
        """Record assignments, loop variables and the names given by with, except and :="""

        for assignment in self.file.nodes["assignment"]:
            self._assign(assignment, assignment.child_by_field_name("left"), assignment.child_by_field_name("right"))
        for named in self.file.nodes["named_expression"]:
            self._assign(named, named.child_by_field_name("name"), named.child_by_field_name("value"))
        for kind in LOOP_NODES:
            for loop in self.file.nodes[kind]:
                self._assign(loop, loop.child_by_field_name("left"), loop.child_by_field_name("right"), True)
        for pattern in self.file.nodes["as_pattern"]:
            value = next(iter(pattern.named_children), None)
            target = pattern.child_by_field_name("alias")
            if pattern.parent is not None and pattern.parent.type in ("except_clause", "except_group_clause"):
                for name, _ in pattern_names(target):
                    self._bind(name, self._scope(pattern), BindingKind.OUTSIDE)
            else:
                self._assign(pattern, target, value)

    def _assign(self, node: Node, target: Node | None, value: Node | None, element: bool = False) -> None:
        """Record what a statement gives to names and fields"""

        if value is None:
            return
        for name, whole in pattern_names(target):
            kind = BindingKind.PART
            if whole and not element:
                kind = BindingKind.VALUE
            head, _, rest = name.partition(".")
            owner = self._class_body(node)
            if rest and head in SELF_NAMES:
                self._bind(f"self.{rest}", self._scope(node, frozenset({"class_definition"})), kind, value)
            elif rest:
                self._bind(name, self._declared(head, node.start_byte), kind, value)
            elif owner is not None:
                self._bind(f"self.{name}", (owner.start_byte, owner.end_byte), kind, value)
            else:
                self._bind(name, self._scope(node), kind, value)

    def _declared(self, name: str, offset: int) -> tuple[int, int]:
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
            if item.kind in (BindingKind.PARAMETER, BindingKind.PART):
                return True
            if item.kind is BindingKind.VALUE and item.node is not None and item.node.type not in EMPTY_NODES:
                return True
        return False

    def visible_functions(self, name: Node) -> list[Node]:
        """Return the functions a name holds in the innermost scope that declares it, without the typing overloads"""

        found = []
        for item in self.named(node_text(name), name.start_byte):
            if item.kind is not BindingKind.FUNCTION or item.node is None:
                continue
            parent = item.node.parent
            if parent is None or parent.type != "decorated_definition" or not self.file.is_overload(parent):
                found.append(item.node)
        return found

    def of(self, node: Node | None) -> Origin:
        """Return where the value of an expression comes from: the server when nothing is known"""

        if node is None:
            return OUTSIDE
        return self.settling.get((VALUE_FACT, node.id), lambda: self._read(node))

    def _any(self, nodes: list[Node]) -> Origin:
        """Join the origins of several expressions"""

        found = OUTSIDE
        for child in nodes:
            found = found.join(self.of(child))
        return found

    def _read(self, node: Node) -> Origin:
        """Return where the value of one expression comes from, by the type of the expression"""

        kind = node.type
        if kind in DATA_NODES:
            return OUTSIDE
        if kind == "identifier":
            return self._name(node)
        if kind == "attribute":
            return self._attribute(node)
        if kind == "pair":
            return self.of(node.child_by_field_name("value"))
        if kind in GROUP_NODES:
            return self._any(list(node.named_children))
        if kind in COMPREHENSION_NODES:
            return self.of(node.child_by_field_name("body"))
        if kind == "named_expression":
            return self.of(node.child_by_field_name("value"))
        if kind == "keyword_argument":
            return self.of(node.child_by_field_name("value"))
        if kind == "subscript":
            return self.of(node.child_by_field_name("value"))
        if kind in FUNCTION_NODES:
            if self.code(node).outside:
                return OUTSIDE
            return SERVER
        if kind == "call":
            return self._result(node)
        return SERVER

    def _imported(self, parts: list[str]) -> Origin | None:
        """Return where a dotted name read from an import comes from, or None when its head is not imported"""

        if parts[0] not in self.file.aliases:
            return None
        qualified, _ = self.file.resolve(parts)
        target = self.file.internal_target(qualified)
        if target is None:
            return OUTSIDE
        file, member = target
        if member is None:
            return Origin(values=frozenset({(file, "*")}))
        return Origin(values=frozenset({(file, member.split(".")[0])}))

    def _name(self, node: Node) -> Origin:
        """Return where the value of a name comes from"""

        name = node_text(node)
        items = self.named(name, node.start_byte)
        if not items:
            if name in SELF_NAMES:
                return SERVER
            if name in BUILTIN_NAMES or self.file.library_stars:
                return OUTSIDE
            if not self.file.star_files:
                return UNDECLARED
            return Origin(values=frozenset((file, name) for file in self.file.star_files))
        found = OUTSIDE
        for item in items:
            found = found.join(self._binding(name, item))
        return found

    def _binding(self, name: str, item: Binding) -> Origin:
        """Return where the value one binding gives comes from"""

        if item.kind is BindingKind.OUTSIDE:
            return OUTSIDE
        if item.kind is BindingKind.IMPORT:
            return self._imported([name]) or OUTSIDE
        if item.kind is BindingKind.PARAMETER and item.node is not None:
            if name in SELF_NAMES:
                return SERVER
            return self._parameter(item.node)
        if item.kind in (BindingKind.VALUE, BindingKind.PART):
            return self.of(item.node)
        return SERVER

    def _attribute(self, node: Node) -> Origin:
        """Return where a member of an object comes from"""

        part = self.part(node)
        if part is not None:
            return part
        parts = dotted_parts(node)
        if parts and not self._local(parts[0], node):
            imported = self._imported(parts)
            if imported is not None:
                return imported
        return self.of(node.child_by_field_name("object"))

    def _local(self, name: str, node: Node) -> bool:
        """Tell whether a name is bound by something other than an import where it is used"""

        return any(item.kind is not BindingKind.IMPORT for item in self.named(name, node.start_byte))

    def _parameter(self, function: Node) -> Origin:
        """Return where the parameters of a function come from: the AI, the call a lambda is given to, or its callers"""

        place = (function.start_byte, function.end_byte)
        if place in self.file.actions:
            return OUTSIDE
        outer = function.parent
        if outer is not None and outer.type == "keyword_argument":
            outer = outer.parent
        if function.type != "lambda" or outer is None or outer.type != "argument_list" or outer.parent is None:
            return Origin(owners=frozenset({place}))
        call = outer.parent
        callee = call.child_by_field_name("function")
        if callee is None or self.function_target(callee) is not None:
            return SERVER
        found = self.of(callee)
        if callee.type == "attribute":
            found = self.of(callee.child_by_field_name("object"))
        for argument in self._arguments(call):
            if argument.type not in FUNCTION_NODES:
                found = found.join(self.of(argument))
        return found

    def _arguments(self, call: Node) -> list[Node]:
        """Return every value given to a call, starred ones included"""

        arguments = call.child_by_field_name("arguments")
        if arguments is None:
            return []
        if arguments.type != "argument_list":
            return [arguments]
        found = []
        for child in arguments.named_children:
            value: Node | None = child
            if child.type == "keyword_argument":
                value = child.child_by_field_name("value")
            if value is not None and value.type != "comment":
                found.append(value)
        return found

    def function_target(self, node: Node) -> RawCall | None:
        """Return the package function an expression names, leaving out the fields of a class that hold a value"""

        target = self.file.call_target(node, node.start_byte)
        if target is not None and target.file is None and target.name not in self.file.function_names:
            return None
        return target

    def _result(self, call: Node) -> Origin:
        """Return where the result of a call comes from: a library gives its own values unless it holds code of the server"""

        callee = call.child_by_field_name("function")
        if callee is None:
            return SERVER
        if callee.type == "identifier" and node_text(callee) in CONTAINER_CALLS:
            if not self.named(node_text(callee), callee.start_byte):
                return self._any(self._arguments(call))
        if callee.type == "identifier" and node_text(callee) in self.file.classes:
            return SERVER
        target = self.function_target(callee)
        if target is not None and target.file is None:
            return SERVER
        if callee.type == "attribute" and self.part(callee) is None:
            found = self._attribute(callee)
        else:
            found = self.of(callee)
        for argument in self._arguments(call):
            found = found.join(self.carried(argument))
        return found

    def gives_function(self, node: Node | None) -> bool:
        """Tell whether a value given under a name may be code of the server, so that calling this member runs it"""

        if node is None:
            return False
        if not self.carried(node).outside:
            return True
        if node.type == "call":
            callee = node.child_by_field_name("function")
            return callee is not None and self.function_target(callee) is not None
        return node.type in REFERENCES and not self.of(node).outside

    def carried(self, node: Node | None) -> Origin:
        """Tell which functions of the package an expression given to a library holds, when they run code"""

        if node is None or node.type in DATA_NODES:
            return OUTSIDE
        return self.settling.get((CARRIED_FACT, node.id), lambda: self._carried(node))

    def _carried(self, node: Node) -> Origin:
        """Look for functions of the package inside one expression"""

        kind = node.type
        found = OUTSIDE
        if kind in FUNCTION_NODES:
            return self.code(node)
        if kind in REFERENCES:
            if kind == "identifier":
                items = self.named(node_text(node), node.start_byte)
                for item in items:
                    if item.kind is BindingKind.FUNCTION and item.node is not None:
                        found = found.join(self.code(item.node))
                    elif item.kind is BindingKind.VALUE and item.node is not None and item.node.type in GROUP_NODES:
                        found = found.join(self.carried(item.node))
                if items and any(item.kind is not BindingKind.IMPORT for item in items):
                    return found
            target = self.function_target(node)
            if target is None:
                return found
            if target.file is not None:
                return Origin(wrapped=frozenset({(target.file, target.name, self.file.report.path, node.start_byte)}))
            return self._wraps(node)
        if kind == "pair":
            return self.carried(node.child_by_field_name("value"))
        if kind in GROUP_NODES:
            for child in node.named_children:
                found = found.join(self.carried(child))
        elif kind == "call":
            for child in self._arguments(node):
                found = found.join(self.carried(child))
        return found

    def _wraps(self, node: Node) -> Origin:
        """Return the origin of a library object given code of the package at this place"""

        return Origin(wraps=frozenset({(self.file.report.path, node.start_byte)}))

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
            callee = call.child_by_field_name("function")
            if callee is None or self.function_target(callee) is not None:
                return self._wraps(function)
            if any(item.type in REFERENCES and self.function_target(item) is not None for item in self._arguments(call)):
                return self._wraps(function)
            if callee.type == "attribute":
                callee = callee.child_by_field_name("object")
            found = self.of(callee)
            inner = all(start <= first and last <= end for first, last in found.owners)
            if found.server or found.values or found.wraps or found.wrapped or not inner:
                return self._wraps(function)
        return OUTSIDE

    def part(self, node: Node) -> Origin | None:
        """Return where a field written in the file comes from, like self.action, or None when nothing gives it a value"""

        parts = dotted_parts(node)
        if not parts or len(parts) != 2:
            return None
        name = ".".join(parts)
        if parts[0] in SELF_NAMES:
            name = f"self.{parts[1]}"
        items = self.named(name, node.start_byte)
        if not items:
            if parts[0] in SELF_NAMES:
                return OUTSIDE
            return None
        found = OUTSIDE
        for item in items:
            found = found.join(self._binding(name, item))
        return found

    def exports(self) -> dict[str, Origin]:
        """Return where each value of the module comes from: its variables, what it imports, and the fields of its classes"""

        labels: dict[tuple[int, int], str] = {}
        for definition in self.file.nodes["class_definition"]:
            name = definition.child_by_field_name("name")
            if name is not None:
                labels[(definition.start_byte, definition.end_byte)] = node_text(name)
        found: dict[str, Origin] = {}
        for name, item in self.names.all():
            head, _, rest = name.partition(".")
            key = name
            if rest:
                owner = labels.get((item.start, item.end))
                if head not in SELF_NAMES or owner is None:
                    continue
                key = f"{owner}.{rest}"
            elif (item.start, item.end) != (0, self.size) or item.kind in (BindingKind.FUNCTION, BindingKind.CLASS):
                continue
            found[key] = found.get(key, OUTSIDE).join(self._binding(name, item))
        return found

