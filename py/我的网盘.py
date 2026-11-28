# -*- coding: utf-8 -*-
# 「盘」我的网盘（夸克/UC/115 浏览自己网盘）
# 零依赖单文件：底座 + 夸克/UC/115 三个驱动都在这一个文件里，不用任何第三方库，
# 客户端只要把这一个文件丢进去就能跑。要改 cookie 去配置的 ext 里改，别改这里。
# 用法：首页三个分类，进分类看根目录，点文件夹把视频按集数排好，点开直接播。

import base64
import gzip
import hashlib
import json
import os
import re
import ssl
import time
import types
import urllib.error
import urllib.parse
import urllib.request
import zlib

# ======================= 内联模块 =======================

_PB_SRC = r'''# -*- coding: utf-8 -*-
"""网盘驱动公共底座（只用标准库，客户端的 py 环境不需要装的任何东西）

对应原来 js 里的 lib/utils.js + lib/localCache.js：
    http() / req()  ->  http()
    CryptoJS.MD5    ->  md5_hex()
    CryptoJS.SHA256 ->  sha256_hex()
    local.get/set   ->  kv_get / kv_set
"""

import gzip
import hashlib
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

UA_PC = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

_DEBUG = True


def log(*a):
    if not _DEBUG:
        return
    try:
        print("[pan]", *[str(x)[:300] for x in a])
    except Exception:
        pass


# ------------------------------------------------------------------ 缓存
try:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
except NameError:  # 内联成单文件后没有 __file__
    _BASE_DIR = "."
_CACHE_FILE = os.path.join(_BASE_DIR, ".pan_cache.json")
_MEM = None


def _load_cache():
    global _MEM
    if _MEM is None:
        try:
            with open(_CACHE_FILE, encoding="utf-8") as f:
                _MEM = json.load(f)
        except Exception:
            _MEM = {}
    return _MEM


def kv_set(key, val):
    c = _load_cache()
    c[key] = val
    try:
        with open(_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(c, f)
    except Exception:
        pass


def kv_get(key, default=""):
    return _load_cache().get(key, default)


# ------------------------------------------------------------------ 编解码
def md5_hex(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return hashlib.md5(s).hexdigest()


def sha256_hex(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return hashlib.sha256(s).hexdigest()


def jloads(s, default=None):
    if isinstance(s, (dict, list)):
        return s
    if not isinstance(s, str):
        return default
    try:
        return json.loads(s)
    except Exception:
        return default


def jdumps(o):
    return json.dumps(o, ensure_ascii=False)


def to_query(obj):
    parts = []
    for k, v in obj.items():
        if v is None:
            continue
        parts.append("%s=%s" % (k, urllib.parse.quote(str(v), safe="")))
    return "&".join(parts)


# ------------------------------------------------------------------ 网络
class Resp(object):
    __slots__ = ("code", "content", "headers", "url")

    def __init__(self, code, content, headers, url=""):
        self.code = code
        self.content = content
        self.headers = headers
        self.url = url

    def json(self, default=None):
        return jloads(self.content, default)

    def __repr__(self):
        return "<Resp %s %s>" % (self.code, (self.content or "")[:80])


def _mk_request(url, method="GET", headers=None, body=None):
    h = {"User-Agent": UA_PC, "Accept": "*/*", "Accept-Encoding": "gzip, deflate"}
    if headers:
        for k, v in headers.items():
            if v is None:
                continue
            h[k] = v
    # header 名大小写不敏感，统一防止重复
    data = None
    if body is not None:
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
            if not any(k.lower() == "content-type" for k in h):
                h["Content-Type"] = "application/json"
        if isinstance(body, str):
            body = body.encode("utf-8")
        data = body
        if method.upper() == "GET":
            method = "POST"
    req = urllib.request.Request(url, data=data, headers=h, method=method.upper())
    return req


def http(url, method="GET", headers=None, body=None, data=None,
         timeout=25, retry=1, raw=False):
    """统一请求。data= 等价于原 js 的 data（自动 JSON 序列化）."""
    if data is not None and body is None:
        body = data
    last = None
    for _ in range(max(1, retry + 1)):
        try:
            req = _mk_request(url, method, headers, body)
            with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
                content = r.read()
                enc = (r.headers.get("Content-Encoding") or "").lower()
                if enc == "gzip":
                    try:
                        content = gzip.decompress(content)
                    except Exception:
                        pass
                elif enc == "deflate":
                    try:
                        content = zlib.decompress(content)
                    except Exception:
                        pass
                hs = {k.lower(): v for k, v in r.headers.items()}
                if raw:
                    return Resp(r.status, content, hs, url)
                try:
                    text = content.decode("utf-8")
                except Exception:
                    text = content.decode("utf-8", "ignore")
                return Resp(r.status, text, hs, url)
        except urllib.error.HTTPError as e:
            try:
                txt = e.read()
                enc = (e.headers.get("Content-Encoding") or "").lower()
                if enc == "gzip":
                    txt = gzip.decompress(txt)
                txt = txt.decode("utf-8", "ignore")
            except Exception:
                txt = ""
            hs = {k.lower(): v for k, v in (e.headers or {}).items()}
            # 4xx 也把 body 交回去，网盘接口经常用 body 里的 code 表达业务错误
            return Resp(e.code, txt, hs, url)
        except Exception as e:
            last = e
            time.sleep(0.6)
    log("http fail", url[:120], last)
    return Resp(0, "", {}, url)


def req(url, **kw):
    return http(url, **kw)


# ------------------------------------------------------------------ 视频判定
VIDEO_EXT = re.compile(r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|m3u8|rmvb|webm|mpg|mpeg|iso)$", re.I)
MUSIC_EXT = re.compile(r"\.(mp3|flac|wav|aac|m4a|ape|ogg)$", re.I)


def is_video(name):
    return bool(VIDEO_EXT.search(name or ""))


def is_video_or_music(name):
    return bool(VIDEO_EXT.search(name or "") or MUSIC_EXT.search(name or ""))


_EP_PAT = re.compile(r"(?:S(\d{1,2}))?[Ee](\d{1,4})|第(\d{1,4})[集话期]|(\d{1,4})\.(?:mp4|mkv|avi|ts|m3u8)", re.I)


def _ep_key(name):
    m = _EP_PAT.search(name or "")
    if not m:
        return (0, 0)
    if m.group(1) or m.group(2):
        return (int(m.group(1) or 0), int(m.group(2)))
    if m.group(3):
        return (0, int(m.group(3)))
    if m.group(4):
        return (0, int(m.group(4)))
    return (0, 0)


def sort_video_list(lst, name_key="file_name"):
    """剧集自然排序：季+集升序，认不出集数的排后面保持原序。"""
    if not lst:
        return []
    out = []
    for i, v in enumerate(lst):
        n = v.get(name_key) or v.get("file_name") or v.get("name") or ""
        out.append((_ep_key(n), i, v))
    out.sort(key=lambda x: (x[0][0], x[0][1], x[1]))
    return [x[2] for x in out]


def fmt_size(n):
    try:
        n = float(n)
    except Exception:
        return ""
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return ("%.1f%s" % (n, u)) if u != "B" else ("%d%s" % (n, u))
        n /= 1024.0
    return "%.1fPB" % n


def fmt_video_name(name, size=None):
    base = re.sub(r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|rmvb|webm)$", "", name or "", flags=re.I)
    base = re.sub(r"[\[\]【】]", " ", base)
    base = re.sub(r"\s+", " ", base).strip()
    if size:
        return "%s (%s)" % (base, fmt_size(size))
    return base


def is_url_like(v):
    """cookie 值到底是内容还是文件地址 —— 本地包里这个判断必须收紧，
    否则 cookie 里的 / 会被当网址去请求。"""
    if not isinstance(v, str):
        return False
    s = v.strip()
    return (s.startswith("http://") or s.startswith("https://")
            or s.startswith("./") or s.startswith("../")
            or s.startswith("file://") or s.endswith(".txt") or s.endswith(".json"))


def read_ext_value(v):
    """把 ext 里的一项解析成文本内容：是文件地址就去读，不是就直接当内容。"""
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return jdumps(v)
    if not isinstance(v, str):
        return str(v)
    if is_url_like(v):
        r = http(v, timeout=15)
        return (r.content or "").strip()
    return v.strip()
'''

