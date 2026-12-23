"""Finds the JavaScript code that adds tools in a way MCPlain cannot read, so that the report never stays silent about it"""

from typing import TYPE_CHECKING

from tree_sitter import Node

from mcplain.adapters.common import dynamic_text, node_text
from mcplain.adapters.javascript_origin import FUNCTION_SET, callee_of
from mcplain.adapters.javascript_syntax import call_arguments, method_name, property_name, unwrap
from mcplain.adapters.report import RawGap, RawTool
from mcplain.adapters.scopes import BindingKind
from mcplain.models import DeclarationKind, TrackingGap

if TYPE_CHECKING:
    from mcplain.adapters.javascript import _JavaScriptFile

TOOL_METHOD = "tool"
REGISTERING_METHODS: frozenset[str] = frozenset({"registerTool", "addTool", "addTools", "registerToolTask"})
REGISTERING_FUNCTIONS: frozenset[str] = frozenset({"registerAppTool", "proxyServer"})
TOOL_DECORATORS: frozenset[str] = frozenset({"Tool", "tool", "McpTool", "mcpTool", "MCPTool"})
SDK_PREFIX = "@modelcontextprotocol/"
SDK_ROOTS: tuple[str, ...] = (SDK_PREFIX, "fastmcp", "tmcp", "mcp-framework")
SERVER_CLASSES: frozenset[str] = frozenset({"McpServer", "Server", "FastMCP", "MCPServer"})
FALLBACK_FIELD = "fallbackRequestHandler"
TOOLS_KEY = "tools"
REDIRECTING_METHODS: frozenset[str] = frozenset({"bind", "call", "apply"})
SAME_LIST_METHODS: frozenset[str] = frozenset({"filter", "slice", "sort", "toSorted", "reverse", "concat"})
GROWING_METHODS: frozenset[str] = frozenset({"push", "unshift", "splice"})
CHECKING_NODES: frozenset[str] = frozenset({"unary_expression", "binary_expression"})
MAX_LIST_DEPTH = 5


