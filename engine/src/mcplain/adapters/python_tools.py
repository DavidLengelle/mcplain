"""Finds the Python code that adds tools in a way MCPlain cannot read, so that the report never stays silent about it"""

from typing import TYPE_CHECKING

from tree_sitter import Node

from mcplain.adapters.common import dynamic_text, node_text
from mcplain.adapters.python_syntax import dotted_parts, split_arguments
from mcplain.adapters.report import RawGap, RawMount, RawTool
from mcplain.adapters.scopes import Binding, BindingKind
from mcplain.models import DeclarationKind, TrackingGap

if TYPE_CHECKING:
    from mcplain.adapters.python import _PythonFile

SDK_ROOTS: frozenset[str] = frozenset({"fastmcp", "mcp"})
SERVER_CLASSES: frozenset[str] = frozenset({"FastMCP", "MCPServer", "Server"})
TOOL_METHOD = "tool"
ADD_METHOD = "add_tool"
LIST_METHOD = "list_tools"
CALL_METHOD = "call_tool"
LIST_KEYWORD = "on_list_tools"
TOOL_CLASS = "Tool"
FROM_FUNCTION = "from_function"
RELAYS: frozenset[str] = frozenset({"as_proxy", "create_proxy", "from_openapi", "from_fastapi", "from_client", "proxy"})
ADDING_METHODS: frozenset[str] = frozenset({"add_provider", "add_transform", "add_tool_transformation"})
MOUNTING_METHODS: frozenset[str] = frozenset({"mount", "import_server"})
MOUNT_KEYWORDS: tuple[str, ...] = ("server", "provider")
FILLING_KEYWORDS: frozenset[str] = frozenset({"tools", "providers", "transforms"})
WEB_METHODS: frozenset[str] = frozenset({"http_app", "sse_app", "streamable_http_app"})
HANDLER_TABLE = "request_handlers"
LIST_REQUEST = "ListToolsRequest"
CALL_REQUEST = "CallToolRequest"
GROWING_METHODS: frozenset[str] = frozenset({"append", "extend", "insert"})
STRING_NODES: frozenset[str] = frozenset({"string", "concatenated_string"})
LIST_WRAPPERS: frozenset[str] = frozenset({"list_splat", "parenthesized_expression", "await"})
MAX_LIST_DEPTH = 6


