# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-only
"""
镜汐液态玻璃音乐 · WebHome / 影视壳 Python 数据桥 + T3 Spider

配套文件：同目录 镜汐液态玻璃.html（液态玻璃播放界面）

设计：
  1) 标准 FongMi / OK影视 type=3 Spider 接口全部委托给同目录 mymusic音乐.py，
     保留原生壳的分类/榜单/搜索/无损取流能力（7 音源、FLAC 优先）。
  2) 实现 localProxy(param) / proxy(param)，让 homePage 的 HTML 通过
     http://127.0.0.1/proxy?do=py&siteKey=liquidglass_music_a01&action=...
     直接调用本机 Python 能力（home / category / search / detail / play / lyric），
     从而绕过 WebView 的 CORS 与各平台加密限制。
  3) 若 mymusic音乐.py 不在同目录，内置精简降级解析器（公开接口），保证可用。

config.json 示例：
{
  "key": "liquidglass_music_a01",
  "name": "🎵镜汐液态玻璃",
  "type": 3,
  "api": "./py/镜汐液态玻璃.py",
  "homePage": "./py/镜汐液态玻璃.html",
  "searchable": 1,
  "quickSearch": 1,
  "filterable": 1,
  "playerType": 1,
  "ext": {"lossless": "1", "lossless_cross": "1", "prefetch": 1}
}
"""

import base64
import importlib.util
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BRIDGE_VERSION = "1.0.0-py"
SERVICE_NAME = "liquidglass-music-bridge"
SITE_KEY = "liquidglass_music_a01"
CORE_NAME = "mymusic音乐.py"
UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def init(self, extend=""):
            pass

        def getName(self):
            return SERVICE_NAME

        def isVideoFormat(self, url):
            return False

        def manualVideoCheck(self):
            return False

        def homeContent(self, filter=False):
            return {"class": [], "list": []}

        def homeVideoContent(self):
            return {"list": []}

        def categoryContent(self, tid, pg="1", filter=False, extend=None):
            return {"list": [], "page": 1, "pagecount": 1, "limit": 30, "total": 0}

        def detailContent(self, ids=None):
            return {"list": []}

        def searchContent(self, key="", quick=False, pg="1"):
            return {"list": []}

        def playerContent(self, flag, id="", params=None, **kwargs):
            return {"parse": 1, "url": ""}

        def destroy(self):
            pass


# ============================================================================
# 加载同目录 mymusic音乐.py（核心 7 音源 / 无损 / 歌词实现）
# ============================================================================
_CORE = None
_CORE_ERR = ""
_CORE_LOCK = threading.Lock()


def _load_core():
    global _CORE, _CORE_ERR
    if _CORE is not None:
        return _CORE
    with _CORE_LOCK:
        if _CORE is not None:
            return _CORE
        here = os.path.dirname(os.path.abspath(__file__))
        candidates = [
            os.path.join(here, CORE_NAME),
            os.path.join(here, "mymusic.py"),
            os.path.join(here, "py", CORE_NAME),
        ]
        for path in candidates:
            if not os.path.isfile(path):
                continue
            try:
                spec = importlib.util.spec_from_file_location("_lg_mymusic_core", path)
                mod = importlib.util.module_from_spec(spec)
                sys.modules["_lg_mymusic_core"] = mod
                spec.loader.exec_module(mod)
                _CORE = mod
                return _CORE
            except Exception as exc:
                _CORE_ERR = "%s: %s" % (os.path.basename(path), exc)
        return None


# ============================================================================
# 精简降级实现（无 mymusic音乐.py 时也能提供榜单/搜索/歌词/取流）
# ============================================================================
def _http(url, headers=None, timeout=8):
    hdr = {"User-Agent": UA}
    if headers:
        hdr.update(headers)
    req = urllib.request.Request(url, headers=hdr)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def _json(url, headers=None, timeout=8):
    try:
        return json.loads(_http(url, headers, timeout))
    except Exception:
        return None


