"""Chat provider for the portable lite edition.

The full edition talks to OpenAI-compatible endpoints through the official SDK.
The portable package drops that dependency (about 9 MB) and speaks the same
``POST {base_url}/chat/completions`` protocol with :mod:`urllib`, keeping the
public surface (``stream`` / ``complete`` / ``set_api_key`` / ``_arguments``)
and the error codes identical so the application layer needs no changes.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.client import HTTPException
from typing import Any
from urllib.parse import urlsplit

from rag_workbench.config import Settings
from rag_workbench.domain.errors import AppError
from rag_workbench.domain.models import ChatMessage
from rag_workbench.domain.ports import Cancellation

_STATUS_ERRORS = {
    401: ("authentication", "LLM 认证失败，请检查 API Key。"),
    402: ("balance", "LLM 账户余额不足，请检查账户余额。"),
    403: ("permission", "LLM 服务拒绝访问，请检查模型权限。"),
    429: ("rate_limit", "LLM 请求受限，请稍后重试。"),
}
_TIMEOUT_MESSAGE = "LLM 请求超时，请检查网络或增加超时时间后重试。"
_CONNECTION_MESSAGE = "无法连接 LLM 服务，请检查网络与 Base URL。"
_PARSE_MESSAGE = "LLM 返回的数据无法解析，请稍后重试。"


def _status_error(status: int, fallback: str) -> AppError:
    code, message = _STATUS_ERRORS.get(status, ("provider_error", fallback.format(status=status)))
    return AppError(code, message)


class OpenAIChatProvider:
    def __init__(self, settings: Settings, client: Any = None):
        # ``client`` stays in the signature for compatibility with the full
        # edition; the portable build always performs the HTTP call itself.
        self.settings, self._client = settings, client

    def set_api_key(self, key: str) -> None:
        self.settings.set_api_key(key)

    def _api_key(self) -> str:
        key = self.settings.api_key.get_secret_value().strip()
        if not key:
            if _is_loopback_url(self.settings.llm_base_url):
                key = "local-not-needed"
            else:
                raise AppError(
                    "missing_api_key",
                    "尚未配置 DEEPSEEK_API_KEY。请在当前工作空间的 .env 中配置后刷新页面，"
                    "再重试问题。",
                )
        return key

    def _endpoint(self) -> str:
        return f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"

    def _arguments(
        self, system: str, user: str, json_mode: bool, history: list[ChatMessage] | None
    ) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": [
                {"role": "system", "content": system},
                *[m.model_dump() for m in (history or [])],
                {"role": "user", "content": user},
            ],
            "max_tokens": self.settings.llm_max_tokens,
            "timeout": self.settings.llm_timeout,
        }
        if self.settings.deepseek_mode:
            arguments["extra_body"] = {"thinking": {"type": "disabled"}}
        if json_mode:
            arguments["response_format"] = {"type": "json_object"}
        return arguments

    def _body(
        self, system: str, user: str, json_mode: bool, history: list[ChatMessage] | None
    ) -> dict[str, Any]:
        """Request JSON: SDK-only keys removed, ``extra_body`` merged at top level."""
        arguments = self._arguments(system, user, json_mode, history)
        arguments.pop("timeout", None)
        extra = arguments.pop("extra_body", None) or {}
        return {**arguments, **extra}

    def _open(self, body: dict[str, Any], *, stream: bool) -> Any:
        request = urllib.request.Request(
            self._endpoint(),
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream" if stream else "application/json",
                "Authorization": f"Bearer {self._api_key()}",
                "User-Agent": "rag-workbench-lite",
            },
        )
        return urllib.request.urlopen(request, timeout=self.settings.llm_timeout)

    def stream(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = False,
        history: list[ChatMessage] | None = None,
        cancellation: Cancellation | None = None,
    ) -> Iterator[str]:
        response = None
        try:
            if cancellation:
                cancellation.raise_if_cancelled()
            body = self._body(system, user, json_mode, history)
            body["stream"] = True
            response = self._open(body, stream=True)
            if cancellation:
                cancellation.add_cleanup(response.close)
            stopped, received = False, False
            for raw_line in response:
                if cancellation:
                    cancellation.raise_if_cancelled()
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload:
                    continue
                if payload == "[DONE]":
                    break
                chunk = _loads(payload)
                choices = chunk.get("choices") or []
                if not choices:
                    continue  # Usage-only terminal chunks are legal.
                choice = choices[0]
                finish_reason = choice.get("finish_reason")
                if finish_reason is not None:
                    if finish_reason != "stop":
                        raise AppError("incomplete_response", "模型响应被截断或过滤，请重试。")
                    stopped = True
                content = (choice.get("delta") or {}).get("content")
                if isinstance(content, str) and content:
                    received = received or bool(content.strip())
                    yield content
            if cancellation:
                cancellation.raise_if_cancelled()
            if not stopped:
                raise AppError("incomplete_response", "LLM 连接提前结束，本轮回答未完成，请重试。")
            if not received:
                raise AppError("empty_response", "LLM 返回空内容，请重试。")
        except AppError:
            raise
        except urllib.error.HTTPError as exc:
            raise _status_error(exc.code, "LLM 服务返回 HTTP {status}，请稍后重试。") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise AppError("timeout", _TIMEOUT_MESSAGE) from exc
            raise AppError("connection", _CONNECTION_MESSAGE) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise AppError("timeout", _TIMEOUT_MESSAGE) from exc
        except (HTTPException, OSError) as exc:
            raise AppError("connection", _CONNECTION_MESSAGE) from exc
        finally:
            if response is not None:
                if cancellation:
                    cancellation.remove_cleanup(response.close)
                response.close()

    def complete(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = False,
        history: list[ChatMessage] | None = None,
    ) -> str:
        response = None
        try:
            response = self._open(self._body(system, user, json_mode, history), stream=False)
            payload = _loads(response.read().decode("utf-8", errors="replace"))
            choices = payload.get("choices") or []
            if not choices:
                raise AppError("empty_response", "LLM 返回空响应，请重试。")
            choice = choices[0]
            if choice.get("finish_reason") != "stop":
                raise AppError(
                    "incomplete_response", "模型响应被截断或过滤，请增加输出上限或调整问题。"
                )
            content = (choice.get("message") or {}).get("content")
            if not isinstance(content, str) or not content.strip():
                raise AppError("empty_response", "LLM 返回空内容，请重试。")
            return content
        except AppError:
            raise
        except urllib.error.HTTPError as exc:
            raise _status_error(
                exc.code, "LLM 服务返回 HTTP {status}，请检查模型配置或稍后重试。"
            ) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise AppError("timeout", _TIMEOUT_MESSAGE) from exc
            raise AppError("connection", _CONNECTION_MESSAGE) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise AppError("timeout", _TIMEOUT_MESSAGE) from exc
        except (HTTPException, OSError) as exc:
            raise AppError("connection", _CONNECTION_MESSAGE) from exc
        finally:
            if response is not None:
                response.close()


def _loads(payload: str) -> dict[str, Any]:
    try:
        parsed = json.loads(payload)
    except ValueError as exc:
        raise AppError("provider_error", _PARSE_MESSAGE) from exc
    if not isinstance(parsed, dict):
        raise AppError("provider_error", _PARSE_MESSAGE)
    return parsed


def _is_loopback_url(url: str) -> bool:
    return urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"}
