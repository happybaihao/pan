#!/usr/bin/python
# -*- coding: utf-8 -*-
"""
观影（教父系站点群）—— CatVod / OK影视 / TVBox 通用 Python 源
由 YingBox T4 插件「观影 -YingBox.js」移植，协议改为 py 单文件源，不再依赖 ../pan 网盘桥模块。

相对原 js / 旧 py 模板的改动：
  1. 保留原 js 的会话层：多域自动切换 + POW 门禁 + 表单登录 + 会话缓存 + 并发登录去重；
  2. 保留原 js 的三级目录：影片入口(folder) -> 网盘分组(folder) -> 分享列表(folder) -> 分享详情(可播集)；
  3. 网盘列目录不再 require ../pan，改为内置 PanBridge：
       有 pan_api（你自己的网盘桥 HTTP）  -> 走 HTTP 列目录/解析直链；
       没有 pan_api                      -> 内置 夸克/UC/百度 匿名列目录（尽力），直链给不了就降级原链接；
  4. 修「TV 端搜索卡死」：搜索只打 JSON 接口、单域尝试、总耗时预算、结果缓存、
     登录失败冷却，不再 6 个域 x 20 秒超时地顺序死等；SPA 页面兜底默认关闭（ext 可开）。

协议返回：homeContent / homeVideoContent / categoryContent / searchContent /
          detailContent / playerContent，folder 下钻走 vod_tag="folder"。
"""
import base64
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlparse

import requests
from base.spider import Spider

try:
    requests.packages.urllib3.disable_warnings(
        requests.packages.urllib3.exceptions.InsecureRequestWarning
    )
except Exception:
    pass

# ------------------------------------------------------------------ 常量配置
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

DEFAULT_HOSTS = [
    "https://www.xn--wcv59z.com",              # 教父.com
    "https://www.xn--kivn76b41nnhi.com",       # 星际穿越.com
    "https://www.xn--10vr61a3xc5x3b.com",      # 盗梦空间.com
    "https://www.xn--vcsx1ip8b8w4i.com",       # 黑客帝国.com
    "https://www.xn--74qz10cqsltibh40akss.com",  # 肖申克的救赎.com
    "https://www.hgeme.com",
]

CLASSES = [
    {"type_id": "home", "type_name": "最新"},
    {"type_id": "mv", "type_name": "电影"},
    {"type_id": "tv", "type_name": "剧集"},
    {"type_id": "ac", "type_name": "动漫"},
]

SESSION_TTL = 6 * 3600       # 站点会话 6 小时
POW_TTL = 1800               # POW 通过后 30 分钟内复用
LOGIN_COOLDOWN = 20          # 登录失败冷却，避免每次请求都撞一次登录
PANLIST_TTL = 300            # /res/downurl 结果缓存
PAN_LIST_TTL = 600           # 网盘分享目录缓存
SEARCH_TTL = 300             # 搜索结果缓存
SEARCH_BUDGET_QUICK = 7      # quickSearch 总预算（秒）
SEARCH_BUDGET_FULL = 15      # 完整搜索总预算（秒）
MAX_PAN_ITEMS = 60           # 单分享最多出多少集
PAN_SHARE_MAX = 8            # 详情里最多展开几条分享
PAN_SHARE_PER_PAN = 3        # 每个网盘最多几条分享
PAN_LIST_CONCURRENCY = 6     # 并发列目录
PAN_LIST_TIMEOUT = 9         # 单分享列目录超时
PAN_ORDER = ["baidu", "quark", "uc", "aliyun", "115", "123", "guangya", "Thunder"]

BLOCK_PAN = ("123",)  # 站点里 123 盘链接多为死链，沿用旧模板的屏蔽规则
BLOCK_PAN_DOMAIN = ("123pan", "123684", "123865", "123912")

ID_ENTRY = "gfe~"
ID_PAN = "gfp~"
ID_SHARE = "gfs~"

_IMG_RULES = [
    (re.compile(r"pan\.quark\.cn", re.I), "quark", "夸克网盘"),
    (re.compile(r"pan\.baidu\.com", re.I), "baidu", "百度网盘"),
    (re.compile(r"alipan\.com|aliyundrive\.com", re.I), "aliyun", "阿里云盘"),
    (re.compile(r"115\.com", re.I), "115", "115网盘"),
    (re.compile(r"drive\.uc\.cn", re.I), "uc", "UC网盘"),
    (re.compile(r"cloud\.189\.cn", re.I), "tianyi", "天翼网盘"),
    (re.compile(r"caiyun\.139\.com", re.I), "mobile", "移动网盘"),
    (re.compile(r"guangyapan\.com", re.I), "guangya", "光鸭网盘"),
    (re.compile(r"123(?:684|685|865|912|pan|592)\.(?:com|cn)", re.I), "123", "123网盘"),
    (re.compile(r"xunlei\.com|pan\.xunlei", re.I), "xunlei", "迅雷网盘"),
]


def _safe_json(text):
    try:
        return json.loads(text)
    except Exception:
        return None


def _b64u(text):
    return base64.urlsafe_b64encode(str(text).encode("utf-8")).decode().rstrip("=")


def _unb64u(text):
    try:
        s = str(text).replace("-", "+").replace("_", "/")
        s += "=" * (-len(s) % 4)
        return base64.urlsafe_b64decode(s.encode()).decode("utf-8", "ignore")
    except Exception:
        return ""


def clean_text(value):
    s = "" if value is None else str(value)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("\u00a0", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", s).strip()


def clean_name(value, fallback=""):
    s = clean_text(value)
    s = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]", "", s)
    s = s.replace("$", "").replace("#", "").strip(" .-·、")
    if len(s) > 60:
        s = s[:60] + "…"
    return s or fallback or ""


def fmt_size(n):
    try:
        v = float(n or 0)
    except Exception:
        return ""
    if v <= 0:
        return ""
    for unit in ("B", "K", "M", "G", "T"):
        if v < 1024 or unit == "T":
            if unit == "B":
                return "%d%s" % (v, unit)
            return ("%d%s" % (v, unit)) if v >= 100 else ("%.1f%s" % (v, unit))
        v /= 1024.0
    return ""


def nat_key(s):
    return [int(x) if x.isdigit() else x.lower()
            for x in re.split(r"(\d+)", str(s or ""))]


def share_age_days(raw):
    text = clean_text(raw)
    if not text:
        return 9999
    if re.search(r"今天|刚刚|分钟前", text):
        return 0
    if "昨天" in text:
        return 1
    if "前天" in text:
        return 2
    m = re.search(r"(\d+)\s*天前", text)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)\s*小时前", text)
    if m:
        return int(m.group(1)) // 24
    m = re.search(r"(\d+)\s*个?月前", text)
    if m:
        return int(m.group(1)) * 30
    m = re.search(r"(\d+)\s*年前", text)
    if m:
        return int(m.group(1)) * 365
    m = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", text)
    if m:
        try:
            then = time.mktime((int(m.group(1)), int(m.group(2)), int(m.group(3)),
                                0, 0, 0, 0, 0, -1))
            days = int((time.time() - then) / 86400)
            return days if days >= 0 else 0
        except Exception:
            return 9999
    return 9999


def normalize_share(raw):
    """站点给的网盘链接常带默认端口（pan.quark.cn:443），先剥掉，否则网盘判断会认不出。"""
    url = str(raw or "").strip()
    if not url:
        return ""
    try:
        o = urlparse(url)
        if not o.scheme or not o.netloc:
            return url
        net = o.netloc
        net = re.sub(r":(80|443)$", "", net)
        out = "%s://%s%s" % (o.scheme, net, o.path or "/")
        if o.query:
            out += "?" + o.query
        if o.fragment:
            out += "#" + o.fragment
        return out
    except Exception:
        return re.sub(r":(80|443)(?=/)", "", url)


def detect_pan(url):
    clean = normalize_share(url)
    for rule, ptype, name in _IMG_RULES:
        if rule.search(clean):
            return ptype, name
    host = ""
    try:
        host = (urlparse(clean).hostname or "").replace("www.", "", 1)
    except Exception:
        pass
    return "pan", host or "网盘"


def pan_label(raw, fallback=""):
    text = clean_text(raw)
    if not text:
        return fallback
    tags = []

    def push(t):
        if t and t not in tags:
            tags.append(t)

    up = text.upper()
    if "4K" in up:
        push("4K")
    if re.search(r"原盘|REMUX", up):
        push("原盘")
    if re.search(r"DV|DOLBY\s*VISION|杜比视界", up):
        push("DV")
    if "HDR" in up:
        push("HDR")
    if "1080P" in up:
        push("1080P")
    elif "720P" in up:
        push("720P")
    if re.search(r"高清|超清", text):
        push("高清")
    m = re.search(r"全\s*([一二三四五六七八九十百\d]+)\s*[集话話]", text)
    if m:
        push("全%s集" % m.group(1))
    m = re.search(r"([\d.]+)\s*(TB|GB|G|T)(?![A-Z])", text, re.I)
    if m:
        push("%s%s" % (m.group(1), "T" if m.group(2).upper().startswith("T") else "G"))
    if len(tags) >= 2:
        return "·".join(tags[:4])
    return (clean_name(text, fallback)[:26] or fallback)


def expand_episodes(items):
    """在线线路的 list 是「集范围描述」：电影 ["HD中字"]，剧集 [[["第","集"],[1,10]]]。"""
    out = []
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, (str, int)):
            out.append(str(item))
            continue
        if not isinstance(item, list) or len(item) < 2 or not isinstance(item[0], list):
            continue
        prefix = str(item[0][0] or "") if len(item[0]) > 0 else ""
        suffix = str(item[0][1] or "") if len(item[0]) > 1 else ""
        rng = item[1]
        nums = []
        if isinstance(rng, list):
            try:
                a, b = int(rng[0]), int(rng[1])
                if 0 <= a <= b and b - a < 5000:
                    nums = list(range(a, b + 1))
            except Exception:
                nums = []
        else:
            try:
                nums = [int(rng)]
            except Exception:
                nums = []
        for n in nums:
            out.append("%s%d%s" % (prefix, n, suffix))
    return out


# =================================================================== 网盘桥
# 驱动列目录结果缓存：同一分享 3 分钟内不重复打网盘接口（TV 端来回点不卡）
_SCAN_CACHE = {}
_SCAN_TTL = 180


def _scan_cached(key, fn):
    now = time.time()
    hit = _SCAN_CACHE.get(key)
    if hit and now - hit[0] < _SCAN_TTL:
        return hit[1]
    val = fn()  # 只缓存成功结果；异常向外抛，不写缓存
    _SCAN_CACHE[key] = (now, val)
    if len(_SCAN_CACHE) > 300:
        for k in [k for k, v in _SCAN_CACHE.items() if now - v[0] >= _SCAN_TTL]:
            _SCAN_CACHE.pop(k, None)
    return val


class PanCheck(object):
    """可选：外部盘检服务，批量筛掉已确认失效的分享链接。

    ext.pancheck 填服务地址（例如 https://pancheck.880086.xyz）即开启；
    留空 = 不启用。只剔除服务明确回「invalid」的链接，pending（还在检测）
    一律保留，绝不猜。服务不可用时静默跳过，不影响播放主流程。
    """

    def __init__(self, api, timeout=6, debug=None):
        self.api = str(api or "").strip().rstrip("/")
        self.timeout = max(3, min(int(timeout or 6), 15))
        self.debug = debug
        self._cache = {}          # url -> (过期时间, 是否失效)
        self._lock = threading.Lock()

    @property
    def enabled(self):
        return bool(self.api)

    def dead_links(self, urls):
        """返回确认失效的链接集合。"""
        if not self.enabled or not urls:
            return set()
        now = time.time()
        todo, dead = [], set()
        with self._lock:
            for u in urls:
                hit = self._cache.get(u)
                if hit and hit[0] > now:
                    if hit[1]:
                        dead.add(u)
                else:
                    todo.append(u)
        if not todo:
            return dead
        try:
            r = requests.post(self.api + "/api/v1/links/check",
                              json={"links": todo[:200]}, timeout=self.timeout, verify=False)
            j = r.json()
        except Exception:
            return dead
        if not isinstance(j, dict):
            return dead
        bad = set(j.get("invalid_links") or [])
        dead |= bad
        with self._lock:
            ttl_ok, ttl_bad = 1800, 3600
            for u in todo:
                self._cache[u] = (now + (ttl_bad if u in bad else ttl_ok), u in bad)
            if len(self._cache) > 500:
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
        return dead


