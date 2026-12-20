
import base64
import hashlib
import json
import os
import re
import struct
import tempfile
import time
import threading
import urllib.request
import urllib.parse
import urllib.error
import weakref

try:
    import requests
except Exception:
    requests = None

try:
    from concurrent.futures import (ThreadPoolExecutor,
                                    wait as _cf_wait,
                                    FIRST_COMPLETED)
except Exception:
    ThreadPoolExecutor = None
    _cf_wait = None
    FIRST_COMPLETED = None

NAME = "纸鸢磁力"

HOSTS = ("https://magnet.kiteyuan.info",)
HOST = HOSTS[0]
IMG_HOST = ""

UA = ("Mozilla/5.0 (Linux; Android 12; Pixel 6) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")

REFERER = "https://magnet.kiteyuan.info/"

TIMEOUT = 20
PAGE_TTL = 180
DETAIL_TTL = 900
SEARCH_TTL = 120

FOLDER_PIC = "https://img.icons8.com/fluency/96/folder-invoices--v1.png"

_NET_PROXY = ""
_CONFIG = {
    "host": "",
    "pic_mode": "origin",
    "pikpak": True,
    "pikpak_search": True,
    "pikpak_max_share": 2,
    "pikpak_shares": {},
    "magnet": True,
    "magnet_limit": 0,
    "magnet_play": "bt",
    "magnet_pan": "auto",
    "magnet_play_wait": 15,
    "page_ttl": PAGE_TTL,
    "detail_ttl": DETAIL_TTL,
    "referer": REFERER,

    "pikpak_offline": True,
    "pikpak_user": "",
    "pikpak_pass": "",
    "pikpak_refresh": "",
    "pikpak_access": "",
    "pikpak_save_path": "",
    "pikpak_proxy": "",
    "pikpak_stream_proxy": True,
    "pikpak_play_wait": 20,
    "pikpak_timeout": 90,
    "pikpak_keep_prev": 1,
    "pikpak_prewarm": False,
}

_SESS = None
_SESS_LOCK = threading.Lock()

def _session():
    global _SESS
    if requests is None:
        return None
    if _SESS is None:
        with _SESS_LOCK:
            if _SESS is None:
                s = requests.Session()
                s.headers.update({
                    "User-Agent": UA,
                    "Accept": ("text/html,application/xhtml+xml,"
                               "application/xml;q=0.9,*/*;q=0.8"),
                    "Accept-Language": "zh-CN,zh;q=0.9,zh-TW;q=0.8,en;q=0.7",
                })
                _SESS = s
    if _NET_PROXY:
        _SESS.proxies = {"http": _NET_PROXY, "https": _NET_PROXY}
    else:
        _SESS.proxies = {}
    return _SESS

def _headers():
    return {
        "User-Agent": UA,
        "Accept": ("text/html,application/xhtml+xml,"
                   "application/xml;q=0.9,*/*;q=0.8"),
        "Accept-Language": "zh-CN,zh;q=0.9,zh-TW;q=0.8,en;q=0.7",
        "Referer": _CONFIG.get("referer") or REFERER,
    }

def _http_get(url, timeout=TIMEOUT, retry=1):
    last = None
    for i in range(retry + 1):
        try:
            sess = _session()
            if sess is not None:
                r = sess.get(url, timeout=timeout, headers=_headers())
                if r.status_code == 200:
                    r.encoding = "utf-8"
                    return r.text
                last = "HTTP %s" % r.status_code
            else:
                req = urllib.request.Request(url, headers=_headers())
                opener = None
                if _NET_PROXY:
                    opener = urllib.request.build_opener(
                        urllib.request.ProxyHandler(
                            {"http": _NET_PROXY, "https": _NET_PROXY}))
                if opener is not None:
                    with opener.open(req, timeout=timeout) as resp:
                        return resp.read().decode("utf-8", "ignore")
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.read().decode("utf-8", "ignore")
        except Exception as e:
            last = str(e)
        if i < retry:
            time.sleep(0.5)
    raise RuntimeError("请求失败 %s (%s)" % (url, last))


_CACHE = {}
_CACHE_LOCK = threading.Lock()

def _cache_get(key, ttl):
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if not hit:
        return None
    ts, val = hit
    if ttl and time.time() - ts > ttl:
        return None
    return val

def _cache_put(key, val):
    with _CACHE_LOCK:
        if len(_CACHE) > 600:
            _CACHE.clear()
        _CACHE[key] = (time.time(), val)
    return val

_NEXTF_RE = re.compile(r"self\.__next_f\.push\((\[.*?\])\)</script>", re.S)







def _int(v, default=0):
    try:
        return int(str(v).strip())
    except Exception:
        return default

def _text(v):
    return str(v or "").strip()




ENTITY_ROUTE = {
    "stars": ("initialStars", "star"),
    "genres": ("initialGenres", "genre"),
    "studios": ("initialStudios", "studio"),
    "series": ("initialSeries", "series"),
    "codes": ("codes", "code"),
}

ENTITY_PATH = {
    "star": "stars",
    "genre": "genres",
    "studio": "studios",
    "series": "series",
    "code": "codes",
}

SORT_OPTS = [
    {"n": "最新上架", "v": "latest"},
    {"n": "最新上传", "v": "uploadDate"},
    {"n": "最多观看", "v": "views"},
    {"n": "最多点赞", "v": "likes"},
    {"n": "最多收藏", "v": "favorites"},
    {"n": "评分最高", "v": "rating"},
]







QUAL_ORDER = ("4k", "1080p", "720p", "480p", "240p")
QUAL_LABEL = {"4k": "4K", "1080p": "1080P", "720p": "720P",
              "480p": "480P", "240p": "240P"}






PK_API_DRIVE = "https://api-drive.mypikpak.net"
PK_API_USER = "https://user.mypikpak.net"
PK_PACKAGE = "com.pikcloud.pikpak"
PK_CLIENT_ID = "YNxT9w7GMdWvEOKa"
PK_VERSION = "1.53.2"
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

PK_SHARE_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:mypikpak\.com|mypikpak\.net|pikpak\.com)"
    r"(?:/[a-z]{2})?/s/([A-Za-z0-9_-]{6,})", re.I)
PK_PASS_RE = re.compile(r"(?:提取码|提取碼|pass_?code)\s*[:：=]?\s*"
                        r"([A-Za-z0-9]{3,16})", re.I)

CSE_CX = "5792f4cad1c9e4e22"
CSE_LIBV = "dc6f600a0d4404e5"
CSE_TOKEN_FALLBACK = "AGPd2kXvF_apj84rGEhCXi_7O0Sg:1797248672309"

def _flag(v, default=False):
    if v is None:
        return default
    if isinstance(v, str):
        return v.strip().lower() not in ("", "0", "false", "off", "no",
                                         "close", "关闭", "否")
    return bool(v)

PK_STATUS_ERR = {
    "PASS_CODE_EMPTY": "需要提取码",
    "PASS_CODE_ERROR": "提取码不对",
    "NOT_FOUND": "分享不存在或已删除",
    "EXPIRED": "分享已过期",
    "SHARE_EXPIRED": "分享已过期",
    "DELETED": "分享已被删除",
    "SHARE_DELETED": "分享已被删除",
    "FORBIDDEN": "分享被限制访问",
    "BANNED": "分享被限制访问",
}

def _pk_err(status):
    return PK_STATUS_ERR.get(str(status or ""), "分享状态 %s" % status)


class _PikpakAnon(object):

    def __init__(self):
        self.device = hashlib.md5(b"getav-pikpak-anon").hexdigest()
        self.token = ""
        self.ua = self._build_ua()
        self.lock = threading.RLock()
        self.roots = {}
        self.dirs = {}
        self.urls = {}
        self.pass_tokens = {}
        self.cse_token = ""
        self.cse_time = 0.0
        self.cse_libv = CSE_LIBV
        self.shares = {}

    def _build_ua(self):
        sha = hashlib.sha1(
            (self.device + PK_PACKAGE + "1appkey").encode()).hexdigest()
        sign = "div101." + self.device + hashlib.md5(sha.encode()).hexdigest()
        return ("ANDROID-%s/%s protocolVersion/200 accesstype/ "
                "clientid/%s clientversion/%s action_type/ "
                "networktype/WIFI sessionid/ deviceid/%s "
                "providername/NONE devicesign/%s refresh_token/ "
                "sdkversion/2.0.6.206003 datetime/%d usrno/ "
                "appname/android-%s session_origin/ grant_type/ appid/ "
                "clientip/ devicename/Xiaomi_M2004j7ac osversion/13 "
                "platformversion/10 accessmode/ devicemodel/M2004J7AC"
                % (PK_PACKAGE, PK_VERSION, PK_CLIENT_ID, PK_VERSION,
                   self.device, sign, int(time.time() * 1000), PK_PACKAGE))

    def _raw(self, url, data=None, headers=None, method="GET", timeout=14):
        plans = [""]
        for _px in (_NET_PROXY, _pk_proxy_url()):
            _px = _text(_px)
            if _px and _px not in plans:
                plans.append(_px)
        last = None
        for px in plans:
            try:
                h = dict(headers or {})
                req = urllib.request.Request(url, data=data, headers=h,
                                             method=method)
                with _pk_opener(px).open(req, timeout=timeout) as resp:
                    return resp.read()
            except urllib.error.HTTPError as e:
                body = b""
                try:
                    body = e.read()
                except Exception:
                    pass
                if body:
                    return body
                last = e
            except Exception as e:
                last = e
        if last is not None:
            raise last
        return b""

    def _api(self, url, method="GET", body=None, retry=True, timeout=14):
        headers = {"User-Agent": self.ua, "X-Client-ID": PK_CLIENT_ID,
                   "X-Device-ID": self.device,
                   "X-Captcha-Token": self.token,
                   "Content-Type": "application/json"}
        data = None
        if body is not None:
            data = (body if isinstance(body, bytes)
                    else json.dumps(body).encode("utf-8"))
        j = {}
        for attempt in (0, 1):
            try:
                txt = self._raw(url, data=data, headers=headers,
                                method=method, timeout=timeout)
                j = json.loads(txt.decode("utf-8", "ignore"))
            except Exception:
                j = {}
            if (isinstance(j, dict) and j.get("error_code") == 9
                    and retry and attempt == 0):
                self._captcha(method + ":" +
                              urllib.parse.urlparse(url).path)
                headers["X-Captcha-Token"] = self.token
                continue
            break
        return j if isinstance(j, dict) else {}

    def _captcha(self, action):
        ts = str(int(time.time() * 1000))
        s = PK_CLIENT_ID + PK_VERSION + PK_PACKAGE + self.device + ts
        for a in PK_ALGOS:
            s = hashlib.md5((s + a).encode()).hexdigest()
        body = {"action": action, "captcha_token": self.token,
                "client_id": PK_CLIENT_ID, "device_id": self.device,
                "meta": {"client_version": PK_VERSION,
                         "package_name": PK_PACKAGE, "user_id": "",
                         "timestamp": ts, "captcha_sign": "1." + s}}
        try:
            j = self._api(PK_API_USER + "/v1/shield/captcha/init", "POST",
                          body, retry=False, timeout=12)
        except Exception:
            j = {}
        tok = (j or {}).get("captcha_token") or ""
        if tok:
            self.token = tok
        return self.token

    def ensure(self, action="GET:/drive/v1/share"):
        with self.lock:
            if not self.token:
                self._captcha(action)
            return self.token

    def share_root(self, share_id, pass_code=""):
        if not share_id:
            return []
        key = (share_id, pass_code or "")
        now = time.time()
        with self.lock:
            hit = self.roots.get(key)
            if hit and now - hit[0] < 300:
                return hit[1]
        self.ensure("GET:/drive/v1/share")
        files, page_token = [], ""
        for _ in range(8):
            params = {"share_id": share_id, "pass_code": pass_code or "",
                      "thumbnail_size": "SIZE_LARGE", "limit": "100"}
            if page_token:
                params["page_token"] = page_token
            j = self._api(PK_API_DRIVE + "/drive/v1/share?"
                          + urllib.parse.urlencode(params))
            status = str(j.get("share_status") or "")
            if status not in ("OK", ""):
                raise RuntimeError(_pk_err(status))
            tok = j.get("pass_code_token") or ""
            if tok:
                with self.lock:
                    self.pass_tokens[share_id] = tok
            files.extend(j.get("files") or [])
            page_token = j.get("next_page_token") or ""
            if not page_token:
                break
        with self.lock:
            self.roots[key] = (now, files)
            if len(self.roots) > 80:
                self.roots.clear()
        return files

    def list_dir(self, share_id, pass_code, parent_id):
        if not parent_id:
            return self.share_root(share_id, pass_code)
        key = (share_id, parent_id, pass_code or "")
        now = time.time()
        with self.lock:
            hit = self.dirs.get(key)
            if hit and now - hit[0] < 300:
                return hit[1]
        try:
            self.share_root(share_id, pass_code)
        except Exception:
            pass
        self.ensure("GET:/drive/v1/share/detail")
        files, page_token = [], ""
        for _ in range(10):
            qs = {"parent_id": parent_id, "share_id": share_id,
                  "pass_code": pass_code or "", "limit": "100",
                  "thumbnail_size": "SIZE_LARGE"}
            if page_token:
                qs["page_token"] = page_token
            j = self._api(PK_API_DRIVE + "/drive/v1/share/detail?"
                          + urllib.parse.urlencode(qs))
            files.extend(j.get("files") or [])
            page_token = j.get("next_page_token") or ""
            if not page_token:
                break
        with self.lock:
            self.dirs[key] = (now, files)
            if len(self.dirs) > 120:
                self.dirs.clear()
        return files

    def walk(self, share_id, pass_code="", max_files=60, max_dirs=10,
             depth=3, budget=6.0):
        deadline = time.time() + budget
        videos = []
        dirs_left = [max_dirs]

        def rec(items, d):
            for f in items:
                if len(videos) >= max_files or time.time() > deadline:
                    return
                if f.get("kind") == "drive#folder":
                    if d + 1 <= depth and dirs_left[0] > 0:
                        dirs_left[0] -= 1
                        try:
                            kids = self.list_dir(share_id, pass_code,
                                                 f.get("id"))
                        except Exception:
                            kids = []
                        rec(kids, d + 1)
                elif str(f.get("name") or "").lower().endswith(PK_VIDEO_EXT):
                    videos.append(f)

        rec(self.share_root(share_id, pass_code), 0)
        return videos

    def resolve(self, share_id, pass_code, file_id, fresh=False):
        if not share_id or not file_id:
            return ""
        key = (share_id, file_id)
        now = time.time()
        if not fresh:
            with self.lock:
                hit = self.urls.get(key)
                if hit and hit[1] > now:
                    return hit[0]
        url = ""
        try:
            self.ensure("GET:/drive/v1/share/file_info")
            tok = self.pass_tokens.get(share_id, "")
            if not tok:
                try:
                    self.share_root(share_id, pass_code)
                    tok = self.pass_tokens.get(share_id, "")
                except Exception:
                    pass
            qs = urllib.parse.urlencode({"share_id": share_id,
                                         "file_id": file_id,
                                         "pass_code_token": tok})
            j = self._api(PK_API_DRIVE + "/drive/v1/share/file_info?" + qs)
            info = j.get("file_info") or {}
            url = info.get("web_content_link") or ""
            if not url and info.get("medias"):
                url = ((info["medias"][0] or {}).get("link") or {}).get(
                    "url") or ""
        except Exception:
            url = ""
        with self.lock:
            self.urls[key] = (url, now + (1500 if url else 20))
            if len(self.urls) > 300:
                self.urls.clear()
        return url

    def _cse_tok(self, force=False):
        now = time.time()
        if not force and self.cse_token and now - self.cse_time < 900:
            return self.cse_token
        try:
            js = _http_get("https://cse.google.com/cse.js?cx=" + CSE_CX,
                           timeout=12, retry=0)
            m = re.search(r"cse_token[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']", js)
            if not m:
                m = re.search(r"cse_token.{0,40}?([A-Za-z0-9_\-]{10,}:\d{10,})",
                              js, re.S)
            if not m:
                m = re.search(r"cse_tok=([^&\"'\\]+)", js)
            if m:
                self.cse_token = urllib.parse.unquote(m.group(1))
                self.cse_time = now
            libv = re.search(
                r"cselib(?:v|Version)[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']", js)
            if libv:
                self.cse_libv = libv.group(1)
        except Exception:
            pass
        return self.cse_token or CSE_TOKEN_FALLBACK

    def search_shares(self, keyword, limit=3):
        kw = _text(keyword)
        if not kw:
            return []
        ck = "cse|" + kw.lower()
        hit = _cache_get(ck, 1800)
        if hit is not None:
            return hit[:limit]
        out, seen = [], set()
        for attempt in (0, 1):
            try:
                tok = self._cse_tok(force=attempt > 0)
                params = {"rsz": "filtered_cse", "num": "10", "hl": "zh-CN",
                          "source": "gcsc", "start": "0",
                          "cselibv": self.cse_libv, "cx": CSE_CX, "q": kw,
                          "safe": "off", "cse_tok": tok, "sort": "",
                          "exp": "cc,apo",
                          "callback": "google.search.cse.api1192",
                          "rurl": "https://search.pikpak.fans/?lang=zh"}
                url = ("https://cse.google.com/cse/element/v1?"
                       + urllib.parse.urlencode(params))
                text = _http_get(url, timeout=15, retry=0)
                m = re.search(r"\((\{.*\})\)\s*;?\s*$", text.strip(), re.S)
                data = json.loads(m.group(1) if m else text)
                for item in (data.get("results") or []):
                    if not isinstance(item, dict):
                        continue
                    u = str(item.get("unescapedUrl") or item.get("url") or "")
                    mm = PK_SHARE_RE.search(u)
                    if not mm:
                        continue
                    sid = mm.group(1)
                    if sid in seen:
                        continue
                    seen.add(sid)
                    title = _text(item.get("titleNoFormatting")
                                  or item.get("title"))
                    pc = ""
                    mp = PK_PASS_RE.search(title)
                    if mp:
                        pc = mp.group(1)
                    out.append({"share_id": sid, "pass_code": pc,
                                "title": title})
                break
            except Exception:
                out = []
        _cache_put(ck, out)
        return out[:limit]

