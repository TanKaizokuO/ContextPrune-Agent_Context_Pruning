"""Syntax-aware chunks with a line-window fallback for unparseable files."""

from collections.abc import Sequence
from pathlib import PurePosixPath

import tree_sitter_go
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from contextprune.types import Chunk

_EXTENSIONS = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".go": "go",
}
# Longer definitions are split, and longer classes leave their methods to the method chunks.
_MAX_LINES = 120
_FUNCTION_VALUES = {"arrow_function", "function_expression", "generator_function"}


def detect_language(path: str) -> str | None:
    return _EXTENSIONS.get(PurePosixPath(path).suffix.lower())


def _parse(path: str, text: str) -> Node | None:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".py":
        grammar = tree_sitter_python.language()
    elif suffix in {".js", ".jsx", ".mjs"}:
        grammar = tree_sitter_javascript.language()
    elif suffix == ".ts":
        grammar = tree_sitter_typescript.language_typescript()
    elif suffix == ".tsx":
        grammar = tree_sitter_typescript.language_tsx()
    elif suffix == ".go":
        grammar = tree_sitter_go.language()
    else:
        return None
    root = Parser(Language(grammar)).parse(text.encode("utf-8")).root_node
    return None if root.has_error else root


def _end_line(node: Node) -> int:
    return node.end_point.row + (1 if node.end_point.column else 0)


def _definition(node: Node) -> Node:
    if node.type in {"decorated_definition", "export_statement"}:
        node = (
            node.child_by_field_name("definition")
            or node.child_by_field_name("declaration")
            or node
        )
    if node.type == "lexical_declaration":
        # `const name = () => ...` defines a function; its declarator holds the name.
        declarators = [c for c in node.named_children if c.type == "variable_declarator"]
        if len(declarators) == 1:
            value = declarators[0].child_by_field_name("value")
            if value is not None and value.type in _FUNCTION_VALUES:
                return declarators[0]
    return node


def _kind(node: Node) -> str | None:
    if node.type in {
        "function_definition",
        "function_declaration",
        "generator_function_declaration",
        "variable_declarator",
    }:
        return "function"
    if node.type in {"class_definition", "class_declaration", "abstract_class_declaration"}:
        return "class"
    if node.type == "method_declaration" or node.type == "method_definition":
        return "method"
    if node.type in {"interface_declaration", "type_alias_declaration", "enum_declaration"}:
        return "type"
    if node.type == "type_declaration":
        return "type"
    return None


def _name(node: Node, data: bytes) -> str:
    name = node.child_by_field_name("name")
    if name is None and node.type == "type_declaration":
        name = next(
            (
                c.child_by_field_name("name")
                for c in node.named_children
                if c.child_by_field_name("name") is not None
            ),
            None,
        )
    return data[name.start_byte : name.end_byte].decode("utf-8") if name else ""


def chunk_file(path: str, text: str) -> list[Chunk]:
    lines = text.splitlines(keepends=True)
    if not lines:
        return []
    language = detect_language(path)
    root = _parse(path, text) if language else None
    if root is None:
        return [
            Chunk(
                path,
                "text",
                "lines",
                "",
                i + 1,
                min(i + 80, len(lines)),
                "".join(lines[i : i + 80]),
            )
            for i in range(0, max(1, len(lines) - 10), 70)
        ]

    assert language is not None
    data = text.encode("utf-8")
    chunks: list[Chunk] = []

    def emit(kind: str, symbol: str, start: int, end: int, nodes: Sequence[Node] = ()) -> None:
        if start > end or not "".join(lines[start - 1 : end]).strip():
            return
        # Prefer syntax boundaries, descending through wrappers and bodies where necessary.
        boundaries: set[int] = set()

        def collect(node: Node) -> None:
            row = node.start_point.row + 1
            if start < row <= end:
                boundaries.add(row)
            for child in node.named_children:
                collect(child)

        if end - start + 1 > _MAX_LINES:
            for node in nodes:
                collect(node)
        current = start
        while current <= end:
            if end - current + 1 <= _MAX_LINES:
                last = end
            else:
                choices = [b - 1 for b in boundaries if current < b <= current + _MAX_LINES]
                last = max(choices, default=current + _MAX_LINES - 1)
            chunks.append(
                Chunk(
                    path, language, kind, symbol, current, last, "".join(lines[current - 1 : last])
                )
            )
            current = last + 1

    def first_line(siblings: Sequence[Node], index: int, floor: int) -> int:
        """Return the declaration's first line, including the comments directly above it."""
        start = siblings[index].start_point.row + 1
        for comment in reversed(siblings[:index]):
            row = comment.start_point.row + 1
            if comment.type != "comment" or row < floor or _end_line(comment) != start - 1:
                break
            # A comment after code on the same line belongs to that code.
            if not lines[row - 1].lstrip().startswith(("//", "/*", "#")):
                break
            start = row
        return start

    def emit_class(node: Node, wrapper: Node, symbol: str, start: int, end: int) -> None:
        """Emit a class and its members; a long class chunk holds only what is between them."""
        whole = end - start + 1 <= _MAX_LINES
        if whole:
            emit("class", symbol, start, end, [wrapper])
        body = node.child_by_field_name("body")
        members = body.named_children if body is not None else []

        def emit_rest(first: int, last: int) -> None:
            # Closing brackets and blank lines alone are not worth a chunk.
            if not whole and any(c.isalnum() for line in lines[first - 1 : last] for c in line):
                emit("class", symbol, first, last, members)

        pending = start
        for index, member in enumerate(members):
            definition = _definition(member)
            kind = _kind(definition)
            name = _name(definition, data)
            if not name or kind not in {"function", "method", "class"}:
                continue
            member_start = first_line(members, index, pending)
            member_end = _end_line(member)
            emit_rest(pending, member_start - 1)
            if kind == "class":
                emit_class(definition, member, f"{symbol}.{name}", member_start, member_end)
            else:
                emit("method", f"{symbol}.{name}", member_start, member_end, [member])
            pending = member_end + 1
        emit_rest(pending, end)

    pending = 1
    declarations = root.named_children
    for index, wrapper in enumerate(declarations):
        node = _definition(wrapper)
        kind = _kind(node)
        name = _name(node, data)
        if kind is None or not name:
            continue
        start = first_line(declarations, index, pending)
        emit("block", "", pending, start - 1)
        if kind == "method" and language == "go":
            receiver = node.child_by_field_name("receiver")
            if receiver is not None:
                type_node = next(
                    (
                        c.child_by_field_name("type")
                        for c in receiver.named_children
                        if c.child_by_field_name("type") is not None
                    ),
                    None,
                )
                if type_node is not None:
                    receiver_type = (
                        data[type_node.start_byte : type_node.end_byte].decode().lstrip("*")
                    )
                    name = f"{receiver_type}.{name}"
        end = _end_line(wrapper)
        if kind == "class":
            emit_class(node, wrapper, name, start, end)
        else:
            emit(kind, name, start, end, [wrapper])
        pending = end + 1
    emit("block", "", pending, len(lines))
    return chunks
