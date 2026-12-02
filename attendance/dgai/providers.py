"""Groq provider for Digi AI.

Only Python's standard-library HTTP client is used; no new package is added.
Redirects are refused so the ``Authorization`` header can never be forwarded to
another host. The base URL is environment configuration, never user input, and
must be HTTPS.
"""

import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

REQUEST_TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 2  # one initial attempt plus a single retry, timeouts only
PROVIDER_ERROR_MESSAGE = "Digi AI is unavailable right now. Please try again."


class ProviderError(Exception):
    """Provider failure. The message is internal and never shown to users."""


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Return None for every redirect so urllib raises instead of following."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def allowed_base_url(value):
    """True only for a plain HTTPS base URL without embedded credentials."""
    raw = (value or "").strip()
    if not raw:
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return False
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return False
    if parsed.username or parsed.password:
        return False
    return True


def redact_secret(text):
    """Remove the configured API key if a provider ever echoes it back."""
    key = (getattr(settings, "DGAI_API_KEY", "") or "").strip()
    if key and key in text:
        return text.replace(key, "[redacted]")
    return text


class BaseProvider:
    def send(
        self,
        messages,
        system_prompt,
        *,
        tools=None,
        tool_choice=None,
        max_tokens=600,
    ):
        raise NotImplementedError


class GroqProvider(BaseProvider):
    """OpenAI-compatible Groq chat-completions client."""

    def __init__(self, *, base_url, api_key, model, opener=None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self._opener = opener

    @property
    def endpoint(self):
        return f"{self.base_url}/chat/completions"

    def _build_opener(self):
        if self._opener is not None:
            return self._opener
        return urllib.request.build_opener(_RefuseRedirects)

    def _payload(
        self,
        messages,
        system_prompt,
        *,
        tools=None,
        tool_choice=None,
        max_tokens=600,
    ):
        conversation = [{"role": "system", "content": system_prompt}]
        for item in messages:
            conversation.append(item.copy())
        payload = {
            "model": self.model,
            "messages": conversation,
            "temperature": 0.3,
            "max_tokens": max_tokens,
        }
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        return payload

    def send(
        self,
        messages,
        system_prompt,
        *,
        tools=None,
        tool_choice=None,
        max_tokens=600,
    ):
        body = json.dumps(self._payload(
            messages,
            system_prompt,
            tools=tools,
            tool_choice=tool_choice,
            max_tokens=max_tokens,
        )).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "User-Agent": "DigiAI/1.0",
            },
        )
        opener = self._build_opener()

        raw = None
        for attempt in range(MAX_ATTEMPTS):
            try:
                with opener.open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                    raw = response.read()
                break
            except urllib.error.HTTPError as exc:
                # Includes refused redirects and all 4xx/5xx responses. No retry.
                raise ProviderError("Provider returned an HTTP error.") from exc
            except (TimeoutError, socket.timeout) as exc:
                if attempt + 1 >= MAX_ATTEMPTS:
                    raise ProviderError("Provider timed out.") from exc
            except urllib.error.URLError as exc:
                if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                    if attempt + 1 >= MAX_ATTEMPTS:
                        raise ProviderError("Provider timed out.") from exc
                    continue
                raise ProviderError("Provider is unreachable.") from exc
            except (OSError, ValueError) as exc:
                raise ProviderError("Provider request failed.") from exc
        else:
            raise ProviderError("Provider timed out.")

        if raw is None:
            raise ProviderError("Provider returned no data.")

        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ProviderError("Provider returned invalid data.") from exc

        try:
            message = payload["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Provider returned invalid data.") from exc
        if not isinstance(message, dict):
            raise ProviderError("Provider returned invalid data.")

        if tools is not None:
            content = message.get("content")
            tool_calls = message.get("tool_calls", [])
            if content is None:
                content = ""
            if not isinstance(content, str):
                raise ProviderError("Provider returned invalid data.")
            if not isinstance(tool_calls, list):
                raise ProviderError("Provider returned invalid data.")
            return {
                "content": content.strip(),
                "tool_calls": tool_calls,
            }

        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("Provider returned an empty reply.")
        return content.strip()


def get_provider():
    """Build the configured provider, or raise ProviderError if unsupported."""
    provider_name = (getattr(settings, "DGAI_PROVIDER", "groq") or "groq").strip().lower()
    base_url = (getattr(settings, "DGAI_BASE_URL", "") or "").strip()
    if provider_name != "groq" or not allowed_base_url(base_url):
        raise ProviderError("Provider is not configured.")
    return GroqProvider(
        base_url=base_url,
        api_key=getattr(settings, "DGAI_API_KEY", ""),
        model=getattr(settings, "DGAI_MODEL", ""),
    )
