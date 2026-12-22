# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-only
"""
NetEase local resolver — TVBox / FongMi / OK影视 Python Spider.
Drop-in Python replacement for netease_local_molan.js (api: ./py/netease_local_molan.py).

网易云 6 级全 HTTPS 音源解析链：
  1. baimusic WY (106.55.0.102/baimusic/musicurl.php，过滤 music.126.net 真链)
  2. MF·Thomas 网易母带 (musicapi.haitangw.net/music/wy_song_kw.php，支持 jymaster/hires/lossless，过滤低码率 M4A/AAC)
  3. 新版星海 WY (yy.kxwa.top + token.php X-Token, XingHaiMusicSource/v3.2.23)
  4. JFJT (dm.jfjt.cc/Song_V1)
  5. 洛雪音源12 (animemusic.bzxhkj.com)
  6. Meting (api.qijieya.cn/meting/)

完全兼容 NeteaseLocalA 握手/会话/轮询/清缓存协议（ping/bootstrap/health/diagnostic/session/resolve/clear_cache）。
"""

import http.client
import http.server
import json
import os
import random
import re
import secrets
import socket
import socketserver
import ssl
import string
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def init(self, extend=""):
            pass

        def getName(self):
            return "netease_local"

        def isVideoFormat(self, url):
            return False

        def manualVideoCheck(self):
            return False

        def homeContent(self, filter):
            return {"class": [], "list": []}

        def homeVideoContent(self):
            return {"list": []}

        def categoryContent(self, tid, pg, filter, extend):
            return {"list": [], "page": 1, "pagecount": 1, "limit": 30, "total": 0}

        def detailContent(self, ids):
            return {"list": []}

        def searchContent(self, key, quick, pg="1"):
            return {"list": []}

        def playerContent(self, flag, id, vipFlags):
            return {"parse": 1, "url": ""}

        def localProxy(self, param):
            return [404, "text/plain", ""]


BRIDGE_VERSION = "0.3.9-py"
SERVICE_NAME = "netease-local-resolver"
SITE_KEY = "netease_local_molan_a01"
_BOOT = "nel-molan-a01-d02859c4471cfb24a5ca3ee69a8a30c7"

MOBILE_UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36"
DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
NE_REFERER = "https://music.163.com/"

BAIMUSIC_WY_URL = "http://106.55.0.102/baimusic/musicurl.php"
MF_THOMAS_WY_URL = "https://musicapi.haitangw.net/music/wy_song_kw.php"
JFJT_BASE_URL = "https://dm.jfjt.cc/"
ANIME_MUSIC_URL = "https://animemusic.bzxhkj.com/v1/index.php/music/url?key="
ANIME_MUSIC_NAME = "洛雪音源12"
ANIME_MUSIC_TIMEOUT = 8.0

XH_HOSTS = ["yy.kxwa.top"]
XH_API_PATH = "/lx/api/"
XH_TOKEN_PATH = "/lx/api/token.php"
XH_TOKEN_TTL = 4 * 60.0
XH_UA = "lx-music"
XH_CLIENT = "XingHaiMusicSource/v3.2.23 (Android)"
_XH_LOCK = threading.Lock()
_XH_STATE = {"device_id": "", "token": "", "token_at": 0.0, "last_mismatch": 0.0}

_THOMAS_BAD_LOSSY_RE = re.compile(r"(?:/(?:M500|M800|C200|C400|C600|O600)|\.(?:m4a|aac|mp3|ogg|mflac|mgg|mmp4)(?:[?#]|$))", re.I)
_THOMAS_TRIAL_AAC_RE = re.compile(r"(?:/(?:C200|C400)|\.(?:m4a|aac|mflac|mgg|mmp4)(?:[?#]|$))", re.I)

_SSL_CTX = ssl._create_unverified_context()


class StaleSession(Exception):
    pass


class ResolveUnavailable(Exception):
    pass


class TransientResolveError(Exception):
    pass


# ============================================================================
# 基础工具函数
# ============================================================================

def _is_http(value):
    s = str(value or "").strip()
    return bool(s and re.match(r"^https?://", s, re.I))


def _force_https_play_url(value):
    s = str(value or "").strip()
    if not s:
        return ""
    if re.match(r"^http://(?:\d{1,3}(?:\.\d{1,3}){3}|localhost|\[[^\]]*\])(?::\d+)?(?:[/?#]|$)", s, re.I):
        return s
    if re.match(r"^http://", s, re.I):
        return "https://" + s[7:]
    return s


def _media_url(value):
    s = str(value or "").strip()
    if not _is_http(s):
        return ""
    if "/song/media/outer/url" in s:
        return ""
    return _force_https_play_url(s)


def _safe_song_id(value):
    s = str(value or "").strip()
    if not s or not s.isdigit() or len(s) > 20:
        return ""
    return s


def _is_dj(song):
    if not isinstance(song, dict):
        return False
    v = song.get("dj")
    return v in (1, True, "1")


def _extract_url(value, depth=0):
    if depth > 6 or value is None:
        return ""
    if isinstance(value, str):
        return value.strip() if _is_http(value) else ""
    if isinstance(value, list):
        for item in value:
            hit = _extract_url(item, depth + 1)
            if hit:
                return hit
        return ""
    if not isinstance(value, dict):
        return ""
    for k in (
        "url", "play_url", "playUrl", "backup_url", "backupUrl",
        "mp3Url", "backupMp3Url", "music_url", "music", "src", "audioUrl", "audio_url",
    ):
        if k in value:
            hit = _extract_url(value.get(k), depth + 1)
            if hit:
                return hit
    for n in ("data", "result", "info", "song"):
        if n in value:
            hit = _extract_url(value.get(n), depth + 1)
            if hit:
                return hit
    return ""


def _quality_levels(quality):
    q = str(quality or "HQ").upper()
    if q == "ZQ":
        return ["jymaster", "hires", "lossless", "exhigh", "standard"]
    if q == "SQ":
        return ["lossless", "exhigh", "standard"]
    return ["exhigh", "standard"]


def _lx_quality_order(quality):
    q = str(quality or "HQ").upper()
    if q == "ZQ":
        return ["master", "hires", "flac", "320k"]
    if q == "SQ":
        return ["flac", "320k"]
    return ["320k", "128k"]


def _actual_quality(url, requested):
    text = str(url or "").lower()
    path = text.split("?", 1)[0]
    lossless = bool(re.search(r"\.(flac|ape|wav)$", path))
    req = str(requested or "").lower()
    if lossless:
        if req in ("master", "jymaster") or re.search(r"jymaster|master", text):
            return "master"
        if req in ("hires", "flac24bit") or re.search(r"hires|24bit", text):
            return "hires"
        return "flac"
    if re.search(r"320|exhigh", text) or req in ("320k", "exhigh"):
        return "320k"
    if req in ("jymaster", "master", "hires", "lossless", "exhigh", "standard"):
        return req
    return "128k"



# ============================================================================
# 地铁弱网/换 IP 防断连：IPv4 优先直连 + 本机全曲盘缓存 + 断流 Range 续传代理
# ============================================================================

def _create_ipv4_first_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    host, port = address
    last_err = None
    infos = []
    try:
        v4 = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        infos.extend(v4)
    except OSError as exc:
        last_err = exc
    try:
        v6 = socket.getaddrinfo(host, port, socket.AF_INET6, socket.SOCK_STREAM)
        infos.extend(v6)
    except OSError as exc:
        if last_err is None:
            last_err = exc
    if not infos:
        raise last_err or OSError("getaddrinfo returned empty for %s" % host)
    for af, socktype, proto, canonname, sa in infos:
        sock = None
        try:
            sock = socket.socket(af, socktype, proto)
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sa)
            return sock
        except OSError as exc:
            last_err = exc
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
    raise last_err or OSError("connect failed for %s" % host)


