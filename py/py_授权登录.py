# -*- coding: utf-8 -*-
# OK影视专用 | 独立扫码登录源：夸克 / 百度 / 迅雷
# ---------------------------------------------------------------
# 用法：进入「扫码登录」分类 → 点对应网盘卡片：
#   · 手机上：自动跳转对应网盘 App 的授权确认页，点「确认登录」
#   · 电视上：截图本页二维码，用对应网盘 App 的「扫一扫-相册」识别
# 确认后回到「扫码登录」分类刷新一次，凭据自动合并写入 网盘ck.json，
# 退出本源重新进入即可在其他源里生效。
# ---------------------------------------------------------------
# 链路来源（均实测）：
#   百度：passport.baidu.com getqrcode → unicast 长轮询 → qrbdusslogin 取 BDUSS/STOKEN
#   夸克：uop.quark.cn getTokenForQrcodeLogin → getServiceTicketByQrcodeToken
#         → pan.quark.cn/account/info 取 set-cookie
#   迅雷：对齐 jar 设置中心「设置迅雷Token」——
#         POST xluser-ssl.xunlei.com/v1/auth/device/code
#              {"client_id":"XW-G4v1H72tgfJym","scope":""} → verification_uri_complete 作二维码
#         轮询 POST /v1/auth/token
#              {"client_id":"Xp6vsxz_7IYVw2BB","device_code":...,
#               "grant_type":"urn:ietf:params:oauth:grant-type:device_code"}
#         未确认=4050 authorization_pending；确认后包装成 jar 同款完整凭据
#             {"deviceid":"32位","token_resp":{完整token}} 存入 xunleick，
#             与 Spider 移植的开源 jar 提取逻辑格式严格对齐。
#   APP授权跳转（对齐 jar）：夸克 com.quark.clouddrive/com.quark.browser → com.ucpro.MainActivity
#         百度 com.baidu.netdisk；迅雷 com.xunlei.downloadprovider →
#         com.xunlei.downloadprovider.launch.LaunchActivity2

import os
import re
import sys
import json
import time
import ssl
import hashlib
import urllib.error
import urllib.parse
import urllib.request

try:
    import requests as _requests
    try:
        _requests.packages.urllib3.disable_warnings()
    except Exception:
        pass
except Exception:
    _requests = None

# OK影视要求 class Spider(base.spider.Spider)；独立测试环境无该模块时给空基类
try:
    sys.path.append('..')
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def init(self, extend=""):
            pass


UA_PC = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE


def log(*a):
    try:
        print("[qrlogin] " + " ".join(str(x)[:400] for x in a))
    except Exception:
        pass


try:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
except NameError:
    _BASE_DIR = "."


# ------------------------------------------------------------------ 会话缓存
_CACHE_FILE = os.path.join(_BASE_DIR, ".qr_login_cache.json")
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


# ------------------------------------------------------------------ HTTP 底座
class Resp(object):
    def __init__(self, status_code, text, headers, url=""):
        self.status_code = status_code
        self.text = text or ""
        self.headers = headers or {}
        self.url = url

    def json(self, default=None):
        try:
            return json.loads(self.text)
        except Exception:
            return default


def http(url, method="GET", headers=None, body=None, timeout=25, retry=1):
    """统一请求；body 为 dict/list 时自动 JSON 序列化。"""
    h = {}
    if headers:
        for k, v in headers.items():
            if v is not None:
                h[k] = v
    if _requests is not None:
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
                r = _requests.request(method.upper(), url, headers=h,
                                      timeout=timeout, verify=False, **kw)
                hs = {k.lower(): v for k, v in r.headers.items()}
                return Resp(r.status_code, r.text, hs, getattr(r, "url", url))
            except Exception as e:
                last = e
        log("http fail(requests)", url[:120], last)
        return Resp(0, "", {}, url)
    # 降级 urllib
    if body is not None:
        if isinstance(body, (dict, list)):
            body = jdumps(body)
            if not any(k.lower() == "content-type" for k in h):
                h["Content-Type"] = "application/json"
        if isinstance(body, str):
            body = body.encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=dict(
        {"User-Agent": UA_PC, "Accept": "*/*"}, **h), method=method.upper())
    last = None
    for _ in range(max(1, retry + 1)):
        try:
            with urllib.request.build_opener(
                    urllib.request.HTTPSHandler(context=_CTX)) as op:
                with op.open(req, timeout=timeout) as r:
                    content = r.read()
                    try:
                        text = content.decode("utf-8")
                    except Exception:
                        text = content.decode("utf-8", "ignore")
                    hs = {k.lower(): v for k, v in r.headers.items()}
                    return Resp(r.status_code, text, hs, r.geturl())
        except Exception as e:
            last = e
    log("http fail(urllib)", url[:120], last)
    return Resp(0, "", {}, url)


