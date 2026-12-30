"""웹 검색(DuckDuckGo, 키 없음)과 페이지 읽기. 공개 주소만 연다."""
from __future__ import annotations
import html, ipaddress, re, socket, urllib.parse, urllib.request

def _check(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("http 또는 https 주소만 열 수 있습니다.")
    if not all(ipaddress.ip_address(i[4][0]).is_global for i in socket.getaddrinfo(parts.hostname, None)):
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
    return {"url": url, "text": _text(_get(url))[:2500]}