class _IPv4HTTPConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = _create_ipv4_first_connection((self.host, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self._tunnel()


class _IPv4HTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        sock = _create_ipv4_first_connection((self.host, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self.sock = sock
            self._tunnel()
            server_hostname = self._tunnel_host
        else:
            server_hostname = self.host
        self.sock = self._context.wrap_socket(sock, server_hostname=server_hostname)


class _IPv4HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_IPv4HTTPConnection, req)


class _IPv4HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_IPv4HTTPSConnection, req, context=self._context)


def _direct_urlopen(req, timeout=10.0):
    """绕过可能残留的旧 Wi-Fi 系统代理，优先 IPv4，切网后不复用死连接。"""
    if hasattr(req, "add_header") and not req.has_header("Connection"):
        req.add_header("Connection", "close")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _IPv4HTTPHandler(),
        _IPv4HTTPSHandler(context=_SSL_CTX),
    )
    return opener.open(req, timeout=timeout)


_AUDIO_CACHE_DIR = os.path.join(tempfile.gettempdir(), "netease_local_stream_cache")
_AUDIO_CACHE_PREFIX = "nel_"
_AUDIO_DEFAULT_REFERER = "https://music.163.com/"
_AUDIO_CACHE_MAX_FILES = 8
_AUDIO_CACHE_MAX_BYTES = 220 * 1024 * 1024
_AUDIO_MAX_BG_DOWNLOADS = 2
_AUDIO_READ_WAIT_SEC = 14.0
_AUDIO_UPSTREAM_TIMEOUT = 12.0
_AUDIO_MAX_RETRY_WINDOW_SEC = 180.0

_MIME_BY_EXT = {
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "wav": "audio/wav",
    "opus": "audio/opus",
}


def _ensure_cache_dir():
    try:
        os.makedirs(_AUDIO_CACHE_DIR, exist_ok=True)
    except Exception:
        pass
    return _AUDIO_CACHE_DIR


def _safe_unlink(path):
    if not path:
        return
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def _cleanup_orphan_cache_files(max_age_sec=7200):
    d = _ensure_cache_dir()
    now = time.time()
    try:
        for name in os.listdir(d):
            if not name.startswith(_AUDIO_CACHE_PREFIX):
                continue
            fp = os.path.join(d, name)
            try:
                if now - os.stat(fp).st_mtime > max_age_sec:
                    _safe_unlink(fp)
            except Exception:
                pass
    except Exception:
        pass


def _infer_audio_ext(url, fallback="flac"):
    path_only = str(url or "").split("?", 1)[0].lower()
    for ext in ("flac", "ogg", "mp3", "m4a", "aac", "wav", "opus"):
        if path_only.endswith("." + ext):
            return ext
    return re.sub(r"[^a-z0-9]", "", str(fallback or "flac").lower()) or "flac"


def _parse_range_header(range_header, total_size):
    if not range_header:
        return 0, (total_size - 1 if total_size > 0 else -1), False
    m = re.match(r"bytes=(\d*)-(\d*)", str(range_header).strip(), re.I)
    if not m:
        return 0, (total_size - 1 if total_size > 0 else -1), False
    s_str, e_str = m.group(1), m.group(2)
    if not s_str and not e_str:
        return None, None, True
    if not s_str:
        if total_size <= 0:
            return 0, -1, False
        suffix = int(e_str)
        if suffix <= 0:
            return None, None, True
        return max(0, total_size - suffix), total_size - 1, True
    start = int(s_str)
    if total_size > 0 and start >= total_size:
        return None, None, True
    if e_str:
        end = int(e_str)
        if total_size > 0:
            end = min(end, total_size - 1)
        if end < start:
            return None, None, True
        return start, end, True
    return start, (total_size - 1 if total_size > 0 else -1), True


class AudioCacheStore(object):
    def __init__(self, ttl_sec=3600, max_items=64, max_disk_files=_AUDIO_CACHE_MAX_FILES,
                 max_disk_bytes=_AUDIO_CACHE_MAX_BYTES):
        self.ttl_sec = ttl_sec
        self.max_items = max_items
        self.max_disk_files = max_disk_files
        self.max_disk_bytes = max_disk_bytes
        self._lock = threading.Lock()
        self._items = {}
        self._by_track_key = {}
        self._dl_sema = threading.Semaphore(_AUDIO_MAX_BG_DOWNLOADS)
        _cleanup_orphan_cache_files()

    def register_direct(self, upstream_url, ext="flac", referer=_AUDIO_DEFAULT_REFERER,
                        song=None, quality="", headers=None, track_id=""):
        tid = str(track_id or (song or {}).get("id") or (song or {}).get("hash") or "").strip()
        tk = ("%s|%s" % (tid, str(quality or "").upper())) if tid and quality else ""
        now = time.time()
        with self._lock:
            if tk and tk in self._by_track_key:
                old = self._items.get(self._by_track_key[tk])
                if old and not old.get("closed") and old.get("completed") and os.path.exists(old.get("file_path", "")):
                    old["expires_at"] = now + self.ttl_sec
                    old["last_access"] = now
                    return old
        ext_norm = _infer_audio_ext(upstream_url, fallback=ext)
        sid = secrets.token_hex(12)
        file_path = os.path.join(_ensure_cache_dir(), "%s%s.%s" % (_AUDIO_CACHE_PREFIX, sid, ext_norm))
        entry = {
            "sid": sid,
            "url": upstream_url,
            "ext": ext_norm,
            "mime": _MIME_BY_EXT.get(ext_norm, "audio/flac"),
            "referer": referer or _AUDIO_DEFAULT_REFERER,
            "headers": dict(headers or {}),
            "track_id": tid,
            "song": dict(song) if isinstance(song, dict) else None,
            "quality": str(quality or "HQ").upper(),
            "track_key": tk,
            "stale": False,
            "expires_at": now + self.ttl_sec,
            "created_at": now,
            "last_access": now,
            "file_path": file_path,
            "downloaded": 0,
            "total_size": -1,
            "completed": False,
            "downloading": False,
            "failed": False,
            "size_mismatch": False,
            "closed": False,
            "active_readers": 0,
            "last_error": "",
            "cond": threading.Condition(),
            "wake_event": threading.Event(),
        }
        with self._lock:
            self._prune_locked(now)
            self._items[sid] = entry
            if tk:
                self._by_track_key[tk] = sid
        return entry

    def is_completed_url(self, stream_url):
        m = re.search(r"/qmc/stream/([a-f0-9]+)\.", str(stream_url or ""), re.I)
        if not m:
            return False
        with self._lock:
            entry = self._items.get(m.group(1))
            return bool(entry and entry.get("completed") and os.path.exists(entry.get("file_path", "")))

    def mark_all_stale(self):
        to_wake = []
        with self._lock:
            for entry in self._items.values():
                if entry.get("completed") and os.path.exists(entry.get("file_path", "")):
                    continue
                if entry.get("song"):
                    entry["stale"] = True
                to_wake.append(entry)
        for entry in to_wake:
            try:
                entry["wake_event"].set()
            except Exception:
                pass

    def refresh_entry(self, entry):
        song = entry.get("song")
        quality = entry.get("quality") or "HQ"
        if not isinstance(song, dict):
            return False
        try:
            res = resolve_sources(song, quality, lambda: not entry.get("closed"))
            if isinstance(res, dict) and _is_http(res.get("url")):
                with self._lock:
                    entry["url"] = _force_https_play_url(res["url"])
                    if isinstance(res.get("headers"), dict):
                        entry["headers"] = dict(res["headers"])
                    entry["stale"] = False
                    entry["expires_at"] = time.time() + self.ttl_sec
                return True
        except Exception:
            pass
        return False

    def ensure_downloading(self, entry, background_prefetch=False):
        if not entry or entry.get("closed"):
            return
        with entry["cond"]:
            if entry["completed"] and os.path.exists(entry["file_path"]):
                return
            if entry["downloading"]:
                entry["wake_event"].set()
                return
            entry["downloading"] = True
            entry["failed"] = False
            entry["last_error"] = ""
        t = threading.Thread(target=self._download_worker, args=(entry, background_prefetch), daemon=True)
        t.start()

    def _download_worker(self, entry, background_prefetch=False):
        acquired = False
        if background_prefetch:
            acquired = self._dl_sema.acquire(blocking=False)
            if not acquired:
                with entry["cond"]:
                    entry["downloading"] = False
                    entry["cond"].notify_all()
                return
        try:
            self._download_loop(entry)
        finally:
            if acquired:
                try:
                    self._dl_sema.release()
                except Exception:
                    pass
            with entry["cond"]:
                entry["downloading"] = False
                entry["cond"].notify_all()
            with self._lock:
                self._prune_disk_locked()

    def _download_loop(self, entry):
        deadline = time.time() + _AUDIO_MAX_RETRY_WINDOW_SEC
        backoff_seq = (0.4, 0.8, 1.5, 2.5, 4.0, 6.0)
        attempt = 0
        fp = None
        try:
            _ensure_cache_dir()
            while not entry.get("closed"):
                with entry["cond"]:
                    if entry["completed"] and os.path.exists(entry["file_path"]):
                        return
                    cur_offset = entry["downloaded"]
                    known_total = entry["total_size"]

                if entry.get("stale"):
                    self.refresh_entry(entry)

                up_url = entry["url"]
                up_headers = {
                    "User-Agent": MOBILE_UA,
                    "Accept": "*/*",
                    "Referer": entry.get("referer") or _AUDIO_DEFAULT_REFERER,
                    "Connection": "close",
                }
                for hk, hv in (entry.get("headers") or {}).items():
                    if hk and hv and hk.lower() not in ("host", "range", "connection"):
                        up_headers[hk] = hv
                if cur_offset > 0:
                    up_headers["Range"] = "bytes=%d-" % cur_offset

                resp = None
                try:
                    req = urllib.request.Request(up_url, headers=up_headers, method="GET")
                    resp = _direct_urlopen(req, timeout=_AUDIO_UPSTREAM_TIMEOUT)
                    status = resp.getcode() or 200
                    cr = resp.headers.get("Content-Range") or ""
                    cl = resp.headers.get("Content-Length") or ""

                    resp_start = 0
                    resp_total = -1
                    m_cr = re.match(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", cr, re.I)
                    if m_cr:
                        resp_start = int(m_cr.group(1))
                        if m_cr.group(3).isdigit():
                            resp_total = int(m_cr.group(3))
                    elif status == 200 and cl.isdigit():
                        resp_total = int(cl)
                    elif status == 206 and cl.isdigit():
                        resp_start = cur_offset
                        resp_total = cur_offset + int(cl)

                    if cur_offset > 0 and known_total > 0 and resp_total > 0 and resp_total != known_total:
                        with entry["cond"]:
                            entry["size_mismatch"] = True
                            entry["failed"] = True
                            entry["last_error"] = "upstream size changed after refresh"
                            entry["cond"].notify_all()
                        return

                    skip_bytes = 0
                    if cur_offset > 0 and status == 200:
                        skip_bytes = cur_offset
                    elif cur_offset > 0 and resp_start != cur_offset:
                        if resp_start < cur_offset:
                            skip_bytes = cur_offset - resp_start
                        else:
                            raise IOError("unexpected range start %d > %d" % (resp_start, cur_offset))

                    with entry["cond"]:
                        if resp_total > 0 and entry["total_size"] <= 0:
                            entry["total_size"] = resp_total
                        entry["expires_at"] = max(entry["expires_at"], time.time() + self.ttl_sec)
                        entry["cond"].notify_all()

                    mode = "r+b" if (cur_offset > 0 and os.path.exists(entry["file_path"])) else "wb"
                    fp = open(entry["file_path"], mode)
                    fp.seek(cur_offset)

                    offset = cur_offset
                    attempt = 0

                    while not entry.get("closed"):
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        if skip_bytes > 0:
                            if len(chunk) <= skip_bytes:
                                skip_bytes -= len(chunk)
                                continue
                            chunk = chunk[skip_bytes:]
                            skip_bytes = 0
                        fp.write(chunk)
                        fp.flush()
                        offset += len(chunk)
                        with entry["cond"]:
                            entry["downloaded"] = offset
                            entry["expires_at"] = max(entry["expires_at"], time.time() + self.ttl_sec)
                            entry["cond"].notify_all()

                    try:
                        fp.close()
                    except Exception:
                        pass
                    fp = None

                    with entry["cond"]:
                        tot = entry["total_size"]
                        if (tot > 0 and offset >= tot) or (tot <= 0 and offset > 0 and status in (200, 206)):
                            if tot <= 0:
                                entry["total_size"] = offset
                            entry["completed"] = True
                            entry["stale"] = False
                            entry["cond"].notify_all()
                            return
                    raise IOError("premature EOF at %d/%d" % (offset, entry["total_size"]))

                except urllib.error.HTTPError as exc:
                    code = exc.code or 502
                    entry["last_error"] = "HTTP %d" % code
                    if code == 416:
                        with entry["cond"]:
                            if entry["downloaded"] > 0:
                                entry["total_size"] = entry["downloaded"]
                                entry["completed"] = True
                                entry["cond"].notify_all()
                                return
                    if code in (403, 404, 410, 429, 500, 502, 503, 504):
                        entry["stale"] = True
                        self.refresh_entry(entry)
                except Exception as exc:
                    entry["last_error"] = str(exc)[:160]
                    entry["stale"] = True
                    if attempt >= 1:
                        self.refresh_entry(entry)
                finally:
                    if resp is not None:
                        try:
                            resp.close()
                        except Exception:
                            pass
                    if fp is not None:
                        try:
                            fp.close()
                        except Exception:
                            pass
                        fp = None

                if entry.get("closed") or time.time() >= deadline:
                    with entry["cond"]:
                        entry["failed"] = True
                        entry["cond"].notify_all()
                    return

                if entry.get("active_readers", 0) > 0:
                    deadline = max(deadline, time.time() + 60.0)

                delay = backoff_seq[min(attempt, len(backoff_seq) - 1)]
                attempt += 1
                entry["wake_event"].clear()
                entry["wake_event"].wait(timeout=delay)
        finally:
            if fp is not None:
                try:
                    fp.close()
                except Exception:
                    pass

    def get(self, sid):
        now = time.time()
        with self._lock:
            entry = self._items.get(sid)
            if not entry:
                return None
            if entry["expires_at"] < now and entry.get("active_readers", 0) <= 0:
                self._remove_entry_locked(sid)
                return None
            entry["last_access"] = now
            entry["expires_at"] = max(entry["expires_at"], now + self.ttl_sec)
            return entry

    def _remove_entry_locked(self, sid):
        entry = self._items.pop(sid, None)
        if not entry:
            return
        entry["closed"] = True
        try:
            entry["wake_event"].set()
        except Exception:
            pass
        tk = entry.get("track_key")
        if tk and self._by_track_key.get(tk) == sid:
            self._by_track_key.pop(tk, None)
        if entry.get("active_readers", 0) <= 0:
            _safe_unlink(entry.get("file_path"))

    def _prune_disk_locked(self):
        candidates = []
        total_bytes = 0
        for sid, e in self._items.items():
            fp = e.get("file_path")
            if not fp or not os.path.exists(fp):
                continue
            try:
                sz = os.path.getsize(fp)
            except Exception:
                sz = 0
            total_bytes += sz
            if e.get("active_readers", 0) <= 0 and not e.get("downloading"):
                candidates.append((e.get("last_access", e.get("created_at", 0.0)), sid, sz))
        candidates.sort(key=lambda x: x[0])
        file_count = sum(1 for e in self._items.values() if e.get("file_path") and os.path.exists(e.get("file_path")))
        while candidates and (file_count > self.max_disk_files or total_bytes > self.max_disk_bytes):
            _, sid, sz = candidates.pop(0)
            self._remove_entry_locked(sid)
            file_count -= 1
            total_bytes -= sz

    def _prune_locked(self, now):
        dead = [k for k, v in self._items.items() if v["expires_at"] < now and v.get("active_readers", 0) <= 0]
        for k in dead:
            self._remove_entry_locked(k)
        if len(self._items) >= self.max_items:
            oldest = sorted(
                [(k, v) for k, v in self._items.items() if v.get("active_readers", 0) <= 0],
                key=lambda kv: kv[1].get("last_access", kv[1]["created_at"]),
            )
            for k, _ in oldest[: max(1, len(self._items) - self.max_items + 8)]:
                self._remove_entry_locked(k)
        self._prune_disk_locked()

    def clear_all_files(self):
        with self._lock:
            for sid in list(self._items.keys()):
                self._remove_entry_locked(sid)


class _ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_stream_handler_class(runtime_ref):
    class LocalStreamHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            return

        def _send_cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, HEAD, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")

        def _send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(204)
            self._send_cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_HEAD(self):
            self._dispatch(head_only=True)

        def do_GET(self):
            self._dispatch(head_only=False)

        def do_POST(self):
            self._dispatch(head_only=False)

        def _check_token(self, query):
            token = (
                self.headers.get("X-API-Key")
                or self.headers.get("x-api-key")
                or (query.get("token") or [""])[0]
                or (query.get("x-api-key") or [""])[0]
                or (query.get("apikey") or [""])[0]
            )
            return bool(token and token == runtime_ref.token)

        def _dispatch(self, head_only=False):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path or "/"
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

            m_stream = re.match(r"^/qmc/stream/([a-f0-9]+)(?:\.[a-z0-9]+)?$", path, re.I)
            if m_stream:
                if not self._check_token(query):
                    self._send_json({"ok": False, "error": "forbidden"}, 403)
                    return
                self._serve_cached_stream(m_stream.group(1), head_only=head_only)
                return

            if path in ("/reset", "/clear_cache"):
                if not self._check_token(query):
                    self._send_json({"ok": False, "error": "forbidden"}, 403)
                    return
                runtime_ref.reset_network()
                self._send_json({"ok": True, "reset": True}, 200)
                return

            if path == "/health":
                self._send_json(runtime_ref.service.health(), 200)
                return

            self._send_json({"ok": False, "error": "not found"}, 404)

        def _serve_cached_stream(self, sid, head_only=False):
            entry = runtime_ref.audio_store.get(sid)
            if not entry:
                self._send_json({"ok": False, "error": "stream expired"}, 404)
                return
            with entry["cond"]:
                entry["active_readers"] += 1
            try:
                runtime_ref.audio_store.ensure_downloading(entry, background_prefetch=False)
                wait_until = time.time() + _AUDIO_READ_WAIT_SEC
                with entry["cond"]:
                    while (
                        entry["total_size"] <= 0
                        and entry["downloaded"] <= 0
                        and not entry["completed"]
                        and not entry["failed"]
                        and not entry["closed"]
                    ):
                        rem = wait_until - time.time()
                        if rem <= 0:
                            break
                        entry["cond"].wait(timeout=min(0.5, rem))
                    total_size = entry["total_size"]
                    downloaded = entry["downloaded"]
                    completed = entry["completed"]
                    size_mismatch = entry["size_mismatch"]

                if size_mismatch:
                    self.send_response(409)
                    self._send_cors()
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                if total_size <= 0 and downloaded <= 0 and not completed:
                    self.send_response(503)
                    self._send_cors()
                    self.send_header("Retry-After", "2")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                req_range = self.headers.get("Range") or self.headers.get("range") or ""
                start, end, is_range = _parse_range_header(req_range, total_size)
                if start is None:
                    self.send_response(416)
                    self._send_cors()
                    if total_size > 0:
                        self.send_header("Content-Range", "bytes */%d" % total_size)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                status = 206 if (is_range and total_size > 0) else 200
                self.send_response(status)
                self._send_cors()
                self.send_header("Content-Type", entry["mime"])
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                expected_len = -1
                if total_size > 0:
                    if end < 0 or end >= total_size:
                        end = total_size - 1
                    expected_len = max(0, end - start + 1)
                    if status == 206:
                        self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total_size))
                    self.send_header("Content-Length", str(expected_len))
                else:
                    self.send_header("Connection", "close")
                self.end_headers()
                if head_only:
                    return

                pos = start
                sent = 0
                rfp = None
                try:
                    while True:
                        if expected_len >= 0 and sent >= expected_len:
                            break
                        avail_until = time.time() + _AUDIO_READ_WAIT_SEC
                        with entry["cond"]:
                            while pos >= entry["downloaded"]:
                                if entry["completed"]:
                                    break
                                if entry["closed"] or entry["size_mismatch"]:
                                    return
                                if entry["failed"] and not entry["downloading"]:
                                    return
                                rem = avail_until - time.time()
                                if rem <= 0:
                                    return
                                entry["cond"].wait(timeout=min(0.4, rem))
                            avail = entry["downloaded"]
                            done_now = entry["completed"]

                        if pos >= avail:
                            if done_now:
                                break
                            return

                        if rfp is None:
                            rfp = open(entry["file_path"], "rb")
                        rfp.seek(pos)
                        to_read = min(65536, avail - pos)
                        if expected_len >= 0:
                            to_read = min(to_read, expected_len - sent)
                        if to_read <= 0:
                            break
                        data = rfp.read(to_read)
                        if not data:
                            time.sleep(0.05)
                            continue
                        try:
                            self.wfile.write(data)
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            break
                        pos += len(data)
                        sent += len(data)
                        entry["last_access"] = time.time()
                finally:
                    if rfp is not None:
                        try:
                            rfp.close()
                        except Exception:
                            pass
            finally:
                with entry["cond"]:
                    entry["active_readers"] = max(0, entry["active_readers"] - 1)
                    entry["last_access"] = time.time()

    return LocalStreamHandler


