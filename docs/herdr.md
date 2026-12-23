# Herdr の作業名表示

[README](../README.md) · [Claude Code と Codex の設定](agents.md)

Herdr の Agents サイドバーに、Claude Code、Codex、Antigravity CLI（`agy`）のセッションごとの作業名を日本語で表示します。
最初の依頼を軸に、確認やコミットを頼んだ後も作業の目的が分かる名前を保ちます。
別の作業に明確に切り替わったときは新しい目的を優先します。タブ名は変更しません。

## セットアップ

Herdr、Python 3、ログイン済みの Codex CLI が必要です。
[summary.py](../dot_config/herdr/hooks/summary.py) は Python の標準ライブラリだけを使います。
Claude Code と `agy` の要約にも Codex の認証を使うため、要約用の API キーは不要です。

```sh
chezmoi apply ~/.config/herdr ~/.codex/hooks.json ~/.claude/settings.json ~/.gemini/config/hooks.json
```

適用後にエージェントのセッションを再起動し、Codex では `/hooks` で追加されたフックを確認して信頼します。
既存のフックは維持されます。[設定ファイルごとの適用範囲](agents.md)も参照してください。

### Antigravity CLI（`agy`）

サブエージェントの判別に `rootConversationId` を使うため、`agy` 1.5.22 以降が必要です。
Herdr の表示設定が適用済みなら、次の2ファイルだけで追加できます。

```sh
chezmoi apply ~/.config/herdr/hooks/summary.py ~/.gemini/config/hooks.json
agy -p '/hooks'
```

[`~/.gemini/config/hooks.json`](../dot_gemini/config/modify_private_hooks.json) に
[`agy` のフック](https://antigravity.google/docs/hooks/) を `herdr-summary` という名前で登録します。
`/hooks` で `SessionStart` と `PreInvocation` が有効なことを確認できます。
同じコマンドは重複登録せず、既存の `enabled: false` も維持します。

`PreInvocation` はツールの実行後にも発生するため、各ターンの初回（`invocationNum` が 0）だけを
下表の `UserPromptSubmit` として扱います。`rootConversationId` が異なるサブエージェントは除外します。
今回の依頼は `lastUserInput` から、履歴は `transcript.jsonl` の明示的なユーザー入力の
`<USER_REQUEST>` 内から取得します。要約はバックグラウンドで生成します。

## 要約に使う情報と利用量

Herdr 内の対象セッションでプロンプトを送るたびに、バックグラウンドで **`codex exec` を追加で1回** 呼び出し、
Codex アカウントの利用枠を消費します。既定モデルは `gpt-6-luna` です。
変更する場合は、エージェントを起動する環境で `HERDR_SUMMARY_MODEL` を設定します。

- 入力は最初の依頼と今回を含む直近最大3件の依頼で、本文は合計2,000文字までです。後続の依頼がある場合、最初の依頼は最大1,000文字に収めます。
- ツールの実行結果は要約に含めず、進捗も推定しません。要約用の CLI ではフック、シェルツール、ユーザー設定、セッションの永続化を無効にします。
- Herdr の外やサブエージェントでは要約を生成しません。

## 表示と更新のタイミング

[サイドバー設定](../dot_config/herdr/config.toml) は `$summary_line1` と `$summary_line2` に各20桁を割り当てます。
全角だけなら計20文字まで表示でき、半角が混じる場合は行ごとに折り返します。
空行には点字の空白（U+2800）を置き、ペインが閉じるまで2行分の高さを保ちます。
`$summary` には表示する作業名全体が入ります。

| イベント | 作業名の扱い |
| --- | --- |
| `SessionStart` | 同じセッションの再開やコンテキスト圧縮では維持。新規セッション、別のセッションへの切り替え、明示的なクリア、別 ID へのフォークでは以前の名前を消去 |
| `UserPromptSubmit` | 要約の生成中は同じセッションの前の名前を維持。生成に成功したときだけ更新し、遅れて届いた古い結果は破棄 |
| `SessionEnd` | デーモンの更新やアイドル時の終了を含め、作業名を維持 |

`summary_session` にエージェントの種類とセッション ID を保存し、開始時と送信時の両方で確認します。
この情報のない旧形式の作業名は再開時に引き継ぎます。更新の順序は Herdr のメタデータのシーケンス番号で管理します。

Claude Code では、先頭行に他のローカルセッションから呼びかけるときの名前（例 `demo-app-1a`）を表示します。
開始時と送信時に、最も近い祖先プロセスの `~/.claude/sessions/<pid>.json` を参照します。
`CLAUDE_CONFIG_DIR` があればその配下を使います。名前がなければ `claude` と表示し、`/rename` は次の送信時に反映します。
作業名の更新と競合しないよう `peer_name` は別のソースから報告します。
名前が縮まないよう `rows_by_agent.claude` で専用の行を確保し、Codex は既定の行構成を使います。

## 表示されないとき

1. Herdr 内で起動したセッションか、Codex のフックが信頼済みか、Codex にログインしているかを確認します。
2. `~/.cache/herdr/summary.log` を確認します。エージェントの種類、イベント、ペイン ID、処理結果などを記録し、依頼本文や認証情報は記録しません。
3. 再開後に更新されない場合は、対象のペインを一意に特定できているかを確認します。

Codex と `agy` では、共有サーバーが別のペイン ID を引き継いでいる場合に備え、
祖先プロセスや起動引数のセッション ID から対象を探します。
`agy` の共有サーバーでペインを判別できない場合は、`agy --no-server` で起動してください。
共有デーモン経由の Codex では、対象セッションの名前と作業ディレクトリを
`$CODEX_HOME/state_*.sqlite`（既定は `~/.codex/` 配下）から読み取り専用で取得し、端末タイトルとディレクトリを照合します。
送信時のフックは最初のタイトルを約4秒まで待ちます。DB の形式変更などで候補を絞れない場合は、
フォーカス中のペインを代用せずに更新を見送ります。

参考にしたプロジェクトは [sh1ma/herdr-auto-title](https://github.com/sh1ma/herdr-auto-title) です。
