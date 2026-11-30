# 先试这个

这个文件夹是自带数据、不依赖仓库的 bookgen。需要 Python 3.10 或更新版本，只用标准库，
不需要 `pip install`。Windows 用 `python bookgen.py ...` 或双击命令行运行 `bookgen.bat`。

## 0. 检查环境

```sh
./bookgen doctor
```

应看到 `grammarPoints: 256` 与 `dictionaryEntries: 38292`。
Windows 用 `python bookgen.py doctor`（或 `bookgen.bat doctor`）。

## 1. 最快的试法：网页版

```sh
./bookgen serve
```

macOS 也可以双击 `start.command`。浏览器打开 <http://127.0.0.1:8765>。页面顶部是模型接口与代理（只做可读包可留空）；
导入页是五步引导：

1. **选类型**：出版物 / 非出版物。两类都只上传你本地的书籍文件，不从网络抓正文。
2. **上传文件**：EPUB / TXT / Markdown。
   - 出版物：可查 OpenLibrary（不可达时自动回退 Wikidata）补书名、作者、年份，也可以手填。
   - 非出版物：书名、作者、权利等全部自己填。
3. **书目**：书名、作者、分类、简介。
4. **权利与等级**：制作者、书籍包许可（CC / 保留所有权利 / 自定义）、原书权利
   （公版地区 / 已获授权 / 自用 / 原创 / 自定义）、等级。等级**不默认**：点
   「自动评估并推荐」或手选，留空不能下一步。
5. **创建**。选「只要能读」会直接打包并跳到打包页；选「完整版」则到「生成」页补内容。

不填 API key 也能用「可读包」；要句译、导读、测验、语法，才需要 API（OpenAI-compatible，
或本地 Ollama）。

## 2. 命令行试法

便携套件里自带 `input/sample-harbour.txt`，可以直接跑完这一节；仓库里对应
`tools/bookgen/examples/sample-harbour.txt`。

```sh
./bookgen init books/sample --from input/sample-harbour.txt \
  --title-en "The Harbour Light" --title-zh "港灯" \
  --author "试读者" --creator "试读者" --level A2 \
  --license-type personal-use --license-note "自备文本，仅限个人使用。"

./bookgen next books/sample --mode readable
```

最后一行会返回 `action: done` 和包路径。把 `.pagelence` 导入手机书城即可。

想生成完整精读内容：配好接口后把 `--mode readable` 换成 `./bookgen next books/sample`，
按提示写 `drafts/`，再 `./bookgen apply books/sample`，循环到 `done`。

## 3. 交给 Agent

用 DSH / Codex / Cursor 打开这个文件夹，说：

> 把 input 里的书做成 B1 书籍包，署我的名字。

Agent 会读 `AGENTS.md`，问你等级、权利、署名三件事，然后自己跑完。

## 网站打不开

在页面顶部的「代理」里填 HTTP 代理（例如 `http://127.0.0.1:7890`），保存后再查书目。
OpenLibrary 不可达时书目查询会自动回退 Wikidata；两个都不可用时手填即可，正文不受影响。

## 边界

- 只支持英文正文（与 App 一致）；EPUB 只取文字。
- `personal-use` 的包只能自己读，不能分享；`share` 会拒绝。
- 生成内容需要模型接口；可读包不需要。
- 查书目若报证书错误：工具会自动改用系统 CA（macOS 的 `/etc/ssl/cert.pem`），
  仍失败时设置 `SSL_CERT_FILE`，或运行 Python 目录里的 `Install Certificates.command`。
- 详细说明见 `README.md`，Agent 规则见 `AGENTS.md`。
