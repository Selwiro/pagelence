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

macOS 也可以双击 `start.command`。浏览器打开 <http://127.0.0.1:8765>。导入页可以：

- 粘贴文本，或选择 `.txt` / `.md` / `.epub`；
- 只填书名时，用「只有书名？先查公版」查 Project Gutenberg；
- 建好工程后到「打包」页，最低完整度选 `readable`，直接生成 `.pagelence`。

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

## 边界

- 只支持英文正文（与 App 一致）；EPUB 只取文字。
- `personal-use` 的包只能自己读，不能分享；`share` 会拒绝。
- 生成内容需要模型接口；可读包不需要。
- 查公版若报证书错误：工具会自动改用系统 CA（macOS 的 `/etc/ssl/cert.pem`），
  仍失败时设置 `SSL_CERT_FILE`，或运行 Python 目录里的 `Install Certificates.command`。
- 详细说明见 `README.md`，Agent 规则见 `AGENTS.md`。
