# Claude Code と Codex

[README](../README.md) · [Herdr の作業名表示](herdr.md)

既存の設定ファイルに何が追加されるかは、適用前に確認できます。

```sh
chezmoi diff ~/.claude/settings.json ~/.codex/config.toml ~/.codex/hooks.json
```

| ファイル | 適用時の動作 |
| --- | --- |
| [~/.claude/settings.json](../dot_claude/modify_settings.json) | ファイルがない場合や空の設定には初期値を使用。既存の設定には Herdr のフックを追加 |
| [~/.codex/hooks.json](../dot_codex/modify_private_hooks.json) | 既存のフックを残して Herdr のフックを追加 |
| [~/.codex/config.toml](../dot_codex/modify_private_config.toml) | 自動レビューと Playwright MCP の設定を更新 |
| [~/.claude/CLAUDE.md](../dot_claude/CLAUDE.md)・[~/.codex/AGENTS.md](../dot_codex/AGENTS.md) | ファイル全体を管理。共通の応答方針やコミット規約はそれぞれのファイルで設定 |

Claude Code と Codex の両方に[共通テンプレート](../.chezmoitemplates/herdr-summary-hooks.json.tmpl)で
`SessionStart`、`UserPromptSubmit`、`SessionEnd` を登録します。
イベントごとに同じコマンドがあれば追加しません。JSON の書式やキーの順序は整形されます。

## Claude Code

[初期設定](../.chezmoitemplates/claude-settings.json.tmpl) にはモデル、言語、ツールの許可・拒否、
ステータスラインなどが含まれます。既存の設定に初期値の変更は反映されません。
[statusline.sh](../dot_claude/executable_statusline.sh) は `jq` と `bc` を使ってモデル名、
作業ディレクトリ、Git ブランチ、トークン数、コンテキスト使用率を表示します。

[テレメトリ設定](../.chezmoitemplates/claude-telemetry.json.tmpl) は初期設定と
[Zsh](../dot_zsh/claude.zsh.tmpl) の両方で使います。Zsh では既存の `settings.json` に関係なく、
起動時に OTLP の送信先 `http://bernese:4317` とホスト名などを環境変数に設定します。

## Codex

[modify テンプレート](https://www.chezmoi.io/user-guide/manage-different-types-of-file/#manage-part-but-not-all-of-a-file) は
次の値を管理します。すでに一致していれば元の TOML をそのまま返します。
変更が必要な場合は他の設定値を残して TOML を書き直すため、コメントや書式が失われることがあります。

| キー | 管理する値 |
| --- | --- |
| `approval_policy` | `"on-request"` |
| `approvals_reviewer` | `"auto_review"` |
| `auto_review.extra_policy` | [日常作業の常設承認](../.chezmoitemplates/codex-auto-review.md) |
| `mcp_servers.playwright.default_tools_approval_mode` | `"approve"` |

Playwright MCP が未登録の場合だけ、起動コマンドに `npx @playwright/mcp@latest` を設定します。
既存のサーバー設定があれば、コマンドや引数は維持します。

自動レビューでは、依頼範囲内の参照、監視、ローカル検証、合意済みの API 試行などを追加方針に沿って審査します。
`auto_review.policy`、サンドボックス、ネットワーク制約は変更しません。
自動レビューで拒否される場合や、Computer Use の許可や対話認証が必要な場合もあります。

設定だけを反映する場合は `chezmoi apply ~/.codex/config.toml` を使います。
作業方針も反映する場合は以下を実行し、新しい Codex セッションを開始します。

```sh
chezmoi apply ~/.codex/config.toml ~/.codex/AGENTS.md
```

CLI の起動オプション、プロジェクト設定、組織のポリシーが優先されることがあります。
デスクトップアプリではチャットの権限モードが **Approve for me** か確認してください。
この設定は Codex CLI 0.162.1 で動作確認されています。
詳細は [Auto-review](https://learn.chatgpt.com/docs/sandboxing/auto-review) と
[設定リファレンス](https://learn.chatgpt.com/docs/config-file/config-reference) を参照してください。
