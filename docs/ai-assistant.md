# AI Assistant operations and security runbook

## Boundary

AI Assistant is an additive workspace. Insights remains deterministic and
unchanged. Grounded mode investigates the active SQL Server database through
allowlisted backend tools and binds factual claims to database evidence. AI
cannot deploy objects, modify data, or bypass Query Builder's Apply, Validate,
and Run controls.

The deployment switch is `AI_ASSISTANT_ENABLED=false` by default. Availability
and the SQL Server principal's Feature Setting must both be enabled. Safe Mode
always makes the workspace unavailable. Roll back immediately by setting the
deployment switch to `false`; additive tables and encrypted data are retained.

`AI_GROUNDED_ASSISTANT_ENABLED=false` independently controls the authoritative
catalogue, evidence, and tool-loop path. `AI_READ_QUERY_ENABLED=false`
independently controls explicitly confirmed data reads. Both default to off in
the example and Docker configuration. The local development configuration may
enable them for testing.

## Provider traffic

All provider calls originate in FastAPI. Browser and Electron renderer code
never receive API keys. Environment credentials are read-only. A principal may
create an encrypted override and later remove it to restore the environment
credential.

First-class adapters:

- OpenAI Responses API with `store: false`, strict JSON schema output, and a
  hashed principal safety identifier.
- Anthropic stateless Messages API and Models API.
- Google `google-genai` generate-content stream and Models API.
- GitHub Models catalog plus its OpenAI-compatible inference API.
- Meta Model API and Microsoft Foundry/Azure through OpenAI-compatible v1
  endpoints.
- Custom OpenAI-compatible profiles for approved hosts and packaged-desktop
  loopback hosts.

The official OpenAI, Anthropic, and Google SDKs and their complete runtime
graphs are pinned in `backend/requirements.txt`. Catalogs are cached for ten
minutes and refresh automatically every ten minutes while the workspace is
open. Provider configuration is a two-step flow: save/test the encrypted
credential, then choose and persist a default from the live provider catalog.
The provider's own catalog API is the source of truth, so newly launched
compatible models appear without an application code change once they are
available to that API key. A manual model ID is not selectable until its
credential/model test succeeds. Grounded database mode additionally requires
each selected catalog or manual model to pass the structured action-protocol
test. This capability result is scoped to principal, profile, and model and is
invalidated when a user-managed profile or credential changes.

GitHub Models should be described as free, rate-limited prototyping where
available, not unlimited free production inference.

## Authoritative catalogue and evidence

Grounded mode reuses Schema Explorer's permission-scoped snapshots even when
the Schema Explorer tab itself is not enabled for the principal. Before every
question the backend checks a live SQL Server catalogue stamp. A matching
snapshot may be reused; changed DDL or a missing snapshot causes a synchronous
refresh. If current metadata cannot be verified, the request fails closed
instead of using a stale or shallow fallback.

Snapshots index all metadata visible to the connected SQL Server principal:
objects, columns, keys, constraints, indexes, statistics, parameters,
descriptions, foreign keys, dependencies, sizes, and available definitions.
The snapshot key includes the permission fingerprint, so a weaker principal
cannot reuse a stronger principal's metadata.

Retrieval is deterministic: qualified/attached identifiers, exact object and
column matches, token/description/fuzzy matches, then foreign-key and
dependency expansion. Relevant procedure and view analysis reuses SP Viewer's
ScriptDOM and SQL Server validation. Functions and triggers use cached,
on-demand ScriptDOM identifier/column-lineage analysis keyed by snapshot and
definition hash. The persisted analysis excludes expressions, comments, and
literal values. Sanitized module-token indexes also exclude SQL comments and
string literals. Dynamic SQL, unavailable/encrypted definitions, ambiguous
identifiers, and unresolved lineage are marked unresolved.

The provider receives a bounded, valid JSON evidence package rather than a
whole-database dump. Tool output is also deterministically bounded without
cutting JSON. The model may request at most six rounds from this allowlist:

- `catalog_search`, `object_detail`, and `column_reference_search`
- `relationship_graph` and `impact_graph`
- `module_analysis`
- `validate_sql`, `describe_result`, and `propose_read_query`
- `profile_column`, which always returns approval-required and never reads data

Every claim must cite an evidence ID issued by the backend. Unknown evidence
IDs are rejected; the unsupported provider assertion is not repeated. Evidence
status is assigned from the actual backend result: database verified, catalogue
verified, statically resolved, inferred, or unresolved.

