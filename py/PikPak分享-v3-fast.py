# coding=utf-8
"""
PikPak分享 v3：合集站分类 + 分享收藏 + 搜索

数据来源：
  分类：https://share.pikpak.fans/?lang=zh
        全量目录在 /data.js（反转 + Base64 + UTF-8 + JSON），
        再用 /api/blocked-shares 剔除站方已屏蔽的分享，与网页一致。
  搜索：https://search.pikpak.fans/?lang=zh 本质走 Google Programmable
        Search（CSE element/v1，cx 见下方常量），脚本直连该接口，
        cse_tok 运行时从 cse.js 自动刷新；CSE 不通时才回退合集站内搜索。
  分享收藏：用户自己维护的 PikPak 分享链接，持久化在手机
        Download/PikPak分享收藏.txt，读取也从该文件读。

用法：
  - 分类页签：分享收藏 / 全部 / 最近更新 / AI短剧 / MyFans/CandFans /
    OnlyFans / FC2 PPV / Twitter福利姬 / Cosplay同人 / 华语名优 / 日本AV
  - 分享收藏分类带固定筛选「收藏管理」：切到「收藏管理」后列表只剩
    一条「点击管理Pikpak分类链接」，点击弹出多行编辑，保存后写入
    Download/PikPak分享收藏.txt 并刷新列表。
  - 分享收藏搜索：点「点击搜索 PikPak 分享」输入关键字，提交后刷新
    列表为 Google 搜索结果（分享收藏在第一项，刷新不会跳走）；
    壳子全局搜索走同一逻辑。
  - 收藏文件每行一条：可写「标题,链接」（中英文逗号均可），
    也可只写链接不要标题。带提取码可写「标题,链接?pass_code=Ab12」、
    「标题,链接,Ab12」或「标题,链接 提取码:Ab12」，提取码支持
    数字、英文、数字英文混合。# 开头为注释。
  - 代理：大陆直连 PikPak 受限（接口会直接返回 PROHIBITED 之类的
    状态），默认借用壳子「代理订阅」的本地端口 127.0.0.1:6666；
    ext 里可写 "pikpakProxy": "127.0.0.1:6666"（"auto"/1 同默认，
    "0"/空 关闭）。PikPak 接口、合集目录、搜索、本地播放中转的取流
    都走这个 HTTP 代理，连不上会自动回退直连；代理开着时播放自动
    改走本地中转（壳子播 127.0.0.1 本地地址，取流由本脚本走代理）。

配置建议：searchable=1, quickSearch=1, filterable=1；
ext 可给 pikpakProxy / fav_file / catalog_url / streamProxy 等。
"""
import base64
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor
import http.client as _lsp_http
import socket
import ssl as _lsp_ssl
import threading
from urllib.parse import urlsplit as _lsp_urlsplit
import gzip
import hashlib
import html as _html
import json
import os
import re
import time
import zlib
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def getCache(self, key):
            return None

        def setCache(self, key, value):
            pass


# ---------------- PikPak 分享接口常量（沿用 v2） ----------------
_CLIENT_ID = "YNxT9w7GMdWvEOKa"
_VERSION = "1.53.2"
_PACKAGE = "com.pikcloud.pikpak"
_ALGOS = ["SOP04dGzk0TNO7t7t9ekDbAmx+eq0OI1ovEx",
          "nVBjhYiND4hZ2NCGyV5beamIr7k6ifAsAbl",
          "Ddjpt5B/Cit6EDq2a6cXgxY9lkEIOw4yC1GDF28KrA",
          "VVCogcmSNIVvgV6U+AochorydiSymi68YVNGiz",
          "u5ujk5sM62gpJOsB/1Gu/zsfgfZO",
          "dXYIiBOAHZgzSruaQ2Nhrqc2im",
          "z5jUTBSIpBN9g4qSJGlidNAutX6",
          "KJE2oveZ34du/g1tiimm"]
_VIDEO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".ts", ".m2ts", ".wmv",
              ".flv", ".rmvb", ".webm", ".m4v")
_IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
              ".avif", ".heic", ".heif")

# ---------------- 合集站 / 搜索站 ----------------
_SHARE_BASE = "https://share.pikpak.fans"
_SEARCH_BASE = "https://search.pikpak.fans"
# search.pikpak.fans 的搜索本质是 Google Programmable Search (CSE)
_CSE_CX = "5792f4cad1c9e4e22"
_CSE_LIBV = "dc6f600a0d4404e5"
# 抓包得到的 cse_tok，仅作兜底；正常运行时从 cse.js 自动刷新
_CSE_TOKEN_FALLBACK = "AGPd2kXvF_apj84rGEhCXi_7O0Sg:1797248672309"
_CATALOG_URL = _SHARE_BASE + "/data.js"
_BLOCKED_URL = _SHARE_BASE + "/api/blocked-shares"
_LOGO = _SHARE_BASE + "/pikpaklogo.png"
_PAGE_SIZE = 48          # 与合集站网页一致
_CATALOG_TTL = 1800      # 目录缓存 30 分钟
_RECENT_MS = 7 * 24 * 60 * 60 * 1000
# 目录落盘缓存：内存缓存只活一个进程，播放器重启就没了；
# 落一份到 Download 目录，目录接口被 Cloudflare 拦的时候还能出列表。
_CATALOG_CACHE_NAME = ".pikpak_catalog.cache.json"
_CATALOG_CACHE_MAX = 12 * 1024 * 1024

# 顺序与合集站图1页签一致，末尾加「分享收藏」
_CATEGORIES = [
    ("favorites", "分享收藏"),
    ("all", "全部"),
    ("recent", "最近更新"),
    ("aidrama", "AI短剧"),
    ("myfans", "MyFans/CandFans"),
    ("onlyfans", "OnlyFans"),
    ("fc2", "FC2 PPV"),
    ("twitter", "Twitter福利姬"),
    ("cosplay", "Cosplay同人"),
    ("cn", "华语名优"),
    ("jav", "日本AV"),
]
# 全局列表样式：分享收藏筛选里单选切换，持久化到 Download，
# 所有列表页返回前统一改写 style，全局生效。
_STYLE_FILE_NAME = "PikPak分享样式.json"
_STYLE_OPTIONS = [
    # (key, 名字, 说明, style.type, ratio)；all=默认不带 style
    ("list", "列表", "一行一条", "list", 1.0),
    ("square", "1:1", "方框", "rect", 1.0),
    ("oval", "圆形", "圆图圆卡", "oval", 1.0),
    ("rect", "大图", "整屏宽度一个", "rect", 1.33),
    ("all", "默认", "宿主默认样式", "", 0),
]
_STYLE_KEYS = [o[0] for o in _STYLE_OPTIONS]
_DEFAULT_STYLE = "list"
_CAT_LABEL = dict(_CATEGORIES)

# ---------------- 分享收藏持久化 ----------------
_FAV_FILE_NAME = "PikPak分享收藏.txt"
_FAV_DIRS = ["/sdcard/Download", "/storage/emulated/0/Download"]
_DEFAULT_FAV_TEXT = (
    "# 每行一条：标题,链接（中英文逗号均可），也可只写链接（# 开头为注释）\n"
    "分享1,https://mypikpak.com/s/VOzS7c4Lpa03GLt4goIM2zZSo2\n"
    "分享2,https://mypikpak.com/s/VOzyIoM3UyD0TGdtRl6EXC8do2\n"
)

_BROWSER_UA = ("Mozilla/5.0 (Linux; Android 13; M2004J7AC) "
               "AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/124.0.0.0 Mobile Safari/537.36")


def _as_flag(value, default=False):
    """ext 里的开关：1/true/on/yes/是 为开，0/false/off/no/否 为关。"""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("1", "true", "on", "yes", "y",
                                          "是", "开", "打开", "启用")


# ---------------- PikPak 代理（大陆直连受限，走壳子「代理订阅」的本地端口） ----------------
# 壳子开启代理订阅后本地监听 127.0.0.1:6666（混合端口，HTTP/SOCKS 都能进）。
# ext 里 "pikpakProxy": "127.0.0.1:6666" 即可；不写也默认用它，
# 写 1/auto 等同于默认地址，写 0/空 才关闭。PikPak 接口和 CDN 下载、
# 本地播放代理的取流全走它；代理连不上会自动回退直连（没开代理也不影响）。
_SHELL_PROXY = "127.0.0.1:6666"
_PK_PROXY = ""
_PROXY_OFF = ("0", "false", "off", "no", "关", "关闭", "none", "direct")
_PROXY_ON = ("1", "true", "on", "yes", "auto", "自动", "是", "开", "启用")


def _proxy_addr(value=None):
    """把 127.0.0.1:6666 / http://… / auto / 0 归一成 (host, port)；关闭返回 None。"""
    s = str(_PK_PROXY if value is None else (value or "")).strip()
    if not s:
        return None
    low = s.lower()
    if low in _PROXY_OFF:
        return None
    if low in _PROXY_ON:
        s = _SHELL_PROXY
    if "://" in s:
        s = s.split("://", 1)[1]
    s = s.split("/", 1)[0]
    if "@" in s:
        s = s.rsplit("@", 1)[-1]
    host, sep, port = s.rpartition(":")
    if not sep:
        host, port = s, "6666"
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 6666
    host = host.strip("[] ") or "127.0.0.1"
    if port <= 0 or port > 65535:
        port = 6666
    return host, port


def _proxy_url(value=None):
    addr = _proxy_addr(value)
    return "http://%s:%d" % addr if addr else ""


def _urlopen(req, timeout=20, proxy=""):
    """urllib 打开请求：proxy 非空走 HTTP 代理，空则强制直连（不吃环境变量代理）。"""
    handler = urllib.request.ProxyHandler(
        {"http": proxy, "https": proxy} if proxy else {})
    return urllib.request.build_opener(handler).open(req, timeout=timeout)


# ---------------- 本地 Range 代理（多线程分片拉流） ----------------
# 参考 PikPak 代理方案：127.0.0.1 起本地 HTTP 服务，播放器连本地，
# 代理以 16 线程按 512KB 分片并发向 CDN 拉 Range，带预加载与缓存。
_LSP_TL = threading.local()


_sp_proxy_addr = _proxy_addr