def _http_request(url, method="GET", headers=None, data=None, timeout=9.0):
    hdrs = dict(headers or {})
    hdrs.setdefault("Connection", "close")
    if isinstance(data, str):
        data = data.encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with _direct_urlopen(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            body = resp.read(1024 * 1024)
            resp_hdrs = {k.lower(): v for k, v in resp.headers.items()}
            final_url = resp.geturl() or url
            return status, body, resp_hdrs, final_url
    except urllib.error.HTTPError as exc:
        code = int(getattr(exc, "code", 500) or 500)
        if code in (408, 429) or code >= 500:
            raise TransientResolveError("HTTP %d" % code)
        raise ResolveUnavailable("HTTP %d" % code)
    except Exception as exc:
        raise TransientResolveError(str(exc)[:160])


def _request_json(url, method="GET", headers=None, payload=None, form=None, timeout=9.0):
    hdrs = dict(headers or {})
    data = None
    if payload is not None:
        method = "POST"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif form is not None:
        method = "POST"
        data = urllib.parse.urlencode(form).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    _, body, resp_hdrs, _ = _http_request(url, method=method, headers=hdrs, data=data, timeout=timeout)
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except Exception:
        if _is_http(text):
            return {"url": text}
        raise ResolveUnavailable("响应格式错误: %s" % resp_hdrs.get("content-type", "json"))


# ============================================================================
# 网易云 6 级解析链
# ============================================================================

def _xh_fetch_with_fallback(path, query_str, headers, timeout=9.0):
    last_err = None
    for host in XH_HOSTS:
        url = "https://%s%s%s" % (host, path, ("?" + query_str) if query_str else "")
        try:
            return _request_json(url, headers=headers, timeout=timeout)
        except StaleSession:
            raise
        except ResolveUnavailable as exc:
            last_err = exc
            if "HTTP 5" not in str(exc):
                raise
        except Exception as exc:
            last_err = exc
    if last_err:
        raise last_err
    raise TransientResolveError("星海服务器请求失败")


def _xh_ensure_token(force=False):
    now = time.time()
    with _XH_LOCK:
        if not force and _XH_STATE["token"] and (now - _XH_STATE["token_at"]) <= XH_TOKEN_TTL:
            return _XH_STATE["token"]
        if not _XH_STATE["device_id"]:
            rand_part = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(10))
            _XH_STATE["device_id"] = "lx-online-" + rand_part
        device_id = _XH_STATE["device_id"]
    try:
        data = _xh_fetch_with_fallback(
            XH_TOKEN_PATH,
            "device_id=" + urllib.parse.quote(device_id),
            {"User-Agent": XH_UA, "X-Client": XH_CLIENT, "Accept": "application/json"},
            timeout=6.0,
        )
        tk = (data.get("data") or {}).get("token") if isinstance(data, dict) else ""
        if isinstance(tk, str) and tk:
            with _XH_LOCK:
                _XH_STATE["token"] = tk
                _XH_STATE["token_at"] = time.time()
            return tk
    except StaleSession:
        raise
    except Exception:
        pass
    return ""