# ------------------------------------------------------------------ CK 文件
def _ck_candidate_paths(v):
    """把路径展开成多个候选（脚本目录向上遍历 + cwd + 常见存储目录）。"""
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


def _qr_ck_candidates():
    """网盘ck.json 候选位置，按优先级：手机根目录 → /sdcard → py源所在文件夹。"""
    return ("/storage/emulated/0/网盘ck.json",
            "/sdcard/网盘ck.json",
            os.path.join(_BASE_DIR, "网盘ck.json"))


def _qr_ck_existing():
    """返回第一个真实存在的 网盘ck.json 路径；都没有返回 None。"""
    for p in _qr_ck_candidates():
        try:
            if os.path.isfile(p):
                return p
        except Exception:
            pass
    return None


def _qr_load_ck_data():
    """读第一个已存在的 网盘ck.json，返回 (dict, path)。"""
    path = _qr_ck_existing()
    if not path:
        return {}, None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f) or {}
        if isinstance(data, dict):
            return data, path
    except Exception as e:
        log("扫码登录读CK失败", path, e)
    return {}, path


def _qr_save_ck(**kv):
    """凭据优先写进手机根目录的 网盘ck.json（合并保留原有键）；
    根目录写不进再依次退到 /sdcard、py源所在文件夹。"""
    data, _ = _qr_load_ck_data()
    data.update(kv)
    last = None
    for path in _qr_ck_candidates():
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            log("扫码登录CK已写入", path, list(data.keys()))
            return True, path
        except Exception as e:
            last = e
            log("扫码登录写CK失败", path, e)
    return False, str(last or "无可用路径")


def _qr_read_ck():
    """读 网盘ck.json（根目录优先），返回各键是否已配置。"""
    data, _ = _qr_load_ck_data()
    out = {}
    for k in ("quarkck", "baiduck", "xunleick", "userId", "ucck"):
        v = data.get(k)
        out[k] = bool(v)
    return out


# ------------------------------------------------------------------ Cookie 工具
def _sc_to_cookie(sc):
    """把合并的 set-cookie 头拆成 Cookie 串（去掉 Path/Expires 等属性）。"""
    out = []
    for frag in str(sc or "").split(","):
        head = frag.split(";")[0].strip()
        if "=" not in head:
            continue
        k = head.split("=", 1)[0].strip()
        if k.lower() in ("path", "domain", "expires", "max-age", "samesite",
                         "secure", "httponly", "version"):
            continue
        if k:
            out.append(head)
    return ";".join(out)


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
        if k.lower() in ("path", "domain", "expires", "max-age", "samesite",
                         "secure", "httponly"):
            continue
        if k in _QK_KEEP_CK or v:
            out[k] = v
    return "; ".join("%s=%s" % (k, v) for k, v in out.items())


# ------------------------------------------------------------------ 扫码会话
_QR_SESS_KEY = "qr_login_sess"
_QR_TTL = 240          # 百度/夸克二维码有效期（秒）
_XL_TTL = 110          # 迅雷 device_code expires_in=120，留点余量


