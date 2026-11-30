"""Project defaults in ChatGPT's native plugin settings, scoped to the local OS profile."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3

from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, with_config
from typing_extensions import TypedDict

from reader import PROJECT, validate_catalog_scope


READ = "read_catalog_reader_settings"
UPDATE = "update_catalog_reader_settings"
SETTINGS_CAPABILITY = {"readTool": READ, "updateTool": UPDATE}
FIELDS = {
    "project": {"type": "string", "title": "Default Google Cloud project",
                "description": "Project ID or number for new Reader views. Clear to choose each time.",
                "maxLength": 30, "pattern": f"^(?:{PROJECT.pattern})?$"},
    "location": {"type": "string", "title": "Default Google Cloud location",
                 "description": "For example, us-central1. Clear to browse all configured locations.",
                 "maxLength": 63, "pattern": "^(?:[a-z][a-z0-9-]{0,62})?$"},
}


def preferences_path():
    workspace = os.environ.get("KC_HOME")
    directory = Path(workspace) / "reader" if workspace else Path.home() / ".knowledge-catalog-reader"
    return directory / "preferences.sqlite3"


def stored_scope():
    database = preferences_path()
    if not database.exists():
        return {}
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # Another desktop process may be opening the settings for the first time.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='defaults'").fetchone():
            return {}
        return dict(db.execute("SELECT name, value FROM defaults"))


@with_config(ConfigDict(extra="forbid"))
class ScopeUpdate(TypedDict, total=False):
    project: str
    location: str


class UpdatedSettings(BaseModel):
    values: dict[str, str]


class ReaderSettings(UpdatedSettings):
    form_schema: dict = Field(alias="schema")
    layout: list[dict]


def effective_values(scope):
    return {key: scope.get(key, "") for key in FIELDS}


def register_settings(server):
    visibility = {"ui": {"visibility": ["app"]}}

    @server.tool(name=READ, title="Read Reader settings", meta=visibility,
                 annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def read_settings() -> ReaderSettings:
        """Read the desktop profile's starting project and location."""
        return ReaderSettings(**{
            "schema": {"type": "object", "properties": FIELDS},
            "values": effective_values(stored_scope()),
            "layout": [{"kind": "group", "title": "Google Cloud",
                        "items": [{"kind": "property", "property": key} for key in FIELDS]
                                 + [{"kind": "tool", "tool": "open_catalog_reader"}]}],
        })

    @server.tool(name=UPDATE, title="Change Reader settings", meta=visibility,
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def update_settings(set: ScopeUpdate) -> UpdatedSettings:
        """Save the changed default fields in this desktop profile."""
        if not set:
            raise ValueError("Choose a project or location setting to update.")
        validate_catalog_scope(set.get("project") or None, set.get("location") or None)
        database = preferences_path()
        database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS defaults (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
            for key, value in set.items():
                if value:
                    db.execute("INSERT INTO defaults VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                               (key, value))
                else:
                    db.execute("DELETE FROM defaults WHERE name=?", (key,))
            return UpdatedSettings(values=effective_values(dict(db.execute("SELECT name, value FROM defaults"))))
