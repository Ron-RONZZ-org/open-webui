# open-webui — ronzz.ORG fork

Local clone of the fork **`Ron-RONZZ-org/open-webui`** (GitHub), branch
**`ronzz/artifact-pipeline`**, derived image `Dockerfile.ronzz`
(`ghcr.io/ron-ronzz-org/open-webui`). It is the deployed llm.ronzz.org frontend/backend.

- CI: `.github/workflows/ronzz-ci.yml` (Ruff, backend unit, public `open-webui/tests` in fast
  mode, frontend unit, derived-image build + boot smoke; a push to the branch publishes the
  image). Upstream `docker.yaml` / `release.yml` are disabled in the fork.
- Deploy/ops runbook: `RonzzIT:Runbook/OpenWebUI` (wikibase.ronzz.org, `it` group). The compose
  stack lives on `ronzz-linux-server-2` at `/opt/openwebui/`.
- Keep fork patches identifiable: overlay individual backend files in `Dockerfile.ronzz` and add
  the matching assertion to the CI image gate when a new module is shipped.
- ronzz.ORG co-branding (sidebar name suffix `Sidebar.svelte` + splash wordmark `src/app.html`):
  relies on the Open WebUI License clause 4(i) — deployment has ≤ 50 end users (verified 2
  accounts on 2026-12-16). Re-evaluate if the instance ever exceeds 50 end users in a rolling
  30-day window, or if a rebranded image is distributed publicly.
- Visible-session delegation: a custom model is a delegation target when its `meta.tags`
  contains `subagent` (previously `veramiko-agent`). `delegate_session` also enforces the
  caller's read access on the target model (`check_model_access`) and returns
  `Error: the requested subagent is not available (<reason>)`.
- The `delegate_task` tool description is **dynamic**: `utils/tools.py` appends the
  access-filtered `subagent`-tagged models (id + description) from
  `utils.subagents.list_delegatable_agents`, and lists their ids in the `agent` parameter.
  Agents learn the available targets from the spec, not from a prompt-side routing table.
- Stateless REST API built-in tools: `utils/builtin_scope.py` gives stateless requests
  (no `session_id`, empty `chat_id`, `tool_loop: "server"`) the model's built-in tools, just
  like UI chats. `filter_stateless_tools` hides interactive/subagent builtins (`ask_user`,
  `delegate_task`, `message_subagent`, `timer`, `contact_parent`, `signal_completion_to_parent`);
  `tool_loop: "client"` and caller-supplied `tools` keep the raw contract.
- Browser input/approval events (`socket/main.py`): a stale `session_id` (tab reconnect or
  network switch before the event is raised) resolves to the user's live tab on the same saved
  chat via `get_user_chat_session_id` (`utils/socket_sessions.py`). When no live tab exists,
  `utils/ask_user.py` returns a non-retryable "do not retry" error.
- Tool robustness: `utils/mcp/client.py` stores `connect_kwargs` and reconnects lazily on the
  next `call_tool` after a transport drop (cleared by `disconnect`). `utils/tool_calling.py`
  holds the repetition guard (third identical failed call is blocked with an error).
- Transient model-stream retries: `utils/stream_retry.py` classifies aiohttp transport failures
  (connection reset, incomplete chunked body, timeout) and retries with exponential backoff plus
  equal jitter (`AIOHTTP_CLIENT_STREAM_RETRY_ATTEMPTS` default 3, `..._BASE_DELAY` 1s,
  `..._MAX_DELAY` 8s). `utils/middleware.py` applies it to the initial stream, tool-call
  continuation, and code-interpreter continuation only while no SSE event has been processed
  (so partial output is never duplicated); on exhaustion it emits a clear mid-response error.
- Payloads and retries: built-in `save_payload(content, name?)` stores text under
  `DATA_DIR/tool_payloads` scoped to user+chat (TTL pruned), also saves a visible chat file,
  and returns `@payload:<id>`; `execute_tool_call` resolves exact `@payload:<id>` string
  arguments before approval/schema validation (approval cards show the resolved content).
  Built-in `retry_tool_call(call_id?)` re-runs any previous call (successful or failed) from
  the current or earlier chat messages, blocks after 3 consecutive failed executions (the
  original failure counts; success resets), and never retries rejected calls. Both belong to
  the `payloads` builtin category.

## Local-only tooling (`tools/ronzz/`)

Not upstream, not copied into the image. It is for working with the production instance from
this checkout.

### `tools/ronzz/fetch_chats.py` — fetch chats by URL

Fetches one or more Open WebUI chats into local JSON + Markdown files.

```bash
python3 tools/ronzz/fetch_chats.py \
  https://llm.ronzz.org/c/<uuid> \
  https://llm.ronzz.org/c/<uuid>
```

- **Auth (never on the command line):** `--api-key-file PATH`, else `$OWUI_API_KEY`, else
  `~/.local/share/opencode/.secrets/owui-api-key` (a symlink to the prompt-hub key). The key is
  never printed or written.
- **Output:** `<id>.json` (raw `/api/v1/chats/<id>` document) and `<id>.md` (the active branch
  as a role-labelled transcript) in `tools/ronzz/chats/` by default, or `--out DIR`. Files are
  `0600`. `--no-markdown` writes JSON only; `--overwrite` replaces; `--dry-run` writes nothing.
- **Multiple URLs** are fetched in sequence; one failure does not stop the rest, and the exit
  code is 1 if any failed. Share links (`/s/<id>`) are rejected — use the `/c/<uuid>` URL.
- Tests: `python3 -m unittest discover -s tools/ronzz/tests -p 'test_*.py'`.

## Nextcloud note

`docs/IT/open-webui` is inside the Nextcloud-synced `shared-ronzz-nextcloud` folder. The Git
object store (~700 MB) is excluded from sync by `.sync-exclude.lst` in this directory (and the
matching entries in `~/.config/Nextcloud/sync-exclude.lst`); the remote is the source of truth.
