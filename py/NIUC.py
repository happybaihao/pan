import json
import os
import hashlib
import time
import threading
import base64
import struct
import tempfile
import re
import urllib.request
import urllib.parse
import urllib.error
import weakref

try:
    import concurrent.futures as _cf
except ImportError:
    _cf = None

try:
    import http.client as _lsp_http
    import ssl as _lsp_ssl
    from urllib.parse import urlsplit as _lsp_urlsplit
except ImportError:
    _lsp_http = None
    _lsp_ssl = None
    _lsp_urlsplit = urllib.parse.urlsplit

_LSP_TL = threading.local()

try:
    import requests
except ImportError:
    requests = None

try:
    from concurrent.futures import (ThreadPoolExecutor,
        wait as _cf_wait,
        FIRST_COMPLETED)
except ImportError:
    ThreadPoolExecutor = None
    _cf_wait = None
    FIRST_COMPLETED = None

PAN6_USER = ""
PAN6_PASS = ""
PAN6_TOKEN = ""
PAN6_REFRESH = ""

PAN115_COOKIE = (
    ""
)

P115_SAFE_CODE = ""

GY_TOKEN = ""

PAN6_API_BASE = "https://grpcuserapi.2dland.cn"
PAN6_SITE = "https://drive.2dland.cn"

PAN6_API_BASE = "https://grpcuserapi.2dland.cn"
PAN6_SITE = "https://drive.2dland.cn"
PAN6_APP_ID = "2dland/web"
PAN6_APP_VER = "202603182100"
PAN6_APP_SEC = "izzX0kNu3sIIq3CK"
PAN6_UA = ("Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Mobile Safari/537.36")

PAN6_BROWSE_PREFIX = "pan6:"
PAN6_FILE_PREFIX = "pan6f:"

OFF_PREFIX_6PAN = "http://6panoff/"
PAN6_POLL_TIMEOUT = 30
PAN6_POLL_INTERVAL = 1
PAN6_PLAY_WAIT = 30
PAN6_DEFAULT_SAVE_PATH = "/最近接收"
PAN6_INBOX_PATHS = ("/最近接收", "/")
PAN6_SKIP_KEYWORDS = ("sample", "trailer", "preview", "预告", "预告片",
    "cm.", "cm_", "-cm", "_cm")

PAN6_PAGE_SIZE = 50
PAN6_SEARCH_LIMIT = 50

PAN6_WALK_MAX_DEPTH = 6
PAN6_WALK_MAX_ITEMS = 66
PAN6_WALK_PAGE_LIMIT = 50
PAN6_SEARCH_COOLDOWN = 5

PAN6_URL_TTL = 1800
PAN6_SUBMIT_COOLDOWN = 8
PAN6_TASK_LIST_TTL = 2.0
PAN6_FIND_PAGES = 4
PAN6_FIND_PAGE_LIMIT = 50
PAN6_MAX_TRACKED = 3
PAN6_MONITOR_IDLE = 10.0
PAN6_MONITOR_BUSY = 3.0
PAN6_MONITOR_MAX_AGE = 7200
PAN6_TASK_WAIT_MAX = 45
PAN6_RESOLVE_MAX_AGE = 600
PAN6_FAILED_TTL = 60
PAN6_FILE_URL_TTL = 1500
PAN6_FILE_URL_FAIL_TTL = 10
PAN6_FILE_URL_CACHE_MAX = 200
PAN6_FILE_INFO_TTL = 120
PAN6_FILE_INFO_CACHE_MAX = 200
PAN6_DIR_TTL = 30
PAN6_DIR_LIMIT = 100
PAN6_DIR_CACHE_MAX = 300
PAN6_SEARCH_TTL = 60
PAN6_LOGIN_FAIL_TTL = 10

_PAN6_SESSION_HEADERS = {
    "User-Agent": PAN6_UA,
    "Accept": "*/*",
    "Origin": PAN6_SITE,
    "Referer": PAN6_SITE + "/",
}
_PAN6_GRPC_HEADERS = {
    "Content-Type": "application/grpc-web+proto",
    "X-User-Agent": "grpc-web-javascript/0.1",
    "Accept": "application/grpc-web+proto",
}

FOLDER_PIC = "https://img.icons8.com/fluency/96/folder-invoices--v1.png"
VIDEO_PIC = "https://img.icons8.com/color/48/video.png"
VIDEO_EXTS = (
    ".mp4", ".mkv", ".webm", ".avi", ".wmv", ".flv", ".mov",
    ".mpeg", ".mpg", ".m4v", ".ts", ".m2ts", ".3gp", ".rm",
    ".rmvb", ".iso",
)

def _to_text(v):
    return str(v or "").strip()

def _safe_int(v, default=0):
    try:
        return int(v)
    except Exception:
        try:
            return int(str(v or "").strip() or default)
        except Exception:
            return default

PAN6_B64_TAG = "b64:"


def _pan6_pid(identity, path):
    ident = str(identity or "")
    p = str(path or "")
    if "$" in (ident + p) or "#" in (ident + p):
        try:
            raw = (ident + "\n" + p).encode("utf-8")
            return PAN6_FILE_PREFIX + PAN6_B64_TAG + base64.b64encode(
                raw).decode("ascii")
        except Exception:
            pass
    return "%s%s|%s" % (PAN6_FILE_PREFIX, ident, p)


def _pan6_parts(rest):
    rest = str(rest or "")
    if rest.startswith(PAN6_B64_TAG):
        try:
            raw = base64.b64decode(
                rest[len(PAN6_B64_TAG):].encode("ascii")).decode("utf-8")
            ident, _, path = raw.partition("\n")
            return ident, path
        except Exception:
            return "", ""
    if "|" in rest:
        ident, _, path = rest.partition("|")
        return ident, path
    ident, _, path = rest.partition("#")
    return ident, path


def _ep_name(raw, default="播放"):
    s = str(raw or "")
    s = "".join(" " if c in "$#&?=:|\\/\n\r\t" else c for c in s)
    s = " ".join(s.split())[:60]
    return s or default


def _format_size(size):
    try:
        n = float(size or 0)
    except Exception:
        return "0B"
    if n <= 0:
        return "0B"
    units = ("B", "KB", "MB", "GB", "TB")
    idx = 0
    val = n
    while val >= 1024 and idx < 4:
        val /= 1024.0
        idx += 1
    if idx == 0:
        fixed = 0
    elif val >= 100:
        fixed = 0
    elif val >= 10:
        fixed = 1
    else:
        fixed = 2
    return "%.*f%s" % (fixed, val, units[idx])

def _p6_enc_varint(n):
    n = int(n) & ((1 << 64) - 1)
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)

def _p6_enc_key(fn, wt):
    return _p6_enc_varint((fn << 3) | wt)

def _p6_enc_str(fn, s):
    b = str(s).encode("utf-8", "replace")
    return _p6_enc_key(fn, 2) + _p6_enc_varint(len(b)) + b

def _p6_enc_msg(fn, payload):
    return _p6_enc_key(fn, 2) + _p6_enc_varint(len(payload)) + payload

def _p6_enc_i32(fn, n):
    return _p6_enc_key(fn, 0) + _p6_enc_varint(int(n) & 0xFFFFFFFF)

def _p6_enc_i64(fn, n):
    return _p6_enc_key(fn, 0) + _p6_enc_varint(int(n))

def _p6_dec_varint(b, i):
    x = 0
    s = 0
    while i < len(b):
        c = b[i]
        i += 1
        x |= (c & 0x7F) << s
        if c < 0x80:
            return x, i
        s += 7
    return x, i

def _p6_dec_fields(b):
    i = 0
    out = {}
    while i < len(b):
        key, i = _p6_dec_varint(b, i)
        fn, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _p6_dec_varint(b, i)
        elif wt == 1:
            v = b[i:i + 8]
            i += 8
        elif wt == 2:
            ln, i = _p6_dec_varint(b, i)
            v = b[i:i + ln]
            i += ln
        elif wt == 5:
            v = b[i:i + 4]
            i += 4
        else:
            break
        if fn not in out:
            out[fn] = v
        elif isinstance(out[fn], list):
            out[fn].append(v)
        else:
            out[fn] = [out[fn], v]
    return out

def _p6_as_str(v):
    if v is None:
        return ""
    if isinstance(v, (bytes, bytearray)):
        try:
            return bytes(v).decode("utf-8")
        except Exception:
            return bytes(v).decode("utf-8", "replace")
    return str(v)

def _p6_as_int(v, default=0):
    if v is None:
        return default
    if isinstance(v, bytes):
        try:
            x = 0
            for c in v:
                x = (x << 8) | c
            return x
        except Exception:
            return default
    try:
        return int(v)
    except Exception:
        return default

def _p6_as_msgs(v):
    if v is None:
        return []
    if isinstance(v, (bytes, bytearray)):
        return [bytes(v)]
    if isinstance(v, list):
        return [bytes(x) for x in v if isinstance(x, (bytes, bytearray))]
    return []

def _p6_frame(msg):
    return struct.pack(">BI", 0, len(msg)) + msg

def _p6_parse_grpc_web(data):
    msg = b""
    trailers = {}
    i = 0
    while i + 5 <= len(data):
        flag = data[i]
        ln = struct.unpack(">I", data[i + 1:i + 5])[0]
        i += 5
        chunk = data[i:i + ln]
        i += ln
        if flag & 0x80:
            text = chunk.decode("utf-8", "replace")
            for line in text.split("\r\n"):
                if ":" in line:
                    k, v = line.split(":", 1)
                    trailers[k.strip().lower()] = v.strip()
        else:
            msg += chunk
    return msg, trailers

class Pan6Spider:
    def __init__(self):
        self.s = None
        self.session = None
        self.sess = None
        self.access_token = ""
        self.refresh_token = ""
        self.pan6_user = PAN6_USER
        self.pan6_pass = PAN6_PASS
        self._login_error = ""
        self._login_fail_ts = 0.0
        self._p6_last_search_ts = 0.0
        self.pan6_save_path = PAN6_DEFAULT_SAVE_PATH
        self.pan6_timeout = PAN6_POLL_TIMEOUT
        self.enable_offline_pan6 = True
        self._cache_pan6_file = {}
        self._cache_pan6_url = {}
        self._cache_pan6_task = {}
        self._p6_last_submit = {}
        self._p6_file_url_cache = {}
        self._p6_file_url_fail = {}
        self._p6_file_info_cache = {}
        self._p6_dir_cache = {}
        self._p6_walk_cache = {"ts": 0.0, "items": []}
        self._p6_task_list_ts = 0.0
        self._p6_task_list_tasks = []
        self._p6_monitor_thread = None
        self._p6_monitor_stop = False
        self._p6_monitor_lock = threading.Lock()
        self.enable_offline_monitor = True
        self.enable_offline_prewarm = True
        self.pan6_prewarm_count = 1
        self.pan6_find_pages = PAN6_FIND_PAGES
        self.pan6_file_url_ttl = PAN6_FILE_URL_TTL
        self.pan6_file_url_fail_ttl = PAN6_FILE_URL_FAIL_TTL
        self.pan6_file_info_ttl = PAN6_FILE_INFO_TTL
        self.pan6_dir_ttl = PAN6_DIR_TTL
        self.pan6_dir_limit = PAN6_DIR_LIMIT
        self.pan6_search_ttl = PAN6_SEARCH_TTL
        self.pan6_login_fail_ttl = PAN6_LOGIN_FAIL_TTL
        self.pan6_play_wait = PAN6_PLAY_WAIT
        self._offline_lock = threading.RLock()
        self._offline_pending = set()

    def getName(self):
        return "6盘"

    def getDependence(self):
        return []

    def init(self, extend=""):
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}
        pan6 = extend.get("pan6") if isinstance(extend.get("pan6"), dict) else {}
        self.pan6_user = (
            _to_text(extend.get("pan6User") or extend.get("pan6_user")
                or extend.get("pan6Account") or pan6.get("username")
                or pan6.get("user")) or PAN6_USER
        )
        self.pan6_pass = (
            _to_text(extend.get("pan6Pass") or extend.get("pan6_pass")
                or extend.get("pan6Password") or pan6.get("password")) or PAN6_PASS
        )
        self.access_token = (
            _to_text(extend.get("pan6Token") or extend.get("pan6_token")
                or extend.get("pan6AccessToken") or pan6.get("token")
                or pan6.get("access_token")) or PAN6_TOKEN
        )
        self.refresh_token = (
            _to_text(extend.get("pan6Refresh") or extend.get("pan6_refresh")
                or pan6.get("refresh_token")) or PAN6_REFRESH
        )
        if extend.get("pan6SavePath") or pan6.get("save_path"):
            self.pan6_save_path = _to_text(
                extend.get("pan6SavePath") or pan6.get("save_path"))
        if "enableOfflinePan6" in extend:
            self.enable_offline_pan6 = bool(extend["enableOfflinePan6"])
        if extend.get("pan6Timeout"):
            try:
                self.pan6_timeout = max(5, int(extend["pan6Timeout"]))
            except Exception:
                pass
        for _key in ("pan6PlayWait", "pan6FirstWait"):
            if extend.get(_key) is not None:
                try:
                    self.pan6_play_wait = max(0, min(120, int(extend[_key])))
                except Exception:
                    pass
                break
        if "pan6Monitor" in extend:
            self.enable_offline_monitor = bool(extend["pan6Monitor"])
        if "pan6Prewarm" in extend:
            self.enable_offline_prewarm = bool(extend["pan6Prewarm"])
        if extend.get("pan6PrewarmCount") is not None:
            try:
                self.pan6_prewarm_count = max(0, int(extend["pan6PrewarmCount"]))
            except Exception:
                pass
        if extend.get("pan6FindPages") is not None:
            try:
                self.pan6_find_pages = max(1, min(10, int(extend["pan6FindPages"])))
            except Exception:
                pass
        for _key, _attr, _lo, _hi in (
            ("pan6FileUrlTTL", "pan6_file_url_ttl", 10, 86400),
            ("pan6UrlFailTTL", "pan6_file_url_fail_ttl", 0, 600),
            ("pan6FileInfoTTL", "pan6_file_info_ttl", 0, 3600),
            ("pan6DirTTL", "pan6_dir_ttl", 0, 600),
            ("pan6DirLimit", "pan6_dir_limit", 10, 500),
            ("pan6SearchTTL", "pan6_search_ttl", 0, 3600),
            ("pan6LoginFailTTL", "pan6_login_fail_ttl", 0, 600),
        ):
            _val = extend.get(_key, pan6.get(_key))
            if _val is None:
                continue
            try:
                setattr(self, _attr, max(_lo, min(_hi, int(_val))))
            except Exception:
                pass
        if requests and self.session is None:
            self.session = requests.Session()
            self.session.headers.update(_PAN6_SESSION_HEADERS)
            self.s = self.session
            self.sess = self.session
        _apply_proxy_to_session(self.session, enabled=False)

    def homeContent(self, filter=None):
        return {"class": [{"type_id": "root", "type_name": "我的文件"}],
            "filters": {}}

    def homeVideoContent(self):
        return {"list": []}

    def categoryContent(self, tid, pg=1, filter=None, extend=None):
        page = max(1, _safe_int(pg, 1))
        t = _to_text(tid)
        if not self._p6_ensure_login():
            return {"list": [], "page": page, "pagecount": 1,
                "limit": PAN6_PAGE_SIZE, "total": 0}
        path = "/"
        if t.startswith(PAN6_BROWSE_PREFIX):
            rest = t[len(PAN6_BROWSE_PREFIX):].strip()
            if rest:
                path = rest
        if not path.startswith("/"):
            path = "/" + path
        out = []
        seen = set()
        for c in self._p6_list_children(path, self.pan6_dir_limit):
            name = c.get("name") or ""
            cpath = c.get("path") or ""
            if not name or not cpath:
                continue
            if c.get("is_dir"):
                vid = PAN6_BROWSE_PREFIX + cpath
                if vid in seen:
                    continue
                seen.add(vid)
                out.append({
                    "vod_id": vid, "vod_name": name, "vod_pic": FOLDER_PIC,
                    "vod_remarks": "目录", "vod_tag": "folder", "ratio": 1.33,
                })
            elif self.isVideoFormat(name):
                vid = _pan6_pid(c.get("identity"), cpath)
                if vid in seen:
                    continue
                seen.add(vid)
                out.append({
                    "vod_id": vid, "vod_name": name, "vod_pic": VIDEO_PIC,
                    "vod_remarks": _format_size(c.get("size")),
                    "ratio": 1.33,
                })
        start = (page - 1) * PAN6_PAGE_SIZE
        page_items = out[start:start + PAN6_PAGE_SIZE] \
            if start else out[:PAN6_PAGE_SIZE]
        pagecount = max(1, (len(out) + PAN6_PAGE_SIZE - 1) // PAN6_PAGE_SIZE)
        return {"list": page_items, "page": page, "pagecount": pagecount,
            "limit": PAN6_PAGE_SIZE, "total": len(out)}

    def detailContent(self, ids):
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids \
            else str(ids or "")
        if vid.startswith(PAN6_FILE_PREFIX):
            identity, path = _pan6_parts(vid[len(PAN6_FILE_PREFIX):])
            name = path.rsplit("/", 1)[-1] if path else "6盘文件"
            return {"list": [{
                "vod_id": vid, "vod_name": name, "vod_pic": VIDEO_PIC,
                "vod_content": "文件名: %s" % name, "vod_play_from": "6盘",
                "vod_play_url": "%s$%s" % (_ep_name(name),
                                           _pan6_pid(identity, path)),
            }]}
        if vid.startswith(PAN6_BROWSE_PREFIX):
            path = vid[len(PAN6_BROWSE_PREFIX):]
            if not path.startswith("/"):
                path = "/" + path
            name = path.rsplit("/", 1)[-1] or "6盘"
            if not self._p6_ensure_login():
                return {"list": [{
                    "vod_id": vid, "vod_name": name, "vod_pic": FOLDER_PIC,
                    "vod_content": "6盘未配置账号（%s）"
                    % (self._login_error
                        or "请配置 pan6User/pan6Pass"),
                }]}
            eps = []
            for c in self._p6_list_children(path, self.pan6_dir_limit):
                if c.get("is_dir") or not c.get("path"):
                    continue
                cname = c.get("name") or c.get("path")
                if not self.isVideoFormat(cname):
                    continue
                eps.append("%s$%s" % (_ep_name(cname),
                                      _pan6_pid(c.get("identity"),
                                                c.get("path"))))
            return {"list": [{
                "vod_id": vid, "vod_name": name, "vod_pic": FOLDER_PIC,
                "vod_content": "6盘目录: %s" % path,
                "vod_play_from": "6盘" if eps else "",
                "vod_play_url": "#".join(eps),
            }]}
        return {"list": []}

    def searchContent(self, key, quick=False, pg="1"):
        page = max(1, _safe_int(pg, 1))
        keyword = _to_text(key)
        if not keyword:
            return {"list": [], "page": page, "pagecount": 1,
                "limit": PAN6_SEARCH_LIMIT, "total": 0}
        try:
            out = self._p6_search_local(keyword)
        except Exception:
            out = []
        return {"list": out, "page": page,
            "pagecount": page + 1 if len(out) >= PAN6_SEARCH_LIMIT
            else page,
            "limit": PAN6_SEARCH_LIMIT, "total": len(out)}

    def playerContent(self, flag, ids, vipFlags=None):
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids \
            else str(ids or "")
        if vid.startswith(OFF_PREFIX_6PAN):
            b64 = vid[len(OFF_PREFIX_6PAN):].strip()
            try:
                magnet = base64.b64decode(b64.encode("ascii")).decode("utf-8")
            except Exception:
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "磁力解码失败"}
            return self._submit_offline_pan6(magnet)
        if vid.startswith("pan6off:"):
            return self._submit_offline_pan6(vid[8:].strip())
        if vid.startswith(PAN6_FILE_PREFIX):
            identity, path = _pan6_parts(vid[len(PAN6_FILE_PREFIX):])
            if not self._p6_ensure_login():
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "6盘未配置账号（%s）"
                    % (self._login_error
                        or "请配置 pan6User/pan6Pass")}
            ckey = "%s|%s" % (identity, path)
            now = time.time()
            fail = self._p6_file_url_fail.get(ckey)
            if fail and now - fail.get("ts", 0) < self.pan6_file_url_fail_ttl:
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "6盘取链失败: %s"
                    % (fail.get("err") or "取链失败")}
            info = None
            if identity:
                now_i = time.time()
                fi = self._p6_file_info_cache.get(identity)
                if fi and now_i - fi[0] < self.pan6_file_info_ttl:
                    info = dict(fi[1])
                else:
                    msg = _p6_enc_str(1, identity)
                    data, _err = self._p6_grpc(
                        "/v6.services.pub.PubUserFile/Get",
                        msg, attempts=1, timeout=12)
                    if data:
                        f = data if isinstance(data, dict) \
                            else _p6_dec_fields(data)
                        info = {"identity": _p6_as_str(f.get(1)) or identity,
                            "path": _p6_as_str(f.get(5)) or path}
                        if len(self._p6_file_info_cache) >= \
                                PAN6_FILE_INFO_CACHE_MAX:
                            self._p6_file_info_cache.clear()
                        self._p6_file_info_cache[identity] = (
                            now_i, dict(info))
            if not info:
                info = {"identity": identity, "path": path}
            if not info.get("identity"):
                picked = self._p6_pick_video(info.get("path") or path)
                if picked and (picked.get("identity") or picked.get("path")):
                    info = picked
            addr, err = self._p6_direct_url(info.get("identity") or "",
                info.get("path") or path)
            if not addr:
                if len(self._p6_file_url_fail) >= PAN6_FILE_URL_CACHE_MAX:
                    self._p6_file_url_fail.clear()
                self._p6_file_url_fail[ckey] = {"ts": now,
                    "err": err or "取链失败"}
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "6盘取链失败: %s" % err}
            self._p6_file_url_fail.pop(ckey, None)
            if len(self._p6_file_url_cache) >= PAN6_FILE_URL_CACHE_MAX:
                for k in [k for k, v in self._p6_file_url_cache.items()
                    if now >= v.get("expire", 0)]:
                    self._p6_file_url_cache.pop(k, None)
                if len(self._p6_file_url_cache) >= PAN6_FILE_URL_CACHE_MAX:
                    self._p6_file_url_cache.clear()
            self._p6_file_url_cache[ckey] = {"url": addr,
                "expire": now
                + self.pan6_file_url_ttl}
            return {"parse": 0, "jx": 0, "url": addr,
                "header": {"User-Agent": PAN6_UA,
                    "Referer": PAN6_SITE + "/"}}
        return {"parse": 0, "jx": 0, "url": "", "header": {},
            "msg": "不支持的播放参数"}

    def localProxy(self, param):
        if isinstance(param, str):
            try:
                param = json.loads(param)
            except Exception:
                param = {}
        if not isinstance(param, dict):
            param = {}
        return [404, "text/plain", b"Not Found", {}]

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        return _to_text(url).lower().endswith(VIDEO_EXTS)

    def action(self, action):
        return {}

    def destroy(self):
        self._p6_monitor_stop = True
        self._p6_file_url_cache.clear()
        self._p6_file_url_fail.clear()
        self._p6_file_info_cache.clear()
        self._p6_dir_cache.clear()
        self._p6_walk_cache = {"ts": 0.0, "items": []}
        try:
            if self.session is not None:
                self.session.close()
        except Exception:
            pass
        self.s = self.session = self.sess = None

    @staticmethod
    def _p6_sign(path, ts, token=None):
        path = "/" + str(path or "").lstrip("/")
        r = "%s%s%s%s" % (path, ts, PAN6_APP_ID, PAN6_APP_VER)
        if token:
            r += "Bearer " + token
        return hashlib.md5((r + PAN6_APP_SEC).encode("utf-8")).hexdigest()

    def _p6_grpc(self, method, msg, token=None, attempts=2, timeout=15):
        if self.session is None:
            if not requests:
                return None, "requests 模块不可用"
            self.session = requests.Session()
            self.session.headers.update(_PAN6_SESSION_HEADERS)
            self.s = self.session
            self.sess = self.session
        _apply_proxy_to_session(self.session, enabled=False)
        path = "/" + str(method or "").lstrip("/")
        tok = token if token is not None else (self.access_token or "")
        ts = str(int(time.time() * 1000))
        headers = dict(_PAN6_GRPC_HEADERS)
        headers["timestamp"] = ts
        headers["appid"] = PAN6_APP_ID
        headers["appversion"] = PAN6_APP_VER
        headers["sign"] = self._p6_sign(path, ts, tok or None)
        if tok:
            headers["authorization"] = "Bearer " + tok
        last = None
        for i in range(max(1, attempts)):
            try:
                r = self.session.post(PAN6_API_BASE + path, headers=headers,
                    data=_p6_frame(msg), timeout=timeout)
                body, trailers = _p6_parse_grpc_web(r.content or b"")
                status = (trailers.get("grpc-status")
                    or r.headers.get("grpc-status")
                    or r.headers.get("Grpc-Status"))
                gmsg = (trailers.get("grpc-message")
                    or r.headers.get("grpc-message")
                    or r.headers.get("Grpc-Message") or "")
                if status is None and r.content:
                    status = "0"
                if status and str(status) != "0":
                    err = "grpc %s %s" % (status, gmsg)
                    if str(status) == "16" and self.refresh_token and tok:
                        if self._p6_try_refresh():
                            return self._p6_grpc(
                                path, msg, token=self.access_token,
                                attempts=1, timeout=timeout)
                    last = err
                    if str(status) in ("4", "14") and i + 1 < attempts:
                        time.sleep(0.3)
                        continue
                    return None, err
                if status is None and not body:
                    return None, "空响应"
                return (_p6_dec_fields(body) if body else {}), ""
            except Exception as e:
                last = str(e)
                if i + 1 < attempts:
                    time.sleep(0.25)
        return None, last or "请求失败"

    def _p6_login(self):
        pwd = str(self.pan6_pass or "").strip()
        if not pwd:
            return False, "未配置6盘密码"
        if not re.fullmatch(r"[0-9a-fA-F]{32}", pwd):
            pwd = hashlib.md5(pwd.encode("utf-8")).hexdigest()
        cap = json.dumps({"ticket": "tvbox", "randstr": "tvbox",
            "type": "tencent"}, ensure_ascii=False)
        msg = b""
        msg += _p6_enc_str(1, self.pan6_user)
        msg += _p6_enc_str(2, pwd)
        msg += _p6_enc_str(4, self.pan6_user)
        msg += _p6_enc_i32(5, 3)
        msg += _p6_enc_str(9, cap)
        msg += _p6_enc_str(11, "86")
        msg += _p6_enc_str(12, "web")
        msg += _p6_enc_i32(17, 1)
        data, err = self._p6_grpc("/v6.services.pub.PubUser/Login", msg,
            token="", attempts=2, timeout=18)
        if err or not data:
            return False, err or "登录失败"
        tok = data.get(1)
        if not tok:
            return False, "登录无token"
        tk = tok if isinstance(tok, dict) else _p6_dec_fields(tok)
        at = _p6_as_str(tk.get(5))
        rt = _p6_as_str(tk.get(6))
        if not at:
            return False, "登录无token"
        self.access_token = at
        self.refresh_token = rt or ""
        return True, ""

    def _p6_try_refresh(self):
        if not self.refresh_token:
            return False
        msg = b""
        if self.access_token:
            msg += _p6_enc_str(5, self.access_token)
        if self.refresh_token:
            msg += _p6_enc_str(6, self.refresh_token)
        data, err = self._p6_grpc("/v6.services.pub.PubUser/Refresh", msg,
            token=self.access_token, attempts=1,
            timeout=12)
        if err or not data:
            return False
        tk = data if isinstance(data, dict) else _p6_dec_fields(data)
        at = _p6_as_str(tk.get(5))
        rt = _p6_as_str(tk.get(6))
        if at:
            self.access_token = at
        if rt:
            self.refresh_token = rt
        return bool(self.access_token)

    def _p6_ensure_login(self):
        if self.access_token:
            return True
        if self.pan6_user and self.pan6_pass:
            now = time.time()
            if self._login_error and \
                    now - self._login_fail_ts < self.pan6_login_fail_ttl:
                return False
            ok, err = self._p6_login()
            if ok:
                self._login_error = ""
                return True
            self._login_error = err or "登录失败"
            self._login_fail_ts = now
        return False

    @staticmethod
    def _p6_file_row(f):
        return {
            "identity": _p6_as_str(f.get(1)), "name": _p6_as_str(f.get(4)),
            "path": _p6_as_str(f.get(5)),
            "is_dir": bool(_p6_as_int(f.get(13))),
            "size": _p6_as_int(f.get(7)),
        }

    def _p6_file_info(self, path):
        msg = _p6_enc_str(5, path)
        data, err = self._p6_grpc("/v6.services.pub.PubUserFile/Get", msg,
            attempts=2, timeout=12)
        if err or not data:
            return None
        f = data if isinstance(data, dict) else _p6_dec_fields(data)
        row = self._p6_file_row(f)
        if not row["path"]:
            row["path"] = path
        return row

    def _p6_list_children(self, path, limit=50):
        path = _to_text(path) or "/"
        limit = max(1, _safe_int(limit, 50))
        ckey = "%s|%d" % (path, limit)
        now = time.time()
        hit = self._p6_dir_cache.get(ckey)
        if hit and now - hit[0] < self.pan6_dir_ttl:
            return list(hit[1])
        parent = _p6_enc_str(5, path)
        scan = _p6_enc_i64(2, limit)
        scan += _p6_enc_msg(3, _p6_enc_str(1, "update")
            + _p6_enc_str(2, "false"))
        msg = _p6_enc_msg(1, parent) + _p6_enc_msg(3, scan)
        data, err = self._p6_grpc("/v6.services.pub.PubUserFile/List", msg,
            attempts=1, timeout=15)
        if err or not data:
            return []
        rows = [self._p6_file_row(_p6_dec_fields(fb))
            for fb in _p6_as_msgs(data.get(1)
                if isinstance(data, dict) else None)]
        if len(self._p6_dir_cache) >= PAN6_DIR_CACHE_MAX:
            self._p6_dir_cache.clear()
        self._p6_dir_cache[ckey] = (now, rows)
        return list(rows)

    def _p6_pick_video(self, path):
        info = self._p6_file_info(path)
        if not info:
            return None
        if not info["is_dir"]:
            return info
        children = [c for c in self._p6_list_children(info["path"])
            if not c["is_dir"] and c["path"]]
        vids = [c for c in children
            if self.isVideoFormat(c["name"] or c["path"])]
        filtered = [c for c in vids
            if not any(k in (c["name"] or "").lower()
                for k in PAN6_SKIP_KEYWORDS)]
        if filtered:
            vids = filtered
        if not vids:
            vids = children
        if not vids:
            sub_dirs = [c for c in self._p6_list_children(info["path"])
                if c["is_dir"] and c["path"]]
            for d in sub_dirs[:3]:
                sub = [c for c in self._p6_list_children(d["path"])
                    if not c["is_dir"] and c["path"]
                    and self.isVideoFormat(c["name"] or c["path"])]
                if sub:
                    sub.sort(key=lambda c: c.get("size") or 0, reverse=True)
                    return sub[0]
            return None
        vids.sort(key=lambda c: c.get("size") or 0, reverse=True)
        return vids[0]

    def _p6_direct_url(self, identity, path):
        msg = b""
        if identity:
            msg += _p6_enc_str(1, identity)
        msg += _p6_enc_i32(2, 1)
        if path:
            msg += _p6_enc_str(3, path)
        msg += _p6_enc_str(6, PAN6_UA)
        for c in ("h264", "hevc", "h265", "vp9", "av1", "mpeg4"):
            msg += _p6_enc_str(7, c)
        for c in ("aac", "mp3", "opus", "ac3", "eac3"):
            msg += _p6_enc_str(8, c)
        data, err = self._p6_grpc(
            "/v6.services.pub.PubUserFile/GetDirectDownloadAddress",
            msg, attempts=3, timeout=18)
        if err or not data:
            return "", err or "取链失败"
        addr = _p6_as_str(data.get(1))
        if not addr:
            return "", "无下载地址"
        return addr, ""

    def _p6_play_path(self, path, info_hash=""):
        picked = self._p6_pick_video(path)
        if not picked:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "6盘文件不存在: %s" % path}
        addr, err = self._p6_direct_url(picked.get("identity") or "",
            picked.get("path") or path)
        if not addr:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "6盘取链失败: %s" % err}
        if info_hash:
            self._cache_pan6_url[info_hash] = {
                "path": picked.get("path") or path, "url": addr,
                "expire": time.time() + PAN6_URL_TTL,
            }
        return {"parse": 0, "jx": 0, "url": addr,
            "header": {"User-Agent": PAN6_UA,
                "Referer": PAN6_SITE + "/"}}

    def _p6_walk(self, path, depth, out, seen):
        if depth > PAN6_WALK_MAX_DEPTH or len(out) > PAN6_WALK_MAX_ITEMS:
            return
        if not path:
            path = "/"
        for c in self._p6_list_children(path, PAN6_WALK_PAGE_LIMIT):
            name = c.get("name") or ""
            cpath = c.get("path") or ""
            if not name or not cpath:
                continue
            if c.get("is_dir"):
                vid = PAN6_BROWSE_PREFIX + cpath
                if vid in seen:
                    continue
                seen.add(vid)
                out.append({"vod_id": vid, "vod_name": name,
                    "vod_pic": FOLDER_PIC,
                    "vod_remarks": "目录", "vod_tag": "folder",
                    "ratio": 1.33})
                self._p6_walk(cpath, depth + 1, out, seen)
            elif self.isVideoFormat(name):
                vid = _pan6_pid(c.get("identity"), cpath)
                if vid in seen:
                    continue
                seen.add(vid)
                out.append({"vod_id": vid, "vod_name": name,
                    "vod_pic": VIDEO_PIC,
                    "vod_remarks": _format_size(c.get("size")),
                    "ratio": 1.33})

    def _p6_walk_items(self):
        w = self._p6_walk_cache
        if w.get("items") and \
                time.time() - w.get("ts", 0) < self.pan6_search_ttl:
            return w["items"]
        return None

    def _p6_search_local(self, key):
        key = _to_text(key).lower()
        if not key:
            return []
        if not self._p6_ensure_login():
            return []
        now = time.time()
        if now - self._p6_last_search_ts < PAN6_SEARCH_COOLDOWN:
            items = self._p6_walk_items()
            if items is None:
                return []
        else:
            self._p6_last_search_ts = now
            items = self._p6_walk_items()
            if items is None:
                all_items = []
                try:
                    self._p6_walk("/", 0, all_items, set())
                except Exception:
                    return []
                self._p6_walk_cache = {"ts": time.time(),
                    "items": all_items}
                items = all_items
        hit = []
        for item in items:
            name = (item.get("vod_name") or "").lower()
            if key in name:
                hit.append(item)
            if len(hit) >= PAN6_SEARCH_LIMIT:
                break
        return hit

    @staticmethod
    def _p6_magnet_hash(magnet):
        m = re.search(r"btih:([0-9a-fA-F]{40}|[0-9a-zA-Z]{32})",
            magnet or "")
        return m.group(1).lower() if m else ""

    def _p6_offline_add(self, magnet):
        msg = b""
        msg += _p6_enc_str(8, magnet)
        if self.pan6_save_path:
            msg += _p6_enc_str(20, self.pan6_save_path)
        data, err = self._p6_grpc("/v6.services.pub.PubOfflineTask/Add", msg,
            attempts=2, timeout=18)
        if err:
            return None, err
        return data or {}, ""

    def _p6_offline_list(self, page=1, limit=20):
        scan = b""
        scan += _p6_enc_i64(2, limit)
        scan += _p6_enc_i32(4, max(1, int(page or 1)))
        data, err = self._p6_grpc("/v6.services.pub.PubOfflineTask/List",
            _p6_enc_msg(3, scan), attempts=2,
            timeout=12)
        if err or not data:
            return [], err or "离线列表失败"
        return _p6_as_msgs(data.get(1)
            if isinstance(data, dict) else None), ""

    def _p6_cached_task_list(self, ttl=None):
        if ttl is None:
            ttl = PAN6_TASK_LIST_TTL
        now = time.time()
        if self._p6_task_list_ts > 0 and \
                now - self._p6_task_list_ts < ttl:
            return self._p6_task_list_tasks
        tasks = []
        pages = max(1, int(self.pan6_find_pages or PAN6_FIND_PAGES))
        for page in range(1, pages + 1):
            try:
                rows, err = self._p6_offline_list(page,
                    PAN6_FIND_PAGE_LIMIT)
            except Exception:
                break
            if err or not rows:
                break
            tasks.extend(rows)
            if len(rows) < PAN6_FIND_PAGE_LIMIT:
                break
        self._p6_task_list_tasks = tasks
        self._p6_task_list_ts = time.time()
        return tasks

    def _p6_invalidate_task_list(self):
        self._p6_task_list_ts = 0.0
        self._p6_task_list_tasks = []

    def _p6_offline_find_task(self, info_hash):
        info_hash = (info_hash or "").lower()
        if not info_hash:
            return None
        try:
            tasks = self._p6_cached_task_list()
        except Exception:
            return None
        for tb in tasks:
            try:
                t = _p6_dec_fields(tb)
                h = self._p6_magnet_hash(_p6_as_str(t.get(8)))
                if h and h == info_hash:
                    return t
            except Exception:
                continue
        return None

    def _p6_find_task_safe(self, info_hash):
        try:
            return self._p6_offline_find_task(info_hash)
        except Exception:
            return None

    @staticmethod
    def _p6_task_detail(task):
        if not task:
            return False, False, 0, "任务未找到", ""
        file = _p6_as_str(task.get(6))
        status = _p6_as_int(task.get(3), -1)
        code = _p6_as_int(task.get(12), 0)
        msg = _p6_as_str(task.get(13))
        name = _p6_as_str(task.get(10)) or file
        try:
            pct = int(float(_p6_as_int(task.get(16), 0)))
        except Exception:
            pct = 0
        if code or msg:
            return False, True, 0, msg or ("离线失败 code=%d" % code), ""
        if file or status >= 1000 or pct >= 100:
            return True, False, 100, name or "完成", file
        return False, False, pct, name or "下载中", ""

    def _p6_quick_probe(self, info_hash):
        task = self._p6_find_task_safe(info_hash)
        if not task:
            return None, False, False, 0, "任务不存在"
        done, failed, pct, msg, _ = self._p6_task_detail(task)
        return task, done, failed, pct, msg

    def _p6_resolve_task_file(self, task):
        file = _p6_as_str(task.get(6))
        if file:
            return file
        name = _p6_as_str(task.get(10))
        if not name:
            return ""
        bases = []
        if self.pan6_save_path:
            bases.append(self.pan6_save_path)
        for b in PAN6_INBOX_PATHS:
            if b not in bases:
                bases.append(b)

        name_low = name.lower()
        stem = name_low.rsplit(".", 1)[0] if "." in name_low else name_low

        def _match(cname):
            cl = (cname or "").lower()
            if not cl:
                return False
            if cl == name_low:
                return True
            cstem = cl.rsplit(".", 1)[0] if "." in cl else cl
            return cstem == stem

        def _pick_in_dir(dir_path):
            vids = []
            for c in self._p6_list_children(dir_path or "/"):
                cpath = c.get("path") or ""
                if not cpath or c.get("is_dir"):
                    continue
                cname = c.get("name") or ""
                if not self.isVideoFormat(cname):
                    continue
                vids.append(c)
            filtered = [c for c in vids
                if not any(k in (c.get("name") or "").lower()
                    for k in PAN6_SKIP_KEYWORDS)]
            if filtered:
                vids = filtered
            if not vids:
                return ""
            vids.sort(key=lambda c: c.get("size") or 0, reverse=True)
            return vids[0].get("path") or ""

        for _attempt in range(3):
            for base in bases:
                base = base.rstrip("/") or ""
                info = self._p6_file_info(base + "/" + name)
                if info:
                    return info.get("path") or (base + "/" + name)
            for base in bases:
                for c in self._p6_list_children(base or "/"):
                    cname = c.get("name") or ""
                    cpath = c.get("path") or ""
                    if not cpath:
                        continue
                    if not c.get("is_dir") and _match(cname):
                        return cpath
                    if c.get("is_dir"):
                        cn = cname.lower()
                        if ((stem and stem in cn) or (cn and cn in stem)
                            or _match(cname)):
                            hit = _pick_in_dir(cpath)
                            if hit:
                                return hit
            for base in bases:
                for c in self._p6_list_children(base or "/"):
                    cname = c.get("name") or ""
                    cpath = c.get("path") or ""
                    if not cpath or not c.get("is_dir"):
                        continue
                    hit = _pick_in_dir(cpath)
                    if hit:
                        return hit
            time.sleep(0.5)
        return ""

    def _submit_offline_pan6(self, magnet):
        if not self._p6_ensure_login():
            tip = self._login_error or \
                "请配置 pan6User/pan6Pass 或 pan6Token"
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "未配置6盘账号，无法提交离线（%s）" % tip}
        info_hash = self._p6_magnet_hash(magnet)
        if not info_hash:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "无法从磁力中解析 info_hash"}

        if self.enable_offline_monitor:
            self._p6_start_monitor()

        cached_file = self._cache_pan6_file.get(info_hash)
        if cached_file:
            res = self._p6_play_path(cached_file, info_hash)
            if res.get("url"):
                return res
            self._cache_pan6_file.pop(info_hash, None)

        t = self._cache_pan6_task.get(info_hash)
        if isinstance(t, dict) and t.get("state") == "failed" \
                and time.time() - t.get("ts", 0) < PAN6_FAILED_TTL:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "6盘离线任务失败: %s"
                % (t.get("msg") or "离线下载失败")}

        task, done, failed, pct, msg = self._p6_quick_probe(info_hash)
        if failed:
            self._cache_pan6_task[info_hash] = {"ts": time.time(),
                "state": "failed",
                "msg": msg}
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "6盘离线任务失败: %s" % msg}
        if done and task:
            file = self._p6_resolve_task_file(task)
            if file:
                self._cache_pan6_file[info_hash] = file
                self._cache_pan6_task[info_hash] = {"ts": time.time(),
                    "state": "done"}
                return self._p6_play_path(file, info_hash)
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "6盘离线已完成，但未找到文件，请确认保存路径 %s"
                % self.pan6_save_path}
        if task and not done:
            self._cache_pan6_task[info_hash] = {
                "ts": time.time(), "state": "downloading",
                "pct": pct, "msg": msg}
            if self.pan6_play_wait > 0:
                task2, wait_msg = self._p6_wait_done_task(
                    info_hash, timeout=self.pan6_play_wait)
                if task2:
                    file = self._p6_resolve_task_file(task2)
                    if file:
                        self._cache_pan6_file[info_hash] = file
                        self._cache_pan6_task[info_hash] = {
                            "ts": time.time(), "state": "done"}
                        return self._p6_play_path(file, info_hash)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "6盘离线下载中（%s），稍后再点一次即可自动播放"
                    % (wait_msg or "请稍候")}
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "6盘离线下载中（%d%%），请稍后重试" % pct}

        now = time.time()
        if now - self._p6_last_submit.get(info_hash, 0) < \
                PAN6_SUBMIT_COOLDOWN:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "刚提交过6盘离线，请稍后重试"}

        with self._offline_lock:
            inflight = info_hash in self._offline_pending
            if not inflight:
                self._offline_pending.add(info_hash)
        if inflight:
            task = self._p6_find_task_safe(info_hash)
            if task:
                done, failed, pct, msg, _ = self._p6_task_detail(task)
                if failed:
                    return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "6盘离线任务失败: %s" % msg}
                if done:
                    file = self._p6_resolve_task_file(task)
                    if file:
                        self._cache_pan6_file[info_hash] = file
                        return self._p6_play_path(file, info_hash)
            if self.pan6_play_wait > 0:
                task2, wait_msg = self._p6_wait_done_task(
                    info_hash, timeout=self.pan6_play_wait)
                if task2:
                    file = self._p6_resolve_task_file(task2)
                    if file:
                        self._cache_pan6_file[info_hash] = file
                        self._cache_pan6_task[info_hash] = {
                            "ts": time.time(), "state": "done"}
                        return self._p6_play_path(file, info_hash)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "6盘离线下载中（%s），稍后再点一次即可自动播放"
                    % (wait_msg or "请稍候")}
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "6盘离线正在提交中，稍后再点一次即可自动播放"}

        try:
            _res, err = self._p6_offline_add(magnet)
            self._p6_last_submit[info_hash] = now
        except Exception as e:
            self._p6_invalidate_task_list()
            with self._offline_lock:
                self._offline_pending.discard(info_hash)
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "提交6盘离线失败：%s" % e}

        self._p6_invalidate_task_list()

        if err:
            task = self._p6_find_task_safe(info_hash)
            if task:
                done, failed, pct, msg, _ = self._p6_task_detail(task)
                if failed:
                    with self._offline_lock:
                        self._offline_pending.discard(info_hash)
                    return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "6盘离线任务失败: %s" % msg}
                if done:
                    file = self._p6_resolve_task_file(task)
                    if file:
                        self._cache_pan6_file[info_hash] = file
                        with self._offline_lock:
                            self._offline_pending.discard(info_hash)
                        return self._p6_play_path(file, info_hash)
                with self._offline_lock:
                    self._offline_pending.discard(info_hash)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "6盘离线已在任务列表（%d%%），请稍后重试"
                    % pct}
            with self._offline_lock:
                self._offline_pending.discard(info_hash)
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "6盘离线提交失败：%s" % err}

        self._cache_pan6_task[info_hash] = {"ts": now, "state": "submitted"}

        if self.pan6_play_wait > 0:
            try:
                task, wait_msg = self._p6_wait_done_task(
                    info_hash, timeout=self.pan6_play_wait)
                if task:
                    file = self._p6_resolve_task_file(task)
                    if file:
                        self._cache_pan6_file[info_hash] = file
                        self._cache_pan6_task[info_hash] = {
                            "ts": time.time(), "state": "done"}
                        return self._p6_play_path(file, info_hash)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "已提交6盘离线，正在下载中（%s），"
                    "稍后再点一次即可自动播放"
                    % (wait_msg or "等待完成")}
            finally:
                with self._offline_lock:
                    self._offline_pending.discard(info_hash)
        with self._offline_lock:
            self._offline_pending.discard(info_hash)
        return {"parse": 0, "jx": 0, "url": "", "header": {},
            "msg": "已提交6盘离线，正在下载中，稍后再点一次即可自动播放"}

    def _p6_wait_done_task(self, info_hash, timeout=None):
        budget = self.pan6_timeout if timeout is None \
            else max(0, int(timeout))
        deadline = time.time() + budget
        last = "0%"
        while True:
            task = self._p6_find_task_safe(info_hash)
            done, failed, pct, msg, _ = self._p6_task_detail(task)
            if done and task:
                return task, ""
            if failed:
                return None, msg
            last = "%d%%" % pct
            if time.time() >= deadline:
                return None, last
            time.sleep(PAN6_POLL_INTERVAL)

    def _p6_start_monitor(self):
        if not self.enable_offline_monitor:
            return
        with self._p6_monitor_lock:
            th = self._p6_monitor_thread
            if th is not None and th.is_alive():
                return
            self._p6_monitor_stop = False
            th = threading.Thread(target=self._p6_monitor_loop,
                name="pan6-offline-monitor",
                daemon=True)
            self._p6_monitor_thread = th
            th.start()

    def _p6_monitor_loop(self):
        while not self._p6_monitor_stop:
            try:
                self._p6_monitor_tick()
            except Exception:
                pass
            time.sleep(self._p6_monitor_interval())

    def _p6_monitor_interval(self):
        now = time.time()
        for t in self._cache_pan6_task.values():
            if not isinstance(t, dict):
                continue
            if t.get("state") not in ("submitted", "downloading",
                "resolving"):
                continue
            if now - t.get("ts", 0) < 60:
                return PAN6_MONITOR_BUSY
        return PAN6_MONITOR_IDLE

    def _p6_monitor_tick(self):
        now = time.time()
        targets = []
        for h, t in list(self._cache_pan6_task.items()):
            if not isinstance(t, dict):
                continue
            st = t.get("state")
            if st not in ("submitted", "downloading", "resolving"):
                continue
            if now - t.get("ts", 0) > PAN6_MONITOR_MAX_AGE:
                self._cache_pan6_task.pop(h, None)
                continue
            targets.append((h, t))
        for h, t in targets:
            try:
                self._p6_monitor_one(h, t, now)
            except Exception:
                continue

    def _p6_monitor_one(self, h, t, now):
        try:
            task = self._p6_offline_find_task(h)
        except Exception:
            return
        age = now - t.get("ts", now)
        if not task:
            if age < PAN6_TASK_WAIT_MAX:
                return
            self._cache_pan6_task[h] = {"ts": now, "state": "missing",
                "msg": "任务未找到"}
            return
        done, failed, pct, msg, file0 = self._p6_task_detail(task)
        if failed:
            self._cache_pan6_task[h] = {"ts": now, "state": "failed",
                "msg": msg}
            return
        if done:
            f = file0 or self._p6_resolve_task_file(task)
            if f:
                self._cache_pan6_file[h] = f
                self._cache_pan6_task[h] = {"ts": now, "state": "done",
                    "pct": 100, "msg": "完成"}
                try:
                    self._p6_play_path(f, h)
                except Exception:
                    pass
            elif age < PAN6_RESOLVE_MAX_AGE:
                self._cache_pan6_task[h] = {"ts": t.get("ts", now),
                    "state": "resolving",
                    "pct": 100,
                    "msg": "等待文件入库"}
            else:
                self._cache_pan6_task[h] = {"ts": now, "state": "failed",
                    "msg": "离线完成但未找到文件"}
            return
        self._cache_pan6_task[h] = {"ts": t.get("ts", now),
            "state": "downloading",
            "pct": pct, "msg": msg}

    def _p6_prewarm(self, magnet):
        try:
            if not self.enable_offline_pan6:
                return
            if not self._p6_ensure_login():
                return
            h = self._p6_magnet_hash(magnet)
            if not h:
                return
            if self._cache_pan6_url.get(h) or self._cache_pan6_file.get(h):
                return
            t = self._cache_pan6_task.get(h)
            if isinstance(t, dict) and t.get("state") in (
                "submitted", "downloading", "resolving", "done",
                "failed"):
                return
            self._submit_offline_pan6(magnet)
        except Exception:
            pass

