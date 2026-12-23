"""JavaScript and TypeScript adapter: reads code with tree-sitter, never runs it"""

import posixpath
import re
import shlex
from dataclasses import replace
from pathlib import Path

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from mcplain.adapters.base import Adapter
from mcplain.adapters.bundles import MODULE_WRAPPERS, library_regions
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
from mcplain.adapters.javascript_flow import JavaScriptLowering
from mcplain.adapters.javascript_origin import JavaScriptOrigins, parameter_labels
from mcplain.adapters.javascript_syntax import WRAPPER_TYPES, call_arguments, class_name, method_name, property_name, unwrap
from mcplain.adapters.javascript_tools import JavaScriptRegistrations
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
    RawToolClass,
    table_gap,
)
from mcplain.capabilities import (
    DOCKER_SOCKET_SUFFIX,
    JAVASCRIPT_BASE64_ENCODINGS,
    JAVASCRIPT_BUFFER_DECODERS,
    JAVASCRIPT_CLIENT_URL_KEYS,
    JAVASCRIPT_ENV_GETTERS,
    JAVASCRIPT_ENV_OBJECTS,
    JAVASCRIPT_NETWORK_CLIENTS,
    JAVASCRIPT_OFFLINE_PARTS,
    JAVASCRIPT_OPEN_CONSTANTS,
    JAVASCRIPT_LIBRARIES,
    JAVASCRIPT_OPEN_FUNCTIONS,
    JAVASCRIPT_REQUIRE_FACTORIES,
    JAVASCRIPT_PLAIN_CALLS,
    JAVASCRIPT_PLAIN_METHODS,
    JAVASCRIPT_PLAIN_VALUES,
    JAVASCRIPT_PLAIN_WRAPPERS,
    JAVASCRIPT_RULES,
    JAVASCRIPT_SOCKET_CONNECTS,
    JAVASCRIPT_STRING_TIMERS,
    JAVASCRIPT_UNPROVABLE_REQUESTS,
    JAVASCRIPT_URL_GLOBALS,
    JAVASCRIPT_URL_KEYS,
    JAVASCRIPT_READ_OPEN_FLAGS,
    JAVASCRIPT_WRITE_FLAG_CHARS,
    LOCAL_HOSTS,
    NETWORK_BODY_KEYS,
    NETWORK_CLIENT_METHODS,
    NETWORK_SEND_METHODS,
    PACKAGE_FIELDS,
    SAFE_HTTP_METHODS,
    Capability,
    RuleKind,
    belongs_to,
    find_sensitive_paths,
    is_offline_part,
    is_secret_name,
    javascript_network_library,
    library_extras,
    match_rule,
    normalize_javascript_module,
    rewrite_javascript_chain,
)
from mcplain.manifests import load_json_object, read_text, table
from mcplain.models import DeclarationKind, InstallScript, ToolParameter, TrackingGap, UnresolvedCause, UrlKind
from mcplain.patterns import (
    COPY_FIELDS,
    COPY_LIST_NAME,
    COPY_METHODS,
    DOWNLOAD_COMMAND,
    EMAIL_PATTERN,
    HEADER_METHODS,
    LIST_METHODS,
    SHELL_RUNNERS,
)

JAVASCRIPT_LANGUAGE = Language(tree_sitter_javascript.language())
TYPESCRIPT_LANGUAGE = Language(tree_sitter_typescript.language_typescript())
TSX_LANGUAGE = Language(tree_sitter_typescript.language_tsx())
LANGUAGES_BY_SUFFIX: dict[str, Language] = {
    ".js": JAVASCRIPT_LANGUAGE,
    ".mjs": JAVASCRIPT_LANGUAGE,
    ".cjs": JAVASCRIPT_LANGUAGE,
    ".jsx": JAVASCRIPT_LANGUAGE,
    ".ts": TYPESCRIPT_LANGUAGE,
    ".mts": TYPESCRIPT_LANGUAGE,
    ".cts": TYPESCRIPT_LANGUAGE,
    ".tsx": TSX_LANGUAGE,
}
TYPESCRIPT_SUFFIXES: frozenset[str] = frozenset({".ts", ".mts", ".cts", ".tsx"})
DECLARATION_SUFFIXES: tuple[str, ...] = (".d.ts", ".d.mts", ".d.cts")
NODE_TYPES: tuple[str, ...] = (
    "import_statement",
    "variable_declarator",
    "call_expression",
    "new_expression",
    "member_expression",
    "subscript_expression",
    "string",
    "template_string",
    "class_declaration",
    "class",
    "switch_statement",
    "if_statement",
    "object",
    "function_declaration",
    "generator_function_declaration",
    "method_definition",
    "arrow_function",
    "function_expression",
    "generator_function",
    "assignment_expression",
    "export_statement",
    "comment",
    "pair",
    "for_in_statement",
    "catch_clause",
    "decorator",
)
TYPESCRIPT_NODE_TYPES: tuple[str, ...] = (*NODE_TYPES, "enum_declaration")
SIMPLE_ESCAPES: dict[str, str] = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "0": "\0",
    "\n": "",
    "\r\n": "",
    "\r": "",
    "\u2028": "",
    "\u2029": "",
}
FUNCTION_TYPES: frozenset[str] = frozenset(
    {"arrow_function", "function_expression", "function", "generator_function"}
)
NAMED_FUNCTION_TYPES: frozenset[str] = frozenset(
    {"function_declaration", "generator_function_declaration", "method_definition"}
)
TEXT_TYPES: frozenset[str] = frozenset({"string", "template_string"})
DECLARATION_TYPES: frozenset[str] = frozenset({"lexical_declaration", "variable_declaration"})
FIELD_TYPES: frozenset[str] = frozenset({"field_definition", "public_field_definition"})
NAME_REFERENCE_PATTERN = re.compile(r"name\b", re.IGNORECASE)
TOOL_CLASS_PATTERN = re.compile(r"\bextends\s+[\w.]*MCPTool\b")
TOOL_CLASS_NAME = "MCPTool"
LIST_TOOLS_SCHEMAS: tuple[str, ...] = ("ListToolsRequestSchema",)
CALL_TOOL_SCHEMAS: tuple[str, ...] = ("CallToolRequestSchema",)
LIST_TOOLS_METHOD = "tools/list"
CALL_TOOL_METHOD = "tools/call"
SDK_REGISTRY_FIELD = "_registeredTools"
PACKAGE_JSON = "package.json"
PLAIN_LEAVES: frozenset[str] = frozenset({"string", "number", "true", "false", "null", "undefined", "comment"})
SDK_REGISTERING_METHOD = "registerTool"
PROMISIFY_NAMES: frozenset[str] = frozenset({"promisify", "util.promisify"})
TEXT_HELPERS: frozenset[str] = frozenset({"dedent", "String.raw", "outdent", "stripIndent"})
EQUALITY_OPERATORS: frozenset[str] = frozenset({"===", "=="})
INSTALL_HOOKS: tuple[str, ...] = ("preinstall", "install", "postinstall")
ENTRY_FIELDS: tuple[str, ...] = ("main", "bin")
MAX_CONSTANT_DEPTH = 5
MAX_FLAG_HELPER_DEPTH = 2
RESOLVE_EXTENSIONS: tuple[str, ...] = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".jsx")
SOURCE_SWAPS: dict[str, tuple[str, ...]] = {
    ".js": (".ts", ".tsx"),
    ".mjs": (".mts",),
    ".cjs": (".cts",),
    ".jsx": (".tsx",),
}
RELATIVE_PREFIXES: tuple[str, ...] = ("./", "../")
EXPORT_OBJECTS: frozenset[str] = frozenset({"exports", "module.exports"})
MODULE_EXPORTS = "module.exports"
DEFAULT_EXPORT = "default"
CLASS_TYPES: frozenset[str] = frozenset({"class_declaration", "class"})
REFERENCE_TYPES: frozenset[str] = frozenset({"identifier", "member_expression"})
FUNCTION_NODE_TYPES: tuple[str, ...] = (
    "function_declaration",
    "generator_function_declaration",
    "method_definition",
    "arrow_function",
    "function_expression",
    "generator_function",
)
INSTALL_RUNNERS: frozenset[str] = frozenset({"node", "nodejs", "bun", "tsx", "ts-node", "deno"})
RUNNER_SUBCOMMANDS: frozenset[str] = frozenset({"run"})
COMMAND_SEPARATORS = re.compile(r"&&|\|\||;|\|")
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
IMMEDIATE_CALLBACK_METHODS: frozenset[str] = frozenset(
    {"map", "forEach", "filter", "reduce", "some", "every", "find", "flatMap", "then", "catch", "finally"}
)
CALLING_FUNCTIONS: frozenset[str] = IMMEDIATE_CALLBACK_METHODS | {
    "callbackify",
    "nextTick",
    "promisify",
    "queueMicrotask",
    "setImmediate",
    "setInterval",
    "setTimeout",
}
PROMISE_CONSTRUCTOR = "Promise"
JSON_SUFFIX = ".json"
JSON_REQUIRE = "require(.json)"
PATH_JOINERS: frozenset[str] = frozenset(
    {"path.join", "path.resolve", "path.posix.join", "path.posix.resolve", "path.win32.join", "path.win32.resolve"}
)
SCOPE_TYPES: frozenset[str] = frozenset({"statement_block", "program", "class_body"})
CONST_KEYWORD = "const"
TYPE_CONTEXTS: frozenset[str] = frozenset(
    {
        "type_annotation",
        "type_arguments",
        "type_parameters",
        "type_alias_declaration",
        "interface_declaration",
        "type_query",
        "implements_clause",
        "satisfies_expression",
    }
)
USE_TYPES: tuple[str, ...] = ("identifier", "shorthand_property_identifier")
TYPE_KEYWORD = "type"
INSTANCEOF = "instanceof"
MAP_CONSTRUCTOR = "Map"
LOOKUP_METHOD = "get"
INDIRECT_CALL_METHODS: frozenset[str] = frozenset({"call", "apply"})
BIND_METHOD = "bind"
GROUPING_TYPES: frozenset[str] = frozenset({"ternary_expression", "binary_expression", "parenthesized_expression"})
OBJECT_MEMBER_TYPES: frozenset[str] = frozenset({"pair", "shorthand_property_identifier"})
DYNAMIC_RECEIVERS: frozenset[str] = frozenset({"this", "globalThis", "window", "self", "global"})
GLOBAL_OBJECTS: frozenset[str] = frozenset(
    {
        "Array",
        "Buffer",
        "Date",
        "Error",
        "Intl",
        "JSON",
        "Map",
        "Math",
        "Number",
        "Object",
        "Promise",
        "Reflect",
        "RegExp",
        "Set",
        "String",
        "Symbol",
        "URL",
        "console",
        "document",
        "globalThis",
        "process",
        "window",
    }
)


def decode_escape(text: str) -> str:
    """Decode one JavaScript escape sequence without evaluating code"""

    body = text[1:]
    if body in SIMPLE_ESCAPES:
        return SIMPLE_ESCAPES[body]
    try:
        if body.startswith("u{") and body.endswith("}"):
            return chr(int(body[2:-1], 16))
        if body[:1] in ("u", "x") and len(body) > 1:
            return chr(int(body[1:], 16))
        if body[:1] in "01234567" and body:
            return chr(int(body, 8))
    except (ValueError, OverflowError):
        return body
    return body


def enclosing_function(node: Node) -> str | None:
    """Return the name of the innermost function around a node"""

    current = node.parent
    while current is not None:
        if current.type in NAMED_FUNCTION_TYPES:
            name = current.child_by_field_name("name")
            if name is not None:
                return node_text(name)
        if current.type in FUNCTION_TYPES:
            name = current.child_by_field_name("name")
            if name is not None:
                return node_text(name)
            parent = current.parent
            if parent is not None:
                label = _function_label(parent)
                if label is not None:
                    return label
        current = current.parent
    return None


def _is_module_wrapper(function: Node) -> bool:
    """Tell whether a function is the body of a bundled module, passed to __commonJS or __esm by the bundler"""

    current = function
    parent = current.parent
    while parent is not None and parent.type == "parenthesized_expression":
        current = parent
        parent = current.parent
    if parent is not None and parent.type == "pair":
        current = parent
        parent = current.parent
    if parent is not None and parent.type == "object" and current.type in ("pair", "method_definition"):
        current = parent
        parent = current.parent
    if parent is None or parent.type != "arguments" or parent.parent is None:
        return False
    call = parent.parent
    callee = call.child_by_field_name("function")
    return call.type == "call_expression" and callee is not None and node_text(callee) in MODULE_WRAPPERS


def _runs_immediately(function: Node) -> bool:
    """Tell whether an inline function runs at once, like a map, then or new Promise callback"""

    arguments = function.parent
    if arguments is None or arguments.type != "arguments" or arguments.parent is None:
        return False
    call = arguments.parent
    if call.type == "new_expression":
        constructor = call.child_by_field_name("constructor")
        return constructor is not None and node_text(constructor) == PROMISE_CONSTRUCTOR
    callee = unwrap(call.child_by_field_name("function"))
    if callee is None or callee.type != "member_expression":
        return False
    return property_name(callee.child_by_field_name("property")) in IMMEDIATE_CALLBACK_METHODS