_QUARK_SRC = r'''# -*- coding: utf-8 -*-
"""夸克网盘驱动（js 版 lib/quarkApi.js 的等价 py 实现）

链路：分享链接 -> token -> 遍历分享目录 -> 拿 fid/fid_token -> 转存到 ftv-cache -> 取播放直链
"""

import re
import time

try:
    from .pan_base import (http, jloads, jdumps, kv_get, kv_set, log, to_query,
                           sort_video_list, fmt_video_name, is_video_or_music)
except ImportError:
    from pan_base import (http, jloads, jdumps, kv_get, kv_set, log, to_query,
                          sort_video_list, fmt_video_name, is_video_or_music)

HOST = "https://pan.quark.cn/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CACHE_FOLDER = "ftv-cache"

_KEEP_CK = {"__puus", "_UP_A4A_11_", "__uid", "__kp", "__pus", "tfstk"}


def prune_cookie(s):
    if not s:
        return ""
    out = {}
    for item in s.split(";"):
        item = item.strip()
        if not item or "=" not in item:
            continue
        k, v = item.split("=", 1)
        k, v = k.strip(), v.strip()
        if k.lower() in ("path", "domain", "expires", "max-age", "samesite", "secure", "httponly"):
            continue
        if k in _KEEP_CK or v:
            out[k] = v
    return "; ".join("%s=%s" % (k, v) for k, v in out.items())


def parse_share(url):
    """从夸克分享链接里取 shareId 和 4~6 位密码。"""
    if not url:
        return ("", "")
    m = re.search(r"/s/([^/?#]+)", url)
    sid = m.group(1) if m else ""
    pwd = ""
    m2 = re.search(r"[?&]pwd=([a-zA-Z0-9]{4,6})(?=[&#]|\s|$)", url)
    if m2:
        pwd = m2.group(1)
    return (sid, pwd)


def is_quark_link(url):
    return isinstance(url, str) and bool(re.search(r"pan\.quark\.cn/s/[a-zA-Z0-9]+", url or ""))


class Quark(object):
    ENABLE_ALL_RESOLUTIONS = False
    RES_NAME = {"4k": "4K", "super": "超清", "high": "高清", "low": "标清"}

    def __init__(self, cookie=""):
        self._cookie = ""
        self._last = 0
        self._interval = 15 * 60
        if cookie:
            self.set_cookie(cookie)

    # ---------------- cookie ----------------
    def set_cookie(self, cookie):
        ck = (cookie or "").replace("\r", "").replace("\n", "").strip()
        if ck:
            ck = self._refresh(ck) or ck
        self._cookie = prune_cookie(ck)
        self._last = int(time.time())
        kv_set("quarkcookie", self._cookie)
        log("夸克 cookie 长度", len(self._cookie))

    def get_cookie(self):
        if not self._cookie:
            self._cookie = kv_get("quarkcookie", "")
        if not self._cookie:
            return ""
        now = int(time.time())
        if now - self._last < self._interval:
            return self._cookie
        new = self._refresh(self._cookie)
        if new:
            self._last = now
            if new != self._cookie:
                self._cookie = new
                kv_set("quarkcookie", new)
            return new
        self._cookie = ""
        kv_set("quarkcookie", "")
        return ""

    def _refresh(self, ck):
        """换一次 __puus，延长会话寿命。"""
        if not ck:
            return ""
        r = http("https://drive-pc.quark.cn/1/clouddrive/devices/ever_login"
                 "?pr=ucpro&fr=pc&uc_param_str=&device_platform=PC_APP",
                 headers={"Cookie": ck, "Referer": "https://pan.quark.cn/"})
        d = r.json({}) or {}
        if d.get("status") == 401:
            log("夸克 cookie 已彻底失效 401")
            return ""
        sc = r.headers.get("set-cookie") or ""
        m = re.search(r"__puus=([^;]+)", sc)
        if m:
            new = m.group(1)
            if "__puus=" in ck:
                ck = re.sub(r"__puus=[^;]*", "__puus=" + new, ck)
            else:
                ck += "; __puus=" + new
        return prune_cookie(ck)

    def headers(self):
        return {"User-Agent": UA, "Cookie": self.get_cookie(), "Referer": HOST}

    def check(self):
        if not self.get_cookie():
            return (False, "未配置或已失效")
        r = http("https://drive-pc.quark.cn/1/clouddrive/member?pr=ucpro&fr=pc&uc_param_str="
                 "&fetch_subscribe=true&_ch=home&fetch_identity=true", headers=self.headers())
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            return (False, "Cookie 已失效(401)")
        return (True, "有效")

    # ---------------- 分享 ----------------
    def get_stoken(self, share_link):
        sid, pwd = parse_share(share_link)
        if not sid:
            return ("", "", "未找到 shareId")
        r = http("https://drive-h.quark.cn/1/clouddrive/share/sharepage/token?pr=ucpro&fr=pc&uc_param_str=",
                 method="POST", headers=self.headers(), data={"pwd_id": sid, "passcode": pwd})
        d = r.json({}) or {}
        st = (d.get("data") or {}).get("stoken") or ""
        return (sid, st, d.get("message") or "")

    def share_detail(self, share_id, stoken, pdir_fid="0"):
        params = {"pr": "ucpro", "fr": "pc", "uc_param_str": "", "ver": "2",
                  "pwd_id": share_id, "stoken": stoken, "pdir_fid": pdir_fid,
                  "force": "0", "_page": "1", "_size": "200",
                  "_sort": "file_type:asc,file_name:asc"}
        url = "https://drive-h.quark.cn/1/clouddrive/share/sharepage/detail?" + to_query(params)
        r = http(url, headers=self.headers())
        return r.json({}) or {}

    def scan_share(self, share_link):
        """遍历分享目录取所有视频；返回 (影片名, [视频项])"""
        sid, stoken, msg = self.get_stoken(share_link)
        if not stoken:
            if "密码" in (msg or "") or "passcode" in (msg or ""):
                raise RuntimeError("分享链接需要提取码，请带上 ?pwd=xxxx 一起发")
            raise RuntimeError(msg or "获取分享 token 失败（链接可能已失效）")
        movie = ""
        videos = []
        queue = ["0"]
        seen = set()
        while queue:
            fid = queue.pop(0)
            if fid in seen:
                continue
            seen.add(fid)
            d = self.share_detail(sid, stoken, fid)
            if d.get("status") != 200 or d.get("code") != 0:
                continue
            for it in ((d.get("data") or {}).get("list") or []):
                if it.get("dir"):
                    if not movie or fid == "0":
                        movie = it.get("file_name") or movie
                    queue.append(it.get("fid"))
                elif is_video_or_music(it.get("file_name") or ""):
                    videos.append({
                        "fid": it.get("fid"),
                        "file_name": it.get("file_name") or "",
                        "pdir_fid": it.get("pdir_fid") or "",
                        "size": it.get("size") or 0,
                        "share_fid_token": it.get("share_fid_token") or "",
                        "shareId": sid,
                        "stoken": stoken,
                    })
        if not movie and videos:
            movie = re.sub(r"\.\w+$", "", videos[0]["file_name"])
        return (movie, videos)

    # ---------------- 自己网盘 ----------------
    def _req_json(self, url, method="GET", data=None):
        r = http(url, method=method, headers=self.headers(), data=data)
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            raise RuntimeError("夸克网盘 Cookie 已失效(401)，请重新登录")
        return d

    def list_files(self, pdir_fid="0", size=200, page=1):
        url = ("https://drive-pc.quark.cn/1/clouddrive/file/sort?pr=ucpro&fr=pc&uc_param_str="
               "&pdir_fid=%s&_page=%s&_size=%s&_fetch_total=1&_fetch_sub_dirs=0"
               "&_sort=file_type:asc,updated_at:desc&fetch_all_file=1&fetch_risk_file_name=1"
               % (pdir_fid, page, size))
        d = self._req_json(url)
        return (d.get("data") or {}).get("list") or []

    def find_folder(self, name, pdir_fid="0"):
        for it in self.list_files(pdir_fid):
            if it.get("dir") and it.get("file_name") == name:
                return it.get("fid")
        return ""

    def delete(self, fids):
        if not fids:
            return False
        d = self._req_json("https://drive-pc.quark.cn/1/clouddrive/file/delete?pr=ucpro&fr=pc&uc_param_str=",
                           method="POST",
                           data={"action_type": 2, "filelist": list(fids), "exclude_fids": []})
        return d.get("status") == 200 and d.get("code") == 0

    def create_folder(self, name, pdir_fid="0"):
        old = self.find_folder(name, pdir_fid)
        if old:
            self.delete([old])
        d = self._req_json("https://drive-pc.quark.cn/1/clouddrive/file?pr=ucpro&fr=pc&uc_param_str=",
                           method="POST",
                           data={"pdir_fid": pdir_fid, "file_name": name,
                                 "dir_path": "", "dir_init_lock": False})
        if d.get("status") == 200 and d.get("code") == 0 and d.get("data"):
            return d["data"].get("fid")
        raise RuntimeError("夸克创建文件夹失败: %s" % (d.get("message") or "未知"))

    def save(self, fid, share_fid_token, pdir_fid, share_id, stoken, to_pdir_fid="0"):
        d = self._req_json("https://drive-h.quark.cn/1/clouddrive/share/sharepage/save?pr=ucpro&fr=pc&uc_param_str=",
                           method="POST",
                           data={"fid_list": [fid], "fid_token_list": [share_fid_token],
                                 "pdir_fid": pdir_fid, "pwd_id": share_id, "scene": "link",
                                 "stoken": stoken, "to_pdir_fid": to_pdir_fid})
        tr = ((d.get("data") or {}).get("task_resp") or {})
        inner = tr.get("data") or {}
        sa = inner.get("save_as") or {}
        fids = sa.get("save_as_top_fids") or sa.get("save_as_select_top_fids") or []
        if fids:
            return fids[0]
        raise RuntimeError("夸克转存失败: %s" % (d.get("message") or "未知"))

    def play_urls(self, fid):
        d = self._req_json("https://drive-pc.quark.cn/1/clouddrive/file/v2/play?pr=ucpro&fr=pc&uc_param_str=",
                           method="POST",
                           data={"fid": fid, "resolutions": "normal,low,high,super,2k,4k",
                                 "supports": "fmp4"})
        data = d.get("data") or {}
        vl = data.get("video_list") or []
        for v in vl:
            v["file_name"] = data.get("file_name")
        return vl

    def best_url(self, fid, resolution="4k"):
        vl = self.play_urls(fid)
        if not vl:
            raise RuntimeError("夸克获取播放链接失败")
        for v in vl:
            if v.get("resolution") == resolution and (v.get("video_info") or {}).get("url"):
                return v["video_info"]["url"]
        for v in vl:
            if (v.get("video_info") or {}).get("url"):
                return v["video_info"]["url"]
        raise RuntimeError("夸克直链为空")

    def play_from_info(self, info, resolution=None):
        if isinstance(info, str):
            info = jloads(info, {}) or {}
        res = resolution or info.get("res") or "4k"
        folder = self.create_folder(CACHE_FOLDER)
        new_fid = self.save(info.get("fid"), info.get("share_fid_token", ""),
                            info.get("pdir_fid") or "0", info.get("shareId"),
                            info.get("stoken"), folder)
        url = self.best_url(new_fid, res)
        return jdumps({"parse": 0, "url": url, "header": self.headers()})


# ------------------------------------------------------------------ 全局单例
_Q = None


def get(cookie=None):
    global _Q
    if _Q is None:
        _Q = Quark(cookie or "")
    elif cookie:
        _Q.set_cookie(cookie)
    return _Q


def detail_from_links(links, custom=None, resolution_list=None):
    """把一批夸克分享链接变成标准 vod 结构（vod_play_from / vod_play_url）"""
    q = get()
    if isinstance(links, str):
        links = [links]
    play_from, play_url = [], []
    vod_name, content = "", ""
    ok = 0
    for i, link in enumerate(links):
        try:
            movie, videos = q.scan_share(link)
        except Exception as e:
            log("夸克链接失败", link[:60], e)
            continue
        if not videos:
            continue
        ok += 1
        if not vod_name:
            vod_name = movie or "夸克视频"
        content += link + "\n"
        vids = sort_video_list(videos)
        resolutions = resolution_list or (list(Quark.RES_NAME.keys()) if q.ENABLE_ALL_RESOLUTIONS else ["4k"])
        for rk in resolutions:
            urls = []
            for v in vids:
                obj = {"pan": "quark", "fid": v["fid"], "share_fid_token": v["share_fid_token"],
                       "pdir_fid": v["pdir_fid"], "shareId": v["shareId"], "stoken": v["stoken"]}
                if q.ENABLE_ALL_RESOLUTIONS:
                    obj["res"] = rk
                urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
            if urls:
                prefix = ("夸克#%d" % (i + 1)) if len(links) > 1 else "夸克"
                tag = "%s (%d)" % (prefix, len(vids))
                if q.ENABLE_ALL_RESOLUTIONS:
                    tag += "-" + Quark.RES_NAME.get(rk, rk)
                play_from.append(tag)
                play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("夸克：没有解析出可播放的视频（链接失效 / 需要提取码）")
    return {"vod_name": vod_name or "夸克视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}
'''

