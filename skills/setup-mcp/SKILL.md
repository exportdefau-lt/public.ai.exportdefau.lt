---
name: setup-mcp
description: >-
  Add or audit an app's remote MCP server with OAuth, in Next.js (Better Auth)
  or Laravel (Passport). Use when an app gets an MCP server, when an existing
  one needs an audit or cleanup, or when deciding which tools an agent should
  get.
---

# Set up an MCP server

The server lives inside the app, on one HTTP route, behind the app's own OAuth. Stack code: [Better Auth](references/better-auth.md), [Laravel with Passport](references/laravel-passport.md). The test: [references/test.md](references/test.md). Where it runs: [references/hosting.md](references/hosting.md).

## Steps

1. **Context.** Fill in the [Context](#context) table. Done when every row has an answer from the repo or the user.
2. **Measure.** For an existing server, run the audit in [references/test.md](references/test.md) and keep the numbers. With call logs, rank tools by use, error rate and retries over 30 days. For a new server, list the app's main workflows and map the smallest tool set that covers them.
3. **Propose the tree.** Tools grouped by toolset, each marked read or write, with what was merged, renamed or dropped, and where the app enforces each tool's permission today. Show the audit and the tree to the user before writing code.
4. **OAuth and connections.** Follow the stack's reference: auth plugin or Passport, the route, the consent screen that names the connection, the connections table, revoke.
5. **Tools.** Build them by the [requirements](#requirements), one toolset per slice (`exportdefault-open:build-in-slices`).
6. **Test.** The integration test in [references/test.md](references/test.md) fails first for each new tool, then passes.
7. **Numbers.** Print the audit again and report before and after.
8. **Deploy.** Check the app's host against [references/hosting.md](references/hosting.md), run its deploy check, then connect each client you support once.

## Context

The code in the references is an example. Fit it to the app: its models, roles, log, packages and host. Scan the repo first. Then ask about every open row in one round, with a recommended answer per question, instead of guessing.

| What | Look in | Ask when the repo doesn't say |
| --- | --- | --- |
| Stack and versions | The lock file | Nothing |
| Sign-in and existing OAuth | Auth config, routes, the user model | Which accounts may connect an agent? |
| Permissions | Policies, gates, middleware, role seeds | Which fields and rows are sensitive, and who sees them? |
| Deactivated and external users | The user model, middleware | May external users connect? |
| Activity log | Models, migrations, packages | Where should a tool call be logged? |
| Tools | Routes, services, the app's main screens | Which workflows come first, and is it read-only to start? |
| Clients | Docs, existing MCP config | Which clients connect? This sets the redirect URLs. |
| Token lifetimes and rate limits | Auth and rate limit config | Do the defaults in the reference fit? |
| Host | Deploy config, CI, the example env file | Where does it run, and with which database, file storage and proxy? |

Read the example env file, never the real one. Keep the answers out of the code comments, the commits and the PR when the repo is public: name no customer, person, host or internal system.

## Requirements

An existing server that breaks one of these gets that fixed before it gets new tools.

### OAuth, always

Streamable HTTP with OAuth 2.1 and dynamic client registration, so `claude mcp add --transport http <name> <url>` works with only a browser consent. That rules out:

- a static token or API key, even "just for now": it ends up in dotfiles, screenshots and repos;
- a token in the URL (`/mcp?token=…`): it lands in proxy logs and browser history;
- a stdio server: it puts a production database URL on a laptop.

Registration and tokens:

- Registration is throttled and accepts only the redirect URLs of the clients you support. Otherwise a stranger registers a client with a familiar name, and one click on Authorize sends the code to their site.
- Access tokens live an hour or less, refresh tokens weeks, not a year. Set both; don't trust the package's default.

Connections:

- The user names each connection on the consent screen; the app lists connections and revokes them. One shared "agent" user can't show who did what.
- Every call checks that the connection still exists. A valid token alone would keep working after a revoke until it expires.
- A revoke is final and also ends the refresh token, or the agent silently gets a new access token. The agent must be added again.

### Permissions in the app

Each tool goes through the same actions and policies as the app's pages, or the MCP becomes a second, looser API. The token says who; the policy says what. A check in route middleware, a controller, a screen or a form never runs on a tool call: move it into a policy or service that both call.

- A rule about one record is checked once the argument is resolved. A list tool applies it to its query.
- A field the caller may not see is left out of the result, totals included.
- A deactivated or blocked user is refused on every request, not only at sign-in.
- No `execute_sql`, `run_command` or `http_request` tool on an app's own server.

### Recorded

Every successful write is logged under the connection's name, with its input, so a bad agent run can be traced and undone.

### Count and grouping

- Under 25 tools by default; `tools/list` under 6k tokens. One tool per endpoint gives 80 tools and 20k tokens before the agent does anything.
- Collapse a cluster into one tool with optional fields or a mode flag.
- The server does its own setup: no `init` or `login` tool the agent has to remember to call first.
- Keep separate jobs apart: reads from writes, a structured lookup from a search.

### Per-caller scoping

- Hide tools for features that are off (no storage configured: no upload fields).
- Filter by what the caller's token and role may call. A hidden tool also refuses the call.
- Opt-in narrowing on the URL: `?read_only=true` and `?toolsets=a,b`.
- Generate the server `instructions` from the tools that are shown, so they never name a hidden one.

### Annotations

- `readOnlyHint`, `destructiveHint` and `openWorldHint` on every tool, set accurately.
- A tool reads or writes, never both, so clients can auto-approve reads. A `manage_x` tool with an `action` enum breaks this.
- `destructiveHint: true` only on deletes, drops, overwrites and actions that are hard to undo. On every write, it teaches the user to click Allow without reading.
- `openWorldHint: true` only when the tool reaches outside the app (sends mail, calls an API).

### Schemas and input

- Every `inputSchema` is a flat, strict object. Clients flatten a root `anyOf`/`oneOf` badly, and the agent sends fields from the wrong mode.
- Unknown keys are rejected before anything touches the database. When they are dropped, a typo (`clientID`) does a write without the field.
- No secrets in arguments (`apiKey`, `password`): they end up in transcripts and logs.
- A file sent as a base64 argument has a size limit.

### Names and descriptions

- `verb_noun`: `list_invoices`, `get_client`, `create_expense`. Not `invoices_list`, and not `fetch_invoice` next to `get_invoice`.
- Descriptions under 250 characters: what it does, when to pick it over its nearest sibling, any default that isn't obvious. Nothing the schema already says, and no "This tool allows you to…".

### Responses

- No whole database rows: leave out internal metadata, ids that no tool takes, tokens and null fields.
- List tools take `limit` (default 50) and `offset`: one unbounded list fills the context window.
- Cap the text (25k characters) and end a cut result with how to get the rest.
- A write returns the record, not `{ "success": true }`, so the agent doesn't have to read it again.
- Errors return `isError: true` with a message the agent can act on, never a stack trace or a generic "internal error".

## Done

- `claude mcp add --transport http` connects through the browser consent and nothing else.
- A client with an unknown redirect URL can't register.
- A revoked connection gets 401 on its next call, and its refresh token is dead.
- A caller without a permission is refused or gets less, and a deactivated caller is refused.
- The audit shows no value over a limit and every tool annotated.
- The integration test goes through an MCP client and covers every tool in `tools/list`, every filter mode, and unknown arguments.
- Writes show up in the activity log under the connection name.
