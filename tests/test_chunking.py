from collections import Counter

import pytest

from contextprune.chunking import chunk_file, detect_language


@pytest.mark.parametrize(
    ("path", "source", "class_name", "method"),
    [
        (
            "a.py",
            "import os\n@decorator\nclass A:\n    def run(self):\n        pass\n",
            "A",
            "A.run",
        ),
        ("a.ts", "import x from 'x';\nexport class A {\n  run() { return 1; }\n}\n", "A", "A.run"),
        ("a.tsx", "export class A {\n  run() { return <div/>; }\n}\n", "A", "A.run"),
        ("a.jsx", "export class A {\n  run() { return <div/>; }\n}\n", "A", "A.run"),
        ("a.mjs", "export class A {\n  run() { return 1; }\n}\n", "A", "A.run"),
    ],
)
def test_class_and_method_chunks(path, source, class_name, method):
    chunks = chunk_file(path, source)
    assert any(c.kind == "class" and c.symbol == class_name for c in chunks)
    assert any(c.kind == "method" and c.symbol == method for c in chunks)
    for chunk in chunks:
        assert chunk.text == "".join(
            source.splitlines(keepends=True)[chunk.start_line - 1 : chunk.end_line]
        )


def test_nested_classes_and_decorator():
    source = (
        "@decorate\nclass Outer:\n    class Inner:\n        def work(self):\n            pass\n"
    )
    chunks = chunk_file("nested.py", source)
    assert any(c.symbol == "Outer.Inner.work" and c.kind == "method" for c in chunks)
    assert next(c for c in chunks if c.symbol == "Outer").text.startswith("@decorate")


def test_go_method_and_type():
    source = "package p\ntype Server struct{}\nfunc (s *Server) Run() {}\n"
    chunks = chunk_file("a.go", source)
    assert any(c.kind == "type" and c.symbol == "Server" for c in chunks)
    assert any(c.kind == "method" and c.symbol == "Server.Run" for c in chunks)


@pytest.mark.parametrize(
    ("path", "source", "symbol", "expected"),
    [
        (
            "a.go",
            "package p\n\n// Run starts.\n// It blocks.\nfunc Run() {}\n",
            "Run",
            "// Run starts.\n// It blocks.\nfunc Run() {}\n",
        ),
        (
            "a.ts",
            "import x from 'x';\n/**\n * Loads.\n */\nexport function load() {}\n",
            "load",
            "/**\n * Loads.\n */\nexport function load() {}\n",
        ),
        (
            "a.js",
            "class A {\n  x = 1;\n  // Runs.\n  run() {}\n}\n",
            "A.run",
            "  // Runs.\n  run() {}\n",
        ),
        ("a.ts", "// License.\n\nfunction f() {}\n", "f", "function f() {}\n"),
        ("a.ts", "const a = 1; // unit\nfunction f() {}\n", "f", "function f() {}\n"),
    ],
)
def test_only_comments_directly_above_join_a_declaration(path, source, symbol, expected):
    chunks = chunk_file(path, source)
    assert [c.text for c in chunks if c.symbol == symbol] == [expected]
    if "." not in symbol:
        assert "".join(c.text for c in chunks) == source


def test_functions_assigned_to_constants_are_named():
    source = (
        "// Loads.\n"
        "export const load = async () => {\n  return 1;\n};\n"
        "const run = function () {};\n"
        "const limit = 3;\n"
    )
    for path in ("a.ts", "a.js"):
        chunks = chunk_file(path, source)
        assert [(c.kind, c.symbol, c.start_line, c.end_line) for c in chunks] == [
            ("function", "load", 1, 4),
            ("function", "run", 5, 5),
            ("block", "", 6, 6),
        ]


def test_long_class_leaves_methods_to_their_own_chunks():
    header = '@decorate\nclass Big:\n    """Holds things."""\n\n    first = 1\n\n'
    methods = "".join(
        f"    # Note {i}.\n    def m{i}(self):\n        return {i}\n\n" for i in range(40)
    )
    source = header + methods + "    last = 2\n"
    chunks = chunk_file("a.py", source)
    class_text = "".join(c.text for c in chunks if c.symbol == "Big")
    assert '"""Holds things."""' in class_text and "last = 2" in class_text
    assert "def " not in class_text
    assert [c.symbol for c in chunks if c.kind == "method"] == [f"Big.m{i}" for i in range(40)]
    emitted = Counter(line for c in chunks for line in c.text.splitlines() if line.strip())
    assert emitted == Counter(line for line in source.splitlines() if line.strip())


def test_short_class_chunk_keeps_its_methods():
    source = "class Small:\n    def run(self):\n        return 1\n"
    assert next(c for c in chunk_file("a.py", source) if c.kind == "class").text == source


def test_split_long_function_and_preserve_lines():
    source = "def long():\n" + "".join(f"    x{i} = {i}\n" for i in range(250))
    chunks = chunk_file("a.py", source)
    assert len(chunks) > 1
    assert all(c.symbol == "long" and c.end_line - c.start_line < 120 for c in chunks)
    assert "".join(c.text for c in chunks) == source


def test_windows_and_parse_error():
    source = "".join(f"line {i}\n" for i in range(150))
    chunks = chunk_file("a.txt", source)
    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 80), (71, 150)]
    assert all(c.kind == "lines" and c.language == "text" for c in chunks)
    assert chunk_file("broken.py", "def broken(:\n    pass\n")[0].kind == "lines"
    assert chunk_file("empty.py", "") == []
    assert detect_language("a.mjs") == "javascript"
    assert detect_language("a.md") is None


def test_blocks_and_line_numbers():
    source = "import os\n\ndef f():\n    pass\n\nvalue = 3\n"
    chunks = chunk_file("a.py", source)
    assert [(c.kind, c.start_line, c.end_line) for c in chunks] == [
        ("block", 1, 2),
        ("function", 3, 4),
        ("block", 5, 6),
    ]