_UC_SRC = r'''# -*- coding: utf-8 -*-
"""UC 网盘驱动（js 版 lib/ucApi.js 的等价 py 实现）

两条线：
1) 免登录直链：不用 cookie，拿分享的 stoken 直接请求 file/download（微信端/PC端两个入口都试）
2) 转存播放：有 cookie 时转存到自己目录再取直链（含 4K/超清多线路）
"""

import re
import time

try:
    from .pan_base import (http, jloads, jdumps, kv_get, kv_set, log,
                           sort_video_list, fmt_video_name, is_video, VIDEO_EXT, md5_hex, sha256_hex)
except ImportError:
    from pan_base import (http, jloads, jdumps, kv_get, kv_set, log,
                          sort_video_list, fmt_video_name, is_video, VIDEO_EXT, md5_hex, sha256_hex)

API = "https://pc-api.uc.cn/1/clouddrive/"
PR = "pr=UCBrowser&fr=pc&sys=darwin&ve=1.8.6"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "uc-cloud-drive/2.5.20 Chrome/100.0.4896.160 Electron/18.3.5.4-b478491100 "
      "Safari/537.36 Channel/pckk_other_ch")
UA_PLAY = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "uc-cloud-drive/1.8.5 Chrome/100.0.4896.160 Electron/18.3.5.16-b62cf9c50d "
           "Safari/537.36 Channel/ucpan_other_ch")

SAVE_DIR_NAME = "ok影视"
_KEEP = ("__puus", "_UP_A4A_11_", "__uid", "__kp", "__pus", "tfstk")


def prune_cookie(s):
    if not s:
        return ""
    out = {}
    for item in s.split(";"):
        item = item.strip()
        if not item or "=" not in item:
            continue
        k, v = item.split("=", 1)
        k, v = k.strip(), v.strip()
        if k.lower() in ("path", "domain", "expires", "max-age", "samesite", "secure", "httponly"):
            continue
        if k in _KEEP or v:
            out[k] = v
    return "; ".join("%s=%s" % (k, v) for k, v in out.items())


def parse_share(url):
    """drive.uc.cn/s/xxx?pwd=abcd"""
    if not isinstance(url, str):
        return ("", "")
    m = re.search(r"drive\.uc\.cn/s/([^\\|#/?\s]+)", url)
    sid = m.group(1) if m else ""
    pwd = ""
    m2 = re.search(r"(?:pwd|passcode|提取码|密码)[=:\s]+([a-zA-Z0-9]+)", url)
    if m2:
        pwd = m2.group(1)
    return (sid, pwd)


def is_uc_link(url):
    return isinstance(url, str) and bool(re.search(r"drive\.uc\.cn/s/[^\\|#/?\s]+", url))


class UC(object):
    def __init__(self, cookie=""):
        self._cookie = ""
        self._share_token = {}
        self._nolongin_cache = {}
        self._save_dir = None
        if cookie:
            self.set_cookie(cookie)

    # ---------------- 基础 ----------------
    def set_cookie(self, ck):
        self._cookie = prune_cookie((ck or "").replace("\r", "").replace("\n", "").strip())
        kv_set("uc_cookie", self._cookie)
        log("UC cookie 长度", len(self._cookie))

    def get_cookie(self):
        if not self._cookie:
            self._cookie = kv_get("uc_cookie", "")
        return self._cookie

    def headers(self, extra=None):
        h = {"User-Agent": UA, "Referer": "https://drive.uc.cn",
             "Content-Type": "application/json",
             "Accept": "application/json, text/plain, */*"}
        ck = self.get_cookie()
        if ck:
            h["Cookie"] = ck
        if extra:
            h.update(extra)
        return h

    def play_headers(self):
        ck = self.get_cookie()
        if not ck:
            return {"Referer": "https://drive.uc.cn/", "User-Agent": UA_PLAY}
        keep = [x.strip() for x in ck.split(";") if any(k in x for k in _KEEP)]
        return {"Cookie": "; ".join(keep), "Referer": "https://drive.uc.cn/", "User-Agent": UA_PLAY}

    def _share_api(self, path, data=None, method="post", retry=3):
        url = API + path.lstrip("/")
        for i in range(retry):
            if method == "get":
                r = http(url, headers=self.headers(), timeout=25)
            else:
                r = http(url, method="POST", headers=self.headers(), data=data, timeout=25)
            d = r.json({}) or {}
            if d:
                return d
            time.sleep(1)
        return {}

    def _api(self, path, data=None, method="post", retry=3):
        url = API + path.lstrip("/")
        for i in range(retry):
            if method == "get":
                r = http(url, headers=self.headers(), timeout=25)
            else:
                r = http(url, method="POST", headers=self.headers(), data=data, timeout=25)
            if r.code == 401:
                log("UC 登录失效")
                return {}
            sc = r.headers.get("set-cookie") or ""
            m = re.search(r"__puus=([^;]+)", sc)
            if m and self.get_cookie() and "__puus=" in self.get_cookie():
                old = re.search(r"__puus=([^;]+)", self.get_cookie())
                if old and old.group(1) != m.group(1):
                    self.set_cookie(re.sub(r"__puus=[^;]+", "__puus=" + m.group(1), self.get_cookie()))
            d = r.json({}) or {}
            if d:
                return d
            time.sleep(1)
        return {}

    # ---------------- 分享 ----------------
    def get_share_token(self, share_id, pwd=""):
        if share_id in self._share_token:
            return self._share_token[share_id]
        d = self._share_api("share/sharepage/token?pr=UCBrowser&fr=pc",
                            {"pwd_id": share_id, "passcode": pwd or ""})
        data = d.get("data") or {}
        if data.get("stoken"):
            self._share_token[share_id] = data
            return data
        log("UC token 失败", jdumps(d)[:200])
        return None

    def scan_share(self, share_url):
        sid, pwd = parse_share(share_url)
        if not sid:
            raise RuntimeError("不是有效的 UC 分享链接")
        td = self.get_share_token(sid, pwd)
        if not td:
            raise RuntimeError("UC 分享 token 获取失败（链接失效或需要提取码）")
        stoken = td.get("stoken")
        title = td.get("title") or ""
        videos = []
        queue = ["0"]
        seen = set()
        while queue:
            fid = queue.pop(0)
            if fid in seen:
                continue
            seen.add(fid)
            page = 1
            while True:
                path = ("share/sharepage/detail?pr=UCBrowser&fr=pc&pwd_id=%s&stoken=%s"
                        "&pdir_fid=%s&force=0&_page=%d&_size=100&_sort=file_type:asc,file_name:asc"
                        % (sid, stoken, fid, page))
                d = self._share_api(path, None, "get")
                items = (d.get("data") or {}).get("list") or []
                if not items:
                    break
                for it in items:
                    if it.get("dir") is True:
                        if page == 1:
                            queue.append(it.get("fid"))
                    elif it.get("file") is True or is_video(it.get("file_name") or ""):
                        if not is_video(it.get("file_name") or "") and it.get("obj_category") != "video":
                            continue
                        if int(it.get("size") or 0) < 5 * 1024 * 1024:
                            continue
                        videos.append({
                            "fid": it.get("fid") or "",
                            "file_name": it.get("file_name") or "",
                            "size": it.get("size") or 0,
                            "pdir_fid": it.get("pdir_fid") or "",
                            "shareId": sid,
                            "stoken": stoken,
                            "share_fid_token": it.get("share_fid_token") or "",
                        })
                total = (d.get("metadata") or {}).get("_total") or 0
                if page >= (total + 99) // 100:
                    break
                page += 1
        return (title, videos)

    def no_login_url(self, info):
        """免登录直链（不需要 cookie）"""
        key = "%s|%s" % (info.get("shareId"), info.get("fid"))
        hit = self._nolongin_cache.get(key)
        if hit and time.time() < hit[0]:
            return hit[1]
        stoken = info.get("stoken") or ""
        if not stoken:
            td = self.get_share_token(info.get("shareId"))
            stoken = (td or {}).get("stoken") or ""
        if not stoken:
            return None
        fid_token = info.get("share_fid_token") or ""
        for q in ("pr=UCBrowser&fr=wechat", "pr=UCBrowser&fr=pc"):
            d = self._share_api("file/download?" + q, {
                "fids": [info.get("fid")],
                "fids_token": [fid_token] if fid_token else [],
                "pwd_id": info.get("shareId"),
                "stoken": stoken,
                "speedup_session": "",
            })
            o = d.get("data")
            if isinstance(o, list):
                o = o[0] if o else {}
            dl = (o or {}).get("download_url") or ""
            if dl.startswith("http"):
                res = jdumps({"parse": 0, "url": dl,
                              "header": {"User-Agent": UA, "Referer": dl + " ",
                                         "Accept-Encoding": "identity"}})
                self._nolongin_cache[key] = (time.time() + 60, res)
                return res
        return None

    # ---------------- 自己网盘 ----------------
    def list_files(self, pdir_fid="0", page=1, size=200):
        d = self._api("file/sort?%s&uc_param_str=&pdir_fid=%s&_page=%s&_size=%s"
                      "&_fetch_total=1&_fetch_sub_dirs=0&_sort=file_type:asc,file_name:asc"
                      % (PR, pdir_fid, page, size), None, "get")
        return (d.get("data") or {}).get("list") or []

    def _ensure_save_dir(self):
        if self._save_dir:
            return self._save_dir
        for it in self.list_files("0"):
            if it.get("file_name") == SAVE_DIR_NAME:
                self._save_dir = it.get("fid")
                self._api("file/delete?%s&pdir_fid=%s&_page=1&_size=200" % (PR, self._save_dir),
                          {"action_type": 2, "filelist": [self._save_dir], "exclude_fids": []})
                self._save_dir = None
                break
        d = self._api("file?%s" % PR, {"pdir_fid": "0", "file_name": SAVE_DIR_NAME,
                                       "dir_path": "", "dir_init_lock": False})
        if (d.get("data") or {}).get("fid"):
            self._save_dir = d["data"]["fid"]
        return self._save_dir

    def save(self, info):
        d0 = self._ensure_save_dir()
        if not d0:
            return None
        stoken = info.get("stoken")
        if not stoken:
            stoken = (self.get_share_token(info.get("shareId")) or {}).get("stoken")
        if not stoken:
            return None
        d = self._api("share/sharepage/save?%s" % PR, {
            "fid_list": [info.get("fid")],
            "fid_token_list": [info.get("share_fid_token") or ""],
            "to_pdir_fid": d0,
            "pwd_id": info.get("shareId"),
            "stoken": stoken,
            "pdir_fid": "0",
            "scene": "link",
        })
        task = (d.get("data") or {}).get("task_id")
        if not task:
            return None
        for i in range(4):
            t = self._api("task?%s&task_id=%s&retry_index=%d" % (PR, task, i), None, "get")
            fids = ((t.get("data") or {}).get("save_as") or {}).get("save_as_top_fids") or []
            if fids:
                return fids[0]
            time.sleep(1)
        return None

    def download_url(self, fid):
        d = self._api("file/download?%s&uc_param_str=" % PR, {"fids": [fid]})
        arr = d.get("data") or []
        if isinstance(arr, dict):
            arr = [arr]
        for x in arr:
            if (x or {}).get("download_url"):
                return x["download_url"]
        return None

    def transcoding(self, fid):
        d = self._api("file/v2/play?%s" % PR, {"fid": fid,
                                               "resolutions": "normal,low,high,super,2k,4k",
                                               "supports": "fmp4"})
        nm = {"FOUR_K": "4K", "SUPER": "超清", "HIGH": "高清", "NORMAL": "流畅"}
        out = []
        for v in ((d.get("data") or {}).get("video_list") or []):
            vi = v.get("video_info") or {}
            if vi.get("url"):
                out.append({"url": vi["url"], "name": nm.get(vi.get("resoultion"), vi.get("resoultion")),
                            "w": vi.get("width") or 0})
        out.sort(key=lambda x: -x["w"])
        return out

    def play_from_info(self, info):
        if isinstance(info, str):
            info = jloads(info, {}) or {}
        # 优先免登录（快、不占空间）
        no = self.no_login_url(info)
        if no:
            return no
        if not self.get_cookie():
            raise RuntimeError("UC：免登录直链拿不到（链接可能失效），本线路需要配置 UC Cookie")
        fid = self.save(info)
        if not fid:
            raise RuntimeError("UC 转存失败（空间不足或 Cookie 失效）")
        raw = self.download_url(fid)
        trans = self.transcoding(fid)
        urls = []
        if raw:
            urls += ["原画", raw]
        for t in trans:
            urls += [t["name"], t["url"]]
        if not urls:
            raise RuntimeError("UC 获取直链失败")
        return jdumps({"parse": 0, "url": urls[1] if len(urls) == 2 else urls,
                       "header": self.play_headers()})


_U = None


def get(cookie=None):
    global _U
    if _U is None:
        _U = UC(cookie or "")
    elif cookie:
        _U.set_cookie(cookie)
    return _U


def detail_from_links(links):
    u = get()
    if isinstance(links, str):
        links = [links]
    play_from, play_url = [], []
    name, content = "", ""
    has_ck = bool(u.get_cookie())
    for i, link in enumerate(links):
        try:
            title, videos = u.scan_share(link)
        except Exception as e:
            log("UC 链接失败", link[:60], e)
            continue
        if not videos:
            continue
        if not name:
            name = title or "UC网盘视频"
        content += link + "\n"
        vids = sort_video_list(videos)
        urls = []
        for v in vids:
            obj = {"pan": "uc", "fid": v["fid"], "shareId": v["shareId"], "stoken": v["stoken"],
                   "share_fid_token": v["share_fid_token"]}
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        prefix = "UC#%d" % (i + 1) if len(links) > 1 else "UC"
        play_from.append("%s (%s) (%d)" % (prefix, "无限" if has_ck else "免登录", len(vids)))
        play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("UC：没解析出可播放的视频")
    return {"vod_name": name or "UC网盘视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}
'''

