"""WebUI route tests, including a fake provider for the generation loop."""

from __future__ import annotations

import base64
import io
import json
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen import webui  # noqa: E402
from bookgen.config import ProviderConfig  # noqa: E402
from bookgen.creator import create_project  # noqa: E402
from bookgen.project import Project  # noqa: E402

TEXT = """CHAPTER I. THE PIER

The harbour was dark when Mira reached the pier. She carried a lamp and a notebook. A thin mist covered the water beyond the wall. She wrote down the time and the wind.

A man in a grey coat waited at the end. He asked if the lighthouse was open. Mira said it had been open all night.
"""


def fake_chat(prompt: str, _config: ProviderConfig, timeout: int = 180) -> dict:
    data = json.loads(prompt.split("下面是本单元数据：", 1)[1])
    first = data["sentences"][0]["text"]
    return {
        "unitId": data["unitId"],
        "title": {"zh": "码头上的陌生人", "en": "The Stranger on the Pier"},
        "introduction": {
            "zh": "天还没亮，米拉就带着小灯来到码头。尽头站着一个穿灰大衣的陌生人。他为什么在这个时候等在这里？",
            "en": "Before dawn Mira comes to the pier with her lamp. A stranger in a grey coat is waiting at the end. Why is he here at this hour?",
        },
        "sentences": [{"i": item["i"], "zh": f"第 {item['i']} 句译文。"} for item in data["sentences"]],
        "hints": [],
        "quiz": [
            {"question": "Where does Mira go?", "options": ["The pier.", "The town.", "The hill."], "answer": 0, "sentence": 1, "feedback": {"zh": "第一句说她来到码头。"}},
            {"question": "Who waits at the end?", "options": ["A fisherman.", "A stranger.", "A child."], "answer": 1, "sentence": 5, "feedback": {"zh": "第五句说尽头站着一个陌生人。"}},
        ],
        "grammar": {"excerpt": first, "pointIds": [data["grammarCandidates"][0]["id"]], "focus": "看这句的主语和动作。"},
    }


class WebUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.config_path = Path(cls.tmp.name) / "config.json"
        cls.httpd, cls.app, cls.thread = webui.start_server(
            Path(cls.tmp.name) / "books", port=0, config_path=cls.config_path
        )
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def request(self, path: str, method: str = "GET", body: dict | None = None, token: str | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"X-Bookgen-Token": token if token is not None else self.app.token, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def test_01_static_page_has_token(self):
        status, body = self.request("/", token="")
        self.assertEqual(status, 200)
        self.assertIn(self.app.token.encode(), body)
        status, body = self.request("/app.js", token="")
        self.assertEqual(status, 200)
        self.assertIn(b"bookgen-token", body)

    def test_02_unauthorized_api(self):
        status, _ = self.request("/api/bootstrap", token="wrong")
        self.assertEqual(status, 401)

    def test_03_init_and_structure(self):
        status, body = self.request("/api/init", "POST", {
            "project": "harbour", "text": TEXT,
            "titleEn": "The Harbour Light", "titleZh": "港灯",
            "author": "Tester", "creator": "Tester", "level": "A2",
            "category": "other", "licenseType": "personal-use",
            "licenseNote": "自备文本，仅限个人使用。",
        })
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["units"], 1)
        status, body = self.request("/api/structure?project=harbour")
        self.assertEqual(status, 200)
        structure = json.loads(body)
        self.assertEqual(len(structure["chapters"]), 1)
        self.assertEqual(len(structure["chapters"][0]["units"]), 1)

    def test_04_config_never_returns_key(self):
        status, body = self.request("/api/config", "POST", {
            "baseUrl": "https://example.invalid/v1", "model": "test-model", "apiKey": "secret-key",
        })
        self.assertEqual(status, 200)
        self.assertNotIn("secret-key", body.decode())
        status, body = self.request("/api/config")
        self.assertEqual(json.loads(body), {"baseUrl": "https://example.invalid/v1", "model": "test-model", "hasKey": True, "proxy": ""})
        mode = oct(self.config_path.stat().st_mode & 0o777)
        self.assertEqual(mode, "0o600")

    def test_08_wizard_markup(self):
        status, body = self.request("/", token="")
        self.assertEqual(status, 200)
        for kind in (b'data-kind="publication"', b'data-kind="nonpublication"'):
            self.assertIn(kind, body)
        self.assertNotIn(b'data-kind="public-domain"', body)
        self.assertIn(b'id="wizFile"', body)
        self.assertIn(b'name="contentMode"', body)
        for panel in (b'data-panel="type"', b'data-panel="source"', b'data-panel="meta"',
                      b'data-panel="rights"', b'data-panel="finish"'):
            self.assertIn(panel, body)

    def test_09_level_and_creator_licence(self):
        status, body = self.request("/api/level", "POST", {"text": "Tom is a boy. He has a dog."})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["level"], "A1")
        status, body = self.request("/api/init", "POST", {
            "project": "rights", "text": TEXT,
            "titleEn": "Rights Book", "titleZh": "权利测试", "author": "Tester",
            "creator": "Tester", "level": "A2", "category": "other",
            "sourceType": "personal-use", "sourceNote": "自备文本，仅限个人使用。",
            "creatorLicense": "all-rights-reserved", "creatorLicenseName": "保留所有权利",
        })
        self.assertEqual(status, 200, body)
        meta = json.loads((Path(self.tmp.name) / "books" / "rights" / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["licenses"]["creator"]["type"], "all-rights-reserved")

    def test_06_epub_upload(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
            archive.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
</rootfiles></container>""")
            archive.writestr("OEBPS/content.opf", """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>Epub Book</dc:title><dc:creator>Epub Author</dc:creator><dc:language>en</dc:language></metadata>
<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="c1"/></spine></package>""")
            archive.writestr("OEBPS/c1.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml"><body>
<h1>One</h1><p>The harbour was dark. Mira carried a lamp.</p><p>She wrote down the time.</p></body></html>""")
        encoded = "data:application/epub+zip;base64," + base64.b64encode(buffer.getvalue()).decode()
        status, body = self.request("/api/init", "POST", {
            "project": "epubbook", "epubBase64": encoded,
            "titleEn": "", "titleZh": "电子书", "author": "Unknown", "creator": "Tester",
            "level": "A2", "category": "other", "licenseType": "personal-use",
            "licenseNote": "自备文本，仅限个人使用。",
        })
        self.assertEqual(status, 200, body)
        self.assertGreaterEqual(json.loads(body)["units"], 1)
        meta = json.loads((Path(self.tmp.name) / "books" / "epubbook" / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["title"]["en"], "Epub Book")
        self.assertEqual(meta["author"], "Epub Author")

    def test_07_lookup_route(self):
        from bookgen import lookup

        original = lookup.search_public_domain
        lookup.search_public_domain = lambda query: [{"id": 11, "title": "Alice", "authors": ["Carroll"], "license": {"type": "public-domain"}}]
        try:
            status, body = self.request("/api/lookup?q=alice")
        finally:
            lookup.search_public_domain = original
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["results"][0]["id"], 11)

    def test_05_generate_and_pack(self):
        original = webui.chat_json
        webui.chat_json = fake_chat
        try:
            status, body = self.request("/api/generate", "POST", {
                "project": "harbour", "mode": "gaps",
                "baseUrl": "http://127.0.0.1:9/v1", "model": "fake", "apiKey": "",
            })
            self.assertEqual(status, 200, body)
            for _ in range(50):
                status, body = self.request("/api/job")
                job = json.loads(body)
                if job["state"] not in {"queued", "running"}:
                    break
                time.sleep(0.05)
            self.assertEqual(job["state"], "done", job)
            self.assertEqual(job["done"], 1)
            self.assertEqual(job["failed"], 0)
        finally:
            webui.chat_json = original

        status, body = self.request("/api/project?project=harbour")
        project = json.loads(body)
        self.assertEqual(project["contentStatus"], "complete")

        status, body = self.request("/api/pack", "POST", {"project": "harbour", "minStatus": "complete"})
        self.assertEqual(status, 200, body)
        result = json.loads(body)
        self.assertTrue(result["ok"])
        self.assertGreater(result["sizeBytes"], 0)

        status, package = self.request(f"/api/download?project=harbour&token={self.app.token}", token="")
        self.assertEqual(status, 200)
        self.assertGreater(len(package), 0)


class JobStatusTest(unittest.TestCase):
    LICENSES = {
        "source": {"type": "personal-use", "note": "自备文本，仅限个人使用。"},
        "creator": {"type": "CC-BY-SA-4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"},
    }

    def project(self, root: Path) -> Project:
        create_project(
            root, TEXT, title_en="Status", title_zh="状态", author="Tester",
            creator="Tester", level="A2", licenses=self.LICENSES, target_words=250,
            content_date="2026-11-25",
        )
        return Project(root)

    def job(self, workspace, name, chat):
        config = ProviderConfig(base_url="http://127.0.0.1:9/v1", model="fake")
        original = webui.chat_json
        webui.chat_json = chat
        try:
            job = webui.GenerationJob(workspace, name, config, mode="gaps")
            job.run()
        finally:
            webui.chat_json = original
        return job

    def test_partial_model_answer_reports_gaps_not_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "books"
            self.project(root / "partial")
            workspace = webui.Workspace(root)

            def partial(prompt, _config, timeout: int = 180) -> dict:
                data = json.loads(prompt.split("下面是本单元数据：", 1)[1])
                return {"unitId": data["unitId"], "sentences": [{"i": 1, "zh": "只有第一句。"}]}

            job = self.job(workspace, "partial", partial)
            self.assertEqual(job.state, "done-with-gaps")
            self.assertGreater(job.result["remaining"], 0)
            self.assertFalse(job.result["packaged"])
            self.assertEqual(job.done, 1)

    def test_cancel_discards_the_current_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "books"
            project = self.project(root / "cancel")
            workspace = webui.Workspace(root)

            def cancel(prompt, _config, timeout: int = 180) -> dict:
                data = json.loads(prompt.split("下面是本单元数据：", 1)[1])
                job.cancel()
                return {"unitId": data["unitId"], "sentences": [{"i": 1, "zh": "取消前的结果。"}]}

            job = webui.GenerationJob(
                workspace, "cancel", ProviderConfig(base_url="http://127.0.0.1:9/v1", model="fake"),
                mode="gaps",
            )
            original = webui.chat_json
            webui.chat_json = cancel
            try:
                job.run()
            finally:
                webui.chat_json = original
            self.assertEqual(job.state, "cancelled")
            self.assertEqual(project.overlays(), {})
            self.assertEqual(job.done, 0)


class NoKeyTest(unittest.TestCase):
    def test_generate_without_key_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            httpd, app, _ = webui.start_server(Path(tmp) / "books", port=0, config_path=Path(tmp) / "cfg.json")
            try:
                port = httpd.server_address[1]
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/generate",
                    data=json.dumps({"project": "x", "baseUrl": "https://api.example.com/v1", "model": "m"}).encode(),
                    method="POST",
                    headers={"X-Bookgen-Token": app.token, "Content-Type": "application/json"},
                )
                with self.assertRaises(urllib.error.HTTPError) as context:
                    urllib.request.urlopen(request)
                self.assertEqual(context.exception.code, 400)
                self.assertIn("API key", context.exception.read().decode("utf-8"))
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
