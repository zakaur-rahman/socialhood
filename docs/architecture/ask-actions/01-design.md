# Ask Amplychat can make changes: the MCP tools inside Ask (C-231)

Owner, 2026-12-22: "Ask Amplychat can do all what Claude can do with MCP", and the workspace
chooses read or write.

## What exists (checked in the code, 2026-12-22)

- **MCP** (`apps/api/src/socialhood/mcp`): 30 tools. A change is a two-step call: without
  `confirmed` the handler returns a preview and a `confirmation_token` and changes nothing; with
  `confirmed: true` and that token it does it (`mcp/confirmations.py`). The pipeline is
  `mcp/calls.py::_run`: mode, scope, role, limits, arguments, idempotency, the handler, commit,
  `after_commit` steps, audit mirror. A handler takes a `ToolCall` (`mcp/context.py`).
- **Ask** (`apps/api/src/socialhood/agent`): read tools and draft tools. Two draft tools already
  file an approval a member decides (`propose_flow`, `propose_segment`): `agent/actions.py`
  (`ActionSpec`: check, summarize, execute) and `services/agent_actions.py` (`propose`,
  `approve`, `reject`, expiry after 24 hours, an audit trail). The approval the web shows
  (`schemas/agent.AgentApproval`) is generic: tool, label, summary, lines, outcome.
- **Policy**: `agent_policies.mode` exists (`read_only`, `copilot`, `supervised`, `autonomous`),
  always `read_only`. `PUT /agent/policy` raises NotImplementedError. The settings page shows the
  mode and can't change it.

## Design

One write path: Ask calls the MCP handlers in-process. No action is written twice.

1. **The switch.** `PUT /agent/policy` works for owners and admins with two modes:
   `read_only` (as today) and `copilot` ("Read and write": every change waits for Approve).
   `supervised` and `autonomous` stay refused (409). New workspaces and existing ones stay
   `read_only` until someone switches. The plan caps it like AI connections
   (`mcp.calls.plan_cap`): a plan that can't have Full AI connections can't have writes in Ask.
2. **The bridge** (`agent/mcp_bridge.py`). For each bridged MCP tool an Ask `ToolSpec` is
   registered:
   - its input model is the MCP input model without `confirmed`, `confirmation_token` and
     `idempotency_key`; the description is written for Ask's planner (no tokens);
   - **read tools** Ask has no twin for (list_media, get_best_times, get_scheduled_post,
     list_accounts, get_media_upload): the handler runs the MCP handler and returns its
     output as the step's result;
   - **change tools** (create_post, update_post, cancel_post, create_automation,
     update_automation, activate_automation, pause_automation, add_knowledge,
     import_media_from_url, prepare_youtube_upload, and get_youtube_upload_status, which
     saves the state it finds): the handler runs the MCP handler without
     `confirmed` (a preview: validated, nothing changed), then files a pending approval through
     `agent_actions.propose` with the tool, the arguments and the preview's words. The step's
     result says it is waiting for approval.
   - Not bridged: ask_amplychat, get_ask_answer (Ask itself); start_media_upload and
     finish_media_upload (an AI app's file upload; Ask has no attachments); create_youtube_post
     (C-247: for outside AI apps; the two YouTube tools above are Ask's only); tools Ask already
     has its own version of (posts, comments, conversations, knowledge search, analytics,
     automations list). draft_reply stays Ask's own prepare_comment_reply.
3. **Approve.** `agent_actions.approve` runs a bridged action by building the `ToolCall` again
   for the approving member, calling the handler for a fresh preview (the workspace may have
   changed; a refusal leaves the approval pending with the reason), then calling it with
   `confirmed: true` and that preview's token. The member's click on Approve is the
   confirmation MCP asks an AI app to collect. `after_commit` steps (handing a post to the
   publisher, restarting held replies) and the audit mirror run after the route commits.
4. **Gates, in code, never the model's choice:** the mode (read_only refuses every bridged
   change, in the tool list and again in the handler), the member's role (`min_role` of the MCP
   tool, when proposing and when approving), the plan's limits (the MCP handlers' own:
   scheduled posts, automations), MCP's daily post cap (`mcp/limits.py`, shared).
5. **Audit.** The workspace's audit log gets the same lines as MCP, "Asha via Ask Amplychat".
   The approval's own trail (proposed, approved, executed, failed) is unchanged.
6. **Web.** Settings → Ask Amplychat: a segmented control "Read only / Read and write" for
   owners and admins, with one sentence on what write means. The approval card shows a bridged
   action with its lines; Edit is hidden for it (the arguments are the MCP tool's, there is no
   form); the outcome links to the post, automation or knowledge source.

## Decisions made (the owner's call was the scope)

- Every change needs Approve (copilot). No "run small changes by itself" yet.
- Owners and admins switch the mode; who may approve follows each tool's role, as in the app.
- An approval expires after 24 hours, as flows and segments do.
- Publishing "now" is allowed, as in MCP; the card says it publishes at once.

## Not in the first version

- Sending replies to customers from Ask (MCP can't either).
- File upload in Ask (media comes from the library or a link).
- supervised / autonomous modes.