def _ne_track(x):
    if not isinstance(x, dict):
        return None
    ar = x.get("ar") or x.get("artists") or []
    al = x.get("al") or x.get("album") or {}
    return {
        "source": "netease", "id": str(x.get("id") or ""),
        "lyricId": str(x.get("id") or ""), "title": x.get("name") or "",
        "artist": " / ".join(str(a.get("name") or "") for a in ar if isinstance(a, dict)),
        "album": al.get("name") or "",
        "cover": str(al.get("picUrl") or "").replace("http://", "https://"),
        "duration": int((x.get("dt") or 0) / 1000),
        "pic": str(al.get("picUrl") or "").replace("http://", "https://"),
    }


def _fallback_playlist(pid, n=30):
    u = "https://music.163.com/api/v6/playlist/detail?" + urllib.parse.urlencode({"id": pid, "n": n})
    j = _json(u, {"Referer": "https://music.163.com/"})
    pl = (j or {}).get("playlist") or {}
    return [_ne_track(x) for x in (pl.get("tracks") or []) if _ne_track(x)]


def _fallback_search(kw, n=24):
    kw = (kw or "").strip()
    if not kw:
        return []
    out, seen = [], set()
    try:
        q = urllib.parse.urlencode({
            "format": "json", "keyword": kw, "page": "1", "pagesize": str(n),
            "userid": "-1", "clientver": "", "platform": "WebFilter",
            "filter": "2", "iscorrection": "1", "privilege_filter": "0",
        })
        j = _json("https://songsearch.kugou.com/song_search_v2?" + q,
                  {"Referer": "https://www.kugou.com/"})
        for x in ((j or {}).get("data") or {}).get("lists") or []:
            h = x.get("FileHash") or ""
            if not h:
                continue
            seen.add(h)
            out.append({
                "source": "kugou", "id": h, "lyricId": h,
                "title": x.get("SongName") or "", "artist": x.get("SingerName") or "",
                "album": x.get("AlbumName") or "", "cover": "",
                "pic": "", "duration": int(x.get("Duration") or 0), "hash": h,
            })
    except Exception:
        pass
    try:
        u = "https://music.163.com/api/search/get/web?" + urllib.parse.urlencode(
            {"s": kw, "type": 1, "offset": 0, "limit": n})
        j = _json(u, {"Referer": "https://music.163.com/"})
        for x in ((j or {}).get("result") or {}).get("songs") or []:
            s = _ne_track(x)
            if s:
                out.append(s)
    except Exception:
        pass
    return out


def _fallback_lyric(song):
    src = song.get("source") or ""
    key = str(song.get("lyricId") or song.get("id") or "")
    if src == "netease" and key.isdigit():
        u = "https://music.163.com/api/song/lyric?" + urllib.parse.urlencode(
            {"id": key, "lv": 1, "kv": 1, "tv": -1})
        j = _json(u, {"Referer": "https://music.163.com/"})
        return ((j or {}).get("lrc") or {}).get("lyric") or ""
    if src == "kuwo" and re.sub(r"^MUSIC_", "", key).isdigit():
        mid = re.sub(r"^MUSIC_", "", key)
        u = "https://m.kuwo.cn/newh5/singles/songinfoandlrc?" + urllib.parse.urlencode(
            {"httpsStatus": 1, "musicId": mid})
        j = _json(u, {"Referer": "https://www.kuwo.cn/"})
        arr = ((j or {}).get("data") or {}).get("lrclist") or []
        return "\n".join("[%s]%s" % (x.get("time"), x.get("lineLyric")) for x in arr)
    if src == "qq" and key:
        u = "https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg?" + urllib.parse.urlencode(
            {"songmid": key, "format": "json", "nobase64": 1})
        j = _json(u, {"Referer": "https://y.qq.com/"})
        return (j or {}).get("lyric") or ""
    return ""


