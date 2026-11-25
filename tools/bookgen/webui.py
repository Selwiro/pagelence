"""Local WebUI: a thin, stdlib-only HTTP shell over the bookgen core.

Binds 127.0.0.1 only. Every API request needs the per-process token embedded in
the page, so another site cannot drive the local service. The API key is stored
by config.py (0600) and never returned.

Routes are intentionally small JSON endpoints; the page in `web/` is plain
HTML/CSS/JS, in line with the rest of the project.
"""

from __future__ import annotations

import base64
import json
import secrets
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .builder import build_book, build_manifest, gap_report, validate_book
from .config import ProviderConfig, load_config, save_config
from .creator import create_project
from .draft import GrammarLibrary, apply_drafts, load_grammar, unit_gaps, validate_draft
from .levels import UNIT_TARGET_WORDS
from .llm import ProviderError, chat_json
from .packager import pack as pack_package
from .paths import sha256_of
from .project import CATEGORIES, Project
from .refs import Dictionary
from .worksheet import make_worksheet

STATIC = Path(__file__).parent / "web"
MAX_BODY = 32 * 1024 * 1024
LICENSE_TYPES = ["public-domain", "permission", "original", "personal-use", "custom"]


class Workspace:
    def __init__(self, base: Path | str):
        self.base = Path(base).expanduser().resolve()
        self.base.mkdir(parents=True, exist_ok=True)

    def list(self) -> list[dict]:
        items = []
        for path in sorted(self.base.iterdir()):
            if not (path / "meta.json").is_file():
                continue
            try:
                meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            items.append({
                "name": path.name,
                "bookId": meta.get("id"),
                "title": meta.get("title"),
                "level": meta.get("level"),
                "contentStatus": meta.get("contentStatus"),
                "wordCount": meta.get("wordCount"),
            })
        return items

    def _path(self, name: str) -> Path:
        name = (name or "").strip()
        if not name or name in {".", ".."} or "/" in name or "\\" in name:
            raise ValueError("invalid project name")
        path = (self.base / name).resolve()
        if path != self.base and self.base not in path.parents:
            raise ValueError("project escapes the workspace")
        return path

    def get(self, name: str) -> Project:
        return Project(self._path(name))

    def create_path(self, name: str) -> Path:
        return self._path(name)


class GenerationJob(threading.Thread):
    def __init__(self, workspace: Workspace, project_name: str, provider: ProviderConfig,
                 mode: str = "gaps", unit_ids: list[str] | None = None):
        super().__init__(daemon=True)
        self.workspace = workspace
        self.project_name = project_name
        self.provider = provider
        self.mode = mode
        self.unit_ids = unit_ids
        self.cancel_event = threading.Event()
        self.lock = threading.Lock()
        self.state = "queued"
        self.total = 0
        self.done = 0
        self.failed = 0
        self.current = ""
        self.errors: list[dict] = []
        self.started = time.time()
        self.finished: float | None = None
        self.result: dict | None = None

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "state": self.state,
                "total": self.total,
                "done": self.done,
                "failed": self.failed,
                "current": self.current,
                "errors": self.errors[-20:],
                "startedAt": self.started,
                "finishedAt": self.finished,
                "result": self.result,
            }

    def cancel(self) -> None:
        self.cancel_event.set()

    def _set(self, **fields) -> None:
        with self.lock:
            for key, value in fields.items():
                setattr(self, key, value)

    def _fail(self, unit_id: str, errors: list[dict]) -> None:
        with self.lock:
            self.failed += 1
            self.errors.append({"unitId": unit_id, "errors": errors})

    def run(self) -> None:
        self._set(state="running")
        try:
            project = self.workspace.get(self.project_name)
            grammar = load_grammar()
            dictionary = Dictionary()
            report = gap_report(project, grammar)
            pending = [unit["id"] for unit in report["units"] if unit["gaps"]]
            if self.mode == "all":
                pending = [unit.id for unit in project.units()]
            if self.unit_ids:
                pending = list(self.unit_ids)
            self._set(total=len(pending))

            for unit_id in pending:
                if self.cancel_event.is_set():
                    self._set(state="cancelled", finished=time.time())
                    return
                self._set(current=unit_id)
                unit = project.unit(unit_id)
                sheet = make_worksheet(project, unit, grammar, dictionary)
                prompt = sheet["prompt"]
                payload = None
                last_errors: list[dict] = []
                for _ in range(2):
                    try:
                        draft = chat_json(prompt, self.provider)
                    except ProviderError as error:
                        last_errors = [{"code": "PROVIDER", "message": str(error)}]
                        break
                    payload, last_errors, _warnings = validate_draft(unit, draft, grammar)
                    if not last_errors:
                        break
                    prompt += (
                        "\n\n上一次输出有以下错误，请修正后重新输出完整 JSON：\n"
                        + json.dumps(last_errors, ensure_ascii=False)
                    )
                if payload is not None and not last_errors:
                    project.save_unit(unit_id, payload)
                    self._set(done=self.done + 1)
                else:
                    self._fail(unit_id, last_errors)
                if self.state == "cancelled":
                    return

            self._set(current="")
            book, manifest, errors = _rebuild(project, grammar)
            result = {"contentStatus": manifest.get("contentStatus") if manifest else None}
            if not errors and manifest and manifest.get("contentStatus") == "complete":
                package = pack_package(project, book, manifest)
                result.update(package)
            self._set(result=result, state="done" if not self.failed else "done-with-errors", finished=time.time())
        except Exception as error:  # keep the job observable instead of dying silently
            self._set(state="error", result={"error": str(error)}, finished=time.time())