from html import unescape

API = "https://rulel.com/wp-json/wp/v2"

HOST = "https://rulel.com"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

CAT_ID = 22392

# ---- 分类表：对照 rulel.com 首页导航补齐（原版只接了磁力总汇）
# 磁力总汇 22392 下挂的 5 个是 tag，不是分类，抓取时要走 tags 参数。
# 后面几个是站上的网盘区（PIKPAK资源及其子区）和图文区，
# 图文区在播放器里没有视频线路，但分类里能浏览、详情能看体积和原帖。
CAT_MAGNET = 22392
CAT_PIKPAK = 20216
CAT_APEX = 24990
CAT_LADA = 24567
CAT_PANDACLASS = 24140
CAT_JINRICP = 24139
CAT_SEXYGIRL = 1
CAT_COSPLAY = 751
CAT_JAVPHOTO = 1172
CAT_BOOKS = 20590

CATE = [
    {"type_id": str(CAT_MAGNET), "type_name": "全部磁力"},
    {"type_id": "22393", "type_name": "亚洲有码"},
    {"type_id": "22395", "type_name": "亚洲无码"},
    {"type_id": "22396", "type_name": "欧美无码"},
    {"type_id": "22394", "type_name": "国产原创"},
    {"type_id": "20222", "type_name": "中文字幕"},
    {"type_id": str(CAT_PIKPAK), "type_name": "PikPak资源"},
    {"type_id": str(CAT_LADA), "type_name": "LADA破解"},
    {"type_id": str(CAT_PANDACLASS), "type_name": "PandaClass"},
    {"type_id": str(CAT_JINRICP), "type_name": "JINRICP"},
    {"type_id": str(CAT_APEX), "type_name": "ApexDrive"},
    {"type_id": str(CAT_SEXYGIRL), "type_name": "美女写真"},
    {"type_id": str(CAT_COSPLAY), "type_name": "Cosplay"},
    {"type_id": str(CAT_JAVPHOTO), "type_name": "JAV.PHOTO"},
    {"type_id": str(CAT_BOOKS), "type_name": "情色小说"},
]

# 图文/小说区（没有视频线路，想收起来就给 ext 写 "galleryCats": 0）
GALLERY_CATS = {CAT_SEXYGIRL, CAT_COSPLAY, CAT_JAVPHOTO, CAT_BOOKS}

TAG_IDS = {22393, 22395, 22396, 22394, 20222}

# 首页混排：磁力 + PikPak 资源 + ApexDrive（后面两个的帖子里带 mypikpak 分享）
HOME_MIX = (CAT_MAGNET, CAT_PIKPAK, CAT_APEX)
HOME_MIX_PER = 8

PER_PAGE = 12

# 搜索范围：磁力 + PikPak 网盘区（原来只搜磁力，PikPak 帖子搜不到）
CAT_IDS = ",".join(str(x) for x in (
    CAT_MAGNET, CAT_PIKPAK, CAT_APEX, CAT_LADA, CAT_PANDACLASS, CAT_JINRICP))

PIC_PROXY = {
    "mode": "origin",
    "port": 9978,
    "mirrors": ("https://wsrv.nl/", "https://images.weserv.nl/"),
    "fallback": "https://img.icons8.com/color/48/video.png",
}

PAN115_APP_VER = "4.8.2"
PAN115_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 "
             "115Browser/36.0.0 Chromium/125")
# 取链/播放统一用普通 Chrome UA：115 直链与生成时的 UA+cookie 绑定鉴权，
# 用 115Browser UA 生成的直链在 TVBox 盒子里会因 UA 不匹配而 403 转圈。
# 与盘搜 P115_WEB_UA 保持一致，盒子端实际播放可正常带 cookie。
PAN115_WEB_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")

PAN115_FILE_PREFIX = "pan115f:"
OFF_PREFIX_115 = "http://115off/"

# ---- 网盘目录浏览（115 / 光鸭）----
# 与 PAN115_FILE_PREFIX 区分开：离线链路播放会触发"记本集/删上一部"，
# 而浏览自己网盘里的正式文件绝不能走那套清理逻辑，所以用独立前缀 + remember=False。
PAN115_DIR_PREFIX = "p115dir:"
PAN115_BFILE_PREFIX = "p115file:"
PAN115_BROWSE_LIMIT = 200
GY_DIR_PREFIX = "gydir:"
GY_BFILE_PREFIX = "gybfile:"

PAN115_PAGE_SIZE = 115
PAN115_SEARCH_LIMIT = 50
PAN115_POLL_TIMEOUT = 30
PAN115_POLL_INTERVAL = 1
PAN115_PLAY_WAIT = 30
PAN115_SKIP_KEYWORDS = PAN6_SKIP_KEYWORDS
PAN115_OFFLINE_DIR_NAMES = ("云下载", "离线下载")
PAN115_OFFLINE_DIR_CID = "3433001084296100958"

PAN115_URL_TTL = 1800
PAN115_SUBMIT_COOLDOWN = 8
PAN115_TASK_LIST_TTL = 2.0
PAN115_TASK_LIST_POLL_TTL = 0.6
PAN115_POLL_FAST = 0.4
PAN115_TASK_PAGE_LIMIT = 30
PAN115_FIND_PAGES = 4
PAN115_MAX_TRACKED = 3
PAN115_MONITOR_IDLE = 10.0
PAN115_MONITOR_BUSY = 3.0
PAN115_MONITOR_MAX_AGE = 7200
PAN115_TASK_WAIT_MAX = 45
PAN115_RESOLVE_MAX_AGE = 600
PAN115_FAILED_TTL = 60
PAN115_FILE_URL_TTL = 1500
PAN115_FILE_URL_FAIL_TTL = 10
PAN115_FILE_URL_CACHE_MAX = 200
PAN115_DISK_CACHE_MAX = 400
P115_DELAY_DELETE = 0
P115_KEEP_PREV = 0

PAN115_RSA_N = 0x8686980c0f5a24c4b9d43020cd2c22703ff3f450756529058b1cf88f09b8602136477198a6e2683149659bd122c33592fdb5ad47944ad1ea4d36c6b172aad6338c3bb6ac6227502d010993ac967d1aef00f0c8e038de2e4d3bc2ec368af2e9f10a6f1eda4f7262f136420c07c331b871bf139f74f3010e3c4fe57df3afb71683
PAN115_RSA_E = 0x10001
PAN115_KEY_TABLE = bytes([
    240, 229, 105, 174, 191, 220, 191, 138, 26, 69, 232, 190, 125, 166, 115, 184,
    222, 143, 231, 196, 69, 218, 134, 196, 155, 100, 139, 20, 106, 180, 241, 170,
    56, 1, 53, 158, 38, 105, 44, 134, 0, 107, 79, 165, 54, 52, 98, 166,
    42, 150, 104, 24, 242, 74, 253, 189, 107, 151, 143, 77, 143, 137, 19, 183,
    108, 142, 147, 237, 14, 13, 72, 62, 215, 47, 136, 216, 254, 254, 126, 134,
    80, 149, 79, 209, 235, 131, 38, 52, 219, 102, 123, 156, 126, 157, 122, 129,
    50, 234, 182, 51, 222, 58, 169, 89, 52, 102, 59, 170, 186, 129, 96, 72,
    185, 213, 129, 156, 248, 108, 132, 119, 255, 84, 120, 38, 95, 190, 232, 30,
    54, 159, 52, 128, 92, 69, 44, 155, 118, 213, 27, 143, 204, 195, 184, 245,
])

_PAN115_LIXIAN_HEADERS = {
    "User-Agent": PAN115_UA,
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://115.com/web/lixian/",
    "Origin": "https://115.com",
}
_PAN115_FILES_HEADERS = {
    "User-Agent": PAN115_UA,
    "Referer": "https://webapi.115.com/bridge_2.0.html?namespace=Core.DataAccess&api=UDataAPI&_t=v5",
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/plain, */*",
}
_PAN115_SEARCH_HEADERS = {
    "User-Agent": PAN115_UA,
    "Referer": "https://115.com/",
    "Accept": "application/json, text/plain, */*",
}

def _115_env(name, default=""):
    try:
        return os.environ.get(name, default) or default
    except Exception:
        return default

def _115_json(text, fallback=None):
    try:
        return json.loads(str(text or ""))
    except Exception:
        return fallback if fallback is not None else {}

def _115_deep_find(obj, keys):
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        for v in obj.values():
            r = _115_deep_find(v, keys)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _115_deep_find(v, keys)
            if r:
                return r
    return ""

def _115_chunks(start, end, step=1):
    out = []
    nxt = start + step
    while nxt < end:
        out.append((start, nxt))
        start = nxt
        nxt += step
    if start != end:
        out.append((start, end))
    return out

def _115_bytes_to_int(b):
    out = 0
    for byte in b:
        out = (out << 8) | byte
    return out

