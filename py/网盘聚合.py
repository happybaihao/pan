# -*- coding: utf-8 -*-
"""「网盘本地版」—— OK影视 / TVBox 的 type3 py 站源（单文件，零依赖）

完全不依赖任何第三方网关服务器：
  1. 分类/首页：直接读各站首页导航，站方换分类 id 也不用改代码
  2. 搜索：九站并发搜，同名合并成一张卡片，卡片上标「木偶｜花卷」
  3. 详情：把这张卡片对应的每个详情页都打开，百度/夸克/UC/115 分享链接全抓下来，按网盘分组出线路
  4. 播放：本地解析直链（百度不转存、直接从分享取），播放器直接播

支持的站（enable 里挑，默认开 mu,hj,dd,og,ky）：
  mu 木偶   hj 花卷   dd 多多   og 欧歌   ky 快映
  hb 虎斑   sd 闪电   sx 双星   wy 玩偶   jy 聚影（要账号）

ext 支持（全部可选，不填就用内置默认）：
  quarkck / quarkcookie     夸克 cookie（或一个 txt/json 地址）
  ucck    / uccookie        UC cookie（留空走免登录直链）
  baiduck / baiducookie     百度 cookie
  _115ck  / 115ck           115 cookie
  ck_file                   上面几个键打包成 json 的地址（一个地址搞定全部）
  muou_site / hj_site       木偶 / 花卷域名，多域名用 , ， ; | 或空格分隔，按顺序并发探活
  dd_site / og_site / ky_site / hb_site / sd_site / sx_site / wy_site   各站域名，同上
  jy_user / jy_pass         聚影账号（不填就不搜聚影）
  jy_site                   聚影域名，默认 https://jying.top
  enable                    启用的站，默认 mu,hj,dd,og,ky
  mt_thread                 并发数，默认 6

注意：ext 里的域名列表是「整体替换」，填几个就只用几个，内置默认列表不再参与；
单个域名、逗号/分号/竖线/空格分隔都认。"""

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

# ====================== 底座：请求 / 缓存 / 剧集排序 ======================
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


# ------------------------------------------------------------------ 小并发
def mt_map(fn, items, thread=6):
    """并发跑一批任务，单个失败不影响其它，结果按原顺序返回"""
    items = list(items or [])
    if not items:
        return []
    n = max(1, min(int(thread or 6), 16))
    if n == 1 or len(items) == 1:
        out = []
        for it in items:
            try:
                out.append(fn(it))
            except Exception as e:
                log("mt_map fail", e)
        return out
    from concurrent.futures import ThreadPoolExecutor
    out = [None] * len(items)
    with ThreadPoolExecutor(max_workers=min(n, len(items))) as ex:
        futs = {ex.submit(fn, it): i for i, it in enumerate(items)}
        for f in futs:
            try:
                out[futs[f]] = f.result()
            except Exception as e:
                log("mt_map fail", e)
    return out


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


# ====================== 夸克网盘驱动 ======================
"""夸克网盘驱动（js 版 lib/quarkApi.js 的等价 py 实现）

链路：分享链接 -> token -> 遍历分享目录 -> 拿 fid/fid_token -> 转存到 ftv-cache -> 取播放直链
"""

import re
import time


QK_HOST = "https://pan.quark.cn/"
QK_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
QK_CACHE = "ftv-cache"

_KEEP_CK = {"__puus", "_UP_A4A_11_", "__uid", "__kp", "__pus", "tfstk"}


def qk_prune_cookie(s):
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


def qk_parse_share(url):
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
        self._cookie = qk_prune_cookie(ck)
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
        return qk_prune_cookie(ck)

    def headers(self):
        return {"User-Agent": QK_UA, "Cookie": self.get_cookie(), "Referer": QK_HOST}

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
        sid, pwd = qk_parse_share(share_link)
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
        folder = self.create_folder(QK_CACHE)
        new_fid = self.save(info.get("fid"), info.get("share_fid_token", ""),
                            info.get("pdir_fid") or "0", info.get("shareId"),
                            info.get("stoken"), folder)
        url = self.best_url(new_fid, res)
        return jdumps({"parse": 0, "url": url, "header": self.headers()})


# ------------------------------------------------------------------ 全局单例
_Q = None


def quark_get(cookie=None):
    global _Q
    if _Q is None:
        _Q = Quark(cookie or "")
    elif cookie:
        _Q.set_cookie(cookie)
    return _Q


def quark_detail_from_links(links, custom=None, resolution_list=None):
    """把一批夸克分享链接变成标准 vod 结构（vod_play_from / vod_play_url）"""
    q = quark_get()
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


# ====================== UC 网盘驱动 ======================
"""UC 网盘驱动（js 版 lib/ucApi.js 的等价 py 实现）

两条线：
1) 免登录直链：不用 cookie，拿分享的 stoken 直接请求 file/download（微信端/PC端两个入口都试）
2) 转存播放：有 cookie 时转存到自己目录再取直链（含 4K/超清多线路）
"""

import re
import time


UC_API = "https://pc-api.uc.cn/1/clouddrive/"
UC_PR = "pr=UCBrowser&fr=pc&sys=darwin&ve=1.8.6"
UC_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "uc-cloud-drive/2.5.20 Chrome/100.0.4896.160 Electron/18.3.5.4-b478491100 "
      "Safari/537.36 Channel/pckk_other_ch")
UC_UA_PLAY = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "uc-cloud-drive/1.8.5 Chrome/100.0.4896.160 Electron/18.3.5.16-b62cf9c50d "
           "Safari/537.36 Channel/ucpan_other_ch")

UC_SAVE_DIR = "ok影视"
_KEEP = ("__puus", "_UP_A4A_11_", "__uid", "__kp", "__pus", "tfstk")


def uc_prune_cookie(s):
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


