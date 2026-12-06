# -*- coding: utf-8 -*-
import os
import re
import json
import time
import base64
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote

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

WEB_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")
BROWSER_UA = WEB_UA + " 115Browser/36.0.0 Chromium/125.0"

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
    ""#115ck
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
    return {
        "vod_id": _encode_local_id(name, id_, "file"),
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
        self.extend = json.dumps(extend, ensure_ascii=False)

    def homeContent(self, filter: Any = None) -> Dict[str, Any]:
        return {"class": [{"type_id": "0", "type_name": "My115"}], "filters": {}}

    def homeVideoContent(self) -> Dict[str, Any]:
        return {"list": []}

    def categoryContent(self, tid: Any, pg: Any = 1, filter: Any = None, extend: Any = None) -> Dict[str, Any]:
        return self._115_category(_to_text(tid), pg)

    def detailContent(self, ids: Any) -> Dict[str, Any]:
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids else str(ids or "")
        rows: List[Dict[str, Any]] = []
        for one in vid.split(","):
            one = one.strip()
            if not one:
                continue
            dec = _decode_local_id(one)
            if not dec:
                rows.append({"vod_id": one, "vod_name": "115资源"})
                continue
            if dec.get("kind") == "folder":
                rows.append({
                    "vod_id": one,
                    "vod_name": dec.get("name") or "115资源",
                    "vod_remarks": "目录",
                    "vod_pic": FOLDER_PIC,
                })
            else:
                rows.append({
                    "vod_id": one,
                    "vod_name": dec.get("name") or "115资源",
                    "vod_pic": VIDEO_PIC,
                    "vod_content": "文件名: %s" % (dec.get("name") or ""),
                    "vod_play_from": PLAY_FROM,
                    "vod_play_url": "正片$%s" % (dec.get("id") or ""),
                })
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
                        out.append(_map_item(it))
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
        result = {
            "list": uniq,
            "page": page,
            "pagecount": pagecount,
            "limit": SEARCH_LIMIT,
            "total": total or len(uniq),
        }
        if msg:
            result["msg"] = msg
        return result

    def playerContent(self, flag: Any, ids: Any, vipFlags: Any = None) -> Dict[str, Any]:
        vid = str(ids[0]) if isinstance(ids, (list, tuple)) and ids else str(ids or "")
        pickcode = vid.split("$")[-1] if "$" in vid else vid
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