def _115_int_to_bytes(value, length=None):
    if length is None:
        length = max(1, (value.bit_length() + 7) // 8)
    out = bytearray(length)
    for i in range(length - 1, -1, -1):
        out[i] = value & 0xFF
        value >>= 8
    return bytes(out)

def _115_xor_bytes(a, b):
    return bytes(x ^ y for x, y in zip(a, b))

def _115_xor_by_key(input_bytes, key):
    out = bytearray(len(input_bytes))
    head = len(input_bytes) & 3
    if head:
        out[0:head] = _115_xor_bytes(input_bytes[0:head], key[0:head])
    for (f, t) in _115_chunks(head, len(input_bytes), len(key)):
        seg = input_bytes[f:t]
        klen = len(key)
        for i in range(len(seg)):
            out[f + i] = seg[i] ^ key[i % klen]
    return bytes(out)

def _115_mod_pow(base, exp, mod):
    if mod == 1:
        return 0
    result = 1
    base %= mod
    while exp:
        if exp & 1:
            result = (result * base) % mod
        exp >>= 1
        base = (base * base) % mod
    return result

def _115_encode_block(input_bytes):
    block = bytearray(128)
    fill_end = 127 - len(input_bytes)
    for i in range(1, max(1, fill_end)):
        block[i] = 2
    block[0] = 0
    block[128 - len(input_bytes):128] = input_bytes
    return _115_bytes_to_int(bytes(block))

def _115_table_key(seed, length):
    out = bytearray(length)
    n = length * (length - 1)
    s = 0
    for i in range(length):
        mixed = (seed[i] + PAN115_KEY_TABLE[s]) & 255
        out[i] = PAN115_KEY_TABLE[n] ^ mixed
        n -= length
        s += length
    return bytes(out)

def _115_encrypt_payload(value):
    input_bytes = value.encode("utf-8") if isinstance(value, str) \
        else bytes(value)
    step1 = _115_xor_by_key(input_bytes, bytes([141, 165, 165, 141]))
    step2 = step1[::-1]
    step3 = _115_xor_by_key(
        step2, bytes([120, 6, 173, 76, 51, 134, 93, 24, 76, 1, 63, 70]))
    padded = bytes(16) + step3
    blocks = _115_chunks(0, len(padded), 117)
    out = bytearray(len(blocks) * 128)
    pos = 0
    for (f, t) in blocks:
        enc = _115_mod_pow(_115_encode_block(padded[f:t]),
                           PAN115_RSA_E, PAN115_RSA_N)
        out[pos:pos + 128] = _115_int_to_bytes(enc, 128)
        pos += 128
    return base64.b64encode(bytes(out)).decode("ascii")

def _115_decrypt_payload(value):
    raw = base64.b64decode(value)
    merged = bytearray()
    for (f, t) in _115_chunks(0, len(raw), 128):
        dec = _115_int_to_bytes(
            _115_mod_pow(_115_bytes_to_int(raw[f:t]),
                         PAN115_RSA_E, PAN115_RSA_N))

        idx = dec.find(b"\x00", 1)
        merged.extend(dec[idx + 1:] if idx >= 0 else dec)
    if len(merged) < 16:
        return ""
    seed = merged[0:16]
    key = _115_table_key(seed, 12)
    body = _115_xor_by_key(merged[16:], key)[::-1]
    plain = _115_xor_by_key(body, bytes([141, 165, 165, 141]))
    try:
        return plain.decode("utf-8")
    except Exception:
        return ""

def _115_build_downurl_body(payload_dict):
    enc = _115_encrypt_payload(
        json.dumps(payload_dict, separators=(",", ":")))
    return "data=" + urllib.parse.quote(enc, safe="")

def _115_extract_encrypted(data):
    if isinstance(data, str):
        try:
            parsed = json.loads(data)
        except Exception:
            return data, None
        return _115_extract_encrypted(parsed)
    if isinstance(data, dict):
        enc = ""
        d = data.get("data")
        if isinstance(d, str):
            enc = d
        elif isinstance(d, dict) and isinstance(d.get("data"), str):
            enc = d["data"]
        return enc, data
    return "", data

def _115_decode_downurl_response(data):
    enc, payload = _115_extract_encrypted(data)
    if not enc:
        return payload or {}
    try:
        return json.loads(_115_decrypt_payload(enc))
    except Exception:
        if isinstance(payload, dict):
            return payload
        raise

def _115_find_url_deep(obj):
    return _115_deep_find(obj, ("url",))

def _115_find_msg_deep(obj):
    return _115_deep_find(obj, ("msg", "message", "error"))

def _115_scan_url(text):
    try:
        text = str(text or "")
    except Exception:
        return ""
    best = ""
    for u in re.findall(r"https?://[^\s\"'<>\\)]+", text):
        low = u.lower()
        if low.endswith(VIDEO_EXTS) or ".m3u8" in low:
            return u
        if not best:
            best = u
    return best

def _115_set_cookie_text(set_cookie):
    if not set_cookie:
        return ""
    if isinstance(set_cookie, str):
        set_cookie = [set_cookie]
    pairs = []
    for v in set_cookie:
        kv = str(v).split(";")[0].strip()
        if kv:
            pairs.append(kv)
    return "; ".join(pairs)

_115_DISK_LOCK = threading.Lock()

# ---------- 浏览保护 ----------
# 浏览模式下播放的是用户自己网盘里的正式文件，绝不能进"离线临时文件"的清理链。
# 这里把浏览播放过的 pickcode / fid 落到临时目录，note_from_cdn_url 命中就直接跳过，
# 免得播放器把缓存的直链拿回来点播时被当成"上一部临时文件"删掉。
_BROWSE_GUARD_LOCK = threading.RLock()
_BROWSE_GUARD = {}


def _browse_guard_path(kind):
    try:
        return os.path.join(tempfile.gettempdir(),
                            ".niuc_browse_%s.json" % kind)
    except Exception:
        return ""


def _browse_guard_bucket(kind):
    with _BROWSE_GUARD_LOCK:
        b = _BROWSE_GUARD.get(kind)
        if isinstance(b, set):
            return b
        s = set()
        p = _browse_guard_path(kind)
        if p:
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    s = set(_to_text(x) for x in data if x)
            except Exception:
                pass
        _BROWSE_GUARD[kind] = s
        return s


def _browse_guard_add(kind, *keys):
    ks = [k for k in (_to_text(x) for x in keys) if k]
    if not ks:
        return
    b = _browse_guard_bucket(kind)
    changed = False
    with _BROWSE_GUARD_LOCK:
        for k in ks:
            if k not in b:
                b.add(k)
                changed = True
        if len(b) > 800:
            while len(b) > 400:
                b.pop()
            changed = True
    if changed:
        p = _browse_guard_path(kind)
        if p:
            try:
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(list(b), f)
            except Exception:
                pass


def _browse_guard_has(kind, *keys):
    b = _browse_guard_bucket(kind)
    for k in (_to_text(x) for x in keys):
        if k and k in b:
            return True
    return False


def _115_cache_path():
    try:
        return os.path.join(tempfile.gettempdir(),
                            "niuc_pan115_cache.json")
    except Exception:
        return ""

def _115_disk_load():
    path = _115_cache_path()
    data = {}
    if path:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    pc = data.get("pc") if isinstance(data.get("pc"), dict) else {}
    url = data.get("u") if isinstance(data.get("u"), dict) else {}
    f = data.get("f") if isinstance(data.get("f"), dict) else {}
    n = data.get("n") if isinstance(data.get("n"), dict) else {}
    return {"pc": pc, "u": url, "f": f, "n": n}

def _115_disk_save(data):
    path = _115_cache_path()
    if not path:
        return
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except Exception:
        pass

def _115_url_expire(url, ttl=PAN115_URL_TTL):
    now = time.time()
    exp = now + ttl
    try:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        t = int((q.get("t") or ["0"])[0])
        if t > now + 30:
            exp = min(t, exp) if ttl else t
    except Exception:
        pass
    return exp

class Pan115Spider:

    def __init__(self):
        self.s = None
        self.session = None
        self.sess = None
        self.cookie = PAN115_COOKIE
        self.enable_offline_115 = True
        self.enable_browse_115 = True
        self.enable_offline_monitor = True
        self.enable_offline_prewarm = True
        self.pan115_prewarm_count = 1
        self.pan115_timeout = PAN115_POLL_TIMEOUT
        self.pan115_play_wait = PAN115_PLAY_WAIT
        self.pan115_find_pages = PAN115_FIND_PAGES
        self.pan115_file_url_ttl = PAN115_FILE_URL_TTL
        self.pan115_file_url_fail_ttl = PAN115_FILE_URL_FAIL_TTL
        self.pan115_save_path = "0"
        self._cache_115_url = {}
        self._cache_115_file = {}
        self._cache_115_task = {}
        self._115_file_url_cache = {}
        self._115_file_url_fail = {}
        self._115_last_submit = {}
        self._115_task_list_ts = 0.0
        self._115_task_list_tasks = []
        self._115_task_list1_ts = 0.0
        self._115_task_list1_tasks = []
        self._115_disk_data = _115_disk_load()
        self._115_active_wait = 0
        self._115_monitor_thread = None
        self._115_monitor_stop = False
        self._115_monitor_lock = threading.Lock()
        self._offline_lock = threading.RLock()
        self._offline_pending = set()
        self._115_delay_delete = P115_DELAY_DELETE
        self._115_keep_prev = P115_KEEP_PREV
        self._115_hist_lock = threading.Lock()
        self._115_last_fid = {}
        self._115_last_name = {}
        self._115_safe_code = P115_SAFE_CODE
        self._115_safe_code_dead = False
        # pickcode -> info_hash / fid，用于 pan115f: 这种"只有 pickcode"的播放
        # 地址也能找回 hash 与待删 fid，否则删除链路会整条断掉。
        self._115_pc_hash = {}
        self._115_pc_fid = {}
        self._115_pc_name = {}
        # 落盘 CDN直链 pickcode -> 文件夹fid/hash 映射（照光鸭 _cache_cdn），
        # 播放器缓存直链回来、跨进程、目录被风控时靠它反查触发删除链。
        self._cache_cdn_115 = {}
        self._115_search_fid = {}
        self._115_purge_off = False
        self._115_purge_miss = 0

    def getName(self):
        return "115盘"

    def getDependence(self):
        return []

    def init(self, extend=""):
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}
        p115 = extend.get("pan115") \
            if isinstance(extend.get("pan115"), dict) else {}
        self.cookie = (
            _to_text(extend.get("pan115Cookie") or extend.get("pan115_cookie")
                     or p115.get("cookie"))
            or _115_env("PAN115_COOKIE") or _115_env("Y115_COOKIE")
            or _115_env("MY115_COOKIE") or PAN115_COOKIE
        )
        if "enableOffline115" in extend:
            self.enable_offline_115 = bool(extend["enableOffline115"])
        if "enableBrowse115" in extend:
            self.enable_browse_115 = bool(extend["enableBrowse115"])
        if "pan115Monitor" in extend:
            self.enable_offline_monitor = bool(extend["pan115Monitor"])
        if "pan115Prewarm" in extend:
            self.enable_offline_prewarm = bool(extend["pan115Prewarm"])
        if extend.get("pan115PrewarmCount") is not None:
            try:
                self.pan115_prewarm_count = max(
                    0, int(extend["pan115PrewarmCount"]))
            except Exception:
                pass
        if extend.get("pan115Timeout"):
            try:
                self.pan115_timeout = max(5, int(extend["pan115Timeout"]))
            except Exception:
                pass
        for _key in ("pan115PlayWait", "pan115FirstWait"):
            if extend.get(_key) is not None:
                try:
                    self.pan115_play_wait = max(
                        0, min(120, int(extend[_key])))
                except Exception:
                    pass
                break
        if extend.get("pan115FindPages") is not None:
            try:
                self.pan115_find_pages = max(
                    1, min(10, int(extend["pan115FindPages"])))
            except Exception:
                pass
        if extend.get("pan115SavePath") is not None:
            self.pan115_save_path = _to_text(
                extend.get("pan115SavePath")) or "0"
        if extend.get("p115DelayDelete") is not None:
            try:
                self._115_delay_delete = max(
                    0, min(86400, int(extend["p115DelayDelete"])))
            except Exception:
                pass
        if extend.get("p115KeepPrev") is not None:
            try:
                self._115_keep_prev = max(
                    0, min(5, int(extend["p115KeepPrev"])))
            except Exception:
                pass
        _sc = None
        if "p115SafeCode" in extend:
            _sc = _to_text(extend.get("p115SafeCode"))
        elif "PAN_115_SAFE_CODE" in os.environ:
            _sc = _to_text(os.environ.get("PAN_115_SAFE_CODE"))
        if _sc is not None:
            self._115_safe_code = (
                "" if _sc.strip().lower() in (
                    "", "0", "off", "false", "none", "no", "-", "关")
                else _sc)
        for _key, _attr, _lo, _hi in (
            ("pan115FileUrlTTL", "pan115_file_url_ttl", 10, 86400),
            ("pan115UrlFailTTL", "pan115_file_url_fail_ttl", 0, 600),
        ):
            _val = extend.get(_key, p115.get(_key))
            if _val is None:
                continue
            try:
                setattr(self, _attr, max(_lo, min(_hi, int(_val))))
            except Exception:
                pass
        if requests and self.session is None:
            self.session = requests.Session()
            self.session.headers.update({
                "User-Agent": PAN115_UA,
                "Accept": "application/json, text/plain, */*",
            })
            self.s = self.session
            self.sess = self.session

    def _115_browse_enabled(self):
        return bool(self.enable_browse_115 and _to_text(self.cookie))

    def _115_browse_items(self, cid="0"):
        """列一层 115 目录，返回 (dirs, files)；dirs 在前。
        只用 webapi/fs/files（和离线链路同一接口），不走 files/search，避开 911 风控。"""
        dirs, files = [], []
        seen = set()
        for it in self._115_list_dir(cid)[:PAN115_BROWSE_LIMIT]:
            if not isinstance(it, dict):
                continue
            name = _to_text(it.get("n") or it.get("name"))
            fid = _to_text(it.get("fid") or it.get("cid"))
            if not name or not fid or fid in seen:
                continue
            seen.add(fid)
            fc = _safe_int(it.get("fc"), -1)
            if fc == 0:
                dirs.append({"fid": fid, "name": name, "size": 0})
            elif fc == 1:
                pc = _to_text(it.get("pc"))
                if not pc or not self.isVideoFormat(name):
                    continue
                files.append({"fid": fid, "name": name,
                              "size": _safe_int(it.get("s"), 0), "pc": pc})
        dirs.sort(key=lambda x: x["name"])
        files.sort(key=lambda x: x["name"])
        return dirs, files

    def _115_browse_list(self, cid, page=1):
        page = max(1, _safe_int(page, 1))
        dirs, files = self._115_browse_items(cid)
        out = []
        for d in dirs:
            out.append({
                "vod_id": PAN115_DIR_PREFIX + d["fid"],
                "vod_name": d["name"], "vod_pic": FOLDER_PIC,
                "vod_remarks": "目录", "vod_tag": "folder", "ratio": 1.33,
            })
        for f in files:
            self._115_pc_name[f["pc"]] = f["name"]
            out.append({
                "vod_id": PAN115_BFILE_PREFIX + f["pc"],
                "vod_name": f["name"], "vod_pic": VIDEO_PIC,
                "vod_remarks": _format_size(f["size"]), "ratio": 1.33,
            })
        total = len(out)
        start = (page - 1) * PAN115_PAGE_SIZE
        items = out[start:start + PAN115_PAGE_SIZE]
        pagecount = max(1, (total + PAN115_PAGE_SIZE - 1) // PAN115_PAGE_SIZE)
        return {"list": items, "page": page, "pagecount": pagecount,
                "limit": PAN115_PAGE_SIZE, "total": total}

    def homeContent(self, filter=None):
        if not self._115_browse_enabled():
            return {"class": [], "filters": {}}
        return {"class": [{"type_id": PAN115_DIR_PREFIX + "0",
                           "type_name": "我的文件"}], "filters": {}}

    def homeVideoContent(self):
        return {"list": []}

    def categoryContent(self, tid, pg=1, filter=None, extend=None):
        t = _to_text(tid)
        if not t.startswith(PAN115_DIR_PREFIX) or not self._115_browse_enabled():
            return {"list": [], "page": 1, "pagecount": 1,
                    "limit": PAN115_PAGE_SIZE, "total": 0}
        cid = t[len(PAN115_DIR_PREFIX):].strip() or "0"
        try:
            return self._115_browse_list(cid, pg)
        except Exception:
            return {"list": [], "page": max(1, _safe_int(pg, 1)),
                    "pagecount": 1, "limit": PAN115_PAGE_SIZE, "total": 0}

    def searchContent(self, key, quick=False, pg="1"):
        return {"list": [], "page": 1, "pagecount": 1,
                "limit": PAN115_SEARCH_LIMIT, "total": 0}

    def detailContent(self, ids):
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids \
            else str(ids or "")
        if vid.startswith(PAN115_BFILE_PREFIX):
            pc = vid[len(PAN115_BFILE_PREFIX):].strip()
            name = self._115_pc_name.get(pc) or "115文件"
            return {"list": [{
                "vod_id": vid, "vod_name": name, "vod_pic": VIDEO_PIC,
                "vod_content": "115盘文件",
                "vod_play_from": "115盘",
                "vod_play_url": "%s$%s" % (_ep_name(name), vid),
            }]}
        if vid.startswith(PAN115_DIR_PREFIX):
            cid = vid[len(PAN115_DIR_PREFIX):].strip() or "0"
            name = "115盘"
            eps = []
            try:
                dirs, files = self._115_browse_items(cid)
                for f in files:
                    eps.append("%s$%s%s" % (_ep_name(f["name"]),
                                            PAN115_BFILE_PREFIX, f["pc"]))
                    self._115_pc_name[f["pc"]] = f["name"]
                if not files and len(dirs) == 1:
                    # 单层包一层的常见结构：自动下钻一层，免得用户多点一次
                    dirs2, files2 = self._115_browse_items(dirs[0]["fid"])
                    for f in files2:
                        eps.append("%s$%s%s" % (_ep_name(f["name"]),
                                                PAN115_BFILE_PREFIX, f["pc"]))
                        self._115_pc_name[f["pc"]] = f["name"]
                    if dirs2:
                        for d in dirs2:
                            eps.append("%s$%s%s" % (_ep_name(d["name"], "目录"),
                                                    PAN115_DIR_PREFIX, d["fid"]))
            except Exception:
                pass
            return {"list": [{
                "vod_id": vid, "vod_name": name, "vod_pic": FOLDER_PIC,
                "vod_content": "115盘目录",
                "vod_play_from": "115盘" if eps else "",
                "vod_play_url": "#".join(eps),
            }]}
        if vid.startswith(PAN115_FILE_PREFIX):
            return {"list": [{
                "vod_id": vid, "vod_name": "115文件", "vod_pic": VIDEO_PIC,
                "vod_content": "115盘文件",
                "vod_play_from": "115盘",
                "vod_play_url": "115文件$%s" % vid,
            }]}
        return {"list": []}

    def playerContent(self, flag, ids, vipFlags=None):
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids \
            else str(ids or "")
        if vid.startswith(OFF_PREFIX_115):
            b64 = vid[len(OFF_PREFIX_115):].strip()
            try:
                magnet = base64.b64decode(b64.encode("ascii")).decode("utf-8")
            except Exception:
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "磁力解码失败"}
            return self._submit_offline_115(magnet)
        if vid.startswith("115off:"):
            return self._submit_offline_115(vid[7:].strip())
        if vid.startswith(PAN115_BFILE_PREFIX):
            # 浏览自己网盘里的正式文件：只取直链，不写历史、不触发"删上一部"。
            # （离线链路那套清理逻辑只针对临时转存/离线文件，绝不能作用到用户自己的库）
            pc = vid[len(PAN115_BFILE_PREFIX):].strip()
            if not self._115_browse_enabled():
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "115 未配置 Cookie"}
            _browse_guard_add("115", pc)
            return self._115_play_pickcode(pc, "", remember=False,
                                           note_cdn=False)
        if vid.startswith(PAN115_FILE_PREFIX):
            # 地址形如 pan115f:<pickcode>@<info_hash>，hash 由 _p115_eps 内嵌，
            # 播放时不再依赖反查（反查对"刚离线完还没播过"的集数必然失败）。
            rest = vid[len(PAN115_FILE_PREFIX):].strip()
            info_hash = ""
            if "@" in rest:
                pickcode, info_hash = rest.split("@", 1)
                pickcode = pickcode.strip()
                info_hash = info_hash.strip().lower()
            else:
                pickcode = rest
            if not info_hash:
                info_hash = self._115_hash_of_pc(pickcode)
            if info_hash and pickcode:
                try:
                    self._115_pc_hash[pickcode] = info_hash
                except Exception:
                    pass
            return self._115_play_pickcode(pickcode, info_hash)
        return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "不支持的播放参数"}

    def localProxy(self, param):
        return [404, "text/plain", b"Not Found", {}]

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        return _to_text(url).lower().endswith(VIDEO_EXTS)

    def action(self, action):
        return {}

    def destroy(self):
        self._115_monitor_stop = True
        self._cache_115_url.clear()
        self._cache_115_file.clear()
        self._cache_115_task.clear()
        self._115_file_url_cache.clear()
        self._115_file_url_fail.clear()
        self._115_last_submit.clear()
        self._115_task_list_tasks = []
        try:
            if self.session is not None:
                self.session.close()
        except Exception:
            pass
        self.s = self.session = self.sess = None

    def _115_headers(self, base):
        h = dict(base)
        if self.cookie:
            h["Cookie"] = self.cookie
        return h

    def _115_require(self):
        if not self.cookie:
            raise RuntimeError("未检测到115 Cookie")
        if not requests:
            raise RuntimeError("requests 模块不可用")
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({
                "User-Agent": PAN115_UA,
                "Accept": "application/json, text/plain, */*",
            })
            self.s = self.session
            self.sess = self.session

    def _115_disk_get_pc(self, h):
        try:
            return _to_text(self._115_disk_data["pc"].get(h or ""))
        except Exception:
            return ""

    def _115_disk_drop_pc(self, h):
        try:
            if self._115_disk_data["pc"].pop(h, None) is not None:
                self._115_disk_flush()
        except Exception:
            pass

    def _115_disk_get_url(self, h):
        try:
            it = self._115_disk_data["u"].get(h or "")
        except Exception:
            return None
        if not isinstance(it, dict):
            return None
        if not it.get("url") or float(it.get("exp") or 0) <= time.time():
            return None
        return it

    def _115_disk_get_fid(self, h):
        try:
            return _to_text(self._115_disk_data["f"].get((h or "").lower()))
        except Exception:
            return ""

    def _115_disk_put(self, h, pc="", url="", ck="", fid="", name=""):
        h = (h or "").lower()
        if not h:
            return
        try:
            if pc:
                self._115_disk_data["pc"][h] = pc
            if url:
                self._115_disk_data["u"][h] = {
                    "url": url, "ck": ck or "",
                    "exp": _115_url_expire(url)}
            if fid:
                self._115_disk_data["f"][h] = fid
            if name:
                self._115_disk_data.setdefault("n", {})[h] = name
            self._115_disk_flush()
        except Exception:
            pass

    def _115_disk_flush(self):
        with _115_DISK_LOCK:
            now = time.time()
            u = self._115_disk_data.get("u") or {}
            for k in [k for k, v in u.items()
                      if not isinstance(v, dict)
                      or float(v.get("exp") or 0) <= now]:
                u.pop(k, None)
            pc = self._115_disk_data.get("pc") or {}
            if len(pc) > PAN115_DISK_CACHE_MAX:
                for k in list(pc.keys())[:len(pc) - PAN115_DISK_CACHE_MAX]:
                    pc.pop(k, None)
            if len(u) > PAN115_DISK_CACHE_MAX:
                for k in list(u.keys())[:len(u) - PAN115_DISK_CACHE_MAX]:
                    u.pop(k, None)
            _115_disk_save(self._115_disk_data)

    @staticmethod
    def _115_magnet_hash(magnet):
        m = re.search(r"btih:([0-9a-fA-F]{40}|[0-9a-zA-Z]{32})",
                      magnet or "")
        return m.group(1).lower() if m else ""

    @staticmethod
    def _115_result(url, cookie=""):
        return {
            "parse": 0, "jx": 0, "playUrl": "", "url": url,
            "header": {"User-Agent": PAN115_WEB_UA, "Cookie": cookie,
                       "Referer": "https://115.com/"},
        }

    def _115_offline_add(self, magnet):
        self._115_require()
        url = "https://115.com/web/lixian/?ct=lixian&ac=add_task_urls"
        post_data = {"url[0]": magnet, "wp_save_path": self.pan115_save_path,
                     "appVer": PAN115_APP_VER}
        r = self.session.post(url,
                              headers=self._115_headers(
                                  _PAN115_LIXIAN_HEADERS),
                              data=post_data, timeout=30)
        try:
            result = r.json()
        except Exception:
            return True, ""
        if isinstance(result, dict) and result.get("state"):
            return True, ""
        if isinstance(result, dict):
            msg = _to_text(result.get("error_msg") or result.get("message")
                           or result.get("errmsg"))
            return False, msg or "添加离线任务失败"
        return False, "添加离线任务失败"

    def _115_task_list(self, page=1):
        url = ("https://115.com/web/lixian/?ct=lixian&ac=task_lists&page=%d"
               % max(1, int(page or 1)))
        r = self.session.get(url,
                             headers=self._115_headers(
                                 _PAN115_LIXIAN_HEADERS),
                             timeout=15)
        data = _115_json(r.text, {})
        tasks = data.get("tasks") if isinstance(data, dict) else None
        return tasks if isinstance(tasks, list) else []

    def _115_collect_tasks(self, first_only=False, max_age=None):
        if max_age is None:
            max_age = PAN115_TASK_LIST_TTL
        pages = max(1, int(self.pan115_find_pages or PAN115_FIND_PAGES))
        now = time.time()
        if (self._115_task_list1_ts > 0
                and now - self._115_task_list1_ts < max_age):
            rows = self._115_task_list1_tasks
        else:
            rows = self._safe_task_page(1)
            self._115_task_list1_tasks = rows
            self._115_task_list1_ts = time.time()
        if not rows:
            return []
        tasks = list(rows)
        if first_only or pages <= 1 or len(rows) < PAN115_TASK_PAGE_LIMIT:
            return tasks
        rest = list(range(2, pages + 1))
        got = {}
        if ThreadPoolExecutor is not None and len(rest) > 1:
            try:
                with ThreadPoolExecutor(max_workers=min(len(rest), 4)) as ex:
                    for p, rs in ex.map(
                            lambda p: (p, self._safe_task_page(p)), rest):
                        got[p] = rs
            except Exception:
                got = {}
        else:
            for p in rest:
                got[p] = self._safe_task_page(p)
        for p in rest:
            rs = got.get(p) or []
            if not rs:
                break
            tasks.extend(rs)
            if len(rs) < PAN115_TASK_PAGE_LIMIT:
                break
        return tasks

    def _safe_task_page(self, p):
        try:
            return self._115_task_list(p)
        except Exception:
            return []

    def _115_cached_task_list(self, ttl=None, first_only=False):
        if ttl is None:
            ttl = PAN115_TASK_LIST_TTL
        if first_only:
            return self._115_collect_tasks(first_only=True, max_age=ttl)
        now = time.time()
        if self._115_task_list_ts > 0 and \
                now - self._115_task_list_ts < ttl:
            return self._115_task_list_tasks
        tasks = self._115_collect_tasks(max_age=ttl)
        self._115_task_list_tasks = tasks
        self._115_task_list_ts = now
        return tasks

    def _115_invalidate_task_list(self):
        self._115_task_list_ts = 0.0
        self._115_task_list_tasks = []
        self._115_task_list1_ts = 0.0
        self._115_task_list1_tasks = []

    @staticmethod
    def _115_scan_tasks(tasks, info_hash):
        for t in tasks or []:
            try:
                h = _to_text(t.get("info_hash")).lower()
                if h and h == info_hash:
                    return t
            except Exception:
                continue
        return None

    def _115_find_task(self, info_hash, ttl=None, first_only=False):
        info_hash = (info_hash or "").lower()
        if not info_hash:
            return None

        try:
            first = self._115_cached_task_list(ttl=ttl, first_only=True)
        except Exception:
            first = []
        task = self._115_scan_tasks(first, info_hash)
        if task or first_only:
            return task
        try:
            all_tasks = self._115_cached_task_list(ttl=ttl)
        except Exception:
            return None
        return self._115_scan_tasks(all_tasks, info_hash)

    def _115_find_task_safe(self, info_hash, ttl=None, first_only=False):
        try:
            return self._115_find_task(info_hash, ttl=ttl,
                                       first_only=first_only)
        except Exception:
            return None

    @staticmethod
    def _115_task_detail(task):
        if not task:
            return False, False, 0, "任务未找到", ""
        status = _safe_int(task.get("status"), -1)
        pct = _safe_int(task.get("percentDone"), 0)
        name = _to_text(task.get("name"))
        pick_code = _to_text(task.get("pick_code"))
        file_id = _to_text(task.get("file_id"))
        msg = _to_text(task.get("status_text")) \
            or _to_text(task.get("display_status"))
        if status == 2 or pct >= 100 or (file_id and pick_code):
            return True, False, 100, name or "完成", pick_code
        if status < 0:
            return False, True, 0, msg or "115离线失败", ""
        return False, False, pct, name or "下载中", ""

    def _115_list_dir(self, cid="0"):
        """列 115 网盘目录（不用 /files/search，绕开风控 911）。"""
        try:
            self._115_require()
            r = self.session.get(
                "https://webapi.115.com/files",
                params={
                    "aid": 1, "cid": _to_text(cid) or "0",
                    "o": "user_ptime", "asc": 0, "offset": 0,
                    "show_dir": 1, "limit": 200, "type": 0,
                    "format": "json",
                },
                headers=self._115_headers({"Referer": "https://115.com/"}),
                timeout=20)
            d = _115_json(r.text, {})
            arr = d.get("data") if isinstance(d.get("data"), list) else []
            return arr
        except Exception:
            return []

    def _115_offline_cids(self):
        """115 BT/磁力离线的落点目录（云下载等），动态从根目录定位。"""
        out = []
        try:
            for it in self._115_list_dir("0"):
                nm = _to_text(it.get("n") or it.get("name"))
                fc = _safe_int(it.get("fc"), -1)
                if fc == 0 and any(k in nm for k in PAN115_OFFLINE_DIR_NAMES):
                    cid = _to_text(it.get("fid") or it.get("cid"))
                    if cid and cid not in out:
                        out.append(cid)
        except Exception:
            pass
        if PAN115_OFFLINE_DIR_CID and PAN115_OFFLINE_DIR_CID not in out:
            out.append(PAN115_OFFLINE_DIR_CID)
        return out

    @staticmethod
    def _115_magnet_name(magnet):
        """从磁力链接取显示名 dn=，用于按名字在网盘里定位文件夹。"""
        text = _to_text(magnet) or ""
        try:
            q = urllib.parse.parse_qs(
                urllib.parse.urlparse(text).query or "")
            dn = (q.get("dn") or q.get("DN") or [""])[0]
            if dn:
                return urllib.parse.unquote(dn).strip()
        except Exception:
            pass
        m = re.search(r"[?&]dn=([^&]+)", text)
        if m:
            try:
                return urllib.parse.unquote(m.group(1)).strip()
            except Exception:
                return m.group(1).strip()
        return ""

    @staticmethod
    def _115_name_key(name):
        """归一化名字：去扩展名/tmdb 标记/标点空格，转小写。"""
        s = _to_text(name).lower()
        s = re.sub(r"\.[a-z0-9]{1,5}$", "", s)
        s = re.sub(r"[\{\(\[]\s*tmdb(id)?[-_=]?\s*\d+\s*[\}\)\]]", "", s)
        s = re.sub(r"[\s\-_.·　]+", "", s)
        return s

    @staticmethod
    def _115_name_numbers(name):
        return set(re.findall(r"\d{5,}", _to_text(name)))

    def _115_find_video_on_disk(self, name, cid="0"):
        """光鸭式：按名字在网盘里找已落盘的视频，不看离线任务状态。
        115 的 BT 离线会建同名文件夹并把视频放进去，这里先定位文件夹再进里面找视频。
        返回候选 [(pickcode, del_fid, del_name), ...]，del_fid 传文件夹 fid 便于整部删除。
        """
        key = self._115_name_key(name)
        knums = self._115_name_numbers(name)
        if not key:
            return []
        items = self._115_list_dir(cid)
        targets = []
        for it in items:
            if not isinstance(it, dict):
                continue
            fn = _to_text(it.get("n") or it.get("name"))
            fid = _to_text(it.get("fid") or it.get("cid"))
            if not fn or not fid:
                continue
            fkey = self._115_name_key(fn)
            fnums = self._115_name_numbers(fn)
            hit = bool(knums & fnums)
            if not hit and (fkey == key or
                            (len(key) >= 10 and len(fkey) >= 10 and
                             (key in fkey or fkey in key))):
                hit = True
            if hit:
                targets.append((it, fn, fid,
                                _safe_int(it.get("fc"), -1) == 0))
        cands = []
        _min_video_size = 100 * 1024 * 1024
        def _skip(name):
            low = _to_text(name).lower()
            return any(k in low for k in PAN115_SKIP_KEYWORDS)
        for it, fn, fid, is_dir in targets:
            pc = _to_text(it.get("pc"))
            if not is_dir and pc and self.isVideoFormat(fn) \
                    and not _skip(fn):
                cands.append((pc, fid, fn, _safe_int(it.get("s"), 0)))
        for it, fn, fid, is_dir in targets:
            if not is_dir:
                continue
            subs = []
            for sub in self._115_list_dir(fid):
                if not isinstance(sub, dict):
                    continue
                sn = _to_text(sub.get("n") or sub.get("name"))
                spc = _to_text(sub.get("pc"))
                if not spc or _skip(sn):
                    continue
                ssize = _safe_int(sub.get("s"), 0)
                if not (self.isVideoFormat(sn) or
                        _safe_int(sub.get("fc"), 0) == 1):
                    continue
                if ssize and ssize < _min_video_size:
                    continue
                subs.append((spc, ssize, sn))
            subs.sort(key=lambda x: x[1], reverse=True)
            for spc, _size, sn in subs:
                cands.append((spc, fid, fn, _size))
        cands.sort(key=lambda x: x[3], reverse=True)
        return [(c[0], c[1], c[2]) for c in cands]

    def _115_quick_probe(self, info_hash):
        task = self._115_find_task_safe(info_hash)
        if not task:
            return None, False, False, 0, "任务不存在", ""
        done, failed, pct, msg, pc = self._115_task_detail(task)
        return task, done, failed, pct, msg, pc

    def _115_downurl(self, pickcode):
        self._115_require()
        body = _115_build_downurl_body({"pickcode": pickcode})
        url = ("https://proapi.115.com/app/chrome/downurl?t=%d"
               % int(time.time()))
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Content-Length": str(len(body)),
            "Cookie": self.cookie,
            "User-Agent": PAN115_WEB_UA,
            "Referer": "https://115.com/",
            "Origin": "https://115.com",
        }
        r = self.session.post(url, data=body, headers=headers, timeout=20)
        decoded = None
        try:
            decoded = _115_decode_downurl_response(r.text)
        except Exception:
            decoded = None
        real_url = _115_find_url_deep(decoded) if decoded else ""
        if not real_url:

            real_url = _115_scan_url(r.text)
        if not real_url:
            msg = _115_find_msg_deep(decoded) if decoded else ""
            return "", self.cookie, "115限制: %s" % (msg or "未发现下载链接")
        # 不合并 downurl 响应里新下发的 Set-Cookie：直链与"普通 UA + 原始
        # cookie"绑定鉴权，返回原始 cookie 才能与生成的直链自洽，并与盘搜一致。
        return real_url, self.cookie, ""

    def _115_resolve_url(self, pickcode):
        if not pickcode:
            return "", "", "pickcode为空"
        now = time.time()
        hit = self._115_file_url_cache.get(pickcode)
        if hit and now < hit.get("expire", 0) and hit.get("url"):
            return hit["url"], hit.get("cookie") or "", ""
        fail = self._115_file_url_fail.get(pickcode)
        if fail and now - fail.get("ts", 0) < self.pan115_file_url_fail_ttl:
            return "", "", (fail.get("err") or "取链失败")
        url, ck, err = self._115_downurl(pickcode)
        if not url:
            if len(self._115_file_url_fail) >= PAN115_FILE_URL_CACHE_MAX:
                self._115_file_url_fail.clear()
            self._115_file_url_fail[pickcode] = {"ts": now,
                                                 "err": err or "取链失败"}
            return "", "", err or "取链失败"
        self._115_file_url_fail.pop(pickcode, None)
        if len(self._115_file_url_cache) >= PAN115_FILE_URL_CACHE_MAX:
            for k in [k for k, v in self._115_file_url_cache.items()
                      if now >= v.get("expire", 0)]:
                self._115_file_url_cache.pop(k, None)
            if len(self._115_file_url_cache) >= PAN115_FILE_URL_CACHE_MAX:
                self._115_file_url_cache.clear()
        self._115_file_url_cache[pickcode] = {
            "url": url, "cookie": ck,
            "expire": now + self.pan115_file_url_ttl}
        return url, ck, ""

    def _115_forget_url(self, pickcode, info_hash=""):
        pc = _to_text(pickcode)
        if pc:
            try:
                self._115_file_url_cache.pop(pc, None)
            except Exception:
                pass
        h = _to_text(info_hash or "").lower()
        if h:
            try:
                self._cache_115_url.pop(h, None)
                if self._115_disk_data["u"].pop(h, None) is not None:
                    self._115_disk_flush()
            except Exception:
                pass
        if pc:
            try:
                self._115_file_url_fail.pop(pc, None)
            except Exception:
                pass

    def _115_play_pickcode(self, pickcode, info_hash="", remember=True,
                           note_cdn=True):
        if not pickcode:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "115 播放参数错误"}
        if info_hash:
            self._115_forget_url(pickcode, info_hash)
        url, ck, err = self._115_resolve_url(pickcode)
        if not url:
            self._115_forget_url(pickcode, info_hash)
            url, ck, err = self._115_resolve_url(pickcode)
        if not url:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "115取链失败: %s" % err}
        if info_hash:
            self._115_pc_hash[pickcode] = info_hash
            self._cache_115_url[info_hash] = {
                "pickcode": pickcode, "url": url, "cookie": ck,
                "expire": time.time() + PAN115_URL_TTL,
            }
            self._115_disk_put(info_hash, pc=pickcode, url=url, ck=ck)
        # 照光鸭 _note_cdn_link：生成直链时落盘记录 pickcode -> 本部文件夹 fid/hash，
        # 供播放器缓存直链回来、跨进程、目录被风控时反查触发删除链。
        # 浏览自己网盘时必须跳过：否则播放器回来点播同一条直链会被当成"离线的上一部"
        # 进入清理链，误删用户自己的正式文件。
        if note_cdn:
            try:
                _folder = _to_text(self._115_pc_fid.get(pickcode))
                if not _folder:
                    _folder, _ = self._115_fid_of_pc(pickcode)
                self._note_115_cdn_link(url, pickcode, _folder, info_hash)
            except Exception:
                pass
        if remember:
            self._note_115_played(info_hash, pickcode)
        return self._115_result(url, ck)

    def _115_redo_offline(self, info_hash, magnet):
        self._115_forget(info_hash)
        self._cache_115_task.pop(info_hash, None)
        try:
            self._delete_115_task(info_hash)
            self._115_invalidate_task_list()
        except Exception:
            pass
        ok, err = False, ""
        try:
            ok, err = self._115_offline_add(magnet)
            self._115_last_submit[info_hash] = time.time()
        except Exception:
            pass
        if ok and self.pan115_play_wait > 0:
            try:
                task2, wm = self._115_wait_done_task(
                    info_hash, timeout=self.pan115_play_wait)
                if task2:
                    pc2, e2 = self._115_resolve_task_file(task2)
                    if pc2:
                        r2 = self._115_play_pickcode(pc2, info_hash)
                        if r2.get("url"):
                            return r2
            except Exception:
                pass
        return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "115文件已失效，正在重新离线，请稍后再点一次播放"}

    def _115_play_or_reoffline(self, pick_code, info_hash, magnet):
        res = self._115_play_pickcode(pick_code, info_hash)
        if res.get("url"):
            return res
        msg = _to_text(res.get("msg"))
        if not any(k in msg for k in ("提取码", "失效", "不存在",
                                      "已删除", "未找到")):
            return res
        return self._115_redo_offline(info_hash, magnet)

    def _115_search(self, keyword, page=1):
        self._115_require()
        page = max(1, _safe_int(page, 1))
        params = {
            "search_value": keyword,
            "type": 4,
            "offset": (page - 1) * PAN115_SEARCH_LIMIT,
            "limit": PAN115_SEARCH_LIMIT,
            "date": "",
            "aid": 1,
            "cid": 0,
            "pick_code": "",
            "source": "",
            "format": "json",
        }
        r = self.session.get("https://webapi.115.com/files/search",
                             params=params,
                             headers=self._115_headers(
                                 _PAN115_SEARCH_HEADERS),
                             timeout=20)
        data = _115_json(r.text, {})
        lst = data.get("data") if isinstance(data.get("data"), list) else []
        return {"list": lst, "count": _safe_int(data.get("count"), len(lst))}

    def _115_pick_from_search(self, keyword):
        key = _to_text(keyword)
        if not key:
            return "", "任务名称为空"
        try:
            data = self._115_search(key)
        except Exception as e:
            return "", "搜索失败: %s" % e
        rows = data.get("list") or []
        vids = []
        for it in rows:
            try:
                if _safe_int(it.get("fc"), 0) != 1:
                    continue
                name = _to_text(it.get("n") or it.get("name"))
                pc = _to_text(it.get("pc") or it.get("pick_code")
                              or it.get("pickcode"))
                if not name or not pc:
                    continue
                if not self.isVideoFormat(name):
                    continue
                vids.append({"name": name, "pc": pc,
                             "fid": _to_text(it.get("fid") or it.get("cid")),
                             "size": _safe_int(it.get("s") or it.get("size"))})
            except Exception:
                continue
        if not vids:
            return "", "网盘中未找到视频文件"
        filtered = [c for c in vids
                    if not any(k in c["name"].lower()
                               for k in PAN115_SKIP_KEYWORDS)]
        if filtered:
            vids = filtered
        key_low = key.lower()
        exact = [c for c in vids if key_low in c["name"].lower()]
        if exact:
            vids = exact
        vids.sort(key=lambda c: c.get("size") or 0, reverse=True)
        try:
            # 搜索命中的文件也记下 fid，避免这条路径完全不进删除队列
            if vids[0].get("fid"):
                self._115_search_fid[vids[0]["pc"]] = vids[0]["fid"]
        except Exception:
            pass
        return vids[0]["pc"], ""

    def _115_hist_path(self):
        # 关键修复：绝不能用整个 cookie 算状态文件名！
        # 115 的 SEID/CID 是会话级的，每次登录/刷新都会变，
        # cookie 一变 -> 状态文件名变 -> 读到的永远是空文件 ->
        # last 永远为空 -> "播下一个删上一个"永远不触发。
        # 光鸭用设备名算 hash，所以一直正常。这里改用 UID（账号唯一且稳定）。
        fp = self._115_stable_key()
        try:
            return os.path.join(tempfile.gettempdir(),
                                ".niucav_115_hist_%s.json" % fp)
        except Exception:
            return ""

    def _115_stable_key(self):
        """跨会话稳定的标识：优先 UID（账号固定），退回主机名。
        绝不含 SEID/CID（会话级，会刷新）。"""
        seed = ""
        try:
            m = re.search(r"(?:^|;\s*)UID=([^;]+)", _to_text(self.cookie))
            if m:
                seed = m.group(1).strip()
        except Exception:
            seed = ""
        if not seed:
            try:
                import socket as _sk
                seed = _sk.gethostname()
            except Exception:
                seed = "115"
        return hashlib.md5(seed.encode("utf-8")).hexdigest()[:8]

    def _115_load_state(self):
        p = self._115_hist_path()
        if not p:
            return {}
        try:
            with open(p, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _115_save_state(self, st):
        p = self._115_hist_path()
        if not p:
            return
        try:
            with open(p, "w", encoding="utf-8") as fp:
                json.dump(st, fp)
        except Exception:
            pass

    def _115_safe_code_ok(self):
        code = _to_text(getattr(self, "_115_safe_code", ""))
        if not code or getattr(self, "_115_safe_code_dead", False):
            return ""
        if not re.fullmatch(r"\d{1,6}", code):
            return ""
        return code.zfill(6)

    def _rb_list_115(self):
        try:
            self._115_require()
            r = self.session.get("https://webapi.115.com/rb",
                                 params={"aid": 7, "cid": 0,
                                         "offset": 0, "limit": 100},
                                 headers=self._115_headers({}), timeout=20)
        except Exception:
            return []
        d = _115_json(r.text, {})
        out = []
        for it in (d.get("data") or []):
            rid = _to_text(it.get("id"))
            nm = _to_text(it.get("file_name") or it.get("n"))
            if rid and nm:
                out.append({"rid": rid, "name": nm,
                            "dtime": _safe_int(it.get("dtime"))})
        return out

    def _purge_115_recycle(self, name):
        code = self._115_safe_code_ok()
        nm = _to_text(name)
        if not code or not nm:
            return False
        if getattr(self, "_115_purge_off", False):
            return False
        try:
            cand = [x for x in self._rb_list_115() if x["name"] == nm]
        except Exception:
            cand = []
        if not cand:
            # 只等一次，避免每次换片都在播放线程里干等 4 秒
            try:
                time.sleep(0.8)
                cand = [x for x in self._rb_list_115() if x["name"] == nm]
            except Exception:
                cand = []
        if not cand:
            self._115_purge_miss = getattr(self, "_115_purge_miss", 0) + 1
            if self._115_purge_miss >= 3:
                self._115_purge_off = True
                try:
                    print("[115] 回收站里一直查不到同名文件，本次会话跳过"
                          "彻底删除（文件仍在回收站，15 天后自动清空）。"
                          "如需彻底删除，请在 115 后台设置安全密钥并配置 "
                          "p115SafeCode。")
                except Exception:
                    pass
            return False
        cand.sort(key=lambda x: x["dtime"], reverse=True)
        rid = cand[0]["rid"]
        try:
            r = self.session.post("https://webapi.115.com/rb/clean",
                                  data={"rid[0]": rid, "password": code},
                                  headers=self._115_headers({}), timeout=20)
        except Exception:
            return False
        d = _115_json(r.text, {})
        if d.get("state"):
            return True
        err = _to_text(d.get("error"))
        if "安全密钥" in err or "密钥" in err or "密码" in err:
            self._115_safe_code_dead = True
            try:
                print("[115] 安全密钥不对（%s），已停用彻底删除；"
                      "文件留在回收站，15 天后自动清空" % err)
            except Exception:
                pass
            return False
        try:
            time.sleep(1.2)
            r = self.session.post("https://webapi.115.com/rb/clean",
                                  data={"rid[0]": rid, "password": code},
                                  headers=self._115_headers({}), timeout=20)
            return bool(_115_json(r.text, {}).get("state"))
        except Exception:
            return False

    def _delete_115_file(self, fid, name=""):
        if not fid:
            return False
        err = ""
        try:
            self._115_require()
            r = self.session.post("https://webapi.115.com/rb/delete",
                                  data={"fid[0]": fid},
                                  headers=self._115_headers({}),
                                  timeout=20)
            d = _115_json(r.text, {})
            ok = bool(d.get("state"))
            err = _to_text(d.get("error") or d.get("msg"))
        except Exception:
            return False
        if not ok and ("已删除" in err or "不存在" in err):
            # 目标早就不在了，也算删成功，避免卡在死 fid 上反复重试。
            ok, name = True, ""
        if ok and name:
            try:
                self._purge_115_recycle(name)
            except Exception:
                pass
        return ok

    def _delete_115_task(self, info_hash):
        h = _to_text(info_hash).lower()
        if not h:
            return
        try:
            self._115_require()
            self.session.post("https://115.com/web/lixian/?ct=lixian&ac=task_del",
                              data={"hash[0]": h},
                              headers=self._115_headers(_PAN115_LIXIAN_HEADERS),
                              timeout=15)
        except Exception:
            pass

    def _115_forget(self, info_hash):
        h = _to_text(info_hash)
        if not h:
            return
        try:
            pcs = set()
            for _src in (self._cache_115_file.get(h),
                         self._cache_115_file.get(h.lower()),
                         (self._115_disk_data.get("pc") or {}).get(h),
                         (self._115_disk_data.get("pc") or {}).get(h.lower())):
                _pc = _to_text(_src)
                if _pc:
                    pcs.add(_pc)
            for _pc in pcs:
                self._115_file_url_cache.pop(_pc, None)
            for _k in {h, h.lower()}:
                self._cache_115_file.pop(_k, None)
                self._cache_115_url.pop(_k, None)
                self._cache_115_task.pop(_k, None)
                self._115_last_fid.pop(_k, None)
            for _k in {h, h.lower()}:
                self._115_disk_data["pc"].pop(_k, None)
                self._115_disk_data["u"].pop(_k, None)
                # 一起清掉 fid/名字，否则下次播放会拿着"已删除的 fid"
                # 继续进删除队列，链路就卡死了。
                self._115_disk_data["f"].pop(_k, None)
                self._115_disk_data["n"].pop(_k, None)
            for _pc in [k for k, v in self._115_pc_hash.items()
                        if _to_text(v) in {h, h.lower()}]:
                self._115_pc_hash.pop(_pc, None)
                self._115_pc_fid.pop(_pc, None)
                self._115_pc_name.pop(_pc, None)
            self._115_disk_flush()
        except Exception:
            pass

    def _remember_115(self, fid, info_hash, name=""):
        cur = _to_text(fid)
        if not cur:
            return
        delay = max(0, _safe_int(getattr(self, "_115_delay_delete",
                                         P115_DELAY_DELETE),
                                 P115_DELAY_DELETE))
        try:
            with self._115_hist_lock:
                st = self._115_load_state()
                pending = [x for x in (st.get("pending") or [])
                           if isinstance(x, dict)
                           and _to_text(x.get("fid")) not in ("", cur)]
                last = _to_text(st.get("last"))
                if last and last != cur and \
                        not any(_to_text(x.get("fid")) == last for x in pending):
                    pending.append({"fid": last,
                                    "h": _to_text(st.get("last_h")),
                                    "name": _to_text(st.get("last_name")),
                                    "due": int(time.time()) + delay})
                self._115_save_state({"last": cur,
                                      "last_h": _to_text(info_hash),
                                      "last_name": _to_text(name),
                                      "pending": pending[:10]})
        except Exception:
            pass
        # 换片即删：同步清掉已切换走的旧片，不依赖短进程里活不到的后台线程。
        # pending 里只含 last(上一部)，当前 cur 已被排除，同步删除不会误删在播的。
        # delay=0（默认）时 force=True 立即删；显式配了 p115DelayDelete 才按秒等。
        self._flush_115(force=delay <= 0)
        if delay > 0:
            try:
                threading.Thread(target=self._flush_later_115,
                                 args=(delay,), daemon=True).start()
            except Exception:
                pass

    def _flush_later_115(self, delay):
        try:
            time.sleep(delay + 1)
        except Exception:
            return
        self._flush_115()

    def _flush_115(self, force=False):
        due = []
        try:
            with self._115_hist_lock:
                st = self._115_load_state()
                pending = [x for x in (st.get("pending") or [])
                           if isinstance(x, dict)]
                now = time.time()

                def _expired(x):
                    return force or _safe_int(x.get("due")) <= now

                try:
                    _keep_n = max(0, _safe_int(
                        getattr(self, "_115_keep_prev", 0), 0))
                except Exception:
                    _keep_n = 0
                _keep_n = min(_keep_n, len(pending))
                _protect = ({id(y) for y in pending[-_keep_n:]}
                            if (_keep_n and not force) else set())
                due = [x for x in pending
                       if id(x) not in _protect and _expired(x)]
                if due:
                    _due_ids = {id(y) for y in due}
                    st["pending"] = [x for x in pending
                                     if id(x) not in _due_ids]
                    self._115_save_state(st)
        except Exception:
            return 0
        n, done, retry = 0, set(), []
        for x in due:
            fid = _to_text(x.get("fid"))
            if not fid or fid in done:
                continue
            done.add(fid)
            if self._delete_115_file(fid, _to_text(x.get("name"))):
                n += 1
                h = _to_text(x.get("h"))
                if h and not h.startswith("pc:"):
                    self._delete_115_task(h)
                    self._115_forget(h)
            else:
                # 删除失败（风控/网络抖动）不要直接丢弃，隔一会儿重试，
                # 最多 3 次，否则这一部就永远留在云下载里了。
                att = _safe_int(x.get("att"), 0) + 1
                if att < 3:
                    x["att"] = att
                    x["due"] = int(time.time()) + 30
                    retry.append(x)
        if retry:
            try:
                with self._115_hist_lock:
                    st2 = self._115_load_state()
                    pend = [y for y in (st2.get("pending") or [])
                            if isinstance(y, dict)]
                    known = {_to_text(y.get("fid")) for y in pend}
                    for x2 in retry:
                        if _to_text(x2.get("fid")) not in known:
                            pend.append(x2)
                    st2["pending"] = pend[:10]
                    self._115_save_state(st2)
            except Exception:
                pass
        if n:
            try:
                print("[115] 删除上一部", n, "个")
            except Exception:
                pass
        return n

    def _115_hash_of_pc(self, pickcode):
        """反查 pickcode 对应的 info_hash（内存优先，再翻磁盘缓存）。"""
        pc = _to_text(pickcode)
        if not pc:
            return ""
        h = self._115_pc_hash.get(pc)
        if h:
            return h
        try:
            for k, v in (self._115_disk_data.get("pc") or {}).items():
                if _to_text(v) == pc:
                    self._115_pc_hash[pc] = k
                    return k
        except Exception:
            pass
        return ""

    def _115_fid_of_pc(self, pickcode):
        """按 pickcode 在网盘（云下载目录及其子目录）里定位所属 fid。
        返回 (fid, name)，找不到返回 ("", "")。用于 fid 丢失时的兜底。"""
        pc = _to_text(pickcode)
        if not pc:
            return "", ""
        hit = self._115_pc_fid.get(pc)
        if hit:
            return hit, _to_text(self._115_pc_name.get(pc))
        try:
            for cid in self._115_offline_cids():
                items = [x for x in self._115_list_dir(cid)
                         if isinstance(x, dict)]
                for it in items:
                    if _to_text(it.get("pc")) != pc:
                        continue
                    fid = _to_text(it.get("fid") or it.get("cid"))
                    if fid:
                        self._115_pc_fid[pc] = fid
                        self._115_pc_name[pc] = _to_text(
                            it.get("n") or it.get("name"))
                        return fid, _to_text(it.get("n") or it.get("name"))
                for it in items:
                    fid = _to_text(it.get("fid") or it.get("cid"))
                    if not fid or _safe_int(it.get("fc"), -1) != 0:
                        continue
                    for sub in self._115_list_dir(fid):
                        if not isinstance(sub, dict):
                            continue
                        if _to_text(sub.get("pc")) != pc:
                            continue
                        self._115_pc_fid[pc] = fid
                        self._115_pc_name[pc] = _to_text(
                            it.get("n") or it.get("name"))
                        return fid, self._115_pc_name[pc]
        except Exception:
            pass
        return "", ""

    def _115_pickcode_of_cdn_url(self, url):
        """从 115 CDN 直链里提取 pickcode。
        直链形如 https://cdnfhnfile.115cdn.net/.../10.mp4?...&d=vip-<uid>-<pickcode>-1-0&...
        播放器常把解析好的直链缓存进播放列表，下次点播直接拿这条 http 地址，
        不再回脚本 → 删除链永远不触发。这里把直链里的 pickcode 抠出来。"""
        u = _to_text(url)
        if not u or "115cdn.net" not in u:
            return ""
        try:
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(u).query)
            d = (q.get("d") or [""])[0]
            parts = [x for x in d.split("-") if x]
            # vip-<uid>-<pickcode>-<...>  pickcode 是第 3 段（index 2）
            for seg in parts:
                if seg.startswith("vip") or seg.isdigit():
                    continue
                if len(seg) >= 12 and re.match(r"^[a-z0-9]+$", seg):
                    return seg
        except Exception:
            pass
        return ""

    def _115_cdn_path(self):
        # 落盘的 CDN直链 pickcode -> 文件夹 fid/hash 映射（照光鸭 _gy_cdn_path）。
        # 稳定 key 用 UID（SEID/CID 会话级会变），跨进程可读。
        try:
            return os.path.join(tempfile.gettempdir(),
                                ".niucav_115_cdn_%s.json" % self._115_stable_key())
        except Exception:
            return ""

    def _115_cdn_load(self):
        p = self._115_cdn_path()
        if not p:
            return {}
        try:
            with open(p, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _115_cdn_save(self, data):
        p = self._115_cdn_path()
        if not p:
            return
        try:
            with open(p, "w", encoding="utf-8") as fp:
                json.dump(data, fp)
        except Exception:
            pass

    def _115_cdn_get(self, pc):
        pc = _to_text(pc)
        if not pc:
            return None
        rec = self._cache_cdn_115.get(pc)
        if rec:
            return rec
        rec = self._115_cdn_load().get(pc)
        if isinstance(rec, dict):
            self._cache_cdn_115[pc] = rec
            return rec
        return None

    def _115_cdn_put(self, pc, rec):
        pc = _to_text(pc)
        if not pc or not isinstance(rec, dict):
            return
        self._cache_cdn_115[pc] = rec
        try:
            data = self._115_cdn_load()
            data[pc] = rec
            if len(data) > 200:
                data = dict(sorted(
                    data.items(),
                    key=lambda kv: _safe_int((kv[1] or {}).get("ts"), 0),
                    reverse=True)[:200])
            self._115_cdn_save(data)
        except Exception:
            pass

    def _note_115_cdn_link(self, url, pickcode, folder_fid="", info_hash=""):
        """生成直链时记下 pickcode -> 本部文件夹 fid/hash（落盘）。
        与光鸭 _note_cdn_link 对齐：播放器缓存直链回来、跨进程、
        目录被风控时都能靠这张表反查到部，删除链不再断。"""
        try:
            pc = _to_text(pickcode)
            if not pc:
                return
            folder = _to_text(folder_fid)
            hh = _to_text(info_hash).lower()
            self._115_cdn_put(pc, {"folder": folder, "h": hh,
                                   "ts": int(time.time())})
        except Exception:
            pass

    def note_from_cdn_url(self, url):
        """播放器拿缓存的 115 直链回来点播时，用它补触发删除链。
        完全照光鸭：先查落盘映射反查 pickcode->folder/hash，再走统一入口
        _note_115_played 实时查当前任务取真实 fid，避免静态旧 folder 导致
        cur==last 不删。返回 True 表示成功记下本集并触发了删上一部。"""
        try:
            pc = self._115_pickcode_of_cdn_url(url)
            if not pc:
                return False
            # 自己网盘里浏览播放过的文件：不参与离线清理链，直接跳过
            if _browse_guard_has("115", pc):
                return False
            rec = self._115_cdn_get(pc) or {}
            folder = _to_text(rec.get("folder"))
            h = _to_text(rec.get("h"))
            # 没落盘映射（老进程生成的直链）才按 pickcode 扫目录兜底
            if not folder:
                hit = self._115_pc_fid.get(pc)
                if hit:
                    folder = hit
            if not folder:
                folder, _ = self._115_fid_of_pc(pc)
            if not folder and not h:
                return False
            if not h:
                h = self._115_hash_of_pc(pc) or ("pc:" + pc)
            # 走统一入口（与光鸭 _note_gy_played 对齐）
            self._note_115_played(h, pc, fallback_fid=folder)
            return True
        except Exception:
            return False

    def _note_115_played(self, info_hash="", pickcode="", fallback_fid=""):
        """记住本次播放的 fid 并排删上一部——完全照抄光鸭 _play_task 的模式：
        光鸭播放成功时是从【当前任务对象】实时取文件夹 fid，从不按 hash 读缓存。
        115 原来按 info_hash 读 _115_last_fid 缓存，重复视频 hash 相同就拿到旧 fid，
        cur==last 于是一部都不删。这里改成：先按 hash 实时查当前任务拿 file_id，
        查不到再用 pickcode 反查，再退回 CDN 落盘映射的 folder（fallback_fid），
        最后才退回缓存。这样每次换片（含重复片）都能拿到"这一部"的真实 fid，
        删除链路和光鸭一致。"""
        h = _to_text(info_hash).lower()
        if not h and pickcode:
            h = "pc:" + _to_text(pickcode)
        if not h:
            return

        fid, nm = "", ""
        # ① 光鸭模式：按 hash 实时查当前任务，从任务里直接取 file_id
        if not h.startswith("pc:"):
            try:
                task = self._115_find_task_safe(h, ttl=0)
                if isinstance(task, dict):
                    fid = _to_text(task.get("file_id"))
                    nm = _to_text(task.get("name"))
            except Exception:
                fid, nm = "", ""
        # ② 任务查不到时，按 pickcode 反查所属文件夹
        if not fid and pickcode:
            try:
                fid, nm2 = self._115_fid_of_pc(pickcode)
                if nm2 and not nm:
                    nm = nm2
            except Exception:
                fid = ""
        # ③ CDN 直链回调传来的 folder（落盘映射反查结果），实时查/扫目录都失败时兜底
        if not fid and fallback_fid:
            fid = _to_text(fallback_fid)
        # ④ 最后才退回本地缓存（旧行为，仅兜底）
        if not fid:
            fid = self._115_last_fid.get(h) or self._115_disk_get_fid(h)
            nm = nm or self._115_last_name.get(h) or _to_text(
                (self._115_disk_data.get("n") or {}).get(h))
        if not fid:
            return
        self._115_last_fid[h] = fid
        self._115_last_name[h] = nm
        self._115_disk_put(h, fid=fid, name=nm)
        try:
            self._remember_115(fid, h, nm)
        except Exception:
            pass

    def _115_pick_in_dir(self, fid):
        """列 115 目录，按体积取最大的视频文件（正片），过滤广告小文件。
        与 6 盘 _p6_pick_video / _pick_in_dir 同逻辑。"""
        subs = self._115_list_dir(fid)
        vids = []
        for s in subs:
            if not isinstance(s, dict):
                continue
            sn = _to_text(s.get("n") or s.get("name"))
            pc = _to_text(s.get("pc"))
            if not pc or not sn:
                continue
            if not self.isVideoFormat(sn):
                continue
            if any(k in sn.lower() for k in PAN115_SKIP_KEYWORDS):
                continue
            vids.append((_safe_int(s.get("s"), 0), pc))
        if not vids:
            return ""
        vids.sort(key=lambda x: x[0], reverse=True)
        return vids[0][1]

    def _115_resolve_task_file(self, task):
        name = _to_text(task.get("name"))
        info_hash = _to_text(task.get("info_hash")).lower()
        file_id = _to_text(task.get("file_id"))
        pick_code = _to_text(task.get("pick_code"))
        try:
            if info_hash and file_id:
                self._115_last_fid[info_hash] = file_id
                self._115_disk_put(info_hash, fid=file_id, name=name)
            if info_hash and name:
                self._115_last_name[info_hash] = name
        except Exception:
            pass

        if file_id:
            pc = self._115_pick_in_dir(file_id)
            if pc:
                return pc, ""
            if pick_code:
                url, _ck, _err = self._115_resolve_url(pick_code)
                if url:
                    return pick_code, ""
        if pick_code:
            url, _ck, _err = self._115_resolve_url(pick_code)
            if url:
                return pick_code, ""
        if name:
            pc = self._115_pick_from_search(name)
            if pc:
                try:
                    sf = _to_text(self._115_search_fid.get(pc))
                    if info_hash and sf and \
                            not (self._115_last_fid.get(info_hash)
                                 or self._115_disk_get_fid(info_hash)):
                        self._115_last_fid[info_hash] = sf
                        self._115_disk_put(info_hash, fid=sf, name=name)
                except Exception:
                    pass
                return pc, ""
            return "", "网盘中未找到视频文件"
        return "", "任务未返回文件信息"

    def _submit_offline_115(self, magnet):
        if not self.cookie:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "未配置115 Cookie，无法提交离线"}
        info_hash = self._115_magnet_hash(magnet)
        if not info_hash:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "无法从磁力中解析 info_hash"}

        if self.enable_offline_monitor:
            self._115_start_monitor()

        cached_pc = self._cache_115_file.get(info_hash)
        if cached_pc:
            res = self._115_play_pickcode(cached_pc, info_hash)
            if res.get("url"):
                return res
            self._cache_115_file.pop(info_hash, None)

        hit_url = self._115_disk_get_url(info_hash)
        if hit_url:
            self._note_115_played(info_hash,
                                  self._115_disk_get_pc(info_hash))
            return self._115_result(hit_url.get("url") or "",
                                    hit_url.get("ck") or "")
        disk_pc = self._115_disk_get_pc(info_hash)
        if disk_pc:
            res = self._115_play_pickcode(disk_pc, info_hash)
            if res.get("url"):
                return res
            self._115_disk_drop_pc(info_hash)

        t = self._cache_115_task.get(info_hash)
        if isinstance(t, dict) and t.get("state") == "failed" \
                and time.time() - t.get("ts", 0) < PAN115_FAILED_TTL:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "115离线任务失败: %s"
                           % (t.get("msg") or "离线下载失败")}

        task, done, failed, pct, msg, pc = self._115_quick_probe(info_hash)
        if failed:
            self._cache_115_task[info_hash] = {"ts": time.time(),
                                               "state": "failed",
                                               "msg": msg}
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "115离线任务失败: %s" % msg}
        if task and not failed:
            pick_code, err = self._115_resolve_task_file(task)
            if pick_code:
                self._cache_115_file[info_hash] = pick_code
                self._cache_115_task[info_hash] = {
                    "ts": time.time(), "state": "done"}
                return self._115_play_or_reoffline(pick_code, info_hash, magnet)
            if done:
                return self._115_redo_offline(info_hash, magnet)
        if not task:
            disk_name = (self._115_last_name.get(info_hash)
                         or self._115_magnet_name(magnet))
            if disk_name:
                try:
                    for cid in self._115_offline_cids():
                        for pc, dfid, dn in self._115_find_video_on_disk(
                                disk_name, cid):
                            self._115_last_fid[info_hash] = dfid
                            self._115_last_name[info_hash] = disk_name
                            res = self._115_play_pickcode(pc, info_hash)
                            if res.get("url"):
                                self._cache_115_file[info_hash] = pc
                                self._cache_115_task[info_hash] = {
                                    "ts": time.time(), "state": "done"}
                                return res
                except Exception:
                    pass
        if task and not done:
            self._cache_115_task[info_hash] = {"ts": time.time(),
                                               "state": "downloading",
                                               "pct": pct, "msg": msg}
            if self.pan115_play_wait > 0:
                task2, wait_msg = self._115_wait_done_task(
                    info_hash, timeout=self.pan115_play_wait)
                if task2:
                    pick_code, err = self._115_resolve_task_file(task2)
                    if pick_code:
                        self._cache_115_file[info_hash] = pick_code
                        self._cache_115_task[info_hash] = {
                            "ts": time.time(), "state": "done"}
                        return self._115_play_or_reoffline(pick_code, info_hash, magnet)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "115离线下载中（%s），稍后再点一次即可自动播放"
                               % (wait_msg or "请稍候")}
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "115离线下载中（%d%%），请稍后重试" % pct}

        now = time.time()
        if now - self._115_last_submit.get(info_hash, 0) < \
                PAN115_SUBMIT_COOLDOWN:

            if self.pan115_play_wait > 0:
                task2, wait_msg = self._115_wait_done_task(
                    info_hash, timeout=self.pan115_play_wait)
                if task2:
                    pick_code, err = self._115_resolve_task_file(task2)
                    if pick_code:
                        self._cache_115_file[info_hash] = pick_code
                        self._cache_115_task[info_hash] = {
                            "ts": time.time(), "state": "done"}
                        return self._115_play_or_reoffline(pick_code, info_hash, magnet)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "115离线正在处理（%s），稍后再点一次即可自动播放"
                               % (wait_msg or "请稍候")}
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "刚提交过115离线，请稍后重试"}

        with self._offline_lock:
            inflight = info_hash in self._offline_pending
            if not inflight:
                self._offline_pending.add(info_hash)
        if inflight:
            task = self._115_find_task_safe(info_hash)
            if task:
                done, failed, pct, msg, pc = self._115_task_detail(task)
                if failed:
                    return {"parse": 0, "jx": 0, "url": "", "header": {},
                            "msg": "115离线任务失败: %s" % msg}
                if done:
                    pick_code, err = self._115_resolve_task_file(task)
                    if pick_code:
                        self._cache_115_file[info_hash] = pick_code
                        return self._115_play_or_reoffline(pick_code, info_hash, magnet)
            if self.pan115_play_wait > 0:
                task2, wait_msg = self._115_wait_done_task(
                    info_hash, timeout=self.pan115_play_wait)
                if task2:
                    pick_code, err = self._115_resolve_task_file(task2)
                    if pick_code:
                        self._cache_115_file[info_hash] = pick_code
                        self._cache_115_task[info_hash] = {
                            "ts": time.time(), "state": "done"}
                        return self._115_play_or_reoffline(pick_code, info_hash, magnet)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "115离线下载中（%s），稍后再点一次即可自动播放"
                               % (wait_msg or "请稍候")}
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "115离线正在提交中，稍后再点一次即可自动播放"}

        try:
            ok, err = self._115_offline_add(magnet)
            self._115_last_submit[info_hash] = now
        except Exception as e:
            self._115_invalidate_task_list()
            with self._offline_lock:
                self._offline_pending.discard(info_hash)
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "提交115离线失败：%s" % e}

        self._115_invalidate_task_list()

        if not ok:
            task = self._115_find_task_safe(info_hash)
            if task:
                done, failed, pct, msg, pc = self._115_task_detail(task)
                if failed:
                    with self._offline_lock:
                        self._offline_pending.discard(info_hash)
                    return {"parse": 0, "jx": 0, "url": "", "header": {},
                            "msg": "115离线任务失败: %s" % msg}
                if done:
                    pick_code, err2 = self._115_resolve_task_file(task)
                    if pick_code:
                        self._cache_115_file[info_hash] = pick_code
                        with self._offline_lock:
                            self._offline_pending.discard(info_hash)
                        return self._115_play_or_reoffline(pick_code, info_hash, magnet)
                with self._offline_lock:
                    self._offline_pending.discard(info_hash)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "115离线已在任务列表（%d%%），请稍后重试"
                               % pct}
            with self._offline_lock:
                self._offline_pending.discard(info_hash)
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "115离线提交失败：%s" % (err or "未知错误")}

        self._cache_115_task[info_hash] = {"ts": now, "state": "submitted"}

        if self.pan115_play_wait > 0:
            try:
                task, wait_msg = self._115_wait_done_task(
                    info_hash, timeout=self.pan115_play_wait)
                if task:
                    pick_code, err3 = self._115_resolve_task_file(task)
                    if pick_code:
                        self._cache_115_file[info_hash] = pick_code
                        self._cache_115_task[info_hash] = {
                            "ts": time.time(), "state": "done"}
                        return self._115_play_or_reoffline(pick_code, info_hash, magnet)
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "已提交115离线，正在下载中（%s），"
                               "稍后再点一次即可自动播放"
                               % (wait_msg or "等待完成")}
            finally:
                with self._offline_lock:
                    self._offline_pending.discard(info_hash)
        with self._offline_lock:
            self._offline_pending.discard(info_hash)
        return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "已提交115离线，正在下载中，稍后再点一次即可自动播放"}

    def _115_wait_done_task(self, info_hash, timeout=None):
        budget = self.pan115_timeout if timeout is None \
            else max(0, int(timeout))
        deadline = time.time() + budget
        last = "0%"
        self._115_active_wait += 1
        try:
            i = 0
            while True:
                i += 1

                task = self._115_find_task_safe(
                    info_hash, ttl=PAN115_TASK_LIST_POLL_TTL,
                    first_only=(i % 4 != 0))
                done, failed, pct, msg, pc = self._115_task_detail(task)
                if done and task:
                    return task, ""
                if failed:
                    return None, msg
                last = "%d%%" % pct
                if time.time() >= deadline:
                    return None, last
                time.sleep(PAN115_POLL_FAST if i <= 8
                           else PAN115_POLL_INTERVAL)
        finally:
            self._115_active_wait = max(0, self._115_active_wait - 1)

    def _115_start_monitor(self):
        if not self.enable_offline_monitor:
            return
        with self._115_monitor_lock:
            th = self._115_monitor_thread
            if th is not None and th.is_alive():
                return
            self._115_monitor_stop = False
            th = threading.Thread(target=self._115_monitor_loop,
                                  name="115-offline-monitor", daemon=True)
            self._115_monitor_thread = th
            th.start()

    def _115_monitor_loop(self):
        while not self._115_monitor_stop:
            try:
                self._115_monitor_tick()
            except Exception:
                pass
            time.sleep(self._115_monitor_interval())

    def _115_monitor_interval(self):

        if self._115_active_wait > 0:
            return PAN115_MONITOR_IDLE
        now = time.time()
        for t in self._cache_115_task.values():
            if not isinstance(t, dict):
                continue
            if t.get("state") not in ("submitted", "downloading",
                                      "resolving"):
                continue
            if now - t.get("ts", 0) < 60:
                return PAN115_MONITOR_BUSY
        return PAN115_MONITOR_IDLE

    def _115_monitor_tick(self):
        now = time.time()
        targets = []
        for h, t in list(self._cache_115_task.items()):
            if not isinstance(t, dict):
                continue
            st = t.get("state")
            if st not in ("submitted", "downloading", "resolving"):
                continue
            if now - t.get("ts", 0) > PAN115_MONITOR_MAX_AGE:
                self._cache_115_task.pop(h, None)
                continue
            targets.append((h, t))
        for h, t in targets:
            try:
                self._115_monitor_one(h, t, now)
            except Exception:
                continue

    def _115_monitor_one(self, h, t, now):
        try:
            task = self._115_find_task(h)
        except Exception:
            return
        age = now - t.get("ts", now)
        if not task:
            if age < PAN115_TASK_WAIT_MAX:
                return
            self._cache_115_task[h] = {"ts": now, "state": "missing",
                                       "msg": "任务未找到"}
            return
        done, failed, pct, msg, pc = self._115_task_detail(task)
        if failed:
            self._cache_115_task[h] = {"ts": now, "state": "failed",
                                       "msg": msg}
            return
        if done:
            pick_code, err = self._115_resolve_task_file(task)
            if pick_code:
                self._cache_115_file[h] = pick_code
                self._cache_115_task[h] = {"ts": now, "state": "done",
                                           "pct": 100, "msg": "完成"}
                try:
                    # 后台监控/预热下载完成只预热直链，不参与"删上一部"：
                    # 否则下一集在后台下完，正在看的那集就被删了。
                    self._115_play_pickcode(pick_code, h, remember=False)
                except Exception:
                    pass
            elif age < PAN115_RESOLVE_MAX_AGE:
                self._cache_115_task[h] = {"ts": t.get("ts", now),
                                           "state": "resolving",
                                           "pct": 100,
                                           "msg": "等待文件入库"}
            else:
                self._cache_115_task[h] = {"ts": now, "state": "failed",
                                           "msg": "离线完成但未找到文件"}
            return
        self._cache_115_task[h] = {"ts": t.get("ts", now),
                                   "state": "downloading",
                                   "pct": pct, "msg": msg}

    def _115_prewarm(self, magnet):
        try:
            if not self.enable_offline_115:
                return
            if not self.cookie:
                return
            h = self._115_magnet_hash(magnet)
            if not h:
                return
            if (self._cache_115_url.get(h) or self._cache_115_file.get(h)
                    or self._115_disk_get_pc(h)
                    or self._115_disk_get_url(h)):
                return
            t = self._cache_115_task.get(h)
            if isinstance(t, dict) and t.get("state") in (
                    "submitted", "downloading", "resolving", "done",
                    "failed"):
                return
            with self._offline_lock:
                if h in self._offline_pending:
                    return
                self._offline_pending.add(h)
            try:
                ok, _err = self._115_offline_add(magnet)
                self._115_last_submit[h] = time.time()
                self._115_invalidate_task_list()
                if ok:
                    self._cache_115_task[h] = {"ts": time.time(),
                                               "state": "submitted"}
            finally:
                with self._offline_lock:
                    self._offline_pending.discard(h)
        except Exception:
            pass