class PanBridge(object):
    """网盘列目录 / 直链解析。

    模式一（推荐）：ext.pan_api 指向你自己的网盘桥，两个接口：
        GET {pan_api}/list?url=<分享链接>            -> {"dead":false,"files":[{"name","size","fid"}]}
        GET {pan_api}/play?url=<分享链接>&fid=<fid>  -> {"url":"http...","header":{...},"parse":0}
    模式二：不配 pan_api 时内置尽力列目录（夸克/UC 走分享匿名接口，百度走 share/list），
            能列出文件名就在详情里出集；直链解析只有夸克/UC 且给了 pan_cookie 才尝试，
            其余统一降级为「打开原链接」。
    """

    def __init__(self, spider):
        self.sp = spider
        self.api = (spider.pan_api or "").rstrip("/")
        self.cookies = spider.pan_cookies or {}
        self.timeout = min(spider.timeout, 8)
        self.budget = 12          # 单个分享列目录的总耗时上限
        self._cache = {}
        self._lock = threading.Lock()
        self._sess = requests.Session()
        self._sess.verify = False
        self._sess.headers.update({
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
        })
        self.budget = 20          # 单个分享列目录的总耗时上限（驱动递归比匿名接口慢）
        self._recs = {}           # (分享链接, fid) -> 驱动原始记录（含 stoken/sekey 等）
        self._recs_lock = threading.Lock()
        self._drv_ok = self._init_drivers()

    # ---------------------------------------------------------------- 基础
    def has_account(self, ptype):
        if self.api:
            return True
        return bool(self.cookies.get(ptype))

    def _cache_get(self, key):
        with self._lock:
            hit = self._cache.get(key)
        if hit and hit[0] > time.time():
            return True, hit[1]
        return False, None

    def _cache_set(self, key, value, ttl):
        with self._lock:
            if len(self._cache) > 200:
                now = time.time()
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            self._cache[key] = (time.time() + ttl, value)

    # ---------------------------------------------------------------- list
    def list(self, share_url):
        share_url = normalize_share(share_url)
        if not share_url:
            return None
        key = ("L", share_url)
        hit, value = self._cache_get(key)
        if hit:
            return value
        data = None
        try:
            data = self._http_list(share_url) if self.api else self._builtin_list(share_url)
        except Exception:
            data = None
        if data and data.get("files"):
            self._cache_set(key, data, PAN_LIST_TTL)
        else:
            # 失败也记一小段时间，避免每次进详情都把每个死链重打一遍
            self._cache_set(key, {"dead": True, "files": []}, 120)
        return data

    def _http_list(self, url):
        resp = None
        try:
            resp = self._sess.get(self.api + "/list", params={"url": url}, timeout=self.timeout)
            j = _safe_json(resp.text)
        except Exception:
            j = None
        if j is None:
            try:
                resp = self._sess.post(self.api + "/list", json={"url": url}, timeout=self.timeout)
                j = _safe_json(resp.text)
            except Exception:
                j = None
        if not isinstance(j, dict):
            return None
        files = j.get("files")
        if not isinstance(files, list):
            data = j.get("data")
            files = data.get("files") if isinstance(data, dict) else None
        if not isinstance(files, list) or not files:
            return None
        out = []
        for f in files:
            if not isinstance(f, dict):
                continue
            name = f.get("name") or f.get("file_name") or f.get("filename")
            if not name:
                continue
            try:
                size = int(f.get("size") or 0)
            except Exception:
                size = 0
            fid = f.get("fid") or f.get("file_id") or f.get("id") or ""
            out.append({"name": str(name), "size": size, "fid": str(fid)})
        if not out:
            return None
        return {"dead": bool(j.get("dead")), "files": out}

    def _init_drivers(self):
        """把内置的夸克 / UC / 百度 驱动挂上，cookie 来自 ext。

        对应 ext：quarkck / ucck / baiduck（也认 quarkcookie / uccookie / baiducookie），
        或 ck_file 指向一个 {"quarkck":..,"ucck":..,"baiduck":..} 的 JSON。
        UC 部分接口免登录，夸克列目录免登录但直链要 cookie，百度必须 cookie。
        """
        try:
            ck = self.cookies or {}
            q = ck.get("quark") or ""
            u = ck.get("uc") or ""
            b = ck.get("baidu") or ""
            if q:
                quark_get().set_cookie(q)
            if u:
                uc_get().set_cookie(u)
            if b:
                baidu_get().set_cookie(b)
            if self.sp.debug:
                self.sp._log("驱动就绪 夸克=%s UC=%s 百度=%s"
                             % (bool(q), bool(u) or "免登录", bool(b)))
            return True
        except Exception as e:
            self.sp._log("驱动初始化失败 %s" % str(e)[:120])
            return False

    def _scan(self, ptype, url):
        """调驱动列目录，带总耗时预算，超时就放弃（不能把 TV 端卡死）。"""
        if ptype == "quark":
            fn = lambda: _scan_cached("q|" + url, lambda: quark_get().scan_share(url))
        elif ptype == "uc":
            fn = lambda: _scan_cached("u|" + url, lambda: uc_get().scan_share(url))
        elif ptype == "baidu":
            fn = lambda: _scan_cached("b|" + url, lambda: baidu_get().scan_share(url))
        else:
            return ("", [])
        ex = ThreadPoolExecutor(max_workers=1)
        try:
            fut = ex.submit(fn)
            return fut.result(timeout=self.budget)
        except Exception as e:
            self.sp._log("驱动扫描失败 %s %s" % (ptype, str(e)[:120]))
            return ("", [])
        finally:
            ex.shutdown(wait=False)

    def _builtin_list(self, url):
        """内置驱动列目录：分享链接 -> 真实文件清单（带播放所需凭证）。"""
        ptype, _ = detect_pan(url)
        if ptype not in ("quark", "uc", "baidu"):
            return None
        title, videos = self._scan(ptype, url)
        if not videos:
            return None
        files = []
        with self._recs_lock:
            for v in videos:
                fid = str(v.get("fid") or "")
                name = str(v.get("file_name") or "")
                if not fid or not name:
                    continue
                rec = dict(v)
                rec["pan"] = ptype
                if ptype == "quark":
                    rec["mode"] = "无限"     # 走 file/download 直链，不转存进网盘
                self._recs[(url, fid)] = rec
                try:
                    size = int(v.get("size") or 0)
                except Exception:
                    size = 0
                files.append({"name": name, "size": size, "fid": fid})
        if not files:
            return None
        files = dedup_videos(sort_video_list(files, "name"), "name")
        self.sp._log("网盘 %s 列出 %d 个文件 %s" % (ptype, len(files), title or ""))
        return {"dead": False, "files": files}

    def _driver_play(self, url, fid, ptype):
        """用驱动把分享文件换成真实直链（夸克/UC 走多线程分片代理）。"""
        if not fid:
            return None
        rec = None
        with self._recs_lock:
            rec = self._recs.get((url, fid))
        if not rec:
            # 进程重启后内存映射没了：重列一次目录把 fid 找回来
            self.list(url)
            with self._recs_lock:
                rec = self._recs.get((url, fid))
        if not rec:
            self.sp._log("播放凭证丢失 %s %s" % (ptype, fid))
            return None
        obj = {"quark": quark_get, "uc": uc_get, "baidu": baidu_get}[ptype]()
        try:
            res = obj.play_from_info(rec)
        except Exception as e:
            self.sp._log("取直链失败 %s %s" % (ptype, str(e)[:120]))
            return None
        j = res if isinstance(res, dict) else jloads(res, {}) or {}
        u = str(j.get("url") or "")
        if not u:
            return None
        return {"parse": int(j.get("parse") or 0), "jx": 0, "url": u,
                "header": j.get("header") or {}}

    # ---------------------------------------------------------------- 夸克 / UC
    @staticmethod
    def _quark_ids(url):
        m = re.search(r"/(?:s|web/share)/([0-9A-Za-z_\-]+)", url)
        pid = m.group(1) if m else ""
        m2 = re.search(r"[?&]pwd=([0-9A-Za-z]{1,8})", url)
        pwd = m2.group(1) if m2 else ""
        if not pwd:
            m3 = re.search(r"[?&]passcode=([0-9A-Za-z]{1,8})", url)
            pwd = m3.group(1) if m3 else ""
        return pid, pwd

    def _quark_host(self, ptype):
        return "https://drive-m.uc.cn" if ptype == "uc" else "https://drive-m.quark.cn"

    def _quark_token(self, host, pid, pwd):
        r = self._sess.post(
            host + "/1/clouddrive/share/sharepage/token?pr=ucpro&fr=pc",
            json={"pwd_id": pid, "passcode": pwd or ""},
            timeout=self.timeout,
        )
        j = _safe_json(r.text) or {}
        data = j.get("data") or {}
        return str(data.get("stoken") or "")

    def _quark_dir(self, host, pid, stoken, pdir):
        r = self._sess.get(
            host + "/1/clouddrive/share/sharepage/detail",
            params={
                "pr": "ucpro", "fr": "pc", "pwd_id": pid, "stoken": stoken,
                "pdir_fid": pdir, "force": "0", "_page": "1", "_size": "100",
                "_fetch_banner": "0", "_fetch_share": "1", "_fetch_total": "1",
                "_sort": "file_type:asc,file_name:asc",
            },
            timeout=self.timeout,
        )
        j = _safe_json(r.text) or {}
        data = j.get("data") or {}
        items = data.get("list") or []
        return items if isinstance(items, list) else []

    def _quark_list(self, url, ptype):
        pid, pwd = self._quark_ids(url)
        if not pid:
            return None
        host = self._quark_host(ptype)
        stoken = self._quark_token(host, pid, pwd)
        if not stoken:
            return None
        files, queue, depth = [], [("0", 0)], 0
        seen_dirs = set()
        started = time.time()
        # 分享根目录经常是「一季一个文件夹」，向下展开两层，凑成可播的文件清单
        while queue and depth < 50 and len(files) < MAX_PAN_ITEMS:
            if time.time() - started > self.budget:
                break
            pdir, level = queue.pop(0)
            items = self._quark_dir(host, pid, stoken, pdir)
            for it in items:
                if len(files) >= MAX_PAN_ITEMS:
                    break
                name = it.get("file_name") or it.get("name") or ""
                if not name:
                    continue
                fid = str(it.get("fid") or "")
                if it.get("dir"):
                    if level < 2 and fid and fid not in seen_dirs:
                        seen_dirs.add(fid)
                        queue.append((fid, level + 1))
                    continue
                try:
                    size = int(it.get("size") or 0)
                except Exception:
                    size = 0
                files.append({"name": str(name), "size": size, "fid": str(it.get("fid") or "")})
            depth += 1
        if not files:
            return None
        return {"dead": False, "files": files}

    def _quark_play(self, url, fid):
        cookie = self.cookies.get("quark") or self.cookies.get("uc") or ""
        if not cookie:
            return None
        pid, pwd = self._quark_ids(url)
        ptype = "uc" if "uc.cn" in url else "quark"
        host = self._quark_host(ptype)
        stoken = self._quark_token(host, pid, pwd)
        if not stoken or not fid:
            return None
        r = self._sess.post(
            host + "/1/clouddrive/share/sharepage/download?pr=ucpro&fr=pc",
            json={"fids": [fid], "pwd_id": pid, "stoken": stoken},
            headers={"Cookie": cookie},
            timeout=self.timeout,
        )
        j = _safe_json(r.text) or {}
        data = j.get("data")
        direct = ""
        if isinstance(data, dict):
            direct = data.get("download_url") or ""
            if not direct and isinstance(data.get("list"), list) and data["list"]:
                direct = data["list"][0].get("download_url") or ""
        elif isinstance(data, list) and data:
            direct = data[0].get("download_url") or ""
        if not direct:
            return None
        return {
            "parse": 0, "jx": 0, "url": direct,
            "header": {
                "User-Agent": UA,
                "Referer": "https://pan.quark.cn/" if ptype == "quark" else "https://drive.uc.cn/",
                "Cookie": cookie,
            },
        }

    # ---------------------------------------------------------------- 百度（尽力列目录）
    def _baidu_list(self, url):
        m = re.search(r"pan\.baidu\.com/s/([0-9A-Za-z_\-]+)", url)
        if not m:
            return None
        short = m.group(1)
        pwd = ""
        m2 = re.search(r"[?&]pwd=([0-9A-Za-z]{1,8})", url)
        if m2:
            pwd = m2.group(1)
        sess = requests.Session()
        sess.verify = False
        sess.headers.update({"User-Agent": UA, "Referer": "https://pan.baidu.com/"})
        try:
            page = sess.get("https://pan.baidu.com/s/%s" % short, timeout=self.timeout).text or ""
        except Exception:
            return None
        sm = re.search(r'"shareid"\s*:\s*(\d+)', page)
        um = re.search(r'"uk"\s*:\s*"?(\d+)', page)
        if not sm or not um:
            return None
        shareid, uk = sm.group(1), um.group(1)
        if pwd:
            try:
                sess.post(
                    "https://pan.baidu.com/share/verify",
                    params={"shareid": shareid, "uk": uk, "t": str(int(time.time() * 1000)),
                            "channel": "chunlei", "web": "1", "app_id": "250528", "clienttype": "0"},
                    data={"pwd": pwd, "vcode": "", "vcode_str": ""},
                    timeout=self.timeout,
                )
            except Exception:
                pass

        def listing(d, level, out):
            if level > 2 or len(out) >= MAX_PAN_ITEMS:
                return
            try:
                r = sess.get(
                    "https://pan.baidu.com/share/list",
                    params={
                        "uk": uk, "shareid": shareid, "order": "other", "desc": "1",
                        "showempty": "0", "web": "1", "page": "1", "num": "100",
                        "dir": d, "t": str(int(time.time() * 1000)),
                        "channel": "chunlei", "clienttype": "0", "root": "1" if d == "/" else "0",
                    },
                    timeout=self.timeout,
                )
                j = _safe_json(r.text) or {}
            except Exception:
                return
            for it in (j.get("list") or []):
                if len(out) >= MAX_PAN_ITEMS:
                    return
                name = it.get("server_filename") or ""
                if not name:
                    continue
                if it.get("isdir"):
                    listing(it.get("path") or d, level + 1, out)
                    continue
                try:
                    size = int(it.get("size") or 0)
                except Exception:
                    size = 0
                out.append({"name": str(name), "size": size, "fid": str(it.get("fs_id") or "")})

        files = []
        listing("/", 0, files)
        if not files:
            return None
        return {"dead": False, "files": files}

    # ---------------------------------------------------------------- play
    def resolve(self, share_url, fid=""):
        share_url = normalize_share(share_url)
        key = ("P", share_url, str(fid or ""))
        hit, value = self._cache_get(key)
        if hit:
            return value
        out = None
        try:
            if self.api:
                out = self._http_play(share_url, fid)
            else:
                ptype, _ = detect_pan(share_url)
                if ptype in ("quark", "uc", "baidu"):
                    out = self._driver_play(share_url, fid, ptype)
        except Exception:
            out = None
        self._cache_set(key, out, 1800 if out else 120)
        return out

    def _http_play(self, url, fid):
        j = None
        try:
            r = self._sess.get(self.api + "/play", params={"url": url, "fid": fid or ""},
                               timeout=self.timeout)
            j = _safe_json(r.text)
        except Exception:
            j = None
        if j is None:
            try:
                r = self._sess.post(self.api + "/play", json={"url": url, "fid": fid or ""},
                                    timeout=self.timeout)
                j = _safe_json(r.text)
            except Exception:
                j = None
        if not isinstance(j, dict):
            return None
        u = j.get("url") or j.get("play_url") or ""
        if not u:
            return None
        if str(u).startswith("push://"):
            return {"parse": 0, "jx": 0, "url": u, "header": j.get("header") or {}}
        return {
            "parse": int(j.get("parse") or 0),
            "jx": int(j.get("jx") or 0),
            "url": u,
            "header": j.get("header") or {},
        }


