# ランダム経済学者 → 日本語版 Wikipedia

URL を開くたびに、日本語版 Wikipedia に記事のある世界中の経済学者からランダムに 1 人を選び、
その記事へ自動でリダイレクトする静的 Web サービスです。GitHub Pages で無料公開できます。

- 人物一覧は [Wikidata](https://www.wikidata.org/) から取得（職業 = 経済学者 [Q188094](https://www.wikidata.org/wiki/Q188094) と、その下位職業のうち「経済学者」と呼べるもの）
- 日本語版 Wikipedia の記事（サイトリンク）がある「人間（Q5）」に限定
- 国籍・時代・専門分野による絞り込みはしない
- 一覧は事前に `data/economists.json` として保存し、GitHub Actions が週 1 回自動更新
- 選択は暗号学的乱数 + 棄却サンプリングで均等確率
- スマートフォン対応、アクセス時に自動リダイレクト

## 「経済学者」の定義

次の 3 条件をすべて満たす人物です。

1. Wikidata で「人間（Q5）」である
2. 職業（P106）に、経済学者（Q188094）、または Q188094 から上位クラス（P279）を辿れる下位職業のうち **ラベルに「経済学」「エコノミスト」「economist」を含むもの** が登録されている（例: 労働経済学者、計量経済学者、主席エコノミスト、経済学教授、IMF チーフエコノミスト）。加えて、次の職業も明示的に含める: Volkswirt（Q1227195、独語圏の経済学者資格）、経済史家、ゲーム理論家、組織理論家、企業金融理論家、マルクス主義歴史家、ケインジアン、経済社会学者、経済物理学者（econophysicist）
3. 日本語版 Wikipedia の記事がある

Wikidata 上では「経営理論家」「会計学者」「経営学者」「経営工学者」「品質管理の専門家」「finance expert」なども経済学者の下位クラスとして登録されていますが、これらは除外しています。
下位職業をすべて含めたい場合は `python3 scripts/fetch_economists.py --all-suboccupations` で取得してください。
個別に増減したい場合は `scripts/fetch_economists.py` の `INCLUDE_LABEL_RE` / `EXTRA_INCLUDE` / `EXTRA_EXCLUDE` を編集します。

## 構成

```
.
├── index.html                       # リダイレクトページ（JSON を読んで 1 人選び、記事へ移動）
├── data/economists.json             # 人物一覧（自動生成）
├── scripts/fetch_economists.py      # Wikidata から一覧を取得するスクリプト（標準ライブラリのみ）
├── .github/workflows/update-and-deploy.yml  # 週 1 回の更新 + GitHub Pages 配信
└── .nojekyll
```

### data/economists.json の形式

```json
{
  "generated_at": "2026-11-30T12:34:56Z",
  "source": "Wikidata (SPARQL)",
  "root_occupation": "Q188094",
  "wiki": "https://ja.wikipedia.org/",
  "occupations": [{"id": "Q188094", "label": "経済学者"}, ...],
  "count": 1234,
  "people": [{"id": "Q9317", "title": "ジョン・メイナード・ケインズ"}, ...]
}
```

### 使い方（公開後）

| URL | 動作 |
|---|---|
| `https://<ユーザー名>.github.io/<リポジトリ名>/` | ランダムな経済学者の記事へリダイレクト |
| `https://<ユーザー名>.github.io/<リポジトリ名>/?stats` | リダイレクトせず、選ばれた人物・収録人数・更新日時を表示（動作確認用） |

## 公開手順

### 1. GitHub にリポジトリを作る

GitHub で新しい **公開（Public）** リポジトリを作ります（例: `random-economist`）。
GitHub Pages は無料プランでは公開リポジトリのみ使えます。

### 2. このフォルダを push する

```bash
git remote add origin https://github.com/<ユーザー名>/<リポジトリ名>.git
git push -u origin main
```

`gh` CLI を使う場合は、リポジトリ作成と push を 1 コマンドで行えます。

```bash
gh repo create <リポジトリ名> --public --source=. --remote=origin --push
```

### 3. GitHub Pages のソースを「GitHub Actions」にする

リポジトリの **Settings → Pages → Build and deployment → Source** を **GitHub Actions** に変更します。
（「Deploy from a branch」のままだとワークフローの配信ジョブが失敗します。）

### 4. 初回デプロイを確認する

push した時点でワークフロー `Update data and deploy to GitHub Pages` が走り、
リポジトリに含まれている `data/economists.json` をそのまま配信します。
**Actions** タブで緑になったら、`https://<ユーザー名>.github.io/<リポジトリ名>/?stats` を開いて
人数と更新日時が表示されることを確認してください。

### 5. 自動更新を確認する（任意）

**Actions → Update data and deploy to GitHub Pages → Run workflow** で手動実行できます。
Wikidata から一覧を取り直し、差分があれば `data/economists.json` をコミットして再配信します。
以後は毎週月曜 03:00 JST（日曜 18:00 UTC）に自動で実行されます。

> 注: GitHub のスケジュール実行は、リポジトリに 60 日間コミットがないと自動停止します。
> 更新コミット自体がアクティビティになるため通常は問題ありませんが、
> 止まった場合は Actions タブの案内から再度有効化してください。

## ローカルで動かす

### 一覧を取り直す

```bash
python3 scripts/fetch_economists.py
```

- 依存パッケージは不要です（Python 3.11 以上）。
- Wikidata Query Service の利用規約に従い、`WDQS_USER_AGENT` 環境変数で連絡先入りの User-Agent を指定することを推奨します。
- エンドポイントは既定で公式 WDQS（`query.wikidata.org`）→ QLever の Wikidata ミラー（`qlever.cs.uni-freiburg.de`）の順に試します。WDQS が混雑時に課す「1 分 1 件」などの制限で数分待っても取れない場合、自動でミラーに切り替わります（ミラーは数日程度の更新遅れがあり得ます）。`--endpoint wdqs` / `--endpoint qlever` で固定もできます。
- まず下位職業 ID をすべて列挙した 1 本のクエリで取得し、WDQS 側でタイムアウトした場合は職業集合を半分ずつに割って再試行します（`--per-occupation` で最初から 1 職業ずつの取得も可能）。
- HTTP 429 / 5xx は `Retry-After` に従って自動的に再試行します。
- 取得件数が 1,000 人未満、または前回の 8 割未満のときは異常とみなして既存ファイルを上書きしません（ワークフローも失敗扱いになり、サイトは前回のデータのまま動き続けます）。
- macOS の python.org 版 Python で証明書エラーが出る場合は `SSL_CERT_FILE=/etc/ssl/cert.pem` を付けて実行してください。

### ページを確認する

`file://` では `fetch` が動かないため、簡易サーバーを立てて開きます。

```bash
python3 -m http.server 8000
```

ブラウザで `http://localhost:8000/?stats` を開くと、リダイレクトせずに動作確認できます。

## カスタマイズ

- **更新頻度**: `.github/workflows/update-and-deploy.yml` の `cron` を変更
- **対象職業**: `scripts/fetch_economists.py` の `ROOT_OCCUPATION` を変更（例: 社会学者 `Q2306091`）
- **対象言語版**: 同ファイルの `JAWIKI` と `index.html` の `WIKI` を変更

## 既知の注意点

- 下位職業の絞り込みはラベル文字列で判定しているため、Wikidata 側で新しい下位職業が追加されたときに、ラベル次第で含まれたり外れたりします。`occupations` フィールドで実際に使われた職業を確認できます。
- Wikidata に職業が登録されていない人物は、日本語版 Wikipedia に記事があっても含まれません。
- 選択はクライアント側（ブラウザの JavaScript）で行うため、GitHub Pages のキャッシュに影響されず毎回異なる人物が選ばれます。

## ライセンス

- コード: MIT License
- 人物一覧データ: Wikidata 由来（[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)）
