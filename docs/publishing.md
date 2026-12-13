# 可重复构建与发布

## 构建只依赖镜像

`build` 只读 `work/mirror/` 和 `work/state.sqlite`，不访问网络。同一份镜像加同一版代码，生成的 ZIM 内容相同。流程分两步：

1. `sync` 联网，把需要的文件放进镜像，并在状态库里记下每个文件的校验头和 SHA-256。
2. `build` 读取镜像里的两份 CSV 索引（旧馆和新馆）和作品文件，生成 `out/<name>_<flavour>_<YYYY-MM>.zim` 和同名的 `.report.json`。

构建报告里有两项用来比对构建：

- `inputs.files_sha256`：把每部作品的 ID、来源地址和文件内容的哈希串起来再算一次哈希。两次构建这个值相同，输入就相同。
- `inputs.old_csv_sha256`：所用旧馆 CSV 索引的哈希。

ZIM 文件本身的哈希每次都不同，因为 libzim 每次写入一个随机 UUID，两个 Xapian 索引也不是逐字节固定的。比对两次构建时，看构建报告，或者用脚本逐个条目比较：

```powershell
uv run python scripts/zimdiff.py out/a.zim out/b.zim
```

除了两个索引以外，条目和元数据都相同时，脚本的退出码为 0。`Date` 元数据默认取当天，复现旧版本时用 `--date` 指定。

正式构建以 GitHub Actions 的 Linux 环境为准。Docker 镜像和 CI 用的是同一批 Linux wheel，结果相同。Windows 上的构建只用来在本机预览：lxml 的 Windows wheel 带的 libxml2 较旧，会把原文的 CRLF 换行留在页面里。阅读时看不出区别，但和 Linux 构建逐字节比较时会不同。

## 固定的版本

| 部件 | 版本 | 固定方式 |
|---|---|---|
| Python | 3.13 | `.python-version`；`Dockerfile` 的基础镜像 `python:3.13-slim-bookworm` |
| uv | 0.13.7 | 工作流里 `setup-uv` 的 `version`；`Dockerfile` 从 `ghcr.io/astral-sh/uv:0.13.7` 复制 |
| libzim | 9.8.2（Python 绑定 4.1.0） | `uv.lock` |
| lxml、httpx | 6.2.1（Linux wheel 内含 libxml2 2.14.6）、0.29.0 | `uv.lock` |
| kiwix-serve | 3.8.2 | `aozora-zim serve` 使用的镜像标签 |
| zimcheck | 3.8.0 | `aozora-zim check` 使用的镜像标签 |
| GitHub Actions | `actions/checkout` 7.0.1、`astral-sh/setup-uv` 10.4.2 | 工作流里写死提交哈希 |

工作流设了 `UV_LOCKED=1`：`uv.lock` 和 `pyproject.toml` 对不上时，CI 直接失败，不会悄悄换依赖。

## CI 上的增量运行

GitHub Actions 的运行环境每次都是空的。爬虫要保持增量，就得把上次的状态存在不会过期的地方，下次开头再取回来。Actions 的缓存 7 天不用就会被删，构建产物最多留 90 天，都不合适。我们用 release 的附件做永久存储：一个标签为 `mirror-snapshot` 的草稿 release。草稿只有对仓库有写权限的人看得到，不会公开。

### 一次运行做的事

工作流是 `.github/workflows/update.yml`，按顺序做这几件事：

1. `snapshot pull`：取回最新快照，还原 `work/mirror/` 和 `work/state.sqlite`。
2. `sync`：核对索引，只抓新增和有变化的文件，再按比例复查一部分旧文件。
3. `snapshot push`：上传新快照。同步中途失败时也会执行，已经抓到的文件不会丢。
4. 每月 1 日（日本时间），或者手动运行时勾选了 `build`：构建 ZIM，用 zimcheck 检查，再用 `publish` 发布。输入和上次发布的相同时，不发布。

另一个工作流 `test.yml` 在每次推送和拉取请求时运行。它跑全部测试，其中一个测试用两部作品构建一个小 ZIM，再用 zimcheck 检查。测试不访问网络。