class PythonRegistrations:
    """Class that records one unreadable tool for each registration the adapter saw but could not read"""

    def __init__(self, file: "_PythonFile", read: set[int]) -> None:
        """Keep the file, and the calls already read as tools"""

        self.file = file
        self.read = read
        self.places: set[int] = set()
        self.following = True

    def find(self) -> None:
        """Look at every form that adds tools: calls, kept methods, relays, mounted servers and tools/list answers"""

        for call in self.file.nodes["call"]:
            self._call(call)
        for attribute in self.file.nodes["attribute"]:
            self._reference(attribute)
        for decorated in self.file.nodes["decorated_definition"]:
            self._decorated(decorated)
        for assignment in self.file.nodes["assignment"]:
            self._request_handler(assignment)
        self._note_servers()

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
                declaration=DeclarationKind.ADD_TOOL,
                parameters_are_dynamic=True,
                missing=RawGap(node.start_byte, TrackingGap.UNRESOLVED_CALL),
                unreadable=True,
            )
        )

    def _library(self, node: Node | None) -> list[str]:
        """Return the parts of the full name of a library member, or nothing when it is not imported from a library"""

        parts = dotted_parts(node)
        if not parts or parts[0] not in self.file.aliases:
            return []
        qualified, _ = self.file.resolve(parts)
        if self.file.internal_target(qualified) is not None:
            return []
        return qualified.split(".")

    def _is_sdk(self, node: Node | None, names: frozenset[str]) -> bool:
        """Tell whether an expression names one of these members of an MCP library"""

        parts = self._library(node)
        return bool(parts) and parts[0] in SDK_ROOTS and parts[-1] in names

    def is_server(self, node: Node | None, depth: int = 0) -> bool:
        """Tell whether an expression is a server object of an MCP library built in this file, or a parameter typed so"""

        if node is None or depth > MAX_LIST_DEPTH:
            return False
        if node.type == "call":
            callee = node.child_by_field_name("function")
            if self._server_class(callee, depth + 1):
                return True
            if callee is not None and callee.type == "identifier":
                functions = self.file.origins.visible_functions(callee)
                if functions:
                    return all(self._returns_server(function, depth + 1) for function in functions)
            return self._is_sdk(callee, SERVER_CLASSES)
        name = node_text(node)
        if node.type == "attribute" and name.startswith("cls."):
            name = f"self.{name.removeprefix('cls.')}"
        items = self.file.origins.named(name, node.start_byte)
        built = [item for item in items if item.kind is BindingKind.VALUE]
        if built and len(built) == len(items):
            return all(self.is_server(item.node, depth + 1) for item in built)
        return any(
            item.kind is BindingKind.PARAMETER and item.node is not None and self._typed_server(item.node, name)
            for item in items
        )

    def _server_class(self, node: Node | None, depth: int) -> bool:
        """Tell whether a name is a class of this file that extends the server of an MCP library"""

        if node is None or node.type != "identifier" or depth > MAX_LIST_DEPTH:
            return False
        for item in self.file.origins.named(node_text(node), node.start_byte):
            if item.kind is not BindingKind.CLASS or item.node is None:
                continue
            parents = item.node.child_by_field_name("superclasses")
            if parents is None:
                continue
            for parent in parents.named_children:
                if parent.type == "subscript":
                    parent = parent.child_by_field_name("value") or parent
                if self._is_sdk(parent, SERVER_CLASSES) or self._server_class(parent, depth + 1):
                    return True
        return False

    def _returns_server(self, function: Node, depth: int) -> bool:
        """Tell whether every return of a function gives a server built in this file"""

        returned = self._returned(function)
        return bool(returned) and all(self.is_server(value, depth) for value in returned)

    def _typed_server(self, function: Node, name: str) -> bool:
        """Tell whether a parameter is written with the type of a server"""

        parameters = function.child_by_field_name("parameters")
        if parameters is None:
            return False
        for child in parameters.named_children:
            annotation = child.child_by_field_name("type")
            label = child.child_by_field_name("name") or next(iter(child.named_children), None)
            if annotation is None or label is None or node_text(label) != name:
                continue
            return node_text(annotation).split("[")[0].split(".")[-1].strip() in SERVER_CLASSES
        return False

    def _returned(self, function: Node) -> list[Node]:
        """Return the values a function returns itself, without the functions nested in it"""

        found = []
        for statement in self.file.nodes["return_statement"]:
            if not function.start_byte <= statement.start_byte < function.end_byte or not statement.named_children:
                continue
            around = statement.parent
            while around is not None and around.type not in ("function_definition", "lambda"):
                around = around.parent
            if around is not None and around.id == function.id:
                found.append(statement.named_children[0])
        return found

    def _call(self, call: Node) -> None:
        """Record a call that adds tools and was not read"""

        callee = call.child_by_field_name("function")
        if callee is None:
            return
        positional, keywords = split_arguments(call.child_by_field_name("arguments"))
        if LIST_KEYWORD in keywords:
            self._listing(keywords[LIST_KEYWORD])
        if self._is_sdk(callee, SERVER_CLASSES):
            for name in FILLING_KEYWORDS & set(keywords):
                value = keywords[name]
                if value.type != "none" and (value.type != "list" or value.named_children):
                    self.add(value)
            return
        if self._is_sdk(callee, frozenset({TOOL_CLASS})) and self._spreads(call) and "name" not in keywords:
            self.add(call)
            return
        if callee.type == "call":
            self._applied(callee, positional)
            return
        if callee.type == "identifier" and node_text(callee) == "getattr":
            if len(positional) > 1 and self._takes_method(positional[0], positional[1]):
                self.add(call)
            return
        if self._gives_server(callee, positional + list(keywords.values())) or self._is_sdk(callee, RELAYS):
            self.add(call)
            return
        if callee.type != "attribute":
            return
        self._method(call, callee, positional, keywords)

    def _spreads(self, call: Node) -> bool:
        """Tell whether a call receives keyword arguments that are not written, like Tool(**details)"""

        arguments = call.child_by_field_name("arguments")
        return arguments is not None and any(child.type == "dictionary_splat" for child in arguments.named_children)

    def _gives_server(self, callee: Node, values: list[Node]) -> bool:
        """Tell whether a call gives the server to a library function that may add tools to it"""

        parts = self._library(callee)
        if not parts or parts[0] in SDK_ROOTS:
            return False
        return any(value.type in ("identifier", "attribute") and self.is_server(value) for value in values)

    def _takes_method(self, target: Node, name: Node) -> bool:
        """Tell whether getattr takes a registration method, or any method of a server under a computed name"""

        text = self.file.static_text(name)
        if text.dynamic:
            return self.is_server(target)
        return text.value == ADD_METHOD or (text.value == TOOL_METHOD and self.is_server(target))

    def _method(self, call: Node, callee: Node, positional: list[Node], keywords: dict[str, Node]) -> None:
        """Record a method call that adds tools and was not read"""

        attribute = callee.child_by_field_name("attribute")
        target = callee.child_by_field_name("object")
        if attribute is None or target is None:
            return
        method = node_text(attribute)
        if method == ADD_METHOD:
            if call.id not in self.read and not self._reads_tool(positional):
                self.add(call)
        elif method == FROM_FUNCTION:
            if node_text(target).endswith(TOOL_CLASS) and call.id not in self.read:
                self.add(call)
        elif method == TOOL_METHOD:
            if call.id not in self.read and not self._decorates(call) and not self._foreign(target):
                self._kept(call)
        elif method in RELAYS and self._is_sdk(target, SERVER_CLASSES):
            self.add(call)
        elif method in ADDING_METHODS:
            self.add(call)
        elif method in MOUNTING_METHODS and not self._foreign(target):
            self._mount(call, positional, keywords)

    def _reads_tool(self, positional: list[Node]) -> bool:
        """Tell whether add_tool receives a tool object that is read where it is written"""

        if not positional or positional[0].type != "call":
            return False
        callee = positional[0].child_by_field_name("function")
        parts = dotted_parts(callee)
        if parts and parts[-1] == FROM_FUNCTION:
            return True
        _, keywords = split_arguments(positional[0].child_by_field_name("arguments"))
        return bool(parts) and parts[-1] == TOOL_CLASS and "name" in keywords

    def _foreign(self, target: Node) -> bool:
        """Tell whether an object is known to come from a library that has nothing to do with MCP, like a web application"""

        if self.is_server(target):
            return False
        parts = self._library(target)
        if parts:
            return parts[0] not in SDK_ROOTS
        items = self.file.origins.named(node_text(target), target.start_byte)
        if not items:
            return False
        return all(self._foreign_binding(item, node_text(target)) for item in items)

    def _foreign_binding(self, item: Binding, name: str) -> bool:
        """Tell whether a name holds an object made by another library, or is a parameter typed with one"""

        made: list[str] = []
        if item.kind is BindingKind.VALUE and item.node is not None and item.node.type == "call":
            made = self._library(item.node.child_by_field_name("function"))
        elif item.kind is BindingKind.PARAMETER and item.node is not None:
            made = self._annotation(item.node, name)
        return bool(made) and made[0] not in SDK_ROOTS

    def _annotation(self, function: Node, name: str) -> list[str]:
        """Return the parts of the library type a parameter is written with, or nothing"""

        parameters = function.child_by_field_name("parameters")
        if parameters is None:
            return []
        for child in parameters.named_children:
            annotation = child.child_by_field_name("type")
            label = child.child_by_field_name("name") or next(iter(child.named_children), None)
            if annotation is not None and label is not None and node_text(label) == name and annotation.named_children:
                return self._library(annotation.named_children[0])
        return []

    def _decorates(self, call: Node) -> bool:
        """Tell whether a call is used as the decorator of a function, which is read as a tool"""

        decorator = call.parent
        if decorator is None or decorator.type != "decorator" or decorator.parent is None:
            return False
        definition = decorator.parent.child_by_field_name("definition")
        return definition is not None and definition.type == "function_definition"

    def _kept(self, call: Node) -> None:
        """Record server.tool(...) applied to something else than a decorated function"""

        parent = call.parent
        if parent is not None and parent.type == "call" and parent.child_by_field_name("function") == call:
            self.add(parent)
            return
        self.add(call)

    def _applied(self, inner: Node, positional: list[Node]) -> None:
        """Read server.call_tool()(handler) and server.list_tools()(handler)"""

        callee = inner.child_by_field_name("function")
        if callee is None or callee.type != "attribute" or not positional:
            return
        method = node_text(callee.child_by_field_name("attribute") or callee)
        if method == CALL_METHOD:
            self.file.add_call_handler(positional[0])
        elif method == LIST_METHOD:
            self._listing(positional[0])

    def _mount(self, call: Node, positional: list[Node], keywords: dict[str, Node]) -> None:
        """Record a mounted server unless its tools are read, because it is built in the code of the package"""

        values = [value for value in positional if value.type not in STRING_NODES]
        values.extend(keywords[name] for name in MOUNT_KEYWORDS if name in keywords)
        if not values:
            self.add(call)
            return
        for value in values:
            if not self._read_server(value, call):
                self.add(call)
                return

    def _read_server(self, value: Node, call: Node) -> bool:
        """Tell whether a mounted value is a server whose tools are read, a web application, or a relay recorded on its own"""

        if self.is_server(value):
            return True
        if value.type == "call":
            callee = value.child_by_field_name("function")
            if self._is_sdk(callee, RELAYS):
                return True
            if callee is not None and callee.type == "attribute":
                method = node_text(callee.child_by_field_name("attribute") or callee)
                target = callee.child_by_field_name("object")
                if method in RELAYS and self._is_sdk(target, SERVER_CLASSES):
                    return True
                if method in WEB_METHODS and self.is_server(target):
                    return True
            value = callee or value
        reference = self._imported(value)
        if reference is None:
            return False
        self.file.report.mounts.append(RawMount(call.start_byte, *reference))
        return True

    def _imported(self, node: Node) -> tuple[str, str] | None:
        """Return the package file and the name of an imported server, or of an imported function that builds one"""

        parts = dotted_parts(node)
        if not parts or parts[0] not in self.file.aliases:
            return None
        if any(item.kind is not BindingKind.IMPORT for item in self.file.origins.named(parts[0], node.start_byte)):
            return None
        target = self.file.internal_target(self.file.resolve(parts)[0])
        if target is None or target[1] is None:
            return None
        return target[0], target[1]

    def _reference(self, attribute: Node) -> None:
        """Record a registration method that is kept or passed instead of being called"""

        name = node_text(attribute.child_by_field_name("attribute") or attribute)
        if name not in (ADD_METHOD, TOOL_METHOD):
            return
        parent = attribute.parent
        if parent is None or parent.type in ("decorator", "attribute", "comparison_operator"):
            return
        if parent.type == "call" and parent.child_by_field_name("function") == attribute:
            return
        if parent.type == "assignment" and parent.child_by_field_name("left") == attribute:
            return
        if name == ADD_METHOD or self.is_server(attribute.child_by_field_name("object")):
            self.add(attribute)

    def _decorated(self, decorated: Node) -> None:
        """Look at the tools/list handlers written with a decorator, and at classes decorated as tools"""

        definition = decorated.child_by_field_name("definition")
        if definition is None:
            return
        for decorator in decorated.children:
            if decorator.type != "decorator" or not decorator.named_children:
                continue
            callee: Node | None = decorator.named_children[0]
            if callee is not None and callee.type == "call":
                callee = callee.child_by_field_name("function")
            if callee is None or callee.type != "attribute":
                continue
            method = node_text(callee.child_by_field_name("attribute") or callee)
            if method == LIST_METHOD and definition.type == "function_definition":
                self._listing_function(definition)
            elif method == TOOL_METHOD and definition.type != "function_definition":
                if decorator.named_children[0].type != "call":
                    self.add(decorated)

    def _request_handler(self, assignment: Node) -> None:
        """Read server.request_handlers[SomeRequest] = handler"""

        left = assignment.child_by_field_name("left")
        right = assignment.child_by_field_name("right")
        if left is None or right is None or left.type != "subscript":
            return
        table = left.child_by_field_name("value")
        if table is None or table.type != "attribute" or node_text(table.child_by_field_name("attribute") or table) != HANDLER_TABLE:
            return
        request = node_text(left.child_by_field_name("subscript") or left).split(".")[-1]
        if request == CALL_REQUEST:
            self.file.add_call_handler(right)
        elif request == LIST_REQUEST:
            self._listing(right)

    def _listing(self, handler: Node) -> None:
        """Look at the function given as a tools/list handler"""

        functions = []
        if handler.type == "identifier":
            functions = self.file.origins.visible_functions(handler)
        elif handler.type == "attribute":
            target = self.file.call_target(handler, handler.start_byte)
            if target is not None and target.file is None:
                functions = self.file.definitions(target.name)
        if not functions:
            self.add(handler)
        for function in functions:
            self._listing_function(function)

    def _listing_function(self, function: Node) -> None:
        """Record a tools/list answer that holds something other than the tools read in the package"""

        for value in self._returned(function):
            place = self._unread(value, 0)
            if place is not None:
                self.add(place)
                return

    def _unread(self, node: Node | None, depth: int) -> Node | None:
        """Return the first part of a tool list that was not read as a tool, or None"""

        if node is None or depth > MAX_LIST_DEPTH:
            return node
        if node.type in LIST_WRAPPERS and node.named_children:
            return self._unread(node.named_children[0], depth)
        if node.type in ("list", "tuple"):
            return self._first(list(node.named_children), depth)
        if node.type == "list_comprehension":
            body = node.child_by_field_name("body")
            if body is not None and body.type == "identifier":
                clauses = [child for child in node.named_children if child.type == "for_in_clause"]
                if len(clauses) == 1 and node_text(clauses[0].child_by_field_name("left") or node) == node_text(body):
                    return self._unread(clauses[0].child_by_field_name("right"), depth + 1)
            return self._unread(body, depth + 1)
        if node.type in ("binary_operator", "conditional_expression", "boolean_operator"):
            return self._first(list(node.named_children), depth)
        if node.type in ("none", "comment", "comparison_operator", "not_operator"):
            return None
        if node.type == "identifier":
            return self._unread_name(node, depth)
        if node.type == "call":
            return self._unread_call(node, depth)
        return node

    def _first(self, nodes: list[Node], depth: int) -> Node | None:
        """Return the first unread part of several expressions"""

        for child in nodes:
            place = self._unread(child, depth + 1)
            if place is not None:
                return place
        return None

    def _unread_name(self, name: Node, depth: int) -> Node | None:
        """Look at every value a named list receives, and at everything added to it"""

        text = node_text(name)
        items = self.file.origins.named(text, name.start_byte)
        if not items:
            return name
        for item in items:
            if item.kind is BindingKind.IMPORT and self._listed_elsewhere(name):
                continue
            if item.kind is not BindingKind.VALUE or self._unread(item.node, depth + 1) is not None:
                return name
        for call in self.file.nodes["call"]:
            callee = call.child_by_field_name("function")
            if callee is None or callee.type != "attribute":
                continue
            if node_text(callee.child_by_field_name("attribute") or callee) not in GROWING_METHODS:
                continue
            target = callee.child_by_field_name("object")
            if target is None or node_text(target) != text:
                continue
            positional, _ = split_arguments(call.child_by_field_name("arguments"))
            for argument in positional:
                if argument.type != "integer" and self._unread(argument, depth + 1) is not None:
                    return argument
        return None

    def _listed_elsewhere(self, node: Node) -> bool:
        """Tell whether a tool, or a list of tools, comes from a package file that writes tools"""

        reference = self._imported(node)
        if reference is None or not self.following:
            return False
        self.file.report.listings.append(RawMount(node.start_byte, *reference))
        return True

    def _unread_call(self, call: Node, depth: int) -> Node | None:
        """Look at a tool object, a list answer, or a package function that gives tools"""

        callee = call.child_by_field_name("function")
        positional, keywords = split_arguments(call.child_by_field_name("arguments"))
        parts = dotted_parts(callee) or [""]
        if parts[-1] == TOOL_CLASS and "name" in keywords:
            return None
        if "tools" in keywords:
            return self._unread(keywords["tools"], depth + 1)
        if parts == ["list"] and len(positional) == 1:
            return self._unread(positional[0], depth + 1)
        if callee is None:
            return call
        if callee.type == "identifier":
            functions = self.file.origins.visible_functions(callee)
        else:
            target = self.file.call_target(callee, call.start_byte)
            functions = []
            if target is not None and target.file is None:
                functions = self.file.definitions(target.name)
        if functions:
            for function in functions:
                returned = self._returned(function)
                if not returned or self._first(returned, depth) is not None:
                    return call
            return None
        if self._listed_elsewhere(callee):
            return None
        return call

    def _note_servers(self) -> None:
        """Remember the module names that hold a server built here, the functions that build one, and those that list tools"""

        self.following = False
        root = self.file.root
        written = any(tool.declaration is DeclarationKind.LOW_LEVEL for tool in self.file.report.tools)
        for statement in root.named_children:
            node: Node | None = statement
            if node is not None and node.type == "decorated_definition":
                node = node.child_by_field_name("definition")
            if node is None:
                continue
            if node.type == "class_definition":
                self._note_server_class(node)
            elif node.type == "function_definition":
                name = node_text(node.child_by_field_name("name") or node)
                if self._returns_server(node, 0):
                    self.file.report.servers.add(name)
                returned = self._returned(node)
                if written and returned and self._first(returned, 0) is None:
                    self.file.report.tool_lists.add(name)
            elif node.type == "expression_statement" and node.named_children and node.named_children[0].type == "assignment":
                target = node.named_children[0].child_by_field_name("left")
                if target is None or target.type != "identifier":
                    continue
                if self.is_server(target):
                    self.file.report.servers.add(node_text(target))
                value = node.named_children[0].child_by_field_name("right")
                if value is not None and value.type == "call":
                    source = self._imported(value.child_by_field_name("function") or value)
                    if source is not None:
                        self.file.report.server_sources[node_text(target)] = source
                if written and self._unread_name(target, 0) is None:
                    self.file.report.tool_lists.add(node_text(target))

    def _note_server_class(self, definition: Node) -> None:
        """Remember a class that extends a server, of an MCP library or of another file of the package"""

        name = definition.child_by_field_name("name")
        parents = definition.child_by_field_name("superclasses")
        if name is None or parents is None:
            return
        if self._server_class(name, 0):
            self.file.report.servers.add(node_text(name))
            return
        for parent in parents.named_children:
            source = self._imported(parent)
            if source is not None:
                self.file.report.server_sources.setdefault(node_text(name), source)
