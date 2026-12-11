# Prepare Gemini Enterprise hosting and registration

Reviewed December 11, 2026. Keep artifact preparation, local validation,
cloud deployment, IAM changes, and administrator registration as distinct steps.
Build the requested package and a concrete deployment/configuration plan before
any cloud changes that need authorization. A request to design UI does not
require creating a cloud project, changing IAM, or publishing an endpoint.

Use the host-compatible A2A transport/SDK and an A2UI extension/catalog
declaration. Google documents A2A registration as Preview and specifies A2A
v0.3 streaming. With A2A SDK v1 or later, use its compatibility layer, such
as `a2a.compat.v0_3` for Python or `a2acompat/a2av0` for Go.
Do not infer host compatibility from a newer upstream SDK's successful local
test. Verify the agent card, endpoint, extension URI, catalog IDs, security
configuration, streaming, and user-action handling together.

Host and maintain a publicly reachable endpoint for Gemini Enterprise, for
example on Cloud Run or Agent Runtime. Put the deployed URL in the agent card
and verify authentication separately. For authenticated Cloud Run invoked
directly at its default `.run.app` URL, the Discovery Engine service agent
needs `roles/run.invoker`. Apigee, a load balancer or a custom domain requires
its own authentication design. Check end-user OAuth separately from service
identity. Gemini Enterprise console settings for Model Armor do not extend
to A2A agents. For that protection, integrate Model Armor through its REST API
in the agent. Follow Google's [A2A authentication requirements](https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-a2a-agent)
when adapting the [Cloud Run tutorial](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/tutorial-host-agent-cloud-run).

Registration requires an existing Gemini Enterprise app, the Discovery Engine
API enabled, and the Gemini Enterprise Admin role. Use the console or REST contract
for the selected project, location, app/engine, assistant, and agent. Record
those resource identities without credentials. Verify the current registration
and licensing quotas. Registering one backend into several apps can consume quota
separately. Keep tokens out of manifests, command output, and screenshots.
[Registration prerequisites](https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-a2a-agent),
[A2UI management](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/register-and-manage-an-a2ui-agent).

## Deliverables for deployment

- An agent package with pinned dependencies, start command, and local tests.
- A real agent card with supported A2A transport and A2UI/catalog declaration.
- Required resource IDs, runtime configuration, authentication, and IAM plan.
- A local streaming/action smoke test, followed by authorized cloud reachability.
- A host acceptance check for discovery, rendered components, action responses,
  cancellation, error recovery, state lifetimes, and keyboard access.

Report which of these were executed. A valid card, an HTTP response, or a local
renderer does not establish completed registration or Gemini Enterprise paint.
Keep this distinction even when a user reports seeing the agent.
