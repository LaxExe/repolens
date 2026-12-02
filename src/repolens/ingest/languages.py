"""Which language each file is, and which tree-sitter node types are "definitions" per language.

The AST chunker uses these node types to decide where to cut: one chunk per function,
class or method. Languages missing from AST_LANGUAGES fall back to fixed-size windows.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath

EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".java": "java",
    ".rs": "rust",
    ".rb": "ruby",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".php": "php",
    ".kt": "kotlin",
    ".swift": "swift",
    ".scala": "scala",
    ".md": "markdown",
    ".mdx": "markdown",
    ".rst": "text",
    ".txt": "text",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "css",
    ".sh": "bash",
    ".bash": "bash",
    ".sql": "sql",
    ".cfg": "text",
    ".ini": "text",
}

SPECIAL_FILENAMES: dict[str, str] = {
    "Dockerfile": "dockerfile",
    "Makefile": "make",
    "README": "text",
    "LICENSE": "text",
}


def detect_language(path: str) -> str | None:
    p = PurePosixPath(path)
    if p.name in SPECIAL_FILENAMES:
        return SPECIAL_FILENAMES[p.name]
    return EXTENSION_TO_LANGUAGE.get(p.suffix.lower())


@dataclass(frozen=True)
class AstSpec:
    """Tree-sitter node types that count as definitions in one language."""

    functions: frozenset[str]
    classes: frozenset[str]
    methods: frozenset[str] = field(default_factory=frozenset)
    # Wrapper nodes whose inner definition should be chunked *with* the wrapper text
    # (decorators in Python, `export` in JS/TS).
    wrappers: frozenset[str] = field(default_factory=frozenset)
    # Variable declarations that are really functions: `const f = () => {}`.
    function_variables: frozenset[str] = field(default_factory=frozenset)
    function_values: frozenset[str] = field(default_factory=frozenset)
    # Statements that assign a function to a name: `app.handle = function handle() {}`
    # (classic CommonJS style, common in older JavaScript such as Express).
    function_assignments: frozenset[str] = field(default_factory=frozenset)


_JS = AstSpec(
    functions=frozenset({"function_declaration", "generator_function_declaration"}),
    classes=frozenset({"class_declaration"}),
    methods=frozenset({"method_definition"}),
    wrappers=frozenset({"export_statement"}),
    function_variables=frozenset({"lexical_declaration", "variable_declaration"}),
    function_values=frozenset({"arrow_function", "function_expression", "function"}),
    function_assignments=frozenset({"expression_statement"}),
)
_TS = AstSpec(
    functions=_JS.functions
    | frozenset({"interface_declaration", "type_alias_declaration", "enum_declaration"}),
    classes=frozenset({"class_declaration", "abstract_class_declaration"}),
    methods=frozenset({"method_definition"}),
    wrappers=_JS.wrappers,
    function_variables=_JS.function_variables,
    function_values=_JS.function_values,
    function_assignments=_JS.function_assignments,
)

AST_LANGUAGES: dict[str, AstSpec] = {
    "python": AstSpec(
        functions=frozenset({"function_definition"}),
        classes=frozenset({"class_definition"}),
        methods=frozenset({"function_definition"}),
        wrappers=frozenset({"decorated_definition"}),
    ),
    "javascript": _JS,
    "typescript": _TS,
    "tsx": _TS,
    "go": AstSpec(
        functions=frozenset({"function_declaration", "method_declaration", "type_declaration"}),
        classes=frozenset(),
    ),
    "java": AstSpec(
        functions=frozenset(),
        classes=frozenset(
            {
                "class_declaration",
                "interface_declaration",
                "enum_declaration",
                "record_declaration",
            }
        ),
        methods=frozenset({"method_declaration", "constructor_declaration"}),
    ),
    "rust": AstSpec(
        functions=frozenset({"function_item", "struct_item", "enum_item", "mod_item"}),
        classes=frozenset({"impl_item", "trait_item"}),
        methods=frozenset({"function_item", "function_signature_item"}),
    ),
}
