"""Protect source documents and distinct destinations before a tour writes any files."""
from pathlib import Path


class OutputConflict(ValueError):
    """A diagnostic would itself be destructive. Report this through the caller."""


def _identities(path):
    yield path.resolve()
    try:
        info = path.stat()
    except FileNotFoundError:
        return
    # Existing hard links can have different resolved paths but the same file ID.
    if info.st_ino:
        yield info.st_dev, info.st_ino


def check_outputs(sources, destinations):
    """Allow repeated source references, but no output aliases or file/directory overlap."""
    used = {identity: path for path in sources for identity in _identities(Path(path))}
    files = set()
    for destination in destinations:
        if destination is None:
            continue
        path = Path(destination)
        resolved = path.resolve()
        if resolved.is_dir():
            raise OutputConflict(f"Expected an output file, found a directory: {path}")
        for identity in _identities(path):
            if identity in used:
                raise OutputConflict(f"Choose distinct source and output paths: {path} conflicts with {used[identity]}")
            used[identity] = path
        files.add(resolved)
    for path in files:
        if any(parent in used for parent in path.parents):
            raise OutputConflict(f"An input or output file would be used as a directory: {path}")