LIST_CACHE_TTL = 600
_api_cache = {}
_api_cache_max = 200

BATCH_PAGES = 8
BATCH_SIZE = min(PER_PAGE * BATCH_PAGES, 100)
PAGES_AHEAD = 8
PREFETCH_BATCHES = 4
WARMUP_BATCHES = 4
DISK_CACHE_DIR = os.path.join("/tmp", "niuc_wp_cache")
DISK_CACHE_TTL = 3600
_inflight_lock = threading.Lock()
_inflight = {}

MAGNET_RE = re.compile(r"magnet:\?xt=urn:btih:[A-Za-z0-9]+(?:&[^\s\"'<>）)】]*)?")

TAG_RE = re.compile(r"<[^>]+>")

# ============ PikPak 分享驱动（移植自 PikPak分享-v3，供 NIUC 播放分享链接） ============
# 原来的 NIUC 只认磁力，帖子正文里的 mypikpak.com/s/xxx 整条被丢掉。
# 这里把 PikPak 的分享解析搬进来：列目录 -> 取直链 -> 本地分片代理播放。
PK_CLIENT_ID = "YNxT9w7GMdWvEOKa"
PK_VERSION = "1.53.2"
PK_PACKAGE = "com.pikcloud.pikpak"
PK_ALGOS = [
    "SOP04dGzk0TNO7t7t9ekDbAmx+eq0OI1ovEx",
    "nVBjhYiND4hZ2NCGyV5beamIr7k6ifAsAbl",
    "Ddjpt5B/Cit6EDq2a6cXgxY9lkEIOw4yC1GDF28KrA",
    "VVCogcmSNIVvgV6U+AochorydiSymi68YVNGiz",
    "u5ujk5sM62gpJOsB/1Gu/zsfgfZO",
    "dXYIiBOAHZgzSruaQ2Nhrqc2im",
    "z5jUTBSIpBN9g4qSJGlidNAutX6",
    "KJE2oveZ34du/g1tiimm",
]
PK_VIDEO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".ts", ".m2ts", ".wmv",
                ".flv", ".rmvb", ".webm", ".m4v", ".mpg", ".mpeg",
                ".3gp", ".iso", ".rm", ".f4v", ".vob", ".mts")
PK_IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
                ".avif", ".heic", ".heif")
PK_API_DRIVE = "https://api-drive.mypikpak.net"
PK_API_USER = "https://user.mypikpak.net"
PK_FILE_PREFIX = "pkf:"
PK_LAZY_PREFIX = "pks:"
PK_OFFLINE_PREFIX = "pkoff:"
# 浏览「我自己的 PikPak 盘」（对应 GetAV 的 PikPak盘 分类）
PK_MYDIR_PREFIX = "pkmy:"
PK_MYFILE_PREFIX = "pkmf:"
PK_OFFLINE_REDIRECT = "xlaccsdk01://callback?login_type=bind&state="
PK_CLIENT_SECRET = "dbw2OtmVEeuUvIptb1Coyg"
PK_LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:mypikpak\.com|mypikpak\.net|pikpak\.com)"
    r"/s/([A-Za-z0-9_\-]{5,})(?:\?([^\s\"'<>）)】]*))?", re.I)
PK_PASS_RE = re.compile(
    r"(?:提取码|提取碼|密\s*码|密码|口令|pass_?code|pwd)"
    r"\s*[:：=]?\s*([A-Za-z0-9]{3,16})", re.I)
PK_NAME_BAD_RE = re.compile(r"[$#&\r\n\t]")
# PikPak 接口和 CDN 下载在大陆直连不通（地区限制），需走代理出网。
# 壳子开启代理订阅后本地监听 127.0.0.1:6666（混合端口，HTTP/SOCKS 都能进）。
# ext 里 "pikpakProxy": "127.0.0.1:6666" 即可；不写也默认用它，
# 写 1/auto 等同默认地址，写 0/空 才关闭（关闭则直连）。
# 没写时若全局 ext proxy 是 http(s) 代理，优先沿用全局那条。
try:
    PK_OPENER = urllib.request.build_opener()
except Exception:
    PK_OPENER = None

_SHELL_PROXY = "127.0.0.1:6666"
_PK_PROXY = ""
_PK_PROXY_OFF = ("0", "false", "off", "no", "关", "关闭", "none", "direct")
_PK_PROXY_ON = ("1", "true", "on", "yes", "auto", "自动", "是", "开", "启用")
_PK_OPENER_CACHE = {}


def _pk_proxy_addr(value=None):
    """把 127.0.0.1:6666 / http://… / auto / 0 归一成 (host, port)；关闭返回 None。"""
    s = str(_PK_PROXY if value is None else (value or "")).strip()
    if not s:
        return None
    low = s.lower()
    if low in _PK_PROXY_OFF:
        return None
    if low in _PK_PROXY_ON:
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


def _pk_proxy_url():
    addr = _pk_proxy_addr()
    return "http://%s:%d" % addr if addr else ""


def _apply_pk_proxy(value=None):
    """设置 PikPak 专用代理（PikPak 接口 + CDN 取流共用）。
    value 为 None（ext 没写这个键）时：全局 ext proxy 若是 http(s)/host:port
    就沿用，否则默认壳子 127.0.0.1:6666。返回归一后的代理 URL，空串=直连。"""
    global _PK_PROXY
    s = "" if value is None else str(value).strip()
    if value is None:
        g = str(_NET_PROXY or "").strip()
        s = g if g else _SHELL_PROXY
    _PK_PROXY = s
    return _pk_proxy_url()


