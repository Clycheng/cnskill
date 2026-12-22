"""抓取网页或在线文件。只允许公网 http(s) 地址，限制大小和跳转次数。"""
from __future__ import annotations

import ipaddress
import os
import socket
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx

from ..cache import FetchCache
from . import RawDoc

MAX_BYTES = 25 * 1024 * 1024
MAX_REDIRECTS = 5
USER_AGENT = "CNskillBot/0.1 (+https://cnskill.org)"


class FetchError(RuntimeError):
    pass


def _fake_ip_range() -> ipaddress.IPv4Network | None:
    """Clash 等代理的 fake-ip 模式会把所有域名解析到保留网段。只有显式配置才放行该网段。"""
    raw = os.environ.get("FETCH_FAKE_IP_RANGE", "").strip()
    if not raw:
        return None
    net = ipaddress.ip_network(raw)
    if not net.subnet_of(ipaddress.ip_network("198.18.0.0/15")):
        raise FetchError("FETCH_FAKE_IP_RANGE 只能是 198.18.0.0/15 或它的子网")
    return net


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _check_public(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError(f"只支持 http/https 网址：{url}")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise FetchError(f"无法解析域名：{parsed.hostname}") from exc
    fake = None if _is_ip(parsed.hostname) else _fake_ip_range()
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if fake and ip.version == 4 and ip in fake:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise FetchError(f"不允许访问内网或保留地址：{parsed.hostname}")


def fetch_url(url: str, *, cache: FetchCache | None = None, client: httpx.Client | None = None, allow_private: bool = False, kind: str = "url") -> RawDoc:
    if cache:
        hit = cache.get(url)
        if hit:
            data, meta = hit
            return RawDoc(data=data, kind=kind, url=url, content_type=meta.get("content_type"), filename=meta.get("filename"), fetched_at=meta["fetched_at"])
    own = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=False, headers={"User-Agent": USER_AGENT})
    try:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            if not allow_private:
                _check_public(current)
            with client.stream("GET", current) as resp:
                if resp.is_redirect:
                    current = urljoin(current, resp.headers.get("location", ""))
                    continue
                if resp.status_code >= 400:
                    raise FetchError(f"抓取失败（{resp.status_code}）：{current}")
                chunks, total = [], 0
                for part in resp.iter_bytes():
                    total += len(part)
                    if total > MAX_BYTES:
                        raise FetchError(f"文件超过 {MAX_BYTES // 1024 // 1024}MB：{current}")
                    chunks.append(part)
                data = b"".join(chunks)
                ctype = resp.headers.get("content-type")
                break
        else:
            raise FetchError(f"跳转次数过多：{url}")
    except httpx.HTTPError as exc:
        raise FetchError(f"网络错误（{exc.__class__.__name__}）：{url}") from exc
    finally:
        if own:
            client.close()
    path = urlparse(current).path
    filename = path.rsplit("/", 1)[-1] or None
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if cache:
        cache.put(url, data, {"content_type": ctype, "filename": filename, "fetched_at": fetched_at})
    return RawDoc(data=data, kind=kind, url=url, content_type=ctype, filename=filename, fetched_at=fetched_at)
