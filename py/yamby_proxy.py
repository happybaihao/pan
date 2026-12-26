# coding=utf-8
#!/usr/bin/python
# ============================================================================
# Emby 直连源（catvod py 源 / OK影视 · 影视仓 · TVBox 通用）
# yamby_proxy 简化优化版 v6（只保留「直连 Emby」一种模式）
# ============================================================================
# 面向：自建服 / 朋友服、账号密码登录、strm / 网盘片源、需要观看记录。
#
# 播放方式只有一种：直连 Emby —— 返回 /emby/Videos/{id}/stream?static=true...，
# token 只走 X-Emby-Token 请求头；302 到网盘/CDN 由 Emby 服务端处理，播放器
# 直接请求 Emby 即可（等同原版 playMode=emby）。不再提供脚本跟 302 取 CDN 直链
# （cdn）与后台测速（auto），详情页也不再拆「直连/高速」两条重复线路。
#
# 相对原 yamby_proxy.py 保留/修正的点：
#   1) token 不进 URL：API 与流请求只走 X-Emby-Token 头；需要兼容不转发请求头
#      的播放器时设 tokenQuery=true（追加 X-Emby-Token 查询参数）。
#   2) 401 token 过期：内存 / 9978 缓存作废 → 强制重登 → 原请求重放一次。
#   3) 会话上报：PlaybackInfo 带 MediaSourceId，Sessions/Playing 用实际
#      MediaSourceId；新开播放先给上一条会话发 Stopped 再建新会话；守护线程
#      用 Event.wait 可立即停；有 RuntimeTicks 时播完自动收尾。
#   4) 缓存键含「服务器+用户」隔离；搜索支持分页；首页可选回填最近入库
#      （homeList）；剧集可列出全部 MediaSource（episodeAllSources）。
#   5) 异常不再静默：失败返回 msg 并记 last_error；debug=true 打印日志。
#   6) 封面 imageKey 保留 api_key 查询参数，如 nginx 会拦可设 false。
#
# 前缀型反代（例如 https://emby.5671234.xyz/http://1.2.3.4:8096）：
#   把完整地址直接填进 server（或 "server":"https://emby.5671234.xyz",
#   "upstream":"http://1.2.3.4:8096"）。直连模式下所有请求都按 baseUrl 发出，
#   注意前缀里要写全 http:// 或 https://，与 Emby 实际协议一致。
#
# extend 示例（全部可选项，只写 server/username/password 即可跑）：
# {
#   "server": "http://192.168.1.10:8096",
#   "username": "yourname",
#   "password": "yourpass",
#   "apiKey": "",                // 有 api_key 可不填账号密码（userId 可选）
#   "userId": "",
#   "silentPlay": true,          // true=不上报会话；公益服/要看观看记录设 false
#   "reportProgress": true,      // silentPlay=false 时后台定时上报进度
#   "reportInterval": 30,
#   "episodeAllSources": true,   // 剧集多版本全部列出；false=只取第一个
#   "maxSources": 6,
#   "tokenQuery": false,         // 播放器不带自定义头时设 true，追加 X-Emby-Token 查询参数
#   "verify": false,             // 自签证书保持 false；正规证书可设 true
#   "timeout": 15,
#   "connectTimeout": 5,
#   "pageSize": 30,
#   "searchSize": 50,
#   "cache": 0,                  // 列表/搜索缓存秒数，0=关
#   "homeList": true,
#   "homeLimit": 18,
#   "includeTypes": "Movie,Series",
#   "skipLibs": "播放列表,相机,收藏,专题,继续",
#   "imageKey": true,
#   "proxy": "",                  // 盒子本机出站代理（Clash 等），能直连 server 就留空
#   "upstream": "",               // 路径前缀型反代可显式填回源地址，如 http://1.2.3.4:8096
#   "thread": 0,
#   "threadBase": "http://127.0.0.1:7777/",
#   "deviceName": "Yamby",
#   "clientVersion": "1.0.2",
#   "ua": "Yamby/1.0.2(Android)",
#   "tokenTtl": 21600,
#   "shellCache": true,          // 壳提供 9978 缓存时持久化 token
#   "debug": false
# }
# ============================================================================
import hashlib
import json
import re
import threading
import time
from uuid import uuid4
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import requests

try:
    import urllib3
    from requests.packages.urllib3.exceptions import InsecureRequestWarning
    urllib3.disable_warnings(InsecureRequestWarning)
except Exception:
    pass

try:
    from base.spider import Spider as BaseSpider
except Exception:
    BaseSpider = object

_TICKS = 10000000
_LOCK = threading.RLock()
_TOKEN_CACHE = {}
_ALIVE = {}          # key -> stop_event（当前设备的保活线程）


# ---------------------------------------------------------------------------
# 路径前缀型反代识别：如 https://emby.5671234.xyz/http://1.2.3.4:8096
#   仅用于判断 server 是否已带「回源前缀」；配合 upstream 配置做拼接。
# ---------------------------------------------------------------------------
_PREFIX_SCHEMED_RE = re.compile(r'^/(https?://[^/]+)(/.*)?$', re.I)
_PREFIX_HOSTPORT_RE = re.compile(r'^/((?:[A-Za-z0-9._-]+|\[[0-9A-Fa-f:]+\]):\d{2,5})(/.*)?$')