def _xh_need_refresh(body):
    auth = body.get("auth") if isinstance(body, dict) else None
    if not isinstance(auth, dict):
        return False
    if auth.get("device_id") == "untrusted-token" or bool(auth.get("tk_error")):
        return True
    with _XH_LOCK:
        return auth.get("tk_mismatch") is True and (time.time() - _XH_STATE["last_mismatch"]) >= 30.0


def _resolve_baimusic_wy(song, quality, still_current):
    """第 1 顺位：baimusic WY (106.55.0.102/baimusic/musicurl.php)"""
    if _is_dj(song):
        return None
    song_id = _safe_song_id(song.get("id") or song.get("hash"))
    if not song_id:
        return None
    levels = _lx_quality_order(quality)
    wants_lossless = str(quality or "HQ").upper() != "HQ"
    fallback = None
    for q in levels:
        if not still_current():
            raise StaleSession("播放队列已切换")
        api = "%s?source=wy&musicId=%s&quality=%s" % (BAIMUSIC_WY_URL, urllib.parse.quote(song_id), urllib.parse.quote(q))
        try:
            data = _request_json(
                api,
                headers={"User-Agent": "lx-music-request/2.9.0", "Accept": "application/json"},
                timeout=9.0,
            )
            if not isinstance(data, dict) or int(data.get("code") if data.get("code") is not None else -1) != 0:
                continue
            raw_url = str(data.get("url") or "").strip()
            if not re.search(r"[a-z0-9.-]*music\.126\.net/", raw_url, re.I) or re.search(r"d1\.music\.126\.net/dmusic/", raw_url, re.I):
                continue
            media = _media_url(raw_url)
            if not media:
                continue
            act = _actual_quality(media, q)
            item = {"url": media, "provider": "baimusic WY", "requested": q, "actual": act}
            if wants_lossless and q in ("master", "hires", "flac") and not re.search(r"\.(?:flac|ape|wav)(?:[?#]|$)", media, re.I):
                if not fallback:
                    fallback = item
                continue
            return item
        except StaleSession:
            raise
        except Exception:
            continue
    return fallback