_P115_SRC = r'''# -*- coding: utf-8 -*-
"""115 网盘驱动（js 版 lib/api115.js 的等价 py 实现）

链路：分享链接 -> snap 列表(可翻目录) -> receive 转存到 ftv-cache -> 取 pickcode -> 换真实播放直链
"""

import re
import time
import urllib.parse

try:
    from .pan_base import (http, jloads, jdumps, kv_get, kv_set, log,
                           sort_video_list, fmt_video_name, is_video, VIDEO_EXT)
except ImportError:
    from pan_base import (http, jloads, jdumps, kv_get, kv_set, log,
                          sort_video_list, fmt_video_name, is_video, VIDEO_EXT)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0.0.0 Safari/537.36")
CACHE_FOLDER = "ftv-cache"


def parse_share(url):
    if not isinstance(url, str):
        return None
    m = re.search(r"/s/([^?\s]+)\?password=([^&#\s]+)", url)
    if m:
        return (m.group(1), m.group(2))
    m = re.search(r"/s/([^?\s]+)", url)
    if m:
        return (m.group(1), "")
    return None


def is_115_link(url):
    return isinstance(url, str) and bool(re.search(r"(115\.com|115cdn\.com)/s/", url))


class Pan115(object):
    def __init__(self, cookie=""):
        self._cookie = ""
        if cookie:
            self.set_cookie(cookie)

    def set_cookie(self, ck):
        self._cookie = (ck or "").replace("\r", "").replace("\n", "").strip()
        kv_set("115cookie", self._cookie)
        log("115 cookie 长度", len(self._cookie))

    def get_cookie(self):
        if not self._cookie:
            self._cookie = kv_get("115cookie", "")
        return self._cookie

    def headers(self, referer="https://115.com/", extra=None):
        h = {"User-Agent": UA, "Referer": referer, "Cookie": self.get_cookie()}
        if extra:
            h.update(extra)
        return h

    # ---------------- 分享 ----------------
    def snap(self, share_code, receive_code, cid="0", referer=None):
        url = ("https://115cdn.com/webapi/share/snap?share_code=%s&offset=0&limit=1000"
               "&asc=0&o=file_name&cid=%s&receive_code=%s&format=json"
               % (share_code, cid, urllib.parse.quote(receive_code or "")))
        r = http(url, headers=self.headers(referer or "https://115.com/"))
        return r.json({}) or {}

    def scan_share(self, share_url, max_folders=60, max_depth=3):
        info = parse_share(share_url)
        if not info:
            raise RuntimeError("不是有效的 115 分享链接（需要 /s/xxxx?password=yyyy 格式）")
        share_code, pwd = info
        first = self.snap(share_code, pwd, "0", share_url)
        data = first.get("data") or {}
        if not data.get("list"):
            err = first.get("error") or first.get("errno") or ""
            raise RuntimeError("115 分享打不开：%s（链接失效或提取码错）" % (err or "无数据"))
        title = ((data.get("shareinfo") or {}).get("share_title") or "")
        videos = []

        def eat(items):
            sub = []
            for it in items or []:
                if it.get("fid"):
                    if is_video(it.get("n") or "") or it.get("class") == "AVI" or it.get("ico") == "video":
                        videos.append({"fid": it.get("fid"), "file_name": it.get("n") or "",
                                       "pick_code": it.get("pc") or "", "size": it.get("s") or 0,
                                       "shareId": share_code, "password": pwd})
                elif it.get("cid"):
                    sub.append(it.get("cid"))
            return sub

        level = eat(data.get("list"))
        depth = 1
        visited = set()
        from concurrent.futures import ThreadPoolExecutor
        while level and depth <= max_depth and len(visited) < max_folders:
            batch = [c for c in level if c not in visited][:max_folders - len(visited)]
            visited.update(batch)
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda c: (self.snap(share_code, pwd, c).get("data") or {}).get("list") or [], batch))
            nxt = []
            for items in results:
                nxt.extend(eat(items))
            level = nxt
            depth += 1
        if not title and videos:
            title = re.sub(r"\.\w+$", "", videos[0]["file_name"])
        return (title, videos)

    # ---------------- 自己网盘 ----------------
    def list_files(self, cid="0"):
        url = ("https://webapi.115.com/files?aid=1&cid=%s&offset=0&limit=1000&type=0"
               "&show_dir=1&fc_mix=0&natsort=1&count_folders=1&format=json&custom_order=0" % cid)
        r = http(url, headers=self.headers())
        return (r.json({}) or {}).get("data") or []

    def find_cache_folder(self):
        for f in self.list_files("0"):
            if f.get("n") == CACHE_FOLDER or f.get("ns") == CACHE_FOLDER:
                return f.get("cid")
        return None

    def create_folder(self, name, pid="0"):
        url = "https://webapi.115.com/files/add"
        r = http(url, method="POST", headers=self.headers(extra={
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}),
                 body="pid=%s&cname=%s" % (pid, urllib.parse.quote(name)))
        d = r.json({}) or {}
        return (d.get("cid") or (d.get("data") or {}).get("cid"))

    def purge_cache_folder(self):
        cid = self.find_cache_folder()
        if cid:
            http("https://webapi.115.com/rb/delete", method="POST",
                 headers=self.headers(extra={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}),
                 body="cid[0]=%s&rid[0]=%s" % (cid, cid))
        cid = self.create_folder(CACHE_FOLDER)
        time.sleep(0.5)
        return cid

    def all_videos_in(self, cid):
        out = []
        queue = [cid]
        while queue:
            c = queue.pop(0)
            for it in self.list_files(c):
                if it.get("cid") and not it.get("fid"):
                    queue.append(it.get("cid"))
                elif it.get("fid"):
                    if is_video(it.get("n") or "") or it.get("class") == "AVI":
                        out.append(it)
        return out

    def save(self, fid, share_code, pwd):
        cid = self.find_cache_folder() or self.create_folder(CACHE_FOLDER)
        if not cid:
            raise RuntimeError("115 创建缓存目录失败（Cookie 可能失效）")
        before = set()
        try:
            before = {f.get("fid") for f in self.all_videos_in(cid)}
        except Exception:
            pass
        body = "share_code=%s&receive_code=%s&file_id=%s&cid=%s" % (
            share_code, urllib.parse.quote(pwd or ""), fid, cid)
        r = http("https://115cdn.com/webapi/share/receive", method="POST",
                 headers=self.headers(extra={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}),
                 body=body)
        d = r.json({}) or {}
        if d.get("error"):
            raise RuntimeError("115 转存失败: %s" % d.get("error"))
        if not d.get("state", True):
            raise RuntimeError("115 转存被拒: %s" % (d.get("error") or d.get("message") or "未知"))
        delay = 0.8
        for _ in range(12):
            time.sleep(delay)
            try:
                files = self.all_videos_in(cid)
            except Exception:
                files = []
            fresh = [f for f in files if f.get("fid") not in before]
            if fresh:
                return fresh[0]
            if files and not before:
                return files[0]
            delay = min(delay + 0.3, 2.5)
        raise RuntimeError("115 转存超时（缓存目录里没出现新文件）")

    def play_by_pickcode(self, pc):
        url = "https://115vod.com/webapi/files/video?pickcode=%s&share_id=0&local=1" % pc
        r = http(url, headers=self.headers(referer=url))
        d = r.json({}) or {}
        u = d.get("origin_file_url") or d.get("download_url") or ""
        if not u:
            raise RuntimeError("115 取直链失败: %s" % (d.get("error") or "空"))
        return u

    def play_from_info(self, info):
        if isinstance(info, str):
            info = jloads(info, {}) or {}
        f = self.save(info.get("fid"), info.get("shareId"), info.get("password"))
        url = self.play_by_pickcode(f.get("pc") or "")
        return jdumps({"parse": 0, "url": url,
                       "header": {"User-Agent": UA, "Referer": "https://115vod.com/",
                                  "cookie": self.get_cookie()}})


_P = None


def get(cookie=None):
    global _P
    if _P is None:
        _P = Pan115(cookie or "")
    elif cookie:
        _P.set_cookie(cookie)
    return _P


def detail_from_links(links):
    p = get()
    if isinstance(links, str):
        links = [links]
    play_from, play_url = [], []
    name, content = "", ""
    for i, link in enumerate(links):
        try:
            title, videos = p.scan_share(link)
        except Exception as e:
            log("115 链接失败", link[:60], e)
            continue
        if not videos:
            continue
        if not name:
            name = title or "115网盘视频"
        content += link + "\n"
        vids = sort_video_list(videos)
        urls = []
        for v in vids:
            obj = {"pan": "115", "fid": v["fid"], "shareId": v["shareId"], "password": v["password"],
                   "pc": v.get("pick_code") or ""}
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        play_from.append("%s (%d)" % ("115#%d" % (i + 1) if len(links) > 1 else "115", len(vids)))
        play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("115：没解析出可播放的视频")
    return {"vod_name": name or "115网盘视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}
'''

