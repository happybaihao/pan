#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""万象音乐 · FongMi / CatVodSpider T3 源（从 APK「ZØRA」assets/lx/wanxiang.js v1.5.0 移植）

【怎么用】
  1. 去 https://api.vsaa.cn 注册，用户中心创建「接口调用密钥」，充一点积分（积分永久有效）。
  2. 推荐把密钥写在 config.json 该站点的 ext 里（"ext": "你的密钥"，也认 {"key":"..."} / key=...）；
     壳调用 init(ext) 时自动读取，ext 优先于文件里的 SETTINGS['key']；两者都空时首页给出配置说明卡。
  3. 万象按调用次数扣积分：酷我/咪咕 0.5 积分/次，酷狗/网易/汽水 1 积分/次，QQ 当前「维护中」。
     一次聚合搜索 = 参与平台数 × 1 次调用；播放一首 = musicSource 1 次（平台若随链返歌词则不再多调）。

【设计原则：省积分 + 容错】
  - 搜索结果按 (关键词, 页码) 缓存 cache_ttl 秒；同一首歌同一档位直链缓存 url_cache_ttl 秒；
    某平台榜单解析失败/没内容会进负缓存，避免每次进首页都白白烧积分。
  - 万象返回结构未公开完整文档，所有解析都写成「在任意嵌套里找歌曲数组 / 榜单数组」的容错形式，
    字段名兼容 name/title、artist/singer、id/songmid/hash/rid 等常见写法。
  - 密钥错误(11001/11002) 或接口「维护中」会立刻中止其余平台请求，不再逐个白跑。

【平台 / 档位】kw 酷我、kg 酷狗、ne 网易云、mg 咪咕、qs 汽水、qq QQ（维护中，恢复后把 'qq' 加进
  SETTINGS['search_plats'] 即可）；档位映射完全照搬 wanxiang.js 的 QUALITY_MAP。