_PK = _PikpakAnon()




MAG_TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.tracker.cl:1337/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://tracker.moeking.me:6969/announce",
)

MAG_MAX_ITEMS = 40

_SIZE_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(TB|GB|MB|KB|B)\b", re.I)

def _size_bytes(text):
    m = _SIZE_RE.search(_text(text).replace(" ", ""))
    if not m:
        return 0
    try:
        val = float(m.group(1))
    except Exception:
        return 0
    mul = {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3,
           "TB": 1024 ** 4}.get(m.group(2).upper(), 1)
    return int(val * mul)

def _mag_hash(link):
    m = re.search(r"btih:([A-Za-z0-9]{32,40})", _text(link), re.I)
    return m.group(1).lower() if m else ""

def _mag_with_trackers(link):
    link = _text(link)
    if not link.lower().startswith("magnet:"):
        return link

    if " " in link:
        link = link.replace(" ", "%20")
    low = link.lower()
    add = [t for t in MAG_TRACKERS
           if urllib.parse.quote(t, safe="").lower() not in low]
    if not add:
        return link
    sep = "" if link.endswith("&") else "&"
    return link + sep + "&".join("tr=" + urllib.parse.quote(t, safe="")
                                for t in add)




OFF_PREFIX_GY = "http://gyoff/"
GY_FILE_PREFIX = "gyf:"
PAN6_MAX_TRACKED = 3
PAN115_MAX_TRACKED = 3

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


def _err_page(page, msg, pic=""):
    page = max(1, _safe_int(page, 1))
    return {"list": [{"vod_id": "err:%s" % _ep_name(msg, "err")[:24],
                      "vod_name": msg, "vod_pic": pic or FOLDER_PIC,
                      "vod_remarks": "看看设置", "ratio": 1.33}],
            "page": page, "pagecount": 1, "limit": 20, "total": 1}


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
            return _err_page(page, "6盘 登录失败（%s），请检查 pan6User / pan6Pass"
                             % (_text(self._login_error)[:30] or "未知原因"),
                             FOLDER_PIC)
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
PAN115_APP_VER = "4.8.2"
PAN115_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 "
             "115Browser/36.0.0 Chromium/125")
PAN115_WEB_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")
PAN115_FILE_PREFIX = "pan115f:"
OFF_PREFIX_115 = "http://115off/"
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
_115_DISK_LOCK = threading.Lock()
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

        self._115_pc_hash = {}
        self._115_pc_fid = {}
        self._115_pc_name = {}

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
        except Exception as _e:
            _m = _to_text(_e)
            if "登录" in _m or "Cookie" in _m or "cookie" in _m:
                return _err_page(
                    pg, "115 未登录或 Cookie 已失效（%s），请更新 pan115Cookie"
                    % _m[:24])
            return _err_page(pg, "115 目录读取失败：%s" % (_m[:30] or "未知错误"))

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

                    _dirs2, files2 = self._115_browse_items(dirs[0]["fid"])
                    for f in files2:
                        eps.append("%s$%s%s" % (_ep_name(f["name"]),
                                                PAN115_BFILE_PREFIX, f["pc"]))
                        self._115_pc_name[f["pc"]] = f["name"]
            except Exception as _e:
                _m = _to_text(_e)
                if "登录" in _m or "Cookie" in _m or "cookie" in _m:
                    return {"list": [{
                        "vod_id": vid, "vod_name": name, "vod_pic": FOLDER_PIC,
                        "vod_content": "115 未登录或 Cookie 已失效（%s），"
                        "请更新 pan115Cookie" % _m[:24],
                    }]}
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

            pc = vid[len(PAN115_BFILE_PREFIX):].strip()
            if not self._115_browse_enabled():
                return {"parse": 0, "jx": 0, "url": "", "header": {},
                        "msg": "115 未配置 Cookie"}
            _browse_guard_add("115", pc)
            return self._115_play_pickcode(pc, "", remember=False,
                                           note_cdn=False)
        if vid.startswith(PAN115_FILE_PREFIX):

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
            if isinstance(d, dict) and (
                    d.get("state") is False
                    or d.get("errno") or d.get("errNo")):
                raise RuntimeError(_to_text(d.get("error")
                                            or d.get("message")
                                            or "115 接口返回错误"))
            arr = d.get("data") if isinstance(d.get("data"), list) else []
            return arr
        except RuntimeError:
            raise
        except Exception:
            return []

    def _115_offline_cids(self):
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
        s = _to_text(name).lower()
        s = re.sub(r"\.[a-z0-9]{1,5}$", "", s)
        s = re.sub(r"[\{\(\[]\s*tmdb(id)?[-_=]?\s*\d+\s*[\}\)\]]", "", s)
        s = re.sub(r"[\s\-_.·　]+", "", s)
        return s

    @staticmethod
    def _115_name_numbers(name):
        return set(re.findall(r"\d{5,}", _to_text(name)))

    def _115_find_video_on_disk(self, name, cid="0"):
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

            if vids[0].get("fid"):
                self._115_search_fid[vids[0]["pc"]] = vids[0]["fid"]
        except Exception:
            pass
        return vids[0]["pc"], ""

    def _115_hist_path(self):

        fp = self._115_stable_key()
        try:
            return os.path.join(tempfile.gettempdir(),
                                ".niucav_115_hist_%s.json" % fp)
        except Exception:
            return ""

    def _115_stable_key(self):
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
        u = _to_text(url)
        if not u or "115cdn.net" not in u:
            return ""
        try:
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(u).query)
            d = (q.get("d") or [""])[0]
            parts = [x for x in d.split("-") if x]

            for seg in parts:
                if seg.startswith("vip") or seg.isdigit():
                    continue
                if len(seg) >= 12 and re.match(r"^[a-z0-9]+$", seg):
                    return seg
        except Exception:
            pass
        return ""

    def _115_cdn_path(self):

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
        try:
            pc = self._115_pickcode_of_cdn_url(url)
            if not pc:
                return False

            if _browse_guard_has("115", pc):
                return False
            rec = self._115_cdn_get(pc) or {}
            folder = _to_text(rec.get("folder"))
            h = _to_text(rec.get("h"))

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

            self._note_115_played(h, pc, fallback_fid=folder)
            return True
        except Exception:
            return False

    def _note_115_played(self, info_hash="", pickcode="", fallback_fid=""):
        h = _to_text(info_hash).lower()
        if not h and pickcode:
            h = "pc:" + _to_text(pickcode)
        if not h:
            return

        fid, nm = "", ""

        if not h.startswith("pc:"):
            try:
                task = self._115_find_task_safe(h, ttl=0)
                if isinstance(task, dict):
                    fid = _to_text(task.get("file_id"))
                    nm = _to_text(task.get("name"))
            except Exception:
                fid, nm = "", ""

        if not fid and pickcode:
            try:
                fid, nm2 = self._115_fid_of_pc(pickcode)
                if nm2 and not nm:
                    nm = nm2
            except Exception:
                fid = ""

        if not fid and fallback_fid:
            fid = _to_text(fallback_fid)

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
_NET_PROXIES = {}
_ALL_SESSIONS = weakref.WeakSet()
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
GY_CLIENT_ID = "aMe-8VSlkrbQXpUR"
GY_BASE = "https://api.guangyapan.com"
GY_TOKEN_URL = "https://account.guangyapan.com/v1/auth/token"
GY_CLOUD_DIR = "来自：云添加"
GY_VIDEO_EXT = (".mp4", ".mkv", ".avi", ".flv", ".ts", ".mov", ".rmvb",
                ".wmv", ".m3u8", ".iso", ".webm", ".m4v")
GY_SUBMIT_COOLDOWN = 8
GY_FAILED_TTL = 60
GY_TASK_WAIT_MAX = 45
GY_MONITOR_IDLE = 10.0
GY_MONITOR_BUSY = 3.0
GY_MONITOR_MAX_AGE = 7200
GY_DELAY_DELETE = 0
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

    def browse_available(self):
        return bool(self.enable_browse_gy and _to_text(self.refresh_token))

    def _gy_browse_items(self, parent_id=""):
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
                    eps.append("%s$%s%s" % (_ep_name(f["name"]),
                                            GY_BFILE_PREFIX, f["fid"]))
                    self._cache_name[f["fid"]] = f["name"]
                if not files and len(dirs) == 1:
                    dirs2, files2 = self._gy_browse_items(dirs[0]["fid"])
                    for f in files2:
                        eps.append("%s$%s%s" % (_ep_name(f["name"]),
                                                GY_BFILE_PREFIX, f["fid"]))
                        self._cache_name[f["fid"]] = f["name"]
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
        try:
            opaque = self._gy_fid_of_cdn_url(url)
            if not opaque:
                return
            folder = _to_text(folder_fid)
            hh = _to_text(h)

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
        try:
            opaque = self._gy_fid_of_cdn_url(url)
            if not opaque:
                return False

            if _browse_guard_has("gy", opaque):
                return False
            rec = self._gy_cdn_get(opaque)
            if not rec:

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

            self._note_gy_played(hh, folder)
            return True
        except Exception:
            return False

    def _note_gy_played(self, h="", fallback_fid="", name=""):
        h = _to_text(h).lower()
        if not h:
            if fallback_fid:
                self._remember(fallback_fid, "")
            return
        cur = ""
        nm = _to_text(name)

        try:
            task = self._find_task(h, fresh=True)
            if isinstance(task, dict):
                cur = _to_text(task.get("fileId"))
                nm = nm or _to_text(task.get("fileName"))
        except Exception:
            cur = ""

        if not cur:
            cur = _to_text(fallback_fid)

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
    import ssl as _gy_ssl
    _GY_CTX = _gy_ssl.create_default_context()
    _GY_CTX.check_hostname = False
    _GY_CTX.verify_mode = _gy_ssl.CERT_NONE
except Exception:
    _GY_CTX = None

