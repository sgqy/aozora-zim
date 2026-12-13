# aozora-zim

aozora-zim gently mirrors [Aozora Bunko](https://www.aozora.gr.jp/) (青空文庫), the Japanese digital library, and builds a text-only ZIM file of it for [Kiwix](https://kiwix.org/). It is unofficial: neither the tool nor its ZIM files come from Aozora Bunko.

[日本語の説明](#日本語) · [中文说明](#中文)

## Why it crawls

The usual source of the data, the GitHub repository `aozorabunko/aozorabunko`, returns 404. The notice of 2026-08-23 on そらもよう, the Aozora Bunko blog, says that the reception server failed and that the data on GitHub is paused. So aozora-zim reads the website itself. It fetches only the files the ZIM needs, and it cross-checks several independent signals to find what changed.

As of 2026-12-12, both sites (the old www.aozora.gr.jp and the renewal www.aozora-renewal.cloud) list 17,840 works, the newest released on 2026-08-20.

## What the ZIM holds

- One page per work, made from its text edition (青空文庫形式), which is what the volunteers typed and proofread, the way Aozora Bunko's own converter makes its XHTML. The XHTML edition is read only where the text cannot be had. No zip, PDF or illustrations.
- The text in UTF-8. Gaiji images, and gaiji notes that give a code, become the characters they stand for. Ruby is kept.
- Indexes by author, by title (in gojūon order) and of new works; the book cards; a full-text index.
- On the page of a work, a settings menu (表示設定) switches between vertical and horizontal writing and changes the typeface, ruby, text size and colours.
- Two embedded fonts, Noto Serif JP and Noto Sans JP, cut down to the characters the pages use. They are the last choice before the generic family, so a system with Japanese fonts of its own keeps them.
- Works out of copyright, and works whose colophon puts them under a free licence such as CC BY. These show their licence under the title, with a link to its full text, and have a tint of their own.
- The full text of each Creative Commons licence the ZIM uses, to read offline: in Japanese, and for the 4.0 licences and CC0 in English as well.

The pages are in Japanese. The about page ends with a short summary in English.

## Gentle crawling

- One connection, one request at a time.
- At least 1 s between the starts of two requests (`--interval`). After each request, at least as long again as it took: a slower server makes the crawl slower. Both waits get 0–20 % of jitter.
- Conditional requests (`If-None-Match`, `If-Modified-Since`): an unchanged file costs a 304.
- `robots.txt` is read first on each host, and its `Disallow`, `Crawl-delay` and `Request-rate` are obeyed.
- The texts come in zips, some of them with illustrations. HTTP Range requests fetch only the `.txt` inside.
- The User-Agent starts with `aozora-zim/<version>` and carries a contact: the repository URL in GitHub Actions; elsewhere `--contact`, `$AOZORA_ZIM_CONTACT`, or `CONTACT` in `src/aozora_zim/_local.py` (a file git and Docker ignore).
- A sync stops before it fetches anything when the index changed far more than usual, or when it would download more than 500 files the mirror lacks (unless `--fresh`).

A first full sync is about 20,000 requests, some 6.5 hours (measured in December 2026). A scheduled run (once a day at 03:23 JST, off by default) reads the indexes, fetches what is new or changed, and rechecks 1 % of the known files with conditional requests: about 180 requests and 3–4 minutes on a day without updates. Details are in [docs/incremental.md](docs/incremental.md) and [docs/publishing.md](docs/publishing.md).

## Running it

You need [uv](https://docs.astral.sh/uv/), and Docker for kiwix-serve and zimcheck.

```powershell
uv sync
uv run aozora-zim sync --dry-run
```

`--dry-run` reads the 6 index pages, prints the checks and the plan, and downloads no work. Try a few authors first, for example Natsume Sōseki (148), Beatrix Potter (1505) and Nakaya Ukichirō (1569):

```powershell
uv run aozora-zim sync --only-persons 148,1505,1569
```

```powershell
uv run aozora-zim build --only-persons 148,1505,1569
```

That is about 460 requests, some 10 minutes. The build writes a sample ZIM, `out/aozorabunko_ja_sample_nopic_2026-12.zim`, with 451 works. The first build also downloads the two fonts (about 23 MB) from the google/fonts repository on GitHub into `work/fonts`; `--no-fonts` leaves them out. Check the ZIM, then open it:

```powershell
uv run aozora-zim check out/aozorabunko_ja_sample_nopic_2026-12.zim
```

```powershell
uv run aozora-zim serve
```

The ZIM is then at `http://127.0.0.1:8080/`; `uv run aozora-zim serve --stop` stops the server. kiwix-serve keeps serving the ZIM it opened, even after the file is replaced, so a build restarts it (same port and image) when it serves the directory the build writes to. kiwix-serve lets the browser cache styles and scripts for an hour: press Ctrl+F5 to see a change.

Without `--only-persons` the sync takes the whole library. Ctrl+C stops it at any time, and the next run goes on from there.

### Docker

The image pins Python, uv and every dependency, so it builds what CI builds. Mount the project directory at `/data`; the mirror and the outputs stay there.

```powershell
docker build -t aozora-zim .
```

```powershell
docker run --rm -v "${PWD}:/data" aozora-zim sync
```

```powershell
docker run --rm -v "${PWD}:/data" aozora-zim build
```

### GitHub Actions

- `test` runs on every push and pull request: all tests, and zimcheck on a small ZIM built by a test. No network.
- `update` fetches the last mirror snapshot, syncs, and stores the snapshot again. On the 1st of each month it also builds the ZIM, checks it and publishes it as a release.

The snapshot lives in a draft release, which only users with write access can see. Files of works still under copyright stay out of it. Scheduled runs start only when the repository variable `AOZORA_SCHEDULE` is `on`. [docs/publishing.md](docs/publishing.md) has the layout of the snapshot and every variable.

## Commands

| Command | What it does | Common options |
|---|---|---|
| `sync` | Check the indexes; fetch new, changed or missing files | `--revalidate`, `--max-minutes`, `--only-persons`, `--cards`, `--xhtml`, `--dry-run`, `--fresh`, `--accept-index` |
| `build` | Build the ZIM and its report from the mirror | `--publisher`, `--date`, `--no-fonts`, `--no-fulltext`, `--include-copyrighted` (private use only) |
| `check` | Check a ZIM with zimcheck in Docker | |
| `serve` | Serve the ZIMs in `out/` with kiwix-serve in Docker | `--port`, `--stop` |
| `snapshot` | `pull`, `push`, `info`: move the mirror snapshot between a draft release (or a directory) and `work/` | `--repo`, `--dir`, `--keep`, `--force` |
| `publish` | Publish the ZIM as a GitHub release, unless its inputs are those of the last one | `--public`, `--force` |
| `report` | Show the summary, checks and warnings of the last sync | |
| `convert` | Convert one work of the mirror to an HTML file, to debug the conversion | `-o` |

Every command takes `--work`, the directory of the mirror and the state database (default `./work`). `aozora-zim <command> --help` lists all options.

## Layout

| Path | Contents |
|---|---|
| `src/aozora_zim/fetcher.py` | Rate-limited HTTP client: one connection, conditional requests, backoff |
| `src/aozora_zim/ziprange.py` | Reads only the `.txt` of a remote zip, with Range requests |
| `src/aozora_zim/sync.py` | Incremental sync and its cross-checks |
| `src/aozora_zim/catalog.py` | Parsers: CSV index, new works, top pages, author pages, book cards |
| `src/aozora_zim/convert.py`, `aozoratext.py`, `gaiji.py` | Conversion of the text: encodings, gaiji, illustrations, links |
| `src/aozora_zim/t2hs.py` | Text files to the XHTML that Aozora Bunko's converter writes (a port of t2hs.rb) |
| `src/aozora_zim/data/gaiji_descriptions.json` | Gaiji descriptions to characters, made from the 外字注記辞書 |
| `src/aozora_zim/pages.py`, `build.py`, `assets/` | Pages, style sheet and script; writing the ZIM |
| `src/aozora_zim/fonts.py` | Downloads the fonts and cuts them down to the characters used |
| `src/aozora_zim/legalcode.py`, `data/legalcode/` | The Creative Commons licence texts, in plain markup |
| `src/aozora_zim/snapshot.py`, `github.py`, `publish.py` | Mirror snapshots, GitHub releases, publishing |
| `.github/workflows/` | The `test` and `update` workflows |
| `scripts/zimdiff.py` | Compares two ZIMs entry by entry, to check that builds are reproducible |
| `scripts/make_gaiji_table.py` | Makes the gaiji table from the dictionary index of aozora-proof |
| `scripts/fetch_legalcode.py` | Fetches the licence texts from creativecommons.org and checks that no word changed |
| `work/mirror/` | The fetched files, by host and path (not in the repository) |
| `work/state.sqlite` | Validators, hashes, a fingerprint of each work, check events (not in the repository) |
| `out/` | The ZIMs and their `.report.json` (not in the repository) |

## Documentation

The design notes are in Chinese, the maintainer's language.

- [docs/incremental.md](docs/incremental.md): the signals that tell what changed, how they check one another, and the crawling rules.
- [docs/selection.md](docs/selection.md): what goes in and what stays out; encodings and gaiji.
- [docs/reading.md](docs/reading.md): the reading page: layout, settings menu, colours by licence, fonts, screen readers, offline use, licence texts, long works.
- [docs/publishing.md](docs/publishing.md): pinned versions, incremental runs on CI, handing the ZIM to the Kiwix community.

## Licences

The code is under the [MIT License](LICENSE). Each ZIM holds a style sheet and a script from it, so its about page carries the licence text.

- The gaiji table is made from the 外字注記辞書 of Aozora Bunko, which is free to use, change and share. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- `src/aozora_zim/t2hs.py` is a port of t2hs.rb as added to [aozorahack/aozora2html](https://github.com/aozorahack/aozora2html) in its first commit, under CC0 1.0, and most cases in `tests/test_t2hs.py` come from its tests. See THIRD_PARTY_NOTICES.md.
- The fonts in the ZIM, Noto Serif JP and Noto Sans JP, are under the SIL Open Font License 1.1. The ZIM carries the licence; see also THIRD_PARTY_NOTICES.md.
- The Creative Commons licence texts in `src/aozora_zim/data/legalcode/` come from creativecommons.org, which dedicates its legal code to the public domain under CC0. Only the markup was changed. See THIRD_PARTY_NOTICES.md.
- The works in the ZIM are out of copyright, or under CC BY, CC BY-SA or CC0 as their colophon states. The catalog data (book cards, lists of works) comes from Aozora Bunko under CC BY 4.0.
- `tests/fixtures/` holds files from Aozora Bunko: the XHTML file of 〔雨ニモマケズ〕 by Miyazawa Kenji (public domain); the CSV row of that work, a book card, an author page and the page of new works (catalog data, CC BY 4.0); and excerpts of the two top pages.

## 日本語

aozora-zim は、青空文庫の作品をオフライン閲覧ソフト [Kiwix](https://kiwix.org/) で読める ZIM ファイルにまとめる、非公式のツールです。青空文庫とは関係がなく、承認も受けていません。

公式の GitHub リポジトリからデータを取得できなくなったため、ウェブサイトから直接ファイルを取得しています。サーバーに負担をかけないよう、次のようにしています。

- 接続は 1 本だけで、リクエストの開始間隔は 1 秒以上あけます。応答が遅いときは、その分だけ間隔を広げます。
- 前に取得したファイルには条件付きリクエストを使い、変更がなければ本文を受け取りません。
- robots.txt に従います。
- 作品のテキストは zip で取得します。Range リクエストでテキストの部分だけを受け取り、挿絵は受け取りません。
- User-Agent は `aozora-zim/バージョン` で始まり、運用者の連絡先（GitHub Actions ではこのリポジトリの URL）を含みます。
- 初回の全件取得は約 20,000 リクエスト、約 6 時間半です（2026 年 12 月の実測）。定期実行を有効にした場合は 1 日 1 回、日本時間の午前 3 時 23 分に動きます。索引を確かめて新しいものと変わったものを取得し、あわせて既知のファイルの 1% を条件付きリクエストで確かめます。更新のない日は約 180 リクエスト、3～4 分で終わります。

公開する ZIM には、著作権の切れた作品と、奥付で CC BY などの自由な利用を認めている作品だけを収録します。図書カードなどの書誌データは、CC BY 4.0 に従って出典を示しています。

アクセスの方法や頻度に問題がありましたら、[GitHub の Issues](https://github.com/sgqy/aozora-zim/issues) でお知らせください。

## 中文

设计说明用中文写，放在 [docs/](docs/) 下。每篇讲什么，见上文 Documentation 一节。