# 各网盘 App 图标（分类页卡片封面用）；二维码改到详情页展示
_ICON = {
    "baidu": "https://mdn.alipayobjects.com/asap_serivce/uri/file/as/upload_image_bd3594f4fb014cafbf583887875e495a.jpg",
    "quark": "https://mdn.alipayobjects.com/asap_serivce/uri/file/as/upload_image_4ace0217b23f4110a6dd511acf230694.jpg",
    "xunlei": "https://mdn.alipayobjects.com/asap_serivce/uri/file/as/upload_image_75e2e7d2d7c546cea93cfea973af1f8a.jpg",
}
# 全透明占位图：状态卡/成功提示不需要封面，用透明图避免 App 显示默认占位图
_BLANK_PIC = "https://mdn.alipayobjects.com/asap_serivce/uri/file/as/upload_image_8c156f14809d471a9cffa71870bdbc58.png"


def _qr_item(name, pic, remark="", vid="qrlogin"):
    return {"vod_id": vid, "vod_name": name, "vod_pic": pic or _BLANK_PIC,
            "vod_remarks": remark}


# ------------------------------------------------------------------ 百度
def _baidu_qr_create():
    try:
        h = {"User-Agent": UA_PC, "Referer": "https://pan.baidu.com/"}
        j = http("https://passport.baidu.com/v2/api/getqrcode?lp=pc&qrloginfrom=pc",
                 headers=h, timeout=10).json({}) or {}
        if j.get("errno") != 0 or not j.get("sign"):
            return None
        return {"sign": j["sign"], "img": "https://" + j.get("imgurl", ""),
                "t": time.time(), "ttl": _QR_TTL}
    except Exception as e:
        log("百度二维码创建失败", e)
        return None


def _baidu_fetch_userid(bduss):
    """取百度账号数字ID（即 dlna 签名需要的 userId，注意不是 pan 的 uk）。
    用 BDUSS 走 tieba client 登录接口换取 user.id。"""
    try:
        ts = str(int(time.time()))
        data = {
            "bdusstoken": bduss + "|null",
            "channel_id": "", "channel_uid": "", "stErrorNums": "0",
            "subapp_type": "mini", "timestamp": ts + "922",
            "_client_type": "2", "_client_version": "7.0.0.0",
            "_phone_imei": "000000000000000", "from": "mini_ad_wandoujia",
            "model": "MI 6",
        }
        cuid = hashlib.md5((bduss + "_7.0.0.0_000000000000000_mini_ad_wandoujia")
                           .encode("utf-8")).hexdigest().upper()
        data["cuid"] = cuid + "|000000000000000"
        raw = "".join(k + "=" + data[k] for k in sorted(data.keys())) + "tiebaclient!!!"
        data["sign"] = hashlib.md5(raw.encode("utf-8")).hexdigest().upper()
        body = urllib.parse.urlencode(data).encode("utf-8")
        r = http("http://tieba.baidu.com/c/s/login", method="POST",
                 headers={"User-Agent": "bdtb for Android 6.9.2.1",
                          "Cookie": "ka=open",
                          "Content-Type": "application/x-www-form-urlencoded"},
                 body=body, timeout=12)
        j = r.json({}) or {}
        uid = str(((j.get("user") or {}).get("id")) or "")
        if uid:
            log("百度userId获取成功", uid)
        else:
            log("百度userId获取失败", r.text[:160])
        return uid
    except Exception as e:
        log("百度userId接口异常", e)
        return ""


