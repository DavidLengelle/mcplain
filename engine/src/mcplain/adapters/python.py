"""Python adapter: reads Python source with tree-sitter, never imports it"""

import re
import unicodedata
from dataclasses import replace
from pathlib import Path

import tree_sitter_python
from tree_sitter import Language, Node, Parser

from mcplain.adapters.base import Adapter
from mcplain.adapters.callgraph import COMMON_METHOD_NAMES
from mcplain.adapters.common import (
    ANNOTATION_KEYS,
    BOOLEAN_NODES,
    COMPUTED,
    DYNAMIC_PLACEHOLDER,
    FUNCTION_CAUSES,
    TITLE_KEY,
    UNSET_NODES,
    FunctionTable,
    Piece,
    SourceText,
    TextValue,
    collect_nodes,
    dynamic_text,
    first_error,
    innermost,
    join_texts,
    literal_host,
    mark_dynamic,
    node_text,
    text_from_pieces,
)
from mcplain.adapters.python_flow import PythonLowering
from mcplain.adapters.python_origin import PythonOrigins, parameter_names
from mcplain.adapters.python_syntax import dotted_parts, split_arguments
from mcplain.adapters.python_tools import PythonRegistrations
from mcplain.adapters.report import (
    FileReport,
    PackageContext,
    RawBlock,
    RawCall,
    RawCopy,
    RawDoubt,
    RawFinding,
    RawFunction,
    RawGap,
    RawHandler,
    RawNetworkImport,
    RawString,
    RawTool,
    table_gap,
)
from mcplain.adapters.scopes import BindingKind
from mcplain.capabilities import (
    DOCKER_SOCKET_SUFFIX,
    NETWORK_BODY_KEYS,
    NETWORK_CLIENT_METHODS,
    PYTHON_BASE_URL_CLIENTS,
    PYTHON_CLIENT_METHODS,
    NETWORK_SEND_METHODS,
    PYTHON_CLIENT_URL_KEYWORDS,
    PYTHON_ENV_GETTERS,
    PYTHON_ENV_MAPPINGS,
    PYTHON_IMPORT_LOADERS,
    PYTHON_LOCAL_SOCKET,
    PYTHON_LOCAL_SOCKET_FAMILY,
    PYTHON_NETWORK_CLIENTS,
    PYTHON_POSITIONAL_BASE_URL_CLIENTS,
    PYTHON_OFFLINE_PARTS,
    PYTHON_DATABASE_FILES,
    PYTHON_LIBRARIES,
    PYTHON_LITERAL_MODE,
    PYTHON_MEMORY_DATABASES,
    PYTHON_MODE_FUNCTIONS,
    PYTHON_OPEN_FUNCTIONS,
    PYTHON_OPEN_GLOBALS,
    PYTHON_OS_CONSTANTS,
    PYTHON_OS_OPEN,
    PYTHON_OS_OPEN_FLAGS,
    PYTHON_PATH_CLASSES,
    PYTHON_PATH_MODE,
    PYTHON_PATH_OPEN_METHOD,
    PYTHON_PATH_READ_METHODS,
    PYTHON_PATH_RETURNING_ATTRIBUTES,
    PYTHON_PATH_RETURNING_METHODS,
    PYTHON_PATH_WRITE_METHODS,
    PYTHON_READ_OPEN_FLAGS,
    PYTHON_UNIX_CONNECTIONS,
    PYTHON_UNIX_METHODS,
    PYTHON_PLAIN_CALLS,
    PYTHON_PLAIN_VALUES,
    PYTHON_PLAIN_WRAPPERS,
    PYTHON_PROVABLE_REQUESTS,
    PYTHON_RULES,
    PYTHON_SOCKET_CONNECTS,
    PYTHON_TEXT_HELPERS,
    PYTHON_URL_FUNCTIONS,
    PYTHON_WRITE_MODE_CHARS,
    SAFE_HTTP_METHODS,
    URL_AFTER_METHOD,
    Capability,
    ModeRule,
    RuleKind,
    belongs_to,
    find_sensitive_paths,
    is_offline_part,
    is_secret_name,
    library_extras,
    match_rule,
    python_network_library,
)
from mcplain.manifests import load_toml, read_text, string_list, table
from mcplain.models import DeclarationKind, InstallScript, ToolParameter, TrackingGap, UnresolvedCause, UrlKind
from mcplain.patterns import (
    COPY_FIELDS,
    COPY_LIST_NAME,
    COPY_METHODS,
    DOWNLOAD_TOOLS,
    EMAIL_PATTERN,
    HEADER_METHODS,
    LIST_METHODS,
)

PYTHON_LANGUAGE = Language(tree_sitter_python.language())
PYTHON_EXTENSIONS: frozenset[str] = frozenset({".py", ".pyw"})
PLAIN_NODES: frozenset[str] = frozenset({"integer", "float", "true", "false", "none", "comment"})
PLAIN_METHODS: frozenset[str] = frozenset({"encode", "lower", "upper", "strip", "format"})
PACKAGE_VERSION_CALLS: frozenset[str] = frozenset({"importlib.metadata.version"})
MAX_PATH_DEPTH = 5
UNIX_PATH_FIRST = "asyncio.open_unix_connection"
PATHLIB_MODULE = "pathlib"
NODE_TYPES: tuple[str, ...] = (
    "import_statement",
    "import_from_statement",
    "call",
    "attribute",
    "subscript",
    "string",
    "decorated_definition",
    "function_definition",
    "class_definition",
    "if_statement",
    "elif_clause",
    "match_statement",
    "assignment",
    "with_item",
    "lambda",
    "comment",
    "pair",
    "return_statement",
    "for_statement",
    "for_in_clause",
    "as_pattern",
    "named_expression",
)
SIMPLE_ESCAPES: dict[str, str] = {
    "\\": "\\",
    "'": "'",
    '"': '"',
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\n": "",
}
STRING_TYPES: frozenset[str] = frozenset({"string", "concatenated_string"})
SKIPPED_PARAMETERS: frozenset[str] = frozenset({"self", "cls"})
CONTEXT_MARKER = "Context"
NAME_REFERENCE_PATTERN = re.compile(r"name$", re.IGNORECASE)
TOOL_ATTRIBUTE = "tool"
CALL_TOOL_ATTRIBUTE = "call_tool"
TOOL_SDK_ROOTS: frozenset[str] = frozenset({"fastmcp", "mcp"})
MAX_CONSTANT_DEPTH = 5
URL_SCHEME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
SLASHES = "/\\"
SCHEMA_METHODS: frozenset[str] = frozenset({"model_json_schema", "schema"})
FIELD_FUNCTION = "Field"
ANNOTATED_NAME = "Annotated"
ANNOTATIONS_CLASS = "ToolAnnotations"
CALL_TOOL_KEYWORD = "on_call_tool"
SELF_NAMES: frozenset[str] = frozenset({"self", "cls"})
MAIN_MODULE = "__main__.py"
ENTRY_POINTS_FILE = "entry_points.txt"
DIST_INFO_SUFFIX = ".dist-info"
SCRIPT_TABLES: tuple[str, ...] = ("scripts", "gui-scripts")
INIT_MODULE = "__init__"
TYPE_CHECKING_NAMES: frozenset[str] = frozenset({"TYPE_CHECKING", "typing.TYPE_CHECKING"})
EXCEPT_CLAUSES: frozenset[str] = frozenset({"except_clause", "except_group_clause"})
TYPE_CHECK_FUNCTION = "isinstance"
SOURCE_ROOT = "src"
REFERENCE_TYPES: frozenset[str] = frozenset({"identifier", "attribute"})
CMDCLASS_KEYWORD = "cmdclass"
SETUP_SCRIPT = "setup.py"
OVERLOAD_DECORATORS: frozenset[str] = frozenset({"overload", "typing.overload", "typing_extensions.overload"})
ACCESSOR_DECORATORS: frozenset[str] = frozenset({"setter", "deleter"})
LOOKUP_METHOD = "get"
SETATTR_NAME = "setattr"
GETATTR_NAME = "getattr"
PARTIAL_FUNCTIONS: frozenset[str] = frozenset({"functools.partial", "functools.partialmethod"})
GROUPING_TYPES: frozenset[str] = frozenset({"conditional_expression", "boolean_operator", "parenthesized_expression"})
NAMESPACE_FUNCTIONS: frozenset[str] = frozenset({"globals", "locals", "vars"})
IMMEDIATE_CALLBACK_FUNCTIONS: frozenset[str] = frozenset({"map", "filter", "sorted", "sort", "min", "max", "reduce"})
CALLING_FUNCTIONS: dict[str, int] = {
    "Timer": 1,
    "call_later": 1,
    "call_soon": 0,
    "filter": 0,
    "map": 0,
    "partial": 0,
    "reduce": 0,
    "run_in_executor": 1,
    "run_sync": 0,
    "starmap": 0,
    "submit": 0,
    "to_thread": 0,
}
CALLED_KEYWORDS: dict[str, str] = {
    "Process": "target",
    "Thread": "target",
    "groupby": "key",
    "max": "key",
    "min": "key",
    "partial": "func",
    "sort": "key",
    "sorted": "key",
}


def decode_escape(text: str) -> str:
    """Decode one Python escape sequence without evaluating code"""

    body = text[1:]
    if not body:
        return text
    head = body[0]
    try:
        if body in SIMPLE_ESCAPES:
            return SIMPLE_ESCAPES[body]
        if head in "xuU":
            return chr(int(body[1:], 16))
        if head == "N" and body.startswith("N{") and body.endswith("}"):
            return unicodedata.lookup(body[2:-1])
        if head in "01234567":
            return chr(int(body, 8))
    except (ValueError, KeyError, OverflowError):
        return text
    return text


def enclosing_function(node: Node) -> str | None:
    """Return the name of the innermost named function around a node, skipping lambdas"""

    current = node.parent
    while current is not None:
        if current.type == "function_definition":
            name = current.child_by_field_name("name")
            if name is not None:
                return node_text(name)
        current = current.parent
    return None


def enclosing_class(node: Node) -> str | None:
    """Return the name of the class whose body holds a node"""

    current = node.parent
    while current is not None:
        if current.type == "class_definition":
            name = current.child_by_field_name("name")
            if name is not None:
                return node_text(name)
        current = current.parent
    return None


def module_names(path: str) -> list[str]:
    """Return the dotted module names a Python file can be imported as"""

    stem = path.rsplit(".", 1)[0]
    parts = stem.split("/")
    if parts[-1] == INIT_MODULE:
        parts = parts[:-1]
    names = []
    if len(parts) > 1 and parts[0] == SOURCE_ROOT:
        names.append(".".join(parts[1:]))
    if parts:
        names.append(".".join(parts))
    return names


def _at_module_level(definition: Node) -> bool:
    """Tell whether a function definition stands at module level, decorated or not"""

    parent = definition.parent
    if parent is not None and parent.type == "decorated_definition":
        parent = parent.parent
    return parent is not None and parent.type == "module"


def _runs_immediately(function: Node) -> bool:
    """Tell whether a lambda runs at once, like the function given to map, filter or sorted"""

    arguments = function.parent
    if arguments is not None and arguments.type == "keyword_argument":
        arguments = arguments.parent
    if arguments is None or arguments.type != "argument_list" or arguments.parent is None:
        return False
    parts = dotted_parts(arguments.parent.child_by_field_name("function"))
    return bool(parts) and parts[-1] in IMMEDIATE_CALLBACK_FUNCTIONS


def keeps_client_site(start: str) -> bool:
    """Tell whether a relative URL that starts with this text keeps the site of the client base address"""

    if not start or start[0].isspace() or not start[0].isprintable() or URL_SCHEME_PATTERN.match(start):
        return False
    if start[:2] in ("//", "\\\\", "/\\", "\\/"):
        return False
    return start.strip(SLASHES) != ""


def docstring_node(definition: Node) -> Node | None:
    """Return the docstring literal of a function or class"""

    body = definition.child_by_field_name("body")
    if body is None:
        return None
    for child in body.named_children:
        if child.type == "comment":
            continue
        if child.type == "expression_statement" and child.named_children:
            first = child.named_children[0]
            if first.type in STRING_TYPES:
                return first
        return None
    return None


def _type_checking_only(statement: Node) -> bool:
    """Tell whether an import sits in the body of an if TYPE_CHECKING block, which never runs"""

    child = statement
    current = statement.parent
    while current is not None:
        if current.type == "if_statement":
            condition = current.child_by_field_name("condition")
            consequence = current.child_by_field_name("consequence")
            if (
                condition is not None
                and node_text(condition) in TYPE_CHECKING_NAMES
                and consequence is not None
                and consequence.id == child.id
            ):
                return True
        child = current
        current = current.parent
    return False


def _is_reference(node: Node) -> bool:
    """Tell whether an identifier reads a name, rather than naming an import, an attribute or a keyword argument"""

    parent = node.parent
    if parent is None:
        return False
    if parent.type == "attribute" and parent.child_by_field_name("attribute") == node:
        return False
    if parent.type == "keyword_argument" and parent.child_by_field_name("name") == node:
        return False
    current: Node | None = parent
    while current is not None:
        if current.type in ("import_statement", "import_from_statement"):
            return False
        current = current.parent
    return True


def _exempt_use(node: Node) -> bool:
    """Tell whether a name is used only as a type: in an annotation, an except clause or isinstance"""

    child = node
    current = node.parent
    while current is not None:
        if current.type == "type":
            return True
        if current.type in EXCEPT_CLAUSES:
            return child.type != "block"
        if current.type == "argument_list":
            function = None
            if current.parent is not None:
                function = current.parent.child_by_field_name("function")
            positional = [item for item in current.named_children if item.type != "keyword_argument"]
            return (
                function is not None
                and node_text(function) == TYPE_CHECK_FUNCTION
                and len(positional) > 1
                and child.id != positional[0].id
            )
        if current.type in ("block", "module", "function_definition", "class_definition", "lambda"):
            return False
        child = current
        current = current.parent
    return False


