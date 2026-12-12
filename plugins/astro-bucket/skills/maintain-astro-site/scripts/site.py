"""Operate on Astro Bucket checkouts. Remote changes require --apply."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys


REPO = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.{1,2}$)[A-Za-z0-9_.-]{1,100}"
RELEASE = r"[a-zA-Z0-9_-]{1,100}"
PROJECT = r"[a-z][a-z0-9-]{4,28}[a-z0-9]"
WORKFLOW = ".github/workflows/refresh.yml"
# Copy only the starter contract. Do not inherit history, data exports or local settings.
STARTER = """
.gitattributes .gitignore .github/dependabot.yml .github/workflows/ci.yml
.github/workflows/refresh.yml README.md astro.config.mjs package.json package-lock.json
tsconfig.json docs/deployment.md docs/sources.md public/orbit.svg scripts/bootstrap.py
scripts/verify.mjs scripts/publish.mjs src/data/index.mjs src/data/demo.mjs
src/data/github.mjs src/data/bigquery.mjs src/data/http.mjs src/pages/index.astro
src/templates/Overview.astro src/templates/Directory.astro src/styles/site.css
tests/publish.test.mjs tests/sources.test.mjs tests/test_bootstrap.py
viewer/.dockerignore viewer/Dockerfile viewer/go.mod viewer/main.go viewer/storage.go
viewer/main_test.go viewer/build_test.go viewer/README.md
""".split()


def check(pattern, value, label):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid {label}")
    return value


def inspect(root):
    root = Path(root).resolve(strict=True)
    missing = []
    for name in STARTER:
        file = root / name
        if not file.is_file() or file.resolve() != file:
            missing.append(name)
    if missing:
        raise ValueError("Missing or linked starter paths: " + ", ".join(missing))
    package = json.loads((root / "package.json").read_text(encoding="utf8"))
    if not {"build", "validate", "verify"} <= package.get("scripts", {}).keys():
        raise ValueError("Missing required build scripts")
    workflow = (root / WORKFLOW).read_text(encoding="utf8")
    for marker in ("PUBLISH_ENABLED", "workflow_dispatch:", "id-token: write", "scripts/publish.mjs"):
        if marker not in workflow:
            raise ValueError("Unrecognized refresh workflow, missing " + marker)
    schedule = re.findall(r"(?m)^\s*- cron: ['\"]([^'\"]+)['\"]", workflow)
    return {"name": package["name"], "schedule": schedule, "files": len(STARTER)}


def initialize(source, destination):
    source = Path(source).resolve(strict=True)
    inspect(source)
    target = Path(destination).absolute()
    check(r"[a-z][a-z0-9-]{0,99}", target.name, "destination project name")
    if target.exists() or target.is_symlink() or target.resolve().is_relative_to(source):
        raise ValueError("Choose a new destination outside the starter")
    target.mkdir(parents=True, exist_ok=False)
    for name in STARTER:
        output = target / name
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, output)
    for name in ("package.json", "package-lock.json"):
        file = target / name
        package = json.loads(file.read_text(encoding="utf8"))
        package["name"] = target.name
        if name == "package-lock.json":
            package["packages"][""]["name"] = target.name
        file.write_text(json.dumps(package, indent=2, ensure_ascii=False) + "\n", encoding="utf8", newline="\n")
    subprocess.run(["git", "init", "-b", "main"], cwd=target, check=True)
    return inspect(target)


def settings(args):
    values = {}
    if args.title is not None:
        if not args.title.strip() or not args.title.isprintable() or len(args.title) > 110:
            raise ValueError("Use a short printable site title")
        values["SITE_TITLE"] = args.title.strip()
    if args.template:
        values["SITE_TEMPLATE"] = args.template
    if args.source == "github":
        names = [s.strip() for s in (args.repositories or "").split(",")]
        if len(names) > 20 or len(set(s.lower() for s in names)) != len(names):
            raise ValueError("Use 1-20 unique repositories")
        for name in names:
            check(REPO, name, "public repository")
        values["SITE_REPOSITORIES"] = ",".join(names)
    elif args.repositories is not None:
        raise ValueError("Set --source github with --repositories")
    if args.source == "bigquery":
        values.update(
            BIGQUERY_PROJECT=check(PROJECT, args.project, "query project"),
            BIGQUERY_TABLE=check(r"[A-Za-z_][A-Za-z0-9_]{0,1023}\.[A-Za-z_][A-Za-z0-9_]{0,1023}", args.table, "dataset.table"),
            BIGQUERY_LOCATION=check(r"[a-zA-Z][a-zA-Z0-9-]{0,62}", args.location or "US", "location"),
        )
    elif any(x is not None for x in (args.project, args.table, args.location)):
        raise ValueError("BigQuery flags require --source bigquery")
    if args.source:
        values["SITE_SOURCE"] = args.source
    if not values:
        raise ValueError("Provide a title, template or source")
    return values


def commands(args):
    repo = check(REPO, args.repo, "target OWNER/REPO")
    target = ["--repo", repo]
    if args.action == "configure":
        return [["gh", "variable", "set", key, *target, "--body", value] for key, value in settings(args).items()]
    if args.action in ("pause", "resume"):
        return [["gh", "variable", "set", "PUBLISH_ENABLED", *target, "--body",
                 "true" if args.action == "resume" else "false"]]
    if args.action == "status":
        return [
            ["gh", "variable", "list", *target, "--json", "name"],
            ["gh", "run", "list", *target, "--workflow", "refresh.yml", "--limit", "5",
             "--json", "databaseId,status,conclusion,event,headSha,url"],
        ]
    run = ["gh", "workflow", "run", "refresh.yml", *target, "--ref", "main"]
    if args.action == "rollback":
        run.extend(["-f", "rollback=" + check(RELEASE, args.release, "release ID")])
    return [run]


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    audit = actions.add_parser("inspect", help="Check compatibility without executing project code")
    audit.add_argument("root", type=Path)
    init = actions.add_parser("init", help="Create a fresh main branch from a trusted starter")
    init.add_argument("destination", type=Path)
    init.add_argument("--starter", required=True, type=Path)
    for name in ("status", "configure", "refresh", "rollback", "pause", "resume"):
        command = actions.add_parser(name)
        command.add_argument("--repo", required=True)
        if name != "status":
            command.add_argument("--apply", action="store_true", help="Execute instead of printing an offline plan")
        if name == "rollback":
            command.add_argument("--release", required=True)
        if name == "configure":
            command.add_argument("--title")
            command.add_argument("--template", choices=["overview", "directory"])
            command.add_argument("--source", choices=["demo", "github", "bigquery"])
            for flag in ("repositories", "project", "table", "location"):
                command.add_argument("--" + flag)
    return parser.parse_args(argv)


def main(argv):
    args = parse(argv)
    if args.action == "init":
        print(json.dumps(initialize(args.starter, args.destination)))
    elif args.action == "inspect":
        print(json.dumps(inspect(args.root)))
    else:
        for command in commands(args):
            print(shlex.join(command), flush=True)
            if args.action == "status" or args.apply:
                subprocess.run(command, check=True, env={**os.environ, "GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1"})


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Stopped: {exc}")