"""
import json, re, time, base64, threading
from urllib.parse import quote, urlencode
from base.spider import Spider as BaseSpider

try:
    import requests as _requests
except Exception:
    _requests = None

_HTTP_SESSION = _requests.Session() if _requests else None


def _req(url, opts=None):
    """统一请求入口，返回 {'code','headers','body'} / {'error',...}，兼容原 net.req 契约"""
    opts = opts or {}
    hdrs = opts.get('headers') or {}
    timeout = max(1, int(opts.get('timeout') or 10000) / 1000.0)
    method = (opts.get('method') or 'GET').upper()
    allow_redirects = bool(opts.get('redirect', 1))
    if _requests is not None:
        try:
            data = opts.get('data')
            kw = {'headers': hdrs, 'timeout': timeout,
                  'allow_redirects': allow_redirects}
            if method == 'POST':
                if opts.get('postType') == 'json':
                    kw['json'] = data
                elif isinstance(data, str):
                    kw['data'] = data.encode('utf-8')
                else:
                    kw['data'] = data
            rsp = _HTTP_SESSION.request(method, url, **kw)
            return {'code': rsp.status_code, 'headers': dict(rsp.headers),
                    'body': rsp.content}
        except Exception as e:
            return {'error': str(e), 'code': 0, 'headers': {}, 'body': b''}
    # requests 缺失时降级 urllib
    import urllib.request, urllib.error, gzip as _gz, io as _io
    try:
        if allow_redirects:
            opener = urllib.request.build_opener()
        else:
            class _NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *a, **k):
                    return None
            opener = urllib.request.build_opener(_NoRedirect())
        data = opts.get('data')
        hdrs = dict(hdrs)
        if method == 'POST' and data is not None:
            if isinstance(data, (dict, list)):
                data = json.dumps(data, ensure_ascii=False).encode('utf-8')
                hdrs.setdefault('Content-Type', 'application/json')
            elif isinstance(data, str):
                data = data.encode('utf-8')
        req = urllib.request.Request(url, headers=hdrs, method=method)
        if method == 'POST' and data is not None:
            req.data = data
        rsp = opener.open(req, timeout=timeout)
        body = rsp.read()
        try:
            if rsp.headers.get('Content-Encoding') == 'gzip':
                body = _gz.GzipFile(fileobj=_io.BytesIO(body)).read()
        except Exception:
            pass
        return {'code': rsp.getcode() or 200, 'headers': dict(rsp.headers), 'body': body}
    except urllib.error.HTTPError as e:
        return {'code': e.code, 'headers': dict(e.headers or {}), 'body': b''}
    except Exception as e:
        return {'error': str(e), 'code': 0, 'headers': {}, 'body': b''}


UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'

NO_KEY_MSG = '万象音乐未填写密钥：请在 config.json 该站点的 "ext" 填上 api.vsaa.cn 用户中心的接口密钥（如 "ext": "你的密钥"），或在 万象音乐.py 顶部 SETTINGS["key"] 填写'

# 全部可调参数写在这里；站源 json 的 ext 只用于传密钥（"ext": "你的密钥"），优先级高于 SETTINGS['key']
SETTINGS = {
    # 万象密钥的兜底位置：config.json 站点的 ext 优先；ext 没填时才用这里的值
    'key': '',
    # 参与搜索的平台；每次搜索每个平台调 1 次（扣 0.5~1 积分），嫌贵就删几个
    # qq 在万象侧「维护中」，恢复后把 'qq' 加回来；qs=汽水（星海音乐不支持搜，这里独有）
    'search_plats': ('kw', 'kg', 'ne', 'mg', 'qs'),
    'per_page': 30,                       # 每页条目数
    'request_timeout': 8000,              # 单次万象请求超时（毫秒）
    'cache_ttl': 600,                     # 搜索结果缓存秒数（同关键词同页不再扣积分）
    'url_cache_ttl': 120,                 # 直链缓存秒数（按 歌+档位 分开存）
    'lyric_enable': True,                 # 播放结果带 lrc/lyric 歌词
    'lyric_miss_ttl': 1800,               # 没取到词的负缓存（秒），避免反复调 lyric 接口
    'home_lists': True,                   # 首页是否尝试万象榜单 topLists（每平台 1 次调用；失败自动退回「热门」）
    'home_cache_ttl': 21600,              # 首页榜单缓存秒数（6 小时），榜单很短时别反复烧积分
    'home_lists_max': 6,                  # 每个平台首页最多列几张榜
}

WX_API = 'https://api.vsaa.cn/api/music/'

# 本地平台码 → 万象接口路径（API_BASE + path + '/index.php'）
WX_PATH = {'kw': 'kuwo', 'kg': 'kugou', 'ne': 'wangyi', 'mg': 'migu', 'qs': 'soda', 'qq': 'qq'}
WX_PATH_REV = {'kuwo': 'kw', 'kugou': 'kg', 'wangyi': 'ne', 'migu': 'mg', 'soda': 'qs', 'qq': 'qq'}
PLAT_NAMES = {'kw': '酷我', 'kg': '酷狗', 'ne': '网易云', 'mg': '咪咕', 'qs': '汽水', 'qq': 'QQ音乐'}

# 本地档位 → 万象 quality 参数（照搬 wanxiang.js QUALITY_MAP）
WX_QUALITY = {
    'kuwo':   {'128k': '128k', '320k': '320k', 'flac': 'flac', 'hires': 'flac24bit'},
    'kugou':  {'128k': '128k', '320k': '320k', 'flac': 'flac', 'hires': 'flac24bit'},
    'wangyi': {'128k': '128k', '320k': '320k', 'flac': 'flac', 'hires': 'hires'},
    'migu':   {'128k': 'PQ', '320k': 'HQ', 'flac': 'SQ', 'hires': 'ZQ24'},
    'soda':   {'128k': '128k', '320k': '320k', 'flac': 'flac'},
    'qq':     {'128k': '128k', '320k': '320k', 'flac': 'flac', 'hires': 'hires'},
}

# 详情页线路（平台, 本地档位, 线路名）；qualitys 照 wanxiang.js sourceConfig
LINES = {
    'kw': (('hires', 'Hi-Res 24bit'), ('flac', '无损 FLAC'), ('320k', '320K'), ('128k', '128K')),
    'kg': (('flac', '无损 FLAC'), ('320k', '320K'), ('128k', '128K')),
    'ne': (('hires', 'Hi-Res'), ('flac', '无损 FLAC'), ('320k', '320K'), ('128k', '128K')),
    'mg': (('hires', 'Hi-Res 24bit'), ('flac', '无损 SQ'), ('320k', '320K'), ('128k', '128K')),
    'qs': (('flac', '无损 FLAC'), ('320k', '320K'), ('128k', '128K')),
    'qq': (('hires', 'Hi-Res'), ('flac', '无损 FLAC'), ('320k', '320K'), ('128k', '128K')),
}

# 万象错误码提示（其余错误直接展示服务端 msg）
ERR_HINT = {
    '11001': '请在 config.json 该站点的 "ext" 填入密钥（或改 万象音乐.py 的 SETTINGS["key"]）',
    '11002': '请核对 api.vsaa.cn 用户中心的接口密钥',
}

HELP_TEXT = (
    '万象音乐还没有可用的密钥。\n\n'
    '1. 打开 https://api.vsaa.cn 注册并登录，在「用户中心」创建接口调用密钥；\n'
    '2. 充少量积分即可（积分永久有效：酷我/咪咕 0.5 积分/次，酷狗/网易/汽水 1 积分/次）；\n'
    '3. 在 config.json 里给「万象音乐」这个站点加 "ext": "你的密钥"（与 "api" 同级；'
    '也认 "ext": "{\\"key\\":\\"你的密钥\\"}"），保存后重新进入本分类或退出重进壳即可；\n'
    '4. ext 留空时也可以直接改 万象音乐.py 顶部的 SETTINGS["key"]，效果相同，只是换 key 要改文件；\n\n'
    '提示：一次搜索会按 SETTINGS["search_plats"] 里的平台数各扣一次；只想保一个平台的话把其它删掉更省。'
)

def _ext_key_of(extend):
    """从站点 ext 解析万象密钥。兼容多种壳的传参习惯：
    - "你的密钥"                        （最简：ext 直接填密钥）
    - '{"key":"你的密钥"}'              （ext 是 JSON 对象字符串，也认 apiKey/api_key/token）
    - {"ext": {"key": "..."}} / 整份站点 json（带 ext 字段）
    - "key=你的密钥" / "密钥:你的密钥"
    取不到返回 ''，由调用方回退到 SETTINGS['key']。"""
    def from_obj(o, depth=0):
        if depth > 4:
            return ''
        if isinstance(o, dict):
            for k in ('key', 'apiKey', 'api_key', 'apikey', 'token', '密钥'):
                v = o.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
            for k in ('ext', 'extend'):
                if k in o:
                    r = from_obj(o.get(k), depth + 1)
                    if r:
                        return r
            return ''
        if isinstance(o, list):
            for x in o[:5]:
                r = from_obj(x, depth + 1)
                if r:
                    return r
            return ''
        if isinstance(o, str):
            return from_str(o, depth + 1)
        return ''

    def from_str(s, depth=0):
        if depth > 4:
            return ''
        s = str(s or '').strip()
        if not s:
            return ''
        if s[0] in '{["':
            o = None
            try:
                o = json.loads(s)
            except Exception:
                try:
                    import ast
                    o = ast.literal_eval(s)
                except Exception:
                    o = None
            if isinstance(o, str):
                return from_str(o, depth + 1)
            if isinstance(o, (dict, list)):
                return from_obj(o, depth + 1)
        m = re.match(r'^(?:key|apikey|api_key|token|密钥)\s*[=:：]\s*(.+)$', s, re.I)
        if m:
            return from_str(m.group(1), depth + 1)
        # 纯密钥串：不含空白和协议的普通字符串（万象密钥一般是字母数字）
        if re.match(r'^[^\s]{4,200}$', s) and '://' not in s:
            return s
        return ''

    return from_obj(extend)


# 歌曲字段候选名（不同平台/版本字段名不统一，按顺序取第一个非空）
_SONG_TITLE_KEYS = ('name', 'title', 'songName', 'songname', 'song_name', 'musicName')
_SONG_ARTIST_KEYS = ('artist', 'singer', 'singers', 'artists', 'author', 'singerName', 'artistName')
_SONG_ALBUM_KEYS = ('album', 'albumName', 'album_name', 'albumname', 'albumTitle')
_SONG_PIC_KEYS = ('pic', 'cover', 'picUrl', 'picurl', 'cover_url', 'img', 'imgUrl', 'pic_url', 'albumPic')
_SONG_DUR_KEYS = ('duration', 'interval', 'time', 'dt', 'length')
_TL_NAME_KEYS = ('name', 'title', 'listName', 'topName', 'rankName', 'groupName', 'label')
_TL_ID_KEYS = ('id', 'rankid', 'rankId', 'topId', 'listId', 'topid', 'list_id', 'code', 'key')


def _https(url):
    """统一 http:// → https://（个别 CDN 若 https 不通，把这里改回原样返回即可）"""
    if not url:
        return ''
    u = str(url).strip()
    if u.startswith('//'):
        return 'https:' + u
    if u.startswith('http://'):
        return 'https://' + u[7:]
    return u