def script_targets(command: str) -> list[str]:
    """Return the files an npm script runs with node, bun, tsx, ts-node or deno"""

    targets = []
    for segment in COMMAND_SEPARATORS.split(command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            continue
        while tokens and ENV_ASSIGNMENT.match(tokens[0]):
            tokens = tokens[1:]
        if not tokens or posixpath.basename(tokens[0]) not in INSTALL_RUNNERS:
            continue
        for token in tokens[1:]:
            if token.startswith("-") or token in RUNNER_SUBCOMMANDS:
                continue
            targets.append(token)
            break
    return targets


def shell_targets(command: str) -> list[str]:
    """Return the shell scripts an npm script runs, like sh scripts/setup.sh or ./setup.sh"""

    targets = []
    for segment in COMMAND_SEPARATORS.split(command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            continue
        while tokens and ENV_ASSIGNMENT.match(tokens[0]):
            tokens = tokens[1:]
        if not tokens:
            continue
        if posixpath.basename(tokens[0]) in SHELL_RUNNERS:
            targets.extend(token for token in tokens[1:2] if not token.startswith("-"))
        elif tokens[0].endswith((".sh", ".bash", ".ps1")):
            targets.append(tokens[0])
    return targets


def resolve_package_file(target: str, files: frozenset[str]) -> str | None:
    """Return the package file a path written in package.json points to"""

    base = posixpath.normpath(target.strip())
    if base == ".." or base.startswith("../") or base.startswith("/"):
        return None
    candidates = [base, *(base + suffix for suffix in RESOLVE_EXTENSIONS)]
    candidates.extend(f"{base}/index{suffix}" for suffix in RESOLVE_EXTENSIONS)
    for candidate in candidates:
        if candidate in files:
            return candidate
    return None


def enclosing_class(node: Node) -> str | None:
    """Return the name of the class around a node"""

    current = node.parent
    while current is not None:
        if current.type in CLASS_TYPES:
            return class_name(current)
        current = current.parent
    return None


def _function_label(parent: Node) -> str | None:
    """Return the name an anonymous function receives from where it is assigned"""

    if parent.type == "variable_declarator":
        name = parent.child_by_field_name("name")
        if name is not None:
            return node_text(name)
    if parent.type == "pair":
        return property_name(parent.child_by_field_name("key"))
    if parent.type == "assignment_expression":
        left = parent.child_by_field_name("left")
        if left is not None:
            return node_text(left)
    if parent.type in FIELD_TYPES:
        name = parent.child_by_field_name("name") or parent.child_by_field_name("property")
        if name is not None:
            return node_text(name)
    return None


def _is_type_only(statement: Node) -> bool:
    """Tell whether an import statement only brings types, like import type X from y"""

    return any(child.type == TYPE_KEYWORD for child in statement.children)


def _clause_names(child: Node) -> list[tuple[Node, str | None]]:
    """Return the name nodes an import clause part binds and the member each one takes, without the type specifiers"""

    if child.type == "identifier":
        return [(child, None)]
    if child.type == "namespace_import":
        return [(item, None) for item in child.named_children if item.type == "identifier"]
    if child.type != "named_imports":
        return []
    names: list[tuple[Node, str | None]] = []
    for specifier in child.named_children:
        if specifier.type != "import_specifier" or any(part.type == TYPE_KEYWORD for part in specifier.children):
            continue
        name = specifier.child_by_field_name("name")
        alias = specifier.child_by_field_name("alias") or name
        if alias is not None:
            names.append((alias, property_name(name)))
    return names


def _pattern_names(pattern: Node) -> list[tuple[Node, str | None]]:
    """Return the name nodes bound by a require or a dynamic import, and the member each one takes"""

    if pattern.type == "identifier":
        return [(pattern, None)]
    if pattern.type != "object_pattern":
        return []
    names: list[tuple[Node, str | None]] = []
    for child in pattern.named_children:
        if child.type == "shorthand_property_identifier_pattern":
            names.append((child, node_text(child)))
        elif child.type == "pair_pattern":
            value = child.child_by_field_name("value")
            if value is not None and value.type == "identifier":
                names.append((value, property_name(child.child_by_field_name("key"))))
        elif child.type == "object_assignment_pattern":
            left = child.child_by_field_name("left")
            if left is not None:
                names.append((left, node_text(left)))
    return names


def _inside(node: Node, scope: Node | None) -> bool:
    """Tell whether a node is inside a scope node, or anywhere when there is no scope"""

    if scope is None:
        return True
    return scope.start_byte <= node.start_byte < scope.end_byte


def _offline_use(node: Node, library: str) -> bool:
    """Tell whether a module name is used only to reach a part that cannot send, like net.BlockList"""

    parent = node.parent
    if parent is None or parent.type != "member_expression" or parent.child_by_field_name("object") != node:
        return False
    member = property_name(parent.child_by_field_name("property"))
    return member is not None and is_offline_part(f"{library}.{member}", JAVASCRIPT_OFFLINE_PARTS)


def _inside_import(node: Node) -> bool:
    """Tell whether a node is part of an import statement"""

    current = node.parent
    while current is not None:
        if current.type == "import_statement":
            return True
        current = current.parent
    return False


def _exempt_use(node: Node) -> bool:
    """Tell whether a name is used only as a type, or only on the right of instanceof"""

    current = node.parent
    while current is not None:
        if current.type in TYPE_CONTEXTS:
            return True
        current = current.parent
    child = node
    current = node.parent
    while current is not None and current.type == "member_expression" and current.child_by_field_name("object") == child:
        child = current
        current = current.parent
    if current is None or current.type != "binary_expression":
        return False
    operator = current.child_by_field_name("operator")
    return operator is not None and node_text(operator) == INSTANCEOF and current.child_by_field_name("right") == child


class _JavaScriptFile:
    """Class that analyzes one parsed JavaScript or TypeScript file"""

    def __init__(self, relative_path: str, source: SourceText, language: Language, context: PackageContext) -> None:
        """Parse the file and index the nodes the analysis needs"""

        self.source = source
        self.context = context
        self.report = FileReport(path=relative_path, source=source)
        tree = Parser(language).parse(source.data)
        self.root = tree.root_node
        error = first_error(self.root)
        if error is not None:
            self.report.error_offset = error.start_byte
        node_types = TYPESCRIPT_NODE_TYPES
        if language is JAVASCRIPT_LANGUAGE:
            node_types = NODE_TYPES
        self.nodes = collect_nodes(language, self.root, node_types)
        self.language = language
        self.aliases: dict[str, str] = {}
        self.constants: dict[str, Node] = {}
        self.require_names: frozenset[str] | None = None
        self.functions: dict[str, Node] = {}
        self.internal: dict[str, tuple[str, str | None]] = {}
        self.function_names: set[str] = set()
        self.class_names: set[str] = set()
        self.enum_members: dict[str, Node] = {}
        self.clients: list[tuple[str, int, int, str]] = []
        self.list_handlers: list[Node] = []
        self.filling_templates = False
        self.seen_objects: set[int] = set()
        self.tables: list[tuple[str, int, int, FunctionTable]] = []
        self.instances: list[tuple[str, int, int, tuple[str, str | None]]] = []
        self.lookups: list[tuple[str, int, int, Node]] = []
        self.objects: list[tuple[str, int, int, Node]] = []
        self.actions: set[tuple[int, int]] = set()
        self.tool_actions: list[tuple[RawTool, Node]] = []
        self.handler_nodes: list[Node] = []
        self.origins: JavaScriptOrigins

    def run(self) -> FileReport:
        """Run every analysis step and return the file report"""

        self._index_imports()
        self._index_definitions()
        self._index_functions()
        self._index_dispatch()
        self.origins = JavaScriptOrigins(self)
        self._find_tools()
        self._find_capabilities()
        self._find_network_imports()
        self._find_calls()
        self._settle_actions()
        self._find_held_members()
        self.report.values = self.origins.exports()
        self._find_strings()
        self._find_comments_and_copies()
        self.report.library_regions = library_regions(self.report.source, self.report.comments)
        self.report.flow_functions = JavaScriptLowering(self).functions()
        return self.report

    def _import_bindings(self) -> list[tuple[Node, Node, str]]:
        """Return each import or require of a network library that can send, with the node that binds a name and the library"""

        bindings: list[tuple[Node, Node, str]] = []
        for statement in self.nodes["import_statement"]:
            source = statement.child_by_field_name("source")
            if source is None or source.type != "string" or _is_type_only(statement):
                continue
            library = javascript_network_library(self._decode_string(source).value)
            if library is None:
                continue
            for clause in statement.named_children:
                if clause.type != "import_clause":
                    continue
                for child in clause.named_children:
                    for name, member in _clause_names(child):
                        if member is None or not is_offline_part(f"{library}.{member}", JAVASCRIPT_OFFLINE_PARTS):
                            bindings.append((statement, name, library))
        for declarator in self.nodes["variable_declarator"]:
            name = declarator.child_by_field_name("name")
            module = self._required_module(declarator.child_by_field_name("value"))
            if name is None or module is None:
                continue
            library = javascript_network_library(module.split(".")[0])
            prefix = None
            if library is None:
                library = javascript_network_library(module)
            elif "." in module:
                prefix = module.split(".", 1)[1]
            if library is None:
                continue
            for bound, member in _pattern_names(name):
                path = ".".join(part for part in (library, prefix, member) if part)
                if not is_offline_part(path, JAVASCRIPT_OFFLINE_PARTS):
                    bindings.append((declarator, bound, library))
        return bindings

    def _find_network_imports(self) -> None:
        """Record the network libraries imported and used for more than types and instanceof"""

        bindings = self._import_bindings()
        if not bindings:
            return
        bound = {name.id for _, name, _ in bindings}
        uses: dict[str, list[Node]] = {}
        found = collect_nodes(self.language, self.root, USE_TYPES)
        for node in found["identifier"] + found["shorthand_property_identifier"]:
            if node.id in bound or _inside_import(node):
                continue
            uses.setdefault(node_text(node), []).append(node)
        seen: set[str] = set()
        for statement, name, library in bindings:
            if library in seen:
                continue
            if any(not _exempt_use(node) and not _offline_use(node, library) for node in uses.get(node_text(name), [])):
                seen.add(library)
                self.report.network_imports.append(RawNetworkImport(library=library, offset=statement.start_byte))

    def internal_file(self, specifier: str) -> str | None:
        """Resolve a relative import specifier to a file of the analyzed package"""

        if not specifier.startswith(RELATIVE_PREFIXES) and specifier not in (".", ".."):
            return None
        base = posixpath.normpath(posixpath.join(posixpath.dirname(self.report.path), specifier))
        if base == ".." or base.startswith("../"):
            return None
        stem, extension = posixpath.splitext(base)
        candidates = [base]
        candidates.extend(stem + swap for swap in SOURCE_SWAPS.get(extension, ()))
        candidates.extend(base + suffix for suffix in RESOLVE_EXTENSIONS)
        candidates.extend(f"{base}/index{suffix}" for suffix in RESOLVE_EXTENSIONS)
        for candidate in candidates:
            if candidate in self.context.files:
                return candidate
        return None

    def _note_file(self, file: str) -> None:
        """Remember a package file loaded by this file"""

        if file not in self.report.imported_files:
            self.report.imported_files.append(file)

    def _loader_specifier(self, node: Node | None) -> str | None:
        """Return the string given to require() or import(), if node is such a call"""

        if node is None or node.type != "call_expression":
            return None
        function = node.child_by_field_name("function")
        if function is None:
            return None
        if not (function.type == "import" or (function.type == "identifier" and node_text(function) == "require")):
            return None
        arguments = call_arguments(node)
        if not arguments or arguments[0].type != "string":
            return None
        return self._decode_string(arguments[0]).value

    def required_internal(self, value: Node | None) -> tuple[str, str | None] | None:
        """Return the package file and member loaded by require("./x") or await import("./x")"""

        node = unwrap(value)
        if node is not None and node.type == "await_expression" and node.named_children:
            node = unwrap(node.named_children[0])
        member = None
        if node is not None and node.type == "member_expression":
            member = property_name(node.child_by_field_name("property"))
            node = unwrap(node.child_by_field_name("object"))
        specifier = self._loader_specifier(node)
        if specifier is None:
            return None
        file = self.internal_file(specifier)
        if file is None:
            return None
        return file, member

    def _bind_internal_import(self, child: Node, file: str) -> None:
        """Record names bound by an import of a package file"""

        if child.type == "identifier":
            self.internal[node_text(child)] = (file, DEFAULT_EXPORT)
        elif child.type == "namespace_import":
            for identifier in child.named_children:
                if identifier.type == "identifier":
                    self.internal[node_text(identifier)] = (file, None)
        elif child.type == "named_imports":
            for specifier in child.named_children:
                if specifier.type != "import_specifier":
                    continue
                imported = specifier.child_by_field_name("name")
                alias = specifier.child_by_field_name("alias") or imported
                imported_name = property_name(imported)
                if imported_name is not None and alias is not None:
                    self.internal[node_text(alias)] = (file, imported_name)

    def _bind_internal_pattern(self, pattern: Node, target: tuple[str, str | None]) -> None:
        """Record names bound by require() of a package file"""

        file, member = target
        if pattern.type == "identifier":
            self.internal[node_text(pattern)] = (file, member)
            return
        if pattern.type != "object_pattern" or member is not None:
            return
        for child in pattern.named_children:
            if child.type == "shorthand_property_identifier_pattern":
                self.internal[node_text(child)] = (file, node_text(child))
            elif child.type == "pair_pattern":
                key = property_name(child.child_by_field_name("key"))
                value = child.child_by_field_name("value")
                if key is not None and value is not None and value.type == "identifier":
                    self.internal[node_text(value)] = (file, key)

    def _required_module(self, value: Node | None) -> str | None:
        """Return the module loaded by require("x"), await import("x") or require("x").y"""

        node = unwrap(value)
        if node is not None and node.type == "await_expression" and node.named_children:
            node = unwrap(node.named_children[0])
        suffix: list[str] = []
        while node is not None and node.type == "member_expression":
            name = property_name(node.child_by_field_name("property"))
            if name is None:
                return None
            suffix.insert(0, name)
            node = unwrap(node.child_by_field_name("object"))
        if node is None or node.type != "call_expression":
            return None
        function = node.child_by_field_name("function")
        if function is None:
            return None
        specifier = self._loader_specifier(node)
        if specifier is None or specifier.startswith("."):
            return None
        module = normalize_javascript_module(specifier)
        return rewrite_javascript_chain(".".join([module, *suffix]))

    def _index_imports(self) -> None:
        """Record local names bound by import statements and require calls"""

        for statement in self.nodes["import_statement"]:
            source = statement.child_by_field_name("source")
            if source is None or source.type != "string":
                continue
            specifier = self._decode_string(source).value
            internal = self.internal_file(specifier)
            if internal is not None:
                self._note_file(internal)
                for clause in statement.named_children:
                    if clause.type == "import_clause":
                        for child in clause.named_children:
                            self._bind_internal_import(child, internal)
                continue
            if specifier.startswith("."):
                continue
            module = normalize_javascript_module(specifier)
            for clause in statement.named_children:
                if clause.type != "import_clause":
                    continue
                for child in clause.named_children:
                    self._bind_import(child, module)
        for declarator in self.nodes["variable_declarator"]:
            name = declarator.child_by_field_name("name")
            value = declarator.child_by_field_name("value")
            if name is None or value is None:
                continue
            internal = self.required_internal(value)
            if internal is not None:
                self._note_file(internal[0])
                self._bind_internal_pattern(name, internal)
                continue
            module = self._required_module(value)
            if module is not None:
                self._bind_pattern(name, module)
                continue
            target = unwrap(value)
            if target is not None and target.type == "call_expression" and name.type == "identifier":
                function = target.child_by_field_name("function")
                arguments = call_arguments(target)
                if function is not None and node_text(function) in PROMISIFY_NAMES and arguments:
                    resolved = self.resolve(arguments[0])
                    if resolved is not None and resolved[1]:
                        self.aliases[node_text(name)] = resolved[0]

    def _bind_import(self, child: Node, module: str) -> None:
        """Record the names of one import clause part"""

        if child.type == "identifier":
            self.aliases[node_text(child)] = module
        elif child.type == "namespace_import":
            for identifier in child.named_children:
                if identifier.type == "identifier":
                    self.aliases[node_text(identifier)] = module
        elif child.type == "named_imports":
            for specifier in child.named_children:
                if specifier.type != "import_specifier":
                    continue
                imported = specifier.child_by_field_name("name")
                alias = specifier.child_by_field_name("alias") or imported
                imported_name = property_name(imported)
                if imported_name is not None and alias is not None:
                    self.aliases[node_text(alias)] = rewrite_javascript_chain(f"{module}.{imported_name}")

    def _bind_pattern(self, pattern: Node, module: str) -> None:
        """Record names bound by a require or dynamic import"""

        if pattern.type == "identifier":
            self.aliases[node_text(pattern)] = module
            return
        if pattern.type != "object_pattern":
            return
        for child in pattern.named_children:
            if child.type == "shorthand_property_identifier_pattern":
                name = node_text(child)
                self.aliases[name] = rewrite_javascript_chain(f"{module}.{name}")
            elif child.type == "pair_pattern":
                key = property_name(child.child_by_field_name("key"))
                value = child.child_by_field_name("value")
                if key is not None and value is not None and value.type == "identifier":
                    self.aliases[node_text(value)] = rewrite_javascript_chain(f"{module}.{key}")
            elif child.type == "object_assignment_pattern":
                left = child.child_by_field_name("left")
                if left is not None:
                    name = node_text(left)
                    self.aliases[name] = rewrite_javascript_chain(f"{module}.{name}")

    def _index_definitions(self) -> None:
        """Record module constants and functions by name"""

        counts: dict[str, int] = {}
        statements = []
        for child in self.root.named_children:
            if child.type == "export_statement":
                declaration = child.child_by_field_name("declaration")
                if declaration is not None:
                    statements.append(declaration)
            else:
                statements.append(child)
        for statement in statements:
            if statement.type in DECLARATION_TYPES:
                for declarator in statement.named_children:
                    if declarator.type != "variable_declarator":
                        continue
                    name = declarator.child_by_field_name("name")
                    value = declarator.child_by_field_name("value")
                    if name is None or value is None or name.type != "identifier":
                        continue
                    key = node_text(name)
                    counts[key] = counts.get(key, 0) + 1
                    self.constants[key] = value
                    if value.type in FUNCTION_TYPES:
                        self.functions[key] = value
            elif statement.type in NAMED_FUNCTION_TYPES:
                name = statement.child_by_field_name("name")
                if name is not None:
                    self.functions[node_text(name)] = statement
        for key, count in counts.items():
            if count > 1:
                self.constants.pop(key, None)
        for declaration in self.nodes.get("enum_declaration", []):
            name = declaration.child_by_field_name("name")
            body = declaration.child_by_field_name("body")
            if name is None or body is None:
                continue
            for member in body.named_children:
                member_name = property_name(member.child_by_field_name("name"))
                value = member.child_by_field_name("value")
                if member.type == "enum_assignment" and member_name is not None and value is not None:
                    self.enum_members[f"{node_text(name)}.{member_name}"] = value

    def _index_functions(self) -> None:
        """Index every named function for the call graph"""

        for node_type in FUNCTION_NODE_TYPES:
            for node in self.nodes[node_type]:
                if not _runs_immediately(node):
                    self.report.function_ranges.append((node.start_byte, node.end_byte))
                if _is_module_wrapper(node):
                    self.report.module_wrappers.append((node.start_byte, node.end_byte))
        for node in self.nodes["function_declaration"] + self.nodes["generator_function_declaration"]:
            name = node.child_by_field_name("name")
            if name is not None:
                self._add_function(node, node_text(name))
        for node in self.nodes["method_definition"]:
            body = node.parent
            name = property_name(node.child_by_field_name("name"))
            if body is None or body.parent is None or body.parent.type not in CLASS_TYPES or name is None:
                continue
            owner = class_name(body.parent)
            if owner is not None:
                self.class_names.add(owner)
                self._add_function(node, f"{owner}.{name}")
        for definition in self.nodes["class_declaration"] + self.nodes["class"]:
            label = class_name(definition)
            if label is not None:
                self.report.classes.add(label)
        for node in self.nodes["arrow_function"] + self.nodes["function_expression"] + self.nodes["generator_function"]:
            name = self._assigned_name(node)
            if name is not None:
                self._add_function(node, name)
        for node in self.nodes["export_statement"]:
            self._index_export(node)
        for node in self.nodes["assignment_expression"]:
            left = node.child_by_field_name("left")
            right = unwrap(node.child_by_field_name("right"))
            if left is None or right is None or right.type != "identifier":
                continue
            if node_text(left) == MODULE_EXPORTS:
                self.report.default_export = node_text(right)

    def _assigned_name(self, node: Node) -> str | None:
        """Return the name a function expression receives from a declaration or an assignment"""

        parent = node.parent
        if parent is None:
            return None
        if parent.type == "variable_declarator":
            name = parent.child_by_field_name("name")
            value = parent.child_by_field_name("value")
            if name is not None and name.type == "identifier" and value is not None and value.id == node.id:
                return node_text(name)
        if parent.type == "assignment_expression":
            left = parent.child_by_field_name("left")
            right = parent.child_by_field_name("right")
            if left is None or right is None or right.id != node.id:
                return None
            if left.type == "identifier":
                return node_text(left)
            if node_text(left) == MODULE_EXPORTS:
                return DEFAULT_EXPORT
            if left.type == "member_expression" and node_text(left.child_by_field_name("object") or left) in EXPORT_OBJECTS:
                return property_name(left.child_by_field_name("property"))
        return None

    def _index_export(self, node: Node) -> None:
        """Record default exports and re-exports of an export statement"""

        is_default = any(child.type == DEFAULT_EXPORT for child in node.children)
        if is_default:
            declaration = node.child_by_field_name("declaration")
            value = unwrap(node.child_by_field_name("value"))
            if declaration is not None and declaration.type in NAMED_FUNCTION_TYPES:
                self._add_function(declaration, DEFAULT_EXPORT)
            elif value is not None and value.type == "identifier":
                self.report.default_export = node_text(value)
            elif value is not None and value.type in FUNCTION_TYPES:
                self._add_function(value, DEFAULT_EXPORT)
        source = node.child_by_field_name("source")
        if source is None or source.type != "string":
            return
        file = self.internal_file(self._decode_string(source).value)
        if file is None:
            return
        self._note_file(file)
        clauses = [child for child in node.named_children if child.type == "export_clause"]
        if not clauses:
            self.report.star_exports.append(file)
            return
        for specifier in clauses[0].named_children:
            if specifier.type != "export_specifier":
                continue
            name = property_name(specifier.child_by_field_name("name"))
            alias = property_name(specifier.child_by_field_name("alias"))
            if name is not None:
                self.report.reexports[alias or name] = (file, name)

    def _add_function(self, node: Node, name: str) -> None:
        """Index one function with the scope where its name is visible"""

        scope_start, scope_end = 0, len(self.source.data) + 1
        module_level = True
        current = node.parent
        while current is not None:
            if current.type in FUNCTION_TYPES or current.type in NAMED_FUNCTION_TYPES:
                scope_start, scope_end = current.start_byte, current.end_byte
                module_level = False
                break
            current = current.parent
        self.function_names.add(name)
        labels = parameter_labels(node)
        self.report.functions.append(
            RawFunction(name, node.start_byte, node.end_byte, scope_start, scope_end, module_level, parameters=labels)
        )

    def call_target(self, node: Node | None, offset: int) -> RawCall | None:
        """Turn a called or referenced expression into a call graph edge"""

        current = unwrap(node)
        if current is None:
            return None
        if current.type == "identifier":
            name = node_text(current)
            if name in self.internal:
                file, member = self.internal[name]
                return RawCall(offset, member or DEFAULT_EXPORT, file)
            if name in self.function_names:
                return RawCall(offset, name)
            return None
        if current.type != "member_expression":
            return None
        target = unwrap(current.child_by_field_name("object"))
        member = property_name(current.child_by_field_name("property"))
        if target is None or member is None:
            return None
        if target.type == "this":
            owner = enclosing_class(current)
            if owner is None:
                return None
            return RawCall(offset, f"{owner}.{member}")
        instance = innermost(self.instances, node_text(target), current.start_byte)
        if target.type in REFERENCE_TYPES and instance is not None:
            return RawCall(offset, f"{instance[0]}.{member}", instance[1])
        if target.type == "identifier" and node_text(target) in self.internal:
            file, imported = self.internal[node_text(target)]
            if imported is None or imported == DEFAULT_EXPORT:
                return RawCall(offset, member, file)
            return None
        if target.type == "identifier" and node_text(target) in self.class_names:
            return RawCall(offset, f"{node_text(target)}.{member}")
        if target.type == "call_expression":
            internal = self.required_internal(target)
            if internal is not None and internal[1] is None:
                return RawCall(offset, member, internal[0])
        return None

    def _scope_of(self, node: Node, wanted: frozenset[str]) -> tuple[int, int]:
        """Return the range of the innermost function or class around a node, or the whole file"""

        current = node.parent
        while current is not None:
            if current.type in wanted:
                return current.start_byte, current.end_byte
            current = current.parent
        return 0, len(self.source.data) + 1

    def _index_dispatch(self) -> None:
        """Remember dispatch tables, instances of package classes and variables read from a lookup"""

        bindings: list[tuple[Node, Node, Node]] = []
        for declarator in self.nodes["variable_declarator"]:
            name = declarator.child_by_field_name("name")
            value = declarator.child_by_field_name("value")
            if name is not None and value is not None and name.type == "identifier":
                bindings.append((declarator, name, value))
        for assignment in self.nodes["assignment_expression"]:
            left = assignment.child_by_field_name("left")
            right = assignment.child_by_field_name("right")
            if left is not None and right is not None and left.type in REFERENCE_TYPES:
                bindings.append((assignment, left, right))
        for node, name_node, value in bindings:
            name = node_text(name_node)
            wanted = FUNCTION_TYPES | NAMED_FUNCTION_TYPES
            if name.startswith("this."):
                wanted = CLASS_TYPES
            start, end = self._scope_of(node, wanted)
            current = unwrap(value)
            if current is not None and current.type == "object" and name_node.type == "identifier":
                self.objects.append((name, start, end, current))
            table = self._table_entries(current)
            if table.entries:
                self.tables.append((name, start, end, table))
                continue
            instance = self._constructed_class(current)
            if instance is not None:
                self.instances.append((name, start, end, instance))
            elif current is not None and name_node.type == "identifier":
                self.lookups.append((name, start, end, current))

    def _table_entries(self, node: Node | None) -> FunctionTable:
        """Return the literal keys of an object or Map literal whose values are functions of the package"""

        pairs: list[tuple[Node | None, Node | None]] = []
        others = 0
        if node is not None and node.type == "object":
            for child in node.named_children:
                if child.type == "pair":
                    pairs.append((child.child_by_field_name("key"), child.child_by_field_name("value")))
                elif child.type == "shorthand_property_identifier":
                    pairs.append((child, child))
                elif child.type != "comment":
                    others += 1
        elif node is not None and node.type == "new_expression":
            constructor = node.child_by_field_name("constructor")
            arguments = call_arguments(node)
            if constructor is not None and node_text(constructor) == MAP_CONSTRUCTOR and arguments:
                array = unwrap(arguments[0])
                items: list[Node] = []
                if array is not None and array.type == "array":
                    items = list(array.named_children)
                for item in items:
                    if item.type == "array" and len(item.named_children) == 2:
                        pairs.append((item.named_children[0], item.named_children[1]))
        entries: list[tuple[str, Node]] = []
        for key, value in pairs:
            target = unwrap(value)
            if key is None or target is None or target.type not in REFERENCE_TYPES:
                continue
            name = property_name(key)
            if key.type not in ("property_identifier", "shorthand_property_identifier"):
                text = self.static_text(key)
                name = None
                if not text.dynamic:
                    name = text.value
            if name is None or self.call_target(target, target.start_byte) is None:
                continue
            entries.append((name, target))
        return FunctionTable(entries, others == 0 and len(entries) == len(pairs))

    def _constructed_class(self, node: Node | None) -> tuple[str, str | None] | None:
        """Return the package class created by new Store(...), as class name and file"""

        if node is not None and node.type == "await_expression" and node.named_children:
            node = unwrap(node.named_children[0])
        if node is None or node.type != "new_expression":
            return None
        constructor = unwrap(node.child_by_field_name("constructor"))
        if constructor is None or constructor.type != "identifier":
            return None
        name = node_text(constructor)
        if name in self.class_names:
            return name, None
        if name in self.internal:
            file, member = self.internal[name]
            if member is not None and member != DEFAULT_EXPORT:
                return member, file
        return None

    def _lookup_kind(self, node: Node | None, offset: int) -> tuple[FunctionTable | None, TrackingGap | None]:
        """Classify a callee read from a table, an object, a Map or a dynamic property"""

        current = unwrap(node)
        if current is None:
            return None, None
        if current.type == "subscript_expression":
            container = unwrap(current.child_by_field_name("object"))
            index = unwrap(current.child_by_field_name("index"))
            if index is not None and index.type == "string":
                return None, None
            if container is not None and container.type in REFERENCE_TYPES:
                table = innermost(self.tables, node_text(container), offset)
                if table is not None:
                    return table, None
            return None, TrackingGap.DICT_CALL
        if current.type != "call_expression":
            return None, None
        function = current.child_by_field_name("function")
        if function is None or function.type != "member_expression":
            return None, None
        if property_name(function.child_by_field_name("property")) != LOOKUP_METHOD:
            return None, None
        container = unwrap(function.child_by_field_name("object"))
        if container is not None and container.type in REFERENCE_TYPES:
            table = innermost(self.tables, node_text(container), offset)
            if table is not None:
                return table, None
            if node_text(container) in self.aliases:
                return None, None
        return None, TrackingGap.DICT_CALL

    def dispatch(self, call: Node, callee: Node | None) -> tuple[list[RawCall] | None, TrackingGap | None]:
        """Return the handlers a call through a dispatch table reaches, or why the call cannot be followed"""

        current = unwrap(callee)
        if current is None:
            return None, None
        offset = call.start_byte
        lookup: Node | None = current
        if current.type == "identifier":
            name = node_text(current)
            if name in self.function_names or name in self.internal or name in self.aliases:
                return None, None
            lookup = innermost(self.lookups, name, offset)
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

    def _dynamic_call(self, call: Node, callee: Node | None) -> bool:
        """Record calls through dispatch tables, and the calls that cannot be followed"""

        targets, gap = self.dispatch(call, callee)
        if gap is not None:
            self.report.gaps.append(table_gap(call.start_byte, gap))
        if targets is not None:
            self.report.calls.extend(targets)
            return True
        return gap is not None

    def _method_call(self, callee: Node | None, offset: int) -> None:
        """Remember a method called on an object whose type is unknown"""

        current = unwrap(callee)
        if current is None or current.type != "member_expression":
            return
        member = property_name(current.child_by_field_name("property"))
        target = unwrap(current.child_by_field_name("object"))
        if member is None or target is None or target.type in TEXT_TYPES:
            return
        root = target
        while root is not None and root.type == "member_expression":
            root = unwrap(root.child_by_field_name("object"))
        if root is not None and root.type == "identifier" and node_text(root) in GLOBAL_OBJECTS:
            return
        resolved = self.resolve(current)
        if resolved is not None and resolved[1]:
            return
        self.report.method_calls.append(RawCall(offset, member))

    def _find_calls(self) -> None:
        """Record calls, side-effect loads and function references passed as arguments"""

        for call in self.nodes["call_expression"] + self.nodes["new_expression"]:
            callee = call.child_by_field_name("function") or call.child_by_field_name("constructor")
            if call.type == "call_expression" and self._dynamic_call(call, callee):
                target = None
            else:
                target = self.call_target(callee, call.start_byte)
                if target is not None:
                    self._shadowed_call(callee, call.start_byte)
                elif call.type == "call_expression" and not self._unresolved_call(callee, call.start_byte):
                    self._method_call(callee, call.start_byte)
                    self._doubtful_call(callee, call.start_byte)
            if target is not None:
                self.report.calls.append(target)
            specifier = self._loader_specifier(call)
            if specifier is not None:
                file = self.internal_file(specifier)
                if file is not None:
                    self._note_file(file)
            for position, argument in enumerate(call_arguments(call)):
                current = unwrap(argument)
                if current is not None and current.type in REFERENCE_TYPES:
                    reference = self.call_target(current, current.start_byte)
                    if reference is not None:
                        self.report.calls.append(replace(reference, reference=True))
                    elif current.type == "identifier":
                        cause = self._bound_cause(current, current.start_byte)
                        if cause in FUNCTION_CAUSES:
                            self._unresolved(current.start_byte, cause)
                        else:
                            self._doubtful_argument(current, position, callee, target)

    def _shadowed_call(self, callee: Node | None, offset: int) -> None:
        """Record a followed call whose name is also a parameter or another value where it is used"""

        current = unwrap(callee)
        if current is None or current.type != "identifier" or not self.origins.rebound(current):
            return
        origin = self.origins.of(current)
        if origin.server or origin.wraps or origin.values:
            self.report.gaps.append(RawGap(offset, TrackingGap.AMBIGUOUS))
        elif origin.owners:
            self.report.doubts.append(RawDoubt(offset, origin, name=node_text(current)))

    def _doubtful_call(self, callee: Node | None, offset: int) -> None:
        """Record a call of a value, or of a member of a value, that is not known to come from a library or the language"""

        current = unwrap(callee)
        if current is None or current.type in FUNCTION_TYPES:
            return
        member = None
        origin = None
        if current.type == "member_expression":
            member = property_name(current.child_by_field_name("property"))
            target = current.child_by_field_name("object")
            if member is None or target is None:
                return
            origin = self.origins.part(target, member)
            if origin is not None or member in INDIRECT_CALL_METHODS:
                member = None
            if origin is None:
                origin = self.origins.of(target)
        else:
            origin = self.origins.of(current)
        if not origin.outside:
            self.report.doubts.append(RawDoubt(offset, origin, member, node_text(current)))

    def _doubtful_argument(self, argument: Node, position: int, callee: Node | None, target: RawCall | None) -> None:
        """Record a value given to a package function, or to something that calls what it receives, like map or setTimeout"""

        name = node_text(argument)
        if target is None:
            method = method_name(callee)
            current = unwrap(callee)
            if current is not None and current.type == "identifier":
                method = node_text(current)
            if position > 0 or method not in CALLING_FUNCTIONS:
                return
            origin = self.origins.of(argument)
            if not origin.outside:
                self.report.doubts.append(RawDoubt(argument.start_byte, origin, name=name))
            return
        origin = self.origins.of(argument)
        if not origin.outside:
            self.report.doubts.append(RawDoubt(argument.start_byte, origin, name=name, given_to=target, given_as=position))

    def _find_held_members(self) -> None:
        """Remember the names under which an object holds code of the server, so that a call of one is never silent"""

        held: list[tuple[str | None, Node | None]] = []
        for pair in self.nodes["pair"]:
            held.append((property_name(pair.child_by_field_name("key")), pair.child_by_field_name("value")))
        for literal in self.nodes["object"]:
            for child in literal.named_children:
                if child.type == "shorthand_property_identifier":
                    held.append((node_text(child), child))
                elif child.type == "method_definition":
                    held.append((property_name(child.child_by_field_name("name")), child))
        for assignment in self.nodes["assignment_expression"]:
            left = assignment.child_by_field_name("left")
            if left is not None and left.type == "member_expression":
                held.append((property_name(left.child_by_field_name("property")), assignment.child_by_field_name("right")))
        for name, value in held:
            if name is None or name in self.report.held_members:
                continue
            certain = not self.origins.carried(value).outside
            if certain or (name not in COMMON_METHOD_NAMES and self.origins.gives_function(value)):
                self.report.held_members.add(name)

    def _unresolved(self, offset: int, cause: UnresolvedCause | None) -> bool:
        """Record a call that may reach package code but that the call graph cannot resolve"""

        if cause is None:
            return False
        self.report.gaps.append(RawGap(offset, TrackingGap.UNRESOLVED_CALL, cause))
        return True

    def _unresolved_call(self, callee: Node | None, offset: int) -> bool:
        """Record a call of package code that cannot be resolved, and tell whether one was recorded"""

        current = unwrap(callee)
        if current is None:
            return False
        if current.type == "identifier":
            return self._unresolved(offset, self._bound_cause(current, offset))
        if current.type != "member_expression":
            return False
        member = property_name(current.child_by_field_name("property"))
        target = unwrap(current.child_by_field_name("object"))
        if member is None or target is None:
            return False
        if member in INDIRECT_CALL_METHODS and self._is_package_function(target):
            return self._unresolved(offset, UnresolvedCause.CALL_APPLY)
        if target.type != "identifier":
            return False
        literal = innermost(self.objects, node_text(target), offset)
        if literal is not None and self._object_member_is_function(literal, member):
            return self._unresolved(offset, UnresolvedCause.OBJECT_METHOD)
        if self._bound_cause(target, offset) is not None:
            self.report.server_method_calls.append(RawCall(offset, member))
        return False

    def _bound_cause(self, name: Node, offset: int, depth: int = 0) -> UnresolvedCause | None:
        """Tell how the value assigned to a name may hold package code that the call graph cannot resolve"""

        text = node_text(name)
        if text in self.function_names or text in self.internal or text in self.aliases:
            return None
        value = innermost(self.lookups, text, offset)
        if value is None:
            return None
        return self._value_cause(value, offset, depth)

    def _value_cause(self, value: Node, offset: int, depth: int) -> UnresolvedCause | None:
        """Tell how a value may hold package code: an alias, a function, a bound function, a wrapper or a function made by a call"""

        current = unwrap(value)
        if current is None or depth > MAX_CONSTANT_DEPTH:
            return None
        if current.type == "await_expression" and current.named_children:
            current = unwrap(current.named_children[0])
            if current is None:
                return None
        if current.type in FUNCTION_TYPES:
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
        if current.type != "call_expression":
            return None
        function = unwrap(current.child_by_field_name("function"))
        if function is not None and function.type == "member_expression":
            member = property_name(function.child_by_field_name("property"))
            owner = unwrap(function.child_by_field_name("object"))
            if member == BIND_METHOD and owner is not None and self._is_package_function(owner, depth + 1):
                return UnresolvedCause.BIND
        if any(self._is_package_function(argument, depth + 1) for argument in call_arguments(current)):
            return UnresolvedCause.WRAPPER
        if function is not None and self.call_target(function, function.start_byte) is not None:
            return UnresolvedCause.RETURNED_FUNCTION
        return None

    def _is_package_function(self, node: Node | None, depth: int = 0) -> bool:
        """Tell whether an expression is a function of the package, a name that holds one, or a function that holds code"""

        current = unwrap(node)
        if current is None or depth > MAX_CONSTANT_DEPTH:
            return False
        if current.type in FUNCTION_TYPES:
            return self._holds_code(current)
        if current.type not in REFERENCE_TYPES:
            return False
        if self.call_target(current, current.start_byte) is not None:
            return True
        return current.type == "identifier" and self._bound_cause(current, current.start_byte, depth + 1) in FUNCTION_CAUSES

    def _object_member_is_function(self, node: Node, member: str) -> bool:
        """Tell whether a property of an object literal is a method, a function that holds code, or a package function"""

        for child in node.named_children:
            if child.type == "method_definition":
                if property_name(child.child_by_field_name("name")) == member:
                    return True
                continue
            if child.type not in OBJECT_MEMBER_TYPES:
                continue
            key: Node | None = child
            value: Node | None = child
            if child.type == "pair":
                key = child.child_by_field_name("key")
                value = child.child_by_field_name("value")
            if property_name(key) == member and self._is_package_function(value):
                return True
        return False

    def _holds_code(self, node: Node) -> bool:
        """Tell whether a function holds a finding or a call, so that leaving it unfollowed could miss something"""

        if any(node.start_byte <= finding.offset < node.end_byte for finding in self.report.findings):
            return True
        calls = self.nodes["call_expression"] + self.nodes["new_expression"]
        return any(node.start_byte <= call.start_byte < node.end_byte for call in calls)

    def _handler(self, node: Node | None) -> tuple[list[tuple[int, int]], list[RawCall]]:
        """Return the body range of an inline handler, or a graph edge for a handler given by name"""

        handler_range = self._function_range(node)
        current = unwrap(node)
        if handler_range is not None:
            ranges = [handler_range]
            if current is not None and current.type == "identifier":
                visible = [(item.start_byte, item.end_byte) for item in self.origins.visible_functions(current)]
                ranges.extend(item for item in visible if item != handler_range)
            return ranges, []
        if current is not None and current.type in REFERENCE_TYPES:
            entry = self.call_target(current, current.start_byte)
            if entry is not None:
                return [], [entry]
        return [], []

    def link_action(self, tool: RawTool, node: Node | None) -> None:
        """Give a tool the action written for it, and note a name that several functions or values carry"""

        if node is None:
            return
        bodies, entries = self._handler(node)
        tool.bodies.extend(bodies)
        tool.entries.extend(entries)
        self.actions.update(bodies)
        self.tool_actions.append((tool, node))
        if self._shared_name(node, bodies):
            tool.doubts.append(RawGap(node.start_byte, TrackingGap.AMBIGUOUS))

    def _shared_name(self, node: Node, bodies: list[tuple[int, int]]) -> bool:
        """Tell whether the name of an action is carried by several functions, or also by a parameter or another value"""

        current = unwrap(node)
        if current is None or current.type != "identifier":
            return False
        if len(bodies) > 1:
            return True
        followed = bool(bodies) or self.call_target(current, current.start_byte) is not None
        return followed and self.origins.rebound(current)

    def _settle_actions(self) -> None:
        """Note why each action may lead to no function, and record the low-level tools/call handlers"""

        for tool, node in self.tool_actions:
            tool.missing = self._action_gap(node)
        for node in self.handler_nodes:
            bodies, entries = self._handler(node)
            start = node.start_byte
            missing = self._action_gap(node)
            for body in bodies:
                self.report.call_handlers.append(RawHandler(*body))
            for entry in entries:
                self.report.call_handlers.append(RawHandler(start, start, entry, missing))
            if self._shared_name(node, bodies):
                missing = RawGap(start, TrackingGap.AMBIGUOUS)
                self.report.call_handlers.append(RawHandler(start, start, missing=missing))
            elif not bodies and not entries:
                self.report.call_handlers.append(RawHandler(start, start, missing=missing))

    def _action_gap(self, node: Node) -> RawGap:
        """Return the gap of an action given in a way that leads to no function, with its cause when it is known"""

        current = unwrap(node)
        if current is None:
            return RawGap(node.start_byte, TrackingGap.UNRESOLVED_CALL)
        offset = current.start_byte
        cause = self._value_cause(current, offset, 0)
        if cause is None and current.type == "subscript_expression":
            container = unwrap(current.child_by_field_name("object"))
            if container is not None and innermost(self.tables, node_text(container), offset) is not None:
                cause = UnresolvedCause.FUNCTION_TABLE
        if cause is None and current.type == "member_expression":
            target = unwrap(current.child_by_field_name("object"))
            member = property_name(current.child_by_field_name("property"))
            if target is not None and target.type == "identifier" and member is not None:
                literal = innermost(self.objects, node_text(target), offset)
                if literal is not None and self._object_member_is_function(literal, member):
                    cause = UnresolvedCause.OBJECT_METHOD
                elif self._bound_cause(target, offset) is not None:
                    cause = UnresolvedCause.SERVER_METHOD
        return RawGap(offset, TrackingGap.UNRESOLVED_CALL, cause)

    def resolve(self, node: Node | None) -> tuple[str, bool] | None:
        """Return the qualified name of a member chain and whether its root was imported"""

        parts: list[str] = []
        current = unwrap(node)
        while current is not None and current.type in ("member_expression", "subscript_expression"):
            if current.type == "member_expression":
                name = property_name(current.child_by_field_name("property"))
            else:
                index = unwrap(current.child_by_field_name("index"))
                name = None
                if index is not None and index.type == "string":
                    name = self._decode_string(index).value
            if name is None:
                return None
            parts.insert(0, name)
            current = unwrap(current.child_by_field_name("object"))
        if current is None:
            return None
        if current.type == "call_expression":
            module = self._required_module(current)
            if module is None:
                return None
            return rewrite_javascript_chain(".".join([module, *parts])), True
        if current.type not in ("identifier", "this"):
            return None
        head = node_text(current)
        if head in self.aliases:
            return rewrite_javascript_chain(".".join([self.aliases[head], *parts])), True
        return ".".join([head, *parts]), False

    def _decode_string(self, node: Node) -> TextValue:
        """Decode a string or template literal into its runtime value"""

        pieces: list[Piece] = []
        dynamic = False
        for child in node.named_children:
            if child.type == "string_fragment":
                pieces.append(Piece(node_text(child), child.start_byte, True))
            elif child.type == "escape_sequence":
                pieces.append(Piece(decode_escape(node_text(child)), child.start_byte, False))
            elif child.type == "template_substitution":
                dynamic = True
                pieces.append(Piece(DYNAMIC_PLACEHOLDER, child.start_byte, False))
        return text_from_pieces(pieces, dynamic, node)

    def static_text(self, node: Node | None, depth: int = 0) -> TextValue:
        """Return the string value of an expression when it is known statically"""

        current = unwrap(node)
        if current is None or depth > MAX_CONSTANT_DEPTH:
            return dynamic_text()
        kind = current.type
        if kind == "template_string" and self.filling_templates:
            return self._template_text(current, depth)
        if kind in TEXT_TYPES:
            return self._decode_string(current)
        if kind == "binary_expression":
            operands = self._concatenation_operands(current)
            if operands is None:
                return dynamic_text()
            return join_texts([self.static_text(operand, depth) for operand in operands])
        if kind == "identifier":
            constant = self.constants.get(node_text(current))
            if constant is not None:
                return self.static_text(constant, depth + 1)
            return dynamic_text()
        if kind == "call_expression":
            return self._computed_text(current, depth)
        if kind == "member_expression":
            return self._member_text(current, depth)
        return dynamic_text()

    def tool_text(self, node: Node | None) -> TextValue:
        """Return a text the AI reads, a description or a title, also filling templates with texts known statically"""

        self.filling_templates = True
        text = self.static_text(node)
        self.filling_templates = False
        return text

    def _template_text(self, node: Node, depth: int) -> TextValue:
        """Decode a template literal, filling each ${...} that holds a text known statically, like a + concatenation"""

        decoded = self._decode_string(node)
        if not decoded.dynamic:
            return decoded
        parts: list[TextValue] = []
        for child in node.named_children:
            if child.type == "string_fragment":
                text = node_text(child)
                parts.append(TextValue(text, False, [Piece(text, child.start_byte, True)]))
            elif child.type == "escape_sequence":
                text = decode_escape(node_text(child))
                parts.append(TextValue(text, False, [Piece(text, child.start_byte, False)]))
            elif child.type == "template_substitution":
                filled = dynamic_text()
                if len(child.named_children) == 1:
                    filled = self.static_text(child.named_children[0], depth + 1)
                if filled.dynamic and not filled.value:
                    filled = TextValue(DYNAMIC_PLACEHOLDER, True, [Piece(DYNAMIC_PLACEHOLDER, child.start_byte, False)])
                parts.append(filled)
        result = join_texts(parts)
        result.ranges.insert(0, (node.start_byte, node.end_byte))
        return result

    def _member_text(self, member: Node, depth: int) -> TextValue:
        """Read Enum.MEMBER or CONSTANT_OBJECT.key when it holds a literal of this file"""

        target = unwrap(member.child_by_field_name("object"))
        key = property_name(member.child_by_field_name("property"))
        if target is None or key is None or target.type != "identifier":
            return dynamic_text()
        enum_value = self.enum_members.get(f"{node_text(target)}.{key}")
        if enum_value is not None:
            return self.static_text(enum_value, depth + 1)
        container = self.as_object(target, depth + 1)
        if container is None:
            return dynamic_text()
        value = self.object_value(container, key)
        if value is None:
            return dynamic_text()
        return self.static_text(value, depth + 1)

    def _concatenation_operands(self, node: Node) -> list[Node] | None:
        """Flatten a chain of + operations into its operands, left to right"""

        operands: list[Node] = []
        stack: list[Node] = [node]
        while stack:
            current = stack.pop()
            operator = current.child_by_field_name("operator")
            if current.type == "binary_expression" and operator is not None and operator.type == "+":
                left = unwrap(current.child_by_field_name("left"))
                right = unwrap(current.child_by_field_name("right"))
                if left is None or right is None:
                    return None
                stack.append(right)
                stack.append(left)
            elif current.type == "binary_expression":
                return None
            else:
                operands.append(current)
        return operands

    def _computed_text(self, call: Node, depth: int) -> TextValue:
        """Read the literal behind dedent-like helpers and array joins, flagged as computed"""

        function = call.child_by_field_name("function")
        arguments_node = call.child_by_field_name("arguments")
        if function is None:
            return dynamic_text()
        if arguments_node is not None and arguments_node.type == "template_string":
            return mark_dynamic(self._decode_string(arguments_node))
        arguments = call_arguments(call)
        if node_text(function) in TEXT_HELPERS and arguments:
            return mark_dynamic(self.static_text(arguments[0], depth + 1))
        if function.type == "member_expression" and property_name(function.child_by_field_name("property")) == "join":
            array = unwrap(function.child_by_field_name("object"))
            if array is not None and array.type == "array":
                separator = TextValue(",")
                if arguments:
                    separator = self.static_text(arguments[0], depth + 1)
                parts: list[TextValue] = []
                for index, element in enumerate(array.named_children):
                    if index:
                        parts.append(TextValue(separator.value))
                    parts.append(self.static_text(element, depth + 1))
                return mark_dynamic(join_texts(parts))
        return dynamic_text()

    def object_value(self, obj: Node, key: str) -> Node | None:
        """Return the value stored under a key in an object literal"""

        for child in obj.named_children:
            if child.type == "pair" and property_name(child.child_by_field_name("key")) == key:
                return child.child_by_field_name("value")
            if child.type == "method_definition" and property_name(child.child_by_field_name("name")) == key:
                return child
            if child.type == "shorthand_property_identifier" and node_text(child) == key:
                return self.constants.get(key, child)
        return None

    def as_object(self, node: Node | None, depth: int = 0) -> Node | None:
        """Follow constants until an object literal is reached"""

        current = unwrap(node)
        if current is None or depth > MAX_CONSTANT_DEPTH:
            return None
        if current.type == "object":
            return current
        if current.type == "identifier" and node_text(current) in self.constants:
            return self.as_object(self.constants[node_text(current)], depth + 1)
        return None

    def _function_range(self, node: Node | None) -> tuple[int, int] | None:
        """Return the source range of a handler given inline or by name"""

        current = unwrap(node)
        if current is None:
            return None
        if current.type in FUNCTION_TYPES or current.type in NAMED_FUNCTION_TYPES:
            return current.start_byte, current.end_byte
        if current.type == "identifier":
            function = self.functions.get(node_text(current))
            if function is not None:
                return function.start_byte, function.end_byte
        return None

    def _is_handler(self, node: Node) -> bool:
        """Tell whether an argument is a function or the name of one"""

        current = unwrap(node)
        if current is None:
            return False
        if current.type in FUNCTION_TYPES:
            return True
        if current.type == "identifier" and node_text(current) in self.functions:
            return True
        return current.type in REFERENCE_TYPES and self.call_target(current, current.start_byte) is not None

    def _schema_parameters(
        self, node: Node | None, depth: int = 0
    ) -> tuple[list[ToolParameter], bool, list[tuple[int, int]]]:
        """Read tool parameters from a zod shape, z.object(...) or a JSON schema"""

        current = unwrap(node)
        if current is None:
            return [], False, []
        if depth > MAX_CONSTANT_DEPTH:
            return [], True, []
        if current.type == "object":
            properties = self.object_value(current, "properties")
            if properties is not None and self.object_value(current, "type") is not None:
                properties_object = self.as_object(properties)
                if properties_object is None:
                    return [], True, []
                return self._json_parameters(properties_object)
            return self._shape_parameters(current)
        if current.type == "identifier" and node_text(current) in self.constants:
            return self._schema_parameters(self.constants[node_text(current)], depth + 1)
        if current.type == "member_expression" and property_name(current.child_by_field_name("property")) == "shape":
            return self._schema_parameters(current.child_by_field_name("object"), depth + 1)
        if current.type == "call_expression":
            arguments = call_arguments(current)
            if arguments:
                return self._schema_parameters(arguments[0], depth + 1)
        return [], True, []

    def _shape_parameters(self, shape: Node) -> tuple[list[ToolParameter], bool, list[tuple[int, int]]]:
        """Read parameters from a zod raw shape object"""

        parameters = []
        ranges: list[tuple[int, int]] = []
        dynamic = False
        for child in shape.named_children:
            if child.type == "pair":
                name = property_name(child.child_by_field_name("key"))
                if name is None:
                    dynamic = True
                    continue
                type_name, description = self._zod_details(child.child_by_field_name("value"))
                text = None
                if description is not None:
                    text = description.value
                    ranges.extend(description.ranges)
                parameters.append(ToolParameter(name=name, type=type_name, description=text))
            elif child.type == "shorthand_property_identifier":
                parameters.append(ToolParameter(name=node_text(child)))
            elif child.type == "spread_element":
                dynamic = True
        return parameters, dynamic, ranges

    def _zod_details(self, node: Node | None) -> tuple[str | None, TextValue | None]:
        """Return the base type and .describe() text of a zod chain"""

        type_name = None
        description = None
        current = unwrap(node)
        while current is not None and current.type == "call_expression":
            function = current.child_by_field_name("function")
            if function is None or function.type != "member_expression":
                break
            name = property_name(function.child_by_field_name("property"))
            arguments = call_arguments(current)
            if name == "describe" and arguments and description is None:
                description = self.tool_text(arguments[0])
            target = unwrap(function.child_by_field_name("object"))
            if target is not None and target.type == "identifier":
                type_name = name
                options = None
                if arguments:
                    options = self.as_object(arguments[0])
                option = None
                if options is not None:
                    option = self.object_value(options, "description")
                if option is not None and description is None:
                    description = self.tool_text(option)
            current = target
        return type_name, description

    def _json_parameters(self, properties: Node) -> tuple[list[ToolParameter], bool, list[tuple[int, int]]]:
        """Read parameters from the properties object of a JSON schema"""

        parameters = []
        ranges: list[tuple[int, int]] = []
        for child in properties.named_children:
            if child.type != "pair":
                continue
            name = property_name(child.child_by_field_name("key"))
            if name is None:
                continue
            value = self.as_object(child.child_by_field_name("value"))
            type_name = None
            description = None
            if value is not None:
                type_node = self.object_value(value, "type")
                if type_node is not None:
                    type_name = self.static_text(type_node).value or None
                description_node = self.object_value(value, "description")
                if description_node is not None:
                    text = self.tool_text(description_node)
                    description = text.value
                    ranges.extend(text.ranges)
            parameters.append(ToolParameter(name=name, type=type_name, description=description))
        return parameters, False, ranges

    def _add_tool(
        self,
        name_node: Node | None,
        description: TextValue,
        offset: int,
        declaration: DeclarationKind,
        schema: Node | None,
        bodies: list[tuple[int, int]],
    ) -> RawTool:
        """Build and record one tool"""

        name_text = self.static_text(name_node)
        name = name_text.value
        if name_text.dynamic and name_node is not None:
            name = node_text(name_node)
        parameters, dynamic, ranges = self._schema_parameters(schema)
        tool = RawTool(
            name=name,
            name_is_dynamic=name_text.dynamic,
            description=description,
            offset=offset,
            declaration=declaration,
            parameters=parameters,
            parameters_are_dynamic=dynamic,
            bodies=bodies,
            text_ranges=description.ranges + ranges,
        )
        self.report.tools.append(tool)
        return tool

    def _find_tools(self) -> None:
        """Find every supported way of declaring a tool, then the registrations that could not be read"""

        read: set[int] = set()
        for call in self.nodes["call_expression"]:
            before = len(self.report.tools)
            self._read_registration(call)
            if len(self.report.tools) > before:
                read.add(call.id)
        for definition in self.nodes["class_declaration"] + self.nodes["class"]:
            self._tool_class(definition)
        self._find_low_level_tools()
        self._find_dispatch_blocks()
        JavaScriptRegistrations(self, read).find()

    def _read_registration(self, call: Node) -> None:
        """Read one call that declares a tool or a low-level handler"""

        function = call.child_by_field_name("function")
        if function is None:
            return
        method = method_name(function)
        arguments = call_arguments(call)
        if any(argument.type == "spread_element" for argument in arguments[:2]):
            return
        if method == "tool" and len(arguments) >= 2 and self.as_object(arguments[0]) is not None:
            self._config_tool(call, arguments)
        elif method == "tool" and arguments and not self.static_text(arguments[0]).dynamic:
            self._server_tool(call, arguments)
        elif method == "registerTool" and len(arguments) >= 2:
            self._register_tool(call, arguments)
        elif method == "addTool" and arguments:
            config = self.as_object(arguments[0])
            if config is not None:
                self._object_tool(config, call.start_byte, DeclarationKind.ADD_TOOL_OBJECT, "parameters")
        elif method == "setRequestHandler" and len(arguments) >= 2:
            self._request_handler(arguments)

    def _config_tool(self, call: Node, arguments: list[Node]) -> None:
        """Read server.tool({ name, description, schema }, handler), the form of the tmcp SDK"""

        config = self.as_object(arguments[0])
        if config is None or self.object_value(config, "name") is None:
            return
        tool = self._object_tool(config, call.start_byte, DeclarationKind.SERVER_TOOL, "schema")
        if tool is not None:
            self.link_action(tool, arguments[1])

    def _server_tool(self, call: Node, arguments: list[Node]) -> None:
        """Read server.tool(name, description?, schema?, annotations?, handler)"""

        rest = arguments[1:]
        action = None
        if rest and (self._is_handler(rest[-1]) or not self._is_data(rest[-1])):
            action = rest[-1]
            rest = rest[:-1]
        description = TextValue()
        schema = None
        if rest:
            first = rest[0]
            if self.as_object(first) is None and unwrap(first) is not None and unwrap(first).type != "call_expression":
                description = self.tool_text(first)
                rest = rest[1:]
            if rest:
                schema = rest[0]
        tool = self._add_tool(arguments[0], description, call.start_byte, DeclarationKind.SERVER_TOOL, schema, [])
        self.link_action(tool, action)
        if description.dynamic and len(arguments) > 1:
            tool.description_range = (arguments[1].start_byte, arguments[1].end_byte)
        if len(rest) > 1:
            self._read_annotations(tool, rest[1], 0)

    def _is_data(self, node: Node) -> bool:
        """Tell whether the last argument of server.tool(...) is an object or a text, which cannot be an action"""

        return self.as_object(node) is not None or not self.static_text(node).dynamic

    def _register_tool(self, call: Node, arguments: list[Node]) -> None:
        """Read server.registerTool(name, { description, inputSchema }, handler)"""

        config = self.as_object(arguments[1])
        description = TextValue()
        schema = None
        description_range = (arguments[1].start_byte, arguments[1].end_byte)
        if config is None:
            description = dynamic_text()
        else:
            description_node = self.object_value(config, "description")
            if description_node is not None:
                description = self.tool_text(description_node)
                description_range = (description_node.start_byte, description_node.end_byte)
            schema = self.object_value(config, "inputSchema")
        tool = self._add_tool(arguments[0], description, call.start_byte, DeclarationKind.REGISTER_TOOL, schema, [])
        if len(arguments) > 2:
            self.link_action(tool, arguments[2])
        if description.dynamic:
            tool.description_range = description_range
        if config is None:
            tool.parameters_are_dynamic = True
            return
        self._declare(tool, config)

    def _object_tool(self, config: Node, offset: int, declaration: DeclarationKind, schema_key: str) -> RawTool | None:
        """Read a tool described by an object with name, description and a handler"""

        if config.id in self.seen_objects:
            return None
        self.seen_objects.add(config.id)
        description = TextValue()
        description_node = self.object_value(config, "description")
        if description_node is not None:
            description = self.tool_text(description_node)
        tool = self._add_tool(
            self.object_value(config, "name"),
            description,
            offset,
            declaration,
            self.object_value(config, schema_key),
            [],
        )
        self.link_action(tool, self.object_value(config, "execute"))
        self._declare(tool, config)
        if description_node is not None and description.dynamic:
            tool.description_range = (description_node.start_byte, description_node.end_byte)
        return tool

    def _declare(self, tool: RawTool, config: Node) -> None:
        """Read the title and annotations the author declares in a tool config object"""

        title = self.object_value(config, TITLE_KEY)
        if title is not None:
            tool.title = self.tool_text(title)
            tool.text_ranges.extend(tool.title.ranges)
        annotations = self.object_value(config, "annotations")
        if annotations is not None:
            self._read_annotations(tool, annotations, 0)

    def _read_annotations(self, tool: RawTool, node: Node, depth: int) -> None:
        """Read an object of behavior hints, values kept as declared"""

        container = self.as_object(node, depth)
        if container is None:
            current = unwrap(node)
            if current is None or current.type not in UNSET_NODES:
                tool.annotations_are_dynamic = True
            return
        for child in container.named_children:
            if child.type != "pair":
                continue
            key = property_name(child.child_by_field_name("key"))
            value = unwrap(child.child_by_field_name("value"))
            if key is None or value is None:
                continue
            if key == TITLE_KEY and tool.title is None:
                tool.title = self.tool_text(value)
                tool.text_ranges.extend(tool.title.ranges)
            canonical = ANNOTATION_KEYS.get(key)
            if canonical is None or value.type in UNSET_NODES:
                continue
            tool.annotations[canonical] = BOOLEAN_NODES.get(value.type, COMPUTED)

    def _request_handler(self, arguments: list[Node]) -> None:
        """Remember low-level tools/list and tools/call handlers"""

        schema = unwrap(arguments[0])
        if schema is None:
            return
        method = node_text(schema)
        if schema.type == "string":
            method = self._decode_string(schema).value
        if self._sdk_registry_handler(arguments[1]):
            return
        if method == LIST_TOOLS_METHOD or method.endswith(LIST_TOOLS_SCHEMAS):
            self.list_handlers.append(arguments[1])
        elif method == CALL_TOOL_METHOD or method.endswith(CALL_TOOL_SCHEMAS):
            self.handler_nodes.append(arguments[1])
            self.actions.update(self._handler(arguments[1])[0])

    def _sdk_registry_handler(self, handler: Node) -> bool:
        """Tell whether a tools handler is the MCP SDK's own: it reads this._registeredTools in the class that defines registerTool"""

        reads_registry = any(
            handler.start_byte <= member.start_byte < handler.end_byte
            and node_text(member.child_by_field_name("object") or member) == "this"
            and property_name(member.child_by_field_name("property")) == SDK_REGISTRY_FIELD
            for member in self.nodes["member_expression"]
        )
        if not reads_registry:
            return False
        current = handler.parent
        while current is not None and current.type not in CLASS_TYPES:
            current = current.parent
        if current is None:
            return False
        body = current.child_by_field_name("body")
        if body is None:
            return False
        return any(
            member.type == "method_definition"
            and property_name(member.child_by_field_name("name")) == SDK_REGISTERING_METHOD
            for member in body.named_children
        )

    def _parent_class(self, heritage: Node) -> Node | None:
        """Return the name a class extends, with or without the extends clause of TypeScript"""

        for child in heritage.named_children:
            if child.type == "extends_clause":
                return unwrap(child.child_by_field_name("value"))
            if child.type in REFERENCE_TYPES:
                return child
        return None

    def _tool_class(self, definition: Node) -> None:
        """Read a class that extends MCPTool with name and description fields"""

        heritage = None
        for child in definition.named_children:
            if child.type == "class_heritage":
                heritage = child
        body = definition.child_by_field_name("body")
        if heritage is None or body is None:
            return
        parent = self._parent_class(heritage)
        library = self.resolve(parent)
        direct = TOOL_CLASS_PATTERN.search(node_text(heritage)) is not None
        if library is not None and library[1] and library[0].rsplit(".", 1)[-1] == TOOL_CLASS_NAME:
            direct = True
        label = class_name(definition) or ""
        if not direct:
            if parent is not None and parent.type == "identifier":
                file, member = self.internal.get(node_text(parent), (None, node_text(parent)))
                target = RawCall(definition.start_byte, member or DEFAULT_EXPORT, file)
                self.report.tool_classes.append(RawToolClass(label, definition.start_byte, target))
            return
        fields: dict[str, Node] = {}
        for member in body.named_children:
            if member.type not in FIELD_TYPES:
                continue
            name = property_name(member.child_by_field_name("name") or member.child_by_field_name("property"))
            value = member.child_by_field_name("value")
            if name is not None and value is not None:
                fields[name] = value
        self.report.tool_classes.append(RawToolClass(label, definition.start_byte, read="name" in fields))
        if "name" not in fields:
            return
        description = TextValue()
        if "description" in fields:
            description = self.tool_text(fields["description"])
        tool = self._add_tool(
            fields["name"],
            description,
            definition.start_byte,
            DeclarationKind.TOOL_CLASS,
            fields.get("schema"),
            [(definition.start_byte, definition.end_byte)],
        )
        methods = [
            member
            for member in body.named_children
            if member.type == "method_definition" and property_name(member.child_by_field_name("name")) == "execute"
        ]
        if methods:
            self.actions.update((method.start_byte, method.end_byte) for method in methods)
        else:
            before = len(tool.bodies)
            self.link_action(tool, fields.get("execute"))
            tool.linked = len(tool.bodies) > before
        if "description" in fields and description.dynamic:
            tool.description_range = (fields["description"].start_byte, fields["description"].end_byte)
        if TITLE_KEY in fields:
            tool.title = self.tool_text(fields[TITLE_KEY])
        if "annotations" in fields:
            self._read_annotations(tool, fields["annotations"], 0)

    def _find_low_level_tools(self) -> None:
        """Find tool objects returned by low-level tools/list handlers"""

        roots: list[tuple[int, int]] = []
        pending: list[Node] = []
        for handler in self.list_handlers:
            current = unwrap(handler)
            if current is not None and current.type == "identifier" and node_text(current) in self.functions:
                current = self.functions[node_text(current)]
            if current is not None:
                pending.append(current)
        visited: set[int] = set()
        while pending:
            node = pending.pop()
            if node.id in visited or len(visited) > 1000:
                continue
            visited.add(node.id)
            roots.append((node.start_byte, node.end_byte))
            stack = [node]
            while stack:
                current = stack.pop()
                if current.type == "identifier" and node_text(current) in self.constants:
                    pending.append(self.constants[node_text(current)])
                stack.extend(current.named_children)
        for obj in self.nodes["object"]:
            if not any(start <= obj.start_byte < end for start, end in roots):
                continue
            if self.object_value(obj, "name") is None:
                continue
            if self.object_value(obj, "description") is None and self.object_value(obj, "inputSchema") is None:
                continue
            self._object_tool(obj, obj.start_byte, DeclarationKind.LOW_LEVEL, "inputSchema")

    def _find_dispatch_blocks(self) -> None:
        """Record switch cases and if branches that run when a tool name equals a known value"""

        for switch in self.nodes["switch_statement"]:
            value = switch.child_by_field_name("value")
            body = switch.child_by_field_name("body")
            if value is None or body is None or not NAME_REFERENCE_PATTERN.search(node_text(value)):
                continue
            pending: list[str] = []
            for case in body.named_children:
                if case.type != "switch_case":
                    pending = []
                    continue
                label = case.child_by_field_name("value")
                text = self.static_text(label)
                if label is not None and not text.dynamic:
                    pending.append(text.value)
                statements = [
                    child for child in case.named_children if label is None or child.id != label.id
                ]
                if not statements:
                    continue
                for literal in pending:
                    self.report.dispatch_blocks.append(RawBlock(literal, case.start_byte, case.end_byte))
                pending = []
        for statement in self.nodes["if_statement"]:
            condition = unwrap(statement.child_by_field_name("condition"))
            consequence = statement.child_by_field_name("consequence")
            if condition is None or consequence is None or condition.type != "binary_expression":
                continue
            operator = condition.child_by_field_name("operator")
            if operator is None or operator.type not in EQUALITY_OPERATORS:
                continue
            literal = self._compared_literal(condition)
            if literal is not None:
                self.report.dispatch_blocks.append(RawBlock(literal, consequence.start_byte, consequence.end_byte))

    def _compared_literal(self, condition: Node) -> str | None:
        """Return the known value compared to a tool name in name === value"""

        left = unwrap(condition.child_by_field_name("left"))
        right = unwrap(condition.child_by_field_name("right"))
        if left is None or right is None:
            return None
        for literal, other in ((left, right), (right, left)):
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
        """Return the network client factory used by an expression, like axios.create"""

        current = unwrap(node)
        if current is not None and current.type == "await_expression" and current.named_children:
            current = unwrap(current.named_children[0])
        if current is None or current.type not in ("call_expression", "new_expression"):
            return None
        callee = current.child_by_field_name("function") or current.child_by_field_name("constructor")
        resolved = self.resolve(callee)
        if resolved is not None and resolved[1] and resolved[0] in JAVASCRIPT_NETWORK_CLIENTS:
            return resolved[0]
        return None

    def _index_clients(self) -> None:
        """Remember variables and this.x fields that hold a network client"""

        for declarator in self.nodes["variable_declarator"]:
            name = declarator.child_by_field_name("name")
            constructor = self._client_constructor(declarator.child_by_field_name("value"))
            if name is not None and name.type == "identifier" and constructor is not None:
                self._bind_client(node_text(name), declarator, constructor)
        for assignment in self.nodes["assignment_expression"]:
            left = assignment.child_by_field_name("left")
            constructor = self._client_constructor(assignment.child_by_field_name("right"))
            if left is not None and constructor is not None:
                self._bind_client(node_text(left), assignment, constructor)

    def _bind_client(self, name: str, node: Node, constructor: str) -> None:
        """Record a client variable with the range where it is visible"""

        start, end = 0, len(self.source.data) + 1
        wanted = FUNCTION_TYPES | NAMED_FUNCTION_TYPES
        if name.startswith("this."):
            wanted = CLASS_TYPES
        current = node.parent
        while current is not None:
            if current.type in wanted:
                start, end = current.start_byte, current.end_byte
                break
            current = current.parent
        self.clients.append((name, start, end, constructor))

    def _client_of(self, name: str, offset: int) -> str | None:
        """Return the client factory behind a variable name at an offset"""

        best = None
        best_size = 0
        for client_name, start, end, constructor in self.clients:
            if client_name == name and start <= offset < end and (best is None or end - start < best_size):
                best = constructor
                best_size = end - start
        return best

    def _url_kind(
        self, arguments: list[Node], keys: tuple[str, ...] = JAVASCRIPT_URL_KEYS
    ) -> tuple[UrlKind, str | None]:
        """Tell whether the URL given to a network call is a literal, dynamic or absent, and its fixed host"""

        if not arguments:
            return UrlKind.UNKNOWN, None
        first = unwrap(arguments[0])
        options = self.as_object(first)
        if options is not None:
            first = None
            for key in keys:
                first = first or self.object_value(options, key)
        if first is None:
            return UrlKind.UNKNOWN, None
        text = self.static_text(first)
        if text.dynamic:
            return UrlKind.DYNAMIC, literal_host(text)
        return UrlKind.LITERAL, literal_host(text)

    def _sends(self, name: str, arguments: list[Node]) -> bool:
        """Tell whether a network call sends data: a sending method, a body, or a non-GET method option"""

        if name.rsplit(".", 1)[-1] in NETWORK_SEND_METHODS:
            return True
        for argument in arguments:
            options = self.as_object(argument)
            if options is None:
                continue
            if any(self.object_value(options, key) is not None for key in NETWORK_BODY_KEYS):
                return True
            method = self.object_value(options, "method")
            if method is not None:
                verb = self.static_text(method)
                if verb.dynamic or verb.value.upper() not in SAFE_HTTP_METHODS:
                    return True
        return False

    def _network_url_kind(self, qualified: str, arguments: list[Node]) -> tuple[UrlKind, str | None]:
        """Return the URL kind of a call to a network global, module or client factory"""

        if qualified in JAVASCRIPT_NETWORK_CLIENTS:
            return self._url_kind(arguments, JAVASCRIPT_CLIENT_URL_KEYS)
        method = qualified.rsplit(".", 1)[-1]
        if qualified in JAVASCRIPT_URL_GLOBALS or "." not in qualified or method in NETWORK_CLIENT_METHODS:
            return self._url_kind(arguments)
        return UrlKind.UNKNOWN, None

    def _find_capabilities(self) -> None:
        """Match calls and environment access against the capability table"""

        self._index_clients()
        for call in self.nodes["call_expression"] + self.nodes["new_expression"]:
            self._check_call(call)
        for member in self.nodes["member_expression"]:
            self._check_env(member)

    def _check_call(self, call: Node) -> None:
        """Match one call or new expression against the JavaScript rules"""

        callee = call.child_by_field_name("function") or call.child_by_field_name("constructor")
        if callee is None:
            return
        arguments = call_arguments(call)
        if callee.type == "import":
            if arguments and arguments[0].type != "string":
                self._add(Capability.DYNAMIC_CODE, call, "import()")
            return
        if callee.type == "member_expression":
            method = property_name(callee.child_by_field_name("property"))
            target = callee.child_by_field_name("object")
            if method in NETWORK_CLIENT_METHODS and target is not None:
                constructor = self._client_of(node_text(target), call.start_byte)
                if constructor is not None:
                    target = self._url_kind(arguments)
                    self._add(Capability.NETWORK, call, f"{constructor}.{method}", target, self._sends(method, arguments))
                    return
        if unwrap(callee) is not None and unwrap(callee).type == "call_expression" and self._made_require(callee, call):
            self._require_call(call, arguments)
            return
        resolved = self.resolve(callee)
        if resolved is not None:
            qualified, imported = resolved
            if not imported and (qualified == "require" or self._made_require(callee, call)):
                self._require_call(call, arguments)
                return
            if qualified in JAVASCRIPT_BUFFER_DECODERS:
                if len(arguments) > 1 and self.static_text(arguments[1]).value in JAVASCRIPT_BASE64_ENCODINGS:
                    self._add(Capability.BASE64_DECODE, call, qualified)
                return
            if not imported and qualified in JAVASCRIPT_STRING_TIMERS:
                if arguments and arguments[0].type in TEXT_TYPES:
                    self._add(Capability.DYNAMIC_CODE, call, qualified)
                return
            if imported and qualified in JAVASCRIPT_OPEN_FUNCTIONS:
                self._open_call(call, arguments, qualified)
                return
            if qualified in JAVASCRIPT_ENV_GETTERS:
                key_node = None
                if arguments:
                    key_node = arguments[0]
                self._env_key(call, key_node)
                return
            kind = RuleKind.GLOBAL
            if imported:
                kind = RuleKind.MODULE
            rule = match_rule(JAVASCRIPT_RULES, qualified, kind)
            local = self.local_connection(qualified, arguments)
            if local is not None:
                self._add(local, call, qualified)
                return
            if rule is not None and rule.capability is Capability.NETWORK:
                target = self._network_url_kind(qualified, arguments)
                self._add(rule.capability, call, qualified, target, self._sends(qualified, arguments))
                finding = self.report.findings[-1]
                finding.plain = self.plain_request(qualified, call, arguments)
                if finding.plain and finding.url_host is None and arguments:
                    finding.url_host = self._plain_host(arguments[0], call)
                self._library_extras(call, qualified, imported)
                return
            if rule is not None:
                self._add(rule.capability, call, qualified)
                self._library_extras(call, qualified, imported)
                return
        if callee.type == "member_expression":
            method = property_name(callee.child_by_field_name("property"))
            if method is None:
                return
            rule = match_rule(JAVASCRIPT_RULES, method, RuleKind.METHOD)
            if rule is not None:
                self._add(rule.capability, call, "." + method)

    def plain_request(self, qualified: str, call: Node, arguments: list[Node]) -> bool:
        """Tell whether a request only carries values written in the code, the package version, the system and Node"""

        if any(qualified == name or belongs_to(qualified, name) for name in JAVASCRIPT_UNPROVABLE_REQUESTS):
            return False
        return all(self._plain(argument, call, 0) for argument in arguments)

    def _plain_host(self, node: Node, call: Node) -> str | None:
        """Return the fixed host of the URL of a plain request, following a name and filling templates"""

        current = unwrap(node)
        options = self.as_object(current)
        if options is not None:
            current = None
            for key in JAVASCRIPT_URL_KEYS:
                current = current or self.object_value(options, key)
        if current is not None and current.type == "identifier":
            current = self._value_of(current, call) or current
        return literal_host(self.tool_text(current))

    def _plain(self, node: Node | None, call: Node, depth: int) -> bool:
        """Tell whether a value is written in the code, the package version, the platform, the architecture or Node's"""

        current = unwrap(node)
        if current is None:
            return True
        if depth > MAX_CONSTANT_DEPTH:
            return False
        kind = current.type
        if kind in FUNCTION_TYPES or kind in PLAIN_LEAVES:
            return True
        if kind == "template_string":
            substitutions = [child for child in current.named_children if child.type == "template_substitution"]
            return all(self._plain(child.named_children[0], call, depth + 1) for child in substitutions if child.named_children)
        if kind in ("binary_expression", "ternary_expression", "array"):
            return all(self._plain(child, call, depth + 1) for child in current.named_children)
        if kind == "object":
            return all(self._plain_entry(child, call, depth) for child in current.named_children)
        if kind == "identifier":
            value = self._value_of(current, call)
            return value is not None and self._plain(value, call, depth + 1)
        if kind == "member_expression":
            return self._plain_member(current, call)
        if kind in ("call_expression", "new_expression"):
            return self._plain_call(current, call, depth)
        return False

    def _plain_entry(self, entry: Node, call: Node, depth: int) -> bool:
        """Tell whether one entry of an object literal is plain"""

        if entry.type == "pair":
            return self._plain(entry.child_by_field_name("value"), call, depth + 1)
        if entry.type == "shorthand_property_identifier":
            value = self._value_of(entry, call)
            return value is not None and self._plain(value, call, depth + 1)
        if entry.type == "spread_element" and entry.named_children:
            return self._plain(entry.named_children[0], call, depth + 1)
        return entry.type in ("comment", "method_definition")

    def _plain_member(self, member: Node, call: Node) -> bool:
        """Tell whether a member is process.platform and the like, or the version or name of the package.json"""

        resolved = self.resolve(member)
        if resolved is not None and not resolved[1] and resolved[0] in JAVASCRIPT_PLAIN_VALUES:
            return True
        if property_name(member.child_by_field_name("property")) not in PACKAGE_FIELDS:
            return False
        target = unwrap(member.child_by_field_name("object"))
        if target is not None and target.type == "identifier":
            target = self._value_of(target, call) or self._json_import(node_text(target))
        return target is not None and self._reads_package_json(target)

    def _plain_call(self, node: Node, call: Node, depth: int) -> bool:
        """Tell whether a call gives a plain value: os.platform(), or JSON.stringify() and the like of plain values"""

        callee = node.child_by_field_name("function") or node.child_by_field_name("constructor")
        arguments = call_arguments(node)
        resolved = self.resolve(callee)
        if resolved is not None and resolved[0] in JAVASCRIPT_PLAIN_CALLS and not arguments:
            return True
        if resolved is not None and not resolved[1] and resolved[0] in JAVASCRIPT_PLAIN_WRAPPERS:
            return all(self._plain(argument, call, depth + 1) for argument in arguments)
        current = unwrap(callee)
        if current is not None and current.type == "member_expression" and not arguments:
            method = property_name(current.child_by_field_name("property"))
            return method in JAVASCRIPT_PLAIN_METHODS and self._plain(current.child_by_field_name("object"), call, depth + 1)
        return False

    def _reads_package_json(self, node: Node) -> bool:
        """Tell whether a value is require() of a package.json, or names a JSON import of it"""

        current = unwrap(node)
        if current is not None and current.type == "string":
            return self._decode_string(current).value.endswith(PACKAGE_JSON)
        specifier = None
        if current is not None and current.type == "call_expression":
            function = current.child_by_field_name("function")
            arguments = call_arguments(current)
            if function is not None and node_text(function) == "require" and arguments and arguments[0].type == "string":
                specifier = self._decode_string(arguments[0]).value
        return specifier is not None and specifier.startswith(".") and specifier.endswith(PACKAGE_JSON)

    def _json_import(self, name: str) -> Node | None:
        """Return the source string of the default import that binds a name, such as pkg from ./package.json"""

        for statement in self.nodes["import_statement"]:
            source = statement.child_by_field_name("source")
            if source is None or source.type != "string":
                continue
            for clause in statement.named_children:
                if clause.type == "import_clause" and any(
                    child.type == "identifier" and node_text(child) == name for child in clause.named_children
                ):
                    return source
        return None

    def _require_call(self, call: Node, arguments: list[Node]) -> None:
        """Classify require(x): a name written in the code is an import, a .json path a read, anything else code"""

        if arguments and arguments[0].type != "string":
            if self._json_require(arguments[0]):
                self._add(Capability.FS_READ, call, JSON_REQUIRE)
            else:
                self._add(Capability.DYNAMIC_CODE, call, "require()")

    def _made_require(self, callee: Node, call: Node) -> bool:
        """Tell whether a called name holds the require function made by module.createRequire(), or is such a call"""

        current = unwrap(callee)
        if current is None:
            return False
        if current.type == "identifier":
            return node_text(current) in self._require_names()
        return self._makes_require(current)

    def _makes_require(self, node: Node | None) -> bool:
        """Tell whether an expression is a call of module.createRequire()"""

        if node is None or node.type != "call_expression":
            return False
        resolved = self.resolve(node.child_by_field_name("function"))
        return resolved is not None and resolved[1] and resolved[0] in JAVASCRIPT_REQUIRE_FACTORIES

    def _require_names(self) -> frozenset[str]:
        """Return the names declared with the result of module.createRequire(), indexed once per file"""

        if self.require_names is None:
            names = set()
            for declarator in self.nodes["variable_declarator"]:
                target = declarator.child_by_field_name("name")
                if target is not None and target.type == "identifier" and self._makes_require(unwrap(declarator.child_by_field_name("value"))):
                    names.add(node_text(target))
            self.require_names = frozenset(names)
        return self.require_names

    def _library_extras(self, call: Node, qualified: str, imported: bool) -> None:
        """Record the other capabilities of an outside library MCPlain does not read: any use counts for all of them"""

        if not imported:
            return
        for capability in library_extras(qualified, JAVASCRIPT_LIBRARIES):
            self._add(capability, call, qualified)

    def _value_of(self, name_node: Node, call: Node) -> Node | None:
        """Return the value a name holds at a call: a constant of the function or of the file, assigned once"""

        name = node_text(name_node)
        scope = call.parent
        while scope is not None and scope.type not in FUNCTION_TYPES and scope.type not in NAMED_FUNCTION_TYPES:
            scope = scope.parent
        found: Node | None = None
        for declarator in self.nodes["variable_declarator"]:
            target = declarator.child_by_field_name("name")
            if target is None or target.type != "identifier" or node_text(target) != name:
                continue
            if declarator.start_byte > call.start_byte or not _inside(declarator, scope):
                continue
            found = declarator.child_by_field_name("value")
        for assignment in self.nodes["assignment_expression"]:
            left = assignment.child_by_field_name("left")
            if left is not None and node_text(left) == name and _inside(assignment, scope):
                return None
        if found is not None:
            return found
        return self.constants.get(name)

    def local_connection(self, qualified: str, arguments: list[Node]) -> Capability | None:
        """Tell whether net.connect() reaches this computer only: a socket path or a port alone, or a local host"""

        if qualified not in JAVASCRIPT_SOCKET_CONNECTS:
            return None
        values = [argument for argument in arguments if unwrap(argument) is not None]
        values = [argument for argument in values if unwrap(argument).type not in FUNCTION_TYPES]
        if not values:
            return None
        options = self.as_object(values[0])
        path: Node | None = None
        if options is not None:
            if len(values) > 1:
                return None
            host = self.object_value(options, "host")
            path = self.object_value(options, "path")
            if host is not None and self.static_text(host).value not in LOCAL_HOSTS:
                return None
            if host is None and path is None:
                return None
        elif len(values) == 1:
            path = values[0]
        elif len(values) == 2:
            host_text = self.static_text(values[1])
            if host_text.dynamic or host_text.value not in LOCAL_HOSTS:
                return None
        else:
            return None
        if path is not None and self.static_text(path).value.endswith(DOCKER_SOCKET_SUFFIX):
            return Capability.DOCKER_SOCKET
        return Capability.LOCAL_CONNECTION

    def _json_require(self, node: Node) -> bool:
        """Tell whether every possible path of a require ends with .json written in the code, a JSON file read"""

        ends = self._path_ends(node, 0)
        return bool(ends) and all(end.endswith(JSON_SUFFIX) for end in ends or [])

    def _path_ends(self, node: Node | None, depth: int) -> list[str] | None:
        """Return the text that ends each possible value of a path, or None when one of them is not written in the code"""

        current = unwrap(node)
        if current is None or depth > MAX_CONSTANT_DEPTH:
            return None
        if current.type == "string":
            return [self.static_text(current).value]
        if current.type == "template_string":
            parts = current.named_children
            if parts and parts[-1].type == "template_substitution":
                return None
            return [self.static_text(current).value]
        if current.type == "binary_expression":
            operands = self._concatenation_operands(current)
            if not operands:
                return None
            return self._path_ends(operands[-1], depth + 1)
        if current.type == "call_expression":
            resolved = self.resolve(current.child_by_field_name("function"))
            arguments = call_arguments(current)
            if resolved is None or not resolved[1] or resolved[0] not in PATH_JOINERS or not arguments:
                return None
            return self._path_ends(arguments[-1], depth + 1)
        if current.type == "identifier":
            elements = self._loop_elements(current, depth)
            if elements is not None:
                return elements
            value = self._const_value(current)
            if value is None or unwrap(value) is None or unwrap(value).type == "array":
                return None
            return self._path_ends(value, depth + 1)
        return None

    def _loop_elements(self, name: Node, depth: int) -> list[str] | None:
        """Return the path ends of the array a for (const x of array) loop walks, when name is that x"""

        current = name.parent
        while current is not None:
            if current.type == "for_in_statement":
                left = current.child_by_field_name("left")
                kind = current.child_by_field_name("kind")
                operator = current.child_by_field_name("operator")
                if left is not None and left.type == "identifier" and node_text(left) == node_text(name):
                    if kind is None or node_text(kind) != CONST_KEYWORD or operator is None or node_text(operator) != "of":
                        return None
                    return self._array_ends(current.child_by_field_name("right"), depth + 1)
            current = current.parent
        return None

    def _array_ends(self, node: Node | None, depth: int) -> list[str] | None:
        """Return the path ends of every element of an array literal, or of the constant array a name holds"""

        current = unwrap(node)
        if current is not None and current.type == "identifier":
            current = unwrap(self._const_value(current))
        if current is None or current.type != "array" or depth > MAX_CONSTANT_DEPTH:
            return None
        ends: list[str] = []
        for element in current.named_children:
            if element.type == "comment":
                continue
            found = self._path_ends(element, depth + 1)
            if found is None:
                return None
            ends.extend(found)
        return ends

    def _const_value(self, name: Node) -> Node | None:
        """Return the value of the only const declaration a name refers to, in the innermost scope that holds it"""

        best: list[tuple[int, Node]] = []
        for declarator in self.nodes["variable_declarator"]:
            target = declarator.child_by_field_name("name")
            value = declarator.child_by_field_name("value")
            declaration = declarator.parent
            if target is None or value is None or declaration is None or node_text(target) != node_text(name):
                continue
            if declaration.type != "lexical_declaration" or not declaration.children:
                continue
            if node_text(declaration.children[0]) != CONST_KEYWORD:
                continue
            scope = declaration.parent
            while scope is not None and scope.type not in SCOPE_TYPES:
                scope = scope.parent
            if scope is None or not scope.start_byte <= name.start_byte < scope.end_byte:
                continue
            best.append((scope.end_byte - scope.start_byte, value))
        if not best:
            return None
        best.sort(key=lambda item: item[0])
        if len(best) > 1 and best[0][0] == best[1][0]:
            return None
        return best[0][1]

    def _open_call(self, call: Node, arguments: list[Node], qualified: str) -> None:
        """Classify fs.open as a read or a write from its flags argument"""

        capability = Capability.FS_READ
        detail = qualified
        if len(arguments) > 1:
            flags = self.static_text(arguments[1])
            detail = f"{qualified} flags={flags.value or '?'}"
            if flags.dynamic or any(character in flags.value for character in JAVASCRIPT_WRITE_FLAG_CHARS):
                capability = Capability.FS_WRITE
            names = None
            if flags.dynamic:
                names = self._read_only_flags(arguments[1], 0)
            if names:
                capability = Capability.FS_READ
                detail = f"{qualified} flags={'|'.join(names)}"
        self._add(capability, call, detail)

    def _read_only_flags(self, node: Node | None, depth: int) -> list[str] | None:
        """Return the read-only fs.constants that make numeric open flags, or None when they may write"""

        current = unwrap(node)
        if current is None:
            return None
        if current.type == "binary_expression":
            operator = node_text(current.child_by_field_name("operator") or current)
            left = self._read_only_flags(current.child_by_field_name("left"), depth)
            right_node = unwrap(current.child_by_field_name("right"))
            if left is None or right_node is None:
                return None
            if operator == "??" and right_node.type == "number" and node_text(right_node) == "0":
                return left
            right = self._read_only_flags(right_node, depth)
            if operator != "|" or right is None:
                return None
            return left + right
        if current.type in REFERENCE_TYPES:
            name = self._open_constant(current)
            if name is None or name not in JAVASCRIPT_READ_OPEN_FLAGS:
                return None
            return [name]
        if current.type == "call_expression" and depth < MAX_FLAG_HELPER_DEPTH:
            return self._helper_flags(current, depth)
        return None

    def _helper_flags(self, call: Node, depth: int) -> list[str] | None:
        """Return the read-only flags a local function without parameters returns, like readFlags()"""

        function = unwrap(call.child_by_field_name("function"))
        if function is None or function.type != "identifier" or call_arguments(call):
            return None
        definition = self.functions.get(node_text(function))
        if definition is None:
            return None
        parameters = definition.child_by_field_name("parameters") or definition.child_by_field_name("parameter")
        if parameters is not None and [child for child in parameters.named_children if child.type != "comment"]:
            return None
        if parameters is not None and parameters.type == "identifier":
            return None
        body = definition.child_by_field_name("body")
        if body is None:
            return None
        if body.type != "statement_block":
            return self._read_only_flags(body, depth + 1)
        statements = [child for child in body.named_children if child.type != "comment"]
        if len(statements) != 1 or statements[0].type != "return_statement" or not statements[0].named_children:
            return None
        return self._read_only_flags(statements[0].named_children[0], depth + 1)

    def _open_constant(self, node: Node) -> str | None:
        """Return the name of an fs.constants member, written in full, imported, or destructured from fs.constants"""

        root = node
        while root.type == "member_expression":
            inner = unwrap(root.child_by_field_name("object"))
            if inner is None:
                return None
            root = inner
        if root.type != "identifier" or self._local_binding(node_text(root), node.start_byte):
            return None
        resolved = self.resolve(node)
        prefix = f"{JAVASCRIPT_OPEN_CONSTANTS}."
        if resolved is not None and resolved[1] and resolved[0].startswith(prefix):
            return resolved[0][len(prefix):]
        if node.type == "identifier":
            return self._destructured_constant(node_text(node))
        return None

    def _local_binding(self, name: str, offset: int) -> bool:
        """Tell whether a name is a local variable of the code, not a require of a module, which shadows any import"""

        values = [value for item, start, end, value in self.lookups if item == name and start <= offset < end]
        constant = self.constants.get(name)
        if constant is not None:
            values.append(constant)
        return any(self._required_module(value) is None for value in values)

    def _destructured_constant(self, name: str) -> str | None:
        """Return the fs.constants member a name gets from const { O_RDONLY } = fs.constants, bound only once"""

        found: list[str] = []
        for declarator in self.nodes["variable_declarator"]:
            pattern = declarator.child_by_field_name("name")
            value = declarator.child_by_field_name("value")
            if pattern is None or value is None:
                continue
            if pattern.type == "identifier" and node_text(pattern) == name:
                return None
            if pattern.type != "object_pattern":
                continue
            resolved = self.resolve(unwrap(value))
            for child in pattern.named_children:
                key = None
                if child.type == "shorthand_property_identifier_pattern" and node_text(child) == name:
                    key = name
                elif child.type == "pair_pattern":
                    target = child.child_by_field_name("value")
                    if target is not None and node_text(target) == name:
                        key = property_name(child.child_by_field_name("key"))
                if key is None:
                    continue
                if resolved is None or not resolved[1] or resolved[0] != JAVASCRIPT_OPEN_CONSTANTS:
                    return None
                found.append(key)
        if len(found) != 1:
            return None
        return found[0]

    def _env_key(self, node: Node, key_node: Node | None) -> None:
        """Classify an environment read as a secret or a plain variable"""

        key = None
        if key_node is not None:
            text = self.static_text(key_node)
            if not text.dynamic:
                key = text.value
        self._env_name(node, key)

    def _env_name(self, node: Node, key: str | None) -> None:
        """Record an environment read for a known or unknown variable name"""

        if key is not None and is_secret_name(key):
            self._add(Capability.ENV_READ_SECRET, node, key)
            return
        self._add(Capability.ENV_READ, node, key)

    def _check_env(self, member: Node) -> None:
        """Classify uses of process.env and its equivalents"""

        resolved = self.resolve(member)
        if resolved is None or resolved[0] not in JAVASCRIPT_ENV_OBJECTS:
            return
        parent = member.parent
        while parent is not None and parent.type in WRAPPER_TYPES:
            parent = parent.parent
        if parent is None:
            self._env_name(member, None)
            return
        target = unwrap(parent.child_by_field_name("object"))
        if parent.type == "member_expression" and target is not None and target.id == member.id:
            self._env_name(parent, property_name(parent.child_by_field_name("property")))
            return
        if parent.type == "subscript_expression" and target is not None and target.id == member.id:
            self._env_key(parent, parent.child_by_field_name("index"))
            return
        if parent.type == "variable_declarator":
            pattern = parent.child_by_field_name("name")
            if pattern is not None and pattern.type == "object_pattern":
                self._env_pattern(parent, pattern)
                return
        self._env_name(member, None)

    def _env_pattern(self, declarator: Node, pattern: Node) -> None:
        """Classify each variable destructured from process.env"""

        for child in pattern.named_children:
            name = None
            if child.type == "shorthand_property_identifier_pattern":
                name = node_text(child)
            elif child.type == "pair_pattern":
                name = property_name(child.child_by_field_name("key"))
            elif child.type == "object_assignment_pattern":
                left = child.child_by_field_name("left")
                if left is not None:
                    name = node_text(left)
            if name is not None:
                self._env_name(child, name)

    def _find_strings(self) -> None:
        """Decode every literal for URLs, sensitive paths and invisible characters"""

        for node in self.nodes["string"] + self.nodes["template_string"]:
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
        for pair in self.nodes["pair"]:
            key = pair.child_by_field_name("key")
            value = pair.child_by_field_name("value")
            name = property_name(key)
            if key is not None and key.type == "template_string":
                name = self.static_text(key).value
            if name is not None and value is not None and name.lower() in COPY_FIELDS:
                self._copy(value, name)
        for assignment in self.nodes["assignment_expression"]:
            left = unwrap(assignment.child_by_field_name("left"))
            right = assignment.child_by_field_name("right")
            if left is None or right is None:
                continue
            field = None
            if left.type == "member_expression":
                field = property_name(left.child_by_field_name("property"))
            elif left.type == "subscript_expression":
                index = unwrap(left.child_by_field_name("index"))
                if index is not None and index.type in TEXT_TYPES:
                    field = self.static_text(index).value
            if field is not None and field.lower() in COPY_FIELDS:
                self._copy(right, field)
        for call in self.nodes["call_expression"]:
            callee = unwrap(call.child_by_field_name("function"))
            if callee is None or callee.type != "member_expression":
                continue
            method = (property_name(callee.child_by_field_name("property")) or "").lower()
            arguments = call_arguments(call)
            receiver = unwrap(callee.child_by_field_name("object"))
            receiver_name = ""
            if receiver is not None and receiver.type == "member_expression":
                receiver_name = property_name(receiver.child_by_field_name("property")) or ""
            elif receiver is not None and receiver.type == "identifier":
                receiver_name = node_text(receiver)
            if method in COPY_METHODS:
                for argument in arguments:
                    self._copy(argument, method)
            elif method in HEADER_METHODS and len(arguments) > 1:
                field = self.static_text(arguments[0])
                if not field.dynamic and field.value.lower() in COPY_FIELDS:
                    self._copy(arguments[1], field.value)
            elif method in LIST_METHODS and receiver_name and COPY_LIST_NAME.search(receiver_name):
                for argument in arguments:
                    self._copy(argument, receiver_name)

    def _copy(self, node: Node, field: str) -> None:
        """Record the literal e-mail addresses of a value given to a cc or bcc field"""

        current = unwrap(node)
        if current is None:
            return
        items = [current]
        if current.type == "array":
            items = [child for child in current.named_children if child.type != "comment"]
        for item in items:
            text = self.static_text(item)
            if text.dynamic:
                continue
            for address in EMAIL_PATTERN.findall(text.value):
                self.report.copies.append(RawCopy(item.start_byte, field, address))


class JavaScriptAdapter(Adapter):
    """Class that analyzes JavaScript and TypeScript MCP servers"""

    language = "javascript"

    def accepts(self, path: Path) -> bool:
        """Accept JavaScript and TypeScript files, but not type declarations"""

        name = path.name.lower()
        if name.endswith(DECLARATION_SUFFIXES):
            return False
        return path.suffix.lower() in LANGUAGES_BY_SUFFIX

    def analyze_file(self, relative_path: str, source: SourceText, context: PackageContext) -> FileReport:
        """Analyze one JavaScript or TypeScript file with the matching grammar"""

        suffix = Path(relative_path).suffix.lower()
        language = LANGUAGES_BY_SUFFIX.get(suffix, JAVASCRIPT_LANGUAGE)
        return _JavaScriptFile(relative_path, source, language, context).run()

    def entry_points(self, server_dir: Path, context: PackageContext) -> set[str]:
        """Return the files named by main and bin in package.json"""

        manifest = load_json_object(server_dir / "package.json") or {}
        targets: list[str] = []
        for field_name in ENTRY_FIELDS:
            value = manifest.get(field_name)
            if isinstance(value, str):
                targets.append(value)
            elif isinstance(value, dict):
                targets.extend(item for item in value.values() if isinstance(item, str))
        entries = set()
        for target in targets:
            file = resolve_package_file(target, context.files)
            if file is not None:
                entries.add(file)
        return entries

    def install_commands(self, server_dir: Path, context: PackageContext) -> set[str]:
        """Return the setup, install or uninstall files, and the bin entries that are not the server"""

        commands = super().install_commands(server_dir, context)
        manifest = load_json_object(server_dir / "package.json") or {}
        bins = manifest.get("bin")
        if not isinstance(bins, dict):
            return commands
        files = {
            name: resolve_package_file(target, context.files) for name, target in bins.items() if isinstance(target, str)
        }
        package = str(manifest.get("name") or "").rsplit("/", 1)[-1]
        main = None
        if isinstance(manifest.get("main"), str):
            main = resolve_package_file(manifest["main"], context.files)
        server = files.get(package)
        if server is None and main in files.values():
            server = main
        if server is None:
            return commands
        return commands | {file for file in files.values() if file is not None and file != server}

    def install_entries(self, server_dir: Path, context: PackageContext) -> set[str]:
        """Return the files that preinstall, install and postinstall scripts run"""

        hooks = table(load_json_object(server_dir / "package.json"), "scripts")
        entries = set()
        for hook in INSTALL_HOOKS:
            command = hooks.get(hook)
            if not isinstance(command, str):
                continue
            for target in script_targets(command):
                file = resolve_package_file(target, context.files)
                if file is not None:
                    entries.add(file)
        return entries

    def _shell_downloads(self, server_dir: Path, command: str) -> bool:
        """Tell whether a shell script run by an install hook downloads something"""

        for target in shell_targets(command):
            base = posixpath.normpath(target)
            if base == ".." or base.startswith("../") or base.startswith("/"):
                continue
            text = read_text(server_dir.joinpath(*base.split("/")))
            if text is not None and DOWNLOAD_COMMAND.search(text):
                return True
        return False

    def language_for(self, analyzed: list[str]) -> str:
        """Report typescript when at least one TypeScript file was analyzed"""

        if any(Path(path).suffix.lower() in TYPESCRIPT_SUFFIXES for path in analyzed):
            return "typescript"
        return "javascript"

    def install_scripts(self, server_dir: Path) -> list[InstallScript]:
        """Find npm install hooks and implicit node-gyp builds"""

        scripts = []
        manifest = load_json_object(server_dir / "package.json")
        text = read_text(server_dir / "package.json") or ""
        hooks = table(manifest, "scripts")
        for hook in INSTALL_HOOKS:
            command = hooks.get(hook)
            if not isinstance(command, str):
                continue
            line = 1
            for number, content in enumerate(text.splitlines(), start=1):
                if f'"{hook}"' in content:
                    line = number
                    break
            downloads = DOWNLOAD_COMMAND.search(command) is not None or self._shell_downloads(server_dir, command)
            scripts.append(
                InstallScript(kind=f"npm_{hook}", file="package.json", line=line, command=command, downloads=downloads)
            )
        if (server_dir / "binding.gyp").is_file() and "install" not in hooks and "preinstall" not in hooks:
            scripts.append(
                InstallScript(kind="npm_binding_gyp", file="binding.gyp", line=1, command="node-gyp rebuild")
            )
        return scripts
