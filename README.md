# dotfiles

[chezmoi](https://www.chezmoi.io/) で管理する macOS と Linux（APT 系）向けの個人用開発環境です。
Zsh、Git、tmux、Emacs に加え、[Claude Code と Codex](docs/agents.md)、[Herdr の作業名表示](docs/herdr.md) を設定します。

## 初回セットアップ

このリポジトリには個人用の [Git の名前・メールアドレス](dot_gitconfig.tmpl)、
[テレメトリの送信先](.chezmoitemplates/claude-telemetry.json.tmpl)、[エージェントの承認設定](docs/agents.md) が含まれます。
初めて使うマシンでは、適用前に差分と下記のスクリプトを確認してください。

| 対象 | 初回適用時の主な処理 |
| --- | --- |
| macOS | [パッケージの導入](run_once_darwin_install_packages.sh)。Xcode Command Line Tools、Homebrew、mise 経由の Node.js などをセットアップ |
| macOS | [Finder の表示名の変更](run_once_darwin_remove_localized_files.sh)。ホーム直下の主要フォルダと `/Applications` から `.localized` を削除 |
| Linux | [パッケージとシェルの設定](run_once_linux_install_zsh.sh)。APT、Volta 経由の Node.js、Tailscale などを導入。SSH が非稼働なら `openssh-server` を導入対象に追加し、必要に応じて `chsh` で Zsh に変更 |

両 OS とも uv、Rust、Claude Code の導入処理があり、GitHub CLI の認証を求められる場合があります。
`run_once_*` は内容が変わると再実行されることがあります。

chezmoi をインストール済みの場合は、次の順に実行します。

```sh
chezmoi init yagays
chezmoi diff
chezmoi apply
```

chezmoi のインストールから適用までを一度に行う場合は次のコマンドを使います。

```sh
sh -c "$(curl -fsLS https://get.chezmoi.io/lb)" -- init --apply yagays
```

適用後に新しい Zsh を開くと、Zinit が未導入なら自動で取得します。
Emacs は初回起動時に Elpaca をセットアップします。

## 日常の操作

たとえばエイリアスだけを変更する場合は、対象を指定して編集・確認・適用します。

```sh
chezmoi edit ~/.zsh/aliases.zsh
chezmoi diff ~/.zsh/aliases.zsh
chezmoi apply ~/.zsh/aliases.zsh
```

| 操作 | コマンド |
| --- | --- |
| 管理元のリポジトリを確認 | `chezmoi source-path` |
| 管理対象を一覧表示 | `chezmoi managed` |
| 既存ファイルを管理対象に追加 | `chezmoi add ~/.config/xxx` |
| 全体の差分を確認してから適用 | `chezmoi diff` → `chezmoi apply` |
| リモートの変更を取得して適用 | `chezmoi update` |

## 設定の場所

| 設定 | リポジトリ内の編集先 | 展開先 |
| --- | --- | --- |
| Zsh の読み込み順と各設定 | [dot_zshrc.tmpl](dot_zshrc.tmpl)・[dot_zsh/](dot_zsh/) | `~/.zshrc`・`~/.zsh/` |
| Git・Tig | [dot_gitconfig.tmpl](dot_gitconfig.tmpl)・[ignore](dot_config/git/ignore)・[dot_tigrc](dot_tigrc) | `~/.gitconfig`・`~/.config/git/ignore`・`~/.tigrc` |
| tmux・Emacs | [dot_tmux.conf](dot_tmux.conf)・[dot_emacs](dot_emacs) | `~/.tmux.conf`・`~/.emacs` |
| Claude Code・Codex | [dot_claude/](dot_claude/)・[dot_codex/](dot_codex/)・[共通テンプレート](.chezmoitemplates/) | `~/.claude/`・`~/.codex/` |
| Antigravity CLI (`agy`) | [Herdr のフック](dot_gemini/config/modify_private_hooks.json) | `~/.gemini/config/hooks.json` |
| Herdr | [dot_config/herdr/](dot_config/herdr/) | `~/.config/herdr/` |
| Karabiner からの cmux 切り替え（macOS） | [cmux-toggle.sh](dot_config/karabiner/scripts/cmux-toggle.sh) | `~/.config/karabiner/scripts/cmux-toggle.sh` |

マシン固有の設定には、管理対象外の次のファイルを使います。

- `~/.zshrc.local` は Zsh の起動時に最後に読み込みます。
- `~/.config/agy.env` には Gemini API キーの値だけを保存します。[exports.zsh](dot_zsh/exports.zsh) がファイルの中身を `GEMINI_API_KEY` に設定します。

## 主なキー操作

| 環境 | キー | 操作 |
| --- | --- | --- |
| [Zsh](dot_zsh/functions.zsh) | `Ctrl+]` | ghq のリポジトリを fzf で選んで移動。プレビューに bat を使用 |
| Zsh | `Ctrl+G` → `Ctrl+B` / `Ctrl+O` | Git ブランチ名を入力欄に挿入 / 選んだブランチに切り替え |
| Zsh | `Ctrl+G` → `Ctrl+P` | PR を選んでチェックアウト用コマンドを入力。選択時に `Ctrl+O` でブラウザを開く |
| [tmux](dot_tmux.conf)・[Herdr](dot_config/herdr/config.toml) | `Ctrl+Z` → `Ctrl+R` | 設定を再読み込み |
| Herdr | `Ctrl+Z` → `Ctrl+T` / `Ctrl+F` | Tig / ファイルビューアを開く。後者には `herdr-file-viewer` と `jq` が必要 |
| [Emacs](dot_emacs) | `C-x t t` / `C-c g` | カレントディレクトリを Treemacs で開く / ripgrep で検索 |

## テスト

リポジトリのルートで実行します。

```sh
python3 -B -m unittest discover -s tests -v
```

Herdr のテストは外部コマンドを模擬します。chezmoi がある環境では、一時ディレクトリを使って両 OS の展開結果も検証します。
インストーラーの実行、ホームへの適用、LLM の呼び出しは行いません。
