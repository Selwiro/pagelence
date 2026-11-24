"""Minimal OpenAI-compatible chat client (stdlib only).

Works with OpenAI, DeepSeek, Moonshot and local Ollama (`/v1`). The response is
expected to be a JSON object; markdown fences are tolerated because several
providers add them even when asked not to.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .config import ProviderConfig


class ProviderError(RuntimeError):
    pass


def _endpoint(base_url: str) -> str:
    return base_url.rstrip("/") + "/chat/completions"


def _payload(prompt: str, model: str, json_mode: bool) -> bytes:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ProviderError("模型没有返回 JSON 对象")
    try:
        value = json.loads(text[start:end + 1])
    except json.JSONDecodeError as error:
        raise ProviderError(f"模型返回的 JSON 无法解析：{error}") from error
    if not isinstance(value, dict):
        raise ProviderError("模型返回的不是 JSON 对象")
    return value


def chat_json(prompt: str, config: ProviderConfig, timeout: int = 180) -> dict:
    ok, message = config.usable()
    if not ok:
        raise ProviderError(message)

    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"

    for attempt in range(3):
        for json_mode in (True, False):
            request = urllib.request.Request(
                _endpoint(config.base_url),
                data=_payload(prompt, config.model, json_mode),
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
                content = data["choices"][0]["message"]["content"]
                return _extract_json(content)
            except urllib.error.HTTPError as error:
                detail = error.read().decode("utf-8", "replace")[:300]
                if json_mode and error.code in {400, 422}:
                    continue  # provider rejects response_format; retry plain
                if error.code in {429, 500, 502, 503, 504} and attempt < 2:
                    break
                raise ProviderError(f"模型接口返回 {error.code}：{detail}") from error
            except (urllib.error.URLError, TimeoutError) as error:
                if attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    break
                raise ProviderError(f"无法连接模型接口：{error}") from error
            except (KeyError, json.JSONDecodeError) as error:
                raise ProviderError(f"模型接口响应格式不对：{error}") from error
    raise ProviderError("模型接口多次重试后仍失败")
