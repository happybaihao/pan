# -*- coding: utf-8 -*-
"""
My115 —— 115 个人网盘 + 115 分享（移植自 YingBox sites/115分享.js + pan/drivers/pan115.js）

功能：
  1) 我的115网盘（原有）：Cookie 列个人盘 /files、搜个人盘 /files/search、
     播放用 pickcode → proapi.115.com/app/chrome/downurl（m115 加密）
  2) 115分享（新增）：
     - 读取 data/115share.txt（`分享码?password=xx 分类|标题 [flag]`，self 行忽略）
     - 首页/分类聚合分享卡片；搜索 = 本地标题/分类/分享码匹配 + flag=1 行调用
       webapi.115.com/share/search 做分享内文件级搜索
     - 详情：webapi.115.com/share/snap 实时列目录/递归找视频 → 多线路多集
     - 目录下钻：vod_tag=folder，点文件夹走 categoryContent(tid=s115:.../sd115:...)
     - 播放：分享直链 pro.api.115.com/app/share/downurl（m115 加密，复用本文件加解密）

extend(JSON) 可选配置：
  {"cookie": "115 完整 Cookie（含 UID=...）",
   "share_txt": "115share.txt 路径，可省略（自动在脚本目录及 ../data 查找）",
   "block_words": "屏蔽词，逗号/换行分隔或 txt 路径（可选）",
   "share_search": true,          # 是否在搜索时调用分享内文件搜索，默认 true
   "cleanup_receive": false,      # 播放取链后是否清理「最近接收」副本，默认 false（有删除风险）
   "security_code": ""}           # cleanup_receive=true 时可传回收站安全码

环境变量：Y115_COOKIE / MY115_COOKIE（Cookie）、MY115_SHARE_TXT（txt 路径）
"""
import os
import re
import json
import time
import base64
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote, urlencode, parse_qs, urlparse

try:
    import requests
except ImportError:
    requests = None


PAGE_SIZE = 115
SEARCH_LIMIT = 50
PLAY_FROM = "115"
FOLDER_PIC = "https://img.icons8.com/fluency/96/folder-invoices--v1.png"
VIDEO_PIC = "https://img.icons8.com/color/48/video.png"
VIDEO_EXTS = (
    ".mp4", ".mkv", ".webm", ".avi", ".wmv", ".flv", ".mov",
    ".mpeg", ".mpg", ".m4v", ".ts", ".m2ts", ".3gp", ".rm",
    ".rmvb", ".iso",
)

# 115 分享支持的视频后缀（对齐 115分享.js）
SHARE_VIDEO_EXTS = set([
    "mkv", "mp4", "iso", "ts", "flv", "avi", "rmvb", "m2ts", "m4v", "webm",
    "mpg", "mpeg", "wmv", "mov", "vob", "rm", "mp2", "m2v", "ogm", "divx",
    "mts", "f4v", "asf", "3gp", "mpegts", "m3u8",
])

SHARE_PAGE_SIZE = 20
SHARE_MAX_EPISODES = 500
SHARE_SEARCH_LIMIT = 12
SHARE_API_TIMEOUT = 6.5
SHARE_API_CACHE_SECONDS = 60
SHARE_LINE_RE = re.compile(r"^([A-Za-z0-9_-]+)(?:\?password=([^|\s]*))?\s+(\S+)\s*(.*)$")

WEB_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")
BROWSER_UA = WEB_UA + " 115Browser/36.0.0 Chromium/125.0"
# 分享接口 UA（对齐 115分享.js / pan115.js，较新的 115Browser 标识）
SHARE_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/111.0.0.0 Safari/537.36 115Browser/26.0.7.2")

_BASE_HEADERS = {
    "User-Agent": BROWSER_UA,
    "Origin": "https://115.com",
}

LIST_HEADERS = {
    **_BASE_HEADERS,
    "Referer": "https://webapi.115.com/bridge_2.0.html?namespace=Core.DataAccess&api=UDataAPI&_t=v5",
    "X-Requested-With": "XMLHttpRequest",
}

SEARCH_HEADERS = {
    **_BASE_HEADERS,
    "Referer": "https://115.com/",
    "Accept": "application/json, text/plain, */*",
}

DEFAULT_COOKIE = (
    ""  # 115ck
)

