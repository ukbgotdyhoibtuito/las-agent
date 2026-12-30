"""웹 검색(DuckDuckGo, 키 없음)과 페이지 읽기. 공개 주소만 연다."""
from __future__ import annotations
import html, ipaddress, re, socket, urllib.parse, urllib.request

def _check(url):
    parts = urllib.parse.urlsplit(str(url))
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("공개 http 또는 https 주소만 열 수 있습니다.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if port not in (80, 443):
            raise ValueError("일반 웹 포트(80/443)만 열 수 있습니다.")
        addresses = {ipaddress.ip_address(item[4][0].split("%", 1)[0])
                     for item in socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)}
    except (OSError, ValueError) as exc:
        raise ValueError("웹 주소의 호스트를 확인하지 못했습니다.") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("내부 네트워크 주소는 열 수 없습니다.")

class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def _get(url):
    _check(url)
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.build_opener(_Redirect).open(request, timeout=20) as response:
        return response.read(1_000_000).decode(response.headers.get_content_charset() or "utf-8", "replace")

def _text(fragment):
    fragment = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", fragment)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())

def search(query):
    query = str(query or "").strip()
    if not query or len(query) > 500:
        raise ValueError("검색어는 1~500자여야 합니다.")
    page = _get("https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query}))
    links = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
    notes = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
    results = []
    for index, (link, title) in enumerate(links[:5]):
        link = html.unescape(link)
        link = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get("uddg", [link])[0]
        results.append({"title": _text(title), "url": link, "summary": _text(notes[index]) if index < len(notes) else ""})
    if not results:
        raise RuntimeError("검색 결과를 가져오지 못했습니다.")
    return {"results": results}

def read(url):
    url = str(url or "").strip()
    if len(url) > 2048:
        raise ValueError("페이지 주소가 너무 깁니다.")
    return {"url": url, "text": _text(_get(url))[:2500]}