def _one(v):
    """list/dict/None → 字符串（歌手是数组、封面是对象时都能兜住）"""
    if v is None:
        return ''
    if isinstance(v, (list, tuple)):
        parts = []
        for x in v:
            if isinstance(x, dict):
                x = x.get('name') or x.get('title') or ''
            if x:
                parts.append(str(x).strip())
        return '/'.join(p for p in parts if p)
    if isinstance(v, dict):
        return str(v.get('name') or v.get('title') or v.get('url') or '').strip()
    return str(v).strip()


def _first(d, keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, ''):
            return _one(v)
    return ''


def _fmt_dur(v):
    """秒数 或 mm:ss → mm:ss（拿不到合法的就返回空，不展示 0:00）"""
    s = _one(v)
    if not s:
        return ''
    if re.match(r'^\d{1,2}:\d{2}', s):
        return s[:5]
    try:
        n = int(float(s))
    except Exception:
        return ''
    if n <= 0 or n > 36000:
        return ''
    return '%02d:%02d' % (n // 60, n % 60)


class Spider(BaseSpider):
    _search_cache = {}     # (kw, page) -> (过期时间, items, more)
    _url_cache = {}        # 'wx|p|sid|q' -> (直链, 过期时间)
    _lyric_cache = {}      # 'wx|p|sid|q' -> 歌词文本
    _lyric_miss = {}       # 'wx|p|sid|q' -> 过期时间
    _bang_cache = {}       # p -> (过期时间, [{'id','name'}])

    def init(self, extend=''):
        self.extend = extend or ''
        # 站点 json 的 ext 优先；壳没传 ext（或格式不认识）时返回 ''，自动回退 SETTINGS['key']
        self._ext_key = _ext_key_of(extend)
        Spider._search_cache = {}
        Spider._url_cache = {}
        Spider._lyric_cache = {}
        Spider._lyric_miss = {}
        Spider._bang_cache = {}

    def isVideoFormat(self, url):
        if not url:
            return False
        exts = ('.mp3', '.m4a', '.flac', '.wav', '.aac', '.wma', '.ape', '.ogg', '.opus',
                '.m3u8', '.ts', '.mp4')
        return str(url).lower().split('?')[0].endswith(exts)

    # ==================== 编码 / 分页 ====================
    def _enc(self, obj):
        raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')

    def _dec(self, s, prefix):
        s = str(s or '')
        if not s.startswith(prefix):
            return None
        s = s[len(prefix):]
        s += '=' * (-len(s) % 4)
        try:
            return json.loads(base64.urlsafe_b64decode(s.encode('ascii')).decode('utf-8'))
        except Exception:
            return None

    def _page_of(self, items, pg, more=False):
        page = max(1, int(pg or 1))
        items = list(items or [])
        return {'list': items[:self.PER_PAGE], 'page': page,
                'pagecount': page + 1 if more else page,
                'limit': self.PER_PAGE, 'total': len(items)}

    # ==================== 万象 API 基础调用 ====================
    def _key(self):
        ext_key = getattr(self, '_ext_key', None)
        if ext_key is None:
            ext_key = _ext_key_of(getattr(self, 'extend', ''))
        return str(ext_key or SETTINGS.get('key') or '').strip()

    def _wx_err(self, d):
        """万象响应里的错误文案（无错返回 ''）"""
        if not isinstance(d, dict):
            return ''
        if d.get('errcode'):
            code = str(d.get('errcode'))
            hint = ERR_HINT.get(code, '')
            msg = str(d.get('msg') or d.get('error') or ('errcode %s' % code)).strip()
            return ('%s（%s）' % (msg, hint)) if hint else msg
        if d.get('error'):
            return str(d.get('error'))
        has_payload = bool(d.get('data') or d.get('url') or d.get('list') or d.get('songs'))
        if str(d.get('code') or '0') in ('0', '') and d.get('msg') and not has_payload:
            return str(d.get('msg'))
        return ''

    def _wx(self, path, action, **params):
        """调用 万象 /api/music/{path}/index.php，返回 (dict|None, 错误文案)"""
        if not self._key():
            return None, NO_KEY_MSG
        q = [('action', action), ('key', self._key())]
        for k, v in params.items():
            if v not in (None, ''):
                q.append((k, v))
        url = WX_API + path + '/index.php?' + urlencode(q)
        r = _req(url, {'headers': {'User-Agent': UA, 'Accept': 'application/json, text/plain, */*'},
                       'timeout': self.WX_TIMEOUT})
        body = (r or {}).get('body')
        if isinstance(body, (bytes, bytearray)):
            txt = bytes(body).decode('utf-8', 'replace')
        else:
            txt = str(body or '')
        txt = txt.strip().lstrip('\ufeff')
        if not txt:
            err = (r or {}).get('error') or ('HTTP %s' % ((r or {}).get('code') or ''))
            return None, '万象请求失败：%s' % err.strip()
        try:
            d = json.loads(txt)
        except Exception:
            return None, '万象返回非 JSON：%s' % txt[:100].replace('\n', ' ')
        return d, self._wx_err(d)

    # ==================== 容错解析：在任意嵌套里找数组 ====================
    def _find_list(self, obj, need_keys):
        """广度优先找第一个「每个元素都是 dict 且带 need_keys 之一」的数组。
        万象返回结构未公开文档，这样写不怕 data/list/result 套几层。"""
        seen, q = set(), [obj]
        while q:
            cur = q.pop(0)
            if isinstance(cur, (list, dict)):
                if id(cur) in seen:
                    continue
                seen.add(id(cur))
            if isinstance(cur, list):
                if cur and all(isinstance(x, dict) for x in cur[:3]):
                    if any(any(k in x and x.get(k) not in (None, '') for k in need_keys) for x in cur[:3]):
                        return cur
                continue
            if isinstance(cur, dict):
                for v in cur.values():
                    if isinstance(v, (list, dict)):
                        q.append(v)
        return []

    def _id_of(self, p, raw):
        """按平台取 ID，并去掉 kw_/qq_/wy_/kg_/mg_/qs_ 前缀（wanxiang.js idOf 同款）"""
        if p == 'ne':
            cands = (raw.get('songmid'), raw.get('songMid'), raw.get('id'))
        elif p == 'kg':
            cands = (raw.get('hash'), raw.get('songmid'), raw.get('id'))
        elif p == 'kw':
            cands = (raw.get('rid'), raw.get('songmid'), raw.get('id'))
        elif p == 'mg':
            cands = (raw.get('songmid'), raw.get('copyrightId'), raw.get('copyright_id'), raw.get('id'))
        else:
            cands = (raw.get('songmid'), raw.get('id'))
        for c in cands:
            if c in (None, ''):
                continue
            s = re.sub(r'^(kw_|qq_|wy_|kg_|mg_|qs_)', '', str(c).strip())
            if s:
                return s
        return ''

    def _norm_song(self, p, raw):
        if not isinstance(raw, dict):
            return None
        sid = self._id_of(p, raw)
        title = _first(raw, _SONG_TITLE_KEYS)
        if not sid or not title:
            return None
        return {
            'p': p, 'id': sid, 'title': title,
            'artist': _first(raw, _SONG_ARTIST_KEYS),
            'album': _first(raw, _SONG_ALBUM_KEYS),
            'cover': _https(_first(raw, _SONG_PIC_KEYS)),
            'dur': _fmt_dur(_first(raw, _SONG_DUR_KEYS)),
        }

    def _norm_songs(self, p, d):
        rows = []
        seen = set()
        for x in self._find_list(d, _SONG_TITLE_KEYS):
            it = self._norm_song(p, x)
            if it and (p, it['id']) not in seen:
                seen.add((p, it['id']))
                rows.append(it)
        return rows

    def _norm_lists(self, d):
        """topLists 响应 → [{'id','name'}]"""
        out, seen = [], set()
        for x in self._find_list(d, _TL_ID_KEYS):
            lid = _first(x, _TL_ID_KEYS)
            nm = _first(x, _TL_NAME_KEYS)
            if not lid or not nm or lid in seen:
                continue
            seen.add(lid)
            out.append({'id': lid, 'name': nm})
        return out

    # ==================== 取链 ====================
    def _pick_url(self, d):
        """musicSource 响应 → (直链, 随链歌词)"""
        if not isinstance(d, dict):
            return '', ''
        data = d.get('data') if isinstance(d.get('data'), dict) else {}
        raw = d.get('url') or data.get('url') or ''
        u = ''
        if isinstance(raw, str):
            m = re.search(r'https?://[^\s"\'<>]+', raw)
            if m:
                u = m.group(0)
        elif isinstance(raw, dict):
            u = str(raw.get('url') or '')
        lrc = ''
        for src in (data, d):
            for k in ('lyric', 'lrc', 'lyricText'):
                v = src.get(k)
                if isinstance(v, str) and v.strip():
                    lrc = v
                    break
            if lrc:
                break
        return u, lrc

    def _search_best_id(self, p, title, artist):
        """按 歌名+歌手 在万象里搜一次挑最佳 ID（wanxiang.js searchBestId 同款，咪咕 ID 不被接受时用）"""
        path = WX_PATH.get(p)
        if not path:
            return ''
        t = re.sub(r'[（(][^）)]*[）)]', '', str(title or '')).strip()
        a = re.split(r'[/&、,，]', str(artist or ''))[0].strip()
        kws = []
        for s in (('%s %s' % (t, a)).strip(), t, a):
            if s and s not in kws:
                kws.append(s)
        arr = []
        for kw in kws[:2]:
            d, _err = self._wx(path, 'search', keyword=kw, type='music')
            arr = self._norm_songs(p, d)
            if arr:
                break
        if not arr:
            return ''
        wt, wa = t.lower(), a.lower()
        best, best_score = None, -1
        for it in arr[:10]:
            rt, ra = it['title'].lower(), it['artist'].lower()
            sc = 0
            if rt == wt:
                sc += 3
            elif wt and (wt in rt or rt in wt):
                sc += 1
            if wa and (wa in ra or ra in wa):
                sc += 2
            if sc > best_score:
                best_score, best = sc, it
        return (best or arr[0])['id']

    def _get_url(self, pd):
        """万象 musicSource 取链（带缓存；咪咕失败时换 ID 重试一次）→ (url, 歌词)"""
        p = pd.get('p')
        sid = str(pd.get('i') or '').strip()
        q = pd.get('q') or '320k'
        path = WX_PATH.get(p)
        if not path or not sid:
            raise RuntimeError('万象音乐：播放参数不完整')
        ck = 'wx|%s|%s|%s' % (p, sid, q)
        hit = Spider._url_cache.get(ck)
        if hit and hit[1] > time.time():
            return hit[0], Spider._lyric_cache.get(ck, '')
        aq = (WX_QUALITY.get(path) or {}).get(q) or (WX_QUALITY.get(path) or {}).get('320k') or '320k'
        # 只传 id + quality，与 wanxiang.js 实测通过的参数完全一致（不额外传 copyright_id 等可选参数）
        d, err = self._wx(path, 'musicSource', id=sid, quality=aq)
        u, lrc = self._pick_url(d)
        if not u and p == 'mg':
            nid = self._search_best_id(p, pd.get('t'), pd.get('r'))
            if nid and nid != sid:
                d2, err2 = self._wx(path, 'musicSource', id=nid, quality=aq)
                u2, lrc2 = self._pick_url(d2)
                if u2:
                    u, lrc, err = u2, (lrc or lrc2), ''
                elif err2:
                    err = err or err2
        if not u:
            raise RuntimeError('万象取链失败：%s' % (err or '未返回 url（可能需会员或该档位无源，换低档位试试）'))
        u = _https(u)
        Spider._url_cache[ck] = (u, time.time() + int(SETTINGS['url_cache_ttl']))
        if lrc:
            Spider._lyric_cache[ck] = lrc
        return u, lrc

    def _get_lyric(self, pd):
        if not SETTINGS['lyric_enable']:
            return ''
        p = pd.get('p')
        sid = str(pd.get('i') or '').strip()
        q = pd.get('q') or '320k'
        ck = 'wx|%s|%s|%s' % (p, sid, q)
        if Spider._lyric_cache.get(ck):
            return Spider._lyric_cache[ck]
        miss = Spider._lyric_miss.get(ck)
        if miss and miss > time.time():
            return ''
        path = WX_PATH.get(p) or ''
        if not path or not sid:
            return ''
        d, _err = self._wx(path, 'lyric', id=sid)
        lrc = ''
        if isinstance(d, dict):
            data = d.get('data')
            for cand in (data, d):
                if isinstance(cand, str) and cand.strip():
                    lrc = cand
                elif isinstance(cand, dict):
                    for k in ('lyric', 'lrc', 'content', 'text', 'lyricText'):
                        v = cand.get(k)
                        if isinstance(v, str) and v.strip():
                            lrc = v
                            break
                if lrc:
                    break
        if lrc:
            Spider._lyric_cache[ck] = lrc
        else:
            Spider._lyric_miss[ck] = time.time() + int(SETTINGS['lyric_miss_ttl'])
        return lrc

    # ==================== 榜单 ====================
    def _toplists(self, p):
        """首页榜单列表（按平台缓存 home_cache_ttl；解析不到或失败也记短期负缓存，避免每次进首页烧积分）"""
        if not SETTINGS.get('home_lists'):
            return []
        path = WX_PATH.get(p)
        if not path:
            return []
        hit = Spider._bang_cache.get(p)
        if hit and hit[0] > time.time():
            return hit[1]
        d, _err = self._wx(path, 'topLists')
        rows = self._norm_lists(d)[:int(SETTINGS.get('home_lists_max') or 6)]
        ttl = int(SETTINGS['home_cache_ttl']) if rows else 1800
        Spider._bang_cache[p] = (time.time() + ttl, rows)
        return rows

    def _toplist_songs(self, p, lid, pg):
        path = WX_PATH.get(p)
        if not path:
            raise RuntimeError('万象音乐：未知平台 %s' % p)
        d, err = self._wx(path, 'topListDetail', id=lid, page=max(1, int(pg or 1)))
        rows = self._norm_songs(p, d)
        if not rows and err:
            raise RuntimeError('万象榜单失败：%s' % err)
        return rows

    # ==================== 卡片 / 搜索 ====================
    def _card(self, it):
        p = it.get('p')
        return {
            'vod_id': 'wx1:' + self._enc({
                'p': p, 'i': it.get('id'), 't': it.get('title'), 'r': it.get('artist'),
                'al': it.get('album'), 'c': it.get('cover'), 'd': it.get('dur'),
            }),
            'vod_name': it.get('title') or '未知歌曲',
            'vod_pic': it.get('cover') or '',
            'vod_remarks': it.get('dur') or '',
            'vod_actor': it.get('artist') or '',
            'vod_content': ' / '.join(x for x in [it.get('artist'), it.get('album')] if x),
            'vod_lang': PLAT_NAMES.get(p, ''),
            'style': {'type': 'list'},
        }

    def _search(self, kw, pg):
        plats = [p for p in SETTINGS['search_plats'] if p in WX_PATH]
        if not plats:
            raise RuntimeError('万象音乐：SETTINGS["search_plats"] 为空，至少留一个平台')
        if not self._key():
            raise RuntimeError(NO_KEY_MSG)
        page = max(1, int(pg or 1))
        ck = (kw, page)
        hit = Spider._search_cache.get(ck)
        if hit and hit[0] > time.time():
            return hit[1], hit[2]
        results, errs, lock = {}, [], threading.Lock()
        stop = threading.Event()

        def run(p):
            if stop.is_set():
                return
            try:
                d, err = self._wx(WX_PATH[p], 'search', keyword=kw, type='music', page=page)
                rows = self._norm_songs(p, d)
                with lock:
                    if rows:
                        results[p] = rows
                    elif err:
                        errs.append((p, err))
                    # 密钥/维护/余额类错误不必再打其它平台
                    if err and re.search(r'密钥|维护|积分|余额|未填', err):
                        stop.set()
            except Exception as e:
                with lock:
                    errs.append((p, str(e)[:80]))

        ths = []
        for p in plats:
            t = threading.Thread(target=run, args=(p,))
            t.daemon = True
            t.start()
            ths.append(t)
        for t in ths:
            t.join(max(0.05, float(SETTINGS['request_timeout']) / 1000.0 + 0.5))
        by_p = [results[p] for p in plats if p in results]
        merged = []
        for i in range(max((len(s) for s in by_p), default=0)):
            for s in by_p:
                if i < len(s):
                    merged.append(s[i])
        if not merged and errs:
            raise RuntimeError('万象搜索失败：%s' % errs[0][1])
        more = any(len(results[p]) >= self.PER_PAGE for p in results)
        Spider._search_cache[ck] = (time.time() + int(SETTINGS['cache_ttl']), merged, more)
        return merged, more

    # ==================== FongMi 入口 ====================
    PER_PAGE = SETTINGS['per_page']
    WX_TIMEOUT = SETTINGS['request_timeout']

    def homeContent(self, filter=None):
        if not self._key():
            return {'class': [{'type_id': 'wxhelp', 'type_name': '⚠ 未配置万象密钥（点这里看说明）'}]}
        plats = [p for p in SETTINGS['search_plats'] if p in WX_PATH]
        classes = []
        if SETTINGS.get('home_lists'):
            for p in plats:
                for tl in self._toplists(p):
                    classes.append({'type_id': 'wl:%s:%s' % (p, tl['id']), 'type_name': tl['name'][:20]})
        if not classes:
            for p in plats:
                classes.append({'type_id': 'wh:%s' % p, 'type_name': '%s · 热门' % PLAT_NAMES.get(p, p)})
        return {'class': classes}

    def homeVideoContent(self, *a, **kw):
        return {'list': []}

    def categoryContent(self, tid='', pg='1', filter=False, extend=None):
        tid = str(tid or '').strip()
        page = max(1, int(pg or 1))
        if tid == 'wxhelp':
            return self._page_of([self._help_card()], page)
        if tid.startswith('wl:'):
            body = tid[3:].split(':', 1)
            if len(body) != 2:
                raise RuntimeError('分类 %s 不存在' % tid)
            p, lid = body
            rows = self._toplist_songs(p, lid, page)
            return self._page_of([self._card(x) for x in rows], page, len(rows) >= self.PER_PAGE)
        if tid.startswith('wh:'):
            p = tid[3:]
            if p not in WX_PATH:
                raise RuntimeError('分类 %s 不存在' % tid)
            if not self._key():
                raise RuntimeError(NO_KEY_MSG)
            d, err = self._wx(WX_PATH[p], 'search', keyword='热门', type='music', page=page)
            rows = self._norm_songs(p, d)
            if not rows and err:
                raise RuntimeError('万象取「热门」失败：%s' % err)
            return self._page_of([self._card(x) for x in rows], page, len(rows) >= self.PER_PAGE)
        raise RuntimeError('分类 %s 不存在' % tid)

    def searchContent(self, key='', quick=False, pg='1'):
        kw = str(key or '').strip()
        if kw and re.search(r'%[0-9A-Fa-f]{2}', kw):
            from urllib.parse import unquote
            kw = unquote(kw)
        if not kw:
            return self._page_of([], pg, False)
        rows, more = self._search(kw, pg)
        return self._page_of([self._card(x) for x in rows], pg, more)

    def _help_card(self):
        return {
            'vod_id': 'wxhelp',
            'vod_name': '万象音乐 · 换密钥后即可使用',
            'vod_pic': '',
            'vod_remarks': '点开看配置说明',
            'vod_actor': '配置说明',
            'vod_content': HELP_TEXT,
            'vod_lang': '说明',
            'style': {'type': 'list'},
        }

    def detailContent(self, ids=None):
        out = []
        for v in (ids or []):
            v = str(v)
            if v == 'wxhelp':
                out.append({
                    'vod_id': 'wxhelp', 'vod_name': '万象音乐 · 配置说明', 'vod_pic': '',
                    'vod_remarks': '', 'vod_actor': '', 'vod_content': HELP_TEXT,
                    'vod_play_from': '说明', 'vod_play_url': '',
                })
                continue
            pd = self._dec(v, 'wx1:')
            if not pd:
                raise RuntimeError('无效的歌曲 ID：%s' % v[:20])
            p = pd.get('p')
            lines = LINES.get(p) or ()
            if not lines:
                raise RuntimeError('万象音乐：平台 %s 不支持播放' % p)
            urls = []
            for q, name in lines:
                pid = 'wxp:' + self._enc({
                    'p': p, 'q': q, 'i': pd.get('i'), 't': pd.get('t'), 'r': pd.get('r'),
                    'c': pd.get('c'),
                })
                urls.append(name + '$' + pid)
            out.append({
                'vod_id': v,
                'vod_name': pd.get('t') or '未知歌曲',
                'vod_pic': pd.get('c') or '',
                'vod_remarks': pd.get('d') or '',
                'vod_actor': pd.get('r') or '',
                'vod_content': ' / '.join(x for x in [pd.get('r'), pd.get('al') if pd.get('al') else ''] if x),
                'vod_play_from': PLAT_NAMES.get(p, p),
                'vod_play_url': '#'.join(urls),
            })
        return {'list': out}

    def playerContent(self, flag='', id='', vipFlags=None):
        pd = self._dec(id, 'wxp:')
        if not pd:
            raise RuntimeError('无效的播放 ID')
        url, lrc = self._get_url(pd)
        out = {
            'parse': 0, 'playUrl': '', 'url': url,
            'header': {'User-Agent': UA},
            'pic': pd.get('c') or '', 'lrc': '',
        }
        if SETTINGS['lyric_enable']:
            try:
                lrc = lrc or self._get_lyric(pd)
            except Exception:
                pass
            if lrc:
                out['lrc'] = lrc
                out['lyric'] = lrc
        return out

    def destroy(self):
        Spider._search_cache = {}
        Spider._url_cache = {}
        Spider._lyric_cache = {}
        Spider._lyric_miss = {}
        Spider._bang_cache = {}