OFF_PREFIX_PP = "http://ppoff/"
PP_DIR_PREFIX = "ppdir:"
PP_BFILE_PREFIX = "ppbfile:"
PP_API_DRIVE = "https://api-drive.mypikpak.net"
PP_API_USER = "https://user.mypikpak.net"
PP_CLIENT_SECRET = "dbw2OtmVEeuUvIptb1Coyg"

def _pp_mag_hash(magnet):
    m = re.search(r"btih:([A-Za-z0-9]{32,40})", str(magnet or ""), re.I)
    return m.group(1).lower() if m else ""

class _PikpakOffline(object):

    def __init__(self):
        self.enabled = True
        self.user = ""
        self.passwd = ""
        self.refresh_token = ""
        self.access_token = ""
        self.uid = ""
        self.device = ""
        self.captcha = ""
        self.ua = ""
        self.save_path = ""
        self.play_wait = 20
        self.timeout = 90
        self.keep_prev = 1
        self.prewarm = False
        self.proxy = ""
        self.lock = threading.RLock()
        self.login_fail = 0.0
        self.login_error = ""
        self.tasks = {}
        self.files = {}
        self.seq = []
        self.last_submit = {}
        self.last_tasks = (0.0, [])
        self._pending_tids = []

    def init(self, cfg):
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except Exception:
                cfg = {}
        if not isinstance(cfg, dict):
            cfg = {}
        self.enabled = _flag(cfg.get("pikpakOffline"), True)
        self.user = _text(cfg.get("pikpakUser") or cfg.get("pikpak_user"))
        self.passwd = _text(cfg.get("pikpakPass") or cfg.get("pikpak_pass"))
        self.refresh_token = _text(cfg.get("pikpakRefreshToken")
                                   or cfg.get("pikpak_refresh"))
        self.access_token = _text(cfg.get("pikpakAccessToken"))
        self.save_path = _text(cfg.get("pikpakSavePath"))
        self.proxy = _text(cfg.get("pikpakProxy"))
        self.prewarm = _flag(cfg.get("pikpakPrewarm"), False)
        for key, attr, lo, hi in (
            ("pikpakPlayWait", "play_wait", 0, 120),
            ("pikpakWait", "play_wait", 0, 120),
            ("pikpakTimeout", "timeout", 20, 600),
            ("pikpakKeepPrev", "keep_prev", 0, 5),
        ):
            if cfg.get(key) is not None:
                try:
                    setattr(self, attr, max(lo, min(hi, int(cfg.get(key)))))
                except Exception:
                    pass
        seed = "%s|%s|%s" % (self.user, self.passwd, self.refresh_token)
        self.device = hashlib.md5(("getav-pkoff" + seed).encode()).hexdigest()
        self.ua = self._build_ua()

    def _build_ua(self):
        sha = hashlib.sha1(
            (self.device + PK_PACKAGE + "1appkey").encode()).hexdigest()
        sign = "div101." + self.device + hashlib.md5(sha.encode()).hexdigest()
        return ("ANDROID-%s/%s protocolVersion/200 accesstype/ "
                "clientid/%s clientversion/%s action_type/ "
                "networktype/WIFI sessionid/ deviceid/%s "
                "providername/NONE devicesign/%s refresh_token/ "
                "sdkversion/2.0.6.206003 datetime/%d usrno/ "
                "appname/android-%s session_origin/ grant_type/ appid/ "
                "clientip/ devicename/Xiaomi_M2004j7ac osversion/13 "
                "platformversion/10 accessmode/ devicemodel/M2004J7AC"
                % (PK_PACKAGE, PK_VERSION, PK_CLIENT_ID, PK_VERSION,
                   self.device, sign, int(time.time() * 1000), PK_PACKAGE))

    def has_account(self):
        return bool(self.refresh_token or (self.user and self.passwd)
                    or self.access_token)

    def _req(self, url, method="GET", body=None, headers=None, timeout=15):
        hdr = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdr.setdefault("Content-Type", "application/json")
        plans = [None]
        px_cfg = self.proxy or _NET_PROXY
        if px_cfg:
            plans.append(px_cfg)
        last = None
        for px in plans:
            try:
                req = urllib.request.Request(url, data=data, headers=hdr,
                                             method=method)
                if px:
                    op = urllib.request.build_opener(
                        urllib.request.ProxyHandler({"http": px,
                                                     "https": px}))
                else:
                    op = urllib.request.build_opener()
                with op.open(req, timeout=timeout) as resp:
                    raw = resp.read()
                try:
                    return json.loads(raw.decode("utf-8", "ignore"))
                except Exception:
                    return {}
            except urllib.error.HTTPError as e:
                raw = b""
                try:
                    raw = e.read()
                except Exception:
                    pass
                try:
                    return json.loads(raw.decode("utf-8", "ignore"))
                except Exception:
                    last = e
            except Exception as e:
                last = e
        return {"_net_error": str(last)[:120]} if last is not None else {}

    def _captcha(self, action, meta=None):
        ts = str(int(time.time() * 1000))
        s = PK_CLIENT_ID + PK_VERSION + PK_PACKAGE + self.device + ts
        for a in PK_ALGOS:
            s = hashlib.md5((s + a).encode()).hexdigest()
        m = {"client_version": PK_VERSION, "package_name": PK_PACKAGE,
             "user_id": self.uid or "", "timestamp": ts,
             "captcha_sign": "1." + s}
        if meta:
            m.update(meta)
        body = {"action": action, "client_id": PK_CLIENT_ID,
                "device_id": self.device, "meta": m}
        j = self._req(PP_API_USER + "/v1/shield/captcha/init", "POST", body,
                      {"User-Agent": self.ua,
                       "Content-Type": "application/json"})
        tok = (j or {}).get("captcha_token") or ""
        if tok:
            self.captcha = tok
        return tok

    def _auth_headers(self):
        h = {"User-Agent": self.ua, "Content-Type": "application/json",
             "X-Device-Id": self.device, "X-Client-ID": PK_CLIENT_ID}
        if self.access_token:
            h["Authorization"] = "Bearer " + self.access_token
        if self.captcha:
            h["X-Captcha-Token"] = self.captcha
        return h

    def _set_token(self, j):
        self.access_token = str(j.get("access_token") or self.access_token)
        self.refresh_token = str(j.get("refresh_token") or self.refresh_token)
        if j.get("sub"):
            self.uid = str(j.get("sub"))
        self.login_fail = 0.0
        self.login_error = ""

    def _refresh(self):
        if not self.refresh_token:
            return False
        url = PP_API_USER + "/v1/auth/token"
        body = {"client_id": PK_CLIENT_ID,
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token"}
        tries = [
            (dict(body), {"User-Agent": ""}),
            (dict(body, client_secret=PP_CLIENT_SECRET), {"User-Agent": ""}),
            (dict(body), {"User-Agent": self.ua}),
        ]
        for bd, hd in tries:
            hd = dict(hd)
            hd["Content-Type"] = "application/json"
            j = self._req(url, "POST", bd, hd)
            if isinstance(j, dict) and j.get("access_token"):
                self._set_token(j)
                return True
            self.login_error = str((j or {}).get("error_description")
                                   or (j or {}).get("error") or "")[:60]
        return False

    def _login(self, force=False):
        if not force and self.access_token:
            return True
        with self.lock:
            if not force and self.access_token:
                return True
            now = time.time()
            if not force and self.login_fail and now - self.login_fail < 15:
                return False
            if self._refresh():
                return True
            if not (self.user and self.passwd):
                self.login_error = (self.login_error or
                                    "未配置 PikPak 账号（pikpakUser/pikpakPass）")
                return False
            url = PP_API_USER + "/v1/auth/signin"
            meta = {"email": self.user} if "@" in self.user \
                else {"username": self.user}
            self._captcha("POST:" + url, meta)
            body = {"client_id": PK_CLIENT_ID,
                    "client_secret": PP_CLIENT_SECRET,
                    "password": self.passwd, "username": self.user,
                    "captcha_token": self.captcha}
            hd = {"User-Agent": "", "Content-Type": "application/json"}
            j = self._req(url, "POST", body, hd)
            if isinstance(j, dict) and j.get("access_token"):
                self._set_token(j)
                return True
            if isinstance(j, dict) and j.get("access_token") is None:

                try:
                    req = urllib.request.Request(
                        url, data=urllib.parse.urlencode(body).encode(),
                        headers={"User-Agent": "",
                                 "Content-Type":
                                 "application/x-www-form-urlencoded"},
                        method="POST")
                    with urllib.request.urlopen(req, timeout=15) as r:
                        j = json.loads(r.read().decode("utf-8", "ignore"))
                    if j.get("access_token"):
                        self._set_token(j)
                        return True
                except Exception:
                    pass
            self.login_error = str((j or {}).get("error_description")
                                   or (j or {}).get("error")
                                   or "PikPak 登录失败")[:60]
            self.login_fail = time.time()
            return False

    def _call(self, method, path, body=None, params=None, retry=True):
        url = PP_API_DRIVE + path
        if params and method == "GET":
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        j = self._req(url, method, body, self._auth_headers())
        if not isinstance(j, dict):
            return {}
        code = j.get("error_code")
        if retry and code == 16:
            self.access_token = ""
            if self._login(force=True):
                j = self._req(url, method, body, self._auth_headers())
                code = j.get("error_code") if isinstance(j, dict) else None
        elif retry and code == 9:
            self._captcha(method + ":" + path)
            j = self._req(url, method, body, self._auth_headers())
        return j if isinstance(j, dict) else {}

    def _tasks(self, force=False):
        now = time.time()
        ts, rows = self.last_tasks
        if not force and now - ts < 1.5:
            return rows
        ph = ("PHASE_TYPE_RUNNING,PHASE_TYPE_ERROR,PHASE_TYPE_COMPLETE,"
              "PHASE_TYPE_PENDING")
        j = self._call("GET", "/drive/v1/tasks", None, {
            "type": "offline", "thumbnail_size": "SIZE_SMALL", "limit": 30,
            "filters": json.dumps({"phase": {"in": ph}}),
            "with": "reference_resource"})
        rows = j.get("tasks") or []
        self.last_tasks = (time.time(), rows)
        return rows

    def _find_task(self, h):
        if not h:
            return None
        for t in self._tasks(force=True):
            u = str((t.get("params") or {}).get("url") or "").lower()
            if h in u:
                return t
        return None

    def _submit(self, magnet, name):
        parent = self.save_path or None
        body = {"kind": "drive#file", "name": name,
                "upload_type": "UPLOAD_TYPE_URL",
                "url": {"url": magnet},
                "folder_type": "" if parent else "DOWNLOAD",
                "parent_id": parent}
        return self._call("POST", "/drive/v1/files", body)

    def _file_info(self, fid):
        return self._call("GET", "/drive/v1/files/" + str(fid), None,
                          {"thumbnail_size": "SIZE_LARGE"})

    @staticmethod
    def _link_of(info):
        info = info or {}
        url = str(info.get("web_content_link") or "")
        if not url:
            for m in (info.get("medias") or []):
                try:
                    u = (m.get("link") or {}).get("url") or ""
                except Exception:
                    u = ""
                if u:
                    url = u
                    break
        if not url:
            links = info.get("links") or {}
            if isinstance(links, dict):
                for v in links.values():
                    if isinstance(v, dict) and v.get("url"):
                        url = v.get("url")
                        break
        return url

    def _children(self, fid):
        j = self._call("GET", "/drive/v1/files", None, {
            "parent_id": fid, "limit": 50,
            "thumbnail_size": "SIZE_MEDIUM",
            "filters": json.dumps({
                "trashed": {"eq": False},
                "phase": {"eq": "PHASE_TYPE_COMPLETE"}})})
        return j.get("files") or []

    def _resolve_fid(self, fid, depth=0):
        info = self._file_info(fid)
        url = self._link_of(info)
        if url:
            return url, info
        kind = str(info.get("kind") or "")
        if depth < 2 and ("folder" in kind or not kind):
            best = None
            for f in self._children(fid):
                nm = str(f.get("name") or "").lower()
                if "folder" in str(f.get("kind") or ""):
                    continue
                if not nm.endswith(PK_VIDEO_EXT):
                    continue
                try:
                    sz = int(f.get("size") or 0)
                except Exception:
                    sz = 0
                if best is None or sz > best[0]:
                    best = (sz, f)
            if best:
                return self._resolve_fid(best[1].get("id"), depth + 1)
        return "", info

    def browse_available(self):
        return self.has_account()

    def _pp_list(self, parent_id=""):
        params = {"limit": 100, "thumbnail_size": "SIZE_MEDIUM",
                  "filters": json.dumps({
                      "trashed": {"eq": False},
                      "phase": {"eq": "PHASE_TYPE_COMPLETE"}})}
        if parent_id:
            params["parent_id"] = parent_id
        j = self._call("GET", "/drive/v1/files", None, params)
        return j.get("files") or []

    def browse_items(self, parent_id=""):
        dirs, files, seen = [], [], set()
        for f in self._pp_list(parent_id):
            if not isinstance(f, dict):
                continue
            fid = _text(f.get("id"))
            name = _text(f.get("name"))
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

    def browse_page(self, parent_id="", page=1, size=100):
        page = max(1, _safe_int(page, 1))
        dirs, files = [], []
        try:
            dirs, files = self.browse_items(parent_id)
        except Exception:
            pass
        out = [{"vod_id": PP_DIR_PREFIX + d["fid"], "vod_name": d["name"],
                "vod_pic": FOLDER_PIC, "vod_remarks": "目录",
                "vod_tag": "folder", "ratio": 1.33} for d in dirs]
        out += [{"vod_id": PP_BFILE_PREFIX + f["fid"], "vod_name": f["name"],
                 "vod_pic": VIDEO_PIC,
                 "vod_remarks": _format_size(f["size"]), "ratio": 1.33}
                for f in files]
        total = len(out)
        start = (page - 1) * size
        pagecount = max(1, (total + size - 1) // size)
        return {"list": out[start:start + size], "page": page,
                "pagecount": pagecount, "limit": size, "total": total}

    def detail_of(self, fid, folder=False):
        if not folder:
            name = "PikPak文件"
            try:
                name = _text(self._file_info(fid).get("name")) or name
            except Exception:
                pass
            return {"list": [{
                "vod_id": PP_BFILE_PREFIX + fid, "vod_name": name,
                "vod_pic": VIDEO_PIC, "vod_content": "PikPak盘文件",
                "vod_play_from": "PikPak盘",
                "vod_play_url": "%s$%s%s" % (_ep_name(name),
                                            PP_BFILE_PREFIX, fid),
            }]}
        dirs, files = [], []
        try:
            dirs, files = self.browse_items(fid)
        except Exception:
            pass
        eps = ["%s$%s%s" % (_ep_name(f["name"]), PP_BFILE_PREFIX, f["fid"])
               for f in files]
        if not files and len(dirs) == 1:

            try:
                _dirs2, files2 = self.browse_items(dirs[0]["fid"])
            except Exception:
                files2 = []
            eps += ["%s$%s%s" % (_ep_name(f["name"]), PP_BFILE_PREFIX,
                                 f["fid"]) for f in files2]
        return {"list": [{
            "vod_id": PP_DIR_PREFIX + fid, "vod_name": "PikPak盘",
            "vod_pic": FOLDER_PIC, "vod_content": "PikPak盘目录",
            "vod_play_from": "PikPak盘" if eps else "",
            "vod_play_url": "#".join(eps),
        }]}

    def play_file(self, fid):
        url = ""
        try:
            url = (self._resolve_fid(fid) or ("", None))[0]
        except Exception:
            url = ""
        if not url:
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {},
                    "msg": "PikPak 取直链失败，过会儿再点一次"}
        url = _pk_media_url(
            url, refresh=lambda: (self._resolve_fid(fid) or ("", None))[0],
            ua=self.ua)
        return {"parse": 0, "jx": 0, "playUrl": "", "url": url,
                "header": {"User-Agent": self.ua,
                           "Referer": "https://mypikpak.com/"},
                "format": "video/mp4"}

    def _delete_task(self, tid):
        if not tid:
            return
        try:
            url = PP_API_DRIVE + "/drive/v1/tasks?" + urllib.parse.urlencode(
                {"task_ids": tid, "delete_files": "false"})
            self._req(url, "DELETE", None, self._auth_headers())
        except Exception:
            pass

    def _trash(self, ids):
        time.sleep(6)
        try:
            self._call("POST", "/drive/v1/files:batchTrash", {"ids": ids})
        except Exception:
            pass

    def _note_played(self, h, fid):
        ids = []
        keep = max(1, int(self.keep_prev or 1))
        with self.lock:
            if h in self.seq:
                self.seq.remove(h)
            self.seq.append(h)
            rec = self.files.setdefault(h, {})
            if fid:
                rec["fid"] = fid
            tids = []
            while len(self.seq) > keep:
                old = self.seq.pop(0)
                r = self.files.pop(old, None)
                t = self.tasks.pop(old, None) or {}
                if r and r.get("fid"):
                    ids.append(r.get("fid"))
                if t.get("id"):
                    tids.append(t.get("id"))
            self._pending_tids = tids
        if ids:
            try:
                threading.Thread(target=self._trash, args=(ids,),
                                 daemon=True).start()
            except Exception:
                pass
        for tid in (getattr(self, "_pending_tids", None) or []):
            try:
                threading.Thread(target=self._delete_task, args=(tid,),
                                 daemon=True).start()
            except Exception:
                pass
        self._pending_tids = []

    def _out(self, url, msg=""):
        return {"parse": 0, "jx": 0, "playUrl": "", "url": url or "",
                "header": {"User-Agent": UA,
                           "Referer": "https://mypikpak.com/"},
                "msg": msg}

    def _wait_done(self, h, deadline):
        last_msg = ""
        while time.time() < deadline:
            time.sleep(2.0)
            t = self._find_task(h)
            if not t:
                continue
            ph = str(t.get("phase") or "")
            if ph == "PHASE_TYPE_COMPLETE":
                return t, ""
            if ph == "PHASE_TYPE_ERROR":
                return t, (str(t.get("message") or "").strip()
                           or "离线任务失败")
            try:
                prog = int(t.get("progress") or 0)
            except Exception:
                prog = 0
            last_msg = ("下载中 %d%%" % prog) if prog else "排队中"
        return None, last_msg

    def play(self, magnet, wait=None):
        if not self.enabled:
            return self._out("", "PikPak 离线线路已关闭")
        h = _pp_mag_hash(magnet)
        if not h:
            return self._out("", "无法从磁力解析 info_hash")
        if not self.has_account():
            return self._out("", "PikPak 离线没配账号（pikpakUser/pikpakPass "
                                 "或 pikpakRefreshToken）")
        if not self._login():
            return self._out("", "PikPak 登录失败: %s"
                             % (self.login_error or "请检查账号"))
        now = time.time()
        fc = self.files.get(h) or {}
        if fc.get("url") and now < fc.get("expire", 0):
            self._note_played(h, fc.get("fid"))
            return self._out(fc["url"])

        wait = self.play_wait if wait is None else wait
        deadline = time.time() + max(0, wait)

        t = self._find_task(h)
        if t and str(t.get("phase") or "") == "PHASE_TYPE_ERROR":
            rec = self.tasks.get(h) or {}
            if now - rec.get("ts", 0) < 30:
                return self._out("", "PikPak 离线失败: %s"
                                 % (str(t.get("message") or "").strip()
                                    or rec.get("msg") or "任务异常"))

            try:
                self._delete_task(str(t.get("id") or ""))
            except Exception:
                pass
            self.last_tasks = (0.0, [])
            t = None
        if t:
            self.tasks[h] = {"ts": now, "id": str(t.get("id") or ""),
                             "state": "running"}
        if not t:
            sub = self._submit(magnet, "GetAV-%s" % h[:12])
            t = (sub or {}).get("task") if isinstance(sub, dict) else None
            if not t:
                err = (sub or {}).get("error_description") \
                    or (sub or {}).get("error") or (sub or {}).get("_net_error") \
                    or "提交离线任务失败"
                return self._out("", "PikPak 离线提交失败: %s" % str(err)[:50])
            self.last_tasks = (0.0, [])
        ph = str((t or {}).get("phase") or "")
        if ph in ("PHASE_TYPE_RUNNING", "PHASE_TYPE_PENDING", "PHASE_TYPE_"):
            if wait > 0:
                t2, wmsg = self._wait_done(h, deadline)
                if t2:
                    t = t2
                    ph = str(t.get("phase") or "")
                else:
                    return self._out("", "PikPak 离线%s，稍后再点一次就好"
                                     % (wmsg or "还在下"))
        if ph == "PHASE_TYPE_ERROR":
            msg = (str(t.get("message") or "").strip() or "任务异常")
            self.tasks[h] = {"ts": time.time(), "id": str(t.get("id") or ""),
                             "state": "failed", "msg": msg}
            return self._out("", "PikPak 离线失败: %s" % msg)
        if ph != "PHASE_TYPE_COMPLETE":
            return self._out("", "PikPak 离线还没完成（%s），稍后再点一次"
                             % (ph or "排队中"))

        fid = str(t.get("file_id") or "")
        if not fid:
            return self._out("", "PikPak 离线已完成，但没拿到文件 id")
        url, info = self._resolve_fid(fid)
        if not url:
            return self._out("", "PikPak 离线已完成，但取直链失败")
        self.files[h] = {"fid": fid, "url": url,
                         "expire": time.time() + 1200}
        self._note_played(h, fid)
        return self._out(url)

    def prewarm(self, magnet):
        h = _pp_mag_hash(magnet)
        if not h or not self.enabled or not self.has_account():
            return
        if self.files.get(h) or self.tasks.get(h):
            return
        now = time.time()
        if now - self.last_submit.get(h, 0) < 20:
            return
        self.last_submit[h] = now
        try:
            threading.Thread(target=self.play,
                             args=(magnet, 0), daemon=True).start()
        except Exception:
            pass

try:
    import http.client as _lsp_http
    import ssl as _lsp_ssl
    from urllib.parse import urlsplit as _lsp_urlsplit
except ImportError:
    _lsp_http = None
    _lsp_ssl = None
    from urllib.parse import urlsplit as _lsp_urlsplit

try:
    import concurrent.futures as _cf
except ImportError:
    _cf = None

_LSP_TL = threading.local()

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
    global _PK_PROXY
    s = "" if value is None else str(value).strip()
    if value is None:
        g = str(_NET_PROXY or "").strip()
        s = g if g else _SHELL_PROXY
    _PK_PROXY = s
    return _pk_proxy_url()

def _pk_opener(proxy=None):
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

class _PkStreamProxy:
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
        self.thread = 16
        self.block = 512 << 10
        self.preload = 4 << 20
        self.cache_max = 16 << 20
        self._pool = ThreadPoolExecutor(max_workers=40)
        self._warm_pool = ThreadPoolExecutor(max_workers=8)
        self._rescue_pool = ThreadPoolExecutor(max_workers=2)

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
                             kwargs={"poll_interval": 0.3},
                             daemon=True).start()
            return True
        except Exception:
            self._srv = None
            return False

    def base_url(self):
        return "http://127.0.0.1:%d" % self._port

    def probe(self, sid):
        if not sid:
            return False
        try:
            req = urllib.request.Request(self.base_url() + "/probe/" + sid)
            with _pk_opener("").open(req, timeout=8) as r:
                return r.status == 200 and bool(r.read(1))
        except Exception:
            return False

    def register(self, url, headers=None, size=0, refresh=None):
        if not url or not self._ensure_server():
            return ""
        it = {"url": url, "headers": dict(headers or {}),
              "size": int(size or 0), "refresh": refresh,
              "cache": {}, "corder": [], "csize": 0, "busy": {},
              "_clock": threading.Lock()}
        with self._lock:
            self._seq += 1
            sid = "%08x" % ((self._seq * 2654435761) & 0xFFFFFFFF)
            self._items[sid] = it
            if len(self._items) > 96:
                for k in list(self._items.keys())[:48]:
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
        proxy = _pk_proxy_addr()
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

            phost, pport = proxy
            if scheme == "https":
                c = _lsp_http.HTTPSConnection(phost, pport, timeout=30,
                                              context=self._tls())
                c.set_tunnel(host, port)
            else:
                c = _lsp_http.HTTPConnection(phost, pport, timeout=30)
        elif scheme == "https":
            c = _lsp_http.HTTPSConnection(host, port, timeout=30,
                                          context=self._tls())
        else:
            c = _lsp_http.HTTPConnection(host, port, timeout=30)
        _LSP_TL.c = c
        _LSP_TL.k = key
        return c

    def _req_path(self, url):
        scheme, host, port, path = self._split(url)
        if scheme == "http" and _pk_proxy_addr():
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

    def _maybe_refresh(self, it):
        if not it.get("refresh"):
            return False
        lock = it.setdefault("_rlock", threading.Lock())
        with lock:
            if time.time() - it.get("_refreshed_at", 0) < 15:
                return bool(it.get("url"))
            it["_refreshed_at"] = time.time()
            try:
                url, headers = it["refresh"]() or ("", {})
                if url:
                    it["url"] = url
                    it["headers"] = dict(headers or {})
                    return True
            except Exception:
                pass
            return False

    def _fetch_block(self, it, start, end):
        sh = int(it.get("shift") or 0)
        want = end - start + 1
        if want <= 0:
            return b""
        for attempt in range(3):
            url = it.get("url") or ""
            if not url:
                return b""
            h = dict(it.get("headers") or {})
            h["Range"] = "bytes=%d-%d" % (start + sh, end + sh)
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
                    if self._maybe_refresh(it):
                        continue
                    return b""
                cr = re.match(r'bytes\s+(\d+)-(\d+)/(\d+)',
                              r.getheader('Content-Range') or '', re.I)
                if r.status == 206 and (not cr or int(cr.group(1)) != start + sh):
                    self._drop()
                    return b""
                if cr:
                    it['size'] = int(cr.group(3))
                if r.status == 200 and start + sh:
                    self._drop()
                    return b""
                buf, got = [], 0
                while got < want:
                    d = r.read(min(131072, want - got))
                    if not d:
                        break
                    buf.append(d)
                    got += len(d)
                if r.status == 200:
                    self._drop()
                if got >= want:
                    return b"".join(buf)[:want]
                self._drop()
            except Exception:
                self._drop()
                if attempt < 2 and self._maybe_refresh(it):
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
            url = it.get("url") or ""
            try:
                h = dict(it.get("headers") or {})
                h["Range"] = "bytes=%d-%d" % (sh, sh)
                h["Accept-Encoding"] = "identity"
                h.setdefault("User-Agent", "Mozilla/5.0")
                path = self._req_path(url)
                c = self._conn(url)
                c.request("GET", path, headers=h)
                r = c.getresponse()
                m = re.search(r"/(\d+)\s*$", r.getheader("Content-Range") or "")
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
            except Exception:
                self._drop()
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
                ".avi": "video/x-msvideo", ".mov": "video/quicktime"}.get(
                    ext, "video/mp4")

    def _fetch_range(self, it, start, end):
        return self._fetch_block(it, start, end)

    def _chunk(self, off):
        if off < (16 << 20):
            return 256 << 10
        if off < (64 << 20):
            return 512 << 10
        return max(65536, int(self.block or (256 << 10)))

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
            cap = max(4 << 20, int(self.cache_max or (16 << 20)))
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
        W = max(1, int(self.thread or 16))
        look = min(n, W + max(4, W // 2))
        pending = {}
        idx = 0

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

        ok = True
        try:
            for k in range(n):
                p, b = bounds[k]
                v = pending.pop(p, None)
                if v is None:
                    hit = self._cache_get(it, p, b - p + 1)
                    if hit is not None:
                        v = hit
                    else:
                        v = (self._queue_block(it, p, b)
                             or self._pool.submit(self._fetch_block, it, p, b))
                if isinstance(v, bytes):
                    d = v
                else:
                    try:
                        try:
                            d = v.result(timeout=1.5)
                        except _cf.TimeoutError:
                            rescue = self._rescue_pool.submit(
                                self._fetch_block, it, p, b)
                            done, _ = _cf.wait((v, rescue), timeout=30,
                                               return_when=_cf.FIRST_COMPLETED)
                            d = next(iter(done)).result() if done else b""
                            if not d:
                                other = rescue if v in done else v
                                d = other.result(timeout=30)
                            if d and len(d) == b - p + 1:
                                self._cache_put(it, p, d)
                            if not rescue.done():
                                rescue.cancel()
                    except Exception:
                        d = b""
                if not d:
                    ok = False
                    break
                try:
                    wfile.write(d)
                    wfile.flush()
                except Exception:
                    ok = False
                    break
                while idx < n and len(pending) < look:
                    push(idx)
                    idx += 1
        finally:
            if not ok and pending:
                for v in pending.values():
                    if not isinstance(v, bytes) and hasattr(v, "cancel"):
                        try:
                            v.cancel()
                        except Exception:
                            pass
        return ok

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
            handler.send_header("Content-Type",
                                it.get("ctype")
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
        except Exception:
            try:
                handler.send_response(500)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
            except Exception:
                pass

def _pk_media_url(url, refresh=None, ua=""):
    url = _text(url)
    if not url:
        return url
    if not _flag(_CONFIG.get("pikpak_stream_proxy"), True):
        return url
    hdrs = {"User-Agent": _text(ua) or UA}
    try:
        proxy = _PkStreamProxy.instance()

        def _refresh():
            try:
                fresh = refresh() if refresh else ""
            except Exception:
                fresh = ""
            if isinstance(fresh, tuple):
                fresh = fresh[0] if fresh else ""
            return _text(fresh), dict(hdrs)

        sid = proxy.register(url, hdrs, refresh=_refresh)
        if sid and proxy.probe(sid):
            return "%s/s/%s" % (proxy.base_url(), sid)
    except Exception:
        pass
    return url

# ======================================================================
# 纸鸢磁力 (magnet.kiteyuan.info)  Spider
# ======================================================================

KY_NAME = "纸鸢磁力"
KY_HOST = "https://magnet.kiteyuan.info"
KY_API = KY_HOST + "/api/v1"
KY_UA = ("Mozilla/5.0 (Linux; Android 12; Pixel 6) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
KY_CLIENT_ID = "DEEPSEARCH100-WEB"
KY_PKG = "magnet.kiteyuan.info"
KY_CLIENT_VER = "1.0.0"
KY_RULES_TTL = 6 * 3600
KY_API_TIMEOUT = 12
KY_SEARCH_WAIT = 12
KY_SEARCH_TTL = 150
KY_ID_PREFIX = "ky:"
KY_KW_PREFIX = "kw:"
KY_HOME_TID = "site_search"
KY_RULES_FILE = os.path.join(tempfile.gettempdir(), "kiteyuan_rules.json")
KY_HIST_FILE = os.path.join(tempfile.gettempdir(), "kiteyuan_hist.json")

KY_ENGINES_DEFAULT = ["磁力蜘蛛", "U9A9", "移花宫", "磁力妹妹", "磁力狗",
                      "磁力帝", "磁力狐", "Knaben", "海盗湾"]
KY_HOT_DEFAULT = ["流浪地球", "三体", "狂飙", "繁花", "奥本海默",
                  "沙丘", "庆余年", "哪吒", "复仇者联盟", "权力的游戏"]

_KY = {
    "engines": list(KY_ENGINES_DEFAULT),
    "local_db": True,
    "strict": True,
    "limit": 60,
    "hot": list(KY_HOT_DEFAULT),
    "recent_max": 12,
}

_KY_LOCK = threading.RLock()
_KY_TOKEN = {"token": "", "exp": 0.0, "device": ""}
_KY_RULES = {"regs": [], "ts": 0.0}


def _ky_device():
    with _KY_LOCK:
        if not _KY_TOKEN["device"]:
            try:
                raw = os.urandom(16)
                _KY_TOKEN["device"] = "".join("%02x" % b for b in raw)
            except Exception:
                _KY_TOKEN["device"] = hashlib.md5(
                    ("ky|%s|%d" % (time.time(), id(object())))
                    .encode("utf-8")).hexdigest()
        return _KY_TOKEN["device"]


def _ky_http(path, body=None, method="POST", timeout=KY_API_TIMEOUT,
             token=""):
    url = path if path.startswith("http") else (KY_API + path)
    hdr = {
        "User-Agent": KY_UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
        "Origin": KY_HOST,
        "Referer": KY_HOST + "/",
    }
    if token:
        hdr["X-Captcha-Token"] = token
    data = None
    if body is not None:
        try:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdr["Content-Type"] = "application/json"
        except Exception:
            data = None
    try:
        if requests is not None:
            proxies = None
            if _NET_PROXY:
                proxies = {"http": _NET_PROXY, "https": _NET_PROXY}
            r = requests.request(method, url, data=data, headers=hdr,
                                 timeout=timeout, proxies=proxies)
            return r.status_code, (r.text or "")
        req = urllib.request.Request(url, data=data, method=method,
                                     headers=hdr)
        if _NET_PROXY:
            op = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": _NET_PROXY,
                                             "https": _NET_PROXY}))
            opener = op.open
        else:
            opener = urllib.request.urlopen
        with opener(req, timeout=timeout) as resp:
            return resp.status, (resp.read().decode("utf-8", "ignore") or "")
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read().decode("utf-8", "ignore")
        except Exception:
            return e.code, ""
    except Exception:
        return 0, ""


def _ky_token(force=False):
    with _KY_LOCK:
        now = time.time()
        tok = _KY_TOKEN["token"]
        if tok and not force and now < (_KY_TOKEN["exp"] - 30):
            return tok
        body = {
            "action": "init",
            "client_id": KY_CLIENT_ID,
            "device_id": _ky_device(),
            "meta": {
                "package_name": KY_PKG,
                "timestamp": str(int(now * 1000)),
                "client_version": KY_CLIENT_VER,
            },
        }
        code, txt = _ky_http("/captcha/init", body, "POST", 12)
        j = {}
        if code == 200 and txt:
            try:
                j = json.loads(txt)
            except Exception:
                j = {}
        t = _text(j.get("captcha_token")) if isinstance(j, dict) else ""
        if t:
            _KY_TOKEN["token"] = t
            _KY_TOKEN["exp"] = now + max(60, _int(j.get("expires_in"), 300))
            return t
        _KY_TOKEN["token"] = ""
        _KY_TOKEN["exp"] = 0.0
        return ""


def _ky_api(path, body=None, method="POST", timeout=KY_API_TIMEOUT,
            retry=1):
    last = (0, "")
    for i in range(retry + 1):
        tok = _ky_token(force=(i > 0))
        payload = None
        if method == "POST":
            payload = dict(body) if isinstance(body, dict) else {}
            if tok:
                payload["captcha_token"] = tok
        code, txt = _ky_http(path, payload, method, timeout, tok)
        last = (code, txt)
        if code == 200:
            return code, txt
        if code in (401, 403) and i < retry:
            continue
        break
    return last


def _ky_json(path, body=None, method="POST", timeout=KY_API_TIMEOUT,
             retry=1):
    code, txt = _ky_api(path, body, method, timeout, retry)
    if not txt:
        return {}
    try:
        j = json.loads(txt)
    except Exception:
        return {}
    return j if isinstance(j, dict) else {}


def _ky_rules_disk():
    try:
        if not os.path.exists(KY_RULES_FILE):
            return None
        with open(KY_RULES_FILE, "r", encoding="utf-8") as f:
            j = json.load(f)
        if isinstance(j, dict) and isinstance(j.get("regulars"), list) \
                and j["regulars"]:
            return j
    except Exception:
        pass
    return None


def _ky_rules_save(regs):
    try:
        tmp = KY_RULES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "regulars": regs}, f,
                      ensure_ascii=False)
        try:
            os.replace(tmp, KY_RULES_FILE)
        except Exception:
            pass
    except Exception:
        pass