Conversation follow-ups remain scoped to their own encrypted conversation.
The backend carries forward only previously resolved object names, resolves
them again against the current permission-scoped snapshot, and uses that
revalidated scope for terse turns such as `which table?` or `konsa table?`.
A newly named exact identifier takes precedence. Requested table and point-list
formats are rendered from backend-validated claims, not unverified provider
prose. Graph tools may still supply internal evidence, but a visual graph
artifact is shown only when the current turn explicitly requests a graph,
mind map, relationship/impact map, or uses `/graph`.

Current read-only SQL, sanitized diagnostics, indexes, keys, definitions, and
result-shape metadata may be included. Connection strings, credentials,
mutation values, saved-query history, result rows, sample values, and unrelated
definitions are excluded. SQL and definitions are delimited as quoted,
untrusted data so embedded content cannot redefine system instructions.

Local product telemetry remains local. Prompts plus relevant SQL definitions
and metadata are transmitted to the selected provider. Provider calls are
stateless; prompts, responses, typed artifacts, grounding summaries, and
evidence are encrypted locally with the installation Fernet key and purged
after 30 days by default.

## SQL acceptance pipeline

Before a candidate can be handed off:

1. The provider output must match the internal response schema.
2. The existing ScriptDOM service must parse it as exactly one read-only
   `SELECT`.
3. Current Exact/NOLOCK policy must pass.
4. Linked servers and external rowset functions are rejected.
5. Three-part sources are resolved by ScriptDOM and rejected when their
   database is not the active database.
6. When connected, `sys.sp_describe_first_result_set` validates database
   binding and returns output metadata without executing the query.
7. DML, DDL, `EXEC`, extra statements, unsafe rowsets, or unresolved output
   stay blocked.

Artifacts label evidence as AI-generated, statically parsed, database
validated, or unresolved. A valid artifact can only be staged as a dirty Query
Builder draft. Existing work requires confirmation and prior results become
stale.

## Confirmed read-query workflow

When `AI_READ_QUERY_ENABLED=true`, a verified candidate may also create a
one-time read proposal. The backend resolves every table/view node against the
current active-database snapshot, rejects ambiguity or missing objects, runs
`sp_describe_first_result_set`, and attempts `SHOWPLAN_XML` without executing
the query. The UI displays the exact SQL, accessed objects, output shape,
estimated-plan warnings, caps, and privacy impact.

Approval is bound to principal, session, conversation, snapshot, and SQL hash;
it expires after five minutes and can be consumed once. Execution revalidates
the live snapshot and ScriptDOM document, uses Exact consistency, and defaults
to a 15-second timeout, 200 displayed rows, and 1 MB locally.

The user must choose either:

- execute and display locally only; or
- execute and share at most 50 rows / 100 KB of a non-sensitive result with
  the selected provider.

Sensitivity classifications and sensitive output-name detection block provider
sharing. Raw results live in server/browser memory only for the run and are
never written to SQLite, conversation history, logs, telemetry, or support
bundles. Only the provider's evidence-bound natural-language summary may enter
encrypted history after explicit sharing consent.

## Rate limits and retry

SQLite reservations enforce one active request, ten requests per minute, and
200 requests per rolling day per principal by default. Operators can tune all
limits. Only one transient 429, 5xx, or timeout is retried, and only before a
stream delta has been emitted. Authentication, invalid requests, refusal,
invalid output, and partial streams are never retried. A non-native structured
provider gets at most one constrained format-repair attempt.

## Custom endpoint SSRF controls

Web deployments require HTTPS and an exact hostname in
`AI_ALLOWED_CUSTOM_HOSTS`. DNS answers resolving to loopback, private,
link-local, metadata, multicast, reserved, or unspecified addresses are
rejected. Credential-bearing URLs and redirects are rejected. Packaged desktop
may additionally use HTTP on `localhost`, `127.0.0.1`, or `::1` for local model
servers.

## Staged rollout

1. Deploy with AI disabled and run all mocked-provider tests.
2. Enable internal staging and evaluate an adversarial SQL/schema corpus across
   accepted providers and models.
3. Canary selected desktop and web principals. Monitor latency, failures,
   tokens, quotas, cancellation, and validation rejection rate in App Center.
4. Expand only after provider-specific acceptance thresholds pass.

CI does not use paid credentials. Live smoke tests should be opt-in and use
dedicated, least-privilege test keys.