_SELF_SRC = r'''# -*- coding: utf-8 -*-
"""「盘」我的网盘 —— 直接浏览自己网盘里的文件夹和视频

夸克 / UC / 115 三个盘都支持。首页三个分类，进分类看根目录的文件夹，
点进文件夹把里面所有视频按集数排好，点开直接播（夸克/UC 走直链，115 走 pickcode 换链）。

ext：
    quarkck / ucck / _115ck  三个盘各自的 cookie（可写内容，也可写 .txt 路径）
"""

import json
import re

try:
    from lib import quark, uc, pan115
    from lib.pan_base import log, jloads, jdumps, read_ext_value, sort_video_list, fmt_video_name, is_video, fmt_size
except ImportError:
    import quark
    import uc
    import pan115
    from pan_base import log, jloads, jdumps, read_ext_value, sort_video_list, fmt_video_name, is_video, fmt_size

TAG = "我的网盘"
PAN_NAMES = {"quark": "夸克网盘", "uc": "UC网盘", "115": "115网盘"}


def init(ext=None):
    ext = ext or {}
    try:
        q = read_ext_value(ext.get("quarkck") or ext.get("quarkcookie"))
        u = read_ext_value(ext.get("ucck") or ext.get("uccookie"))
        c = read_ext_value(ext.get("_115ck") or ext.get("115ck"))
        if q:
            quark.get().set_cookie(q)
        if u:
            uc.get().set_cookie(u)
        if c:
            pan115.get().set_cookie(c)
        log(TAG, "init ok")
    except Exception as e:
        log(TAG, "init fail", e)


def _pan(key):
    return {"quark": quark.get, "uc": uc.get, "115": pan115.get}[key]()


def _list_root(key):
    """列根目录，返回 [{'name','fid','is_dir','size'}]"""
    p = _pan(key)
    out = []
    if key == "quark":
        for it in p.list_files("0"):
            out.append({"name": it.get("file_name") or "", "fid": it.get("fid") or "",
                        "is_dir": bool(it.get("dir")), "size": it.get("size") or 0})
    elif key == "uc":
        for it in p.list_files("0"):
            out.append({"name": it.get("file_name") or it.get("n") or "",
                        "fid": it.get("fid") or "",
                        "is_dir": bool(it.get("dir")), "size": it.get("size") or 0})
    else:
        for it in p.list_files("0"):
            out.append({"name": it.get("n") or "", "fid": it.get("cid") or it.get("fid") or "",
                        "is_dir": bool(it.get("cid")) and not it.get("fid"),
                        "size": it.get("s") or 0})
    return out


def _list_dir(key, fid):
    p = _pan(key)
    out = []
    if key == "quark":
        for it in p.list_files(fid):
            out.append({"name": it.get("file_name") or "", "fid": it.get("fid") or "",
                        "is_dir": bool(it.get("dir")), "size": it.get("size") or 0})
    elif key == "uc":
        for it in p.list_files(fid):
            out.append({"name": it.get("file_name") or it.get("n") or "",
                        "fid": it.get("fid") or "",
                        "is_dir": bool(it.get("dir")), "size": it.get("size") or 0})
    else:
        for it in p.list_files(fid):
            out.append({"name": it.get("n") or "", "fid": it.get("cid") or it.get("fid") or "",
                        "is_dir": bool(it.get("cid")) and not it.get("fid"),
                        "size": it.get("s") or 0})
    return out


def _collect_videos(key, fid, depth=0, limit=400):
    """递归把文件夹里的视频全捞出来（限深 4 层、最多 400 个）"""
    if depth > 3:
        return []
    items = _list_dir(key, fid)
    vids = [i for i in items if not i["is_dir"] and is_video(i["name"])]
    if len(vids) >= limit:
        return vids[:limit]
    for i in items:
        if i["is_dir"] and len(vids) < limit:
            try:
                vids += _collect_videos(key, i["fid"], depth + 1, limit - len(vids))
            except Exception as e:
                log(TAG, "子目录失败", i["name"][:30], e)
    return vids


def home(filter=False):
    classes = [{"type_id": k, "type_name": PAN_NAMES[k]} for k in ("quark", "uc", "115")]
    lst = []
    for k in ("quark", "uc", "115"):
        try:
            n = len(_list_root(k))
            lst.append({"vod_id": "root$%s" % k, "vod_name": PAN_NAMES[k],
                        "vod_remarks": "%d 项" % n, "vod_pic": ""})
        except Exception as e:
            lst.append({"vod_id": "root$%s" % k, "vod_name": PAN_NAMES[k],
                        "vod_remarks": "未配置/失败", "vod_pic": ""})
    return jdumps({"class": classes, "filters": {}, "list": lst})


def category(tid="quark", pg="1", filter=False, extend=None):
    key = tid if tid in PAN_NAMES else "quark"
    page = int(pg or 1)
    try:
        items = _list_root(key)
    except Exception as e:
        log(TAG, "分类失败", e)
        return jdumps({"page": page, "pagecount": 1, "limit": 20, "total": 0, "list": []})
    dirs = [i for i in items if i["is_dir"]]
    files = [i for i in items if not i["is_dir"] and is_video(i["name"])]
    show = dirs if dirs else files
    size = 40
    chunk = show[(page - 1) * size: page * size]
    lst = []
    for i in chunk:
        lst.append({
            "vod_id": "%s|%s|%s" % (key, i["fid"], json.dumps(i["name"], ensure_ascii=False)),
            "vod_name": i["name"],
            "vod_pic": "",
            "vod_remarks": "文件夹" if i["is_dir"] else fmt_size(i["size"]),
        })
    total = len(show)
    return jdumps({"page": page, "pagecount": max(1, (total + size - 1) // size),
                   "limit": size, "total": total, "list": lst})


def _rid(raw):
    """id 编码：pan|fid|"文件名" """
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else ""
    s = str(raw or "")
    parts = s.split("|", 2)
    if len(parts) < 2:
        return ("", "", "")
    name = ""
    if len(parts) > 2:
        try:
            name = json.loads(parts[2])
        except Exception:
            name = parts[2]
    return (parts[0], parts[1], name)


def detail(id=None, *a, **kw):
    key, fid, name = _rid(id if id is not None else (a[0] if a else ""))
    if not key:
        return jdumps({"list": []})
    try:
        vids = _collect_videos(key, fid)
    except Exception as e:
        log(TAG, "detail 失败", e)
        return jdumps({"list": [{"vod_id": str(id), "vod_name": name or "读取失败",
                                 "vod_content": str(e)[:200], "vod_play_from": "", "vod_play_url": ""}]})
    vids = sort_video_list(vids, name_key="name")
    urls = []
    for v in vids:
        obj = {"pan": key, "fid": v["fid"], "name": v["name"]}
        urls.append("%s$%s" % (fmt_video_name(v["name"], v["size"]), jdumps(obj)))
    vod = {
        "vod_id": str(id),
        "vod_name": name or (PAN_NAMES.get(key, "网盘") + "文件夹"),
        "vod_pic": "",
        "vod_remarks": "%d 个视频" % len(vids),
        "vod_content": "来自 %s" % PAN_NAMES.get(key, key),
        "vod_play_from": PAN_NAMES.get(key, key) if urls else "",
        "vod_play_url": "#".join(urls),
    }
    return jdumps({"list": [vod]})


def play(flag=None, id=None, vipFlags=None, *a, **kw):
    info = jloads(id, None) if isinstance(id, str) else (id or {})
    if not isinstance(info, dict):
        return jdumps({"parse": 0, "url": "", "error": "无效参数"})
    key = info.get("pan") or ""
    fid = info.get("fid") or ""
    try:
        if key == "quark":
            u = quark.get().best_url(fid)
            return jdumps({"parse": 0, "url": u, "header": quark.get().headers()})
        if key == "uc":
            raw = uc.get().download_url(fid)
            trans = uc.get().transcoding(fid)
            urls = []
            if raw:
                urls += ["原画", raw]
            for t in trans:
                urls += [t["name"], t["url"]]
            if not urls:
                raise RuntimeError("UC 拿不到直链")
            return jdumps({"parse": 0, "url": urls[1] if len(urls) == 2 else urls,
                           "header": uc.get().play_headers()})
        if key == "115":
            u = pan115.get().play_by_pickcode(info.get("pc") or "")
            return jdumps({"parse": 0, "url": u,
                           "header": {"Referer": "https://115vod.com/",
                                      "cookie": pan115.get().get_cookie()}})
    except Exception as e:
        log(TAG, "play 失败", e)
        return jdumps({"parse": 0, "url": "", "error": str(e)[:200]})
    return jdumps({"parse": 0, "url": "", "error": "不认识的盘"})


def search(wd="", quick=False, pg="1"):
    """在三个盘的根目录里按文件名搜（不递归，快）"""
    out = []
    for key in ("quark", "uc", "115"):
        try:
            for i in _list_root(key):
                if wd and wd.lower() in (i["name"] or "").lower():
                    out.append({"vod_id": "%s|%s|%s" % (key, i["fid"], json.dumps(i["name"], ensure_ascii=False)),
                                "vod_name": i["name"], "vod_pic": "",
                                "vod_remarks": PAN_NAMES[key]})
        except Exception:
            pass
    return jdumps({"list": out[:60]})


def homeVod():
    return jdumps({"list": []})


homeContent = home
categoryContent = category
detailContent = lambda ids: detail(ids[0] if isinstance(ids, (list, tuple)) and ids else ids)
searchContent = search
playerContent = play
'''


