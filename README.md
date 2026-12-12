# aozora-zim

把[青空文库](https://www.aozora.gr.jp/)温和地镜像到本地，再做成只含文本、适合直接阅读的 Kiwix ZIM 文件。这是非官方工具，生成的 ZIM 也不是青空文库的官方发行物。

> An unofficial tool that politely mirrors Aozora Bunko, the Japanese digital library, and builds a text-only ZIM file for Kiwix. It keeps one readable page per work, sends at most one conditional request per second, and runs incrementally on GitHub Actions with its state kept in a draft release. The documentation is in Chinese.

## 背景

以前的做法依赖官方 GitHub 仓库 `aozorabunko/aozorabunko`，这个仓库现在返回 404。2026-08-23 的“そらもよう”公告说，reception 服务器故障，GitHub 上的整套数据暂停提供。所以本工具直接从网站抓取，只抓 ZIM 需要的文件，并用多个互相独立的信号判断哪些文件需要更新。

截至 2026-12-12，旧馆（www.aozora.gr.jp）和新馆（www.aozora-renewal.cloud）的最新公开作品都停在 2026-08-20，收录数都是 17,840。

## ZIM 里有什么

- 每部作品一页正文。有 XHTML 版就用 XHTML 版，没有就把文本版转成 HTML。zip、PDF 和插图都不收。
- Shift_JIS 转成 UTF-8，外字图片和带编码的外字注记换成对应的字，振假名保留。
- 作家、作品五十音和新着三种索引，图书卡片，全文检索。阅读页可以切换竖排、字号、字体和振假名，所有页面可以选配色（“白”“セピア”“黒”）。有使用条件的作品在页面顶部写明许可并按许可着色。
- 默认只收著作权已消灭的作品，以及文件末尾写明 CC BY 等自由许可的作品。

## 在本机运行

需要 [uv](https://docs.astral.sh/uv/) 和 Docker（Docker 只用于运行 kiwix-serve 和 zimcheck）。

```powershell
uv sync
uv run aozora-zim sync --dry-run
```

`--dry-run` 只读 6 个索引页，打印核对结果和抓取计划，不下载作品文件。先试几位作家，例如夏目漱石（148）、比阿特丽克斯·波特（1505）和中谷宇吉郎（1569）：

```powershell
uv run aozora-zim sync --only-persons 148,1505,1569
```

```powershell
uv run aozora-zim build --only-persons 148,1505,1569
```

这 3 位作家约 460 个请求，抓取约 10 分钟。生成的是试做版 `out/aozorabunko_ja_sample_nopic_2026-12.zim`，451 部作品，11.6 MB。检查它，再在本机打开：

```powershell
uv run aozora-zim check out/aozorabunko_ja_sample_nopic_2026-12.zim
```

```powershell
uv run aozora-zim serve
```

浏览器打开 `http://127.0.0.1:8080/`。停止服务用 `uv run aozora-zim serve --stop`。

kiwix-serve 会一直开着启动时读到的 ZIM。之后就算 `out/` 里的文件换了或删了，它照样提供旧内容。所以服务运行期间重新构建时，`build` 结束后会自动重启服务，端口不变，刷新浏览器就能看到新版。kiwix-serve 允许浏览器把样式和脚本缓存 1 小时，看不到改动时按 Ctrl+F5 强制刷新。

去掉 `--only-persons` 就是全量。首次全量约 19,000 个请求，按实测的每秒约 0.9 个算，约 6 小时。可以随时按 Ctrl+C 中断，下次运行从断点继续。之后的增量运行通常只需要几个请求。

## 在 GitHub Actions 上运行

仓库里有两个工作流：

- `test`：每次推送和拉取请求时运行全部测试，并用 zimcheck 检查测试构建的小 ZIM。不访问网络。
- `update`：取回上次的镜像快照，温和地同步，再存回快照。每月 1 日构建 ZIM，检查后发布到 release。

快照存在一个草稿 release 里，只有对仓库有写权限的人看得到，不会过期。受著作权保护的作品文件不进快照。定时运行默认关闭，把仓库变量 `AOZORA_SCHEDULE` 设为 `on` 才会开始。快照的结构、请求量和全部变量见 [docs/publishing.md](docs/publishing.md)。

## 命令

| 命令 | 作用 | 常用选项 |
|---|---|---|
| `sync` | 核对索引，抓取新增、变化或缺失的文件 | `--revalidate` 复查比例，`--max-minutes` 时间上限，`--only-persons`，`--cards` 同时抓图书卡片，`--dry-run`，`--fresh` 允许大批下载，`--accept-index` 采用变化过大的索引 |
| `build` | 从镜像生成 ZIM 和构建报告 | `--publisher` 发布者名，`--date`，`--include-copyrighted`（仅私人使用），`--no-fulltext` |
| `check` | 用 Docker 里的 zimcheck 检查 ZIM | |
| `serve` | 用 Docker 里的 kiwix-serve 打开 `out/` 下的 ZIM | `--port`，`--stop` |
| `snapshot` | `pull`、`push`、`info`：在草稿 release（或本机目录）和 `work/` 之间搬运镜像快照 | `--repo`，`--dir`，`--keep`，`--force` |
| `publish` | 把 ZIM 发布到 GitHub release，输入没变时跳过 | `--public`，`--force` |
| `report` | 显示上次同步的摘要、核对结果和警告事件 | |
| `convert` | 把镜像里的一部作品转成单个 HTML 文件，调试转换用 | `-o` |

所有命令都接受 `--work`，指定镜像和状态库的目录，默认是 `./work`。

## 用 Docker 运行

镜像固定了 Python、uv 和全部依赖的版本，和 CI 的构建结果相同。把项目目录挂到 `/data`，镜像和输出都写在项目目录里：

```powershell
docker build -t aozora-zim .
```

```powershell
docker run --rm -v "${PWD}:/data" aozora-zim sync
```

```powershell
docker run --rm -v "${PWD}:/data" aozora-zim build
```

## 目录

| 路径 | 内容 |
|---|---|
| `src/aozora_zim/fetcher.py` | 限速 HTTP 客户端：单连接、条件请求、退避 |
| `src/aozora_zim/ziprange.py` | 用 Range 请求只读取远程 zip 里的 `.txt` |
| `src/aozora_zim/sync.py` | 增量同步和各信号的交叉核对 |
| `src/aozora_zim/catalog.py` | CSV 索引、新着、首页、作家页、图书卡片的解析 |
| `src/aozora_zim/convert.py`、`aozoratext.py`、`gaiji.py` | 正文转换：编码、外字、插图、链接 |
| `src/aozora_zim/data/gaiji_descriptions.json` | 外字说明到字的对照表，由《外字注記辞書》生成 |
| `src/aozora_zim/pages.py`、`build.py` | 页面生成和 ZIM 打包 |
| `src/aozora_zim/snapshot.py`、`github.py`、`publish.py` | 镜像快照、GitHub release 的读写、ZIM 发布 |
| `.github/workflows/` | `test` 和 `update` 两个工作流 |
| `scripts/zimdiff.py` | 逐个条目比较两个 ZIM，检查构建是否可重复 |
| `scripts/make_gaiji_table.py` | 从 aozora-proof 的辞书索引生成外字对照表 |
| `work/mirror/` | 抓到的原始文件，按“主机名/路径”存放（不进仓库） |
| `work/state.sqlite` | 校验头、哈希、每部作品的指纹、核对事件（不进仓库） |
| `out/` | ZIM 和对应的 `.report.json`（不进仓库） |

## 文档

- [增量更新判断](docs/incremental.md)：用了哪些信号，它们怎样互相印证，以及抓取的礼貌规则。
- [文件取舍与转换](docs/selection.md)：收什么、不收什么，编码和外字怎么处理。
- [阅读页](docs/reading.md)：版面、配色、按许可着色、读屏和朗读，以及离线使用的考虑。
- [可重复构建与发布](docs/publishing.md)：固定的版本、CI 上的增量运行、怎样把 ZIM 交给社区。

## 许可

本仓库的代码以 [MIT 许可证](LICENSE)公开。ZIM 里的样式表和脚本来自本程序，所以每个 ZIM 的“この ZIM について”页都附有许可证全文。

外字对照表由青空文库的《外字注記辞書》生成，原本允许自由使用、加工和再分发。出处和条件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

ZIM 里的作品是著作权已消灭的作品，以及文件末尾写明 CC BY、CC BY-SA 或 CC0 的作品。图书卡片和作家作品一览等书目数据由青空文库以 CC BY 4.0 提供，出处为青空文库。

`tests/fixtures/` 里的文件取自青空文库：宫泽贤治〔雨ニモマケズ〕的 XHTML 文件（公有领域），CSV 索引中这部作品的一行、一张图书卡片、一个作家页、新着页（书目数据，CC BY 4.0），以及两个馆首页的节选。
