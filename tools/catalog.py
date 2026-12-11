#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML==6.0.3", "markdown-it-py==4.2.0"]
# ///
"""Build or check the client catalogs from each marketplace's plugin folders."""

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml
from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = ("codex", "claude", "copilot", "pi")
LOCATIONS = {
    "codex": ".agents/plugins/marketplace.json",
    "copilot": ".github/plugin/marketplace.json",
    "claude": ".claude-plugin/marketplace.json",
}
ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
MARKDOWN = MarkdownIt("commonmark").enable("table")


def json_text(value):
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def read_manifest(path):
    def unique_members(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate field {key!r} in {path.relative_to(ROOT)}")
            result[key] = value
        return result

    value = json.loads(path.read_bytes(), object_pairs_hook=unique_members)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a manifest object in {path.relative_to(ROOT)}")
    return value


def check_package(folder, version, clients, skill_paths):
    package_path = folder / "package.json"
    if not package_path.exists():
        return
    package = read_manifest(package_path)
    if "version" in package and package["version"] != version:
        raise ValueError(f"Version mismatch in {package_path.relative_to(ROOT)} (expected {version})")
    if "pi" in clients and "skills" in package.get("pi", {}):
        pi_paths = package["pi"]["skills"]
        if (not isinstance(pi_paths, list) or not all(isinstance(item, str) for item in pi_paths)
                or sorted(Path(item).as_posix() for item in pi_paths) != sorted(p.as_posix() for p in skill_paths)):
            raise ValueError(f"Pi skill directories differ from plugin.json in {folder.name}")


def check_skill_links(entry, body, plugin_root):
    unavailable = []
    for node in SyntaxTreeNode(MARKDOWN.parse(body)).walk():
        if node.type not in ("link", "image"):
            continue
        href = node.attrs["src" if node.type == "image" else "href"]
        url = urlsplit(href)
        if url.scheme or url.netloc or not url.path or url.path.startswith("/"):
            continue
        target = (entry.parent / unquote(url.path)).resolve()
        if not target.is_relative_to(plugin_root) or not target.exists():
            unavailable.append(href)
    if unavailable:
        links = ", ".join(dict.fromkeys(unavailable))
        raise ValueError(f"Relative link unavailable in installed plugin at {entry.relative_to(ROOT)}: {links}")


def skill_names(folder, directory="skills"):
    skills = folder / directory
    # Compare physical paths on both sides, including Windows short path aliases.
    plugin_root = folder.resolve()
    names = []
    for child in sorted(skills.iterdir()):
        if child.name.startswith(".") or child.is_file():
            continue
        entry = child / "SKILL.md"
        text = entry.read_text(encoding="utf-8-sig")
        match = re.match(r"\A---\n(.+?)\n---(?:\n|$)", text, re.S)
        if not match:
            raise ValueError(f"No YAML frontmatter in {entry.relative_to(ROOT)}")
        header = yaml.safe_load(match[1])
        if not isinstance(header, dict):
            raise ValueError(f"Invalid skill header in {entry.relative_to(ROOT)}")
        name, description = header.get("name"), header.get("description")
        if name != child.name or not ID.fullmatch(name) or len(name) > 64:
            raise ValueError(f"Invalid skill name in {entry.relative_to(ROOT)}")
        if not isinstance(description, str) or not 1 <= len(description.strip()) <= 1024:
            raise ValueError(f"Invalid skill description in {entry.relative_to(ROOT)}")
        if child.is_symlink() or not entry.resolve().is_relative_to(plugin_root):
            raise ValueError(f"Expected an independent skill copy at {entry.relative_to(ROOT)}")
        check_skill_links(entry, text[match.end():], plugin_root)
        names.append(name)
    if not names:
        raise ValueError(f"No skills in {folder.relative_to(ROOT)}")
    return names


def build(root=ROOT):
    config = tomllib.loads((root / "marketplace.toml").read_text(encoding="utf-8"))
    name = config["name"]
    common = {"name": name, "owner": {"name": config["owner"]}}
    catalogs = {
        "codex": {"name": name, "interface": {"displayName": config["display_name"]}, "plugins": []},
        "copilot": {**common, "metadata": {"description": config["description"]}, "plugins": []},
        "claude": {**common, "description": config["description"], "plugins": []},
    }
    outputs = {}
    if root == ROOT:
        install_guide = (
            "Register the marketplace once in your client using the [installation guide](../README.md#install-from-github). "
            "Run Pi commands from the root of a local clone. Each skill link opens the version shipped by that plugin."
        )
    else:
        install_guide = (
            "Register this marketplace with the absolute path to its directory. See the "
            "[local installation guide](../../../README.md#use-a-local-checkout-with-codex-claude-code-or-copilot). "
            "Run Pi commands from this marketplace's directory."
        )
    title = f"# {name} plugin catalog" if root == ROOT else "# Plugin catalog"
    docs = [title, "", install_guide, ""]
    folders = sorted(p for p in (root / "plugins").iterdir() if p.is_dir())
    overrides = config.get("clients", {})
    if unknown := set(overrides) - {p.name for p in folders}:
        raise ValueError(f"Unknown plugin in marketplace.toml: {sorted(unknown)}")
    for folder in folders:
        if folder.is_symlink() or not folder.resolve().is_relative_to((root / "plugins").resolve()):
            raise ValueError(f"Expected an independent plugin directory at {folder.relative_to(ROOT)}")
        plugin = read_manifest(folder / "plugin.json")
        key, version, desc = plugin["name"], plugin["version"], plugin["description"]
        if (key != folder.name or not ID.fullmatch(key) or not isinstance(desc, str) or not desc.strip()
                or not isinstance(version, str) or not version.strip()):
            raise ValueError(f"Invalid manifest in {folder.relative_to(ROOT)}")
        clients = overrides.get(key, CLIENTS)
        if not clients or set(clients) - set(CLIENTS) or len(set(clients)) != len(clients):
            raise ValueError(f"Invalid client list for {key}: {clients}")
        if "codex" in clients and plugin.get("$schema") != SCHEMA:
            raise ValueError(f"Unsupported plugin schema in {key}")
        names = skill_names(folder)
        skill_paths = plugin.get("skills", ["./skills/"])
        if isinstance(skill_paths, str):
            skill_paths = [skill_paths]
        if not isinstance(skill_paths, list) or not all(isinstance(p, str) and p.strip() for p in skill_paths):
            raise ValueError(f"Invalid skill directories in {key}")
        skill_paths = [Path(path) for path in skill_paths]
        if (len(set(skill_paths)) != len(skill_paths)
                or any(path.is_absolute() or path.anchor or ".." in path.parts for path in skill_paths)):
            raise ValueError(f"Expected unique relative skill directories in {key}")
        extra_roots = [path for path in skill_paths if path != Path("skills")]
        check_package(folder, version, clients, [Path("skills"), *extra_roots])
        if extra_roots and "copilot" in clients and plugin.get("$schema") == SCHEMA:
            raise ValueError(f"Copilot discovers only skills/ in portable packages: {key}")
        extra_skills = {}
        for directory in extra_roots:
            if not (folder / directory).resolve().is_relative_to(folder.resolve()):
                raise ValueError(f"Skill directory is outside {key}: {directory}")
            for skill in skill_names(folder, directory):
                if skill in names or skill in extra_skills:
                    raise ValueError(f"Duplicate skill in {key}: {skill}")
                extra_skills[skill] = directory.as_posix()
        source = "./plugins/" + key
        openai = plugin.get("extensions", {}).get("com.openai", {})
        interface = openai.get("interface", {})
        entry = {"name": key, "source": source, "description": desc, "version": version}
        # Claude and the Codex compatibility manifest use common metadata at the top level.
        metadata = {k: plugin[k] for k in ("name", "version", "description", "author", "homepage",
                                            "repository", "license", "keywords") if k in plugin}
        if "codex" in clients:
            catalog_entry = {
                "name": key, "source": {"source": "local", "path": source},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": interface.get("category", "Productivity"),
            }
            catalogs["codex"]["plugins"].append(catalog_entry)
            adapter = {**metadata, **openai, "skills": "./skills/"}
            if (folder / "mcp.json").is_file():
                adapter["mcpServers"] = "./mcp.json"
            outputs[folder / ".codex-plugin/plugin.json"] = json_text(adapter)
        if "claude" in clients:
            catalogs["claude"]["plugins"].append(entry)
            claude_manifest = dict(metadata)
            if extra_roots:
                claude_manifest["skills"] = [f"./{path.as_posix()}/" for path in extra_roots]
            outputs[folder / ".claude-plugin/plugin.json"] = json_text(claude_manifest)
        if "copilot" in clients:
            catalogs["copilot"]["plugins"].append(entry)

        selector = f"{key}@{name}"
        commands = {
            "codex": ("Codex", f"codex plugin add {selector}"),
            "claude": ("Claude Code", f"claude plugin install {selector}"),
            "copilot": ("GitHub Copilot CLI", f"copilot plugin install {selector}"),
            "pi": ("Pi (skills)", f"pi install {source}"),
        }
        docs += [f"## {key}", "", desc, "", "| Client | Install command |", "| --- | --- |"]
        for client in clients:
            label, command = commands[client]
            docs.append(f"| {label} | `{command}` |")
        docs += ["", "**Skills**", ""]
        docs += [f"- [{s}](../plugins/{key}/skills/{s}/SKILL.md)" for s in names]
        for skill, directory in extra_skills.items():
            hosts = ", ".join(commands[c][0] for c in clients if c != "codex")
            docs.append(f"- [{skill}](../plugins/{key}/{directory}/{skill}/SKILL.md) ({hosts})")
        docs.append("")

    for client, catalog in catalogs.items():
        outputs[root / LOCATIONS[client]] = json_text(catalog)
    outputs[root / "docs/catalog.md"] = "\n".join(docs)
    return outputs, {client: len(catalog["plugins"]) for client, catalog in catalogs.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Regenerate manifests, catalogs and the index.")
    args = parser.parse_args()
    stale = []
    totals = []
    roots = [ROOT, *(p.parent for p in sorted((ROOT / "marketplaces").glob("*/marketplace.toml")))]
    for root in roots:
        outputs, counts = build(root)
        summary = ", ".join(f"{client}: {count}" for client, count in counts.items())
        totals.append(f"{root.relative_to(ROOT).as_posix()}: {summary}")
        for path, data in outputs.items():
            content = data.encode("utf-8")
            if path.is_file() and path.read_bytes() == content:
                continue
            if args.write:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            else:
                stale.append(path.relative_to(ROOT).as_posix())
    if stale:
        sys.exit("Regenerate with --write:\n" + "\n".join(stale))
    print("\n".join(totals))


if __name__ == "__main__":
    main()
