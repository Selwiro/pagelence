# bookgen · 把文本做成 Pagelence 书籍包

给任何有英文书籍文件的人一个不用写代码的制书入口：文件进，`.pagelence` 出。
正文一律来自用户本地文件，不从网络抓正文；有模型的人再让它生成句译、导读、
测验与语法。产出是包格式 2、内容格式 3，与内置书走同一条导入通道。

## 两种入口

- **WebUI**：`./bookgen serve`，浏览器打开 <http://127.0.0.1:8765>。顶部先放
  模型接口与 HTTP 代理（可留空）。五步引导：选「出版物 / 非出版物」并决定做
  「完整版 / 只要能读」→ 上传 EPUB / TXT / Markdown → 填书目 → 填制作者、原书权利、
  书籍包许可（CC / 保留所有权利 / 自定义）与等级（**不默认**，点自动评估或手选）→ 创建。
  出版物可联网查 OpenLibrary / Wikidata 补书目；非出版物全部手填。
- **GUI Agent**：把工具文件夹交给 DSH / Codex / Cursor，读 `AGENTS.md` 自己跑。

## 一分钟上手

把书放进 `input/`，然后把它当工作区交给 GUI Agent（DSH、Codex、Cursor、Claude Code），
说：

> 把 input/ 里的书做成 B1 书籍包，署我的名字。

Agent 会读 [AGENTS.md](AGENTS.md)，自己跑命令、自己写草稿、自己校验。用户只需要回答
三个问题：等级、正文权利、署名。

不想用 Agent 也可以自己敲：

```sh
./bookgen init books/harbour --from input/harbour.txt \
  --title-en "The Harbour Light" --title-zh "港灯" \
  --author "..." --creator "..." --level B1 \
  --license-type personal-use --license-note "自备文本，仅限个人使用。"

./bookgen next books/harbour --json     # action=generate_unit 时，用返回的 prompt 生成 JSON
./bookgen apply books/harbour           # 写入草稿并校验
./bookgen next books/harbour --json     # 循环，直到 action=done
```

正文一律用本地文件：`init --from book.epub` 会自动分章，只取文字，图片与样式不进包；
TXT / Markdown 直接按段落与空行分章。

先用 `info` 收集事实、再交给用户确认（Agent 流程）：

```sh
./bookgen info --from book.epub --author-death 1898 --published 1866 \
  --region CN,US --lexile 860
```

它返回章节/词数/句数、多信号综合等级（本地可读性、Flesch、CEFR-J 词表覆盖、Lexile、
ATOS、出版社标注、美国年级），以及按作者卒年与首版年算出的公版状态。`init --level`
现在必填，没有默认 B1。

只想先要一个能读的包：

```sh
./bookgen next books/harbour --mode readable
```

## 产物

```
books/harbour/
├── meta.json              书目、等级、冻结的单元边界、两份许可
├── source/                正文与来源哈希（只读）
├── overlays/              已合并的单元内容
├── drafts/                Agent 写的草稿；apply 后归档到 drafts/applied/
├── reports/gap.json       每个单元还缺什么
├── book.json              内容格式 3
├── manifest.json          包格式 2
└── dist/<bookId>.pagelence
```

## 许可四类

| 类型 | 谁用 | 分发 |
| --- | --- | --- |
| `public-domain` | 公版书，需写地区 | 可分享 |
| `permission` | 用户取得授权，需写授权方与范围 | 按授权范围 |
| `original` | 用户原创 | 可分享 |
| `personal-use` | 自备文本、只给自己看 | **不可分发** |

`personal-use` 的包会在 `LICENSE-SOURCE.txt` 里写明「仅限个人使用」，打包器不提供分享入口。

## 审校、lint 与分享

```sh
./bookgen lint books/harbour --json
./bookgen share books/harbour --out dist/share --url-base https://example.com/books
```

`lint` 报告缺句译、导读长度、`hints` 与词典重复、测验答案位置、语法 `focus` 长度，只报告不阻断。
`share` 只放行 `public-domain` 与 `original`；`permission` 需 `--allow-permission`；
`personal-use` 一律拒绝。目录字段按 App 内容规范 §3.6.3 的 `catalog.json`。

## 便携套件

没有仓库、只想把一个文件夹发给别人或交给 Agent：

```sh
./bookgen portable --out dist/bookgen-kit.zip
```

解压后 `bookgen-kit/` 自带工具、`AGENTS.md`、语法库与核心词典（约 2.9 MB），
`./bookgen doctor` 应报告 256 条语法与 38,292 条词典；`input/` 放书稿，`books/` 放工程。

## 校验

```sh
./bookgen validate books/harbour --json   # 重建并跑同一套结构校验
./bookgen gaps books/harbour --json       # 还差哪些内容
python3 -m unittest discover -s tests     # 工具自身的测试
```

## book.json 里出现 `***`

导入时若报 `book.json: Unexpected JSON token ... had '***'`，说明 `book.json` 前面或后面
混进了 Gutenberg 头尾文本，常见于把正文追加到了 JSON 或手改过文件。

```sh
./bookgen inspect-package bad.pagelence
./bookgen repair-package bad.pagelence --out fixed.pagelence
```

`repair-package` 只在能识别出「合法 Book 对象 + Gutenberg 标记」时修复；修不了就回工程目录
重新 `./bookgen build <project>` 再 `pack`。正常流程里 `book.json` 由工具生成，不要手写。

## 证书问题

macOS 的 framework 版 Python 可能没有 CA 包，联网查书目会报
`CERTIFICATE_VERIFY_FAILED`。bookgen 会先找 `/etc/ssl/cert.pem` 等系统 CA，
再退回 `curl`；仍然失败时设置 `SSL_CERT_FILE` 或运行 Python 的
`Install Certificates.command`。

## 边界

- 只吃英文 EPUB / TXT / Markdown；PDF、HTML 暂不支持。
- 只支持英文正文（`language: en`），与 App 一致。
- 单元边界只在自然段处切；段落不拆、不跨章。
- 句子切分复用 `tools/lib/content.py:split_sentences`，不另写实现。
- 不判定侵权，只记录声明并限制分发出口。

设计与契约见 [bookgen 设计](../../../management/bookgen-design.md)；包字段见
[书籍包内容规范](../../../management/book-package-spec.md)。