### 快照的结构

一份快照由这些文件组成：

| 文件 | 内容 |
|---|---|
| `manifest-000042.json` | 第 42 份快照包含哪些文件，以及每个文件的大小和 SHA-256。编号最大的就是最新快照 |
| `state-000042.sqlite.xz` | 状态库 |
| `shard-cards07-<摘要>.tar.xz` | 镜像的一个分片 |

镜像按路径分进固定的分片。作品文件按作家目录分进 32 个分片，同一位作家的文件在同一个分片里。作家页分进 4 个分片。索引页最常变化，单独放一个分片。分片的名字取自其中文件的路径和哈希，内容没变，名字就不变，`push` 时就不用重新上传。

上传顺序是分片、状态库，最后才是 manifest。旧文件在新 manifest 上传之后才删除。所以 `push` 中途断掉时，上一份快照仍然完整。默认保留最新的 3 份快照。

拿 3 位作家的样本实测：28 MB 的镜像打成 6 个分片，加上状态库共 10.8 MB。镜像没有变化时，再 `push` 一次只上传 1.2 MB 的状态库。

### 不进快照的文件

快照不带这两类作品文件：

- 索引里已经没有的作品。作品下架多半出于权利人的要求。
- 仍受著作权保护、文件末尾也没有写明 CC BY 等自由许可的作品。

这些文件的校验头留在状态库里，并标上 `withheld`。下一次同步时，`sync` 照样发送条件请求，服务器回 304，正文不必再传一遍。作品的著作权到期、索引里的著作权标记变成“なし”以后，`sync` 会把它当成缺失的文件，不带校验头重新抓取。

### 每天的请求量

定时运行在日本时间 03:23（UTC 18:23），这时服务器最闲。每次运行的请求如下：

- 索引：旧馆的 `robots.txt`、首页、CSV 和新着页，4 个请求，后 3 个是条件请求，网站没有更新时返回 304。新馆的 CSV 每天重新生成，条件请求也拿回整个文件（约 3 MB），所以只在旧馆索引有变化、或距上次满 7 天时才读。
- 新增和有变化的作品：只抓索引里日期或修正次数变了的文件，以及这些作品的作家页。
- 复查：每次取 1% 的已知文件（`--revalidate 0.01`），按上次确认时间从旧到新取，都是条件请求。全量镜像约 17,700 个文件，每天约 180 个请求，100 天复查一轮。

请求之间至少隔 1 秒，只用一个连接。网站没有更新的日子，一次运行约 180 个请求，3～4 分钟结束。同步设了 300 分钟的上限（`--max-minutes`）。到时间后不再开始新的下载，保存进度，下次运行接着做。

### 第一次运行

CI 需要一份快照才能开始。没有快照时，定时运行会直接失败，不会自动从零开始抓整个网站。有两种办法准备第一份快照：

- 在本机抓好再上传。CI 从这份快照接着跑，不重复下载：

  ```powershell
  uv run aozora-zim snapshot push --repo OWNER/NAME
  ```

  令牌取自环境变量 `GITHUB_TOKEN`，没有时用 `gh auth login` 登录的令牌。

- 让 CI 从零开始：在 Actions 页面手动运行 update，勾选 `fresh`。全量约 20,000 个请求，受 300 分钟的上限约束，要运行两次才能抓完。第二次运行不必再勾选：这次许可记在状态库里，到这批下载完成为止。

用 `snapshot info` 可以看最新快照的概况，用 `snapshot pull` 可以把它取回本机。

### 运行停下时

情况反常时，update 不抓取，以失败结束，原因写在运行摘要的 `stopped` 里。快照照常保存：

| 原因 | 处理 |
|---|---|
| 索引和上次相比变化太大（`index_suspicious`） | 到青空文库核对确有其事后，手动运行 update，勾选 `accept_index` |
| 要整个下载的文件超过 500 个（`bulk_needs_fresh`） | 确实要大批下载时，手动运行 update，勾选 `fresh` |
| 读不到索引、服务器连续出错或拒绝请求 | 不用处理，第二天的定时运行会再试 |

