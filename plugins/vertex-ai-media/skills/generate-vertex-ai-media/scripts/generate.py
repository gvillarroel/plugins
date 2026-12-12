#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["google-auth[requests]>=2.30,<3"]
# ///
"""Generate one image or voiceover with Vertex AI and save it locally."""

import argparse
import json
import sys
from pathlib import Path

import vertex_media as provider


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="kind", required=True)
    image = commands.add_parser("image", help="Generate a still image", allow_abbrev=False)
    speech = commands.add_parser("speech", help="Narrate a script", allow_abbrev=False)
    for command, flag in ((image, "--prompt"), (speech, "--text")):
        source = command.add_mutually_exclusive_group(required=True)
        source.add_argument(flag, dest="prompt", help="Text to send to the provider")
        source.add_argument("--input", type=Path, help="Read a UTF-8 text file, or use - for stdin")
        command.add_argument("--output", type=Path, required=True, help="New file, extension sets the format")
        command.add_argument("--dry-run", action="store_true", help="Check settings offline without writing media")
    provider.add_arguments(image, speech)
    return parser.parse_args(argv)


def run(args):
    if args.input is not None:
        if args.input == Path("-"):
            args.prompt = sys.stdin.buffer.read().decode("utf-8-sig")
        else:
            args.prompt = args.input.read_text(encoding="utf-8-sig")
    if not args.prompt.strip():
        raise ValueError("Provide non-empty text.")

    path = args.output
    if path.exists() or path.is_symlink():
        raise ValueError("Output already exists. Choose a new file name.")
    if not path.parent.is_dir():
        raise ValueError("Choose an existing output directory.")

    data, settings = provider.generate(args)
    result = {**settings, "provider": "vertex-ai", "kind": args.kind,
              "output": str(path), "dry_run": args.dry_run}
    if args.dry_run:
        return result
    if not data:
        raise RuntimeError("The provider returned no media.")

    # A file created while the request was in flight must also be preserved.
    with path.open("xb") as target:
        try:
            target.write(data)
            target.flush()
        except OSError:
            target.close()
            path.unlink(missing_ok=True)
            raise
    result["bytes"] = len(data)
    return result


def main(argv=None):
    args = parse_args(argv)
    try:
        print(json.dumps(run(args)))
    except UnicodeError:
        sys.exit("Error: use UTF-8 text.")
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(f"Error: {error}")


if __name__ == "__main__":
    main()