def _parse_prefix_target(host):
    """从地址 path 解析路径前缀反代的回源目标；不是此类反代返回 ('', '')。"""
    try:
        path = urlsplit(host or '').path or ''
        m = _PREFIX_SCHEMED_RE.match(path)
        if m:
            return m.group(1).rstrip('/'), (m.group(2) or '').rstrip('/')
        m = _PREFIX_HOSTPORT_RE.match(path)
        if m:
            return m.group(1).rstrip('/'), (m.group(2) or '').rstrip('/')
    except Exception:
        pass
    return '', ''


class Spider(BaseSpider):
    def getName(self):
        return 'EMBY_Pro'

    # ---------------- 初始化 ----------------
    def init(self, extend):
        cfg = {}
        try:
            if extend:
                cfg = json.loads(extend) if isinstance(extend, str) else (extend or {})
        except Exception as e:
            self.last_error = '配置解析失败：%s' % e
            cfg = {}

        self.baseUrl = str(cfg.get('server', '') or cfg.get('host', '') or '').strip().rstrip('/')
        if self.baseUrl and not self.baseUrl.startswith('http://') and not self.baseUrl.startswith('https://'):
            self.baseUrl = 'http://' + self.baseUrl
        self.username = str(cfg.get('username', '') or '').strip()
        self.password = str(cfg.get('password', '') or '')
        self.apiKey = str(cfg.get('apiKey', '') or cfg.get('token', '') or '').strip()
        self.userId = str(cfg.get('userId', '') or '').strip()
        self.proxy_str = str(cfg.get('proxy', '') or '').strip()

        # ---- 前缀反代配合：server 只写反代域名时，可用 upstream 补出回源前缀 ----
        up = str(cfg.get('upstream', '') or '').strip().rstrip('/')
        if up:
            if '://' not in up:
                up = 'http://' + up
            tgt, _sfx = _parse_prefix_target(self.baseUrl)
            if not tgt:
                self.baseUrl = self.baseUrl.rstrip('/') + '/' + up

        self.thread = int(cfg.get('thread', 0) or 0)
        self.timeout = max(3, int(cfg.get('timeout', 15) or 15))
        self.connectTimeout = max(2, int(cfg.get('connectTimeout', 5) or 5))
        self.pageSize = max(1, int(cfg.get('pageSize', 30) or 30))
        self.searchSize = max(1, int(cfg.get('searchSize', 50) or 50))
        self.cacheTtl = max(0, int(cfg.get('cache', 0) or 0))
        self.tokenTtl = max(300, int(cfg.get('tokenTtl', 6 * 3600) or 6 * 3600))
        self.verify = bool(cfg.get('verify', False))
        self.shellCache = bool(cfg.get('shellCache', True))
        self.debug = bool(cfg.get('debug', False))

        # 设备伪装
        self.clientName = str(cfg.get('deviceName', '') or cfg.get('clientName', '') or 'Yamby')
        self.clientVersion = str(cfg.get('clientVersion', '') or '1.0.2')
        self.ua = str(cfg.get('ua', '') or ('Yamby/%s(Android)' % self.clientVersion))

        # 会话上报
        self.silentPlay = bool(cfg.get('silentPlay', True))
        self.reportProgress = bool(cfg.get('reportProgress', True))
        self.reportInterval = max(5, int(cfg.get('reportInterval', 30) or 30))
        self.maxReportHours = max(1, int(cfg.get('maxReportHours', 6) or 6))

        # 封面
        self.imageKey = bool(cfg.get('imageKey', True))

        # 播放（只有直连 Emby 一种模式）
        self.tokenQuery = bool(cfg.get('tokenQuery', False))

        # 列表
        self.includeTypes = str(cfg.get('includeTypes', 'Movie,Series') or 'Movie,Series')
        self.maxSources = max(1, int(cfg.get('maxSources', 6) or 6))
        self.episodeAllSources = bool(cfg.get('episodeAllSources', True))
        self.homeList = bool(cfg.get('homeList', True))
        self.homeLimit = max(1, int(cfg.get('homeLimit', 18) or 18))

        skip = cfg.get('skipLibs', '播放列表,相机,收藏,专题,继续')
        if isinstance(skip, (list, tuple)):
            self.skipLibs = tuple(str(x) for x in skip if str(x))
        else:
            self.skipLibs = tuple(x.strip() for x in str(skip or '').split(',') if x.strip())

        self.threadBase = str(cfg.get('threadBase', 'http://127.0.0.1:7777/') or '')
        if self.threadBase and not self.threadBase.endswith('/'):
            self.threadBase += '/'

        # 会话对象
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': self.ua, 'Accept': 'application/json'})
        self.session.verify = self.verify
        if self.proxy_str:
            try:
                p = self.proxy_str
                if p.startswith('socks5'):
                    proxy_url = p if '://' in p else 'socks5h://' + p
                elif p.startswith('http'):
                    proxy_url = p
                else:
                    proxy_url = 'http://' + p
                self.session.proxies = {'http': proxy_url, 'https': proxy_url}
            except Exception:
                pass

        if self.username:
            self.deviceId = hashlib.md5(self.username.encode('utf-8')).hexdigest()
        elif self.apiKey:
            self.deviceId = hashlib.md5(self.apiKey.encode('utf-8')).hexdigest()
        else:
            self.deviceId = str(uuid4())

        self.session.headers['X-Emby-Authorization'] = self._auth_header()

        self.last_error = ''
        self._cache_ok = None
        self._detailMap = {}
        self._runtime = {}
        self._cache = {}
        self._home_memo = (0, [])

    def _log(self, msg):
        self.last_error = str(msg)
        if self.debug:
            print('[EMBY_Pro] %s' % msg)

    # ---------------- 基础工具 ----------------
    def _full(self, path):
        if path.startswith('http://') or path.startswith('https://'):
            return path
        if not path.startswith('/'):
            path = '/' + path
        return self.baseUrl + path

    def _cache_get(self, key):
        if self.cacheTtl <= 0:
            return None
        item = self._cache.get(key)
        if not item:
            return None
        if item[0] < time.time():
            self._cache.pop(key, None)
            return None
        return item[1]

    def _cache_set(self, key, value):
        if self.cacheTtl <= 0:
            return
        if len(self._cache) > 400:
            now = time.time()
            for k in [k for k, v in list(self._cache.items()) if v[0] < now][:100]:
                self._cache.pop(k, None)
        self._cache[key] = (time.time() + self.cacheTtl, value)

    # ---------------- HTTP ----------------
    def _auth_header(self):
        return 'MediaBrowser Client="%s", Device="%s", DeviceId="%s", Version="%s"' % (
            self.clientName, self.clientName, self.deviceId, self.clientVersion)

    def _rq(self, method, path, token=None, params=None, headers=None, body=None,
            timeout=None, allow_redirects=True, stream=False):
        """统一请求入口：token 只放 X-Emby-Token 头，绝不拼进 URL。"""
        url = self._full(path)
        h = {'User-Agent': self.ua}
        if token:
            h['X-Emby-Token'] = token
        if headers:
            h.update(headers)

        p = {}
        for k, v in (params or {}).items():
            if str(k).lower() in ('x-emby-token', 'api_key', 'apikey', 'token'):
                continue
            if v is None:
                continue
            p[k] = v

        kw = {'params': p, 'headers': h, 'timeout': (self.connectTimeout, timeout or self.timeout),
              'allow_redirects': allow_redirects, 'stream': stream}
        if body is not None:
            kw['json'] = body
        try:
            return self.session.request(method, url, **kw)
        except Exception as e:
            self._log('请求异常 %s %s: %s' % (method, path.split('?')[0][:80], str(e)[:100]))
            return None

    def _call(self, method, path, params=None, body=None, token=None, timeout=None,
              allow_redirects=True, stream=False, retry_auth=True):
        """带 token 过期的单次自动重登重试。"""
        tok = token
        if not tok:
            info = self.getAccessToken()
            tok = (info or {}).get('AccessToken')
        r = self._rq(method, path, token=tok, params=params, body=body, timeout=timeout,
                     allow_redirects=allow_redirects, stream=stream)
        if r is not None and r.status_code == 401 and retry_auth and tok and not self.apiKey:
            self._log('token 可能过期，强制重登重试一次')
            self._forget_token()
            info2 = self.getAccessToken(force=True)
            tok2 = (info2 or {}).get('AccessToken')
            if tok2:
                r = self._rq(method, path, token=tok2, params=params, body=body, timeout=timeout,
                             allow_redirects=allow_redirects, stream=stream)
        if r is not None and r.status_code >= 400:
            self._log('HTTP %s %s' % (r.status_code, path.split('?')[0][:80]))
        return r

    def _ctx(self, force=False):
        info = self.getAccessToken(force=force)
        if not info:
            return '', ''
        user = info.get('User') or {}
        return str(user.get('Id') or ''), str(info.get('AccessToken') or '')

    # ---------------- token ----------------
    def _tkey(self):
        raw = '%s|%s|%s' % (self.baseUrl, self.username, hashlib.md5(self.password.encode('utf-8')).hexdigest())
        return 'emby_token_' + hashlib.md5(raw.encode('utf-8')).hexdigest()

    def _forget_token(self):
        key = self._tkey()
        with _LOCK:
            _TOKEN_CACHE.pop(key, None)
        try:
            self.delCache(key)
        except Exception:
            pass

    def getAccessToken(self, force=False):
        if self.apiKey:
            return self._key_info()
        if not self.baseUrl or not self.username:
            self._log('缺少 server 或 username 配置')
            return None
        key = self._tkey()
        now = time.time()
        if not force:
            with _LOCK:
                c = _TOKEN_CACHE.get(key)
            if c and c.get('v') and c.get('t', 0) > now - self.tokenTtl:
                return c['v']
            cached = self.getCache(key)
            if isinstance(cached, dict) and cached.get('AccessToken'):
                with _LOCK:
                    _TOKEN_CACHE[key] = {'v': cached, 't': now}
                return cached
        info = self._login()
        if info:
            with _LOCK:
                _TOKEN_CACHE[key] = {'v': info, 't': time.time()}
            self.setCache(key, info)
        return info

    def _key_info(self):
        if not self.userId:
            for path, pick in (('/emby/Users/Me', None), ('/emby/Sessions', 'sess')):
                r = self._rq('GET', path, token=self.apiKey)
                if not r or r.status_code != 200:
                    continue
                try:
                    d = r.json()
                except Exception:
                    continue
                if pick is None:
                    self.userId = str((d or {}).get('Id') or '')
                else:
                    arr = d or []
                    one = next((x for x in arr if x.get('UserId') and x.get('DeviceId') == self.deviceId), None)
                    if not one:
                        one = next((x for x in arr if x.get('UserId')), None)
                    if one:
                        self.userId = str(one.get('UserId') or '')
                if self.userId:
                    break
        if not self.userId:
            self._log('apiKey 模式无法解析 userId，请在配置里补 userId')
        return {'AccessToken': self.apiKey, 'User': {'Id': self.userId, 'Name': 'apiKey'}}

    def _login(self):
        url = '/emby/Users/AuthenticateByName'
        params = {
            'X-Emby-Client': self.clientName,
            'X-Emby-Device-Name': self.clientName,
            'X-Emby-Device-Id': self.deviceId,
            'X-Emby-Client-Version': self.clientVersion,
        }
        headers = {
            'Content-Type': 'application/json; charset=UTF-8',
            'X-Emby-Authorization': self._auth_header(),
        }
        body = {'Username': self.username, 'Pw': self.password}
        attempts = [
            {'params': params, 'json': body},
            {'params': dict(params, Username=self.username, Pw=self.password), 'json': None},
        ]
        for a in attempts:
            kw = dict(params=a['params'], headers=headers,
                      timeout=(self.connectTimeout, self.timeout))
            if a['json'] is not None:
                kw['json'] = a['json']
            try:
                r = self.session.post(self._full(url), **kw)
            except Exception as e:
                self._log('登录请求异常：%s' % str(e)[:100])
                continue
            if r.status_code == 200:
                try:
                    d = r.json()
                except Exception:
                    continue
                if d.get('AccessToken') and (d.get('User') or {}).get('Id'):
                    self._log('登录成功：%s' % ((d.get('User') or {}).get('Name') or self.username))
                    return d
            else:
                self._log('登录失败 HTTP %s：%s' % (r.status_code, r.text.strip()[:120]))
        return None

    # ---------------- 首页 / 分类 / 搜索 ----------------
    def _libraries(self):
        uid, token = self._ctx()
        if not uid:
            return []
        key = 'views|%s' % uid
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        r = self._call('GET', '/emby/Users/%s/Views' % uid, token=token)
        if not r or r.status_code != 200:
            return []
        cats = []
        try:
            items = r.json().get('Items', [])
        except Exception:
            return []
        for it in items:
            name = str(it.get('Name') or '').strip()
            lid = str(it.get('Id') or '')
            if not name or not lid:
                continue
            if any(x and x in name for x in self.skipLibs):
                continue
            cats.append({'type_name': name, 'type_id': lid})
        self._cache_set(key, cats)
        return cats

    def _item_dict(self, it, token):
        vid = str(it.get('Id') or '')
        return {
            'vod_id': vid,
            'vod_name': str(it.get('Name') or ''),
            'vod_pic': self._img(vid, it, token, 400),
            'vod_remarks': str(it.get('ProductionYear', '') or ''),
            'vod_year': str(it.get('ProductionYear', '') or ''),
        }

    def _recent(self, uid, token):
        now = time.time()
        if self._home_memo[0] > now:
            return self._home_memo[1]
        key = 'home|%s' % uid
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        r = self._call('GET', '/emby/Users/%s/Items' % uid, token=token, params={
            'SortBy': 'DateLastContentAdded',
            'SortOrder': 'Descending',
            'IncludeItemTypes': self.includeTypes,
            'Recursive': 'true',
            'Limit': str(self.homeLimit),
            'Fields': 'ProductionYear',
            'EnableImageTypes': 'Primary',
            'ImageTypeLimit': '1',
        })
        vids = []
        if r is not None and r.status_code == 200:
            try:
                for it in (r.json().get('Items') or []):
                    if isinstance(it, dict) and it.get('Id'):
                        vids.append(self._item_dict(it, token))
            except Exception as e:
                self._log('首页列表解析失败：%s' % str(e)[:80])
        self._home_memo = (now + 20, vids)
        self._cache_set(key, vids)
        return vids

    def homeContent(self, filter=False):
        rows = []
        try:
            rows = self._libraries()
        except Exception as e:
            self._log('首页分类异常：%s' % str(e)[:100])
        lst = []
        if self.homeList:
            try:
                uid, token = self._ctx()
                if uid:
                    lst = self._recent(uid, token)
            except Exception as e:
                self._log('首页回填异常：%s' % str(e)[:100])
        out = {'class': rows, 'filters': {}, 'list': lst}
        if self.last_error and not rows:
            out['msg'] = self.last_error
        return out

    def homeVideoContent(self):
        lst = []
        try:
            if self.homeList:
                uid, token = self._ctx()
                if uid:
                    lst = self._recent(uid, token)
        except Exception as e:
            self._log('homeVideoContent 异常：%s' % str(e)[:100])
        return {'list': lst}

    def categoryContent(self, cid, page=1, filter=False, ext=None):
        page = max(1, int(page or 1))
        limit = self.pageSize
        key = 'cat|%s|%s|%s' % (cid, page, limit)
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        try:
            uid, token = self._ctx()
            if not uid:
                return {'page': page, 'pagecount': page, 'limit': limit, 'total': 0,
                        'list': [], 'msg': self.last_error or '未登录'}
            r = self._call('GET', '/emby/Users/%s/Items' % uid, token=token, params={
                'SortBy': 'DateLastContentAdded,SortName',
                'SortOrder': 'Descending',
                'IncludeItemTypes': self.includeTypes,
                'ParentId': cid,
                'Recursive': 'true',
                'StartIndex': str((page - 1) * limit),
                'Limit': str(limit),
                'Fields': 'ProductionYear',
                'EnableImageTypes': 'Primary',
                'ImageTypeLimit': '1',
                'EnableUserData': 'false',
            })
            if not r or r.status_code != 200:
                return {'page': page, 'pagecount': page, 'limit': limit, 'total': 0,
                        'list': [], 'msg': self.last_error or '分类请求失败'}
            d = r.json()
            videos = [self._item_dict(it, token) for it in (d.get('Items') or [])
                      if isinstance(it, dict) and it.get('Id')]
            total = int(d.get('TotalRecordCount') or 0)
            pagecount = (total + limit - 1) // limit if total else page
            out = {'page': page, 'pagecount': max(1, pagecount),
                   'limit': limit, 'total': total, 'list': videos}
            self._cache_set(key, out)
            return out
        except Exception as e:
            self._log('分类异常：%s' % str(e)[:100])
            return {'page': page, 'pagecount': page, 'limit': limit, 'total': 0,
                    'list': [], 'msg': str(e)[:120]}

    def searchContent(self, keywords, quick=False, page=1):
        page = max(1, int(page or 1))
        word = str(keywords or '').strip()
        limit = self.searchSize
        if not word:
            return {'list': [], 'page': page, 'pagecount': 0, 'limit': limit, 'total': 0}
        key = 'search|%s|%s' % (word, page)
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        try:
            uid, token = self._ctx()
            if not uid:
                return {'list': [], 'page': page, 'pagecount': 0, 'limit': limit,
                        'total': 0, 'msg': self.last_error or '未登录'}
            r = self._call('GET', '/emby/Users/%s/Items' % uid, token=token, params={
                'SearchTerm': word,
                'IncludeItemTypes': self.includeTypes,
                'Recursive': 'true',
                'StartIndex': str((page - 1) * limit),
                'Limit': str(limit),
                'Fields': 'ProductionYear',
                'EnableImageTypes': 'Primary',
                'ImageTypeLimit': '1',
            })
            if not r or r.status_code != 200:
                return {'list': [], 'page': page, 'pagecount': 0, 'limit': limit,
                        'total': 0, 'msg': self.last_error or '搜索请求失败'}
            d = r.json()
            vids = [self._item_dict(it, token) for it in (d.get('Items') or [])
                    if isinstance(it, dict) and it.get('Id')]
            total = int(d.get('TotalRecordCount') or len(vids))
            out = {'list': vids, 'page': page,
                   'pagecount': (total + limit - 1) // limit if total else page,
                   'limit': limit, 'total': total}
            self._cache_set(key, out)
            return out
        except Exception as e:
            self._log('搜索异常：%s' % str(e)[:100])
            return {'list': [], 'page': page, 'pagecount': 0, 'limit': limit,
                    'total': 0, 'msg': str(e)[:120]}

    def searchContentPage(self, key, quick=False, pg='1'):
        return self.searchContent(key, quick, pg)

    # ---------------- 详情 ----------------
    def _item_detail(self, item_id, uid, token):
        cached = self._detailMap.get(item_id)
        if cached:
            return cached
        paths = []
        if uid:
            paths.append('/emby/Users/%s/Items/%s' % (uid, item_id))
        paths.append('/emby/Items/%s' % item_id)
        field_sets = [
            {'Fields': 'MediaSources,Overview,Genres,ProductionYear'},
            {'Fields': 'Overview,Genres,ProductionYear'},
            {},
        ]
        for path in paths:
            for fp in field_sets:
                params = dict(fp, UserId=uid) if uid else dict(fp)
                r = self._call('GET', path, token=token, params=params)
                if r is None or r.status_code != 200:
                    continue
                try:
                    j = r.json()
                except Exception:
                    continue
                if isinstance(j, dict) and j.get('Id'):
                    self._detailMap[item_id] = j
                    if len(self._detailMap) > 400:
                        for k in list(self._detailMap.keys())[:80]:
                            self._detailMap.pop(k, None)
                    return j
        return None

    def _seasons(self, series_id, uid, token):
        r = self._call('GET', '/emby/Shows/%s/Seasons' % series_id, token=token,
                       params={'UserId': uid} if uid else None)
        if r is not None and r.status_code == 200:
            try:
                return r.json().get('Items') or []
            except Exception:
                return []
        return []

    def _episodes(self, series_id, season_id, uid, token):
        for extra in ({'Fields': 'MediaSources'}, {}):
            params = dict(extra, SeasonId=season_id, UserId=uid, Limit='1000')
            r = self._call('GET', '/emby/Shows/%s/Episodes' % series_id, token=token, params=params)
            if r is not None and r.status_code == 200:
                try:
                    items = r.json().get('Items') or []
                except Exception:
                    items = []
                if items:
                    return items
        return []

    def _children(self, parent_id, uid, token):
        r = self._call('GET', '/emby/Users/%s/Items' % uid, token=token, params={
            'ParentId': parent_id,
            'Fields': 'ProductionYear',
            'ImageTypeLimit': '1',
            'StartIndex': '0',
            'Limit': '1000',
        })
        out = []
        if r is not None and r.status_code == 200:
            try:
                for it in (r.json().get('Items') or []):
                    if isinstance(it, dict) and it.get('Id'):
                        out.append(it)
            except Exception:
                pass
        return out

    def _fill_lines(self, entries, play_from, play_url, tag):
        """entries: [(label, item_id, source_id)] → 单线路 tag；pid = item_id[_source_id]。"""
        if not entries:
            play_from.append(tag)
            play_url.append('')
            return
        lines = []
        for label, eid, sid in entries:
            lines.append('%s$%s' % (label, eid + ('_' + sid if sid else '')))
        play_from.append(tag)
        play_url.append('#'.join(lines))

    def detailContent(self, did_list):
        try:
            if isinstance(did_list, str):
                did = did_list
            elif isinstance(did_list, (list, tuple)):
                did = did_list[0] if did_list else ''
            else:
                did = ''
            did = str(did or '').strip()
            if not did:
                return {'list': []}
            uid, token = self._ctx()
            if not uid:
                return {'list': [], 'msg': self.last_error or '登录失败，请检查 server/账号/密码'}
            it = self._item_detail(did, uid, token)
            if not it:
                return {'list': [], 'msg': self.last_error or '未取到条目详情'}

            self._runtime[did] = int(it.get('RunTimeTicks') or 0)
            vod = {
                'vod_id': did,
                'vod_name': str(it.get('Name') or ''),
                'vod_pic': self._img(did, it, token, 400),
                'type_name': ((it.get('Genres') or ['未知']) or ['未知'])[0],
                'vod_year': str(it.get('ProductionYear', '') or ''),
                'vod_remarks': str(it.get('ProductionYear', '') or ''),
                'vod_content': str(it.get('Overview') or '').replace('\xa0', ' ').strip() or '暂无简介',
            }

            play_from, play_url = [], []
            is_folder = bool(it.get('IsFolder', False))
            item_type = str(it.get('Type') or '')

            if not is_folder or item_type == 'Movie':
                sources = it.get('MediaSources') or []
                if not sources:
                    sources = self._pb_sources(did, uid, token)
                if not sources:
                    sources = [{}]
                sources = sources[:self.maxSources]
                entries = []
                for idx, s in enumerate(sources[:self.maxSources]):
                    if not isinstance(s, dict):
                        continue
                    label = str(s.get('Name') or '') or ('源%d' % (idx + 1))
                    if self._is_remote(s):
                        label += '[strm]'
                    label = label.replace('#', '-').replace('$', '|')
                    entries.append((label, did, str(s.get('Id') or '')))
                self._fill_lines(entries, play_from, play_url, 'EMBY')
            elif item_type == 'Series' or is_folder:
                entries = []
                seasons = self._seasons(did, uid, token) if item_type == 'Series' else []
                if seasons:
                    for season in seasons:
                        sid_s = str(season.get('Id') or '')
                        if not sid_s:
                            continue
                        s_name = str(season.get('Name') or '').strip()
                        eps = self._episodes(did, sid_s, uid, token)
                        for ep in eps:
                            eid = str(ep.get('Id') or '')
                            if not eid:
                                continue
                            e_name = str(ep.get('Name') or '').strip()
                            srcs = ep.get('MediaSources') or []
                            if not self.episodeAllSources:
                                srcs = srcs[:1]
                            srcs = srcs[:self.maxSources] or [{}]
                            for idx, s in enumerate(srcs):
                                if isinstance(s, dict):
                                    if not s.get('RunTimeTicks') and ep.get('RunTimeTicks'):
                                        self._runtime[eid] = max(self._runtime.get(eid, 0),
                                                                 int(ep.get('RunTimeTicks') or 0))
                                label = ('%s %s' % (s_name, e_name)).strip()
                                if len(srcs) > 1 and isinstance(s, dict):
                                    sname = str(s.get('Name') or '') or ('源%d' % (idx + 1))
                                    label += ' [%s]' % sname
                                    if self._is_remote(s):
                                        label += '[strm]'
                                label = label.replace('#', '-').replace('$', '|')
                                sid = str((s or {}).get('Id') or '') if isinstance(s, dict) else ''
                                entries.append((label, eid, sid))
                    self._fill_lines(entries, play_from, play_url, 'EMBY-剧集')
                else:
                    # 非剧集文件夹：列子项
                    for child in self._children(did, uid, token):
                        cid = str(child.get('Id') or '')
                        if not cid:
                            continue
                        name = str(child.get('Name') or '').replace('#', '-').replace('$', '|').strip()
                        if name:
                            entries.append((name, cid, ''))
                    self._fill_lines(entries, play_from, play_url, 'EMBY-目录')

            vod['vod_play_from'] = '$$$'.join(play_from)
            vod['vod_play_url'] = '$$$'.join(play_url)
            return {'list': [vod]}
        except Exception as e:
            self._log('详情异常：%s' % str(e)[:120])
            return {'list': [], 'msg': str(e)[:120]}

    # ---------------- 播放 ----------------
    def _is_remote(self, src):
        if not isinstance(src, dict):
            return False
        c = str(src.get('Container') or '').strip().lower()
        if c == 'strm':
            return True
        if src.get('IsRemote') is True:
            return True
        if str(src.get('Protocol') or '').strip().lower() in ('http', 'https'):
            return True
        p = str(src.get('Path') or '')
        return p.startswith('http://') or p.startswith('https://')

    def _pb_sources(self, item_id, uid, token):
        r = self._call('POST', '/emby/Items/%s/PlaybackInfo' % item_id, token=token,
                       params={'UserId': uid} if uid else {}, body={})
        if r is not None and r.status_code == 200:
            try:
                return r.json().get('MediaSources') or []
            except Exception:
                return []
        return []

    def _pb_open(self, item_id, source_id, uid, token):
        """PlaybackInfo：取 PlaySessionId + MediaSources（会话上报 & 兜底直链用）。"""
        params = {'UserId': uid} if uid else {}
        body = {}
        if source_id:
            body['MediaSourceId'] = source_id
        r = self._call('POST', '/emby/Items/%s/PlaybackInfo' % item_id, token=token,
                       params=params, body=body)
        sid, sources = '', []
        if r is not None and r.status_code == 200:
            try:
                d = r.json()
                sid = str(d.get('PlaySessionId') or '')
                sources = d.get('MediaSources') or []
                for s in sources:
                    if isinstance(s, dict) and s.get('RunTimeTicks'):
                        self._runtime[item_id] = max(self._runtime.get(item_id, 0),
                                                     int(s.get('RunTimeTicks') or 0))
                if d.get('RunTimeTicks'):
                    self._runtime[item_id] = max(self._runtime.get(item_id, 0),
                                                 int(d.get('RunTimeTicks') or 0))
            except Exception:
                pass
        return sid, sources

    def _stream_url(self, item_id, source_id, token=None):
        """Emby 流地址：不再带 api_key（nginx 会因 URL 含 token 直接 403）。"""
        q = [('static', 'true')]
        if source_id:
            q.append(('mediaSourceId', source_id))
        if self.tokenQuery and token:
            q.append(('X-Emby-Token', token))
        return '%s/emby/Videos/%s/stream?%s' % (self.baseUrl, item_id, urlencode(q))

    def _add_token_query(self, url, token):
        if not url or not token:
            return url
        try:
            parts = urlsplit(url)
            pairs = parse_qsl(parts.query, keep_blank_values=True)
            if any(k.lower() == 'x-emby-token' for k, _ in pairs):
                return url
            pairs.append(('X-Emby-Token', token))
            return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), ''))
        except Exception:
            return url

    # ---------- 会话上报 ----------
    def _begin_session(self, item_id, source_id, uid, token):
        """返回 (play_session_id, media_source_id, pb_sources)。silentPlay=true 直接跳过。"""
        if self.silentPlay:
            return '', source_id, []
        sid, sources = self._pb_open(item_id, source_id, uid, token)
        media_id = source_id
        if not media_id and sources:
            media_id = str(sources[0].get('Id') or '')
        body = {
            'ItemId': item_id,
            'MediaSourceId': media_id,
            'PlaySessionId': sid,
            'PositionTicks': 0,
            'PlayMethod': 'DirectStream',
            'CanSeek': True,
            'IsPaused': False,
            'DeviceId': self.deviceId,
            'DeviceName': self.clientName,
            'Client': self.clientName,
            'Version': self.clientVersion,
        }
        r = self._call('POST', '/emby/Sessions/Playing', token=token, body=body)
        if r is None or r.status_code >= 400:
            self._log('Sessions/Playing 上报失败（不影响播放）')
        return sid, media_id, sources

    def _stop_previous_keepalive(self):
        key = '%s|%s' % (self.baseUrl, self.deviceId)
        with _LOCK:
            old = _ALIVE.get(key)
        if old is not None:
            old.set()

    def _start_keepalive(self, sid, item_id, source_id, uid, token):
        if not sid or not self.reportProgress or self.silentPlay:
            return
        key = '%s|%s' % (self.baseUrl, self.deviceId)
        ev = threading.Event()
        with _LOCK:
            old = _ALIVE.get(key)
            if old is not None:
                old.set()
            _ALIVE[key] = ev
        runtime = int(self._runtime.get(item_id) or 0)
        t = threading.Thread(target=self._keep_session_alive,
                             args=(key, ev, sid, item_id, source_id, token, runtime))
        t.daemon = True
        t.start()

    def _keep_session_alive(self, key, stop_ev, sid, item_id, source_id, token, runtime_ticks=0):
        ticks = 0
        iv = self.reportInterval
        if runtime_ticks and runtime_ticks > 0:
            max_ticks = runtime_ticks
        else:
            max_ticks = self.maxReportHours * 3600 * _TICKS
        fails = 0
        while not stop_ev.wait(iv):
            ticks = min(ticks + iv * _TICKS, max_ticks)
            r = self._call('POST', '/emby/Sessions/Playing/Progress', token=token, body={
                'ItemId': item_id,
                'MediaSourceId': source_id,
                'PlaySessionId': sid,
                'PositionTicks': ticks,
                'PlayMethod': 'DirectStream',
                'IsPaused': False,
                'DeviceId': self.deviceId,
                'DeviceName': self.clientName,
                'Client': self.clientName,
                'Version': self.clientVersion,
            })
            if r is None or r.status_code >= 400:
                fails += 1
                if fails >= 2:
                    break
            else:
                fails = 0
            if ticks >= max_ticks:
                break
        try:
            self._call('POST', '/emby/Sessions/Playing/Stopped', token=token, body={
                'ItemId': item_id,
                'MediaSourceId': source_id,
                'PlaySessionId': sid,
                'PositionTicks': ticks,
                'DeviceId': self.deviceId,
                'DeviceName': self.clientName,
                'Client': self.clientName,
                'Version': self.clientVersion,
            })
        except Exception:
            pass
        with _LOCK:
            if _ALIVE.get(key) is stop_ev:
                _ALIVE.pop(key, None)

    # ---------------- 播放入口 ----------------
    def playerContent(self, flag, pid, vipFlags=None):
        try:
            ident = str(pid or '')
            if '$' in ident:
                ident = ident.split('$')[-1]
            ident = ident.strip()
            # 兼容旧详情页生成的「item[_source]_e/_c/_a」pid
            if '_' in ident:
                head, tail = ident.rsplit('_', 1)
                if tail in ('e', 'c', 'a'):
                    ident = head
            item_id, _, source_id = ident.partition('_')
            item_id = item_id.strip()
            source_id = source_id.strip()
            if not item_id:
                return {'url': '', 'msg': '无效播放 id'}

            info = self.getAccessToken()
            if not info:
                return {'url': '', 'msg': '登录失败，请检查 server / 账号 / 密码'}
            token = str(info.get('AccessToken') or '')
            uid = str((info.get('User') or {}).get('Id') or '')

            # silentPlay=false：PlaybackInfo + Sessions/Playing
            sid, media_id, _sources = self._begin_session(item_id, source_id, uid, token)

            # 直连：Emby /emby/Videos/{id}/stream（官方客户端同路），token 只走头
            url = self._stream_url(item_id, source_id, token)
            if self.tokenQuery:
                url = self._add_token_query(url, token)
            if sid:
                url += ('&' if '?' in url else '?') + 'PlaySessionId=' + quote(sid, safe='')
            if self.thread > 0 and self.threadBase:
                url = '%s?url=%s&thread=%d' % (self.threadBase.rstrip('/'),
                                               quote(url, safe=''), self.thread)

            hdr = {'User-Agent': self.ua, 'X-Emby-Token': token}
            if sid:
                self._start_keepalive(sid, item_id, media_id or source_id, uid, token)
            return {'url': url, 'header': hdr, 'parse': 0}
        except Exception as e:
            self._log('播放解析异常：%s' % str(e)[:120])
            return {'url': '', 'msg': '播放解析异常: %s' % str(e)[:120]}

    # ---------------- 工具 ----------------
    def _img(self, item_id, item, token, width):
        tag = str((item.get('ImageTags') or {}).get('Primary', '') or '')
        if not tag:
            return ''
        u = '%s/emby/Items/%s/Images/Primary?maxWidth=%d&tag=%s' % (self.baseUrl, item_id, width, tag)
        if self.imageKey and token:
            u += '&api_key=' + token
        return u

    def isVideoFormat(self, url):
        if not isinstance(url, str) or not url:
            return False
        try:
            path = urlsplit(url).path.lower()
        except Exception:
            return False
        return path.endswith(('.m3u8', '.mp4', '.mkv', '.ts', '.webm', '.m4v'))

    def manualVideoCheck(self):
        return False

    def getDependence(self):
        return []

    def action(self, action):
        if action == 'version':
            return 'EMBY_Pro 6.0'
        if action == 'status':
            return self.last_error or 'ok'
        return ''

    def liveContent(self, url):
        return {}

    def localProxy(self, param):
        return [404, 'text/plain', '', {}, 0]

    # --- 9978 缓存（壳提供才用，不可用就只走内存） ---
    def _cache_usable(self):
        if not self.shellCache:
            return False
        if self._cache_ok is not None:
            return self._cache_ok
        try:
            r = self.session.get('http://127.0.0.1:9978/cache?do=get&key=__probe__', timeout=3)
            self._cache_ok = r.status_code < 500
        except Exception:
            self._cache_ok = False
        return self._cache_ok

    def getCache(self, key):
        if not self._cache_usable():
            return None
        try:
            res = self.session.get('http://127.0.0.1:9978/cache?do=get&key=' + quote(key, safe=''),
                                   timeout=5).text
            return json.loads(res) if res else None
        except Exception:
            return None

    def setCache(self, key, value):
        if not self._cache_usable():
            return
        try:
            self.session.post('http://127.0.0.1:9978/cache?do=set&key=' + quote(key, safe=''),
                              data={'value': json.dumps(value)}, timeout=5)
        except Exception:
            pass

    def delCache(self, key):
        with _LOCK:
            _TOKEN_CACHE.pop(key, None)
        if not self._cache_usable():
            return
        try:
            self.session.get('http://127.0.0.1:9978/cache?do=del&key=' + quote(key, safe=''), timeout=5)
        except Exception:
            pass

    def destroy(self):
        self._stop_previous_keepalive()
        try:
            self.session.close()
        except Exception:
            pass
