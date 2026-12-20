#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mymusic音乐 · FongMi / OK影视 T3 源（由魔改插件「mymusic音乐-v0.7.6.vpm」逆向移植）

来源说明
--------
该 .vpm 是一个 myMusic 播放器壳（com.blanktimeline.mymusicplayer，versionName 0.7.6），
classes.dex 里真正负责联网的是两个纯 Java 类：
  Platform         —— 搜索聚合/取流兜底/歌词调度/HTTP 封装（随机 X-Forwarded-For 国内 IP）
  NativeProviders  —— 网易云(weapi/eapi)、QQ、酷狗、酷我、咪咕、B站、radio-browser 各源实现
本脚本只把这套协议原样搬成 FongMi type 3 的 Python 蜘蛛，不依赖、不合并其它音乐源脚本。

能力范围（与插件一致）
----------------------
* 搜索：netease / qq / kugou / kuwo / migu / bilibili / radio 七路并发聚合、按相关度排序
* 取流：无损 FLAC 优先（默认开启，可用 ext.lossless=0 关闭）：
  - 网易云：mcp wy.php?type=flac&level=lossless（插件兜底接口的无损档，实测直出 FLAC）
  - QQ：mcp tx.php?level=lossless（插件兜底接口 `&type=flac` 的无损参数）→ 跨源无损
  - 酷狗：mcp kg.php?hash=...&level=lossless（插件兜底接口无损档）→ 跨源无损
  - 酷我：mobi.s convert_url_with_sign br=flac，校验返回 format=flac
  - 咪咕 / B站 / 电台：尝试跨源匹配网易云无损（网易云 -> 酷狗 -> QQ）
  - 以上都取不到无损时，自动回退插件原生的 MP3/AAC 取流链，不会影响播放
* 歌词：netease weapi、QQ GetPlayLyricInfo、酷狗 krcs/lrc+krc 解密、酷我 newlyric(xor+zlib)、咪咕 resourceinfo
* 首页：插件本身没有榜单/分类接口，只有「搜索」；这里独立补上分类/榜单（不依赖星海后端）：
  网易云 10 个分区（每日推荐/Daily30/刷歌/精选歌单/热门榜单/新歌首发/新碟上架/热门歌手/
  精选电台/曲风漫游）+ 歌单分类/新歌地区/歌手分类筛选，网易/QQ/酷狗/酷我/咪咕 5 个平台榜单
  筛选，另保留「热词搜索」入口。播放走 detailContent(vod_play_url) → playerContent。

备注
----
* 纯 Python 实现 AES-128（weapi / eapi 用），不依赖 cryptography；HTTP 优先 requests，缺失时退回 urllib。
* QQ 取流（vkey）未登录时 purl 为空、网易云 VIP 返回 -110 等，与插件现状一致，都会自动进兜底链。
* QQ 歌词：插件走 crypt=1 的 QRC 十六进制密文（需内置整套 QRC 3DES 解密），这里用同一接口
  改请求 qrc=0&crypt=0 拿 base64 明文 LRC，协议仍是插件里的那一个接口。