# =================================================================== 主类
class Spider(Spider):
    def getName(self):
        return "观影"

    # ---------------------------------------------------------------- 初始化
    def init(self, extend=""):
        ext = self._ext(extend)
        inner = ext.get("ext")
        if isinstance(inner, dict):
            merged = dict(ext)
            merged.update(inner)
            ext = merged

        hosts = ext.get("hosts")
        if isinstance(hosts, str):
            hosts = [h.strip() for h in re.split(r"[,;\s]+", hosts) if h.strip()]
        if not isinstance(hosts, list) or not hosts:
            hosts = list(DEFAULT_HOSTS)
        norm = []
        for h in hosts:
            h = str(h).strip().rstrip("/")
            if not h:
                continue
            if not h.lower().startswith("http"):
                h = "https://" + h
            norm.append(h)
        self.hosts = norm or list(DEFAULT_HOSTS)

        host = str(ext.get("host") or ext.get("url") or "").strip().rstrip("/")
        if host:
            if not host.lower().startswith("http"):
                host = "https://" + host
            self.hosts = [host] + [h for h in self.hosts if h != host]
        self.host = self.hosts[0]

        self.user = str(ext.get("username") or ext.get("user") or "").strip()
        self.pwd = str(ext.get("password") or ext.get("pwd") or "")
        self.cookie = str(ext.get("cookie") or "").strip()

        self.pan_api = str(ext.get("pan_api") or "").strip()
        self.pan_cookies = self._pan_cookies(ext)
        self.pancheck = PanCheck(ext.get("pancheck") or ext.get("pan_check") or "",
                                 timeout=ext.get("pancheck_timeout") or 6)

        self.timeout = self._int(ext.get("timeout"), 12, 5, 40)
        self.connect_timeout = 5
        # 搜索是否回落去解析 SPA 页面（默认关：那一步是 TV 端卡死的主因）
        self.search_fallback = str(ext.get("search_fallback") or "0") in ("1", "true", "True", "yes")
        # flat=1：不走向导三级 folder，列表点开直接出「按网盘分组的线路」
        # （老客户端不认嵌套 folder 时用它，等价于原 js 的 detailContent）
        self.flat = str(ext.get("flat") or "0") in ("1", "true", "True", "yes")
        self.debug = str(ext.get("debug") or "0") in ("1", "true", "True", "yes")

        self._lock = threading.RLock()
        self._sessions = {}
        self._sess_lock = threading.RLock()
        self._preferred = self.host
        self._panlist_cache = {}
        self._search_cache = {}
        self._detail_cache = {}
        self._titles = {}
        self._title_lock = threading.RLock()
        self.pan = PanBridge(self)

    @staticmethod
    def _int(value, default, lo, hi):
        try:
            v = int(value)
        except Exception:
            return default
        return max(lo, min(hi, v))

    @staticmethod
    def _pan_cookies(ext):
        """网盘 cookie 汇总：同时认 pan_cookie 和 quarkck / ucck / baiduck / ck_file 两套写法。"""
        out = Spider._pan_cookies_raw(ext) or {}
        alias = {
            "quark": ("quarkck", "quarkcookie", "quark_ck", "quark_cookie"),
            "uc": ("ucck", "uccookie", "uc_ck", "uc_cookie"),
            "baidu": ("baiduck", "baiducookie", "bduss", "baidu_ck", "baidu_cookie"),
        }
        for ptype, keys in alias.items():
            if out.get(ptype):
                continue
            for k in keys:
                v = str(ext.get(k) or "").strip()
                if v:
                    out[ptype] = v
                    break
        # ck_file：一个 JSON 同时给三个盘，支持本地路径和 http 地址
        ckf = str(ext.get("ck_file") or ext.get("ckjson") or ext.get("cookie_file") or "").strip()
        if ckf:
            try:
                txt = ""
                if ckf.lower().startswith(("http://", "https://")):
                    txt = requests.get(ckf, timeout=8, verify=False).text or ""
                else:
                    with open(ckf, "r", encoding="utf-8") as f:
                        txt = f.read()
                j = _safe_json(txt)
                if isinstance(j, dict):
                    for ptype, keys in alias.items():
                        if out.get(ptype):
                            continue
                        for k in keys:
                            v = str(j.get(k) or "").strip()
                            if v:
                                out[ptype] = v
                                break
            except Exception:
                pass
        return out

    @staticmethod
    def _pan_cookies_raw(ext):
        raw = ext.get("pan_cookie") or ext.get("pan_cookies") or {}
        out = {}
        if isinstance(raw, dict):
            out = {str(k).strip().lower(): str(v).strip() for k, v in raw.items() if v}
            return out
        s = str(raw or "").strip()
        if not s:
            return out
        if s.startswith("{"):
            j = _safe_json(s)
            if isinstance(j, dict):
                return {str(k).strip().lower(): str(v).strip() for k, v in j.items() if v}
            return out
        # 支持 "quark=xxx;baidu=yyy" 这种写法；没盘名前缀就当夸克 cookie
        if "=" in s and ";" in s and not s.startswith("__") and "BDUSS" not in s:
            for part in s.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    out[k.strip().lower()] = v.strip()
            if out:
                return out
        out["quark"] = s
        return out

    @staticmethod
    def _ext(endpoint=""):
        if isinstance(endpoint, dict):
            return dict(endpoint)
        s = str(endpoint or "").strip()
        if not s:
            return {}
        if s[0] in "{[":
            for cand in (s, s.replace("'", '"')):
                try:
                    d = json.loads(cand)
                    if isinstance(d, dict):
                        return d
                except Exception:
                    continue
        if "=" in s and "{" not in s:
            out = {}
            for part in re.split(r"[&;]", s):
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k.strip():
                        out[k.strip()] = v.strip()
            known = {"host", "hosts", "url", "img", "image", "username", "user", "password",
                     "pwd", "cookie", "ext", "pan_api", "pan_cookie", "timeout", "debug",
                     "search_fallback"}
            if out and (set(out) & known):
                return out
        return {"cookie": s}

    def destroy(self):
        with self._sess_lock:
            for st in self._sessions.values():
                try:
                    st["sess"].close()
                except Exception:
                    pass
            self._sessions = {}

    def _log(self, msg):
        if self.debug:
            try:
                print("[观影] " + str(msg))
            except Exception:
                pass

    # ---------------------------------------------------------------- 会话层
    def _sess(self, base):
        with self._sess_lock:
            st = self._sessions.get(base)
            if st is None:
                sess = requests.Session()
                sess.verify = False
                sess.headers.update({
                    "User-Agent": UA,
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Referer": base + "/",
                })
                st = {
                    "sess": sess,
                    "lock": threading.RLock(),
                    "expire": 0.0,
                    "pow_expire": 0.0,
                    "fail_at": 0.0,
                    "msg": "",
                }
                if self.cookie:
                    for part in self.cookie.split(";"):
                        if "=" in part:
                            k, v = part.strip().split("=", 1)
                            try:
                                sess.cookies.set(k, v)
                            except Exception:
                                pass
                self._sessions[base] = st
            return st

    def _raw(self, base, path, ajax=False, method="GET", form=None,
             timeout=None, extra=None):
        st = self._sess(base)
        hdr = {
            "Referer": base + "/",
            "Accept": ("application/json, text/javascript, */*; q=0.01" if ajax
                       else "text/html,application/xhtml+xml,*/*;q=0.8"),
            "Accept-Encoding": "identity",
        }
        if ajax:
            hdr["X-Requested-With"] = "XMLHttpRequest"
        if form is not None:
            hdr["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        if extra:
            hdr.update(extra)
        t = timeout or self.timeout
        with st["lock"]:
            try:
                r = st["sess"].request(method, base + path, headers=hdr, data=form,
                                       timeout=(self.connect_timeout, t), allow_redirects=True)
            except Exception:
                return 0, ""
            return r.status_code, (r.text or "")

    @staticmethod
    def _needs_auth(txt):
        head = (txt or "")[:4000]
        if not head:
            return True
        if "未登录，访问受限" in head:
            return True
        if '"code":419' in head.replace(" ", ""):
            return True
        if "浏览器安全验证" in head:
            return True
        if "nologin" in head and ("_BT.PC.HTML('nologin')" in head
                                  or '_BT.PC.HTML("nologin")' in head
                                  or "未登录" in head):
            return True
        return False

    def _pow(self, base, force=False):
        """POW 门禁：y = x^(2^t) mod N（站点给的 t 通常 1e5，2048 位整数约 0.9 秒）。"""
        st = self._sess(base)
        if not force and st["pow_expire"] > time.time():
            return True
        try:
            _, page = self._raw(base, "/", timeout=min(self.timeout, 10))
            cid = ""
            m = re.search(r'powChallengeId\s*[=:]\s*"([0-9A-Za-z_-]+)"', page or "")
            if m:
                cid = m.group(1)
            _, txt = self._raw(base, "/res/pow", ajax=True,
                               timeout=min(self.timeout, 12),
                               extra={"X-Pow-Id": cid} if cid else None)
            d = _safe_json(txt)
            if not isinstance(d, dict) or not d.get("N") or not d.get("x"):
                return False
            n_int = int(str(d["N"]), 16)
            x_int = int(str(d["x"]), 16)
            try:
                rounds = int(d.get("t") or 0)
            except Exception:
                rounds = 0
            if rounds < 0 or rounds > (1 << 22):
                rounds = 0
            y = pow(x_int, 1 << rounds, n_int) if rounds else x_int
            body = {"y": format(y, "x")}
            cid2 = d.get("challenge_id") or cid
            if cid2:
                body["id"] = cid2
            _, txt2 = self._raw(base, "/res/pow", method="POST", form=body, ajax=True,
                                timeout=min(self.timeout, 20))
            ok = bool((_safe_json(txt2) or {}).get("success") is True)
            st["pow_expire"] = time.time() + POW_TTL if ok else 0.0
            return ok
        except Exception:
            return False

    def _login(self, base, force=False):
        st = self._sess(base)
        if not force and st["expire"] > time.time():
            return True
        now = time.time()
        if st["fail_at"] and now - st["fail_at"] < LOGIN_COOLDOWN and not force:
            return False
        if not (self.user and self.pwd):
            st["msg"] = "ext 未配置 username/password"
            st["fail_at"] = now
            return False
        try:
            if not self._pow(base, force=force):
                st["msg"] = "POW 未通过"
                st["fail_at"] = now
                return False
            form = {
                "code": "", "siteid": "1", "dosubmit": "1",
                "cookietime": "10506240",
                "username": self.user, "password": self.pwd,
            }
            code, txt = self._raw(base, "/user/login", method="POST", form=form,
                                  ajax=True, timeout=self.timeout)
            j = _safe_json(txt) or {}
            if j.get("code") == 200 or j.get("success") is True:
                st["expire"] = time.time() + SESSION_TTL
                st["fail_at"] = 0.0
                st["msg"] = ""
                self._preferred = base
                return True
            st["msg"] = str(j.get("msg") or "登录失败")
            if j.get("captcha"):
                st["msg"] += "（站点要求验证码，请改用 cookie 方式）"
            st["fail_at"] = now
            self._log("login %s: %s" % (base, st["msg"]))
            return False
        except Exception as e:
            st["fail_at"] = now
            self._log("login %s err %s" % (base, e))
            return False

    def _host_order(self):
        out = [self._preferred] if self._preferred else []
        out += [h for h in self.hosts if h != self._preferred]
        return out

    def _fetch(self, path, ajax=False, deadline=None, host_limit=None):
        hosts = self._host_order()
        if host_limit:
            hosts = hosts[:host_limit]
        last = None
        for base in hosts:
            if deadline and time.time() > deadline:
                break
            try:
                self._login(base)
                t = self.timeout
                if deadline:
                    remain = deadline - time.time()
                    if remain <= 1:
                        break
                    t = max(4, min(self.timeout, remain))
                code, txt = self._raw(base, path, ajax=ajax, timeout=t)
                if self._needs_auth(txt):
                    self._login(base, force=True)
                    t = self.timeout if not deadline else max(4, min(self.timeout,
                                                                    deadline - time.time()))
                    code, txt = self._raw(base, path, ajax=ajax, timeout=t)
                if self._needs_auth(txt):
                    raise RuntimeError("登录后仍受限")
                if code >= 500:
                    raise RuntimeError("站点 HTTP %s" % code)
                self._preferred = base
                return txt
            except Exception as e:
                last = e
                self._sess(base)["expire"] = 0.0
                self._log("fetch %s %s: %s" % (base, path, e))
        raise last or RuntimeError("站点不可用")

    # ---------------------------------------------------------------- 解析层
    @staticmethod
    def _scan_bracket(s, start):
        stack = []
        in_str = False
        quote_ch = ""
        esc = False
        for i in range(start, len(s)):
            ch = s[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == quote_ch:
                    in_str = False
                continue
            if ch in "\"'":
                in_str = True
                quote_ch = ch
                continue
            if ch in "[{":
                stack.append(ch)
                continue
            if ch in "]}":
                if not stack:
                    return None
                stack.pop()
                if not stack:
                    return s[start:i + 1]
        return None

    def _obj(self, html, key):
        if not html:
            return None
        m = None
        for pat in (r"_obj\.%s\s*=", r'_obj\["%s"\]\s*=', r"_obj\['%s'\]\s*="):
            m = re.search(pat % re.escape(key), html)
            if m:
                break
        if not m:
            return None
        i = m.end()
        while i < len(html) and html[i] in " \t\r\n":
            i += 1
        if i >= len(html):
            return None
        ch = html[i]
        if ch not in "[{":
            j = html.find(";", i)
            raw = html[i:j if j > 0 else len(html)].strip().strip("\"'")
            return raw
        raw = self._scan_bracket(html, i)
        if not raw:
            return None
        for cand in (raw, re.sub(r",\s*([}\]])", r"\1", raw)):
            try:
                return json.loads(cand)
            except Exception:
                continue
        try:
            return json.loads(raw.replace("\\/", "/"))
        except Exception:
            return None

    @staticmethod
    def _pick(value, index):
        if isinstance(value, list):
            return value[index] if index < len(value) else None
        return value

    def _remember_title(self, key, title):
        title = clean_text(title)
        if not key or not title:
            return
        with self._title_lock:
            if len(self._titles) > 400:
                self._titles = {}
            self._titles[str(key)] = title

    def _cached_title(self, key, default=""):
        with self._title_lock:
            return self._titles.get(str(key)) or default

    def _vod_from_inlist(self, inlist, idx, default_dir):
        if not isinstance(inlist, dict) or not inlist.get("i"):
            return None
        vid = self._pick(inlist.get("i"), idx)
        if vid in (None, ""):
            return None
        vid = str(vid)
        dr = str(self._pick(inlist.get("ty"), idx)
                 or self._pick(inlist.get("d"), idx) or default_dir or "mv")
        title = clean_text(self._pick(inlist.get("t"), idx)
                           or self._pick(inlist.get("title"), idx))
        episode = clean_text(self._pick(inlist.get("g"), idx))
        year = ""
        arr = inlist.get("a")
        if isinstance(arr, list) and idx < len(arr) and isinstance(arr[idx], list) and arr[idx]:
            year = str(arr[idx][0])
        q = self._pick(inlist.get("q"), idx) or []
        quality = clean_text(" ".join(str(x) for x in q) if isinstance(q, list) else str(q))
        try:
            db = float(self._pick(inlist.get("d"), idx) or 0)
        except Exception:
            db = 0.0
        try:
            im = float(self._pick(inlist.get("im"), idx) or 0)
        except Exception:
            im = 0.0
        remarks = episode or " · ".join([x for x in [
            year, quality,
            ("豆瓣%s" % ("%g" % db)) if db > 0 else ("IMDB%s" % ("%g" % im) if im > 0 else "")
        ] if x])
        self._remember_title("%s:%s" % (dr, vid), title)
        return {
            "vod_id": "%s:%s" % (dr, vid),
            "vod_name": title or ("影片 %s" % vid),
            "vod_pic": "",
            "vod_remarks": remarks,
            "vod_year": year,
        }

    def _list_from_inlist(self, inlist, default_dir):
        out = []
        if isinstance(inlist, list):
            for block in inlist:
                out += self._list_from_inlist(block, default_dir)
            return out
        if not isinstance(inlist, dict):
            return out
        ids = inlist.get("i")
        total = len(ids) if isinstance(ids, list) else 0
        for i in range(total):
            v = self._vod_from_inlist(inlist, i, default_dir)
            if v:
                out.append(v)
        return out

    def _list_from_search(self, inlist):
        out = []
        if not isinstance(inlist, dict):
            return out
        ids = inlist.get("i")
        if not isinstance(ids, list):
            return out
        titles = inlist.get("title") or inlist.get("t") or []
        dirs = inlist.get("d") or inlist.get("dir") or []
        years = inlist.get("year") or []
        infos = inlist.get("info") or []
        scores = None
        pf = inlist.get("pf")
        if isinstance(pf, dict) and isinstance(pf.get("db"), dict):
            scores = pf["db"].get("s")
        for i, vid in enumerate(ids):
            if not vid:
                continue
            vid = str(vid)
            dr = str(self._pick(dirs, i) or "mv")
            year = str(self._pick(years, i) or "")
            title = clean_text(self._pick(titles, i))
            info = clean_text(self._pick(infos, i))
            score = 0.0
            try:
                if isinstance(scores, list) and i < len(scores):
                    score = float(scores[i] or 0)
            except Exception:
                score = 0.0
            self._remember_title("%s:%s" % (dr, vid), title)
            out.append({
                "vod_id": "%s:%s" % (dr, vid),
                "vod_name": title or ("影片 %s" % vid),
                "vod_pic": "",
                "vod_remarks": " · ".join([x for x in [
                    year, info, ("豆瓣%s" % ("%g" % score)) if score > 0 else ""
                ] if x]),
                "vod_year": year,
            })
        return out

    @staticmethod
    def _sort_by_year_desc(items):
        def key(item):
            try:
                y = int(re.sub(r"\D", "", str(item.get("vod_year") or "")) or 0)
            except Exception:
                y = 0
            return -y
        return sorted(items, key=key)

    # ---------------------------------------------------------------- 资源层
    def _get_panlist(self, dr, vid):
        key = "%s:%s" % (dr, vid)
        hit = self._panlist_cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        data = None
        try:
            txt = self._fetch("/res/downurl/%s/%s" % (dr, vid), ajax=True,
                              deadline=time.time() + 12)
            data = _safe_json(txt)
        except Exception:
            data = None
        self._panlist_cache[key] = (time.time() + PANLIST_TTL, data)
        if len(self._panlist_cache) > 200:
            now = time.time()
            self._panlist_cache = {k: v for k, v in self._panlist_cache.items() if v[0] > now}
        return data

    def _collect_shares(self, resource):
        """返回 {盘型: {"name":..., "shares":[...]}}，组内按更新时间新->旧。"""
        groups = {}
        panlist = (resource or {}).get("panlist") if isinstance(resource, dict) else None
        if not isinstance(panlist, dict) or not isinstance(panlist.get("url"), list):
            return groups
        urls = panlist.get("url") or []
        names = panlist.get("name") or []
        times = panlist.get("time") or []
        seen = set()
        for i, raw in enumerate(urls):
            url = normalize_share(raw)
            if not url or not re.match(r"^https?://", url, re.I) or url in seen:
                continue
            seen.add(url)
            ptype, pname = detect_pan(url)
            if ptype == "123" or any(b in pname for b in BLOCK_PAN):
                continue
            if any(b in url.lower() for b in BLOCK_PAN_DOMAIN):
                continue
            share = {
                "url": url,
                "type": ptype,
                "pan": pname,
                "label": pan_label(self._pick(names, i) or "", ""),
                "time": clean_text(self._pick(times, i) or ""),
                "age": share_age_days(self._pick(times, i) or ""),
                "seq": i,
            }
            groups.setdefault(ptype, {"type": ptype, "name": pname, "shares": []})
            groups[ptype]["shares"].append(share)
        for g in groups.values():
            g["shares"].sort(key=lambda s: (s["age"], s["seq"]))
        return groups

    def _map_limit(self, items, fn, limit=None, budget=PAN_LIST_TIMEOUT):
        """并发列目录；整体超 budget 秒就只收已经回来的，绝不让详情页干等。"""
        if not items:
            return []
        size = min(limit or PAN_LIST_CONCURRENCY, len(items))
        out = []
        done = []
        pool = ThreadPoolExecutor(max_workers=size)
        try:
            futures = [pool.submit(fn, it) for it in items]
            end = time.time() + budget
            for f in futures:
                remain = max(0.2, end - time.time())
                try:
                    done.append(f.result(timeout=remain))
                except Exception:
                    done.append(None)
        finally:
            pool.shutdown(wait=False)
        for item in done:
            if item:
                out.append(item)
        return out

    def _episodes_from_files(self, files, share_url):
        out = []
        if not isinstance(files, list):
            return out
        for f in sorted(files, key=lambda x: nat_key(x.get("name") if isinstance(x, dict) else x)):
            if len(out) >= MAX_PAN_ITEMS:
                break
            if not isinstance(f, dict):
                continue
            base = re.sub(r"\.[a-z0-9]{2,4}$", "", str(f.get("name") or ""), flags=re.I)
            name = clean_name(base, "文件%d" % (len(out) + 1))
            size = fmt_size(f.get("size"))
            fid = str(f.get("fid") or "")
            out.append("%s%s$%s" % (name, ("·" + size) if size else "",
                                    self._pan_play_id(share_url, fid)))
        return out

    @staticmethod
    def _pan_play_id(share_url, fid):
        return "pan!" + _b64u("%s|%s" % (share_url, fid or ""))

    @staticmethod
    def _parse_pan_play_id(play_id):
        raw = _unb64u(str(play_id)[4:])
        idx = raw.rfind("|")
        if idx < 0:
            return raw, ""
        return raw[:idx], raw[idx + 1:]

    # ---------------------------------------------------------------- 路由
    @staticmethod
    def _parse_route(raw):
        s = str(raw or "").strip()
        if not s:
            return None
        if s.startswith("d:"):
            s = s[2:]
        if s.startswith(ID_ENTRY):
            return {"kind": "entry", "key": s[len(ID_ENTRY):]}
        if s.startswith(ID_PAN):
            rest = s[len(ID_PAN):]
            cut = rest.rfind("~")
            if cut < 0:
                return None
            return {"kind": "pan", "key": rest[:cut], "pan": rest[cut + 1:]}
        if s.startswith(ID_SHARE):
            parts = s[len(ID_SHARE):].split("~")
            if len(parts) < 3:
                return None
            return {"kind": "share", "key": parts[0], "pan": parts[1],
                    "url": _unb64u("~".join(parts[2:]))}
        return None

    def _entry_folders(self, items):
        """列表条目 -> 影片入口 folder（点一下先进「网盘分组」）。"""
        out = []
        for vod in items or []:
            vid = str(vod.get("vod_id") or "")
            if not vid:
                continue
            self._remember_title(vid, vod.get("vod_name"))
            if self.flat or vid.startswith(ID_ENTRY):
                out.append(vod)
                continue
            item = dict(vod)
            item["vod_id"] = ID_ENTRY + vid
            item["vod_tag"] = "folder"
            item["vod_remarks"] = " · ".join(
                [x for x in [vod.get("vod_remarks"), "网盘分组"] if x])
            out.append(item)
        return out

    def _detail_obj(self, dr, vid, budget=8):
        """详情页 _obj.d（标题/年份/简介）。缓存 10 分钟，避免每层目录都重打一遍站点。"""
        key = "%s:%s" % (dr, vid)
        hit = self._detail_cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        d = {}
        try:
            html = self._fetch("/%s/%s" % (dr, vid), deadline=time.time() + budget)
            d = self._obj(html, "d") or {}
            if not isinstance(d, dict):
                d = {}
        except Exception:
            d = {}
        if d:
            self._detail_cache[key] = (time.time() + 600, d)
            self._remember_title(key, d.get("title"))
        else:
            self._detail_cache[key] = (time.time() + 60, {})
        return d

    def _title_of(self, dr, vid):
        key = "%s:%s" % (dr, vid)
        title = self._cached_title(key)
        if title:
            return title
        d = self._detail_obj(dr, vid)
        title = clean_text(d.get("title")) or ("影片 %s" % vid)
        self._remember_title(key, title)
        return title

    # ---------------------------------------------------------------- 站点接口
    def _home_items(self):
        try:
            html = self._fetch("/", deadline=time.time() + 12, host_limit=2)
        except Exception:
            return []
        inlist = self._obj(html, "inlist")
        blocks = inlist if isinstance(inlist, list) else ([inlist] if inlist else [])
        out, seen = [], set()
        for block in blocks:
            for vod in self._list_from_inlist(block, "mv"):
                if vod["vod_id"] in seen:
                    continue
                seen.add(vod["vod_id"])
                out.append(vod)
        return out

    def homeContent(self, filter=None):
        return {
            "class": list(CLASSES),
            "filters": {},
            "list": self._entry_folders(self._home_items()),
        }

    def homeVideoContent(self):
        return {"list": self._entry_folders(self._home_items())}

    def categoryContent(self, tid, pg, filter=None, extend=None):
        tid = str(tid or "")
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        if tid == "home":
            items = self._home_items()
            return {"page": 1, "pagecount": 1, "limit": len(items), "total": len(items),
                    "list": self._entry_folders(items)}
        dr = tid.lower() if tid.lower() in ("mv", "tv", "ac") else "mv"
        res = {"page": page, "pagecount": page, "limit": 20, "total": 0, "list": []}
        items, pages = [], 0
        deadline = time.time() + 12
        # 1) JSON 接口（快、稳）
        try:
            txt = self._fetch("/res/%s?page=%d" % (dr, page), ajax=True,
                              deadline=deadline, host_limit=2)
            j = _safe_json(txt) or {}
            if isinstance(j.get("inlist"), (dict, list)):
                items = self._list_from_inlist(j["inlist"], dr)
                p = j.get("page") or {}
                if isinstance(p, dict):
                    try:
                        pages = int(p.get("pages") or 0)
                    except Exception:
                        pages = 0
        except Exception:
            items = []
        # 2) 页面内嵌数据兜底
        if not items:
            try:
                html = self._fetch("/%s?page=%d" % (dr, page), deadline=deadline, host_limit=1)
                items = self._list_from_inlist(self._obj(html, "inlist"), dr)
                p = self._obj(html, "page")
                if isinstance(p, dict):
                    try:
                        pages = int(p.get("pages") or 0)
                    except Exception:
                        pages = 0
            except Exception:
                items = []
        res["pagecount"] = max(page, pages or page)
        res["limit"] = len(items) or 20
        res["total"] = (pages or page) * (len(items) or 20)
        res["list"] = self._entry_folders(items)
        return res

    def searchContent(self, key, quick=False, pg="1"):
        """搜索：只打 JSON 接口 + 单域 + 预算 + 缓存。原来那份会在 6 个域上逐个超时，
        TV 端一卡就是半分钟，这里全部掐掉。"""
        wd = str(key or "").strip()
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        empty = {"page": page, "pagecount": 1, "limit": 0, "total": 0, "list": []}
        if not wd:
            return empty

        ck = (wd, page)
        hit = self._search_cache.get(ck)
        if hit and hit[0] > time.time():
            return hit[1]

        quick = bool(quick)
        deadline = time.time() + (SEARCH_BUDGET_QUICK if quick else SEARCH_BUDGET_FULL)
        items, pages = [], 0
        try:
            txt = self._fetch("/res/search?q=%s&page=%d" % (quote(wd), page), ajax=True,
                              deadline=deadline, host_limit=1 if quick else 2)
            j = _safe_json(txt) or {}
            if isinstance(j.get("inlist"), dict):
                items = self._list_from_search(j["inlist"])
            p = j.get("page") or {}
            if isinstance(p, dict):
                try:
                    pages = int(p.get("pages") or 0)
                except Exception:
                    pages = 0
        except Exception as e:
            self._log("search %s: %s" % (wd, e))

        # 只有显式打开 search_fallback 才解析 SPA 页面（电视端不建议开）
        if not items and self.search_fallback and not quick and time.time() < deadline:
            try:
                html = self._fetch("/search?q=%s&page=%d" % (quote(wd), page),
                                   deadline=deadline, host_limit=1)
                s = self._obj(html, "search")
                if isinstance(s, dict) and isinstance(s.get("l"), dict):
                    items = self._list_from_search(s["l"])
                p = self._obj(html, "page")
                if isinstance(p, dict):
                    try:
                        pages = int(p.get("pages") or 0)
                    except Exception:
                        pages = 0
            except Exception:
                items = []

        items = self._sort_by_year_desc(items)
        res = {
            "page": page,
            "pagecount": max(page, pages or 1),
            "limit": len(items) or 20,
            "total": (pages or 1) * (len(items) or 20) if items else 0,
            "list": self._entry_folders(items),
        }
        if items:
            self._search_cache[ck] = (time.time() + SEARCH_TTL, res)
            if len(self._search_cache) > 100:
                now = time.time()
                self._search_cache = {k: v for k, v in self._search_cache.items()
                                      if v[0] > now}
        return res

    # ---------------------------------------------------------------- 详情 / 三级目录
    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        key = str(ids[0]).split(",")[0].strip()
        route = self._parse_route(key)
        try:
            if route:
                dr, vid = (str(route.get("key") or "").split(":") + ["", ""])[:2]
                if not dr or not vid:
                    return {"list": []}
                if route["kind"] == "entry":
                    return self._group_entry(dr, vid)
                if route["kind"] == "pan":
                    return self._pan_share_page(dr, vid, route.get("pan") or "", 1)
                return self._share_detail(dr, vid, route.get("pan") or "", route.get("url") or "")
            return self._detail(key)
        except Exception as e:
            self._log("detail %s err %s" % (key, e))
            return {"list": []}

    def _detail(self, key):
        """兼容旧收藏（mv:123）：直接给按网盘分组的线路。"""
        parts = str(key or "").split(":")
        if len(parts) < 2 or not parts[1]:
            return {"list": []}
        dr, vid = parts[0], parts[1]
        d = self._detail_obj(dr, vid)
        title = clean_text(d.get("title")) or self._title_of(dr, vid)
        resource = self._get_panlist(dr, vid)
        groups = self._collect_shares(resource)

        shares = []
        for g in groups.values():
            for s in g["shares"]:
                shares.append(s)
        shares.sort(key=lambda s: (PAN_ORDER.index(s["type"]) if s["type"] in PAN_ORDER else 99,
                                   s["age"], s["seq"]))
        kept, per = [], {}
        for s in shares:
            used = per.get(s["type"], 0)
            if used >= PAN_SHARE_PER_PAN:
                continue
            per[s["type"]] = used + 1
            kept.append(s)
            if len(kept) >= PAN_SHARE_MAX:
                break

        # 可选盘检：把已确认失效的分享剔掉，省得每个死链都去网盘接口试一遍
        if kept and self.pancheck.enabled:
            try:
                dead = self.pancheck.dead_links([s["url"] for s in kept])
                if dead:
                    self._log("盘检剔除死链 %d 条" % len(dead))
                    kept = [s for s in kept if s["url"] not in dead]
            except Exception:
                pass

        def job(s):
            data = self.pan.list(s["url"])
            if not data or not data.get("files"):
                return None
            return {"share": s, "files": data["files"]}

        listed = self._map_limit(kept, job, budget=PAN_LIST_TIMEOUT)

        play_from, play_url, used_names = [], [], {}
        for item in listed:
            s = item["share"]
            eps = self._episodes_from_files(item["files"], s["url"])
            if not eps:
                continue
            name = "%s·%d集" % (s["pan"], len(eps))
            n = used_names.get(name, 0) + 1
            used_names[name] = n
            play_from.append(name if n == 1 else "%s#%d" % (name, n))
            play_url.append("#".join(eps))
        if not play_url and kept:
            items = []
            for s in kept[:MAX_PAN_ITEMS]:
                items.append("%s$%s" % (s["label"] or s["pan"],
                                        self._pan_play_id(s["url"], "")))
            if items:
                play_from.append(kept[0]["pan"])
                play_url.append("#".join(items))

        one = {
            "vod_id": "%s:%s" % (dr, vid),
            "vod_name": clean_text(d.get("title")) or title,
            "vod_pic": "",
            "vod_remarks": clean_text(d.get("status")) or clean_text(d.get("times")) or "",
            "vod_year": str(d.get("year") or ""),
            "vod_area": " / ".join(str(x) for x in (d.get("diqu") or []) if x),
            "vod_actor": ",".join(str(x) for x in (d.get("zhuyan") or []) if x),
            "vod_director": ",".join(str(x) for x in (d.get("daoyan") or []) if x),
            "vod_content": clean_text(d.get("summary")),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        if not play_url:
            one["vod_remarks"] = " · ".join([x for x in [one["vod_remarks"], "暂无网盘资源"] if x])
        return {"list": [one]}

    def _group_entry(self, dr, vid):
        """第一层：影片 -> 各网盘分组（folder）。"""
        title = self._title_of(dr, vid)
        groups = self._collect_shares(self._get_panlist(dr, vid))
        ordered = sorted(
            groups.values(),
            key=lambda g: (PAN_ORDER.index(g["type"]) if g["type"] in PAN_ORDER else 99,
                           -len(g["shares"]))
        )
        out = []
        for g in ordered:
            has_acc = self.pan.has_account(g["type"])
            out.append({
                "vod_id": "%s%s:%s~%s" % (ID_PAN, dr, vid, g["type"]),
                "vod_name": g["name"],
                "vod_pic": "",
                "vod_remarks": " · ".join([x for x in [
                    "%d 个链接" % len(g["shares"]),
                    "" if has_acc else "未配账号",
                ] if x]),
                "vod_content": "《%s》· %s · 共 %d 个分享链接%s" % (
                    title, g["name"], len(g["shares"]),
                    "" if has_acc else "（该网盘未配账号，只能跳转原链接）"),
                "vod_tag": "folder",
            })
            if len(out) >= 30:
                break
        if not out:
            out.append({
                "vod_id": "%s:%s" % (dr, vid),
                "vod_name": "%s（暂无网盘资源）" % title,
                "vod_pic": "",
                "vod_remarks": "源站未挂网盘链接",
                "vod_content": "该影片在源站没有网盘分享。",
            })
        return {"page": 1, "pagecount": 1, "limit": len(out), "total": len(out), "list": out}

    def _pan_share_page(self, dr, vid, pan_type, page):
        """第二层：某个网盘下的分享列表（folder），每页 20 条。"""
        title = self._title_of(dr, vid)
        groups = self._collect_shares(self._get_panlist(dr, vid))
        group = groups.get(pan_type) or {"name": pan_type, "shares": []}
        shares = group["shares"]
        size = 20
        pg = max(1, int(page or 1))
        chunk = shares[(pg - 1) * size: pg * size]
        out = []
        for i, s in enumerate(chunk):
            out.append({
                "vod_id": "%s%s:%s~%s~%s" % (ID_SHARE, dr, vid, pan_type, _b64u(s["url"])),
                "vod_name": s["label"] or "%s分享 %d" % (group["name"],
                                                         (pg - 1) * size + i + 1),
                "vod_pic": "",
                "vod_remarks": " · ".join([x for x in [s["time"], group["name"]] if x]),
                "vod_content": "《%s》· %s" % (title, s["url"]),
                "vod_tag": "folder",
            })
        pagecount = max(1, (len(shares) + size - 1) // size)
        return {"page": pg, "pagecount": pagecount, "limit": size,
                "total": len(shares), "list": out}

    def _share_detail(self, dr, vid, pan_type, share_url):
        """第三层：单条分享 -> 真实文件清单（可播）。列不出目录时给一条原链接。"""
        title = self._title_of(dr, vid)
        ptype, pname = detect_pan(share_url)
        files = None
        try:
            data = self.pan.list(share_url)
            if data and data.get("files"):
                files = data["files"]
        except Exception:
            files = None
        episodes = self._episodes_from_files(files, share_url) if files else []
        if episodes:
            line = "%s·%d集" % (pname, len(episodes))
            remarks = "%s · 共 %d 集" % (pname, len(episodes))
        else:
            line = pname
            episodes = ["打开%s原链接$%s" % (pname, self._pan_play_id(share_url, ""))]
            remarks = "%s · 未取到目录（未配账号或链接失效），点开为原链接" % pname
        one = {
            "vod_id": "%s%s:%s~%s~%s" % (ID_SHARE, dr, vid, pan_type, _b64u(share_url)),
            "vod_name": "%s · %s" % (title, pname),
            "vod_pic": "",
            "vod_remarks": remarks,
            "vod_play_from": line,
            "vod_play_url": "#".join(episodes),
        }
        d = self._detail_obj(dr, vid, budget=6)
        if d:
            one["vod_year"] = str(d.get("year") or "")
            one["vod_area"] = " / ".join(str(x) for x in (d.get("diqu") or []) if x)
            one["vod_actor"] = ",".join(str(x) for x in (d.get("zhuyan") or []) if x)
            one["vod_director"] = ",".join(str(x) for x in (d.get("daoyan") or []) if x)
        one["vod_content"] = "%s\n\n分享链接：%s" % (
            clean_text(d.get("summary")) if d else "", share_url)
        if not one.get("vod_content"):
            one["vod_content"] = "分享链接：%s" % share_url
        return {"list": [one]}

    # ---------------------------------------------------------------- 播放
    def _phdr(self):
        return {"User-Agent": UA, "Referer": self._preferred + "/"}

    def playerContent(self, flag, id, vipFlags=None):
        play_id = str(id or "").strip()
        if not play_id:
            return {"parse": 0, "jx": 0, "url": ""}

        if play_id.startswith("pan!"):
            share, fid = self._parse_pan_play_id(play_id)
            if share and re.match(r"^https?://", share, re.I):
                try:
                    res = self.pan.resolve(share, fid)
                    if res and res.get("url"):
                        if not res.get("header"):
                            res["header"] = self._phdr()
                        res.setdefault("parse", 0)
                        res.setdefault("jx", 0)
                        return res
                except Exception:
                    pass
                # 拿不到直链：交给客户端用浏览器打开原分享（TVBox 的 push:// 约定）
                return {"parse": 0, "jx": 0, "url": "push://" + share,
                        "header": self._phdr()}
            return {"parse": 0, "jx": 0, "url": ""}

        if play_id.startswith("py:"):
            parts = play_id.split(":")
            if len(parts) >= 3 and parts[1] and parts[2]:
                try:
                    html = self._fetch("/py/%s/%s" % (parts[1], parts[2]),
                                       deadline=time.time() + 12)
                    p = self._obj(html, "player") or {}
                    url = str(p.get("url") or "").strip() if isinstance(p, dict) else ""
                    if url:
                        return {"parse": 0, "jx": 0, "url": url, "header": self._phdr()}
                except Exception:
                    pass
            return {"parse": 0, "jx": 0, "url": ""}

        if re.match(r"^https?://", play_id, re.I):
            share = normalize_share(play_id)
            try:
                res = self.pan.resolve(share, "")
                if res and res.get("url"):
                    res.setdefault("parse", 0)
                    res.setdefault("jx", 0)
                    if not res.get("header"):
                        res["header"] = self._phdr()
                    return res
            except Exception:
                pass
            return {"parse": 0, "jx": 0, "url": "push://" + share, "header": self._phdr()}

        return {"parse": 0, "jx": 0, "url": ""}

    # ---------------------------------------------------------------- 本地代理
    def localProxy(self, params=None):
        """多线程分片代理入口：驱动返回的 http://127.0.0.1:5266/... 由它处理。"""
        try:
            return mt_proxy_handle(params)
        except Exception:
            return None

    def proxy(self, params=None):
        return self.localProxy(params)


# =====================================================================
# 内置网盘驱动（夸克 / UC / 百度）+ 多线程分片代理
# 取自「多多4k / 龙龙4k」的驱动实现，接口未改：scan_share / play_from_info
# =====================================================================
# -*- coding: utf-8 -*-
# OK影视专用爬虫插件 | 基于 base.spider | 闪电4k 网盘采集源（http://sd.sduc.site）
# 扁平化单文件版：夸克/UC/百度 三个网盘驱动 + 多线程分片代理 + CK 相对路径读取。
# 全部为真实静态代码（无 exec / 无内联字符串模块），功能与原「木偶4k_多线程版.py」完全一致。
# 百度链路对齐 CWP jar「无限」模式：share/list 签名直取 dlink（不转存、不删副本），
#       配合本地 multithreading 分片代理（chunk=512 / thread=16，type=2 语义）。

import os
import re
import sys
import json
import time
import threading
import gzip
import zlib
import ssl
import hashlib
import random
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# OK影视内置 requests；缺失时公共底座自动降级 urllib
try:
    import requests as _requests
    try:
        _requests.packages.urllib3.disable_warnings()
    except Exception:
        pass
except Exception:
    _requests = None

# OK影视要求 class Spider(BaseSpider)；独立测试环境无该模块时给一个空基类
try:
    sys.path.append('..')
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def init(self, extend=""):
            pass


# =====================================================================
# 公共底座（对应原 pan_base 内联模块）
# =====================================================================
UA_PC = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

_DEBUG = True


def log(*a):
    if not _DEBUG:
        return
    _line = "[pan] " + " ".join(str(x)[:400] for x in a)
    try:
        print(_line)
    except Exception:
        pass

try:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
except NameError:
    _BASE_DIR = "."
# 日志不再写本地文件，log() 仅 print 到 logcat。
_LOG_FILE = None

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


# 连接池会话：复用 TCP/TLS 连接，解决播放卡顿（每次请求重新握手很慢）
try:
    _Session = _requests.Session() if _requests is not None else None
    if _Session is not None:
        _Session.verify = False
except Exception:
    _Session = None


try:
    import threading as _threading
    _tls = _threading.local()
    _HAS_REQUESTS = _requests is not None
except Exception:
    _tls = None
    _HAS_REQUESTS = False


def _get_session():
    if not _HAS_REQUESTS or _tls is None:
        return None
    sess = getattr(_tls, "session", None)
    if sess is None:
        try:
            sess = _requests.Session()
            sess.verify = False
        except Exception:
            sess = None
        _tls.session = sess
    return sess

def _get_session():
    if not _HAS_REQUESTS or _tls is None:
        return None
    sess = getattr(_tls, "session", None)
    if sess is None:
        try:
            sess = _requests.Session()
            sess.verify = False
        except Exception:
            sess = None
        _tls.session = sess
    return sess

def http(url, method="GET", headers=None, body=None, data=None,
         timeout=25, retry=1, raw=False, allow_redirects=True):
    """统一请求。data= 等价于原 js 的 data（自动 JSON 序列化）。
    allow_redirects=False 时不跟随 302，用于读取 Location 头（百度 dlink 取直链）。
    优先用 requests.Session（连接复用/更快）；不可用时降级 urllib。"""
    if data is not None and body is None:
        body = data
    h = {}
    if headers:
        for k, v in headers.items():
            if v is not None:
                h[k] = v
    if _Session is not None:
        kw = {}
        if body is not None:
            if isinstance(body, (dict, list)):
                kw["json"] = body
            else:
                if not any(k.lower() == "content-type" for k in h):
                    h["Content-Type"] = "application/json"
                kw["data"] = body
        last = None
        for _ in range(max(1, retry + 1)):
            try:
                r = _Session.request(method.upper(), url, headers=h, timeout=timeout,
                                     allow_redirects=allow_redirects, **kw)
                content = r.content
                hs = {k.lower(): v for k, v in r.headers.items()}
                if raw:
                    return Resp(r.status_code, content, hs, getattr(r, "url", url))
                try:
                    text = content.decode("utf-8")
                except Exception:
                    text = content.decode("utf-8", "ignore")
                return Resp(r.status_code, text, hs, getattr(r, "url", url))
            except Exception as e:
                last = e
        log("http fail(requests)", url[:120], last)
        return Resp(0, "", {}, url)
    # 降级：urllib
    if body is not None:
        if isinstance(body, (dict, list)):
            body = jdumps(body)
            if not any(k.lower() == "content-type" for k in h):
                h["Content-Type"] = "application/json"
        if isinstance(body, str):
            body = body.encode("utf-8")
    req = urllib.request.Request(url, data=body,
                                 headers=dict({"User-Agent": UA_PC, "Accept": "*/*"}, **h),
                                 method=method.upper())
    last = None
    for _ in range(max(1, retry + 1)):
        try:
            if allow_redirects:
                _opener = urllib.request.build_opener()
            else:
                _opener = urllib.request.build_opener(_NoRedirect())
            with _opener.open(req, timeout=timeout, context=_CTX) as r:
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
            return Resp(e.code, txt, hs, url)
        except Exception as e:
            last = e
    log("http fail(urllib)", url[:120], last)
    return Resp(0, "", {}, url)


def http_stream(url, headers=None, max_bytes=0, timeout=30, allow_redirects=True):
    """流式读取，最多读 max_bytes 字节即停止（<=0 不限制）。
    探测/首包专用：即使源站忽略 Range 返回整文件，也绝不把整个文件读进内存，
    从根上杜绝「光跑流量没画面」。返回 Resp(code, bytes, headers, final_url)。"""
    h = {}
    if headers:
        for k, v in headers.items():
            if v is not None:
                h[k] = v
    # 关键修复(卡顿根因)：用线程本地持久 Session 而非模块级 _requests.get()。
    # 模块级 get() 每次调用都新建连接、用完即关 → 每个分片一次全新 TCP+TLS 握手，
    # 一批 32 片就是 32 次握手，每批都付，这是"参数怎么调都卡"的固定开销。
    # _get_session() 是线程本地 Session，配合常驻线程池，worker 线程长期存活，
    # 同一连接可跨分片、跨请求复用，握手次数从"每片一次"降到"每线程一次"。
    _sess = _get_session()
    if _sess is not None:
        try:
            r = _sess.get(url, headers=h, timeout=timeout, stream=True,
                          allow_redirects=allow_redirects)
            hs = {k.lower(): v for k, v in r.headers.items()}
            buf = bytearray()
            try:
                cs = min(65536, max(1, max_bytes)) if max_bytes > 0 else 65536
                for chunk in r.iter_content(cs):
                    if not chunk:
                        continue
                    buf.extend(chunk)
                    if max_bytes > 0 and len(buf) >= max_bytes:
                        break
            finally:
                try:
                    r.close()
                except Exception:
                    pass
            return Resp(r.status_code, bytes(buf), hs, getattr(r, "url", url))
        except Exception as e:
            log("http_stream fail(session)", url[:120], e)
            return Resp(0, b"", {}, url)
    req = urllib.request.Request(url,
                                 headers=dict({"User-Agent": UA_PC, "Accept": "*/*"}, **h),
                                 method="GET")
    try:
        opener = urllib.request.build_opener() if allow_redirects else urllib.request.build_opener(_NoRedirect())
        with opener.open(req, timeout=timeout, context=_CTX) as r:
            hs = {k.lower(): v for k, v in r.headers.items()}
            body = r.read(max_bytes) if max_bytes > 0 else r.read()
            return Resp(r.status, body, hs, getattr(r, "url", url))
    except urllib.error.HTTPError as e:
        hs = {k.lower(): v for k, v in (e.headers or {}).items()}
        body = e.read(max_bytes) if max_bytes > 0 else e.read()
        return Resp(e.code, body, hs, getattr(e, "url", url))
    except Exception as e:
        log("http_stream fail(urllib)", url[:120], e)
        return Resp(0, b"", {}, url)

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def req(url, **kw):
    return http(url, **kw)


# ------------------------------------------------------------------ 视频判定
VIDEO_EXT = re.compile(r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|m3u8|rmvb|webm|mpg|mpeg|iso)$", re.I)
MUSIC_EXT = re.compile(r"\.(mp3|flac|wav|aac|m4a|ape|ogg)$", re.I)


def is_video(name):
    return bool(VIDEO_EXT.search(name or ""))


# 防和谐伪装后缀：视频被改名为 .7z/.rar/.zip 等压缩包后缀（内容实为可直取播放的视频）
MASK_EXT = re.compile(r"\.(7z|rar|zip|tar|gz|tgz|bz2|xz)$", re.I)
_EP_ANY = re.compile(r"(?:S\d{1,2}E)?\d{1,4}|第\d{1,4}[集话期]", re.I)
_MASK_SIZE_MAX = 8 * 1024 ** 3  # 单集视频上限 8GB；更大的 .zip 多为真合集压缩包


def is_masked_video(name, size=0):
    """判断压缩包后缀文件是否为「防和谐伪装的单集视频」。
    带集数命名(201 4K.7z/第05集.rar)或体积落在单集视频区间(200MB~8GB)即视为视频；
    超大文件(如 12GB 的 001-019.zip)是真正的合集压缩包，排除。"""
    n = name or ""
    if not MASK_EXT.search(n):
        return False
    try:
        sz = int(size or 0)
    except Exception:
        sz = 0
    has_ep = bool(re.search(r"\d{1,4}", n)) and bool(_EP_ANY.search(n))
    if has_ep:
        return not (sz > _MASK_SIZE_MAX)
    return bool(sz and 200 * 1024 ** 2 <= sz <= _MASK_SIZE_MAX)


def is_video_or_music(name, size=0):
    if VIDEO_EXT.search(name or "") or MUSIC_EXT.search(name or ""):
        return True
    return is_masked_video(name, size)


_EP_PAT = re.compile(r"(?:S(\d{1,2}))?[Ee](\d{1,4})|第(\d{1,4})[集话期]|(\d{1,4})\.(?:mp4|mkv|avi|ts|m3u8|mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)", re.I)


def _ep_key(name):
    m = _EP_PAT.search(name or "")
    if m:
        if m.group(1) or m.group(2):
            return (int(m.group(1) or 0), int(m.group(2)))
        if m.group(3):
            return (0, int(m.group(3)))
        if m.group(4):
            ep = int(m.group(4))
            # 纯数字文件名：1080/720/480/2160 是分辨率不是集数；超过 500 也基本不是集数
            if ep in (480, 720, 1080, 2160) or ep > 500:
                return (0, 0)
            return (0, ep)
    # 防和谐命名「201 4K.7z」「231 4K V2.rar」：集数在开头，与后缀隔着 4K/分辨率/版本
    lead = re.match(r"^\s*(\d{1,4})(?!\d)\s*(?:4K|1080[Pp]?|720[Pp]?|2160[Pp]?|V\d|\.|_)",
                    name or "", re.I)
    if lead:
        ep = int(lead.group(1))
        if ep not in (480, 720, 1080, 2160) and ep <= 500:
            return (0, ep)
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


def _norm_ep_key(name):
    """归一化集数 key：保留季号，纯数字占位默认归到第 1 季。
    01.mp4(0,1) 与 S01E01(1,1) 都归到 (1,1) 视为同一集；
    S02E01(2,1) 保留季号，不会被误删。"""
    sea, ep = _ep_key(name)
    if not ep:
        return (0, 0)
    return (sea if sea else 1, ep)


def dedup_videos(lst, name_key="file_name"):
    """同一集去重：纯数字名(01.mp4)与完整名(S01E01)只保留一个。
    若同一分享里同时存在「带季号的完整命名」和「纯数字占位」，
    优先整批丢弃纯数字占位（用户反馈这些是无用项）。"""
    if not lst:
        return []
    names = [(v.get(name_key) or v.get("file_name") or v.get("name") or "") for v in lst]
    full = [n for n in names if re.search(r"[Ss]\d{1,2}[Ee]\d", n)]
    # 注意：mp3/m4a/flac/aac/wav 是「防和谐」伪装后缀（内容是视频），
    # 绝不能当成「纯数字占位」丢弃，否则第2-11集会在有 S01E20 时被整批删掉。
    # 纯数字占位只针对真正的视频后缀。
    _video_ext = r"\.(mp4|mkv|avi|ts|m3u8|mov|flv|rmvb|webm)$"
    _audio_mask = r"\.(mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)$"
    def _is_plain_num(n):
        if re.search(_audio_mask, n, flags=re.I):
            return False
        return bool(re.match(r"^\s*\d{1,4}\s*$", re.sub(_video_ext, "", n, flags=re.I)))
    plain = [n for n in names if _is_plain_num(n)]
    if full and plain and len(full) >= len(plain):
        lst = [v for v in lst if not _is_plain_num(
            v.get(name_key) or v.get("file_name") or v.get("name") or "")]
    best = {}
    order = []
    for i, v in enumerate(lst):
        n = v.get(name_key) or v.get("file_name") or v.get("name") or ""
        k = _norm_ep_key(n)
        group = ("ep", k) if k else ("nm", re.sub(r"[\s._\-]", "", n).lower())
        score = (1 if re.search(r"[Ss]\d{1,2}[Ee]\d|\d{3,4}[pP]|第\d+[集话期]|[\[\]【】]", n) else 0,
                 len(n))
        if group not in best:
            best[group] = (score, i, v)
            order.append(group)
        elif score > best[group][0]:
            best[group] = (score, i, v)
    return [best[g][2] for g in order]


def _clean_ep_label(name):
    """生成干净的选集名：认出集数→「第NN集」；认不出→清洗技术噪音后截短。"""
    raw = name or ""
    # 先修 HTML 实体残留（39;s.Story 实为 &#39;s.Story → 's.Story）
    s = (raw.replace("&#39;", "'").replace("&39;", "'").replace("&apos;", "'")
            .replace("&quot;", '"').replace("&amp;", "&").replace("&nbsp;", " "))
    s = re.sub(r"\b39;(?=[A-Za-z])", "", s)
    s = re.sub(r"\.(mp4|mkv|avi|mov|flv|wmv|ts|m2ts|rmvb|webm|mpg|mpeg|iso|mp3|m4a|flac|aac|wav|7z|rar|zip|tar|gz|tgz|bz2|xz)$", "", s, flags=re.I)
    s = re.sub(r"[\[\]【】]", " ", s)
    # 优先识别集数：先把 x264/x265/H264/H265 等编码替换掉，避免被当成「第264集」
    safe_raw = re.sub(r"(?:[xXhH]\.?26[45]|HEVC|AVC)", " ", raw)
    sea, ep = _ep_key(safe_raw)
    if ep:
        if sea:
            return "S%02dE%02d" % (sea, ep) if sea > 1 else "第%02d集" % ep
        return "第%02d集" % ep
    # 认不出集数：去掉分辨率/编码/发布组等技术字段，截短
    s = re.sub(r"(?:\d{3,4}[pP]|2160|1080|720|480|4K|WEB[- ]?DL|WEB|H\.?26[45]|x26[45]|HEVC|AAC|HDR|DV|10bit|BluRay|Giant|Force|ATV|[A-Za-z]{2,4}TV)", " ", s, flags=re.I)
    s = re.sub(r"[._]{2,}", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" ._-")
    return (s[:22] or "视频")


def _pan_fmt_size(n):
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
    label = _clean_ep_label(name)
    if size:
        return "%s (%s)" % (label, _pan_fmt_size(size))
    return label


def is_url_like(v):
    if not isinstance(v, str):
        return False
    s = v.strip()
    return (s.startswith("http://") or s.startswith("https://")
            or s.startswith("./") or s.startswith("../")
            or s.startswith("file://") or s.endswith(".txt") or s.endswith(".json"))


# ------------------------------------------------------------------ CK 文件相对路径读取
def _ck_candidate_paths(v):
    """把一个路径展开成多个候选路径（兼容 OK影视/chaquopy 的常见目录）。
    脚本常在 ./app/ 子目录，而 CK 文件可能在兄弟目录 ./yule/，
    所以除脚本目录外，还要向上遍历父目录、以及 cwd 的父目录。"""
    s = str(v).strip()
    out = []
    if s.startswith("file://"):
        s = s[7:]
    if os.path.isabs(s):
        return [s]
    bases = []

    def _add(b):
        if b and b not in bases:
            bases.append(b)

    try:
        b = os.path.abspath(_BASE_DIR)
        for _ in range(6):
            _add(b)
            parent = os.path.dirname(b)
            if not parent or parent == b:
                break
            b = parent
    except Exception:
        pass
    try:
        cwd = os.getcwd()
        for _ in range(4):
            _add(cwd)
            parent = os.path.dirname(cwd)
            if not parent or parent == cwd:
                break
            cwd = parent
    except Exception:
        pass
    _add(".")
    for d in ("/sdcard", "/sdcard/Download", "/storage/emulated/0",
              "/storage/emulated/0/Download"):
        _add(d)
    for b in bases:
        out.append(os.path.normpath(os.path.join(b, s)))
    seen = set()
    uniq = []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def _read_local_file(v):
    """尝试按本地文件读取 v，成功返回文本，失败返回 None。"""
    s = str(v).strip()
    if not s or "\n" in s or len(s) > 512:
        return None
    looks_path = (s.endswith(".json") or s.endswith(".txt") or s.endswith(".ck")
                  or s.startswith("/") or s.startswith("./") or s.startswith("../")
                  or s.startswith("file://"))
    if not looks_path:
        return None
    tried = []
    for p in _ck_candidate_paths(s):
        tried.append(p)
        try:
            if os.path.isfile(p):
                with open(p, encoding="utf-8", errors="ignore") as f:
                    return f.read().strip()
        except Exception:
            continue
    try:
        log("CK文件未找到，已尝试:", " | ".join(tried[:12]))
    except Exception:
        pass
    return None


def read_site_value(v):
    """站点域名专用解析：域名原样返回，绝不当成远程内容 URL 去下载。
    仅当值是本地文件路径（.txt/.json/ 开头）时读取文件内容（支持多个域名写在文件里）。"""
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return jdumps(v)
    if not isinstance(v, str):
        return str(v)
    s = v.strip()
    # 只有"看起来是本地文件路径"才尝试读文件；http(s) 域名一律原样保留
    looks_path = (s.endswith(".json") or s.endswith(".txt") or s.endswith(".ck")
                  or s.startswith("./") or s.startswith("../") or s.startswith("file://")
                  or (s.startswith("/") and not s.startswith("//")))
    if looks_path:
        local = _read_local_file(s)
        if local is not None:
            return local
    return s


def read_ext_value(v):
    """把 ext 里的一项解析成文本内容：本地文件 / 网络 URL / 直接内容。"""
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return jdumps(v)
    if not isinstance(v, str):
        return str(v)
    s = v.strip()
    local = _read_local_file(s)
    if local is not None:
        return local
    if is_url_like(s) and (s.startswith("http://") or s.startswith("https://")):
        try:
            r = http(s, timeout=15)
            return (r.content or "").strip()
        except Exception:
            return ""
    return s


# =====================================================================
# 多线程分片下载器（对齐 CWP 原版 merge/m/f，纯标准库实现）
# 把网盘直链按 Range 切成 N 段，线程池并发下载后按序拼回，突破单连接限速。
# 同时原生支持播放器 Range 拖动；限块保证边下边播、快速起播。
# =====================================================================
_MT = {"thread": 16, "chunk": 128, "timeout": 30, "max_block": 8,
       "direct": False, "no_infinite": False, "stream": False}


# 播放器每块请求一次 → 线程/连接反复创建，叠加每片新建连接的握手开销 = 持续卡顿。
# 改为模块级常驻池 + 线程本地 Session，worker 长期存活、连接跨分片跨请求复用。
_MT_POOL = None
_MT_POOL_LOCK = _threading.Lock() if _threading is not None else None


def _get_mt_pool():
    global _MT_POOL
    if _MT_POOL is None and _MT_POOL_LOCK is not None:
        with _MT_POOL_LOCK:
            if _MT_POOL is None:
                _MT_POOL = ThreadPoolExecutor(max_workers=64, thread_name_prefix="mtdl")
    return _MT_POOL
# 直链探测缓存：播放器边下边播每个分片都会调 mt_fetch，若每次都重新探测
# bytes=0-0 会多一次网络往返(RTT)，几千个分片累积＝起播慢+播放卡顿。
# 签名直链 URL 带 auth_key 每次播放唯一，用它做 key 天然隔离；TTL 覆盖有效期内同一播放。
_PROBE_CACHE = {}   # url -> (ts, total, support_range, ctype)
_PROBE_TTL = 3600

def mt_config(thread=None, chunk=None, timeout=None, max_block=None,
              direct=None, no_infinite=None, stream=None):
    """direct=1: 无限线路直出 CDN 直链；no_infinite=1: 不生成"-无限"线路。
    stream=1: 启用 java.io.PipedInputStream 边下边推（需配合流式补丁 APK）。"""
    try:
        if thread is not None:
            _MT["thread"] = max(1, min(64, int(thread)))
        if chunk is not None:
            _MT["chunk"] = max(1, min(8192, int(chunk)))
        if timeout is not None:
            _MT["timeout"] = max(5, min(120, int(timeout)))
        if max_block is not None:
            _MT["max_block"] = max(1, min(256, int(max_block)))
        if direct is not None:
            _MT["direct"] = bool(int(direct)) if not isinstance(direct, bool) else direct
        if no_infinite is not None:
            _MT["no_infinite"] = bool(int(no_infinite)) if not isinstance(no_infinite, bool) else no_infinite
        if stream is not None:
            _MT["stream"] = bool(int(stream)) if not isinstance(stream, bool) else stream
    except Exception:
        pass
    return dict(_MT)

def _is_signed_url(u):
    """夸克官方 CDN 签名直链（auth_key/token 在 URL 里完成鉴权）。"""
    low = str(u or "").lower()
    return ("auth_key=" in low or "driv.quark.cn" in low
            or "drive.quark.cn" in low or ("token=" in low and "quark" in low))


def _play_header(url, h):
    """多线程代理 header：确保客户端 UA + Referer，并保留 Cookie。
    夸克签名直链即使 auth_key 在 URL 里，CDN 仍要 Cookie 登录态鉴权；
    去掉 Cookie 会让分片请求返回 403 → 播放器一直转圈。直出能播就是证据。"""
    out = dict(h or {})
    out["User-Agent"] = UA_DL
    out.setdefault("Referer", "https://pan.quark.cn/")
    return out


def _should_direct(u, info=None):
    """是否直出（绕过本地多线程代理）。
    默认所有直链（含签名直链）都走多线程，对齐 jar 解决夸克无限卡顿。
    仅当用户显式配置 direct=1 / mt=0 时才直出，作为个别环境的兜底。"""
    info = info or {}
    if _MT.get("direct") or info.get("mt") == 0:
        return True
    return False


def _parse_range(value, total):
    if not value:
        return (0, total - 1)
    m = re.search(r"bytes=(\d*)-(\d*)", str(value))
    if not m:
        return (0, total - 1)
    s, e = m.group(1), m.group(2)
    if not s and not e:
        return (0, total - 1)
    if not s:
        n = int(e or 0)
        return (max(0, total - n), total - 1)
    start = int(s)
    end = int(e) if e else total - 1
    if end >= total:
        end = total - 1
    if end < start:
        return (0, total - 1)
    return (start, end)


def _mt_range_once(url, headers, start, end, timeout, retry=2):
    h = dict(headers or {})
    h["Range"] = "bytes=%d-%d" % (start, end)
    want = end - start + 1
    last = None
    for _ in range(max(1, retry)):
        try:
            r = http_stream(url, headers=h, max_bytes=want, timeout=timeout)
            if r.code in (200, 206) and r.content:
                if r.code == 200 and len(r.content) > want:
                    return (r.content[:want], r.headers)
                return (r.content, r.headers)
            last = "status=%s len=%s" % (r.code, len(r.content or ""))
        except Exception as e:
            last = str(e)
    raise RuntimeError("分片下载失败 bytes=%d-%d: %s" % (start, end, last))


def _mt_resp_headers(src, start, end, total, support_range):
    out = {}
    for k in ("content-type", "accept-ranges", "etag", "last-modified"):
        if src and k in src:
            out[k] = src[k]
    out["Accept-Ranges"] = "bytes"
    if support_range and total > 0:
        out["Content-Range"] = "bytes %d-%d/%d" % (start, end, total)
    out["Content-Length"] = str(max(0, end - start + 1))
    out["Cache-Control"] = "no-store"
    return out


def mt_fetch(url, headers, thread=None, chunk=None, req_range=None, timeout=None):
    """多线程分片拉取，返回 (status, content_type, body, resp_headers)。"""
    thread = int(thread or _MT["thread"])
    chunk = int(chunk or _MT["chunk"])
    timeout = int(timeout or _MT["timeout"])
    h = dict(headers or {})
    # 强制客户端 UA：夸克 CDN 对普通浏览器 UA 不响应 Range，退回 200 整文件，
    # 这是「光跑流量没画面」根因。纠正被本地代理传入污染的 Chrome UA。
    h["User-Agent"] = UA_DL
    # 探测缓存命中：直接用上次的 total/support_range/ctype，省掉这次网络往返。
    _now = time.time()
    _hit = _PROBE_CACHE.get(url)
    probe = None
    total, support_range, ctype = 0, False, ""
    if _hit and _now - _hit[0] < _PROBE_TTL:
        total, support_range, ctype = _hit[1], _hit[2], _hit[3]
    else:
        # 流式只取第 1 字节：即使 CDN 不认 Range 返回 200 整文件也只读 1 字节即断开。
        probe = http_stream(url, headers=dict(h, Range="bytes=0-0"),
                            max_bytes=1, timeout=timeout, allow_redirects=True)
        cr = (probe.headers or {}).get("content-range") or ""
        m = re.search(r"/\s*(\d+)", cr)
        if probe.code == 206 and m:
            total = int(m.group(1))
            support_range = True
        else:
            cl = (probe.headers or {}).get("content-length") or ""
            if cl.isdigit():
                total = int(cl)
        ctype = (probe.headers or {}).get("content-type") or "application/octet-stream"
        if total > 0:
            _PROBE_CACHE[url] = (_now, total, support_range, ctype)
            if len(_PROBE_CACHE) > 300:
                for _k in [k for k, v in _PROBE_CACHE.items() if _now - v[0] >= _PROBE_TTL]:
                    _PROBE_CACHE.pop(_k, None)
    if total <= 0:
        if probe is None or (not probe.code and not (probe.content or b"")):
            raise RuntimeError("直链探测失败，无法连接源站")
        body = probe.content or b""
        return (probe.code or 200, "application/octet-stream", body,
                _mt_resp_headers(probe.headers, 0, max(0, total - 1), total, support_range))

    start, end = _parse_range(req_range, total)
    # 限块：播放器首次 bytes=0- 要整个文件时，只返回开头 max_block MB 让其起播。
    # 关键修复(大文件 moov)：MP4/MKV remux 的 moov atom 在文件末尾，播放器起播会
    # 请求末尾区间(如 bytes=-8388608)。若照旧"从头截断"，moov 被切掉→时长00:00转圈。
    # 规则：末尾区间(suffix 或起点在文件 60% 之后)保留尾部、不从头截；开头区间照旧限块快起播。
    max_bytes = max(1, _MT["max_block"]) * 1024 * 1024
    span = end - start + 1
    truncated = span > max_bytes   # 限块标记：对外必须按 206 分段响应，绝不能回 200
    if truncated:
        _rr = (req_range or "").strip()
        _suffix = bool(re.match(r"^bytes\s*=\s*-\d+\s*$", _rr, re.I))
        _is_tail = _suffix or (start >= int(total * 0.6))
        if _is_tail:
            start = end - max_bytes + 1  # 保留尾部，moov 完整
        else:
            end = start + max_bytes - 1  # 开头区间：限块快起播
    want = end - start + 1

    if not support_range or want <= 0:
        # 探测未拿到 206 时仍带 Range 头重试：部分签名 CDN 对 bytes=0-0 探测
        # 返回 200，但对正常分片区间是认 Range 的。http_stream 限长，绝不整文件下载。
        rh = dict(h)
        rh["Range"] = "bytes=%d-%d" % (start, end)
        r = http_stream(url, headers=rh, max_bytes=max(1, want), timeout=timeout)
        body = r.content or b""
        # 关键修复：源站返回 200（忽略 Range）时，body 是从 0 开始的前缀。
        # 请求的起点 start>0（如尾部 moov 区间）必须按 [start, start+want) 精确切片，
        # 原代码只有当 len(body)>start 才切、且尾部请求根本拿不到数据 → 时长00:00。
        if r.code == 200 and len(body) > start:
            body = body[start:start + want]
        real_end = min(start + len(body) - 1, total - 1) if total > 0 else start + len(body) - 1
        # 只要播放器带 Range 或我们做了限块，就必须伪装成 206 分段响应：
        # 若返回 200 + 截断 body，播放器会把开头几 MB 当成整个 45GB 文件 → 时长00:00转圈。
        pseudo = bool(req_range) or truncated
        status = 206 if pseudo else (r.code or 200)
        return (status, ctype, body,
                _mt_resp_headers(r.headers, start, real_end, total, pseudo))

    min_piece = max(1, chunk) * 256
    nseg = thread
    if want < min_piece * thread:
        nseg = max(1, want // min_piece)
    nseg = max(1, min(nseg, want))
    seg_size = max(1, (want + nseg - 1) // nseg)
    ranges = []
    cur = start
    while cur <= end:
        e = min(cur + seg_size - 1, end)
        ranges.append((cur, e))
        cur = e + 1

    parts = [None] * len(ranges)
    errors = []

    def _worker(i, s, e):
        try:
            parts[i] = _mt_range_once(url, h, s, e, timeout)[0]
        except Exception as ex:
            errors.append(str(ex))
            parts[i] = b""

    # 常驻线程池：不再每块请求新建/销毁线程。必须显式等待所有分片完成
    # （原 with 语句靠 shutdown(wait=True) 隐式等待，常驻池不会自动等）。
    pool = _get_mt_pool()
    if pool is not None:
        try:
            futs = [pool.submit(_worker, i, s, e) for i, (s, e) in enumerate(ranges)]
            for f in futs:
                try:
                    f.result()
                except Exception:
                    pass
        except Exception:
            for i, (s, e) in enumerate(ranges):
                _worker(i, s, e)
    else:
        for i, (s, e) in enumerate(ranges):
            _worker(i, s, e)

    if errors and not any(parts):
        raise RuntimeError("多线程下载全部失败: %s" % errors[0][:120])
    body = b"".join(parts)
    # 限块时即便 req_range 为空也必须回 206 + Content-Range：
    # 回 200 + 截断 body 会让播放器把开头几 MB 当成整个 45GB 文件 → 时长00:00转圈。
    pseudo = bool(req_range) or truncated
    status = 206 if pseudo else 200
    return (status, ctype, body,
            _mt_resp_headers({}, start, start + len(body) - 1, total, pseudo))


def _java_piped_stream(url, headers, req_range, total, thread, chunk, timeout):
    """边下边推（对齐 jar 的 C0216f）：不限块、滑动窗口、入队占位保序、
    N 线程并发下载、按序写管道，永不主动关闭——播放器边读边播，零卡顿循环。
    返回 java.io.InputStream；不可用返回 None → 调用方降级整块返回。"""
    try:
        from java.io import PipedInputStream, PipedOutputStream
        import threading as _th
        import collections as _co
    except Exception:
        return None

    # Java 层读 / Python 层写之间的小缓冲；真正的缓冲靠下面的 70MB 滑动窗口。
    try:
        pin = PipedInputStream(1024 * 1024)
        pout = PipedOutputStream(pin)
    except Exception:
        try:
            pin = PipedInputStream()
            pout = PipedOutputStream(pin)
        except Exception:
            return None

    start, end = _parse_range(req_range, total)
    # 对齐 jar(C0216f.e)：终点严格尊重播放器 Range——带明确终点就供到该终点，
    # bytes=0- 开放终点才供到文件末尾。绝不越过播放器声明的边界，否则管道实际
    # 字节数与对外 Content-Range 声明不符 → 内核判定流损坏 → 从头重载(老问题根因)。
    # 流式不限块，靠 70MB 滑动窗口流控，边下边播。
    piece = max(1, int(chunk)) * 1024
    WINDOW = 70 * 1024 * 1024          # 对齐 jar 的 73400320 领先窗口
    nprod = max(1, int(thread))

    q = _co.deque()                     # [(s, e, data, done)]，入队顺序即下载顺序
    cond = _th.Condition()
    st = {"cur": start, "consumed": start, "stop": False, "err": None,
          "dl_bytes": 0, "dl_t0": time.time(), "dl_fail": 0}

    def _producer():
        while True:
            with cond:
                if st["stop"]:
                    return
                s = st["cur"]
                if s > end:
                    return
                # 领先播放器超过 70MB 就暂停下载（jar 第91行同款流控）
                while (s - st["consumed"]) >= WINDOW and not st["stop"]:
                    cond.wait()
                if st["stop"]:
                    return
                e = min(s + piece - 1, end)
                st["cur"] = e + 1
                slot = [s, e, None, False]   # 占位入队，锁内保证顺序
                q.append(slot)
            # 对齐 jar(C0216f.a 第95-120行)：下载失败 sleep 后持续重试，
            # 绝不填零字节、绝不跳过。零字节帧会被解码器判为损坏 → 内核从头重载(老问题根因)。
            piece_timeout = min(timeout or 30, 6)
            data = b""
            attempt = 0
            while not data:
                with cond:
                    if st["stop"]:
                        return
                try:
                    data = _mt_range_once(url, headers, s, e, piece_timeout, retry=1)[0] or b""
                except Exception as ex:
                    with cond:
                        st["err"] = str(ex)
                if not data:
                    attempt += 1
                    time.sleep(min(1.0, 0.2 * attempt))  # jar sleep 1s 重试，退避封顶
            with cond:
                slot[2] = data
                slot[3] = True
                st["dl_bytes"] += len(data)
                cond.notify_all()


    def _consumer():
        written, t0 = 0, time.time()
        try:
            while True:
                with cond:
                    while not q and not st["stop"]:
                        # 全部切完且队列已空 → 供数结束
                        if st["cur"] > end:
                            st["stop"] = True
                            break
                        cond.wait(timeout=2)
                    if st["stop"] and not q:
                        break
                    if not q:
                        continue
                    slot = q[0]
                    while not slot[3] and not st["stop"]:
                        cond.wait()
                    data = slot[2]
                    q.popleft()
                    st["consumed"] = slot[1] + 1
                    cond.notify_all()
                if not data:
                    # 关键防断流：某片重试耗尽也不能中断整条流，否则播几分钟就断。
                    # 跳过该片继续供后续数据（MKV 有时间戳，播放器能容忍偶发缺片）。
                    with cond:
                        st["skipped"] = st.get("skipped", 0) + 1
                    continue
                try:
                    pout.write(data)
                    written += len(data)
                except Exception:
                    with cond:
                        st["stop"] = True
                    break
        finally:
            try:
                pout.close()
            except Exception:
                pass
            dt = max(0.001, time.time() - t0)
            ddt = max(0.001, time.time() - st["dl_t0"])
            log("stream piped %d bytes / %.2fs = %.2f MB/s | download %d bytes / %.2fs = %.2f MB/s, fail=%d (no-block, chunk=%dKB, thread=%d)" %
                (written, dt, written / dt / 1048576.0,
                 st["dl_bytes"], ddt, st["dl_bytes"] / ddt / 1048576.0,
                 st["dl_fail"], piece // 1024, nprod))

    for _ in range(nprod):
        _th.Thread(target=_producer, daemon=True).start()
    _th.Thread(target=_consumer, daemon=True).start()
    return pin

_GO_BASE = "http://127.0.0.1:5266"
_GO_STATE = {"alive": None, "ts": 0.0}   # ping 结果缓存，避免每次播放都探测


def _go_alive():
    """探测 jar 的 GO 多线程代理(127.0.0.1:5266)是否在线。
    GO 默认随 CWP jar 启动，播放走它能规避 Java 管道断流从头重载。
    ping 返回 'ok' 即在线；带 TTL 缓存，探测失败也缓存一小段时间防止频繁超时。"""
    now = time.time()
    ttl = 60 if _GO_STATE["alive"] else 10
    if _GO_STATE["alive"] is not None and now - _GO_STATE["ts"] < ttl:
        return _GO_STATE["alive"]
    alive = False
    try:
        r = http_stream(_GO_BASE + "/api/ping", max_bytes=64, timeout=1)
        body = (r.content or b"").decode("utf-8", "ignore").strip()
        alive = (r.code == 200 and "ok" in body.lower())
    except Exception:
        alive = False
    _GO_STATE["alive"] = alive
    _GO_STATE["ts"] = now
    log("GO多线程探测:", "在线" if alive else "离线(回退Java管道)")
    return alive


def build_mt_url(url, headers=None, thread=None, chunk=None, refresh=None):
    """把真实直链包装成多线程代理地址。
    优先用 jar 的 GO 多线程代理(不断流)，在线则拼 GO URL(对齐 C0130l/Pan.processPan)；
    GO 不在线时走 Python 本地多线程代理（LocalStreamProxy），返回 http://127.0.0.1 代理地址；注册失败才回退裸直链。"""
    thread = int(thread or _MT["thread"])
    chunk = int(chunk or _MT["chunk"])
    h = dict(headers or {})
    if _go_alive():
        # GO 接口：?url=<编码直链>&thread=N[&header=<编码JSON>](对齐 C0130l.c/Pan.processPan)
        parts = ["url=" + urllib.parse.quote(url, safe=""), "thread=%d" % thread]
        if h:
            parts.append("header=" + urllib.parse.quote(jdumps(h), safe=""))
        return _GO_BASE + "?" + "&".join(parts)
    # GO 不在线：走 Python 本地多线程代理（5.1.6 能直接播 http://127.0.0.1
    # 地址；不再返回裸直链，也不再走 App 的旧 proxy 桥——那条桥在
    # 5.1.6 上不通）。注册失败才回退裸直链（能播总比转圈强）。
    try:
        _proxy = LocalStreamProxy.instance()
        _sid = _proxy.register(url, h, refresh=refresh, threads=thread)
        if _sid:
            return _proxy.base_url() + "/s/" + _sid
    except Exception as _e:
        log("本地代理注册失败，回退裸直链", str(_e)[:120])
    return url



# =====================================================================
# 本地多线程代理 LocalStreamProxy（移植自网盘聚合参考实现第 1392-2060 行）
# 差别：去掉对 Config.PROXY_* 与 requests 的依赖——并发/超时取本文件 _MT
# （thread=16、timeout=30），块大小等就地取常量；上游拉取复用本文件的
# http_stream（requests 线程本地 Session，缺失时 urllib 兜底），连接复用
# 靠 http_stream 的线程本地 Session，不再另建 requests Session 池。
# 工作方式：播放器像播普通 http 直链一样访问 http://127.0.0.1:<port>/s/<sid>，
# 本类在 Python 侧按 64KB 块多线程 Range 拉上游（首屏单连接先拉 192KB 快起播，
# 其余块 W 线程并发填缓冲；慢块 hedge 重拉；401/403/410/412 调 refresh 重取链）。
# 懒启动：只在 build_mt_url 第一次注册时起服务（127.0.0.1:0 自动选端口），
# daemon 线程，不阻塞 Spider init/home/search/category。
# 注意：不要与文件里已有的 mt_proxy_handle / Spider.localProxy 混淆——那是靠
# App 的旧 proxy 桥接 Java 代理转 Python localProxy 的流式桥，在 5.1.6 上
# 走不通，保留不动；本代理直接返回 App 能直接播的 http://127.0.0.1 地址。
# =====================================================================
_LSP_BLOCK = 65536            # 分块大小 64KB（每块一个 Range 请求）
_LSP_SEEK_HEAD = 196608       # 首屏单连接预拉 192KB，快起播
_LSP_BURST_MIN = 4            # 自适应并发下限
_LSP_BURST_MAX = 28           # 自适应并发上限
_LSP_ADAPT_WINDOW = 24        # 自适应统计滑动窗口（块数）
_LSP_HEDGE_AFTER = 1.2        # 慢块超过 1.2 秒未回即 hedge 重拉
_LSP_MAX_RESCUE = 4           # 单次拉流最多 hedge/救援次数
_LSP_CACHE_MAX_MB = 64        # 块缓存上限 64MB（LRU 淘汰）
_LSP_CACHE_MAX_BLOCKS = 4096  # 块缓存块数上限
_LSP_CACHE_TTL = 600          # 缓存块有效期（秒）
_LSP_MAX_ITEMS = 96           # 注册项上限（超了清最早一半）
_LSP_REFRESH_COOLDOWN = 15    # 直链刷新冷却（秒）
_LSP_FETCH_RETRY = 3          # 单块拉取重试次数
_LSP_SNIFF_BYTES = 512        # 嗅探字节数
_LSP_HEAD_BYTES = 131072      # 封装头解析读取字节数
_LSP_PROBE_BYTES = 256        # /probe 探测字节数


class LocalStreamProxy(object):
    _inst = None

    @classmethod
    def instance(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        import threading as _th
        import collections as _co
        self._th = _th
        self._co = _co
        self._srv = None
        self._port = 0
        self._items = {}
        self._seq = 0
        self._lock = _th.Lock()
        # 块级内存缓存（全局 LRU）：同一 sid 已拉过的块直接命中，来回拖动秒回。
        self._cache = _co.OrderedDict()
        self._cache_lock = _th.Lock()
        self._cache_bytes = 0

    # ---------- 服务端 ----------
    def _ensure_server(self):
        if self._srv is not None:
            return True
        try:
            import http.server as _hs
            import socketserver as _ss
            outer = self

            class _Handler(_hs.BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def log_message(self, *a):
                    pass

                def do_HEAD(self):
                    self.do_GET()

                def do_GET(self):
                    outer._handle(self)

            class _Server(_ss.ThreadingMixIn, _hs.HTTPServer):
                daemon_threads = True
                allow_reuse_address = True

            self._srv = _Server(("127.0.0.1", 0), _Handler)
            self._port = self._srv.server_address[1]
            self._th.Thread(target=self._srv.serve_forever,
                            kwargs={"poll_interval": 0.3}, daemon=True).start()
            log("本地代理已启动", self.base_url())
            return True
        except Exception as e:
            log("本地代理启动失败", str(e)[:120])
            self._srv = None
            return False

    def base_url(self):
        return "http://127.0.0.1:%d" % self._port

    def register(self, url, headers=None, size=0, refresh=None, threads=None):
        if not url or not self._ensure_server():
            return ""
        with self._lock:
            self._seq += 1
            sid = "%08x" % ((self._seq * 2654435761) & 0xFFFFFFFF)
            burst = int(threads or _MT.get("thread") or 16)
            burst = max(_LSP_BURST_MIN, min(_LSP_BURST_MAX, burst))
            self._items[sid] = {"url": url, "headers": dict(headers or {}),
                                "size": int(size or 0), "refresh": refresh,
                                "threads": burst,
                                "_adapt": {"stats": self._co.deque(maxlen=_LSP_ADAPT_WINDOW),
                                           "threads": burst}}
            if len(self._items) > _LSP_MAX_ITEMS:
                for k in list(self._items.keys())[:_LSP_MAX_ITEMS // 2]:
                    self._items.pop(k, None)
        return sid

    def _total_size(self, it):
        if it.get("size"):
            return it["size"]
        try:
            h = dict(it["headers"])
            h["Range"] = "bytes=0-0"
            r = http_stream(it["url"], headers=h, max_bytes=1,
                            timeout=int(_MT.get("timeout") or 30))
            m = re.search(r"/(\d+)\s*$", (r.headers or {}).get("content-range") or "")
            if m:
                it["size"] = int(m.group(1))
            else:
                cl = (r.headers or {}).get("content-length") or ""
                if cl.isdigit():
                    it["size"] = int(cl)
            ct = (r.headers or {}).get("content-type")
            if ct:
                it["ctype"] = ct
        except Exception:
            pass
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

    # ---------- 直链过期刷新 ----------
    def _maybe_refresh(self, it):
        if not it.get("refresh"):
            return False
        lock = it.setdefault("_rlock", self._th.Lock())
        with lock:
            if time.time() - it.get("_refreshed_at", 0) < _LSP_REFRESH_COOLDOWN:
                return bool(it.get("url"))
            it["_refreshed_at"] = time.time()
            try:
                res = it["refresh"]() or ("", {})
            except Exception:
                return False
            if isinstance(res, (list, tuple)) and len(res) >= 2 and res[0]:
                it["url"] = res[0]
                it["headers"] = dict(res[1] or {})
                it["size"] = 0
                it.pop("_sniffed", None)
                it["shift"] = 0
                log("本地代理直链已刷新", str(res[0])[:80])
                return True
            return False

    # ---------- 上游拉流 ----------
    def _fetch_block(self, it, start, end):
        sh = int(it.get("shift") or 0)
        want = end - start + 1
        expected = start + sh
        cached = self._cache_get(it, expected, want)
        if cached is not None:
            it["_cache_hits"] = it.get("_cache_hits", 0) + 1
            self._adapt_record(it, 10 * 1024 * 1024, False)
            return cached
        t0 = time.monotonic()
        throttled = False
        timeout = int(_MT.get("timeout") or 30)
        for attempt in range(_LSP_FETCH_RETRY):
            try:
                h = dict(it["headers"])
                h["Range"] = "bytes=%d-%d" % (expected, end + sh)
                r = http_stream(it["url"], headers=h, max_bytes=want, timeout=timeout)
                status = r.code or 0
                if status in (429, 503):
                    throttled = True
                    if attempt < 2:
                        time.sleep(min(5.0, 0.5 * (attempt + 1)))
                        continue
                    self._adapt_record(it, 0, True)
                    return b""
                if status != 206:
                    if status in (401, 403, 410, 412) and self._maybe_refresh(it):
                        continue
                    # 源站忽略 Range 回 200：只有从 0 开始的块能直接用前缀数据。
                    if status == 200 and expected == 0 and r.content and len(r.content) >= want:
                        data = bytes(r.content[:want])
                        self._adapt_record(it, want / max(1e-6, time.monotonic() - t0), throttled)
                        self._cache_put(it, expected, want, data)
                        return data
                    self._adapt_record(it, 0, status >= 500 or status == 429)
                    return b""
                cr = (r.headers or {}).get("content-range") or ""
                m = re.match(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", cr, re.I)
                if m and int(m.group(1)) != expected:
                    return b""
                data = bytes(r.content or b"")[:want]
                if len(data) >= want:
                    elapsed = max(1e-6, time.monotonic() - t0)
                    self._adapt_record(it, want / elapsed, throttled)
                    self._cache_put(it, expected, want, data)
                    return data
                # 短包（连接中途断开）：重试补拉。
            except Exception:
                pass
        self._adapt_record(it, 0, throttled)
        return b""

    def _sniff(self, it):
        if "_sniffed" in it:
            return
        it["_sniffed"] = True
        head = b""
        try:
            need = max(_LSP_SNIFF_BYTES, _LSP_HEAD_BYTES)
            head = self._fetch_range(it, 0, need - 1) or b""
        except Exception:
            pass
        it["shift"], it["ctype"] = self._sniff_head(head, it.get("url") or "")
        it["faststart"], it["moov_end"], it["head_end"] = self._parse_head_layout(
            head, it.get("url") or "", it.get("ctype") or "")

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
                ctype = "video/quicktime" if head[j + 4:j + 6] == b"qt" else "video/mp4"
            elif head[:3] == b"FLV":
                ctype = "video/x-flv"
            elif len(head) >= 377 and head[0] == 0x47 and head[188] == 0x47 and head[376] == 0x47:
                ctype = "video/mp2t"
            elif head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
                ctype = "audio/mpeg"
        if not ctype:
            ctype = LocalStreamProxy._ext_mime(url)
        return shift, ctype

    @staticmethod
    def _ext_mime(url):
        ext = os.path.splitext((url or "").split("?")[0].lower())[1]
        return {".mp4": "video/mp4", ".mkv": "video/x-matroska", ".flv": "video/x-flv",
                ".ts": "video/mp2t", ".m3u8": "application/vnd.apple.mpegurl",
                ".avi": "video/x-msvideo", ".mov": "video/quicktime"}.get(ext, "video/mp4")

    # ---------- 块级内存缓存（key 含上游实际偏移 expected，避免 shift 变化后命中错块） ----------
    def _cache_get(self, it, expected, want):
        key = (it.get("url", ""), expected, want)
        now = time.time()
        with self._cache_lock:
            ent = self._cache.get(key)
            if not ent:
                return None
            data, ts, hits = ent
            if now - ts > _LSP_CACHE_TTL:
                self._cache.pop(key, None)
                self._cache_bytes -= len(data)
                return None
            self._cache[key] = (data, ts, hits + 1)
            self._cache.move_to_end(key)
            return data

    def _cache_put(self, it, expected, want, data):
        if not data:
            return
        key = (it.get("url", ""), expected, want)
        now = time.time()
        limit = _LSP_CACHE_MAX_MB * 1024 * 1024
        with self._cache_lock:
            ent = self._cache.get(key)
            if ent:
                self._cache[key] = (data, now, ent[2] + 1)
                self._cache.move_to_end(key)
                return
            self._cache[key] = (data, now, 0)
            self._cache_bytes += len(data)
            while (self._cache_bytes > limit or len(self._cache) > _LSP_CACHE_MAX_BLOCKS) and self._cache:
                k, (old, _ts, _h) = self._cache.popitem(last=False)
                self._cache_bytes -= len(old)

    # ---------- 自适应并发 ----------
    def _adapt_record(self, it, speed, throttled):
        ad = it.get("_adapt")
        if not ad:
            return
        ad["stats"].append((speed, 1 if throttled else 0))

    def _adapt_threads(self, it, fallback):
        ad = it.get("_adapt")
        if not ad:
            return fallback
        stats = ad.get("stats")
        cur = int(ad.get("threads", fallback))
        if not stats or len(stats) < max(4, _LSP_ADAPT_WINDOW // 3):
            return max(_LSP_BURST_MIN, min(_LSP_BURST_MAX, cur))
        n = len(stats)
        thr_ratio = sum(x[1] for x in stats) / n
        avg_speed = sum(x[0] for x in stats) / n
        new = cur
        if thr_ratio > 0.20:
            new = int(cur * 0.6)
        elif thr_ratio < 0.03 and avg_speed > 65536:
            new = int(cur * 1.5)
        new = max(_LSP_BURST_MIN, min(_LSP_BURST_MAX, new))
        cur = int(round(cur * 0.6 + new * 0.4))
        cur = max(_LSP_BURST_MIN, min(_LSP_BURST_MAX, cur))
        ad["threads"] = cur
        return cur

    # ---------- 封装头解析（moov/mdat / MKV） ----------
    @staticmethod
    def _parse_head_layout(head, url, ctype):
        faststart, moov_end, head_end = False, 0, 0
        if not head:
            return faststart, moov_end, head_end
        if ctype in ("video/mp4", "video/quicktime"):
            pos, moov_pos, mdat_pos = 0, -1, -1
            n = len(head)
            while pos + 8 <= n:
                size = int.from_bytes(head[pos:pos + 4], "big")
                typ = head[pos + 4:pos + 8]
                hdr = 8
                if size == 1 and pos + 16 <= n:
                    size = int.from_bytes(head[pos + 8:pos + 16], "big")
                    hdr = 16
                if size == 0:
                    break
                if size < hdr or pos + size > n + 4096:
                    break
                if typ == b"moov" and moov_pos < 0:
                    moov_pos, moov_end = pos, pos + size
                elif typ == b"mdat" and mdat_pos < 0:
                    mdat_pos = pos
                    break
                pos += size
            if moov_pos >= 0 and (mdat_pos < 0 or moov_pos < mdat_pos):
                faststart = True
                head_end = moov_end
            elif mdat_pos >= 0:
                head_end = mdat_pos
        elif ctype == "video/x-matroska":
            head_end = min(len(head), 65536)
        return faststart, moov_end, head_end

    def _fetch_range(self, it, start, end):
        return self._fetch_block(it, start, end)

    def _pump(self, it, wfile, start, end):
        total = end - start + 1
        if total <= 0:
            return
        B = _LSP_BLOCK
        base_w = max(1, min(int(it.get("threads") or _MT.get("thread") or 16), _LSP_BURST_MAX))
        W = max(1, min(self._adapt_threads(it, base_w), _LSP_BURST_MAX))
        head = max(B, min(total, _LSP_SEEK_HEAD))
        if start == 0:
            hint = int(it.get("head_end") or 0)
            if hint > 0:
                head = max(B, min(head, hint + B))
        hedge_after = _LSP_HEDGE_AFTER
        max_rescue = _LSP_MAX_RESCUE

        with self._lock:
            gen = int(it.get("_pump_gen", 0)) + 1
            it["_pump_gen"] = gen
        stop_evt = self._th.Event()

        def alive():
            return not stop_evt.is_set() and int(it.get("_pump_gen", 0)) == gen

        # 阶段 1：首屏单连接一次大 Range 拉取（只 1 次 TTFB，立即起播）。
        head_end = min(end, start + head - 1)
        try:
            data = self._fetch_block(it, start, head_end) or b""
        except Exception:
            data = b""
        if not data or not alive():
            return
        try:
            wfile.write(data)
            wfile.flush()
        except Exception:
            stop_evt.set()
            return
        cur = start + len(data)
        if cur > end or not alive():
            stop_evt.set()
            return

        # 阶段 2：剩余部分 W 线程并发填缓冲（hedge/rescue + 预读窗口）。
        nblocks = (end - cur + 1 + B - 1) // B
        if nblocks <= 0:
            return
        prefetch = W * 8
        cond = self._th.Condition()
        ready = {}
        active = {}
        state = {"next": 0, "claim": 0, "stop": False, "rescues": 0}

        def claim_task():
            now = time.monotonic()
            if not alive():
                return None
            if state["claim"] < nblocks and state["claim"] < state["next"] + prefetch:
                idx = state["claim"]
                state["claim"] += 1
                active[idx] = {"running": 1, "started": now, "retried": False}
                return idx, False
            if state["rescues"] < max_rescue:
                candidates = [idx for idx, meta in active.items()
                              if idx >= state["next"] and idx not in ready
                              and not meta["retried"] and now - meta["started"] >= hedge_after]
                if candidates:
                    idx = min(candidates)
                    meta = active[idx]
                    meta["retried"] = True
                    meta["running"] += 1
                    state["rescues"] += 1
                    return idx, True
            return None

        def worker():
            try:
                while alive():
                    task = None
                    with cond:
                        while alive() and not state["stop"]:
                            task = claim_task()
                            if task is not None:
                                break
                            if state["claim"] >= nblocks and not active:
                                return
                            cond.wait(0.2)
                        if not alive() or state["stop"] or task is None:
                            return
                    idx, rescued = task
                    s = cur + idx * B
                    e = min(end, s + B - 1)
                    data = self._fetch_block(it, s, e) or b""
                    with cond:
                        if rescued:
                            state["rescues"] = max(0, state["rescues"] - 1)
                        meta = active.get(idx)
                        if meta is not None:
                            meta["running"] = max(0, meta["running"] - 1)
                        if alive() and not state["stop"] and idx not in ready:
                            if data:
                                ready[idx] = data
                                active.pop(idx, None)
                            elif meta is not None and meta["running"] <= 0:
                                ready[idx] = b""
                                active.pop(idx, None)
                        cond.notify_all()
            except Exception:
                pass

        for _ in range(min(W, nblocks)):
            self._th.Thread(target=worker, daemon=True).start()
        try:
            while alive():
                with cond:
                    while alive() and (state["next"] < nblocks and state["next"] not in ready and not state["stop"]):
                        cond.wait(0.3)
                    if not alive() or state["stop"] or state["next"] >= nblocks:
                        break
                    idx = state["next"]
                    data = ready.pop(idx)
                    state["next"] = idx + 1
                    cond.notify_all()
                if not data:
                    break
                wfile.write(data)
                wfile.flush()
        except Exception:
            pass
        finally:
            stop_evt.set()
            with cond:
                state["stop"] = True
                cond.notify_all()

    # ---------- 请求处理 ----------
    def _handle(self, handler):
        try:
            path = handler.path.split("?")[0].strip("/")
            parts = path.split("/")
            if len(parts) != 2 or parts[0] not in ("s", "probe"):
                handler.send_response(404)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            mode, sid = parts
            with self._lock:
                it = self._items.get(sid)
            if not it:
                handler.send_response(404)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            if mode == "probe":
                body = self._fetch_range(it, 0, _LSP_PROBE_BYTES - 1) or b""
                handler.send_response(200 if body else 502)
                handler.send_header("Content-Type", "application/octet-stream")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                if body and handler.command != "HEAD":
                    handler.wfile.write(body)
                return
            self._sniff(it)
            total = self._total_size(it) - int(it.get("shift") or 0)
            if total <= 0:
                handler.send_response(502)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            start, end = self._parse_range(handler.headers.get("Range"), total)
            length = end - start + 1
            has_range = bool(handler.headers.get("Range"))
            handler.send_response(206 if has_range else 200)
            handler.send_header("Content-Type", it.get("ctype") or self._ext_mime(it.get("url") or ""))
            handler.send_header("Accept-Ranges", "bytes")
            handler.send_header("Content-Length", str(length))
            if has_range:
                handler.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
            handler.end_headers()
            if handler.command == "HEAD":
                return
            self._pump(it, handler.wfile, start, end)
        except Exception:
            try:
                handler.send_response(500)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
            except Exception:
                pass



def _unquote_proxy_value(s):
    """代理参数解码：只在 scheme 仍被编码时解一次，避免破坏 OSS 签名里的 %2F/%3D。

    OSS 签名直链的 Signature 参数含 %2F / %3D 这类必须保留的百分号编码。
    HTTP 框架解析 query 时已 unquote 过一次，若这里再解一次会把 %2F 变成 /、
    %3D 变成 =，OSS 校验签名失败返回 403 XML，播放器读到 XML 头即报
    Container Unsupported。scheme 已是明文 http(s):// 说明框架解过，绝不再解。
    """
    if not s or "%" not in s:
        return s
    low = s.lower()
    if low.startswith("http://") or low.startswith("https://"):
        return s
    if low.startswith("http%3a") or low.startswith("https%3a"):
        try:
            return urllib.parse.unquote(s)
        except Exception:
            return s
    return s



def mt_proxy_handle(params):
    """本地代理统一入口，返回 [status, content_type, bytes, resp_headers, 0]。"""
    if params is None:
        params = {}
    if isinstance(params, str):
        s = params
        st = s.strip()
        if st.startswith("{") and st.endswith("}"):
            parsed = jloads(st, None)
            if isinstance(parsed, dict):
                params = parsed
                s = None
            else:
                s = None
        # 非 JSON 字符串：s 保持原样，继续按 query 解析
        if s is not None:
            if "?" in s:
                s = s.split("?", 1)[1]
            qp = {}
            for kv in s.split("&"):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    try:
                        qp[urllib.parse.unquote(k)] = urllib.parse.unquote(v)
                    except Exception:
                        qp[k] = v
            params = qp
    if not isinstance(params, dict):
        return [400, "text/plain", b"bad params", {}, 0]
    url = params.get("url") or ""
    # 关键修复(45GB Container Unsupported)：build_mt_url 用 quote 编码 url，
    # OSS 签名含 %2F/%3D。框架解析 query 已 unquote 一次，若这里再无条件解一次，
    # 签名被破坏→OSS 返回 403 XML→播放器读到 XML 头报 Container Unsupported。
    # _unquote_proxy_value 只在 scheme 仍被编码时才解一次，避免双重解码。
    url = _unquote_proxy_value(url)
    if not url:
        return [400, "text/plain", b"missing url", {}, 0]
    def _parse_header(hv):
        """幂等解析 header：先当 JSON 原文解，失败才 unquote 一次，避免双重解码。"""
        if isinstance(hv, dict):
            return hv
        if isinstance(hv, str):
            d = jloads(hv, None)
            if isinstance(d, dict):
                return d
            if "%" in hv:
                try:
                    d = jloads(urllib.parse.unquote(hv), None)
                    if isinstance(d, dict):
                        return d
                except Exception:
                    pass
        return {}

    hdr = _parse_header(params.get("header") or params.get("headers") or {})
    rng = (params.get("Range") or params.get("range") or params.get("RANGE") or "")
    if not rng:
        # 关键修复(45GB 起播)：OK影视内核可能把播放器的 Range 头合并进 header（单数，
        # 与 build_mt_url 输出一致）或 headers（复数），两处都要找。只查 headers 会漏掉
        # Range → req_range 恒为空 → 每次都限块返回开头几 MB → 播放器当成整个 45GB
        # 文件 → 时长00:00、0KB/s 转圈。
        for _hk in ("header", "headers"):
            hh = _parse_header(params.get(_hk))
            rng = (hh.get("Range") or hh.get("range") or hh.get("RANGE") or "")
            if rng:
                break
    try:
        thread = int(params.get("thread") or _MT["thread"])
        chunk = int(params.get("chunk") or _MT["chunk"])
    except Exception:
        thread, chunk = _MT["thread"], _MT["chunk"]
    try:
        # 默认流式（对齐 jar）：返回 java.io.InputStream，框架补丁透传 → 边下边播。
        # 无需任何配置开关；拿不到 Java 流（非 Chaquopy/出错）自动降级整块返回。
        # 先用轻量探测拿 total（命中缓存几乎零成本）
        total = 0
        hit = _PROBE_CACHE.get(url)
        now = time.time()
        if hit and now - hit[0] < _PROBE_TTL:
            total = hit[1]
        if total <= 0:
            try:
                pr = http_stream(url, headers=dict(hdr, Range="bytes=0-0"),
                                 max_bytes=1, timeout=_MT["timeout"])
                m = re.search(r"/\s*(\d+)", (pr.headers or {}).get("content-range") or "")
                if pr.code == 206 and m:
                    total = int(m.group(1))
                else:
                    cl = (pr.headers or {}).get("content-length") or ""
                    if cl.isdigit():
                        total = int(cl)
                if total > 0:
                    _PROBE_CACHE[url] = (now, total, True, "video/x-matroska")
            except Exception:
                pass
        if total > 0:
            jstream = _java_piped_stream(
                url, hdr, rng or None, total, thread, chunk, _MT["timeout"])
            if jstream is not None:
                # 流式不限块：Content-Range 声明播放器请求的真实完整范围，
                # 管道会一路供到 end（或播放器主动断开），不因限块中途关闭。
                st, en = _parse_range(rng or None, total)
                # 对齐 jar(C0216f.e)：带 Range → 206；不带 Range → 200(内部按 0- 推到末尾)。
                # Content-Range 必须与管道实际供数终点 en 严格一致，不能擅自声明到文件末尾：
                # 否则声明长度 > 实际字节数 → 内核读不到宣称的数据 → 判定流损坏 → 从头重载。
                status = 206 if rng else 200
                sh = {"Accept-Ranges": "bytes",
                      "Content-Type": "application/octet-stream",
                      "Cache-Control": "no-store"}
                if rng:
                    sh["Content-Range"] = "bytes %d-%d/%d" % (st, en, total)
                log("stream mode: java InputStream piped (status=%d, %d-%d/%d)" %
                    (status, st, en, total))
                return [status, "application/octet-stream", jstream, sh, 0]
        status, ctype, body, rheaders = mt_fetch(
            url, hdr, thread=thread, chunk=chunk, req_range=rng or None)
        if not isinstance(body, bytes):
            body = str(body).encode("utf-8", "ignore")
        return [status, ctype, body, rheaders, 0]
    except Exception as e:
        log("mt_proxy fail, 降级直出", str(e)[:160])
        # 多线程失败时 302 回退原始直链：能播（单线程）总比一直转圈强。
        # 去掉播放器可能带上的 Range，让播放器从头按自己的方式请求。
        try:
            loc = re.sub(r"^(bytes=)?[\d]*-[\d]*$", "", (rng or "")).strip()
            return [302, "", b"", {"Location": url}, 0]
        except Exception:
            return [502, "text/plain", ("proxy error: %s" % e).encode("utf-8"), {}, 0]


# =====================================================================
# 夸克网盘驱动
# =====================================================================

QUARK_HOST = "https://pan.quark.cn/"
QUARK_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
# 夸克桌面客户端 UA：与 CWP 原版 jar 完全一致（w.g() 里硬编码）。
# 夸克按 UA 决定码率档位：普通浏览器 UA 只给 480p；quark-cloud-drive 客户端 UA
# 才返回完整 4k/2k/超清 m3u8 与原文件直链。
UA_DL = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) quark-cloud-drive/2.5.20 Chrome/100.0.4896.160 "
         "Electron/18.3.5.4-b478491100 Safari/537.36 Channel/pckk_other_ch")
CACHE_FOLDER = "ftv-cache"
_QK_KEEP_CK = {"__puus", "_UP_A4A_11_", "__uid", "__kp", "__pus", "tfstk"}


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
        if k in _QK_KEEP_CK or v:
            out[k] = v
    return "; ".join("%s=%s" % (k, v) for k, v in out.items())


def qk_parse_share(url):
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
        return {"User-Agent": QUARK_UA, "Cookie": self.get_cookie(), "Referer": QUARK_HOST}

    def check(self):
        if not self.get_cookie():
            return (False, "未配置或已失效")
        r = http("https://drive-pc.quark.cn/1/clouddrive/member?pr=ucpro&fr=pc&uc_param_str="
                 "&fetch_subscribe=true&_ch=home&fetch_identity=true", headers=self.headers())
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            return (False, "Cookie 已失效(401)")
        return (True, "有效")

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
                elif is_video_or_music(it.get("file_name") or "", it.get("size") or 0):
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
        h = self.headers()
        h["User-Agent"] = UA_DL
        r = http("https://drive-pc.quark.cn/1/clouddrive/file/v2/play?pr=ucpro&fr=pc&uc_param_str=",
                 method="POST", headers=h,
                 data={"fid": fid, "resolutions": "normal,low,high,super,2k,4k",
                       "supports": "fmp4,m3u8"})
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            raise RuntimeError("夸克网盘 Cookie 已失效(401)，请重新登录")
        data = d.get("data") or {}
        vl = data.get("video_list") or []
        for v in vl:
            v["file_name"] = data.get("file_name")
        return vl

    def best_url(self, fid, resolution="4k"):
        vl = self.play_urls(fid)
        if not vl:
            raise RuntimeError("夸克获取播放链接失败")
        order = ["4k", "2k", "super", "high", "normal", "low"]
        if resolution in order:
            order.remove(resolution)
            order.insert(0, resolution)
        for want in order:
            for v in vl:
                if v.get("accessable") is False:
                    continue
                if v.get("resolution") == want and (v.get("video_info") or {}).get("url"):
                    return v["video_info"]["url"]
        for v in vl:
            if v.get("accessable") is not False and (v.get("video_info") or {}).get("url"):
                return v["video_info"]["url"]
        raise RuntimeError("夸克直链为空")

    def acquire_dl_token(self):
        """从夸克会话接口换下载凭证 token（对应 CWP 原版 w.n()）。"""
        ts = int(time.time() * 1000)
        body = {"conversation_id": "300000%d" % ts,
                "conversation_type": 3,
                "msg_id": "%d000" % ts}
        h = {"User-Agent": UA_DL, "Referer": "https://pan.quark.cn/",
             "Content-Type": "application/json", "Cookie": self.get_cookie()}
        r = http("https://drive-social-api.quark.cn/1/clouddrive/chat/conv/file/"
                 "acquire_dl_token?pr=ucpro&fr=pc&sys=darwin&ve=3.19",
                 method="POST", headers=h, data=body)
        d = r.json({}) or {}
        if d.get("status") == 200 and d.get("code") == 0:
            return ((d.get("data") or {}).get("token") or "")
        return ""

    def download_url_direct(self, fid, share_fid_token, share_id, stoken):
        """无限直链：不转存，直接用 file/download 拿下载直链（对应 w.hh()）。"""
        body = {"fids": [fid], "fids_token": [share_fid_token],
                "pwd_id": share_id, "stoken": stoken or "",
                "speedup_session": ""}
        tk = self.acquire_dl_token()
        if tk:
            body["token"] = tk
        h = self.headers()
        h["User-Agent"] = UA_DL
        r = http("https://drive-pc.quark.cn/1/clouddrive/file/download?pr=ucpro&fr=pc",
                 method="POST", headers=h, data=body)
        d = r.json({}) or {}
        if d.get("status") == 401 or d.get("code") == 401:
            raise RuntimeError("夸克网盘 Cookie 已失效(401)，请重新登录")
        data = d.get("data") or []
        if isinstance(data, dict):
            data = [data]
        for it in data:
            u = it.get("download_url") or ""
            if u:
                return u
        return ""

    def refresh_share_token(self, fid, share_id, stoken, pdir_fid=""):
        """刷新一次性 share_fid_token。

        夸克的 share_fid_token 是一次性的：详情页解析时拿到的 token 等到用户真正点播放
        时往往已失效（file/download 返回 403「token校验异常」），尤其 mp3 伪装防和谐资源
        只能走无限直链、无法靠 play_urls 兜底。播放前重新列一次目录、取当前有效 token。
        """
        if not (fid and share_id and stoken):
            return ""
        try:
            for pf in dict.fromkeys([pdir_fid or "0", "0"]):
                d = self.share_detail(share_id, stoken, pf)
                if d.get("status") != 200 or d.get("code") != 0:
                    continue
                for it in ((d.get("data") or {}).get("list") or []):
                    if it.get("fid") == fid:
                        return it.get("share_fid_token") or ""
        except Exception as e:
            log("夸克刷新share_fid_token失败", str(e)[:120])
        return ""

    def play_from_info(self, info, resolution=None):
        if isinstance(info, str):
            info = jloads(info, {}) or {}
        res = resolution or info.get("res") or "4k"
        mode = info.get("mode") or ""
        if "无限" in mode:
            fid = info.get("fid")
            sid = info.get("shareId")
            st = info.get("stoken")
            def _qk_refresh(_fid=fid, _sid=sid, _st=st,
                            _pf=info.get("pdir_fid") or ""):
                # 直链过期(401/403/410/412)时本地代理调它重取新直链：先刷
                # 一次性 share_fid_token，再调 file/download；失败回 ("", {})。
                try:
                    _tok = self.refresh_share_token(_fid, _sid, _st, _pf) or info.get("share_fid_token", "")
                    if not _tok:
                        return ("", {})
                    _u = self.download_url_direct(_fid, _tok, _sid, _st)
                    if not _u:
                        return ("", {})
                    _h = self.headers()
                    _h["User-Agent"] = UA_DL
                    return (_u, _play_header(_u, _h))
                except Exception as _e:
                    log("夸克刷新直链失败", str(_e)[:120])
                    return ("", {})
            # token 候选：优先播放前实时刷新的一次性 token，其次详情页缓存的旧 token
            fresh_tok = self.refresh_share_token(fid, sid, st, info.get("pdir_fid") or "")
            toks = list(dict.fromkeys([t for t in (fresh_tok, info.get("share_fid_token", "")) if t]))
            for tok in toks:
                try:
                    u = self.download_url_direct(fid, tok, sid, st)
                    if u:
                        h = self.headers()
                        h["User-Agent"] = UA_DL
                        # 默认多线程（对齐 jar 解决卡顿）；保留 Cookie 供签名直链鉴权
                        if not _should_direct(u, info):
                            ph = _play_header(u, h)
                            pu = build_mt_url(u, ph, info.get("thread"), info.get("chunk"),
                                              refresh=_qk_refresh)
                            return jdumps({"parse": 0, "url": pu, "header": ph})
                        return jdumps({"parse": 0, "url": u, "header": h})
                except Exception as e:
                    log("夸克无限直链失败(token=%s...)" % tok[:8], str(e)[:120])
            log("夸克无限直链全部失败，回退转存")
        folder = self.create_folder(CACHE_FOLDER)
        new_fid = self.save(info.get("fid"), info.get("share_fid_token", ""),
                            info.get("pdir_fid") or "0", info.get("shareId"),
                            info.get("stoken"), folder)
        url = self.best_url(new_fid, res)
        h = self.headers()
        h["User-Agent"] = UA_DL
        if not _should_direct(url, info):
            def _qk_save_refresh(_fid=new_fid, _res=res):
                # 转存后的 fid 稳定，只需重调 file/v2/play 拿新直链。
                try:
                    _u = self.best_url(_fid, _res)
                    if not _u:
                        return ("", {})
                    _h = self.headers()
                    _h["User-Agent"] = UA_DL
                    return (_u, _play_header(_u, _h))
                except Exception as _e:
                    log("夸克刷新转存直链失败", str(_e)[:120])
                    return ("", {})
            ph = _play_header(url, h)
            pu = build_mt_url(url, ph, info.get("thread"), info.get("chunk"),
                              refresh=_qk_save_refresh)
            return jdumps({"parse": 0, "url": pu, "header": ph})
        return jdumps({"parse": 0, "url": url, "header": h})


_Q = None


def quark_get(cookie=None):
    global _Q
    if _Q is None:
        _Q = Quark(cookie or "")
    elif cookie:
        _Q.set_cookie(cookie)
    return _Q


def quark_detail_from_links(links, custom=None, resolution_list=None):
    q = quark_get()
    if isinstance(links, str):
        links = [links]
    play_from, play_url = [], []
    vod_name, content = "", ""
    for i, link in enumerate(links):
        try:
            movie, videos = q.scan_share(link)
        except Exception as e:
            log("夸克链接失败", link[:60], e)
            continue
        if not videos:
            continue
        if not vod_name:
            vod_name = movie or "夸克视频"
        content += link + "\n"
        vids = dedup_videos(sort_video_list(videos))
        resolutions = resolution_list or (list(Quark.RES_NAME.keys()) if q.ENABLE_ALL_RESOLUTIONS else ["4k"])
        urls = []
        for v in vids:
            obj = {"pan": "quark", "fid": v["fid"], "share_fid_token": v["share_fid_token"],
                   "pdir_fid": v["pdir_fid"], "shareId": v["shareId"], "stoken": v["stoken"],
                   "mode": "无限"}
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        if urls:
            prefix = ("夸克#%d" % (i + 1)) if len(links) > 1 else "夸克"
            play_from.append("%s-无限" % prefix)
            play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("夸克：没有解析出可播放的视频（链接失效 / 需要提取码）")
    return {"vod_name": vod_name or "夸克视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}


# =====================================================================
# UC 网盘驱动
# =====================================================================
UC_API = "https://pc-api.uc.cn/1/clouddrive/"
UC_PR = "pr=UCBrowser&fr=pc&sys=darwin&ve=1.8.6"
UC_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
         "uc-cloud-drive/2.5.20 Chrome/100.0.4896.160 Electron/18.3.5.4-b478491100 "
         "Safari/537.36 Channel/pckk_other_ch")
UC_UA_PLAY = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "uc-cloud-drive/1.8.5 Chrome/100.0.4896.160 Electron/18.3.5.16-b62cf9c50d "
              "Safari/537.36 Channel/ucpan_other_ch")
UC_SAVE_DIR_NAME = "ok影视"
_UC_KEEP = ("__puus", "_UP_A4A_11_", "__uid", "__kp", "__pus", "tfstk")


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
        if k in _UC_KEEP or v:
            out[k] = v
    return "; ".join("%s=%s" % (k, v) for k, v in out.items())


def uc_parse_share(url):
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
        keep = [x.strip() for x in ck.split(";") if any(k in x for k in _UC_KEEP)]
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
            time.sleep(0.15)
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
            time.sleep(0.15)
        return {}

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
                # 关键修复：UC 的 stoken 常含 + / = 等字符，直接拼进 query 会被
                # 当成特殊字符（+ 变空格）导致服务端报「非法 token」→ 目录列表空
                # → detail 解析不出任何视频（表现为「暂无线路数据」）。必须 URL 编码。
                path = ("share/sharepage/detail?pr=UCBrowser&fr=pc&pwd_id=%s&stoken=%s"
                        "&pdir_fid=%s&force=0&_page=%d&_size=100&_sort=file_type:asc,file_name:asc"
                        % (sid, urllib.parse.quote(stoken, safe=""), fid, page))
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
                              "header": {"User-Agent": UC_UA, "Referer": dl + "\\ ",
                                         "Accept-Encoding": "identity"}})
                self._nolongin_cache[key] = (time.time() + 60, res)
                return res
        return None

    def list_files(self, pdir_fid="0", page=1, size=200):
        d = self._api("file/sort?%s&uc_param_str=&pdir_fid=%s&_page=%s&_size=%s"
                      "&_fetch_total=1&_fetch_sub_dirs=0&_sort=file_type:asc,file_name:asc"
                      % (UC_PR, pdir_fid, page, size), None, "get")
        return (d.get("data") or {}).get("list") or []

    def _ensure_save_dir(self):
        if self._save_dir:
            return self._save_dir
        for it in self.list_files("0"):
            if it.get("file_name") == UC_SAVE_DIR_NAME:
                self._save_dir = it.get("fid")
                self._api("file/delete?%s&pdir_fid=%s&_page=1&_size=200" % (UC_PR, self._save_dir),
                          {"action_type": 2, "filelist": [self._save_dir], "exclude_fids": []})
                self._save_dir = None
                break
        d = self._api("file?%s" % UC_PR, {"pdir_fid": "0", "file_name": UC_SAVE_DIR_NAME,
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
            time.sleep(0.4)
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
        vids = dedup_videos(sort_video_list(videos))
        urls = []
        for v in vids:
            obj = {"pan": "uc", "fid": v["fid"], "shareId": v["shareId"], "stoken": v["stoken"],
                   "share_fid_token": v["share_fid_token"]}
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        prefix = "UC#%d" % (i + 1) if len(links) > 1 else "UC"
        play_from.append("%s-无限" % prefix)
        play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("UC：没解析出可播放的视频")
    return {"vod_name": name or "UC网盘视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}


# =====================================================================
# 百度网盘驱动（CWP 原版「百度无限」链路的 py 复现：share/list 签名直取，不转存）
# =====================================================================
UA_BD = ("netdisk;13.37.3;24031PN0DC;android-android;12;JSbridge4.4.0;"
         "jointBridge;1.1.0;")
BD_CHANNEL = "android_12_24031PN0DC_bd-netdisk_1026962m"
_SALT_A = "ebrcUYiuxaZv2XGu7KIYKxUrqfnOfpDF"
_SALT_B = "73CED981D0F186D12BC18CAE1684FFD5|VSRCQTF6W"
_SALT_C = "73CED981D0F186D12BC18CAE1684FFD5|VSRCQTF6W13.37.3ae5821440fab5e1a61a025f014bd8972"


def _sha1(s):
    return hashlib.sha1((s or "").encode("utf-8")).hexdigest()


def _rand(n):
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "".join(random.choice(chars) for _ in range(n))


def _userid(cookie):
    m = re.search(r"BDUSS=([^;]+)", cookie or "")
    return m.group(1) if m else ""


def bd_parse_share(url):
    """解析 pan.baidu.com/s/1XXX?pwd=xxxx，返回 (surl, pwd)。surl 去掉前导 1。"""
    if not isinstance(url, str):
        return None
    m = re.search(r"/s/1([^?&#/\s]+)", url)
    if not m:
        m = re.search(r"share/init\?surl=1([^&\s]+)", url)
    if not m:
        return None
    surl = urllib.parse.unquote(m.group(1))
    pwd = ""
    m2 = re.search(r"[?&]pwd=([^&#\s]+)", url)
    if m2:
        pwd = urllib.parse.unquote(m2.group(1))
    return (surl, pwd)


def is_baidu_link(url):
    return isinstance(url, str) and bool(re.search(r"pan\.baidu\.com/(s/1|share/init)", url))


class Baidu(object):
    def __init__(self, cookie=""):
        self._cookie = ""
        self._bdclnd = ""
        self._shareid = ""
        self._uk = ""
        self._sekey = ""
        self._fid_map = {}
        self._get_dlink_err = ""
        if cookie:
            self.set_cookie(cookie)

    def set_cookie(self, ck):
        raw = (ck or "").strip()
        # 支持 jar 配置中心的账号 JSON：{"userId":"...","cookie":"BDUSS=...;STOKEN=...",...}
        # 自动提取 cookie 与 userId，严格对齐 jar 的配置读取方式。
        if raw.startswith("{"):
            try:
                obj = jloads(raw, None) or {}
                if isinstance(obj, dict):
                    c = obj.get("cookie") or obj.get("ck") or ""
                    if c:
                        raw = c
                    uid = obj.get("userId") or obj.get("userid") or obj.get("uk") or ""
                    if uid:
                        self._account_userid = str(uid).strip()
                        kv_set("baidu_userid", self._account_userid)
                        log("百度 userId(账号JSON)", self._account_userid)
            except Exception:
                pass
        self._cookie = raw.replace("\r", "").replace("\n", "").strip()
        kv_set("baiducookie", self._cookie)
        log("百度 cookie 长度", len(self._cookie))

    def get_cookie(self):
        if not self._cookie:
            self._cookie = kv_get("baiducookie", "")
        return self._cookie

    def headers(self, extra=None):
        h = {"User-Agent": UA_BD, "Accept": "application/json, text/plain, */*",
             "Cookie": self.get_cookie(), "Referer": "https://pan.baidu.com/",
             "Origin": "https://pan.baidu.com",
             "Content-Type": "application/x-www-form-urlencoded"}
        if extra:
            h.update(extra)
        return h

    def _plain_headers(self):
        return {"User-Agent": UA_BD, "Cookie": self.get_cookie(),
                "Referer": "https://pan.baidu.com", "Origin": "https://pan.baidu.com"}

    def verify_pwd(self, surl, pwd):
        if not pwd:
            return ""
        url = ("https://pan.baidu.com/share/verify?t=%d&surl=%s"
               "&channel=chunlei&web=1&app_id=250528&bdstoken="
               % (int(time.time() * 1000), surl))
        h = self.headers({"Content-Type": "application/x-www-form-urlencoded"})
        r = http(url, method="POST", headers=h,
                 body=urllib.parse.urlencode({"pwd": pwd}))
        d = r.json({}) or {}
        if d.get("errno") == 0:
            return d.get("randsk") or ""
        return ""

    def share_list(self, surl, bdclnd=""):
        h = self.headers({"Cookie": (self.get_cookie() + "; BDCLND=" + bdclnd).strip("; ")})
        url = ("https://pan.baidu.com/share/list?web=5&app_id=250528&desc=1"
               "&showempty=0&page=1&num=100&order=name&shorturl=%s&root=1"
               "&view_mode=1&channel=chunlei&web=1&bdstoken=" % surl)
        d = http(url, headers=h).json({}) or {}
        if d.get("errno") not in (0, None):
            return ("", "", [])
        items = d.get("list") or []
        shareid = str(d.get("share_id") or (items[0].get("share_id", "") if items else "") or "")
        uk = str(d.get("uk") or (items[0].get("uk", "") if items else "") or "")
        return (shareid, uk, items)

    def walk_list(self, shareid, uk, sekey, path="/"):
        h = self.headers({"Cookie": (self.get_cookie() + "; BDCLND=" + sekey).strip("; ")})
        url = ("https://pan.baidu.com/share/list?shareid=%s&uk=%s&sekey=%s"
               "&order=name&desc=1&showempty=0&view_mode=1&web=1&page=1&num=1000"
               "&dir=%s&channel=chunlei&web=1&app_id=250528&bdstoken="
               % (shareid, uk, urllib.parse.quote(sekey or ""), urllib.parse.quote(path)))
        d = http(url, headers=h).json({}) or {}
        return d.get("list") or []

    def get_dlink(self, fid, shareid, uk, sekey):
        """CWP jar「百度无限」链路 getVideoUrl：share/list 签名直取 dlink，不转存、不删副本。"""
        self._get_dlink_err = ""
        try:
            ck = self.get_cookie()
            bduss = _userid(ck)
            # 对齐 jar: l()=r('userId') 是账号 userId，拿不到为空串；
            # 绝不能用 BDUSS 兜底（BDUSS 当 userId 会让签名必错、share/list 无 dlink）。
            uid = self._get_userid() or ""
            t = str(int(time.time() * 1000))
            rand = _sha1(_sha1(bduss) + uid + _SALT_A + t + _SALT_C)
            devuid = urllib.parse.quote(_SALT_B, safe="")
            url = ("https://pan.baidu.com/share/list?shareid=%s&uk=%s&fid=%s&sekey=%s"
                   "&origin=dlna&devuid=%s&clienttype=1&channel=%s"
                   "&version=13.37.3&time=%s&rand=%s"
                   % (shareid, uk, fid, sekey or "",
                      devuid, BD_CHANNEL, t, rand))
            h = self._plain_headers()
            d = http(url, headers=h).json({}) or {}
            lst = d.get("list") or []
            dlink = (lst[0].get("dlink") if lst else "") or ""
            if not dlink:
                self._get_dlink_err = "百度 share/list 无 dlink（errno=%s,%s）" % (d.get("errno"), d.get("err_msg") or d.get("show_msg") or "")
                log("百度 share/list 失败", "errno=%s" % d.get("errno"), "uid=%s" % uid, "fid=%s" % fid)
                return ""
            return self._resolve_dlink(dlink)
        except Exception as e:
            log("百度 get_dlink 失败", str(e)[:120])
            self._get_dlink_err = str(e)[:120]
            return ""

    def _resolve_dlink(self, dlink, sekey=""):
        try:
            h = self._plain_headers()
            r = http(dlink, headers=h, raw=True, retry=0, allow_redirects=False)
            loc = r.headers.get("location") or r.headers.get("Location") or ""
            if loc.startswith("http"):
                return loc
            return dlink
        except Exception:
            return dlink

    def _get_userid(self):
        """严格对齐 jar 的 l() = r(\"userId\")：只读配置里的 userId。

        重要：jar 的 userId 来自配置中心登录结果（形如 {"userId":"6967755751",...}），
        它不是百度 uk，也不是 BDUSS。签名 rand = sha1(sha1(BDUSS)+userId+SALT_A+time+SALT_C)
        必须用这个 userId，实测填错(空串/uk)会得到 errno=8001，填对则 errno=0。
        绝不能再用 gettemplatevariable 实时抓 uk 当 userId（那是错的，正是之前播放失败的根源）。
        """
        if getattr(self, "_userid", ""):
            return self._userid
        v = kv_get("baidu_userid", "") or kv_get("baiduUserId", "") or kv_get("userId", "")
        if v:
            self._userid = str(v).strip()
            return self._userid
        # 兜底：尝试从 Cookie 所在账号 JSON 里已缓存的 userId（set_cookie 时解析）
        acc = getattr(self, "_account_userid", "")
        if acc:
            self._userid = acc
            return self._userid
        return ""

    def scan_share(self, share_url, max_depth=3):
        info = bd_parse_share(share_url)
        if not info:
            raise RuntimeError("不是有效的百度分享链接（需要 pan.baidu.com/s/1xxx 格式）")
        surl, pwd = info
        if not self.get_cookie():
            raise RuntimeError("未配置百度 Cookie（BDUSS），请在配置 ext 的 baiduck 里填")
        sekey = self.verify_pwd(surl, pwd) if pwd else ""
        shareid, uk, root_items = self.share_list(surl, sekey)
        if not shareid or not uk:
            shareid, uk, root_items = self.share_list(surl, "")
        if not shareid or not uk:
            raise RuntimeError("百度分享解析失败（链接失效/提取码错误/账号被风控需验证）")
        self._shareid, self._uk, self._sekey = shareid, uk, sekey
        videos = []
        queue = [("/", 0)]
        seen = set()
        while queue and len(seen) < 500:
            path, depth = queue.pop(0)
            if path in seen:
                continue
            seen.add(path)
            items = root_items if path == "/" and not seen.__len__() > 1 else self.walk_list(shareid, uk, sekey, path)
            for it in items:
                is_dir = it.get("isdir") in (1, "1", True)
                if is_dir:
                    if depth < max_depth:
                        queue.append((it.get("path") or path, depth + 1))
                else:
                    fname = it.get("filename") or ""
                    if not fname:
                        p = it.get("path") or ""
                        fname = p.rsplit("/", 1)[-1] if p else ""
                    if not is_video_or_music(fname):
                        continue
                    fid = str(it.get("fs_id") or it.get("fid") or "")
                    videos.append({
                        "fid": fid,
                        "file_name": fname,
                        "size": it.get("size") or 0,
                        "shareId": shareid, "uk": uk, "sekey": sekey,
                    })
                    self._fid_map[fid] = (shareid, uk, sekey)
        if not videos:
            raise RuntimeError("百度：没解析出可播放的视频（可能提取码错误或需登录）")
        return ("", videos)

    def play_from_info(self, info, resolution=None):
        if isinstance(info, str):
            info = jloads(info, {}) or {}
        fid = info.get("fid") or ""
        shareid = info.get("shareId") or self._shareid
        uk = info.get("uk") or self._uk
        sekey = info.get("sekey") if "sekey" in info else self._sekey
        url = self.get_dlink(fid, shareid, uk, sekey)
        if not url:
            reason = getattr(self, "_get_dlink_err", "") or "Cookie 失效或文件已被清理"
            raise RuntimeError("百度：%s" % reason)
        h = self._plain_headers()  # 保留百度 UA + Cookie + Referer，dlink 鉴权必需（BDUSS/STOKEN/BTOKEN）
        # 断流优化(实测)：并发 16→8、单片 512→1024，请求压力降到约 1/4；配合分片退避重试自愈
        # 走 GO 代理时对齐 jar c.c：header 用 JSON 字符串（GO 代理从 URL 参数里解析）；
        # GO 不在线（OK影视 5.1.6）直出裸 dlink 时 header 用 dict（与 UC/夸克一致，
        # 播放器按 dict 应用鉴权头；直链时传 JSON 字符串会被忽略导致 403）。
        if not _should_direct(url, info):
            def _bd_refresh(_fid=fid, _sid=shareid, _uk=uk, _sk=sekey):
                # 直链过期(401/403/410/412)时本地代理调它重调 share/list 签名取新 dlink。
                try:
                    _u = self.get_dlink(_fid, _sid, _uk, _sk)
                    if not _u:
                        return ("", {})
                    return (_u, self._plain_headers())
                except Exception as _e:
                    log("百度刷新直链失败", str(_e)[:120])
                    return ("", {})
            play_url = build_mt_url(url, h, info.get("thread") or 8,
                                    info.get("chunk") or 1024, refresh=_bd_refresh)
            # GO 在线：header 走 GO URL 参数里的 JSON 字符串（对齐 jar）；
            # 本地代理：header 已在代理侧注册，播放器侧用 dict（JSON 字符串会被忽略致 403）。
            hdr = jdumps(h) if play_url.startswith(_GO_BASE) else h
        else:
            play_url = url
            hdr = h
        return jdumps({"parse": 0, "url": play_url,
                       "format": "application/octet-stream",
                       "header": hdr})


_B = None


def baidu_get(cookie=None):
    global _B
    if _B is None:
        _B = Baidu(cookie or "")
    elif cookie:
        _B.set_cookie(cookie)
    return _B


def baidu_detail_from_links(links):
    b = baidu_get()
    if isinstance(links, str):
        links = [links]
    play_from, play_url = [], []
    name, content = "", ""
    for i, link in enumerate(links):
        try:
            title, videos = b.scan_share(link)
        except Exception as e:
            log("百度链接失败", link[:60], e)
            continue
        if not videos:
            continue
        if not name:
            name = title or "百度网盘视频"
        content += link + "\n"
        vids = dedup_videos(sort_video_list(videos))
        urls = []
        for v in vids:
            obj = {"pan": "baidu", "fid": v["fid"], "shareId": v["shareId"],
                   "uk": v["uk"], "sekey": v["sekey"]}
            urls.append("%s$%s" % (fmt_video_name(v["file_name"], v["size"]), jdumps(obj)))
        if urls:
            play_from.append("%s-无限" % ("百度#%d" % (i + 1) if len(links) > 1 else "百度"))
            play_url.append("#".join(urls))
    if not play_from:
        raise RuntimeError("百度：没解析出可播放的视频")
    return {"vod_name": name or "百度网盘视频",
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            "vod_content": content}


