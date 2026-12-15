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
