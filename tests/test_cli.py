"""The CLI remains usable without initializing retrieval dependencies."""

from pathlib import Path

import pytest

from contextprune.cli import main
from contextprune.embeddings import HashingEmbedder


@pytest.mark.parametrize(
    "args", [["--help"], ["index", "--help"], ["serve", "--help"], ["bench", "--help"]]
)
def test_help(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 0
    assert "usage:" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["index", "serve", "bench"])
def test_unknown_embedder_rejected(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    args = [command, "."]
    if command == "bench":
        args.append("queries.jsonl")
    with pytest.raises(SystemExit) as exc:
        main([*args, "--embedder", "unknown"])
    assert exc.value.code != 0
    assert "invalid choice" in capsys.readouterr().err


def test_serve_missing_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["serve", str(tmp_path)]) != 0
    message = capsys.readouterr().err
    assert "Index not found" in message
    assert "contextprune index" in message
    assert not (tmp_path / ".contextprune").exists()


@pytest.mark.parametrize("command", ["index", "serve", "bench"])
@pytest.mark.parametrize("threads", ["0", "-1"])
def test_nonpositive_threads_rejected(
    command: str, threads: str, capsys: pytest.CaptureFixture[str]
) -> None:
    args = [command, "."] + (["queries.jsonl"] if command == "bench" else [])
    with pytest.raises(SystemExit) as error:
        main([*args, "--threads", threads])
    assert error.value.code == 2
    assert "must be positive" in capsys.readouterr().err


def test_index_passes_threads_to_embedder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = []

    def fake_get_embedder(name: str, threads: int | None = None) -> HashingEmbedder:
        seen.append((name, threads))
        return HashingEmbedder()

    monkeypatch.setattr("contextprune.embeddings.get_embedder", fake_get_embedder)
    args = ["index", str(tmp_path), "--embedder", "fastembed", "--threads", "4"]
    assert main(args) == 0
    assert seen == [("fastembed", 4)]
