#!/usr/bin/env python3
# http_client.py - tiny HTTP helper shared by every channel adapter (standard library only).
# Changelog
#   2026-11-11  fetch_status() for the landing-page check; raw bodies + response headers (resumable uploads);
#               several files per multipart field with their own type; error headers; scrub more token names.
#   2026-11-09  First version for agentchad.io (free Auto Ads Uploader).
#
# - Retries server errors and network hiccups, waits on rate limits.
# - Never shows a secret: every error text is scrubbed against the values of the secret environment variables
#   the adapters register (tokens, client secrets, refresh tokens).
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

MAX_ATTEMPTS = 4
RATE_LIMIT_WAIT_S = int(os.environ.get('UPLOADER_RATE_LIMIT_WAIT_S', '600'))
SECRET_ENV_VARS = set()
ERROR_HEADERS = ('x-al-error-code', 'x-al-error-message', 'x-trace-id')


class ApiError(RuntimeError):
    def __init__(self, status: int, text: str):
        super().__init__(text)
        self.status = status


def scrub(text: str) -> str:
    for key in SECRET_ENV_VARS:
        value = os.environ.get(key, '')
        if len(value) >= 6:
            text = text.replace(value, '***')
    text = re.sub(r'(access_token|refresh_token|client_secret|developer_token)=[^&\s"]+', r'\1=***', text)
    text = re.sub(r'("(?:access_token|refresh_token|client_secret|developer_token)"\s*:\s*")[^"]+', r'\1***', text)
    return re.sub(r'(Bearer\s+)[A-Za-z0-9._\-]+', r'\1***', text)


def multipart(fields: dict, files: dict) -> tuple:
    # files = {field_name: (file_name, bytes)}
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in fields.items()]
    # files = {field: (name, bytes)} or {field: (name, bytes, content type)} or {field: [several of those]}
    for field, spec in files.items():
        for one in (spec if isinstance(spec, list) else [spec]):
            fname, blob, ctype = (list(one) + ['application/octet-stream'])[:3]
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{fname}"\r\n'
                         f'Content-Type: {ctype}\r\n\r\n'.encode() + blob + b'\r\n')
    return b''.join(parts) + f'--{boundary}--\r\n'.encode(), 'multipart/form-data; boundary=' + boundary


def _encode(method: str, url: str, form, json_body, files, raw=None):
    headers = {}
    if raw is not None:
        # raw bytes (e.g. a video sent to a resumable upload address); the caller sets Content-Type
        if form:
            url += ('&' if '?' in url else '?') + urllib.parse.urlencode(form)
        return url, raw, headers
    if method == 'GET':
        if form:
            url += ('&' if '?' in url else '?') + urllib.parse.urlencode(form)
        return url, None, headers
    if files is not None:
        # multipart even with no file part when the endpoint wants form-data (files={})
        data, headers['Content-Type'] = multipart(form or {}, files)
    elif json_body is not None:
        data, headers['Content-Type'] = json.dumps(json_body).encode(), 'application/json'
    else:
        data = urllib.parse.urlencode(form or {}).encode()
    return url, data, headers


def fetch_status(url: str) -> tuple:
    """(status code, final url after redirects) of a landing page. Used by the link check before every upload."""
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; ads-uploader-linkcheck/1.0)'})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status, res.geturl()
    except urllib.error.HTTPError as e:
        return e.code, url


def request(method: str, url: str, form: dict = None, json_body=None, files: dict = None,
            headers: dict = None, is_rate_limit=None, raw: bytes = None, with_headers: bool = False):
    """One API call. form = query (GET) or form fields (POST). Returns parsed JSON or raises ApiError.
    with_headers=True returns (json, response headers) - e.g. the Location of a resumable upload."""
    url, data, extra = _encode(method, url, form, json_body, files, raw)
    extra.update(headers or {})
    for attempt in range(MAX_ATTEMPTS):
        last = attempt == MAX_ATTEMPTS - 1
        try:
            req = urllib.request.Request(url, data=data, headers=extra, method=method)
            res = urllib.request.urlopen(req, timeout=600)
            body = res.read()
            parsed = json.loads(body or b'{}')
            return (parsed, dict(res.headers)) if with_headers else parsed
        except urllib.error.HTTPError as e:
            body = scrub(e.read().decode(errors='replace'))
            # some platforms (AppLovin) put the error in response headers, not in the body
            for h in ERROR_HEADERS:
                if e.headers and e.headers.get(h):
                    body += f' [{h}: {scrub(e.headers.get(h))}]'
            if is_rate_limit and is_rate_limit(e.code, body) and not last:
                print(f'rate limit, waiting {RATE_LIMIT_WAIT_S // 60} min', flush=True)
                time.sleep(RATE_LIMIT_WAIT_S)
                continue
            if e.code >= 500 and not last:
                time.sleep(5 * (attempt + 1))
                continue
            path = scrub(urllib.parse.urlparse(url).path)
            raise ApiError(e.code, f'{method} {path} -> {e.code} {body[:900]}')
        except (urllib.error.URLError, TimeoutError) as e:
            if last:
                raise ApiError(0, f'{method} -> network error: {scrub(str(e))}')
            time.sleep(5 * (attempt + 1))
    raise ApiError(0, f'{method} -> gave up')