class LocalStreamProxy:
    """本地 Range 代理（抗抖动版）

    播放器连 127.0.0.1，代理按分片向 PikPak CDN 并发拉流。
    针对「播一会儿就 0 速度」做了四件事：

      1. 多 CDN 节点轮询：file_info 里 medias 的每条直链都会登记，
         某个节点变慢/被限/超时就把分片挪到别的节点，不会一条链卡死全片；
      2. 单分片硬超时：一块超过 stall 秒没拿回来就丢弃，换新连接重拉；
      3. 卡死看门狗：连续 stall 秒没有任何字节写出，自动重新解析直链；
      4. 不轻易断流：单个分片失败只重试，只有连续 give_up 秒都拿不到才放弃
         （旧版一处失败就 break，播放器表现为「播一会儿没速度」）；
      5. 长连接定流量轮换：单条连接拉满 rotate 字节就换新连接，
         避开 CDN 对单连接的限制。
    """

    _inst = None
    _tls_ctx = None
    _tls_lock = threading.Lock()

    @classmethod
    def instance(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        self._srv = None
        self._port = 0
        self._items = {}
        self._seq = 0
        self._lock = threading.Lock()
        # ext 可覆盖：streamThreads / streamBlock(KB) / streamCache(MB)
        self.thread = 6
        self.block = 512 << 10
        self.preload = 12 << 20
        self.cache_max = 32 << 20
        self.stall = 10.0            # 单分片硬超时（秒）
        self.give_up = 120.0         # 连续拿不到多久才放弃（秒）
        self.rotate = 48 << 20       # 单连接拉满多少字节换连接
        self._pool = ThreadPoolExecutor(max_workers=24)
        self._warm_pool = ThreadPoolExecutor(max_workers=4)

    def configure(self, ext_obj):
        """从 ext 读流代理参数，非法值忽略。"""
        if not isinstance(ext_obj, dict):
            return

        def _num(keys, default, cast=float, lo=None):
            for k in keys:
                if k in ext_obj:
                    try:
                        v = cast(float(ext_obj.get(k)))
                    except (TypeError, ValueError):
                        continue
                    if lo is not None and v < lo:
                        v = lo
                    return v
            return default

        self.thread = int(_num(("streamThreads", "stream_threads", "拉流线程"),
                               6, float, 1))
        kb = _num(("streamBlock", "stream_block", "分片大小"), 0, float, 0)
        if kb:
            self.block = int(kb * 1024)
        mb = _num(("streamCache", "stream_cache", "缓存大小"), 0, float, 0)
        if mb:
            self.cache_max = int(mb * 1024 * 1024)
        st = _num(("streamStall", "stream_stall", "卡死超时"), 0, float, 0)
        if st:
            self.stall = st

    def _ensure_server(self):
        if self._srv is not None:
            return True
        try:
            import http.server as _hs
            import socketserver as _ss
            outer = self

            class _Handler(_hs.BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"
                timeout = 30

                def log_message(self, *a):
                    pass

                def do_HEAD(self):
                    self.do_GET()

                def do_GET(self):
                    outer._handle(self)

            class _Server(_ss.ThreadingMixIn, _hs.HTTPServer):
                daemon_threads = True
                allow_reuse_address = True

                def handle_error(self, request, client_address):
                    pass

            self._srv = _Server(("127.0.0.1", 0), _Handler)
            self._port = self._srv.server_address[1]
            threading.Thread(target=self._srv.serve_forever,
                             kwargs={"poll_interval": 0.3}, daemon=True).start()
            return True
        except Exception:
            self._srv = None
            return False

    def base_url(self):
        return "http://127.0.0.1:%d" % self._port

    def probe(self, sid, timeout=6):
        """探一下代理能不能真取到这一条流：取不到就别给代理地址，
        免得壳子点开是一堆 502。本地回环，不走系统代理。"""
        if not sid or not self._port:
            return False
        c = None
        try:
            c = _lsp_http.HTTPConnection("127.0.0.1", self._port,
                                         timeout=timeout)
            c.request("GET", "/probe/%s" % sid,
                      headers={"Range": "bytes=0-255"})
            r = c.getresponse()
            body = r.read(16)
            return r.status == 200 and bool(body)
        except Exception:
            return False
        finally:
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass

    # ---------------- 条目 ----------------
    def register(self, url, headers=None, size=0, refresh=None):
        """url 可以是单条，也可以是列表（多 CDN 节点）。"""
        if isinstance(url, (list, tuple)):
            urls = [u for u in url if u]
        else:
            urls = [url] if url else []
        if not urls or not self._ensure_server():
            return ""
        it = {"url": urls[0], "urls": urls,
              "headers": dict(headers or {}), "size": int(size or 0),
              "refresh": refresh, "cache": {}, "corder": [], "csize": 0,
              "busy": {}, "_bad": {}, "_rr": 0,
              "_clock": threading.Lock()}
        with self._lock:
            self._seq += 1
            sid = "%08x" % ((self._seq * 2654435761) & 0xFFFFFFFF)
            self._items[sid] = it
            if len(self._items) > 32:
                for k in list(self._items.keys())[:16]:
                    self._items.pop(k, None)
        self._start_warm(it)
        return sid

    @staticmethod
    def _tls():
        if LocalStreamProxy._tls_ctx is None:
            with LocalStreamProxy._tls_lock:
                if LocalStreamProxy._tls_ctx is None:
                    LocalStreamProxy._tls_ctx = _lsp_ssl.create_default_context()
        return LocalStreamProxy._tls_ctx

    @staticmethod
    def _split(url):
        u = _lsp_urlsplit(url)
        scheme = (u.scheme or "https").lower()
        host = u.hostname or ""
        port = u.port or (443 if scheme == "https" else 80)
        path = u.path or "/"
        if u.query:
            path += "?" + u.query
        return scheme, host, port, path

    def _conn(self, url):
        scheme, host, port, _p = self._split(url)
        proxy = _sp_proxy_addr()
        key = (scheme, host, port, proxy)
        c = getattr(_LSP_TL, "c", None)
        if c is not None and getattr(_LSP_TL, "k", None) == key:
            return c
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
        if proxy:
            # 经壳子本地代理取流：https 走 CONNECT 隧道，http 明文直接连代理
            phost, pport = proxy
            if scheme == "https":
                c = _lsp_http.HTTPSConnection(phost, pport, timeout=15,
                                              context=self._tls())
                c.set_tunnel(host, port)
            else:
                c = _lsp_http.HTTPConnection(phost, pport, timeout=15)
        elif scheme == "https":
            c = _lsp_http.HTTPSConnection(host, port, timeout=15,
                                          context=self._tls())
        else:
            c = _lsp_http.HTTPConnection(host, port, timeout=15)
        _LSP_TL.c = c
        _LSP_TL.k = key
        _LSP_TL.nb = 0
        return c

    def _req_path(self, url):
        """http 明文经代理时请求行要 absolute-URI；https 走 CONNECT 用原路径。"""
        scheme, host, port, path = self._split(url)
        if scheme == "http" and _sp_proxy_addr():
            hp = host if port == 80 else "%s:%d" % (host, port)
            return "http://%s%s" % (hp, path)
        return path

    @staticmethod
    def _drop():
        c = getattr(_LSP_TL, "c", None)
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
        _LSP_TL.c = None
        _LSP_TL.k = None
        _LSP_TL.nb = 0

    @staticmethod
    def _mark_bad(it, url, seconds=20.0):
        try:
            it.setdefault("_bad", {})[url] = time.time() + seconds
        except Exception:
            pass

    def _pick_url(self, it):
        """挑一个当前没被标记坏的节点，轮询摊开。"""
        urls = it.get("urls") or []
        if not urls:
            return ""
        if len(urls) == 1:
            return urls[0]
        bad = it.setdefault("_bad", {})
        now = time.time()
        n = int(it.get("_rr") or 0)
        for k in range(len(urls)):
            u = urls[(n + k) % len(urls)]
            if bad.get(u, 0.0) <= now:
                it["_rr"] = n + k + 1
                return u
        # 全都被标记坏了：清空重来，别把整条流卡死
        bad.clear()
        u = urls[n % len(urls)]
        it["_rr"] = n + 1
        return u

    def _maybe_refresh(self, it):
        if not it.get("refresh"):
            return False
        lock = it.setdefault("_rlock", threading.Lock())
        with lock:
            now = time.time()
            # 刷新成功时 15 秒内复用新链；刷新失败时 2 秒后就允许再试，
            # 避免原版冷却期内盲目返回 True 让所有线程拿过期链空转
            gap = 15 if it.get("_refreshed_ok") else 2
            if now - it.get("_refreshed_at", 0) < gap:
                return bool(it.get("_refreshed_ok"))
            it["_refreshed_at"] = now
            it["_refreshed_ok"] = False
            try:
                url, headers = it["refresh"]() or ("", {})
                if isinstance(url, (list, tuple)):
                    urls = [u for u in url if u]
                else:
                    urls = [url] if url else []
                if urls:
                    it["urls"] = urls
                    it["url"] = urls[0]
                    it["headers"] = dict(headers or {})
                    it["_bad"] = {}
                    it["_refreshed_ok"] = True
                    return True
            except Exception:
                pass
            return False

    def _fetch_block(self, it, start, end):
        sh = int(it.get("shift") or 0)
        want = end - start + 1
        if want <= 0:
            return b""
        want_abs = start + sh
        urls = it.get("urls") or []
        if not urls:
            return b""
        attempts = max(3, len(urls) * 2 + 1)
        for attempt in range(attempts):
            url = self._pick_url(it)
            if not url:
                return b""
            h = dict(it.get("headers") or {})
            h["Range"] = "bytes=%d-%d" % (want_abs, want_abs + want - 1)
            h["Accept-Encoding"] = "identity"
            h.setdefault("User-Agent", "Mozilla/5.0")
            try:
                path = self._req_path(url)
                c = self._conn(url)
                c.request("GET", path, headers=h)
                r = c.getresponse()
                if r.status not in (200, 206):
                    try:
                        r.read(8192)
                    except Exception:
                        pass
                    self._drop()
                    self._mark_bad(it, url)
                    self._maybe_refresh(it)
                    continue
                cr = re.match(r'bytes\s+(\d+)-(\d+)/(\d+)',
                              r.getheader('Content-Range') or '', re.I)
                skip = 0
                if r.status == 206:
                    if not cr:
                        self._drop()
                        self._mark_bad(it, url)
                        continue
                    # 代理/CDN 偶尔按自己的边界对齐 Range：只要返回区间覆盖
                    # 所需数据，就按实际起点裁掉前缀，而不是整块丢弃
                    skip = want_abs - int(cr.group(1))
                    if skip < 0 or skip >= want:
                        self._drop()
                        self._mark_bad(it, url)
                        continue
                if cr:
                    it['size'] = int(cr.group(3))
                if r.status == 200 and want_abs:
                    self._drop()
                    self._mark_bad(it, url)
                    continue
                need = want + skip
                buf, got = [], 0
                while got < need:
                    d = r.read(min(131072, need - got))
                    if not d:
                        break
                    buf.append(d)
                    got += len(d)
                if r.status == 200:
                    # 上游忽略 Range 返回全量流时主动断开，避免残留数据污染长连接复用
                    self._drop()
                if got >= need:
                    data = b"".join(buf)[skip:skip + want]
                    it.get("_bad", {}).pop(url, None)
                    # 单连接定流量轮换，避开 CDN 对单连接的限制
                    nb = int(getattr(_LSP_TL, "nb", 0)) + want
                    if self.rotate and nb >= self.rotate:
                        self._drop()
                    else:
                        _LSP_TL.nb = nb
                    return data
                self._drop()
                self._mark_bad(it, url, 45.0)
            except Exception:
                self._drop()
                self._mark_bad(it, url, 45.0)
                if self._maybe_refresh(it):
                    continue
                time.sleep(min(1.0, 0.05 * (attempt + 1)))
                continue
        return b""

    def _total_size(self, it):
        if it.get("size"):
            return it["size"]
        lock = it.setdefault("_slock", threading.Lock())
        with lock:
            if it.get("size"):
                return it["size"]
            sh = int(it.get("shift") or 0)
            for attempt in range(4):
                url = self._pick_url(it)
                if not url:
                    break
                try:
                    h = dict(it.get("headers") or {})
                    h["Range"] = "bytes=%d-%d" % (sh, sh)
                    h["Accept-Encoding"] = "identity"
                    h.setdefault("User-Agent", "Mozilla/5.0")
                    path = self._req_path(url)
                    c = self._conn(url)
                    c.request("GET", path, headers=h)
                    r = c.getresponse()
                    m = re.search(r"/(\d+)\s*$",
                                  r.getheader("Content-Range") or "")
                    if m:
                        it["size"] = int(m.group(1))
                    ct = r.getheader("Content-Type")
                    if ct:
                        it["ctype"] = ct
                    try:
                        r.read(4096)
                    except Exception:
                        pass
                    self._drop()
                    if it.get("size"):
                        break
                except Exception:
                    self._drop()
                    self._mark_bad(it, url, 45.0)
                    if attempt < 3:
                        if self._maybe_refresh(it):
                            continue
                        time.sleep(0.25 * (attempt + 1))
                        continue
        return it.get("size") or 0

    @staticmethod
    def _parse_range(hdr, total):
        start, end = 0, (total - 1 if total else 0)
        if hdr:
            m = re.search(r"bytes=(\d*)-(\d*)", hdr)
            if m:
                s, e = m.group(1), m.group(2)
                if s == "" and e:
                    n = int(e)
                    start = max(0, total - n)
                    end = total - 1
                else:
                    start = int(s or 0)
                    end = int(e) if e else (total - 1 if total else start)
        if total and end >= total:
            end = total - 1
        if end < start:
            end = start
        return start, end

    def _sniff(self, it):
        lock = it.setdefault("_slock", threading.Lock())
        with lock:
            if "_sniffed" in it:
                return
            it["_sniffed"] = True
            head = b""
            try:
                head = self._fetch_range(it, 0, self._chunk(0) - 1) or b""
            except Exception:
                pass
            it["shift"], it["ctype"] = self._sniff_head(
                head, it.get("url") or "")
            if not it["shift"] and len(head) == self._chunk(0):
                self._cache_put(it, 0, head)

    @staticmethod
    def _sniff_head(head, url):
        shift, ctype = 0, ""
        if head:
            i = head.find(b"\x1a\x45\xdf\xa3", 0, 48)
            j = head.find(b"ftyp", 0, 48)
            if j >= 4 and not (8 <= int.from_bytes(head[j - 4:j], "big") <= 64):
                j = -1
            if i >= 0 and (j < 4 or i <= j - 4):
                shift, ctype = i, "video/x-matroska"
            elif j >= 4:
                shift = j - 4
                ctype = ("video/quicktime" if head[j + 4:j + 6] == b"qt"
                         else "video/mp4")
            elif head[:3] == b"FLV":
                ctype = "video/x-flv"
            elif (len(head) >= 377 and head[0] == 0x47
                  and head[188] == 0x47 and head[376] == 0x47):
                ctype = "video/mp2t"
            elif head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3",
                                                    b"\xff\xf2"):
                ctype = "audio/mpeg"
        if not ctype:
            ctype = LocalStreamProxy._ext_mime(url)
        return shift, ctype

    @staticmethod
    def _ext_mime(url):
        ext = os.path.splitext((url or "").split("?")[0].lower())[1]
        return {".mp4": "video/mp4", ".mkv": "video/x-matroska",
                ".flv": "video/x-flv", ".ts": "video/mp2t",
                ".m3u8": "application/vnd.apple.mpegurl",
                ".avi": "video/x-msvideo",
                ".mov": "video/quicktime"}.get(ext, "video/mp4")

    def _fetch_range(self, it, start, end):
        return self._fetch_block(it, start, end)

    def _chunk(self, off):
        if off < (16 << 20):
            return 256 << 10
        return max(65536, int(self.block or (512 << 10)))

    def _cache_get(self, it, p, expected_len):
        clock = it.get("_clock")
        if clock is None:
            hit = it.get("cache", {}).get(p)
            return hit if (hit is not None and len(hit) == expected_len) else None
        with clock:
            hit = it.get("cache", {}).get(p)
            return hit if (hit is not None and len(hit) == expected_len) else None

    def _cache_put(self, it, p, d):
        clock = it.setdefault("_clock", threading.Lock())
        with clock:
            cache = it.get("cache")
            if cache is None or p in cache:
                return
            cache[p] = d
            it["csize"] = it.get("csize", 0) + len(d)
            order = it.setdefault("corder", [])
            order.append(p)
            cap = max(4 << 20, int(self.cache_max or (32 << 20)))
            while it["csize"] > cap and order:
                k = order.pop(0)
                old = cache.pop(k, None)
                if old is not None:
                    it["csize"] -= len(old)

    def _queue_block(self, it, p, b, pool=None):
        want_len = b - p + 1
        clock = it.setdefault("_clock", threading.Lock())
        with clock:
            hit = it.get("cache", {}).get(p)
            if hit is not None and len(hit) == want_len:
                return None
            busy = it.setdefault("busy", {})
            cur = busy.get(p)
            if cur is not None and cur[0] == b and not cur[1].cancelled():
                return cur[1]
            f = (pool or self._pool).submit(self._fetch_block, it, p, b)
            busy[p] = (b, f)

        def _done(ff, p=p, b=b):
            d = b""
            if not ff.cancelled():
                try:
                    d = ff.result()
                except Exception:
                    d = b""
            if d and len(d) == b - p + 1:
                self._cache_put(it, p, d)
            with clock:
                cur2 = it.get("busy", {}).get(p)
                if cur2 is not None and cur2[1] is ff:
                    it["busy"].pop(p, None)

        f.add_done_callback(_done)
        return f

    def _start_warm(self, it):
        if it.get("warm") or self.preload <= 0:
            return
        it["warm"] = True

        def run():
            try:
                self._sniff(it)
                total = self._total_size(it) - int(it.get("shift") or 0)
                if total <= 0:
                    return
                top = min(total, self.preload)
                jobs, p = [], 0
                while p < top:
                    b = min(top - 1, p + self._chunk(p) - 1)
                    jobs.append((p, b))
                    p = b + 1
                for a, b in jobs:
                    self._queue_block(it, a, b, pool=self._warm_pool)
            except Exception:
                pass

        try:
            threading.Thread(target=run, daemon=True).start()
        except Exception:
            pass

    def _pump(self, it, handler, start, end):
        total = end - start + 1
        if total <= 0:
            return True
        wfile = handler.wfile
        bounds, pos = [], start
        while pos <= end:
            b = min(end, pos + self._chunk(pos - start) - 1)
            bounds.append((pos, b))
            pos = b + 1
        n = len(bounds)
        W = max(2, int(self.thread or 6))
        look = min(n, W + max(4, W // 2))
        pending = {}
        idx = 0
        stall = max(4.0, float(self.stall or 10.0))
        give_up = max(stall * 3, float(self.give_up or 120.0))

        def push(i):
            p, b = bounds[i]
            hit = self._cache_get(it, p, b - p + 1)
            if hit is not None:
                pending[p] = hit
                return
            pending[p] = self._queue_block(it, p, b)

        while idx < look:
            push(idx)
            idx += 1

        last_ok = time.time()
        try:
            for k in range(n):
                p, b = bounds[k]
                want_len = b - p + 1
                v = pending.pop(p, None)
                if v is None:
                    v = self._cache_get(it, p, want_len)
                if v is None:
                    v = self._queue_block(it, p, b)

                d = b""
                if isinstance(v, bytes):
                    d = v
                elif v is not None:
                    try:
                        d = v.result(timeout=stall)
                    except Exception:
                        d = b""
                        # 卡住的分片：直接丢掉，换节点重来
                        try:
                            if not v.done():
                                v.cancel()
                        except Exception:
                            pass
                        self._maybe_refresh(it)

                if not d or len(d) != want_len:
                    # 最后再同步补拉一次（会自动换节点）
                    d = self._fetch_block(it, p, b)

                # 关键：单个分片失败不再断流 —— 一直重试到 give_up 秒
                while (not d or len(d) != want_len) and \
                        (time.time() - last_ok) < give_up:
                    time.sleep(0.25)
                    self._maybe_refresh(it)
                    d = self._fetch_block(it, p, b)

                if not d or len(d) != want_len:
                    return False

                self._cache_put(it, p, d)
                try:
                    wfile.write(d)
                    wfile.flush()
                except Exception:
                    return False
                last_ok = time.time()
                while idx < n and len(pending) < look:
                    push(idx)
                    idx += 1
            return True
        finally:
            for v in pending.values():
                if not isinstance(v, bytes) and hasattr(v, "cancel"):
                    try:
                        v.cancel()
                    except Exception:
                        pass

    @staticmethod
    def _empty(handler, code):
        try:
            handler.send_response(code)
            handler.send_header("Content-Length", "0")
            handler.end_headers()
        except Exception:
            pass

    def _handle(self, handler):
        try:
            path = handler.path.split("?")[0].strip("/")
            parts = path.split("/")
            if len(parts) != 2 or parts[0] not in ("s", "probe"):
                self._empty(handler, 404)
                return
            mode, sid = parts
            with self._lock:
                it = self._items.get(sid)
            if not it:
                self._empty(handler, 404)
                return
            if mode == "probe":
                body = self._fetch_range(it, 0, 255)
                handler.send_response(200 if body else 502)
                handler.send_header("Content-Type",
                                    "application/octet-stream")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                if body:
                    handler.wfile.write(body)
                return
            self._sniff(it)
            total = self._total_size(it) - int(it.get("shift") or 0)
            if total <= 0:
                self._empty(handler, 502)
                return
            raw = handler.headers.get("Range") or ""
            first = re.search(r"bytes=(\d+)", raw)
            if first and total and int(first.group(1)) >= total:
                handler.send_response(416)
                handler.send_header("Content-Range", "bytes */%d" % total)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            start, end = self._parse_range(raw, total)
            length = end - start + 1
            has_range = bool(handler.headers.get("Range"))
            handler.send_response(206 if has_range else 200)
            handler.send_header("Content-Type", it.get("ctype")
                                or self._ext_mime(it.get("url") or ""))
            handler.send_header("Accept-Ranges", "bytes")
            handler.send_header("Content-Length", str(length))
            if has_range:
                handler.send_header("Content-Range",
                                    "bytes %d-%d/%d" % (start, end, total))
            handler.end_headers()
            if handler.command == "HEAD":
                return
            if not self._pump(it, handler, start, end):
                handler.close_connection = True
                # 响应头已声明 Content-Length，只设 close_connection 会让播放器
                # 继续等剩余字节直到读超时；直接断开便于其立刻重试/换线路
                try:
                    handler.wfile.flush()
                    handler.connection.shutdown(2)
                except Exception:
                    pass
        except Exception:
            try:
                handler.send_response(500)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
            except Exception:
                pass


class Spider(_BaseSpider):
    # ================= 基础 =================
    def getName(self):
        return "PikPak分享"

    def getDependence(self):
        return []

    def init(self, extend=""):
        self._fav_path_override = ""
        self._fav_url = ""            # fav_file 给的网络地址（只读源）
        self._seed_text = _DEFAULT_FAV_TEXT
        self._fav_session_text = ""   # 远程源下本次会话内编辑过的内容
        self._fav_remote_cache = ""
        self._fav_remote_time = 0.0
        self._fav_ttl = 300
        # 合集站目录：默认官方地址，ext 里可换镜像/代理
        self._catalog_url = ""
        self._catalog_proxy = ""
        self._catalog_ver = ""
        # PikPak 代理：默认借壳子「代理订阅」本地端口 127.0.0.1:6666
        self._pikpak_proxy = _SHELL_PROXY
        # 播放取哪一份：original=原片（默认）/ transcoded=转码版（码率低，
        # 慢网或限速时更顺，代价是画质降一档）
        self._pk_quality = "original"
        # ext 兼容：JSON 里可给 fav_file/download_dir；纯链接文本作收藏种子
        ext_obj = extend
        if isinstance(extend, str) and extend.strip()[:1] in "[{":
            try:
                ext_obj = json.loads(extend)
            except Exception:
                ext_obj = extend
        if isinstance(ext_obj, dict):
            for key in ("pikpakProxy", "pikpak_proxy", "pikpak代理",
                        "pikpak_proxy_addr", "proxy"):
                if key in ext_obj:
                    pv = str(ext_obj.get(key) or "").strip()
                    if not pv:
                        self._pikpak_proxy = ""
                    elif pv.lower() in _PROXY_ON:
                        self._pikpak_proxy = _SHELL_PROXY
                    else:
                        self._pikpak_proxy = pv
                    break
            path = (ext_obj.get("fav_file") or ext_obj.get("favFile")
                    or ext_obj.get("收藏文件") or "")
            folder = (ext_obj.get("download_dir")
                      or ext_obj.get("downloadDir") or "")
            ttl = (ext_obj.get("fav_ttl") or ext_obj.get("favTtl")
                   or ext_obj.get("favCacheTtl") or "")
            try:
                if str(ttl).strip() != "":
                    self._fav_ttl = max(0, int(float(ttl)))
            except (TypeError, ValueError):
                pass
            if path and self._looks_like_url(path):
                # 网络地址：只读源，本地落一份缓存，网断也能用
                self._fav_url = str(path).strip()
            elif path:
                self._fav_path_override = str(path)
            elif folder:
                self._fav_path_override = os.path.join(
                    str(folder), _FAV_FILE_NAME)
            seed = (ext_obj.get("ext") or ext_obj.get("links")
                    or ext_obj.get("shares") or "")
            self._catalog_url = str(
                ext_obj.get("catalog_url") or ext_obj.get("catalogUrl")
                or ext_obj.get("目录地址") or "").strip()
            self._catalog_proxy = str(
                ext_obj.get("catalog_proxy") or ext_obj.get("catalogProxy")
                or ext_obj.get("目录代理") or "").strip()
            qv = (ext_obj.get("pikpakQuality")
                  or ext_obj.get("pikpak_quality")
                  or ext_obj.get("pikpak画质") or "")
            if str(qv).strip():
                self._pk_quality = str(qv).strip().lower()
            self._stream_proxy = _as_flag(
                ext_obj.get("streamProxy") if "streamProxy" in ext_obj
                else (ext_obj.get("stream_proxy")
                      if "stream_proxy" in ext_obj
                      else ext_obj.get("本地代理")), False)
            if seed:
                self._seed_text = self._seed_from_ext(seed)
        elif isinstance(extend, str) and "mypikpak.com/s/" in extend:
            self._seed_text = self._seed_from_ext(extend)
        elif isinstance(extend, str) and self._looks_like_url(extend.strip()):
            # ext 直接写一个网络地址：整份收藏从网上拉
            self._fav_url = extend.strip()
        # 没配（或配成 0/空）为直连；全局只认最近一次 init 的配置
        global _PK_PROXY
        _PK_PROXY = self._pikpak_proxy or ""
        self._fav_path = ""
        self.search_keyword = ""
        self._fav_style = "list"
        self._catalog_cache = None
        self._catalog_time = 0
        self._pass_tokens = {}
        self._search_candidates = None
        self._search_endpoint = ""
        self._cse_token = ""
        self._cse_token_time = 0
        self._cse_libv = _CSE_LIBV
        # 播放默认直接给 PikPak 直链（和 GetAV 一致）；
        # ext 里 "streamProxy": 1 才启用本地分片代理；
        # 配了 pikpakProxy 时 CDN 本身也要走代理，playerContent 会自动中转
        if not hasattr(self, "_stream_proxy"):
            self._stream_proxy = False
        self.device = hashlib.md5(b"pikpak-fans-spider").hexdigest()
        self.token = ""
        self._ua = self._build_ua()

    def _ensure_state(self):
        if not hasattr(self, "search_keyword"):
            self.init("")

    def _seed_from_ext(self, seed):
        if isinstance(seed, (list, tuple)):
            seed = "\n".join(str(x) for x in seed)
        text = str(seed or "").strip()
        if not text:
            return _DEFAULT_FAV_TEXT
        # links 直接给一个网络地址：拉回来当种子（失败就退回内置文本）
        if self._looks_like_url(text) and "\n" not in text:
            fetched = self._fetch_remote_text(text, timeout=15)
            if fetched is not None:
                return fetched if fetched.endswith("\n") else fetched + "\n"
            return _DEFAULT_FAV_TEXT
        # ext 里 | 是多链接分隔符，落盘时一行一个
        lines = [p.strip() for p in re.split(r"[|\r\n;]+", text) if p.strip()]
        return "\n".join(lines) + "\n"

    # ================= 首页 / 分类 =================
    def homeContent(self, filter):
        self._ensure_state()
        return {
            "class": [{"type_id": tid, "type_name": name}
                      for tid, name in _CATEGORIES],
            # 固定筛选（协议综合演示的 filters 写法）：只挂在分享收藏分类
            "filters": {
                "favorites": [
                    {
                        "key": "mode",
                        "name": "收藏管理",
                        "value": [
                            {"n": "分享列表", "v": "list"},
                            {"n": "收藏管理", "v": "manage"},
                        ],
                    },
                    {
                        "key": "style",
                        "name": "展示样式",
                        "value": [
                            {"n": "列表", "v": "list"},
                            {"n": "1:1", "v": "square"},
                            {"n": "圆形", "v": "oval"},
                            {"n": "大图", "v": "rect"},
                            {"n": "默认", "v": "all"},
                        ],
                    },
                ]
            },
            "list": [],
        }

    def homeVideoContent(self):
        # 目录全量较大，首页不预拉，进分类时再加载并缓存
        return {"list": []}

    def categoryContent(self, tid, pg, filter, extend):
        return self._apply_global_style(
            self._category_content(tid, pg, filter, extend))

    def _category_content(self, tid, pg, filter, extend):
        self._ensure_state()
        pg = self._safe_page(pg)
        tid = str(tid or "all")
        extend = self._safe_extend(extend)
        try:
            if tid == "favorites":
                return self._favorites_content(pg, extend)
            if tid.startswith("share|"):
                share_id, pass_code, share_name, style = \
                    self._parse_pack_id(tid)
                self._fav_style = style
                files = self._root_files(share_id, pass_code)
                cards = self._dir_cards(share_id, pass_code, files,
                                        share_name, share_name, "root")
                cards = [self._style_item(c, style) for c in cards]
                return self._page(cards, 1, 1, len(cards))
            if tid.startswith("dir|"):
                (share_id, pass_code, parent_id, style,
                 dir_name, share_name) = self._parse_dir_id(tid)
                self._fav_style = style
                files = self._list_dir(share_id, pass_code, parent_id)
                cards = self._dir_cards(share_id, pass_code, files,
                                        dir_name, share_name, parent_id)
                cards = [self._style_item(c, style) for c in cards]
                return self._page(cards, 1, 1, len(cards))
            slug = "all" if tid == "root" else tid
            if slug in _CAT_LABEL:
                items = self._catalog_items(slug)
                total = len(items)
                pagecount = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
                chunk = items[(pg - 1) * _PAGE_SIZE: pg * _PAGE_SIZE]
                return self._page([self._catalog_card(it) for it in chunk],
                                  pg, pagecount, total)
            return self._page([], pg, 1, 0)
        except Exception as e:
            msg = str(e) or type(e).__name__
            return self._page([{
                "vod_id": "err",
                "vod_name": "加载失败",
                "vod_pic": _LOGO,
                "vod_remarks": msg[:60],
                "vod_content": msg[:300],
                "vod_tag": "file",
            }], 1, 1, 1)

    def detailContent(self, ids):
        self._ensure_state()
        vid = str(ids[0]) if ids else ""
        if vid.startswith("share|"):
            share_id, pass_code, name, _style = self._parse_pack_id(vid)
            episodes, videos, images = [], 0, 0
            try:
                root_files = self._root_files(share_id, pass_code)
                for f in root_files:
                    card = self._file_card(share_id, pass_code, f,
                                           name, name)
                    if card and card.get("vod_tag") == "file":
                        if card["vod_name"].lower().endswith(_IMAGE_EXT):
                            images += 1
                        else:
                            videos += 1
                            label = re.sub(r"[$#]", " ",
                                           card["vod_name"])
                            episodes.append(label + "$" + card["vod_id"])
                if images:
                    episodes.append(
                        "图片合集（%d张）$%s" % (
                            images,
                            self._pics_dir_id(share_id, pass_code,
                                              "root", name, name)))
            except Exception:
                episodes = []
            if not episodes:
                episodes = ["打开分享目录$" + vid]
            content = "\n".join(x for x in [
                "分享：" + name if name else "",
                "目录：" + name if name else "",
                "链接：https://mypikpak.com/s/" + share_id
                + (("?pass_code=" + pass_code) if pass_code else ""),
                "根目录：视频 %d 个，图片 %d 张" % (videos, images)
                if (videos or images) else "",
            ] if x)
            return {"list": [{
                "vod_id": vid,
                "vod_name": name or "PikPak分享",
                "vod_pic": _LOGO,
                "vod_remarks": name or "",
                "vod_content": content,
                "vod_play_from": "PikPak",
                "vod_play_url": "#".join(episodes),
            }]}
        if vid.startswith("picsdir|"):
            return {"list": [self._pics_dir_detail(vid)]}
        share_id, pass_code, file_id, name, ctx = \
            self._parse_file_id(vid)
        is_image = name.lower().endswith(_IMAGE_EXT)
        label = re.sub(r"[$#]", " ", name) or ("查看图片" if is_image
                                               else "播放")
        episode = label + "$" + vid
        if is_image:
            # 协议综合演示的图片协议：集数直接给 pics://直链
            url = self._resolve_file_url(share_id, pass_code, file_id)
            if url:
                episode = label + "$pics://" + url
        content = "\n".join(x for x in [
            "分享：" + ctx["share"] if ctx.get("share") else "",
            "目录：" + ctx["dir"] if ctx.get("dir") else "",
            "文件：" + name if name else "",
            "大小：" + ctx["size"] if ctx.get("size") else "",
            "链接：https://mypikpak.com/s/" + share_id
            + (("?pass_code=" + pass_code) if pass_code else "")
            if share_id else "",
        ] if x)
        return {"list": [{
            "vod_id": vid,
            "vod_name": name or "PikPak",
            "vod_pic": ctx.get("pic") or _LOGO,
            "vod_remarks": (ctx.get("dir") or "").rsplit("/", 1)[-1],
            "vod_content": content,
            "vod_play_from": "PikPak",
            "vod_play_url": episode,
        }]}

    def searchContent(self, key, quick, pg="1"):
        self._ensure_state()
        pg = self._safe_page(pg)
        cards, total, pagecount, _source = self._search(str(key or ""), pg)
        return self._apply_global_style(
            self._page(cards, pg, pagecount, total))

    def playerContent(self, flag, id, vipFlags):
        self._ensure_state()
        if str(id or "").startswith("pics://"):
            return {"parse": 0, "jx": 0, "url": str(id), "header": {}}
        if str(id or "").startswith("picsdir|"):
            urls = self._pics_dir_urls(str(id))
            # 多图 pics 协议：playerContent 返回
            # pics://url1&&url2&&url3（&& 分隔）
            return {"parse": 0, "jx": 0,
                    "url": "pics://" + "&&".join(urls) if urls else "",
                    "header": ""}
        share_id, pass_code, file_id, name, _ctx = \
            self._parse_file_id(id)
        urls = self._resolve_file_urls(share_id, pass_code, file_id)
        url = urls[0] if urls else ""
        if url and name.lower().endswith(_IMAGE_EXT):
            return {"parse": 0, "jx": 0, "url": "pics://" + url,
                    "header": {}}
        if url:
            # 播放：默认直接把 PikPak 直链交给壳子（和 GetAV 的 PikPak
            # 播放一模一样），壳子拿到 http 直链直接播，不经本地代理。
            # 之前默认走本地代理，代理这台机器解析不了 CDN 域名时
            # 整条线直接 502，点了就播不了。
            #
            # ext 里写 "streamProxy": 1 才走下面的本地分片代理
            # （多线程预读 + 直链过期自动重解析），并且先探一下
            # 代理能不能取到流，取不到就自动退回直链，不会再卡死。
            # 配了 pikpakProxy（默认 127.0.0.1:6666）时 CDN 也只能经代理拿，
            # 所以自动启用本地中转：壳子播本地地址，取流由本进程走代理。
            if self._stream_proxy or _proxy_addr():
                try:
                    proxy = LocalStreamProxy.instance()

                    def _refresh():
                        fresh = self._resolve_file_urls(
                            share_id, pass_code, file_id)
                        return fresh, {"User-Agent": self._ua}

                    sid = proxy.register(urls, {"User-Agent": self._ua},
                                         refresh=_refresh)
                    if sid and proxy.probe(sid):
                        return {"parse": 0, "jx": 0,
                                "url": "%s/s/%s" % (proxy.base_url(), sid),
                                "header": {"User-Agent": self._ua}}
                except Exception:
                    pass
        return {"parse": 0, "jx": 0, "url": url,
                "header": {"User-Agent": self._ua,
                           "Referer": "https://mypikpak.com/"} if url else {}}

    @staticmethod
    def _group_renditions(info):
        """把 file_info 里的直链按「文件大小 f」分组。

        坑：medias 里不只有原片，还会带转码版（category=transcoded），
        大小和原片完全不同。把不同版本的字节混着取，播放器拿到的是
        拼坏的片子（花屏/音画不同步/直接打不开）。同一组才是同一份
        数据的不同 CDN 节点，才可以轮换。
        """
        size = 0
        try:
            size = int(info.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        buckets, cats = {}, {}

        def _add(u, f, cat):
            if not u:
                return
            if u not in buckets.setdefault(f, []):
                buckets[f].append(u)
            cats.setdefault(f, set()).add(cat)

        web = info.get("web_content_link") or ""
        if web:
            _add(web, size, "original")
        for m in (info.get("medias") or []):
            try:
                u = ((m.get("link") or {}).get("url") or "")
            except Exception:
                u = ""
            if not u:
                continue
            try:
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
            except Exception:
                qs = {}
            try:
                f = int((qs.get("f") or ["0"])[0] or 0)
            except (TypeError, ValueError):
                f = 0
            cat = str((qs.get("category") or [""])[0] or "")
            _add(u, f or size, cat)
        return size, buckets, cats

    def _pick_rendition(self, size, buckets, cats, want="original"):
        """选哪一份：original=原片，transcoded=转码版（码率低，慢网更顺）。"""
        if not buckets:
            return []
        want = str(want or "original").lower()
        pick = None
        if want in ("transcoded", "transcode", "转码", "低码率", "small"):
            cand = [f for f in buckets if f and f != size]
            pick = min(cand) if cand else None
        if pick is None:
            if size and size in buckets:
                pick = size
            else:
                orig = [f for f, c in cats.items() if "original" in c]
                if orig:
                    pick = max(orig)
                else:
                    pick = max(buckets)
        urls, seen = [], set()
        for u in buckets.get(pick) or []:
            if u in seen:
                continue
            seen.add(u)
            urls.append(u)
        return urls

    def _resolve_file_urls(self, share_id, pass_code, file_id):
        """取这个文件所有可用的直链（同一份数据的多个 CDN 节点）。

        ext 里 pikpakQuality 可切版本：
          不写/original → 原片（默认，画质最好）
          transcoded    → 转码版（码率低很多，慢网/限速时更顺）
        """
        if not share_id or not file_id:
            return []
        try:
            if not self.token:
                self._refresh_captcha("GET:/drive/v1/share/file_info")
            pass_token = self._pass_tokens.get(share_id, "")
            if not pass_token:
                try:
                    self._share_root(share_id, pass_code)
                    pass_token = self._pass_tokens.get(share_id, "")
                except Exception:
                    pass
            qs = urllib.parse.urlencode({
                "share_id": share_id, "file_id": file_id,
                "pass_code_token": pass_token})
            j = self._req(
                "https://api-drive.mypikpak.net/drive/v1/share/file_info?"
                + qs)
            info = (j or {}).get("file_info") or {}
            size, buckets, cats = self._group_renditions(info)
            return self._pick_rendition(
                size, buckets, cats, getattr(self, "_pk_quality", "original"))
        except Exception:
            return []

    def _resolve_file_url(self, share_id, pass_code, file_id):
        urls = self._resolve_file_urls(share_id, pass_code, file_id)
        return urls[0] if urls else ""

    # ================= Action（道长 action 测试的写法） =================
    def action(self, action_str):
        self._ensure_state()
        try:
            obj = json.loads(action_str)
            act = obj.get("action", action_str)
            value = obj.get("value", "")
        except (TypeError, ValueError):
            act, value = action_str, ""

        if act in ("管理收藏", "多行编辑"):
            return self._handle_manage(value)
        if act in ("收藏搜索", "输入刷新列表"):
            return self._handle_search_input(value)
        if act == "样式切换":
            return self._handle_style_menu(value)
        if act == "清除搜索":
            self.search_keyword = ""
            return {"action": {"actionId": "__refresh_list__"},
                    "toast": "已清除搜索"}
        return "py动作: %s" % act

    def _handle_manage(self, value):
        """多行编辑：无值时返回 edit 弹窗，有值时落盘到 Download 并刷新。"""
        text, submitted = self._extract_value(
            value, ("content", "text", "value", "links"))
        if not submitted:
            return {"action": self._manage_config(self._read_fav_text())}
        try:
            path = self._write_fav_text(text)
        except Exception as e:
            return {"toast": "保存失败: %s" % e}
        self.search_keyword = ""
        if getattr(self, "_fav_url", ""):
            return {
                "action": {"actionId": "__refresh_list__"},
                "toast": "已保存到本地 %s（网络收藏只读，本次已生效）" % path,
            }
        return {
            "action": {"actionId": "__refresh_list__"},
            "toast": "已保存到 %s" % path,
        }

    def _handle_search_input(self, value):
        """输入框 + 刷新列表：分享收藏在第一分类，宿主刷新后
        回到第一项正好还是分享收藏，直接显示搜索结果。"""
        keyword, submitted = self._extract_value(
            value, ("keyword", "q", "wd", "text", "refresh_text"))
        if not submitted:
            return {"action": self._search_config()}
        self.search_keyword = keyword.strip()
        if not self.search_keyword:
            return {"action": {"actionId": "__refresh_list__"},
                    "toast": "已清除搜索"}
        return {"action": {"actionId": "__refresh_list__"},
                "toast": "正在搜索: %s" % self.search_keyword}

    @staticmethod
    def _extract_value(value, keys):
        """返回 (文本, 是否为提交)。dict 带字段即提交（哪怕清空）。"""
        if isinstance(value, dict):
            for k in keys:
                if k in value:
                    return str(value.get(k) or ""), True
            return "", False
        if isinstance(value, str):
            s = value.strip()
            if s[:1] == "{":
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        return Spider._extract_value(obj, keys)
                except Exception:
                    pass
            return value, bool(s)
        if value:
            return str(value), True
        return "", False

    # ================= 分享收藏 =================
    def _style_item(self, item, style=None):
        # 单项样式由全局样式统一改写（_apply_global_style），
        # 这里只保留占位，兼容旧调用。
        return dict(item)

    # ---- 全局列表样式（筛选单选切换，持久化，全局生效） ----
    def _style_candidates(self):
        if getattr(self, "_fav_path_override", ""):
            return [os.path.join(os.path.dirname(self._fav_path_override),
                                 _STYLE_FILE_NAME)]
        paths = [os.path.join(d, _STYLE_FILE_NAME) for d in _FAV_DIRS]
        if not (os.path.isdir("/sdcard")
                or os.path.isdir("/storage/emulated/0")):
            paths.append(os.path.join("Download", _STYLE_FILE_NAME))
        return paths

    def _load_style(self):
        for path in self._style_candidates():
            try:
                if os.path.isfile(path):
                    with open(path, "r", encoding="utf-8") as f:
                        key = str((json.load(f) or {}).get("style") or "")
                    if key in _STYLE_KEYS:
                        return key
            except Exception:
                continue
        return _DEFAULT_STYLE

    def _save_style(self, key):
        for path in self._style_candidates():
            try:
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"style": key}, f, ensure_ascii=False)
                os.replace(tmp, path)
                return True
            except Exception:
                continue
        return False

    def _apply_global_style(self, data):
        """所有列表页返回前统一改写每一项的 style，全局生效。"""
        try:
            if not isinstance(data, dict):
                return data
            rows = data.get("list")
            if not isinstance(rows, list):
                return data
            key = self._load_style()
            opt = next(o for o in _STYLE_OPTIONS if o[0] == key)
            for it in rows:
                if isinstance(it, dict):
                    if key == "all":
                        it.pop("style", None)
                    else:
                        it["style"] = {"type": opt[3], "ratio": opt[4]}
        except Exception:
            pass
        return data

    def _style_menu_config(self):
        current = self._load_style()
        return {
            "actionId": "样式切换",
            "type": "menu",
            "title": "切换列表样式（全局生效）",
            "option": [{"name": name, "action": key}
                       for key, name, _d, _t, _r in _STYLE_OPTIONS],
            "selectedIndex": _STYLE_KEYS.index(current),
        }

    def _style_menu_item(self):
        current = self._load_style()
        name = next(o[1] for o in _STYLE_OPTIONS if o[0] == current)
        return {
            "vod_id": json.dumps(self._style_menu_config(),
                                 ensure_ascii=False),
            "vod_name": "点击切换列表样式：" + name,
            "vod_pic": _LOGO,
            "vod_remarks": "展示样式",
            "vod_tag": "action",
        }

    def _handle_style_menu(self, value):
        """道长 action 单选菜单：选中后持久化并刷新列表。"""
        key = ""
        if isinstance(value, dict):
            key = str(value.get("action") or value.get("value")
                      or value.get("key") or "")
        elif value:
            key = str(value).strip()
        if key not in _STYLE_KEYS:
            return {"action": self._style_menu_config()}
        self._save_style(key)
        name = next(o[1] for o in _STYLE_OPTIONS if o[0] == key)
        return {"action": {"actionId": "__refresh_list__"},
                "toast": "已切换列表样式：" + name}

    def _search_list_content(self, pg, style=None):
        cards, total, pagecount, source = self._search(
            self.search_keyword, pg)
        header = []
        if pg == 1:
            header = [self._search_item(source),
                      self._clear_search_item()]
            if not cards:
                header.append({
                    "vod_id": "no-result",
                    "vod_name": "没有搜到「%s」" % self.search_keyword,
                    "vod_pic": _LOGO,
                    "vod_remarks": source,
                    "vod_tag": "file",
                })
        items = [self._style_item(x, style) for x in header + cards]
        return self._page(items, pg, pagecount, total + len(header))

    def _favorites_content(self, pg, extend):
        mode = str(extend.get("mode") or extend.get("manage") or "list")
        style = str(extend.get("style") or "")
        if style in _STYLE_KEYS:
            self._save_style(style)
        else:
            style = self._load_style()
        self._fav_style = style
        if mode in ("manage", "收藏管理", "1", "true"):
            # 收藏管理筛选下只显示一条管理项
            return self._page(
                [self._style_item(self._manage_item(), style)], 1, 1, 1)
        if self.search_keyword:
            return self._search_list_content(pg, style)
        if pg > 1:
            return self._page([], pg, 1, 0)
        cards = [self._search_item("Google搜索")]
        favs = self._favorite_cards()
        cards.extend(favs)
        if not favs:
            cards.append({
                "vod_id": "no-fav",
                "vod_name": "暂无收藏链接，请切换上方筛选到「收藏管理」添加",
                "vod_pic": _LOGO,
                "vod_remarks": self._fav_remark(),
                "vod_tag": "file",
            })
        cards = [self._style_item(x, style) for x in cards]
        return self._page(cards, 1, 1, len(cards))

    def _fav_remark(self):
        if getattr(self, "_fav_url", ""):
            return "网络收藏"
        return "Download/" + _FAV_FILE_NAME

    def _manage_config(self, text):
        if getattr(self, "_fav_url", ""):
            msg = ("每行一条：标题,链接（中英文逗号均可），也可只写链接\n"
                   "带提取码：标题,链接,Ab12 或 标题,链接 提取码:Ab12\n"
                   "当前收藏来自网络地址（只读）：编辑结果保存在本地，"
                   "要永久生效请改那个地址上的文件")
        else:
            msg = ("每行一条：标题,链接（中英文逗号均可），也可只写链接\n"
                   "带提取码：标题,链接,Ab12 或 标题,链接 提取码:Ab12\n"
                   "保存后写入手机 Download/%s" % _FAV_FILE_NAME)
        return {
            "actionId": "管理收藏",
            "type": "edit",
            "id": "content",
            "title": "点击管理Pikpak分类链接",
            "msg": msg,
            "tip": "每行一条：标题,链接[,提取码]",
            "value": text,
            "height": 400,
        }

    def _manage_item(self):
        return {
            "vod_id": json.dumps(
                self._manage_config(self._read_fav_text()),
                ensure_ascii=False),
            "vod_name": "点击管理Pikpak分类链接",
            "vod_pic": _LOGO,
            "vod_remarks": self._fav_remark(),
            "vod_tag": "action",
            "style": {"type": "list", "ratio": 1.0},
        }

    def _search_config(self):
        return {
            "actionId": "收藏搜索",
            "id": "keyword",
            "type": "input",
            "title": "搜索 PikPak 分享",
            "tip": "请输入关键词，如创作者名 / 番号 / @账号",
            "value": self.search_keyword,
            "msg": "Google搜索，提交后刷新本列表显示结果",
        }

    def _search_item(self, source=""):
        name = "点击搜索 PikPak 分享"
        if self.search_keyword:
            name += "：" + self.search_keyword
        return {
            "vod_id": json.dumps(self._search_config(),
                                 ensure_ascii=False),
            "vod_name": name,
            "vod_pic": _LOGO,
            "vod_remarks": source or "Google搜索",
            "vod_tag": "action",
            "style": {"type": "list", "ratio": 1.0},
        }

    @staticmethod
    def _clear_search_item():
        return {
            "vod_id": "清除搜索",
            "vod_name": "✕ 清除搜索",
            "vod_pic": _LOGO,
            "vod_remarks": "",
            "vod_tag": "action",
            "style": {"type": "list", "ratio": 1.0},
        }

    def _favorite_cards(self):
        cards = []
        for sh in self._parse_fav_text(self._read_fav_text()):
            link = sh.get("url") or (
                "https://mypikpak.com/s/" + sh["share_id"])
            cards.append(self._pack_card(
                sh["name"] or "PikPak分享", sh["share_id"],
                sh["pass_code"], _LOGO, link))
        return cards

    def _fav_text_from_json(self, raw):
        """远程/本地收藏也可以是 JSON：数组或 {links:[...]} 都认。"""
        try:
            obj = json.loads(raw)
        except Exception:
            return None
        if isinstance(obj, dict):
            picked = None
            for key in ("links", "list", "shares", "data", "items"):
                if isinstance(obj.get(key), list):
                    picked = obj.get(key)
                    break
            obj = picked if picked is not None else [obj]
        if not isinstance(obj, list):
            return None
        lines = []
        for it in obj:
            if isinstance(it, str):
                lines.append(it)
                continue
            if not isinstance(it, dict):
                continue
            url = (it.get("url") or it.get("link") or it.get("share_url")
                   or it.get("shareUrl") or "")
            sid = (it.get("share_id") or it.get("shareId")
                   or it.get("id") or "")
            name = (it.get("name") or it.get("title") or "")
            code = (it.get("pass_code") or it.get("passCode")
                    or it.get("code") or "")
            if url:
                line = ("%s,%s" % (name, url)) if name else str(url)
            elif sid:
                line = ("%s,%s" % (name, sid)) if name else str(sid)
            else:
                continue
            if code:
                line += ",%s" % code
            lines.append(line)
        if not lines:
            return None
        return "\n".join(lines) + "\n"

    def _parse_fav_text(self, text):
        raw = str(text or "").strip()
        if raw[:1] in "[{":
            converted = self._fav_text_from_json(raw)
            if converted is not None:
                text = converted
        shares = []
        for line in str(text or "").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            one = self._parse_fav_line(line)
            if one:
                shares.append(one)
        for i, sh in enumerate(shares):
            if not sh["name"]:
                sh["name"] = "分享%d" % (i + 1)
        return shares

    def _parse_fav_line(self, line):
        """一行收藏：标题,链接[,提取码] / 纯链接 / 裸 share_id。

        提取码支持数字、英文、数字英文混合，可单独写在链接后面：
        标题,链接,Ab12 / 标题,链接 Ab12 / 标题,链接 提取码:Ab12
        """
        # 链接出现的位置决定标题边界，标题里带逗号也不怕；
        # 链接本身到逗号/空格为止，后面跟的可能是单独提取码
        m = re.search(r"https?://[^\s,，]+|mypikpak\.com/s/[^\s,，]+",
                      line)
        if m:
            title = line[:m.start()].strip().rstrip(",，@").strip()
            one = self._parse_one(m.group(0), title)
            tail = line[m.end():].strip()
            if one and tail and not one["pass_code"]:
                code = self._extract_pass_code(tail, bare=True)
                if code:
                    one["pass_code"] = code
                    sep = "&" if "?" in one["url"] else "?"
                    one["url"] += sep + "pass_code=" + code
            return one
        # 无完整链接：标题,share_id,提取码 / share_id,提取码 / 纯 share_id
        parts = [x.strip() for x in re.split(r"[,，]", line)]
        parts = [x for x in parts if x]
        if len(parts) >= 3:
            one = self._parse_one(parts[1], parts[0])
            if one and not one["pass_code"]:
                code = self._extract_pass_code(parts[2], bare=True)
                if code:
                    one["pass_code"] = code
                    one["url"] += "?pass_code=" + code
            return one
        if len(parts) == 2:
            # share_id,提取码（第一段像 share_id 且第二段像提取码）
            if (re.fullmatch(r"[A-Za-z0-9_\-]{6,64}", parts[0])
                    and re.fullmatch(r"[A-Za-z0-9]{4,16}", parts[1])):
                return self._parse_one(parts[0] + "$$$" + parts[1])
            return self._parse_one(parts[1], parts[0])
        return self._parse_one(line)

    # ---- Download 持久化（支持本地文件 + 网络地址） ----
    @staticmethod
    def _looks_like_url(value):
        s = str(value or "").strip().lower()
        return (s.startswith("http://") or s.startswith("https://")
                or s.startswith("ftp://"))

    def _fav_candidates(self):
        if self._fav_path_override:
            return [self._fav_path_override]
        paths = [os.path.join(d, _FAV_FILE_NAME) for d in _FAV_DIRS]
        if not (os.path.isdir("/sdcard")
                or os.path.isdir("/storage/emulated/0")):
            paths.append(os.path.join("Download", _FAV_FILE_NAME))
        return paths

    def _local_fav_file(self):
        """远程收藏模式下，本地文件的落点（缓存 + 编辑保存）。"""
        if self._fav_path_override:
            return self._fav_path_override
        for d in _FAV_DIRS:
            if os.path.isdir(d):
                return os.path.join(d, _FAV_FILE_NAME)
        if os.path.isdir("/sdcard") or os.path.isdir("/storage/emulated/0"):
            return os.path.join(_FAV_DIRS[0], _FAV_FILE_NAME)
        return os.path.join("Download", _FAV_FILE_NAME)

    def _fetch_remote_text(self, url, timeout=15):
        """拉网络收藏；成功返回文本，失败返回 None（绝不抛）。"""
        try:
            text = self._http_request_text(
                str(url).strip(), _SHARE_BASE + "/?lang=zh", timeout)
        except Exception:
            return None
        text = str(text or "")
        if not text.strip():
            return None
        # 顺手挡掉把 HTML 当收藏文件的情况
        head = text.lstrip()[:1].lower()
        if head == "<":
            return None
        return text

    def _remote_fav_text(self, force=False):
        """远程收藏带缓存：TTL 内直接用内存，失败退回本地缓存/种子。"""
        now = time.time()
        if (not force and self._fav_remote_cache
                and now - self._fav_remote_time < self._fav_ttl):
            return self._fav_remote_cache
        text = self._fetch_remote_text(self._fav_url)
        if text is not None:
            self._fav_remote_cache = text
            self._fav_remote_time = now
            # 落一份本地缓存，网断了、域名挂了也能继续用
            try:
                self._cache_remote_text(text)
            except Exception:
                pass
            return text
        # 网络失败：内存 → 本地缓存 → 种子
        if self._fav_remote_cache:
            return self._fav_remote_cache
        cache_path = self._remote_cache_file()
        try:
            if cache_path and os.path.isfile(cache_path):
                with open(cache_path, "r", encoding="utf-8",
                          errors="ignore") as f:
                    text = f.read()
                if text.strip():
                    self._fav_remote_cache = text
                    self._fav_remote_time = now
                    return text
        except Exception:
            pass
        # 都没有：自定义种子还能用，内置示例就别拿出来冒充收藏了
        seed = self._seed_text or ""
        if seed.strip() and seed != _DEFAULT_FAV_TEXT:
            return seed
        return ""

    def _remote_cache_file(self):
        path = self._local_fav_file()
        folder = os.path.dirname(path) or "."
        name = os.path.basename(path) or _FAV_FILE_NAME
        return os.path.join(folder, "." + name + ".remote.cache")

    def _cache_remote_text(self, text):
        path = self._remote_cache_file()
        folder = os.path.dirname(path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)

    def _read_fav_text(self):
        # ① 网络收藏源优先（只读），本次会话内编辑过的内容排在它前面
        if getattr(self, "_fav_url", ""):
            if self._fav_session_text:
                return self._fav_session_text
            return self._remote_fav_text()
        for path in self._fav_candidates():
            try:
                if os.path.isfile(path):
                    with open(path, "r", encoding="utf-8",
                              errors="ignore") as f:
                        self._fav_path = path
                        return f.read()
            except Exception:
                continue
        # 文件不存在：用内置/种子链接，并尝试落盘到 Download
        text = self._seed_text
        try:
            self._write_fav_text(text)
        except Exception:
            pass
        return text

    def _write_fav_text(self, text):
        text = str(text or "")
        if text and not text.endswith("\n"):
            text += "\n"
        # 网络地址是只读源：编辑落到本地文件，并在本次会话内优先生效，
        # 不至于「改完一刷新又变回去」。
        if getattr(self, "_fav_url", ""):
            local = self._local_fav_file()
            folder = os.path.dirname(local)
            try:
                if folder and not os.path.isdir(folder):
                    os.makedirs(folder, exist_ok=True)
                tmp = local + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, local)
            except Exception as e:
                raise IOError("本地收藏文件不可写: %s" % e)
            self._fav_session_text = text
            self._fav_path = local
            return local
        candidates = self._fav_candidates()
        if self._fav_path and self._fav_path not in candidates:
            candidates.insert(0, self._fav_path)
        last_err = None
        for path in candidates:
            folder = os.path.dirname(path)
            # 不在非安卓环境里硬造 /sdcard
            if path.startswith("/sdcard/") and not os.path.isdir("/sdcard"):
                continue
            if (path.startswith("/storage/")
                    and not os.path.isdir("/storage/emulated/0")):
                continue
            try:
                if folder and not os.path.isdir(folder):
                    os.makedirs(folder, exist_ok=True)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, path)
                self._fav_path = path
                return path
            except Exception as e:
                last_err = e
                continue
        raise last_err or IOError("Download 目录不可写")

    # ================= 合集站目录 =================
    def _catalog_items(self, slug):
        items = self._catalog()
        if slug == "all":
            return items
        if slug == "recent":
            cutoff = int(time.time() * 1000) - _RECENT_MS
            return [it for it in items if it["activity_ms"] >= cutoff]
        return [it for it in items if it["category"] == slug]

    def _catalog(self):
        now = time.time()
        if (self._catalog_cache is not None
                and now - self._catalog_time < _CATALOG_TTL):
            return self._catalog_cache
        last_err = None
        resources = None
        # 第一轮：带版本号（CDN 正常缓存路径，最不容易被 Cloudflare 当爬虫）
        if not getattr(self, "_catalog_ver", ""):
            self._refresh_catalog_ver()
        for url in self._catalog_urls(first=True):
            try:
                raw = self._http_get_text(
                    url, _SHARE_BASE + "/?lang=zh", timeout=30)
                resources = self._decode_catalog(raw)
                if resources:
                    break
                resources = None
            except Exception as e:
                last_err = e
                resources = None
        # 第二轮：版本号可能过期，重新取一次再试
        if resources is None:
            self._refresh_catalog_ver()
            for url in self._catalog_urls(first=False):
                try:
                    raw = self._http_get_text(
                        url, _SHARE_BASE + "/?lang=zh", timeout=30)
                    resources = self._decode_catalog(raw)
                    if resources:
                        break
                    resources = None
                except Exception as e:
                    last_err = e
                    resources = None
        if resources is None:
            # 目录接口被拦：先用上次落盘的目录，保证源还能用
            disk = self._load_catalog_disk()
            if disk:
                self._catalog_cache = disk
                self._catalog_time = now
                return disk
            if self._catalog_cache:
                return self._catalog_cache
            raise ValueError(
                "合集站目录暂时拉不到（%s）——挂代理或稍后重试，"
                "分享收藏和搜索不受影响"
                % (str(last_err)[:60] if last_err else "网络异常"))
        blocked = self._blocked_share_ids()
        items = []
        for res in resources:
            try:
                item = self._normalize_resource(res, blocked)
            except Exception:
                item = None
            if item:
                items.append(item)
        items.sort(key=lambda x: x["activity_ms"], reverse=True)
        self._catalog_cache = items
        self._catalog_time = now
        self._save_catalog_disk(items)
        return items

    def _catalog_urls(self, first=True):
        """目录候选入口：官方地址带版本号 → 带时间戳 → 裸地址 → 代理。"""
        base = str(getattr(self, "_catalog_url", "") or _CATALOG_URL).strip()
        sep = "&" if "?" in base else "?"
        ver = str(getattr(self, "_catalog_ver", "") or "").strip()
        raw = []
        if first:
            if ver:
                raw.append(base + sep + "v=" + ver)
            raw.append(base + sep + "_t=%d" % int(time.time()))
            raw.append(base)
        else:
            if ver:
                raw.append(base + sep + "v=" + ver)
            raw.append(base)
        out = []
        for u in raw:
            if u not in out:
                out.append(u)
        proxy = str(getattr(self, "_catalog_proxy", "") or "").strip()
        if proxy:
            # catalog_url 本身已经是代理地址时不要再套一层代理（双重编码必挂）
            proxy_head = proxy.split("{url}")[0].split("?")[0].rstrip("/")
            for u in list(out):
                if proxy_head and u.startswith(proxy_head):
                    continue
                try:
                    if "{url}" in proxy:
                        p = proxy.replace(
                            "{url}", urllib.parse.quote(u, safe=""))
                    else:
                        p = proxy.rstrip("/?&") + \
                            ("&" if "?" in proxy else "?") + \
                            "url=" + urllib.parse.quote(u, safe="")
                except Exception:
                    continue
                if p not in out:
                    out.append(p)
        return out

    def _refresh_catalog_ver(self):
        """从首页拿 data.js 的版本号：带 ?v= 的地址正常走 CDN 缓存。"""
        # 目录地址已被 ext 改成代理/镜像时，首页直连没意义，直接跳过
        if (getattr(self, "_catalog_url", "")
                and self._catalog_url != _CATALOG_URL):
            self._catalog_ver = ""
            return ""
        try:
            html = self._http_get_text(
                _SHARE_BASE + "/?lang=zh", _SHARE_BASE + "/", timeout=15)
        except Exception:
            self._catalog_ver = ""
            return ""
        m = re.search(r"data\.js\?v=([0-9a-zA-Z]+)", str(html or ""))
        self._catalog_ver = m.group(1) if m else ""
        return self._catalog_ver

    def _catalog_cache_file(self):
        try:
            path = self._local_fav_file()
        except Exception:
            path = ""
        folder = os.path.dirname(path) if path else ""
        if not folder or (not os.path.isdir(folder)):
            folder = ""
            for d in _FAV_DIRS:
                if os.path.isdir(d):
                    folder = d
                    break
            if not folder:
                folder = os.path.join("Download")
        return os.path.join(folder, _CATALOG_CACHE_NAME)

    def _load_catalog_disk(self):
        try:
            path = self._catalog_cache_file()
            if not path or not os.path.isfile(path):
                return None
            if os.path.getsize(path) > _CATALOG_CACHE_MAX:
                return None
            with open(path, "r", encoding="utf-8",
                      errors="ignore") as f:
                data = json.load(f)
            items = data.get("items") if isinstance(data, dict) else data
            if isinstance(items, list) and items:
                return items
        except Exception:
            pass
        return None

    def _save_catalog_disk(self, items):
        try:
            path = self._catalog_cache_file()
            folder = os.path.dirname(path)
            if folder and not os.path.isdir(folder):
                os.makedirs(folder, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"ts": int(time.time()), "items": items}, f,
                          ensure_ascii=False)
            os.replace(tmp, path)
        except Exception:
            pass

    def _blocked_share_ids(self):
        try:
            j = self._http_get_json(
                _BLOCKED_URL, _SHARE_BASE + "/?lang=zh", timeout=10)
            blocked = (j or {}).get("blocked") or []
            return set(str(x) for x in blocked)
        except Exception:
            return set()

    @staticmethod
    def _decode_catalog(raw):
        text = str(raw or "")
        # 拿到网页而不是 JS：典型是 Cloudflare 挑战页 / 限流页，
        # 直接判掉，免得 base64 解出乱七八糟的东西
        stripped = text.lstrip("\ufeff \t\r\n")
        if stripped[:1] == "<":
            raise ValueError(
                "合集站返回了网页（%d 字符，可能被 Cloudflare 拦）"
                % len(text))
        payloads = re.findall(
            r"decodePayload\(\s*['\"]([^'\"]+)['\"]\s*\)", text)
        if not payloads:
            payloads = [s for s in re.findall(r"['\"]([^'\"]{1000,})['\"]",
                                              text)]
        for payload in payloads:
            try:
                decoded = base64.b64decode(
                    payload[::-1] + "=" * (-len(payload) % 4))
                data = json.loads(decoded.decode("utf-8", "ignore"))
                if isinstance(data, list):
                    return data
                if isinstance(data, dict):
                    for v in data.values():
                        if isinstance(v, list):
                            return v
            except Exception:
                continue
        # 兜底：data.js 若改成明文 JSON
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return data
        except Exception:
            pass
        m = re.search(r"DEMO_RESOURCES\s*=\s*(\[.*\])\s*;?\s*$",
                      text, re.S)
        if m:
            return json.loads(m.group(1))
        head = re.sub(r"\s+", " ", text[:120]).strip()
        raise ValueError(
            "合集站目录解析失败（响应 %d 字符：%s）" % (len(text), head))

    def _normalize_resource(self, res, blocked):
        if not isinstance(res, dict):
            return None
        urls = (res.get("encodedUrls") or res.get("urls")
                or res.get("links") or [])
        if isinstance(urls, str):
            urls = [urls]
        single = (res.get("encodedUrl") or res.get("url")
                  or res.get("link") or res.get("shareUrl") or "")
        if single:
            urls = list(urls) + [single]
        share = None
        for enc in urls:
            url = self._decode_share_url(enc)
            one = self._parse_one(url)
            if one and not self._is_blocked(one["share_id"], blocked):
                share = one
                break
        if not share:
            return None
        title = self._resource_title(res)
        if not title:
            title = share["share_id"]
        thumb = str(res.get("thumb") or res.get("thumbnail")
                    or res.get("pic") or res.get("image") or "")
        if thumb and not thumb.startswith("http"):
            thumb = _SHARE_BASE + "/" + thumb.lstrip("/")
        search_parts = []
        st = res.get("searchTitles")
        if isinstance(st, (list, tuple)):
            search_parts.extend(str(x) for x in st)
        titles = res.get("titles")
        if isinstance(titles, dict):
            search_parts.extend(str(v) for v in titles.values())
        search_parts.append(str(res.get("original") or ""))
        search_parts.append(title)
        return {
            "title": title,
            "category": str(res.get("category") or ""),
            "activity_ms": self._activity_ms(res.get("activityAt")),
            "thumb": thumb or _LOGO,
            "share_id": share["share_id"],
            "pass_code": share["pass_code"],
            "search_text": " ".join(search_parts).lower(),
        }

    @staticmethod
    def _resource_title(res):
        titles = res.get("titles")
        if isinstance(titles, dict):
            for key in ("zh", "zh-CN", "zh_CN", "cn", "en", "ja"):
                if titles.get(key):
                    return str(titles[key]).strip()
            for v in titles.values():
                if v:
                    return str(v).strip()
        return str(res.get("original") or res.get("title")
                   or res.get("name") or "").strip()

    @staticmethod
    def _activity_ms(value):
        try:
            n = float(value)
        except (TypeError, ValueError):
            return 0
        if n > 1e12:
            return int(n)
        if n > 1e9:
            return int(n * 1000)
        return 0

    @staticmethod
    def _is_blocked(share_id, blocked):
        if not blocked:
            return False
        variants = {share_id, share_id + "o2"}
        if share_id.endswith("o2"):
            variants.add(share_id[:-2])
        return bool(variants & blocked)

    @staticmethod
    def _decode_share_url(enc):
        s = str(enc or "").strip()
        if not s:
            return ""
        if s.startswith("http"):
            return s
        try:
            return base64.b64decode(
                s[::-1] + "=" * (-len(s) % 4)).decode("utf-8", "ignore")
        except Exception:
            return ""

    def _catalog_card(self, item):
        remarks = _CAT_LABEL.get(item["category"], item["category"])
        rel = self._relative_date(item["activity_ms"])
        if rel:
            remarks = (remarks + " · " + rel) if remarks else rel
        return self._pack_card(item["title"], item["share_id"],
                               item["pass_code"], item["thumb"], remarks)

    @staticmethod
    def _relative_date(ms):
        if not ms:
            return ""
        diff = int(time.time() * 1000) - ms
        day = 24 * 60 * 60 * 1000
        if diff < day:
            return "今天"
        if diff < 2 * day:
            return "昨天"
        if diff < 30 * day:
            return "%d天前" % (diff // day)
        return time.strftime("%Y-%m-%d", time.localtime(ms / 1000))

    # ================= 搜索 =================
    def _search(self, keyword, pg):
        keyword = str(keyword or "").strip()
        if not keyword:
            return [], 0, 1, ""
        # 主搜索：Google CSE（search.pikpak.fans 实际走的就是它）
        cse = self._search_cse(keyword, pg)
        if cse is not None:
            cards, total, pagecount = cse
            return cards, total, pagecount, "Google搜索"
        remote = self._search_remote(keyword, pg)
        if remote:
            cards, total, pagecount = remote
            if cards:
                return cards, total, pagecount, "Google搜索"
        # 最后回退：合集站全量目录站内搜索
        try:
            items = self._catalog()
        except Exception:
            return [], 0, 1, "搜索失败"
        kw = keyword.lower().lstrip("@")
        tokens = [t for t in re.split(r"\s+", kw) if t]
        matched = [it for it in items
                   if all(t in it["search_text"] for t in tokens)]
        total = len(matched)
        pagecount = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
        chunk = matched[(pg - 1) * _PAGE_SIZE: pg * _PAGE_SIZE]
        return ([self._catalog_card(it) for it in chunk],
                total, pagecount, "合集站内搜索")

    # ---- Google CSE（search.pikpak.fans 的实际搜索后端） ----
    def _search_cse(self, keyword, pg):
        """直连 cse.google.com/cse/element/v1。

        返回 (cards, total, pagecount)；CSE 明确返回 0 条也算成功。
        接口不通/解析失败返回 None，交给上层回退。
        """
        for attempt in range(2):
            try:
                token = self._cse_token_value(force=attempt > 0)
                params = {
                    "rsz": "filtered_cse",
                    "num": 10,
                    "hl": "zh-CN",
                    "source": "gcsc",
                    "start": (pg - 1) * 10,
                    "cselibv": self._cse_libv,
                    "cx": _CSE_CX,
                    "q": keyword,
                    "safe": "off",
                    "cse_tok": token,
                    "sort": "",
                    "exp": "cc,apo",
                    "callback": "google.search.cse.api1192",
                    "rurl": _SEARCH_BASE + "/?lang=zh",
                }
                url = ("https://cse.google.com/cse/element/v1?"
                       + urllib.parse.urlencode(params))
                text = self._http_get_text(
                    url, _SEARCH_BASE + "/?lang=zh", timeout=15)
                data = self._parse_jsonp(text)
                if not isinstance(data, dict) or "results" not in data:
                    continue
                return self._cse_cards(data, pg)
            except Exception:
                continue
        return None

    def _cse_token_value(self, force=False):
        now = time.time()
        if (not force and self._cse_token
                and now - self._cse_token_time < 600):
            return self._cse_token
        try:
            js = self._http_get_text(
                "https://cse.google.com/cse.js?cx=" + _CSE_CX,
                _SEARCH_BASE + "/?lang=zh", timeout=12)
            m = re.search(
                r"cse_token[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']", js)
            if not m:
                m = re.search(
                    r"cse_token.{0,40}?([A-Za-z0-9_\-]{10,}:\d{10,})",
                    js, re.S)
            if not m:
                m = re.search(r"cse_tok=([^&\"'\\]+)", js)
            if m:
                self._cse_token = urllib.parse.unquote(m.group(1))
                self._cse_token_time = now
            libv = re.search(
                r"cselib(?:v|Version)[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']",
                js)
            if libv:
                self._cse_libv = libv.group(1)
        except Exception:
            pass
        return self._cse_token or _CSE_TOKEN_FALLBACK

    @staticmethod
    def _parse_jsonp(text):
        s = str(text or "").strip()
        m = re.search(r"\((\{.*\})\)\s*;?\s*$", s, re.S)
        if m:
            s = m.group(1)
        return json.loads(s)

    def _cse_cards(self, data, pg):
        cards = []
        seen = set()
        for item in data.get("results") or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("unescapedUrl") or item.get("url") or "")
            share = self._parse_one(url)
            if not share or url in seen:
                continue
            seen.add(url)
            title = str(item.get("titleNoFormatting")
                        or item.get("title") or "").strip()
            title = _html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
            if title.endswith(" - PikPak"):
                title = title[:-len(" - PikPak")].strip()
            rich = item.get("richSnippet") or {}
            pic = ""
            for key in ("cseThumbnail", "cseImage"):
                node = rich.get(key) or {}
                if isinstance(node, dict) and node.get("src"):
                    pic = str(node["src"])
                    break
            if not pic:
                pic = str((rich.get("metatags") or {}).get("ogImage")
                          or _LOGO)
            snippet = str(item.get("contentNoFormatting")
                          or item.get("content") or "").strip()
            snippet = _html.unescape(
                re.sub(r"<[^>]+>", "", snippet))
            snippet = re.sub(r"\s+", " ", snippet).strip()
            cards.append(self._pack_card(
                title or share["share_id"], share["share_id"],
                share["pass_code"], pic, snippet[:80] or "PikPak 分享"))
        cursor = data.get("cursor") or {}
        total = 0
        for key in ("estimatedResultCount", "resultCount"):
            try:
                total = int(cursor.get(key))
                break
            except (TypeError, ValueError):
                continue
        if total < len(cards):
            total = len(cards)
        pagecount = min(10, max(pg, (total + 9) // 10)) if total else 1
        return cards, total, pagecount

    def _search_remote(self, keyword, pg):
        """尝试直连 search.pikpak.fans 的搜索接口，失败返回 None。"""
        try:
            if self._search_endpoint:
                result = self._try_search_endpoint(
                    self._search_endpoint, keyword, pg)
                if result and result[0]:
                    return result
            if self._search_candidates is None:
                self._search_candidates = self._discover_search_endpoints()
            for endpoint in self._search_candidates[:6]:
                if endpoint == self._search_endpoint:
                    continue
                result = self._try_search_endpoint(endpoint, keyword, pg)
                if result and result[0]:
                    self._search_endpoint = endpoint
                    return result
        except Exception:
            return None
        return None

    def _discover_search_endpoints(self):
        """从搜索站页面与脚本里找 fetch/API 地址（不写死猜测路径）。"""
        texts = []
        try:
            html = self._http_get_text(
                _SEARCH_BASE + "/?lang=zh", _SEARCH_BASE + "/", timeout=12)
            texts.append(html)
            srcs = re.findall(
                r"<script[^>]+src=[\"']([^\"']+)[\"']", html, re.I)
            fetched = 0
            for src in srcs:
                if fetched >= 3:
                    break
                url = urllib.parse.urljoin(_SEARCH_BASE + "/", src)
                if not url.startswith(_SEARCH_BASE):
                    continue
                try:
                    texts.append(self._http_get_text(
                        url, _SEARCH_BASE + "/?lang=zh", timeout=8))
                    fetched += 1
                except Exception:
                    continue
        except Exception:
            return []
        found = []
        seen = set()
        patterns = [
            r"fetch\(\s*[`'\"]([^`'\"]+)[`'\"]",
            r"axios\.(?:get|post)\(\s*[`'\"]([^`'\"]+)[`'\"]",
            r"[`'\"](https?://[^`'\"\s]+)[`'\"]",
            r"[`'\"](/[^`'\"\s]+)[`'\"]",
        ]
        skip = ("analytics", "gtag", "manifest", "favicon", "telegram",
                "discord", "blocked", "hot-keyword", "upload",
                "recognize", "captcha", "share.pikpak.fans",
                "mypikpak.com", ".css", ".png", ".jpg", ".svg",
                ".ico", ".woff", "fonts.g")
        for text in texts:
            for pattern in patterns:
                for raw in re.findall(pattern, text):
                    ep = raw.replace("\\/", "/").strip()
                    low = ep.lower()
                    if any(s in low for s in skip):
                        continue
                    if not any(k in low for k in
                               ("api", "search", "query", "cse",
                                "customsearch")):
                        continue
                    if ep.endswith(".js"):
                        continue
                    # 模板字符串占位符：分页类换 {page}，其余换 {q}
                    ep = re.sub(
                        r"((?:page|pg|start|offset)=)\$\{[^}]*\}",
                        r"\1{page}", ep, flags=re.I)

                    def _placeholder(m):
                        inner = m.group(0).lower()
                        if any(k in inner for k in
                               ("page", "pg", "start", "offset")):
                            return "{page}"
                        return "{q}"
                    ep = re.sub(r"\$\{[^}]*\}", _placeholder, ep)
                    if ep not in seen:
                        seen.add(ep)
                        found.append(ep)
        found.sort(key=lambda e: (
            0 if "search" in e.lower() else
            1 if "query" in e.lower() else 2, len(e)))
        return found

    def _try_search_endpoint(self, endpoint, keyword, pg):
        url = urllib.parse.urljoin(_SEARCH_BASE + "/", endpoint)
        has_placeholder = any(p in url for p in
                              ("{q}", "{keyword}", "{page}"))
        if has_placeholder:
            url = url.replace("{q}", urllib.parse.quote(keyword))
            url = url.replace("{keyword}", urllib.parse.quote(keyword))
            url = url.replace("{page}", str(pg))
        else:
            sep = "&" if "?" in url else "?"
            url += sep + urllib.parse.urlencode({
                "q": keyword, "page": pg, "lang": "zh",
                "start": (pg - 1) * 10 + 1})
        for method in ("GET", "POST"):
            try:
                if method == "POST" and has_placeholder:
                    continue
                body = None
                headers = {"Accept": "application/json"}
                if method == "POST":
                    body = json.dumps(
                        {"q": keyword, "keyword": keyword,
                         "page": pg, "lang": "zh"}).encode()
                    headers["Content-Type"] = "application/json"
                text = self._http_request_text(
                    url, _SEARCH_BASE + "/?lang=zh", timeout=12,
                    method=method, body=body, extra_headers=headers)
                result = self._extract_search_results(text, pg, keyword)
                if result and result[0]:
                    return result
            except Exception:
                continue
        return None

    def _extract_search_results(self, text, pg, keyword=""):
        cards = []
        seen = set()
        total = 0
        try:
            data = json.loads(text)
        except Exception:
            data = None
        if data is not None:
            stack = [data]
            while stack:
                node = stack.pop()
                if isinstance(node, dict):
                    for key in ("totalResults", "total", "count",
                                "total_count"):
                        try:
                            n = int(node.get(key))
                            if n > total:
                                total = n
                        except (TypeError, ValueError):
                            pass
                    card = self._search_card_from_dict(node, seen)
                    if card:
                        cards.append(card)
                    stack.extend(node.values())
                elif isinstance(node, list):
                    stack.extend(node)
        elif keyword and keyword.lower() in text.lower():
            # HTML 兜底：页面含关键词时才提取分享链接，避免误抓示例链接
            for m in re.finditer(
                    r"https://mypikpak\.com/s/([A-Za-z0-9_\-]+)", text):
                sid = m.group(1)
                if sid in seen:
                    continue
                seen.add(sid)
                cards.append(self._pack_card(
                    sid, sid, "", _LOGO, "PikPak 分享"))
        if not cards:
            return None
        if total < len(cards):
            total = len(cards)
        pagecount = max(pg, (total + 9) // 10) if total > len(cards) else pg
        return cards, total, pagecount

    def _search_card_from_dict(self, node, seen):
        link = ""
        for key in ("link", "url", "shareUrl", "share_url", "href"):
            v = node.get(key)
            if isinstance(v, str) and "mypikpak.com/s/" in v:
                link = v
                break
        share = self._parse_one(link) if link else None
        if not share:
            sid = node.get("share_id") or node.get("shareId")
            if sid and (node.get("title") or node.get("name")):
                share = {"share_id": str(sid), "pass_code": ""}
        if not share or share["share_id"] in seen:
            return None
        seen.add(share["share_id"])
        title = str(node.get("title") or node.get("name") or "").strip()
        title = _html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
        pic = ""
        for key in ("thumbnail", "thumb", "pic", "image", "poster"):
            v = node.get(key)
            if isinstance(v, str) and v.startswith("http"):
                pic = v
                break
        if not pic:
            pagemap = node.get("pagemap") or {}
            thumbs = pagemap.get("cse_thumbnail") or []
            if thumbs and isinstance(thumbs[0], dict):
                pic = str(thumbs[0].get("src") or "")
        snippet = str(node.get("snippet") or node.get("desc")
                      or node.get("description") or "").strip()
        snippet = _html.unescape(re.sub(r"<[^>]+>", "", snippet))
        return self._pack_card(title or share["share_id"],
                               share["share_id"], share["pass_code"],
                               pic or _LOGO, snippet[:60] or "PikPak 分享")

    # ================= HTTP =================
    def _http_get_text(self, url, referer="", timeout=20):
        return self._http_request_text(url, referer, timeout)

    def _http_get_json(self, url, referer="", timeout=20):
        return json.loads(self._http_get_text(url, referer, timeout))

    @staticmethod
    def _ascii_url(url):
        """URL 里带中文（如 pikpak收藏.txt）时只转义非 ASCII 字符：
        urllib 直接 Request 会 UnicodeEncodeError，而整段 quote 又会
        把 :// 也编码掉，透传代理认不出来。"""
        s = str(url or "").strip()
        if not s:
            return s
        try:
            s.encode("ascii")
            return s
        except UnicodeEncodeError:
            return "".join(
                c if ord(c) < 128 else urllib.parse.quote(c, safe="")
                for c in s)

    @staticmethod
    def _http_request_text(url, referer="", timeout=20, method="GET",
                           body=None, extra_headers=None, proxy=None):
        url = Spider._ascii_url(url)
        headers = {
            "User-Agent": _BROWSER_UA,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            # 明确只要 gzip：有些壳子默认带 br，拿到 brotli 压缩体
            # 解不开就会解析失败。
            "Accept-Encoding": "gzip",
        }
        if referer:
            headers["Referer"] = referer
        if extra_headers:
            headers.update(extra_headers)
        # 默认走 pikpakProxy（壳子代理），代理不通自动回退直连
        px_urls = []
        if proxy is None:
            px_urls.append(_proxy_url())
        elif str(proxy).strip():
            px_urls.append(_proxy_url(str(proxy).strip()))
        px_urls.append("")

        def _via_requests(px):
            import requests
            kw = {"timeout": timeout}
            if px:
                kw["proxies"] = {"http": px, "https": px}
            r = requests.request(method, url, headers=headers, data=body, **kw)
            enc = (r.headers.get("Content-Encoding") or "").lower()
            if enc in ("gzip", "br", "deflate"):
                # requests 已自动解压时 content 是明文，别重复解
                enc = ""
            return r.content or b"", enc

        def _via_urllib(px):
            req = urllib.request.Request(url, data=body, headers=headers,
                                         method=method)
            with _urlopen(req, timeout=timeout, proxy=px) as resp:
                return resp.read(), (resp.headers.get("Content-Encoding")
                                     or "").lower()

        raw, encoding, last_err = b"", "", None
        for px in px_urls:
            try:
                try:
                    raw, encoding = _via_requests(px)
                except ImportError:
                    raw, encoding = _via_urllib(px)
                last_err = None
                break
            except Exception as e:
                last_err = e
                if not px:
                    # 直连时 requests 挂了（有的壳子 requests 环境坏）再试 urllib
                    try:
                        raw, encoding = _via_urllib("")
                        last_err = None
                        break
                    except Exception as e2:
                        last_err = e2
        if last_err is not None:
            raise last_err
        if encoding == "gzip" or raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        elif encoding == "deflate":
            try:
                raw = zlib.decompress(raw)
            except Exception:
                try:
                    raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                except Exception:
                    pass
        elif encoding == "br":
            try:
                import brotli
                raw = brotli.decompress(raw)
            except Exception:
                pass
        return raw.decode("utf-8", "ignore")

    # ================= 分享链接解析 =================
    @staticmethod
    def _extract_pass_code(text, bare=False):
        """从链接/文案里提取提取码，支持数字、英文、数字英文混合。"""
        s = str(text or "")
        patterns = [
            r"(?:pass_code|passcode|pwd|password)=([A-Za-z0-9]{4,16})",
            r"(?:提取码|密码|口令)\s*[:：]?\s*([A-Za-z0-9]{4,16})",
            r"\$\$\$([A-Za-z0-9]{4,16})",
        ]
        if bare:
            # 单独跟在链接后面的提取码：,Ab12 / 空格 Ab12 / 纯 Ab12
            patterns.append(r"^[\s,，]*([A-Za-z0-9]{4,16})\s*$")
            patterns.append(r"[,，\s]+([A-Za-z0-9]{4,16})\s*$")
        for pattern in patterns:
            m = re.search(pattern, s, re.I)
            if m:
                return m.group(1)
        return ""

    def _parse_one(self, item, name=""):
        if isinstance(item, dict):
            name = str(item.get("name") or name or "")
            pwd = str(item.get("pass_code") or item.get("code")
                      or item.get("pwd") or item.get("password") or "")
            raw = str(item.get("url") or item.get("link")
                      or item.get("share_id") or item.get("id") or "")
            one = self._parse_one(raw, name)
            if one and pwd and not one["pass_code"]:
                one["pass_code"] = pwd
            return one
        s = str(item or "").strip()
        if not s:
            return None
        if "@@" in s:
            head, tail = s.split("@@", 1)
            if "://" not in head and tail.strip():
                name = head.strip() or name
                s = tail.strip()
        pass_code = self._extract_pass_code(s)
        share_id = ""
        m = re.search(r"/s/([A-Za-z0-9_\-]+)", s)
        if m:
            share_id = m.group(1)
            if not pass_code:
                # 链接后面单独跟提取码：链接 Ab12 / 链接,Ab12
                tail = s[m.end():]
                tail = re.sub(r"^/[A-Za-z0-9_\-]+", "", tail)
                pass_code = self._extract_pass_code(tail, bare=True)
        else:
            bare = re.split(r"[\s,，]+", s.strip())[0]
            bare = bare.split("$$$", 1)[0].strip()
            if re.fullmatch(r"[A-Za-z0-9_\-]{6,64}", bare):
                share_id = bare
        if not share_id or " " in share_id:
            return None
        link = re.search(r"https?://[^\s,，]+", s)
        url = link.group(0) if link else (
            "https://mypikpak.com/s/" + share_id
            + (("?pass_code=" + urllib.parse.quote(pass_code))
               if pass_code else ""))
        return {"name": name, "share_id": share_id,
                "pass_code": pass_code, "pass_token": "", "url": url}

    def _parse_shares(self, extend):
        items = []
        if isinstance(extend, dict):
            if any(extend.get(k) for k in ("url", "link", "share_id", "id")):
                one = self._parse_one(extend)
                return [one] if one else []
            for k in ("shares", "links", "urls", "url", "link", "ext"):
                if extend.get(k):
                    return self._parse_shares(extend[k])
            for k, v in extend.items():
                one = self._parse_one(v, str(k))
                if one:
                    items.append(one)
            return items
        if isinstance(extend, (list, tuple)):
            for it in extend:
                items.extend(self._parse_shares(it)
                             if isinstance(it, (list, tuple, dict))
                             else [x for x in [self._parse_one(it)] if x])
            return items
        s = str(extend or "").strip()
        if not s:
            return items
        if s[0] in "[{":
            try:
                return self._parse_shares(json.loads(s))
            except Exception:
                pass
        for part in re.split(r"[|\r\n;]+", s):
            one = self._parse_one(part)
            if one:
                items.append(one)
        return items

    # ================= ID 编解码 =================
    def _pack_card(self, name, share_id, pass_code, pic, remarks):
        style = getattr(self, "_fav_style", "list") or "list"
        return {
            "vod_id": "share|%s|%s|%s|style=%s" % (
                share_id, pass_code or "", name, style),
            "vod_name": name,
            "vod_pic": pic or _LOGO,
            "vod_remarks": remarks or "",
            "vod_tag": "folder",
        }

    @staticmethod
    def _split_style(tid):
        m = re.search(r"\|style=(list|rect|oval|all)$", str(tid))
        if m:
            return str(tid)[:m.start()], m.group(1)
        return str(tid), "list"

    @classmethod
    def _parse_pack_id(cls, tid):
        tid, style = cls._split_style(tid)
        parts = tid.split("|", 3)
        share_id = parts[1] if len(parts) > 1 else ""
        pass_code = parts[2] if len(parts) > 2 else ""
        name = parts[3] if len(parts) > 3 else ""
        return share_id, pass_code, name, style

    @classmethod
    def _parse_dir_id(cls, tid):
        tid, style = cls._split_style(tid)
        parts = tid.split("|")
        share_id = parts[1] if len(parts) > 1 else ""
        pass_code = parts[2] if len(parts) > 2 else ""
        parent_id = parts[3] if len(parts) > 3 else ""
        dir_name = urllib.parse.unquote(parts[4]) if len(parts) > 4 else ""
        share_name = (urllib.parse.unquote(parts[5])
                      if len(parts) > 5 else "")
        return share_id, pass_code, parent_id, style, dir_name, share_name

    @staticmethod
    def _parse_file_id(vid):
        vid = str(vid or "")
        ctx = {}
        m = re.search(r"\|ctx=([^|]+)$", vid)
        if m:
            raw = urllib.parse.unquote(m.group(1)).split("\x1f")
            keys = ("dir", "share", "pic", "size")
            ctx = {k: (raw[i] if i < len(raw) else "")
                   for i, k in enumerate(keys)}
            vid = vid[:m.start()]
        parts = vid.split("|", 4)
        if parts and parts[0] == "file":
            share_id = parts[1] if len(parts) > 1 else ""
            pass_code = parts[2] if len(parts) > 2 else ""
            file_id = parts[3] if len(parts) > 3 else ""
            name = parts[4] if len(parts) > 4 else ""
            return share_id, pass_code, file_id, name, ctx
        return "", "", "", vid, ctx

    def _dir_cards(self, share_id, pass_code, files, dir_name,
                   share_name, parent_id):
        """目录列表：文件夹/视频逐条，图片按目录聚合成一个合集项。"""
        folders, videos, images = [], [], []
        for f in files:
            card = self._file_card(share_id, pass_code, f,
                                   dir_name, share_name)
            if not card:
                continue
            if card["vod_tag"] == "folder":
                folders.append(card)
            elif card["vod_name"].lower().endswith(_IMAGE_EXT):
                images.append((f, card))
            else:
                videos.append(card)
        cards = folders
        if images:
            first = images[0][1]
            cards.append({
                "vod_id": self._pics_dir_id(
                    share_id, pass_code, parent_id, dir_name, share_name),
                "vod_name": (dir_name.rsplit("/", 1)[-1] + " · 图片合集")
                            if dir_name else "图片合集",
                "vod_pic": first["vod_pic"],
                "vod_remarks": "%d张图片" % len(images),
                "vod_tag": "file",
            })
        return cards + videos

    @staticmethod
    def _pics_dir_id(share_id, pass_code, parent_id, dir_name,
                     share_name):
        ctx = urllib.parse.quote(
            "\x1f".join([dir_name or "", share_name or ""]), safe="")
        return "picsdir|%s|%s|%s|ctx=%s" % (
            share_id, pass_code or "", parent_id or "root", ctx)

    def _pics_dir_detail(self, vid):
        """图片合集详情：整个目录的图片合成一集。"""
        original_vid = vid
        m = re.search(r"\|ctx=([^|]+)$", vid)
        dir_name = share_name = ""
        if m:
            raw = urllib.parse.unquote(m.group(1)).split("\x1f")
            dir_name = raw[0] if raw else ""
            share_name = raw[1] if len(raw) > 1 else ""
            vid = vid[:m.start()]
        parts = vid.split("|")
        share_id = parts[1] if len(parts) > 1 else ""
        pass_code = parts[2] if len(parts) > 2 else ""
        parent_id = parts[3] if len(parts) > 3 else "root"
        try:
            files = (self._root_files(share_id, pass_code)
                     if parent_id in ("", "root")
                     else self._list_dir(share_id, pass_code, parent_id))
        except Exception:
            files = []
        images = [f for f in files
                  if f.get("kind") != "drive#folder"
                  and str(f.get("name") or "").lower()
                  .endswith(_IMAGE_EXT)]
        title = ((dir_name.rsplit("/", 1)[-1] + " · 图片合集")
                 if dir_name else "图片合集")
        content = "\n".join(x for x in [
            "分享：" + share_name if share_name else "",
            "目录：" + dir_name if dir_name else "",
            "图片：%d 张" % len(images),
            "链接：https://mypikpak.com/s/" + share_id
            + (("?pass_code=" + pass_code) if pass_code else "")
            if share_id else "",
        ] if x)
        return {
            "vod_id": original_vid,
            "vod_name": title,
            "vod_pic": (images[0].get("thumbnail_link") or _LOGO)
                       if images else _LOGO,
            "vod_remarks": "%d张图片" % len(images),
            "vod_content": content,
            "vod_play_from": "PikPak",
            "vod_play_url": "图片合集（%d张）$%s" % (
                len(images), original_vid),
        }

    def _pics_dir_urls(self, vid):
        """并发解析目录内全部图片原图直链；失败用大图缩略图兜底
        （补图片后缀，避免图片浏览器按后缀过滤）。"""
        vid = re.sub(r"\|ctx=[^|]+$", "", str(vid))
        parts = vid.split("|")
        share_id = parts[1] if len(parts) > 1 else ""
        pass_code = parts[2] if len(parts) > 2 else ""
        parent_id = parts[3] if len(parts) > 3 else "root"
        try:
            files = (self._root_files(share_id, pass_code)
                     if parent_id in ("", "root")
                     else self._list_dir(share_id, pass_code, parent_id))
        except Exception:
            files = []
        images = [f for f in files
                  if f.get("kind") != "drive#folder"
                  and str(f.get("name") or "").lower()
                  .endswith(_IMAGE_EXT)]
        images.sort(key=lambda f: str(f.get("name") or ""))

        def _one(f):
            url = self._resolve_file_url(share_id, pass_code,
                                         f.get("id") or "")
            if not url:
                url = f.get("thumbnail_link") or ""
                if url:
                    ext = os.path.splitext(
                        str(f.get("name") or ""))[1] or ".jpg"
                    url += ("&" if "?" in url else "?") + "x=" + ext
            return url

        if not images:
            return []
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=10) as pool:
            return [u for u in pool.map(_one, images) if u]

    def _file_card(self, share_id, pass_code, f, dir_name="",
                   share_name=""):
        name = str(f.get("name") or "")
        pic = f.get("thumbnail_link") or _LOGO
        if f.get("kind") == "drive#folder":
            style = getattr(self, "_fav_style", "list") or "list"
            path = (dir_name + "/" + name) if dir_name else name
            return {
                "vod_id": "dir|%s|%s|%s|%s|%s|style=%s" % (
                    share_id, pass_code or "", f.get("id") or "",
                    urllib.parse.quote(path, safe=""),
                    urllib.parse.quote(share_name or "", safe=""), style),
                "vod_name": name,
                "vod_pic": pic,
                "vod_remarks": "目录",
                "vod_tag": "folder",
            }
        is_image = name.lower().endswith(_IMAGE_EXT)
        if not is_image and not name.lower().endswith(_VIDEO_EXT):
            return None
        size = int(f.get("size") or 0)
        if size >= 1024 ** 3:
            size_text = "%.1fGB" % (size / 1024 ** 3)
        elif size >= 1024 ** 2:
            size_text = "%dMB" % (size / 1024 ** 2)
        elif size:
            size_text = "%dKB" % max(1, size // 1024)
        else:
            size_text = ""
        ctx = urllib.parse.quote(
            "\x1f".join([dir_name or "", share_name or "", pic,
                          size_text]), safe="")
        return {
            "vod_id": "file|%s|%s|%s|%s|ctx=%s" % (
                share_id, pass_code or "", f.get("id") or "", name, ctx),
            "vod_name": name,
            "vod_pic": pic,
            "vod_remarks": ("图片 · " + size_text) if is_image
                           else size_text,
            "vod_tag": "file",
        }

    # ================= PikPak 分享 API（沿用 v2，改为按 share_id） =================
    def _build_ua(self):
        sha = hashlib.sha1(
            (self.device + _PACKAGE + "1appkey").encode()).hexdigest()
        sign = "div101." + self.device + hashlib.md5(
            sha.encode()).hexdigest()
        return ("ANDROID-%s/%s protocolVersion/200 accesstype/ "
                "clientid/%s clientversion/%s action_type/ "
                "networktype/WIFI sessionid/ deviceid/%s "
                "providername/NONE devicesign/%s refresh_token/ "
                "sdkversion/2.0.6.206003 datetime/%d usrno/ "
                "appname/android-%s session_origin/ grant_type/ appid/ "
                "clientip/ devicename/Xiaomi_M2004j7ac osversion/13 "
                "platformversion/10 accessmode/ devicemodel/M2004J7AC"
                % (_PACKAGE, _VERSION, _CLIENT_ID, _VERSION, self.device,
                   sign, int(time.time() * 1000), _PACKAGE))

    def _req(self, url, method="GET", body=None, retry=True):
        headers = {"User-Agent": self._ua, "X-Client-ID": _CLIENT_ID,
                   "X-Device-ID": self.device,
                   "X-Captcha-Token": self.token,
                   "Content-Type": "application/json"}
        # PikPak 接口大陆直连受限：先走壳子本地代理（pikpakProxy），
        # 代理连不上再回退直连（没开代理/不在大陆都不影响）
        px = _proxy_url()
        raw, last_err = None, None
        for one in ([px, ""] if px else [""]):
            req = urllib.request.Request(url, data=body, headers=headers,
                                         method=method)
            try:
                with _urlopen(req, timeout=20, proxy=one) as r:
                    raw = r.read()
                last_err = None
                break
            except Exception as e:
                last_err = e
                continue
        if last_err is not None:
            raise last_err
        j = json.loads(raw.decode("utf-8", "ignore"))
        if isinstance(j, dict) and j.get("error_code") == 9 and retry:
            path = urllib.parse.urlparse(url).path
            self._refresh_captcha(method + ":" + path)
            return self._req(url, method, body, retry=False)
        return j

    def _refresh_captcha(self, action):
        ts = str(int(time.time() * 1000))
        s = _CLIENT_ID + _VERSION + _PACKAGE + self.device + ts
        for a in _ALGOS:
            s = hashlib.md5((s + a).encode()).hexdigest()
        body = json.dumps({
            "action": action, "captcha_token": self.token,
            "client_id": _CLIENT_ID, "device_id": self.device,
            "meta": {"client_version": _VERSION, "package_name": _PACKAGE,
                     "user_id": "", "timestamp": ts,
                     "captcha_sign": "1." + s}}).encode()
        j = self._req("https://user.mypikpak.net/v1/shield/captcha/init",
                      "POST", body, retry=False)
        self.token = (j or {}).get("captcha_token") or ""

    def _share_root(self, share_id, pass_code):
        if not self.token:
            self._refresh_captcha("GET:/drive/v1/share")
        files, page_token = [], ""
        for _ in range(10):
            params = {"share_id": share_id, "pass_code": pass_code or "",
                      "thumbnail_size": "SIZE_LARGE", "limit": "100"}
            if page_token:
                params["page_token"] = page_token
            j = self._req("https://api-drive.mypikpak.net/drive/v1/share?"
                          + urllib.parse.urlencode(params))
            status = str((j or {}).get("share_status") or "")
            if status not in ("OK", ""):
                known = {
                    "PASS_CODE_EMPTY": "这个分享要提取码，请在收藏文件里补上提取码",
                    "PASS_CODE_ERROR": "提取码不对，请核对收藏文件里的提取码",
                    "NOT_FOUND": "这个分享不存在或已被删除",
                    "EXPIRED": "这个分享已过期",
                    "SHARE_EXPIRED": "这个分享已过期",
                    "DELETED": "这个分享已被删除",
                    "SHARE_DELETED": "这个分享已被删除",
                    "FORBIDDEN": "这个分享被 PikPak 限制访问",
                    "BANNED": "这个分享被 PikPak 限制访问",
                    # PikPak 侧内容违规封禁；大陆 IP 直连也常被直接判成这个，
                    # 先确认壳子代理是否已开（pikpakProxy 默认 127.0.0.1:6666）
                    "PROHIBITED": "这个分享打不开：可能被 PikPak 内容封禁，"
                                  "或当前地区/网络受限（大陆需开壳子代理，"
                                  "ext 设 pikpakProxy），换一个试试",
                    "SHARE_PROHIBITED": "这个分享打不开：可能被 PikPak 封禁，"
                                        "或当前地区受限（大陆需开壳子代理），"
                                        "换一个分享试试",
                    "SENSITIVE_RESOURCE": "这个分享被 PikPak 判定为敏感"
                                          "资源，暂时打不开，换一个试试",
                    "VIOLATION": "这个分享被 PikPak 判定违规，暂时打不开，"
                                 "换一个试试",
                    "AUDIT_FAILED": "这个分享正在审核中，过一会儿再试",
                }
                raise ValueError(known.get(
                    status, "分享状态 %s，暂时解析不了" % status))
            token = (j or {}).get("pass_code_token") or ""
            if token:
                self._pass_tokens[share_id] = token
            files.extend((j or {}).get("files") or [])
            page_token = (j or {}).get("next_page_token") or ""
            if not page_token:
                break
        return files

    def _list_dir(self, share_id, pass_code, parent_id):
        if not self.token:
            self._refresh_captcha("GET:/drive/v1/share/detail")
        if not self._pass_tokens.get(share_id):
            try:
                self._share_root(share_id, pass_code)
            except Exception:
                pass
        files, page_token, refreshed = [], "", False
        for _ in range(20):
            qs = urllib.parse.urlencode({
                "parent_id": parent_id, "share_id": share_id,
                "thumbnail_size": "SIZE_LARGE", "with_audit": "true",
                "limit": "100",
                "filters": '{"phase":{"eq":"PHASE_TYPE_COMPLETE"},'
                           '"trashed":{"eq":false}}',
                "page_token": page_token,
                "pass_code_token": self._pass_tokens.get(share_id, "")})
            j = self._req(
                "https://api-drive.mypikpak.net/drive/v1/share/detail?"
                + qs)
            if (j or {}).get("share_status") not in ("OK", None, ""):
                if refreshed:
                    break
                refreshed = True
                self._share_root(share_id, pass_code)
                continue
            files.extend((j or {}).get("files") or [])
            page_token = (j or {}).get("next_page_token") or ""
            if not page_token:
                break
        return files

    def _root_files(self, share_id, pass_code):
        files = self._share_root(share_id, pass_code)
        if len(files) == 1 and files[0].get("kind") == "drive#folder":
            files = self._list_dir(share_id, pass_code, files[0].get("id"))
        return files

    # ================= 工具 =================
    @staticmethod
    def _safe_page(pg):
        try:
            return max(1, int(pg or 1))
        except (TypeError, ValueError):
            return 1

    @staticmethod
    def _safe_extend(extend):
        if isinstance(extend, dict):
            return extend
        try:
            value = json.loads(extend or "{}")
            return value if isinstance(value, dict) else {}
        except (TypeError, ValueError):
            return {}

    @staticmethod
    def _page(items, pg, pagecount, total):
        return {"list": items, "page": pg, "pagecount": pagecount,
                "limit": len(items), "total": total}

    def destroy(self):
        pass

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def localProxy(self, param):
        pass