def _pk_opener(proxy=None):
    """按给定代理拿 urllib opener；空串强制直连（不吃环境变量代理）。"""
    px = _pk_proxy_url() if proxy is None else str(proxy or "")
    op = _PK_OPENER_CACHE.get(px)
    if op is not None:
        return op
    try:
        h = urllib.request.ProxyHandler(
            {"http": px, "https": px} if px else {})
        op = urllib.request.build_opener(h)
    except Exception:
        op = PK_OPENER or urllib.request.build_opener()
    if len(_PK_OPENER_CACHE) > 8:
        _PK_OPENER_CACHE.clear()
    _PK_OPENER_CACHE[px] = op
    return op


_sp_proxy_addr = _pk_proxy_addr


class _PkStreamProxy:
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
        if _PkStreamProxy._tls_ctx is None:
            with _PkStreamProxy._tls_lock:
                if _PkStreamProxy._tls_ctx is None:
                    _PkStreamProxy._tls_ctx = _lsp_ssl.create_default_context()
        return _PkStreamProxy._tls_ctx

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
            ctype = _PkStreamProxy._ext_mime(url)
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


class PanPikpakSpider:
    """PikPak 分享：解析链接 -> 列目录 -> 直链 -> 播放。"""

    def __init__(self):
        self.enable = True
        self.max_share = 3
        self.max_files = 300
        self.max_dirs = 10
        self.depth = 2
        self.budget = 7.0
        self.req_timeout = 12
        self.use_proxy = True
        self.pikpak_proxy = ""
        # 播放取哪一份：original=原片（默认）/ transcoded=转码版
        # （码率低很多，慢网或限速时更顺，代价是画质降一档）
        self._pk_quality = "original"
        self._opener = None
        self.device = hashlib.md5(b"niuc-pikpak-share").hexdigest()
        self.uid = ""
        self.token = ""
        self._ua = self._build_ua()
        self._pass_tokens = {}
        self._dir_cache = {}
        self._root_cache = {}
        self._url_cache = {}
        self._lock = threading.RLock()
        # 账号 / 云下载（离线）相关
        self.offline_user = ""
        self.offline_pass = ""
        self.raw_token = ""
        self.access_token = ""
        self.refresh_token = ""
        self.token_exp = 0.0
        self._last_refresh_err = ""
        self._api_caps = {}
        self.offline_enable = True
        self.offline_wait = 14
        self.offline_quota_guard = True
        self.offline_cache_dir = "_niuc_cache"
        self._offline_tasks = {}
        self._offline_lock = threading.RLock()

    # ---------- 配置 ----------
    def init(self, extend=""):
        try:
            ext = _normalize_extend(extend)
        except Exception:
            ext = {}

        def _flag(keys, default):
            for k in keys:
                if k in ext and ext.get(k) is not None:
                    v = ext.get(k)
                    if isinstance(v, str):
                        return v.strip().lower() not in (
                            "", "0", "false", "off", "no", "close")
                    return bool(v)
            return default

        def _num(keys, default, lo, hi):
            for k in keys:
                if k in ext and str(ext.get(k)).strip() != "":
                    try:
                        return max(lo, min(hi, int(float(ext.get(k)))))
                    except (TypeError, ValueError):
                        pass
            return default

        self.enable = _flag(("pikpak_enable", "pikpakEnable", "pikpak"), True)
        self.max_share = _num(("pikpak_max_share", "pikpakMaxShare"), 3, 1, 10)
        self.max_files = _num(("pikpak_max_files", "pikpakMaxFiles"),
                              300, 20, 1000)
        self.max_dirs = _num(("pikpak_max_dirs", "pikpakMaxDirs"), 10, 0, 60)
        self.depth = _num(("pikpak_depth", "pikpakDepth"), 2, 1, 6)
        try:
            b = float(ext.get("pikpak_budget") or ext.get("pikpakBudget")
                      or self.budget)
            self.budget = max(2.0, min(20.0, b))
        except (TypeError, ValueError):
            pass
        self.req_timeout = _num(("pikpak_timeout", "pikpakTimeout"),
                                12, 5, 40)
        # PikPak 专用代理：写地址(127.0.0.1:6666) / auto / 1 走代理；
        # 0/空 关闭直连；不写默认壳子 127.0.0.1:6666（没开代理自动回退直连）
        raw_pk_proxy = None
        for k in ("pikpak_proxy", "pikpakProxy", "pikpak代理"):
            if k in ext:
                raw_pk_proxy = ext.get(k)
                break
        self.pikpak_proxy = _apply_pk_proxy(raw_pk_proxy)
        for k in ("pikpakQuality", "pikpak_quality", "pikpak画质"):
            if k in ext and str(ext.get(k) or "").strip():
                self._pk_quality = str(ext.get(k)).strip().lower()
                break
        _relay = None
        for k in ("streamProxy", "stream_proxy", "pikpak_stream_proxy",
                  "pikpakStreamProxy"):
            if k in ext and ext.get(k) is not None:
                _relay = _flag((k,), True)
                break
        # 本地分片中转：显式 streamProxy 优先；否则代理开着就中转
        # （大陆 CDN 直连不通，必须经本地中转由本进程走代理拉流）
        self.use_proxy = (bool(self.pikpak_proxy) if _relay is None
                          else _relay)
        self._opener = None

        # 账号 / 云下载：只填一个 token 也行，填账号密码也行
        def _text(keys):
            for k in keys:
                v = ext.get(k)
                if v is not None and str(v).strip():
                    return str(v).strip()
            return ""

        self.offline_user = _text(("pikpak_user", "pikpakUser",
                                   "pikpak_username", "pikpakUsername"))
        self.offline_pass = _text(("pikpak_pass", "pikpakPass",
                                   "pikpak_password", "pikpakPassword"))
        # refresh_token 和 access_token 分开存：
        # refresh_token 拿去 /v1/auth/token 换票，access_token 才直接当 Bearer 用。
        # （旧版把两者混在 raw_token 里，填 refresh_token 会被当成 access_token
        #   直接发出去，必然 401/被踢；同时填了 user/pass 时 token 还会被忽略。）
        self.refresh_token = _text(("pikpak_refresh_token",
                                    "pikpakRefreshToken"))
        self.raw_token = _text(("pikpak_access_token", "pikpakAccessToken",
                                "pikpak_token", "pikpakToken"))
        self.offline_enable = _flag(("pikpak_offline", "pikpakOffline",
                                     "enableOfflinePikpak"), True)
        # 首页「PikPak盘」分类（浏览自己网盘）：默认开，ext 写 pikpakBrowse: 0 关掉
        self.browse_enable = _flag(("pikpakBrowse", "pikpak_browse",
                                    "pikpak浏览"), True)
        self.offline_wait = _num(("pikpak_wait", "pikpakWait"), 14, 5, 60)
        self.offline_quota_guard = _flag(
            ("pikpak_quota_guard", "pikpakQuotaGuard"), True)
        try:
            d = str(ext.get("pikpak_cache_dir")
                    or ext.get("pikpakCacheDir") or "").strip()
            if d:
                self.offline_cache_dir = d
        except Exception:
            pass
        # 可选：refresh_token 是绑设备的。如果 token 来自官方 App/别的客户端，
        # 把那边的 device_id 一起填到 pikpak_device_id，而不是用默认值碰运气。
        dev = _text(("pikpak_device_id", "pikpakDeviceId"))
        if dev and dev != self.device:
            self.device = dev
            self._ua = ""
        if not self._ua:
            self._ua = self._build_ua()
        # refresh_token 每次换票都会轮换：新 token 落盘，重启后自动接上
        self._rt_base = self.refresh_token
        self._load_rt_cache()
        return None

    # ---------- refresh_token 轮换缓存 ----------
    def _rt_cache_path(self):
        d = str(self.offline_cache_dir or "").strip()
        if not d:
            return ""
        return os.path.join(d, "pikpak_rt.json")

    def _load_rt_cache(self):
        """ext 里那份 refresh_token 用一次就会被服务端轮换掉（旧的失效）。
        轮换后的新 token 写进缓存文件，下次启动自动续上；
        如果用户换了 ext 里的 token（base 不一致），自动忽略旧缓存。"""
        try:
            p = self._rt_cache_path()
            if not p or not os.path.exists(p):
                return
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f) or {}
            base = hashlib.md5((self._rt_base or "").encode()).hexdigest()
            rt = str(d.get("rt") or "").strip()
            if rt and d.get("base") == base:
                self.refresh_token = rt
        except Exception:
            pass

    def _save_rt_cache(self):
        try:
            p = self._rt_cache_path()
            if not p or not self.refresh_token:
                return
            parent = os.path.dirname(p)
            if parent:
                os.makedirs(parent, exist_ok=True)
            base = hashlib.md5((self._rt_base or "").encode()).hexdigest()
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"base": base, "rt": self.refresh_token}, f)
            os.replace(tmp, p)
        except Exception:
            pass

    # ---------- 分享链接解析 ----------
    @staticmethod
    def parse_links(text):
        raw = str(text or "")
        if not raw or "pikpak" not in raw.lower():
            return []
        spans = []
        for m in PK_LINK_RE.finditer(raw):
            share_id = m.group(1) or ""
            if not share_id:
                continue
            qs = m.group(2) or ""
            pc = ""
            mp = re.search(r"pass_?code=([A-Za-z0-9]{3,16})", qs, re.I)
            if mp:
                pc = mp.group(1)
            spans.append((m.start(), m.end(), share_id, pc))
        # 同一条分享在正文里通常出现两次（href 和链接文字），
        # 按 share_id 归并：起点取第一次出现，结尾取最后一次出现，
        # 提取码只在「本条结束」到「下一条开始」之间找，不会串到别人身上。
        order, ends, pcs, starts = [], {}, {}, {}
        for s, e, share_id, pc in spans:
            if share_id not in ends:
                order.append(share_id)
                starts[share_id] = s
                pcs[share_id] = pc
            ends[share_id] = max(ends.get(share_id, 0), e)
            if pc and not pcs.get(share_id):
                pcs[share_id] = pc
        out = []
        for i, share_id in enumerate(order):
            pc = pcs.get(share_id) or ""
            if not pc:
                nxt = (starts[order[i + 1]] if i + 1 < len(order)
                       else len(raw))
                seg = raw[ends[share_id]:min(nxt, ends[share_id] + 260)]
                seg = re.sub(r"<[^>]+>", " ", seg)
                m2 = PK_PASS_RE.search(seg)
                if m2:
                    pc = m2.group(1)
                if not pc:
                    # 少数写法把提取码写在链接前面，前面那段很短时才认
                    prev = raw[max(0, starts[share_id] - 60):
                               starts[share_id]]
                    if "http" not in prev.lower():
                        prev = re.sub(r"<[^>]+>", " ", prev)
                        m3 = PK_PASS_RE.search(prev)
                        if m3:
                            pc = m3.group(1)
            out.append({"share_id": share_id, "pass_code": pc})
        return out

    # ---------- 请求层 ----------
    def _build_ua(self):
        sha = hashlib.sha1(
            (self.device + PK_PACKAGE + "1appkey").encode()).hexdigest()
        sign = "div101." + self.device + hashlib.md5(sha.encode()).hexdigest()
        return ("ANDROID-%s/%s protocolVersion/200 accesstype/ "
                "clientid/%s clientversion/%s action_type/ "
                "networktype/WIFI sessionid/ deviceid/%s "
                "providername/NONE devicesign/%s refresh_token/ "
                "sdkversion/2.0.6.206003 datetime/%d usrno/%s "
                "appname/android-%s session_origin/ grant_type/ appid/ "
                "clientip/ devicename/Xiaomi_M2004j7ac osversion/13 "
                "platformversion/10 accessmode/ devicemodel/M2004J7AC"
                % (PK_PACKAGE, PK_VERSION, PK_CLIENT_ID, PK_VERSION,
                   self.device, sign, int(time.time() * 1000),
                   self.uid or "", PK_PACKAGE))

    @staticmethod
    def _jwt_sub(tok):
        """从 access_token（JWT）里兜底取用户 id（sub）。取不到返回空串。"""
        try:
            p = str(tok or "").split(".")[1]
            p += "=" * (-len(p) % 4)
            d = json.loads(base64.urlsafe_b64decode(
                p.encode("ascii")).decode("utf-8", "ignore"))
            return str(d.get("sub") or d.get("user_id") or "").strip()
        except Exception:
            return ""

    def _set_identity(self, j=None):
        """记下登录用户 id（sub/uid）。PikPak 的验证码是绑定用户的：
        captcha/init 的 meta.user_id 和 UA 里的 usrno/ 必须带上它，
        否则拿到的是匿名验证码，带着 Bearer 调 /drive/v1/files 会被判
        "Verification code is invalid"（GetAV 能过就是因为传了 uid）。"""
        j = j or {}
        uid = str(j.get("sub") or j.get("user_id") or "").strip()
        if not uid:
            uid = self._jwt_sub(self.access_token) or self._jwt_sub(self.raw_token)
        if uid and uid != self.uid:
            self.uid = uid
            self._ua = self._build_ua()
            with self._lock:
                self._api_caps.clear()

    @staticmethod
    def _clone_req(req):
        """urllib 尝试代理失败后会把 Request.host 改写成代理地址，
        回退直连必须用干净的 Request，否则会连到代理端口上。"""
        r2 = urllib.request.Request(
            req.full_url, data=req.data,
            headers=dict(getattr(req, "headers", None) or {}),
            method=req.get_method())
        for k, v in (getattr(req, "unredirected_hdrs", None) or {}).items():
            r2.add_unredirected_header(k, v)
        return r2

    def _open(self, req):
        """代理优先（ext pikpakProxy，默认壳子 127.0.0.1:6666），
        代理连不上自动回退直连；认到哪条能通就记住哪条。"""
        cands = []
        px = _pk_proxy_url()
        if px:
            cands.append(_pk_opener(px))
        cands.append(_pk_opener(""))
        if self._opener is not None and self._opener in cands:
            cands.remove(self._opener)
            cands.insert(0, self._opener)
        last = None
        for op in cands:
            try:
                with op.open(self._clone_req(req),
                             timeout=self.req_timeout) as r:
                    data = r.read()
                self._opener = op
                return data
            except Exception as e:
                last = e
        raise last

    def _req(self, url, method="GET", body=None, retry=True):
        headers = {"User-Agent": self._ua, "X-Client-ID": PK_CLIENT_ID,
                   "X-Device-ID": self.device,
                   "X-Captcha-Token": self.token,
                   "Content-Type": "application/json"}
        req = urllib.request.Request(url, data=body, headers=headers,
                                     method=method)
        j = json.loads(self._open(req).decode("utf-8", "ignore"))
        if isinstance(j, dict) and j.get("error_code") == 9 and retry:
            path = urllib.parse.urlparse(url).path
            self._refresh_captcha(method + ":" + path)
            return self._req(url, method, body, retry=False)
        return j

    def _refresh_captcha(self, action):
        ts = str(int(time.time() * 1000))
        s = PK_CLIENT_ID + PK_VERSION + PK_PACKAGE + self.device + ts
        for a in PK_ALGOS:
            s = hashlib.md5((s + a).encode()).hexdigest()
        body = json.dumps({
            "action": action, "captcha_token": self.token,
            "client_id": PK_CLIENT_ID, "device_id": self.device,
            "meta": {"client_version": PK_VERSION,
                     "package_name": PK_PACKAGE, "user_id": "",
                     "timestamp": ts, "captcha_sign": "1." + s}}).encode()
        try:
            j = self._req(PK_API_USER + "/v1/shield/captcha/init",
                          "POST", body, retry=False)
        except Exception:
            j = {}
        self.token = (j or {}).get("captcha_token") or ""

    @staticmethod
    def _status_error(status):
        known = {
            "PASS_CODE_EMPTY": "需要提取码",
            "PASS_CODE_ERROR": "提取码不对",
            "NOT_FOUND": "分享不存在或已删除",
            "EXPIRED": "分享已过期",
            "SHARE_EXPIRED": "分享已过期",
            "DELETED": "分享已被删除",
            "SHARE_DELETED": "分享已被删除",
            "FORBIDDEN": "分享被限制访问（地区/网络受限时需走代理："
                         "ext 填 pikpakProxy 或开壳子代理）",
            "BANNED": "分享被限制访问（地区/网络受限时需走代理："
                      "ext 填 pikpakProxy 或开壳子代理）",
            "PROHIBITED": "分享被限制访问（可能地区/网络受限：大陆需开壳子代理，"
                          "ext 填 pikpakProxy；也可能是内容违规）",
            "SHARE_PROHIBITED": "分享被限制访问（可能地区/网络受限：大陆需开壳子代理，"
                                "ext 填 pikpakProxy；也可能是内容违规）",
        }
        return known.get(status, "分享状态 %s" % status)

    def _share_root(self, share_id, pass_code=""):
        if not share_id:
            return []
        rkey = (share_id, pass_code or "")
        now = time.time()
        with self._lock:
            hit = self._root_cache.get(rkey)
            if hit and now - hit[0] < 120:
                return hit[1]
        if not self.token:
            self._refresh_captcha("GET:/drive/v1/share")
        files, page_token = [], ""
        for _ in range(10):
            params = {"share_id": share_id,
                      "pass_code": pass_code or "",
                      "thumbnail_size": "SIZE_LARGE", "limit": "100"}
            if page_token:
                params["page_token"] = page_token
            j = self._req(PK_API_DRIVE + "/drive/v1/share?"
                          + urllib.parse.urlencode(params))
            status = str((j or {}).get("share_status") or "")
            if status not in ("OK", ""):
                raise ValueError(self._status_error(status))
            token = (j or {}).get("pass_code_token") or ""
            if token:
                self._pass_tokens[share_id] = token
            files.extend((j or {}).get("files") or [])
            page_token = (j or {}).get("next_page_token") or ""
            if not page_token:
                break
        with self._lock:
            self._root_cache[rkey] = (now, files)
            if len(self._root_cache) > 120:
                for k in list(self._root_cache.keys())[:60]:
                    self._root_cache.pop(k, None)
        return files

    def _list_dir(self, share_id, pass_code, parent_id):
        if not parent_id:
            return self._share_root(share_id, pass_code)
        key = (share_id, parent_id, pass_code or "")
        now = time.time()
        with self._lock:
            hit = self._dir_cache.get(key)
            if hit and now - hit[0] < 120:
                return hit[1]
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
            j = self._req(PK_API_DRIVE + "/drive/v1/share/detail?" + qs)
            status = (j or {}).get("share_status")
            if status not in ("OK", None, ""):
                if refreshed:
                    raise ValueError(self._status_error(str(status)))
                refreshed = True
                try:
                    self._share_root(share_id, pass_code)
                except Exception:
                    pass
                continue
            files.extend((j or {}).get("files") or [])
            page_token = (j or {}).get("next_page_token") or ""
            if not page_token:
                break
        with self._lock:
            self._dir_cache[key] = (now, files)
            if len(self._dir_cache) > 200:
                for k in list(self._dir_cache.keys())[:100]:
                    self._dir_cache.pop(k, None)
        return files

    @staticmethod
    def _group_renditions(info):
        """把 file_info 里的直链按「文件大小 f」分组。

        坑：medias 里不只有原片，还常带转码版（category=transcoded），
        大小和原片完全不同。不同版本的字节混着取，播放器拿到的是拼坏的
        片子（花屏/音画不同步/直接打不开）。同一组才是同一份数据的不同
        CDN 节点，才可以轮换。
        """
        size = _safe_int(info.get("size"))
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
            f = _safe_int((qs.get("f") or ["0"])[0])
            cat = str((qs.get("category") or [""])[0] or "")
            _add(u, f or size, cat)
        return size, buckets, cats

    @staticmethod
    def _pick_rendition(size, buckets, cats, want="original"):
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
                pick = max(orig) if orig else max(buckets)
        urls, seen = [], set()
        for u in buckets.get(pick) or []:
            if u in seen:
                continue
            seen.add(u)
            urls.append(u)
        return urls

    def _resolve_file_urls(self, share_id, pass_code, file_id, fresh=False):
        """取这个文件所有可用的直链（同一份数据的多个 CDN 节点）。

        ext 里 pikpakQuality 可切版本：
          不写/original → 原片（默认，画质最好）
          transcoded    → 转码版（码率低很多，慢网/限速时更顺）
        """
        if not share_id or not file_id:
            return []
        key = (share_id, file_id)
        now = time.time()
        if not fresh:
            with self._lock:
                hit = self._url_cache.get(key)
                if hit:
                    if hit[1] > now:
                        return list(hit[0])
                    if hit[1] > now - 20 and not hit[0]:
                        return []
        urls = []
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
            j = self._req(PK_API_DRIVE + "/drive/v1/share/file_info?" + qs)
            info = ((j or {}).get("file_info") or {})
            size, buckets, cats = self._group_renditions(info)
            urls = self._pick_rendition(
                size, buckets, cats, getattr(self, "_pk_quality", "original"))
        except Exception:
            urls = []
        with self._lock:
            self._url_cache[key] = (list(urls), now + (1500 if urls else 15))
            if len(self._url_cache) > 300:
                for k in list(self._url_cache.keys())[:150]:
                    self._url_cache.pop(k, None)
        return urls

    def _resolve_file_url(self, share_id, pass_code, file_id, fresh=False):
        urls = self._resolve_file_urls(share_id, pass_code, file_id, fresh)
        return urls[0] if urls else ""

    # ---------- 目录遍历 ----------
    def _is_video(self, name):
        return str(name or "").lower().endswith(PK_VIDEO_EXT)

    def _walk(self, share_id, pass_code, parent_id, deadline):
        """深度优先收集视频，返回 (视频列表, 未展开的目录列表, 错误)。
        超时/超量时把剩下的目录留着，让播放时再按需展开。"""
        videos, folders = [], []
        dirs_left = [max(0, self.max_dirs)]

        def walk(items, depth):
            for f in items:
                if len(videos) >= self.max_files:
                    if f.get("kind") == "drive#folder":
                        folders.append(f)
                    continue
                if time.time() > deadline:
                    if f.get("kind") == "drive#folder":
                        folders.append(f)
                    continue
                if f.get("kind") == "drive#folder":
                    if depth + 1 <= self.depth and dirs_left[0] > 0:
                        dirs_left[0] -= 1
                        try:
                            kids = self._list_dir(share_id, pass_code,
                                                  f.get("id"))
                        except Exception:
                            kids = []
                        has_video = any(
                            k.get("kind") != "drive#folder"
                            and self._is_video(k.get("name"))
                            for k in kids)
                        if has_video:
                            walk(kids, depth + 1)
                        else:
                            # 里面全是子目录（比如按季/按集分的层级）：
                            # 不再一层层往下钻，直接把子目录列成「按需展开」
                            for k in kids:
                                if k.get("kind") == "drive#folder":
                                    folders.append(k)
                                elif self._is_video(k.get("name")):
                                    videos.append(k)
                    else:
                        folders.append(f)
                elif self._is_video(f.get("name")):
                    videos.append(f)

        try:
            # 原版这里固定从分享根开始，导致按需展开的子目录再点进去
            # 还是拿到根目录那一层。有 parent_id 就从该目录开始列。
            root = (self._list_dir(share_id, pass_code, parent_id)
                    if parent_id else self._share_root(share_id, pass_code))
        except Exception as e:
            return [], [], str(e)
        walk(root, 0)
        if not videos and not folders:
            folders = [f for f in root if f.get("kind") == "drive#folder"]
        return videos, folders, ""

    @staticmethod
    def _nat_key(name):
        return [int(t) if t.isdigit() else t.lower()
                for t in re.split(r"(\d+)", str(name or ""))]

    @staticmethod
    def _short_err(err):
        s = str(err or "").strip()
        if not s:
            return ""
        low = s.lower()
        if "resolution" in low or "urlopen" in low or "getaddrinfo" in low:
            return "网络不通用"
        if "timed out" in low or "timeout" in low:
            return "连接超时"
        if "需要提取码" in s or "提取码不对" in s:
            return s
        if "过期" in s or "删除" in s or "限制" in s:
            return s
        return "暂时解析不了"

    @staticmethod
    def _clean_label(name):
        s = PK_NAME_BAD_RE.sub(" ", str(name or ""))
        s = urllib.parse.unquote(s)
        s = " ".join(s.split())
        return s[:64] or "视频"

    def _file_vid(self, share_id, pass_code, file_id, name, size=0):
        pc = str(pass_code or "").replace("|", "")
        return "%s%s|%s|%s|%d|%s" % (
            PK_FILE_PREFIX, share_id, pc, file_id, int(size or 0),
            base64.b64encode(str(name or "").encode("utf-8")).decode("ascii"))

    def _lazy_vid(self, share_id, pass_code, parent_id):
        pc = str(pass_code or "").replace("|", "")
        return "%s%s|%s|%s" % (PK_LAZY_PREFIX, share_id, pc, parent_id or "")

    @staticmethod
    def _vid_name(pid):
        parts = str(pid or "").split("|")
        if len(parts) >= 5:
            try:
                return base64.b64decode(parts[4]).decode("utf-8", "ignore")
            except Exception:
                return ""
        return ""

    _CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3,
                 "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

    @classmethod
    def _cn2int(cls, s):
        s = str(s or "").strip()
        if not s:
            return None
        if s.isdigit():
            return int(s)
        total, cur = 0, 0
        for ch in s:
            if ch in cls._CN_DIGIT:
                cur = cls._CN_DIGIT[ch]
            elif ch == "十":
                cur = (cur or 1) * 10
                total += cur
                cur = 0
            elif ch == "百":
                cur = (cur or 1) * 100
                total += cur
                cur = 0
            else:
                return None
        return total + cur

    @classmethod
    def _num_before(cls, name, units):
        for u in units:
            m = re.search(r"第([零〇一二两三四五六七八九十百\d]{1,4})%s" % u,
                          str(name or ""))
            if m:
                v = cls._cn2int(m.group(1))
                if v is not None:
                    return v
        return None

    @classmethod
    def _title_nums(cls, title):
        return (cls._num_before(title, "季"), cls._num_before(title, "期集话"))

    @classmethod
    def _hint_rank(cls, name, season, epi):
        """帖子标题写着第几季第几集时，把同名那一期排到最前面，
        免得点开详情默认播的是别的期。"""
        ns = cls._num_before(name, "季")
        ne = cls._num_before(name, "期集话")
        if epi is not None and ne == epi:
            return 0 if (season is None or ns == season) else 1
        if season is not None and ns == season:
            return 2
        return 3

    def episodes(self, links, title=""):
        """把分享链接变成播放线路（集数）。"""
        if not self.enable or not links:
            return []
        picked = links[:max(1, self.max_share)]
        results = {}
        deadline = time.time() + max(2.5, self.budget)

        def _one(idx, item):
            results[idx] = self._walk(item["share_id"],
                                      item.get("pass_code") or "",
                                      "", deadline)

        if ThreadPoolExecutor is not None and len(picked) > 1:
            try:
                with ThreadPoolExecutor(max_workers=min(3, len(picked))) as ex:
                    list(ex.map(lambda p: _one(*p), list(enumerate(picked))))
            except Exception:
                for i, it in enumerate(picked):
                    if i not in results:
                        _one(i, it)
        else:
            for i, it in enumerate(picked):
                _one(i, it)

        multi = len(picked) > 1
        eps, used = [], set()
        for idx, item in enumerate(picked):
            share_id = item["share_id"]
            pass_code = item.get("pass_code") or ""
            videos, folders, err = results.get(idx, ([], [], ""))
            tag = ("[%d] " % (idx + 1)) if multi else ""
            if videos:
                try:
                    videos.sort(key=lambda f: self._nat_key(f.get("name")))
                except Exception:
                    pass
                for f in videos:
                    name = str(f.get("name") or "")
                    label = self._clean_label(name)
                    if label.lower().endswith(PK_VIDEO_EXT):
                        label = label[:label.rfind(".")] or label
                    size = int(f.get("size") or 0)
                    if size:
                        label = "%s（%s）" % (label, _format_size(size))
                    label = tag + label
                    if label in used:
                        label = "%s ·%s" % (label, str(f.get("id"))[:4])
                    used.add(label)
                    eps.append("%s$%s" % (label, self._file_vid(
                        share_id, pass_code, f.get("id"), name, size)))
            if folders:
                try:
                    season, epi = self._title_nums(title)
                    if season is not None or epi is not None:
                        folders = sorted(folders, key=lambda f: self._hint_rank(
                            f.get("name"), season, epi))
                except Exception:
                    pass
                for f in folders[:10]:
                    label = tag + "目录 " + self._clean_label(f.get("name"))
                    if len(folders) == 1 and not videos:
                        label = tag + "目录 " + self._clean_label(
                            f.get("name")) + "（自动选片）"
                    elif not videos:
                        label = label + "（自动选片）"
                    else:
                        label = label + "（补漏）"
                    if label in used:
                        continue
                    used.add(label)
                    eps.append("%s$%s" % (label, self._lazy_vid(
                        share_id, pass_code, f.get("id"))))
            if not videos and not folders:
                reason = self._short_err(err) or "暂无可播文件"
                label = tag + "打开分享（%s）" % reason
                eps.append("%s$%s" % (label, self._lazy_vid(
                    share_id, pass_code, "")))
        # 跨分享统一再排一次：帖子标题写的是「第十季第27集」，
        # 第二个分享里的「20261222第27期」要提到最前面，
        # 否则默认播的是第一个分享里的某个季。
        if eps and title:
            try:
                season, epi = self._title_nums(title)
                if season is not None or epi is not None:
                    order = sorted(
                        range(len(eps)),
                        key=lambda i: self._hint_rank(
                            eps[i].split("$", 1)[0], season, epi))
                    eps = [eps[i] for i in order]
            except Exception:
                pass
        return eps


    # ---------- 账号 / 云下载（离线） ----------
    @property
    def offline_ready(self):
        """配了账号或 token 才算开启离线线路。"""
        if not self.offline_enable:
            return False
        return bool(self.refresh_token or self.raw_token
                    or (self.offline_user and self.offline_pass))

    @staticmethod
    def _magnet_hash(magnet):
        m = re.search(r"btih:([A-Za-z0-9]+)", str(magnet or ""), re.I)
        return (m.group(1) if m else "").lower()

    @staticmethod
    def _magnet_name(magnet):
        """云下载提交时必须带非空 name，否则 PikPak 直接回 Name is required。
        优先取磁力里的 dn（显示名），没有就用 btih 前 40 位当名字。"""
        m = str(magnet or "")
        try:
            qs = urllib.parse.parse_qs(
                urllib.parse.urlparse(m).query)
            dn = (qs.get("dn") or [""])[0].strip()
        except Exception:
            dn = ""
        if not dn:
            try:
                m2 = re.search(r"[?&]dn=([^&]+)", m, re.I)
                if m2:
                    dn = urllib.parse.unquote(m2.group(1)).strip()
            except Exception:
                dn = ""
        if not dn:
            ih = PanPikpakSpider._magnet_hash(m)
            dn = ("magnet_" + ih[:16]) if ih else "magnet_file"
        return dn[:200]

    def _api_req(self, url, method="GET", body=None, token="", captcha=""):
        headers = {"User-Agent": self._ua, "X-Client-ID": PK_CLIENT_ID,
                   "X-Device-ID": self.device,
                   "Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if captcha:
            headers["X-Captcha-Token"] = captcha
        req = urllib.request.Request(url, data=body, headers=headers,
                                     method=method)
        try:
            raw = self._open(req)
        except urllib.error.HTTPError as e:
            # 400/401 这类是业务错误，body 里有人话原因，别丢成 HTTP Error
            try:
                raw = e.read()
            except Exception:
                return {"error_description": "HTTP %s" % e.code}
        try:
            return json.loads(raw.decode("utf-8", "ignore"))
        except Exception:
            return {}

    def _signin(self):
        user = self.offline_user
        ts = str(int(time.time() * 1000))
        s = PK_CLIENT_ID + PK_VERSION + PK_PACKAGE + self.device + ts
        for a in PK_ALGOS:
            s = hashlib.md5((s + a).encode()).hexdigest()
        meta = {"client_version": PK_VERSION, "package_name": PK_PACKAGE,
                "user_id": "", "timestamp": ts, "captcha_sign": "1." + s}
        if "@" in user:
            meta["email"] = user
        else:
            meta["username"] = user
        redirect = PK_OFFLINE_REDIRECT + ts
        cap = ""
        try:
            j = self._api_req(
                PK_API_USER + "/v1/shield/captcha/init", "POST",
                json.dumps({"action": "POST:/v1/auth/signin",
                            "captcha_token": "",
                            "client_id": PK_CLIENT_ID,
                            "device_id": self.device,
                            "meta": meta,
                            "redirect_uri": redirect}).encode())
            cap = (j or {}).get("captcha_token") or ""
        except Exception:
            cap = ""
        if not cap:
            # 拿不到 captcha token 时先照样打一次，让服务端回真实原因
            cap = ""
        body = json.dumps({"client_id": PK_CLIENT_ID,
                           "client_secret": PK_CLIENT_SECRET,
                           "grant_type": "password",
                           "username": user,
                           "password": self.offline_pass,
                           "captcha_token": cap,
                           "redirect_uri": redirect}).encode()
        j = self._api_req(PK_API_USER + "/v1/auth/signin", "POST", body)
        tok = (j or {}).get("access_token") or ""
        if not tok:
            err = ((j or {}).get("error_description")
                   or (j or {}).get("error") or "未知原因")
            if "captcha" in str(err).lower():
                err = ("登录需要完成安全验证（机房/陌生网络会被风控）。"
                       "请改用 pikpak_refresh_token 或 pikpak_access_token")
            raise ValueError("PikPak 登录失败：%s" % err)
        with self._lock:
            self.access_token = tok
            rt = (j or {}).get("refresh_token") or ""
            if rt:
                self.refresh_token = rt
                self._save_rt_cache()
            self.token_exp = time.time() + int(
                (j or {}).get("expires_in") or 7200)
        self._set_identity(j)
        return tok

    def _refresh_access(self):
        self._last_refresh_err = ""
        if not self.refresh_token:
            return ""
        body = json.dumps({"client_id": PK_CLIENT_ID,
                           "client_secret": PK_CLIENT_SECRET,
                           "grant_type": "refresh_token",
                           "refresh_token": self.refresh_token}).encode()
        j = self._api_req(PK_API_USER + "/v1/auth/token", "POST", body)
        tok = (j or {}).get("access_token") or ""
        if tok:
            with self._lock:
                self.access_token = tok
                rt = (j or {}).get("refresh_token") or ""
                if rt:
                    self.refresh_token = rt
                    self._save_rt_cache()
                self.token_exp = time.time() + int(
                    (j or {}).get("expires_in") or 7200)
            self._set_identity(j)
        else:
            self._last_refresh_err = (
                (j or {}).get("error_description")
                or (j or {}).get("error") or "refresh_token 换票失败")
        return tok

    def _auth(self):
        """拿到可用的 access_token；没配置账号返回空串。"""
        with self._lock:
            if self.access_token and time.time() < self.token_exp - 60:
                return self.access_token
        errs = []
        if self.refresh_token:
            try:
                if self._refresh_access():
                    return self.access_token
                errs.append(self._last_refresh_err or "refresh_token 无效")
            except Exception as e:
                errs.append(str(e))
        if self.raw_token:
            # 直接贴的 access_token：先当可用，401 时再报错（或刷新）
            with self._lock:
                self.access_token = self.raw_token
                self.token_exp = time.time() + 1800
            self._set_identity({})
            return self.access_token
        if self.offline_user and self.offline_pass:
            return self._signin()
        if errs:
            raise ValueError(
                "PikPak 登录已失效（refresh_token 过期或已被轮换/被踢）：%s"
                % errs[0])
        return ""

    # ---------- 离线接口专用的人机验证（X-Captcha-Token） ----------
    def _captcha_for(self, action, tok="", force=False):
        """为某个接口动作申请 captcha_token 并缓存；失败返回空串。"""
        now = time.time()
        with self._lock:
            hit = self._api_caps.get(action)
            if hit and not force and hit[1] > now:
                return hit[0]
        ts = str(int(time.time() * 1000))
        s = PK_CLIENT_ID + PK_VERSION + PK_PACKAGE + self.device + ts
        for a in PK_ALGOS:
            s = hashlib.md5((s + a).encode()).hexdigest()
        body = json.dumps({
            "action": action, "captcha_token": "",
            "client_id": PK_CLIENT_ID, "device_id": self.device,
            "meta": {"client_version": PK_VERSION,
                     "package_name": PK_PACKAGE,
                     "user_id": self.uid or "",
                     "timestamp": ts, "captcha_sign": "1." + s}}).encode()
        try:
            j = self._api_req(PK_API_USER + "/v1/shield/captcha/init",
                              "POST", body, tok)
        except Exception:
            j = {}
        cap = (j or {}).get("captcha_token") or ""
        if cap:
            ttl = 180
            try:
                exp = int((j or {}).get("expires_in") or 0)
                if exp > 0:
                    ttl = max(30, min(600, exp - 30))
            except Exception:
                pass
            with self._lock:
                self._api_caps[action] = (cap, now + ttl)
        return cap

    def _offline_req(self, url, method="GET", body=None, tok=""):
        """账号/云下载请求统一带 X-Captcha-Token；error_code=9 时刷新重试一次。
        旧版这里完全没带验证码头，离线提交必被 PikPak 打回
        "Verification code is invalid"。"""
        path = urllib.parse.urlparse(url).path
        action = "%s:%s" % (method, path)
        cap = self._captcha_for(action, tok)
        j = self._api_req(url, method, body, tok, cap)
        if isinstance(j, dict) and j.get("error_code") == 9:
            cap = self._captcha_for(action, tok, force=True)
            j = self._api_req(url, method, body, tok, cap)
        return j

    def offline_add(self, magnet):
        def _is_auth_err(j):
            code = (j or {}).get("error_code")
            return (code in (16, 401)
                    or "authenticat" in str((j or {}).get("error") or "").lower())

        tok = self._auth()
        if not tok:
            raise ValueError("未配置 PikPak 账号")
        body = json.dumps({
            "kind": "drive#file", "name": self._magnet_name(magnet),
            "upload_type": "UPLOAD_TYPE_URL", "parent_id": None,
            "url": {"url": magnet},
            "folder_type": "DOWNLOAD"}).encode()
        url = PK_API_DRIVE + "/drive/v1/files"
        j = self._offline_req(url, "POST", body, tok)
        tid = (j or {}).get("id") or (j or {}).get("task_id") or ""
        # access_token 过期：有 refresh_token 就当场换票再提交一次
        if not tid and _is_auth_err(j) and self.refresh_token:
            with self._lock:
                self.access_token = ""
                self.token_exp = 0.0
            try:
                if self._refresh_access():
                    tok = self.access_token
                    self._api_caps.clear()
                    j = self._offline_req(url, "POST", body, tok)
                    tid = (j or {}).get("id") or (j or {}).get("task_id") or ""
            except Exception:
                pass
        if not tid:
            if _is_auth_err(j):
                with self._lock:
                    self.access_token = ""
                    self.token_exp = 0.0
                raise ValueError(
                    "PikPak 登录已失效（token 过期或被踢），"
                    "请更新 pikpak_refresh_token / access_token 或账号密码")
            err = ((j or {}).get("error_description")
                   or (j or {}).get("error") or "提交失败")
            if (j or {}).get("error_code") == 9 or "verification code" in str(
                    err).lower() or "captcha" in str(err).lower():
                err += ("（人机验证未通过：稍等几秒重试；仍不行就换 115/6盘/光鸭/"
                        "磁力 线路，或确认账号/网络没被风控）")
            raise ValueError("PikPak 云下载提交失败：%s" % err)
        ih = self._magnet_hash(magnet)
        if ih:
            with self._offline_lock:
                self._offline_tasks[ih] = tid
        return tid

    def offline_task(self, tid):
        tok = self._auth()
        if not tok or not tid:
            return {}
        url = (PK_API_DRIVE + "/drive/v1/tasks/"
               + urllib.parse.quote(str(tid)))
        return self._offline_req(url, "GET", None, tok) or {}

    def offline_find(self, ih):
        tok = self._auth()
        if not tok or not ih:
            return {}
        qs = urllib.parse.urlencode({"type": "offline", "page_size": "100",
                                     "limit": "100"})
        try:
            j = self._offline_req(PK_API_DRIVE + "/drive/v1/tasks?" + qs,
                                  "GET", None, tok)
        except Exception:
            return {}
        for t in (j or {}).get("tasks") or []:
            try:
                u = ((t.get("params") or {}).get("url") or "")
            except Exception:
                u = ""
            if self._magnet_hash(u) == ih:
                return t
        return {}

    def offline_urls(self, file_id):
        """自己网盘里这个文件的所有直链（多 CDN 节点）。"""
        tok = self._auth()
        if not tok or not file_id:
            return []
        qs = urllib.parse.urlencode({"thumbnail_size": "SIZE_LARGE",
                                     "with_audit": "true"})
        url = (PK_API_DRIVE + "/drive/v1/files/"
               + urllib.parse.quote(str(file_id)) + "?" + qs)
        j = self._offline_req(url, "GET", None, tok)
        size, buckets, cats = self._group_renditions(j or {})
        return self._pick_rendition(
            size, buckets, cats, getattr(self, "_pk_quality", "original"))

    def offline_url(self, file_id):
        urls = self.offline_urls(file_id)
        return urls[0] if urls else ""

    # ---------- 浏览自己的 PikPak 盘（照 GetAV 的「PikPak盘」做法） ----------
    def browse_available(self):
        """配了账号/token 才在首页出「PikPak盘」分类；ext pikpakBrowse:0 可关。"""
        if not getattr(self, "browse_enable", True):
            return False
        try:
            return bool(self.offline_ready)
        except Exception:
            return False

    def _my_api(self, path_qs):
        """自己网盘里的 GET：token 过期(16/401)时清掉重新登录一次。"""
        tok = self._auth()
        if not tok:
            return {}
        url = PK_API_DRIVE + path_qs
        j = self._offline_req(url, "GET", None, tok)
        code = (j or {}).get("error_code") if isinstance(j, dict) else None
        if code in (16, 401):
            with self._lock:
                self.access_token = ""
                self.token_exp = 0
            try:
                tok = self._auth()
            except Exception:
                tok = ""
            if tok:
                j = self._offline_req(url, "GET", None, tok)
        return j if isinstance(j, dict) else {}

    def _my_raw_list(self, parent_id=""):
        params = {
            "limit": 200,
            "thumbnail_size": "SIZE_MEDIUM",
            "filters": json.dumps({"trashed": {"eq": False},
                                   "phase": {"eq": "PHASE_TYPE_COMPLETE"}}),
        }
        if parent_id:
            params["parent_id"] = str(parent_id)
        j = self._my_api("/drive/v1/files?" + urllib.parse.urlencode(params))
        return (j or {}).get("files") or []

    def my_items(self, parent_id=""):
        dirs, files, seen = [], [], set()
        try:
            raw = self._my_raw_list(parent_id)
        except Exception:
            raw = []
        for f in raw:
            if not isinstance(f, dict):
                continue
            fid = str(f.get("id") or "").strip()
            name = str(f.get("name") or "").strip()
            if not fid or not name or fid in seen:
                continue
            seen.add(fid)
            try:
                size = int(f.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            if "folder" in str(f.get("kind") or "").lower():
                dirs.append({"fid": fid, "name": name})
                continue
            if not name.lower().endswith(PK_VIDEO_EXT):
                continue
            files.append({"fid": fid, "name": name, "size": size})
        dirs.sort(key=lambda x: x["name"])
        files.sort(key=lambda x: x["name"])
        return dirs, files

    def my_page(self, parent_id="", page=1, size=100):
        try:
            page = max(1, int(page))
        except (TypeError, ValueError):
            page = 1
        try:
            dirs, files = self.my_items(parent_id)
        except Exception:
            dirs, files = [], []
        out = [{"vod_id": PK_MYDIR_PREFIX + d["fid"], "vod_name": d["name"],
                "vod_pic": FOLDER_PIC, "vod_remarks": "目录",
                "vod_tag": "folder", "ratio": 1.33} for d in dirs]
        out += [{"vod_id": PK_MYFILE_PREFIX + f["fid"], "vod_name": f["name"],
                 "vod_pic": VIDEO_PIC, "vod_remarks": _format_size(f["size"]),
                 "ratio": 1.33} for f in files]
        total = len(out)
        start = (page - 1) * size
        pagecount = max(1, (total + size - 1) // size)
        return {"list": out[start:start + size], "page": page,
                "pagecount": pagecount, "limit": size, "total": total}

    def _my_info(self, fid):
        if not fid:
            return {}
        qs = urllib.parse.urlencode({"thumbnail_size": "SIZE_LARGE",
                                     "with_audit": "true"})
        return self._my_api("/drive/v1/files/" + urllib.parse.quote(str(fid))
                            + "?" + qs)

    def my_detail(self, fid, folder=False):
        if not folder:
            name = "PikPak文件"
            try:
                name = str(self._my_info(fid).get("name") or "") or name
            except Exception:
                pass
            return {"list": [{
                "vod_id": PK_MYFILE_PREFIX + fid,
                "vod_name": name, "vod_pic": VIDEO_PIC,
                "vod_content": "PikPak盘文件",
                "vod_play_from": "PikPak盘",
                "vod_play_url": "%s$%s%s" % (_ep_name(name),
                                            PK_MYFILE_PREFIX, fid)}]}
        dirs, files = [], []
        try:
            dirs, files = self.my_items(fid)
        except Exception:
            pass
        eps = ["%s$%s%s" % (_ep_name(f["name"]), PK_MYFILE_PREFIX, f["fid"])
               for f in files]
        # 只有一层子目录的常见情况：直接把里面的视频铺出来，省一层点击
        if not files and len(dirs) == 1:
            try:
                dirs2, files2 = self.my_items(dirs[0]["fid"])
            except Exception:
                dirs2, files2 = [], []
            eps += ["%s$%s%s" % (_ep_name(f["name"]), PK_MYFILE_PREFIX,
                                 f["fid"]) for f in files2]
            for d in dirs2:
                eps.append("%s$%s%s" % (_ep_name(d["name"], "目录"),
                                        PK_MYDIR_PREFIX, d["fid"]))
        return {"list": [{
            "vod_id": PK_MYDIR_PREFIX + fid, "vod_name": "PikPak盘",
            "vod_pic": FOLDER_PIC, "vod_content": "PikPak盘目录",
            "vod_play_from": "PikPak盘" if eps else "",
            "vod_play_url": "#".join(eps)}]}

    def my_play(self, fid):
        fid = str(fid or "").strip()
        header = {"User-Agent": self._ua, "Referer": "https://mypikpak.com/"}
        if not fid:
            return {"parse": 0, "jx": 0, "url": "", "header": header,
                    "msg": "PikPak 文件 id 为空"}
        try:
            urls = self.offline_urls(fid)
        except Exception as e:
            return {"parse": 0, "jx": 0, "url": "", "header": header,
                    "msg": "PikPak 取直链失败: %s" % str(e)[:60]}
        url = urls[0] if urls else ""
        if not url:
            return {"parse": 0, "jx": 0, "url": "", "header": header,
                    "msg": "PikPak 取不到直链（文件可能受限），过会儿再点一次"}
        if self.use_proxy:
            try:
                proxy = _PkStreamProxy.instance()

                def _refresh():
                    return self.offline_urls(fid), dict(header)

                sid = proxy.register(urls, dict(header), refresh=_refresh)
                # 代理拉不到就退回直链，别让播放器对着 502 转圈
                if sid and proxy.probe(sid):
                    return {"parse": 0, "jx": 0, "playUrl": "",
                            "url": "%s/s/%s" % (proxy.base_url(), sid),
                            "header": dict(header)}
            except Exception:
                pass
        return {"parse": 0, "jx": 0, "playUrl": "", "url": url,
                "header": header, "format": "video/mp4"}

    @staticmethod
    def _pct(task):
        try:
            p = float((task or {}).get("progress") or 0)
        except (TypeError, ValueError):
            p = 0.0
        if p <= 1:
            p *= 100
        return int(max(0, min(100, p)))

    def offline_episodes(self, magnets):
        """磁力 -> PikPak盘 线路（每集一个磁力）。"""
        if not self.offline_ready or not magnets:
            return []
        eps, used = [], set()
        for i, m in enumerate(magnets[:20]):
            m = str(m or "").strip()
            if not m.lower().startswith("magnet:") or m in used:
                continue
            used.add(m)
            try:
                raw = base64.b64encode(m.encode("utf-8")).decode("ascii")
            except Exception:
                continue
            label = "磁力%d" % (len(eps) + 1)
            ih = self._magnet_hash(m)
            if ih:
                label = "%s · %s" % (label, ih[:8])
            eps.append("%s$%s%s" % (label, PK_OFFLINE_PREFIX, raw))
        return eps

    def offline_play(self, pid):
        raw = str(pid or "")[len(PK_OFFLINE_PREFIX):]
        try:
            magnet = base64.b64decode(raw.encode("ascii")).decode("utf-8")
        except Exception:
            magnet = ""
        if not magnet.lower().startswith("magnet:"):
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "无效的磁力链接"}
        try:
            tok = self._auth()
        except Exception as e:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": str(e)}
        if not tok:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": ("未配置 PikPak 账号：ext 填 pikpak_user + pikpak_pass，"
                            "或直接填 pikpak_refresh_token")}
        ih = self._magnet_hash(magnet)
        task = {}
        with self._offline_lock:
            tid = self._offline_tasks.get(ih) if ih else ""
        if tid:
            try:
                task = self.offline_task(tid)
            except Exception:
                task = {}
        if not task and ih:
            try:
                task = self.offline_find(ih)
            except Exception:
                task = {}
        if not task:
            try:
                tid = self.offline_add(magnet)
            except Exception as e:
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": str(e)}
            # 秒传命中时立刻就是 COMPLETE，先等一小会儿，别让用户点两次
            deadline = time.time() + max(3.0, float(self.offline_wait))
            while tid and time.time() < deadline:
                time.sleep(1.2)
                try:
                    task = self.offline_task(tid)
                except Exception:
                    task = {}
                if str((task or {}).get("phase") or "") == \
                        "PHASE_TYPE_COMPLETE":
                    break
            if not task or str((task or {}).get("phase") or "") != \
                    "PHASE_TYPE_COMPLETE":
                pct = self._pct(task) if task else 0
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": ("已提交 PikPak 云下载（%d%%），"
                                "下完再点一次就能播" % pct)}
        phase = str((task or {}).get("phase") or "")
        if phase != "PHASE_TYPE_COMPLETE":
            pct = self._pct(task)
            name = str((task or {}).get("name") or "").strip()
            tip = "PikPak 云端下载中（%d%%）" % pct
            if name:
                tip = "%s：%s" % (name, tip)
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": tip + "，下完再点一次就能播"}
        file_id = str((task or {}).get("file_id") or "")
        link = ""
        if file_id:
            try:
                link = self.offline_url(file_id)
            except Exception:
                link = ""
        if not link:
            return {"parse": 0, "jx": 0, "url": "", "header": {},
                    "msg": "PikPak 已下载完成，但取不到直链（文件可能被限制）"}
        return {"parse": 0, "jx": 0, "url": link,
                "header": {"User-Agent": self._ua}}

    # ---------- 播放 ----------
    def _pick_video(self, share_id, pass_code, parent_id):
        deadline = time.time() + max(5.0, self.budget + 5)
        if parent_id:
            parent_id = str(parent_id)
            queue = [(parent_id, 0)]
            depth_max = 4
            while queue:
                pid, depth = queue.pop(0)
                if time.time() > deadline:
                    break
                try:
                    kids = self._list_dir(share_id, pass_code, pid)
                except Exception:
                    continue
                vids = [f for f in kids if self._is_video(f.get("name"))]
                if vids:
                    return vids[0]
                if depth < depth_max:
                    for f in kids:
                        if f.get("kind") == "drive#folder":
                            queue.append((f.get("id"), depth + 1))
            return None
        videos, _folders, _err = self._walk(share_id, pass_code, "",
                                            deadline)
        if videos:
            return videos[0]
        return None

    def _result(self, url, share_id="", pass_code="", file_id=""):
        header = {"User-Agent": self._ua}
        urls = [u for u in (url if isinstance(url, (list, tuple)) else [url])
                if u]
        url = urls[0] if urls else ""
        if not url:
            return {"parse": 0, "jx": 0, "url": "", "header": header,
                    "msg": "PikPak 取不到直链（分享过期／受限或需要提取码）"}
        if self.use_proxy:
            try:
                proxy = _PkStreamProxy.instance()

                def _refresh():
                    fresh = self._resolve_file_urls(share_id, pass_code,
                                                    file_id, fresh=True)
                    return fresh, {"User-Agent": self._ua}

                sid = proxy.register(urls, {"User-Agent": self._ua},
                                     refresh=_refresh)
                # 代理拉不到（比如这条线路需要走代理出网）就退回直链，
                # 别让播放器对着一个 502 一直转圈
                if sid and proxy.probe(sid):
                    return {"parse": 0, "jx": 0,
                            "url": "%s/s/%s" % (proxy.base_url(), sid),
                            "header": {"User-Agent": self._ua}}
            except Exception:
                pass
        return {"parse": 0, "jx": 0, "url": url,
                "header": {"User-Agent": self._ua}}

    def playerContent(self, pid):
        pid = str(pid or "")
        if pid.startswith(PK_FILE_PREFIX):
            parts = pid[len(PK_FILE_PREFIX):].split("|")
            share_id = parts[0] if parts else ""
            pass_code = parts[1] if len(parts) > 1 else ""
            file_id = parts[2] if len(parts) > 2 else ""
            urls = self._resolve_file_urls(share_id, pass_code, file_id)
            return self._result(urls, share_id, pass_code, file_id)
        if pid.startswith(PK_OFFLINE_PREFIX):
            return self.offline_play(pid)
        if pid.startswith(PK_LAZY_PREFIX):
            parts = pid[len(PK_LAZY_PREFIX):].split("|")
            share_id = parts[0] if parts else ""
            pass_code = parts[1] if len(parts) > 1 else ""
            parent = parts[2] if len(parts) > 2 else ""
            f = self._pick_video(share_id, pass_code, parent)
            if not f:
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "PikPak 分享里没找到视频文件"}
            urls = self._resolve_file_urls(share_id, pass_code, f.get("id"))
            return self._result(urls, share_id, pass_code, f.get("id"))
        return {"parse": 0, "jx": 0, "url": "", "header": {},
                "msg": "无效的 PikPak 地址"}

    def destroy(self):
        return None