def _fallback_play(song):
    src = song.get("source") or ""
    key = str(song.get("lyricId") or song.get("id") or "")
    urls = []
    if src == "kugou" and key:
        urls.append("https://mcp.nianxinxz.com/share/ceshi/kg.php?hash=" + urllib.parse.quote(key, safe=""))
    elif src == "netease" and key.isdigit():
        urls.append("https://mcp.nianxinxz.com/share/ceshi/wy.php?id=" + key)
        urls.append("https://music.163.com/song/media/outer/url?id=" + key + ".mp3")
    elif src == "qq" and key:
        urls.append("https://mcp.nianxinxz.com/share/ceshi/tx.php?id=" + urllib.parse.quote(key, safe="") + "&type=flac")
        urls.append("https://mcp.nianxinxz.com/share/ceshi/tx.php?id=" + urllib.parse.quote(key, safe="") + "&level=exhigh&type=mp3")
    for u in urls:
        try:
            body = _http(u, {"Referer": "https://music.163.com/" if "126.net" in u else "https://www.kugou.com/"}, 8)
            if "outer/url" in u and "<html" not in body:
                return u
            j = json.loads(body)
            if isinstance(j, dict) and j.get("url"):
                return j["url"]
        except Exception:
            continue
    # 跨源按歌名搜酷狗 hash 兜底（仅一次）
    title = (song.get("title") or song.get("name") or "").strip()
    if title and src != "kugou":
        arr = _fallback_search(title + " " + (song.get("artist") or ""), 3)
        for item in arr:
            h = item.get("hash") or (item.get("id") if item.get("source") == "kugou" else "")
            if not h:
                continue
            try:
                u = "https://mcp.nianxinxz.com/share/ceshi/kg.php?hash=" + urllib.parse.quote(h, safe="")
                j = _json(u, {"Referer": "https://www.kugou.com/"}, 8)
                if j and j.get("url"):
                    return j["url"]
            except Exception:
                continue
    return ""


# ============================================================================
# 统一结果扁平化 -> HTML 友好对象
# ============================================================================
def _flat(item):
    if not isinstance(item, dict):
        return {}
    s = item.get("vod") if isinstance(item.get("vod"), dict) else item
    raw = str(s.get("vod_id") or s.get("id") or "")
    token = raw
    tok = ""
    if raw.startswith("mm:"):
        try:
            pad = raw[3:] + "=" * (-len(raw[3:]) % 4)
            d = json.loads(base64.urlsafe_b64decode(pad.encode("ascii")).decode("utf-8"))
            raw = str(d.get("i") or raw)
            tok = token
            s = dict(s, source=d.get("s") or s.get("source", "netease"),
                     title=d.get("t") or s.get("title") or s.get("vod_name"),
                     artist=d.get("a") or s.get("artist") or s.get("vod_author_name"),
                     album=d.get("al") or s.get("album"),
                     cover=d.get("c") or s.get("cover") or s.get("vod_pic"),
                     lyricId=d.get("l") or s.get("lyricId"),
                     duration=d.get("d") or s.get("duration"))
        except Exception:
            pass
    else:
        tok = raw
    src = s.get("source") or "netease"
    name = s.get("title") or s.get("vod_name") or s.get("name") or ""
    artist = s.get("artist") or s.get("vod_author_name") or s.get("singer") or ""
    cover = s.get("cover") or s.get("vod_pic") or s.get("pic") or ""
    if cover.startswith("//"):
        cover = "https:" + cover
    return {
        "id": tok or raw, "rawId": raw, "source": src,
        "name": name, "singer": artist, "album": s.get("album") or "",
        "cover": cover, "duration": s.get("duration") or 0,
        "lyricId": s.get("lyricId") or s.get("lyric_id") or raw,
    }


