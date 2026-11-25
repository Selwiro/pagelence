# 先试这个

这个文件夹是自带数据、不依赖仓库的 bookgen。先确认环境，再用三种方式之一试。

## 0. 检查环境

```sh
./bookgen doctor
```

应看到 `grammarPoints: 256` 与 `dictionaryEntries: 38292`。Windows 用 `python bookgen doctor`。

## 1. 最快的试法：网页版

```sh
./bookgen serve
```

macOS 也可以双击 `start.command`。浏览器打开 <http://127.0.0.1:8765>。页面顶部是模型接口与代理（只做可读包可留空）；
导入页是五步引导：

1. **选类型**：公版书 / 非公版出版物 / 非出版物。
2. **选来源**：
   - 公版书：搜索 Gutenberg、Internet Archive、Standard Ebooks、维基文库；Gutenberg、
     Internet Archive 与维基文库可直接取正文，Standard Ebooks 需打开页面手动下载 EPUB 再上传。
   - 非公版出版物：只上传你自备的 EPUB，不从网络取正文；可查 OpenLibrary 补书目。
   - 非出版物：上传 TXT / Markdown / EPUB，信息自己填。
3. **书目**：书名、作者、分类、简介。
4. **权利与等级**：制作者、书籍包许可（CC / 保留所有权利 / 自定义）、原书权利
   （公版地区 / 已获授权 / 自用 / 原创 / 自定义）、等级（可自动评估或手选）。
5. **创建**。选「只要能读」会直接打包并跳到打包页；选「完整版」则到「生成」页补内容。

不填 API key 也能用「可读包」；要句译、导读、测验、语法，才需要 API（OpenAI-compatible，
或本地 Ollama）。

## 2. 命令行试法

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

在页面顶部的「代理」里填 HTTP 代理（例如 `http://127.0.0.1:7890`），保存后再搜索。
Gutenberg 不可达时用 Internet Archive 的对应条目；OpenLibrary 不可达时书目查询会自动回退
Wikidata。

## 边界

- 只支持英文正文（与 App 一致）；EPUB 只取文字。
- `personal-use` 的包只能自己读，不能分享；`share` 会拒绝。
- 生成内容需要模型接口；可读包不需要。
- 查公版若报证书错误：工具会自动改用系统 CA（macOS 的 `/etc/ssl/cert.pem`），
  仍失败时设置 `SSL_CERT_FILE`，或运行 Python 目录里的 `Install Certificates.command`。
- 详细说明见 `README.md`，Agent 规则见 `AGENTS.md`。