def _rebuild(project: Project, grammar: GrammarLibrary):
    try:
        book = build_book(project, grammar)
    except ValueError as error:
        return None, None, [str(error)]
    manifest = build_manifest(project, book)
    errors, _warnings = validate_book(book, manifest, project.load_meta(), grammar)
    return book, manifest, errors


CC_LICENSES = {
    "CC-BY-4.0": ("Creative Commons Attribution 4.0", "https://creativecommons.org/licenses/by/4.0/"),
    "CC-BY-SA-4.0": ("Creative Commons Attribution-ShareAlike 4.0", "https://creativecommons.org/licenses/by-sa/4.0/"),
    "CC-BY-NC-SA-4.0": ("Creative Commons Attribution-NonCommercial-ShareAlike 4.0", "https://creativecommons.org/licenses/by-nc-sa/4.0/"),
}
SCOPE = "句译、导读、测验、提示、语法解析、长难句解析与版面"


def _source_license(payload: dict) -> dict:
    kind = str(payload.get("sourceType") or payload.get("licenseType") or "").strip()
    if kind not in LICENSE_TYPES:
        raise ValueError("请选择正文权利")
    if kind == "custom":
        note = str(payload.get("sourceNote") or payload.get("licenseNote") or "").strip()
        if not note:
            raise ValueError("自定义原书许可必须写一段说明")
        source = {"type": "custom", "name": str(payload.get("sourceCustomName") or "自定义").strip(), "note": note}
        if payload.get("sourceUrl"):
            source["url"] = str(payload["sourceUrl"]).strip()
        return source

    source = {"type": kind}
    if kind == "public-domain":
        raw = payload.get("sourceRegions") or payload.get("publicDomain") or ""
        regions = [region.strip().upper() for region in str(raw).split(",") if region.strip()]
        if not regions:
            raise ValueError("公版书要填写公版地区，例如 CN,US")
        source["publicDomain"] = regions
    if kind in {"permission", "personal-use"}:
        note = str(payload.get("sourceNote") or payload.get("licenseNote") or "").strip()
        if not note:
            raise ValueError("permission / personal-use 必须填写许可说明")
        source["note"] = note
    elif payload.get("sourceNote") or payload.get("licenseNote"):
        source["note"] = str(payload.get("sourceNote") or payload["licenseNote"]).strip()
    if payload.get("sourceUrl"):
        source["url"] = str(payload["sourceUrl"]).strip()
    return source