def _baidu_qr_poll(sess):
    """返回 (status, data)；status: waiting / ok / expired / fail"""
    h = {"User-Agent": UA_PC, "Referer": "https://pan.baidu.com/"}
    try:
        r = http("https://passport.baidu.com/channel/unicast?channel_id=" + sess["sign"],
                 headers=h, timeout=8, retry=0)
    except Exception:
        return ("waiting", None)  # unicast 是长轮询，超时＝还没扫
    j = r.json({}) or {}
    if not j or j.get("errno") != 0:
        return ("expired", None)
    cv = j.get("channel_v") or {}
    if isinstance(cv, str):
        cv = jloads(cv, {}) or {}
    try:
        if int(cv.get("status", -1)) != 0:
            return ("waiting", None)
    except Exception:
        return ("waiting", None)
    v = cv.get("v") or ""
    if not v:
        return ("expired", None)
    try:
        r2 = http("https://passport.baidu.com/v3/login/main/qrbdusslogin?v=%d&bduss=%s"
                  % (int(time.time() * 1000), v), headers=h, timeout=10)
        sc = r2.headers.get("set-cookie") or ""
        m = re.search(r"BDUSS=([^;,]+)", sc)
        if not m:
            return ("fail", None)
        ck = "BDUSS=" + m.group(1)
        temp = _sc_to_cookie(sc)
        r3 = http("https://pan.baidu.com/disk/main?from=homeFlow",
                  headers={"User-Agent": UA_PC, "Referer": "https://pan.baidu.com/",
                           "Cookie": temp}, timeout=10)
        m2 = re.search(r"STOKEN=([^;,]+)", r3.headers.get("set-cookie") or "")
        if m2:
            ck += ";STOKEN=" + m2.group(1)
        # userId = 百度账号数字ID（dlna 签名必需），用 BDUSS 换取；不是 pan 的 uk
        uid = _baidu_fetch_userid(m.group(1))
        return ("ok", (ck, uid))
    except Exception as e:
        log("百度扫码取CK失败", e)
        return ("fail", None)


# ------------------------------------------------------------------ 夸克
def _quark_qr_create():
    try:
        j = http("https://uop.quark.cn/cas/ajax/getTokenForQrcodeLogin?client_id=532&v=1.2",
                 timeout=10).json({}) or {}
        token = ((j.get("data") or {}).get("members") or {}).get("token") or ""
        if not token:
            return None
        url = ("https://su.quark.cn/4_eMHBJ?token=" + token +
               "&client_id=532&ssb=weblogin&uc_param_str="
               "&uc_biz_str=S%3Acustom%7COPT%3ASAREA%400%7COPT%3AIMMERSIVE%401"
               "%7COPT%3ABACK_BTN_STYLE%400")
        return {"token": token, "url": url, "t": time.time(), "ttl": _QR_TTL}
    except Exception as e:
        log("夸克二维码创建失败", e)
        return None


def _quark_qr_poll(sess):
    try:
        j = http("https://uop.quark.cn/cas/ajax/getServiceTicketByQrcodeToken"
                 "?client_id=532&v=1.2&token=" + sess["token"], timeout=10).json({}) or {}
        if j.get("message") != "ok":
            return ("waiting", None)
        st = ((j.get("data") or {}).get("members") or {}).get("service_ticket") or ""
        if not st:
            return ("expired", None)
        r2 = http("https://pan.quark.cn/account/info?st=" + st + "&lw=scan",
                  headers={"User-Agent": UA_PC, "Accept": "application/json, text/plain, */*",
                           "Referer": "https://pan.quark.cn/"}, timeout=10)
        ck = qk_prune_cookie(_sc_to_cookie(r2.headers.get("set-cookie") or ""))
        if not ck:
            return ("fail", None)
        return ("ok", ck)
    except Exception as e:
        log("夸克扫码取CK失败", e)
        return ("fail", None)


# ------------------------------------------------------------------ 迅雷（对齐 jar 设置迅雷Token）
XL_UA = ("ANDROID-com.xunlei.downloadprovider/25.0.6.30 netWorkType/WIFI appid/40 "
         "deviceName/Android_Android deviceModel/Android OSVersion/12 "
         "protocolVersion/301 platformVersion/10 sdkVersion/513006 Oauth2Client/0.9 "
         "(Linux 4_14_186-g844fd19c60e0) (JAVA 0)")
XL_QR_CLIENT_ID = "XW-G4v1H72tgfJym"     # jar buildXunleiQrInfo 用的取码 client_id
XL_TOKEN_CLIENT_ID = "Xp6vsxz_7IYVw2BB"  # jar handleXunlei / token 刷新用的 client_id