def _json_resp(payload, status=200):
    return [
        status,
        "application/json; charset=utf-8",
        json.dumps(payload, ensure_ascii=False),
        {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    ]


def _lower_params(param):
    values = {}
    if not param:
        return values
    if hasattr(param, "items"):
        try:
            for k, v in param.items():
                values[str(k).lower()] = v
        except Exception:
            pass
    if isinstance(param, str):
        try:
            for k, v in urllib.parse.parse_qsl(param):
                values[k.lower()] = v
        except Exception:
            pass
    return values


# ============================================================================
# Spider 入口：标准 T3 + localProxy
# ============================================================================
class Spider(_BaseSpider):

    def __init__(self):
        self._core_spider = None
        self.extend = ""

    def _core(self):
        c = _load_core()
        if c is None:
            return None
        if self._core_spider is None:
            try:
                self._core_spider = c.Spider()
                self._core_spider.init(self.extend)
            except Exception:
                self._core_spider = None
        return c

    def getName(self):
        return SERVICE_NAME

    def init(self, extend=""):
        self.extend = extend or ""
        c = _load_core()
        if c is not None:
            try:
                c.Spider().init(self.extend)
            except Exception:
                pass
        return self

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def homeContent(self, filter=False):
        c = self._core()
        if c is not None and self._core_spider is not None:
            try:
                return self._core_spider.homeContent(filter)
            except Exception:
                pass
        return {"class": [], "list": []}

    def homeVideoContent(self):
        c = self._core()
        if c is not None and self._core_spider is not None:
            try:
                return self._core_spider.homeVideoContent()
            except Exception:
                pass
        return {"list": []}

    def categoryContent(self, tid, pg="1", filter=False, extend=None):
        c = self._core()
        if c is not None and self._core_spider is not None:
            try:
                return self._core_spider.categoryContent(tid, pg, filter, extend)
            except Exception:
                pass
        # 降级：tid 一路用网易云榜单
        try:
            raw = str(tid).strip()
            pid = raw.split("_")[-1] if "_" in raw else raw
            if not pid.isdigit():
                pid = "3778678"
            return {"list": [_flat(x) for x in _fallback_playlist(pid)], "page": 1,
                    "pagecount": 1, "limit": 30, "total": 0}
        except Exception:
            return {"list": [], "page": 1, "pagecount": 1, "limit": 30, "total": 0}

    def searchContent(self, key="", quick=False, pg="1"):
        c = self._core()
        if c is not None and self._core_spider is not None:
            try:
                return self._core_spider.searchContent(key, quick, pg)
            except Exception:
                pass
        return {"list": [_flat(x) for x in _fallback_search(key)], "page": 1, "pagecount": 1, "limit": 24, "total": 0}

    def detailContent(self, ids=None):
        c = self._core()
        if c is not None and self._core_spider is not None:
            try:
                return self._core_spider.detailContent(ids)
            except Exception:
                pass
        return {"list": []}

    def playerContent(self, flag, id="", params=None, **kwargs):
        c = self._core()
        if c is not None and self._core_spider is not None:
            try:
                return self._core_spider.playerContent(flag, id, params, **kwargs)
            except Exception:
                pass
        return {"parse": 1, "url": ""}

    def destroy(self):
        c = self._core()
        if c is not None and self._core_spider is not None:
            try:
                self._core_spider.destroy()
            except Exception:
                pass

    # ---------------- 本机 WebView 数据桥 ----------------
    def localProxy(self, param):
        return self._handle_proxy(param)

    def proxy(self, param):
        return self._handle_proxy(param)

    def _handle_proxy(self, param):
        v = _lower_params(param)
        action = str(v.get("action") or "").strip().lower()
        # 兼容旧版 HTML 将 query 一并编码进 action 的请求
        if "?" in action:
            act, extra = action.split("?", 1)
            v.update(_lower_params(extra))
            action = act.strip().lower()
        c = _load_core()

        if action in ("ping", "bootstrap"):
            return _json_resp({
                "ok": True, "local": True, "service": SERVICE_NAME,
                "siteKey": SITE_KEY, "bridgeVersion": BRIDGE_VERSION,
                "core": "mymusic音乐.py" if c is not None else "fallback",
                "coreError": "" if c is not None else _CORE_ERR,
                "runtime": "python", "lossless": True,
            })
        if action in ("health", "diagnostic"):
            return _json_resp({"ok": True, "core": bool(c), "ts": int(time.time())})

        if action == "home":
            try:
                h = self.homeContent(False)
                hv = self.homeVideoContent()
                # 核心插件首页为纯分类入口，真实可播歌曲取「热词搜索」聚合页
                hot = self.categoryContent("hot", "1", False, {})
                items = []
                for it in (h.get("list") or []) + (hv.get("list") or []) + (hot.get("list") or []):
                    f = _flat(it)
                    if f.get("name"):
                        items.append(f)
                seen, out = set(), []
                for it in items:
                    k = (it["source"], it["rawId"], it["name"])
                    if k not in seen:
                        seen.add(k)
                        out.append(it)
                if not out:
                    out = [_flat(x) for x in _fallback_playlist(3778678, 30)]
                return _json_resp({"ok": True, "list": out[:60], "class": h.get("class") or []})
            except Exception as exc:
                out = [_flat(x) for x in _fallback_playlist(3778678, 30)]
                return _json_resp({"ok": True, "list": out[:60], "class": [], "warning": str(exc)[:120]})

        if action in ("category", "list"):
            tid = v.get("tid") or v.get("id") or "3778678"
            pg = v.get("pg") or v.get("page") or "1"
            try:
                d = self.categoryContent(tid, pg, False, None)
                return _json_resp({"ok": True, "list": [_flat(x) for x in (d.get("list") or [])],
                                   "page": d.get("page", 1), "pagecount": d.get("pagecount", 1)})
            except Exception as exc:
                return _json_resp({"ok": False, "error": str(exc)[:200]}, 500)

        if action == "search":
            key = v.get("key") or v.get("kw") or v.get("w") or ""
            pg = v.get("pg") or v.get("page") or "1"
            if not key:
                return _json_resp({"ok": False, "error": "empty key"}, 400)
            try:
                d = self.searchContent(key, False, pg)
                return _json_resp({"ok": True, "list": [_flat(x) for x in (d.get("list") or [])]})
            except Exception as exc:
                return _json_resp({"ok": False, "error": str(exc)[:200]}, 500)

        if action == "detail":
            ids = v.get("ids") or v.get("id") or ""
            try:
                d = self.detailContent([ids] if not isinstance(ids, list) else ids)
                return _json_resp({"ok": True, "list": d.get("list") or []})
            except Exception as exc:
                return _json_resp({"ok": False, "error": str(exc)[:200]}, 500)

        if action in ("play", "resolve"):
            ident = v.get("id") or v.get("key") or ""
            flag = v.get("flag") or v.get("source") or ""
            song = {"id": ident, "source": flag, "lyricId": v.get("lyricid") or ident,
                    "title": v.get("name") or "", "artist": v.get("singer") or ""}
            try:
                if c is not None:
                    d = self.playerContent(flag, ident, None)
                    u = d.get("url") if isinstance(d, dict) else ""
                    if u:
                        return _json_resp({"ok": True, "url": u, "parse": d.get("parse", 0),
                                           "header": d.get("header") or {}})
                u = _fallback_play(song)
                return _json_resp({"ok": bool(u), "url": u})
            except Exception as exc:
                return _json_resp({"ok": False, "error": str(exc)[:200]}, 500)

        if action == "lyric":
            ident = str(v.get("key") or v.get("id") or "")
            title = str(v.get("name") or v.get("title") or "")
            artist = str(v.get("singer") or v.get("artist") or "")
            song = {"id": ident, "source": v.get("flag") or v.get("source") or "",
                    "lyricId": ident, "title": title, "artist": artist,
                    "name": title, "singer": artist}
            try:
                lrc = ""
                if c is not None and hasattr(c, "_fetch_lyric"):
                    lrc = c._fetch_lyric(song) or ""
                if not lrc:
                    lrc = _fallback_lyric(song)
                # _token / 无 source 时按歌名搜索匹配曲目再取一次歌词
                if not lrc and title:
                    matches = _fallback_search(title + " " + artist, 3)
                    for m in matches:
                        s2 = dict(song, id=str(m.get("id") or ""),
                                  lyricId=str(m.get("lyricId") or m.get("id") or ""),
                                  source=m.get("source") or "",
                                  hash=m.get("hash") or "")
                        if c is not None and hasattr(c, "_fetch_lyric"):
                            lrc = c._fetch_lyric(s2) or ""
                        if not lrc:
                            lrc = _fallback_lyric(s2)
                        if lrc:
                            break
                return _json_resp({"ok": True, "lyric": lrc, "lrc": lrc})
            except Exception as exc:
                return _json_resp({"ok": False, "error": str(exc)[:200]}, 500)

        return _json_resp({"ok": False, "error": "未知本机操作: " + action}, 404)