def _resolve_thomas_wy(song, quality, still_current):
    """第 2 顺位：MF·Thomas 网易母带 (musicapi.haitangw.net/music/wy_song_kw.php)"""
    if _is_dj(song):
        return None
    song_id = _safe_song_id(song.get("id") or song.get("hash"))
    if not song_id:
        return None
    q_up = str(quality or "HQ").upper()
    wants_lossless = q_up in ("ZQ", "SQ")
    if q_up == "ZQ":
        levels = ["jymaster", "hires", "lossless"]
    elif q_up == "SQ":
        levels = ["lossless"]
    else:
        levels = ["exhigh", "standard"]

    for lv in levels:
        if not still_current():
            raise StaleSession("播放队列已切换")
        api = "%s?id=%s&type=json&level=%s" % (MF_THOMAS_WY_URL, urllib.parse.quote(song_id), urllib.parse.quote(lv))
        try:
            data = _request_json(
                api,
                headers={"User-Agent": DESKTOP_UA, "Accept": "application/json"},
                timeout=7.0,
            )
            if not isinstance(data, dict) or int(data.get("code") or 0) != 200:
                continue
            d_obj = data.get("data") if isinstance(data.get("data"), dict) else {}
            raw_url = str(d_obj.get("url") or d_obj.get("music_url") or "").strip()
            if not raw_url or raw_url == "None":
                continue
            if re.search(r"d1\.music\.126\.net/dmusic/", raw_url, re.I):
                continue
            media = _media_url(raw_url)
            if not media:
                continue
            # 拦截灰歌换源酷我返回的 1.5MB 低码率 M4A/AAC 及加密档
            if _THOMAS_TRIAL_AAC_RE.search(media):
                continue
            if wants_lossless and (_THOMAS_BAD_LOSSY_RE.search(media) or not re.search(r"\.(?:flac|ape|wav)(?:[?#]|$)", media, re.I)):
                continue
            act = _actual_quality(media, lv)
            return {"url": media, "provider": "MF·Thomas网易", "requested": lv, "actual": act}
        except StaleSession:
            raise
        except Exception:
            continue
    return None


