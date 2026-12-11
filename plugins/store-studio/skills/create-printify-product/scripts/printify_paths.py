"""Prevent Printify outputs from replacing their inputs or sibling deliverables."""

from pathlib import Path


def check_output(output: Path | None, *protected: Path | None) -> None:
    if output is None:
        return
    target = output.resolve()
    for source in protected:
        if source is None:
            continue
        if target == source.resolve() or (target.exists() and source.exists() and target.samefile(source)):
            raise SystemExit(f"Choose a different output path to avoid overwriting {source}")
