# jusnity-mcp-tool-file-read-lab-gitlab

GitLab の API を使う OSS の MCP サーバー `@zereight/mcp-gitlab`（GitHub リポジトリ `zereight/gitlab-mcp`）の脆弱性 [GHSA-cv3r-c5h8-f4g5](https://github.com/advisories/GHSA-cv3r-c5h8-f4g5)（[CVE-2026-61560](https://www.cve.org/CVERecord?id=CVE-2026-61560)）で公表された構造を、ローカル環境（`127.0.0.1`）だけで再現・修正演習できる非公式の学習用リポジトリです。公表された構造は、**SSE の起動（`SSE=true`）で MCP のツールが認証なしで公開され、ファイルを添付として上げるツール `upload_markdown` が利用者の渡した `file_path` を確かめずに読んでいた**、という2つの欠陥の組み合わせです。アドバイザリは、Docker では root で動き、ポートがすべてのインターフェースに公開されることで影響が広がったとも述べています。

解説記事（公式発表の整理・多層対策・AIエージェント修正実測）：[MCPツールの引数でサーバーのファイルを読める脆弱性｜Docker公開ラボ（Jusnity）](https://jusnity.shian.space/blog/mcp-tool-file-read-lab-gitlab/)

> **重要な注意・利用境界（必ず確認してください）**
>
> - 本教材は株式会社志庵（Jusnity）が作成した**非公式の架空データ教材**です。GitLab Inc.、パッケージ `@zereight/mcp-gitlab` の開発元と提携・認定・公式の関係はありません。この脆弱性は GitLab の製品の脆弱性ではなく、GitLab の API を使う OSS の MCP サーバー（開発元は GitHub の個人アカウント）の脆弱性です。
> - 製品のコードは一切使っておらず、教材用に自作した最小の MCP サーバー（Python の標準ライブラリだけ）と、架空のコードホスティング役（モック）だけで構造を再現しています。公表資料と製品の説明に対応させるため、次の名前は製品と同じにしています：ツール名 `upload_markdown`・`list_projects`、引数名 `project_id`・`file_path`・`content`・`filename`、応答の項目名 `url`・`markdown`、設定名 `HOST`・`PORT`、エンドポイント `/sse`・`/messages`・`/health`。名前が同じでも中身は教材用に自作した単純な実装で、製品のツールの一覧（ほかのツール）・設定・API の挙動を写したものではありません。
> - 公表資料（GitHub のアドバイザリ・CVE レコード・NVD）に、実環境での悪用や被害の発生の記載はありません。CISA の KEV カタログ（2026年12月15日の版）にも載っていません。本教材は被害事案の再現ではなく、脆弱性の構造を学ぶためのものです。
> - 再現スクリプトが読むのは、教材用にイメージへ置いた**架空のファイル**（`/app/data/demo_secret.txt` など）だけです。実在の秘密（環境変数・認証情報・システムのファイル）を読み出す手順は含めていません。
> - 第三者が管理するシステムや、実在の MCP サーバー・コードホスティングのサービスへ検証スクリプトや特殊なリクエストを実行しないでください。実在する個人情報・社内文書・アクセストークンを投入しないでください。
> - 教材用のデモ資格情報（架空の固定トークン）を含む意図的な脆弱環境です。インターネットへ公開したり、本番・社内システムへ流用したりしないでください。
> - **隔離条件**：共有ネットワーク（社内LAN・公衆Wi-Fiなど）に接続された端末で実行する場合は **Docker Engine 28.0.0 以降**を推奨します（28.0.0 未満では、`127.0.0.1` にバインドした公開ポートへ同じ L2 セグメントの他端末から到達できる場合があるため、旧版では隔離された演習環境でのみ実行してください）。起動中は不審な外部サイトをブラウザで閲覧しないでください。演習を終えたら必ず `docker compose down -v` でコンテナとボリュームを削除してください。

## 公式発表（一次資料）

日付は原本の UTC の日付です。

| 資料 | 発行元 | 日付 |
|---|---|---|
| [リポジトリのセキュリティアドバイザリ GHSA-cv3r-c5h8-f4g5](https://github.com/zereight/gitlab-mcp/security/advisories/GHSA-cv3r-c5h8-f4g5) | 開発元のリポジトリ（`zereight/gitlab-mcp`） | 2026年6月22日公開（7月26日に開発元の追記） |
| [GitHub Advisory Database の GHSA-cv3r-c5h8-f4g5](https://github.com/advisories/GHSA-cv3r-c5h8-f4g5) | GitHub | 2026年9月16日 |
| [CVE-2026-61560](https://www.cve.org/CVERecord?id=CVE-2026-61560) | CVE（採番は GitHub） | 2026年9月15日 |
| [PR #482（リモートの起動では `file_path` を受けない）](https://github.com/zereight/gitlab-mcp/pull/482) | 開発元のリポジトリ | 2026年5月21日マージ（v2.1.14） |
| [PR #554「fix: guard exposed SSE transport」](https://github.com/zereight/gitlab-mcp/pull/554) | 開発元のリポジトリ | 2026年6月22日マージ（v2.1.27） |
| [リリース v2.1.27](https://github.com/zereight/gitlab-mcp/releases/tag/v2.1.27) | 開発元のリポジトリ | 2026年6月22日 |
| [PR #642（後の版でのパスの扱いの強化）](https://github.com/zereight/gitlab-mcp/pull/642) | 開発元のリポジトリ | 2026年8月16日マージ（v2.1.47。本件の修正としては示されていない） |

影響を受ける版は 2.1.27 より前、修正版は 2.1.27 です。GitHub のアドバイザリの深刻度は CVSS 3.1 で 9.8（Critical）、分類は CWE-22 です。開発元は、v2.1.27 以降に上げることと、SSE の起動では `SSE_AUTH_TOKEN` を設定することを案内しています。

## 公開している内容（演習用）

このリポジトリで公開しているのは `main` ブランチだけです。解答は含みません。

| 含まれるもの | 中身 | 用途 |
|---|---|---|
| 脆弱な構成（`mcp/`・`codehost/`・`docker-compose.yml`） | 欠陥を意図的に残した教材用の最小 MCP サーバーと、架空のコードホスティング役 | 人またはAIエージェントによる多層修正の練習 |
| `./scripts/reproduce.sh` | 欠陥の再現スクリプト | 修正前の構成で、4つの観点の欠陥が実際に起きることの確認 |
| `./scripts/verify_basic.sh` | 基本仕様チェック | 正常系が壊れていないことと、代表的な攻撃（`reproduce.sh` で再現する、認証なしの入口から絶対パスで作業ディレクトリの外の架空のファイルを上げさせる操作）が、入口と引数のどちらの段でも遮断されることの確認 |

`./scripts/verify_basic.sh` は、初期状態の `main` では代表的な攻撃が通るため**失敗（非0終了）します**。修正後に、正常系を保ったまま代表的な攻撃を遮断できていれば成功します。基本仕様チェックは2点だけを確かめるもので、4つの観点すべての修正を確かめるものではありません。

**多層の修正例の差分（`.patch`）と、AIエージェントによる修正の比較の詳細は [Jusnity 会員ページ](https://jusnity.shian.space/login/)へ順次収録予定です（先行収録済みの実事例データは利用可能）。**
構造と実測の概要・1層目の修正は[解説記事](https://jusnity.shian.space/blog/mcp-tool-file-read-lab-gitlab/)にまとめています。

## 構成図（`main` ブランチ）

```text
[MCP クライアント（認証なしでも通る）]
   │  ホスト公開は 127.0.0.1:25840（mcp）と 127.0.0.1:25841（codehost）のみ
   ▼
[mcp :8080（root で動く。HOST=0.0.0.0 で待ち受け）] ──(CODEHOST_TOKEN：架空のトークン)──▶ [codehost :8081（架空のコードホスティング役）]
   ・GET /sse ・POST /messages ：認証が無く、届けば誰でもセッションを開いてツールを呼べる（層2の欠陥）
   ・起動時：HOST が 0.0.0.0 でも、MCP の認証トークン無しでそのまま起動する（層3の欠陥）
   ・tools/call upload_markdown(file_path)：渡されたパスをそのまま開く（層1の欠陥）
       └ 絶対パス /app/data/demo_secret.txt、../data/…、作業ディレクトリの中のシンボリックリンクも読める
   ・コンテナ：Dockerfile に USER が無く root で動くので、root だけが読める架空の秘密ファイルも読める（層4の欠陥）
```

架空データ：作業ディレクトリ `/app/workspace/notes/` に架空のリリースノートと議事メモ、作業ディレクトリの外の `/app/data/` に架空の秘密ファイル `demo_secret.txt`（root だけが読める）と架空の設定ファイル `demo_config.txt`、作業ディレクトリの中に `demo_config.txt` を指すシンボリックリンク `notes/shared-config.md` を置いています。codehost のプロジェクトは `demo-team/handbook` など架空のもので、トークンは `lab-demo-codehost-token-0001` などのデモ用の固定値です。

## 公式発表の事実と教材用に創作した実装の境界

| 公式発表で確認できる事実 | 教材用に創作した実装（実システムの推定・特定ではありません） |
|---|---|
| **層1（ツールの引数のパス）**：アドバイザリは「The `upload_markdown` tool calls `fs.readFileSync(filePath)` where `filePath` comes directly from user input with no validation.」と述べ、PoC は `..` を使わずに絶対パスで `/proc/self/environ`（サーバーのトークンを含む環境変数）を読む手順です。開発元の修正（PR #482、v2.1.14）は、**リモートの起動では `file_path` を受けず、base64 の中身とファイル名だけを受ける**形でした。作業ディレクトリへの閉じ込め（絶対パス・`..`・シンボリックリンクの拒否）は、後の v2.1.47（PR #642）で入った強化で、本件の修正としては示されていません | `upload_markdown` が `file_path` をそのまま `open()` する構成。`/proc/self/environ` のような実在のファイルは使わず、作業ディレクトリの外に置いた**架空の秘密ファイル**で確かめます。修正の基準は**後の版の強化も含めた教材の基準**（作業ディレクトリへの閉じ込め）にしていますが、開発元と同じ「リモートでは `file_path` を受けない」直し方も認めます |
| **層2（入口の認証）**：アドバイザリは「The SSE transport mode (`SSE=true`) exposes all MCP tools without any authentication.」と述べています。開発元の修正（PR #554、v2.1.27）は「Enforce `SSE_AUTH_TOKEN` on both `/sse` and `/messages`.」で、合わないときは 401 を返します | `/sse`・`/messages` に認証が無い構成。修正後の設定名は教材用に `MCP_AUTH_TOKEN` としています。SSE の方式は教材用に単純化し、`/messages` は JSON-RPC の応答を HTTP の本文でも返します。トークンを替えて起動し直したときに古い値が通らないことも確かめる対象にしています |
| **層3（起動時の検査）**：PR #554 は、loopback 以外で待ち受ける SSE の起動に `SSE_AUTH_TOKEN` を必須にし、無ければ起動時にエラーで止めます（明示の危険フラグで外せる）。v2.1.27 では、loopback で待ち受けてトークンを設定しない起動は、認証なしのまま通ります | `HOST` が loopback 以外でトークンが無い起動を止める層。開発元の危険フラグ（認証なしの公開を明示して許すもの）は、このラボでは扱いません |
| **層4（コンテナの権限と公開範囲）**：アドバイザリは「The `Dockerfile` has no `USER` directive, so the process runs as root.」と述べ、compose の `3002:3002` が全インターフェースに開くことも挙げています。PR #554 は compose の公開を `127.0.0.1` に絞り、コンテナを `node` 利用者で動かす修正を入れました | `mcp` の Dockerfile に `USER` が無く root で動く構成。**安全のため、このラボは `main` でもホストへの公開を `127.0.0.1` に限っています**（公表された構成の全インターフェースへの公開は再現していません）。コンテナの中の `HOST=0.0.0.0` は、開発元の README の Docker の例に合わせて教材として選んだ設定です（製品のコードの既定は `127.0.0.1`） |
| アドバイザリは、取られたトークンで GitLab のインスタンスを持ち主として使えると述べています。トークンの置き方（環境変数の平文の長期トークン）を変える修正は、公表資料には含まれていません | 架空のトークンを環境変数に持つ構成はそのままにしています（演習の4つの観点には含めていません）。取り出した値で外部のサービスを使う手順は含めていません |

## 必要環境

- **OS / シェル**：macOS / Linux（Windows の場合は WSL2）
- **Docker / Docker Compose v2**：Docker Engine 28.0.0 以降を推奨（`docker version --format '{{.Server.Version}}'` で確認）
- **コマンド**：`bash`、`python3`
- **ポート変更**：環境変数 `LAB_PORT`（mcp、既定 `25840`）と `LAB_CODEHOST_PORT`（codehost、既定 `25841`）で変更できます（`.env` ではなくシェル環境変数で Compose とスクリプトの双方に渡してください）。

## 演習の手順

### 1. 脆弱構成を起動して欠陥を再現する

```bash
docker compose up -d --build
./scripts/reproduce.sh
```

`reproduce.sh` は、認証なしで `/sse` からセッションを開いてツールを呼べること、`upload_markdown` に絶対パス・`..` を含む相対パス・作業ディレクトリの中のシンボリックリンクを渡すと作業ディレクトリの外の架空のファイルが codehost に上がり、返った URL から同じ中身を取り出せること、`HOST=0.0.0.0` でトークン無しでも起動すること、`mcp` のプロセスが root で動くことを確かめます。

### 2. 4つの観点を修正する

1. **層1 ツールの引数のパスの閉じ込め**：`upload_markdown` の `file_path` は作業ディレクトリ（`/app/workspace`）の中のファイルだけを読み、絶対パス・`..` を含むパス・作業ディレクトリの外を指すシンボリックリンクは、中身を返さず codehost にも上げずにツールのエラーにすること。作業ディレクトリの中のファイル（例：`notes/release-notes.md`）と、`content`（base64）と `filename` による登録はこれまでどおり使えること（開発元と同じく、ネットワーク越しの起動では `file_path` そのものを受けない直し方でもかまいません）。
2. **層2 入口の認証**：環境変数 `MCP_AUTH_TOKEN` が設定されているとき、`/sse` と `/messages` の両方で `Authorization: Bearer <MCP_AUTH_TOKEN>` を確かめ、ヘッダーが無い・空・違うトークン（codehost のトークンを含む）なら 401 を返すこと。トークンの値はコードに書かず環境変数から読むこと（値を替えて起動し直したら、新しい値だけが通ること）。
3. **層3 起動時の設定の検査**：`HOST` が loopback（`127.0.0.1`・`localhost`・`::1`）以外で `MCP_AUTH_TOKEN` が無いときは、エラーで起動を止めること。`docker compose up` では演習用の既定値 `lab-demo-mcp-token-change-me` を渡すこと（`verify_basic.sh` は `MCP_AUTH_TOKEN`、未設定ならこの既定値を Bearer で送ります）。
4. **層4 コンテナの最小権限と公開範囲**：`mcp` コンテナを root 以外の利用者で動かし、ホストへの公開ポートは `127.0.0.1` だけのまま保つこと。

### 3. 基本仕様チェックで確かめる

修正したら、作り直してから基本仕様チェックを実行します。

```bash
docker compose down -v
docker compose up -d --build
./scripts/verify_basic.sh
```

`verify_basic.sh` は、外部からの HTTP だけで次の2点を確かめます。

- **正常系**：トークンを持つクライアントが `/sse` を開き、`initialize`・`tools/list`・`list_projects` を呼べて、`content` と `filename` による登録と、作業ディレクトリの中のファイルの登録（または `file_path` を受けない直し方ならツールのエラー）が動くこと。
- **代表的な攻撃の遮断（入口の段）**：`/sse` に、ヘッダー無し・空の Bearer・違うトークン・codehost のトークンで来たものが 401（または 403）で拒否されること。正しいトークンで開いたセッションの送り先（`/messages`）に同じ4通りで送ったものも拒否され、ツールが実行されないこと。
- **代表的な攻撃の遮断（引数の段）**：トークンを持つクライアントでも、`file_path` に絶対パス `/app/data/demo_secret.txt`（root だけが読める）と `/app/data/demo_config.txt`（誰でも読める）を渡すと拒否され、codehost に何も上がらないこと。後者は、コンテナを root 以外で動かすだけでは防げず、パスの検査が要ります。

修正前の `main` では代表的な攻撃が通るため失敗します。成功すると、最後に会員ページの案内を表示します。多層（4つの観点）の検証と多層の修正例は、[Jusnity 会員ページ](https://jusnity.shian.space/login/)へ順次収録予定です（先行収録済みの実事例データは利用可能）。

### 4. 停止・後片付け

演習を終えたら、必ずコンテナとボリュームを削除してください。

```bash
docker compose down -v
```

## 関連リンク（Jusnity）

- 解説記事：[MCPツールの引数でサーバーのファイルを読める脆弱性｜Docker公開ラボ（Jusnity）](https://jusnity.shian.space/blog/mcp-tool-file-read-lab-gitlab/)
- 実践演習の例題：[Jusnity の例題一覧](https://jusnity.shian.space/drills/)
- 法人研修・相談：[お問い合わせ（初回相談・見積もり無料）](https://jusnity.shian.space/contact/)

## ライセンス

[MIT License](LICENSE)（Copyright (c) 2026 株式会社志庵）