def uc_parse_share(url):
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
        self._cookie = uc_prune_cookie((ck or "").replace("\r", "").replace("\n", "").strip())
        kv_set("uc_cookie", self._cookie)
        log("UC cookie 长度", len(self._cookie))

    def get_cookie(self):
        if not self._cookie:
            self._cookie = kv_get("uc_cookie", "")
        return self._cookie

    def headers(self, extra=None):
        h = {"User-Agent": UC_UA, "Referer": "https://drive.uc.cn",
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
            return {"Referer": "https://drive.uc.cn/", "User-Agent": UC_UA_PLAY}
        keep = [x.strip() for x in ck.split(";") if any(k in x for k in _KEEP)]
        return {"Cookie": "; ".join(keep), "Referer": "https://drive.uc.cn/", "User-Agent": UC_UA_PLAY}

    def _share_api(self, path, data=None, method="post", retry=3):
        url = UC_API + path.lstrip("/")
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
        url = UC_API + path.lstrip("/")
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
        sid, pwd = uc_parse_share(share_url)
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
                              "header": {"User-Agent": UC_UA, "Referer": dl + " ",
                                         "Accept-Encoding": "identity"}})
                self._nolongin_cache[key] = (time.time() + 60, res)
                return res
        return None

    # ---------------- 自己网盘 ----------------
    def list_files(self, pdir_fid="0", page=1, size=200):
        d = self._api("file/sort?%s&uc_param_str=&pdir_fid=%s&_page=%s&_size=%s"
                      "&_fetch_total=1&_fetch_sub_dirs=0&_sort=file_type:asc,file_name:asc"
                      % (UC_PR, pdir_fid, page, size), None, "get")
        return (d.get("data") or {}).get("list") or []

    def _ensure_save_dir(self):
        if self._save_dir:
            return self._save_dir
        for it in self.list_files("0"):
            if it.get("file_name") == UC_SAVE_DIR:
                self._save_dir = it.get("fid")
                self._api("file/delete?%s&pdir_fid=%s&_page=1&_size=200" % (UC_PR, self._save_dir),
                          {"action_type": 2, "filelist": [self._save_dir], "exclude_fids": []})
                self._save_dir = None
                break
        d = self._api("file?%s" % UC_PR, {"pdir_fid": "0", "file_name": UC_SAVE_DIR,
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
        d = self._api("share/sharepage/save?%s" % UC_PR, {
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
            t = self._api("task?%s&task_id=%s&retry_index=%d" % (UC_PR, task, i), None, "get")
            fids = ((t.get("data") or {}).get("save_as") or {}).get("save_as_top_fids") or []
            if fids:
                return fids[0]
            time.sleep(1)
        return None

    def download_url(self, fid):
        d = self._api("file/download?%s&uc_param_str=" % UC_PR, {"fids": [fid]})
        arr = d.get("data") or []
        if isinstance(arr, dict):
            arr = [arr]
        for x in arr:
            if (x or {}).get("download_url"):
                return x["download_url"]
        return None

    def transcoding(self, fid):
        d = self._api("file/v2/play?%s" % UC_PR, {"fid": fid,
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


def uc_get(cookie=None):
    global _U
    if _U is None:
        _U = UC(cookie or "")
    elif cookie:
        _U.set_cookie(cookie)
    return _U


def uc_detail_from_links(links):
    u = uc_get()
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


# ====================== 115 网盘驱动 ======================
"""115 网盘驱动（js 版 lib/api115.js 的等价 py 实现）

链路：分享链接 -> snap 列表(可翻目录) -> receive 转存到 ftv-cache -> 取 pickcode -> 换真实播放直链
"""

import re
import time
import urllib.parse


P115_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0.0.0 Safari/537.36")
P115_CACHE = "ftv-cache"


def p115_parse_share(url):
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
        h = {"User-Agent": P115_UA, "Referer": referer, "Cookie": self.get_cookie()}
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
        info = p115_parse_share(share_url)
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
            if f.get("n") == P115_CACHE or f.get("ns") == P115_CACHE:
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
        cid = self.create_folder(P115_CACHE)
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
        cid = self.find_cache_folder() or self.create_folder(P115_CACHE)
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
                       "header": {"User-Agent": P115_UA, "Referer": "https://115vod.com/",
                                  "cookie": self.get_cookie()}})


_P = None


def p115_get(cookie=None):
    global _P
    if _P is None:
        _P = Pan115(cookie or "")
    elif cookie:
        _P.set_cookie(cookie)
    return _P


def p115_detail_from_links(links):
    p = p115_get()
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


# ====================== 百度网盘驱动 ======================
"""百度网盘驱动（ok 包 lib/baiduApi.js 的 py 等价实现）

链路：分享链接 -> verify 取 randsk(BDCLND) -> 列 root -> 递归列目录 -> 取 fs_id
      -> 用 BDUSS+uid+固定 salt 算 rand 签名 -> 换 dlink 直链
不需要转存，不占网盘空间。
"""

import hashlib
import re
import time
import urllib.parse


BD_UA_PC = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
BD_UA_NETDISK = "netdisk;P2SP;2.2.91.136;android-android;"

SUB_EXT = re.compile(r"\.(srt|ass|ssa|scc|stl|ttml|vtt)$", re.I)

# 直链签名用的固定串（客户端版本固定，百度没换过）
SIGN_SALT_1 = "ebrcUYiuxaZv2XGu7KIYKxUrqfnOfpDF"
SIGN_SALT_2 = "11.30.2ae5821440fab5e1a61a025f014bd8972"
SIGN_DEVUID = "73CED981D0F186D12BC18CAE1684FFD5|VSRCQTF6W"


def bd_sha1(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def bd_parse_share(url):
    """百度分享链接 -> (分享id, 提取码)。分享id 要去掉开头的 1（1eM_xx -> eM_xx）"""
    if not url:
        return ("", "")
    s = urllib.parse.unquote(str(url)).replace(" ", "")
    m = re.search(r"pan\.baidu\.com/(?:s/|wap/init\?surl=)([^?&#/\s]+)", s)
    if not m:
        return ("", "")
    sid = re.sub(r"^1+", "", m.group(1))
    pwd = ""
    m2 = re.search(r"(?:pwd=|提取码[:：\s]*|密码[:：\s]*)([A-Za-z0-9]{4})(?:[&#\s]|$)", s)
    if m2:
        pwd = m2.group(1)
    return (sid, pwd)


def is_baidu_link(url):
    return isinstance(url, str) and bool(re.search(r"pan\.baidu\.com/(?:s/|wap/init\?surl=)", url or ""))


class Baidu(object):
    def __init__(self, cookie=""):
        self._ck = ""
        self._uid = None
        self._cache = {}
        if cookie:
            self.set_cookie(cookie)
        else:
            self._ck = (kv_get("pan_baidu_ck", "") or "").strip()

    # ---------------- cookie ----------------
    def set_cookie(self, ck):
        s = (ck or "").replace("\r", "").replace("\n", "").strip()
        s = re.sub(r"BDCLND=[^;]*;?\s*", "", s).strip().rstrip(";")
        self._ck = s
        self._uid = None
        if s:
            kv_set("pan_baidu_ck", s)
        return self

    def get_cookie(self):
        if not self._ck:
            self._ck = (kv_get("pan_baidu_ck", "") or "").strip()
        return self._ck

    def has_cookie(self):
        return bool(self.get_cookie())

    def headers(self, extra=None):
        h = {"User-Agent": BD_UA_PC, "Referer": "https://pan.baidu.com",
             "Cookie": self.get_cookie(), "Accept": "*/*"}
        if extra:
            h.update(extra)
        return h

    def check(self):
        if not self.has_cookie():
            return {"valid": False, "msg": "未配置 Cookie"}
        uid = self.get_uid()
        if not uid:
            return {"valid": False, "msg": "Cookie 无效或已过期"}
        return {"valid": True, "msg": "有效", "uid": uid}

    def get_uid(self):
        if self._uid:
            return self._uid
        if not self.has_cookie():
            return None
        url = ("https://mbd.baidu.com/userx/v1/info/get?appname=baiduboxapp"
               "&fields=%5B%22uid%22%5D&client&clientfrom&lang=zh-cn&tpl&ttt")
        try:
            r = http(url, headers=self.headers(), timeout=20)
            d = r.json({}) or {}
            self._uid = ((d.get("data") or {}).get("fields") or {}).get("uid") or None
        except Exception as e:
            log("百度取 uid 失败", e)
            self._uid = None
        return self._uid

    def quota(self):
        """返回 (总空间bytes, 已用bytes)；查不到返回 (0,0)"""
        url = ("https://pan.baidu.com/api/quota?checkexpire=1&checkfree=1&clienttype=0"
               "&app_id=250528&web=1")
        d = http(url, headers=self.headers(), timeout=20).json({}) or {}
        try:
            return int(d.get("total") or 0), int(d.get("used") or 0)
        except Exception:
            return 0, 0

    # ---------------- 分享 ----------------
    def verify_share(self, share_id, pwd=""):
        url = "https://pan.baidu.com/share/verify?t=%d&surl=%s" % (int(time.time() * 1000), share_id)
        body = "pwd=" + urllib.parse.quote(pwd or "")
        d = http(url, method="POST", headers=self.headers(
            {"Content-Type": "application/x-www-form-urlencoded"}), body=body, timeout=20).json({}) or {}
        errno = d.get("errno")
        if errno not in (0, None):
            msg = {105: "分享链接不合法", -9: "提取码错误", -62: "提取码错误",
                   2: "分享已失效", 118: "分享已失效"}.get(errno, "验证失败 errno=%s" % errno)
            raise RuntimeError("百度：" + msg)
        return d

    def _ck_with_randsk(self, randsk):
        ck = re.sub(r"BDCLND=[^;]*;?\s*", "", self.get_cookie()).strip().rstrip(";")
        if randsk:
            ck = (ck + "; " if ck else "") + "BDCLND=" + randsk
        return ck

    def share_token(self, share_id, pwd=""):
        key = share_id
        if key in self._cache:
            return self._cache[key]
        v = self.verify_share(share_id, pwd)
        randsk = v.get("randsk") or ""
        url = ("https://pan.baidu.com/share/list?shorturl=%s&root=1&page=1&num=100"
               % urllib.parse.quote(share_id))
        d = http(url, headers=self.headers({"Cookie": self._ck_with_randsk(randsk)}), timeout=25).json({}) or {}
        if d.get("errno") != 0:
            msg = {(-9): "提取码错误/需要提取码", 140: "分享链接已失效", 2: "分享不存在"}.get(
                d.get("errno"), "取分享列表失败 errno=%s" % d.get("errno"))
            raise RuntimeError("百度：" + msg)
        info = {
            "shareId": share_id,
            "uk": d.get("uk") or d.get("share_uk") or "",
            "shareid": d.get("share_id") or v.get("shareid") or "",
            "randsk": randsk,
            "list": d.get("list") or [],
            "ck": self._ck_with_randsk(randsk),
        }
        self._cache[key] = info
        return info

    def _list_dir(self, info, fs_id, dir_path):
        q = "sekey=%s&uk=%s&shareid=%s&page=1&num=100&dir=%s" % (
            urllib.parse.quote(str(info.get("randsk") or "")),
            urllib.parse.quote(str(info.get("uk") or "")),
            urllib.parse.quote(str(info.get("shareid") or "")),
            urllib.parse.quote("/sharelink%s-%s%s" % (info.get("shareid"), fs_id, dir_path)))
        d = http("https://pan.baidu.com/share/list?" + q,
                 headers=self.headers({"Cookie": info.get("ck") or self.get_cookie()}), timeout=25).json({}) or {}
        if d.get("errno") != 0:
            return []
        return d.get("list") or []

    def scan_share(self, share_link):
        """遍历分享（含子目录），返回 (影片名, [视频项])"""
        sid, pwd = bd_parse_share(share_link)
        if not sid:
            raise RuntimeError("不是有效的百度分享链接")
        info = self.share_token(sid, pwd)
        movie = ""
        videos = []
        subs = {}

        def walk(items, path):
            dirs = []
            for it in items:
                name = it.get("server_filename") or ""
                if str(it.get("isdir")) == "1":
                    dirs.append(it)
                    continue
                if not movie and not path:
                    pass
                if is_video_or_music(name):
                    videos.append({
                        "fid": it.get("fs_id"),
                        "file_name": name,
                        "size": it.get("size") or 0,
                        "path": path,
                        "shareId": sid,
                        "uk": info.get("uk"),
                        "shareid": info.get("shareid"),
                        "randsk": info.get("randsk"),
                        "ck": info.get("ck"),
                    })
                elif SUB_EXT.search(name):
                    base = name.rsplit(".", 1)[0]
                    subs.setdefault(base, []).append({"name": name, "path": path})
            for d in dirs:
                sub_path = path + "/" + (d.get("server_filename") or "")
                walk(self._list_dir(info, d.get("fs_id"), sub_path), sub_path)

        root = info.get("list") or []
        if root:
            movie = root[0].get("server_filename") or ""
        walk(root, "")
        if not movie and videos:
            movie = re.sub(r"\.\w+$", "", videos[0]["file_name"])
        for v in videos:
            base = v["file_name"].rsplit(".", 1)[0]
            v["subtitles"] = subs.get(base) or []
        return (movie, videos)

    # ---------------- 直链 ----------------
    def direct_url(self, uk, shareid, fid, randsk):
        ck = self.get_cookie()
        if not ck:
            raise RuntimeError("百度：未配置 Cookie")
        m = re.search(r"BDUSS=([^;]+)", ck)
        if not m:
            raise RuntimeError("百度：Cookie 里没有 BDUSS")
        bduss = m.group(1)
        uid = self.get_uid()
        if not uid:
            raise RuntimeError("百度：取 uid 失败，Cookie 可能过期")
        t = str(int(time.time() * 1000))
        rand = bd_sha1(bd_sha1(bduss) + str(uid) + SIGN_SALT_1 + t + SIGN_SALT_2)
        q = ("shareid=%s&uk=%s&fid=%s&sekey=%s&origin=dlna&devuid=%s&clienttype=1"
             "&channel=android_12_zhao_bd-netdisk_1024266h&version=11.30.2&time=%s&rand=%s") % (
            urllib.parse.quote(str(shareid)), urllib.parse.quote(str(uk)),
            urllib.parse.quote(str(fid)), urllib.parse.quote(str(randsk or "")),
            urllib.parse.quote(SIGN_DEVUID), t, rand)
        d = http("https://pan.baidu.com/share/list?" + q,
                 headers={"User-Agent": BD_UA_NETDISK, "Referer": "https://pan.baidu.com",
                          "Cookie": self._ck_with_randsk(randsk)}, timeout=25).json({}) or {}
        lst = d.get("list") or []
        if d.get("errno") == 0 and lst:
            return lst[0].get("dlink") or ""
        return ""

    def play_from_info(self, info):
        if isinstance(info, str):
            info = jloads(info, {}) or {}
        if not isinstance(info, dict):
            return jdumps({"parse": 0, "url": "", "error": "无效的播放参数"})
        if not self.get_cookie():
            return jdumps({"parse": 0, "url": "", "error": "百度：请先配置 Cookie"})
        try:
            if info.get("ck"):
                self.set_cookie(info["ck"])
            uk = info.get("uk")
            shareid = info.get("shareid")
            fid = info.get("fid")
            randsk = info.get("randsk")
            if not (uk and shareid and fid):
                # 老数据没带全：用分享 id 重新取一次 token
                tok = self.share_token(str(info.get("shareId") or ""), info.get("pwd") or "")
                uk, shareid, randsk = tok.get("uk"), tok.get("shareid"), tok.get("randsk")
                fid = fid or ""
            url = self.direct_url(uk, shareid, fid, randsk)
            if not url:
                return jdumps({"parse": 0, "url": "", "error": "百度：取直链失败（链接可能已失效或 Cookie 过期）"})
            return jdumps({"parse": 0, "url": url,
                           "header": {"User-Agent": BD_UA_NETDISK, "Referer": "https://pan.baidu.com"}})
        except Exception as e:
            return jdumps({"parse": 0, "url": "", "error": str(e)[:200]})


# ------------------------------------------------------------------ 单例
_B = None


def baidu_get(cookie=None):
    global _B
    if _B is None:
        _B = Baidu(cookie or "")
    elif cookie:
        _B.set_cookie(cookie)
    return _B


def baidu_detail_from_links(links):
    """一批百度分享链接 -> 标准 vod 结构"""
    b = baidu_get()
    if isinstance(links, str):
        links = [links]
    play_from, play_url = [], []
    vod_name, content = "", ""
    for i, link in enumerate(links):
        if not is_baidu_link(link):
            continue
        try:
            movie, videos = b.scan_share(link)
        except Exception as e:
            log("百度链接失败", str(link)[:60], e)
            continue
        if not videos:
            continue
        if not vod_name:
            vod_name = movie or "百度视频"
        content += link + "\n"
        vids = sort_video_list(videos)
        urls = []
        for v in vids:
            obj = {"pan": "baidu", "fid": v["fid"], "uk": v["uk"], "shareid": v["shareid"],
                   "randsk": v["randsk"], "shareId": v["shareId"], "ck": v.get("ck")}
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        if urls:
            prefix = ("百度#%d" % (i + 1)) if len(links) > 1 else "百度"
            play_from.append("%s (%d)" % (prefix, len(vids)))
            play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("百度：没有解析出可播放的视频（链接失效 / 需要提取码 / Cookie 过期）")
    return {"vod_name": vod_name or "百度视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}


# =====================================================================
# 站点适配层：盘搜站（MacCMS 木偶/花卷系） + 聚影 JSON 接口
# =====================================================================

TAG = "盘聚合"

CATS = [
    ("movie", "电影"),
    ("tv", "剧集"),
    ("anime", "动漫"),
    ("variety", "综艺"),
    ("doc", "纪录"),
    ("short", "短剧"),
    ("hd", "臻享/高帧"),
]

# 每个站自己的分类 id（MacCMS 这层是站方定的，不能共用）
CAT_MAP = {
    "mu": {"movie": "1", "tv": "2", "anime": "3", "variety": "29", "doc": "4", "hd": "25"},
    "hj": {"movie": "1", "tv": "2", "anime": "3", "variety": "21", "doc": "4", "short": "23",
           "hd": "22", "s4k": "24"},
    "jy": {"movie": "movie", "tv": "tv", "anime": "anime", "doc": "doc",
           "variety": "variety", "short": "other"},
}

DEFAULT_SITES = {
    "mu": ["https://www.muoua.top", "https://333.333291.xyz", "https://666.666291.xyz",
           "https://123.666291.xyz"],
    "hj": ["https://www.hjzhencai.top", "https://www.huanjuanwp.shop", "https://www.muou.asia"],
    "dd": ["https://tv.yydsys.top"],
    "og": ["https://woog.nxog.eu.org"],
    "ky": ["http://38.76.197.172:12521"],
    "hb": ["http://38.76.197.172:16969"],
    "sd": ["http://sd.sduc.site"],
    "sx": ["https://1.star2.cn"],
    "wy": ["https://www.wogg.net"],
}

# 站名（分类前缀、搜索合并标记都用它）
SITE_NAME = {
    "mu": "木偶", "hj": "花卷", "dd": "多多", "og": "欧歌", "ky": "快映",
    "hb": "虎斑", "sd": "闪电", "sx": "双星", "wy": "玩偶", "jy": "聚影",
}

NETDISK_RE = re.compile(
    r"https?://(?:pan\.baidu\.com/s/|pan\.quark\.cn/s/|drive\.uc\.cn/s/|fast\.uc\.cn/s/"
    r"|115\.com/s/|115cdn\.com/s/|anxia\.com/s/|www\.aliyundrive\.com/s/|alipan\.com/s/"
    r"|cloud\.189\.cn/(?:t/|web/share)|caiyun\.139\.com)"
    r"[^\s\"'<>()\[\]\\，。、；]+", re.I)

_ST = {
    "inited": False,
    "sites": {k: list(v) for k, v in DEFAULT_SITES.items()},
    "enable": ["mu", "hj", "dd", "og", "ky"],
    "alive": {},
    "dead": {},
    "cats": {},          # key -> [(cid, 分类名)]
    "thread": 6,
    "jy_base": "https://jying.top",
    "jy_user": "",
    "jy_pass": "",
    "jy_token": "",
}

UA_MV = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def _jd(x, default=None):
    return jloads(x, default) if isinstance(x, str) else (x if x is not None else default)


def _is_list_file(s):
    """只有真·文件地址才去读；单个 https://域名 绝不能被当成文件下载"""
    s = (s or "").strip()
    if not s:
        return False
    if s.startswith("./") or s.startswith("../") or s.startswith("file://"):
        return True
    if re.search(r"\.(txt|json)$", s, re.I):
        return True
    return False


def split_sites(v):
    """域名列表：支持 , ， ; ｜ | 空格 分隔；单个域名也照用不误"""
    if not v:
        return []
    if isinstance(v, (list, tuple)):
        items = [str(x) for x in v]
    else:
        s = str(v).strip()
        if _is_list_file(s):
            s = read_ext_value(s)
        items = re.split(r"[,，;；|｜\s]+", s or "")
    out = []
    for x in items:
        x = (x or "").strip().rstrip("/")
        if not x:
            continue
        if not x.startswith("http"):
            x = "https://" + x
        if x not in out:
            out.append(x)
    return out


# ---------------------------------------------------------------- 域名探活
def _site_base(key):
    """取该站当前可用的域名：并发探活，探到就记住；全挂就缓存 5 分钟不再重试"""
    if key in _ST["alive"]:
        return _ST["alive"][key]
    dead = _ST["dead"].get(key, 0)
    if dead and time.time() - dead < 300:
        return ""
    cands = _ST["sites"].get(key) or []
    if not cands:
        return ""

    def probe(base):
        try:
            r = http(base + "/", headers={"User-Agent": UA_MV}, timeout=6, retry=0)
            # 403/429/5xx 都不算活站（有些站对机房 IP 直接拦截）
            if r.code and r.code < 400 and len(r.content or "") > 500:
                return base
        except Exception:
            pass
        return ""

    got = ""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(6, len(cands))) as ex:
        for res in ex.map(probe, cands):
            if res and not got:
                got = res
    if got:
        _ST["alive"][key] = got
        _ST["dead"].pop(key, None)
        return got
    _ST["dead"][key] = time.time()
    log(TAG, "站点全不通，5 分钟后再试:", key)
    return ""


# ---------------------------------------------------------------- HTML 工具
def _attr_of(tag, name):
    m = re.search(r'\b%s\s*=\s*"([^"]*)"' % name, tag) or re.search(r"\b%s\s*=\s*'([^']*)'" % name, tag)
    return m.group(1) if m else ""


def _strip_tags(s):
    s = re.sub(r"<[^>]*>", "", s or "")
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
         .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
    return re.sub(r"\s+", " ", s).strip()


def _fix_pic(pic, base=""):
    pic = (pic or "").strip()
    if not pic:
        return ""
    if pic.startswith("//"):
        return "https:" + pic
    if pic.startswith("/") and base:
        return base + pic
    return pic


def _abs_url(href, base):
    href = (href or "").strip()
    if not href:
        return ""
    if href.startswith("http"):
        return href
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return base + href
    return base + "/" + href


_DETAIL_HREF = re.compile(
    r'href\s*=\s*"([^"]*?(?:/vod/detail/id/|/index\.php/vod/detail/id/|/voddetail/|/detail/)(\d+)[^"]*?)"',
    re.I)

_NOTE_RE = re.compile(
    r'<div[^>]*class="[^"]*(?:module-item-note|module-item-text|module-poster-item-note)[^"]*"[^>]*>(.*?)</div>',
    re.S | re.I)
_IMG_RE = re.compile(r"<img\b[^>]*>", re.I)


def _parse_maccms_list(html, base):
    """通用 MacCMS 列表解析：木偶(module-item) / 花卷(module-poster-item/卡片) 都能吃"""
    if not html:
        return []
    hits = list(_DETAIL_HREF.finditer(html))
    if not hits:
        return []
    seen = {}
    order = []
    for i, m in enumerate(hits):
        href, vid = m.group(1), m.group(2)
        if vid in seen:
            # 同一部片多条链接时，只补空缺字段
            continue
        start = html.rfind("<div", 0, m.start())
        start = min(x for x in (start, m.start()) if x >= 0)
        end = hits[i + 1].start() if i + 1 < len(hits) else min(len(html), m.start() + 4000)
        chunk = html[max(0, m.start() - 800):end]

        name = _attr_of(m.group(0), "title")
        if not name:
            im = _IMG_RE.search(chunk)
            if im:
                name = _attr_of(im.group(0), "alt")
        if not name:
            for cls in ("module-item-title", "module-card-item-title", "module-poster-item-title",
                        "module-search-item-title", "title"):
                mm = re.search(r'<[^>]*class="[^"]*%s[^"]*"[^>]*>(.*?)</' % re.escape(cls), chunk, re.S)
                if mm:
                    name = _strip_tags(mm.group(1))
                    if name:
                        break
        name = _strip_tags(name)
        if not name:
            continue

        pic = ""
        im = _IMG_RE.search(chunk)
        if im:
            tag = im.group(0)
            pic = _attr_of(tag, "data-original") or _attr_of(tag, "data-src") or _attr_of(tag, "src")
            if pic and ("load.gif" in pic or "lazy" in pic and not pic.startswith("http")):
                pic = _attr_of(tag, "data-original") or _attr_of(tag, "data-src") or ""
        note = ""
        nm = _NOTE_RE.search(chunk)
        if nm:
            note = _strip_tags(nm.group(1))

        seen[vid] = {
            "vod_id": vid,
            "vod_name": name,
            "vod_pic": _fix_pic(pic, base),
            "vod_remarks": note,
            "_href": _abs_url(href, base),
            "_vid": vid,
        }
        order.append(vid)
    return [seen[v] for v in order]


def _pagecount(html, pg):
    """从分页条里取总页数；取不到返回 None（调用方按「有数据就 pg+1」兜底）"""
    if not html:
        return None
    nums = [int(x) for x in re.findall(r"/page/(\d+)\.html", html)]
    nums += [int(x) for x in re.findall(r"[?&]page=(\d+)", html)]
    if nums:
        return max(nums)
    m = re.search(r"共\s*(\d+)\s*页", html)
    if m:
        return int(m.group(1))
    return None


# ---------------------------------------------------------------- 站点抓取
_CAT_LINK_RE = re.compile(
    r'href\s*=\s*"([^"]*?/vod/type/id/(\d+)\.html)"[^>]*>(.*?)</a>', re.I | re.S)


def _cats_of(key):
    """站点分类：直接读它首页导航，各站 id 自己会变，不用手写映射"""
    if key in _ST["cats"]:
        return _ST["cats"][key]
    sn = SITE_NAME.get(key) or key
    base = _site_base(key)
    out, seen = [], set()
    if base:
        try:
            r = http(base + "/", headers={"User-Agent": UA_MV}, timeout=12, retry=0)
            html = r.content or ""
            for m in _CAT_LINK_RE.finditer(html):
                cid = m.group(2)
                if cid in seen:
                    continue
                name = _strip_tags(m.group(3))
                name = re.sub(r"^(?:更多|更多)\s*", "", name).strip()
                if not name or len(name) > 8:
                    continue
                if sn and name.startswith(sn) and len(name) > len(sn):
                    name = name[len(sn):].strip()
                if not name:
                    continue
                seen.add(cid)
                out.append((cid, name))
        except Exception as e:
            log(TAG, "分类导航抓取失败", key, e)
    if not out:
        m = CAT_MAP.get(key) or {}
        for tid, name in CATS:
            if m.get(tid):
                out.append((m[tid], name))
    _ST["cats"][key] = out
    return out


def _cat_page(key, tid, pg, order):
    base = _site_base(key)
    if not base:
        return [], pg
    url = "%s/index.php/vod/show/by/%s/id/%s/page/%s.html" % (base, order or "hits", tid, pg)
    r = http(url, headers={"User-Agent": UA_MV}, timeout=15)
    html = r.content or ""
    items = _parse_maccms_list(html, base)
    pc = _pagecount(html, pg)
    for it in items:
        it["vod_id"] = key + "|" + it["_href"]
        it["vod_remarks"] = (it.get("vod_remarks") or "")
    return items, (pc or (pg + 1 if items else pg))


def _search_site(key, wd):
    base = _site_base(key)
    if not base:
        return []
    from urllib.parse import quote
    url = "%s/index.php/vod/search.html?wd=%s" % (base, quote(wd))
    r = http(url, headers={"User-Agent": UA_MV}, timeout=20)
    items = _parse_maccms_list(r.content or "", base)
    out = []
    for it in items:
        it["vod_id"] = key + "|" + it["_href"]
        out.append(it)
    return out


# ---------------------------------------------------------------- 聚影
_JY = {"token": "", "tries": 0}


def _jy_api(path, method="GET", data=None, need_token=False):
    base = _ST["jy_base"] or "https://jying.top"
    h = {"User-Agent": UA_MV, "Referer": base + "/"}
    if _JY["token"]:
        h["x-app-user-token"] = _JY["token"]
    try:
        r = http(base + path, method=method, headers=h, data=data, timeout=20)
        d = jloads(r.content or "", {}) or {}
    except Exception as e:
        log(TAG, "聚影接口异常", e)
        return {}
    if d.get("error") and need_token:
        return {}
    return d


def _jy_login():
    if _JY["token"]:
        return _JY["token"]
    if not (_ST["jy_user"] and _ST["jy_pass"]):
        return ""
    d = _jy_api("/api/app/login/", method="POST",
                data={"username": _ST["jy_user"], "password": _ST["jy_pass"]})
    tok = d.get("token") or ""
    if tok:
        _JY["token"] = tok
        kv_set("panagg_jy_token", tok)
    return tok


def _jy_cat(tid, pg):
    if not _jy_login():
        return [], pg
    path = "/api/app/movies/?page=%s&page_size=24&count=1&type=%s&ordering=-views" % (pg, tid)
    d = _jy_api(path)
    res = d.get("results") or []
    items = []
    for it in res:
        items.append({
            "vod_id": "jy|movie_%s" % it.get("id"),
            "vod_name": it.get("title") or "",
            "vod_pic": _fix_pic(it.get("cover") or ""),
            "vod_remarks": it.get("year") or "",
            "vod_tag": "folder",
            "_jy": "movie_%s" % it.get("id"),
        })
    return items, (pg + 1 if len(res) >= 24 else pg)


def _jy_search(wd, pg):
    if not _jy_login():
        return []
    from urllib.parse import quote
    d = _jy_api("/api/app/movies/?q=%s&page_size=24&page=%s&exact=1&count=1" % (quote(wd), pg))
    out = []
    for it in (d.get("results") or []):
        out.append({
            "vod_id": "jy|movie_%s" % it.get("id"),
            "vod_name": it.get("title") or "",
            "vod_pic": _fix_pic(it.get("cover") or it.get("cover_url") or ""),
            "vod_remarks": it.get("completion_status_display") or it.get("year") or "",
            "vod_tag": "folder",
            "_jy": "movie_%s" % it.get("id"),
        })
    return out


def _jy_resources(movie_id):
    d = _jy_api("/api/app/movie/%s/resources/?page=1&page_size=120" % movie_id, need_token=True)
    return d.get("resources") or []


def _jy_links(movie_id):
    """聚影：影片 -> 各网盘资源 -> access 拿目标分享链接"""
    out = []
    for res in _jy_resources(movie_id):
        rid = res.get("id")
        ticket = res.get("access_ticket") or ""
        if not rid:
            continue
        d = _jy_api("/api/app/resource/%s/access/" % rid, method="POST",
                    data={"access_ticket": ticket}, need_token=True)
        t = (d.get("target") or "").strip()
        if t:
            out.append(t)
    return out


# ---------------------------------------------------------------- 网盘链接
_PAN_ORDER = ("baidu", "quark", "uc", "115")


def _norm_link(u):
    u = (u or "").strip().rstrip('"\'<>,，。）)】]')
    u = u.replace("&amp;", "&")
    return u


def _classify(links):
    groups = {}
    for l in links:
        l = _norm_link(l)
        if not l:
            continue
        if is_baidu_link(l):
            k = "baidu"
        elif is_quark_link(l):
            k = "quark"
        elif is_uc_link(l):
            k = "uc"
        elif is_115_link(l):
            k = "115"
        else:
            continue
        arr = groups.setdefault(k, [])
        if l not in arr:
            arr.append(l)
    return groups


def _extract_links(html):
    if not html:
        return []
    seen = []
    for m in NETDISK_RE.finditer(html):
        u = _norm_link(m.group(0))
        if u not in seen:
            seen.append(u)
    # 通过 ?pwd= / 提取码 补全密码
    fixed = []
    for u in seen:
        if "pwd=" in u:
            fixed.append(u)
            continue
        pwd = ""
        idx = html.find(u.split("?")[0][-24:])
        if idx > 0:
            win = html[max(0, idx - 200):idx + 400]
            m = re.search(r"(?:提取码|密码|pwd)[:：\s=]*([A-Za-z0-9]{4})", win)
            if m:
                pwd = m.group(1)
        if pwd and "pan.baidu.com" in u:
            u = u + ("&" if "?" in u else "?") + "pwd=" + pwd
        fixed.append(u)
    return fixed


def _direct_links(html):
    """详情页里如果直接有 m3u8/mp4，也当一条线路"""
    if not html:
        return []
    out = []
    for m in re.finditer(r"https?://[^\s\"'<>]+?\.(?:m3u8|mp4)(?:\?[^\s\"'<>]*)?", html):
        u = m.group(0)
        if u not in out and "pan." not in u:
            out.append(u)
    return out[:8]


def _resolve_group(key, links):
    if key == "baidu":
        return baidu_detail_from_links(links)
    if key == "quark":
        return quark_detail_from_links(links)
    if key == "uc":
        return uc_detail_from_links(links)
    if key == "115":
        return p115_detail_from_links(links)
    raise RuntimeError("不认识的网盘")


def _pan_label(key):
    return {"baidu": "百度", "quark": "夸克", "uc": "UC", "115": "115"}.get(key, key)


# =====================================================================
# 对外接口
# =====================================================================
def init(ext=None):
    ext = ext if isinstance(ext, dict) else {}
    try:
        # 1) 账号 / cookie：可以直接填，也可以给一个 json 地址（ck_file）
        ck = {}
        src = ext.get("ck_file") or ext.get("ckjson") or ext.get("ck") or ext.get("cookie_file")
        if src:
            raw = read_ext_value(src)
            ck = jloads(raw or "", {}) or {}
            if not ck:
                log(TAG, "ck_file 不是合法 json，忽略")

        def pick(*keys):
            for k in keys:
                v = ext.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
            for k in keys:
                v = ck.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
            return ""

        qck = pick("quarkck", "quarkcookie", "quark")
        uck = pick("ucck", "uccookie", "uc")
        bck = pick("baiduck", "baiducookie", "baidu")
        c115 = pick("_115ck", "115ck", "115cookie")

        if qck:
            quark_get().set_cookie(read_ext_value(qck))
        if uck:
            uc_get().set_cookie(read_ext_value(uck))
        if bck:
            baidu_get().set_cookie(read_ext_value(bck))
        if c115:
            p115_get().set_cookie(read_ext_value(c115))

        # 2) 站点域名
        mu = split_sites(ext.get("muou_site") or ext.get("base") or ext.get("domain"))
        if mu:
            _ST["sites"]["mu"] = mu
        hj = split_sites(ext.get("zhencai_site") or ext.get("hj_site") or ext.get("site"))
        if hj:
            _ST["sites"]["hj"] = hj

        # 3) 聚影账号
        acc = ext.get("account") or ext.get("jy_account")
        if acc and isinstance(acc, str) and (acc.startswith("http") or acc.startswith("./")):
            o = jloads(read_ext_value(acc) or "", {}) or {}
            _ST["jy_user"] = str(o.get("username") or o.get("user") or "")
            _ST["jy_pass"] = str(o.get("password") or o.get("pass") or "")
        _ST["jy_user"] = str(ext.get("jy_user") or _ST["jy_user"] or "")
        _ST["jy_pass"] = str(ext.get("jy_pass") or _ST["jy_pass"] or "")
        _ST["jy_base"] = (ext.get("jy_site") or _ST["jy_base"]).rstrip("/")
        _JY["token"] = kv_get("panagg_jy_token", "") or ""

        # 4) 各站域名（每个站都能用 xxx_site 覆盖，支持多域名竖线/逗号分隔）
        for _k in DEFAULT_SITES:
            v = split_sites(ext.get("%s_site" % _k) or ext.get("site_%s" % _k))
            if v:
                _ST["sites"][_k] = v
        _ST["cats"] = {}

        # 5) 开关 & 并发
        en = ext.get("enable") or ",".join(_ST["enable"])
        if isinstance(en, str):
            en = [x.strip() for x in re.split(r"[,，;；|\s]+", en) if x.strip()]
        _ST["enable"] = [x for x in (en or []) if x in DEFAULT_SITES or x == "jy"]
        _ST["thread"] = int(ext.get("mt_thread") or ext.get("thread") or 6)
        _ST["inited"] = True
        log(TAG, "init ok  站点:%s 并发:%s 夸克:%s UC:%s 百度:%s 115:%s 聚影:%s" % (
            ",".join(_ST["enable"]), _ST["thread"], bool(qck),
            "免登录" if not uck else "已配置", bool(bck), bool(c115),
            bool(_ST["jy_user"])))
    except Exception as e:
        log(TAG, "init fail", e)


def home(filter=False):
    """分类全从各站导航现抓，站方换了分类 id 也不用改代码"""
    ob = {"key": "orderby", "name": "排序", "value": [
        {"n": "按人气", "v": "hits"}, {"n": "按时间", "v": "time"}, {"n": "按评分", "v": "score"},
    ]}
    keys = [k for k in _ST["enable"] if k != "jy"]
    got = mt_map(_cats_of, keys, thread=_ST["thread"])
    classes, filters = [], {}
    for key, cats in zip(keys, got):
        sn = SITE_NAME.get(key) or key
        for cid, name in (cats or []):
            tid = "%s|%s" % (key, cid)
            classes.append({"type_id": tid, "type_name": "%s·%s" % (sn, name)})
            filters[tid] = [ob]
    if "jy" in _ST["enable"]:
        for tid, name in CATS:
            t = "jy|%s" % tid
            classes.append({"type_id": t, "type_name": "聚影·%s" % name})
            filters[t] = [ob]
    if not classes:
        for tid, name in CATS:
            classes.append({"type_id": tid, "type_name": name})
            filters[tid] = [ob]
    return jdumps({"class": classes, "filters": filters})


def homeVod():
    """首页推荐：各站首页的最新一批，合并去重"""
    keys = [k for k in _ST["enable"] if k != "jy"]

    def one(key):
        base = _site_base(key)
        if not base:
            return []
        r = http(base + "/", headers={"User-Agent": UA_MV}, timeout=12, retry=0)
        items = _parse_maccms_list(r.content or "", base)
        for it in items:
            it["vod_id"] = key + "|" + it["_href"]
        return items

    res = mt_map(one, keys, thread=_ST["thread"])
    lst, seen = [], set()
    for items in res:
        for it in items or []:
            nk = re.sub(r"\s+", "", it.get("vod_name") or "")
            if not nk or nk in seen:
                continue
            seen.add(nk)
            lst.append(it)
    return jdumps({"list": lst[:60]})


def category(tid="movie", pg="1", filter=False, extend=None):
    try:
        pg = int(pg or 1)
    except Exception:
        pg = 1
    order = (extend or {}).get("orderby") or "hits"
    tid = str(tid or "")

    # 新格式：站key|c站内分类id
    if "|" in tid:
        key, _, cid = tid.partition("|")
        if key == "jy":
            items, p = _jy_cat(cid, pg)
        else:
            items, p = _cat_page(key, cid, pg, order)
        return jdumps({"page": pg, "pagecount": p or pg, "limit": 90, "total": 0, "list": items or []})

    # 老格式：按各站已知映射并发
    tasks = [k for k in _ST["enable"] if (CAT_MAP.get(k) or {}).get(tid)]

    def run(key):
        m = CAT_MAP.get(key) or {}
        if key == "jy":
            return _jy_cat(m[tid], pg)
        return _cat_page(key, m[tid], pg, order)

    results = mt_map(run, tasks)
    lst = []
    seen_name = set()
    pc = pg
    for r in results:
        if not r:
            continue
        items, p = r
        for it in items:
            nk = re.sub(r"\s+", "", (it.get("vod_name") or "")) + "|" + (it.get("vod_remarks") or "")
            if nk in seen_name:
                continue
            seen_name.add(nk)
            lst.append(it)
        try:
            pc = max(pc, int(p or pg))
        except Exception:
            pass
    return jdumps({"page": pg, "pagecount": pc if lst else pg, "limit": 90, "total": 0, "list": lst})


def search(wd="", quick=False, pg="1"):
    wd = (wd or "").strip()
    if not wd:
        return jdumps({"list": []})
    try:
        pg = int(pg or 1)
    except Exception:
        pg = 1
    tasks = list(_ST["enable"])

    def run(key):
        if key == "jy":
            return _jy_search(wd, pg)
        return _search_site(key, wd)

    results = mt_map(run, tasks)
    merged = {}
    order = []
    for key, items in zip(tasks, results):
        for it in items or []:
            name_key = re.sub(r"[\s·:：\-—]+", "", it.get("vod_name") or "").lower()
            if not name_key:
                continue
            tag = SITE_NAME.get(key, key)
            if name_key in merged:
                cur = merged[name_key]
                if it.get("vod_remarks") and it["vod_remarks"] not in cur["_raw"]:
                    cur["_raw"].append(it["vod_remarks"])
                cur["_src"].append([key, it.get("_href") or it.get("_jy") or it.get("vod_id")])
                if not cur.get("vod_pic") and it.get("vod_pic"):
                    cur["vod_pic"] = it["vod_pic"]
            else:
                merged[name_key] = {
                    "vod_id": "",
                    "vod_name": it.get("vod_name") or "",
                    "vod_pic": it.get("vod_pic") or "",
                    "vod_remarks": "",
                    "vod_tag": it.get("vod_tag") or "",
                    "_raw": [it["vod_remarks"]] if it.get("vod_remarks") else [],
                    "_src": [[key, it.get("_href") or it.get("_jy") or it.get("vod_id")]],
                    "_tags": [tag],
                }
                order.append(name_key)

    out = []
    for k in order:
        v = merged[k]
        srcs = []
        for s in v["_src"]:
            if s not in srcs:
                srcs.append(s)
        v["vod_id"] = jdumps({"k": srcs})
        remark = "·".join(v["_raw"][:1])
        tags = "".join(v["_tags"])
        v["vod_remarks"] = (tags + ("｜" + remark if remark else "")) if remark or tags else ""
        v.pop("_raw", None)
        v.pop("_src", None)
        v.pop("_tags", None)
        out.append(v)
    return jdumps({"list": out[:120]})


def _detail_one(key, ref):
    """抓一个详情页，返回 (元信息, 网盘链接列表, 直链列表)"""
    if key == "jy":
        mid = str(ref or "").replace("movie_", "")
        links = _jy_links(mid)
        meta = {}
        d = _jy_api("/api/app/movie/%s/" % mid)
        if d:
            meta = {"vod_name": d.get("title") or "", "vod_pic": _fix_pic(d.get("cover") or ""),
                    "vod_content": d.get("description") or "", "vod_remarks": d.get("year") or ""}
        return meta, links, []
    base = _site_base(key) if key != "jy" else ""
    url = str(ref or "").strip()
    if base and url and not url.startswith("http"):
        url = _abs_url(url, base)
    elif base and url.startswith("http"):
        # 详情页链接可能来自旧域名，换成当前探活的那个，只保留路径
        try:
            from urllib.parse import urlsplit
            sp = urlsplit(url)
            if sp.netloc and sp.netloc not in base:
                url = base.rstrip("/") + (sp.path or "/") + (("?" + sp.query) if sp.query else "")
        except Exception:
            pass
    if not url:
        return {}, [], []
    r = http(url, headers={"User-Agent": UA_MV}, timeout=20)
    html = r.content or ""
    meta = {}
    m = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.S)
    if not m:
        m = re.search(r'<[^>]*class="[^"]*page-title[^"]*"[^>]*>(.*?)</', html, re.S)
    if m:
        meta["vod_name"] = _strip_tags(m.group(1))
    im = _IMG_RE.search(html)
    if im:
        pic = (_attr_of(im.group(0), "data-original") or _attr_of(im.group(0), "data-src")
               or _attr_of(im.group(0), "src"))
        meta["vod_pic"] = _fix_pic(pic, base)
    mc = re.search(r'class="[^"]*(?:module-info-introduction-content|sqjj_a)[^"]*"[^>]*>(.*?)</div>',
                   html, re.S)
    if mc:
        meta["vod_content"] = _strip_tags(mc.group(1)).replace("[收起部分]", "")
    return meta, _extract_links(html), _direct_links(html)


def detail(id=None, *a, **kw):
    raw = id if id is not None else (a[0] if a else "")
    obj = _jd(raw, None)
    srcs = []
    if isinstance(obj, dict):
        srcs = obj.get("k") or obj.get("links") or []
    elif isinstance(raw, str) and "|" in raw:
        k, _, rest = raw.partition("|")
        srcs = [[k, rest]]
    if not srcs and isinstance(raw, str) and raw.strip():
        srcs = [["mu", raw.strip()]]

    vod = {"vod_id": raw if isinstance(raw, str) else jdumps(srcs), "vod_name": "",
           "vod_pic": "", "vod_content": "", "vod_remarks": "", "vod_year": ""}
    all_links = []
    directs = []
    for s in srcs:
        try:
            key, ref = (s[0], s[1]) if isinstance(s, (list, tuple)) and len(s) >= 2 else ("mu", s)
        except Exception:
            continue
        try:
            meta, links, dl = _detail_one(key, ref)
        except Exception as e:
            log(TAG, "详情页失败", key, e)
            continue
        if meta:
            for f in ("vod_name", "vod_pic", "vod_content", "vod_remarks"):
                if not vod.get(f) and meta.get(f):
                    vod[f] = meta[f]
        for l in links:
            if l not in all_links:
                all_links.append(l)
        for l in dl:
            if l not in directs:
                directs.append(l)

    groups = _classify(all_links)
    froms, urls = [], []
    contents = []
    keys = [k for k in _PAN_ORDER if groups.get(k)]
    resolved = mt_map(lambda k: _resolve_group(k, groups[k]), keys, thread=min(4, max(1, len(keys))))
    for key, r in zip(keys, resolved):
        if not r:
            continue
        if r.get("vod_play_from"):
            froms.append(r["vod_play_from"])
            urls.append(r["vod_play_url"])
            if r.get("vod_content"):
                contents.append(r["vod_content"].strip())
            if not vod["vod_name"] and r.get("vod_name"):
                vod["vod_name"] = r["vod_name"]

    if directs:
        n = len(directs)
        froms.append("直链")
        urls.append("#".join("第%d集$%s" % (i + 1, u) for i, u in enumerate(directs)))

    if not froms:
        vod["vod_name"] = vod["vod_name"] or "没解析出线路"
        tip = "分享链接 %d 条" % len(all_links) if all_links else "详情页里没找到网盘链接"
        vod["vod_content"] = (vod.get("vod_content") or "") + "\n" + tip + "\n可能原因：链接失效、需要提取码、对应网盘 Cookie 失效。"
        return jdumps({"list": [vod]})

    vod["vod_play_from"] = "$$$".join(froms)
    vod["vod_play_url"] = "$$$".join(urls)
    vod["vod_name"] = vod["vod_name"] or "网盘聚合"
    if contents:
        vod["vod_content"] = ((vod.get("vod_content") or "") + "\n" +
                              "\n".join(dict.fromkeys(contents))).strip()
    return jdumps({"list": [vod]})


def play(flag=None, id=None, vipFlags=None, *a, **kw):
    info = _jd(id, None)
    if isinstance(info, dict) and str(info.get("url") or "").startswith("http"):
        return jdumps({"parse": 0, "url": info["url"]})
    if isinstance(id, str) and id.startswith("http"):
        return jdumps({"parse": 0, "url": id})
    pan = (info or {}).get("pan") if isinstance(info, dict) else ""
    if not pan:
        f = flag or ""
        if "百度" in f:
            pan = "baidu"
        elif "夸克" in f:
            pan = "quark"
        elif "UC" in f or "uc" in f:
            pan = "uc"
        elif "115" in f:
            pan = "115"
    try:
        if pan == "baidu":
            return baidu_get().play_from_info(info)
        if pan == "quark":
            return quark_get().play_from_info(info)
        if pan == "uc":
            return uc_get().play_from_info(info)
        if pan == "115":
            return p115_get().play_from_info(info)
    except Exception as e:
        log(TAG, "play fail", e)
        return jdumps({"parse": 0, "url": "", "error": str(e)[:200]})
    return jdumps({"parse": 0, "url": "", "error": "不认识的播放参数"})


def proxy(params=None):
    return "{}"


# 客户端认哪套名字都能调
homeContent = home
categoryContent = category
detailContent = lambda ids: detail(ids[0] if isinstance(ids, (list, tuple)) and ids else ids)
searchContent = search
playerContent = play
home_vod = homeVod


try:
    from base.spider import Spider as _BaseSpider
except Exception:
    _BaseSpider = object


class Spider(_BaseSpider):
    def init(self, extend=""):
        return init(jloads(extend, {}) if isinstance(extend, str) else (extend or {}))

    def homeContent(self, filter):
        return home(filter)

    def homeVideoContent(self):
        return homeVod()

    def categoryContent(self, tid, pg, filter, extend):
        return category(tid, pg, filter, extend)

    def detailContent(self, ids):
        return detail(ids[0] if isinstance(ids, (list, tuple)) and ids else ids)

    def searchContent(self, key, quick, pg="1"):
        return search(key, quick, pg)

    def playerContent(self, flag, id, vipFlags):
        return play(flag, id, vipFlags)


# =====================================================================
# 本地自测（客户端加载时不会执行；命令行 python3 网盘本地版.py 可自检）
# =====================================================================
if __name__ == "__main__":
    import time as _t
    print("[自测] init ...")
    init({})
    _s = _t.time()
    h = jloads(home(), {}) or {}
    print("[自测] home %.1fs 分类 %d -> %s" % (
        _t.time() - _s, len(h.get("class") or []),
        ", ".join(c["type_name"] for c in (h.get("class") or [])[:6])))
    _s = _t.time()
    r = jloads(search("误杀"), {}) or {}
    print("[自测] search %.1fs -> %d 条" % (_t.time() - _s, len(r.get("list") or [])))
    for it in (r.get("list") or [])[:3]:
        print("        -", it.get("vod_name"), "|", it.get("vod_remarks"))
    if r.get("list"):
        _s = _t.time()
        d = jloads(detail(r["list"][0]["vod_id"]), {}) or {}
        v = (d.get("list") or [{}])[0]
        print("[自测] detail %.1fs 线路 -> %s" % (_t.time() - _s, v.get("vod_play_from")))