def _xunlei_qr_create():
    try:
        h = {"User-Agent": XL_UA, "Content-Type": "application/json; charset=utf-8"}
        r = http("https://xluser-ssl.xunlei.com/v1/auth/device/code",
                 method="POST", headers=h,
                 body={"client_id": XL_QR_CLIENT_ID, "scope": ""}, timeout=10)
        j = r.json({}) or {}
        dc = j.get("device_code") or ""
        url = j.get("verification_uri_complete") or j.get("verification_url") or ""
        if not dc or not url:
            log("迅雷取码失败", r.text[:200])
            return None
        return {"device_code": dc, "url": url, "t": time.time(), "ttl": _XL_TTL}
    except Exception as e:
        log("迅雷二维码创建失败", e)
        return None


def _xunlei_qr_poll(sess):
    try:
        h = {"User-Agent": XL_UA, "Content-Type": "application/json; charset=utf-8"}
        r = http("https://xluser-ssl.xunlei.com/v1/auth/token",
                 method="POST", headers=h,
                 body={"client_id": XL_TOKEN_CLIENT_ID,
                       "device_code": sess["device_code"],
                       "grant_type": "urn:ietf:params:oauth:grant-type:device_code"},
                 timeout=10)
        j = r.json({}) or {}
        if j.get("access_token"):
            # 对齐 jar 完整凭据格式：{"deviceid":"32位","token_resp":{token...}}。
            # 直接输出扁平 token 会让 Spider 退化成游客随机 deviceid；这里生成端
            # 就补齐 deviceid + token_resp 包裹层，Spider 读到即是完整登录态。
            # deviceid 用与 Spider 侧相同算法从 sub 派生，稳定且跨扫码一致。
            _seed = str(j.get("sub") or j.get("user_id") or j.get("access_token") or "")
            _deviceid = hashlib.md5(("xl_" + _seed).encode("utf-8")).hexdigest()
            return ("ok", jdumps({"deviceid": _deviceid, "token_resp": j}))
        err = j.get("error") or ""
        if err in ("authorization_pending", "slow_down"):
            return ("waiting", None)
        log("迅雷授权轮询结束", err or r.text[:200])
        return ("expired", None)
    except Exception as e:
        log("迅雷扫码取token失败", e)
        return ("fail", None)


# ------------------------------------------------------------------ APP授权跳转
def _qr_android_context():
    """拿应用上下文，用于唤起网盘 App 的授权页。"""
    try:
        from java import jclass
        ctx = jclass("android.app.ActivityThread").currentApplication()
        if ctx is not None:
            return ctx
    except Exception:
        pass
    return None


def _qr_start_intent(url, packages, activity=None):
    """对齐 jar 的 APP授权：用 VIEW 意图在网盘 App 里打开授权链接。
    packages 依次尝试；全部失败退回系统默认；再失败返回 False。"""
    if not url:
        return False
    try:
        from java import jclass
        Intent = jclass("android.content.Intent")
        Uri = jclass("android.net.Uri")
        ctx = _qr_android_context()
        if ctx is None:
            log("扫码授权跳转失败：拿不到上下文")
            return False
        NEW_TASK = 0x10000000
        for pkg in packages:
            try:
                intent = Intent("android.intent.action.VIEW", Uri.parse(url))
                if activity:
                    intent.setComponent(jclass("android.content.ComponentName")(pkg, activity))
                else:
                    intent.setPackage(pkg)
                intent.addFlags(NEW_TASK)
                ctx.startActivity(intent)
                log("扫码授权已跳转 →", pkg)
                return True
            except Exception as e:
                log("跳转尝试失败", pkg, e)
        try:
            intent = Intent("android.intent.action.VIEW", Uri.parse(url))
            intent.addFlags(NEW_TASK)
            ctx.startActivity(intent)
            return True
        except Exception as e:
            log("扫码授权系统兜底失败", e)
    except Exception as e:
        log("扫码授权跳转异常", e)
    return False