每种状态下的详细动作，见 [incremental.md](incremental.md) 的“各状态下的动作”一节。

### 仓库变量

在仓库的 Settings → Secrets and variables → Actions → Variables 里设置，也可以用 `gh variable set`：

| 变量 | 作用 | 不设时 |
|---|---|---|
| `AOZORA_SCHEDULE` | 设为 `on` 才执行定时运行 | 定时运行全部跳过 |
| `AOZORA_PERSONS` | 只处理这些人物 ID，逗号分隔 | 处理全部作品 |
| `AOZORA_REVALIDATE` | 每次复查的比例 | `0.01` |
| `AOZORA_PUBLISHER` | ZIM 的 `Publisher` 元数据 | `aozora-zim` |
| `AOZORA_PUBLISH` | 设为 `public` 时直接公开发布 ZIM | 发布成草稿 |

User-Agent 里的联系方式不用设置。CI 里自动用本仓库的地址，取法见 [incremental.md](incremental.md) 的“抓取规则”一节。

例如开启定时运行：

```powershell
gh variable set AOZORA_SCHEDULE --body on
```

### 限制

- 公开仓库 60 天没有活动时，GitHub 会停用定时工作流，并发邮件通知。在 Actions 页面重新启用，或者推送一次提交即可。
- release 的单个附件必须小于 2 GiB。全集 ZIM 约 409 MB，快照的分片和状态库都远小于这个限制。
- 同一时间只有一个 update 在运行（`concurrency`）。在本机执行 `snapshot push` 前，先确认 CI 没有在运行，否则两边的快照编号会冲突。

## 样本构建

2026-12-12 用 3 位作家做了样本：夏目漱石、中谷宇吉郎和比阿特丽克斯·波特。

```powershell
uv run aozora-zim sync --only-persons 148,1505,1569
```

```powershell
uv run aozora-zim build --only-persons 148,1505,1569
```

结果是 `out/aozorabunko_ja_sample_nopic_2026-12.zim`：451 部作品（其中 19 部按 CC BY 2.1 JP 收录），4 位作家（含译者），13.4 MB，其中内嵌字体 1.8 MB。构建用时约 9 秒。第一次构建或用到的字有变化时，裁剪字体另需约 20 秒，第一次还要下载 23 MB 的原字体。zimcheck 3.8.0 通过。

## 全量构建

2026-12-13 用首次全量抓取的镜像构建了全集：

```powershell
uv run aozora-zim build
```

结果是 `out/aozorabunko_ja_all_nopic_2026-12.zim`，408,863,928 字节（约 409 MB）：

- 17,563 部作品，其中 218 部按 CC 许可收录：CC BY 2.1 JP 167 部，CC BY 3.0 24 部，CC BY 4.0 19 部，CC BY-SA 3.0 6 部，CC BY-SA 4.0 2 部。
- 7 部作品只在外部网站，只生成书目页。
- 1,119 位作家。
- 17,559 部从文本版转换，4 部用 XHTML，没有转换失败。用 XHTML 的 4 部里，1 部站内没有文本版，2 部（50710、58100）的 zip 还没下载成功，1 部（52731）的文本版装的是另一部作品。
- 内嵌字体 3.1 MB。

构建用时约 4 分钟（254 秒）。zimcheck 3.8.0 通过，检查用时 41 秒。

## ZIM 的名字和元数据

文件名按 openZIM 的惯例写成 `{Name}_{Flavour}_{年-月}.zim`，例如 `aozorabunko_ja_all_nopic_2026-12.zim`。只收部分作品的试做版（加了 `--only-persons` 或 `--limit`），`Name` 默认是 `aozorabunko_ja_sample`，以免和全集混淆。主要元数据如下：