def _ky_rules(force=False):
    now = time.time()
    with _KY_LOCK:
        regs = _KY_RULES["regs"]
        if regs and not force and now - _KY_RULES["ts"] < KY_RULES_TTL:
            return regs
    disk = _ky_rules_disk()
    if disk and not force and now - float(disk.get("ts") or 0) < KY_RULES_TTL:
        with _KY_LOCK:
            _KY_RULES["regs"] = disk["regulars"]
            _KY_RULES["ts"] = float(disk.get("ts") or 0)
        return disk["regulars"]
    j = _ky_json("/rules/cloud", method="GET", timeout=20)
    regs2 = [r for r in (j.get("regulars") or []) if isinstance(r, dict)]
    if regs2:
        with _KY_LOCK:
            _KY_RULES["regs"] = regs2
            _KY_RULES["ts"] = time.time()
        _ky_rules_save(regs2)
        return regs2
    if disk:
        with _KY_LOCK:
            _KY_RULES["regs"] = disk["regulars"]
            _KY_RULES["ts"] = float(disk.get("ts") or 0)
        return disk["regulars"]
    with _KY_LOCK:
        return _KY_RULES["regs"]


def _ky_engine_map():
    out = {}
    for r in _ky_rules():
        n = _text(r.get("engineName"))
        if not n or n in out:
            continue
        st = _text(r.get("engineStatus")).lower()
        if st and st != "enable":
            continue
        out[n] = r
    return out