def _resolve_xinghai_wy(song, quality, still_current):
    """第 3 顺位：新版星海 WY (yy.kxwa.top v3.2.23)"""
    if _is_dj(song):
        return None
    song_id = _safe_song_id(song.get("id") or song.get("hash"))
    if not song_id:
        return None
    levels = _lx_quality_order(quality)
    wants_lossless = str(quality or "HQ").upper() != "HQ"
    fallback = None
    for q in levels:
        if not still_current():
            raise StaleSession("播放队列已切换")
        tk = _xh_ensure_token(False)
        if not tk:
            raise TransientResolveError("获取星海令牌失败")
        qs = urllib.parse.urlencode({"source": "netease", "songmid": song_id, "quality": q})
        headers = {
            "User-Agent": XH_UA,
            "X-Token": tk,
            "X-Client": XH_CLIENT,
            "Accept": "application/json",
        }
        data = None
        try:
            data = _xh_fetch_with_fallback(XH_API_PATH, qs, headers, timeout=9.0)
            if _xh_need_refresh(data):
                with _XH_LOCK:
                    _XH_STATE["last_mismatch"] = time.time()
                    _XH_STATE["token"] = ""
                    _XH_STATE["token_at"] = 0.0
                tk2 = _xh_ensure_token(True)
                if tk2:
                    headers["X-Token"] = tk2
                    data = _xh_fetch_with_fallback(XH_API_PATH, qs, headers, timeout=9.0)
        except StaleSession:
            raise
        except Exception:
            continue
        if not isinstance(data, dict) or int(data.get("code") or 0) != 200:
            continue
        raw_url = data.get("url") or ((data.get("data") or {}).get("url") if isinstance(data.get("data"), dict) else "")
        media = _media_url(raw_url)
        if not media:
            continue
        act = _actual_quality(media, q)
        item = {"url": media, "provider": "星海WY", "requested": q, "actual": act}
        if wants_lossless and q in ("master", "hires", "flac") and not re.search(r"\.(?:flac|ape|wav)(?:[?#]|$)", media, re.I):
            if not fallback:
                fallback = item
            continue
        return item
    return fallback


def _resolve_jfjt_wy(song, quality, still_current):
    """第 4 顺位：JFJT (dm.jfjt.cc/Song_V1)"""
    if _is_dj(song):
        return None
    song_id = _safe_song_id(song.get("id") or song.get("hash"))
    if not song_id:
        return None
    levels = _quality_levels(quality)
    for level in levels:
        if not still_current():
            raise StaleSession("播放队列已切换")
        headers = {
            "User-Agent": DESKTOP_UA,
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": JFJT_BASE_URL,
            "Origin": JFJT_BASE_URL.rstrip("/"),
            "Accept": "application/json, text/plain, */*",
        }
        try:
            data = _request_json(
                JFJT_BASE_URL + "Song_V1",
                headers=headers,
                form={"url": song_id, "level": level, "type": "json"},
                timeout=8.0,
            )
            media = _media_url(_extract_url(data))
            if media:
                return {"url": media, "provider": "JFJT", "requested": level, "actual": _actual_quality(media, level)}
        except StaleSession:
            raise
        except Exception:
            continue
    return None


def _resolve_anime_wy(song, quality, still_current):
    """第 5 顺位：洛雪音源12 (animemusic.bzxhkj.com)"""
    if _is_dj(song):
        return None
    music_id = _safe_song_id(song.get("id") or song.get("hash") or song.get("track_id"))
    tier = str(quality or "HQ").upper()
    if not music_id or tier not in ("LQ", "HQ", "SQ", "ZQ"):
        return None
    if not still_current():
        raise StaleSession("播放队列已切换")
    q_map = {"LQ": "128k", "HQ": "320k", "SQ": "flac", "ZQ": "flac24bit"}
    req_q = q_map[tier]
    try:
        resp = _request_json(
            ANIME_MUSIC_URL,
            headers={"Content-Type": "application/json", "User-Agent": "lx-music-mobile/2.0.0"},
            payload={"source": "wy", "musicId": music_id, "quality": req_q},
            timeout=ANIME_MUSIC_TIMEOUT,
        )
    except StaleSession:
        raise
    except Exception:
        return None
    if not still_current():
        raise StaleSession("播放队列已切换")
    if not isinstance(resp, dict) or int(resp.get("code") or 0) != 200 or not isinstance(resp.get("url"), str):
        return None
    url = _force_https_play_url(resp["url"])
    if not _is_http(url) or re.search(r"(?:/(?:C400|RS02)|try[_-]?url|preview|tsmusic|onlyplay|/song/media/outer/url)", url, re.I):
        return None
    ext_m = re.search(r"\.(flac|mp3)$", url.split("?", 1)[0].split("#", 1)[0], re.I)
    fmt = ext_m.group(1).lower() if ext_m else ""
    if fmt != ("flac" if req_q.startswith("flac") else "mp3"):
        return None
    actual = ("hires" if req_q == "flac24bit" else "flac") if fmt == "flac" else ("128k" if req_q == "128k" else "320k")
    return {
        "url": url,
        "provider": ANIME_MUSIC_NAME,
        "requested": req_q,
        "actual": actual,
        "format": fmt,
        "temporary": True,
    }


def _resolve_meting_wy(song, quality, still_current):
    """第 6 顺位：Meting (api.qijieya.cn/meting/)"""
    song_id = _safe_song_id(song.get("id") or song.get("hash"))
    if not song_id:
        return None
    if not still_current():
        raise StaleSession("播放队列已切换")
    url = "https://api.qijieya.cn/meting/?server=netease&type=url&id=" + urllib.parse.quote(song_id)
    headers = {"User-Agent": DESKTOP_UA, "Accept": "*/*", "Referer": NE_REFERER}
    _, body, resp_hdrs, final_url = _http_request(url, headers=headers, timeout=9.0)
    media = _media_url(final_url) if final_url != url else ""
    text = body.decode("utf-8", errors="replace").strip()
    if text.startswith("{") or text.startswith("["):
        try:
            media = _media_url(_extract_url(json.loads(text))) or media
        except Exception:
            pass
    elif _is_http(text):
        media = _media_url(text) or media
    if not media and "audio" in resp_hdrs.get("content-type", "").lower() and _is_http(final_url):
        media = _media_url(final_url)
    if media:
        return {"url": media, "provider": "Meting", "requested": "web", "actual": _actual_quality(media, "web"), "temporary": True}
    return None


def resolve_sources(song, quality, still_current):
    chain = [
        _resolve_baimusic_wy,   # 1. baimusic WY
        _resolve_thomas_wy,     # 2. MF·Thomas 网易母带
        _resolve_xinghai_wy,    # 3. 新版星海 WY
        _resolve_jfjt_wy,       # 4. JFJT
        _resolve_anime_wy,      # 5. 洛雪音源12
        _resolve_meting_wy,     # 6. Meting
    ]
    errors = []
    for fn in chain:
        if not still_current():
            raise StaleSession("播放队列已切换")
        try:
            res = fn(song, quality, still_current)
            if res and _is_http(res.get("url")):
                return res
        except StaleSession:
            raise
        except TransientResolveError as exc:
            errors.append(str(exc))
        except Exception:
            continue
    if errors:
        raise TransientResolveError(errors[-1])
    raise ResolveUnavailable("没有找到可用网易云音源")


# ============================================================================
# 异步会话与任务调度（NeteaseLocalA 协议 100% 兼容）
# ============================================================================

class ResolveJob(object):
    def __init__(self, scope, generation, key):
        self.scope = scope
        self.generation = generation
        self.key = key
        self.attempts = 0
        self.next_retry = 0.0
        self.result = None
        self.error = ""
        self.permanent = False
        self.failed_at = 0.0
        self.running = False