_PIKPAK = PanPikpakSpider()


def _headers():
    return {
        "User-Agent": UA,
        "Accept": "application/json, text/html;q=0.9,*/*;q=0.8",
        "Referer": HOST + "/",
    }

_http_session = None

_NET_PROXY = ""
_NET_PROXIES = {}
_PROXY_MEDIA = False
_ALL_SESSIONS = weakref.WeakSet()

def _normalize_proxy_url(value):
    if value is None:
        return ""
    if isinstance(value, dict):
        value = (value.get("https") or value.get("http")
            or value.get("all") or value.get("proxy") or "")
    value = _to_text(value).strip()
    if not value:
        return ""
    low = value.lower()
    if not (low.startswith("http://") or low.startswith("https://")
            or low.startswith("socks4://") or low.startswith("socks5://")
            or low.startswith("socks://")):
        value = "http://" + value
    return value

def _proxy_dict(url):
    if not url:
        return {}
    return {"http": url, "https": url}

def _apply_proxy_to_session(sess, enabled=True):
    if sess is None:
        return sess
    try:
        if not enabled:
            sess.proxies = {}
            sess.trust_env = True
            _ALL_SESSIONS.discard(sess)
            return sess
        if _NET_PROXIES:
            sess.proxies = dict(_NET_PROXIES)
            sess.trust_env = False
        else:
            sess.proxies = {}
            sess.trust_env = True
        _ALL_SESSIONS.add(sess)
    except Exception:
        pass
    return sess

def _apply_net_proxy(value, media=False):
    global _NET_PROXY, _NET_PROXIES, _PROXY_MEDIA, _http_session
    _NET_PROXY = _normalize_proxy_url(value)
    _NET_PROXIES = _proxy_dict(_NET_PROXY)
    _PROXY_MEDIA = bool(media)
    for _s in list(_ALL_SESSIONS):
        _apply_proxy_to_session(_s)
    _apply_proxy_to_session(_http_session)
    return _NET_PROXY

def _urllib_opener():
    if not _NET_PROXY or _NET_PROXY.lower().startswith("socks"):
        return None
    try:
        ph = urllib.request.ProxyHandler(
            {"http": _NET_PROXY, "https": _NET_PROXY})
        return urllib.request.build_opener(ph)
    except Exception:
        return None

def _get_session():
    global _http_session
    if requests is None:
        return None
    if _http_session is None:
        try:
            _http_session = requests.Session()
            _http_session.headers.update(_headers())
        except Exception:
            pass
    if _http_session is not None:
        _apply_proxy_to_session(_http_session)
    return _http_session

def http_get(url, timeout=20, retry=2):
    last = None
    for i in range(retry + 1):
        try:
            sess = _get_session()
            if sess is not None:
                r = sess.get(url, timeout=timeout)
                r.encoding = "utf-8"
                return r.text
            req = urllib.request.Request(url, headers=_headers())
            opener = _urllib_opener()
            if opener is not None:
                with opener.open(req, timeout=timeout) as r:
                    return r.read().decode("utf-8", "ignore")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            last = e
            if i < retry:
                time.sleep(0.8 * (i + 1))
    raise RuntimeError("请求失败: %s (%s)" % (url, last))

def _disk_cache_path(url):
    try:
        key = hashlib.md5(url.encode("utf-8")).hexdigest()
        return os.path.join(DISK_CACHE_DIR, key + ".json")
    except Exception:
        return None

def _disk_cache_get(url, ttl):
    path = _disk_cache_path(url)
    if not path:
        return None
    try:
        if time.time() - os.path.getmtime(path) > ttl:
            try:
                os.remove(path)
            except OSError:
                pass
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def _disk_cache_put(url, data):
    path = _disk_cache_path(url)
    if not path:
        return
    try:
        if not os.path.isdir(DISK_CACHE_DIR):
            os.makedirs(DISK_CACHE_DIR, exist_ok=True)
        tmp = path + ".%d.tmp" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(path + ".%d.tmp" % os.getpid())
        except OSError:
            pass

def _api_fetch(url):
    data = json.loads(http_get(url, timeout=20, retry=1))
    if len(_api_cache) >= _api_cache_max:
        _api_cache.clear()
    _api_cache[url] = (time.time(), data)
    _disk_cache_put(url, data)
    return data

def api(path, **params):
    q = urllib.parse.urlencode(params, doseq=True)
    url = "%s/%s?%s" % (API, path.lstrip("/"), q)
    now = time.time()
    hit = _api_cache.get(url)
    if hit and now - hit[0] < LIST_CACHE_TTL:
        return hit[1]
    hit = _disk_cache_get(url, DISK_CACHE_TTL)
    if hit is not None:
        _api_cache[url] = (now, hit)
        return hit

    with _inflight_lock:
        ev = _inflight.get(url)
        if ev is not None:
            waiter = ev
        else:
            waiter = None
            ev = threading.Event()
            _inflight[url] = ev
    if waiter is not None:
        waiter.wait(30)
        hit = _api_cache.get(url)
        if hit:
            return hit[1]
        return _api_fetch(url)
    try:
        return _api_fetch(url)
    finally:
        with _inflight_lock:
            _inflight.pop(url, None)
            ev.set()

def _posts(params):
    params.setdefault("per_page", PER_PAGE)
    params.setdefault("_fields", "id,title,content,date")
    return api("posts", **params)

def fix_url(url, host=HOST):
    if not url:
        return ""
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http://") or url.startswith("https://") or url.startswith("magnet:"):
        return url
    return urllib.parse.urljoin(host.rstrip("/") + "/", url)

def _pic_with_headers(url):
    if not url or "@Referer=" in url or "@User-Agent=" in url:
        return url
    try:
        ref = urllib.parse.quote(HOST + "/", safe=":/")
        ua = urllib.parse.quote(UA, safe="")
        return "%s@Referer=%s@User-Agent=%s" % (url, ref, ua)
    except Exception:
        return url

def _proxy_pic(url):
    if not url:
        return PIC_PROXY.get("fallback") or ""
    mode = PIC_PROXY.get("mode", "origin")
    if mode == "origin":
        return _pic_with_headers(fix_url(url))
    if mode == "local":
        port = PIC_PROXY.get("port", 9978)
        return "http://127.0.0.1:%s/proxy?url=%s" % (
            port, urllib.parse.quote(url, safe=""))
    try:
        mirrors = PIC_PROXY.get("mirrors") or ("https://wsrv.nl/",)
        idx = int(hashlib.md5(url.encode("utf-8")).hexdigest(), 16) % len(mirrors)
        base = mirrors[idx].rstrip("/") + "/?url="
        target = base + urllib.parse.quote(url, safe="")
        fallback = PIC_PROXY.get("fallback") or ""
        if fallback:
            target += "&default=" + urllib.parse.quote(fallback, safe="")
        return _pic_with_headers(target)
    except Exception:
        return _pic_with_headers(fix_url(url))

def clean_text(html):
    if not html:
        return ""
    t = re.sub(r"<br\s*/?>", "\n", html, flags=re.I)
    t = re.sub(r"</p>", "\n", t, flags=re.I)
    t = TAG_RE.sub("", t)
    t = unescape(t)
    lines = [re.sub(r"[ \t\u3000]+", " ", ln).strip() for ln in t.splitlines()]
    return "\n".join([ln for ln in lines if ln])

_IMG_SRC_RES = (
    re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.I),
    re.compile(r'<img[^>]+data-(?:original|src|lazy-src|lazyload)=["\']([^"\']+)["\']', re.I),
)

def pick_pic(post):
    emb = post.get("_embedded") or {}
    media = emb.get("wp:featuredmedia") or []
    if media and isinstance(media, list):
        m0 = media[0]
        if isinstance(m0, dict):
            src = m0.get("source_url") or ""
            if src and "code" not in m0 and not src.lower().startswith("data:"):
                return fix_url(src)
    body = (post.get("content") or {}).get("rendered", "") or ""
    for rx in _IMG_SRC_RES:
        for m in rx.finditer(body):
            src = fix_url(m.group(1))
            low = src.lower()
            if not src or low.startswith("data:") or "gravatar" in low:
                continue
            if low.endswith((".gif", ".svg", ".ico")):
                continue
            return src
    return ""

def pick_remarks(post):
    body = clean_text((post.get("content") or {}).get("rendered", ""))
    excerpt = clean_text((post.get("excerpt") or {}).get("rendered", ""))
    text = body + "\n" + excerpt
    m = re.search(r"【(?:影片容量|资源大小|资源容量|文件大小|资源体积)】\s*[：:]?\s*([^\s【】\n]+)", text)
    if m:
        return m.group(1).replace("[", "").replace("]", "")
    m = re.search(r"\[?\d+(?:\.\d+)?\s*[VvGgTt](?:\d+(?:\.\d+)?[GgMm])?\]?", text)
    if m:
        return m.group(0).strip("[]")
    day = (post.get("date") or "")[:10]
    return day or "磁力"

def pick_magnets(text):
    out, seen = [], set()
    for m in MAGNET_RE.findall(text or ""):
        key = m.lower()
        if key not in seen:
            seen.add(key)
            out.append(m.rstrip("&"))
    return out

def post_to_vod(post):
    title = clean_text((post.get("title") or {}).get("rendered", ""))
    return {
        "vod_id": str(post.get("id", "")),
        "vod_name": title,
        "vod_pic": _proxy_pic(pick_pic(post)),
        "vod_remarks": pick_remarks(post),
        "vod_time": (post.get("date") or "").replace("T", " "),
    }

def build_detail(post):
    body = (post.get("content") or {}).get("rendered", "")
    text = clean_text(body)
    vod = post_to_vod(post)
    vod["vod_year"] = (post.get("date") or "")[:4]
    vod["vod_actor"] = ""
    vod["vod_director"] = ""
    vod["vod_content"] = text[:1200] or vod["vod_name"]
    vod["vod_lang"] = ""
    try:
        vod["_pk_links"] = _PIKPAK.parse_links(body)
    except Exception:
        vod["_pk_links"] = []

    froms, urls = [], []

    mags = pick_magnets(body)
    pk_links = vod.get("_pk_links") or []
    if mags and pk_links:
        vod["vod_area"] = "磁力 / PikPak"
    elif mags:
        vod["vod_area"] = "磁力"
    elif pk_links:
        vod["vod_area"] = "PikPak"
    else:
        vod["vod_area"] = "图文"
    if mags:
        items = ["磁力%d$%s" % (i + 1, m) for i, m in enumerate(mags)]
        froms.append("磁力")
        urls.append("#".join(items))

    vod["vod_play_from"] = "$$$".join(froms)
    vod["vod_play_url"] = "$$$".join(urls)
    if mags:
        vod["vod_play_note"] = ("注意：磁力需要系统里有 BT 下载器"
                                "（迅雷/qBittorrent 一类），App 本身不下 BT")
    elif pk_links:
        vod["vod_play_note"] = ("PikPak 线路直接播网盘分享，不用转存；"
                                "分享要提取码的已自动带上")
    return vod

_warmup_done = set()

def warmup_all():
    # 缓存过期后允许再次预热，避免长期运行(App不重启)时缓存失效后又变慢
    try:
        ts = getattr(warmup_all, "ts", 0)
        if time.time() - ts < max(60, LIST_CACHE_TTL - 60):
            return
        warmup_all.ts = time.time()
    except Exception:
        return

    def _job(tid, batches):
        # 每个分类内再并发拉取各批，缩短首批加载与翻页等待
        if ThreadPoolExecutor is None:
            for b in batches:
                try:
                    _fetch_batch(tid, b)
                except Exception:
                    pass
            return
        ex = ThreadPoolExecutor(max_workers=min(len(batches), 8))

        def _one(bb):
            try:
                _fetch_batch(tid, bb)
            except Exception:
                pass
        for b in batches:
            ex.submit(_one, b)
        threading.Thread(target=lambda: ex.shutdown(wait=True),
                         daemon=True).start()

    # 每分类预热前 WARMUP_BATCHES 批（覆盖前 WARMUP_BATCHES*BATCH_PAGES 页），
    # 让用户滑到底翻页时基本都命中缓存，不再现等网络。
    batches = list(range(max(1, WARMUP_BATCHES)))
    jobs = []
    jobs.append((CAT_ID, batches))
    for tid in TAG_IDS:
        jobs.append((tid, batches))
    # 首页混排用到的网盘区也预热第一批，别让首页第一次打开等太久
    for tid in (CAT_PIKPAK, CAT_APEX):
        jobs.append((tid, batches[:1]))
    for tid, bs in jobs:
        threading.Thread(target=_job, args=(tid, bs), daemon=True).start()

def _home_posts(tid):
    try:
        posts = _fetch_batch(tid, 0)
    except Exception:
        try:
            posts = _posts({"categories": tid, "page": 1,
                            "per_page": max(PER_PAGE, HOME_MIX_PER)})
        except Exception:
            posts = []
    return posts or []


def _is_pikpak_post(post):
    body = ((post.get("content") or {}).get("rendered") or "")
    low = body.lower()
    return "mypikpak" in low or "pikpak.com/s/" in low


def home_list():
    """首页三路混排：磁力总汇 + PikPak资源 + ApexDrive。
    原版只取磁力总汇，所以首页一条 PikPak 网盘资源都看不到。"""
    buckets = []
    for tid in HOME_MIX:
        try:
            buckets.append(_home_posts(tid)[:HOME_MIX_PER])
        except Exception:
            buckets.append([])
    for tid, b in zip(HOME_MIX, buckets):
        if b and tid in (CAT_PIKPAK, CAT_APEX):
            try:
                _prefetch_next(tid, 1)
            except Exception:
                pass
    out, seen = [], set()
    total = max([len(b) for b in buckets] or [0])
    for i in range(total):
        for tid, b in zip(HOME_MIX, buckets):
            if i >= len(b):
                continue
            p = b[i]
            pid = p.get("id")
            if not pid or pid in seen:
                continue
            seen.add(pid)
            try:
                v = post_to_vod(p)
            except Exception:
                continue
            if tid in (CAT_PIKPAK, CAT_APEX):
                r = _to_text(v.get("vod_remarks"))
                v["vod_remarks"] = ("PikPak · " + r) if r else "PikPak"
            out.append(v)
    return out

def _cat_params(tid, batch_idx, per_page):
    try:
        tid_int = int(tid)
    except (TypeError, ValueError):
        tid_int = CAT_ID
    if tid_int in TAG_IDS:
        params = {"categories": CAT_ID, "tags": tid_int}
    else:
        params = {"categories": tid_int}
    params["page"] = batch_idx + 1
    params["per_page"] = per_page
    return params

def _fetch_batch(tid, batch_idx):
    return _posts(_cat_params(tid, batch_idx, BATCH_SIZE))

def category_data(tid, page=1, extend=None, filter=None, prefetch=True):
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    page = max(1, page)
    batch_idx, sub = divmod(page - 1, BATCH_PAGES)
    posts = _fetch_batch(tid, batch_idx)

    start = sub * PER_PAGE
    chunk = posts[start:start + PER_PAGE]
    if not chunk:
        # 切片为空：按当前页逐页取一次，避免空列表被 TVBox 当成"没有更多"
        try:
            chunk = _posts(_cat_params(tid, page - 1, PER_PAGE))
        except Exception:
            chunk = []

    lst, seen = [], set()
    for p in chunk:
        pid = p.get("id")
        if pid in seen:
            continue
        seen.add(pid)
        lst.append(post_to_vod(p))

    n = len(posts)
    # 始终留足后继页：pagecount 永远大于当前页，TVBox 不会提前判定到底
    pagecount = page + PAGES_AHEAD
    result = {
        "page": page,
        "pagecount": pagecount,
        "limit": PER_PAGE,
        # total 不能为 0，且与 pagecount*limit 保持一致
        "total": max(pagecount * PER_PAGE, len(lst) + 1),
        "list": lst,
    }
    if prefetch and n >= BATCH_SIZE:
        _prefetch_next(tid, batch_idx + 1)
    return result

def _prefetch_next(tid, next_batch_idx):
    try:
        pending = []
        for b in range(next_batch_idx, next_batch_idx + max(1, PREFETCH_BATCHES)):
            params = _cat_params(tid, b, BATCH_SIZE)
            q = urllib.parse.urlencode(params, doseq=True)
            url = "%s/posts?%s" % (API, q)
            if _disk_cache_get(url, DISK_CACHE_TTL) is None:
                pending.append(b)
        if not pending:
            return
        def _warm(b):
            try:
                _fetch_batch(tid, b)
            except Exception:
                pass
        if ThreadPoolExecutor is not None:
            workers = min(len(pending), 4)
            ex = ThreadPoolExecutor(max_workers=workers)
            for b in pending:
                ex.submit(_warm, b)
            threading.Thread(target=lambda: (ex.shutdown(wait=True)), daemon=True).start()
        else:
            for b in pending:
                threading.Thread(target=_warm, args=(b,), daemon=True).start()
    except Exception:
        pass

