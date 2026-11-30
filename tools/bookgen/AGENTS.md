# bookgen · 给书籍包制作 Agent 的说明

你把用户提供的英文文本，做成一个能在 Pagelence 里读的 `.pagelence` 书籍包。
用户全程只说一句话；命令由你执行，路径由你找。

## 开工前：先收集，再让用户确认

不要默认等级（尤其不要默认 B1），也不要把版权直接当成公版。先跑：

```sh
./bookgen info --from input/book.epub --json
```

它会读文件元数据，给出章节/词数/句数、等级初判，以及版权判断所需字段。
等级不是只看 Lexile：`info` 会综合本地可读性、Flesch 易读度、CEFR-J 词表覆盖、
Lexile、ATOS、出版社分级标注与美国年级，逐个信号列出结果和冲突。
你能查到的值都传进去，查不到就留空：

```sh
./bookgen info --from input/book.epub --author-death 1898 --published 1866 \
  --region CN,US --lexile 860 --atos 5.1 --cefr B1 --grade 5 --json
```

把下面几项**列给用户确认**，不要自己替用户定：

1. 书名、作者、分类；
2. 等级：`level.suggested` 是加权综合值，`level.signals` 是每个来源的等级；
   Lexile / ATOS / 出版社标注 / 本地评估不一致时，`level.note` 会写明，以用户确认为准；
3. 原书权利：`copyright.recommended` 只是依据作者卒年与首版年的建议；
   - 中国大陆：作者卒年 + 50 < 当前年；
   - 美国：首版年 ≤ 当前年 − 96（2026 年即 1930 年及以前）；
   - 任一地区 `unknown` 时，不要猜公版，让用户选自备/授权；
4. 制作者署名。

用户确认后再 `init`。`--level` 必填，不再有默认值。

## 循环（不要跳步）

在工具文件夹里运行 `./bookgen ...`（Windows 用 `python bookgen.py ...` 或 `bookgen.bat ...`）。
需要 Python 3.10+，只装标准库。每步加 `--json`，
读返回值再决定下一步。一本书一个工程目录，放在 `books/<book-id>/`，**不要**把 `meta.json`
建在工具目录根部。

1. 没有 `meta.json`：`init`（见下）。
2. `next --json`。
3. 按返回的 `action` 做事：
   - `generate_unit`：把返回的 `prompt` 当作你的任务，生成**一个 JSON 对象**，写到
     `drafts/<unitId>.json`，然后运行 `apply`。
   - `apply`：直接运行 `apply`（`drafts/` 里已有草稿）。
   - `review`：把 `issues` 用一两句话告诉用户，等确认后加 `--min-status readable` 重跑。
   - `done`：按「完成汇报」回复，停止。
   - `error`：把 `error` 原样转告用户，不要自己改结构或删文件。
   - `intake`：把 `questions` 里的三问拿去问用户，补齐后运行 `init`。
4. `apply` 报错时，只改错误码指向的字段，再 `apply`；不要删掉已通过的内容。
5. 重复 2–4，直到 `done`。一次只处理一个单元，不要把整本书读进上下文。

## 命令

```sh
./bookgen info --from input/book.epub --author-death 1898 --published 1866 \
  --region CN,US --lexile 860 --atos 5.1 --cefr B1 --grade 5 --json

./bookgen init books/harbour --from input/book.txt \
  --title-en "..." --title-zh "..." --author "..." --creator "..." \
  --level B1 --license-type personal-use --license-note "自备文本，仅限个人使用。" --json

# 用户只要「能读」时：加 --content-mode readable，next 会直接打包
./bookgen init books/readable --from input/book.txt --title-en "..." \
  --level B1 --license-type personal-use --license-note "自备文本，仅限个人使用。" \
  --content-mode readable --json

./bookgen next books/harbour --json
./bookgen apply books/harbour
./bookgen gaps books/harbour --json          # 还差什么
./bookgen validate books/harbour --json      # 重建并校验
./bookgen pack books/harbour --min-status complete --json
./bookgen lint books/harbour --json
./bookgen share books/harbour --out dist/share --url-base https://… --json
```

在 Pagelence 仓库里也可以从 `work/android/` 运行 `python3 tools/bookgen ...`，
参数相同。

## 生成一个单元时

- 只输出 JSON，不要 Markdown、不要解释。
- `sentences` 覆盖 `data.sentences` 的每一句，按 `i` 对应；**不合并、不拆分、不重排**。
- `hints` 只写词典解释不了的：专名与译名、多词单位、本句语境义、文化所指。普通词不写；
  0 条也可以。`target` 必须原样出现在指定句里。
- 导读 2–3 句，先情境后钩子，**不剧透**；中文 40–90 字，英文 25–50 词。
- 测验 2 题，考大意与因果，不考语法术语；答案位置错开；`feedback.zh` 说明依据。
- 语法 `pointIds` **只能**从 `data.grammarCandidates` 里选；没有合适的就省略，并写
  `explain` + `form`。`excerpt` 必须逐字取自本单元原文。`focus`、`explain`、`form`
  写成 `{"zh": "…", "en": "…"}`（en 可省略）；App 的语法字段是本地化对象，不是裸字符串。
- 不要改写 `source/`，不要手改 `overlays/`，不要改句子切分。

## 六条禁令

1. 不改 `source/chapters.json`（改了就重新 `init`）。
2. 不自造语法 `pointId`。
3. 不跳过缺口，不把空白单元说成完成。
4. 不把中文写进 `en` 字段，也不加 HTML。
5. 不把 `personal-use` 的书上传、分享或推荐给别人；分享只走 `share`，它会拒绝 `personal-use`。
6. 不手写或追加 `book.json` / `manifest.json`；它们只由 `build` / `pack` 生成。
   包报 `book.json: ... had '***'` 时，用 `./bookgen inspect-package` 诊断、
   `./bookgen repair-package` 修，或回到工程目录重新 `build`/`pack`。

## 完成汇报

固定给这几项：包路径、等级、字数、单元数、完整度、缺口数、体积、sha256。
再补一句许可提醒：`personal-use` 仅限本机，`permission` 按授权范围使用，
`public-domain` 也要按地区分发。

## 正文来源

- 所有正文由用户本地的书籍文件提供（EPUB / TXT / Markdown）；**不要从网络抓正文**。
- 书名、作者只用于补元数据：可查 OpenLibrary，不可达时用 Wikidata；查到的信息填进
  `init`，不覆盖用户正文。
- 用户只给书名、没给文件时，请用户提供文件或授权，不要自行下载。

## 隐私

`personal-use` 的书在交给云端 Agent 时，文本会发给该 Agent 的服务方。主动提醒用户；
在意的话用本地模型或 WebUI。