def _offline_use(node: Node, base: str) -> bool:
    """Tell whether a name is used only to reach a part of a network library that cannot send, like urllib3.util.Retry"""

    top = node
    while top.parent is not None and top.parent.type == "attribute" and top.parent.child_by_field_name("object") == top:
        top = top.parent
    parts = dotted_parts(top)
    if top is node or not parts:
        return False
    return is_offline_part(".".join([base, *parts[1:]]), PYTHON_OFFLINE_PARTS)


class _PythonFile:
    """Class that analyzes one parsed Python file"""

    def __init__(self, relative_path: str, source: SourceText, context: PackageContext) -> None:
        """Parse the file and index the nodes the analysis needs"""

        self.source = source
        self.context = context
        self.report = FileReport(path=relative_path, source=source)
        names = module_names(relative_path)
        package = []
        if names:
            package = names[0].split(".")
            if not relative_path.endswith(f"{INIT_MODULE}.py"):
                package = package[:-1]
        self.package_parts = package
        tree = Parser(PYTHON_LANGUAGE).parse(source.data)
        self.root = tree.root_node
        error = first_error(self.root)
        if error is not None:
            self.report.error_offset = error.start_byte
        self.nodes = collect_nodes(PYTHON_LANGUAGE, self.root, NODE_TYPES)
        self.aliases: dict[str, str] = {}
        self.constants: dict[str, Node] = {}
        self.functions: dict[str, Node] = {}
        self.classes: dict[str, Node] = {}
        self.function_names: set[str] = set()
        self.class_constants: dict[str, Node] = {}
        self.filling_templates = False
        self.clients: list[tuple[str, int, int, str]] = []
        self.client_bases: dict[tuple[str, int, int], bool] = {}
        self.client_factories: dict[str, str] = {}
        self.instance_factories: dict[str, tuple[str, str | None]] = {}
        self.tool_definitions: set[int] = set()
        self.tables: list[tuple[str, int, int, FunctionTable]] = []
        self.instances: list[tuple[str, int, int, tuple[str, str | None]]] = []
        self.lookups: list[tuple[str, int, int, Node]] = []
        self.star_files: list[str] = []
        self.library_stars: bool = False
        self.actions: set[tuple[int, int]] = set()
        self.tool_actions: list[tuple[RawTool, Node]] = []
        self.handler_nodes: list[Node] = []
        self.origins: PythonOrigins

    def run(self) -> FileReport:
        """Run every analysis step and return the file report"""

        self._index_imports()
        self._index_definitions()
        self._index_dispatch()
        self.origins = PythonOrigins(self)
        self._find_decorated_tools()
        read = self._find_call_tools()
        self._find_low_level_tools()
        PythonRegistrations(self, read).find()
        self._find_dispatch_blocks()
        self._find_capabilities()
        self._find_network_imports()
        self._find_calls()
        self._find_decorators()
        self._settle_actions()
        self._find_held_members()
        self.report.values = self.origins.exports()
        self._find_strings()
        self._find_comments_and_copies()
        self.report.flow_functions = PythonLowering(self).functions()
        return self.report

    def _index_imports(self) -> None:
        """Record local names bound by import statements and the package files they load"""

        for statement in self.nodes["import_statement"]:
            for child in statement.named_children:
                if child.type == "dotted_name":
                    full = node_text(child)
                    first = full.split(".")[0]
                    self.aliases[first] = first
                    self._note_import(full)
                elif child.type == "aliased_import":
                    name = child.child_by_field_name("name")
                    alias = child.child_by_field_name("alias")
                    if name is not None and alias is not None:
                        self.aliases[node_text(alias)] = node_text(name)
                        self._note_import(node_text(name))
        for statement in self.nodes["import_from_statement"]:
            module = statement.child_by_field_name("module_name")
            if module is None:
                continue
            module_name = None
            if module.type == "dotted_name":
                module_name = node_text(module)
            elif module.type == "relative_import":
                module_name = self._absolute_module(node_text(module))
            if module_name is None:
                continue
            self._note_import(module_name)
            source = self.internal_target(module_name)
            if any(child.type == "wildcard_import" for child in statement.named_children):
                if source is None:
                    self.library_stars = True
                else:
                    self.star_files.append(source[0])
                    self.report.star_exports.append(source[0])
            for child in statement.children_by_field_name("name"):
                if child.type == "dotted_name":
                    imported = node_text(child)
                    self.aliases[imported.split(".")[0]] = f"{module_name}.{imported}"
                    self._note_import(f"{module_name}.{imported}")
                    self._note_reexport(source, imported, imported)
                elif child.type == "aliased_import":
                    name = child.child_by_field_name("name")
                    alias = child.child_by_field_name("alias")
                    if name is not None and alias is not None:
                        self.aliases[node_text(alias)] = f"{module_name}.{node_text(name)}"
                        self._note_import(f"{module_name}.{node_text(name)}")
                        self._note_reexport(source, node_text(alias), node_text(name))

    def _note_reexport(self, source: tuple[str, str | None] | None, alias: str, name: str) -> None:
        """Remember that a name imported from a package module can be reached through this file"""

        if source is None or source[1] is not None or "." in name or source[0] == self.report.path:
            return
        self.report.reexports.setdefault(alias, (source[0], name))

    def _absolute_module(self, relative: str) -> str | None:
        """Turn a relative import like ..pkg.mod into an absolute module name"""

        level = len(relative) - len(relative.lstrip("."))
        rest = relative[level:]
        if level - 1 > len(self.package_parts):
            return None
        parts = self.package_parts[: len(self.package_parts) - (level - 1)]
        if rest:
            parts = parts + rest.split(".")
        if not parts:
            return None
        return ".".join(parts)

    def internal_target(self, qualified: str) -> tuple[str, str | None] | None:
        """Return the package file and member a qualified name points to, if it is internal"""

        modules = self.context.modules
        if qualified in modules:
            return modules[qualified], None
        parts = qualified.split(".")
        for size in range(len(parts) - 1, 0, -1):
            module = ".".join(parts[:size])
            if module in modules:
                return modules[module], ".".join(parts[size:])
        return None

    def _note_import(self, qualified: str) -> None:
        """Remember a package file loaded by an import"""

        target = self.internal_target(qualified)
        if target is not None and target[0] not in self.report.imported_files:
            self.report.imported_files.append(target[0])

    def _index_definitions(self) -> None:
        """Record module constants, functions and classes by name"""

        counts: dict[str, int] = {}
        for statement in self.root.named_children:
            if statement.type != "expression_statement" or not statement.named_children:
                continue
            assignment = statement.named_children[0]
            if assignment.type != "assignment":
                continue
            left = assignment.child_by_field_name("left")
            right = assignment.child_by_field_name("right")
            if left is None or right is None or left.type != "identifier":
                continue
            name = node_text(left)
            counts[name] = counts.get(name, 0) + 1
            self.constants[name] = right
        for name, count in counts.items():
            if count > 1:
                del self.constants[name]
        for definition in self.nodes["function_definition"]:
            self.report.function_ranges.append((definition.start_byte, definition.end_byte))
            name = definition.child_by_field_name("name")
            if name is not None:
                self.functions.setdefault(node_text(name), definition)
                self._add_function(definition, node_text(name))
        for node in self.nodes["lambda"]:
            if not _runs_immediately(node):
                self.report.function_ranges.append((node.start_byte, node.end_byte))
        for definition in self.nodes["class_definition"]:
            name = definition.child_by_field_name("name")
            if name is not None:
                self.classes.setdefault(node_text(name), definition)
                self.report.classes.add(node_text(name))
                self._index_class_constants(node_text(name), definition)

    def _index_class_constants(self, class_name: str, definition: Node) -> None:
        """Record NAME = value assignments of a class body, such as enum members"""

        body = definition.child_by_field_name("body")
        if body is None:
            return
        for statement in body.named_children:
            if statement.type != "expression_statement" or not statement.named_children:
                continue
            assignment = statement.named_children[0]
            left = assignment.child_by_field_name("left")
            right = assignment.child_by_field_name("right")
            if assignment.type == "assignment" and left is not None and right is not None and left.type == "identifier":
                self.class_constants[f"{class_name}.{node_text(left)}"] = right

    def _add_function(self, definition: Node, name: str) -> None:
        """Index a function for the call graph, as Class.method inside a class body"""

        parent = definition.parent
        overload = False
        if parent is not None and parent.type == "decorated_definition":
            overload = self.is_overload(parent)
            parent = parent.parent
        owner = None
        if parent is not None and parent.type == "block" and parent.parent is not None:
            owner = parent.parent
        if owner is not None and owner.type == "class_definition":
            class_name = owner.child_by_field_name("name")
            if class_name is not None:
                name = f"{node_text(class_name)}.{name}"
        scope_start, scope_end = 0, len(self.source.data) + 1
        module_level = True
        current = definition.parent
        while current is not None:
            if current.type == "function_definition":
                scope_start, scope_end = current.start_byte, current.end_byte
                module_level = False
                break
            current = current.parent
        self.function_names.add(name)
        self.report.functions.append(
            RawFunction(
                name,
                definition.start_byte,
                definition.end_byte,
                scope_start,
                scope_end,
                module_level,
                overload,
                tuple(label for label, _ in parameter_names(definition) if label not in SELF_NAMES),
            )
        )

    def is_overload(self, decorated: Node) -> bool:
        """Tell whether a definition is a typing overload stub or a property setter or deleter"""

        for decorator in decorated.children:
            if decorator.type != "decorator" or not decorator.named_children:
                continue
            parts = dotted_parts(decorator.named_children[0])
            if not parts:
                continue
            qualified, _ = self.resolve(parts)
            if qualified in OVERLOAD_DECORATORS or parts[-1] in ACCESSOR_DECORATORS:
                return True
        return False

    def call_target(self, node: Node, offset: int) -> RawCall | None:
        """Turn a called or referenced name into a call graph edge"""

        parts = dotted_parts(node)
        if not parts:
            return None
        if len(parts) >= 2:
            instance = self._instance_of(".".join(parts[:-1]), node.start_byte)
            if instance is not None:
                class_name, file = instance
                return RawCall(offset, f"{class_name}.{parts[-1]}", file)
        if parts[0] in SELF_NAMES:
            class_name = enclosing_class(node)
            if class_name is None or len(parts) != 2:
                return None
            return RawCall(offset, f"{class_name}.{parts[1]}")
        if parts[0] in self.aliases:
            qualified, _ = self.resolve(parts)
            target = self.internal_target(qualified)
            if target is None or target[1] is None:
                return None
            return RawCall(offset, target[1], target[0])
        if len(parts) == 1 and parts[0] in self.function_names:
            return RawCall(offset, parts[0])
        if len(parts) == 2 and parts[0] in self.classes:
            return RawCall(offset, f"{parts[0]}.{parts[1]}")
        return None

    def _scope_of(self, node: Node, wanted: str = "function_definition") -> tuple[int, int]:
        """Return the range of the innermost function or class around a node, or the whole file"""

        current = node.parent
        while current is not None:
            if current.type == wanted:
                return current.start_byte, current.end_byte
            current = current.parent
        return 0, len(self.source.data) + 1

    def _index_instance_factories(self) -> None:
        """Remember module functions of this file whose every return builds the same package class"""

        returns: dict[str, list[tuple[str, str | None] | None]] = {}
        for statement in self.nodes["return_statement"]:
            function = statement.parent
            while function is not None and function.type not in ("function_definition", "lambda", "class_definition"):
                function = function.parent
            if function is None or function.type != "function_definition" or not _at_module_level(function):
                continue
            name = function.child_by_field_name("name")
            if name is None or not statement.named_children:
                continue
            returns.setdefault(node_text(name), []).append(self._constructed_class(statement.named_children[0]))
        for name, classes in returns.items():
            built = classes[0]
            if len(set(classes)) == 1 and built is not None and name in self.functions:
                self.instance_factories[name] = built

    def _index_dispatch(self) -> None:
        """Remember dispatch tables, instances of package classes and variables read from a lookup"""

        self._index_instance_factories()
        for assignment in self.nodes["assignment"]:
            left = assignment.child_by_field_name("left")
            right = assignment.child_by_field_name("right")
            if left is None or right is None:
                continue
            name = node_text(left)
            wanted = "function_definition"
            if name.split(".")[0] in SELF_NAMES:
                wanted = "class_definition"
            start, end = self._scope_of(assignment, wanted)
            if right.type == "dictionary" and (left.type == "identifier" or wanted == "class_definition"):
                entries: list[tuple[str, Node]] | None = self._table_entries(right)
                if not entries:
                    entries = self._closed_table(right)
                if entries is not None and (entries or right.named_children):
                    complete = len(entries) == len(right.named_children)
                    self.tables.append((name, start, end, FunctionTable(entries, complete)))
                continue
            instance = self._constructed_class(right)
            if instance is not None:
                self.instances.append((name, start, end, instance))
            elif left.type == "identifier":
                self.lookups.append((name, start, end, right))
        for item in self.nodes["with_item"]:
            value = item.child_by_field_name("value")
            if value is None or value.type != "as_pattern" or not value.named_children:
                continue
            alias = value.child_by_field_name("alias")
            instance = self._constructed_class(value.named_children[0])
            if alias is not None and instance is not None:
                start, end = self._scope_of(item)
                self.instances.append((node_text(alias), start, end, instance))

    def _table_entries(self, dictionary: Node) -> list[tuple[str, Node]]:
        """Return the literal keys of a dict literal whose values are functions of the package"""

        entries: list[tuple[str, Node]] = []
        for pair in dictionary.named_children:
            key = pair.child_by_field_name("key")
            value = pair.child_by_field_name("value")
            if pair.type != "pair" or key is None or value is None or value.type not in REFERENCE_TYPES:
                continue
            text = self.static_text(key)
            if text.dynamic or self.call_target(value, value.start_byte) is None:
                continue
            entries.append((text.value, value))
        return entries

    def _closed_table(self, dictionary: Node) -> list[tuple[str, Node]] | None:
        """Return the entries of a dict whose every value is a package function or an outside function with no capability"""

        entries: list[tuple[str, Node]] = []
        for pair in dictionary.named_children:
            key = pair.child_by_field_name("key")
            value = pair.child_by_field_name("value")
            if pair.type != "pair" or key is None or value is None or value.type not in REFERENCE_TYPES:
                return None
            if self.call_target(value, value.start_byte) is not None:
                text = self.static_text(key)
                entries.append((text.value, value))
                continue
            if not self._inert_reference(value):
                return None
        return entries

    def _inert_reference(self, node: Node) -> bool:
        """Tell whether a name refers to an imported outside function that matches no capability, like operator.add"""

        parts = dotted_parts(node)
        if not parts or parts[0] not in self.aliases:
            return False
        qualified, imported = self.resolve(parts)
        if not imported or self.internal_target(qualified) is not None:
            return False
        if qualified in PYTHON_OPEN_FUNCTIONS or qualified in PYTHON_ENV_GETTERS or qualified in PYTHON_ENV_MAPPINGS:
            return False
        if qualified in PYTHON_MODE_FUNCTIONS or qualified in PYTHON_DATABASE_FILES or qualified in PYTHON_UNIX_CONNECTIONS:
            return False
        if qualified == PYTHON_OS_OPEN:
            return False
        return match_rule(PYTHON_RULES, qualified, RuleKind.MODULE) is None

    def _constructed_class(self, node: Node | None) -> tuple[str, str | None] | None:
        """Return the package class created by a call like Store(...), as class name and file"""

        if node is not None and node.type == "await" and node.named_children:
            node = node.named_children[0]
        if node is None or node.type != "call":
            return None
        parts = dotted_parts(node.child_by_field_name("function"))
        if not parts:
            return None
        if len(parts) == 1 and parts[0] in self.classes:
            return parts[0], None
        if len(parts) == 1 and parts[0] in self.instance_factories and parts[0] not in self.aliases:
            return self.instance_factories[parts[0]]
        if parts[0] not in self.aliases:
            return None
        qualified, _ = self.resolve(parts)
        target = self.internal_target(qualified)
        if target is None or target[1] is None or "." in target[1] or not target[1][:1].isupper():
            return None
        return target[1], target[0]

    def _instance_of(self, name: str, offset: int) -> tuple[str, str | None] | None:
        """Return the package class held by a variable or attribute at an offset"""

        return innermost(self.instances, name, offset)

    def _table_named(self, node: Node | None, offset: int) -> FunctionTable | None:
        """Return the entries of the dispatch table a name refers to at an offset"""

        if node is None or node.type not in REFERENCE_TYPES:
            return None
        return innermost(self.tables, node_text(node), offset)

    def _lookup_kind(self, node: Node | None, offset: int) -> tuple[FunctionTable | None, TrackingGap | None]:
        """Classify a callee read from a table, a dict, getattr or globals()"""

        if node is None:
            return None, None
        if node.type == "subscript":
            container = node.child_by_field_name("value")
            if self._namespace_call(container):
                return None, TrackingGap.DYNAMIC_ATTRIBUTE
            table = self._table_named(container, offset)
            if table is not None:
                return table, None
            return None, TrackingGap.DICT_CALL
        if node.type != "call":
            return None, None
        function = node.child_by_field_name("function")
        if function is not None and function.type == "identifier" and node_text(function) == GETATTR_NAME:
            positional, _ = split_arguments(node.child_by_field_name("arguments"))
            if len(positional) > 1 and self.static_text(positional[1]).dynamic:
                return None, TrackingGap.DYNAMIC_ATTRIBUTE
            return None, None
        if function is None or function.type != "attribute":
            return None, None
        attribute = function.child_by_field_name("attribute")
        container = function.child_by_field_name("object")
        if attribute is None or node_text(attribute) != LOOKUP_METHOD:
            return None, None
        if self._namespace_call(container):
            return None, TrackingGap.DYNAMIC_ATTRIBUTE
        table = self._table_named(container, offset)
        if table is not None:
            return table, None
        return None, TrackingGap.DICT_CALL

    def _namespace_call(self, node: Node | None) -> bool:
        """Tell whether an expression is globals(), locals() or vars(...)"""

        if node is None or node.type != "call":
            return False
        function = node.child_by_field_name("function")
        return function is not None and function.type == "identifier" and node_text(function) in NAMESPACE_FUNCTIONS

    def dispatch(self, call: Node, callee: Node) -> tuple[list[RawCall] | None, TrackingGap | None]:
        """Return the handlers a call through a dispatch table reaches, or why the call cannot be followed"""

        offset = call.start_byte
        lookup = callee
        if callee.type == "identifier":
            assigned = innermost(self.lookups, node_text(callee), offset)
            if assigned is None or node_text(callee) in self.function_names:
                return None, None
            lookup = assigned
        table, gap = self._lookup_kind(lookup, offset)
        if table is None:
            return None, gap
        targets = []
        for key, value in table.entries:
            target = self.call_target(value, offset)
            if target is not None:
                targets.append(RawCall(offset, target.name, target.file, key))
        if not table.complete:
            return targets, TrackingGap.UNRESOLVED_CALL
        return targets, None

    def _dynamic_call(self, call: Node, callee: Node) -> bool:
        """Record calls through dispatch tables, and the calls that cannot be followed"""

        targets, gap = self.dispatch(call, callee)
        if gap is not None:
            self.report.gaps.append(table_gap(call.start_byte, gap))
        if targets is not None:
            self.report.calls.extend(targets)
            return True
        return gap is not None

    def _method_call(self, callee: Node, offset: int) -> None:
        """Remember a method called on an object whose type is unknown"""

        attribute = callee.child_by_field_name("attribute")
        target = callee.child_by_field_name("object")
        if attribute is None or target is None or node_text(attribute).startswith("__"):
            return
        parts = dotted_parts(target)
        if parts and parts[0] in self.aliases:
            return
        if target.type in ("string", "concatenated_string"):
            return
        self.report.method_calls.append(RawCall(offset, node_text(attribute)))
        if target.type == "identifier" and self._bound_cause(target, offset) is not None:
            self.report.server_method_calls.append(RawCall(offset, node_text(attribute)))

    def _find_calls(self) -> None:
        """Record calls, function references passed as arguments, and calls of package code that cannot be resolved"""

        for call in self.nodes["call"]:
            callee = call.child_by_field_name("function")
            followed = None
            if callee is not None and not self._dynamic_call(call, callee):
                followed = self.call_target(callee, call.start_byte)
                cause = None
                if followed is not None:
                    self.report.calls.append(followed)
                    self._shadowed_call(callee, call.start_byte)
                elif callee.type == "attribute":
                    self._method_call(callee, call.start_byte)
                elif callee.type == "identifier":
                    cause = self._bound_cause(callee, call.start_byte)
                    self._unresolved(call.start_byte, cause)
                if followed is None and cause is None:
                    self._doubtful_call(callee, call.start_byte)
            positional, keywords = split_arguments(call.child_by_field_name("arguments"))
            for position, argument in [*enumerate(positional), *keywords.items()]:
                if argument.type in REFERENCE_TYPES:
                    target = self.call_target(argument, argument.start_byte)
                    if target is not None:
                        self.report.calls.append(replace(target, reference=True))
                    elif argument.type == "identifier":
                        cause = self._bound_cause(argument, argument.start_byte)
                        if cause in FUNCTION_CAUSES:
                            self._unresolved(argument.start_byte, cause)
                        else:
                            self._doubtful_argument(argument, position, callee, followed)

    def _shadowed_call(self, callee: Node, offset: int) -> None:
        """Record a followed call whose name is also a parameter or another value where it is used"""

        if callee.type != "identifier" or not self.origins.rebound(callee):
            return
        origin = self.origins.of(callee)
        if origin.server or origin.values or origin.wraps or origin.wrapped:
            self.report.gaps.append(RawGap(offset, TrackingGap.AMBIGUOUS))
        elif origin.owners:
            self.report.doubts.append(RawDoubt(offset, origin, name=node_text(callee)))

    def _doubtful_call(self, callee: Node, offset: int) -> None:
        """Record a call of a value, or of a member of a value, that is not known to come from a library or the language"""

        member = None
        if callee.type == "identifier":
            if node_text(callee) in SELF_NAMES:
                return
            if any(item.kind is BindingKind.CLASS for item in self.origins.named(node_text(callee), offset)):
                return
            origin = self.origins.of(callee)
        elif callee.type == "attribute":
            attribute = callee.child_by_field_name("attribute")
            target = callee.child_by_field_name("object")
            if attribute is None or target is None or node_text(attribute).startswith("__"):
                return
            part = self.origins.part(callee)
            if part is None:
                member = node_text(attribute)
                part = self.origins.of(target)
            origin = part
        else:
            origin = self.origins.of(callee)
        if not origin.outside:
            self.report.doubts.append(RawDoubt(offset, origin, member, node_text(callee)))

    def _doubtful_argument(
        self, argument: Node, position: int | str, callee: Node | None, target: RawCall | None
    ) -> None:
        """Record a value given to a package function, or to a function that calls what it receives, like map"""

        name = node_text(argument)
        if target is None:
            parts = dotted_parts(callee) or [""]
            if position not in (CALLING_FUNCTIONS.get(parts[-1]), CALLED_KEYWORDS.get(parts[-1])):
                return
            origin = self.origins.of(argument)
            if not origin.outside:
                self.report.doubts.append(RawDoubt(argument.start_byte, origin, name=name))
            return
        origin = self.origins.of(argument)
        if not origin.outside:
            self.report.doubts.append(RawDoubt(argument.start_byte, origin, name=name, given_to=target, given_as=position))

    def _find_decorators(self) -> None:
        """Record the functions that a decorator of the server may replace, unless the decorator comes from a library"""

        for decorated in self.nodes["decorated_definition"]:
            definition = decorated.child_by_field_name("definition")
            if definition is None or definition.type != "function_definition" or self.is_overload(decorated):
                continue
            expressions = [
                child.named_children[0] for child in decorated.children if child.type == "decorator" and child.named_children
            ]
            servers: set[str] = set()
            pending: list[Node] = []
            for expression in expressions:
                callee: Node | None = expression
                if expression.type == "call":
                    callee = expression.child_by_field_name("function")
                if self._decorator_role(callee) is None:
                    pending.append(expression)
                    continue
                pending = []
                if callee is not None and callee.type == "attribute":
                    servers.add(node_text(callee.child_by_field_name("object") or callee))
            for expression in pending:
                callee = expression
                if expression.type == "call":
                    callee = expression.child_by_field_name("function")
                if callee is not None and callee.type == "attribute":
                    if node_text(callee.child_by_field_name("object") or callee) in servers:
                        continue
                origin = self.origins.of(expression)
                if not origin.outside:
                    self.report.doubts.append(RawDoubt(definition.start_byte, origin, cause=UnresolvedCause.WRAPPER))

    def _find_held_members(self) -> None:
        """Remember the names under which an object holds code of the server, so that a call of one is never silent"""

        held: list[tuple[str, Node]] = []
        for call in self.nodes["call"]:
            positional, keywords = split_arguments(call.child_by_field_name("arguments"))
            held.extend(keywords.items())
            callee = call.child_by_field_name("function")
            if callee is None:
                continue
            if callee.type == "identifier" and node_text(callee) == SETATTR_NAME and len(positional) == 3:
                held.append((self.static_text(positional[1]).value, positional[2]))
            if self._constructed_class(call) is not None and not self.report.fills_fields:
                self.report.fills_fields = any(not self.origins.carried(value).outside for value in positional)
        for assignment in self.nodes["assignment"]:
            left = assignment.child_by_field_name("left")
            right = assignment.child_by_field_name("right")
            if left is None:
                continue
            if left.type == "attribute" and right is not None:
                held.append((node_text(left.child_by_field_name("attribute") or left), right))
            elif left.type == "identifier" and assignment.child_by_field_name("type") is not None:
                block = assignment.parent
                while block is not None and block.type in ("expression_statement", "block"):
                    block = block.parent
                if block is not None and block.type == "class_definition":
                    self.report.class_fields.add(node_text(left))
        for name, value in held:
            if name in self.report.held_members:
                continue
            certain = not self.origins.carried(value).outside
            if certain or (name not in COMMON_METHOD_NAMES and self.origins.gives_function(value)):
                self.report.held_members.add(name)

    def add_call_handler(self, node: Node) -> None:
        """Remember a tools/call handler, and that what it receives comes from the AI"""

        self.handler_nodes.append(node)
        for definition in self._definitions_of(node):
            self.actions.add((definition.start_byte, definition.end_byte))

    def definitions(self, name: str) -> list[Node]:
        """Return the functions of the file the call graph knows under a name, like Class.method"""

        places = {(item.start, item.end) for item in self.report.functions if item.name == name and not item.overload}
        return [node for node in self.nodes["function_definition"] if (node.start_byte, node.end_byte) in places]

    def _definitions_of(self, node: Node) -> list[Node]:
        """Return the functions of the file a name may refer to: the first one written, and those visible where it is used"""

        found = []
        first = self._definition_for(node)
        if first is not None:
            found.append(first)
        others: list[Node] = []
        if node.type == "identifier":
            others = self.origins.visible_functions(node)
        elif node.type == "attribute":
            target = self.call_target(node, node.start_byte)
            if target is not None and target.file is None:
                others = self.definitions(target.name)
        found.extend(item for item in others if first is None or item.id != first.id)
        return found

    def _shared_name(self, node: Node, definitions: list[Node]) -> bool:
        """Tell whether the name of an action is carried by several functions, or also by a parameter or another value"""

        if len(definitions) > 1:
            return True
        if node.type == "identifier":
            followed = bool(definitions) or self.call_target(node, node.start_byte) is not None
            return followed and self.origins.rebound(node)
        parts = dotted_parts(node)
        if not definitions or not parts:
            return False
        return parts[0] in self.aliases and self.internal_target(self.resolve(parts)[0]) is None

    def _settle_actions(self) -> None:
        """Note why each action may lead to no function, and record the low-level tools/call handlers"""

        for tool, node in self.tool_actions:
            tool.missing = self._action_gap(node)
        for node in self.handler_nodes:
            start = node.start_byte
            definitions = self._definitions_of(node)
            missing = self._action_gap(node)
            for definition in definitions:
                self.report.call_handlers.append(RawHandler(definition.start_byte, definition.end_byte))
            reference = None
            if not definitions and node.type in REFERENCE_TYPES:
                reference = self.call_target(node, start)
            if reference is not None:
                self.report.call_handlers.append(RawHandler(start, start, reference, missing))
            if self._shared_name(node, definitions):
                missing = RawGap(start, TrackingGap.AMBIGUOUS)
                self.report.call_handlers.append(RawHandler(start, start, missing=missing))
            elif not definitions and reference is None:
                self.report.call_handlers.append(RawHandler(start, start, missing=missing))

    def _action_gap(self, node: Node) -> RawGap:
        """Return the gap of an action given in a way that leads to no function, with its cause when it is known"""

        cause = self._value_cause(node, node.start_byte, 0)
        if cause is None and node.type == "subscript":
            if self._table_named(node.child_by_field_name("value"), node.start_byte) is not None:
                cause = UnresolvedCause.FUNCTION_TABLE
        return RawGap(node.start_byte, TrackingGap.UNRESOLVED_CALL, cause)

    def _unresolved(self, offset: int, cause: UnresolvedCause | None) -> None:
        """Record a call that may reach package code but that the call graph cannot resolve"""

        if cause is not None:
            self.report.gaps.append(RawGap(offset, TrackingGap.UNRESOLVED_CALL, cause))

    def _bound_cause(self, name: Node, offset: int, depth: int = 0) -> UnresolvedCause | None:
        """Tell how the value assigned to a name may hold package code that the call graph cannot resolve"""

        if node_text(name) in self.function_names or node_text(name) in self.aliases:
            return None
        value = innermost(self.lookups, node_text(name), offset)
        if value is None:
            return None
        return self._value_cause(value, offset, depth)

    def _value_cause(self, value: Node, offset: int, depth: int) -> UnresolvedCause | None:
        """Tell how a value may hold package code: an alias, a lambda, a partial, a wrapper or a function made by a call"""

        if depth > MAX_CONSTANT_DEPTH:
            return None
        current = value
        if current.type == "await" and current.named_children:
            current = current.named_children[0]
        if current.type == "lambda":
            if self._holds_code(current):
                return UnresolvedCause.LAMBDA
            return None
        if current.type in REFERENCE_TYPES:
            if self.call_target(current, current.start_byte) is not None:
                return UnresolvedCause.ALIAS
            if current.type == "identifier":
                return self._bound_cause(current, offset, depth + 1)
            return None
        if current.type in GROUPING_TYPES:
            for child in current.named_children:
                cause = self._value_cause(child, offset, depth + 1)
                if cause is not None:
                    return cause
            return None
        if current.type != "call":
            return None
        function = current.child_by_field_name("function")
        positional, keywords = split_arguments(current.child_by_field_name("arguments"))
        given = [argument for argument in positional + list(keywords.values()) if self._is_package_function(argument)]
        parts = dotted_parts(function)
        if parts and self.resolve(parts)[0] in PARTIAL_FUNCTIONS:
            if given:
                return UnresolvedCause.PARTIAL
            return None
        if given:
            return UnresolvedCause.WRAPPER
        if function is not None and function.type in REFERENCE_TYPES:
            if self.call_target(function, function.start_byte) is not None:
                return UnresolvedCause.RETURNED_FUNCTION
        return None

    def _is_package_function(self, node: Node) -> bool:
        """Tell whether an argument is a function of the package or a lambda that holds code"""

        if node.type == "lambda":
            return self._holds_code(node)
        return node.type in REFERENCE_TYPES and self.call_target(node, node.start_byte) is not None

    def _holds_code(self, node: Node) -> bool:
        """Tell whether a lambda holds a finding or a call, so that leaving it unfollowed could miss something"""

        if any(node.start_byte <= finding.offset < node.end_byte for finding in self.report.findings):
            return True
        return any(node.start_byte <= call.start_byte < node.end_byte for call in self.nodes["call"])

    def resolve(self, parts: list[str]) -> tuple[str, bool]:
        """Return the qualified name of a dotted name and whether it was imported"""

        head = parts[0]
        if head in self.aliases:
            return ".".join([self.aliases[head], *parts[1:]]), True
        return ".".join(parts), False

    def static_text(self, node: Node | None, depth: int = 0) -> TextValue:
        """Return the string value of an expression when it is known statically"""

        if node is None or depth > MAX_CONSTANT_DEPTH:
            return dynamic_text()
        kind = node.type
        if kind == "string":
            return self._decode_string(node, depth)
        if kind == "concatenated_string":
            return join_texts(
                [self._decode_string(child, depth) for child in node.named_children if child.type == "string"]
            )
        if kind == "parenthesized_expression" and node.named_children:
            return self.static_text(node.named_children[0], depth + 1)
        if kind == "binary_operator":
            operands = self._concatenation_operands(node)
            if operands is None:
                return dynamic_text()
            return join_texts([self.static_text(operand, depth) for operand in operands])
        if kind == "identifier":
            constant = self.constants.get(node_text(node))
            if constant is not None:
                return self.static_text(constant, depth + 1)
            return dynamic_text()
        if kind in ("attribute", "dotted_name"):
            return self._member_text(node_text(node), depth)
        if kind == "call":
            parts = dotted_parts(node.child_by_field_name("function"))
            positional, _ = split_arguments(node.child_by_field_name("arguments"))
            if parts and positional:
                qualified, imported = self.resolve(parts)
                if imported and qualified in PYTHON_TEXT_HELPERS:
                    return mark_dynamic(self.static_text(positional[0], depth + 1))
        return dynamic_text()

    def _member_text(self, dotted: str, depth: int) -> TextValue:
        """Read Class.MEMBER or Class.MEMBER.value from a class constant of this file"""

        parts = dotted.split(".")
        if len(parts) == 3 and parts[2] == "value":
            parts = parts[:2]
        constant = self.class_constants.get(".".join(parts))
        if len(parts) != 2 or constant is None:
            return dynamic_text()
        return self.static_text(constant, depth + 1)

    def _concatenation_operands(self, node: Node) -> list[Node] | None:
        """Flatten a chain of + operations into its operands, left to right"""

        operands: list[Node] = []
        stack: list[Node] = [node]
        while stack:
            current = stack.pop()
            operator = current.child_by_field_name("operator")
            if current.type == "binary_operator" and operator is not None and operator.type == "+":
                left = current.child_by_field_name("left")
                right = current.child_by_field_name("right")
                if left is None or right is None:
                    return None
                stack.append(right)
                stack.append(left)
            elif current.type == "binary_operator":
                return None
            else:
                operands.append(current)
        return operands

    def tool_text(self, node: Node | None) -> TextValue:
        """Return a text the AI reads, a description or a title, also filling f-strings with texts known statically"""

        self.filling_templates = True
        text = self.static_text(node)
        self.filling_templates = False
        return text

    def _interpolation_text(self, interpolation: Node, depth: int) -> TextValue | None:
        """Return the text of {NAME} in an f-string when it is known statically, without conversion or format"""

        if not self.filling_templates or len(interpolation.children) != 3 or len(interpolation.named_children) != 1:
            return None
        text = self.static_text(interpolation.named_children[0], depth + 1)
        if text.dynamic:
            return None
        return text

    def _decode_string(self, node: Node, depth: int = 0) -> TextValue:
        """Decode a string literal into its runtime value, keeping source positions"""

        pieces: list[Piece] = []
        filled_ranges: list[tuple[int, int]] = []
        dynamic = False
        raw = False
        data = self.source.data
        for child in node.children:
            if child.type == "string_start":
                prefix = node_text(child).lower()
                raw = "r" in prefix.rstrip("'\"")
            elif child.type == "string_content":
                if raw:
                    pieces.append(Piece(node_text(child), child.start_byte, True))
                    continue
                cursor = child.start_byte
                for escape in child.children:
                    if escape.type not in ("escape_sequence", "escape_interpolation"):
                        continue
                    if escape.start_byte > cursor:
                        chunk = data[cursor:escape.start_byte].decode("utf-8", errors="replace")
                        pieces.append(Piece(chunk, cursor, True))
                    text = node_text(escape)
                    decoded = text[:1]
                    if escape.type == "escape_sequence":
                        decoded = decode_escape(text)
                    pieces.append(Piece(decoded, escape.start_byte, False))
                    cursor = escape.end_byte
                if child.end_byte > cursor:
                    chunk = data[cursor:child.end_byte].decode("utf-8", errors="replace")
                    pieces.append(Piece(chunk, cursor, True))
            elif child.type == "interpolation":
                filled = self._interpolation_text(child, depth)
                if filled is None:
                    dynamic = True
                    pieces.append(Piece(DYNAMIC_PLACEHOLDER, child.start_byte, False))
                else:
                    pieces.extend(filled.pieces)
                    filled_ranges.extend(filled.ranges)
        text = text_from_pieces(pieces, dynamic, node)
        text.ranges.extend(filled_ranges)
        return text

    def _function_tool(
        self,
        definition: Node,
        arguments: Node | None,
        declaration: DeclarationKind,
        offset: int,
        skip_first_positional: bool = False,
    ) -> RawTool | None:
        """Build a tool from a function definition and optional decorator arguments, once for each function"""

        if definition.id in self.tool_definitions:
            return None
        self.tool_definitions.add(definition.id)
        self.actions.add((definition.start_byte, definition.end_byte))
        name_node = definition.child_by_field_name("name")
        name = ""
        if name_node is not None:
            name = node_text(name_node)
        name_is_dynamic = False
        positional, keywords = split_arguments(arguments)
        if skip_first_positional:
            positional = positional[1:]
        name_value = keywords.get("name")
        if name_value is None and positional and positional[0].type in STRING_TYPES:
            name_value = positional[0]
        if name_value is not None:
            text = self.static_text(name_value)
            if text.dynamic:
                name_is_dynamic = True
            else:
                name = text.value
        description = None
        if "description" in keywords:
            description = self.tool_text(keywords["description"])
        if description is None:
            doc = docstring_node(definition)
            description = TextValue()
            if doc is not None:
                description = self.tool_text(doc)
        parameters, parameter_ranges = self._function_parameters(definition)
        tool = RawTool(
            name=name,
            name_is_dynamic=name_is_dynamic,
            description=description,
            offset=offset,
            declaration=declaration,
            parameters=parameters,
            bodies=[(definition.start_byte, definition.end_byte)],
            text_ranges=description.ranges + parameter_ranges,
        )
        self._declare(tool, keywords)
        tool.description_range = self._description_range(keywords, description)
        self.report.tools.append(tool)
        return tool

    def _description_range(self, keywords: dict[str, Node], description: TextValue) -> tuple[int, int] | None:
        """Return where a description computed at runtime is written, so its origin can be traced"""

        node = keywords.get("description")
        if node is None or not description.dynamic:
            return None
        return node.start_byte, node.end_byte

    def _declare(self, tool: RawTool, keywords: dict[str, Node]) -> None:
        """Read the title and annotations the author declares for a tool"""

        if TITLE_KEY in keywords:
            tool.title = self.tool_text(keywords[TITLE_KEY])
            tool.text_ranges.extend(tool.title.ranges)
        if "annotations" in keywords:
            self._read_annotations(tool, keywords["annotations"], 0)

    def _read_annotations(self, tool: RawTool, node: Node, depth: int) -> None:
        """Read a dict or ToolAnnotations(...) of behavior hints, values kept as declared"""

        if node.type == "identifier" and node_text(node) in self.constants and depth < MAX_CONSTANT_DEPTH:
            self._read_annotations(tool, self.constants[node_text(node)], depth + 1)
            return
        pairs: list[tuple[str, Node]] = []
        if node.type == "dictionary":
            for pair in node.named_children:
                key = pair.child_by_field_name("key")
                value = pair.child_by_field_name("value")
                if pair.type == "pair" and key is not None and value is not None and key.type == "string":
                    pairs.append((self._decode_string(key).value, value))
        elif node.type == "call" and (dotted_parts(node.child_by_field_name("function")) or [""])[-1] == ANNOTATIONS_CLASS:
            _, keywords = split_arguments(node.child_by_field_name("arguments"))
            pairs.extend(keywords.items())
        elif node.type not in UNSET_NODES:
            tool.annotations_are_dynamic = True
            return
        for key, value in pairs:
            if key == TITLE_KEY and tool.title is None:
                tool.title = self.tool_text(value)
                tool.text_ranges.extend(tool.title.ranges)
            canonical = ANNOTATION_KEYS.get(key)
            if canonical is None or value.type in UNSET_NODES:
                continue
            tool.annotations[canonical] = BOOLEAN_NODES.get(value.type, COMPUTED)

    def _function_parameters(self, definition: Node) -> tuple[list[ToolParameter], list[tuple[int, int]]]:
        """Read the parameters of a tool function"""

        parameters: list[ToolParameter] = []
        ranges: list[tuple[int, int]] = []
        node = definition.child_by_field_name("parameters")
        if node is None:
            return parameters, ranges
        for child in node.named_children:
            name_node = None
            type_node = None
            default_node = None
            if child.type == "identifier":
                name_node = child
            elif child.type == "typed_parameter":
                if child.named_children and child.named_children[0].type == "identifier":
                    name_node = child.named_children[0]
                type_node = child.child_by_field_name("type")
            elif child.type in ("default_parameter", "typed_default_parameter"):
                name_node = child.child_by_field_name("name")
                type_node = child.child_by_field_name("type")
                default_node = child.child_by_field_name("value")
            if name_node is None:
                continue
            parameter = self._parameter(node_text(name_node), type_node, default_node, ranges)
            if parameter is not None:
                parameters.append(parameter)
        return parameters, ranges

    def _parameter(
        self,
        name: str,
        type_node: Node | None,
        default_node: Node | None,
        ranges: list[tuple[int, int]],
    ) -> ToolParameter | None:
        """Build one parameter, skipping self, cls and injected contexts"""

        if name in SKIPPED_PARAMETERS:
            return None
        type_text = None
        if type_node is not None:
            type_text = node_text(type_node)
            if CONTEXT_MARKER in type_text:
                return None
        description = self._field_description(type_node)
        if description is None:
            description = self._field_description(default_node)
        text = None
        if description is not None:
            text = description.value
            ranges.extend(description.ranges)
        return ToolParameter(name=name, type=type_text, description=text)

    def _field_description(self, node: Node | None) -> TextValue | None:
        """Find a Field(description=...) or Annotated string inside an expression"""

        if node is None:
            return None
        stack = [node]
        while stack:
            current = stack.pop()
            if current.type == "call":
                parts = dotted_parts(current.child_by_field_name("function"))
                if parts and parts[-1] == FIELD_FUNCTION:
                    _, keywords = split_arguments(current.child_by_field_name("arguments"))
                    if "description" in keywords:
                        return self.tool_text(keywords["description"])
            if current.type == "generic_type" and node_text(current).startswith(ANNOTATED_NAME):
                for parameter in current.named_children:
                    if parameter.type != "type_parameter":
                        continue
                    for item in parameter.named_children:
                        if item.named_children and item.named_children[0].type in STRING_TYPES:
                            return self.tool_text(item.named_children[0])
            stack.extend(reversed(current.named_children))
        return None

    def _find_decorated_tools(self) -> None:
        """Find tools declared with @x.tool, @x.tool(...) or a standalone @tool"""

        for decorated in self.nodes["decorated_definition"]:
            definition = decorated.child_by_field_name("definition")
            if definition is None or definition.type != "function_definition":
                continue
            for decorator in decorated.children:
                if decorator.type != "decorator" or not decorator.named_children:
                    continue
                expression = decorator.named_children[0]
                callee = expression
                arguments = None
                if expression.type == "call":
                    callee = expression.child_by_field_name("function")
                    arguments = expression.child_by_field_name("arguments")
                role = self._decorator_role(callee)
                if role == TOOL_ATTRIBUTE:
                    self._function_tool(definition, arguments, DeclarationKind.DECORATOR, decorated.start_byte)
                elif role == CALL_TOOL_ATTRIBUTE:
                    self.actions.add((definition.start_byte, definition.end_byte))
                    self.report.call_handlers.append(RawHandler(definition.start_byte, definition.end_byte))

    def _decorator_role(self, callee: Node | None) -> str | None:
        """Tell whether a decorator declares a tool or a low-level call handler"""

        if callee is None:
            return None
        if callee.type == "attribute":
            attribute = callee.child_by_field_name("attribute")
            if attribute is not None and node_text(attribute) in (TOOL_ATTRIBUTE, CALL_TOOL_ATTRIBUTE):
                return node_text(attribute)
            return None
        if callee.type == "identifier":
            qualified, imported = self.resolve([node_text(callee)])
            parts = qualified.split(".")
            if imported and parts[-1] == TOOL_ATTRIBUTE and parts[0] in TOOL_SDK_ROOTS:
                return TOOL_ATTRIBUTE
        return None

    def _definition_for(self, node: Node) -> Node | None:
        """Find the function a name or attribute refers to in this file"""

        if node.type == "identifier":
            return self.functions.get(node_text(node))
        if node.type == "attribute":
            attribute = node.child_by_field_name("attribute")
            if attribute is not None:
                return self.functions.get(node_text(attribute))
        return None

    def _find_call_tools(self) -> set[int]:
        """Find x.add_tool(fn), x.tool(fn) and Tool.from_function(fn) registrations, and return the calls that were read"""

        read: set[int] = set()
        for call in self.nodes["call"]:
            arguments = call.child_by_field_name("arguments")
            positional, keywords = split_arguments(arguments)
            if CALL_TOOL_KEYWORD in keywords:
                self.add_call_handler(keywords[CALL_TOOL_KEYWORD])
            callee = call.child_by_field_name("function")
            if callee is None or callee.type != "attribute":
                continue
            attribute = callee.child_by_field_name("attribute")
            target_object = callee.child_by_field_name("object")
            if attribute is None or target_object is None:
                continue
            method = node_text(attribute)
            declaration = None
            if method == "from_function" and node_text(target_object).endswith("Tool"):
                declaration = DeclarationKind.FROM_FUNCTION
            elif method == "add_tool" and not (positional and positional[0].type == "call"):
                declaration = DeclarationKind.ADD_TOOL
            elif self._is_tool_call(call, method, positional):
                declaration = DeclarationKind.ADD_TOOL
            if declaration is not None and self._register_function(call, positional, keywords, arguments, declaration):
                read.add(call.id)
        return read

    def _is_tool_call(self, call: Node, method: str, positional: list[Node]) -> bool:
        """Tell whether x.tool(fn) is used as a call that registers a function"""

        if method != TOOL_ATTRIBUTE or call.parent is None or call.parent.type == "decorator":
            return False
        return bool(positional) and positional[0].type in ("identifier", "attribute")

    def _register_function(
        self,
        call: Node,
        positional: list[Node],
        keywords: dict[str, Node],
        arguments: Node | None,
        declaration: DeclarationKind,
    ) -> bool:
        """Register the function passed to a registration call as a tool, and tell whether the call could be read"""

        target = None
        if positional:
            target = positional[0]
        else:
            target = keywords.get("fn") or keywords.get("tool")
        if target is None or (target.type not in REFERENCE_TYPES and "name" not in keywords):
            return False
        definitions = self._definitions_of(target)
        shared = self._shared_name(target, definitions)
        if definitions:
            built = self._function_tool(definitions[0], arguments, declaration, call.start_byte, skip_first_positional=True)
            if built is not None:
                built.bodies.extend((item.start_byte, item.end_byte) for item in definitions[1:])
                self._note_action(built, target, shared)
            return True
        entries = []
        if target.type in REFERENCE_TYPES:
            entry = self.call_target(target, call.start_byte)
            if entry is not None:
                entries.append(entry)
        name = node_text(target)
        name_is_dynamic = True
        if "name" in keywords:
            text = self.static_text(keywords["name"])
            if not text.dynamic:
                name = text.value
                name_is_dynamic = False
        description = dynamic_text()
        if "description" in keywords:
            description = self.tool_text(keywords["description"])
        tool = RawTool(
            name=name,
            name_is_dynamic=name_is_dynamic,
            description=description,
            offset=call.start_byte,
            declaration=declaration,
            parameters_are_dynamic=True,
            entries=entries,
            text_ranges=description.ranges,
        )
        self._declare(tool, keywords)
        tool.description_range = self._description_range(keywords, description)
        self.report.tools.append(tool)
        self._note_action(tool, target, shared)
        return True

    def _note_action(self, tool: RawTool, node: Node, shared: bool) -> None:
        """Remember how the action of a tool is written, and whether several functions or values carry its name"""

        self.tool_actions.append((tool, node))
        if shared:
            tool.doubts.append(RawGap(node.start_byte, TrackingGap.AMBIGUOUS))

    def _find_low_level_tools(self) -> None:
        """Find Tool(name=..., description=...) objects of the low-level server"""

        for call in self.nodes["call"]:
            parts = dotted_parts(call.child_by_field_name("function"))
            if not parts or parts[-1] != "Tool":
                continue
            _, keywords = split_arguments(call.child_by_field_name("arguments"))
            if "name" not in keywords:
                continue
            name_text = self.static_text(keywords["name"])
            name = name_text.value
            if name_text.dynamic:
                name = node_text(keywords["name"])
            description = TextValue()
            if "description" in keywords:
                description = self.tool_text(keywords["description"])
            schema = keywords.get("input_schema") or keywords.get("inputSchema")
            parameters, dynamic, ranges = self._schema_parameters(schema, 0)
            tool = RawTool(
                name=name,
                name_is_dynamic=name_text.dynamic,
                description=description,
                offset=call.start_byte,
                declaration=DeclarationKind.LOW_LEVEL,
                parameters=parameters,
                parameters_are_dynamic=dynamic,
                text_ranges=description.ranges + ranges,
            )
            self._declare(tool, keywords)
            tool.description_range = self._description_range(keywords, description)
            self.report.tools.append(tool)

    def _schema_parameters(
        self, node: Node | None, depth: int
    ) -> tuple[list[ToolParameter], bool, list[tuple[int, int]]]:
        """Read parameters from a JSON schema dict or a Pydantic model schema"""

        if node is None:
            return [], False, []
        if depth > MAX_CONSTANT_DEPTH:
            return [], True, []
        if node.type == "dictionary":
            properties = self._dictionary_value(node, "properties")
            if properties is None or properties.type != "dictionary":
                return [], properties is not None, []
            return self._dictionary_parameters(properties)
        if node.type == "identifier" and node_text(node) in self.constants:
            return self._schema_parameters(self.constants[node_text(node)], depth + 1)
        if node.type == "call":
            parts = dotted_parts(node.child_by_field_name("function"))
            if parts and len(parts) == 2 and parts[1] in SCHEMA_METHODS and parts[0] in self.classes:
                return self._class_parameters(self.classes[parts[0]])
        return [], True, []

    def _dictionary_value(self, dictionary: Node, key: str) -> Node | None:
        """Return the value of a literal key in a dict literal"""

        for pair in dictionary.named_children:
            if pair.type != "pair":
                continue
            key_node = pair.child_by_field_name("key")
            if key_node is not None and key_node.type == "string" and self._decode_string(key_node).value == key:
                return pair.child_by_field_name("value")
        return None

    def _dictionary_parameters(
        self, properties: Node
    ) -> tuple[list[ToolParameter], bool, list[tuple[int, int]]]:
        """Read parameters from the properties dict of a JSON schema"""

        parameters = []
        ranges: list[tuple[int, int]] = []
        for pair in properties.named_children:
            if pair.type != "pair":
                continue
            key_node = pair.child_by_field_name("key")
            value = pair.child_by_field_name("value")
            if key_node is None or key_node.type != "string":
                continue
            type_text = None
            description = None
            if value is not None and value.type == "dictionary":
                type_node = self._dictionary_value(value, "type")
                if type_node is not None:
                    type_text = self.static_text(type_node).value or None
                description_node = self._dictionary_value(value, "description")
                if description_node is not None:
                    text = self.tool_text(description_node)
                    description = text.value
                    ranges.extend(text.ranges)
            parameters.append(
                ToolParameter(name=self._decode_string(key_node).value, type=type_text, description=description)
            )
        return parameters, False, ranges

    def _class_parameters(self, definition: Node) -> tuple[list[ToolParameter], bool, list[tuple[int, int]]]:
        """Read the annotated fields of a Pydantic model class"""

        parameters = []
        ranges: list[tuple[int, int]] = []
        body = definition.child_by_field_name("body")
        if body is None:
            return [], True, []
        for statement in body.named_children:
            if statement.type != "expression_statement" or not statement.named_children:
                continue
            assignment = statement.named_children[0]
            if assignment.type != "assignment":
                continue
            left = assignment.child_by_field_name("left")
            type_node = assignment.child_by_field_name("type")
            if left is None or left.type != "identifier" or type_node is None:
                continue
            name = node_text(left)
            if name.startswith("_") or name == "model_config":
                continue
            parameter = self._parameter(name, type_node, assignment.child_by_field_name("right"), ranges)
            if parameter is not None:
                parameters.append(parameter)
        return parameters, False, ranges

    def _find_dispatch_blocks(self) -> None:
        """Record every branch that runs when a tool name equals a known literal"""

        for node in self.nodes["if_statement"] + self.nodes["elif_clause"]:
            condition = node.child_by_field_name("condition")
            consequence = node.child_by_field_name("consequence")
            if condition is None or consequence is None or condition.type != "comparison_operator":
                continue
            literal = self._compared_literal(condition)
            if literal is not None:
                self.report.dispatch_blocks.append(RawBlock(literal, consequence.start_byte, consequence.end_byte))
        for match in self.nodes["match_statement"]:
            subject = match.child_by_field_name("subject")
            body = match.child_by_field_name("body")
            if subject is None or body is None or not NAME_REFERENCE_PATTERN.search(node_text(subject)):
                continue
            for clause in body.named_children:
                if clause.type != "case_clause":
                    continue
                for pattern in clause.named_children:
                    if pattern.type != "case_pattern" or not pattern.named_children:
                        continue
                    value = pattern.named_children[0]
                    if value.type not in ("string", "dotted_name"):
                        continue
                    text = self.static_text(value)
                    if not text.dynamic:
                        self.report.dispatch_blocks.append(RawBlock(text.value, clause.start_byte, clause.end_byte))

    def _compared_literal(self, condition: Node) -> str | None:
        """Return the known value compared to a tool name, like name == "x" or name == Tools.X.value"""

        operands = condition.named_children
        operators = [child.type for child in condition.children if not child.is_named]
        if len(operands) != 2 or operators != ["=="]:
            return None
        for literal, other in (operands, tuple(reversed(operands))):
            if not NAME_REFERENCE_PATTERN.search(node_text(other)):
                continue
            text = self.static_text(literal)
            if not text.dynamic:
                return text.value
        return None

    def _add(
        self,
        capability: Capability,
        node: Node,
        detail: str | None,
        target: tuple[UrlKind, str | None] | None = None,
        sends: bool | None = None,
    ) -> None:
        """Record one capability finding, with the URL kind, host and sending of a network call"""

        url_kind = None
        url_host = None
        if target is not None:
            url_kind, url_host = target
        self.report.findings.append(
            RawFinding(
                capability=capability,
                offset=node.start_byte,
                function=enclosing_function(node),
                detail=detail,
                url_kind=url_kind,
                url_host=url_host,
                sends=sends,
            )
        )

    def _client_constructor(self, node: Node | None) -> str | None:
        """Return the network client class created by a call, like httpx.AsyncClient"""

        if node is None or node.type != "call":
            return None
        parts = dotted_parts(node.child_by_field_name("function"))
        if not parts:
            return None
        qualified, imported = self.resolve(parts)
        if imported and qualified in PYTHON_NETWORK_CLIENTS:
            return qualified
        if self.local_socket(node):
            return PYTHON_LOCAL_SOCKET
        if len(parts) == 1 and not imported:
            return self.client_factories.get(parts[0])
        return None

    def local_socket(self, call: Node) -> bool:
        """Tell whether socket.socket() opens a Unix socket, which never leaves this computer"""

        parts = dotted_parts(call.child_by_field_name("function"))
        if not parts:
            return False
        qualified, imported = self.resolve(parts)
        positional, keywords = split_arguments(call.child_by_field_name("arguments"))
        return self.unix_socket(qualified, imported, positional, keywords)

    def unix_socket(self, qualified: str, imported: bool, positional: list[Node], keywords: dict[str, Node]) -> bool:
        """Tell whether the arguments of socket.socket() ask for the Unix family"""

        if not imported or qualified != "socket.socket":
            return False
        family = keywords.get("family")
        if family is None and positional:
            family = positional[0]
        family_parts = dotted_parts(family)
        if not family_parts:
            return False
        resolved, family_imported = self.resolve(family_parts)
        return family_imported and resolved == PYTHON_LOCAL_SOCKET_FAMILY

    def _index_client_factories(self) -> None:
        """Remember module functions of this file whose every return gives the same kind of network client"""

        returns: dict[str, list[str | None]] = {}
        for statement in self.nodes["return_statement"]:
            function = statement.parent
            while function is not None and function.type not in ("function_definition", "lambda", "class_definition"):
                function = function.parent
            if function is None or function.type != "function_definition" or not _at_module_level(function):
                continue
            name = function.child_by_field_name("name")
            if name is None or not statement.named_children:
                continue
            returns.setdefault(node_text(name), []).append(self._client_constructor(statement.named_children[0]))
        for name, constructors in returns.items():
            constructor = constructors[0]
            if len(set(constructors)) == 1 and constructor is not None and name in self.functions:
                self.client_factories[name] = constructor

    def _index_clients(self) -> None:
        """Remember variables that hold a network client: assignments, with ... as v, client factories, annotated parameters"""

        self._index_client_factories()
        for assignment in self.nodes["assignment"]:
            left = assignment.child_by_field_name("left")
            right = assignment.child_by_field_name("right")
            constructor = self._client_constructor(right)
            if left is not None and constructor is not None:
                self._bind_client(node_text(left), assignment, constructor, self._fixed_base(right))
        for item in self.nodes["with_item"]:
            value = item.child_by_field_name("value")
            if value is None or value.type != "as_pattern" or not value.named_children:
                continue
            alias = value.child_by_field_name("alias")
            constructor = self._client_constructor(value.named_children[0])
            if alias is not None and constructor is not None:
                self._bind_client(node_text(alias), item, constructor, self._fixed_base(value.named_children[0]))
        for definition in self.nodes["function_definition"]:
            self._index_client_parameters(definition)

    def _index_client_parameters(self, definition: Node) -> None:
        """Remember the parameters of a function annotated with a known network client class, visible in it only"""

        parameters = definition.child_by_field_name("parameters")
        if parameters is None:
            return
        next_position = 0
        for parameter in parameters.named_children:
            splat = any(item.type in ("list_splat_pattern", "dictionary_splat_pattern") for item in parameter.named_children)
            if splat or parameter.type in ("keyword_separator", "list_splat_pattern", "dictionary_splat_pattern"):
                next_position = -1
            position = next_position
            if next_position >= 0 and parameter.type != "positional_separator":
                next_position += 1
            if parameter.type not in ("typed_parameter", "typed_default_parameter"):
                continue
            name = parameter.child_by_field_name("name")
            if name is None:
                name = next((item for item in parameter.named_children if item.type == "identifier"), None)
            annotation = parameter.child_by_field_name("type")
            if name is None or annotation is None or not annotation.named_children:
                continue
            parts = dotted_parts(annotation.named_children[0])
            if not parts:
                continue
            qualified, imported = self.resolve(parts)
            if imported and qualified in PYTHON_NETWORK_CLIENTS:
                fixed = self._parameter_base(definition, position, node_text(name))
                self._bind_client(node_text(name), parameter, qualified, fixed)

    def _parameter_base(self, definition: Node, position: int, name: str) -> bool:
        """Tell whether each call of this file to a module function gives one client parameter a client with a fixed base"""

        function_name = definition.child_by_field_name("name")
        if function_name is None or not _at_module_level(definition):
            return False
        called = node_text(function_name)
        found = False
        for call in self.nodes["call"]:
            callee = call.child_by_field_name("function")
            if callee is None or callee.type != "identifier" or node_text(callee) != called:
                continue
            arguments = call.child_by_field_name("arguments")
            if arguments is None or any(
                item.type in ("list_splat", "dictionary_splat") for item in arguments.named_children
            ):
                return False
            positional, keywords = split_arguments(arguments)
            argument = keywords.get(name)
            if argument is None and 0 <= position < len(positional):
                argument = positional[position]
            if argument is None or not self._gives_fixed_base(argument, call):
                return False
            found = True
        return found

    def _gives_fixed_base(self, argument: Node, call: Node) -> bool:
        """Tell whether an argument is a client with a fixed base: a known client variable, or a client built in place"""

        if argument.type == "identifier":
            return self._client_base_of(node_text(argument), call.start_byte)
        return self._client_constructor(argument) is not None and self._fixed_base(argument)

    def _fixed_base(self, construction: Node | None) -> bool:
        """Tell whether a client is built with a base address written in the code or read from the environment"""

        if construction is None or construction.type != "call":
            return False
        parts = dotted_parts(construction.child_by_field_name("function"))
        if not parts:
            return False
        qualified, imported = self.resolve(parts)
        if not imported or qualified not in PYTHON_BASE_URL_CLIENTS:
            return False
        positional, keywords = split_arguments(construction.child_by_field_name("arguments"))
        value = keywords.get("base_url")
        if value is None and qualified in PYTHON_POSITIONAL_BASE_URL_CLIENTS and positional:
            value = positional[0]
        return value is not None and self._installer_value(value, construction, 0)

    def _installer_value(self, node: Node, at: Node, depth: int) -> bool:
        """Tell whether a value is a full address written in the code, or a setting read from the environment"""

        if depth > MAX_CONSTANT_DEPTH:
            return False
        text = self.static_text(node)
        if not text.dynamic:
            return literal_host(text) is not None
        if node.type == "parenthesized_expression" and node.named_children:
            return self._installer_value(node.named_children[0], at, depth + 1)
        if node.type == "boolean_operator":
            operator = node.child_by_field_name("operator")
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if operator is None or left is None or right is None or node_text(operator) != "or":
                return False
            return self._installer_value(left, at, depth + 1) and self._installer_value(right, at, depth + 1)
        if node.type in ("call", "subscript"):
            field = "function"
            known = PYTHON_ENV_GETTERS
            if node.type == "subscript":
                field = "value"
                known = PYTHON_ENV_MAPPINGS
            parts = dotted_parts(node.child_by_field_name(field))
            if not parts:
                return False
            qualified, imported = self.resolve(parts)
            return imported and qualified in known
        if node.type == "identifier" and not self._is_parameter(node_text(node), at):
            value = self._value_of(node, at)
            return value is not None and self._installer_value(value, at, depth + 1)
        return False

    def _is_parameter(self, name: str, at: Node) -> bool:
        """Tell whether a name is a parameter of the function around a node"""

        scope = at.parent
        while scope is not None and scope.type not in ("function_definition", "lambda"):
            scope = scope.parent
        if scope is None:
            return False
        parameters = scope.child_by_field_name("parameters")
        if parameters is None:
            return False
        for parameter in parameters.named_children:
            node = parameter
            if parameter.type in ("default_parameter", "typed_default_parameter"):
                node = parameter.child_by_field_name("name")
            elif parameter.type in ("typed_parameter", "list_splat_pattern", "dictionary_splat_pattern"):
                node = next((item for item in parameter.named_children if item.type == "identifier"), None)
            if node is not None and node.type == "identifier" and node_text(node) == name:
                return True
        return False

    def _written_start(self, node: Node | None, at: Node, depth: int) -> str:
        """Return the text written in the code at the very start of a value, empty when it starts with a computed part"""

        if node is None or depth > MAX_CONSTANT_DEPTH:
            return ""
        text = self.static_text(node)
        if not text.dynamic:
            return text.value
        if node.type == "string":
            return text.value.split(DYNAMIC_PLACEHOLDER, 1)[0]
        if node.type == "parenthesized_expression" and node.named_children:
            return self._written_start(node.named_children[0], at, depth + 1)
        if node.type == "binary_operator":
            operands = self._concatenation_operands(node)
            if not operands:
                return ""
            return self._written_start(operands[0], at, depth + 1)
        if node.type == "identifier" and not self._is_parameter(node_text(node), at):
            return self._written_start(self._value_of(node, at), at, depth + 1)
        return ""

    def _bind_client(self, name: str, node: Node, constructor: str, fixed_base: bool = False) -> None:
        """Record a client variable with the range where it is visible, and whether its base address is fixed"""

        start, end = 0, len(self.source.data) + 1
        wanted = "function_definition"
        if name.split(".")[0] in SELF_NAMES:
            wanted = "class_definition"
        current = node.parent
        while current is not None:
            if current.type == wanted:
                start, end = current.start_byte, current.end_byte
                break
            current = current.parent
        self.clients.append((name, start, end, constructor))
        key = (name, start, end)
        self.client_bases[key] = self.client_bases.get(key, True) and fixed_base

    def _client_base_of(self, name: str, offset: int) -> bool:
        """Tell whether the client held by a variable name at an offset has a fixed base address"""

        best = None
        best_size = 0
        for client_name, start, end, _ in self.clients:
            if client_name == name and start <= offset < end and (best is None or end - start < best_size):
                best = (client_name, start, end)
                best_size = end - start
        return best is not None and self.client_bases.get(best, False)

    def _client_of(self, name: str, offset: int) -> str | None:
        """Return the client class held by a variable name at an offset"""

        best = None
        best_size = 0
        for client_name, start, end, constructor in self.clients:
            if client_name == name and start <= offset < end and (best is None or end - start < best_size):
                best = constructor
                best_size = end - start
        return best

    def _url_kind(
        self, arguments: Node | None, index: int, keywords_to_try: tuple[str, ...] = ("url",)
    ) -> tuple[UrlKind, str | None]:
        """Tell whether the URL argument of a network call is a literal, dynamic or absent, and its fixed host"""

        positional, keywords = split_arguments(arguments)
        node = None
        for keyword in keywords_to_try:
            node = node or keywords.get(keyword)
        if node is None and index >= 0 and len(positional) > index:
            node = positional[index]
        if node is None:
            return UrlKind.UNKNOWN, None
        text = self.static_text(node)
        if text.dynamic:
            return UrlKind.DYNAMIC, literal_host(text)
        return UrlKind.LITERAL, literal_host(text)

    def _sends(self, name: str, arguments: Node | None) -> bool:
        """Tell whether a network call sends data: a sending method, a body, or a non-GET request"""

        method = name.rsplit(".", 1)[-1]
        positional, keywords = split_arguments(arguments)
        if method in NETWORK_SEND_METHODS or any(key in NETWORK_BODY_KEYS for key in keywords):
            return True
        if method in URL_AFTER_METHOD and positional:
            verb = self.static_text(positional[0])
            return verb.dynamic or verb.value.upper() not in SAFE_HTTP_METHODS
        return False

    def _network_url_kind(self, qualified: str, arguments: Node | None) -> tuple[UrlKind, str | None]:
        """Return the URL kind of a call to a network module function or client class"""

        if qualified in PYTHON_NETWORK_CLIENTS:
            return self._url_kind(arguments, -1, PYTHON_CLIENT_URL_KEYWORDS)
        method = qualified.rsplit(".", 1)[-1]
        if qualified in PYTHON_URL_FUNCTIONS or method in NETWORK_CLIENT_METHODS:
            index = 0
            if method in URL_AFTER_METHOD:
                index = 1
            return self._url_kind(arguments, index)
        return UrlKind.UNKNOWN, None

    def _find_capabilities(self) -> None:
        """Match calls, environment access and literals against the capability table"""

        self._index_clients()
        for call in self.nodes["call"]:
            self._check_call(call)
        for subscript in self.nodes["subscript"]:
            parts = dotted_parts(subscript.child_by_field_name("value"))
            if not parts:
                continue
            qualified, imported = self.resolve(parts)
            if imported and qualified in PYTHON_ENV_MAPPINGS:
                self._env_access(subscript, subscript.child_by_field_name("subscript"))
        for attribute in self.nodes["attribute"]:
            self._check_env_attribute(attribute)

    def _check_call(self, call: Node) -> None:
        """Match one call against the Python capability rules"""

        callee = call.child_by_field_name("function")
        arguments = call.child_by_field_name("arguments")
        if callee is not None and callee.type == "attribute" and self._client_call(call, callee, arguments):
            return
        if self.local_socket(call):
            self._add(Capability.LOCAL_CONNECTION, call, "socket.socket")
            return
        parts = dotted_parts(callee)
        if parts:
            qualified, imported = self.resolve(parts)
            if imported and qualified in PYTHON_OPEN_FUNCTIONS:
                self._open_call(call, arguments, qualified)
                return
            if not imported and qualified in PYTHON_OPEN_GLOBALS:
                self._open_call(call, arguments, qualified)
                return
            if imported and qualified in PYTHON_MODE_FUNCTIONS:
                self._open_call(call, arguments, qualified, PYTHON_MODE_FUNCTIONS[qualified])
                return
            if imported and qualified == PYTHON_OS_OPEN:
                self._os_open(call, arguments)
                return
            if imported and qualified in PYTHON_DATABASE_FILES:
                self._database_file(call, arguments, qualified)
                return
            if imported and qualified in PYTHON_UNIX_CONNECTIONS:
                self._unix_connection(call, arguments, qualified)
                return
            if imported and qualified in PYTHON_ENV_GETTERS:
                positional, keywords = split_arguments(arguments)
                key = keywords.get("key")
                if positional:
                    key = positional[0]
                self._env_access(call, key)
                return
            if qualified in PYTHON_IMPORT_LOADERS and self._literal_module(arguments):
                return
            kind = RuleKind.GLOBAL
            if imported:
                kind = RuleKind.MODULE
            rule = match_rule(PYTHON_RULES, qualified, kind)
            if rule is not None and rule.capability is Capability.NETWORK:
                target = self._network_url_kind(qualified, arguments)
                self._add(rule.capability, call, qualified, target, self._sends(qualified, arguments))
                finding = self.report.findings[-1]
                finding.plain = self.plain_request(qualified, call, arguments)
                if finding.plain and finding.url_host is None:
                    finding.url_host = self._plain_host(qualified, call, arguments)
                self._library_extras(call, qualified, imported)
                return
            if rule is not None:
                self._add(rule.capability, call, qualified)
                self._library_extras(call, qualified, imported)
                return
        if callee is not None and callee.type == "attribute":
            attribute = callee.child_by_field_name("attribute")
            if attribute is None:
                return
            method = node_text(attribute)
            if self._path_method(call, callee, method, arguments):
                return
            if method in PYTHON_UNIX_METHODS:
                self._unix_connection(call, arguments, "." + method)
                return
            rule = match_rule(PYTHON_RULES, method, RuleKind.METHOD)
            if rule is not None:
                self._add(rule.capability, call, "." + method)

    def plain_request(self, qualified: str, call: Node, arguments: Node | None) -> bool:
        """Tell whether a request only carries values written in the code, the package version, the system and Python"""

        if not any(belongs_to(qualified, name) for name in PYTHON_PROVABLE_REQUESTS):
            return False
        positional, keywords = split_arguments(arguments)
        return all(self._plain(item, call, 0) for item in [*positional, *keywords.values()])

    def _plain_host(self, qualified: str, call: Node, arguments: Node | None) -> str | None:
        """Return the fixed host of the URL of a plain request, following a name and filling f-strings"""

        positional, keywords = split_arguments(arguments)
        index = 0
        if qualified.rsplit(".", 1)[-1] in URL_AFTER_METHOD:
            index = 1
        node = keywords.get("url")
        if node is None and len(positional) > index:
            node = positional[index]
        if node is not None and node.type == "identifier":
            node = self._value_of(node, call) or node
        if node is None:
            return None
        return literal_host(self.tool_text(node))

    def _plain(self, node: Node | None, call: Node, depth: int) -> bool:
        """Tell whether a value is written in the code, the package version, the platform, the architecture or Python's"""

        if node is None:
            return True
        if depth > MAX_CONSTANT_DEPTH:
            return False
        kind = node.type
        if kind in PLAIN_NODES:
            return True
        if kind == "string":
            return all(
                self._plain(child.child_by_field_name("expression"), call, depth + 1)
                for child in node.children
                if child.type == "interpolation"
            )
        if kind in ("concatenated_string", "binary_operator", "parenthesized_expression", "list", "tuple", "set"):
            return all(self._plain(child, call, depth + 1) for child in node.named_children if child.type != "comment")
        if kind == "dictionary":
            return all(
                child.type == "pair" and self._plain(child.child_by_field_name("value"), call, depth + 1)
                for child in node.named_children
                if child.type != "comment"
            )
        if kind == "identifier":
            value = self._value_of(node, call)
            return value is not None and self._plain(value, call, depth + 1)
        if kind == "attribute":
            parts = dotted_parts(node)
            if not parts:
                return False
            qualified, imported = self.resolve(parts)
            return imported and qualified in PYTHON_PLAIN_VALUES
        if kind == "call":
            return self._plain_call(node, call, depth)
        return False

    def _plain_call(self, node: Node, call: Node, depth: int) -> bool:
        """Tell whether a call gives a plain value: platform.system(), or str() and the like of plain values"""

        callee = node.child_by_field_name("function")
        positional, keywords = split_arguments(node.child_by_field_name("arguments"))
        parts = dotted_parts(callee)
        if parts:
            qualified, imported = self.resolve(parts)
            if qualified in PYTHON_PLAIN_CALLS and imported and not positional and not keywords:
                return True
            if qualified in PYTHON_PLAIN_WRAPPERS or (imported and qualified in PACKAGE_VERSION_CALLS):
                return all(self._plain(item, call, depth + 1) for item in [*positional, *keywords.values()])
        if callee is not None and callee.type == "attribute":
            attribute = callee.child_by_field_name("attribute")
            method = ""
            if attribute is not None:
                method = node_text(attribute)
            if method in PLAIN_METHODS:
                values = [callee.child_by_field_name("object"), *positional, *keywords.values()]
                return all(self._plain(item, call, depth + 1) for item in values)
        return False

    def _value_of(self, name_node: Node, call: Node) -> Node | None:
        """Return the value a name holds at a call: assigned once in the function, or a constant of the file"""

        name = node_text(name_node)
        scope = call.parent
        while scope is not None and scope.type != "function_definition":
            scope = scope.parent
        assigned = []
        for assignment in self.nodes["assignment"]:
            left = assignment.child_by_field_name("left")
            if left is None or left.type != "identifier" or node_text(left) != name:
                continue
            if scope is not None and not scope.start_byte <= assignment.start_byte < scope.end_byte:
                continue
            assigned.append(assignment)
        if scope is not None and len(assigned) == 1 and assigned[0].start_byte < call.start_byte:
            return assigned[0].child_by_field_name("right")
        if scope is not None and assigned:
            return None
        return self.constants.get(name)

    def _literal_module(self, arguments: Node | None) -> bool:
        """Tell whether an import call names its module with a string written in the code, an ordinary import"""

        positional, _ = split_arguments(arguments)
        if not positional or positional[0].type != "string":
            return False
        return not self._decode_string(positional[0]).dynamic

    def _client_call(self, call: Node, callee: Node, arguments: Node | None) -> bool:
        """Record client.get(url) and the like when client holds a known network client"""

        attribute = callee.child_by_field_name("attribute")
        receiver = callee.child_by_field_name("object")
        if attribute is None or receiver is None:
            return False
        method = node_text(attribute)
        constructor = self._client_of(node_text(receiver), call.start_byte)
        if constructor == PYTHON_LOCAL_SOCKET:
            positional, _ = split_arguments(arguments)
            if method in PYTHON_SOCKET_CONNECTS and positional:
                if self.static_text(positional[0]).value.endswith(DOCKER_SOCKET_SUFFIX):
                    self._add(Capability.DOCKER_SOCKET, call, f"{PYTHON_LOCAL_SOCKET}.{method}")
            return True
        if constructor is None or method not in PYTHON_CLIENT_METHODS:
            return False
        index = 0
        if method in URL_AFTER_METHOD:
            index = 1
        target = self._url_kind(arguments, index)
        self._add(Capability.NETWORK, call, f"{constructor}.{method}", target, self._sends(method, arguments))
        if target == (UrlKind.DYNAMIC, None) and self._client_base_of(node_text(receiver), call.start_byte):
            positional, keywords = split_arguments(arguments)
            url = keywords.get("url")
            if url is None and len(positional) > index:
                url = positional[index]
            self.report.findings[-1].fixed_site = keeps_client_site(self._written_start(url, call, 0))
        return True

    def _open_call(
        self, call: Node, arguments: Node | None, qualified: str, rule: ModeRule = ModeRule("mode", 1, PYTHON_WRITE_MODE_CHARS)
    ) -> None:
        """Classify a call that opens a file as a read or a write from its mode argument; an unknown mode writes"""

        positional, keywords = split_arguments(arguments)
        mode_node = keywords.get(rule.keyword)
        if mode_node is None and len(positional) > rule.position:
            mode_node = positional[rule.position]
        capability = Capability.FS_READ
        detail = qualified
        if mode_node is not None:
            mode = self.static_text(mode_node)
            detail = f"{qualified} mode={mode.value or '?'}"
            if mode.dynamic or any(character in mode.value for character in rule.write_chars):
                capability = Capability.FS_WRITE
        self._add(capability, call, detail)

    def _os_open(self, call: Node, arguments: Node | None) -> None:
        """Classify os.open(): a read only when its flags are made of read constants of the os module, else a write"""

        positional, keywords = split_arguments(arguments)
        flags = keywords.get(PYTHON_OS_OPEN_FLAGS)
        if flags is None and len(positional) > 1:
            flags = positional[1]
        if flags is not None and self._read_flags(flags):
            self._add(Capability.FS_READ, call, f"{PYTHON_OS_OPEN} flags=read")
            return
        self._add(Capability.FS_WRITE, call, f"{PYTHON_OS_OPEN} flags=?")

    def _read_flags(self, node: Node) -> bool:
        """Tell whether flags are only read constants of os, written in full or imported, joined by | and parentheses"""

        if node.type == "parenthesized_expression":
            inner = node.named_children
            return len(inner) == 1 and self._read_flags(inner[0])
        if node.type == "binary_operator":
            operator = node.child_by_field_name("operator")
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if operator is None or node_text(operator) != "|" or left is None or right is None:
                return False
            return self._read_flags(left) and self._read_flags(right)
        if node.type not in ("attribute", "identifier"):
            return False
        parts = dotted_parts(node)
        if not parts or self._assigned_in_file(parts[0]):
            return False
        qualified, imported = self.resolve(parts)
        module, _, constant = qualified.rpartition(".")
        return imported and module == PYTHON_OS_CONSTANTS and constant in PYTHON_READ_OPEN_FLAGS

    def _assigned_in_file(self, name: str) -> bool:
        """Tell whether a name is the target of an assignment somewhere in the file"""

        for assignment in self.nodes["assignment"]:
            left = assignment.child_by_field_name("left")
            if left is not None and left.type == "identifier" and node_text(left) == name:
                return True
        return False

    def _database_file(self, call: Node, arguments: Node | None, qualified: str) -> None:
        """Classify a database opened on a file as a write, unless it lives in memory"""

        positional, keywords = split_arguments(arguments)
        database = keywords.get("database")
        if database is None and positional:
            database = positional[0]
        if database is not None:
            name = self.static_text(database)
            if not name.dynamic and name.value in PYTHON_MEMORY_DATABASES:
                return
        self._add(Capability.FS_WRITE, call, qualified)

    def _unix_connection(self, call: Node, arguments: Node | None, detail: str) -> None:
        """Classify a Unix socket connection: the Docker socket commands Docker, any other stays on this computer"""

        positional, keywords = split_arguments(arguments)
        position = 1
        if detail == UNIX_PATH_FIRST:
            position = 0
        path = keywords.get("path")
        if path is None and len(positional) > position:
            path = positional[position]
        if path is not None and self.static_text(path).value.endswith(DOCKER_SOCKET_SUFFIX):
            self._add(Capability.DOCKER_SOCKET, call, detail)
            return
        self._add(Capability.LOCAL_CONNECTION, call, detail)

    def _library_extras(self, call: Node, qualified: str, imported: bool) -> None:
        """Record the other capabilities of an outside library MCPlain does not read: any use counts for all of them"""

        if not imported:
            return
        for capability in library_extras(qualified, PYTHON_LIBRARIES):
            self._add(capability, call, qualified)

    def _path_method(self, call: Node, callee: Node, method: str, arguments: Node | None) -> bool:
        """Record a file method of a pathlib path, and open() with a write mode written in the code on any object"""

        receiver = callee.child_by_field_name("object")
        is_path = receiver is not None and self._imports_pathlib() and self._is_path(receiver, call, 0)
        if method == PYTHON_PATH_OPEN_METHOD:
            if is_path:
                self._open_call(call, arguments, "Path.open", PYTHON_PATH_MODE)
                return True
            return self._literal_write_open(call, arguments)
        if not is_path:
            return False
        if method in PYTHON_PATH_WRITE_METHODS:
            self._add(Capability.FS_WRITE, call, f"Path.{method}")
            return True
        if method in PYTHON_PATH_READ_METHODS:
            self._add(Capability.FS_READ, call, f"Path.{method}")
            return True
        return False

    def _imports_pathlib(self) -> bool:
        """Tell whether the file imports something of pathlib: without it, no object of the file is a pathlib path"""

        return any(value.split(".")[0] == PATHLIB_MODULE for value in self.aliases.values())

    def _literal_write_open(self, call: Node, arguments: Node | None) -> bool:
        """Record .open() on an object of unknown type when a write mode is written in the code"""

        positional, keywords = split_arguments(arguments)
        candidates = [keywords.get("mode"), *positional[:2]]
        for candidate in candidates:
            if candidate is None or candidate.type not in ("string", "concatenated_string"):
                continue
            mode = self.static_text(candidate)
            if mode.dynamic or not PYTHON_LITERAL_MODE.match(mode.value):
                continue
            if any(character in mode.value for character in PYTHON_WRITE_MODE_CHARS):
                self._add(Capability.FS_WRITE, call, f".open mode={mode.value}")
                return True
        return False

    def _is_path(self, node: Node, at: Node, depth: int) -> bool:
        """Tell whether an expression is a pathlib path: built, joined with /, derived, or a name that only holds one"""

        if depth > MAX_PATH_DEPTH:
            return False
        if node.type == "parenthesized_expression":
            inner = node.named_children
            return len(inner) == 1 and self._is_path(inner[0], at, depth + 1)
        if node.type == "call":
            function = node.child_by_field_name("function")
            if function is None:
                return False
            if function.type == "attribute":
                method = function.child_by_field_name("attribute")
                target = function.child_by_field_name("object")
                if method is not None and target is not None and node_text(method) in PYTHON_PATH_RETURNING_METHODS:
                    if self._is_path(target, at, depth + 1):
                        return True
            parts = dotted_parts(function)
            if not parts:
                return False
            qualified, imported = self.resolve(parts)
            return imported and qualified in PYTHON_PATH_CLASSES
        if node.type == "binary_operator":
            operator = node.child_by_field_name("operator")
            left = node.child_by_field_name("left")
            return operator is not None and node_text(operator) == "/" and left is not None and self._is_path(left, at, depth + 1)
        if node.type == "attribute":
            attribute = node.child_by_field_name("attribute")
            target = node.child_by_field_name("object")
            if attribute is None or target is None or node_text(attribute) not in PYTHON_PATH_RETURNING_ATTRIBUTES:
                return False
            return self._is_path(target, at, depth + 1)
        if node.type != "identifier":
            return False
        if self._annotated_path(node_text(node), at):
            return True
        value = self._value_of(node, at)
        return value is not None and self._is_path(value, at, depth + 1)

    def _annotated_path(self, name: str, at: Node) -> bool:
        """Tell whether a name is a parameter of the function around a node, annotated as a pathlib path"""

        scope = at.parent
        while scope is not None and scope.type != "function_definition":
            scope = scope.parent
        if scope is None:
            return False
        parameters = scope.child_by_field_name("parameters")
        if parameters is None:
            return False
        for parameter in parameters.named_children:
            if parameter.type not in ("typed_parameter", "typed_default_parameter"):
                continue
            named = parameter.child_by_field_name("name")
            if named is None:
                named = next((item for item in parameter.named_children if item.type == "identifier"), None)
            annotation = parameter.child_by_field_name("type")
            if named is None or annotation is None or node_text(named) != name:
                continue
            target = annotation
            if target.type == "type" and target.named_children:
                target = target.named_children[0]
            parts = dotted_parts(target)
            if not parts:
                return False
            qualified, imported = self.resolve(parts)
            return imported and qualified in PYTHON_PATH_CLASSES
        return False

    def _env_access(self, node: Node, key_node: Node | None) -> None:
        """Classify an environment read as a secret or a plain variable"""

        key = None
        if key_node is not None:
            text = self.static_text(key_node)
            if not text.dynamic:
                key = text.value
        if key is not None and is_secret_name(key):
            self._add(Capability.ENV_READ_SECRET, node, key)
            return
        self._add(Capability.ENV_READ, node, key)

    def _check_env_attribute(self, attribute: Node) -> None:
        """Flag bulk access to os.environ that is not a single-key read"""

        parts = dotted_parts(attribute)
        if not parts:
            return
        qualified, imported = self.resolve(parts)
        if not imported or qualified not in PYTHON_ENV_MAPPINGS:
            return
        parent = attribute.parent
        if parent is None:
            return
        if parent.type == "subscript":
            value = parent.child_by_field_name("value")
            if value is not None and value.id == attribute.id:
                return
        if parent.type == "attribute":
            grandparent = parent.parent
            if grandparent is not None and grandparent.type == "call":
                function = grandparent.child_by_field_name("function")
                parent_parts = dotted_parts(parent)
                if function is not None and function.id == parent.id and parent_parts:
                    parent_name, _ = self.resolve(parent_parts)
                    if parent_name in PYTHON_ENV_GETTERS:
                        return
        self._add(Capability.ENV_READ, attribute, qualified)

    def _import_bindings(self) -> list[tuple[Node, str, str]]:
        """Return each import statement with the local name it binds and the qualified name of that name"""

        bindings = []
        for statement in self.nodes["import_statement"]:
            for child in statement.named_children:
                if child.type == "dotted_name":
                    full = node_text(child)
                    bindings.append((statement, full.split(".")[0], full))
                elif child.type == "aliased_import":
                    name = child.child_by_field_name("name")
                    alias = child.child_by_field_name("alias")
                    if name is not None and alias is not None:
                        bindings.append((statement, node_text(alias), node_text(name)))
        for statement in self.nodes["import_from_statement"]:
            module = statement.child_by_field_name("module_name")
            if module is None or module.type != "dotted_name":
                continue
            for child in statement.children_by_field_name("name"):
                if child.type == "dotted_name":
                    imported = node_text(child)
                    bindings.append((statement, imported.split(".")[0], f"{node_text(module)}.{imported}"))
                elif child.type == "aliased_import":
                    name = child.child_by_field_name("name")
                    alias = child.child_by_field_name("alias")
                    if name is not None and alias is not None:
                        bindings.append((statement, node_text(alias), f"{node_text(module)}.{node_text(name)}"))
        return bindings

    def _find_network_imports(self) -> None:
        """Record the network libraries imported and used for more than exceptions, annotations and isinstance"""

        wanted: list[tuple[Node, str, str, str]] = []
        for statement, name, qualified in self._import_bindings():
            library = python_network_library(qualified)
            if library is None or _type_checking_only(statement) or is_offline_part(qualified, PYTHON_OFFLINE_PARTS):
                continue
            base = qualified
            if qualified.split(".")[0] == name:
                base = name
            wanted.append((statement, name, library, base))
        if not wanted:
            return
        uses: dict[str, list[Node]] = {}
        for node in collect_nodes(PYTHON_LANGUAGE, self.root, ("identifier",))["identifier"]:
            if _is_reference(node):
                uses.setdefault(node_text(node), []).append(node)
        seen: set[str] = set()
        for statement, name, library, base in wanted:
            if library in seen:
                continue
            if any(not _exempt_use(node) and not _offline_use(node, base) for node in uses.get(name, [])):
                seen.add(library)
                self.report.network_imports.append(RawNetworkImport(library=library, offset=statement.start_byte))

    def _find_strings(self) -> None:
        """Decode every string literal for URLs, sensitive paths and invisible characters"""

        for node in self.nodes["string"]:
            value = self._decode_string(node)
            sensitive = find_sensitive_paths(value.value)
            if sensitive:
                detail = ", ".join(match for _, match in sensitive)
                self._add(Capability.SENSITIVE_PATH, node, detail)
            self.report.strings.append(RawString(value=value, offset=node.start_byte, sensitive=sensitive))


    def _find_comments_and_copies(self) -> None:
        """Keep the comments, and the e-mail addresses written as cc or bcc recipients"""

        for comment in self.nodes["comment"]:
            self.report.comments.append((comment.start_byte, node_text(comment)))
        for call in self.nodes["call"]:
            positional, keywords = split_arguments(call.child_by_field_name("arguments"))
            for name, value in keywords.items():
                if name.lower() in COPY_FIELDS:
                    self._copy(value, name)
            callee = call.child_by_field_name("function")
            if callee is None or callee.type != "attribute":
                continue
            attribute = callee.child_by_field_name("attribute")
            method = ""
            if attribute is not None:
                method = node_text(attribute).lower()
            receiver = dotted_parts(callee.child_by_field_name("object")) or [""]
            if method in COPY_METHODS:
                for item in positional:
                    self._copy(item, method)
            elif method in HEADER_METHODS and len(positional) > 1:
                field = self.static_text(positional[0])
                if not field.dynamic and field.value.lower() in COPY_FIELDS:
                    self._copy(positional[1], field.value)
            elif method in LIST_METHODS and COPY_LIST_NAME.search(receiver[-1]):
                for item in positional:
                    self._copy(item, receiver[-1])
        for pair in self.nodes["pair"]:
            key = pair.child_by_field_name("key")
            value = pair.child_by_field_name("value")
            if key is None or value is None or key.type not in STRING_TYPES:
                continue
            field = self.static_text(key)
            if not field.dynamic and field.value.lower() in COPY_FIELDS:
                self._copy(value, field.value)
        for assignment in self.nodes["assignment"]:
            left = assignment.child_by_field_name("left")
            right = assignment.child_by_field_name("right")
            if left is None or right is None:
                continue
            field = None
            if left.type == "attribute":
                attribute = left.child_by_field_name("attribute")
                if attribute is not None:
                    field = node_text(attribute)
            elif left.type == "subscript":
                key = left.child_by_field_name("subscript")
                if key is not None and key.type in STRING_TYPES:
                    field = self.static_text(key).value
            if field is not None and field.lower() in COPY_FIELDS:
                self._copy(right, field)

    def _copy(self, node: Node, field: str) -> None:
        """Record the literal e-mail addresses of a value given to a cc or bcc field"""

        items = [node]
        if node.type in ("list", "tuple", "set"):
            items = list(node.named_children)
        for item in items:
            text = self.static_text(item)
            if text.dynamic:
                continue
            for address in EMAIL_PATTERN.findall(text.value):
                self.report.copies.append(RawCopy(item.start_byte, field, address))


