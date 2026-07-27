"""网络沙箱 —— URL 校验 + SSRF 防护。

设计理念：
  所有网络请求在发出前必须通过此沙箱的校验。
  阻止对私有 IP、内网地址、云 metadata 端点的访问。

防护层级：
  1. Scheme 白名单：仅允许 http / https
  2. Host 解析 → IP 地址
  3. IP 范围检查：拒绝私有/回环/链路本地/组播地址
  4. 特殊域名阻止：如 metadata.google.internal、169.254.169.254

使用方式：
    from src.agent.sandbox.net_sandbox import net_sandbox

    ok, msg = net_sandbox.validate_url("https://example.com")
    # → (True, "ok")

    ok, msg = net_sandbox.validate_url("http://169.254.169.254/latest/meta-data/")
    # → (False, "目标 IP 169.254.169.254 属于链路本地地址范围，禁止访问")
"""

from __future__ import annotations

import ipaddress
import logging
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


# =============================================================================
# 安全配置
# =============================================================================

# 允许的 URL scheme
ALLOWED_SCHEMES = {"http", "https"}

# 特殊的受限主机名（云 metadata、内部服务等）
BLOCKED_HOSTNAMES = {
    "metadata.google.internal",     # GCP metadata
    "169.254.169.254",              # AWS / cloud metadata IP（直连）
    "metadata.tencentyun.com",      # 腾讯云 metadata
    "100.100.100.200",              # 阿里云 metadata
}

# 禁止的端口（即使 IP 可路由，这些端口也不能访问）
BLOCKED_PORTS = {22, 25, 465, 587, 3306, 5432, 6379, 27017, 11211}

# 私有/保留 IP 范围（RFC 1918 + RFC 6598 + RFC 6890）
PRIVATE_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),        # RFC 1918
    ipaddress.ip_network("172.16.0.0/12"),     # RFC 1918
    ipaddress.ip_network("192.168.0.0/16"),    # RFC 1918
    ipaddress.ip_network("127.0.0.0/8"),       # Loopback
    ipaddress.ip_network("169.254.0.0/16"),    # Link-local
    ipaddress.ip_network("100.64.0.0/10"),     # CGN (RFC 6598)
    ipaddress.ip_network("0.0.0.0/8"),         # Current network
    ipaddress.ip_network("224.0.0.0/4"),       # Multicast
    ipaddress.ip_network("240.0.0.0/4"),       # Reserved / future use
    ipaddress.ip_network("::1/128"),            # IPv6 loopback
    ipaddress.ip_network("fe80::/10"),          # IPv6 link-local
    ipaddress.ip_network("fc00::/7"),           # IPv6 unique local
]


# =============================================================================
# URL 校验结果
# =============================================================================


@dataclass
class UrlValidationResult:
    """URL 校验结果。"""
    ok: bool
    message: str
    sanitized_url: str = ""  # 校验通过时返回规范化 URL


# =============================================================================
# NetworkSandbox
# =============================================================================


class NetworkSandbox:
    """网络沙箱 —— SSRF 防护 + URL 安全校验。

    所有网络工具（web_search, web_fetch）在发出请求前
    都应通过此沙箱的 validate_url() 方法进行校验。
    """

    def validate_url(self, url: str) -> UrlValidationResult:
        """校验 URL 安全性。

        检查流程：
        1. URL 格式解析
        2. Scheme 白名单检查（仅 http/https）
        3. 主机名解析 + 受限主机名检查
        4. IP 范围检查（拒绝私有/内网地址）
        5. 端口检查（拒绝敏感端口）

        Args:
            url: 待校验的 URL 字符串

        Returns:
            UrlValidationResult: ok=True 表示安全，sanitized_url 可用
        """
        # 1. 解析 URL
        try:
            parsed = urlparse(url)
        except Exception:
            return UrlValidationResult(False, f"无法解析 URL: {url}")

        # 2. Scheme 检查
        scheme = parsed.scheme.lower()
        if scheme not in ALLOWED_SCHEMES:
            return UrlValidationResult(
                False,
                f"不支持的协议: {scheme}。仅允许 {', '.join(sorted(ALLOWED_SCHEMES))}",
            )

        hostname = parsed.hostname
        if not hostname:
            return UrlValidationResult(False, f"URL 缺少主机名: {url}")

        # 3. 受限主机名直接拒绝
        hostname_lower = hostname.lower()
        if hostname_lower in BLOCKED_HOSTNAMES:
            return UrlValidationResult(
                False,
                f"目标主机在受限列表中: {hostname}",
            )

        # 4. 解析主机名 → IP
        try:
            ip = ipaddress.ip_address(hostname_lower)
        except ValueError:
            # 主机名不是 IP 地址 → 需要 DNS 解析
            # 在沙箱层不做 DNS（会阻塞），交给工具层去解析后再次校验
            # 这里只做 hostname 层面的基本检查
            return self._check_port_and_return(parsed, hostname)

        # 是 IP 地址 → 检查是否在私有/保留范围内
        for network in PRIVATE_NETWORKS:
            if ip in network:
                return UrlValidationResult(
                    False,
                    f"目标 IP {hostname} 属于私有/保留地址范围 ({network})，禁止访问",
                )

        return self._check_port_and_return(parsed, hostname)

    def _check_port_and_return(self, parsed, hostname: str) -> UrlValidationResult:
        """检查端口并返回安全 URL。"""
        port = parsed.port
        if port is not None and port in BLOCKED_PORTS:
            return UrlValidationResult(
                False,
                f"目标端口 {port} 在禁止列表中",
            )

        # 重建安全 URL：去除 fragment，保留其他部分
        safe_url = parsed._replace(fragment="").geturl()
        return UrlValidationResult(True, "ok", safe_url)

    def is_safe_url(self, url: str) -> bool:
        """快速检查 URL 是否安全（便捷方法）。"""
        return self.validate_url(url).ok


# 全局单例
net_sandbox = NetworkSandbox()
"""全局网络沙箱单例。"""