"""

import base64
import hashlib
import json
import random
import re
import ssl
import string
import threading
import time
import uuid
import zlib
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import quote, unquote, urlencode, urljoin, urlparse

try:
    from base.spider import Spider as BaseSpider
except Exception:  # 本地/单测环境没有 base.spider 时兜底
    class BaseSpider(object):
        pass

try:
    import requests as _requests
except Exception:
    _requests = None


# ============================ 常量 ============================

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
IPHONE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 13_2_3 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/13.0.3 Mobile/15E148 Safari/604.1")
ANDROID_UA = ("Mozilla/5.0 (Linux; Android 10; SM-G981B) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/80.0.3987.162 Mobile Safari/537.36")
QQ_LYRIC_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 9_1 like Mac OS X) AppleWebKit/601.1.46 "
               "(KHTML, like Gecko) Version/9.0 Mobile/13B143 Safari/601.1")
MIGU_UA = "Android_migu/7.41.13 okhttp/3.12.13"
RADIO_UA = "myMusic/0.7.0"

SEARCH_ORDER = ("netease", "qq", "kugou", "kuwo", "migu", "bilibili", "radio")
FALLBACK_ORDER = ("kugou", "migu", "netease", "kuwo", "qq")          # 跨源借链顺序（来自插件 FALLBACK_ORDER）
FALLBACK_SOURCES = ("netease", "qq", "kugou", "kuwo", "migu")        # 允许走解析兜底/跨源兜底的源

# 无损 FLAC 配置（可在 config.json 的 ext 里覆盖：{"lossless": "1", "lossless_cross": "1"}）
MCP_BASE = "https://mcp.nianxinxz.com/share/ceshi/"                   # 插件兜底用的 mcp 解析服务
LOSSY_CACHE_TTL = 600                                                 # 无损直链缓存 10 分钟
_CFG_LOSSLESS = True                                                  # 优先 FLAC（找不到自动回退 MP3/AAC）
_CFG_CROSS_LOSSLESS = True                                            # 无损失败时跨源匹配无损
_LOSSY_CACHE = {}
_MCP_LOCK = threading.Lock()
_MCP_LAST = [0.0]

SOURCE_LABEL = {
    "netease": "网易云",
    "qq": "QQ音乐",
    "kugou": "酷狗",
    "kuwo": "酷我",
    "migu": "咪咕",
    "bilibili": "B站",
    "radio": "电台",
}

SEARCH_TTL = 300           # 搜索缓存 5 分钟（插件 SEARCH_CACHE）
SEARCH_CACHE_MAX = 20
PER_SOURCE = 20            # 每源一次搜多少条
PAGE_LIMIT = 30

# 首页「热词搜索」：保留原来的热词入口（作为分类的一项，不再占满首页）
HOT_KEYWORDS = [
    "周杰伦", "林俊杰", "陈奕迅", "薛之谦", "邓紫棋", "李荣浩",
    "毛不易", "周深", "五月天", "许嵩", "晴天", "告白气球",
    "孤勇者", "演员", "后来", "起风了", "稻香", "夜曲",
    "海阔天空", "罗刹海市",
]

# ---------- 分类 / 榜单（独立实现，取数只走各平台公开接口） ----------
# 平台榜单 ID 沿用各站自身的编号；kind 用短码，和 mymusic 的 source 有一层映射
HOME_LISTS = (
    ("酷我热歌榜", "kw", "16"), ("酷我飙升榜", "kw", "93"),
    ("酷我新歌榜", "kw", "17"), ("短视频排行榜", "kw", "158"),
    ("QQ热歌榜", "qq", "26"), ("QQ飙升榜", "qq", "62"),
    ("QQ新歌榜", "qq", "27"), ("QQ流行指数榜", "qq", "4"),
    ("QQ抖音热歌榜", "qq", "60"), ("QQ国风热歌榜", "qq", "65"),
    ("酷狗TOP500", "kg", "8888"), ("酷狗飙升榜", "kg", "6666"),
    ("酷狗新歌榜", "kg", "74534"),
    ("网易云热歌榜", "ne", "3778678"), ("网易云新歌榜", "ne", "3779629"),
    ("网易云飙升榜", "ne", "19723756"), ("网易云原创榜", "ne", "2884035"),
    ("咪咕热歌榜", "mg", "83048887"), ("咪咕新歌榜", "mg", "27553319"),
    ("咪咕飙升榜", "mg", "83049116"), ("咪咕抖音热歌榜", "mg", "83049014"),
)
BANG_KIND_SOURCE = {"kw": "kuwo", "qq": "qq", "kg": "kugou", "ne": "netease", "mg": "migu"}
BANG_KIND_LABEL = {"kw": "酷我音乐", "qq": "QQ音乐", "kg": "酷狗音乐",
                   "ne": "网易云音乐", "mg": "咪咕音乐"}
NE_SECTIONS = (("daily", "每日推荐"), ("daily30", "Daily30"), ("brush", "刷歌"),
               ("playlists", "精选歌单"), ("ranks", "热门榜单"), ("new", "新歌首发"),
               ("albums", "新碟上架"), ("singers", "热门歌手"), ("dj", "精选电台"),
               ("styles", "曲风漫游"))
NE_NEW_AREAS = (("0", "全部"), ("7", "华语"), ("96", "欧美"), ("8", "日本"), ("16", "韩国"))
NE_ARTIST_CATS = ((1001, "华语男"), (1002, "华语女"), (1003, "华语组合"),
                  (2001, "欧美男"), (2002, "欧美女"), (2003, "欧美组合"),
                  (6001, "日本男"), (6002, "日本女"), (6003, "日本组合"),
                  (7001, "韩国男"), (7002, "韩国女"), (7003, "韩国组合"),
                  (4001, "其他男"), (4002, "其他女"), (4003, "其他组合"))
NE_TAGS_FALLBACK = ("综艺", "流行", "怀旧", "清晨", "华语", "影视原声", "摇滚", "夜晚", "清新", "欧美",
                    "ACG", "民谣", "学习", "浪漫", "日语", "电子", "韩语", "粤语", "伤感", "治愈",
                    "说唱", "轻音乐", "古风", "爵士", "90后", "网络歌曲", "运动", "经典", "安静", "钢琴")
CAT_CACHE_TTL = 21600       # 目录类缓存 6 小时
CAT_BANG_TTL = 600          # 榜单歌曲缓存 10 分钟
COLL_MAX = 100              # 合集详情最多列多少首
_CAT_CACHE = {}

# 插件 Platform.CHINA_IP_PREFIXES：每次请求随机注入国内出口 IP（绕过部分接口的地域限制）
_CN_IP_PREFIXES = [
    (116, 25), (116, 207), (121, 204), (113, 108), (183, 14), (183, 60),
    (220, 181), (220, 249), (119, 29), (119, 75), (117, 136), (112, 96),
    (223, 104), (36, 110), (101, 226), (140, 207), (114, 80), (123, 125),
    (124, 192), (218, 30), (58, 247), (120, 230), (182, 90), (42, 81),
]


# ============================ HTTP 层 ============================

def _rand_cn_ip():
    a, b = random.choice(_CN_IP_PREFIXES)
    return "%d.%d.%d.%d" % (a, b, random.randint(1, 254), random.randint(1, 254))


_SSL_CTX = ssl._create_unverified_context()
_TLS = threading.local()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_SSL_CTX))
_OPENER_NOREDIR = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_SSL_CTX), _NoRedirect())


def _session():
    if _requests is None:
        return None
    s = getattr(_TLS, "sess", None)
    if s is None:
        s = _requests.Session()
        try:
            s.trust_env = False
        except Exception:
            pass
        _TLS.sess = s
    return s


if _requests is not None:
    try:
        import urllib3
        urllib3.disable_warnings()
    except Exception:
        pass


def _req(url, method="GET", headers=None, data=None, timeout=8, redirect=True, read_limit=None):
    """统一请求：返回 (status, headers_dict_lower, body_bytes)；异常时 status=0。"""
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update({k: v for k, v in headers.items() if v is not None})
    if "X-Forwarded-For" not in h:
        ip = _rand_cn_ip()
        h["X-Forwarded-For"] = ip
        h["X-Real-IP"] = ip
    if isinstance(data, str):
        data = data.encode("utf-8")
    method = method.upper()
    sess = _session()
    if sess is not None:
        try:
            r = sess.request(method, url, headers=h, data=data, timeout=timeout,
                             allow_redirects=redirect, verify=False, stream=read_limit is not None)
            if read_limit is not None:
                chunks = []
                size = 0
                try:
                    for chunk in r.iter_content(8192):
                        if not chunk:
                            continue
                        chunks.append(chunk)
                        size += len(chunk)
                        if size >= read_limit:
                            break
                finally:
                    r.close()
                body = b"".join(chunks)[:read_limit]
            else:
                body = r.content or b""
            hd = {str(k).lower(): str(v) for k, v in r.headers.items()}
            return r.status_code, hd, body
        except Exception as e:
            return 0, {}, ("ERR:" + str(e)).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        opener = _OPENER if redirect else _OPENER_NOREDIR
        try:
            resp = opener.open(req, timeout=timeout)
            status = getattr(resp, "status", None) or resp.getcode()
            hd = {str(k).lower(): str(v) for k, v in resp.headers.items()}
            body = resp.read(read_limit) if read_limit is not None else resp.read()
            resp.close()
            return status, hd, body or b""
        except urllib.error.HTTPError as e:
            try:
                body = e.read(read_limit) if read_limit is not None else e.read()
            except Exception:
                body = b""
            hd = {str(k).lower(): str(v) for k, v in (e.headers or {}).items()}
            return e.code, hd, body or b""
    except Exception as e:
        return 0, {}, ("ERR:" + str(e)).encode("utf-8")


def _json_loads(body):
    if not body:
        return None
    if isinstance(body, bytes):
        body = body.decode("utf-8", "replace").lstrip("\ufeff").strip()
    try:
        return json.loads(body)
    except Exception:
        m = re.search(r"[\{\[].*[\}\]]", body, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
        return None


def _get_json(url, headers=None, timeout=8):
    st, hd, body = _req(url, "GET", headers, timeout=timeout)
    if st != 200:
        return None
    return _json_loads(body)


def _post_json(url, obj, headers=None, timeout=8):
    h = {"Content-Type": "application/json; charset=utf-8"}
    if headers:
        h.update(headers)
    st, hd, body = _req(url, "POST", h, json.dumps(obj, ensure_ascii=False).encode("utf-8"), timeout=timeout)
    if st != 200:
        return None
    return _json_loads(body)


def _post_form(url, form, headers=None, timeout=8):
    h = {"Content-Type": "application/x-www-form-urlencoded"}
    if headers:
        h.update(headers)
    data = urlencode(form).encode("utf-8")
    st, hd, body = _req(url, "POST", h, data, timeout=timeout)
    return st, body


# ============================ 小工具 ============================

def _first(*vals):
    for v in vals:
        if v is None:
            continue
        s = str(v).strip()
        if s and s.lower() not in ("none", "null", "undefined"):
            return s
    return ""


def _to_int(v, default=0):
    try:
        if v is None or v == "":
            return default
        return int(float(str(v).strip()))
    except Exception:
        return default


def _clean_text(s):
    """去 HTML 标签 + 反转义（插件 cleanKugouText / htmlUnescape 同义）"""
    import html as _html
    if not s:
        return ""
    s = str(s)
    s = re.sub(r"<[^>]{0,80}>", "", s)
    s = _html.unescape(s)
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def _clean_play_url(u):
    """插件 Platform.cleanPlayUrl"""
    if u is None:
        return ""
    s = str(u).strip()
    if not s or s.lower() in ("null", "undefined"):
        return ""
    if s.startswith("//"):
        s = "https:" + s
    if not (s.startswith("https://") or s.startswith("http://")):
        return ""
    return s


def _fmt_duration(ms):
    try:
        sec = int(int(ms) / 1000)
    except Exception:
        return ""
    if sec <= 0:
        return ""
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h:
        return "%d:%02d:%02d" % (h, m, s)
    return "%02d:%02d" % (m, s)


def _url_with_query(base, pairs):
    return base + urlencode(pairs)


def _zlib_inflate(data):
    if not data:
        return None
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS, zlib.MAX_WBITS | 16):
        try:
            return zlib.decompress(data, wbits)
        except Exception:
            try:
                d = zlib.decompressobj(wbits)
                out = d.decompress(data)
                if out:
                    return out
            except Exception:
                pass
    return None


# ============================ 纯 Python AES-128 ============================

def _gmul(a, b):
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        hi = a & 0x80
        a = (a << 1) & 0xff
        if hi:
            a ^= 0x1b
        b >>= 1
    return p


def _ginv(a):
    if a == 0:
        return 0
    r, b, e = 1, a, 254
    while e:
        if e & 1:
            r = _gmul(r, b)
        b = _gmul(b, b)
        e >>= 1
    return r


def _rotl8(x, n):
    return ((x << n) | (x >> (8 - n))) & 0xff


def _build_sbox():
    out = []
    for i in range(256):
        b = _ginv(i)
        out.append(b ^ _rotl8(b, 1) ^ _rotl8(b, 2) ^ _rotl8(b, 3) ^ _rotl8(b, 4) ^ 0x63)
    return out


_SBOX = _build_sbox()
_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36]


def _aes_keys(key):
    w = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[x] for x in t]
            t[0] ^= _RCON[i // 4 - 1]
        w.append([w[i - 4][j] ^ t[j] for j in range(4)])
    rks = []
    for r in range(11):
        rk = []
        for c in range(4):
            rk.extend(w[r * 4 + c])
        rks.append(rk)
    return rks


def _aes_enc_block(block, rks):
    s = [block[i] ^ rks[0][i] for i in range(16)]
    for rnd in range(1, 11):
        s = [_SBOX[x] for x in s]
        t = [0] * 16
        for c in range(4):
            for r in range(4):
                t[4 * c + r] = s[4 * ((c + r) % 4) + r]
        s = t
        if rnd != 10:
            t = [0] * 16
            for c in range(4):
                a0, a1, a2, a3 = s[4 * c], s[4 * c + 1], s[4 * c + 2], s[4 * c + 3]
                t[4 * c] = _gmul(a0, 2) ^ _gmul(a1, 3) ^ a2 ^ a3
                t[4 * c + 1] = a0 ^ _gmul(a1, 2) ^ _gmul(a2, 3) ^ a3
                t[4 * c + 2] = a0 ^ a1 ^ _gmul(a2, 2) ^ _gmul(a3, 3)
                t[4 * c + 3] = _gmul(a0, 3) ^ a1 ^ a2 ^ _gmul(a3, 2)
            s = t
        rk = rks[rnd]
        s = [s[i] ^ rk[i] for i in range(16)]
    return bytes(s)


def _pkcs7(data):
    n = 16 - len(data) % 16
    return data + bytes([n]) * n


def _aes_cbc_b64(data, key, iv):
    """AES-128-CBC + PKCS7，返回 base64 字符串（插件 aesCbcEncryptBase64）"""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if isinstance(key, str):
        key = key.encode("utf-8")
    if isinstance(iv, str):
        iv = iv.encode("utf-8")
    data = _pkcs7(data)
    rks = _aes_keys(key)
    prev = iv
    out = bytearray()
    for i in range(0, len(data), 16):
        blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        enc = _aes_enc_block(blk, rks)
        out += enc
        prev = enc
    return base64.b64encode(bytes(out)).decode("ascii")


def _aes_ecb_hex(data, key):
    """AES-128-ECB + PKCS7，返回大写 hex（插件 aesEcbEncrypt + bytesToHex）"""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if isinstance(key, str):
        key = key.encode("utf-8")
    data = _pkcs7(data)
    rks = _aes_keys(key)
    out = bytearray()
    for i in range(0, len(data), 16):
        out += _aes_enc_block(data[i:i + 16], rks)
    return bytes(out).hex().upper()


# ---------------- 网易云 weapi / eapi ----------------

_WEEAPI_IV = "0102030405060708"
_RSA_MOD = int(
    "00e0b509f6259df8642dbc35662901477df22677ec152b5ff68ace615bb7b725152b3ab17a876aea8a5aa"
    "76d2e417629ec4ee341f56135fccf695280104e0312ecbda92557c93870114af6c9d05c4f7f0c3685b7a"
    "46bee255932575cce10b424d813cfe4875d3e82047b97ddef52741d546b8e289dc6935b3ece0462db0a22b8e7", 16)


def _weapi(obj):
    """插件 NativeProviders.encryptWeApi"""
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    sec = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(16))
    outer = _aes_cbc_b64(text.encode("utf-8"), "0CoJUm6Qyw8W8jud", _WEEAPI_IV)
    params = _aes_cbc_b64(outer.encode("ascii"), sec, _WEEAPI_IV)
    x = int.from_bytes(sec[::-1].encode("ascii"), "big")
    enc = format(pow(x, 0x10001, _RSA_MOD), "x")
    return {"params": params, "encSecKey": enc.zfill(256)}


def _eapi(url, payload):
    """插件 NativeProviders.encryptEApi"""
    path = urlparse(url).path.replace("/eapi/", "/api/")
    digest = hashlib.md5(("nobody" + path + "use" + payload + "md5forencrypt").encode("utf-8")).hexdigest()
    data = path + "-36cd479b6b5-" + payload + "-36cd479b6b5-" + digest
    return _aes_ecb_hex(data.encode("utf-8"), "e82ckenh8dichen8")


def _weapi_post(url, obj, headers=None, timeout=8):
    st, body = _post_form(url, _weapi(obj), headers, timeout)
    if st != 200:
        return None
    return _json_loads(body)


# ============================ 搜索：各源实现 ============================

def _search_qq(kw, n):
    comm = {
        "_channelid": "0", "_os_version": "6.2.9200-2", "ct": "19", "cv": "2151",
        "guid": "1F70E520B2EAA7D25E11760783C53CA9", "patch": "118",
        "psrf_access_token_expiresAt": 0, "psrf_qqaccess_token": "", "psrf_qqopenid": "",
        "psrf_qqunionid": "", "tmeAppID": "qqmusic", "tmeLoginType": 0, "uin": "0",
        "wid": "7223299733393904640", "inCharset": "utf-8", "outCharset": "utf-8",
    }
    searchid = str(uuid.uuid4()).replace("-", "").upper() + "%05d" % random.randint(0, 99999)
    param = {"grp": 1, "num_per_page": int(n), "page_num": 1, "query": kw,
             "search_type": 0, "remoteplace": "txt.newclient.top", "searchid": searchid}
    payload = {"comm": comm, "music.search.SearchCgiService": {
        "module": "music.search.SearchCgiService", "method": "DoSearchForQQMusicDesktop", "param": param}}
    j = _post_json("https://u.y.qq.com/cgi-bin/musicu.fcg", payload,
                   {"Referer": "https://y.qq.com/", "Accept": "application/json"}, timeout=8)
    if not isinstance(j, dict):
        return []
    svc = j.get("music.search.SearchCgiService") or {}
    data = svc.get("data") or {}
    body_obj = data.get("body") or {}
    song_obj = body_obj.get("song") or {}
    arr = song_obj.get("list") or []
    out = []
    for s in arr:
        if not isinstance(s, dict):
            continue
        mid = _first(s.get("songmid"), s.get("mid"))
        if not mid:
            continue
        singer = [str(x.get("name") or "").strip() for x in (s.get("singer") or []) if isinstance(x, dict)]
        artist = "、".join([x for x in singer if x]) or "未知歌手"
        album_obj = s.get("album") or {}
        album = _first(album_obj.get("albumname"), album_obj.get("name"))
        amid = _first(album_obj.get("albummid"), album_obj.get("mid"))
        cover = ("https://y.gtimg.cn/music/photo_new/T002R500x500M000" + amid + ".jpg") if amid else ""
        pay = s.get("pay") or {}
        out.append({
            "source": "qq", "id": mid,
            "title": _first(s.get("songname"), s.get("title"), s.get("name")) or "未知歌曲",
            "artist": _clean_text(artist), "album": _clean_text(album), "cover": cover,
            "duration": _to_int(s.get("interval")) * 1000,
            "vip": _to_int(pay.get("payplay")) == 1,
            "lyricId": _first(s.get("songid"), s.get("id")), "uri": "",
        })
    return out


def _search_kugou(kw, n):
    q1 = urlencode({
        "format": "json", "keyword": kw, "page": "1", "pagesize": str(n), "userid": "-1",
        "clientver": "", "platform": "WebFilter", "filter": "2", "iscorrection": "1", "privilege_filter": "0",
    })
    q2 = urlencode({"format": "json", "keyword": kw, "page": "1", "pagesize": str(n), "showtype": "1"})
    urls = [
        "https://songsearch.kugou.com/song_search_v2?" + q1,
        "http://mobilecdn.kugou.com/api/v3/search/song?" + q2,
        "https://mobilecdnbj.kugou.com/api/v3/search/song?" + q2,
        "http://mobilecdnbj.kugou.com/api/v3/search/song?" + q2,
    ]
    hdr = {"Referer": "https://www.kugou.com/", "User-Agent": ANDROID_UA}
    for u in urls:
        j = None
        st, hd, body = _req(u, "GET", hdr, timeout=7)
        if st == 200:
            j = _json_loads(body)
        if not isinstance(j, dict):
            continue
        data = j.get("data") or {}
        arr = data.get("lists") or data.get("info") or (j.get("lists") if isinstance(j, dict) else None) or []
        if not arr:
            continue
        out = []
        for x in arr:
            if not isinstance(x, dict):
                continue
            tp = x.get("trans_param")
            if isinstance(tp, str):
                try:
                    tp = json.loads(tp)
                except Exception:
                    tp = {}
            if not isinstance(tp, dict):
                tp = {}
            h = _first(x.get("FileHash"), x.get("hash"), x.get("SQFileHash"),
                       x.get("HQFileHash"), x.get("ResFileHash"))
            if not h:
                h = _first(tp.get("ogg_320_hash"), tp.get("ogg_128_hash"))
            h = h.lower()
            if not h:
                continue
            cover = _first(x.get("Image"), x.get("img"), x.get("imgurl"), x.get("album_img"))
            if not cover:
                cover = _first(tp.get("union_cover"))
            if cover:
                cover = cover.replace("{size}", "480")
                if cover.startswith("http://"):
                    cover = "https://" + cover[7:]
            dur = _first(x.get("Duration"), x.get("duration"))
            out.append({
                "source": "kugou", "id": h,
                "title": _clean_text(_first(x.get("SongName"), x.get("songname"), x.get("name"))) or "未知歌曲",
                "artist": _clean_text(_first(x.get("SingerName"), x.get("singername"))) or "未知歌手",
                "album": _clean_text(_first(x.get("AlbumName"), x.get("album_name"))),
                "cover": cover, "duration": _to_int(dur) * 1000, "vip": False,
                "lyricId": h, "uri": "",
            })
        if out:
            return out
    return []


def _netease_image_at(url, size=480):
    u = _first(url)
    if not u:
        return ""
    u = u.split("?")[0]
    return u + "?param=%dy%d" % (size, size)


def _search_netease(kw, n):
    header = json.dumps({
        "os": "pc", "appver": "", "osver": "", "deviceId": "pyncm!",
        "requestId": "".join(random.choice(string.ascii_letters) for _ in range(16)),
    }, separators=(",", ":"))
    payload = json.dumps({"s": kw, "type": 1, "offset": 0, "limit": int(n), "header": header},
                         ensure_ascii=False, separators=(",", ":"))
    url = "https://music.163.com/eapi/cloudsearch/pc"
    st, body = _post_form(url, {"params": _eapi(url, payload)}, {"Referer": "http://music.163.com/"}, timeout=8)
    if st != 200:
        return []
    j = _json_loads(body)
    if not isinstance(j, dict):
        return []
    songs = ((j.get("result") or {}).get("songs")) or []
    out = []
    for s in songs:
        if not isinstance(s, dict):
            continue
        sid = _first(s.get("id"))
        if not sid:
            continue
        ar = [str(a.get("name") or "").strip() for a in (s.get("ar") or []) if isinstance(a, dict)]
        al = s.get("al") or {}
        out.append({
            "source": "netease", "id": sid,
            "title": _first(s.get("name")) or "未知歌曲",
            "artist": "、".join([a for a in ar if a]) or "未知歌手",
            "album": _first(al.get("name")),
            "cover": _netease_image_at(al.get("picUrl")),
            "duration": _to_int(s.get("dt")), "vip": _to_int(s.get("fee")) != 0,
            "lyricId": sid, "uri": "",
        })
    return out


def _normalize_kuwo_image(s):
    s = _first(s)
    if not s:
        return ""
    if s.startswith("//"):
        s = "http:" + s
    elif s.startswith("http://") or s.startswith("https://"):
        pass
    elif s.startswith("img"):
        s = "http://" + s
    else:
        s = "http://img1.kuwo.cn/star/albumcover/" + re.sub(r"^/+", "", s)
    for a, b in (("/120/", "/500/"), ("/150/", "/500/"), ("/240/", "/500/"),
                 ("_100.", "_500."), ("_120.", "_500."), ("_150.", "_500."), ("_240.", "_500.")):
        s = s.replace(a, b, 1)
    return s


def _search_kuwo(kw, n):
    q = urlencode({
        "vipver": "1", "client": "kt", "ft": "music", "cluster": "0", "strategy": "2012",
        "encoding": "utf8", "rformat": "json", "mobi": "1", "issubtitle": "1",
        "show_copyright_off": "1", "pn": "0", "rn": str(n), "all": kw,
    })
    url = "http://www.kuwo.cn/search/searchMusicBykeyWord?" + q
    j = _get_json(url, {"Referer": "http://www.kuwo.cn/", "csrf": "", "Cookie": "kw_token="}, timeout=8)
    if not isinstance(j, dict):
        return []
    out = []
    for x in (j.get("abslist") or []):
        if not isinstance(x, dict):
            continue
        rid = _first(x.get("MUSICRID")).replace("MUSIC_", "")
        if not rid:
            continue
        cover = _normalize_kuwo_image(x.get("web_albumpic_short"))
        if not cover:
            cover = _normalize_kuwo_image(x.get("hts_MVPIC"))
        out.append({
            "source": "kuwo", "id": rid,
            "title": _clean_text(_first(x.get("SONGNAME"))) or "未知歌曲",
            "artist": _clean_text(_first(x.get("ARTIST"))) or "未知歌手",
            "album": _clean_text(_first(x.get("ALBUM"))),
            "cover": cover, "duration": _to_int(x.get("DURATION")) * 1000,
            "vip": _to_int(x.get("bitSwitch")) != 0,
            "lyricId": rid, "uri": "",
        })
    return out


def _normalize_migu_url(u):
    s = _first(u)
    if not s:
        return ""
    if s.startswith("//"):
        return "https:" + s
    if s.startswith("/"):
        return "https://d.musicapp.migu.cn" + s
    if s.startswith("http://"):
        return "https://" + s[7:]
    return s


def _migu_artists(obj):
    names = []
    for s in (obj.get("singers") or []):
        if isinstance(s, dict):
            n = _first(s.get("name"))
            if n:
                names.append(n)
    if not names:
        one = _first(obj.get("singer"))
        if one:
            names.append(one)
    return " / ".join(names) or "未知歌手"


def _migu_cover(obj):
    for key in ("imgItems", "albumImgs"):
        arr = obj.get(key) or []
        if isinstance(arr, list) and arr:
            for it in reversed(arr):
                if isinstance(it, dict):
                    u = _first(it.get("img"))
                    if u:
                        return _normalize_migu_url(u)
    for k in ("img3", "img2", "img1"):
        u = _first(obj.get(k))
        if u:
            return _normalize_migu_url(u)
    return ""


def _search_migu(kw, n):
    q = urlencode({
        "ua": "Android_migu", "version": "5.0.1", "text": kw, "pageNo": "1", "pageSize": str(n),
        "searchSwitch": '{"song":1,"album":0,"singer":0,"tagSong":0,"mvSong":0,"songlist":0,"bestShow":1}',
    })
    url = "http://pd.musicapp.migu.cn/MIGUM2.0/v1.0/content/search_all.do?" + q
    j = _get_json(url, {"Referer": "http://music.migu.cn/"}, timeout=8)
    if not isinstance(j, dict):
        return []
    arr = ((j.get("songResultData") or {}).get("result")) or []
    out = []
    for x in arr:
        if not isinstance(x, dict):
            continue
        cid = _first(x.get("contentId"))
        if not cid:
            continue
        rt = ""
        for f in (x.get("newRateFormats") or []):
            if isinstance(f, dict) and f.get("resourceType"):
                rt = str(f.get("resourceType"))
                break
        if not rt:
            for f in (x.get("rateFormats") or []):
                if isinstance(f, dict) and f.get("resourceType"):
                    rt = str(f.get("resourceType"))
                    break
        rt = rt or "2"
        sid = "|".join([cid, rt, _first(x.get("copyrightId")), _first(x.get("songId")), _first(x.get("albumId"))])
        albums = x.get("albums") or []
        album = ""
        if albums and isinstance(albums[0], dict):
            album = _first(albums[0].get("name"))
        album = album or _first(x.get("album"))
        vip = False
        for f in (x.get("newRateFormats") or []):
            if isinstance(f, dict) and "vip" in [str(t).lower() for t in (f.get("showTag") or [])]:
                vip = True
                break
        out.append({
            "source": "migu", "id": sid,
            "title": _clean_text(_first(x.get("name"), x.get("songName"))) or "未知歌曲",
            "artist": _clean_text(_migu_artists(x)), "album": _clean_text(album),
            "cover": _migu_cover(x),
            "duration": _to_int(x.get("duration")) * 1000, "vip": vip,
            "lyricId": cid, "uri": "",
        })
    return out


_BILI_COOKIE = ""
_BILI_LOCK = threading.Lock()


def _bili_cookie(force=False):
    global _BILI_COOKIE
    if _BILI_COOKIE and not force:
        return _BILI_COOKIE
    with _BILI_LOCK:
        if _BILI_COOKIE and not force:
            return _BILI_COOKIE
        j = _get_json("https://api.bilibili.com/x/frontend/finger/spi",
                      {"Referer": "https://www.bilibili.com/"}, timeout=6)
        if isinstance(j, dict):
            d = j.get("data") or {}
            b3, b4 = d.get("b_3") or "", d.get("b_4") or ""
            if b3 or b4:
                _BILI_COOKIE = "buvid3=%s; buvid4=%s" % (b3, b4)
    return _BILI_COOKIE


def _parse_bili_dur(s):
    if s is None:
        return 0
    if isinstance(s, (int, float)):
        return int(s) * 1000
    t = str(s).strip()
    if not t:
        return 0
    if re.match(r"^\d+(\.\d+)?$", t):
        return int(float(t)) * 1000
    parts = t.split(":")
    total = 0
    try:
        for p in parts:
            total = total * 60 + int(p)
    except Exception:
        return 0
    return total * 1000


def _search_bilibili(kw, n):
    q = urlencode({
        "platform": "pc", "search_type": "video", "keyword": kw, "page": "1", "page_size": str(n),
        "order": "", "duration": "", "tids_1": "", "tids_2": "", "__refresh__": "true",
        "highlight": "1", "single_column": "0",
    })
    url = "https://api.bilibili.com/x/web-interface/search/type?" + q
    hdr = {"Referer": "https://www.bilibili.com/"}
    ck = _bili_cookie()
    if ck:
        hdr["Cookie"] = ck
    j = _get_json(url, hdr, timeout=8)
    if not isinstance(j, dict):
        return []
    arr = ((j.get("data") or {}).get("result")) or []
    out = []
    for x in arr:
        if not isinstance(x, dict):
            continue
        bvid = _first(x.get("bvid"), x.get("bvid_id"))
        aid = _first(x.get("aid"))
        vid = bvid or (("av" + aid) if aid else "")
        if not vid:
            continue
        pic = _first(x.get("pic"))
        if pic.startswith("//"):
            pic = "https:" + pic
        elif pic.startswith("http://"):
            pic = "https://" + pic[7:]
        title = _clean_text(_first(x.get("title")))
        out.append({
            "source": "bilibili", "id": vid, "title": title or "未知视频",
            "artist": _clean_text(_first(x.get("author"))) or "UP主",
            "album": _clean_text(_first(x.get("typename"))),
            "cover": pic, "duration": _parse_bili_dur(x.get("duration")), "vip": False,
            "lyricId": "", "uri": "",
        })
    return out


def _search_radio(kw, n):
    url = "https://de1.api.radio-browser.info/json/stations/search?" + urlencode({
        "name": kw, "limit": str(n), "hidebroken": "true", "order": "votes", "reverse": "true",
    })
    j = _get_json(url, {"User-Agent": RADIO_UA}, timeout=8)
    if not isinstance(j, list):
        return []
    out = []
    for x in j:
        if not isinstance(x, dict):
            continue
        uri = _first(x.get("url_resolved"), x.get("url"))
        name = _first(x.get("name"))
        if not uri or not name:
            continue
        out.append({
            "source": "radio", "id": _first(x.get("stationuuid")) or hashlib.md5(uri.encode()).hexdigest()[:16],
            "title": _clean_text(name),
            "artist": _clean_text(_first(x.get("country"))) or "全球电台",
            "album": _clean_text(_first(x.get("tags"))),
            "cover": _first(x.get("favicon")), "duration": 0, "vip": False,
            "lyricId": "", "uri": uri,
        })
    return out


_SEARCH_FUNCS = {
    "netease": _search_netease,
    "qq": _search_qq,
    "kugou": _search_kugou,
    "kuwo": _search_kuwo,
    "migu": _search_migu,
    "bilibili": _search_bilibili,
    "radio": _search_radio,
}


def _search_provider(source, kw, n=PER_SOURCE):
    fn = _SEARCH_FUNCS.get(source)
    if not fn:
        return []
    try:
        return fn(kw, n) or []
    except Exception:
        return []


# ============================ 取流：各源实现 ============================

def _resolve_qq(song):
    """插件 NativeProviders.resolveQq：music.vkey.GetVkey/UrlGetVkey 逐个品质前缀试"""
    mid = _first(song.get("id"))
    if not mid:
        return ""
    comm = {"cv": 4747474, "ct": 24, "format": "json", "inCharset": "utf-8", "outCharset": "utf-8",
            "notice": 0, "platform": "yqq.json", "needNewCode": 1, "chid": "0", "uin": "0",
            "g_tk": 5381, "g_tk_new_20200303": 5381}
    hdr = {"Referer": "https://y.qq.com/", "Origin": "https://y.qq.com",
           "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"}
    prefixes = [("AI00", "flac"), ("Q001", "flac"), ("Q000", "flac"), ("F000", "flac"),
                ("O801", "ogg"), ("M800", "mp3"), ("M500", "mp3")]
    for prefix, ext in prefixes:
        fns = [prefix + mid + "." + ext, prefix + mid + mid + "." + ext]
        param = {"guid": str(random.randint(10 ** 9, 4756016198875873280)), "songmid": [mid],
                 "songtype": [0], "uin": "0", "ctx": 0, "filename": fns}
        payload = {"comm": comm, "req_1": {"module": "music.vkey.GetVkey", "method": "UrlGetVkey", "param": param}}
        j = _post_json("https://u.y.qq.com/cgi-bin/musicu.fcg", payload, hdr, timeout=6)
        if not isinstance(j, dict):
            continue
        infos = (((j.get("req_1") or {}).get("data") or {}).get("midurlinfo")) or []
        for info in infos:
            if not isinstance(info, dict):
                continue
            purl = _first(info.get("purl"))
            if not purl:
                continue
            if purl.startswith("//"):
                purl = "https:" + purl
            elif not (purl.startswith("http://") or purl.startswith("https://")):
                purl = "https://ws.stream.qqmusic.qq.com/" + re.sub(r"^/+", "", purl)
            return purl
    return ""


def _resolve_kugou(song):
    """插件 NativeProviders.resolveKugou：wwwapi play/getdata → m.kugou getSongInfo 兜底"""
    h = _first(song.get("id"))
    if not h:
        return ""
    j = _get_json("https://wwwapi.kugou.com/yy/index.php?r=play/getdata&hash=%s&album_id=&dfid=2g4h5j6k&mid=1234567890&platid=4" % h,
                  {"User-Agent": ANDROID_UA, "Referer": "https://www.kugou.com/",
                   "Cookie": "kg_mid=1234567890; kg_dfid=2g4h5j6k"}, timeout=6)
    if isinstance(j, dict):
        u = _clean_play_url((j.get("data") or {}).get("play_url"))
        if u:
            return u
    j = _get_json("https://m.kugou.com/app/i/getSongInfo.php?cmd=playInfo&hash=" + h,
                  {"User-Agent": IPHONE_UA, "Referer": "https://m.kugou.com"}, timeout=6)
    if isinstance(j, dict):
        u = _clean_play_url(j.get("url"))
        if u and _to_int(j.get("errcode"), 0) == 0:
            return u
    return ""


def _resolve_netease(song):
    """插件 NativeProviders.resolveNetease：weapi song/enhance/player/url，320k → 128k"""
    sid = _to_int(song.get("id"))
    if not sid:
        return ""
    for br in (320000, 128000):
        j = _weapi_post("https://music.163.com/weapi/song/enhance/player/url",
                        {"ids": json.dumps([sid]), "br": br},
                        {"Referer": "http://music.163.com/"}, timeout=8)
        if not isinstance(j, dict):
            continue
        arr = j.get("data") or []
        if arr and isinstance(arr[0], dict):
            u = _clean_play_url(arr[0].get("url"))
            if u:
                return u
    return ""


def _resolve_kuwo(song):
    """插件 Platform.resolveKuwo：mobi.s convert_url_with_sign，320kmp3 → 128kmp3 → flac；再回退 web playUrl"""
    rid = _first(song.get("id"))
    if not rid:
        return ""
    for br in ("320kmp3", "128kmp3", "flac"):
        user = "C_APK_guanwang_%d" % (int(time.time() * 1000) * 1000000 + random.randint(0, 999999))
        q = urlencode([("f", "web"), ("source", "kwplayercar_ar_6.0.0.9_B_jiakong_vh.apk"),
                       ("from", "PC"), ("type", "convert_url_with_sign"), ("br", br),
                       ("rid", rid), ("user", user)])
        j = _get_json("https://mobi.kuwo.cn/mobi.s?" + q, {"Referer": "https://www.kuwo.cn/"}, timeout=8)
        if isinstance(j, dict):
            u = _clean_play_url((j.get("data") or {}).get("url"))
            if u:
                return u
    j = _get_json("http://www.kuwo.cn/api/v1/www/music/playUrl?mid=%s&type=music&httpsStatus=1" % rid,
                  {"Secret": "kuwo_web_secret", "Referer": "https://www.kuwo.cn/"}, timeout=6)
    if isinstance(j, dict):
        u = _clean_play_url((j.get("data") or {}).get("url"))
        if u:
            return u
    return ""


def _resolve_migu(song):
    """插件 Platform.resolveMigu：listen-url 依次 HQ/PQ/SQ/LQ，过滤试听/3D 片段"""
    parts = (_first(song.get("id"))).split("|")
    while len(parts) < 5:
        parts.append("")
    content_id, resource_type, copyright_id, song_id, album_id = parts[0], parts[1] or "2", parts[2], parts[3], parts[4]
    if not content_id:
        return ""
    hdr = {"User-Agent": MIGU_UA, "Referer": "https://music.migu.cn/", "channel": "0146832", "version": "7.41.13"}
    for tone in ("HQ", "PQ", "SQ", "LQ"):
        pairs = [("netType", "01"), ("resourceType", resource_type), ("contentId", content_id), ("toneFlag", tone)]
        if copyright_id:
            pairs.append(("copyrightId", copyright_id))
        if song_id:
            pairs.append(("songId", song_id))
        if album_id:
            pairs.append(("albumId", album_id))
        j = _get_json("https://c.musicapp.migu.cn/MIGUM2.0/v2.1/content/listen-url?" + urlencode(pairs), hdr, timeout=8)
        if not isinstance(j, dict):
            continue
        if _first(j.get("code")) == "000000":
            u = _normalize_migu_url((j.get("data") or {}).get("url"))
            if u and "_60s/" not in u and "wav_3d/" not in u:
                return u
    return ""


def _resolve_bilibili(song):
    """插件 NativeProviders.resolveBilibili：view 取 aid/cid → playurl fnval=16 取 dash.audio 最大带宽"""
    vid = _first(song.get("id"))
    if not vid:
        return ""
    hdr = {"Referer": "https://www.bilibili.com/", "User-Agent": UA}
    ck = _bili_cookie()
    if ck:
        hdr["Cookie"] = ck
    if vid.startswith("av"):
        vu = "https://api.bilibili.com/x/web-interface/view?aid=" + vid[2:]
    else:
        vu = "https://api.bilibili.com/x/web-interface/view?bvid=" + quote(vid, safe="")
    j = _get_json(vu, hdr, timeout=8)
    d = (j.get("data") if isinstance(j, dict) else None) or {}
    aid = d.get("aid")
    cid = d.get("cid")
    if not cid:
        pages = d.get("pages") or []
        if pages and isinstance(pages[0], dict):
            cid = pages[0].get("cid")
    if not aid or not cid:
        return ""
    pu = ("https://api.bilibili.com/x/player/playurl?avid=%s&cid=%s&qn=64&fnval=16&fnver=0&fourk=1" % (aid, cid))
    j = _get_json(pu, hdr, timeout=8)
    d = (j.get("data") if isinstance(j, dict) else None) or {}
    dash = d.get("dash") or {}
    best, bw = "", -1
    for a in (dash.get("audio") or []):
        if not isinstance(a, dict):
            continue
        u = _first(a.get("baseUrl"), a.get("base_url"))
        b = _to_int(a.get("bandwidth"))
        if u and b > bw:
            best, bw = u, b
    if best:
        return best
    durl = d.get("durl") or []
    if durl and isinstance(durl[0], dict):
        return _clean_play_url(durl[0].get("url"))
    return ""


# ---------------- 无损 FLAC 优先（默认开启，可用 ext.lossless=0 关闭） ----------------

def _probe_audio_kind(url, timeout=6):
    """Range 取前 16 字节看魔数：fLaC=flac / ID3或0xFFFB=mp3 / 0xFFF1=AAC / ftyp=m4a"""
    if not url:
        return ""
    try:
        st, hd, body = _req(url, "GET", {"User-Agent": UA, "Range": "bytes=0-15"},
                            timeout=timeout, read_limit=16)
    except Exception:
        return ""
    if not body:
        return ""
    if body[:4] == b"fLaC":
        return "flac"
    if body[:3] == b"ID3" or (len(body) >= 2 and body[0] == 0xFF and (body[1] & 0x06) > 0):
        return "mp3"
    if len(body) >= 2 and body[0] == 0xFF and (body[1] & 0xF6) == 0xF0:
        return "aac"
    if len(body) >= 8 and body[4:8] == b"ftyp":
        return "m4a"
    return ""


def _is_flac_url(url):
    low = (url or "").lower()
    return ".flac" in low or "format$flac" in low or "format=flac" in low


def _looks_like_flac(url):
    u = (url or "").strip()
    if not u or not u.lower().startswith("http"):
        return False
    if _is_flac_url(u):
        return True
    if re.search(r"\.(?:mp3|m4a|aac|ogg|wma)(?:\?|$|&)", u.lower()):
        return False
    return _probe_audio_kind(u) == "flac"


def _mcp_extract_url(text):
    t = (text or "").strip()
    if not t:
        return ""
    t = t.replace("\\/", "/")
    if t.lower().startswith("http"):
        return _clean_play_url(t.split()[0])
    j = _json_loads(t)
    if isinstance(j, dict):
        data = j.get("data")
        u = _first(j.get("url"))
        if not u and isinstance(data, dict):
            u = _first(data.get("url"))
        if not u and isinstance(data, list) and data and isinstance(data[0], dict):
            u = _first(data[0].get("url"))
        if u.lower().startswith("http"):
            return _clean_play_url(u)
    m = re.search(r"https?://[^\s\"'<>]+?\.(?:flac|mp3|m4a|aac|ogg)(?:\?[^\s\"'<>]*)?", t, re.I)
    return _clean_play_url(m.group(0)) if m else ""


def _mcp_get(ep, referer, timeout=8):
    """带节流的 mcp 解析接口 GET（同一时间只发一个，间隔 >=0.35s，降低 503 概率）"""
    url = ep if ep.lower().startswith("http") else (MCP_BASE + ep.lstrip("/"))
    with _MCP_LOCK:
        wait = 0.35 - (time.time() - _MCP_LAST[0])
        if wait > 0:
            time.sleep(wait)
        _MCP_LAST[0] = time.time()
    st, hd, body = _req(url, "GET", {"Referer": referer, "Accept": "*/*"},
                        timeout=timeout, read_limit=32768)
    return st, (body or b"").decode("utf-8", "replace").strip()


def _mcp_lossless(song):
    """用插件里同一个 mcp 解析服务取无损档：wy.php / tx.php / kg.php，校验返回确实是 FLAC"""
    src = song.get("source") or ""
    sid = _first(song.get("id"))
    if not sid:
        return ""
    q = quote(sid, safe="")
    if src == "netease":
        eps = ["wy.php?id=%s&type=flac&level=lossless" % q,
               "wy.php?id=%s&type=flac" % q,
               "wy.php?id=%s&level=lossless" % q]
        ref = "http://music.163.com/"
    elif src == "qq":
        eps = ["tx.php?id=%s&level=lossless" % q,
               "tx.php?id=%s&type=flac&level=lossless" % q]
        ref = "https://y.qq.com/"
    elif src == "kugou":
        eps = ["kg.php?hash=%s&level=lossless" % q,
               "kg.php?hash=%s&type=flac&level=lossless" % q,
               "kg.php?hash=%s&type=flac" % q]
        ref = "https://www.kugou.com/"
    else:
        return ""
    for ep in eps:
        for attempt in range(2):
            try:
                st, txt = _mcp_get(ep, ref)
            except Exception:
                st, txt = 0, ""
            u = _mcp_extract_url(txt)
            if u and _looks_like_flac(u):
                return u
            if st == 0 or st >= 500 or st == 429:
                time.sleep(0.6)
                continue
            break
    return ""


def _resolve_kuwo_flac(song):
    """酷我原生 flac 档：mobi.s br=flac，只接受 data.format == flac（不然酷我会降级成 AAC/MP3）"""
    rid = _first(song.get("id"))
    if not rid:
        return ""
    user = "C_APK_guanwang_%d" % (int(time.time() * 1000) * 1000000 + random.randint(0, 999999))
    q = urlencode([("f", "web"), ("source", "kwplayercar_ar_6.0.0.9_B_jiakong_vh.apk"),
                   ("from", "PC"), ("type", "convert_url_with_sign"), ("br", "flac"),
                   ("rid", rid), ("user", user)])
    j = _get_json("https://mobi.kuwo.cn/mobi.s?" + q, {"Referer": "https://www.kuwo.cn/"}, timeout=8)
    if not isinstance(j, dict):
        return ""
    d = j.get("data") or {}
    if not isinstance(d, dict):
        return ""
    u = _clean_play_url(d.get("url"))
    if u and (str(d.get("format") or "").lower() == "flac" or _is_flac_url(u)):
        return u
    return ""


def _cross_lossless(song, exclude=None):
    """本源无损不可用时，拿「歌名 歌手」去其它源找同曲再走无损解析（默认网易云优先）"""
    title, artist = song.get("title") or "", song.get("artist") or ""
    if not title:
        return ""
    kw = (title + " " + artist).strip()
    for src in ("netease", "kugou", "qq"):
        if src == exclude:
            continue
        try:
            lst = _search_provider(src, kw, 6) or []
        except Exception:
            lst = []
        cands = []
        for c in lst:
            sc = _match_score(title, artist, c)
            # 1.0 = 歌名一致/包含 + 歌手匹配；避免把翻唱/钢琴版误当原曲播成 FLAC
            if sc >= 1.0:
                cands.append((sc, c))
        cands.sort(key=lambda x: -x[0])
        for _, c in cands[:2]:
            try:
                u = _mcp_lossless(c)
            except Exception:
                u = ""
            if u:
                return u
    return ""


def _resolve_lossless(song):
    src = song.get("source") or ""
    key = "%s|%s" % (src, song.get("id") or "")
    now = time.time()
    with _CACHE_LOCK:
        hit = _LOSSY_CACHE.get(key)
        if hit and now - hit[0] < LOSSY_CACHE_TTL:
            return hit[1]
    url = ""
    if src in ("netease", "qq", "kugou"):
        url = _mcp_lossless(song)
    elif src == "kuwo":
        try:
            url = _resolve_kuwo_flac(song)
        except Exception:
            url = ""
    if not url and _CFG_CROSS_LOSSLESS and src in ("netease", "qq", "kugou", "kuwo", "migu", "bilibili"):
        url = _cross_lossless(song, exclude=src)
    if url:
        with _CACHE_LOCK:
            _LOSSY_CACHE[key] = (now, url)
            if len(_LOSSY_CACHE) > 200:
                for k in sorted(_LOSSY_CACHE.keys(), key=lambda x: _LOSSY_CACHE[x][0])[:len(_LOSSY_CACHE) - 200]:
                    _LOSSY_CACHE.pop(k, None)
    return url


def _resolve_own(song):
    src = song.get("source")
    try:
        if src == "qq":
            return _resolve_qq(song)
        if src == "kugou":
            return _resolve_kugou(song)
        if src == "netease":
            return _resolve_netease(song)
        if src == "kuwo":
            return _resolve_kuwo(song)
        if src == "migu":
            return _resolve_migu(song)
        if src == "bilibili":
            return _resolve_bilibili(song)
        if src == "radio":
            return _clean_play_url(song.get("uri"))
    except Exception:
        return ""
    return ""


# ---------------- 兜底：解析接口 + 跨源借链 ----------------

_PARSE_URL_RE = re.compile(r"https?://[^\s\"']+?\.(?:mp3|m4a|flac|ogg|aac)(?:\?[^\s\"']*)?", re.I)


def _extract_parse_url(text):
    if not text:
        return ""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "ignore")
    text = str(text).replace("\\/", "/")
    for m in _PARSE_URL_RE.finditer(text):
        u = _clean_play_url(m.group(0))
        if u:
            return u
    return ""


def _parse_api_candidates(song):
    """插件 Platform.parseApiCandidates：netease / qq 走念心 mcp 解析，kugou 走 kg.php；均附带 103.79 老接口"""
    src = song.get("source")
    out = []
    if src == "kugou":
        key = _first(song.get("lyricId"), song.get("id"))
        if key:
            q = quote(key, safe="")
            out = [
                "https://mcp.nianxinxz.com/share/ceshi/kg.php?hash=" + q,
                "http://103.79.184.97/api/music/url?source=kg&songId=" + q,
            ]
        return out
    if src not in ("netease", "qq"):
        return []
    key = _first(song.get("id"))
    if not key:
        return []
    q = quote(key, safe="")
    if src == "netease":
        out = [
            "https://mcp.nianxinxz.com/share/ceshi/wy.php?id=" + q,
            "http://103.79.184.97/api/music/url?source=wy&songId=" + q,
            "https://music.163.com/song/media/outer/url?id=" + q + ".mp3",
        ]
    elif src == "qq":
        out = [
            "https://mcp.nianxinxz.com/share/ceshi/tx.php?id=" + q + "&type=flac",
            "https://mcp.nianxinxz.com/share/ceshi/tx.php?id=" + q + "&level=exhigh&type=mp3",
            "https://mcp.nianxinxz.com/share/ceshi/tx.php?id=" + q + "&level=standard&type=mp3",
            "http://103.79.184.97/api/music/url?source=tx&songId=" + q + "&quality=exhigh",
        ]
    return out


def _probe_direct_play_url(url):
    """插件 Platform.probeDirectPlayUrl：单请求 Range bytes=0-0，不跟随跳转；3xx 取 Location，200/206 看 Content-Type"""
    st, hd, body = _req(url, "GET",
                        {"User-Agent": UA, "Referer": "http://music.163.com/", "Range": "bytes=0-0"},
                        timeout=8, redirect=False, read_limit=1024)
    if 300 <= st < 400:
        loc = _first(hd.get("Location") or hd.get("location"))
        if loc:
            loc = _clean_play_url(urljoin(url, loc))
            if loc and "/404" not in urlparse(loc).path:
                return loc
        return ""
    if st in (200, 206):
        ct = (hd.get("Content-Type") or hd.get("content-type") or "").lower()
        if ct.startswith("audio/") or "octet-stream" in ct:
            return _clean_play_url(url)
    return ""


def _resolve_via_parse_api(song):
    """插件 Platform.resolveViaParseApi；若解析接口本身返回 audio/* 流，则直接把这个接口地址交给播放器"""
    for cu in _parse_api_candidates(song):
        try:
            if "music.163.com/song/media/outer/url" in cu:
                u = _probe_direct_play_url(cu)
                if u:
                    return u
                continue
            ref = "https://www.kugou.com/" if song.get("source") == "kugou" else "https://y.qq.com/"
            st, hd, body = _req(cu, "GET", {"Referer": ref}, timeout=6, read_limit=32768)
            if st not in (200, 206):
                continue
            ct = (hd.get("Content-Type") or hd.get("content-type") or "").lower()
            if "audio/" in ct or "octet-stream" in ct or "mpegurl" in ct:
                return _clean_play_url(cu)
            u = _extract_parse_url(body)
            if u:
                return u
        except Exception:
            continue
    return ""


def _cmp_norm(s):
    s = (s or "").lower()
    s = re.sub(r"[\s\-_/\\.,，。、·!！?？'\"“”‘’()（）\[\]【】&+~～:：;；|]+", "", s)
    return s


def _word_tokens(s):
    s = (s or "").lower()
    return set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", s))


def _match_score(title, artist, cand):
    t, ct = _cmp_norm(title), _cmp_norm(cand.get("title"))
    if not t or not ct:
        return 0.0
    if t == ct:
        sc = 1.0
    elif t in ct or ct in t:
        sc = 0.85
    else:
        a, b = _word_tokens(title), _word_tokens(cand.get("title"))
        if not a or not b:
            return 0.0
        inter = len(a & b)
        if not inter:
            return 0.0
        sc = 0.75 * inter / float(max(len(a), len(b)))
    oa, ca = _cmp_norm(artist), _cmp_norm(cand.get("artist"))
    if oa and ca:
        if oa == ca or oa in ca or ca in oa:
            sc += 0.25
        elif _word_tokens(artist) & _word_tokens(cand.get("artist")):
            sc += 0.15
    return sc


def _pick_fallback_candidates(song):
    """插件 Platform.pickFallbackCandidates：用「歌名 歌手」去其它源搜，同曲最多取 2 条、总共 6 条"""
    title, artist = song.get("title") or "", song.get("artist") or ""
    kw = (title + " " + artist).strip()
    if not title or not kw:
        return []
    out = []
    for src in FALLBACK_ORDER:
        if src == song.get("source"):
            continue
        lst = _search_provider(src, kw, 10)
        keep = []
        for c in lst:
            sc = _match_score(title, artist, c)
            if sc >= 0.6:
                keep.append((sc, c))
        keep.sort(key=lambda x: -x[0])
        for _, c in keep[:2]:
            out.append(c)
        if len(out) >= 6:
            break
    return out[:6]


def _resolve_play(song):
    """无损优先 → 本源原生 → 解析接口 → 跨源借链（找不到无损自动回退 MP3/AAC）"""
    if _CFG_LOSSLESS:
        try:
            url = _resolve_lossless(song)
        except Exception:
            url = ""
        if url:
            return url
    url = _resolve_own(song)
    if url:
        return url
    src = song.get("source")
    if src not in FALLBACK_SOURCES:
        raise RuntimeError("该曲目没有可用的播放地址")
    url = _resolve_via_parse_api(song)
    if url:
        return url
    for cand in _pick_fallback_candidates(song):
        url = _resolve_own(cand)
        if url:
            return url
    raise RuntimeError("这首歌暂时取不到播放地址（各源都试过了，可能需要会员或已下架）")


def _play_headers_for_source(source):
    """插件 Platform.playHeaders：按来源给播放器带 UA / Referer"""
    h = {"User-Agent": MIGU_UA if source == "migu" else UA}
    ref = {
        "migu": "https://music.migu.cn/",
        "netease": "http://music.163.com/",
        "qq": "https://y.qq.com/",
        "kugou": "https://www.kugou.com/",
        "bilibili": "https://www.bilibili.com/",
    }.get(source or "")
    if ref:
        h["Referer"] = ref
    return h


def _play_headers_for_url(url, source):
    """无损解析返回的直链可能来自别的站（如 QQ 歌解析成酷我 FLAC），按实际域名给 Referer"""
    host = (urlparse(url or "").hostname or "").lower()
    if "kuwo.cn" in host:
        return {"User-Agent": UA, "Referer": "https://www.kuwo.cn/"}
    if "126.net" in host or "163.com" in host:
        return {"User-Agent": UA, "Referer": "http://music.163.com/"}
    if "qq.com" in host:
        return {"User-Agent": UA, "Referer": "https://y.qq.com/"}
    if "migu.cn" in host:
        return {"User-Agent": MIGU_UA, "Referer": "https://music.migu.cn/"}
    if "bilibili" in host or "bilivideo" in host:
        return {"User-Agent": UA, "Referer": "https://www.bilibili.com/"}
    return _play_headers_for_source(source)


# ============================ 歌词 ============================

def _ts_ms(ms):
    try:
        ms = int(ms)
    except Exception:
        return "[00:00.00]"
    if ms < 0:
        ms = 0
    return "[%02d:%02d.%02d]" % (ms // 60000, (ms // 1000) % 60, (ms % 1000) // 10)


def _lrc_drop_placeholder(t):
    """插件 dropPlaceholderTranslation：丢掉只有标点/空白的翻译行"""
    t = (t or "").strip()
    if not t:
        return ""
    if not re.search(r"[0-9A-Za-z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", t):
        return ""
    return t


def _merge_lrc(main, trans):
    """把翻译层按时间戳并到主歌词行尾（插件 mergeLyricLayers 的简化版）"""
    main = (main or "").replace("\r", "").strip()
    trans = (trans or "").replace("\r", "").strip()
    if not main:
        return trans
    if not trans:
        return main
    tmap = {}
    for line in trans.split("\n"):
        m = re.match(r"^\s*((?:\[\d{1,2}:\d{1,2}(?:[.:]\d{1,3})?\])+)\s*(.*)$", line)
        if not m:
            continue
        txt = _lrc_drop_placeholder(m.group(2))
        if not txt:
            continue
        for tag in re.findall(r"\[\d{1,2}:\d{1,2}(?:[.:]\d{1,3})?\]", m.group(1)):
            key = re.sub(r"[\[\]]", "", tag)
            key = re.sub(r"[.:](\d{1,3})$", lambda x: "." + x.group(1)[:2].ljust(2, "0"), key)
            tmap[key] = txt
    if not tmap:
        return main
    used = set()
    out = []
    for line in main.split("\n"):
        m = re.match(r"^\s*\[(\d{1,2}:\d{1,2}(?:[.:]\d{1,3})?)\]\s*(.*)$", line)
        if m:
            key = re.sub(r"[.:](\d{1,3})$", lambda x: "." + x.group(1)[:2].ljust(2, "0"), m.group(1))
            if key in tmap:
                used.add(key)
                body = m.group(2).strip()
                tr = tmap[key]
                if tr and tr != body:
                    line = "[%s]%s  //  %s" % (m.group(1), body, tr)
        out.append(line)
    rest = [(k, v) for k, v in tmap.items() if k not in used]
    if rest:
        out.append("")
        for k, v in sorted(rest):
            out.append("[%s]%s" % (k, v))
    return "\n".join(out)


def _yrc_to_lrc(text):
    text = (text or "").strip()
    if not text:
        return ""
    out = []
    for line in text.replace("\r", "").split("\n"):
        m = re.match(r"^\s*\[(\d+),(\d+)\](.*)$", line)
        if not m:
            out.append(line)
            continue
        ms = _to_int(m.group(1))
        body = re.sub(r"\(\d+,\d+(?:,-?\d+)?\)", "", m.group(3))
        if body.strip():
            out.append(_ts_ms(ms) + body)
    return "\n".join(out)


def _lyric_netease(song):
    lid = _to_int(song.get("lyricId") or song.get("id"))
    if not lid:
        return ""
    j = _weapi_post("https://music.163.com/weapi/song/lyric",
                    {"csrf_token": "", "id": lid, "lv": -1, "tv": -1, "rv": -1, "yv": -1},
                    {"Referer": "http://music.163.com/"}, timeout=8)
    if not isinstance(j, dict):
        return ""

    def field(k):
        v = j.get(k)
        if isinstance(v, dict):
            return v.get("lyric") or ""
        return ""

    yrc = _yrc_to_lrc(field("yrc"))
    lrc = (field("lrc") or "").strip()
    trans = (field("tlyric") or "").strip()
    base = yrc if yrc.strip() else lrc
    if not base:
        return ""
    return _merge_lrc(base, trans)


_QQ_LYRIC_COMM = {
    "ct": 11, "cv": "1003006", "v": "1003006", "os_ver": "15", "phonetype": "24122RKC7C",
    "rom": "Redmi/miro/miro:15/AE3A.240806.005/OS2.0.105.0.VOMCNXM:user/release-keys",
    "tmeAppID": "qqmusiclight", "nettype": "NETWORK_WIFI", "udid": "0", "uid": "0", "sid": "",
    "loginUin": "0", "platform": "yqq.json", "needNewCode": 0,
}


def _b64(s):
    return base64.b64encode((s or "").encode("utf-8")).decode("ascii")


def _qq_song_id_by_mid(mid):
    """插件 NativeProviders.fetchQqDetail：songmid → 数字 songID"""
    q = urlencode({"songmid": mid, "format": "json"})
    j = _get_json("https://c.y.qq.com/v8/fcg-bin/fcg_play_single_song.fcg?" + q,
                  {"Referer": "http://m.y.qq.com", "User-Agent": QQ_LYRIC_UA}, timeout=7)
    if isinstance(j, dict):
        arr = j.get("data") or []
        if arr and isinstance(arr[0], dict):
            return _first(arr[0].get("id"))
    return ""


def _lyric_qq(song):
    sid = _first(song.get("lyricId"))
    if not sid.isdigit():
        sid = ""
        mid = _first(song.get("id"))
        if mid:
            sid = _qq_song_id_by_mid(mid)
    if not sid or not sid.isdigit():
        return ""
    param = {
        "albumName": _b64(song.get("album")), "crypt": 0, "ct": 19, "cv": 2111,
        "interval": int(_to_int(song.get("duration")) / 1000), "lrc_t": 0,
        "qrc": 0, "qrc_t": 0, "roma": 1, "roma_t": 0,
        "singerName": _b64(song.get("artist")), "songID": int(sid),
        "songName": _b64(song.get("title")), "trans": 1, "trans_t": 0, "type": 0,
    }
    body = {"comm": _QQ_LYRIC_COMM, "request": {
        "method": "GetPlayLyricInfo", "module": "music.musichallSong.PlayLyricInfo", "param": param}}
    j = _post_json("https://u.y.qq.com/cgi-bin/musicu.fcg", body,
                   {"Referer": "https://y.qq.com/portal/player.html", "User-Agent": QQ_LYRIC_UA}, timeout=8)
    if not isinstance(j, dict):
        return ""
    req = j.get("request") or {}
    if _to_int(req.get("code"), -1) != 0:
        return ""
    data = req.get("data") or {}

    def dec64(v):
        v = _first(v)
        if not v:
            return ""
        try:
            raw = base64.b64decode(v + "=" * (-len(v) % 4))
            s = raw.decode("utf-8")
            if re.search(r"\[\d{1,2}:\d{1,2}", s) or "[ti:" in s:
                return s
        except Exception:
            pass
        return ""

    main = dec64(data.get("lyric"))
    if not main:
        return ""
    trans = dec64(data.get("trans"))
    return _merge_lrc(main, trans)


_KRC_KEY = [0x40, 0x47, 0x61, 0x77, 0x5e, 0x32, 0x74, 0x47, 0x51, 0x36, 0x31, 0x2d, 0xce, 0xd2, 0x6e, 0x69]


def _decode_krc(content):
    """插件 NativeProviders.decodeKrc：base64 → 去前 4 字节 → 循环 XOR KRC_KEY → zlib"""
    try:
        raw = base64.b64decode(content + "=" * (-len(content) % 4))
    except Exception:
        return ""
    if len(raw) < 4:
        return ""
    data = bytes(b ^ _KRC_KEY[i % len(_KRC_KEY)] for i, b in enumerate(raw[4:]))
    z = _zlib_inflate(data)
    if not z:
        return ""
    return z.decode("utf-8", "replace")


def _krc_to_lrc(text):
    """KRC 明文（行首 [startMs,durMs]，行内 <offset,dur,...> 字级标签）→ 标准 LRC"""
    out = []
    for line in (text or "").lstrip("\ufeff").replace("\r", "").split("\n"):
        s = line.strip()
        if not s:
            continue
        s2 = re.sub(r"<(-?\d+),(-?\d+)(?:,-?\d+)?>", "", s)
        m = re.match(r"^\[(\d+),(\d+)\](.*)$", s2)
        if m:
            body = m.group(3).strip()
            if body:
                out.append(_ts_ms(_to_int(m.group(1))) + body)
            continue
        if re.match(r"^\[\d{1,2}:\d{1,2}(?:[.:]\d{1,3})?\]", s2):
            if not s2.split("]", 1)[1].strip():
                continue
        out.append(s2)
    return "\n".join(out).strip()


def _lyric_kugou(song):
    h = _first(song.get("lyricId"), song.get("id"))
    if not h:
        return ""
    dur = _to_int(song.get("duration"))
    u = "https://krcs.kugou.com/search?ver=1&client=mobi&duration=%d&hash=%s&album_audio_id=" % (dur, quote(h, safe=""))
    hdr = {"Referer": "https://m.kugou.com", "User-Agent": IPHONE_UA}
    j = _get_json(u, hdr, timeout=7)
    cand = []
    if isinstance(j, dict):
        cand = j.get("candidates") or []
    if not cand:
        return ""
    cid, ak = "", ""
    for c in cand:
        if isinstance(c, dict) and c.get("id") and c.get("accesskey"):
            cid, ak = str(c.get("id")), str(c.get("accesskey"))
            break
    if not cid:
        return ""
    du = "https://lyrics.kugou.com/download?ver=1&client=pc&id=%s&accesskey=%s&fmt=krc&charset=utf8" % (
        cid, quote(ak, safe=""))
    st, hd, body = _req(du, "GET", hdr, timeout=7)
    if st != 200:
        return ""
    j = _json_loads(body)
    if not isinstance(j, dict):
        return ""
    content = _first(j.get("content"))
    if not content:
        return ""
    fmt = _first(j.get("fmt")).lower()
    ctype = _to_int(j.get("contenttype"))
    if fmt == "lrc" or ctype == 1:
        try:
            raw = base64.b64decode(content + "=" * (-len(content) % 4))
            text = raw.decode("utf-8", "replace")
        except Exception:
            text = ""
    else:
        text = _decode_krc(content)
    if not text.strip():
        return ""
    return _krc_to_lrc(text)


def _xor_yeelion(data):
    k = b"yeelion"
    return bytes(data[i] ^ k[i % len(k)] for i in range(len(data)))


_KW_LINE_RE = re.compile(r"^\[(\d{2}):(\d{2})\.(\d{3})\](.*)$")
_KW_TAG_RE = re.compile(r"^\[[A-Za-z]+:[^\]]*\]$")
_KW_WORD_RE = re.compile(r"<(-?\d+),(-?\d+)(?:,-?\d+)?>([^<]*)")


def _convert_kuwo_new_lyric(text):
    """插件 Platform.convertKuwoNewLyric 的简化版：字级标签 <offset,dur> 拼回整行文本"""
    out = []
    for line in (text or "").lstrip("\ufeff").replace("\r", "").split("\n"):
        s = line.strip()
        if not s:
            continue
        if s.startswith("[kuwo:"):
            continue
        if _KW_TAG_RE.match(s):
            if s.startswith(("[ti:", "[ar:", "[al:")):
                out.append(s)
            continue
        m = _KW_LINE_RE.match(s)
        if not m:
            continue
        words = [w[2] for w in _KW_WORD_RE.findall(m.group(4))]
        if words:
            body = "".join(words).strip()
        else:
            body = re.sub(r"<[^>]*>", "", m.group(4)).strip()
        if not body:
            continue
        out.append("[%s:%s.%s]%s" % (m.group(1), m.group(2), m.group(3)[:2], body))
    return "\n".join(out)


def _kuwo_lrc_fallback(rid):
    """插件 Platform.kuwoLyrics 回退：m.kuwo.cn newh5/singles/songinfoandlrc 的 lrclist"""
    j = _get_json("https://m.kuwo.cn/newh5/singles/songinfoandlrc?httpsStatus=1&musicId=" + quote(str(rid), safe=""),
                  {"Referer": "https://m.kuwo.cn/"}, timeout=7)
    if not isinstance(j, dict):
        return ""
    lst = ((j.get("data") or {}).get("lrclist")) or []
    rows = []
    for it in lst:
        if not isinstance(it, dict):
            continue
        lyric = _first(it.get("lineLyric"))
        if not lyric:
            continue
        try:
            t = float(it.get("time") or 0)
        except Exception:
            t = 0.0
        rows.append((t, lyric))
    if not rows:
        return ""
    rows.sort(key=lambda x: x[0])
    merged = []
    for t, ly in rows:
        ts = _to_int(t * 1000)
        if merged and merged[-1][0] == ts:
            merged[-1] = (ts, merged[-1][1] + " / " + ly)
        else:
            merged.append((ts, ly))
    return "\n".join(_ts_ms(ts) + ly for ts, ly in merged)


def _lyric_kuwo(song):
    rid = _first(song.get("lyricId"), song.get("id"))
    if not rid:
        return ""
    payload = "user=12345,web,web,web&requester=localhost&req=1&rid=MUSIC_" + rid + "&lrcx=1"
    enc = base64.b64encode(_xor_yeelion(payload.encode("utf-8"))).decode("ascii")
    url = "http://newlyric.kuwo.cn/newlyric.lrc?" + enc
    st, hd, body = _req(url, "GET", {"Referer": "http://www.kuwo.cn/"}, timeout=8)
    text = ""
    if st == 200 and body:
        if body[:10] == b"tp=content":
            i = body.find(b"\r\n\r\n")
            if i > 0:
                z = _zlib_inflate(body[i + 4:])
                if z:
                    b64txt = re.sub(r"\s+", "", z.decode("latin1", "replace"))
                    try:
                        raw = base64.b64decode(b64txt + "=" * (-len(b64txt) % 4))
                        text = _xor_yeelion(raw).decode("gb18030", "replace")
                    except Exception:
                        text = ""
        else:
            text = body.decode("utf-8", "replace")
    if text.strip():
        lrc = _convert_kuwo_new_lyric(text)
        if lrc.strip():
            return lrc
    try:
        return _kuwo_lrc_fallback(rid)
    except Exception:
        return ""


_MIGU_META_KEYS = ("歌曲名", "歌手名", "作词", "作曲", "编曲", "制作人")


def _drop_migu_meta(text):
    """插件 Platform.dropMiguLyricMeta：去掉 [mm:ss.xx] 后面的 作词/作曲/编曲... 元信息行"""
    out = []
    for line in (text or "").replace("\r", "").split("\n"):
        s = line.strip()
        if not s:
            continue
        body = s[s.index("]") + 1:] if "]" in s else s
        t = body.strip().lstrip("<").strip()
        if any(t.startswith(k) for k in _MIGU_META_KEYS):
            continue
        out.append(s)
    return "\n".join(out)


def _lyric_migu(song):
    lid = _first(song.get("lyricId"))
    if not lid:
        return ""
    j = _get_json("http://c.musicapp.migu.cn/MIGUM2.0/v1.0/content/resourceinfo.do?resourceType=2&resourceId=" + quote(lid, safe=""),
                  {"Referer": "http://music.migu.cn/"}, timeout=8)
    res = []
    if isinstance(j, dict):
        res = j.get("resource") or []
    if not res or not isinstance(res[0], dict):
        return ""
    obj = res[0]
    lrc_url = _first(obj.get("lrcUrl"), obj.get("lyricUrl"))
    if not lrc_url:
        return ""
    if lrc_url.startswith("http://"):
        lrc_url = "https://" + lrc_url[7:]
    hdr = {"Referer": "https://y.migu.cn/"}
    st, hd, body = _req(lrc_url, "GET", hdr, timeout=8)
    if st != 200 or not body:
        return ""
    main = _drop_migu_meta(body.decode("utf-8", "replace"))
    trans = ""
    trc_url = _first(obj.get("trcUrl"))
    if trc_url:
        if trc_url.startswith("http://"):
            trc_url = "https://" + trc_url[7:]
        try:
            st2, hd2, b2 = _req(trc_url, "GET", hdr, timeout=7)
            if st2 == 200 and b2:
                trans = _drop_migu_meta(b2.decode("utf-8", "replace"))
        except Exception:
            trans = ""
    if not main.strip():
        return trans
    return _merge_lrc(main, trans)


def _fetch_lyric(song):
    src = song.get("source")
    try:
        if src == "netease":
            return _lyric_netease(song)
        if src == "qq":
            return _lyric_qq(song)
        if src == "kugou":
            return _lyric_kugou(song)
        if src == "kuwo":
            return _lyric_kuwo(song)
        if src == "migu":
            return _lyric_migu(song)
    except Exception:
        return ""
    return ""


# ============================ 歌曲 token / 卡片 ============================

def _token(song):
    compact = {
        "s": song.get("source") or "", "i": song.get("id") or "", "t": song.get("title") or "",
        "a": song.get("artist") or "", "al": song.get("album") or "", "c": song.get("cover") or "",
        "d": _to_int(song.get("duration")), "l": song.get("lyricId") or "", "u": song.get("uri") or "",
        "v": 1 if song.get("vip") else 0,
    }
    raw = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "mm:" + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _detoken(tok):
    try:
        s = str(tok or "").strip()
        if s.startswith("mm:"):
            s = s[3:]
        s += "=" * (-len(s) % 4)
        raw = base64.urlsafe_b64decode(s.encode("ascii"))
        d = json.loads(raw.decode("utf-8"))
        if not isinstance(d, dict) or not d.get("s") or not d.get("i"):
            return None
        return {
            "source": d.get("s") or "", "id": d.get("i") or "", "title": d.get("t") or "",
            "artist": d.get("a") or "", "album": d.get("al") or "", "cover": d.get("c") or "",
            "duration": _to_int(d.get("d")), "lyricId": d.get("l") or "", "uri": d.get("u") or "",
            "vip": bool(d.get("v")),
        }
    except Exception:
        return None


def _remarks(song):
    parts = [SOURCE_LABEL.get(song.get("source"), song.get("source") or "")]
    if song.get("vip"):
        parts.append("VIP")
    d = _fmt_duration(song.get("duration"))
    if d:
        parts.append(d)
    return " · ".join([p for p in parts if p])


def _card(song):
    label = SOURCE_LABEL.get(song.get("source"), "")
    content = " / ".join([x for x in [song.get("artist") or "", song.get("album") or ""] if x])
    return {
        "vod_id": _token(song),
        "vod_name": song.get("title") or "未知歌曲",
        "vod_pic": song.get("cover") or "",
        "vod_remarks": _remarks(song),
        "vod_actor": song.get("artist") or "",
        "vod_content": content,
        "vod_lang": label,
        "style": {"type": "list"},
    }


# ============================ 搜索聚合（插件 Platform.search） ============================

def _search_score(kw, song):
    title = song.get("title") or ""
    artist = song.get("artist") or ""
    nk, nt, na = _cmp_norm(kw), _cmp_norm(title), _cmp_norm(artist)
    sc = 0.0
    if nk and nt:
        if nt == nk:
            sc += 3.0
        elif nk in nt or nt in nk:
            sc += 2.2
    toks = _word_tokens(kw)
    if toks:
        hit_t = sum(1 for t in toks if t in nt)
        hit_a = sum(1 for t in toks if t in na)
        sc += 1.3 * hit_t / float(len(toks)) + 1.4 * hit_a / float(len(toks))
        if len(toks) > 1 and all((t in nt) or (t in na) for t in toks):
            sc += 0.4
    if nk and na and nk == na:
        sc += 1.0
    src = song.get("source")
    sc += {"netease": 0.16, "qq": 0.15, "kugou": 0.14, "kuwo": 0.13, "migu": 0.12,
           "bilibili": 0.05, "radio": -0.8}.get(src, 0.0)
    return sc


def _search_all(kw, sources=None, n=PER_SOURCE):
    """并发搜各源（插件 SEARCH_POOL + 总超时 + 5 分钟结果缓存）"""
    kw = (kw or "").strip()
    if not kw:
        return []
    srcs = [s for s in SEARCH_ORDER if (sources is None or s in sources)]
    if not srcs:
        return []
    key = kw + "|" + ",".join(srcs) + "|" + str(n)
    now = time.time()
    with _CACHE_LOCK:
        hit = _SEARCH_CACHE.get(key)
        if hit and now - hit[0] < SEARCH_TTL:
            return list(hit[1])
    results = {}

    def work(src):
        try:
            results[src] = _search_provider(src, kw, n)
        except Exception:
            results[src] = []

    threads = []
    for s in srcs:
        t = threading.Thread(target=work, args=(s,))
        t.daemon = True
        t.start()
        threads.append(t)
    deadline = time.time() + 12.0
    for t in threads:
        left = deadline - time.time()
        if left <= 0:
            break
        t.join(left)
    items, seen = [], set()
    for s in srcs:
        for it in results.get(s) or []:
            k = (it.get("source"), it.get("id"))
            if k in seen or not it.get("title"):
                continue
            seen.add(k)
            items.append(it)
    items.sort(key=lambda x: -_search_score(kw, x))
    with _CACHE_LOCK:
        _SEARCH_CACHE[key] = (now, items)
        if len(_SEARCH_CACHE) > SEARCH_CACHE_MAX:
            for k in sorted(_SEARCH_CACHE.keys(), key=lambda x: _SEARCH_CACHE[x][0])[:len(_SEARCH_CACHE) - SEARCH_CACHE_MAX]:
                _SEARCH_CACHE.pop(k, None)
    return items


_SEARCH_CACHE = {}
_CACHE_LOCK = threading.Lock()


# ==================== 分类 / 榜单：取数与卡片（独立实现） ====================

def _cat_cached(key, ttl, loader):
    now = time.time()
    hit = _CAT_CACHE.get(key)
    if hit and hit[0] > now:
        return hit[1]
    try:
        val = loader()
    except Exception:
        val = None
    if val:
        _CAT_CACHE[key] = (now + ttl, val)
        if len(_CAT_CACHE) > 300:
            old = sorted(_CAT_CACHE, key=lambda x: _CAT_CACHE[x][0])[:len(_CAT_CACHE) - 300]
            for k in old:
                _CAT_CACHE.pop(k, None)
    return val or []


def _https(u):
    s = _first(u)
    if s.startswith("//"):
        return "https:" + s
    if s.startswith("http://"):
        return "https://" + s[7:]
    return s


def _cat_token(payload):
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "mmc:" + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _cat_detoken(tok):
    try:
        s = str(tok or "").strip()
        if s.startswith("mmc:"):
            s = s[4:]
        s += "=" * (-len(s) % 4)
        d = json.loads(base64.urlsafe_b64decode(s.encode("ascii")).decode("utf-8"))
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _xcard(kind, cid, title, cover, note="", extra=None):
    """合集卡：歌单/榜单/专辑/歌手/电台/曲风/整榜连播"""
    payload = {"k": kind, "i": str(cid or ""), "t": str(title or "未命名"),
               "c": str(cover or "")}
    if extra:
        payload.update(extra)
    return {
        "vod_id": _cat_token(payload),
        "vod_name": str(title or "未命名"),
        "vod_pic": _https(cover),
        "vod_remarks": str(note or ""),
        "vod_actor": "",
        "vod_content": "",
        "vod_lang": "榜单" if kind == "bang" else "网易云",
        "style": {"type": "rect"},
    }


def _ne_api(path, params=None):
    q = urlencode([(k, v) for k, v in (params or {}).items() if v not in (None, "")])
    url = "https://music.163.com" + path + (("?" + q) if q else "")
    j = _get_json(url, {"Referer": "https://music.163.com/", "User-Agent": UA,
                        "Cookie": "os=pc; appver=2.9.7"}, timeout=8)
    return j if isinstance(j, dict) else {}


def _ne_norm_song(raw):
    if not isinstance(raw, dict):
        return None
    if isinstance(raw.get("mainSong"), dict):      # 电台节目包了一层 mainSong
        raw = raw["mainSong"]
    sid = _first(raw.get("id"))
    title = _clean_text(raw.get("name"))
    if not sid or not title:
        return None
    ar = raw.get("ar") or raw.get("artists") or []
    if not ar and isinstance(raw.get("artist"), dict):
        ar = [raw["artist"]]
    names = []
    for a in ar:
        nm = _first(a.get("name")) if isinstance(a, dict) else ""
        if nm and nm not in names:
            names.append(nm)
    al = raw.get("al") or raw.get("album") or {}
    if not isinstance(al, dict):
        al = {}
    dur = _to_int(raw.get("dt"), _to_int(raw.get("duration")))
    fee = _to_int(raw.get("fee"))
    return {
        "source": "netease", "id": sid, "title": title,
        "artist": " / ".join(names), "album": _clean_text(al.get("name")),
        "cover": _https(_first(al.get("picUrl"), raw.get("cover"))),
        "duration": dur, "vip": fee != 0, "lyricId": sid, "uri": "",
    }


def _ne_norm_many(rows):
    out, seen = [], set()
    for x in rows or []:
        it = _ne_norm_song(x)
        if it and it["id"] not in seen:
            seen.add(it["id"])
            out.append(it)
    return out


def _ne_tags():
    def load():
        d = _ne_api("/api/playlist/catalogue")
        names = []
        for x in d.get("sub") or []:
            nm = _first(x.get("name")) if isinstance(x, dict) else ""
            if nm and nm not in names:
                names.append(nm)
        tags = ["全部"] + [n for n in names if n != "全部"]
        return tags if len(tags) > 1 else list(NE_TAGS_FALLBACK)
    return _cat_cached("ne:tags", CAT_CACHE_TTL, load) or list(NE_TAGS_FALLBACK)


def _ne_charts():
    def load():
        d = _ne_api("/api/toplist/detail")
        out = []
        for x in d.get("list") or []:
            if not isinstance(x, dict) or not x.get("id") or not x.get("name"):
                continue
            out.append({"id": str(x["id"]), "name": str(x["name"]),
                        "cover": _https(_first(x.get("coverImgUrl"))),
                        "note": str(x.get("updateFrequency") or "")})
        return out
    return _cat_cached("ne:charts", CAT_CACHE_TTL, load)


def _ne_bang(pid, page=1):
    key = ("ne", str(pid), int(page))

    def load():
        rows = []
        for api in ("https://music.163.com/api/v6/playlist/detail?id=%s&n=1000" % pid,
                    "https://music.163.com/api/playlist/detail?id=%s" % pid):
            d = _get_json(api, {"Referer": "https://music.163.com/", "User-Agent": UA,
                                "Cookie": "os=pc; appver=2.9.7"}, timeout=8)
            if not isinstance(d, dict):
                continue
            rows = (((d.get("playlist") or {}).get("tracks")) or
                    ((d.get("result") or {}).get("tracks")) or [])
            if rows:
                break
        return _ne_norm_many(rows)

    return _cat_cached(key, CAT_BANG_TTL, load)


def _ne_daily_items(section, page=1):
    day = time.strftime("%Y-%m-%d")
    key = ("ne:daily", section, int(page), day)

    def load():
        charts = _ne_charts()
        if not charts:
            return []
        seed = "%s:%s:%s" % (day, section, page)
        rng = random.Random(hashlib.md5(seed.encode("utf-8")).hexdigest())
        pool = list(charts)
        rng.shuffle(pool)
        picks = pool[:3] if section == "brush" else pool[:2]
        songs = []
        for c in picks:
            songs.extend(_ne_bang(c["id"], 1))
        rng2 = random.Random(hashlib.md5((seed + ":songs").encode("utf-8")).hexdigest())
        rng2.shuffle(songs)
        # 每日推荐/Daily30 是单页，刷歌可以多翻几页
        return songs[:COLL_MAX if section == "brush" else PAGE_LIMIT - 1]

    return _cat_cached(key, CAT_CACHE_TTL, load)


def _bang_items(kind, bid, pg="1"):
    """各平台榜单 → mymusic 统一歌曲结构；返回 (songs, more)"""
    page = max(1, _to_int(pg, 1))
    limit = PAGE_LIMIT
    key = (kind, str(bid), page)
    if kind == "ne":
        return _ne_bang(bid, page), True
    if kind == "kw":
        def load():
            url = ("https://wapi.kuwo.cn/api/www/bang/bang/musicList?" +
                   urlencode({"bangId": bid, "pn": page, "rn": limit, "httpsStatus": 1}))
            d = _get_json(url, {"Referer": "https://www.kuwo.cn/", "User-Agent": UA,
                                "Cookie": "kw_token=abc"}, timeout=8)
            rows = (((d or {}).get("data") or {}).get("musicList")) or []
            out = []
            for x in rows:
                if not isinstance(x, dict):
                    continue
                rid = _first(x.get("musicrid")).replace("MUSIC_", "")
                if not rid:
                    continue
                out.append({
                    "source": "kuwo", "id": rid,
                    "title": _clean_text(x.get("name")) or "未知歌曲",
                    "artist": _clean_text(x.get("artist")),
                    "album": _clean_text(x.get("album")),
                    "cover": _https(_first(x.get("pic"), x.get("albumpic"))),
                    "duration": _to_int(x.get("duration")) * 1000,
                    "vip": False, "lyricId": rid, "uri": "",
                })
            return out
        return _cat_cached(key, CAT_BANG_TTL, load), True
    if kind == "qq":
        def load():
            body = {"comm": {"ct": 24, "cv": 0},
                    "req_1": {"module": "musicToplist.ToplistInfoServer", "method": "GetDetail",
                              "param": {"topId": _to_int(bid), "offset": (page - 1) * limit,
                                        "num": limit}}}
            d = _post_json("https://u.y.qq.com/cgi-bin/musicu.fcg", body,
                           {"Referer": "https://y.qq.com/", "User-Agent": UA}, timeout=8)
            rows = ((((d or {}).get("req_1") or {}).get("data") or {}).get("songInfoList")) or []
            out = []
            for x in rows:
                if not isinstance(x, dict):
                    continue
                mid = _first(x.get("mid"))
                if not mid:
                    continue
                al = x.get("album") or {}
                am = _first(al.get("mid")) if isinstance(al, dict) else ""
                cover = _first(x.get("cover")) or (
                    "https://y.gtimg.cn/music/photo_new/T002R300x300M000%s.jpg" % am if am else "")
                out.append({
                    "source": "qq", "id": mid,
                    "title": _clean_text(_first(x.get("name"), x.get("title"))) or "未知歌曲",
                    "artist": _clean_text(" / ".join(
                        str(a.get("name") or "") for a in (x.get("singer") or [])
                        if isinstance(a, dict) and a.get("name"))),
                    "album": _clean_text(al.get("name")) if isinstance(al, dict) else "",
                    "cover": _https(cover), "duration": _to_int(x.get("interval")) * 1000,
                    "vip": bool(((x.get("pay") or {}).get("pay_play")) if isinstance(x.get("pay"), dict) else 0),
                    "lyricId": str(x.get("id") or ""), "uri": "",
                })
            return out
        return _cat_cached(key, CAT_BANG_TTL, load), True
    if kind == "kg":
        def load():
            url = ("https://mobiles.kugou.com/api/v3/rank/song?" +
                   urlencode({"rankid": bid, "page": page, "pagesize": limit}))
            d = _get_json(url, {"Referer": "https://www.kugou.com/", "User-Agent": UA}, timeout=8)
            rows = (((d or {}).get("data") or {}).get("info")) or []
            out = []
            for x in rows:
                if not isinstance(x, dict):
                    continue
                h = _first(x.get("hash")).upper()
                if not h:
                    continue
                fn = str(x.get("filename") or "")
                title = _clean_text(_first(x.get("songname"))) or _clean_text(fn.partition(" - ")[2] or fn)
                if not title:
                    continue
                names = [str(a.get("author_name") or "") for a in (x.get("authors") or [])
                         if isinstance(a, dict) and a.get("author_name")]
                pic = str(x.get("album_sizable_cover") or "").replace("{size}", "500")
                out.append({
                    "source": "kugou", "id": h, "title": title,
                    "artist": _clean_text(" / ".join(names)) or _clean_text(fn.partition(" - ")[0]),
                    "album": "", "cover": _https(pic),
                    "duration": _to_int(x.get("duration")) * 1000,
                    "vip": False, "lyricId": h, "uri": "",
                })
            return out
        total = 0
        try:
            url0 = ("https://mobiles.kugou.com/api/v3/rank/song?" +
                    urlencode({"rankid": bid, "page": page, "pagesize": limit}))
            dd = _get_json(url0, {"Referer": "https://www.kugou.com/", "User-Agent": UA}, timeout=8)
            total = _to_int(((dd or {}).get("data") or {}).get("total"))
        except Exception:
            pass
        return _cat_cached(key, CAT_BANG_TTL, load), bool(total and page * limit < total)
    if kind == "mg":
        def load():
            url = ("https://app.c.nf.migu.cn/bmw/rank/rank-info/v1.0?" +
                   urlencode({"rankId": bid, "pageNo": page, "pageSize": limit}))
            d = _get_json(url, {"Referer": "https://m.music.migu.cn/", "User-Agent": UA}, timeout=8)
            rows = (((d or {}).get("data") or {}).get("contents")) or []
            out = []
            for x in rows:
                if not isinstance(x, dict):
                    continue
                cid = _first(x.get("resId"))
                if not cid:
                    continue
                sd = x.get("songData")
                if isinstance(sd, str):
                    sd = _json_loads(sd)
                if not isinstance(sd, dict):
                    sd = {}
                sid = "|".join([cid, _first(x.get("resType")) or "2",
                                _first(x.get("copyrightId"), sd.get("copyrightId")),
                                _first(x.get("songId"), sd.get("songId")),
                                _first(sd.get("albumId"))])
                out.append({
                    "source": "migu", "id": sid,
                    "title": _clean_text(_first(x.get("txt"), sd.get("songName"))) or "未知歌曲",
                    "artist": _clean_text(x.get("txt2")),
                    "album": _clean_text(sd.get("album")),
                    "cover": _https(_first(x.get("img"), sd.get("img1"))),
                    "duration": _to_int(sd.get("duration")) * 1000,
                    "vip": bool(x.get("vip")), "lyricId": cid, "uri": "",
                })
            return out
        return _cat_cached(key, CAT_BANG_TTL, load), True
    return [], False


def _cat_page(cards, pg, more=False, presliced=False, limit=PAGE_LIMIT):
    page = max(1, _to_int(pg, 1))
    cards = list(cards or [])
    if presliced:
        return {
            "list": cards[:limit], "page": page,
            "pagecount": page + 1 if more else page,
            "limit": limit,
            "total": page * limit if more else (page - 1) * limit + len(cards),
        }
    start = (page - 1) * limit
    pages = max(1, (len(cards) + limit - 1) // limit)
    return {
        "list": cards[start:start + limit], "page": page,
        "pagecount": page + 1 if more and page >= pages else pages,
        "limit": limit, "total": len(cards),
    }


def _ne_section(section, pg, extend):
    page = max(1, _to_int(pg, 1))
    ext = extend if isinstance(extend, dict) else {}
    limit = PAGE_LIMIT
    if section in ("daily", "daily30", "brush"):
        songs = _ne_daily_items(section, page)
        cards = []
        if songs:
            label = {"daily": "今日推荐 · 一起听", "daily30": "Daily30 · 一起听",
                     "brush": "刷歌 · 本批一起听"}[section]
            cards.append(_xcard("dailyset", "%s:%s" % (section, page), label,
                                songs[0].get("cover") or "",
                                "%d 首 · 连续播放" % len(songs),
                                extra={"sec": section, "pg": page}))
        cards.extend(_card(s) for s in songs)
        return _cat_page(cards, page, section == "brush" and len(songs) >= COLL_MAX)
    if section == "playlists":
        tag = _first(ext.get("tag")) or "全部"
        d = _ne_api("/api/playlist/list", {"cat": tag, "order": "hot",
                                           "offset": (page - 1) * limit,
                                           "limit": limit, "total": "true"})
        rows = d.get("playlists") or []
        cards = []
        for x in rows:
            if not isinstance(x, dict) or not x.get("id"):
                continue
            creator = x.get("creator") or {}
            who = _first(creator.get("nickname")) if isinstance(creator, dict) else ""
            note = (who + " · " + str(x.get("trackCount") or "") + "首")[:30]
            cards.append(_xcard("playlist", x.get("id"), x.get("name"),
                                x.get("coverImgUrl"), note))
        return _cat_page(cards, page, bool(d.get("more")) or len(rows) >= limit, presliced=True)
    if section == "ranks":
        charts = _ne_charts()
        cards = [_xcard("rank", c["id"], c["name"], c["cover"], c["note"]) for c in charts]
        return _cat_page(cards, page, page * limit < len(charts))
    if section == "new":
        area = _first(ext.get("newArea")) or "0"
        songs = _cat_cached("ne:new:" + area, CAT_CACHE_TTL, lambda: _ne_norm_many(
            _ne_api("/api/v1/discovery/new/songs", {"areaId": area, "total": "true"}).get("data")))
        return _cat_page([_card(s) for s in songs], page, page * limit < len(songs))
    if section == "albums":
        d = _ne_api("/api/album/new", {"limit": limit, "offset": (page - 1) * limit, "area": "ALL"})
        rows = d.get("albums") or []
        cards = []
        for x in rows:
            if not isinstance(x, dict) or not x.get("id"):
                continue
            artist = x.get("artist") or {}
            who = _first(artist.get("name")) if isinstance(artist, dict) else ""
            cards.append(_xcard("album", x.get("id"), x.get("name"), x.get("picUrl"), who[:24]))
        total = _to_int(d.get("total"))
        more = (page * limit < total) if total else len(rows) >= limit
        return _cat_page(cards, page, more, presliced=True)
    if section == "singers":
        cat = _to_int(ext.get("artistCat"), 1001)
        d = _ne_api("/api/artist/list", {"categoryCode": cat, "initial": -1,
                                         "offset": (page - 1) * limit, "limit": limit})
        rows = d.get("artists") or []
        cards = []
        for x in rows:
            if not isinstance(x, dict) or not x.get("id"):
                continue
            note = ("%s 首歌曲" % x.get("musicSize")) if x.get("musicSize") else "网易云歌手"
            cards.append(_xcard("singer", x.get("id"), x.get("name"),
                                x.get("picUrl") or x.get("img1v1Url"), note))
        return _cat_page(cards, page, bool(d.get("more")) or len(rows) >= limit, presliced=True)
    if section == "dj":
        def load():
            d = _ne_api("/api/djradio/recommend/v1")
            out = []
            for x in d.get("djRadios") or []:
                if not isinstance(x, dict) or not x.get("id"):
                    continue
                dj = x.get("dj") or {}
                who = _first(dj.get("nickname")) if isinstance(dj, dict) else ""
                out.append(_xcard("dj", x.get("id"), x.get("name"), x.get("picUrl"),
                                  ("DJ · " + who)[:26]))
            return out
        cards = _cat_cached("ne:dj", CAT_CACHE_TTL, load)
        return _cat_page(cards, page, page * limit < len(cards))
    if section == "styles":
        def load():
            d = _ne_api("/api/tag/list/get")
            out, seen = [], set()

            def walk(rows, depth):
                if depth > 2 or not isinstance(rows, list):
                    return
                for x in rows:
                    if not isinstance(x, dict):
                        continue
                    tid = _first(x.get("tagId"))
                    nm = _first(x.get("tagName"))
                    if tid and nm and tid not in seen:
                        seen.add(tid)
                        out.append(_xcard("style", tid, nm, x.get("picUrl"), "曲风漫游"))
                    walk(x.get("childrenTags"), depth + 1)

            walk(d.get("data"), 0)
            return out
        cards = _cat_cached("ne:styles", CAT_CACHE_TTL, load)
        return _cat_page(cards, page, page * limit < len(cards))
    raise RuntimeError("网易云分区 %s 不存在" % section)


def _collection_detail(payload):
    """合集卡 → 多集详情（点单集播放 / 壳的「播放全部」连播）"""
    kind = str(payload.get("k") or "")
    cid = str(payload.get("i") or "")
    title = str(payload.get("t") or "音乐合集")
    cover = str(payload.get("c") or "")
    if kind == "bang":
        src = str(payload.get("src") or "")
        bid = str(payload.get("bid") or cid)
        songs = []
        for p in range(1, 4):
            got, _ = _bang_items(src, bid, p)
            songs.extend(got)
            if not got:
                break
    elif kind in ("playlist", "rank"):
        songs = _ne_bang(cid, 1)
    elif kind == "album":
        d = _ne_api("/api/v1/album/" + quote(cid))
        songs = _ne_norm_many(d.get("songs"))
        al = d.get("album") or {}
        title = _first(al.get("name"), title)
        cover = _first(al.get("picUrl"), cover)
    elif kind == "singer":
        d = _ne_api("/api/artist/" + quote(cid))
        songs = _ne_norm_many(d.get("hotSongs"))
        title = _first((d.get("artist") or {}).get("name"), title)
    elif kind == "dj":
        d = _ne_api("/api/dj/program/byradio", {"radioId": cid, "offset": 0,
                                                "limit": COLL_MAX, "asc": "false"})
        songs = _ne_norm_many(d.get("programs"))
    elif kind == "style":
        d = _ne_api("/api/style-tag/home/song", {"tagId": cid, "size": COLL_MAX,
                                                 "cursor": 0, "sort": 0})
        songs = _ne_norm_many((d.get("data") or {}).get("songs"))
    elif kind == "dailyset":
        songs = _ne_daily_items(str(payload.get("sec") or "daily"),
                                _to_int(payload.get("pg"), 1))
    else:
        raise RuntimeError("未知的合集类型：%s" % kind)
    eps, seen = [], set()
    for s in songs:
        sid = str(s.get("id") or "")
        if not sid or sid in seen:
            continue
        seen.add(sid)
        name = re.sub(r"[$#\r\n]", " ", "%03d. %s - %s" % (
            len(eps) + 1, s.get("title") or "未知歌曲", s.get("artist") or ""))[:80]
        eps.append(name + "$" + _token(s))
        if len(eps) >= COLL_MAX:
            break
    if not eps:
        raise RuntimeError("该合集没有可用歌曲")
    return {
        "vod_id": _cat_token(payload), "vod_name": title, "vod_pic": _https(cover),
        "vod_type": "音乐合集", "vod_remarks": "%d 首" % len(eps), "vod_actor": "",
        "vod_content": "共 %d 首，点单集播放或用「播放全部」连播" % len(eps),
        "vod_play_from": "音乐合集", "vod_play_url": "#".join(eps),
    }


# ============================ FongMi Spider ============================

class Spider(BaseSpider):

    def init(self, extend=""):
        global _CFG_LOSSLESS, _CFG_CROSS_LOSSLESS, MCP_BASE
        self.extend = extend or ""
        _CFG_LOSSLESS = True
        _CFG_CROSS_LOSSLESS = True
        cfg = {}
        if isinstance(extend, dict):
            cfg = extend
        elif isinstance(extend, str) and extend.strip():
            try:
                d = json.loads(extend)
                if isinstance(d, dict):
                    cfg = d
            except Exception:
                cfg = {}
        if isinstance(cfg, dict):
            v = cfg.get("lossless", cfg.get("flac", "1"))
            _CFG_LOSSLESS = str(v).strip().lower() not in ("0", "false", "off", "no", "关")
            v2 = cfg.get("lossless_cross", cfg.get("cross", "1"))
            _CFG_CROSS_LOSSLESS = str(v2).strip().lower() not in ("0", "false", "off", "no", "关")
            base = _first(cfg.get("mcp_base"), cfg.get("mcp"))
            if base:
                MCP_BASE = base if base.endswith("/") else base + "/"
        return None

    def destroy(self):
        global _BILI_COOKIE
        with _CACHE_LOCK:
            _SEARCH_CACHE.clear()
            _LOSSY_CACHE.clear()
            _CAT_CACHE.clear()
        _BILI_COOKIE = ""
        return None

    def isVideoFormat(self, url):
        return False

    # ---------- 首页 / 分类 ----------

    def homeContent(self, filter=False):
        # 网易云分区（各自带筛选）+ 各平台榜单 + 热词搜索
        classes = [{"type_id": "ne@" + s, "type_name": nm} for s, nm in NE_SECTIONS]
        for kind in ("ne", "qq", "kw", "kg", "mg"):
            classes.append({"type_id": kind, "type_name": BANG_KIND_LABEL[kind] + "榜单"})
        classes.append({"type_id": "hot", "type_name": "热词搜索"})
        filters = {
            "ne@playlists": [{"key": "tag", "name": "歌单分类",
                              "value": [{"n": t, "v": "" if t == "全部" else t} for t in _ne_tags()]}],
            "ne@new": [{"key": "newArea", "name": "新歌地区",
                        "value": [{"n": n, "v": v} for v, n in NE_NEW_AREAS]}],
            "ne@singers": [{"key": "artistCat", "name": "歌手分类",
                            "value": [{"n": n, "v": str(v)} for v, n in NE_ARTIST_CATS]}],
        }
        for kind in ("ne", "qq", "kw", "kg", "mg"):
            prefix = {"ne": "网易云", "qq": "QQ", "kw": "酷我", "kg": "酷狗", "mg": "咪咕"}[kind]
            values = [{"n": name[len(prefix):] if name.startswith(prefix) else name, "v": bid}
                      for name, k, bid in HOME_LISTS if k == kind]
            if values:
                filters[kind] = [{"key": "bang", "name": "榜单", "value": values}]
        src_values = [{"n": "全部", "v": ""}] + [
            {"n": SOURCE_LABEL[s], "v": s} for s in SEARCH_ORDER
        ]
        filters["hot"] = [
            {"key": "word", "name": "热词", "value": [{"n": k, "v": k} for k in HOT_KEYWORDS]},
            {"key": "source", "name": "音源", "value": src_values},
        ]
        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        return {"list": []}

    def categoryContent(self, tid, pg="1", filter=False, extend=None):
        tid = str(tid or "").strip()
        ext = extend
        if not isinstance(ext, dict):
            try:
                ext = json.loads(extend) if isinstance(extend, str) and extend.strip() else {}
            except Exception:
                ext = {}
        ext = ext or {}
        if tid.startswith("ne@"):
            return _ne_section(tid[3:], pg, ext)
        if tid in BANG_KIND_SOURCE:
            bid = _first(ext.get("bang"))
            if not bid:
                bid = next((str(b) for n, k, b in HOME_LISTS if k == tid), "")
            if not bid:
                raise RuntimeError("分类 %s 没有可用榜单" % tid)
            page = max(1, _to_int(pg, 1))
            songs, more = _bang_items(tid, bid, page)
            cards = []
            if page == 1:
                name = next((n for n, k, b in HOME_LISTS if k == tid and str(b) == str(bid)), "榜单")
                first_cover = next((s.get("cover") for s in songs if s.get("cover")), "")
                cards.append(_xcard("bang", bid, "▶ 播放全部 · " + name, first_cover,
                                    "整榜连播", extra={"src": tid, "bid": str(bid)}))
            cards.extend(_card(s) for s in songs)
            return _cat_page(cards, page, more, presliced=True)
        # 热词搜索：tid=hot 时用筛选 word 选词；旧的「热词直接当分类」继续兼容
        kw = tid
        if tid == "hot":
            kw = _first(ext.get("word")) or HOT_KEYWORDS[0]
        src = _first(ext.get("source"))
        sources = [src] if src in SEARCH_ORDER else None
        items = _search_all(kw, sources, PER_SOURCE) if kw else []
        return self._page_of([_card(s) for s in items], pg)

    # ---------- 搜索 ----------

    def searchContent(self, key="", quick=False, pg="1"):
        kw = str(key or "").strip()
        if kw and re.search(r"%[0-9A-Fa-f]{2}", kw):
            try:
                kw = unquote(kw)
            except Exception:
                pass
        if not kw:
            return self._page_of([], pg)
        items = _search_all(kw, None, PER_SOURCE)
        return self._page_of([_card(s) for s in items], pg, limit=80)

    def _page_of(self, cards, pg="1", limit=PAGE_LIMIT):
        try:
            page = max(1, int(pg or 1))
        except Exception:
            page = 1
        cards = list(cards or [])
        total = len(cards)
        pagecount = max(1, (total + limit - 1) // limit)
        start = (page - 1) * limit
        return {
            "list": cards[start:start + limit], "page": page, "pagecount": pagecount,
            "limit": limit, "total": total,
        }

    # ---------- 详情 ----------

    def detailContent(self, ids=None):
        if isinstance(ids, str):
            ids = [x for x in ids.split(",") if x.strip()]
        ids = ids or []
        out = []
        for vid in ids:
            if str(vid).startswith("mmc:"):
                payload = _cat_detoken(vid)
                if payload:
                    out.append(_collection_detail(payload))
                continue
            song = _detoken(vid)
            if not song:
                continue
            label = SOURCE_LABEL.get(song.get("source"), song.get("source") or "")
            lines = []
            if song.get("artist"):
                lines.append("歌手：" + song["artist"])
            if song.get("album"):
                lines.append("专辑：" + song["album"])
            if song.get("duration"):
                lines.append("时长：" + _fmt_duration(song["duration"]))
            lines.append("音源：" + label)
            if _CFG_LOSSLESS:
                lines.append("音质：FLAC 无损优先（无无损资源时自动回退 MP3/AAC）")
            if song.get("vip"):
                lines.append("标记：VIP（可能需要会员，取流会自动走无损解析/兜底）")
            out.append({
                "vod_id": vid,
                "vod_name": song.get("title") or "未知歌曲",
                "vod_pic": song.get("cover") or "",
                "vod_type": label,
                "vod_remarks": _remarks(song),
                "vod_actor": song.get("artist") or "",
                "vod_content": "\n".join(lines),
                "vod_play_from": label,
                "vod_play_url": "在线播放$" + vid,
            })
        return {"list": out}

    # ---------- 播放 ----------

    def playerContent(self, flag, id="", params=None, **kwargs):
        if not id:
            id = (params or {}).get("id") if isinstance(params, dict) else ""
        song = _detoken(id)
        if not song:
            raise RuntimeError("无效的播放参数")
        url = _resolve_play(song)
        lrc = ""
        try:
            lrc = _fetch_lyric(song) or ""
        except Exception:
            lrc = ""
        return {
            "parse": 0,
            "playUrl": "",
            "url": url,
            "header": _play_headers_for_url(url, song.get("source")),
            "pic": song.get("cover") or "",
            "lrc": lrc,
            "lyric": lrc,
        }