def detail_data(vid):
    vid = str(vid or "")
    m = re.search(r"(\d+)", vid)
    pid = m.group(1) if m else vid
    arr = []
    try:
        arr = _posts({"include": pid})
    except Exception:
        arr = []
    if not arr:
        pid2 = re.search(r"/(\d+)\.html", vid)
        if pid2:
            try:
                arr = _posts({"include": pid2.group(1)})
            except Exception:
                arr = []
    if not arr:
        return []
    return [build_detail(arr[0])]

def search_data(wd, page=1):
    posts = _posts({"search": wd, "page": page, "categories": CAT_IDS})
    lst, seen = [], set()
    for p in posts:
        pid = p.get("id")
        if pid in seen:
            continue
        seen.add(pid)
        lst.append(post_to_vod(p))
    return {
        "page": page,
        "pagecount": page + 1 if len(posts) >= PER_PAGE else page,
        "limit": PER_PAGE,
        "total": 0,
        "list": lst,
    }

def play_data(flag, url):
    url = fix_url(str(url or ""))
    header = {"User-Agent": UA, "Referer": HOST + "/"}
    if url.startswith("magnet:"):
        return {"parse": 0, "jx": 0, "playUrl": "", "url": url, "header": header}
    return {"parse": 1, "jx": 1, "playUrl": "", "url": url, "header": header}

def _normalize_extend(extend):
    if isinstance(extend, str) and extend.strip().startswith("{"):
        try:
            extend = json.loads(extend)
        except Exception:
            extend = {}
    if not isinstance(extend, dict):
        extend = {}
    return extend

def _normalize_param(param):
    if isinstance(param, str):
        try:
            param = json.loads(param)
        except Exception:
            param = {}
    if not isinstance(param, dict):
        param = {}
    return param

class Spider:
    _P6_SEARCH_WAIT = 2.0

    def __init__(self):
        self.p6 = Pan6Spider()
        self.p115 = Pan115Spider()
        self.pkp = _PIKPAK
        self.ua = UA
        self.timeout = 20
        self.site_referer = HOST + "/"
        self._entity_event = threading.Event()
        self._entity_stop = False
        self._home_videos_cache = None
        self._proxy_cache = {}
        self._proxy_cache_size = 0
        self.s = None
        self.session = None
        self.sess = None
        if requests is not None:
            try:
                self.s = requests.Session()
                self.session = self.s
                self.sess = self.s
            except Exception:
                pass

    def getDependence(self):
        return []

    def init(self, extend=""):
        global LIST_CACHE_TTL
        _ext_cfg = _normalize_extend(extend)
        _apply_net_proxy(_ext_cfg.get("proxy") or _ext_cfg.get("httpProxy")
            or _ext_cfg.get("proxyUrl") or _ext_cfg.get("proxyServer"),
            media=_ext_cfg.get("proxyMedia") or _ext_cfg.get("mediaProxy") or False)
        try:
            self.p6.init(extend)
        except Exception:
            pass
        try:
            self.p115.init(extend)
        except Exception:
            pass
        try:
            self.pkp.init(extend)
        except Exception:
            pass
        ext = _ext_cfg
        mode = ext.get("pic_mode")
        if mode in ("wsrv", "origin", "local"):
            PIC_PROXY["mode"] = mode
        port = ext.get("pic_proxy_port") or ext.get("proxy_port")
        if port:
            try:
                PIC_PROXY["port"] = int(port)
            except (TypeError, ValueError):
                pass
        mirrors = ext.get("pic_mirrors")
        if isinstance(mirrors, str) and mirrors.strip():
            picked = tuple(m.strip() for m in mirrors.split(",") if m.strip())
            if picked:
                PIC_PROXY["mirrors"] = picked
        ttl = ext.get("list_cache_ttl")
        if ttl is not None:
            try:
                LIST_CACHE_TTL = max(0, min(86400, int(ttl)))
            except (TypeError, ValueError):
                pass
        dttl = ext.get("disk_cache_ttl")
        if dttl is not None:
            try:
                global DISK_CACHE_TTL
                DISK_CACHE_TTL = max(0, min(604800, int(dttl)))
            except (TypeError, ValueError):
                pass
        pf = ext.get("prefetch_batches")
        if pf is not None:
            try:
                global PREFETCH_BATCHES
                PREFETCH_BATCHES = max(0, min(8, int(pf)))
            except (TypeError, ValueError):
                pass
        # 图文区（美女写真/Cosplay/JAV.PHOTO/情色小说）在播放器里没有视频线路，
        # 不想看到就在 ext 写 "galleryCats": 0
        gc = ext.get("galleryCats")
        if gc is None:
            gc = ext.get("gallery_cats")
        if gc is not None:
            try:
                self._show_gallery = str(gc).strip().lower() not in (
                    "0", "false", "off", "no", "close", "关", "关闭")
            except Exception:
                pass
        for _sess in (self.s, self.session, self.sess):
            _apply_proxy_to_session(_sess)
        return None

    def homeContent(self, filter=None):
        show_gallery = getattr(self, "_show_gallery", True)
        classes = [{"type_id": str(c["type_id"]), "type_name": c["type_name"]}
            for c in CATE
            if show_gallery or _safe_int(c["type_id"]) not in GALLERY_CATS]
        classes.append({"type_id": "root", "type_name": "6盘"})
        # 网盘目录浏览：配了凭据才出分类，没配就不占地方
        try:
            if self.p115 is not None and self.p115._115_browse_enabled():
                classes.append({"type_id": PAN115_DIR_PREFIX + "0",
                                "type_name": "115盘"})
        except Exception:
            pass
        try:
            pgy = getattr(self, "pgy", None)
            if pgy is not None and pgy.browse_available():
                classes.append({"type_id": GY_DIR_PREFIX,
                                "type_name": "光鸭盘"})
        except Exception:
            pass
        try:
            pkp = getattr(self, "pkp", None)
            if pkp is not None and pkp.browse_available():
                classes.append({"type_id": PK_MYDIR_PREFIX,
                                "type_name": "PikPak盘"})
        except Exception:
            pass
        try:
            threading.Thread(target=warmup_all, daemon=True).start()
        except Exception:
            pass
        return {"class": classes, "filters": {}}

    def homeVideoContent(self):
        now = time.time()
        try:
            hit = self._home_videos_cache
            if hit and now - hit[0] < max(60, LIST_CACHE_TTL):
                return {"list": hit[1]}
        except Exception:
            hit = None
        try:
            lst = home_list()
        except Exception:
            lst = []
        try:
            self._home_videos_cache = (time.time(), lst)
        except Exception:
            pass
        return {"list": lst}

    def categoryContent(self, tid, pg=1, filter=None, extend=None):
        raw = str(tid)
        if raw.startswith(PAN115_DIR_PREFIX):
            return self.p115.categoryContent(raw, pg, filter, extend)
        if raw.startswith(GY_DIR_PREFIX):
            pgy = getattr(self, "pgy", None)
            if pgy is None:
                return {"list": [], "page": 1, "pagecount": 1,
                        "limit": 100, "total": 0}
            return pgy.categoryContent(raw, pg, filter, extend)
        if raw.startswith(PK_MYDIR_PREFIX):
            pkp = getattr(self, "pkp", None)
            if pkp is None:
                return {"list": [], "page": 1, "pagecount": 1,
                        "limit": 100, "total": 0}
            return pkp.my_page(raw[len(PK_MYDIR_PREFIX):].strip(), pg)
        if raw.startswith(PK_MYFILE_PREFIX):
            # 文件不走分类列表，点开直接进详情
            return {"list": [], "page": 1, "pagecount": 1,
                    "limit": 100, "total": 0}
        head = raw.split("@")[0]
        if head == "root" or head.startswith(PAN6_BROWSE_PREFIX) \
                or head.startswith(PAN6_FILE_PREFIX):
            return self.p6.categoryContent(tid, pg, filter, extend)
        try:
            page = int(pg)
        except (TypeError, ValueError):
            page = 1
        try:
            return category_data(tid, page, extend, filter)
        except Exception:
            return {"page": page, "pagecount": page + PAGES_AHEAD,
                "limit": PER_PAGE,
                "total": (page + PAGES_AHEAD) * PER_PAGE, "list": []}

    def detailContent(self, ids):
        if isinstance(ids, (list, tuple)):
            vid = str(ids[0]) if ids else ""
        else:
            vid = str(ids or "")
        if vid.startswith(PAN6_FILE_PREFIX) or vid.startswith(PAN6_BROWSE_PREFIX):
            try:
                return self.p6.detailContent(ids)
            except Exception:
                return {"list": []}
        if vid.startswith(PAN115_DIR_PREFIX) \
                or vid.startswith(PAN115_BFILE_PREFIX):
            try:
                return self.p115.detailContent(ids)
            except Exception:
                return {"list": []}
        if vid.startswith(GY_DIR_PREFIX) or vid.startswith(GY_FILE_PREFIX) \
                or vid.startswith(GY_BFILE_PREFIX):
            pgy = getattr(self, "pgy", None)
            if pgy is None:
                return {"list": []}
            try:
                return pgy.detailContent(ids)
            except Exception:
                return {"list": []}
        if vid.startswith(PK_MYDIR_PREFIX) or vid.startswith(PK_MYFILE_PREFIX):
            pkp = getattr(self, "pkp", None)
            if pkp is None:
                return {"list": []}
            try:
                if vid.startswith(PK_MYFILE_PREFIX):
                    return pkp.my_detail(vid[len(PK_MYFILE_PREFIX):].strip(),
                                         folder=False)
                return pkp.my_detail(vid[len(PK_MYDIR_PREFIX):].strip(),
                                     folder=True)
            except Exception:
                return {"list": []}
        try:
            arr = detail_data(vid)
            if arr:
                self._attach_pans(arr[0])
                self._attach_pikpak(arr[0])
                self._attach_pikpak_offline(arr[0])
            return {"list": arr}
        except Exception:
            return {"list": []}

    def _attach_pans(self, vod):
        play_url = vod.get("vod_play_url") or ""
        magnets = pick_magnets(play_url.replace("$$$", "\n"))
        if not magnets:
            return
        items = []
        seen = set()
        for mg in magnets:
            m = re.search(r"btih:([A-Za-z0-9]+)", mg, re.I)
            h = m.group(1) if m else ""
            if not h or h.lower() in seen:
                continue
            seen.add(h.lower())
            items.append({"label": "磁力[%s]" % h[:8], "hash": h,
                "magnet": mg})
        if not items:
            return
        lines = []
        p6 = getattr(self, "p6", None)
        if (p6 is not None
                and getattr(p6, "enable_offline_pan6", False)
                and (getattr(p6, "pan6_user", "")
                    or getattr(p6, "access_token", ""))):
            try:
                eps = self._p6_eps(items)
            except Exception:
                eps = []
            if eps:
                lines.append(("6盘", eps))
        p115 = getattr(self, "p115", None)
        if (p115 is not None
                and getattr(p115, "enable_offline_115", False)
                and getattr(p115, "cookie", "")):
            try:
                eps = self._p115_eps(items)
            except Exception:
                eps = []
            if eps:
                lines.append(("115盘", eps))
        if not lines:
            return
        froms = [x for x in (vod.get("vod_play_from") or "").split("$$$") if x]
        urls = [x for x in (vod.get("vod_play_url") or "").split("$$$") if x]
        names = [n for n, _ in lines]
        vod["vod_play_from"] = "$$$".join(names + froms)
        vod["vod_play_url"] = "$$$".join(
            ["#".join(eps) for _, eps in lines] + urls)
        if "6盘" in names:
            self._p6_prewarm_async(items)
        if "115盘" in names:
            self._p115_prewarm_async(items)

    def _attach_pikpak(self, vod):
        """帖子正文里的 mypikpak 分享链接 -> 单独的 PikPak 线路。
        磁力那条线路保持原样，两边互不影响。"""
        try:
            links = vod.pop("_pk_links", None) or []
        except Exception:
            links = []
        pk = getattr(self, "pkp", None) or _PIKPAK
        if not links or not pk.enable:
            return
        try:
            eps = pk.episodes(links, vod.get("vod_name") or "")
        except Exception:
            eps = []
        if not eps:
            return
        froms = [x for x in (vod.get("vod_play_from") or "").split("$$$") if x]
        urls = [x for x in (vod.get("vod_play_url") or "").split("$$$") if x]
        vod["vod_play_from"] = "$$$".join(["PikPak"] + froms)
        vod["vod_play_url"] = "$$$".join(["#".join(eps)] + urls)

    def _attach_pikpak_offline(self, vod):
        """磁力 -> PikPak盘 线路（登录账号云端下载，下完取直链）。
        分享链接那条「PikPak」线路不受影响，两边独立。"""
        pk = getattr(self, "pkp", None) or _PIKPAK
        try:
            if not pk.offline_ready:
                return
        except Exception:
            return
        try:
            raw = (vod.get("vod_play_url") or "").replace("$$$", "\n")
            magnets = pick_magnets(raw)
        except Exception:
            magnets = []
        if not magnets:
            return
        try:
            eps = pk.offline_episodes(magnets)
        except Exception:
            eps = []
        if not eps:
            return
        froms = [x for x in (vod.get("vod_play_from") or "").split("$$$")
                 if x]
        urls = [x for x in (vod.get("vod_play_url") or "").split("$$$")
                if x]
        vod["vod_play_from"] = "$$$".join(froms + ["PikPak盘"])
        vod["vod_play_url"] = "$$$".join(urls + ["#".join(eps)])

    def _attach_p6(self, vod):
        self._attach_pans(vod)

    def searchContent(self, key, quick=False, pg="1"):
        key = str(key or "").strip()
        if not key:
            return {"list": [], "page": 1, "pagecount": 1,
                "limit": 0, "total": 0}
        try:
            page = int(pg)
        except (TypeError, ValueError):
            page = 1
        result = []
        seen = set()
        if page == 1:
            try:
                data = search_data(key, 1)
                for v in (data.get("list") or []):
                    vid = v.get("vod_id") or ""
                    if vid and vid not in seen:
                        seen.add(vid)
                        result.append(v)
            except Exception:
                pass
            self._append_p6_search(result, seen, key)
        return {"list": result, "page": 1, "pagecount": 1,
            "limit": len(result) or 24, "total": len(result)}

    def _append_p6_search(self, result, seen, key):
        box = []

        def run():
            try:
                box.append(self.p6.searchContent(key, False, 1))
            except Exception:
                box.append(None)

        try:
            th = threading.Thread(target=run, daemon=True)
            th.start()
            th.join(self._P6_SEARCH_WAIT)
        except Exception:
            return
        r = box[0] if box else None
        if not isinstance(r, dict):
            return
        for v in (r.get('list') or []):
            vid = v.get('vod_id') or ''
            if vid and vid not in seen:
                seen.add(vid)
                result.append(v)

    def playerContent(self, flag, ids, vipFlags=None):
        header = {'User-Agent': self.ua, 'Referer': self.site_referer}
        if isinstance(ids, (list, tuple)):
            pid = str(ids[0]) if ids else ''
        else:
            pid = str(ids or '')
        try:
            if (pid.startswith(PAN6_FILE_PREFIX)
                or pid.startswith(OFF_PREFIX_6PAN)
                or pid.startswith('pan6off:')):
                return self.p6.playerContent(flag, ids, vipFlags)

            if pid.startswith(GY_BFILE_PREFIX):
                pgy = getattr(self, 'pgy', None)
                if pgy is None:
                    return {'parse': 0, 'jx': 0, 'url': '',
                        'header': header, 'msg': '光鸭未初始化'}
                # 浏览自己网盘的文件：只取直链，不写历史、不触发"删上一部"
                return pgy.play_file(pid[len(GY_BFILE_PREFIX):].strip(),
                    readonly=True)

            if (pid.startswith(PAN115_FILE_PREFIX)
                or pid.startswith(PAN115_BFILE_PREFIX)
                or pid.startswith(OFF_PREFIX_115)
                or pid.startswith('115off:')):
                return self.p115.playerContent(flag, ids, vipFlags)

            if (pid.startswith(PK_FILE_PREFIX)
                    or pid.startswith(PK_LAZY_PREFIX)
                    or pid.startswith(PK_OFFLINE_PREFIX)):
                return self.pkp.playerContent(pid)

            if pid.startswith(PK_MYFILE_PREFIX):
                pkp = getattr(self, 'pkp', None)
                if pkp is None:
                    return {'parse': 0, 'jx': 0, 'url': '',
                        'header': header, 'msg': 'PikPak 未初始化'}
                return pkp.my_play(pid[len(PK_MYFILE_PREFIX):].strip())

            if pid.startswith('magnet:'):
                return {'parse': 0, 'jx': 0, 'playUrl': '',
                    'url': pid, 'header': header}

            if pid.startswith('http'):
                # 关键：播放器常把脚本上次返回的网盘 CDN 直链缓存下来，
                # 下次点播直接拿这条 http 地址，绕过 playerContent 的网盘分支，
                # 删除链一次都不触发。这里识别 115/光鸭 直链并补上"记本集/删上一部"。
                try:
                    p115 = getattr(self, 'p115', None)
                    if p115 is not None and '115cdn.net' in pid:
                        p115.note_from_cdn_url(pid)
                except Exception:
                    pass
                try:
                    pgy = getattr(self, 'pgy', None)
                    if pgy is not None and 'guangyacdn.com' in pid:
                        pgy.note_from_cdn_url(pid)
                except Exception:
                    pass
                r = {'parse': 0, 'jx': 0, 'playUrl': '',
                    'url': pid, 'header': header}
                if '.m3u8' in pid:
                    r['format'] = 'application/x-mpegURL'
                return r

            return {'parse': 0, 'jx': 0, 'playUrl': '', 'url': '',
                'header': header, 'msg': '无法解析该播放地址'}
        except Exception as e:
            return {'parse': 0, 'jx': 0, 'playUrl': '', 'url': '',
                'header': header, 'msg': '播放失败: ' + str(e)}

    def localProxy(self, param):
        if isinstance(param, str):
            try:
                param = json.loads(param)
            except Exception:
                param = {}
        if not isinstance(param, dict):
            param = {}
        url = param.get('url') or ''
        if '@' in url:
            url = url.split('@', 1)[0]
        if not url or not url.startswith('http'):
            return [404, 'text/plain', b'Not Found', {}]
        hit = self._proxy_cache.get(url)
        if hit is not None:
            return [200, hit[0], hit[1],
                {'Access-Control-Allow-Origin': '*'}]
        try:
            headers = {
                'User-Agent': self.ua,
                'Referer': self.site_referer,
                'Accept': '*/*',
            }
            if requests is not None and _NET_PROXIES and _PROXY_MEDIA:
                r = requests.get(url, headers=headers, timeout=self.timeout,
                    proxies=_NET_PROXIES)
                body = r.content
                mime = r.headers.get('Content-Type') or ''
            else:
                req = urllib.request.Request(url, headers=headers)
                opener = _urllib_opener() if _PROXY_MEDIA else None
                if opener is not None:
                    with opener.open(req, timeout=self.timeout) as resp:
                        body = resp.read()
                        mime = resp.headers.get('Content-Type') or ''
                else:
                    with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                        body = resp.read()
                        mime = resp.headers.get('Content-Type') or ''
            low = url.split('?')[0].lower()
            guess = ''
            if low.endswith('.m3u8'):
                guess = 'application/vnd.apple.mpegurl'
            elif low.endswith('.ts'):
                guess = 'video/mp2t'
            elif low.endswith('.key'):
                guess = 'application/octet-stream'
            elif low.endswith('.jpg') or low.endswith('.jpeg'):
                guess = 'image/jpeg'
            elif low.endswith('.png'):
                guess = 'image/png'
            elif low.endswith('.webp'):
                guess = 'image/webp'
            if guess and (not mime or 'octet-stream' in mime
                or 'text/plain' in mime):
                mime = guess
            if not mime:
                mime = 'application/octet-stream'
            if (len(body) <= 1024 * 1024
                and self._proxy_cache_size <= 8 * 1024 * 1024
                and len(self._proxy_cache) < 256):
                self._proxy_cache[url] = (mime, body)
                self._proxy_cache_size += len(body)
            return [200, mime, body,
                {'Access-Control-Allow-Origin': '*'}]
        except Exception:
            return [502, 'text/plain', b'proxy error', {}]

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        return False

    def action(self, action):
        return {}

    def destroy(self):
        self._entity_stop = True
        self._entity_event.set()
        self._home_videos_cache = None
        _api_cache.clear()
        try:
            self.p6.destroy()
        except Exception:
            pass
        try:
            self.p115.destroy()
        except Exception:
            pass
        return None

    def _fix_url(self, url):
        if not url:
            return ''
        url = str(url)
        if url.startswith('//'):
            url = 'https:' + url
        if not url.startswith('http'):
            return url
        if 'tp.spfcas.com/rhe951l4q/' in url:
            url = url.replace('tp.spfcas.com/rhe951l4q/',
                'c0.jdbstatic.com/')
        if 'jdbstatic.com/' in url and '@User-Agent=' not in url:
            url = ('%s@Referer=%s@User-Agent=%s'
                % (url, self.site_referer, self.ua))
        return url

    def _p6_eps_label(self, it, used):
        raw = str(it.get('label') or '')
        safe = ''.join(' ' if c in '$#&?=:|\\/\n\r\t' else c for c in raw)
        safe = ' '.join(safe.split())[:40]
        h = str(it.get('hash') or '')[:8]
        if not safe:
            safe = ('资源[%s]' % h) if h else '资源'
        if safe not in used:
            used.add(safe)
            return safe
        cand = ('%s [%s]' % (safe, h)) if h else safe
        if cand not in used:
            used.add(cand)
            return cand
        n = 2
        while True:
            cand2 = '%s (%d)' % (cand, n)
            if cand2 not in used:
                used.add(cand2)
                return cand2
            n += 1

    def _p6_eps(self, items):
        if not items:
            return []
        file_cache = getattr(self.p6, '_cache_pan6_file', None) or {}
        eps = []
        used = set()
        for it in items:
            label = self._p6_eps_label(it, used)
            fp = file_cache.get(str(it.get('hash') or '').lower())
            if fp:
                ident, fpath = '', _to_text(fp)
                if isinstance(fp, dict):
                    ident = _to_text(fp.get('identity'))
                    fpath = _to_text(fp.get('path')) or fpath
                if not ident and fpath:
                    try:
                        if self.p6._p6_ensure_login():
                            info = self.p6._p6_file_info(fpath)
                            if info:
                                ident = _to_text(info.get('identity'))
                                fpath = _to_text(info.get('path')) or fpath
                    except Exception:
                        pass
                eps.append('%s$%s' % (label, _pan6_pid(ident, fpath)))
            else:
                b64 = base64.b64encode(
                    str(it.get('magnet') or '').encode('utf-8')
                ).decode('ascii')
                eps.append('%s$%s%s' % (label, OFF_PREFIX_6PAN, b64))
        return eps

    def _p115_eps(self, items):
        if not items:
            return []
        file_cache = getattr(self.p115, '_cache_115_file', None) or {}
        eps = []
        used = set()
        for it in items:
            label = self._p6_eps_label(it, used)
            hl = str(it.get('hash') or '').lower()
            pc = file_cache.get(hl)
            if pc:
                # 把 pickcode -> hash 记下来，播放时才能找回 fid 触发删除
                try:
                    self.p115._115_pc_hash[str(pc)] = hl
                except Exception:
                    pass
                # 关键：把 hash 直接内嵌进播放地址（pan115f:<pc>@<hash>）。
                # 否则播放时只能靠 _115_hash_of_pc 反查，而"刚离线完、还没播过"
                # 的集数磁盘缓存里没有这条映射，反查得到空 hash，
                # _note_115_played 会直接 return，整条删除链路又被短路。
                if hl:
                    eps.append('%s$%s%s@%s'
                               % (label, PAN115_FILE_PREFIX, pc, hl))
                else:
                    eps.append('%s$%s%s' % (label, PAN115_FILE_PREFIX, pc))
            else:
                b64 = base64.b64encode(
                    str(it.get('magnet') or '').encode('utf-8')
                ).decode('ascii')
                eps.append('%s$%s%s' % (label, OFF_PREFIX_115, b64))
        return eps

    def _p6_prewarm_async(self, items):
        try:
            p6 = getattr(self, 'p6', None)
            if p6 is None or not p6.enable_offline_pan6:
                return
            if not getattr(p6, 'enable_offline_prewarm', False):
                return
            try:
                count = int(getattr(p6, 'pan6_prewarm_count', 1) or 0)
            except Exception:
                count = 1
            if count <= 0:
                return
            task_cache = getattr(p6, '_cache_pan6_task', {}) or {}
            active = 0
            for t in task_cache.values():
                if isinstance(t, dict) and t.get('state') in (
                    'submitted', 'downloading', 'resolving'):
                    active += 1
            if active >= PAN6_MAX_TRACKED:
                return
            now = time.time()
            url_cache = getattr(p6, '_cache_pan6_url', {}) or {}
            file_cache = getattr(p6, '_cache_pan6_file', {}) or {}
            last_submit = getattr(p6, '_p6_last_submit', {}) or {}
            for it in (items or [])[:count]:
                h = str(it.get('hash') or '')
                hl = h.lower()
                if not hl:
                    continue
                if url_cache.get(hl) or file_cache.get(hl):
                    continue
                t = task_cache.get(hl)
                if isinstance(t, dict) and t.get('state') in (
                    'submitted', 'downloading', 'resolving',
                    'done', 'failed'):
                    continue
                if now - last_submit.get(hl, 0) < PAN6_SUBMIT_COOLDOWN:
                    continue
                magnet = 'magnet:?xt=urn:btih:' + h
                try:
                    threading.Thread(target=p6._p6_prewarm,
                        args=(magnet,), daemon=True).start()
                except Exception:
                    return
                break
        except Exception:
            pass

    def _p115_prewarm_async(self, items):
        try:
            p115 = getattr(self, 'p115', None)
            if p115 is None or not getattr(p115, 'enable_offline_115', False):
                return
            if not getattr(p115, 'enable_offline_prewarm', False):
                return
            if not getattr(p115, 'cookie', ''):
                return
            try:
                count = int(getattr(p115, 'pan115_prewarm_count', 1) or 0)
            except Exception:
                count = 1
            if count <= 0:
                return
            task_cache = getattr(p115, '_cache_115_task', {}) or {}
            active = 0
            for t in task_cache.values():
                if isinstance(t, dict) and t.get('state') in (
                        'submitted', 'downloading', 'resolving'):
                    active += 1
            if active >= PAN115_MAX_TRACKED:
                return
            now = time.time()
            url_cache = getattr(p115, '_cache_115_url', {}) or {}
            file_cache = getattr(p115, '_cache_115_file', {}) or {}
            last_submit = getattr(p115, '_115_last_submit', {}) or {}
            for it in (items or [])[:count]:
                h = str(it.get('hash') or '')
                hl = h.lower()
                if not hl:
                    continue
                if url_cache.get(hl) or file_cache.get(hl):
                    continue
                t = task_cache.get(hl)
                if isinstance(t, dict) and t.get('state') in (
                        'submitted', 'downloading', 'resolving',
                        'done', 'failed'):
                    continue
                if now - last_submit.get(hl, 0) < PAN115_SUBMIT_COOLDOWN:
                    continue
                magnet = 'magnet:?xt=urn:btih:' + h
                try:
                    threading.Thread(target=p115._115_prewarm,
                        args=(magnet,), daemon=True).start()
                except Exception:
                    return
                break
        except Exception:
            pass

try:
    import ssl as _gy_ssl
    _GY_CTX = _gy_ssl.create_default_context()
    _GY_CTX.check_hostname = False
    _GY_CTX.verify_mode = _gy_ssl.CERT_NONE
except Exception:
    _GY_CTX = None

GY_CLIENT_ID = "aMe-8VSlkrbQXpUR"
GY_BASE = "https://api.guangyapan.com"
GY_TOKEN_URL = "https://account.guangyapan.com/v1/auth/token"
GY_CLOUD_DIR = "来自：云添加"
OFF_PREFIX_GY = "http://gyoff/"
GY_FILE_PREFIX = "gyf:"
GY_VIDEO_EXT = (".mp4", ".mkv", ".avi", ".flv", ".ts", ".mov", ".rmvb",
                ".wmv", ".m3u8", ".iso", ".webm", ".m4v")
GY_SUBMIT_COOLDOWN = 8
GY_FAILED_TTL = 60
GY_TASK_WAIT_MAX = 45
GY_RESOLVE_MAX_AGE = 600
GY_MONITOR_IDLE = 10.0
GY_MONITOR_BUSY = 3.0
GY_MONITOR_MAX_AGE = 7200
GY_BIG_VIDEO = 50 * 1024 * 1024
GY_DELAY_DELETE = 0
GY_TASK_ACTIVE_WINDOW = 600

GY_TASK_STATE = {0: "queued", 1: "downloading", 2: "done",
                 3: "failed", 4: "canceled", 5: "partial"}
GY_TASK_STATE_CN = {0: "排队中", 1: "云下载中", 2: "已完成",
                    3: "已失败", 4: "已取消", 5: "部分完成"}

def _gy_log(*a):
    try:
        print("[gy]", *a)
    except Exception:
        pass

def _gy_http(url, method="POST", body=None, headers=None, timeout=30):
    hdrs = dict(headers or {})
    hdrs.setdefault("referer", "https://www.guangyapan.com/")
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        if _GY_CTX is not None:
            with urllib.request.urlopen(req, timeout=timeout, context=_GY_CTX) as r:
                return r.getcode(), r.read().decode("utf-8", "ignore")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.getcode(), r.read().decode("utf-8", "ignore")
    except Exception as e:
        _gy_log("HTTP ERR", str(e)[:120])
        return 0, ""

def _gy_magnet_hash(magnet):
    m = re.search(r"btih:([A-Za-z0-9]{32,40})", magnet or "", re.I)
    if m:
        return m.group(1).lower()
    m = re.search(r"\|([0-9A-Fa-f]{32})\|", magnet or "")
    return m.group(1).lower() if m else ""