def _creator_license(payload: dict) -> dict:
    kind = str(payload.get("creatorLicense") or "CC-BY-SA-4.0")
    if kind in CC_LICENSES:
        name, url = CC_LICENSES[kind]
        return {"type": kind, "name": name, "url": url, "scope": SCOPE}
    if kind == "all-rights-reserved":
        return {
            "type": kind,
            "name": str(payload.get("creatorLicenseName") or "保留所有权利"),
            "text": "保留所有权利。除法律允许的情形外，未经制作者许可不得复制、分发或改编。",
            "scope": SCOPE,
        }
    if kind == "custom":
        name = str(payload.get("creatorLicenseName") or "").strip()
        note = str(payload.get("creatorLicenseText") or "").strip()
        if not name or not note:
            raise ValueError("自定义书籍包许可要填写名称与条款")
        return {"type": "custom", "name": name, "text": note, "scope": SCOPE}
    raise ValueError(f"unknown creator licence {kind!r}")


def _licenses(payload: dict) -> dict:
    return {"source": _source_license(payload), "creator": _creator_license(payload)}


def _book_source(payload: dict) -> dict:
    source = {
        "publisher": str(payload.get("sourcePublisher") or "用户自备文本"),
        "note": str(payload.get("bookSourceNote") or "由 bookgen WebUI 创建。"),
    }
    url = str(payload.get("bookSourceUrl") or "").strip()
    if url:
        source["url"] = url
    return source


class BookgenApp:
    def __init__(self, workspace: Workspace, config_path: Path | None = None):
        self.workspace = workspace
        self.config_path = config_path
        self.token = secrets.token_urlsafe(18)
        self.job: GenerationJob | None = None
        self.job_lock = threading.Lock()
        from . import lookup

        lookup.set_proxy(self.config().proxy)

    def config(self) -> ProviderConfig:
        return load_config(self.config_path)

    def start_job(self, project: str, base_url: str | None, model: str | None,
                  api_key: str | None, mode: str, unit: str | None = None) -> GenerationJob:
        with self.job_lock:
            if self.job and self.job.is_alive():
                raise ValueError("已有生成任务在跑，先等它结束或取消")
            config = self.config()
            if base_url is not None:
                config.base_url = base_url.strip() or config.base_url
            if model is not None:
                config.model = model.strip() or config.model
            if api_key:
                config.api_key = api_key.strip()
            ok, message = config.usable()
            if not ok:
                raise ValueError(message)
            save_config(config, self.config_path)
            job = GenerationJob(self.workspace, project, config, mode=mode, unit_ids=[unit] if unit else None)
            self.job = job
            job.start()
            return job