class JavaScriptRegistrations:
    """Class that records one unreadable tool for each registration the adapter saw but could not read"""

    def __init__(self, file: "_JavaScriptFile", read: set[int]) -> None:
        """Keep the file, and the calls already read as tools"""

        self.file = file
        self.read = read
        self.places: set[int] = set()

    def find(self) -> None:
        """Look at every form that adds tools: calls, kept methods, decorators, fields and tools/list answers"""

        for call in self.file.nodes["call_expression"]:
            if call.id not in self.read:
                self._call(call)
        for member in self.file.nodes["member_expression"]:
            self._reference(member)
        for declarator in self.file.nodes["variable_declarator"]:
            self._taken_methods(declarator)
        for decorator in self.file.nodes["decorator"]:
            self._decorator(decorator)
        for assignment in self.file.nodes["assignment_expression"]:
            left = assignment.child_by_field_name("left")
            if left is not None and method_name(left) == FALLBACK_FIELD:
                self.add(assignment)
        for handler in self.file.list_handlers:
            self._listing(handler)

    def add(self, node: Node) -> None:
        """Record a tool that cannot be read, with a gap where it is registered"""

        if node.start_byte in self.places:
            return
        self.places.add(node.start_byte)
        self.file.report.tools.append(
            RawTool(
                name="",
                name_is_dynamic=True,
                description=dynamic_text(),
                offset=node.start_byte,
                declaration=DeclarationKind.SERVER_TOOL,
                parameters_are_dynamic=True,
                missing=RawGap(node.start_byte, TrackingGap.UNRESOLVED_CALL),
                unreadable=True,
            )
        )

    def _library(self, node: Node | None) -> str | None:
        """Return the full name of a library member an expression names, or None"""

        found = self.file.resolve(node)
        if found is None or not found[1]:
            return None
        return found[0]

    def is_server(self, node: Node | None, depth: int = 0) -> bool:
        """Tell whether an expression is a server object of an MCP library"""

        current = unwrap(node)
        if current is None or depth > MAX_LIST_DEPTH:
            return False
        if current.type == "new_expression":
            library = self._library(callee_of(current))
            return library is not None and library.startswith(SDK_ROOTS) and library.rsplit(".", 1)[-1] in SERVER_CLASSES
        if current.type not in ("identifier", "member_expression"):
            return False
        for item in self.file.origins.named(node_text(current), current.start_byte):
            if item.kind is BindingKind.VALUE and self.is_server(item.node, depth + 1):
                return True
            if item.kind is BindingKind.PARAMETER and item.node is not None:
                if self._typed_server(item.node, node_text(current).rsplit(".", 1)[-1]):
                    return True
        return False

    def _typed_server(self, function: Node, name: str) -> bool:
        """Tell whether a parameter is written with the type of a server"""

        parameters = function.child_by_field_name("parameters")
        if parameters is None:
            return False
        for parameter in parameters.named_children:
            pattern = parameter.child_by_field_name("pattern")
            annotation = parameter.child_by_field_name("type")
            if pattern is None or annotation is None or node_text(pattern) != name:
                continue
            return node_text(annotation).lstrip(": ").split("<")[0].strip() in SERVER_CLASSES
        return False

    def _call(self, call: Node) -> None:
        """Record a registration call whose arguments were not read, and a call that gives the server to a library"""

        callee = callee_of(call)
        arguments = call_arguments(call)
        if callee is None or not arguments:
            return
        method = method_name(callee)
        if method == TOOL_METHOD or method in REGISTERING_METHODS:
            config = self.file.as_object(arguments[0])
            if config is None or config.id not in self.file.seen_objects:
                self.add(call)
            return
        if callee.type == "subscript_expression" and method is None:
            if self.is_server(callee.child_by_field_name("object")):
                self.add(call)
            return
        if callee.type == "identifier" and node_text(callee) in REGISTERING_METHODS:
            kinds = {item.kind for item in self.file.origins.named(node_text(callee), callee.start_byte)}
            if kinds & {BindingKind.PARAMETER, BindingKind.PART}:
                self.add(call)
            return
        library = self._library(callee)
        if library is None:
            return
        if library.rsplit(".", 1)[-1] in REGISTERING_FUNCTIONS:
            self.add(call)
        elif not library.startswith(SDK_PREFIX) and any(self._gives_server(argument) for argument in arguments):
            self.add(call)

    def _gives_server(self, argument: Node) -> bool:
        """Tell whether an argument is a server, or an object that holds one"""

        current = unwrap(argument)
        if current is None or current.type != "object":
            return self.is_server(current)
        for child in current.named_children:
            value = child
            if child.type == "pair":
                value = child.child_by_field_name("value") or child
            if child.type == "shorthand_property_identifier":
                named = self.file.origins.named(node_text(child), child.start_byte)
                if any(item.kind is BindingKind.VALUE and self.is_server(item.node) for item in named):
                    return True
            elif self.is_server(value):
                return True
        return False

    def _own_method(self, member: Node, name: str) -> bool:
        """Tell whether this.name is a method of the class around it"""

        target = member.child_by_field_name("object")
        if target is None or target.type != "this":
            return False
        reference = self.file.call_target(member, member.start_byte)
        return reference is not None and reference.name in self.file.function_names

    def _reference(self, member: Node) -> None:
        """Record a registration method that is kept, bound or passed instead of being called"""

        name = property_name(member.child_by_field_name("property"))
        if name != TOOL_METHOD and name not in REGISTERING_METHODS:
            return
        parent = member.parent
        child = member
        while parent is not None and parent.type in ("parenthesized_expression", "as_expression", "non_null_expression"):
            child = parent
            parent = parent.parent
        if parent is None or parent.type in CHECKING_NODES or self._own_method(member, name):
            return
        if parent.type == "call_expression" and parent.child_by_field_name("function") == child:
            return
        target = member.child_by_field_name("object")
        redirected = parent.type == "member_expression" and method_name(parent) in REDIRECTING_METHODS
        if parent.type == "member_expression" and not redirected:
            return
        if parent.type == "assignment_expression" and parent.child_by_field_name("left") == child:
            if self.is_server(target) and not self.places:
                self.add(member)
            return
        if name != TOOL_METHOD or redirected or self.is_server(target):
            self.add(member)
        elif parent.type == "variable_declarator":
            label = parent.child_by_field_name("name")
            if label is not None and self._called_like_a_registration(node_text(label)):
                self.add(member)

    def _called_like_a_registration(self, name: str) -> bool:
        """Tell whether a name is called with a text first, then something else, like tool("add", ...)"""

        for call in self.file.nodes["call_expression"]:
            callee = callee_of(call)
            if callee is None or callee.type != "identifier" or node_text(callee) != name:
                continue
            arguments = call_arguments(call)
            if len(arguments) >= 2 and not self.file.static_text(arguments[0]).dynamic:
                return True
        return False

    def _taken_methods(self, declarator: Node) -> None:
        """Record a registration method taken out of a server, like const { registerTool } = server"""

        pattern = declarator.child_by_field_name("name")
        value = declarator.child_by_field_name("value")
        if pattern is None or value is None or pattern.type != "object_pattern":
            return
        if self.file.required_internal(value) is not None or self._library(unwrap(value)) is not None:
            return
        for child in pattern.named_children:
            name = node_text(child)
            label = name
            if child.type == "pair_pattern":
                name = property_name(child.child_by_field_name("key")) or ""
                target = child.child_by_field_name("value")
                if target is not None:
                    label = node_text(target)
            if name in REGISTERING_METHODS:
                self.add(child)
            elif name == TOOL_METHOD and (self.is_server(value) or self._called_like_a_registration(label)):
                self.add(child)

    def _decorator(self, decorator: Node) -> None:
        """Record a tool declared by a decorator, like @Tool({ name: "add" })"""

        if not decorator.named_children:
            return
        callee: Node | None = unwrap(decorator.named_children[0])
        if callee is not None and callee.type == "call_expression":
            callee = callee_of(callee)
        if callee is None:
            return
        name = (self._library(callee) or node_text(callee)).rsplit(".", 1)[-1]
        if name in TOOL_DECORATORS:
            self.add(decorator)

    def _listing(self, handler: Node) -> None:
        """Record a tools/list answer that holds something other than the tools read in this file"""

        functions = self._handler_functions(handler)
        if not functions:
            self.add(handler)
            return
        for function in functions:
            answers = self._answers(function)
            unknown = [place for place in (self._unread(answer, 0) for answer in answers) if place is not None]
            if unknown:
                self.add(unknown[0])
            elif not answers:
                self.add(handler)

    def _handler_functions(self, handler: Node) -> list[Node]:
        """Return the functions a tools/list handler names in this file"""

        current = unwrap(handler)
        if current is None:
            return []
        if current.type in FUNCTION_SET:
            return [current]
        if current.type != "identifier":
            return []
        named = self.file.functions.get(node_text(current))
        if named is not None:
            return [named]
        return []

    def _answers(self, function: Node) -> list[Node]:
        """Return the values given under the key tools inside a tools/list handler"""

        found = []
        for literal in self.file.nodes["object"]:
            if not function.start_byte <= literal.start_byte < function.end_byte:
                continue
            for child in literal.named_children:
                if child.type == "pair" and property_name(child.child_by_field_name("key")) == TOOLS_KEY:
                    value = child.child_by_field_name("value")
                    if value is not None:
                        found.append(value)
                elif child.type == "shorthand_property_identifier" and node_text(child) == TOOLS_KEY:
                    found.append(child)
        return found

    def _unread(self, node: Node | None, depth: int) -> Node | None:
        """Return the first part of a tool list that was not read as a tool, or None"""

        current = unwrap(node)
        if current is None or depth > MAX_LIST_DEPTH:
            return node
        if current.type == "object":
            if current.id in self.file.seen_objects or not current.named_children:
                return None
            return current
        if current.type in ("array", "spread_element", "await_expression"):
            for child in current.named_children:
                if child.type == "comment":
                    continue
                place = self._unread(child, depth + 1)
                if place is not None:
                    return place
            return None
        if current.type in ("identifier", "shorthand_property_identifier"):
            return self._unread_name(current, depth)
        if current.type == "call_expression":
            return self._unread_call(current, depth)
        return current

    def _unread_name(self, name: Node, depth: int) -> Node | None:
        """Look at every value a named list receives, and at everything added to it"""

        text = node_text(name)
        items = self.file.origins.named(text, name.start_byte)
        if not items:
            return name
        for item in items:
            if item.kind is not BindingKind.VALUE or self._unread(item.node, depth + 1) is not None:
                return name
        for call in self.file.nodes["call_expression"]:
            callee = callee_of(call)
            if callee is None or callee.type != "member_expression" or method_name(callee) not in GROWING_METHODS:
                continue
            target = callee.child_by_field_name("object")
            if target is None or node_text(target) != text:
                continue
            for argument in call_arguments(call):
                if argument.type != "number" and self._unread(argument, depth + 1) is not None:
                    return argument
        return None

    def _unread_call(self, call: Node, depth: int) -> Node | None:
        """Look through the calls that keep a list as it is, and those that write a tool object for each entry"""

        callee = callee_of(call)
        method = method_name(callee)
        if callee is not None and method in SAME_LIST_METHODS:
            place = self._unread(callee.child_by_field_name("object"), depth + 1)
            if place is None and method == "concat":
                for argument in call_arguments(call):
                    place = place or self._unread(argument, depth + 1)
            return place
        if method == "map" and any(
            literal.id in self.file.seen_objects and call.start_byte <= literal.start_byte < call.end_byte
            for literal in self.file.nodes["object"]
        ):
            return None
        return call