_QR_QUARK_PKGS = ("com.quark.clouddrive", "com.quark.browser")
_QR_BAIDU_PKGS = ("com.baidu.netdisk",)
_QR_XUNLEI_PKGS = ("com.xunlei.downloadprovider",)
_XL_ACTIVITY = "com.xunlei.downloadprovider.launch.LaunchActivity2"


def _qr_pic(url):
    """把授权链接转成二维码图片（电视端截图用）。
    用国内服务（pwmqr，实测 0.1s 内返回）；此前的 qrserver 在国外，
    手机加载要 3~5 秒，是夸克/迅雷二维码出图慢的根因。"""
    try:
        return ("https://api.pwmqr.com/qrcode/create/?url="
                + urllib.parse.quote(url, safe=""))
    except Exception:
        return ""


def _qr_open_app(kind):
    """点击卡片 → 唤起网盘 App 的授权确认页（同 jar 的 APP授权按钮）。"""
    now = time.time()
    sess = kv_get(_QR_SESS_KEY, None)
    if not isinstance(sess, dict):
        sess = {}
    if kind == "quark":
        s = sess.get("quark")
        if not isinstance(s, dict) or now - s.get("t", 0) > s.get("ttl", _QR_TTL):
            s = _quark_qr_create()
            if not s:
                return False, "夸克"
            s["fresh"] = True
            sess["quark"] = s
            kv_set(_QR_SESS_KEY, sess)
        return _qr_start_intent(s["url"], _QR_QUARK_PKGS, "com.ucpro.MainActivity"), "夸克"
    if kind == "baidu":
        s = sess.get("baidu")
        if not isinstance(s, dict) or now - s.get("t", 0) > s.get("ttl", _QR_TTL):
            s = _baidu_qr_create()
            if not s:
                return False, "百度"
            s["fresh"] = True
            sess["baidu"] = s
        if not s.get("jump"):
            s["jump"] = ("https://wappass.baidu.com/wp/?qrlogin&t=%d&error=0&sign=%s"
                         "&cmd=login&lp=pc&adapter=3&qrloginfrom=pc"
                         % (int(s["t"]), s["sign"]))
        kv_set(_QR_SESS_KEY, sess)
        return _qr_start_intent(s["jump"], _QR_BAIDU_PKGS), "百度"
    if kind == "xunlei":
        s = sess.get("xunlei")
        if not isinstance(s, dict) or now - s.get("t", 0) > s.get("ttl", _XL_TTL):
            s = _xunlei_qr_create()
            if not s:
                return False, "迅雷"
            s["fresh"] = True
            sess["xunlei"] = s
            kv_set(_QR_SESS_KEY, sess)
        return _qr_start_intent(s["url"], _QR_XUNLEI_PKGS, _XL_ACTIVITY), "迅雷"
    return False, ""


# ------------------------------------------------------------------ 一级页（分类）
_POLLERS = (("baidu", _baidu_qr_create, _baidu_qr_poll),
            ("quark", _quark_qr_create, _quark_qr_poll),
            ("xunlei", _xunlei_qr_create, _xunlei_qr_poll))

_NAMES = {"baidu": "百度网盘", "quark": "夸克网盘", "xunlei": "迅雷云盘"}