def _ky_engines():
    mp = _ky_engine_map()
    picked = []
    for n in (_KY.get("engines") or []):
        r = mp.get(_text(n))
        if r is not None and r not in picked:
            picked.append(r)
    if not picked:
        picked = list(mp.values())[:8]
    return picked


def _ky_engine_reg(name):
    mp = _ky_engine_map()
    return mp.get(_text(name))


def _ky_tokens(q):
    q = _text(q).lower()
    words = [w for w in re.findall(r"[a-z0-9]+", q) if len(w) >= 2]
    grams = []
    for run in re.findall(r"[\u4e00-\u9fff]+", q):
        if len(run) == 1:
            grams.append(run)
        else:
            for i in range(len(run) - 1):
                grams.append(run[i:i + 2])
    return words, grams


def _ky_match(name, q, words, grams):
    if not q:
        return 0.0
    nl = _text(name).lower()
    if not nl:
        return 0.0
    ql = q.lower()
    if ql in nl:
        return 1.0
    parts = []
    for w in words:
        parts.append(1.0 if w in nl else 0.0)
    for g in grams:
        parts.append(1.0 if g in nl else 0.0)
    if not parts:
        return 0.0
    return sum(parts) / float(len(parts))


def _ky_one_search(reg, query, page):
    body = {"query": query, "page": page, "engine_config": reg}
    j = _ky_json("/magnet/search", body, timeout=KY_API_TIMEOUT)
    arr = j.get("results")
    out = []
    if isinstance(arr, list):
        for it in arr:
            if isinstance(it, dict):
                it = dict(it)
                it["_engine"] = _text(reg.get("engineName"))
                out.append(it)
    return out


def _ky_local_search(query, page):
    j = _ky_json("/magnet/search/local", {"query": query, "page": page},
                 timeout=KY_API_TIMEOUT)
    arr = j.get("results")
    out = []
    if isinstance(arr, list):
        for it in arr:
            if isinstance(it, dict):
                it = dict(it)
                it["_engine"] = "本站库"
                out.append(it)
    return out


def _ky_search_raw(query, page=1):
    query = _text(query)
    if not query:
        return []
    jobs = [("remote", reg) for reg in _ky_engines()]
    if _KY.get("local_db", True) and _int(page, 1) <= 1:
        jobs.append(("local", None))
    if not jobs:
        return []
    key = "ky_search|%s|%d" % (query, page)
    hit = _cache_get(key, KY_SEARCH_TTL)
    if hit is not None:
        return hit
    items = []
    if ThreadPoolExecutor is None:
        for kind, reg in jobs:
            try:
                if kind == "local":
                    items.extend(_ky_local_search(query, page))
                else:
                    items.extend(_ky_one_search(reg, query, page))
            except Exception:
                pass
    else:
        ex = ThreadPoolExecutor(max_workers=min(10, len(jobs)))
        futs = []
        try:
            for kind, reg in jobs:
                try:
                    if kind == "local":
                        futs.append(ex.submit(_ky_local_search, query, page))
                    else:
                        futs.append(ex.submit(_ky_one_search, reg, query,
                                              page))
                except Exception:
                    pass
            done = []
            try:
                if _cf_wait is not None:
                    done, _ = _cf_wait(futs, timeout=KY_SEARCH_WAIT)
                else:
                    done = futs
            except Exception:
                done = []
            for f in list(done or []):
                try:
                    items.extend(f.result() or [])
                except Exception:
                    pass
        finally:
            try:
                ex.shutdown(wait=False)
            except Exception:
                pass
    _cache_put(key, items)
    return items


def _ky_norm(items, query, limit=60):
    words, grams = _ky_tokens(query)
    best = {}
    order = []
    for it in (items or []):
        name = _text(it.get("name"))
        if not name:
            continue
        mag = _text(it.get("magnet_url"))
        if not mag.lower().startswith("magnet:"):
            mag = ""
        link = _text(it.get("link"))
        if not mag and link.lower().startswith("magnet:"):
            mag = link
        h = _mag_hash(mag) or _mag_hash(link)
        size = _text(it.get("size"))
        date = _text(it.get("date"))
        rec = {
            "name": name,
            "magnet": mag,
            "link": link,
            "hash": h,
            "size": size,
            "date": date,
            "engine": _text(it.get("_engine")),
            "desc": _text(it.get("description")),
            "bytes": _size_bytes(size),
            "score": _ky_match(name, query, words, grams),
        }
        k = h or (name.lower() + "|" + link)
        prev = best.get(k)
        if prev is None:
            best[k] = rec
            order.append(k)
            continue
        for f in ("magnet", "hash", "link", "date", "desc", "engine"):
            if not prev.get(f) and rec.get(f):
                prev[f] = rec[f]
        if rec.get("score", 0) > prev.get("score", 0):
            prev["score"] = rec["score"]
        if rec.get("bytes", 0) > prev.get("bytes", 0):
            prev["bytes"] = rec["bytes"]
            if rec.get("size"):
                prev["size"] = rec["size"]
    recs = [best[k] for k in order]
    if _KY.get("strict", True):
        nparts = max(1, len(words) + len(grams))
        thr = 0.5 if nparts > 1 else 1.0
        kept = [r for r in recs if r.get("score", 0) >= thr]
        if kept:
            recs = kept
    recs.sort(key=lambda r: (-r.get("score", 0), -r.get("bytes", 0)))
    try:
        cap = max(1, int(limit or 60))
    except Exception:
        cap = 60
    return recs[:cap]


