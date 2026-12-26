"""Bounded asynchronous JSON transport. No redirects, retries, shared cookies or proxy lookup."""
import asyncio
import json
from time import monotonic

import httpx
from app.errors import Problem

MAX_RESPONSE = 512 * 1024


def strict_json(text):
    def obj(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("duplicate JSON key")
        return result

    def invalid(_):
        raise ValueError("non-finite JSON number")

    try:
        data = json.loads(text, object_pairs_hook=obj, parse_constant=invalid)
        # Reject escaped lone surrogates and overflowed floats before they reach a response or the DB.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        return data
    except (ValueError, RecursionError, UnicodeError):
        raise Problem(422, "remote_format") from None


class _CocktailTransport(httpx.AsyncBaseTransport):
    """Attach the path credential below the HTTP client and its INFO request logger."""
    def __init__(self, transport, key):
        self.transport = transport or httpx.AsyncHTTPTransport(trust_env=False)
        self.key = key

    async def handle_async_request(self, request):
        url = request.url
        if (url.scheme != "https" or url.host != "www.thecocktaildb.com"
                or url.path not in ("/api/json/v1/_identity_/search.php", "/api/json/v1/_identity_/lookup.php")):
            raise Problem(422, "remote_request")
        try:
            request.url = url.copy_with(path=url.path.replace("_identity_", self.key))
            return await self.transport.handle_async_request(request)
        finally:
            request.url = url

    async def aclose(self):
        await self.transport.aclose()


class Remote:
    def __init__(self, transport=None):
        self.transport = transport

    async def request(self, url, *, timeout, token=None, params=None, body=None, path_key=None):
        data = strict_json(await self._read(url, timeout, "application/json", token, params, body, path_key=path_key))
        if not isinstance(data, dict):
            raise Problem(422, "remote_format")
        if path_key and len(path_key) >= 6 and path_key in json.dumps(data, ensure_ascii=False):
            raise Problem(422, "remote_format")
        if token:
            payload = json.dumps(data, ensure_ascii=False)
            if ((len(token) > 7 and token in payload) or json.dumps(token) in payload
                    or "Bearer " + token in payload):
                raise Problem(422, "remote_format")
        return data

    async def public_text(self, url):
        # These are fixed resource paths from the shipped index. No query or credentials.
        return await self._read(url, 4, "text/plain, application/json", limit=64 * 1024)

    async def _read(self, url, timeout, accept, token=None, params=None, body=None, limit=MAX_RESPONSE, path_key=None):
        headers = {"Accept": accept, "Accept-Encoding": "identity"}
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            async with asyncio.timeout(timeout), httpx.AsyncClient(
                    transport=_CocktailTransport(self.transport, path_key) if path_key else self.transport,
                    trust_env=False, timeout=timeout,
                    follow_redirects=False, headers=headers) as client:
                async with client.stream("POST" if body is not None else "GET", url,
                                         params=params, json=body) as response:
                    status = response.status_code
                    if status in (401, 403):
                        raise Problem(401, "remote_auth")
                    if status == 429:
                        raise Problem(429, "remote_limit")
                    if status in (408, 504):
                        raise Problem(504, "remote_timeout")
                    if status in (400, 404, 405, 422):
                        raise Problem(422, "remote_request")
                    if status != 200:
                        raise Problem(503, "remote_unavailable")
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise Problem(422, "remote_format")
                    length = response.headers.get("content-length")
                    if length and (not length.isdecimal() or len(length) > 9 or int(length) > limit):
                        raise Problem(422, "remote_size")
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(raw) + len(chunk) > limit:
                            raise Problem(422, "remote_size")
                        raw.extend(chunk)
                    return raw.decode("utf-8-sig")
        except (TimeoutError, httpx.TimeoutException):
            raise Problem(504, "remote_timeout") from None
        except (httpx.HTTPError, httpx.InvalidURL, OSError):
            raise Problem(503, "remote_unavailable") from None
        except (ValueError, UnicodeError):
            raise Problem(422, "remote_format") from None


def started_ms(start):
    return round(1000 * (monotonic() - start))

