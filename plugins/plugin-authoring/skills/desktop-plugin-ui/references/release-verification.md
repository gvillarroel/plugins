# From a published package to a working conversation

Use the checks that apply to the plugin's advertised entry points. A skill-only
package can finish at skill discovery. A chat-controlled workspace needs one
round trip between the conversation, the visible selection and its data source.

## Choose the public skills

List the jobs a user actually performs and match each job to a public entry.
Keep a specialist's build, research and maintenance procedures as references
loaded by that entry or in a separately installable plugin. Keep an existing
chat command when it is a supported route into the same operation. Record the
expected public names in the release test so a new helper cannot silently
become another menu item.

Run the [skill inventory checker](../scripts/check_skill_surface.py) on the
installed package. For example, a shipment viewer might have two public skills.

```sh
python check_skill_surface.py ./shipment-viewer --compare ./shipment-maintenance --expect shipments-open shipments-review
```

The inventory covers the conventional immediate `skills/<name>/SKILL.md`
layout. Compare the names with discovery in each target client, including
custom roots if that client's manifest uses them. When names collide, inspect
the entire bundles. A locally adapted parser, template or reference can
justify a separate version. Before consolidating a copy, account for its
callers, executable modes in the distribution, and whether each skill is
distributed independently. An exact file match is evidence for review.

## Test what a second user installs

1. Start with the actual installable artifact or marketplace revision. Record
   its version and source, and the checksum for a downloadable archive.
   Install into an empty profile from a directory outside the checkout.
   Check which version and marketplace the host enabled. Two marketplaces
   can both offer the same plugin name.
2. Launch its declared runtime using the installed path and the host's
   environment. If discovery returns zero tools, capture the first startup
   error and test the required executable on that process's PATH. When a
   package downloads dependencies on first use, check a cold cache. After
   fixing the dependency, repeat discovery in a fresh conversation.
3. Open the advertised home. When it can render without provider credentials,
   verify its empty or disconnected state and the next available action.
   Then test discovery of accessible projects, accounts or workspaces with
   a configured identity. Read back the project selected for the operation.
4. For a local MCP App, run the [stdio view checker](../scripts/check_mcp_view.py)
   against the installed entry point. Choose a read-only view tool and supply
   its real inputs. The checker executes that tool. By default it offers
   MCP 2025-11-25 via `initialize` and accepts specific earlier revisions.
   For MCP 2026-07-28, add `--protocol 2026-07-28` before `--`. This checks
   `server/discover`, [per-request capabilities](providers.md#standards),
   the tool result and resource read. It stops on `input_required` without
   answering or replaying the action. Exercise forms in a matching client.

```sh
python check_mcp_view.py --tool open_shipments --arguments '{}' -- node ./shipment-viewer/dist/server.js
```

The result identifies the tool, its linked resource URI and MIME type, the
HTML byte count and digest. Use the same launch arguments, working directory
and required environment as the installed manifest. A remote HTTPS connector
needs a check through its own endpoint and identity. A Claude Code Mod needs
its native command and render tree exercised in the corresponding host.

## Test the command in the actual conversation

Use two scopes containing a same-named item with different stable IDs and
counts. For example, give North two open shipments and South five. Use the
host's normal conversation input for the following acceptance check.

| Action | Observable result |
| --- | --- |
| Open North in one view and South in another. | Each shows its own name, two or five open shipments, and the correct item IDs. |
| Focus South and ask “Show closed shipments here.” | South shows its closed items. Returning to North still shows two open shipments. |
| Change selection while the previous read is pending. | The new selection and its count survive the late response. |
| Ask “Which shipment am I viewing?” after selecting a row. | The answer identifies the visible item and scope using the host-supported view context. |
| Close or reopen the view and repeat the command. | A closed view receives no update. The host either addresses the reopened view or returns a scoped text result. |

Pass the active view identity, scope and selected record through the adapter.
Bind view-local handlers to that document's lifetime and discard stale
responses. If the host cannot address a mounted view, return the scoped result
in chat or open a clearly identified replacement, according to its contract.
Only report an in-place update when the existing view actually changes.

Adapt the [scoped-view example](../assets/examples/scoped-views/README.md)
for a mounted MCP App. Its test uses two views with overlapping record IDs
and completes their navigation requests out of order.

## Verify writes and exports at their source

For plugins that edit records, enforce scope and revision in the service that
performs the write, for calls from chat as well as from the UI. A lifecycle
hook can guide the client when it supports the event. The service must still
validate a direct tool call. When the workflow distinguishes pending changes
from approved content, test a preview, the approved-only view and a read back
after commit on the selected scope. Include an unrelated scope in the check.

When a plugin advertises cloud persistence, record the provider's resource
identifier and saved revision. Retrieve it using a fresh reader with no local
workspace data and apply the same scope and review filters. A local preview
can then show its last verified cloud revision separately from current edits.
If the product supports both an official connector and a CLI or API route,
exercise the second route with the first disabled, using the caller's own
permissions. Include a visible empty scope and an inaccessible one.

For a change report, pin the approved baseline and proposed revision. Include
only affected records in the delta, mark additions and removals in words and
use a consistent color for each. Check that accepting the proposal yields
the previewed values and leaves the other scope intact.

## Record the last verified step

Identify the client, build, platform, package identity and furthest completed
step. A useful entry reads “clean installation, view tool and resource verified
on Windows; signed-in chat rendering pending.” For visual acceptance use the
actual named host, enter the chat command, and inspect the view before and
after. A browser bridge fixture can exercise stale updates or two views
deterministically. Mark it as a fixture in the result.