class PanGuangyaSpider(object):

    def __init__(self):
        self.refresh_token = GY_TOKEN
        self.access_token = ""
        self.expire_at = 0
        self.enable_offline_gy = True
        self.enable_browse_gy = True
        self.gy_timeout = 120
        self.gy_play_wait = 25
        self.gy_poll_interval = 1.5
        self.gy_save_dir = ""
        self.gy_delay_delete = GY_DELAY_DELETE
        self.gy_device = ""
        self._hist_lock = threading.Lock()
        self._lock = threading.Lock()
        self._token_lock = threading.Lock()
        self._last_refresh = 0.0
        self._cache_file = {}
        self._cache_url = {}
        self._cache_name = {}
        self._cache_task = {}
        # CDN 直链 fid( opaque ) -> 本部文件夹 fid/hash：播放器常把脚本返回的直链
        # 缓存下来下次直接点播，绕过 gyf:/gyoff: 分支导致删除链不触发（115 早已踩过
        # 同样的坑，见 note_from_cdn_url）。生成直链时记下映射，回来时反查补触发。
        self._cache_cdn = {}
        self._cache_dir = ("", 0.0)
        self._last_submit = {}
        self._pending = set()
        self._offline_lock = threading.RLock()
        self._monitor_thread = None
        self._monitor_stop = False
        self._monitor_lock = threading.Lock()
        self.enable_offline_monitor = True

    def getName(self):
        return "光鸭盘"

    def getDependence(self):
        return []

    def init(self, extend=""):
        try:
            if isinstance(extend, str) and extend.strip().startswith("{"):
                extend = json.loads(extend)
        except Exception:
            extend = {}
        if not isinstance(extend, dict):
            extend = {}
        gy = extend.get("guangya") if isinstance(extend.get("guangya"), dict) else {}
        self.refresh_token = (
            _to_text(extend.get("guangyaToken") or extend.get("gy_token")
                     or gy.get("refresh_token") or gy.get("token"))
            or os.environ.get("GUANGYA_REFRESH_TOKEN") or GY_TOKEN)
        self.gy_save_dir = _to_text(
            extend.get("gySaveDir") or extend.get("gy_save_dir")
            or gy.get("saveDir"))
        if "enableOfflineGuangya" in extend:
            self.enable_offline_gy = bool(extend["enableOfflineGuangya"])
        if "enableBrowseGuangya" in extend:
            self.enable_browse_gy = bool(extend["enableBrowseGuangya"])
        if "gyTimeout" in extend:
            try:
                self.gy_timeout = max(10, min(600, int(extend["gyTimeout"])))
            except Exception:
                pass
        self.gy_device = _to_text(extend.get("gyDevice")
                                  or extend.get("gy_device"))
        if "gyDelayDelete" in extend:
            try:
                self.gy_delay_delete = max(0, min(86400, int(extend["gyDelayDelete"])))
            except Exception:
                pass
        if "gyPlayWait" in extend:
            try:
                self.gy_play_wait = max(0, min(120, int(extend["gyPlayWait"])))
            except Exception:
                pass

    def _refresh(self, force=False):
        with self._token_lock:
            now = time.time()
            if not force and self.access_token and now < self.expire_at - 300:
                return self.access_token
            if not self.refresh_token:
                return ""
            st, txt = _gy_http(GY_TOKEN_URL, "POST", {
                "client_id": GY_CLIENT_ID,
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
            }, timeout=25)
            try:
                d = json.loads(txt)
            except Exception:
                return ""
            at = d.get("access_token") or ""
            if not at:
                _gy_log("刷新token失败", st, txt[:160])
                return ""
            self.access_token = at
            self.expire_at = now + int(d.get("expires_in") or 7200)
            return at

    def post(self, path, body, timeout=30):
        at = self._refresh()
        if not at:
            return {"code": 401, "msg": "光鸭token无效"}
        hdrs = {"Authorization": "Bearer " + at}
        st, txt = _gy_http(GY_BASE + path, "POST", body, hdrs, timeout)
        try:
            d = json.loads(txt)
        except Exception:
            return {"code": -1, "msg": "响应解析失败"}
        if d.get("code") in (401, 10001, 117) or st == 401:
            at = self._refresh(force=True)
            if at:
                st, txt = _gy_http(GY_BASE + path, "POST", body,
                                   {"Authorization": "Bearer " + at}, timeout)
                try:
                    d = json.loads(txt)
                except Exception:
                    pass
        return d

    def _children(self, parent_id):
        d = self.post("/userres/v1/file/get_file_list", {
            "pageSize": 999, "orderBy": 3, "sortType": 1,
            "parentId": parent_id, "page": 0})
        return (d.get("data") or {}).get("list", []) or []

    # ---------- 目录浏览（浏览自己光鸭网盘） ----------
    def browse_available(self):
        return bool(self.enable_browse_gy and _to_text(self.refresh_token))

    def _gy_browse_items(self, parent_id=""):
        """列一层光鸭目录，返回 (dirs, files)；根目录的 parentId 是空串。"""
        dirs, files = [], []
        seen = set()
        try:
            children = self._children(parent_id)
        except Exception:
            return dirs, files
        for f in children:
            if not isinstance(f, dict):
                continue
            fid = _to_text(f.get("fileId"))
            name = _to_text(f.get("fileName"))
            if not fid or not name or fid in seen:
                continue
            seen.add(fid)
            size = int(f.get("fileSize") or f.get("size") or 0)
            ext = _to_text(f.get("ext"))
            # 与 _list_dir_files 同一套目录判断：resType=2，或既无扩展名又无体积
            if str(f.get("resType")) == "2" or (not ext and not size):
                dirs.append({"fid": fid, "name": name, "size": 0})
                continue
            mime = _to_text(f.get("mimeType") or f.get("mineType"))
            if not self._is_video_file({"name": name, "size": size,
                                        "mime": mime}):
                continue
            files.append({"fid": fid, "name": name, "size": size})
        dirs.sort(key=lambda x: x["name"])
        files.sort(key=lambda x: x["name"])
        return dirs, files

    def _gy_browse_page(self, parent_id="", page=1, size=100):
        page = max(1, _safe_int(page, 1))
        dirs, files = self._gy_browse_items(parent_id)
        out = []
        for d in dirs:
            out.append({
                "vod_id": GY_DIR_PREFIX + d["fid"],
                "vod_name": d["name"], "vod_pic": FOLDER_PIC,
                "vod_remarks": "目录", "vod_tag": "folder", "ratio": 1.33,
            })
        for f in files:
            self._cache_name[f["fid"]] = f["name"]
            out.append({
                "vod_id": GY_BFILE_PREFIX + f["fid"],
                "vod_name": f["name"], "vod_pic": VIDEO_PIC,
                "vod_remarks": _format_size(f["size"]), "ratio": 1.33,
            })
        total = len(out)
        start = (page - 1) * size
        pagecount = max(1, (total + size - 1) // size)
        return {"list": out[start:start + size], "page": page,
                "pagecount": pagecount, "limit": size, "total": total}

    def homeContent(self, filter=None):
        if not self.browse_available():
            return {"class": [], "filters": {}}
        return {"class": [{"type_id": GY_DIR_PREFIX, "type_name": "我的文件"}],
                "filters": {}}

    def categoryContent(self, tid, pg=1, filter=None, extend=None):
        t = _to_text(tid)
        if not t.startswith(GY_DIR_PREFIX) or not self.browse_available():
            return {"list": [], "page": 1, "pagecount": 1, "limit": 100,
                    "total": 0}
        parent = t[len(GY_DIR_PREFIX):].strip()
        try:
            return self._gy_browse_page(parent, pg)
        except Exception:
            return {"list": [], "page": max(1, _safe_int(pg, 1)),
                    "pagecount": 1, "limit": 100, "total": 0}

    def detailContent(self, ids):
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids \
            else str(ids or "")
        if vid.startswith(GY_BFILE_PREFIX):
            fid = vid[len(GY_BFILE_PREFIX):].strip()
            name = self._cache_name.get(fid) or "光鸭文件"
            return {"list": [{
                "vod_id": vid, "vod_name": name, "vod_pic": VIDEO_PIC,
                "vod_content": "光鸭盘文件",
                "vod_play_from": "光鸭盘",
                "vod_play_url": "%s$%s" % (_ep_name(name), vid),
            }]}
        if vid.startswith(GY_DIR_PREFIX):
            parent = vid[len(GY_DIR_PREFIX):].strip()
            eps = []
            try:
                dirs, files = self._gy_browse_items(parent)
                for f in files:
                    eps.append("%s$%s%s" % (_ep_name(f["name"]), GY_BFILE_PREFIX,
                                            f["fid"]))
                    self._cache_name[f["fid"]] = f["name"]
                if not files and len(dirs) == 1:
                    dirs2, files2 = self._gy_browse_items(dirs[0]["fid"])
                    for f in files2:
                        eps.append("%s$%s%s" % (_ep_name(f["name"]), GY_BFILE_PREFIX,
                                                f["fid"]))
                        self._cache_name[f["fid"]] = f["name"]
                    for d in dirs2:
                        eps.append("%s$%s%s" % (_ep_name(d["name"], "目录"),
                                                GY_DIR_PREFIX, d["fid"]))
            except Exception:
                pass
            return {"list": [{
                "vod_id": vid, "vod_name": "光鸭盘", "vod_pic": FOLDER_PIC,
                "vod_content": "光鸭盘目录",
                "vod_play_from": "光鸭盘" if eps else "",
                "vod_play_url": "#".join(eps),
            }]}
        return {"list": []}

    def _cloud_dir(self, force=False):
        if self.gy_save_dir:
            return self.gy_save_dir
        now = time.time()
        fid, exp = self._cache_dir
        if fid and not force and now < exp:
            return fid
        try:
            for f in self._children(""):
                if _to_text(f.get("fileName")) == GY_CLOUD_DIR:
                    fid = _to_text(f.get("fileId"))
                    break
        except Exception:
            return self._cache_dir[0]
        if fid:
            self._cache_dir = (fid, now + 1800)
        return fid or self._cache_dir[0]

    def _tasks(self, task_ids=None, pages=4, page_size=100):
        if task_ids:
            ids = [str(x) for x in task_ids if x]
            if not ids:
                return []
            d = self.post("/cloudcollection/v1/list_task",
                          {"taskIds": ids}, timeout=25)
            return (d.get("data") or {}).get("list") or []
        out, cur = [], ""
        for _ in range(max(1, pages)):
            body = {"pageSize": page_size}
            if cur:
                body["cursor"] = cur
            d = self.post("/cloudcollection/v1/list_task", body, timeout=25)
            data = d.get("data") or {}
            lst = data.get("list") or []
            out.extend(lst)
            cur = _to_text(data.get("cursor"))
            if not lst or not cur or not data.get("hasMore"):
                break
        return out

    @staticmethod
    def _task_hash(t):
        return _gy_magnet_hash(_to_text((t or {}).get("res")))

    @staticmethod
    def _task_state(t):
        if not isinstance(t, dict):
            return "none"
        if t.get("fileDeleted"):
            return "deleted"
        return GY_TASK_STATE.get(_safe_int(t.get("status"), -1), "unknown")

    def _find_task(self, h, fresh=False):
        # fresh=True 时跳过 _cache_task 里的旧 taskId，直接按 hash 实时查当前
        # 最新任务（对应 115 _find_task_safe(h, ttl=0) 强制穿透缓存）。
        # 重复添加相同片子时，缓存里的旧 taskId 会指向已被删除的旧文件夹，
        # 拿到旧 fid 就会 cur==last 于是一部都不删。
        if not h:
            return None
        tid = ""
        if not fresh:
            t = self._cache_task.get(h)
            if isinstance(t, dict):
                tid = _to_text(t.get("taskId"))
        if tid:
            for x in self._tasks(task_ids=[tid]):
                if _to_text(x.get("taskId")) == tid and not x.get("fileDeleted"):
                    return x
        hits = [x for x in self._tasks() if self._task_hash(x) == h]
        if not hits:
            return None
        alive = [x for x in hits if not x.get("fileDeleted")]
        cand = alive or hits
        cand.sort(key=lambda x: _safe_int(x.get("createTime"), 0), reverse=True)
        for x in cand:
            if _safe_int(x.get("status"), -1) in (2, 5, 0, 1):
                return x
        return cand[0]

    def _task_files(self, t):
        fid = _to_text((t or {}).get("fileId"))
        if not fid:
            return [], ""
        if not t.get("isDir"):
            nm = _to_text(t.get("fileName"))
            return ([{"fid": fid, "name": nm,
                      "size": _safe_int(t.get("totalSize"), 0),
                      "mime": "", "ext": os.path.splitext(nm)[1].lower()}], fid)
        try:
            return self._list_dir_files(fid), fid
        except Exception:
            return [], fid

    def _task_videos(self, t):
        files, fid = self._task_files(t)
        videos = [f for f in files if self._is_video_file(f)]
        videos.sort(key=lambda x: int(x.get("size") or 0), reverse=True)
        return fid, videos, files

    def _resolve(self, link):
        d = self.post("/cloudcollection/v1/resolve_res", {"url": link}, timeout=45)
        if d.get("code") not in (None, 0, 200):
            return None
        data = d.get("data") or {}
        rt = data.get("resType")
        name, idx, expected = "", [], 1
        if rt == 1:
            subs = (data.get("btResInfo") or {}).get("subfiles") or []
            name = (data.get("btResInfo") or {}).get("fileName") or ""
            idx = []
            for s in subs:
                fi = s.get("fileIndex")
                idx.append(int(fi) if fi is not None else 0)
            expected = max(1, len(subs))
        elif rt == 3:
            name = (data.get("emuleResInfo") or {}).get("fileName") or ""
        else:
            return None
        return {"name": name, "indexes": idx, "expected": expected, "link": link}

    def _create_task(self, resolved, parent_id):
        d = self.post("/cloudcollection/v1/create_task", {
            "fileIndexes": resolved["indexes"],
            "url": resolved["link"],
            "parentId": parent_id,
            "newName": resolved["name"],
        }, timeout=45)
        tid = (d.get("data") or {}).get("taskId") or ""
        if not tid:
            _gy_log("创建云下载任务失败", str(d)[:200])
        return _to_text(tid)

    def _list_dir_files(self, parent_id, depth=0, max_depth=6):
        out = []
        if depth > max_depth:
            return out
        try:
            children = self._children(parent_id)
        except Exception:
            return out
        for f in children:
            nm = _to_text(f.get("fileName"))
            fid = _to_text(f.get("fileId"))
            res_type = str(f.get("resType"))
            ext = _to_text(f.get("ext"))
            size = int(f.get("fileSize") or f.get("size") or 0)
            is_dir = (res_type == "2" or (not ext and not size))
            if is_dir:
                out.extend(self._list_dir_files(fid, depth + 1, max_depth))
            else:
                mime = _to_text(f.get("mimeType") or f.get("mineType"))
                out.append({
                    "fid": fid, "name": nm, "size": size,
                    "mime": mime, "ext": ext,
                })
        return out

    @staticmethod
    def _is_video_file(f):
        nm = (f.get("name") or "").lower()
        mime = (f.get("mime") or "").lower()
        size = int(f.get("size") or 0)
        return ("video" in mime or nm.endswith(GY_VIDEO_EXT)
                or size > 5 * 1024 * 1024)

    def _open_url(self, fid, readonly=False):
        hit = self._cache_url.get(fid)
        if hit and time.time() < hit[1]:
            if not readonly:
                self._note_cdn_link(hit[0], fid)
            return hit[0]
        d = self.post("/userres/v1/get_res_download_url", {"fileId": fid})
        url = (d.get("data") or {}).get("signedURL") or ""
        if url:
            self._cache_url[fid] = (url, time.time() + 1200)
            if not readonly:
                self._note_cdn_link(url, fid)
        return url

    def _result(self, url, msg=""):
        r = {"parse": 0, "jx": 0, "url": url or "",
             "header": {"User-Agent": "Mozilla/5.0", "Referer": "https://www.guangyapan.com/"}}
        if msg:
            r["msg"] = msg
        return r

    def _hist_tag(self):
        if self.gy_device:
            return re.sub(r"[^0-9A-Za-z_-]", "", self.gy_device)[:16] or "dev"
        try:
            import socket as _sk
            return hashlib.md5(_sk.gethostname().encode("utf-8")).hexdigest()[:8]
        except Exception:
            return "dev"

    def _hist_path(self):
        try:
            return os.path.join(tempfile.gettempdir(),
                                ".niucav_gy_hist_%s.json" % self._hist_tag())
        except Exception:
            return ""

    def _load_state(self):
        p = self._hist_path()
        if not p:
            return {}
        try:
            with open(p, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _save_state(self, st):
        p = self._hist_path()
        if not p:
            return
        try:
            with open(p, "w", encoding="utf-8") as fp:
                json.dump(st, fp)
        except Exception:
            pass

    # ---------- CDN 直链 -> 文件夹 fid 映射（照抄 115 note_from_cdn_url 的思路） ----------
    def _gy_cdn_path(self):
        try:
            return os.path.join(tempfile.gettempdir(),
                                ".niucav_gy_cdn_%s.json" % self._hist_tag())
        except Exception:
            return ""

    def _gy_cdn_load(self):
        p = self._gy_cdn_path()
        if not p:
            return {}
        try:
            with open(p, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _gy_cdn_save(self, data):
        p = self._gy_cdn_path()
        if not p:
            return
        try:
            with open(p, "w", encoding="utf-8") as fp:
                json.dump(data, fp)
        except Exception:
            pass

    def _gy_cdn_get(self, fid):
        fid = _to_text(fid)
        if not fid:
            return None
        rec = self._cache_cdn.get(fid)
        if rec:
            return rec
        rec = self._gy_cdn_load().get(fid)
        if isinstance(rec, dict):
            self._cache_cdn[fid] = rec
            return rec
        return None

    def _gy_cdn_put(self, fid, rec):
        fid = _to_text(fid)
        if not fid or not isinstance(rec, dict):
            return
        self._cache_cdn[fid] = rec
        try:
            data = self._gy_cdn_load()
            data[fid] = rec
            if len(data) > 200:
                data = dict(sorted(
                    data.items(),
                    key=lambda kv: _safe_int((kv[1] or {}).get("ts"), 0),
                    reverse=True)[:200])
            self._gy_cdn_save(data)
        except Exception:
            pass

    @staticmethod
    def _gy_fid_of_cdn_url(url):
        """从光鸭 CDN 直链里抠出 fid。
        直链形如 https://sh03-httpdown.guangyacdn.com/download/?fid=<opaque>&...&f=<size>
        播放器常把解析好的直链缓存进播放列表，下次点播直接拿这条 http 地址，
        不再回脚本 → 删除链永远不触发。"""
        u = _to_text(url)
        if not u or "guangyacdn.com" not in u:
            return ""
        try:
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(u).query)
            return _to_text((q.get("fid") or [""])[0])
        except Exception:
            return ""

    def _note_cdn_link(self, url, numeric_fid, folder_fid="", h=""):
        """生成直链时记下 opaque fid -> 本部文件夹 fid/hash。"""
        try:
            opaque = self._gy_fid_of_cdn_url(url)
            if not opaque:
                return
            folder = _to_text(folder_fid)
            hh = _to_text(h)
            # 调用方没给 folder/h 时，从内存缓存反查（同进程内 _play_task 会补传）
            if not folder or not hh:
                for k, v in list(self._cache_file.items()):
                    if isinstance(v, dict) and \
                            _to_text(v.get("fid")) == _to_text(numeric_fid):
                        hh = hh or _to_text(k)
                        t = self._cache_task.get(k)
                        if isinstance(t, dict):
                            folder = folder or _to_text(t.get("fid"))
                        break
            self._gy_cdn_put(opaque, {"file": _to_text(numeric_fid),
                                      "folder": folder, "h": hh,
                                      "ts": int(time.time())})
        except Exception:
            pass

    def _gy_find_by_size(self, size):
        """兜底：按直链里的 f=<体积> 在云添加目录反查所属文件夹（跨进程且无映射时）。"""
        try:
            size = int(size)
            if size <= 0:
                return None
            parent = self._cloud_dir()
            if not parent:
                return None
            for f in self._children(parent):
                ffid = _to_text(f.get("fileId"))
                if not ffid:
                    continue
                for vf in self._list_dir_files(ffid):
                    if int(vf.get("size") or 0) == size:
                        return {"folder": ffid, "h": "", "file": vf.get("fid", "")}
        except Exception:
            pass
        return None

    def note_from_cdn_url(self, url):
        """播放器拿缓存的光鸭直链回来点播时，补触发删除链（与 115 同名方法对齐）。
        返回 True 表示成功记下本集并触发了删上一部。"""
        try:
            opaque = self._gy_fid_of_cdn_url(url)
            if not opaque:
                return False
            # 浏览自己网盘的文件：不参与清理链
            if _browse_guard_has("gy", opaque):
                return False
            rec = self._gy_cdn_get(opaque)
            if not rec:
                # 没映射（例如老进程生成的直链）：按体积反查一次
                from urllib.parse import urlparse, parse_qs
                size = _to_text((parse_qs(urlparse(url).query).get("f") or [""])[0])
                if size:
                    rec = self._gy_find_by_size(size)
                    if rec:
                        self._gy_cdn_put(opaque, dict(rec, ts=int(time.time())))
            if not rec:
                return False
            folder = _to_text(rec.get("folder"))
            hh = _to_text(rec.get("h"))
            if not folder and not hh:
                return False
            # 走统一入口：按 hash 实时查当前任务取真实文件夹 fid，
            # 避免静态映射里的旧 folder 与 last 相同导致 cur==last 不删。
            self._note_gy_played(hh, folder)
            return True
        except Exception:
            return False

    def _note_gy_played(self, h="", fallback_fid="", name=""):
        """记住本次播放所属文件夹的真实 fid 并排删上一部——完整照抄 115 的
        _note_115_played：所有播放路径（正常播放/缓存命中/CDN 直链回调）统一
        从这里走，按 hash 实时查【当前最新任务】取 file_id（整个文件夹一起删），
        而不是按 hash 读 _cache_file/_cache_task 里的旧 fid。
        重复视频 hash 相同就拿到旧 fid、cur==last 于是一部都不删——这正是 115
        注释里记录、并已修复的坑；光鸭原来没有这一步，这里补齐。

        取 fid 的优先级（与 115 一致）：
          ① 按 hash 实时查当前最新任务，从任务对象直接取 fileId（整部一起删）；
          ② 查不到再用调用方传进来的实时 fid（如 CDN 映射/体积反查结果）；
          ③ 最后退回本地缓存（仅兜底）。"""
        h = _to_text(h).lower()
        if not h:
            if fallback_fid:
                self._remember(fallback_fid, "")
            return
        cur = ""
        nm = _to_text(name)
        # ① 按 hash 实时查当前最新任务（穿透缓存），取文件夹 fileId
        try:
            task = self._find_task(h, fresh=True)
            if isinstance(task, dict):
                cur = _to_text(task.get("fileId"))
                nm = nm or _to_text(task.get("fileName"))
        except Exception:
            cur = ""
        # ② 查不到用调用方传进来的实时 fid
        if not cur:
            cur = _to_text(fallback_fid)
        # ③ 最后退回本地缓存（旧行为，仅兜底）
        if not cur:
            t0 = self._cache_task.get(h)
            if isinstance(t0, dict):
                cur = _to_text(t0.get("fid"))
        if not cur:
            cf = self._cache_file.get(h)
            if isinstance(cf, dict):
                cur = _to_text(cf.get("fid"))
        if not cur:
            return
        self._remember(cur, h)

    def _remember(self, fid, h=""):
        cur = _to_text(fid)
        if not cur:
            return
        delay = max(0, _safe_int(getattr(self, "gy_delay_delete",
                                         GY_DELAY_DELETE), GY_DELAY_DELETE))
        try:
            with self._hist_lock:
                st = self._load_state()
                pending = [x for x in (st.get("pending") or [])
                           if isinstance(x, dict)
                           and _to_text(x.get("fid")) not in ("", cur)]
                last = _to_text(st.get("last"))
                if last and last != cur and \
                        not any(_to_text(x.get("fid")) == last for x in pending):
                    pending.append({"fid": last,
                                    "h": _to_text(st.get("last_h")),
                                    "due": int(time.time()) + delay})
                self._save_state({"last": cur,
                                  "last_h": _to_text(h),
                                  "pending": pending[:10]})
        except Exception:
            pass
        # 换片即删：默认 delay=0，播下一部就把上一部同步删掉，
        # 不再指望在短进程里活不到的后台线程。
        self._flush(force=delay <= 0)
        if delay > 0:
            try:
                threading.Thread(target=self._flush_later,
                                 args=(delay,), daemon=True).start()
            except Exception:
                pass

    def _flush_later(self, delay):
        try:
            time.sleep(delay + 1)
        except Exception:
            return
        self._flush()

    def _flush(self, force=False):
        due = []
        try:
            with self._hist_lock:
                st = self._load_state()
                pending = [x for x in (st.get("pending") or [])
                           if isinstance(x, dict)]
                now = time.time()

                def _expired(x):
                    return force or _safe_int(x.get("due")) <= now

                due = [x for x in pending if _expired(x)]
                if due:
                    _due_ids = {id(y) for y in due}
                    st["pending"] = [x for x in pending
                                     if id(x) not in _due_ids]
                    self._save_state(st)
        except Exception:
            return 0
        n, done, retry = 0, set(), []
        for x in due:
            fid = _to_text(x.get("fid"))
            if not fid or fid in done:
                continue
            done.add(fid)
            try:
                self.post("/userres/v1/file/delete_file",
                          {"fileIds": [fid]}, timeout=30)
            except Exception:
                # 删除失败别直接丢，30 秒后重试，最多 3 次
                att = _safe_int(x.get("att"), 0) + 1
                if att < 3:
                    x["att"] = att
                    x["due"] = int(time.time()) + 30
                    retry.append(x)
                continue
            n += 1
            h = _to_text(x.get("h"))
            if h:
                self._cache_file.pop(h, None)
                self._cache_task.pop(h, None)
        if retry:
            try:
                with self._hist_lock:
                    st2 = self._load_state()
                    pend = [y for y in (st2.get("pending") or [])
                            if isinstance(y, dict)]
                    known = {_to_text(y.get("fid")) for y in pend}
                    for x2 in retry:
                        if _to_text(x2.get("fid")) not in known:
                            pend.append(x2)
                    st2["pending"] = pend[:10]
                    self._save_state(st2)
            except Exception:
                pass
        if n:
            _gy_log("删除上一部", n, "个")
        return n

    def _play_task(self, h, t):
        if not isinstance(t, dict):
            return None
        fid, videos, files = self._task_videos(t)
        if not videos:
            return None
        self._cache_file["list:" + h] = videos
        for pick in videos:
            url = self._open_url(pick.get("fid"))
            if url:
                self._cache_file[h] = pick
                self._cache_task[h] = {"state": "done", "ts": time.time(),
                                       "taskId": _to_text(t.get("taskId")),
                                       "fid": fid}
                # 缓存已就绪，补全 opaque fid -> 本部文件夹 fid 的映射，
                # 播放器下次直接拿缓存直链点播时才能补触发删除。
                self._note_cdn_link(url, pick.get("fid"), fid, h)
                try:
                    self._note_gy_played(h, fid)
                except Exception:
                    pass
                return self._result(url)
        return None

    def submit_and_play(self, magnet, want_index=0, wait=None):
        h = _gy_magnet_hash(magnet)
        if not h:
            return self._result("", "无法从磁力解析 hash")
        wait = self.gy_play_wait if wait is None else wait

        if self.enable_offline_monitor:
            self._gy_start_monitor()

        cached = self._cache_file.get(h)
        if cached:
            url = self._open_url(cached.get("fid"))
            if url:
                try:
                    # 走统一入口：按 hash 实时查当前任务取真实文件夹 fid，
                    # 绝不再用 _cache_file[h]/_cache_task[h] 里的旧 fid，
                    # 否则重复片子 hash 相同拿到旧 fid、cur==last 一部都不删。
                    _t1 = self._cache_task.get(h)
                    _tfid = _to_text((_t1 or {}).get("fid")) \
                        if isinstance(_t1, dict) else ""
                    self._note_gy_played(h, _tfid or cached.get("fid"))
                except Exception:
                    pass
                return self._result(url)
            self._cache_file.pop(h, None)

        t0 = self._cache_task.get(h)
        if isinstance(t0, dict) and t0.get("state") == "failed" \
                and time.time() - t0.get("ts", 0) < GY_FAILED_TTL:
            return self._result("", "光鸭云下载失败: %s" % (t0.get("msg") or "稍后重试"))

        task = self._find_task(h)
        state = self._task_state(task)
        tid = _to_text((task or {}).get("taskId"))

        if state in ("done", "partial"):
            r = self._play_task(h, task)
            if r:
                return r
            if state == "done":
                return self._result("", "光鸭云下载已完成，但取直链失败，请稍后重试")
            return self._result("", "光鸭云下载部分完成，暂未找到可播放的视频，稍后再试")
        elif state in ("queued", "downloading"):
            prog = _safe_int((task or {}).get("progress"), 0)
            self._cache_task[h] = {"state": "downloading", "ts": time.time(),
                                   "taskId": tid}
            if wait > 0:
                r = self._gy_wait_task(h, tid, timeout=wait)
                if r:
                    return r
                t1 = self._cache_task.get(h)
                if isinstance(t1, dict) and t1.get("state") == "failed":
                    return self._result("", "光鸭云下载失败: %s"
                                             % (t1.get("msg") or "稍后重试"))
            label = GY_TASK_STATE_CN.get(_safe_int((task or {}).get("status"), 0), "云下载中")
            if prog:
                return self._result("", "光鸭%s %d%%，稍后再点一次即可播放" % (label, prog))
            return self._result("", "光鸭%s，稍后再点一次即可播放" % label)
        elif state == "failed":
            msg = GY_TASK_STATE_CN.get(3, "已失败")
            self._cache_task[h] = {"state": "failed", "ts": time.time(),
                                   "msg": msg, "taskId": tid}
            return self._result("", "光鸭云下载失败（%s），%d 秒后可重新提交"
                                     % (msg, GY_FAILED_TTL))

        now = time.time()
        if now - self._last_submit.get(h, 0) < GY_SUBMIT_COOLDOWN:
            return self._result("", "刚提交过光鸭云下载，请稍后再点一次")

        with self._offline_lock:
            inflight = h in self._pending
            if not inflight:
                self._pending.add(h)
        if inflight:
            if wait > 0:
                r = self._gy_wait_task(h, "", timeout=wait)
                if r:
                    return r
            return self._result("", "光鸭云下载正在提交中，稍后再点一次")

        try:
            resolved = self._resolve(magnet)
            if not resolved:
                self._cache_task[h] = {"state": "failed", "ts": time.time(),
                                       "msg": "磁力无法解析"}
                return self._result("", "光鸭无法解析该磁力（资源不存在或格式不支持）")
            parent = self._cloud_dir()
            tid = self._create_task(resolved, parent)
            self._last_submit[h] = now
            self._cache_task[h] = {"state": "submitted", "ts": now,
                                   "taskId": tid}
            _gy_log("已提交云下载", h[:10], "taskId=", tid,
                    "expected=", resolved.get("expected"), "dir=", parent)
        except Exception as e:
            self._cache_task[h] = {"state": "failed", "ts": time.time(),
                                   "msg": str(e)[:60]}
            return self._result("", "提交光鸭云下载失败: %s" % str(e)[:80])
        finally:
            with self._offline_lock:
                self._pending.discard(h)

        if wait > 0:
            r = self._gy_wait_task(h, tid, timeout=wait)
            if r:
                return r
            t1 = self._cache_task.get(h)
            if isinstance(t1, dict) and t1.get("state") == "failed":
                return self._result("", "光鸭云下载失败: %s"
                                         % (t1.get("msg") or "稍后重试"))
        return self._result("", "已提交光鸭云下载，稍后再点一次即可播放")

    def _gy_wait_task(self, h, tid, timeout=None):
        budget = self.gy_timeout if timeout is None else max(0, int(timeout))
        deadline = time.time() + budget
        while True:
            task = None
            if tid:
                for x in self._tasks(task_ids=[tid]):
                    if _to_text(x.get("taskId")) == _to_text(tid):
                        task = x
                        break
            if task is None:
                task = self._find_task(h)
            state = self._task_state(task)
            if state in ("done", "partial"):
                r = self._play_task(h, task)
                if r:
                    return r
                if state == "done":
                    return None
            elif state in ("failed", "canceled", "deleted"):
                self._cache_task[h] = {"state": "failed", "ts": time.time(),
                                       "msg": GY_TASK_STATE_CN.get(
                                           _safe_int((task or {}).get("status"), 3), "任务异常"),
                                       "taskId": _to_text((task or {}).get("taskId"))}
                return None
            if time.time() >= deadline:
                return None
            time.sleep(self.gy_poll_interval)

    def _gy_start_monitor(self):
        if not self.enable_offline_monitor:
            return
        with self._monitor_lock:
            th = self._monitor_thread
            if th is not None and th.is_alive():
                return
            self._monitor_stop = False
            th = threading.Thread(target=self._gy_monitor_loop,
                name="gy-cloud-monitor", daemon=True)
            self._monitor_thread = th
            th.start()

    def _gy_monitor_loop(self):
        while not self._monitor_stop:
            try:
                self._gy_monitor_tick()
            except Exception:
                pass
            time.sleep(self._gy_monitor_interval())

    def _gy_monitor_interval(self):
        now = time.time()
        for t in self._cache_task.values():
            if not isinstance(t, dict):
                continue
            if t.get("state") not in ("submitted", "downloading", "resolving"):
                continue
            if now - t.get("ts", 0) < 60:
                return GY_MONITOR_BUSY
        return GY_MONITOR_IDLE

    def _gy_monitor_tick(self):
        now = time.time()
        todo = []
        for h, t in list(self._cache_task.items()):
            if not isinstance(t, dict):
                continue
            if t.get("state") not in ("submitted", "downloading", "resolving"):
                continue
            if now - t.get("ts", 0) > GY_MONITOR_MAX_AGE:
                self._cache_task.pop(h, None)
                continue
            todo.append((h, t))
        if not todo:
            return
        ids = [_to_text(t.get("taskId")) for _, t in todo if t.get("taskId")]
        by_id = {}
        if ids:
            for x in self._tasks(task_ids=ids):
                by_id[_to_text(x.get("taskId"))] = x
        for h, t in todo:
            try:
                task = by_id.get(_to_text(t.get("taskId")))
                if task is None:
                    task = self._find_task(h)
                state = self._task_state(task)
                if state in ("done", "partial"):
                    if self._play_task(h, task):
                        continue
                    self._cache_task[h] = {"ts": t.get("ts", now),
                        "state": "resolving",
                        "taskId": _to_text((task or {}).get("taskId"))}
                elif state in ("failed", "canceled", "deleted"):
                    self._cache_task[h] = {"ts": now, "state": "failed",
                        "msg": GY_TASK_STATE_CN.get(
                            _safe_int((task or {}).get("status"), 3), "任务异常"),
                        "taskId": _to_text((task or {}).get("taskId"))}
                elif state in ("queued", "downloading"):
                    self._cache_task[h] = {"ts": t.get("ts", now),
                        "state": "downloading",
                        "taskId": _to_text((task or {}).get("taskId"))}
                elif now - t.get("ts", 0) > GY_TASK_WAIT_MAX:
                    self._cache_task[h] = {"ts": now, "state": "failed",
                        "msg": "任务未创建"}
            except Exception:
                continue

    def _try_collect(self, h, wait, fid=None, expected=0):
        return self._gy_wait_task(h, "", timeout=wait)

    def _ensure_dir(self, hash_hint=""):
        return self._cloud_dir()

    def play_file(self, fid, readonly=False):
        url = self._open_url(fid, readonly=readonly)
        if readonly:
            # 标记为"浏览来源"，直链回来时不再触发删除链
            _browse_guard_add("gy", fid, self._gy_fid_of_cdn_url(url))
        return self._result(url, "" if url else "光鸭取直链失败，请稍后重试")

    def cached_episodes(self, magnet):
        h = _gy_magnet_hash(magnet)
        if not h:
            return []
        return list(self._cache_file.get("list:" + h) or [])

    def destroy(self):
        self._monitor_stop = True
        self._cache_url.clear()
        self._cache_file.clear()
        self._cache_task.clear()
        self._last_submit.clear()
        self._pending.clear()
        self._cache_dir = ("", 0.0)

try:
    _Spider = Spider

    _orig_init = _Spider.__init__
    def _gy_init(self, *a, **k):
        _orig_init(self, *a, **k)
        try:
            self.pgy = PanGuangyaSpider()
        except Exception:
            self.pgy = None
    _Spider.__init__ = _gy_init

    _orig_spinit = _Spider.init
    def _gy_spinit(self, extend="", *a, **k):
        try:
            r = _orig_spinit(self, extend, *a, **k)
        except Exception:
            r = None
        try:
            if getattr(self, "pgy", None) is not None:
                self.pgy.init(extend)
        except Exception:
            pass
        return r
    _Spider.init = _gy_spinit

    _orig_attach = _Spider._attach_pans
    def _gy_attach(self, vod):
        try:
            _orig_attach(self, vod)
        except Exception:
            pass
        pgy = getattr(self, "pgy", None)
        if pgy is None or not getattr(pgy, "enable_offline_gy", False):
            return
        play_url = vod.get("vod_play_url") or ""
        magnets = pick_magnets(str(play_url).replace("$$$", "\n"))
        items, seen = [], set()
        for mg in magnets:
            h = _gy_magnet_hash(mg)
            if not h or h in seen:
                continue
            seen.add(h)
            items.append({"label": "磁力[%s]" % h[:8], "hash": h, "magnet": mg})
        if not items:
            return
        try:
            eps = self._pgy_eps(items)
        except Exception:
            eps = []
        if not eps:
            return
        froms = [x for x in (vod.get("vod_play_from") or "").split("$$$") if x]
        urls = [x for x in (vod.get("vod_play_url") or "").split("$$$") if x]
        pos = len(froms)
        for i, x in enumerate(froms):
            if "115" in x:
                pos = i + 1
                break
        froms.insert(pos, "光鸭盘")
        urls.insert(pos, "#".join(eps))
        vod["vod_play_from"] = "$$$".join(froms)
        vod["vod_play_url"] = "$$$".join(urls)

    _Spider._attach_pans = _gy_attach

    def _pgy_eps(self, items):
        pgy = getattr(self, "pgy", None)
        if pgy is None or not items:
            return []
        eps, used = [], set()
        for it in items:
            h = str(it.get("hash") or "")
            label = "磁力[%s]" % h[:8]
            n = 2
            while label in used:
                label = "磁力[%s](%d)" % (h[:8], n)
                n += 1
            used.add(label)
            b64 = base64.b64encode(
                str(it.get("magnet") or "").encode("utf-8")).decode("ascii")
            eps.append("%s$%s%s" % (label, OFF_PREFIX_GY, b64))
        return eps
    _Spider._pgy_eps = _pgy_eps

    _orig_player = _Spider.playerContent
    def _gy_player(self, flag, ids, vipFlags=None):
        pid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids else str(ids or "")
        if pid.startswith(OFF_PREFIX_GY):
            b64 = pid[len(OFF_PREFIX_GY):].strip()
            try:
                magnet = base64.b64decode(b64.encode("ascii")).decode("utf-8")
            except Exception:
                return {"parse": 0, "jx": 0, "url": "", "msg": "光鸭磁力解码失败"}
            pgy = getattr(self, "pgy", None)
            if pgy is None:
                return {"parse": 0, "jx": 0, "url": "", "msg": "光鸭未初始化"}
            return pgy.submit_and_play(magnet)
        if pid.startswith(GY_FILE_PREFIX):
            fid = pid[len(GY_FILE_PREFIX):].strip()
            pgy = getattr(self, "pgy", None)
            if pgy is None:
                return {"parse": 0, "jx": 0, "url": "", "msg": "光鸭未初始化"}
            return pgy.play_file(fid)
        return _orig_player(self, flag, ids, vipFlags)
    _Spider.playerContent = _gy_player

    _orig_destroy = _Spider.destroy
    def _gy_destroy(self, *a, **k):
        try:
            pgy = getattr(self, "pgy", None)
            if pgy is not None:
                pgy.destroy()
        except Exception:
            pass
        try:
            return _orig_destroy(self, *a, **k)
        except Exception:
            return None
    _Spider.destroy = _gy_destroy
except Exception as e:
    _gy_log("主Spider挂载失败", str(e)[:160])