def _qr_login_page():
    now = time.time()
    sess = kv_get(_QR_SESS_KEY, None)
    if not isinstance(sess, dict):
        sess = {}
    res = {"baidu": None, "quark": None, "xunlei": None}  # None=等待, 数据, "fail"
    # 过期就换新码；刚生成的码本轮不轮询（避免白等）
    for key, fn, poll in _POLLERS:
        s = sess.get(key)
        if not isinstance(s, dict) or now - s.get("t", 0) > s.get("ttl", _QR_TTL):
            s = fn()
            if s:
                s["fresh"] = True
                sess[key] = s
        if isinstance(sess.get(key), dict):
            if sess[key].get("fresh"):
                sess[key].pop("fresh", None)
                continue
            st, data = poll(sess[key])
            if st == "ok":
                res[key] = data
                sess.pop(key, None)
            elif st == "expired":
                s = fn()
                if s:
                    s["fresh"] = True
                    sess[key] = s
    kv_set(_QR_SESS_KEY, sess)
    ck = _qr_read_ck()
    items = []
    # ① 登录成功提示
    if res["baidu"]:
        kv_baidu, kv_uid = res["baidu"]
        if kv_uid:
            # userId 必须随 baiduck 一起写（账号JSON形态，jar 配置中心同款）：
            # 部分源在真机上 kv 缓存不可写，只写顶层 userId 会读不到 → 播放签名失败。
            # 嵌在 baiduck 里随 set_cookie 进内存最稳；顶层 userId 同时保留，兼容旧源。
            kv = {"baiduck": jdumps({"userId": kv_uid, "cookie": kv_baidu}),
                  "userId": kv_uid}
        else:
            kv = {"baiduck": kv_baidu}
        ok, path = _qr_save_ck(**kv)
        items.append(_qr_item(
            "✅ 百度网盘登录成功！凭据已写入：%s\n退出本源重新进入即可生效"
            % path if ok else "❌ 百度登录成功但写文件失败，把这条截图发我看下",
            "", "成功"))
    if res["quark"]:
        ok, path = _qr_save_ck(quarkck=res["quark"])
        items.append(_qr_item(
            "✅ 夸克网盘登录成功！凭据已写入：%s\n退出本源重新进入即可生效"
            % path if ok else "❌ 夸克登录成功但写文件失败，把这条截图发我看下",
            "", "成功"))
    if res["xunlei"]:
        ok, path = _qr_save_ck(xunleick=res["xunlei"])
        items.append(_qr_item(
            "✅ 迅雷云盘登录成功！凭据已写入：%s\n退出本源重新进入即可生效"
            % path if ok else "❌ 迅雷登录成功但写文件失败，把这条截图发我看下",
            "", "成功"))
    # ② 三张网盘卡片（封面用各网盘图标，二维码在详情页看）
    for key, _, _ in _POLLERS:
        s = sess.get(key)
        if not isinstance(s, dict):
            continue
        pic = _ICON.get(key) or (s.get("img") if key == "baidu" else _qr_pic(s.get("url") or ""))
        if not pic:
            continue
        items.append(_qr_item(
            "%s｜点我查看二维码大图，截图后用%sApp扫一扫-相册选图，确认后回本页刷新"
            % (_NAMES[key], _NAMES[key].replace("网盘", "").replace("云盘", "")),
            pic, "点我看二维码", "qrlogin_" + key))
    if not items:
        items.append(_qr_item("二维码获取失败，网络可能不通，稍后重进本页再试", "", ""))
    return {"page": 1, "pagecount": 1, "limit": len(items), "total": len(items),
            "list": items}


# ------------------------------------------------------------------ OK影视入口
TAG = "扫码登录"


def home(filter=False):
    return jdumps({"class": [{"type_id": "qrlogin", "type_name": "扫码登录"}],
                   "filters": {}, "list": []})


def homeVod():
    return {"list": []}


def category(tid="qrlogin", pg="1", filter=False, extend=None):
    try:
        return jdumps(_qr_login_page())
    except Exception as e:
        log(TAG, "category fail", e)
        return jdumps({"page": 1, "pagecount": 1, "limit": 0, "total": 0, "list": [],
                       "msg": str(e)[:160]})


def search(wd="", quick=False, pg="1"):
    return jdumps({"list": []})