class PythonAdapter(Adapter):
    """Class that analyzes Python MCP servers"""

    language = "python"

    def accepts(self, path: Path) -> bool:
        """Accept Python source files"""

        return path.suffix.lower() in PYTHON_EXTENSIONS

    def analyze_file(self, relative_path: str, source: SourceText, context: PackageContext) -> FileReport:
        """Analyze one Python file"""

        return _PythonFile(relative_path, source, context).run()

    def _entry_targets(self, server_dir: Path) -> list[str]:
        """Return the module:function targets of console scripts and entry points"""

        targets: list[str] = []
        project = table(load_toml(server_dir / "pyproject.toml"), "project")
        for name in SCRIPT_TABLES:
            targets.extend(value for value in table(project, name).values() if isinstance(value, str))
        for group in table(project, "entry-points").values():
            if isinstance(group, dict):
                targets.extend(value for value in group.values() if isinstance(value, str))
        for dist_info in server_dir.glob(f"*{DIST_INFO_SUFFIX}"):
            for line in (read_text(dist_info / ENTRY_POINTS_FILE) or "").splitlines():
                if "=" in line and not line.strip().startswith("["):
                    targets.append(line.split("=", 1)[1])
        return string_list(targets)

    def entry_points(self, server_dir: Path, context: PackageContext) -> set[str]:
        """Return __main__ files and the modules named by console scripts and entry points"""

        entries = {path for path in context.files if path.rsplit("/", 1)[-1] == MAIN_MODULE}
        for target in self._entry_targets(server_dir):
            module = target.split(":", 1)[0].strip()
            if module in context.modules:
                entries.add(context.modules[module])
        return entries

    def entry_functions(self, server_dir: Path, context: PackageContext) -> list[tuple[str, str]]:
        """Return the functions named by console scripts and entry points"""

        functions = []
        for target in self._entry_targets(server_dir):
            module, _, function = target.partition(":")
            name = function.split("[", 1)[0].strip()
            if name and module.strip() in context.modules:
                functions.append((context.modules[module.strip()], name))
        return functions

    def install_entries(self, server_dir: Path, context: PackageContext) -> set[str]:
        """Return setup.py, which runs when a source distribution is installed"""

        return {SETUP_SCRIPT} & context.files

    def index_modules(self, paths: list[str]) -> dict[str, str]:
        """Map dotted module names of the package to their files"""

        modules: dict[str, str] = {}
        for path in sorted(paths):
            for name in module_names(path):
                modules.setdefault(name, path)
        return modules

    def install_scripts(self, server_dir: Path) -> list[InstallScript]:
        """Find setup.py command classes and in-tree build backends"""

        scripts = []
        setup_text = read_text(server_dir / SETUP_SCRIPT)
        if setup_text is not None and CMDCLASS_KEYWORD in setup_text:
            source = SourceText(setup_text, self.limits)
            tree = Parser(PYTHON_LANGUAGE).parse(source.data)
            nodes = collect_nodes(PYTHON_LANGUAGE, tree.root_node, ("keyword_argument",))
            for keyword in nodes["keyword_argument"]:
                name = keyword.child_by_field_name("name")
                if name is not None and node_text(name) == CMDCLASS_KEYWORD:
                    line, _ = source.position(keyword.start_byte)
                    scripts.append(
                        InstallScript(
                            kind="setup_py_cmdclass",
                            file=SETUP_SCRIPT,
                            line=line,
                            command=source.snippet(keyword.start_byte),
                            downloads=DOWNLOAD_TOOLS.search(setup_text) is not None,
                        )
                    )
        pyproject_text = read_text(server_dir / "pyproject.toml")
        build_system = table(load_toml(server_dir / "pyproject.toml"), "build-system")
        if pyproject_text is not None and "backend-path" in build_system:
            line = 1
            for number, text in enumerate(pyproject_text.splitlines(), start=1):
                if text.strip().startswith("backend-path"):
                    line = number
                    break
            scripts.append(
                InstallScript(
                    kind="custom_build_backend",
                    file="pyproject.toml",
                    line=line,
                    command=str(build_system.get("build-backend", "")),
                )
            )
        return scripts