class NeteaseResolverService(object):
    MAX_TRACKS = 1000
    CACHE_SECONDS = 20 * 60
    MAX_BURST_ATTEMPTS = 3

    def __init__(self):
        self._lock = threading.Lock()
        self.scope = ""
        self.generation = 0
        self.tracks = {}
        self.jobs = {}
        self.cache = {}

    def activate(self, payload):
        scope = str((payload or {}).get("scope") or "")[:160]
        try:
            generation = int((payload or {}).get("generation") or 0)
        except Exception:
            generation = 0
        tracks = (payload or {}).get("tracks") or []
        if not scope or generation <= 0:
            raise ValueError("缺少有效播放会话")
        if not isinstance(tracks, list) or not tracks or len(tracks) > self.MAX_TRACKS:
            raise ValueError("播放队列数量无效")
        clean = {}
        valid_count = 0
        for item in tracks:
            if not isinstance(item, dict):
                raise ValueError("播放队列包含无效歌曲")
            song_id = _safe_song_id(item.get("id") or item.get("hash") or item.get("track_id"))
            if not song_id:
                raise ValueError("播放队列包含无效歌曲标识")
            valid_count += 1
            copy = dict(item)
            copy["id"] = song_id
            copy["hash"] = song_id
            clean[song_id] = copy
        if not clean:
            raise ValueError("播放队列没有有效歌曲")
        with self._lock:
            self.scope = scope
            self.generation = generation
            self.tracks = clean
            kept = {}
            for k, job in self.jobs.items():
                if job.scope == scope and job.generation == generation:
                    kept[k] = job
            self.jobs = kept
        return {
            "ok": True,
            "scope": scope,
            "generation": generation,
            "tracks": valid_count,
            "unique_tracks": len(clean),
            "prefetch": 1,
        }

    def clear_cache(self, preserve_disk=True):
        rt = _runtime
        store = rt.audio_store if rt is not None else None
        with self._lock:
            kept = {}
            if preserve_disk and store is not None:
                for ck, cv in self.cache.items():
                    if store.is_completed_url(cv.get("stream_url")):
                        kept[ck] = cv
            self.cache = kept
            self.jobs = {}
        if store is not None:
            store.mark_all_stale()
        return {"ok": True, "cleared": True, "reset": True}

    def _current(self, scope, generation):
        return self.scope == scope and self.generation == generation

    def _owns(self, job):
        return self._current(job.scope, job.generation) and self.jobs.get(job.key) is job

    def resolve(self, payload):
        scope = str((payload or {}).get("request_scope") or "")
        try:
            generation = int((payload or {}).get("request_generation") or 0)
        except Exception:
            generation = 0
        song_id = _safe_song_id((payload or {}).get("id") or (payload or {}).get("hash") or (payload or {}).get("track_id") or "")
        quality = str((payload or {}).get("quality") or "HQ").upper()
        if quality not in ("HQ", "SQ", "ZQ"):
            quality = "HQ"

        with self._lock:
            if scope != self.scope or generation != self.generation:
                return {"ready": False, "prepare_error": "播放队列已切换"}
            song = self.tracks.get(song_id)
            if not song:
                return {"ready": False, "prepare_error": "歌曲不在当前播放队列"}
            song_copy = dict(song)
            key = "%s|%s" % (song_id, quality)
            now = time.time()
            if bool((payload or {}).get("force")):
                self.cache.pop(key, None)
                self.jobs.pop(key, None)
            cached = self.cache.get(key)
            if cached and cached.get("expires_at", 0) > now + 30:
                hit = dict(cached)
                hit["ready"] = True
                hit["cache"] = True
                return hit
            if (payload or {}).get("cached_only") is True:
                return {"ready": False}

            job = self.jobs.get(key)
            if not job or (job.permanent and now - job.failed_at >= 30.0):
                job = ResolveJob(scope, generation, key)
                self.jobs[key] = job
            if job.result and float(job.result.get("expires_at") or 0) <= now + 30:
                self.cache.pop(key, None)
                job = ResolveJob(scope, generation, key)
                self.jobs[key] = job
            if job.result:
                done = dict(job.result)
                done["ready"] = True
                return done
            if job.permanent:
                return {"ready": False, "prepare_error": job.error or "没有找到可用网易云音源"}

            should_start = (not job.running) and (now >= job.next_retry)
            if should_start:
                job.running = True
                job.attempts += 1
            retry_ms = max(500, int(max(0.0, job.next_retry - now) * 1000))
            attempt = job.attempts

        if should_start:
            t = threading.Thread(target=self._worker, args=(job, song_copy, quality), daemon=True)
            t.start()

        return {
            "ready": False,
            "pending": True,
            "attempt": attempt,
            "retry_after_ms": retry_ms,
        }

    def _worker(self, job, song, quality):
        try:
            res = resolve_sources(song, quality, lambda: self._owns(job))
            if not self._owns(job):
                raise StaleSession("播放队列已切换")
            raw_play_url = _force_https_play_url(res["url"])
            stream_url = raw_play_url
            rt = ensure_runtime()
            if rt.stream_base and _is_http(raw_play_url) and not raw_play_url.startswith(rt.stream_base):
                ent = rt.audio_store.register_direct(
                    upstream_url=raw_play_url,
                    ext=_infer_audio_ext(raw_play_url, fallback="flac"),
                    referer=NE_REFERER,
                    song=song,
                    quality=quality,
                    headers={"User-Agent": MOBILE_UA, "Referer": NE_REFERER},
                    track_id=song.get("id") or song.get("hash") or "",
                )
                rt.audio_store.ensure_downloading(ent, background_prefetch=True)
                stream_url = rt.build_stream_url(ent)
            expires_at = int(time.time()) + (30 * 60 if stream_url.startswith("http://127.0.0.1:") else (2 * 60 if res.get("temporary") else self.CACHE_SECONDS))
            resolved = {
                "stream_url": stream_url,
                "expires_at": expires_at,
                "provider": res.get("provider") or "",
                "requested_quality": res.get("requested") or "",
                "actual_quality": res.get("actual") or "",
                "cached_proxy": stream_url.startswith("http://127.0.0.1:"),
            }
            with self._lock:
                if self._owns(job):
                    job.result = resolved
                    self.cache[job.key] = dict(resolved)
                job.running = False
        except StaleSession as exc:
            with self._lock:
                job.running = False
                job.permanent = True
                job.failed_at = time.time()
                job.error = str(exc)
        except ResolveUnavailable as exc:
            with self._lock:
                job.running = False
                job.permanent = True
                job.failed_at = time.time()
                job.error = str(exc)
        except TransientResolveError as exc:
            with self._lock:
                job.running = False
                job.error = "网络暂不可用: " + str(exc)
                if job.attempts >= self.MAX_BURST_ATTEMPTS:
                    job.attempts = 0
                    job.next_retry = time.time() + 20.0
                else:
                    job.next_retry = time.time() + min(8.0, float(2 ** job.attempts))
        except Exception as exc:
            with self._lock:
                job.running = False
                job.permanent = True
                job.failed_at = time.time()
                job.error = "解析失败: " + exc.__class__.__name__

    def health(self):
        with self._lock:
            return {
                "ok": True,
                "local": True,
                "service": SERVICE_NAME,
                "version": BRIDGE_VERSION,
                "scope": self.scope,
                "generation": self.generation,
                "tracks": len(self.tracks),
                "jobs": len(self.jobs),
                "prefetch": 1,
            }