| 键 | 值 |
|---|---|
| `Name` | `aozorabunko_ja_all`，各版本保持不变；试做版为 `aozorabunko_ja_sample` |
| `Title` | 青空文庫 |
| `Language` | `jpn` |
| `Creator` | 青空文庫 |
| `Publisher` | `--publisher` 的值，默认 `aozora-zim`。公开发布时改成你自己的公开名号 |
| `Flavour` | `nopic`；加 `--include-copyrighted` 时为 `nopic-private` |
| `Tags` | `_category:other;_pictures:no;_videos:no;_details:yes;_ftindex:yes;…` |
| `License` | 作品为公有领域，或文件末尾写明的 CC BY 等许可（列出实际出现的许可名）；书目数据为 CC BY 4.0（青空文库）；内嵌字体为 SIL OFL 1.1（加 `--no-fonts` 时没有这一项）；页面和脚本为 MIT |
| `Illustration_48x48@1`、`@2` | 程序画的蓝天、白云和书的图标，不用青空文库的标志 |

`Title` 和 `Description` 分别在 30 和 80 个字以内，符合 openZIM 的建议。ZIM 里的样式表和脚本来自本程序，所以“この ZIM について”页附有本程序的 MIT 许可证全文。内嵌字体的 OFL 全文也附在这一页，并另存为 `_/fonts/OFL.txt`。

## 发布前检查

- zimcheck 通过。CI 每次构建后都会检查，不通过就不发布。
- 默认构建，没有加 `--include-copyrighted`。构建报告里 `counts.copyrighted_included` 不存在或为 0，`licenses` 里只有 CC BY、CC BY-SA、CC0 一类的许可。
- `Publisher` 已改成你的公开名号。
- 首页、“この ZIM について”页和每一页的页脚写明了来源和非官方身份。青空文库的处理规准写明，用“青空文庫”的名字表示出处，不代表青空文库参与或认可。
- 构建报告里的 `failures` 为空，`parts_dropped` 为 0，`decode_errors` 和 `gaiji_unmapped` 的数量看过，没有异常增多。

## 发布途径

### GitHub Releases

CI 用 `publish` 把 ZIM 发布到本仓库的 release，标签是 `zim-<构建日期>`，附件有 ZIM、`.sha256` 校验和、构建报告。默认发布成草稿，看过以后在 release 页面点发布，或者把变量 `AOZORA_PUBLISH` 设为 `public`。试做版会标成预发布版。单个附件必须小于 2 GiB。

在本机发布也是同一个命令：

```powershell
uv run aozora-zim publish out/aozorabunko_ja_all_nopic_2026-12.report.json --repo OWNER/NAME
```

### 交给 openZIM

Kiwix 应用内置的在线书库来自 openZIM 的 Zimfarm。请求新内容的入口是 GitHub 仓库 `openzim/zim-requests`。那里已经有人在 2026-06-06 提了青空文库的请求：[openzim/zim-requests#1808](https://github.com/openzim/zim-requests/issues/1808)，目前还没有回复。

Zimfarm 用 Docker 化的抓取器（scraper）定期生成 ZIM。通用的 zimit 会把整站连同 zip、图片和卡片页一起抓下来，体积大，也不适合阅读。Project Gutenberg 就用了专门的抓取器 `gutenberg2zim`。青空文库也适合这样做。

可以在 #1808 下回复，提供这些信息：

- 本仓库地址和一个样本 ZIM。
- 抓取方式：每秒最多 1 个请求、条件 GET、首次约 20,000 个请求，之后每天约 190 个。
- 许可分析：默认只收著作权已消灭的作品，以及文件末尾写明 CC BY、CC BY-SA、CC0 的作品；书目数据为 CC BY 4.0。
- 能否长期维护抓取器。

openZIM 的抓取器一般用 `python-scraperlib`，代码放在 `openzim` 组织下，许可证多为 GPL-3.0，命令行和文档用英文。本程序用 MIT 许可证，可以并入 GPL-3.0 的项目。对方是否接收、要改哪些地方，以他们的答复为准。

### 其他途径

- Internet Archive：适合大文件，每个条目会自动生成种子文件。
- 想让别人用 kiwix-serve 直接挂载，可以附一份 `library.xml`。用 `kiwix-manage library.xml add <zim>` 生成，再用 `kiwix-serve --library library.xml` 启动。

Kiwix 桌面版、Android 和 iOS 应用都能直接打开本地 ZIM 文件。应用内的在线书库只列 openZIM 收录的文件。