def _ky_vid(rec):
    raw = json.dumps({
        "h": _text(rec.get("hash")),
        "l": _text(rec.get("link")) if not _text(rec.get("hash")) else "",
        "m": _text(rec.get("magnet")) if not _text(rec.get("hash")) else "",
        "e": _text(rec.get("engine")),
        "n": _text(rec.get("name"))[:90],
        "s": _text(rec.get("size")),
        "d": _text(rec.get("date"))[:19],
    }, ensure_ascii=False, separators=(",", ":"))
    b = base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")
    return KY_ID_PREFIX + b.rstrip("=")


def _ky_parse_vid(vid):
    vid = _text(vid)
    if vid.startswith(KY_ID_PREFIX):
        vid = vid[len(KY_ID_PREFIX):]
    if not vid:
        return {}
    pad = "=" * (-len(vid) % 4)
    try:
        raw = base64.urlsafe_b64decode((vid + pad).encode("ascii"))
        j = json.loads(raw.decode("utf-8", "ignore"))
        if isinstance(j, dict):
            return j
    except Exception:
        pass
    return {}


def _ky_vod(rec):
    name = _text(rec.get("name")) or "磁力资源"
    size = _text(rec.get("size"))
    date = _text(rec.get("date"))
    eng = _text(rec.get("engine"))
    remarks = " ".join([x for x in [size, eng, date[:10]] if x])
    info = []
    if rec.get("desc"):
        info.append(_text(rec.get("desc"))[:300])
    if size:
        info.append("大小：" + size)
    if date:
        info.append("日期：" + date[:19])
    if eng:
        info.append("来源：" + eng)
    if rec.get("hash"):
        info.append("哈希：" + _text(rec.get("hash")))
    vod = {
        "vod_id": _ky_vid(rec),
        "vod_name": name,
        "vod_pic": _text(rec.get("pic")),
        "vod_remarks": remarks,
        "vod_content": "\n".join(info),
    }
    if len(date) >= 4 and date[:4].isdigit():
        vod["vod_year"] = date[:4]
    return vod


def _ky_hist_load():
    try:
        if not os.path.exists(KY_HIST_FILE):
            return []
        with open(KY_HIST_FILE, "r", encoding="utf-8") as f:
            j = json.load(f)
        if isinstance(j, list):
            return [_text(x) for x in j if _text(x)][:40]
    except Exception:
        pass
    return []


def _ky_hist_add(kw):
    kw = _text(kw)
    if not kw:
        return
    try:
        cur = [x for x in _ky_hist_load() if x.lower() != kw.lower()]
        cur.insert(0, kw)
        try:
            cur = cur[:max(1, int(_KY.get("recent_max") or 12))]
        except Exception:
            cur = cur[:12]
        with open(KY_HIST_FILE, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False)
    except Exception:
        pass


def _ky_magnet_of(rec):
    h = _text(rec.get("hash"))
    if h:
        name = _text(rec.get("name"))
        m = "magnet:?xt=urn:btih:" + h
        if name:
            m += "&dn=" + urllib.parse.quote(name, safe="")
        return m
    m = _text(rec.get("magnet"))
    if m.lower().startswith("magnet:"):
        return m
    l = _text(rec.get("link"))
    if l.lower().startswith("magnet:"):
        return l
    return ""


def _ky_magnet_line(magnet, label="播放"):
    m = _text(magnet)
    if not m.lower().startswith("magnet:"):
        return ""
    name = _ep_name(label, "播放")
    if "#" in m or "$" in m:
        b64 = base64.b64encode(m.encode("utf-8")).decode("ascii")
        return "%s$mag:%s" % (name, b64)
    return "%s$%s" % (name, _mag_with_trackers(m))


def _ky_detail_by_api(engine, link):
    reg = _ky_engine_reg(engine)
    if reg is None or not link:
        return ""
    j = _ky_json("/magnet/detail", {"link": link, "engineConfig": reg},
                 timeout=KY_API_TIMEOUT)
    m = _text(j.get("magnet_link"))
    if m.lower().startswith("magnet:"):
        return m
    return ""


def _ky_detail_by_page(link):
    if not link or not link.startswith("http"):
        return ""
    code, txt = _ky_http(link, None, "GET", 12)
    if code != 200 or not txt:
        return ""
    m = re.search(r"magnet:\?xt=urn:btih:[A-Za-z0-9]{32,40}[^\"'<>\s]*", txt)
    return m.group(0) if m else ""


def _ky_preview(magnet):
    if not magnet:
        return {}
    j = _ky_json("/magnet/preview", {"magnet_link": magnet}, timeout=12)
    if not isinstance(j, dict) or not j:
        return {}
    data = j.get("data") if isinstance(j.get("data"), dict) else {}
    out = {
        "name": _text(data.get("name") or j.get("name")),
        "count": _int(data.get("count"), 0),
        "size": _int(j.get("size"), 0),
        "shots": [],
    }
    for s in (data.get("screenshots") or []):
        if isinstance(s, dict):
            u = _text(s.get("screenshot"))
            if u.startswith("http"):
                out["shots"].append(u)
        elif isinstance(s, str) and s.startswith("http"):
            out["shots"].append(s)
    return out