class LocalRuntime(object):
    def __init__(self):
        self.token = secrets.token_urlsafe(32)
        self.session = secrets.token_hex(12)
        self.service = NeteaseResolverService()
        self.audio_store = AudioCacheStore()
        self.httpd = None
        self.port = 0
        self._start_http_server()

    def _start_http_server(self):
        try:
            handler_cls = _make_stream_handler_class(self)
            self.httpd = _ThreadedHTTPServer(("127.0.0.1", 0), handler_cls)
            self.port = int(self.httpd.server_address[1])
            t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            t.start()
        except Exception:
            self.httpd = None
            self.port = 0

    @property
    def stream_base(self):
        return ("http://127.0.0.1:%d" % self.port) if self.port else ""

    def build_stream_url(self, entry):
        return "%s/qmc/stream/%s.%s?token=%s" % (
            self.stream_base,
            entry["sid"],
            entry["ext"],
            urllib.parse.quote(self.token),
        )

    def reset_network(self):
        return self.service.clear_cache(preserve_disk=True)

    def descriptor(self):
        return {
            "ok": True,
            "local": True,
            "service": SERVICE_NAME,
            "base": "http://127.0.0.1/proxy?do=py",
            "streamBase": self.stream_base,
            "token": self.token,
            "session": self.session,
            "bridgeVersion": BRIDGE_VERSION,
            "prefetch": 1,
            "apiMode": "proxy-actions",
            "runtime": "python",
            "subwayCache": True,
        }

    def shutdown(self):
        try:
            self.audio_store.clear_all_files()
        except Exception:
            pass
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None


_runtime_lock = threading.Lock()
_runtime = None
_site_key = SITE_KEY


def ensure_runtime():
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = LocalRuntime()
        return _runtime


def _lower_params(param):
    values = {}
    if param is None:
        return values
    if hasattr(param, "items"):
        items = param.items()
    elif hasattr(param, "keySet") and hasattr(param, "get"):
        items = [(k, param.get(k)) for k in param.keySet()]
    else:
        return values
    for key, val in items:
        if val is None:
            continue
        low = str(key).lower()
        if low in ("headers", "header") and (hasattr(val, "items") or hasattr(val, "keySet")):
            sub = val.items() if hasattr(val, "items") else [(k, val.get(k)) for k in val.keySet()]
            for hk, hv in sub:
                if hv is not None:
                    values[str(hk).lower()] = str(hv)
            continue
        if low.startswith("header."):
            low = low[7:]
        elif low.startswith("headers."):
            low = low[8:]
        if isinstance(val, (dict, list)):
            values[low] = json.dumps(val, ensure_ascii=False)
        else:
            values[low] = str(val)
    return values


def _pick_secret(values, names):
    for name in names:
        v = values.get(name)
        if v:
            return v
    return ""


def _boot_ok(values):
    boot = _pick_secret(values, [
        "x-ne-bootstrap", "x_ne_bootstrap", "nebootstrap", "ne_bootstrap",
        "x-kg-bootstrap", "x_kg_bootstrap", "kgbootstrap",
    ])
    return boot == _BOOT


def _authorized(values, token):
    key = _pick_secret(values, ["x-api-key", "x_api_key", "apikey", "api_key", "api-key", "token"])
    return bool(key and token and key == token)


def _read_json_body(values):
    for field in ("postdata", "post_data", "body", "content", "params", "payload", "data", "json"):
        raw = values.get(field)
        if not raw:
            continue
        text = str(raw).strip()
        if not text or text == "[object Object]":
            continue
        try:
            parsed = json.loads(text)
        except Exception:
            continue
        if not isinstance(parsed, dict):
            continue
        for inner in ("body", "postdata", "post_data"):
            if isinstance(parsed.get(inner), str):
                try:
                    return json.loads(parsed[inner])
                except Exception:
                    pass
        for nest in ("params", "data"):
            if isinstance(parsed.get(nest), dict) and any(
                k in parsed[nest] for k in ("tracks", "id", "hash", "scope", "request_scope")
            ):
                return parsed[nest]
        return parsed

    if any(values.get(k) for k in ("scope", "tracks", "id", "hash", "request_scope")):
        out = {}
        for k in ("scope", "quality", "id", "hash", "request_scope"):
            if values.get(k):
                out[k] = values[k]
        if values.get("cached_only") == "1":
            out["cached_only"] = True
        for nk in ("generation", "request_generation"):
            if values.get(nk) not in (None, ""):
                try:
                    out[nk] = int(values[nk])
                except Exception:
                    out[nk] = values[nk]
        if values.get("tracks"):
            out["tracks"] = json.loads(values["tracks"])
        return out
    return {}


def _json_resp(payload, status=200):
    return [
        status,
        "application/json; charset=utf-8",
        json.dumps(payload, ensure_ascii=False),
        {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    ]


def _handle_proxy(param):
    values = _lower_params(param)
    action = values.get("action") or ""
    if not action:
        return _json_resp({"ok": False, "error": "未知本机操作"}, 404)

    if action in ("ping", "bootstrap"):
        if not _boot_ok(values):
            return _json_resp({"ok": False, "error": "本机插件握手被拒绝"}, 403)
        if action == "ping":
            return _json_resp({
                "ok": True,
                "local": True,
                "service": SERVICE_NAME,
                "siteKey": _site_key or SITE_KEY,
                "bridgeVersion": BRIDGE_VERSION,
                "runtimeReady": _runtime is not None,
                "runtime": "python",
            })
        return _json_resp(ensure_runtime().descriptor())

    if action in ("diagnostic", "health"):
        rt = ensure_runtime()
        if not _boot_ok(values) and not _authorized(values, rt.token):
            return _json_resp({"ok": False, "error": "forbidden"}, 403)
        return _json_resp(rt.service.health())

    if action in ("session", "resolve", "clear_cache", "reset"):
        live = ensure_runtime()
        if not _authorized(values, live.token) and not (action in ("clear_cache", "reset") and _boot_ok(values)):
            return _json_resp({"ok": False, "error": "forbidden"}, 403)
        try:
            if action in ("clear_cache", "reset"):
                return _json_resp(live.reset_network())
            payload = _read_json_body(values)
            if action == "session":
                return _json_resp(live.service.activate(payload))
            return _json_resp(live.service.resolve(payload))
        except Exception as exc:
            msg = str(exc)[:300]
            if isinstance(exc, (ValueError, json.JSONDecodeError)):
                return _json_resp({"ok": False, "error": msg}, 400)
            return _json_resp({"ok": False, "error": exc.__class__.__name__}, 500)

    return _json_resp({"ok": False, "error": "未知本机操作"}, 404)


# ============================================================================
# TVBox / FongMi Python Spider 标准入口类
# ============================================================================

class Spider(_BaseSpider):
    def getName(self):
        return SERVICE_NAME

    def init(self, extend=""):
        global _site_key
        if isinstance(extend, dict) and extend.get("skey"):
            _site_key = str(extend["skey"])
        elif isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                cfg = json.loads(extend)
                if cfg.get("skey"):
                    _site_key = str(cfg["skey"])
            except Exception:
                pass
        ensure_runtime()

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def homeContent(self, filter):
        return {"class": [], "list": []}

    def homeVideoContent(self):
        return {"list": []}

    def categoryContent(self, tid, pg, filter, extend):
        return {"list": [], "page": 1, "pagecount": 1, "limit": 30, "total": 0}

    def detailContent(self, ids):
        return {"list": []}

    def searchContent(self, key, quick, pg="1"):
        return {"list": []}

    def playerContent(self, flag, id, vipFlags):
        return {"parse": 1, "url": ""}

    def localProxy(self, param):
        return _handle_proxy(param)

    def proxy(self, param):
        return self.localProxy(param)

    def destroy(self):
        global _runtime
        with _runtime_lock:
            if _runtime is not None:
                _runtime.shutdown()
                _runtime = None