def _json_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def make_handler(app: BookgenApp):
    class Handler(BaseHTTPRequestHandler):
        server_version = "bookgen-web/0.1"

        def log_message(self, *_args):  # keep the terminal quiet
            return

        # ---- helpers -------------------------------------------------

        def _send(self, body: bytes, status: int = 200, content_type: str = "application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, value, status: int = 200):
            self._send(_json_bytes(value), status)

        def _error(self, message: str, status: int = 400):
            self._json({"ok": False, "error": message}, status)

        def _authorized(self) -> bool:
            token = self.headers.get("X-Bookgen-Token")
            if not token:
                token = (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
            return token == app.token

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            if length > MAX_BODY:
                raise ValueError("请求内容过大")
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _project(self, payload: dict) -> Project:
            return app.workspace.get(str(payload.get("project") or ""))

        def _guard(self, fn):
            try:
                return fn()
            except (ValueError, KeyError, OSError, RuntimeError) as error:
                self._error(str(error), 400)
            except Exception as error:  # pragma: no cover - last resort
                self._error(f"内部错误：{error}", 500)

        # ---- static --------------------------------------------------

        def _static(self, name: str) -> bool:
            path = (STATIC / name).resolve()
            if STATIC.resolve() not in path.parents or not path.is_file():
                return False
            content_type = {
                ".html": "text/html; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
            }.get(path.suffix, "application/octet-stream")
            body = path.read_bytes()
            if path.suffix == ".html":
                body = body.replace(b"__TOKEN__", app.token.encode("ascii"))
            self._send(body, 200, content_type)
            return True

        # ---- routes --------------------------------------------------

        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/":
                if not self._static("index.html"):
                    self._error("WebUI 文件缺失", 500)
                return
            if parsed.path in {"/app.js", "/style.css"}:
                self._static(parsed.path.lstrip("/"))
                return
            if not parsed.path.startswith("/api/"):
                self._error("not found", 404)
                return
            if not self._authorized():
                self._error("unauthorized", 401)
                return
            query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
            self._guard(lambda: self._api_get(parsed.path, query))

        def do_POST(self):  # noqa: N802
            if not self.path.startswith("/api/"):
                self._error("not found", 404)
                return
            if not self._authorized():
                self._error("unauthorized", 401)
                return
            self._guard(lambda: self._api_post(urlparse(self.path).path, self._body()))

        # ---- GET API -------------------------------------------------

        def _api_get(self, path: str, query: dict):
            if path == "/api/bootstrap":
                self._json({
                    "workspace": str(app.workspace.base),
                    "projects": app.workspace.list(),
                    "config": app.config().public(),
                    "levels": UNIT_TARGET_WORDS,
                    "categories": CATEGORIES,
                    "licenseTypes": LICENSE_TYPES,
                })
                return
            if path == "/api/config":
                self._json(app.config().public())
                return
            if path == "/api/projects":
                self._json({"projects": app.workspace.list()})
                return
            if path == "/api/job":
                job = app.job
                self._json(job.snapshot() if job else {"state": "idle"})
                return
            if path == "/api/project":
                project = app.workspace.get(query.get("project", ""))
                if not project.exists:
                    self._error("项目不存在", 404)
                    return
                meta = project.load_meta()
                report = gap_report(project, load_grammar())
                package = project.dist_dir / f"{meta['id']}.pagelence"
                self._json({
                    "project": project.root.name,
                    "bookId": meta["id"],
                    "title": meta["title"],
                    "author": meta["author"],
                    "level": meta["level"],
                    "contentStatus": meta.get("contentStatus"),
                    "contentMode": meta.get("contentMode") or "complete",
                    "wordCount": meta.get("wordCount"),
                    "completeUnits": report["completeUnits"],
                    "totalUnits": report["totalUnits"],
                    "gaps": [unit for unit in report["units"] if unit["gaps"]],
                    "package": {
                        "exists": package.is_file(),
                        "sizeBytes": package.stat().st_size if package.is_file() else 0,
                    },
                })
                return
            if path == "/api/structure":
                project = app.workspace.get(query.get("project", ""))
                units = project.units()
                chapters = project.load_chapters()
                overlays = project.overlays()
                grammar = load_grammar()
                self._json({
                    "chapters": [
                        {
                            "number": chapter["number"],
                            "title": chapter["title"],
                            "paragraphs": len(chapter["paragraphs"]),
                            "units": [
                                {
                                    "id": unit.id,
                                    "words": unit.words,
                                    "sentences": len(unit.sentences),
                                    "gaps": unit_gaps(unit, overlays.get(unit.id, {}), grammar)
                                }
                                for unit in units if unit.chapter_number == chapter["number"]
                            ],
                        }
                        for chapter in chapters
                    ]
                })
                return
            if path == "/api/unit":
                project = app.workspace.get(query.get("project", ""))
                unit = project.unit(query.get("unit", ""))
                sheet = make_worksheet(project, unit, load_grammar(), Dictionary())
                sheet.pop("prompt", None)
                self._json(sheet)
                return
            if path == "/api/lookup":
                from .lookup import search_public_domain

                query = query.get("q", "")
                self._json({"ok": True, "results": search_public_domain(query)})
                return
            if path == "/api/search":
                from .sources import search_all

                self._json({"ok": True, **search_all(query.get("q", ""), query.get("source", "all"))})
                return
            if path == "/api/metadata":
                from .lookup import search_metadata

                self._json({"ok": True, "results": search_metadata(query.get("q", ""))})
                return
            if path == "/api/lint":
                from .lint import lint_project

                project = app.workspace.get(query.get("project", ""))
                self._json(lint_project(project))
                return
            if path == "/api/download":
                project = app.workspace.get(query.get("project", ""))
                meta = project.load_meta()
                package = project.dist_dir / f"{meta['id']}.pagelence"
                if not package.is_file():
                    self._error("还没有打包", 404)
                    return
                self._send(package.read_bytes(), 200, "application/octet-stream")
                return
            self._error("not found", 404)

        # ---- POST API ------------------------------------------------

        def _api_post(self, path: str, payload: dict):
            if path == "/api/config":
                config = app.config()
                config.base_url = str(payload.get("baseUrl") or config.base_url).strip()
                config.model = str(payload.get("model") or config.model).strip()
                if payload.get("apiKey"):
                    config.api_key = str(payload["apiKey"]).strip()
                if payload.get("clearKey"):
                    config.api_key = ""
                if payload.get("proxy") is not None:
                    config.proxy = str(payload.get("proxy") or "").strip()
                save_config(config, app.config_path)
                from . import lookup

                lookup.set_proxy(config.proxy)
                self._json({"ok": True, "config": config.public()})
                return
            if path == "/api/init":
                text = str(payload.get("text") or "")
                chapters = None
                input_sha = None
                input_name = str(payload.get("inputName") or "pasted text")
                title_en = str(payload.get("titleEn") or "")
                author = str(payload.get("author") or "Unknown")
                epub = str(payload.get("epubBase64") or "")
                if epub:
                    from .epub import extract_chapters

                    data = base64.b64decode(epub.split(",", 1)[-1])
                    with tempfile.NamedTemporaryFile(suffix=".epub", delete=False) as handle:
                        handle.write(data)
                        temp_path = Path(handle.name)
                    try:
                        chapters, epub_meta = extract_chapters(temp_path)
                    finally:
                        temp_path.unlink(missing_ok=True)
                    input_sha = sha256_of(data)
                    input_name = "epub upload"
                    title_en = title_en or epub_meta.get("title") or ""
                    author = epub_meta.get("author") if author == "Unknown" else author
                if not text and chapters is None:
                    raise ValueError("请粘贴文本或选择 EPUB")
                result = create_project(
                    app.workspace.create_path(str(payload.get("project") or "book")),
                    text,
                    title_en=title_en,
                    title_zh=str(payload.get("titleZh") or ""),
                    author=author or "Unknown",
                    creator=str(payload.get("creator") or "Pagelence user"),
                    level=str(payload.get("level") or "B1"),
                    licenses=_licenses(payload),
                    category=str(payload.get("category") or "other"),
                    source=_book_source(payload),
                    description_zh=str(payload.get("descriptionZh") or ""),
                    description_en=str(payload.get("descriptionEn") or ""),
                    input_name=input_name,
                    chapters=chapters,
                    input_sha256=input_sha,
                    content_mode=str(payload.get("contentMode") or "complete"),
                )
                self._json(result)
                return
            if path == "/api/import-source":
                from .sources import fetch_source

                item = payload.get("item") or {}
                result = fetch_source(item)
                self._json({"ok": True, "item": item, **result})
                return
            if path == "/api/level":
                from .assessment import assess_level
                from .readability import LEVELS, prompt_for

                text = str(payload.get("text") or "")
                if not text and payload.get("epubBase64"):
                    from .epub import extract_chapters

                    data = base64.b64decode(str(payload["epubBase64"]).split(",", 1)[-1])
                    with tempfile.NamedTemporaryFile(suffix=".epub", delete=False) as handle:
                        handle.write(data)
                        temp_path = Path(handle.name)
                    try:
                        chapters, _meta = extract_chapters(temp_path)
                    finally:
                        temp_path.unlink(missing_ok=True)
                    text = "\n\n".join(paragraph for chapter in chapters for paragraph in chapter["paragraphs"])
                assessment = assess_level(
                    text,
                    lexile=payload.get("lexile"),
                    atos=payload.get("atos"),
                    cefr_label=payload.get("cefrLabel"),
                    grade=payload.get("grade"),
                )
                result = {
                    "level": assessment["suggested"],
                    "reason": assessment["note"],
                    "source": assessment["source"],
                    "confidence": assessment["confidence"],
                    "signals": assessment["signals"],
                    "stats": assessment["stats"],
                }
                if payload.get("useAI"):
                    provider = app.config()
                    ok, message = provider.usable()
                    if ok:
                        try:
                            answer = chat_json(prompt_for(text), provider, timeout=120)
                            level = str(answer.get("level") or "").upper()
                            if level in LEVELS:
                                result = {
                                    "level": level,
                                    "reason": str(answer.get("reason") or "AI 判定"),
                                    "source": "ai",
                                    "stats": result["stats"],
                                }
                            else:
                                result["note"] = "AI 返回的等级不合法，已用本地评估"
                        except ProviderError as error:
                            result["note"] = f"AI 判定失败，已用本地评估：{error}"
                    else:
                        result["note"] = f"未配置可用的 API，已用本地评估（{message}）"
                self._json({"ok": True, **result})
                return
            if path == "/api/generate":
                project = str(payload.get("project") or "")
                app.workspace.get(project)  # validate name
                job = app.start_job(
                    project,
                    payload.get("baseUrl"),
                    payload.get("model"),
                    payload.get("apiKey"),
                    str(payload.get("mode") or "gaps"),
                    payload.get("unit"),
                )
                self._json({"ok": True, "job": job.snapshot()})
                return
            if path == "/api/job/cancel":
                if app.job:
                    app.job.cancel()
                self._json({"ok": True})
                return
            if path == "/api/unit":
                project = app.workspace.get(str(payload.get("project") or ""))
                unit = project.unit(str(payload.get("unit") or ""))
                draft = payload.get("draft") or {}
                draft["unitId"] = unit.id
                grammar = load_grammar()
                result, errors, warnings = validate_draft(unit, draft, grammar)
                if errors:
                    self._json({"ok": False, "errors": errors, "warnings": warnings}, 400)
                    return
                project.save_unit(unit.id, result)
                self._json({
                    "ok": True,
                    "warnings": warnings,
                    "gaps": unit_gaps(unit, result, grammar),
                })
                return
            if path == "/api/fetch":
                from .lookup import fetch_public_domain

                with tempfile.TemporaryDirectory() as folder:
                    target = Path(folder) / "book.txt"
                    result = fetch_public_domain(int(payload.get("gutenbergId")), target)
                    result["text"] = target.read_text(encoding="utf-8", errors="replace")
                self._json({"ok": True, **result})
                return
            if path == "/api/apply":
                project = app.workspace.get(str(payload.get("project") or ""))
                grammar = load_grammar()
                drafts = project.read_drafts()
                result = apply_drafts(project, drafts, grammar)
                self._json(result, 200 if not result["errors"] else 400)
                return
            if path == "/api/share":
                from .share import share

                project = app.workspace.get(str(payload.get("project") or ""))
                result = share(
                    project,
                    project.dist_dir / "share",
                    url_base=str(payload.get("urlBase") or ""),
                    allow_permission=bool(payload.get("allowPermission")),
                    min_status=str(payload.get("minStatus") or "complete"),
                )
                self._json(result)
                return
            if path == "/api/pack":
                project = app.workspace.get(str(payload.get("project") or ""))
                grammar = load_grammar()
                book, manifest, errors = _rebuild(project, grammar)
                if errors or not book or not manifest:
                    self._json({"ok": False, "errors": errors}, 400)
                    return
                minimum = str(payload.get("minStatus") or "complete")
                order = {"readable": 0, "skeleton": 0, "sample": 1, "complete": 2}
                if order.get(manifest["contentStatus"], 0) < order.get(minimum, 2):
                    self._json({
                        "ok": False,
                        "error": f"contentStatus {manifest['contentStatus']} 低于 {minimum}",
                        "gaps": gap_report(project, grammar),
                    }, 400)
                    return
                package = pack_package(project, book, manifest)
                self._json({"ok": True, **package, "contentStatus": manifest["contentStatus"]})
                return
            self._error("not found", 404)

    return Handler


def start_server(workspace: Path | str, host: str = "127.0.0.1", port: int = 8765,
                 config_path: Path | None = None) -> tuple[ThreadingHTTPServer, BookgenApp, threading.Thread]:
    app = BookgenApp(Workspace(workspace), config_path=config_path)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, app, thread


def serve(workspace: Path | str, host: str = "127.0.0.1", port: int = 8765,
          config_path: Path | None = None, open_browser: bool = True) -> int:
    httpd, app, thread = start_server(workspace, host, port, config_path)
    actual = httpd.server_address[1]
    url = f"http://{host}:{actual}/"
    print(f"bookgen WebUI: {url}")
    print(f"workspace: {app.workspace.base}")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        while thread.is_alive():
            thread.join(1)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
        httpd.server_close()
    return 0