def _skip_import(lines, i):
    """从 i 开始跳过一条 import 语句（可能是括号跨多行）"""
    depth = lines[i].count("(") - lines[i].count(")")
    i += 1
    while depth > 0 and i < len(lines):
        depth += lines[i].count("(") - lines[i].count(")")
        i += 1
    return i


def _strip(src):
    """去掉跨模块的 import（内联后它们都在同一个命名空间里，import 会失败）"""
    out = []
    lines = src.split(chr(10))
    i = 0
    while i < len(lines):
        line = lines[i]
        st = line.strip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if st == "try:" and (nxt.startswith("from .") or nxt.startswith("from lib")):
            i = _skip_import(lines, i + 1)
            while i < len(lines) and lines[i].strip() != "except ImportError:":
                i += 1
            i += 1  # 跳过 except 行
            while i < len(lines) and (lines[i].strip().startswith("from ") or lines[i].strip().startswith("import ")):
                i = _skip_import(lines, i)
            continue
        if st.startswith("from .") or st.startswith("from lib"):
            i = _skip_import(lines, i)
            continue
        if st == "from __future__ import annotations":
            i += 1
            continue
        out.append(line)
        i += 1
    return chr(10).join(out)


def _boot():
    base = {"__name__": "pan_base", "__builtins__": __builtins__}
    exec(compile(_PB_SRC, "pan_base", "exec"), base)

    def load(src, name):
        g = dict(base)
        g["__name__"] = name
        exec(compile(_strip(src), name, "exec"), g)
        return g

    gq = load(_QUARK_SRC, "quark")
    gu = load(_UC_SRC, "uc")
    gp = load(_P115_SRC, "pan115")

    env = dict(base)
    env["quark"] = types.SimpleNamespace(**gq)
    env["uc"] = types.SimpleNamespace(**gu)
    env["pan115"] = types.SimpleNamespace(**gp)
    exec(compile(_strip(_SELF_SRC), "spider", "exec"), env)
    return env


_ENV = _boot()
globals().update({k: v for k, v in _ENV.items() if not k.startswith("__")})