def detail(id=None, *a, **kw):
    """点击网盘卡片：只在本页显示二维码大图供截图/扫一扫，绝不跳转浏览器下载软件。"""
    raw = id
    if raw is None and a:
        raw = a[0]
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else ""
    if isinstance(raw, dict):
        raw = raw.get("vod_id") or raw.get("id") or ""
    if str(raw).startswith("qrlogin"):
        kind = str(raw).replace("qrlogin_", "")
        name = _NAMES.get(kind, kind)
        short = name.replace("网盘", "").replace("云盘", "")
        pic = ""
        if kind in ("baidu", "quark", "xunlei"):
            now = time.time()
            sess = kv_get(_QR_SESS_KEY, None)
            if not isinstance(sess, dict):
                sess = {}
            ttl = _XL_TTL if kind == "xunlei" else _QR_TTL
            s = sess.get(kind)
            _creators = {"baidu": _baidu_qr_create, "quark": _quark_qr_create,
                         "xunlei": _xunlei_qr_create}
            # 码不存在或已过期 → 现生成一张；本页不轮询，刷新由分类页负责
            if not isinstance(s, dict) or now - s.get("t", 0) > ttl:
                s = _creators[kind]()
                if s:
                    s["fresh"] = True
                    sess[kind] = s
                    kv_set(_QR_SESS_KEY, sess)
            if isinstance(s, dict):
                # 百度用官方码图（百度App可识别）；夸克/迅雷用登录URL现场生成
                pic = s.get("img") if kind == "baidu" else _qr_pic(s.get("url") or "")
        tip = ("【%s 扫码登录】\n"
               "本页上方就是当前有效的登录二维码大图，不会再跳转到浏览器。\n\n"
               "① 手机%sApp → 扫一扫 → 从相册选图，选这张二维码截图；\n"
               "② 在 App 里点「确认登录」；\n"
               "③ 回到「扫码登录」分类刷新一次，凭据自动保存，即可播放。\n\n"
               "（如截图不便，也可用手机对准屏幕直接扫）"
               % (name, short))
        if not pic:
            tip = "二维码获取失败，请返回「扫码登录」分类刷新后重试。" + tip
        # 保留一条播放线路：Ok影视详情页靠它把二维码图片交给播放器显示。
        # play() 返回的是图片URL(parse:0)，只显示二维码，不会跳浏览器/下载。
        return jdumps({"list": [{"vod_id": str(raw), "vod_name": name + "·扫码二维码",
                                 "vod_pic": pic, "vod_remarks": "截图扫码",
                                 "vod_play_from": "扫码二维码" if pic else "",
                                 "vod_play_url": ("扫码二维码$" + pic) if pic else "",
                                 "vod_content": tip}]})
    return jdumps({"list": [{"vod_id": str(raw or ""), "vod_name": "扫码登录",
                             "vod_content": "请回到「扫码登录」分类操作。"}]})


def play(flag=None, id=None, vipFlags=None, *a, **kw):
    # 详情页「扫码授权」线路：把二维码图片直接丢给播放器显示（可截图）
    u = id if isinstance(id, str) else ""
    if (u.startswith("https://api.pwmqr.com/")
            or u.startswith("https://api.qrserver.com/")
            or u.startswith("https://passport.baidu.com/")):
        return jdumps({"parse": 0, "url": u, "header": {}})
    return jdumps({"parse": 0, "url": "", "error": "本源仅用于扫码登录，无播放功能"})


def _jd(x):
    if isinstance(x, dict):
        return x
    if isinstance(x, str):
        return jloads(x, {}) or {}
    return {}


# =====================================================================
# OK影视 标准 Spider 外壳
# =====================================================================
class Spider(_BaseSpider):
    def __init__(self):
        try:
            super(Spider, self).__init__()
        except Exception:
            pass
        self._ext = {}

    def getName(self):
        return "扫码登录"

    def init(self, extend=""):
        try:
            super(Spider, self).init(extend)
        except Exception:
            pass
        return self

    def homeContent(self, filter):
        return _jd(home(filter))

    def homeVideoContent(self):
        return homeVod()

    def categoryContent(self, tid, pg, filter, extend):
        return _jd(category(tid, pg, filter, extend))

    def searchContent(self, key, quick, pg="1"):
        return _jd(search(key, quick, pg))

    def detailContent(self, ids):
        return _jd(detail(ids[0] if isinstance(ids, (list, tuple)) and ids else ids))

    def playerContent(self, flag, id, vipFlags):
        return _jd(play(flag, id, vipFlags))

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass