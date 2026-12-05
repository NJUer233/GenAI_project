"""抓取 JD 链接正文。带 SSRF 防护：只允许 http(s)，拒绝解析到内网 / 回环地址的主机。"""

import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

from app.core.config import Settings
from app.core.errors import UnsupportedInput

_SKIP_TAGS = {"script", "style", "noscript", "svg", "head", "nav", "footer", "header", "form"}
_BLOCK_TAGS = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data.strip() + " ")


def html_to_text(html: str) -> str:
    p = _TextExtractor()
    p.feed(html)
    lines = [ln.strip() for ln in "".join(p.parts).splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _resolve_public(url: str) -> str:
    """解析域名并校验所有地址都是公网地址，返回用于连接的那个 IP。"""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsupportedInput("只支持 http / https 链接")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80),
                                   type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise UnsupportedInput("无法解析该链接的域名") from e
    if not infos:
        raise UnsupportedInput("无法解析该链接的域名")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast \
                or ip.is_unspecified:
            raise UnsupportedInput("不允许访问内网地址")
    return infos[0][4][0]


def _assert_public(url: str) -> None:
    _resolve_public(url)


_UA = {"User-Agent": "CareerPilotBot/1.0"}


def _pinned_request(url: str, ip: str) -> tuple[str, dict, dict]:
    """把请求固定到已校验的 IP：URL 里换成 IP，Host 头与 TLS SNI / 证书校验仍用原域名。

    否则 httpx 连接时会再解析一次域名，攻击者可以让第二次解析返回内网地址（DNS 重绑定）。
    只能用于直连：httpcore 走代理隧道（CONNECT）时不读 sni_hostname 扩展，会按 URL 里的 IP
    做证书校验，HTTPS 必然报 "IP address mismatch"。
    """
    parsed = urlparse(url)
    host = f"[{ip}]" if ":" in ip else ip
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    host_header = parsed.hostname + (f":{parsed.port}" if parsed.port else "")
    if ":" in parsed.hostname:  # IPv6 字面量
        host_header = f"[{parsed.hostname}]" + (f":{parsed.port}" if parsed.port else "")
    headers = {**_UA, "Host": host_header}
    extensions = {"sni_hostname": parsed.hostname} if parsed.scheme == "https" else {}
    return parsed._replace(netloc=netloc).geturl(), headers, extensions


def _request_for(url: str, ip: str, proxied: bool) -> tuple[str, dict, dict]:
    """直连时固定到已校验的 IP；走代理时按原域名请求（由代理解析并连接）。"""
    if proxied:
        return url, dict(_UA), {}
    return _pinned_request(url, ip)


def fetch_page_text(url: str, settings: Settings, min_chars: int = 50) -> str:
    # 手动跟随重定向，每一跳都先解析并拒绝内网地址。
    # 直连时固定连接已校验的 IP（防 DNS 重绑定）；走代理时由代理解析域名，本地校验只能拦住
    # 明显指向内网的链接，防重绑定需要在代理侧限制（见 README 部署说明）
    proxied = bool(settings.outbound_proxy)
    current = url
    with httpx.Client(timeout=settings.url_fetch_timeout_s, follow_redirects=False, proxy=settings.outbound_proxy or None) as client:
        for _ in range(5):
            ip = _resolve_public(current)
            target, headers, extensions = _request_for(current, ip, proxied)
            with client.stream("GET", target, headers=headers, extensions=extensions) as resp:
                if resp.is_redirect:
                    current = urljoin(current, resp.headers.get("location", ""))
                    continue
                if resp.status_code >= 400:
                    raise UnsupportedInput(f"链接返回错误状态 {resp.status_code}")
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > settings.url_fetch_max_bytes:
                        raise UnsupportedInput("页面过大")
                ctype = resp.headers.get("content-type", "")
                raw = bytes(buf).decode(resp.encoding or "utf-8", errors="replace")
                text = html_to_text(raw) if "html" in ctype or "<html" in raw[:500].lower() else raw
                if len(text) < min_chars:
                    raise UnsupportedInput("页面正文太少（可能需要登录或由脚本渲染），请直接粘贴文本")
                return text
    raise UnsupportedInput("重定向次数过多")


def fetch_jd_text(url: str, settings: Settings) -> str:
    return fetch_page_text(url, settings)