class Spider(object):

    def __init__(self):
        self.timeout = TIMEOUT
        self.p6 = None
        self.p115 = None
        self.pgy = None
        self.pkoff = None

    def getName(self):
        return KY_NAME

    def getDependence(self):
        return []

    def init(self, extend=""):
        global _NET_PROXY
        cfg = {}
        if isinstance(extend, dict):
            cfg = extend
        elif isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                cfg = json.loads(extend)
            except Exception:
                cfg = {}
        if not isinstance(cfg, dict):
            cfg = {}

        proxy = _text(cfg.get("proxy") or cfg.get("httpProxy")
                      or cfg.get("proxyUrl"))
        if proxy:
            if not re.match(r"^(http|https|socks4|socks5)://", proxy, re.I):
                proxy = "http://" + proxy
        _NET_PROXY = proxy

        _CONFIG["magnet"] = True
        mode = _text(cfg.get("magnetPlay") or cfg.get("magnet_play")
                     or "bt").lower()
        if mode not in ("auto", "bt", "offline"):
            mode = "bt"
        _CONFIG["magnet_play"] = mode
        _CONFIG["magnet_pan"] = _text(cfg.get("magnetPan")
                                      or cfg.get("magnet_pan")
                                      or "auto").lower()
        if cfg.get("magnetPlayWait") is not None:
            try:
                _CONFIG["magnet_play_wait"] = max(
                    0, min(60, int(cfg.get("magnetPlayWait"))))
            except Exception:
                pass
        if cfg.get("magnet_limit") is not None:
            try:
                _CONFIG["magnet_limit"] = max(
                    0, min(MAG_MAX_ITEMS, int(cfg.get("magnet_limit"))))
            except Exception:
                pass

        eng = cfg.get("engines")
        if eng is None:
            eng = cfg.get("kyEngines")
        if isinstance(eng, str):
            eng = [x.strip() for x in re.split(r"[,，、;\s]+", eng)
                   if x.strip()]
        if isinstance(eng, (list, tuple)) and eng:
            names = [_text(x) for x in eng if _text(x)]
            if names and _text(names[0]).lower() not in ("auto", "自动"):
                _KY["engines"] = names
        _KY["local_db"] = _flag(cfg.get("localDb", cfg.get("local_db")), True)
        _KY["strict"] = _flag(cfg.get("strict"), True)
        if cfg.get("limit") is not None:
            try:
                _KY["limit"] = max(10, min(200, int(cfg.get("limit"))))
            except Exception:
                pass
        hot = cfg.get("hotKeywords")
        if hot is None:
            hot = cfg.get("hot")
        if isinstance(hot, str):
            hot = [x.strip() for x in re.split(r"[,，、;]+", hot) if x.strip()]
        if isinstance(hot, (list, tuple)) and hot:
            words = [_text(x) for x in hot if _text(x)]
            if words:
                _KY["hot"] = words
        if cfg.get("recentMax") is not None:
            try:
                _KY["recent_max"] = max(1, min(30, int(cfg.get("recentMax"))))
            except Exception:
                pass

        _CONFIG["pikpak_offline"] = _flag(cfg.get("pikpakOffline"), True)
        _CONFIG["pikpak_user"] = _text(cfg.get("pikpakUser")
                                       or cfg.get("pikpak_user"))
        _CONFIG["pikpak_pass"] = _text(cfg.get("pikpakPass")
                                       or cfg.get("pikpak_pass"))
        _CONFIG["pikpak_refresh"] = _text(cfg.get("pikpakRefreshToken")
                                          or cfg.get("pikpak_refresh"))
        _CONFIG["pikpak_access"] = _text(cfg.get("pikpakAccessToken"))
        _CONFIG["pikpak_save_path"] = _text(cfg.get("pikpakSavePath"))
        _CONFIG["pikpak_proxy"] = _text(cfg.get("pikpakProxy"))
        _CONFIG["pikpak_stream_proxy"] = _flag(
            cfg.get("pikpakStreamProxy"), True)
        try:
            _apply_pk_proxy(cfg.get("pikpakProxy")
                            if "pikpakProxy" in cfg else None)
        except Exception:
            pass
        _CONFIG["pikpak_prewarm"] = _flag(cfg.get("pikpakPrewarm"), False)

        self.p6 = None
        self.p115 = None
        self.pgy = None
        self.pkoff = None
        try:
            self.p6 = Pan6Spider()
            self.p6.init(cfg)
        except Exception:
            self.p6 = None
        try:
            self.p115 = Pan115Spider()
            self.p115.init(cfg)
        except Exception:
            self.p115 = None
        try:
            self.pgy = PanGuangyaSpider()
            self.pgy.init(cfg)
        except Exception:
            self.pgy = None
        try:
            self.pkoff = _PikpakOffline()
            self.pkoff.init(cfg)
        except Exception:
            self.pkoff = None
        _session()
        return None

    # ---------------- 首页 / 分类 ----------------

    def homeContent(self, filter=None):
        classes = [{"type_id": KY_HOME_TID, "type_name": "站内搜索"}]
        classes += self._pan_classes()
        out = {"class": classes}
        try:
            flt = self._search_filters()
            if flt:
                out["filters"] = {KY_HOME_TID: flt}
        except Exception:
            pass
        return out

    def _search_filters(self):
        vals = [{"n": "最近/热搜", "v": ""}]
        seen = set()
        for kw in list(_ky_hist_load()) + list(_KY.get("hot") or []):
            t = _text(kw)
            k = t.lower()
            if not t or k in seen:
                continue
            seen.add(k)
            vals.append({"n": t[:18], "v": t})
            if len(vals) >= 41:
                break
        if len(vals) <= 1:
            return []
        return [{"key": "kw", "name": "关键词", "value": vals}]

    def _pan_classes(self):
        out = []
        try:
            if self.p6 is not None and (
                    getattr(self.p6, "pan6_user", "")
                    or getattr(self.p6, "access_token", "")):
                out.append({"type_id": "root", "type_name": "6盘"})
        except Exception:
            pass
        try:
            if self.p115 is not None and self.p115._115_browse_enabled():
                out.append({"type_id": PAN115_DIR_PREFIX + "0",
                            "type_name": "115盘"})
        except Exception:
            pass
        try:
            if self.pgy is not None and self.pgy.browse_available():
                out.append({"type_id": GY_DIR_PREFIX, "type_name": "光鸭盘"})
        except Exception:
            pass
        try:
            if self.pkoff is not None and self.pkoff.browse_available():
                out.append({"type_id": PP_DIR_PREFIX,
                            "type_name": "PikPak盘"})
        except Exception:
            pass
        return out

    def homeVideoContent(self):
        return {"list": []}

    def _search_home(self, page):
        items = []
        seen = set()
        if _int(page, 1) > 1:
            return items
        for kw in _ky_hist_load():
            k = kw.lower()
            if k in seen:
                continue
            seen.add(k)
            items.append({
                "vod_id": KY_KW_PREFIX + kw,
                "vod_name": kw,
                "vod_pic": "",
                "vod_remarks": "最近搜索",
                "vod_tag": "folder",
            })
        for kw in (_KY.get("hot") or []):
            t = _text(kw)
            k = t.lower()
            if not k or k in seen:
                continue
            seen.add(k)
            items.append({
                "vod_id": KY_KW_PREFIX + t,
                "vod_name": t,
                "vod_pic": "",
                "vod_remarks": "热门搜索",
                "vod_tag": "folder",
            })
        return items

    def _site_search(self, key, page=1):
        kw = _text(key)
        if not kw:
            return []
        raw = _ky_search_raw(kw, page)
        recs = _ky_norm(raw, kw, _int(_KY.get("limit"), 60))
        return [_ky_vod(r) for r in recs]

    def categoryContent(self, tid, pg=1, filter=None, extend=None):
        tid = _text(tid)
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}
        page = _int(pg, 1) or 1

        try:
            if tid == "root" or tid.startswith(PAN6_BROWSE_PREFIX):
                if self.p6 is None:
                    raise ValueError("6盘未初始化")
                return self.p6.categoryContent(tid, page, filter, extend)
            if tid.startswith(PAN115_DIR_PREFIX):
                if self.p115 is None:
                    raise ValueError("115盘未初始化")
                return self.p115.categoryContent(tid, page, filter, extend)
            if tid.startswith(GY_DIR_PREFIX):
                if self.pgy is None:
                    raise ValueError("光鸭盘未初始化")
                return self.pgy.categoryContent(tid, page, filter, extend)
            if tid.startswith(PP_DIR_PREFIX):
                if self.pkoff is None:
                    raise ValueError("PikPak盘未初始化")
                return self.pkoff.browse_page(
                    tid[len(PP_DIR_PREFIX):].strip(), page)
        except Exception:
            return {"list": [], "page": page, "pagecount": 1,
                    "limit": 0, "total": 0}

        if tid == KY_HOME_TID:
            kw = _text(extend.get("kw"))
            if kw:
                try:
                    _ky_hist_add(kw)
                except Exception:
                    pass
                try:
                    items = self._site_search(kw, page)
                except Exception:
                    items = []
                pages = page + 1 if items else page
                return {"list": items, "page": page,
                        "pagecount": max(1, pages),
                        "limit": len(items) or 30,
                        "total": len(items) * max(1, pages)}
            items = self._search_home(page)
            return {"list": items, "page": page, "pagecount": 1,
                    "limit": len(items) or 20, "total": len(items)}

        if tid.startswith(KY_KW_PREFIX):
            kw = tid[len(KY_KW_PREFIX):]
            try:
                items = self._site_search(kw, page)
            except Exception:
                items = []
            pages = page + 1 if items else page
            return {"list": items, "page": page, "pagecount": max(1, pages),
                    "limit": len(items) or 30,
                    "total": len(items) * max(1, pages)}

        return {"list": [], "page": page, "pagecount": 1, "limit": 0,
                "total": 0}

    # ---------------- 详情 ----------------

    def detailContent(self, ids):
        if isinstance(ids, (list, tuple)):
            vid = _text(ids[0]) if ids else ""
        else:
            vid = _text(ids)

        if (vid.startswith(PAN6_BROWSE_PREFIX)
                or vid.startswith(PAN6_FILE_PREFIX)):
            return self.p6.detailContent([vid]) if self.p6 else {"list": []}
        if (vid.startswith(PAN115_DIR_PREFIX)
                or vid.startswith(PAN115_BFILE_PREFIX)):
            return self.p115.detailContent([vid]) if self.p115 \
                else {"list": []}
        if vid.startswith(GY_DIR_PREFIX) or vid.startswith(GY_BFILE_PREFIX):
            return self.pgy.detailContent([vid]) if self.pgy \
                else {"list": []}
        if (vid.startswith(PP_DIR_PREFIX)
                or vid.startswith(PP_BFILE_PREFIX)):
            if self.pkoff is None:
                return {"list": []}
            if vid.startswith(PP_BFILE_PREFIX):
                return self.pkoff.detail_of(
                    vid[len(PP_BFILE_PREFIX):].strip())
            return self.pkoff.detail_of(
                vid[len(PP_DIR_PREFIX):].strip(), folder=True)

        raw = _ky_parse_vid(vid)
        if not raw:
            return {"list": []}
        rec = {
            "hash": _text(raw.get("h")),
            "magnet": _text(raw.get("m")),
            "link": _text(raw.get("l")),
            "engine": _text(raw.get("e")),
            "name": _text(raw.get("n")),
            "size": _text(raw.get("s")),
            "date": _text(raw.get("d")),
        }

        name = _text(rec.get("name")) or "磁力资源"
        magnet = _ky_magnet_of(rec)
        if not magnet:
            try:
                magnet = _ky_detail_by_api(rec.get("engine"),
                                           rec.get("link"))
            except Exception:
                magnet = ""
        if not magnet:
            try:
                magnet = _ky_detail_by_page(rec.get("link"))
            except Exception:
                magnet = ""
        if not magnet:
            return {"list": [{
                "vod_id": vid,
                "vod_name": name,
                "vod_pic": "",
                "vod_remarks": "磁力解析失败",
                "vod_content": "这条结果的详情页没拿到磁力链接，换一个结果试试。",
                "vod_play_from": "",
                "vod_play_url": "",
            }]}

        h = _mag_hash(magnet)
        size = _text(rec.get("size"))
        date = _text(rec.get("date"))
        eng = _text(rec.get("engine"))
        items = [{"label": name[:36], "hash": h, "magnet": magnet,
                  "size": size, "bytes": _size_bytes(size)}]

        info_extra = []
        try:
            pv = _ky_preview(magnet)
        except Exception:
            pv = {}
        pic = ""
        if pv:
            if pv.get("count"):
                info_extra.append("文件数：%d" % pv["count"])
            if pv.get("size"):
                info_extra.append("总大小：%s" % _format_size(pv["size"]))
            if pv.get("shots"):
                pic = pv["shots"][0]

        froms, urls = [], []

        pan_lines = self._offline_lines(items)
        for _name, _eps in pan_lines:
            if _eps:
                froms.append(_name)
                urls.append("#".join(_eps))

        pp_eps = self._pp_eps(items)
        if pp_eps:
            froms.append("PikPak离线")
            urls.append("#".join(pp_eps))

        if _flag(_CONFIG.get("magnet"), True):
            if _text(_CONFIG.get("magnet_play") or "bt") == "offline" \
                    and self._mag_pan_list() and any(
                        self._pan_ready(k) for k in self._mag_pan_list()):
                b64 = base64.b64encode(magnet.encode("utf-8")).decode("ascii")
                froms.append("磁力离线")
                urls.append("%s$mag:%s" % (_ep_name("离线播放"), b64))
            else:
                line = _ky_magnet_line(magnet, "播放")
                if line:
                    froms.append("磁力")
                    urls.append(line)

        for _name, _ in pan_lines:
            if _name == "6盘":
                self._p6_prewarm_async(items)
            elif _name == "115盘":
                self._p115_prewarm_async(items)

        info = []
        if size:
            info.append("大小：" + size)
        if date:
            info.append("日期：" + date[:19])
        if eng:
            info.append("来源：" + eng)
        if h:
            info.append("哈希：" + h)
        info.extend(info_extra)
        info.append("磁力：" + magnet)

        remarks = " ".join([x for x in [size, eng, date[:10]] if x])
        vod = {
            "vod_id": vid,
            "vod_name": name,
            "vod_pic": pic,
            "vod_remarks": remarks or "磁力",
            "vod_year": date[:4] if len(date) >= 4 and date[:4].isdigit()
            else "",
            "vod_content": "\n".join(info),
            "vod_play_from": "$$$".join(froms),
            "vod_play_url": "$$$".join(urls),
        }
        if not froms:
            vod["vod_remarks"] = (remarks + " 暂无线路").strip()
        return {"list": [vod]}

    # ---------------- 搜索 ----------------

    def searchContent(self, key, quick=False, pg="1"):
        kw = _text(key)
        if not kw:
            return {"list": [], "page": 1, "pagecount": 1, "limit": 0,
                    "total": 0}
        page = _int(pg, 1) or 1
        try:
            _ky_hist_add(kw)
        except Exception:
            pass
        try:
            items = self._site_search(kw, page)
        except Exception:
            items = []
        pages = page + 1 if items else page
        return {"list": items, "page": page, "pagecount": max(1, pages),
                "limit": len(items) or 30, "total": len(items) * max(1, pages)}

    # ---------------- 播放 ----------------

    def playerContent(self, flag, ids, vipFlags=None):
        header = {"User-Agent": KY_UA, "Referer": KY_HOST + "/"}
        pid = _text(ids[0]) if isinstance(ids, (list, tuple)) and ids \
            else _text(ids)

        try:
            if pid.startswith(KY_KW_PREFIX):
                return {"parse": 0, "jx": 0, "url": "", "header": header,
                        "msg": "这是搜索词入口，点进去选片再播放"}
            if pid.startswith((PAN115_DIR_PREFIX, PAN6_BROWSE_PREFIX,
                               GY_DIR_PREFIX, PP_DIR_PREFIX)):
                return {"parse": 0, "jx": 0, "url": "", "header": header,
                        "msg": "这是网盘目录，点进去选中文件再播放"}
            if (pid.startswith(OFF_PREFIX_6PAN) or pid.startswith("pan6off:")
                    or pid.startswith(PAN6_FILE_PREFIX)):
                if self.p6 is None:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "6盘 未初始化"}
                return self.p6.playerContent(flag, ids, vipFlags)
            if (pid.startswith(OFF_PREFIX_115) or pid.startswith("115off:")
                    or pid.startswith(PAN115_FILE_PREFIX)
                    or pid.startswith(PAN115_BFILE_PREFIX)):
                if self.p115 is None:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "115盘 未初始化"}
                return self.p115.playerContent(flag, ids, vipFlags)
            if pid.startswith(OFF_PREFIX_GY) or pid.startswith("gyoff:"):
                if self.pgy is None:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "光鸭盘 未初始化"}
                b64 = pid[len("gyoff:"):] if pid.startswith("gyoff:") \
                    else pid[len(OFF_PREFIX_GY):]
                try:
                    magnet = base64.b64decode(b64.strip().encode("ascii")) \
                        .decode("utf-8")
                except Exception:
                    magnet = ""
                if not magnet:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "光鸭磁力解码失败"}
                return self.pgy.submit_and_play(magnet)
            if pid.startswith(GY_BFILE_PREFIX):
                if self.pgy is None:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "光鸭盘 未初始化"}
                return self.pgy.play_file(
                    pid[len(GY_BFILE_PREFIX):].strip(), readonly=True)
            if pid.startswith(GY_FILE_PREFIX):
                if self.pgy is None:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "光鸭盘 未初始化"}
                return self.pgy.play_file(pid[len(GY_FILE_PREFIX):].strip())
            if pid.startswith(PP_BFILE_PREFIX):
                if self.pkoff is None:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "PikPak 盘 未初始化"}
                return self.pkoff.play_file(
                    pid[len(PP_BFILE_PREFIX):].strip())
            if pid.startswith(OFF_PREFIX_PP) or pid.startswith("ppoff:"):
                if self.pkoff is None:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "PikPak 离线未初始化"}
                b64 = pid[len("ppoff:"):] if pid.startswith("ppoff:") \
                    else pid[len(OFF_PREFIX_PP):]
                try:
                    magnet = base64.b64decode(b64.strip().encode("ascii")) \
                        .decode("utf-8")
                except Exception:
                    magnet = ""
                if not magnet:
                    return {"parse": 0, "jx": 0, "url": "", "header": header,
                            "msg": "PikPak 磁力解码失败"}
                r = self.pkoff.play(magnet)
                if isinstance(r, dict) and r.get("url"):
                    r["url"] = _pk_media_url(
                        r["url"],
                        refresh=lambda: (self.pkoff.play(magnet) or {})
                        .get("url", ""),
                        ua=_PK.ua)
                return r
        except Exception as _e:
            return {"parse": 0, "jx": 0, "url": "", "header": header,
                    "msg": "网盘线路出错: %s" % str(_e)[:60]}

        if pid.startswith("http"):
            out = {"parse": 0, "jx": 0, "playUrl": "", "url": pid,
                   "header": header}
            if ".m3u8" in pid:
                out["format"] = "application/x-mpegURL"
            return out

        if pid.startswith("magnet:"):
            return {"parse": 0, "jx": 0, "playUrl": "",
                    "url": _mag_with_trackers(pid), "header": header}

        if pid.startswith("mag:"):
            b64 = pid[4:]
            pad = "=" * (-len(b64) % 4)
            try:
                murl = base64.b64decode((b64 + pad).encode("ascii")) \
                    .decode("utf-8")
            except Exception:
                murl = ""
            if not murl or not murl.lower().startswith("magnet:"):
                return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                        "header": header, "msg": "磁力链接不规范"}
            return self._magnet_play(murl, header)

        if pid.startswith(KY_ID_PREFIX):
            raw = _ky_parse_vid(pid)
            rec = {
                "hash": _text(raw.get("h")),
                "magnet": _text(raw.get("m")),
                "link": _text(raw.get("l")),
                "engine": _text(raw.get("e")),
                "name": _text(raw.get("n")),
            }
            magnet = _ky_magnet_of(rec)
            if not magnet:
                magnet = _ky_detail_by_api(rec.get("engine"),
                                           rec.get("link")) \
                    or _ky_detail_by_page(rec.get("link"))
            if not magnet:
                return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                        "header": header, "msg": "没拿到磁力链接"}
            return self._magnet_play(magnet, header)

        return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                "header": header, "msg": "无法识别的播放地址"}

    # ---------------- 磁力 → 网盘 / 壳子播放 ----------------

    MAG_PAN_ALIAS = {
        "115": "115", "115pan": "115", "pan115": "115", "115盘": "115",
        "6": "6pan", "6pan": "6pan", "pan6": "6pan", "6盘": "6pan",
        "gy": "gy", "guangya": "gy", "guangyapan": "gy", "光鸭": "gy",
        "pikpak": "pikpak", "pp": "pikpak", "pikpakoff": "pikpak",
        "auto": "auto", "": "auto",
    }

    def _mag_pan_list(self):
        order = ["6pan", "115", "gy", "pikpak"]
        want = self.MAG_PAN_ALIAS.get(
            _text(_CONFIG.get("magnet_pan") or "auto").lower(), "auto")
        if want in order:
            return [want] + [k for k in order if k != want]
        return order

    def _pan_ready(self, key):
        try:
            if key == "115":
                return bool(self.p115 is not None
                            and getattr(self.p115, "enable_offline_115", False)
                            and getattr(self.p115, "cookie", ""))
            if key == "6pan":
                return bool(self.p6 is not None
                            and getattr(self.p6, "enable_offline_pan6", False)
                            and (getattr(self.p6, "pan6_user", "")
                                 or getattr(self.p6, "access_token", "")))
            if key == "gy":
                return bool(self.pgy is not None
                            and getattr(self.pgy, "enable_offline_gy", False)
                            and (getattr(self.pgy, "refresh_token", "")
                                 or getattr(self.pgy, "access_token", "")))
            if key == "pikpak":
                return bool(self.pkoff is not None
                            and getattr(self.pkoff, "enabled", True)
                            and self.pkoff.has_account())
        except Exception:
            return False
        return False

    def _pan_cached_url(self, key, h):
        try:
            if not h:
                return ""
            if key == "pikpak":
                fc = (getattr(self.pkoff, "files", {}) or {}).get(h) or {}
                if fc.get("url") and time.time() < fc.get("expire", 0):
                    return _text(fc.get("url"))
                return ""
            if key == "gy":
                c = (getattr(self.pgy, "_cache_file", {}) or {}).get(h)
                if isinstance(c, dict) and c.get("fid"):
                    return _text(self.pgy._open_url(c.get("fid")))
                return ""
            if key == "115":
                file_cache = getattr(self.p115, "_cache_115_file", {}) or {}
                pc = file_cache.get(h) or file_cache.get(h.upper())
                if pc:
                    self.p115._115_pc_hash[str(pc)] = h
                    r = self.p115.playerContent(
                        0, ["pan115f:%s@%s" % (pc, h)], None)
                    return _text((r or {}).get("url"))
                return ""
            if key == "6pan":
                url_cache = getattr(self.p6, "_cache_pan6_url", {}) or {}
                c = url_cache.get(h) or url_cache.get(h.upper()) or {}
                if _text(c.get("url")) and time.time() < c.get("expire", 0):
                    return _text(c.get("url"))
                file_cache = getattr(self.p6, "_cache_pan6_file", {}) or {}
                fp = file_cache.get(h) or file_cache.get(h.upper())
                if not fp:
                    return ""
                ident, fpath = "", _text(fp)
                if isinstance(fp, dict):
                    ident = _text(fp.get("identity"))
                    fpath = _text(fp.get("path")) or fpath
                if not ident and fpath and self.p6._p6_ensure_login():
                    info = self.p6._p6_file_info(fpath)
                    if info:
                        ident = _text(info.get("identity"))
                        fpath = _text(info.get("path")) or fpath
                if not ident:
                    return ""
                r = self.p6.playerContent(
                    0, ["pan6f:%s|%s" % (ident, fpath)], None)
                return _text((r or {}).get("url"))
        except Exception:
            return ""
        return ""

    def _pan_submit(self, key, magnet, wait):
        try:
            if key == "115" and self.p115 is not None:
                old = getattr(self.p115, "pan115_play_wait", 30)
                try:
                    self.p115.pan115_play_wait = wait
                    r = self.p115._submit_offline_115(magnet)
                finally:
                    self.p115.pan115_play_wait = old
                r = r or {}
                return _text(r.get("url")), _text(r.get("msg"))
            if key == "6pan" and self.p6 is not None:
                old = getattr(self.p6, "pan6_play_wait", 30)
                try:
                    self.p6.pan6_play_wait = wait
                    r = self.p6._submit_offline_pan6(magnet)
                finally:
                    self.p6.pan6_play_wait = old
                r = r or {}
                return _text(r.get("url")), _text(r.get("msg"))
            if key == "gy" and self.pgy is not None:
                r = self.pgy.submit_and_play(magnet, wait=wait) or {}
                return _text(r.get("url")), _text(r.get("msg"))
            if key == "pikpak" and self.pkoff is not None:
                r = self.pkoff.play(magnet, wait=wait) or {}
                return _text(r.get("url")), _text(r.get("msg"))
        except Exception as e:
            return "", "网盘离线出错: %s" % str(e)[:40]
        return "", ""

    def _magnet_play(self, magnet, header):
        h = _mag_hash(magnet)
        mode = _text(_CONFIG.get("magnet_play") or "auto").lower()
        bt_url = _mag_with_trackers(magnet)
        if mode == "bt" or not h:
            return {"parse": 0, "jx": 0, "playUrl": "", "url": bt_url,
                    "header": header}
        pans = [k for k in self._mag_pan_list() if self._pan_ready(k)]
        for k in pans:
            url = self._pan_cached_url(k, h)
            if url:
                return {"parse": 0, "jx": 0, "playUrl": "", "url": url,
                        "header": header}
        if mode == "offline" and not pans:
            return {"parse": 0, "jx": 0, "playUrl": "", "url": bt_url,
                    "header": header,
                    "msg": "没有可用的网盘账号，磁力交给播放器内置下载"}
        try:
            budget = max(0, int(_CONFIG.get("magnet_play_wait") or 0))
        except Exception:
            budget = 15
        note = ""
        for k in pans:
            if budget <= 0:
                break
            url, msg = self._pan_submit(k, magnet, budget)
            if url:
                return {"parse": 0, "jx": 0, "playUrl": "", "url": url,
                        "header": header}
            note = msg or note
        if mode == "offline":
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": header,
                    "msg": (note or "云下载还没好") + "，下完再点一次就能播"}
        return {"parse": 0, "jx": 0, "playUrl": "", "url": bt_url,
                "header": header,
                "msg": note or "磁力已交给播放器内置下载"}

    # ---------------- 网盘离线线路 ----------------

    def _eps_label(self, it, used):
        raw = str(it.get("label") or "")
        safe = "".join(" " if c in "$#&?=:|\\/\n\r\t" else c for c in raw)
        safe = " ".join(safe.split())[:40]
        h = str(it.get("hash") or "")[:8]
        if not safe:
            safe = ("资源[%s]" % h) if h else "资源"
        if safe not in used:
            used.add(safe)
            return safe
        cand = ("%s [%s]" % (safe, h)) if h else safe
        if cand not in used:
            used.add(cand)
            return cand
        n = 2
        while True:
            cand2 = "%s (%d)" % (cand, n)
            if cand2 not in used:
                used.add(cand2)
                return cand2
            n += 1

    def _offline_lines(self, items):
        out = []
        if not items:
            return out
        try:
            if (self.p6 is not None
                    and getattr(self.p6, "enable_offline_pan6", False)
                    and (getattr(self.p6, "pan6_user", "")
                         or getattr(self.p6, "access_token", ""))):
                eps = self._p6_eps(items)
                if eps:
                    out.append(("6盘", eps))
        except Exception:
            pass
        try:
            if (self.p115 is not None
                    and getattr(self.p115, "enable_offline_115", False)
                    and getattr(self.p115, "cookie", "")):
                eps = self._p115_eps(items)
                if eps:
                    out.append(("115盘", eps))
        except Exception:
            pass
        try:
            if (self.pgy is not None
                    and getattr(self.pgy, "enable_offline_gy", False)
                    and getattr(self.pgy, "refresh_token", "")):
                eps = self._pgy_eps(items)
                if eps:
                    out.append(("光鸭盘", eps))
        except Exception:
            pass
        return out

    def _p6_eps(self, items):
        if not items or self.p6 is None:
            return []
        file_cache = getattr(self.p6, "_cache_pan6_file", None) or {}
        eps, used = [], set()
        for it in items:
            label = self._eps_label(it, used)
            fp = file_cache.get(str(it.get("hash") or "").lower())
            if fp:
                eps.append("%s$%s" % (label, _pan6_pid("", fp)))
            else:
                b64 = base64.b64encode(
                    str(it.get("magnet") or "").encode("utf-8")
                ).decode("ascii")
                eps.append("%s$%s%s" % (label, OFF_PREFIX_6PAN, b64))
        return eps

    def _p115_eps(self, items):
        if not items or self.p115 is None:
            return []
        file_cache = getattr(self.p115, "_cache_115_file", None) or {}
        eps, used = [], set()
        for it in items:
            label = self._eps_label(it, used)
            hl = str(it.get("hash") or "").lower()
            pc = file_cache.get(hl)
            if pc:
                try:
                    self.p115._115_pc_hash[str(pc)] = hl
                except Exception:
                    pass
                if hl:
                    eps.append("%s$%s%s@%s"
                               % (label, PAN115_FILE_PREFIX, pc, hl))
                else:
                    eps.append("%s$%s%s" % (label, PAN115_FILE_PREFIX, pc))
            else:
                b64 = base64.b64encode(
                    str(it.get("magnet") or "").encode("utf-8")
                ).decode("ascii")
                eps.append("%s$%s%s" % (label, OFF_PREFIX_115, b64))
        return eps

    def _pgy_eps(self, items):
        if not items or self.pgy is None:
            return []
        eps, used = [], set()
        for it in items:
            label = self._eps_label(it, used)
            b64 = base64.b64encode(
                str(it.get("magnet") or "").encode("utf-8")
            ).decode("ascii")
            eps.append("%s$%s%s" % (label, OFF_PREFIX_GY, b64))
        return eps

    def _pp_eps(self, items):
        if not items or self.pkoff is None:
            return []
        if not getattr(self.pkoff, "enabled", True):
            return []
        if not self.pkoff.has_account():
            return []
        eps, used = [], set()
        for it in items:
            label = self._eps_label(it, used)
            b64 = base64.b64encode(
                str(it.get("magnet") or "").encode("utf-8")
            ).decode("ascii")
            eps.append("%s$%s%s" % (label, OFF_PREFIX_PP, b64))
        if getattr(self.pkoff, "prewarm", False) and items:
            try:
                self.pkoff.prewarm(items[0].get("magnet"))
            except Exception:
                pass
        return eps

    def _p6_prewarm_async(self, items):
        try:
            p6 = getattr(self, "p6", None)
            if p6 is None or not getattr(p6, "enable_offline_pan6", False):
                return
            if not getattr(p6, "enable_offline_prewarm", False):
                return
            try:
                count = int(getattr(p6, "pan6_prewarm_count", 1) or 0)
            except Exception:
                count = 1
            if count <= 0:
                return
            task_cache = getattr(p6, "_cache_pan6_task", {}) or {}
            active = 0
            for t in task_cache.values():
                if isinstance(t, dict) and t.get("state") in (
                        "submitted", "downloading", "resolving"):
                    active += 1
            if active >= PAN6_MAX_TRACKED:
                return
            now = time.time()
            url_cache = getattr(p6, "_cache_pan6_url", {}) or {}
            file_cache = getattr(p6, "_cache_pan6_file", {}) or {}
            last_submit = getattr(p6, "_p6_last_submit", {}) or {}
            for it in (items or [])[:count]:
                h = str(it.get("hash") or "")
                hl = h.lower()
                if not hl:
                    continue
                if url_cache.get(hl) or file_cache.get(hl):
                    continue
                t = task_cache.get(hl)
                if isinstance(t, dict) and t.get("state") in (
                        "submitted", "downloading", "resolving",
                        "done", "failed"):
                    continue
                if now - last_submit.get(hl, 0) < PAN6_SUBMIT_COOLDOWN:
                    continue
                magnet = "magnet:?xt=urn:btih:" + h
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
            p115 = getattr(self, "p115", None)
            if p115 is None or not getattr(p115, "enable_offline_115", False):
                return
            if not getattr(p115, "enable_offline_prewarm", False):
                return
            if not getattr(p115, "cookie", ""):
                return
            try:
                count = int(getattr(p115, "pan115_prewarm_count", 1) or 0)
            except Exception:
                count = 1
            if count <= 0:
                return
            task_cache = getattr(p115, "_cache_115_task", {}) or {}
            active = 0
            for t in task_cache.values():
                if isinstance(t, dict) and t.get("state") in (
                        "submitted", "downloading", "resolving"):
                    active += 1
            if active >= PAN115_MAX_TRACKED:
                return
            now = time.time()
            url_cache = getattr(p115, "_cache_115_url", {}) or {}
            file_cache = getattr(p115, "_cache_115_file", {}) or {}
            last_submit = getattr(p115, "_115_last_submit", {}) or {}
            for it in (items or [])[:count]:
                h = str(it.get("hash") or "")
                hl = h.lower()
                if not hl:
                    continue
                if url_cache.get(hl) or file_cache.get(hl):
                    continue
                t = task_cache.get(hl)
                if isinstance(t, dict) and t.get("state") in (
                        "submitted", "downloading", "resolving",
                        "done", "failed"):
                    continue
                if now - last_submit.get(hl, 0) < PAN115_SUBMIT_COOLDOWN:
                    continue
                magnet = "magnet:?xt=urn:btih:" + h
                try:
                    threading.Thread(target=p115._115_prewarm,
                                     args=(magnet,), daemon=True).start()
                except Exception:
                    return
                break
        except Exception:
            pass

    # ---------------- 其它 ----------------

    def localProxy(self, param):
        if isinstance(param, str):
            try:
                param = json.loads(param)
            except Exception:
                param = {}
        if not isinstance(param, dict):
            param = {}
        url = _text(param.get("url"))
        if "@" in url:
            url = url.split("@", 1)[0]
        if not url.startswith("http"):
            return [404, "text/plain", b"Not Found", {}]
        try:
            sess = _session()
            if sess is not None:
                r = sess.get(url, timeout=self.timeout, headers=_headers())
                status, body = r.status_code, r.content
                mime = r.headers.get("Content-Type") or ""
            else:
                req = urllib.request.Request(url, headers=_headers())
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    status, body = 200, resp.read()
                    mime = resp.headers.get("Content-Type") or ""
            if status != 200:
                return [status, "text/plain", b"proxy error", {}]
            if not mime:
                mime = "application/octet-stream"
            return [200, mime, body, {"Access-Control-Allow-Origin": "*"}]
        except Exception:
            return [502, "text/plain", b"proxy error", {}]

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        return False

    def action(self, action):
        return {}

    def destroy(self):
        for _obj in (getattr(self, "p6", None), getattr(self, "p115", None),
                     getattr(self, "pgy", None)):
            try:
                if _obj is not None:
                    _obj.destroy()
            except Exception:
                pass
        with _CACHE_LOCK:
            _CACHE.clear()
        return None


if __name__ == "__main__":
    sp = Spider()
    sp.init("")
    print("== homeContent ==")
    hc = sp.homeContent()
    print([c["type_name"] for c in hc["class"]])
    print("== 站内搜索首页 ==")
    sh = sp.categoryContent(KY_HOME_TID, 1)
    for v in sh["list"][:8]:
        print(" ", v["vod_id"], v["vod_name"], v["vod_remarks"])
    print("== 搜索 ==")
    sc = sp.searchContent("流浪地球")
    print("hits", len(sc["list"]))
    for v in sc["list"][:5]:
        print(" ", v["vod_name"][:50], "|", v["vod_remarks"])
    if sc["list"]:
        d = sp.detailContent([sc["list"][0]["vod_id"]])["list"][0]
        print("== 详情 ==")
        print(d["vod_name"][:60], "|", d["vod_remarks"])
        print("lines:", d["vod_play_from"])
        for f, u in zip(d["vod_play_from"].split("$$$"),
                        d["vod_play_url"].split("$$$")):
            print("  [%s] %s" % (f, u[:90]))
        ep = d["vod_play_url"].split("$$$")[0].split("#")[0].split("$", 1)[1]
        print("play:", sp.playerContent("磁力", ep))