RSA_N = 0x8686980c0f5a24c4b9d43020cd2c22703ff3f450756529058b1cf88f09b8602136477198a6e2683149659bd122c33592fdb5ad47944ad1ea4d36c6b172aad6338c3bb6ac6227502d010993ac967d1aef00f0c8e038de2e4d3bc2ec368af2e9f10a6f1eda4f7262f136420c07c331b871bf139f74f3010e3c4fe57df3afb71683
RSA_E = 0x10001
KEY_TABLE = bytes([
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


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def _env(name: str, default: str = "") -> str:
    try:
        return os.environ.get(name, default) or default
    except Exception:
        return default


def _to_text(v: Any) -> str:
    return str(v or "").strip()


def _as_bool(v: Any, default: bool = False) -> bool:
    if v is None or v == "":
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on", "enable", "enabled"):
        return True
    if s in ("0", "false", "no", "off", "disable", "disabled"):
        return False
    return default


def _safe_json(text: Any, fallback: Optional[Any] = None) -> Any:
    try:
        return json.loads(str(text or ""))
    except Exception:
        return fallback if fallback is not None else {}


def _safe_int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except Exception:
        try:
            return int(str(v or "").strip() or default)
        except Exception:
            return default


def _format_size(size: Any) -> str:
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
    if idx == 0 or val >= 100:
        fixed = 0
    elif val >= 10:
        fixed = 1
    else:
        fixed = 2
    return "%.*f%s" % (fixed, val, units[idx])


def _fmt_size_opt(size: Any) -> str:
    """分享展示用：<=0 返回空串（对齐 115分享.js fmtSize）"""
    n = _safe_int(size, 0)
    return _format_size(n) if n > 0 else ""


def _deep_find(obj: Any, keys: tuple) -> str:
    """在 dict/list 中深度优先查找第一个命中的非空字符串。"""
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        for v in obj.values():
            r = _deep_find(v, keys)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _deep_find(v, keys)
            if r:
                return r
    return ""


def _b64u_encode(s: str) -> str:
    return base64.urlsafe_b64encode(str(s).encode("utf-8")).decode("ascii").rstrip("=")


def _b64u_decode(s: str) -> str:
    s = str(s or "")
    pad = "=" * ((4 - len(s) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(s + pad).decode("utf-8", "ignore")
    except Exception:
        return ""


def _share_url_of(share_code: str, receive_code: str) -> str:
    pwd = _to_text(receive_code)
    return "https://115.com/s/%s%s" % (
        share_code, ("?password=" + quote(pwd, safe="")) if pwd else ""
    )


def _parse_share_link(url: str) -> tuple:
    """从 115 分享链接解析 (share_code, receive_code)"""
    u = _to_text(url)
    m = re.search(r"/s/([A-Za-z0-9_-]+)", u)
    if not m:
        return "", ""
    code = m.group(1)
    pwd = ""
    try:
        qs = parse_qs(urlparse(u).query)
        pwd = (qs.get("password") or qs.get("pwd") or [""])[0]
    except Exception:
        pwd = ""
    return code, pwd


def _share_play_token(share_url: str, fid: str, name: str = "", size: Any = 0) -> str:
    """播放参数：S115: + base64url({"u": share_url, "f": fid, "n": name, "s": size})，不含 $ 等分隔符"""
    obj: Dict[str, Any] = {"u": share_url, "f": str(fid)}
    if name:
        obj["n"] = str(name)
    if _safe_int(size, 0) > 0:
        obj["s"] = _safe_int(size, 0)
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return "S115:" + _b64u_encode(raw)


def _decode_share_play_token(token: str) -> tuple:
    """返回 (share_url, fid, name, size)"""
    t = _to_text(token)
    if not t.startswith("S115:"):
        return "", "", "", 0
    raw = _b64u_decode(t[5:])
    try:
        obj = json.loads(raw)
    except Exception:
        return "", "", "", 0
    if not isinstance(obj, dict):
        return "", "", "", 0
    return (
        _to_text(obj.get("u")),
        _to_text(obj.get("f")),
        _to_text(obj.get("n")),
        _safe_int(obj.get("s"), 0),
    )


def _is_share_video_name(name: str) -> bool:
    m = re.search(r"\.([a-z0-9]{2,5})$", _to_text(name), flags=re.I)
    return bool(m and m.group(1).lower() in SHARE_VIDEO_EXTS)


def _strip_html(s: Any) -> str:
    return re.sub(r"<[^>]+>", "", str(s or ""))


def _natural_key(s: Any) -> list:
    parts = re.split(r"(\d+)", str(s or ""))
    out = []
    for p in parts:
        if not p:
            continue
        if p.isdigit():
            out.append((0, int(p)))
        else:
            out.append((1, p.lower()))
    return out


def _pick_ep_no(file_name: Any) -> Optional[int]:
    s = re.sub(r"\.[a-z0-9]{2,5}$", "", str(file_name or ""), flags=re.I)
    m = re.search(r"第\s*(\d+)\s*[集话期]", s)
    if m:
        return int(m.group(1))
    m = re.search(r"S\d{1,2}[Ee](\d{1,4})", s)
    if m:
        return int(m.group(1))
    m = re.search(r"\b[Ee][Pp]?[\s._-]*(\d{1,4})\b", s)
    if m:
        return int(m.group(1))
    m = re.match(r"^(\d{1,4})(?!\d)", s)
    if m:
        return int(m.group(1))
    m = re.search(r"[\s._\-(](\d{1,3})\b", s)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{1,3})\s*$", s)
    if m:
        return int(m.group(1))
    return None


def _sort_episode_files(files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items = [{"f": f, "n": _pick_ep_no(f.get("name"))} for f in (files or [])]
    all_have_no = len(items) > 1 and all(x["n"] is not None for x in items)
    unique = all_have_no and len(set(x["n"] for x in items)) == len(items)
    if unique:
        items.sort(key=lambda x: x["n"])
    else:
        items.sort(key=lambda x: _natural_key(x["f"].get("name")))
    return [x["f"] for x in items]


# ---------------------------------------------------------------------------
# ====  以下加解密部分，与原版完全一致，一字未改  ====
# ---------------------------------------------------------------------------
def _chunks(start, end, step=1):
    out = []
    nxt = start + step
    while nxt < end:
        out.append((start, nxt))
        start = nxt
        nxt += step
    if start != end:
        out.append((start, end))
    return out


def _bytes_to_int(b):
    out = 0
    for byte in b:
        out = (out << 8) | byte
    return out


def _int_to_bytes(value, length=None):
    if length is None:
        length = max(1, (value.bit_length() + 7) // 8)
    out = bytearray(length)
    for i in range(length - 1, -1, -1):
        out[i] = value & 0xFF
        value >>= 8
    return bytes(out)


def _xor_bytes(a, b):
    return bytes(x ^ y for x, y in zip(a, b))


def _xor_by_key(input_bytes, key):
    out = bytearray(len(input_bytes))
    head = len(input_bytes) & 3
    if head:
        out[0:head] = _xor_bytes(input_bytes[0:head], key[0:head])
    for (f, t) in _chunks(head, len(input_bytes), len(key)):
        seg = input_bytes[f:t]
        klen = len(key)
        for i in range(len(seg)):
            out[f + i] = seg[i] ^ key[i % klen]
    return bytes(out)


def _mod_pow(base, exp, mod):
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


def _encode_block(input_bytes):
    block = bytearray(128)
    fill_end = 127 - len(input_bytes)
    for i in range(1, max(1, fill_end)):
        block[i] = 2
    block[0] = 0
    block[128 - len(input_bytes):128] = input_bytes
    return _bytes_to_int(bytes(block))


def _table_key(seed, length):
    out = bytearray(length)
    n = length * (length - 1)
    s = 0
    for i in range(length):
        mixed = (seed[i] + KEY_TABLE[s]) & 255
        out[i] = KEY_TABLE[n] ^ mixed
        n -= length
        s += length
    return bytes(out)


def _encrypt_payload(value):
    input_bytes = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    step1 = _xor_by_key(input_bytes, bytes([141, 165, 165, 141]))
    step2 = step1[::-1]
    step3 = _xor_by_key(step2, bytes([120, 6, 173, 76, 51, 134, 93, 24, 76, 1, 63, 70]))
    padded = bytes(16) + step3
    blocks = _chunks(0, len(padded), 117)
    out = bytearray(len(blocks) * 128)
    pos = 0
    for (f, t) in blocks:
        enc = _mod_pow(_encode_block(padded[f:t]), RSA_E, RSA_N)
        out[pos:pos + 128] = _int_to_bytes(enc, 128)
        pos += 128
    return base64.b64encode(bytes(out)).decode("ascii")


def _decrypt_payload(value):
    raw = base64.b64decode(value)
    merged = bytearray()
    for (f, t) in _chunks(0, len(raw), 128):
        dec = _int_to_bytes(_mod_pow(_bytes_to_int(raw[f:t]), RSA_E, RSA_N))
        idx = dec.find(b"\x00")
        merged.extend(dec[idx + 1:] if idx >= 0 else dec)
    if len(merged) < 16:
        return ""
    seed = merged[0:16]
    key = _table_key(seed, 12)
    body = _xor_by_key(merged[16:], key)[::-1]
    plain = _xor_by_key(body, bytes([141, 165, 165, 141]))
    try:
        return plain.decode("utf-8")
    except Exception:
        return ""


def _build_downurl_body(payload_dict):
    enc = _encrypt_payload(json.dumps(payload_dict, separators=(",", ":")))
    return "data=" + quote(enc, safe="")


def _extract_encrypted(data):
    if isinstance(data, str):
        try:
            parsed = json.loads(data)
        except Exception:
            return data, None
        return _extract_encrypted(parsed)
    if isinstance(data, dict):
        enc = ""
        d = data.get("data")
        if isinstance(d, str):
            enc = d
        elif isinstance(d, dict) and isinstance(d.get("data"), str):
            enc = d["data"]
        return enc, data
    return "", data


def _decode_downurl_response(data):
    enc, payload = _extract_encrypted(data)
    if not enc:
        return payload or {}
    try:
        return json.loads(_decrypt_payload(enc))
    except Exception:
        if isinstance(payload, dict):
            return payload
        raise
# ---------------------------------------------------------------------------
# ====  加解密部分到此结束  ====
# ---------------------------------------------------------------------------


def _find_url_deep(obj):
    return _deep_find(obj, ("url",))


def _find_msg_deep(obj):
    return _deep_find(obj, ("msg", "message", "error"))


def _set_cookie_text(set_cookie):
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


# ---------------------------------------------------------------------------
# 115分享：115share.txt 解析与索引（对齐 115分享.js）
# ---------------------------------------------------------------------------
def _parse_share_line(raw: Any) -> Optional[Dict[str, Any]]:
    line = _to_text(raw)
    if not line or line.startswith("#"):
        return None
    if re.match(r"^self\b", line, flags=re.I):
        m = re.match(r"^self\s+(\S+)(?:\s+(\d+))?", line)
        return {
            "self": True,
            "title": (m.group(1) if m else "我的115网盘") or "我的115网盘",
            "flag": int(m.group(2)) if (m and m.group(2)) else 1,
        }

    m = SHARE_LINE_RE.match(line)
    if not m:
        return None
    share_code = m.group(1)
    receive_code = m.group(2) or ""
    rest = m.group(3) or ""
    tail = (m.group(4) or "").strip()

    category = ""
    title = ""
    if "|" in rest:
        i = rest.index("|")
        category = rest[:i].strip()
        title = rest[i + 1:].strip()
    else:
        title = rest
    flag_match = re.match(r"^(\d+)\s*(.*)$", tail)
    if flag_match and not title:
        title = tail
    flag = int(flag_match.group(1)) if flag_match else 0
    if not title:
        title = share_code
    if not category:
        category = "未分类"
    return {
        "share_code": share_code,
        "receive_code": receive_code,
        "category": category,
        "title": title,
        "flag": flag,
        "share_url": _share_url_of(share_code, receive_code),
        "id": "s115:" + share_code,
    }


_SHARE_TXT_CACHE: Dict[str, Any] = {
    "key": None, "mtime": None, "shares": [], "by_code": {},
    "cats": [], "self_title": "", "api_shares": [],
}
# 远程 share_txt（http/https）内存缓存：url -> {"at": ts, "text": str, "store": store}
_SHARE_URL_CACHE: Dict[str, Any] = {}
SHARE_URL_CACHE_SECONDS = 300


def _empty_share_store(path: str = "") -> Dict[str, Any]:
    return {
        "path": path, "shares": [], "by_code": {}, "cats": [],
        "self_title": "", "api_shares": [],
    }


def _parse_share_store_text(text: str, path: str = "") -> Dict[str, Any]:
    shares: List[Dict[str, Any]] = []
    by_code: Dict[str, Dict[str, Any]] = {}
    cat_count: Dict[str, int] = {}
    self_title = ""
    for raw in re.split(r"\r?\n", str(text or "")):
        s = _parse_share_line(raw)
        if not s:
            continue
        if s.get("self"):
            if not self_title:
                self_title = s.get("title") or ""
            continue
        code = s["share_code"]
        if code in by_code:
            continue
        by_code[code] = s
        shares.append(s)
        cat_count[s["category"]] = cat_count.get(s["category"], 0) + 1

    cats = [
        {"type_id": "c:" + name, "type_name": "%s(%d)" % (name, n), "name": name, "n": n}
        for name, n in sorted(cat_count.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    api_shares = [s for s in shares if s.get("flag") == 1]
    return {
        "path": path, "shares": shares, "by_code": by_code, "cats": cats,
        "self_title": self_title, "api_shares": api_shares,
    }


def _fetch_share_txt_url(url: str) -> str:
    """下载远程 share_txt，失败返回空串"""
    headers = {"User-Agent": WEB_UA, "Accept": "text/plain,*/*"}
    try:
        if requests:
            r = requests.get(url, headers=headers, timeout=15)
            if r.status_code < 200 or r.status_code >= 300:
                return ""
            return r.text or ""
        import urllib.request
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode("utf-8", "replace")
    except Exception:
        return ""


def _load_share_txt(path: str) -> Dict[str, Any]:
    """解析 115share.txt；支持本地路径（按 mtime 缓存）和 http(s) URL（按 TTL 缓存）"""
    p = _to_text(path)
    if re.match(r"^https?://", p, flags=re.I):
        cached = _SHARE_URL_CACHE.get(p)
        now = time.time()
        if cached and now - cached.get("at", 0) < SHARE_URL_CACHE_SECONDS:
            return cached["store"]
        text = _fetch_share_txt_url(p)
        if not text:
            # 远程拉取失败：有旧缓存先用旧的，避免网络抖动直接变空
            if cached:
                return cached["store"]
            return _empty_share_store(p)
        store = _parse_share_store_text(text, p)
        _SHARE_URL_CACHE[p] = {"at": now, "text": text, "store": store}
        return store

    try:
        st = os.stat(p)
    except Exception:
        if _SHARE_TXT_CACHE.get("key") == p:
            _SHARE_TXT_CACHE.update({
                "key": None, "mtime": None, "shares": [], "by_code": {},
                "cats": [], "self_title": "", "api_shares": [],
            })
        return _empty_share_store(p)

    mtime = st.st_mtime_ns
    if _SHARE_TXT_CACHE.get("key") == p and _SHARE_TXT_CACHE.get("mtime") == mtime:
        cached = dict(_SHARE_TXT_CACHE)
        cached["path"] = p
        return cached

    try:
        with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
            text = f.read()
    except Exception:
        return _empty_share_store(p)

    store = _parse_share_store_text(text, p)
    _SHARE_TXT_CACHE.update({
        "key": p, "mtime": mtime, "shares": store["shares"], "by_code": store["by_code"],
        "cats": store["cats"], "self_title": store["self_title"], "api_shares": store["api_shares"],
    })
    return store


def _resolve_share_txt_path(explicit: str = "") -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    explicit = _to_text(explicit)
    if re.match(r"^https?://", explicit, flags=re.I):
        return explicit
    cands = []
    if explicit:
        cands.append(explicit)
    env_path = _env("MY115_SHARE_TXT") or _env("SHARE115_TXT")
    if env_path:
        if re.match(r"^https?://", env_path, flags=re.I):
            return env_path.strip()
        cands.append(env_path)
    cands.extend([
        os.path.join(here, "115share.txt"),
        os.path.join(here, "data", "115share.txt"),
        os.path.join(here, "..", "data", "115share.txt"),
        os.path.join(here, "..", "tvlib", "115share.txt"),
        os.path.join(here, "..", "115share.txt"),
    ])
    for p in cands:
        try:
            if p and os.path.isfile(p):
                return os.path.abspath(p)
        except Exception:
            continue
    return os.path.abspath(cands[0]) if cands else os.path.join(here, "115share.txt")


# ---------------------------------------------------------------------------
# 条目映射
# ---------------------------------------------------------------------------
def _is_folder(item):
    try:
        return int(item.get("fc") or 0) == 0
    except Exception:
        return False


def _item_pickcode(item):
    return _to_text(item.get("pc") or item.get("pick_code") or item.get("pickcode"))


def _is_video(item):
    try:
        fc = int(item.get("fc") or 0)
    except Exception:
        fc = 0
    if fc != 1:
        return False
    if _item_pickcode(item):
        return True
    name = _to_text(item.get("n") or item.get("name")).lower()
    return name.endswith(VIDEO_EXTS)


def _item_name(item):
    return _to_text(item.get("n") or item.get("name") or "未知")


def _encode_local_id(name, id_, kind=""):
    return "LOCAL###%s###%s###%s" % (
        quote(_to_text(name), safe=""),
        quote(_to_text(id_), safe=""),
        quote(_to_text(kind), safe=""),
    )


def _decode_local_id(raw):
    raw = _to_text(raw)
    if not raw.startswith("LOCAL###"):
        return None
    parts = raw.split("###")
    if len(parts) < 3:
        return None
    try:
        name = unquote(parts[1])
    except Exception:
        name = parts[1]
    try:
        id_ = unquote(parts[2])
    except Exception:
        id_ = parts[2]
    try:
        kind = unquote(parts[3]) if len(parts) > 3 else ""
    except Exception:
        kind = parts[3] if len(parts) > 3 else ""
    return {"name": name or "115资源", "id": id_ or "0", "kind": kind}


def _map_item(item):
    name = _item_name(item)
    if _is_folder(item):
        id_ = _to_text(item.get("cid") or item.get("fid"))
        return {
            "vod_id": _encode_local_id(name, id_, "folder"),
            "vod_name": name,
            "vod_pic": FOLDER_PIC,
            "vod_remarks": "目录",
            "cate": {"id": id_, "name": name},
            "ratio": 1.33,
        }
    id_ = _item_pickcode(item)
    # kind 附带父目录 cid（file:<cid>），详情页据此列出同目录剧集（不依赖内存命中缓存）
    parent_cid = _to_text(item.get("cid"))
    kind = ("file:" + parent_cid) if parent_cid else "file"
    return {
        "vod_id": _encode_local_id(name, id_, kind),
        "vod_name": name,
        "vod_pic": VIDEO_PIC,
        "vod_remarks": _format_size(item.get("s") or item.get("size")),
        "ratio": 1.33,
    }


# ---------------------------------------------------------------------------
# Spider
# ---------------------------------------------------------------------------
class Spider:
    def __init__(self):
        self.session = None
        self.cookie = ""
        self.host = "https://115.com"
        self.extend = ""

        # 分享相关
        self._cfg: Dict[str, Any] = {}
        self.share_txt = ""
        self.share_search_enabled = True
        self.cleanup_receive = False
        self.security_code = ""
        self._bw_cache: Optional[List[str]] = None
        self._hits: Dict[str, Dict[str, Any]] = {}
        self._dir_cache: Dict[str, Any] = {}
        self._api_search_cache: Dict[str, Any] = {"wd": "", "at": 0.0, "items": []}
        self._recent_cleanup_names: set = set()

        if requests:
            self.session = requests.Session()
        self.s = self.sess = self.session

    def getDependence(self) -> List[str]:
        return []

    def init(self, extend: Any = "") -> None:
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}

        self.cookie = (
            _to_text(extend.get("cookie"))
            or _env("Y115_COOKIE")
            or _env("MY115_COOKIE")
            or DEFAULT_COOKIE
        )
        self._cfg = extend
        self.extend = json.dumps(extend, ensure_ascii=False)

        self.share_txt = _resolve_share_txt_path(_to_text(extend.get("share_txt")))
        self.share_search_enabled = _as_bool(extend.get("share_search"), True)
        self.cleanup_receive = _as_bool(extend.get("cleanup_receive"), False)
        data_cfg = extend.get("data") if isinstance(extend.get("data"), dict) else {}
        self.security_code = (
            _to_text(extend.get("security_code"))
            or _to_text(data_cfg.get("securityCode"))
            or _env("PAN115_SECURITY_CODE")
        )

    # ---------------- 基础接口 ----------------
    def homeContent(self, filter: Any = None) -> Dict[str, Any]:
        classes: List[Dict[str, Any]] = [{"type_id": "0", "type_name": "我的115"}]
        try:
            store = self._share_store()
            shares = store.get("shares") or []
            if shares:
                classes.append({
                    "type_id": "share:0",
                    "type_name": "115分享(%d)" % len(shares),
                    "type_flag": "1",
                })
                for c in store.get("cats") or []:
                    classes.append({
                        "type_id": "share:c:%s" % c["name"],
                        "type_name": "%s(%d)" % (c["name"], c["n"]),
                        "type_flag": "1",
                    })
        except Exception:
            pass
        return {"class": classes, "filters": {}}

    def homeVideoContent(self) -> Dict[str, Any]:
        return {"list": []}

    def categoryContent(self, tid: Any, pg: Any = 1, filter: Any = None, extend: Any = None) -> Dict[str, Any]:
        t = _to_text(tid)
        page = max(1, _safe_int(pg, 1))

        # 115 分享列表 / 分类
        if t.startswith("share"):
            return self._share_list(t, page)

        # 分享目录下钻（影视仓/takagen99 系 vod_tag=folder 点击后以 vod_id 作 t 重新请求）
        if t.startswith("d:"):
            t = t[2:]
        if t.startswith("s115:") or t.startswith("sd115:"):
            return self._share_list_dir(t)

        return self._115_category(t, pg)

    def detailContent(self, ids: Any) -> Dict[str, Any]:
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids else str(ids or "")
        rows: List[Dict[str, Any]] = []
        for one in vid.split(","):
            one = one.strip()
            if not one:
                continue
            try:
                row = self._detail_one(one)
            except Exception as e:
                row = {
                    "vod_id": one, "vod_name": "115资源", "vod_content": "详情异常: %s" % e,
                    "vod_play_from": "", "vod_play_url": "",
                }
            if row:
                rows.append(row)
        return {"list": rows}

    def searchContent(self, key: Any, quick: Any = False, pg: Any = "1") -> Dict[str, Any]:
        page = max(1, _safe_int(pg, 1))
        keyword = _to_text(key)
        if not keyword:
            return {"list": [], "page": page, "pagecount": 1,
                    "limit": SEARCH_LIMIT, "total": 0}

        out: List[Dict[str, Any]] = []
        msg = ""
        total = 0
        try:
            data = self._search(keyword, page)
            total = _safe_int(data.get("count"), 0)
            for it in data.get("list") or []:
                try:
                    if _is_video(it):
                        row = _map_item(it)
                        self._remember_hit(row["vod_id"], {
                            "name": _item_name(it),
                            "size": _safe_int(it.get("s") or it.get("size"), 0),
                            "parent_cid": _to_text(it.get("cid")) or "0",
                        })
                        out.append(row)
                except Exception as e:
                    msg = "条目解析失败: %s" % e
        except Exception as e:
            msg = "搜索失败: %s" % e

        seen = set()
        uniq: List[Dict[str, Any]] = []
        for row in out:
            vid = row.get("vod_id")
            if vid in seen:
                continue
            seen.add(vid)
            uniq.append(row)

        pagecount = max(1, (total + SEARCH_LIMIT - 1) // SEARCH_LIMIT) if total else page

        # ---- 115 分享搜索（本地标题/分类/码匹配 + flag=1 分享内文件级 API 搜索） ----
        share_items: List[Dict[str, Any]] = []
        if self.share_search_enabled:
            try:
                share_items = self._search_shares_all(keyword)
            except Exception as e:
                if not msg:
                    msg = "115分享搜索失败: %s" % e
                share_items = []
        share_total = len(share_items)
        share_slice = share_items[(page - 1) * SHARE_PAGE_SIZE: page * SHARE_PAGE_SIZE]
        if share_total:
            share_pages = max(1, (share_total + SHARE_PAGE_SIZE - 1) // SHARE_PAGE_SIZE)
            pagecount = max(pagecount, share_pages)

        result_list = uniq + share_slice
        final_total = (total or len(uniq)) + share_total
        if not result_list and page > 1:
            pagecount = max(1, pagecount)

        result = {
            "list": result_list,
            "page": page,
            "pagecount": pagecount,
            "limit": SEARCH_LIMIT,
            "total": final_total or len(result_list),
        }
        if msg:
            result["msg"] = msg
        return result

    def playerContent(self, flag: Any, ids: Any, vipFlags: Any = None) -> Dict[str, Any]:
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids else str(ids or "")
        token = vid.split("$")[-1] if "$" in vid else vid
        token = _to_text(token)

        # 115 分享播放
        if token.startswith("S115:"):
            share_url, fid, fname, fsize = _decode_share_play_token(token)
            code, pwd = _parse_share_link(share_url)
            if not code or not fid:
                return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                        "header": {}, "msg": "115分享：播放参数无效"}
            try:
                return self._resolve_share(code, pwd, fid, fname, fsize)
            except Exception as e:
                return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                        "header": {}, "msg": "115分享接口异常: %s" % e}

        # 直接传入 115 分享链接：取分享内第一个视频
        if token.lower().startswith(("http://", "https://")) and "/s/" in token and "115" in token:
            code, pwd = _parse_share_link(token)
            if code:
                try:
                    files, dead, reason = self._list_share_files_by_code(code, pwd)
                    if dead or not files:
                        return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                                "header": {}, "msg": "115分享：%s" % (reason or "未找到视频")}
                    files = self._filter_playable(files)
                    if not files:
                        return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                                "header": {}, "msg": "115分享：未找到可播放视频"}
                    return self._resolve_share(
                        code, pwd, files[0]["fid"],
                        files[0].get("name") or "", _safe_int(files[0].get("size"), 0),
                    )
                except Exception as e:
                    return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                            "header": {}, "msg": "115分享接口异常: %s" % e}

        # 我的115网盘（原有逻辑）
        pickcode = token if "$" not in vid else vid.split("$")[-1]
        if pickcode.startswith("OWN$"):
            pickcode = pickcode[4:]
        if not pickcode:
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {}, "msg": "115 播放参数错误"}
        try:
            return self._resolve_pickcode(pickcode)
        except Exception as e:
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {}, "msg": "115 接口异常: %s" % e}

    def localProxy(self, param: Any):
        if isinstance(param, str):
            param = _safe_json(param, {})
        if not isinstance(param, dict):
            param = {}
        return [404, "text/plain", b"Not Found", {}]

    def manualVideoCheck(self) -> bool:
        return False

    def isVideoFormat(self, url: Any) -> bool:
        return _to_text(url).lower().endswith(VIDEO_EXTS)

    def action(self, action: Any) -> Dict[str, Any]:
        return {}

    def destroy(self) -> None:
        return None

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        h = dict(LIST_HEADERS)
        if self.cookie:
            h["Cookie"] = self.cookie
        if extra:
            h.update(extra)
        return h

    def _require(self) -> None:
        if not self.cookie:
            raise RuntimeError("未检测到115 Cookie")
        if not requests or not self.session:
            raise RuntimeError("requests 模块不可用")

    def _list_dir(self, cid: str = "0", page: int = 1) -> Dict[str, Any]:
        self._require()
        page = max(1, _safe_int(page, 1))
        params = {
            "aid": 1,
            "cid": cid or "0",
            "o": "user_ptime",
            "asc": 0,
            "offset": (page - 1) * PAGE_SIZE,
            "show_dir": 1,
            "limit": PAGE_SIZE,
            "code": "",
            "scid": "",
            "snap": 0,
            "natsort": 1,
            "record_open_time": 1,
            "source": "",
            "format": "json",
        }
        r = self.session.get("https://webapi.115.com/files", params=params,
                             headers=self._headers(), timeout=20)
        data = _safe_json(r.text, {})
        if not data.get("state"):
            err_s = str(data.get("error") or data.get("message") or data.get("msg") or "接口状态异常")
            if "登录" in err_s or "cookie" in err_s.lower():
                raise RuntimeError("115 Cookie 已失效，请更新内置 DEFAULT_COOKIE")
            raise RuntimeError("获取115目录失败: %s" % err_s)
        return {
            "list": data.get("data") if isinstance(data.get("data"), list) else [],
            "count": _safe_int(data.get("count"), 0),
        }

    def _search(self, keyword: str, page: int = 1) -> Dict[str, Any]:
        self._require()
        page = max(1, _safe_int(page, 1))
        params = {
            "search_value": keyword,
            "type": 4,
            "offset": (page - 1) * SEARCH_LIMIT,
            "limit": SEARCH_LIMIT,
            "date": "",
            "aid": 1,
            "cid": 0,
            "pick_code": "",
            "source": "",
            "format": "json",
        }
        headers = dict(SEARCH_HEADERS)
        if self.cookie:
            headers["Cookie"] = self.cookie
        r = self.session.get("https://webapi.115.com/files/search", params=params,
                             headers=headers, timeout=20)
        data = _safe_json(r.text, {})
        lst = data.get("data") if isinstance(data.get("data"), list) else []
        return {
            "list": lst,
            "count": _safe_int(data.get("count"), len(lst)),
            "limit": SEARCH_LIMIT,
        }

    def _115_category(self, tid: str, pg: Any) -> Dict[str, Any]:
        page = max(1, _safe_int(pg, 1))
        cid = "0"
        if tid.startswith("LOCAL###"):
            dec = _decode_local_id(tid)
            if dec:
                cid = dec.get("id") or "0"
        elif tid and tid != "0":
            cid = str(tid)

        try:
            data = self._list_dir(cid, page)
        except Exception as e:
            return {"list": [], "page": page, "pagecount": 1,
                    "limit": PAGE_SIZE, "total": 0, "msg": str(e)}

        raw = data.get("list") or []
        count = _safe_int(data.get("count"), 0)
        seen = set()
        out: List[Dict[str, Any]] = []
        for item in raw:
            try:
                if not (_is_folder(item) or _is_video(item)):
                    continue
                row = _map_item(item)
            except Exception:
                continue
            vid = row.get("vod_id") or ""
            if vid in seen:
                continue
            seen.add(vid)
            try:
                if not _is_folder(item):
                    self._remember_hit(vid, {
                        "name": _item_name(item),
                        "size": _safe_int(item.get("s") or item.get("size"), 0),
                        "parent_cid": _to_text(item.get("cid")) or cid,
                    })
            except Exception:
                pass
            out.append(row)

        pagecount = (count + PAGE_SIZE - 1) // PAGE_SIZE if count > 0 else page
        return {
            "list": out,
            "page": page,
            "pagecount": max(1, pagecount),
            "limit": PAGE_SIZE,
            "total": count or len(out),
        }

    def _resolve_pickcode(self, pickcode: str) -> Dict[str, Any]:
        self._require()

        body = _build_downurl_body({"pickcode": pickcode})
        url = "https://proapi.115.com/app/chrome/downurl?t=%d" % int(time.time())
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Content-Length": str(len(body)),
            "Cookie": self.cookie,
            "User-Agent": BROWSER_UA,
            "Referer": "https://115.com/",
            "Origin": "https://115.com",
        }
        r = self.session.post(url, data=body, headers=headers, timeout=20)

        try:
            decoded = _decode_downurl_response(r.text)
        except Exception as e:
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {}, "msg": "115 解密失败: %s" % e}

        real_url = _find_url_deep(decoded)
        if not real_url:
            msg = _find_msg_deep(decoded) or "未发现下载链接"
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {}, "msg": "115 限制: %s" % msg}

        new_cookie = ""
        try:
            raw_headers = getattr(getattr(r, "raw", None), "headers", None)
            if raw_headers is not None and hasattr(raw_headers, "getlist"):
                new_cookie = _set_cookie_text(raw_headers.getlist("Set-Cookie"))
        except Exception:
            new_cookie = ""
        if not new_cookie:
            new_cookie = _set_cookie_text(r.headers.get("Set-Cookie"))
        final_cookie = "; ".join(c for c in (self.cookie, new_cookie) if c)

        lower = real_url.lower().split("?")[0]
        fmt = ""
        if lower.endswith(".m3u8"):
            fmt = "application/x-mpegURL"
        elif lower.endswith(".mp4"):
            fmt = "video/mp4"
        elif lower.endswith(".flv"):
            fmt = "video/x-flv"

        result: Dict[str, Any] = {
            "parse": 0,
            "jx": 0,
            "playUrl": "",
            "url": real_url,
            "header": {
                "User-Agent": BROWSER_UA,
                "Cookie": final_cookie,
                "Referer": "https://115.com/",
            },
        }
        if fmt:
            result["format"] = fmt
        return result

    # ======================================================================
    # 115 分享（移植自 115分享.js）
    # ======================================================================
    def _share_store(self) -> Dict[str, Any]:
        if not self.share_txt:
            self.share_txt = _resolve_share_txt_path()
        return _load_share_txt(self.share_txt)

    def _share_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        return (self._share_store().get("by_code") or {}).get(code)

    def _share_or_placeholder(self, code: str, receive_code: str) -> Dict[str, Any]:
        share = self._share_by_code(code)
        if share:
            return share
        return {
            "share_code": code, "receive_code": receive_code or "",
            "title": code, "category": "115",
            "share_url": _share_url_of(code, receive_code or ""),
        }

    def _share_headers(self, accept: str = "application/json;charset=UTF-8") -> Dict[str, str]:
        h = {
            "User-Agent": SHARE_UA,
            "Referer": "https://115.com/",
            "Accept": accept,
        }
        if self.cookie:
            h["Cookie"] = self.cookie
        return h

    def _block_words(self) -> List[str]:
        if self._bw_cache is not None:
            return self._bw_cache
        words: List[str] = []

        def add(v: Any) -> None:
            s = _to_text(v).lower()
            if s and s not in words:
                words.append(s)

        cfg = self._cfg.get("block_words") if isinstance(self._cfg, dict) else None
        if isinstance(cfg, str):
            if cfg and os.path.isfile(cfg):
                try:
                    with open(cfg, "r", encoding="utf-8-sig", errors="replace") as f:
                        for line in f:
                            add(line)
                except Exception:
                    pass
            else:
                for part in re.split(r"[,，\s]+", cfg):
                    add(part)
        elif isinstance(cfg, (list, tuple)):
            for item in cfg:
                add(item)

        # 可选：YingBox data/stream_config.json 的屏蔽词（存在才读）
        here = os.path.dirname(os.path.abspath(__file__))
        for p in (os.path.join(here, "..", "data", "stream_config.json"),
                  os.path.join(here, "stream_config.json")):
            try:
                if os.path.isfile(p):
                    with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                        j = _safe_json(f.read(), {})
                    for w in (j.get("subscriptionFilterKeywords") or []):
                        add(w)
                    break
            except Exception:
                continue

        self._bw_cache = words
        return words

    def _block_hit(self, title: Any, words: Optional[List[str]] = None) -> bool:
        ws = self._block_words() if words is None else words
        if not ws:
            return False
        text = str(title or "").lower()
        return any(w in text for w in ws)

    # ---------------- 记忆命中元数据 ----------------
    def _remember_hit(self, vid: str, meta: Dict[str, Any]) -> None:
        now = time.time()
        self._hits[vid] = dict(meta, exp=now + 600)
        if len(self._hits) > 500:
            for k in [k for k, v in self._hits.items() if v.get("exp", 0) <= now]:
                self._hits.pop(k, None)

    def _get_hit(self, vid: str) -> Dict[str, Any]:
        h = self._hits.get(vid)
        if not h:
            return {}
        if h.get("exp", 0) and h["exp"] <= time.time():
            self._hits.pop(vid, None)
            return {}
        return h

    # ---------------- HTTP ----------------
    class _WafError(Exception):
        pass

    def _api_get(self, url: str, params: Optional[Dict[str, Any]] = None,
                 timeout: float = SHARE_API_TIMEOUT, attempts: int = 2,
                 accept: str = "application/json;charset=UTF-8") -> Dict[str, Any]:
        if not requests or not self.session:
            raise RuntimeError("requests 模块不可用")
        last_err: Optional[Exception] = None
        for attempt in range(max(1, attempts)):
            try:
                r = self.session.get(url, params=params, headers=self._share_headers(accept), timeout=timeout)
                text = r.text or ""
                # 115 WAF 对 share/* 突发请求会临时回 HTML 405 / HTML 页面，退避重试
                if r.status_code == 405 or (r.status_code == 200 and text.lstrip().startswith("<")):
                    raise self._WafError("WAF405")
                if r.status_code < 200 or r.status_code >= 300:
                    raise RuntimeError("HTTP %d" % r.status_code)
                data = _safe_json(text, None)
                if not isinstance(data, dict):
                    raise RuntimeError("响应非 JSON")
                return data
            except Exception as e:
                last_err = e
                is_waf = isinstance(e, self._WafError) or "WAF405" in str(e)
                if is_waf and attempt < attempts - 1:
                    time.sleep(1.3)
                    continue
                raise
        raise last_err or RuntimeError("请求失败")

    def _share_snap_page(self, share: Dict[str, Any], cid: Any, offset: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
        params = {
            "share_code": share.get("share_code") or "",
            "receive_code": share.get("receive_code") or "",
            "cid": _to_text(cid) or (share.get("share_code") or ""),
            "limit": str(limit),
            "asc": "0",
            "offset": str(offset),
            "format": "json",
        }
        j = self._api_get("https://webapi.115.com/share/snap", params=params, timeout=8, attempts=3)
        if j.get("state") is False:
            errno = _safe_int(j.get("errno"), 0)
            if errno in (710006, 405004):
                return []
            raise RuntimeError(str(j.get("error") or j.get("msg") or j.get("message") or "115 分享列表获取失败"))
        data = j.get("data") if isinstance(j.get("data"), dict) else {}
        if _safe_int(data.get("share_state"), 0) == 7:
            info = data.get("shareinfo") if isinstance(data.get("shareinfo"), dict) else {}
            raise RuntimeError(_to_text(info.get("forbid_reason")) or "115 分享链接已过期")
        lst = data.get("list")
        return lst if isinstance(lst, list) else []

    # ---------------- 搜索：分享内文件级 ----------------
    def _share_search_one(self, share: Dict[str, Any], wd: str) -> List[Dict[str, Any]]:
        params = {
            "share_code": share.get("share_code") or "",
            "receive_code": share.get("receive_code") or "",
            "search_value": wd,
            "offset": "0",
            "limit": str(SHARE_SEARCH_LIMIT),
            "format": "json",
        }
        j = self._api_get("https://webapi.115.com/share/search", params=params, timeout=4.5, attempts=2)
        if not j or j.get("state") is False:
            raise RuntimeError(str((j or {}).get("error") or (j or {}).get("msg") or "share/search failed"))
        data = j.get("data") if isinstance(j.get("data"), dict) else {}
        lst = data.get("list") if isinstance(data.get("list"), list) else []
        words = self._block_words()
        out: List[Dict[str, Any]] = []
        for it in lst:
            if not isinstance(it, dict):
                continue
            is_dir = _safe_int(it.get("fc"), 0) == 0
            name = _strip_html(it.get("n") or it.get("ns") or "").strip()
            if not name or self._block_hit(name, words):
                continue
            if is_dir:
                cid = _to_text(it.get("cid"))
                if not cid:
                    continue
                vid = "sd115:%s:%s:%s" % (share.get("share_code") or "", share.get("receive_code") or "", cid)
                out.append({
                    "kind": "sd", "share": share, "cid": cid, "name": name,
                    "vod_id": vid, "vod_name": name,
                    "vod_remarks": "文件夹 · 分享内",
                    "type_name": share.get("category") or "115",
                })
            else:
                fid = _to_text(it.get("fid"))
                if not fid or not _is_share_video_name(name):
                    continue
                vid = "sf115:%s:%s:%s" % (share.get("share_code") or "", share.get("receive_code") or "", fid)
                size = _safe_int(it.get("s"), 0)
                out.append({
                    "kind": "sf", "share": share, "fid": fid, "name": name, "size": size,
                    "parent_cid": _to_text(it.get("cid")),
                    "vod_id": vid, "vod_name": name,
                    "vod_remarks": _fmt_size_opt(size) or (share.get("title") or "115"),
                    "type_name": share.get("category") or "115",
                })
        return out

    def _share_api_search_all(self, wd: str) -> List[Dict[str, Any]]:
        store = self._share_store()
        api_shares = store.get("api_shares") or []
        if not self.cookie or not api_shares:
            return []
        deadline = time.time() + 8.0  # 给 TVBox 10s 搜索超时留余量
        out: List[Dict[str, Any]] = []
        seen = set()
        for s in api_shares:
            if time.time() > deadline:
                break
            try:
                group = self._share_search_one(s, wd)
            except Exception:
                continue
            for item in group:
                vid = item.get("vod_id") or ""
                if not vid or vid in seen:
                    continue
                seen.add(vid)
                self._remember_hit(vid, item)
                out.append(item)
        return out

    def _search_shares_all(self, wd: str) -> List[Dict[str, Any]]:
        q = _to_text(wd)
        if not q:
            return []
        store = self._share_store()
        shares = store.get("shares") or []
        lq = q.lower()
        local_hits: List[Dict[str, Any]] = []
        for s in shares:
            if (lq in (s.get("title") or "").lower()
                    or lq in (s.get("category") or "").lower()
                    or lq in (s.get("share_code") or "").lower()
                    or (s.get("receive_code") and lq in s.get("receive_code").lower())):
                local_hits.append(self._share_card(s))

        api_items: List[Dict[str, Any]] = []
        cache = self._api_search_cache
        if cache.get("wd") == q and (time.time() - cache.get("at", 0)) < SHARE_API_CACHE_SECONDS:
            api_items = cache.get("items") or []
        else:
            try:
                api_items = self._share_api_search_all(q)
            except Exception:
                api_items = []
            self._api_search_cache = {"wd": q, "at": time.time(), "items": api_items}

        merged = list(local_hits)
        seen = set(x.get("vod_id") for x in local_hits)
        for it in api_items:
            vid = it.get("vod_id") or ""
            if not vid or vid in seen:
                continue
            seen.add(vid)
            merged.append({
                "vod_id": vid,
                "vod_name": it.get("vod_name") or "",
                "vod_pic": "",
                "vod_remarks": it.get("vod_remarks") or "",
                "type_name": it.get("type_name") or "",
            })
        return merged

    # ---------------- 卡片 / 列表 ----------------
    def _share_card(self, s: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "vod_id": "s115:%s" % (s.get("share_code") or ""),
            "vod_name": s.get("title") or "",
            "vod_pic": "",
            "vod_remarks": s.get("category") or "115",
            "type_name": s.get("category") or "",
            # 影视仓/takagen99 系 App 点击后按 t=vod_id 下钻目录（与 web 行为一致）
            "vod_tag": "folder",
        }

    def _share_list(self, tid: str, pg: int) -> Dict[str, Any]:
        store = self._share_store()
        shares = store.get("shares") or []
        cat = ""
        if tid.startswith("share:c:"):
            cat = tid[len("share:c:"):]
        elif tid not in ("share", "share:0", ""):
            # 容错：直接传分类名
            cat = tid.replace("share:", "", 1) if tid.startswith("share:") else tid

        filtered = [s for s in shares if s.get("category") == cat] if cat else shares
        total = len(filtered)
        pagecount = max(1, (total + SHARE_PAGE_SIZE - 1) // SHARE_PAGE_SIZE)
        slice_ = filtered[(pg - 1) * SHARE_PAGE_SIZE: pg * SHARE_PAGE_SIZE]
        return {
            "page": pg,
            "pagecount": pagecount,
            "limit": SHARE_PAGE_SIZE,
            "total": total,
            "list": [self._share_card(s) for s in slice_],
        }

    # ---------------- 目录：直接子级（列表下钻） ----------------
    def _list_children_115(self, share: Dict[str, Any], cid: Any) -> List[Dict[str, Any]]:
        """带短缓存的直接子级列表：列表页刚拉过，详情页取同目录剧集时可直接复用"""
        key = "%s|%s|%s" % (share.get("share_code") or "", share.get("receive_code") or "", _to_text(cid))
        now = time.time()
        ent = self._dir_cache.get(key)
        if ent and (now - ent[0]) < 180:
            return [dict(x) for x in ent[1]]
        children = self._list_children_115_raw(share, cid)
        if children:
            if len(self._dir_cache) > 80:
                self._dir_cache.clear()
            self._dir_cache[key] = (now, [dict(x) for x in children])
        return children

    def _list_children_115_raw(self, share: Dict[str, Any], cid: Any) -> List[Dict[str, Any]]:
        words = self._block_words()
        out: List[Dict[str, Any]] = []
        seen = set()
        offset = 0
        while len(out) < 500 and offset < 1000:
            lst = self._share_snap_page(share, cid, offset, 100)
            before = len(out)
            for f in lst:
                if not isinstance(f, dict):
                    continue
                name = _to_text(f.get("n"))
                if not name or self._block_hit(name, words):
                    continue
                if _safe_int(f.get("fc"), 0) == 0:
                    c = _to_text(f.get("cid"))
                    if not c or ("d" + c) in seen:
                        continue
                    seen.add("d" + c)
                    out.append({"kind": "sd", "cid": c, "name": name})
                else:
                    fid = _to_text(f.get("fid"))
                    if not fid or ("f" + fid) in seen:
                        continue
                    seen.add("f" + fid)
                    out.append({
                        "kind": "sf" if _is_share_video_name(name) else "sn",
                        "fid": fid, "name": name, "size": _safe_int(f.get("s"), 0),
                    })
                if len(out) >= 500:
                    break
            if len(lst) < 100 or len(out) == before:
                break
            offset += 100
        return out

    def _share_list_dir(self, tid: str) -> Dict[str, Any]:
        raw = _to_text(tid)
        share: Optional[Dict[str, Any]] = None
        cid = ""
        m = re.match(r"^sd115:([A-Za-z0-9_-]+):([^:]*):(\d+)$", raw)
        if m:
            code, rc, c = m.group(1), m.group(2), m.group(3)
            share = self._share_or_placeholder(code, rc)
            cid = c
        else:
            m = re.match(r"^s115:([A-Za-z0-9_-]+)$", raw)
            if not m:
                return {"list": [], "page": 1, "pagecount": 1, "limit": 0, "total": 0}
            share = self._share_by_code(m.group(1))
            if not share:
                return {"list": [], "page": 1, "pagecount": 1, "limit": 0, "total": 0}
            cid = share.get("share_code") or ""

        effective_cid = _to_text(cid)
        try:
            children = self._list_children_115(share, cid)
            if not children and cid == (share.get("share_code") or ""):
                # 根 cid 兜底为 0（对齐 pan115.js）
                children = self._list_children_115(share, "0")
                effective_cid = "0"
            children.sort(key=lambda ch: (
                {"sd": 0, "sf": 1, "sn": 2}.get(ch.get("kind"), 3),
                _natural_key(ch.get("name")),
            ))
        except Exception as e:
            return {"list": [], "page": 1, "pagecount": 1, "limit": 0, "total": 0, "error": str(e), "msg": str(e)}

        rc = share.get("receive_code") or ""
        code = share.get("share_code") or ""
        category = share.get("category") or "115"
        rows: List[Dict[str, Any]] = []
        for ch in children:
            if ch["kind"] == "sd":
                vid = "sd115:%s:%s:%s" % (code, rc, ch["cid"])
                self._remember_hit(vid, {"name": ch["name"]})
                rows.append({
                    "vod_id": vid, "vod_name": ch["name"], "vod_pic": FOLDER_PIC,
                    "vod_remarks": "文件夹", "type_name": category,
                    "vod_content": "115 分享目录：%s" % ch["name"],
                    "vod_tag": "folder",
                })
            elif ch["kind"] == "sf":
                vid = "sf115:%s:%s:%s" % (code, rc, ch["fid"])
                self._remember_hit(vid, {"name": ch["name"], "size": ch["size"],
                                         "parent_cid": effective_cid})
                rows.append({
                    "vod_id": vid, "vod_name": ch["name"], "vod_pic": VIDEO_PIC,
                    "vod_remarks": _fmt_size_opt(ch["size"]) or "视频", "type_name": category,
                    "vod_content": "115 分享文件：%s" % ch["name"],
                })
            else:
                vid = "sn115:%s:%s:%s" % (code, rc, ch["fid"])
                self._remember_hit(vid, {"name": ch["name"], "size": ch["size"]})
                rows.append({
                    "vod_id": vid, "vod_name": ch["name"], "vod_pic": FOLDER_PIC,
                    "vod_remarks": _fmt_size_opt(ch["size"]) or "文件", "type_name": category,
                    "vod_content": "非视频文件",
                })
        return {
            "page": 1, "pagecount": 1,
            "limit": max(1, len(rows)), "total": len(rows), "list": rows,
        }

    # ---------------- 列文件：递归找视频 ----------------
    def _snap_list_files(self, share: Dict[str, Any], cid: Any,
                         max_count: int = 200, max_depth: int = 3,
                         recurse_all: bool = False, dir_label: str = "") -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        words = self._block_words()
        seen_cid = set()

        def walk(c: Any, depth: int, label: str) -> None:
            if depth > max_depth or len(out) >= max_count or not c or str(c) in seen_cid:
                return
            seen_cid.add(str(c))
            offset = 0
            folders: List[tuple] = []
            while len(out) < max_count and offset < 1000:
                lst = self._share_snap_page(share, c, offset, 100)
                if not lst:
                    break
                has_files = any(_safe_int(x.get("fc"), 0) == 1 for x in lst if isinstance(x, dict))
                for f in lst:
                    if not isinstance(f, dict):
                        continue
                    if _safe_int(f.get("fc"), 0) == 1 and f.get("fid"):
                        name = _to_text(f.get("n")) or _to_text(f.get("fid"))
                        if (not _is_share_video_name(name)
                                or self._block_hit(name, words)
                                or (label and self._block_hit(label, words))):
                            continue
                        out.append({
                            "fid": _to_text(f.get("fid")),
                            "name": name,
                            "size": _safe_int(f.get("s"), 0),
                            "dir": label or "",
                        })
                        if len(out) >= max_count:
                            return
                for folder in lst:
                    if not isinstance(folder, dict):
                        continue
                    if _safe_int(folder.get("fc"), 0) == 0 and folder.get("cid"):
                        if recurse_all or not has_files:
                            folders.append((_to_text(folder.get("cid")), _to_text(folder.get("n"))))
                if len(lst) < 100:
                    break
                offset += 100
            for fcid, fname in folders:
                next_label = ("%s/%s" % (label, fname))[:80] if label else fname
                walk(fcid, depth + 1, next_label)
                if len(out) >= max_count:
                    return

        walk(cid, 0, dir_label or "")
        return out

    def _list_share_files_by_code(self, share_code: str, receive_code: str) -> tuple:
        share = self._share_or_placeholder(share_code, receive_code)
        try:
            files = self._snap_list_files(share, share.get("share_code") or share_code,
                                          max_count=200, max_depth=3, recurse_all=True)
            if not files:
                files = self._snap_list_files(share, "0", max_count=200, max_depth=3, recurse_all=True)
        except Exception as e:
            return [], True, str(e)
        return files, False, ""

    # ---------------- 同目录剧集（播放页显示全集） ----------------
    def _share_sibling_files(self, share: Dict[str, Any], fid: str,
                             parent_cid: str = "") -> List[Dict[str, Any]]:
        """找分享内与 fid 同目录的视频文件（优先用已知父目录，其次浅层遍历定位）"""
        out: List[Dict[str, Any]] = []
        if parent_cid:
            try:
                children = self._list_children_115(share, parent_cid)
                out = [{"fid": c["fid"], "name": c["name"], "size": c.get("size") or 0}
                       for c in children if c.get("kind") == "sf" and c.get("fid")]
            except Exception:
                out = []
        if out and any(_to_text(f.get("fid")) == fid for f in out):
            return out
        found = self._discover_share_file_context(share, fid)
        return found or out

    def _discover_share_file_context(self, share: Dict[str, Any], fid: str,
                                     max_depth: int = 4,
                                     max_folders: int = 40) -> List[Dict[str, Any]]:
        """从分享根目录逐层查找包含 fid 的文件夹，返回该目录下的视频文件"""
        code = _to_text(share.get("share_code"))
        roots: List[str] = []
        if code:
            roots.append(code)
        if "0" not in roots:
            roots.append("0")
        queue = [(r, 0) for r in roots]
        seen = set()
        scanned = 0
        while queue and scanned < max_folders:
            cid, depth = queue.pop(0)
            ck = _to_text(cid)
            if not ck or ck in seen:
                continue
            seen.add(ck)
            scanned += 1
            try:
                children = self._list_children_115(share, ck)
            except Exception:
                continue
            videos = [{"fid": c["fid"], "name": c["name"], "size": c.get("size") or 0}
                      for c in children if c.get("kind") == "sf" and c.get("fid")]
            if any(_to_text(v.get("fid")) == fid for v in videos):
                return videos
            if depth < max_depth:
                for c in children:
                    if c.get("kind") == "sd" and c.get("cid"):
                        queue.append((c["cid"], depth + 1))
        return []

    def _personal_folder_videos(self, cid: Any) -> List[Dict[str, Any]]:
        """列个人盘某目录下的视频文件（用于播放页展示同目录全集）"""
        out: List[Dict[str, Any]] = []
        seen = set()
        page = 1
        while len(out) < SHARE_MAX_EPISODES and page <= 6:
            try:
                data = self._list_dir(_to_text(cid) or "0", page)
            except Exception:
                break
            lst = data.get("list") or []
            for it in lst:
                try:
                    if _is_folder(it) or not _is_video(it):
                        continue
                    pc = _item_pickcode(it)
                    if not pc or pc in seen:
                        continue
                    name = _item_name(it)
                    if self._block_hit(name):
                        continue
                    seen.add(pc)
                    out.append({
                        "fid": _to_text(it.get("fid")), "name": name,
                        "size": _safe_int(it.get("s") or it.get("size"), 0), "pc": pc,
                    })
                except Exception:
                    continue
            if len(lst) < PAGE_SIZE:
                break
            page += 1
        return out

    def _build_personal_episodes(self, files: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        result: List[Dict[str, str]] = []
        for f in _sort_episode_files(files)[:SHARE_MAX_EPISODES]:
            base = _to_text(f.get("name")) or "第1集"
            sz = _fmt_size_opt(f.get("size"))
            ep = ("%s %s" % (sz, base)) if sz else base
            result.append({"ep": ep, "url": _to_text(f.get("pc"))})
        return result

    def _filter_playable(self, files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        words = self._block_words()
        out = []
        for f in files or []:
            name = f.get("name") or ""
            if not _is_share_video_name(name):
                continue
            if self._block_hit(name, words):
                continue
            if f.get("dir") and self._block_hit(f.get("dir"), words):
                continue
            out.append(f)
        return out

    def _build_episodes(self, share_url: str, files: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        result: List[Dict[str, str]] = []
        for f in _sort_episode_files(files)[:SHARE_MAX_EPISODES]:
            base = _to_text(f.get("name")) or "第1集"
            sz = _fmt_size_opt(f.get("size"))
            ep = ("%s %s" % (sz, base)) if sz else base
            result.append({"ep": ep, "url": _share_play_token(
                share_url, f.get("fid") or "", f.get("name") or "", f.get("size") or 0
            )})
        return result

    @staticmethod
    def _join_lines(lines: List[Dict[str, Any]]) -> tuple:
        froms: List[str] = []
        urls: List[str] = []
        seen = set()
        for line in lines:
            items = line.get("items") or []
            if not items:
                continue
            name = ("115·%s" % line.get("label")) if line.get("label") else "115"
            if name in seen:
                i = 2
                while ("%s%d" % (name, i)) in seen:
                    i += 1
                name = "%s%d" % (name, i)
            seen.add(name)
            froms.append("%s(%d集)" % (name, len(items)))
            urls.append("#".join("%s$%s" % (it["ep"], it["url"]) for it in items))
        return "$$$".join(froms), "$$$".join(urls)

    @staticmethod
    def _lines_from_files(files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        by_dir: Dict[str, List[Dict[str, Any]]] = {}
        root: List[Dict[str, Any]] = []
        for f in files:
            d = _to_text(f.get("dir"))
            if not d:
                root.append(f)
            else:
                by_dir.setdefault(d, []).append(f)
        lines: List[Dict[str, Any]] = []
        if root:
            lines.append({"label": "", "files": root})
        for label, fs_ in by_dir.items():
            lines.append({"label": label[:40], "files": fs_})
        if len(lines) == 1:
            lines[0]["label"] = ""
        return lines

    # ---------------- 详情 ----------------
    @staticmethod
    def _single_row(vod_id: str, name: str, remarks: str = "", type_name: str = "",
                    content: str = "", from_: str = "", url: str = "") -> Dict[str, Any]:
        return {
            "vod_id": vod_id,
            "vod_name": name,
            "vod_pic": "",
            "vod_remarks": remarks or "",
            "type_name": type_name or "",
            "vod_content": content or "",
            "vod_play_from": from_ or "",
            "vod_play_url": url or "",
        }

    def _detail_one(self, one: str) -> Optional[Dict[str, Any]]:
        # ---- 我的115网盘 ----
        if one.startswith("LOCAL###"):
            dec = _decode_local_id(one)
            if not dec:
                return {"vod_id": one, "vod_name": "115资源"}
            if dec.get("kind") == "folder":
                return {
                    "vod_id": one,
                    "vod_name": dec.get("name") or "115资源",
                    "vod_remarks": "目录",
                    "vod_pic": FOLDER_PIC,
                }
            pickcode = dec.get("id") or ""
            name = dec.get("name") or "115资源"
            meta = self._get_hit(one)
            size = _safe_int(meta.get("size"), 0)
            kind = _to_text(dec.get("kind"))
            parent_cid = kind.split(":", 1)[1] if kind.startswith("file:") else ""
            if not parent_cid:
                parent_cid = _to_text(meta.get("parent_cid"))
            # 同目录剧集：从文件夹列播放页直接给出该文件夹下全部视频
            files: List[Dict[str, Any]] = []
            if parent_cid and pickcode:
                try:
                    files = self._personal_folder_videos(parent_cid)
                except Exception:
                    files = []
            if pickcode and files and not any(f.get("pc") == pickcode for f in files):
                files.append({"fid": "", "name": name, "size": size, "pc": pickcode})
            if pickcode and len(files) > 1:
                items = self._build_personal_episodes(files)
                url = "#".join("%s$%s" % (it["ep"], it["url"]) for it in items)
                total_size = sum(_safe_int(f.get("size"), 0) for f in files)
                return self._single_row(
                    one, name, "%d集 · %s" % (len(items), _format_size(total_size)),
                    "我的115", "115 网盘剧集：%s（同目录 %d 集）" % (name, len(items)),
                    PLAY_FROM, url,
                )
            return {
                "vod_id": one,
                "vod_name": name,
                "vod_pic": VIDEO_PIC,
                "vod_content": "文件名: %s" % name,
                "vod_play_from": PLAY_FROM,
                "vod_play_url": "正片$%s" % pickcode,
            }

        # ---- 搜索/浏览命中：分享内单文件 ----
        m = re.match(r"^sf115:([A-Za-z0-9_-]+):([^:]*):(\d+)$", one)
        if m:
            code, rc, fid = m.group(1), m.group(2), m.group(3)
            share = self._share_or_placeholder(code, rc)
            share_url = share.get("share_url") or _share_url_of(code, rc)
            meta = self._get_hit(one)
            name = _to_text(meta.get("name"))
            size = _safe_int(meta.get("size"), 0)
            parent_cid = _to_text(meta.get("parent_cid"))

            # 同目录剧集：找齐所在文件夹的视频，播放页显示全集
            siblings: List[Dict[str, Any]] = []
            try:
                siblings = self._share_sibling_files(share, fid, parent_cid)
            except Exception:
                siblings = []
            hit = next((f for f in siblings if _to_text(f.get("fid")) == fid), None)
            if hit:
                name = name or _to_text(hit.get("name"))
                size = size or _safe_int(hit.get("size"), 0)

            if not name:
                try:
                    files = self._snap_list_files(share, share.get("share_code") or code,
                                                  max_count=300, max_depth=3, recurse_all=True)
                    hit2 = next((f for f in files if _to_text(f.get("fid")) == fid), None)
                    if not hit2:
                        files = self._snap_list_files(share, "0", max_count=300, max_depth=3, recurse_all=True)
                        hit2 = next((f for f in files if _to_text(f.get("fid")) == fid), None)
                    if hit2:
                        name = hit2.get("name") or ""
                        size = _safe_int(hit2.get("size"), 0)
                except Exception:
                    pass
            if not name:
                name = fid

            if len(siblings) > 1:
                files = self._filter_playable(siblings)
                if not any(_to_text(f.get("fid")) == fid for f in files):
                    files.append({"fid": fid, "name": name, "size": size})
                if len(files) > 1:
                    items = self._build_episodes(share_url, files)
                    from_, url = self._join_lines([{"label": "", "items": items}])
                    total_size = sum(_safe_int(f.get("size"), 0) for f in files)
                    return self._single_row(
                        one, name, "%d集 · %s" % (len(items), _format_size(total_size)),
                        share.get("category") or "115",
                        "115 分享剧集：%s（同目录共 %d 集）" % (name, len(items)),
                        "115", url,
                    )

            ep = (("%s %s" % (_fmt_size_opt(size), name)).strip())
            token = _share_play_token(share_url, fid, name, size)
            return self._single_row(
                one, name, _fmt_size_opt(size) or share.get("title") or "",
                share.get("category") or "115",
                "115 分享文件：%s" % name,
                "115", "%s$%s" % (ep, token),
            )

        # ---- 搜索命中：分享内目录 ----
        m = re.match(r"^sd115:([A-Za-z0-9_-]+):([^:]*):(\d+)$", one)
        if m:
            code, rc, cid = m.group(1), m.group(2), m.group(3)
            share = self._share_or_placeholder(code, rc)
            share_url = share.get("share_url") or _share_url_of(code, rc)
            meta = self._get_hit(one)
            folder_name = _to_text(meta.get("name")) or "分享目录"
            files: List[Dict[str, Any]] = []
            err = ""
            try:
                files = self._snap_list_files(share, cid, max_count=300, max_depth=3,
                                              recurse_all=True, dir_label="")
                files = self._filter_playable(files)
            except Exception as e:
                err = str(e)
            if not files:
                return self._single_row(
                    one, folder_name, share.get("category") or "", share.get("category") or "115",
                    "115 分享目录%s" % (("读取失败：%s" % err) if err else "：未找到可播放视频"),
                )
            lines = [
                {"label": l.get("label") or "",
                 "items": self._build_episodes(share_url, l.get("files") or [])}
                for l in self._lines_from_files(files)
            ]
            from_, url = self._join_lines(lines)
            if not url:
                return self._single_row(one, folder_name, "", "", "无可播放视频")
            total_size = sum(_safe_int(f.get("size"), 0) for f in files)
            return self._single_row(
                one, folder_name, "%d集 · %s" % (len(files), _format_size(total_size)),
                share.get("category") or "115",
                "115 分享目录：%s" % folder_name, from_, url,
            )

        # ---- 非视频文件 ----
        m = re.match(r"^sn115:([A-Za-z0-9_-]+):([^:]*):(\d+)$", one)
        if m:
            code, rc, fid = m.group(1), m.group(2), m.group(3)
            share = self._share_by_code(code)
            meta = self._get_hit(one)
            name = _to_text(meta.get("name")) or fid
            size = _safe_int(meta.get("size"), 0)
            return self._single_row(
                one, name, _fmt_size_opt(size) or "非视频",
                (share or {}).get("category") or "115",
                "115 分享非视频文件：%s" % name,
            )

        # ---- 分享卡（首页/分类/标题搜索） ----
        m = re.match(r"^s115:([A-Za-z0-9_-]+)$", one)
        if not m:
            return {"vod_id": one, "vod_name": "115资源"}
        code = m.group(1)
        share = self._share_by_code(code)
        if not share:
            return {"vod_id": one, "vod_name": "115资源", "vod_content": "未找到该 115 分享"}

        share_url = share.get("share_url") or _share_url_of(code, share.get("receive_code") or "")
        files, dead, reason = self._list_share_files_by_code(code, share.get("receive_code") or "")
        if dead or not files:
            return self._single_row(
                one, share.get("title") or code, share.get("category") or "",
                share.get("category") or "",
                "115 分享不可用%s" % (("（%s）" % reason) if reason else ""),
            )

        files = self._filter_playable(files)
        if not files:
            return self._single_row(
                one, share.get("title") or code, share.get("category") or "",
                share.get("category") or "",
                "115 分享：未找到可播放视频",
            )

        lines = [
            {"label": l.get("label") or "", "items": self._build_episodes(share_url, l.get("files") or [])}
            for l in self._lines_from_files(files)
        ]
        from_, url = self._join_lines(lines)
        if not url:
            return {"vod_id": one, "vod_name": share.get("title") or code}
        total_size = sum(_safe_int(f.get("size"), 0) for f in files)
        ep_count = sum(len(l.get("items") or []) for l in lines)
        return self._single_row(
            one, share.get("title") or code,
            "%d集 · %s · %s" % (ep_count, _format_size(total_size), share.get("category") or "115"),
            share.get("category") or "115",
            "115 分享：%s（%s）" % (share.get("title") or code, code),
            from_, url,
        )

    # ---------------- 播放：分享直链 ----------------
    def _resolve_share(self, share_code: str, receive_code: str, file_id: str,
                       fallback_name: str = "", fallback_size: int = 0) -> Dict[str, Any]:
        self._require()

        body = _build_downurl_body({
            "share_code": share_code,
            "receive_code": receive_code or "",
            "file_id": file_id,
        })
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Content-Length": str(len(body)),
            "Cookie": self.cookie,
            "User-Agent": SHARE_UA,
            "Accept": "application/json",
            "Referer": "https://115.com/",
            "Origin": "https://115.com",
        }
        # Android 上 pro.api.115.com 证书链校验常失败（SSLCertVerificationError）
        # 对齐 pan115.js 用 http 端点；同时 verify=False 兜底 http 被重定向到 https 的场景
        try:
            import urllib3
            urllib3.disable_warnings()
        except Exception:
            pass
        r = None
        last_err = None
        for u in ("http://pro.api.115.com/app/share/downurl",
                  "https://pro.api.115.com/app/share/downurl"):
            try:
                r = self.session.post(u, data=body, headers=headers, timeout=20, verify=False)
                break
            except Exception as e:
                last_err = e
        if r is None:
            raise RuntimeError("115 分享直链请求失败: %s" % last_err)
        j = _safe_json(r.text, None)
        if not isinstance(j, dict):
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {}, "msg": "115 分享直链响应异常"}

        if j.get("state") is False:
            msg = _to_text(j.get("msg") or j.get("error") or "")
            if "登录" in msg or "登陆" in msg:
                return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                        "header": {}, "msg": "115 Cookie 已失效，请重新登录 115.com 后复制完整 Cookie"}
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {}, "msg": "115 分享直链获取失败: %s" % (msg or j.get("errno") or "未知错误")}

        inner: Any = {}
        data = j.get("data")
        try:
            if isinstance(data, str) and data:
                inner = json.loads(_decrypt_payload(data))
            elif isinstance(data, dict):
                inner = _decode_downurl_response(j) or data
            elif data is None:
                inner = _decode_downurl_response(j) or {}
            else:
                inner = _decode_downurl_response(j) or {}
        except Exception as e:
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {}, "msg": "115 分享直链解密失败: %s" % e}

        real_url = ""
        name = ""
        size = 0
        if isinstance(inner, dict):
            u = inner.get("url")
            if isinstance(u, str):
                real_url = u
            elif isinstance(u, dict):
                real_url = _to_text(u.get("url") or u.get("url_str"))
            name = _to_text(inner.get("fn") or inner.get("file_name") or inner.get("name"))
            size = _safe_int(inner.get("fs") or inner.get("file_size") or inner.get("size"), 0)
            if not real_url:
                # 兼容按 file_id 为 key 的返回：{ "<fid>": { "url": {...}, ... } }
                for v in inner.values():
                    if not isinstance(v, dict):
                        continue
                    uu = v.get("url")
                    if isinstance(uu, str) and uu:
                        real_url = uu
                    elif isinstance(uu, dict) and uu.get("url"):
                        real_url = _to_text(uu.get("url"))
                    if real_url:
                        name = name or _to_text(v.get("fn") or v.get("file_name") or v.get("name"))
                        size = size or _safe_int(v.get("fs") or v.get("file_size") or v.get("size"), 0)
                        break
            if not real_url:
                real_url = _find_url_deep(inner)
        elif isinstance(inner, list):
            real_url = _find_url_deep(inner)

        if not real_url:
            msg = _find_msg_deep(inner) if isinstance(inner, (dict, list)) else ""
            return {"parse": 0, "jx": 0, "playUrl": "", "url": "",
                    "header": {}, "msg": "115 限制: %s" % (msg or "未发现下载链接")}

        new_cookie = ""
        try:
            raw_headers = getattr(getattr(r, "raw", None), "headers", None)
            if raw_headers is not None and hasattr(raw_headers, "getlist"):
                new_cookie = _set_cookie_text(raw_headers.getlist("Set-Cookie"))
        except Exception:
            new_cookie = ""
        if not new_cookie:
            new_cookie = _set_cookie_text(r.headers.get("Set-Cookie"))
        final_cookie = "; ".join(c for c in (self.cookie, new_cookie) if c)

        lower = real_url.lower().split("?")[0]
        fmt = ""
        if lower.endswith(".m3u8"):
            fmt = "application/x-mpegURL"
        elif lower.endswith(".mp4"):
            fmt = "video/mp4"
        elif lower.endswith(".flv"):
            fmt = "video/x-flv"

        result: Dict[str, Any] = {
            "parse": 0,
            "jx": 0,
            "playUrl": "",
            "url": real_url,
            "header": {
                "User-Agent": BROWSER_UA,
                "Cookie": final_cookie,
                "Referer": "https://115.com/",
            },
        }
        if fmt:
            result["format"] = fmt

        # 取链响应未回传文件名/大小时，用播放参数里带的原始文件信息兜底（清理「最近接收」要用）
        if not name:
            name = _to_text(fallback_name)
        if not size:
            size = _safe_int(fallback_size, 0)

        # 可选：清理分享取链在「最近接收」里留下的副本（默认关闭，见文件头说明）
        # 放后台线程执行，避免删除/清空请求拖慢播放起播；清理失败不影响播放
        if self.cleanup_receive and name:
            try:
                import threading
                threading.Thread(
                    target=self._cleanup_share_receive_safe,
                    args=(name, size), daemon=True,
                ).start()
            except Exception:
                try:
                    self._cleanup_share_receive(name, size)
                except Exception:
                    pass
        return result

    def _cleanup_share_receive_safe(self, name: str, size: int) -> None:
        try:
            self._cleanup_share_receive(name, size)
        except Exception:
            pass

    # ---------------- 可选清理：最近接收副本（移植自 pan115.js，默认不启用） ----------------
    def _cleanup_share_receive(self, name: str, size: int) -> None:
        key = _to_text(name)
        cookie = _to_text(self.cookie)
        if not key or not cookie or not requests:
            return
        security_code = _to_text(self.security_code)
        recent_names = self._recent_cleanup_names
        recent_names.add(key)
        expect_size = _safe_int(size, 0)
        sess = requests.Session()
        headers = {
            "Cookie": cookie, "User-Agent": SHARE_UA,
            "Referer": "https://115.com/", "Accept": "application/json",
        }
        recent_cid = "2953105907515238801"
        try:
            matched = None
            for _ in range(4):
                try:
                    r = sess.get(
                        "https://webapi.115.com/files/search",
                        params={"search_value": key, "search_type": 0, "format": "json", "offset": 0, "limit": 20},
                        headers=headers, timeout=15,
                    )
                    hits = _safe_json(r.text, {}).get("data") or []
                    cands = [
                        h for h in hits
                        if _to_text(h.get("n")) == key
                        and (not expect_size or _safe_int(h.get("s"), 0) == expect_size)
                    ]
                    if cands:
                        # 优先删「最近接收」目录里的那份，降低误删自己同名的已有文件概率
                        matched = next(
                            (h for h in cands if _to_text(h.get("cid")) == recent_cid), cands[0]
                        )
                        break
                except Exception:
                    pass
                time.sleep(0.8)
            if not matched:
                return

            # 移入回收站（pid 优先用命中项 cid）
            try:
                data = {
                    "pid": str(matched.get("cid") or recent_cid),
                    "ignore_warn": "1",
                    "fid[0]": str(matched.get("fid") or ""),
                }
                sess.post(
                    "https://webapi.115.com/rb/delete", data=data,
                    headers={
                        "Cookie": cookie, "User-Agent": SHARE_UA,
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Referer": "https://web.115.com/",
                    },
                    timeout=15,
                )
            except Exception:
                return

            if not security_code:
                return
            try:
                time.sleep(0.4)
                rb = _safe_json(sess.get(
                    "https://webapi.115.com/rb",
                    params={"format": "json", "offset": 0, "limit": 50},
                    headers={"Cookie": cookie, "User-Agent": SHARE_UA, "Referer": "https://web.115.com/"},
                    timeout=15,
                ).text, {})
                items = rb.get("data") if isinstance(rb.get("data"), list) else []
                foreign = [it for it in items if _to_text(it.get("file_name")) not in recent_names]
                if foreign:
                    return
                cleaned = _safe_json(sess.post(
                    "https://webapi.115.com/rb/clean", data={"password": security_code},
                    headers={
                        "Cookie": cookie, "User-Agent": SHARE_UA,
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Referer": "https://web.115.com/",
                    },
                    timeout=15,
                ).text, {})
                if cleaned.get("state") is True:
                    recent_names.clear()
            except Exception:
                return
        finally:
            try:
                sess.close()
            except Exception:
                pass
