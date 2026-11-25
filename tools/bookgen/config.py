"""Local provider settings for the WebUI.

The API key never enters a book package, a log line or an API response; it lives
in `~/.pagelence/config.json` with mode 0600. The WebUI may run entirely against
a local Ollama endpoint, in which case no key is needed.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

CONFIG_DIR = Path.home() / ".pagelence"
CONFIG_PATH = CONFIG_DIR / "config.json"


@dataclass
class ProviderConfig:
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    api_key: str = ""
    proxy: str = ""

    def is_local(self) -> bool:
        host = (urlparse(self.base_url).hostname or "").lower()
        return host in {"127.0.0.1", "localhost", "::1"}

    def usable(self) -> tuple[bool, str]:
        if not self.base_url.startswith(("http://", "https://")):
            return False, "base URL 必须是 http(s) 地址"
        if not self.model.strip():
            return False, "请填写模型名"
        if not self.api_key.strip() and not self.is_local():
            return False, "缺少 API key；本地 Ollama 可以不填"
        return True, ""

    def public(self) -> dict:
        return {
            "baseUrl": self.base_url,
            "model": self.model,
            "hasKey": bool(self.api_key),
            "proxy": self.proxy,
        }


def load_config(path: Path | None = None) -> ProviderConfig:
    path = path or CONFIG_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ProviderConfig()
    return ProviderConfig(
        base_url=str(data.get("baseUrl") or ProviderConfig.base_url),
        model=str(data.get("model") or ProviderConfig.model),
        api_key=str(data.get("apiKey") or ""),
        proxy=str(data.get("proxy") or ""),
    )


def save_config(config: ProviderConfig, path: Path | None = None) -> Path:
    path = path or CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "baseUrl": config.base_url,
        "model": config.model,
        "apiKey": config.api_key,
        "proxy": config.proxy,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path
