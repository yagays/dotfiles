# dotfiles

Managed by [chezmoi](https://www.chezmoi.io/).

## Herdr agent summaries

Claude Code and Codex `UserPromptSubmit` hooks generate a Japanese task title
in the background and report it to Herdr's Agent sidebar. The title wraps into
two 20-column rows via `$summary_line1` and `$summary_line2`. Titles are bounded
by the actual row wrapping, so all 20 full-width Japanese characters fit; mixed
Japanese and ASCII text is also measured per row. `$summary` retains
the complete title for other consumers. Both rows stay allocated, including
when the title fits on one line or no title has been generated yet. Empty rows
use a braille blank glyph (U+2800), which survives Herdr's whitespace trimming.
The shared script is `~/.config/herdr/hooks/summary.py` and needs only Python's
standard library. The title describes the current overall task, anchored in
the session's opening request and updated per prompt. Confirmation, explanation,
commit, and push requests retain that broader purpose; an explicit switch to
a different task takes precedence. It does not track individual tool calls or
infer live progress. Tab names stay
unchanged. Outside Herdr and in subagents, the hook does nothing.

Both agents use `codex exec` with `gpt-6-luna` and the existing Codex login
for summarization. No additional API key or Claude login is required.
Each submitted prompt makes one additional LLM call against the Codex account
and its usage limits. Override the model with `HERDR_SUMMARY_MODEL` in the
environment where you start the agent.
The opening human request and up to three recent human requests are used,
with the existing 2,000-character total budget. A long opening is capped at
1,000 characters when recent context is present, leaving room for newer work.
Tools, customizations, persistent sessions, and recursive hooks are disabled
for title generation. While a replacement is generated, the previous title stays
visible. Failures preserve it and do not block work.

`SessionEnd` keeps the title, including during Codex daemon updates and idle
cleanup. Resuming the same session and compaction also retain it. A new session,
an explicit clear, or a fork clears the old title while keeping both blank rows.
The `summary_session` metadata token records the backend and session ID, so
resuming a different session in the same pane also clears an unrelated title.
Prompt hooks check this token too, in case the initial session hook could not
resolve its pane. Existing titles without this token are adopted on resume.
Out-of-order completions are ignored via Herdr metadata sequences. Display
tokens do not expire, so their rows stay allocated until the pane closes.
Hook diagnostics are appended to `~/.cache/herdr/summary.log`; they contain
event names, pane IDs, and outcomes, without request text or credentials.
If a resumed CLI passes a stale pane ID, the hook identifies its own pane from
process ancestry or a unique matching session argument, never from UI focus.
New Codex sessions hosted by a shared daemon also match their exact native
session name and working directory against Herdr's terminal titles. The hook
reads only the requested session's name and directory from the local Codex
`state_*.sqlite` database, opening it read-only. A background prompt hook waits
up to about four seconds for an initial native title; ambiguous matches are
never used. This fallback depends on Codex's local schema and title format;
if either changes, it skips the update rather than choosing another pane.

Claude Code panes show their peer session name (for example `demo-app-1a`),
the name other local Claude Code sessions use when they mention or message it,
in place of the `claude` agent label. The `SessionStart` and `UserPromptSubmit`
hooks read it from the nearest ancestor process's
`~/.claude/sessions/<pid>.json` (honoring `CLAUDE_CONFIG_DIR`) and report it as
the `peer_name` token under its own metadata source, so it never races summary
updates. It refreshes even when a resumed session keeps its title, because the
name belongs to the process. A `/rename` appears after the next prompt. If the
name is unavailable, the row shows `claude`. Herdr shrinks every token in an
overflowing row evenly, so `rows_by_agent.claude` gives the name a row of its
own instead of sharing it with the workspace and tab. Names up to the summary
row width fit untruncated. Codex has no peer name and keeps the default rows.

Apply the integration with:

```sh
chezmoi apply ~/.config/herdr ~/.codex/hooks.json ~/.claude/settings.json
```

Restart the agent sessions afterward. Codex requires reviewing and trusting
the new hook definitions through `/hooks` before it runs them. Existing Herdr
session hooks and other local settings are preserved. Claude settings are now
modified in place; `.chezmoitemplates/claude-settings.json.tmpl` supplies initial
defaults only when no local settings exist.

Run the offline checks with:

```sh
python3 -B -m unittest discover -s tests -v
```

Inspired by [sh1ma/herdr-auto-title](https://github.com/sh1ma/herdr-auto-title).

## Installation

```sh
sh -c "$(curl -fsLS get.chezmoi.io/lb)" -- init --apply yagays
```

## Usage

### Apply dotfiles

```sh
chezmoi apply
```

### Edit a dotfile

```sh
chezmoi edit ~/.zshrc
```

### Update from remote repository

```sh
chezmoi update
```

### Add a new dotfile

```sh
chezmoi add ~/.config/xxx
```

### List managed files

```sh
chezmoi managed
```

## Codex Playwright settings

`dot_codex/modify_private_config.toml` uses a [chezmoi modify template](https://www.chezmoi.io/user-guide/manage-different-types-of-file/#manage-part-but-not-all-of-a-file) to set `mcp_servers.playwright.default_tools_approval_mode = "approve"` while preserving other local Codex settings. If Playwright MCP is not configured yet, it also adds `npx @playwright/mcp@latest` as the server command.

Apply only this setting with:

```sh
chezmoi apply ~/.codex/config.toml
```

When all managed settings already match, the local file is preserved byte-for-byte. When an update is needed, TOML serialization may normalize formatting and remove comments.


## Codex automatic approvals

The same modify template also sets `approval_policy = "on-request"` and
`approvals_reviewer = "auto_review"` globally. Eligible approval requests go to
Codex's automatic reviewer, with the existing sandbox and network boundaries
preserved. `approval_policy = "never"` is not used: that setting suppresses
prompts without granting blocked operations permission to run.

`.chezmoitemplates/codex-auto-review.md` owns the additional policy rendered into
`auto_review.extra_policy`. It records standing authorization for task-scoped
reads, monitoring, local validation and development, and bounded API trials.
It supplements the built-in review policy; it does not replace `auto_review.policy`.
`dot_codex/AGENTS.md` also tells the working agent not to ask conversationally
for the same permission again. Unrelated local settings and existing command
rules remain intact, including the Playwright configuration above.

Apply both managed settings with:

```sh
chezmoi apply ~/.codex/config.toml ~/.codex/AGENTS.md
```

Start a new Codex session after applying. Existing sessions, CLI overrides,
project configuration, and managed organization policies may override the global
default. In the desktop app, check that the chat's permissions mode is
**Approve for me**. Automatic review can still deny an action; Computer Use app
permissions and interactive authentication can still require human input.

The configuration was checked with Codex CLI 0.162.1. See the official
[Auto-review documentation](https://learn.chatgpt.com/docs/sandboxing/auto-review)
and [configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference).
