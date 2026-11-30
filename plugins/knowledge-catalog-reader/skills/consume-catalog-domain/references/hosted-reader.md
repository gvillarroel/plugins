# Connect ChatGPT or Claude to a hosted Reader

Run one Reader process per operator. The chat client signs in to your identity provider. The Reader accepts the configured operator's access token and uses the Google Cloud CLI profile of its own service account or operating-system user to read the catalog. Google IAM determines which projects, domains and BigQuery tables that identity can read. The connector's OAuth scope is `catalog.read`.

## Configure the two identities

1. Configure a Google Cloud CLI profile on the host and run `gcloud auth list` as the user that will run the Reader. Use the profile's usual IAM permissions for Dataplex and BigQuery. Set `CLOUDSDK_CONFIG` on the service when it uses a dedicated gcloud configuration directory. Choose discovery projects and regions with `KC_READER_PROJECTS` and `KC_READER_LOCATIONS`. These set discovery defaults. IAM enforces access even when a caller explicitly selects another project. [Google catalog setup](gcloud.md)
2. Register the Reader's full external HTTPS URL ending in `/mcp` as an OAuth resource at your identity provider. Configure the provider for authorization code with PKCE, the `catalog.read` scope and client registration supported by the intended chat host. Pre-registered clients use the redirect URI shown in that host's connection settings. The provider publishes authorization metadata and its public signing keys. [MCP authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)
3. Configure these environment variables for the Reader. Replace all example values with those belonging to your operator and issuer.

| Setting | Example / meaning |
| --- | --- |
| `KC_OAUTH_ISSUER` | `https://identity.example.org/realms/catalog`, exactly as issued in the token's `iss` claim |
| `KC_OAUTH_JWKS_URL` | The provider's HTTPS JWKS endpoint |
| `KC_OAUTH_RESOURCE` | `https://reader.example.org/mcp`, the expected token audience and client connector address |
| `KC_OAUTH_SUBJECT` | The stable `sub` claim for the operator allowed to use this Google profile |

The issuer signs access tokens with RS256 and supplies `iss`, `aud`, `sub`, `exp`, a space-separated `scope`, and `client_id` or `azp`. The Reader verifies the signature, audience, operator, issuer, expiry and scope. A different operator needs their own Reader, Google profile and OAuth resource URL.

## Start the Reader

From `plugins/knowledge-catalog-reader`, run this command on the host.

```sh
uv run --isolated --locked --no-dev --python 3.12 --project server python server/hosted_reader.py --port 8000
```

From an extracted desktop bundle, the server files are at its root. Use `--project . python hosted_reader.py` in the same command. Local plugin installation continues to launch `main.py` over stdio. The hosted entry point always selects direct Google access through gcloud. A configured curator MCP is a separate upstream option for the local Reader.

The process listens on `127.0.0.1` by default. Route the registered HTTPS hostname to it through your TLS ingress, preserving the external `Host`, `Authorization`, and MCP headers. Forward both `/mcp` and `/.well-known/oauth-protected-resource/mcp`. A container with existing TLS ingress can select its internal bind address with `--host`. The operator supplies the ingress, certificate and identity provider.

Fetching the metadata path should return your `resource`, `authorization_servers` and `scopes_supported`. An unauthenticated request to `/mcp` receives HTTP 401 with the metadata URL in `WWW-Authenticate`. A valid token missing `catalog.read` receives HTTP 403. An error from gcloud or a Google API after authentication relates to the host's Google profile.

Run [check_catalog_connector.py](https://github.com/gvillarroel/plugins/blob/main/tools/check_catalog_connector.py) from another network using `uv run --script check_catalog_connector.py https://reader.example.org/mcp` with your public URL. For the authenticated MCP App delivery check, set `KC_CONNECTOR_ACCESS_TOKEN` to a connector token for this URL and add `--authenticated`. The check reads the directory tool and its packaged UI resource without querying catalog records. Use the chat client to verify its rendering.

## Connect the chat client

- In ChatGPT, open **Plugins**, select **+ → Add custom MCP server**, name the plugin, and enter its public HTTPS `/mcp` address. Select OAuth using your provider's configured client registration method. Create the plugin, sign in, and verify that `find_catalog_domains` appears in its tools. Refresh the connection after tool or resource metadata changes. [Connect and test in ChatGPT](https://developers.openai.com/plugins/deploy/connect-chatgpt) · [ChatGPT OAuth](https://developers.openai.com/plugins/build/auth)
- In Claude, open **Customize → Connectors**, add a custom web connector, enter the same `/mcp` address and select OAuth sign-in. The public HTTPS endpoint must be reachable from Anthropic on port 443, including when using Claude Desktop. The Reader can keep listening on its private port behind that ingress. A managed workspace may require an owner to configure the connector first. [Claude remote connectors](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)

Ask the chat to find domains in a specific project and region. Select the returned qualified reference and request its approved source records. The Reader returns the catalog identity, evidence and supported inline card through MCP.

## Verify a local installation

From the Reader's source directory, run the authenticated loopback test. It uses a temporary RSA key, a fixture operator, the MCP SDK's Streamable HTTP client and simulated Google responses.

```sh
uv run --isolated --locked --python 3.12 --project server python -m pytest -q tests/test_hosted_reader.py
```

To include a live directory read, set `KC_READER_LIVE_GOOGLE_TEST_PROJECT` to a project ID containing a domain the host can list. Set `KC_READER_LIVE_GOOGLE_TEST_LOCATION` to its location (default `us-central1`). To read the approved snapshot for a known publication, also set `KC_READER_LIVE_GOOGLE_TEST_DOMAIN` to its exact ID. Re-run the test with that operator's gcloud profile. It uses an ephemeral loopback port and validates catalog access with a temporary connector token. Test the commercial chat client separately through its configured HTTPS address.
