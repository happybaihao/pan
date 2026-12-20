#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""星海音乐 · FongMi / CatVodSpider T3 源（从 APK「ZØRA」assets/lx/xinghai.js v3.2.23 移植）

说明：那个 APK 不是 H5/WebView，而是 Kotlin+Compose 原生壳 + QuickJS 跑洛雪(LX Music)自定义音源，
assets/lx/ 下有 7 个 JS 音源；本脚本把其中的 xinghai.js（星海音乐源）搬成 FongMi 契约：
  平台：酷我 kw / 酷狗 kg / 网易云 ne(wy) / QQ qq(tx) / 咪咕 mg(migu)（汽水 qs 仅保留取链）
  取链：星海后端 yy.kxwa.top/lx/api/（服务端签发 X-Token，4 分钟本地换新，失效自动重取）
        → 各平台公开接口 / vkeys / 念心网关 / 跨平台借链 兜底
  入口：homeContent → categoryContent → detailContent → playerContent，歌词走 lrc / lyric
  分类：网易云用 yingyin-tv-music-netease v2.3.0 同款分区（每日推荐/Daily30/刷歌/精选歌单/热门榜单/
        新歌首发/新碟上架/热门歌手/精选电台/曲风漫游）与筛选（歌单分类/新歌地区/歌手分类）；
        其余平台仍是「平台大类 + 榜单筛选」；目录走网易云公开接口，取链仍走星海/本地兜底
"""
import json, re, time, base64, zlib, hashlib, threading, random
from urllib.parse import quote, unquote, urlencode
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
TIMEOUT = 15000

# 全部可调参数写在这里，config.json 不填 ext
SETTINGS = {
    'per_page': 30,                       # 每页条目数
    'home_lists': (
        ('酷我热歌榜', 'kw', '16'),
        ('酷我飙升榜', 'kw', '93'),
        ('酷我新歌榜', 'kw', '17'),
        ('短视频排行榜', 'kw', '158'),
        ('QQ热歌榜', 'qq', '26'),
        ('QQ飙升榜', 'qq', '62'),
        ('QQ新歌榜', 'qq', '27'),
        ('QQ流行指数榜', 'qq', '4'),
        ('QQ抖音热歌榜', 'qq', '60'),
        ('QQ国风热歌榜', 'qq', '65'),
        ('酷狗TOP500', 'kg', '8888'),
        ('酷狗飙升榜', 'kg', '6666'),
        ('酷狗新歌榜', 'kg', '74534'),
        ('网易云热歌榜', 'ne', '3778678'),
        ('网易云新歌榜', 'ne', '3779629'),
        ('网易云飙升榜', 'ne', '19723756'),
        ('网易云原创榜', 'ne', '2884035'),
        ('咪咕热歌榜', 'mg', '83048887'),
        ('咪咕新歌榜', 'mg', '27553319'),
        ('咪咕飙升榜', 'mg', '83049116'),
        ('咪咕抖音热歌榜', 'mg', '83049014'),
    ),
    'search_plats': ('kw', 'qq', 'kg', 'ne', 'mg'),  # 参与搜索的平台
    'pic_size': 500,                      # 酷我封面取图尺寸 120/300/500/1080
    'source_timeout': 6000,               # 单平台单请求超时（毫秒）
    'total_timeout': 9000,                # 一次聚合搜索的总预算（毫秒），到点就用手上已有的
    'xh_timeout': 8000,                   # 星海后端单次取链超时（毫秒）；某平台失败后 90 秒内直接走本地兜底
    'cache_ttl': 600,                     # 搜索结果缓存秒数，热词反复点不再重复打站
    'playlist_pages': 3,                  # 「播放全部」合集抓几页榜单（每页 30 首）
    'coll_max': 100,                      # 网易云歌单/专辑/歌手/电台/曲风 合集详情最多列多少首
    'lyric_enable': True,                 # 播放结果带 lrc/lyric 歌词（酷狗逐字 KRC，其余行级）
    'lyric_miss_ttl': 1800,               # 没取到词的负缓存（秒），避免反复等超时
}


MUSIC_NOISE = re.compile(r'live|翻唱|cover|伴奏|纯音乐|现场|demo|铃声|加速|慢速|dj|remix|女声版|钢琴|古筝|吉他|升key|伴奏版|原唱', re.I)
_PUNC = re.compile(r'[【】\[\]（）()《》"\'！？!?.,，。;；:：]')
_KWCHAR = re.compile(r'[^a-zA-Z0-9\u4e00-\u9fff]')
_SPLIT = re.compile(r'[/、,，\s]+')
_LRC_META = re.compile(r'^\[(ti|ar|al|by|offset|re|ve|length|kana|language|kuwo|ver):', re.I)

def _https(url):
    if not url:
        return ''
    url = url.strip()
    if url.startswith('//'):
        return 'https:' + url
    if url.startswith('http:'):
        return 'https:' + url[5:]
    return url

def _qs(params):
    return urlencode(params)

def _norm(s):
    s = (s or '').strip()
    s = _PUNC.sub('', s)
    return s.lower()

def _rel_terms(kw):
    """关键词按空白拆成词元，去掉标点与 1 字噪声（「林俊杰 江南」→ ['林俊杰','江南']）"""
    out = []
    for raw in re.split(r'[\s\u3000]+', str(kw or '').strip()):
        t = _KWCHAR.sub('', _norm(raw))
        if len(t) >= 2:
            out.append(t)
    if not out:                       # 只剩单字（如「晴」）时按整串匹配，别退化成不过滤
        whole = _KWCHAR.sub('', _norm(kw))
        if whole:
            out.append(whole)
    return out

def _rel_score(title, artist, kw):
    t, a = _KWCHAR.sub('', _norm(title)), _KWCHAR.sub('', _norm(artist))
    score = 0.0
    for x in _rel_terms(kw):
        if x in t:
            score += 3.0
        if x in a:
            score += 2.0
    for x in _rel_terms(kw):
        if x == t:
            score += 4.0        # 标题就是搜索词本身（原曲）压过联唱/演唱会版
            break
    whole = _KWCHAR.sub('', _norm(kw))
    if whole and whole in t:
        score += 2.0
    if MUSIC_NOISE.search(title or ''):
        score -= 6.0
    return score

def _rel_filter_rank(items, kw):
    terms = _rel_terms(kw)
    need = len(terms) if len(terms) <= 2 else len(terms) - 1   # 词元命中门槛，不做字符级模糊
    seen = set()
    filtered = []
    for it in items:
        t = _KWCHAR.sub('', _norm(it.get('title')))
        a = _KWCHAR.sub('', _norm(it.get('artist')))
        key = t + '|' + a
        if key in seen:
            continue
        seen.add(key)
        if terms:
            hit = sum(1 for x in terms if x in t or x in a)
            if hit < need:
                continue
        filtered.append(it)
    filtered.sort(key=lambda x: _rel_score(x.get('title', ''), x.get('artist', ''), kw), reverse=True)
    return filtered

def _clean_artists(artist):
    if not artist:
        return ''
    parts = _SPLIT.split(artist)
    return ' / '.join(p.strip() for p in parts if p.strip())


_ASS_LINE = re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\]')
_QRC_LINE = re.compile(r'\[(\d+),(\d+)\]')


_WORD_TAG = re.compile(r'<\s*\d+:\d+(?:\.\d+)?\s*,\s*\d+(?:\.\d+)?\s*>')
_QRC_TAG = re.compile(r'\[\d+,\d+\]')


def _word_to_lrc(raw):
    """逐字歌词（酷狗 KRC 的形状）→ 带时间轴的标准 LRC"""
    out = []
    for line in str(raw or '').split('\n'):
        line = line.strip()
        if not line or _LRC_META.match(line):
            continue
        lm = _ASS_LINE.match(line) or _QRC_LINE.match(line)
        if not lm:
            continue
        body = line[lm.end():]
        body = _WORD_TAG.sub('', body)
        body = _QRC_TAG.sub('', body)
        body = re.sub(r'\s+', ' ', body).strip()
        if not body:
            continue
        out.append('[%02d:%05.2f]%s' % (int(lm.group(1)), float(lm.group(2)), body))
    return '\n'.join(out)

def _is_instrumental_lrc(text):
    """整份词只有「纯音乐/请欣赏」这类提示，就当作没有歌词"""
    body = re.sub(r'\[[^\]]*\]', '', str(text or ''))
    body = re.sub(r'[\s:：,，.。、\-—_]+', '', body)
    if len(body) < 12:
        return True
    return bool(re.search(r'纯音乐|请欣赏|暂无歌词|instrumental', body, re.I))


def _clean_lrc(raw):
    if not raw or len(raw) < 8:
        return ''
    lines = []
    for ln in raw.split('\n'):
        ln = ln.strip()
        if not ln:
            continue
        if _LRC_META.match(ln):
            continue
        lines.append(ln)
    text = '\n'.join(lines)
    if len(text) > 20000:
        text = text[:20000]
    return text

def _lrc_match_score(title_n, artist_n, it_title, it_artist):
    score = 0.0
    if artist_n and artist_n in it_artist:
        score += 3.0
    if artist_n and _norm(artist_n) in _norm(it_artist):
        score += 3.0
    if title_n and title_n in it_title:
        score += 2.0
    if it_title and title_n and title_n in it_title:
        score += 1.0
    if title_n and it_title and _norm(title_n) == _norm(it_title):
        score += 0.5
    return score

def _title_core(t):
    """歌名归一：去括号版本信息、去 feat/live/remix/伴奏 等后缀，只留可比较的核心名"""
    t = _norm(t)
    t = re.sub(r'\([^)]*\)|（[^）]*）|\[[^\]]*\]|【[^】]*】', '', t)
    t = re.sub(r'(feat\.?|ft\.?|live|remix|伴奏|纯音乐|dj版|版)$', '', t)
    return re.sub(r'\s+', '', t)

_ARTIST_ALIAS = {
    '周杰伦': ['jay', 'jaychou', 'jay chou'],
    '陈奕迅': ['eason', 'easonchan', 'eason chan'],
    '邓紫棋': ['gem', 'gempang'],
    '王菲': ['faye', 'fayewong'],
}

_SUFFIX_JUNK = re.compile(r'(第[一二三四五六七八九十\d]+季|主题曲|片头曲|片尾曲|插曲|ost|现场版|演唱会|电视剧|电影|动画|游戏|特别版|重制版|新版|正式版|完整版|instrumental)', re.I)


def _title_key(t):
    """歌名归一（比 _title_core 更宽容：再去掉「第X季/主题曲/OST」等修饰）"""
    core = _title_core(t)
    core = _SUFFIX_JUNK.sub('', core)
    return re.sub(r'[区\-—_·]+', '', core)


def _title_match(a, b):
    """两个歌名核心是否算同一首"""
    if not a or not b:
        return False
    if a == b:
        return True
    ka, kb = _title_key(a), _title_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    short, long_ = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    return len(short) >= 2 and short in long_


def _artist_tokens(artist):
    out = set()
    for part in re.split(r'[/、,，&;；\s]+', str(artist or '')):
        part = _norm(part)
        if part:
            out.add(part)
    return out


def _artist_match(artist, other, other_title=''):
    """歌手是否对得上：任一对歌手名互含，或英文别名命中，或对方把歌手写在标题里"""
    if not artist:
        return True                       # 没歌手信息时不拦
    ta = _artist_tokens(artist)
    tb = _artist_tokens(other) | {_norm(other_title)}
    if not ta:
        return True
    for x in ta:
        if len(x) < 2:
            continue
        for y in tb:
            if not y:
                continue
            if x in y or y in x:
                return True
        for alias in _ARTIST_ALIAS.get(artist, ()):
            for y in tb:
                if alias and alias in y:
                    return True
    return False



class Spider(BaseSpider):
    _lyric_cache = {}
    _lyric_miss = {}
    _mg_lrc_cache = {}
    _kg_album_cache = {}
    _kg_url_cache = {}
    _xh_tk = ''
    _xh_tk_ts = 0
    _xh_device = ''
    _xh_down = {}
    _qq_url_cache = {}
    _search_cache = {}
    _bang_cache = {}
    _ne_cache = {}

    def init(self, extend=''):
        self.extend = extend or ''
        Spider._lyric_cache = {}
        Spider._lyric_miss = {}
        Spider._ne_cache = {}

    def isVideoFormat(self, url):
        if not url:
            return False
        exts = ('.mp3', '.m4a', '.flac', '.wav', '.aac', '.wma', '.ape', '.ogg', '.opus',
                '.m3u8', '.ts', '.mp4')
        return str(url).lower().split('?')[0].endswith(exts)

    def _get(self, url, timeout=TIMEOUT, allow_redirects=True, referer=''):
        hdrs = {'User-Agent': UA}
        if referer:
            hdrs['Referer'] = referer
        return _req(url, {'headers': hdrs, 'timeout': timeout, 'redirect': 1 if allow_redirects else 0})

    def _text(self, resp):
        if not resp:
            return ''
        if isinstance(resp, (bytes, bytearray)):
            return bytes(resp).decode('utf-8', 'replace')
        if isinstance(resp, str):
            return resp                      # 少数壳的 net.req 直接回 body 字符串
        if not isinstance(resp, dict):
            return ''
        err = resp.get('error')
        if err:
            return ''
        code = resp.get('code') or 200
        if not (200 <= int(code) < 300):
            return ''
        body = resp.get('content') or resp.get('body') or ''
        if isinstance(body, bytes):
            try:
                return body.decode('utf-8', 'replace')
            except Exception:
                return ''
        return str(body)

    def _json(self, resp):
        txt = self._text(resp)
        if not txt:
            return None
        try:
            return json.loads(txt)
        except Exception:
            return None

    # ---------- 网易云搜索 ----------
    def _search_ne(self, kw, page):
        out = []
        off = (page - 1) * 20
        resp = self._get('https://music.163.com/api/search/get?s=' + quote(kw) + '&type=1&limit=20&offset=' + str(off),
                         timeout=self.SRC_TIMEOUT, referer='https://music.163.com/')
        d = self._json(resp)
        if not d:
            return out
        songs = ((d.get('result') or {}).get('songs') or [])
        for s in songs:
            ar = s.get('artists') or []
            artist = ' / '.join(a.get('name', '') for a in ar if a.get('name'))
            al = (s.get('album') or {}).get('name', '')
            pic = _https((s.get('album') or {}).get('picUrl', ''))
            dur = s.get('duration', 0)
            dur_s = '%d:%02d' % (dur // 60000, (dur % 60000) // 1000) if dur else ''
            out.append({
                'songId': str(s.get('id', '')),
                'title': s.get('name', ''),
                'artist': artist,
                'album': al,
                'cover': pic,
                'aux': '',
                'fee': s.get('fee') or 0,
                'duration': dur_s,
                'interval': dur // 1000 if dur else 0,
                'remark': '',
            })
        return out

    def _ne_fill_covers(self, items):
        ids = [it['songId'] for it in items if it['songId'] and not it.get('cover')][:30]
        if not ids:
            return
        resp = self._get('https://music.163.com/api/song/detail/?ids=[' + ','.join(ids) + ']', referer='https://music.163.com/')
        d = self._json(resp)
        if not d:
            return
        songs = d.get('songs') or []
        m = {str(s.get('id', '')): s for s in songs if s.get('id')}
        for it in items:
            if it.get('cover'):
                continue
            s = m.get(it['songId'])
            if s:
                it['cover'] = _https((s.get('album') or {}).get('picUrl', ''))
                if not it.get('album'):
                    it['album'] = (s.get('album') or {}).get('name', '')

    # ---------- 酷狗：搜索 ----------
    def _search_kg(self, kw, page):
        url = 'https://songsearch.kugou.com/song_search_v2?' + _qs({
            'keyword': kw, 'page': int(page or 1), 'pagesize': 20, 'platform': 'WebFilter',
            'userid': -1, 'clientver': '2000', 'iscorrection': 1, 'privilege_filter': 0,
        })
        txt = self._text(self._get(url, timeout=self.SRC_TIMEOUT, referer='https://www.kugou.com/'))
        if not txt:
            raise RuntimeError('酷狗搜索无响应')
        try:
            d = json.loads(txt)
        except Exception:
            raise RuntimeError('酷狗搜索返回非 JSON（疑似被拦截）')
        if d.get('status') != 1:
            raise RuntimeError('酷狗搜索异常：%s' % str(d.get('error_msg') or d.get('errmsg'))[:40])
        out = []
        for it in ((d.get('data') or {}).get('lists') or []):
            h = str(it.get('FileHash') or '').upper().strip()
            if not h:
                continue
            dur = int(it.get('Duration') or 0)
            # 搜索响应自带 Image（带 {size} 占位），直接换成目标尺寸，无需再请求专辑接口
            pic = _https(str(it.get('Image') or '').replace('{size}', str(self.PIC_SIZE)))
            out.append({
                'songId': h,
                'title': re.sub(r'<[^>]+>', '', it.get('SongName') or ''),
                'artist': _clean_artists(re.sub(r'<[^>]+>', '', it.get('SingerName') or '')),
                'album': it.get('AlbumName') or '',
                'albumId': str(it.get('AlbumID') or ''),
                'cover': pic,
                'aux': str(it.get('FileSize') or ''),
                'duration': '%d:%02d' % (dur // 60, dur % 60) if dur else '',
                'interval': dur,
                'remark': '',
            })
        return out

    def _kg_cover(self, album_id):
        if not album_id:
            return ''
        cache = Spider._kg_album_cache
        if album_id in cache:
            return cache[album_id]
        pic = ''
        try:
            d = self._json(self._get('https://mobileservice.kugou.com/api/v3/album/info?albumid=' +
                                     quote(str(album_id)), referer='https://www.kugou.com/'))
            pic = _https(str(((d or {}).get('data') or {}).get('imgurl') or '')
                         .replace('{size}', str(self.PIC_SIZE)))
        except Exception:
            pic = ''
        cache[album_id] = pic
        return pic

    # ---------- 酷狗：取链 ----------
    def _kg_url(self, song, quality=''):
        # 取链：星海后端（酷狗原生直链，版权歌也能出）→ 调用方再走跨平台借链
        h = str(song.get('songId') or song.get('hash') or '').upper().strip()
        if not h:
            return ''
        ck = h
        hit = Spider._kg_url_cache.get(ck)
        if hit and hit[1] > time.time():
            return hit[0]
        u = self._kg_url_xinghai(h, song.get('albumId') or song.get('ai'), quality)
        if u:
            Spider._kg_url_cache[ck] = (u, time.time() + 60)
        return u

    # ---------- 星海后端（同 APK assets/lx/xinghai.js v3.2.23 协议） ----------
    XH_API = 'https://yy.kxwa.top/lx/api/'
    XH_CLIENT = 'XingHaiMusicSource/v3.2.23 (Android)'
    XH_QUALITIES = {
        'wy': ['128k', '320k', 'flac', 'hires', 'atmos', 'master'],
        'tx': ['128k', '192k', '320k', 'flac', 'hires', 'atmos', 'atmos_plus', 'master'],
        'kw': ['128k', '320k', 'flac'],
        'kg': ['128k', '320k', 'flac', 'hires', 'atmos', 'master'],
        'migu': ['128k', '320k', 'flac'],
        'qs': ['128k', '320k', 'flac', 'spatial', 'hires'],
    }

    def _xh_token(self, force=False):
        """服务端签发令牌（5 分钟有效，本地 4 分钟换新）；force 时无视缓存重取"""
        if force:
            Spider._xh_tk, Spider._xh_tk_ts = '', 0
        now = time.time()
        if Spider._xh_tk and now - Spider._xh_tk_ts < 240:
            return Spider._xh_tk
        if not Spider._xh_device:
            # JS 原版：'lx-online-' + Math.random().toString(36).substring(2,8) + Date.now().toString(36).slice(-4)
            Spider._xh_device = ('lx-online-' + hashlib.md5(str(time.time_ns()).encode()).hexdigest()[:6] +
                                 base64.b32encode(str(int(now)).encode()).decode().lower()[:4])
        try:
            d = self._json(_req(self.XH_API + 'token.php?device_id=' + quote(Spider._xh_device), {
                'headers': {'User-Agent': 'lx-music', 'X-Client': self.XH_CLIENT},
                'timeout': 6000, 'redirect': 1}))
            tk = str(((d or {}).get('data') or {}).get('token') or '')
            if tk:
                Spider._xh_tk, Spider._xh_tk_ts = tk, now
                return tk
        except Exception:
            pass
        return ''

    def _xh_api(self, params, timeout=8000, retried=False):
        """星海后端统一请求：自动带 X-Token / X-Client；令牌被判失效（tk_mismatch/untrusted-token/tk_error）刷新重试一次"""
        tk = self._xh_token()
        if not tk:
            return None
        hdr = {'User-Agent': 'lx-music', 'X-Token': tk, 'X-Client': self.XH_CLIENT}
        try:
            d = json.loads(self._text(_req(self.XH_API + '?' + urlencode(params),
                                          {'headers': hdr, 'timeout': timeout, 'redirect': 1})))
        except Exception:
            d = None
        if not isinstance(d, dict):
            return None
        a = d.get('auth') if isinstance(d.get('auth'), dict) else {}
        if not retried and (a.get('tk_mismatch') is True or a.get('device_id') == 'untrusted-token' or a.get('tk_error')):
            self._xh_token(force=True)
            return self._xh_api(params, timeout, retried=True)
        u = str(d.get('url') or '').strip()
        if d.get('code') == 200 and u.lower().startswith('http'):
            return d
        return None

    def _xh_quality(self, source, q):
        """同 xinghai.js mapQuality：目标档位不在平台可用列表里就按优先级挑最高的可用档"""
        avail = self.XH_QUALITIES.get(source) or ['128k', '320k', 'flac']
        t = {'standard': '128k', 'exhigh': '320k', 'lossless': 'flac', 'sq': 'flac', 'hq': '320k',
             'low': '128k'}.get(str(q or '').lower(), str(q or '').lower())
        if t in avail:
            return t
        for x in ('jymaster', 'sky', 'jyeffect', 'hires', 'flac24bit', 'spatial', 'master',
                  'atmos_plus', 'atmos', 'flac', '320k', '192k', '128k'):
            if x in avail:
                return x
        return avail[0]

    def _xh_url(self, p, pd, q):
        """星海后端取链（对应 xinghai.js getUrlFromBackend）；失败返回 ''"""
        src = {'kw': 'kw', 'ne': 'wy', 'qq': 'tx', 'kg': 'kg', 'mg': 'migu', 'qs': 'qs'}.get(p)
        if not src:
            return ''
        if Spider._xh_down.get(src, 0) > time.time():
            return ''
        sid = re.sub(r'^ne_', '', str(pd.get('i') or '').strip())
        if not sid:
            return ''
        qual = self._xh_quality(src, q)
        params = {'source': src, 'quality': qual, 'songmid': sid}
        if src == 'kg':
            params['albumId'] = str(pd.get('ai') or '')
            params['mainHash'] = sid
        else:
            params['name'] = str(pd.get('t') or '')
            params['singer'] = str(pd.get('r') or '')
            params['interval'] = str(pd.get('d') or '')
            params['albumName'] = str(pd.get('al') or '')
        d = self._xh_api(params, timeout=int(SETTINGS.get('xh_timeout') or 8000))
        if not d:
            Spider._xh_down[src] = time.time() + 90
            return ''
        u = str(d.get('url') or '').strip()
        if src == 'qs' and d.get('key') and 'key=' not in u:
            u += ('&' if '?' in u else '?') + 'key=' + quote(str(d['key']))
        if isinstance(d.get('lrc'), str) and d['lrc'].strip():
            Spider._lyric_cache['xh:%s:%s' % (p, sid)] = {'lyric': d['lrc']}
        # 星海对酷狗/网易常回 http；实测 https 同样 206，统一升级避免强制 https 的壳黑屏
        return _https(u)

    def _kg_url_xinghai(self, h, album_id='', quality=''):
        return self._xh_url('kg', {'i': h, 'ai': album_id}, quality)

    def _ne_url_xinghai(self, pd, quality=''):
        return self._xh_url('ne', pd, quality)

    # ---------- 咪咕：搜索 / 取链 / 歌词 ----------
    _MG_SID = '4f87090d01c84984a11976b828e2b02c18946be88a6b4c47bcdc92fbd40762db'

    def _search_mg(self, kw, page):
        out = []
        url = ('http://jadeite.migu.cn:7090/music_search/v2/search/searchAll?' + _qs({
            'sid': self._MG_SID, 'isCorrect': 1, 'isCopyright': 1,
            'searchSwitch': '{"song":1,"album":0,"singer":0,"tagSong":1,"mvSong":0,'
                            '"bestShow":1,"songlist":0,"lyricSong":0}',
            'pageSize': 30, 'text': str(kw or ''), 'pageNo': int(page or 1), 'sort': 0,
        }))
        hdr = {'User-Agent': UA, 'Referer': 'https://m.music.migu.cn/',
               'sign': 'c3b7ae985e2206e97f1b2de8f88691e2',
               'timestamp': '1578225871982'}
        resp = _req(url, {'headers': hdr, 'timeout': self.SRC_TIMEOUT, 'redirect': 1})
        d = self._json(resp) or {}
        rl = ((d.get('songResultData') or {}).get('resultList')) or []
        # resultList 是「每首一组」的嵌套结构，组内第一个是主版本
        rows = [g[0] for g in rl if isinstance(g, list) and g and isinstance(g[0], dict)] \
            if rl and isinstance(rl[0], list) else rl
        for it in rows:
            cid = str(it.get('contentId') or '').strip()
            if not cid:
                continue
            imgs = it.get('albumImgs') or []
            cover = str((imgs[0] or {}).get('img') or '') if imgs and isinstance(imgs, list) else ''
            out.append({
                'p': 'mg', 'songId': cid, 'aux': str(it.get('lrcUrl') or ''),
                'title': it.get('name') or '',
                'artist': _clean_artists(str(it.get('singer') or '')),
                'album': str(it.get('album') or ''),
                'cover': _https(cover),
                'interval': 0,
                'duration': str(it.get('topQuality') or ''),
            })
        if not out:
            raise RuntimeError('咪咕搜索无结果')
        return out

    def _mg_lyric_url(self, content_id):
        """contentId → 歌词直链：resourceinfo.do 换 lrcUrl，结果短缓存"""
        cid = str(content_id or '').strip()
        if not cid:
            return ''
        hit = Spider._mg_lrc_cache.get(cid)
        if hit is not None:
            return hit
        d = self._json(self._get(
            'http://c.musicapp.migu.cn/MIGUM2.0/v1.0/content/resourceinfo.do?resourceId=' + quote(cid) + '&resourceType=2',
            timeout=self.SRC_TIMEOUT, referer='http://music.migu.cn/')) or {}
        res = (d.get('resource') or [{}])[0] if isinstance(d.get('resource'), list) else {}
        u = str(res.get('lrcUrl') or res.get('lyricUrl') or '').strip()
        u = u.replace('http://', 'https://', 1) if u.lower().startswith('http') else u
        Spider._mg_lrc_cache[cid] = u
        return u

    def _mg_lyric(self, lrc_url, content_id=''):
        u = str(lrc_url or '').strip()
        if not u.lower().startswith('http'):
            u = self._mg_lyric_url(content_id)
        if not u.lower().startswith('http'):
            return {}
        txt = self._text(self._get(u, timeout=self.SRC_TIMEOUT,
                                   referer='https://m.music.migu.cn/'))
        return {'lyric': txt} if txt else {}

    def _mg_url_xinghai(self, pd, quality=''):
        return self._xh_url('mg', pd, quality)

    def _mg_url_official(self, cid, quality=''):
        """咪咕官方 listenSong.do 兜底（不经过任何第三方，星海停服时咪咕线路仍可播）。
        返回 302 到音频直链；实测有效 ID 一律 206 可播（MP3 128K，SQ/HQ 一致），
        无效/受限 ID 返回 200 JSON，此时返回 '' 让上层走报错。"""
        cid = str(cid or '').strip()
        if not re.match(r'^\w{18}$', cid):
            return ''
        flag = 'SQ' if str(quality or '').lower() in ('flac', 'lossless', 'sq', 'hires', 'master') else 'HQ'
        url = ('https://app.c.nf.migu.cn/MIGUM2.0/v1.0/content/sub/listenSong.do?'
               'toneFlag=' + flag + '&netType=00&userId=15548614588710179085069'
               '&ua=Android_migu&version=5.0&contentId=' + cid +
               '&copyrightId=0&resourceType=2&channel=0')
        r = _req(url, {'headers': {'User-Agent': UA}, 'timeout': 8000, 'redirect': 0})
        if int(r.get('code') or 0) not in (301, 302, 303, 307, 308):
            return ''
        for k, v in (r.get('headers') or {}).items():
            if str(k).lower() == 'location':
                loc = str(v or '').strip()
                if loc.lower().startswith('http') and 'listensong.do' not in loc.lower():
                    return _https(loc)
        return ''

    def _kg_lyric(self, song):
        h = str(song.get('songId') or song.get('hash') or '').upper().strip()
        kw = ' '.join(x for x in [song.get('artist') or '', song.get('title') or ''] if x)
        d = self._json(self._get('https://lyrics.kugou.com/search?' + _qs({
            'ver': 1, 'man': 'yes', 'client': 'pc', 'hash': h, 'keyword': kw,
        }), referer='https://www.kugou.com/'))
        cands = (d or {}).get('candidates') or []
        if not cands:
            return {'lyric': '', 'trans': ''}
        best = max(cands, key=lambda c: _lrc_match_score(
            _norm(song.get('title')), _norm(song.get('artist')),
            c.get('song') or '', c.get('singer') or ''))
        base = {'ver': 1, 'client': 'pc', 'id': best.get('id') or '',
                'accesskey': best.get('accesskey') or '', 'charset': 'utf8'}
        dl = self._json(self._get('https://lyrics.kugou.com/download?' +
                                  _qs(dict(base, fmt='krc')), referer='https://www.kugou.com/'))
        raw = str((dl or {}).get('content') or '')
        if raw:
            # _krc_to_enhanced_lrc 内部处理 krc1 头 + XOR + zlib，输出 [mm:ss.mmm]<起始,时长>字
            txt = _krc_to_enhanced_lrc(raw)
            if txt:
                return {'lyric': txt, 'trans': '', 'worded': True}
        dl = self._json(self._get('https://lyrics.kugou.com/download?' +
                                  _qs(dict(base, fmt='lrc')), referer='https://www.kugou.com/'))
        raw = str((dl or {}).get('content') or '')
        if not raw:
            return {'lyric': '', 'trans': ''}
        try:
            raw = _b64d(raw) or raw
        except Exception:
            pass
        return {'lyric': raw, 'trans': '', 'worded': False}

    # ---------- QQ 搜索 ----------
    def _search_qq(self, kw, page):
        out = []
        url = 'https://c.y.qq.com/soso/fcgi-bin/client_search_cp?' + _qs({
            'w': kw, 'format': 'json', 'p': int(page or 1), 'n': 20,
            'new_json': 1, 'cr': 1, 'g_tk': 5381, 't': 'song',
        })
        txt = self._text(self._get(url, timeout=self.SRC_TIMEOUT, referer='https://y.qq.com/'))
        try:
            d = json.loads(txt)
        except Exception:
            raise RuntimeError('QQ 搜索返回非 JSON（疑似被拦截）')
        songs = ((d.get('data') or {}).get('song') or {}).get('list') or []
        for it in songs:
            mid = it.get('mid') or it.get('songmid') or ''
            if not mid:
                continue
            names = [s.get('name') for s in (it.get('singer') or []) if isinstance(s, dict) and s.get('name')]
            al = it.get('album') or {}
            pic = ''
            if al.get('mid'):
                pic = 'https://y.qq.com/music/photo_new/T002R300x300M000%s.jpg' % al.get('mid')
            iv = int(it.get('interval') or 0)
            out.append({
                'songId': mid,
                'title': it.get('name') or it.get('title') or '',
                'artist': ' / '.join(names),
                'album': al.get('name') or '',
                'cover': pic,
                'aux': al.get('mid') or '',
                'duration': '%d:%02d' % (iv // 60, iv % 60) if iv else '',
                'interval': iv,
                'remark': '付费' if it.get('pay') and (it.get('pay') or {}).get('pay_play') else '',
            })
        return out

    # ---------- 酷我搜索 ----------
    def _search_kw(self, kw, page):
        out = []
        url = 'https://search.kuwo.cn/r.s?' + _qs({
            'all': kw, 'ft': 'music', 'client': 'kt', 'cluster': '0', 'strategy': '2012',
            'encoding': 'utf8', 'rformat': 'json', 'mobi': '1', 'vipver': '1',
            'show_copyright_off': '1', 'newver': '1', 'uid': '794762570',
            'ver': 'kwplayer_ar_9.2.2.1', 'issubtitle': '1',
            'pn': max(0, int(page or 1) - 1) * 20, 'rn': 20,
        })
        txt = self._text(self._get(url, timeout=self.SRC_TIMEOUT, referer='https://www.kuwo.cn/'))
        if not txt:
            raise RuntimeError('酷我搜索无响应')
        d = _parse_kw_body(txt)
        if not d:
            raise RuntimeError('酷我搜索返回非 JSON（疑似被风控拦截）')
        rows = d.get('abslist') or []
        for it in rows:
            rid = str(it.get('DC_TARGETID') or it.get('MUSICRID') or '').replace('MUSIC_', '')
            if not rid:
                continue
            pic = ''
            short = (it.get('web_albumpic_short') or '').strip()
            if short:
                path = short.split('/', 1)[1] if '/' in short else short
                pic = 'https://img4.kuwo.cn/star/albumcover/%d/%s' % (self.PIC_SIZE, path)
            if not pic:
                art = (it.get('web_artistpic_short') or '').strip()
                if art:
                    path = art.split('/', 1)[1] if '/' in art else art
                    pic = 'https://img4.kuwo.cn/star/starheads/%d/%s' % (self.PIC_SIZE, path)
            ds = str(it.get('DURATION') or '')
            try:
                iv = int(float(ds))
            except Exception:
                iv = 0
            out.append({
                'songId': rid,
                'title': it.get('SONGNAME') or '',
                'artist': _clean_artists(it.get('ARTIST') or ''),
                'album': it.get('ALBUM') or '',
                'cover': pic,
                'aux': it.get('MINFO') or '',
                'duration': '%d:%02d' % (iv // 60, iv % 60) if iv else '',
                'interval': iv,
                'remark': '',
            })
        return out

    # ---------- 网易云：取链 ----------
    def _netease_url(self, song, quality=''):
        sid = str(song.get('neteaseId') or song.get('songId') or '')
        sid = re.sub(r'\D', '', sid.replace('ne_', ''))
        if not sid:
            return ''
        fee = song.get('fee')
        if fee in (1, 4, 8) or song.get('isVip'):
            return ''
        nq = str(quality or 'ZQ').upper()
        if nq in ('SQ', '320K'):
            br_list = [320000, 192000, 128000]
        elif nq in ('HQ', '128K', 'LQ'):
            br_list = [128000]          # 128K 档只许 128K，不拿 320K 冒充
        else:
            br_list = [999000, 320000, 192000, 128000]
        full_dur = float(song.get('interval') or 0)
        hdrs = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36', 'Referer': 'https://music.163.com/'}
        for br in br_list:
            resp = _req('https://music.163.com/api/song/enhance/player/url?id=' + sid + '&ids=[' + sid + ']&br=' + str(br), {'headers': hdrs, 'timeout': 12000, 'redirect': 1})
            d = self._json(resp)
            if not d:
                continue
            data = d.get('data')
            if not data or not isinstance(data, list) or not data:
                continue
            item = data[0]
            if not item or not item.get('url'):
                continue
            if item.get('code') is not None and int(item.get('code')) != 200:
                continue
            fti = item.get('freeTrialInfo')
            if fti is not None and fti is not False:
                continue
            ftp = item.get('freeTrialPrivilege')
            if ftp and isinstance(ftp, dict) and (ftp.get('resConsumable') or ftp.get('userConsumable') or ftp.get('cannotListenReason') is not None or ftp.get('listenType') is not None or ftp.get('flag') is not None):
                continue
            if item.get('trialInfo') or item.get('flag') in (1, '1'):
                continue
            if item.get('type') in (1, '1'):
                continue
            if item.get('level') in ('none', 's0'):
                continue
            t_ms = item.get('time') or 0
            if t_ms > 0:
                t_sec = t_ms / 1000.0
                if t_sec <= 40:
                    continue
                if full_dur > 90 and t_sec < min(90, full_dur * 0.45):
                    continue
            size = int(item.get('size') or 0)
            if size > 0:
                br_v = int(item.get('br') or item.get('bitrate') or 128000)
                if br_v < 1000:
                    br_v *= 1000
                if size * 8 < br_v * 45:
                    continue
                if full_dur > 90 and size * 8 < br_v * min(60.0, full_dur * 0.4):
                    continue
            u = str(item['url']).replace('http:', 'https:')
            if _is_preview_play_url(u):
                continue
            if re.search(r'/try/|try[_-]?url|preview|onlyplay|freeTrial|audition', u, re.I):
                continue
            if re.search(r'[?&](?:trial|try|preview)=', u, re.I):
                continue
            return _molan_norm_url(u)
        return ''


    def _qq_resolve_redirect(self, u):
        """网关回 302 跳真实音频；听歌模式不跟跳转，这里直接解出直链（与酷我/酷狗一致）"""
        hdrs = {'User-Agent': UA, 'Referer': 'https://y.qq.com/'}
        for attempt in range(2):
            if attempt:
                time.sleep(0.25)
            try:
                resp = _req(u, {'headers': hdrs, 'timeout': 12000, 'redirect': 0})
            except Exception:
                continue
            if not isinstance(resp, dict) or resp.get('error'):
                continue
            try:
                code = int(resp.get('code') or 0)
            except Exception:
                code = 0
            loc = ''
            for k, v in (resp.get('headers') or {}).items():
                if str(k).lower() == 'location':
                    loc = str(v or '').strip()
            if 300 <= code < 400:
                if loc and loc.lower() != 'none' and loc.startswith('http'):
                    return _molan_norm_url(loc) or loc
                continue          # 网关偶发回 location: None，换档位重试
            if code == 200:
                d = self._json(resp)
                got = str((d or {}).get('url') or '').strip()
                if got and got.lower() != 'none':
                    got = _molan_norm_url(got)
                    if got:
                        return got
        return ''

    def _qq_url_vkeys(self, sid, quality=''):
        """vkeys 接口取 QQ 原生直链（同缝合源 QQ 逻辑）"""
        q = str(quality or '').lower()
        vq = {'128k': '6', 'standard': '6', '320k': '8', 'exhigh': '8',
              'sq': '10', 'flac': '10', 'lossless': '10', 'hires': '10', 'flac24bit': '10',
              'master': '10', 'atmos': '10'}.get(q, '8')
        url = ('https://api.vkeys.cn/music/tencent/song/link?mid=' + quote(str(sid)) +
               '&quality=' + vq)
        try:
            txt = self._text(self._get(url, timeout=8000))
            d = json.loads(txt)
        except Exception:
            d = None
        data = (d or {}).get('data') or {}
        u = str(data.get('url') or '').strip()
        if isinstance(d, dict) and str(d.get('code')) == '0' and u.lower().startswith('http'):
            return _https(u)        # 实测 ws.stream.qqmusic.qq.com 升 https 后 206 可播
        return ''

    def _qq_race_play_url(self, song, quality=''):
        if not song:
            return ''
        sid = str(song.get('songmid') or song.get('media_mid') or song.get('strMediaMid') or song.get('hash') or '')
        if not sid:
            return ''
        # 短缓存：同一首歌 60 秒内直接复用（按 歌+档位 分开存，避免 128K/无损 互相串链）
        ck = 'qq|' + sid + '|' + str(quality or '')
        hit = Spider._qq_url_cache.get(ck)
        if hit and hit[1] > time.time():
            return hit[0]
        # vkeys 接口优先（同缝合源 QQ 逻辑，~0.5s 出 QQ 原生直链），失败退回网关抢跑
        u = self._qq_url_vkeys(sid, quality)
        if u:
            Spider._qq_url_cache[ck] = (u, time.time() + 60)
            return u
        lv = _qq_level(quality)
        base = 'https://mcp.nianxinxz.com/share/ceshi/tx.php?id=' + quote(str(sid)) + '&type=mp3'
        # 档位并发抢跑：三个档位同时发，谁先回有效直链用谁，不再串行干等
        cands, seen = [], set()
        for cand in (lv, 'standard', 'lossless'):
            if cand not in seen:
                seen.add(cand)
                cands.append(base + '&level=' + quote(cand))
        got, deadline = {}, time.time() + 6.0
        ths = []
        for cu in cands:
            def run(cu=cu):
                try:
                    got[cu] = self._qq_resolve_redirect(cu) or ''
                except Exception:
                    got[cu] = ''
            th = threading.Thread(target=run)
            th.setDaemon(True)
            th.start()
            ths.append(th)
        while time.time() < deadline:
            for cu in cands:
                u = got.get(cu)
                if u:
                    Spider._qq_url_cache[ck] = (u, time.time() + 60)
                    return u
            if all(th.is_alive() is False for th in ths):
                break
            time.sleep(0.05)
        for th in ths:
            th.join(max(0.02, deadline - time.time()))
        for cu in cands:
            u = got.get(cu)
            if u:
                Spider._qq_url_cache[ck] = (u, time.time() + 60)
                return u
        return ''


    def _kuwo_url(self, song, quality=''):
        rid = str(song.get('rid') or song.get('songId') or '')
        rid = re.sub(r'^MUSIC_', '', rid.strip(), flags=re.I)
        if not rid:
            return ''
        pref = str(quality or 'ZQ').upper()
        flac_first = bool(re.search(r'MASTER|MD|MQ|JYMASTER|HIRES|HR|FLAC|LOSSLESS|ZQ', pref))
        nb = ('http://nmobi.kuwo.cn/mobi.s?f=web&user=0'
              '&source=kwplayerhd_ar_4.3.0.8_tianbao_T1A_qirui.apk&type=convert_url_with_sign')
        jk = 'https://mobi.kuwo.cn/mobi.s?f=web&rid=' + quote(rid) + '&br=%s&source=jiakong&type=convert_url_with_sign&surl=1'
        brs = (('2000kflac', '4000kflac', '320kmp3', '128kmp3') if flac_first
               else ('320kmp3', '2000kflac', '4000kflac', '128kmp3'))
        eps = [nb + '&rid=' + quote(rid) + '&br=' + b for b in brs]
        eps += [jk % '320kmp3', jk % '128kmp3']
        hdrs = {'User-Agent': UA, 'Referer': 'https://www.kuwo.cn/', 'Accept': '*/*'}
        for ep in eps:
            txt = self._text(_req(ep, {'headers': hdrs, 'timeout': 12000, 'redirect': 1}))
            u = self._kw_pick(txt)
            if u:
                return u
        return ''

    def _kw_pick(self, txt):
        if not txt:
            return ''
        txt = str(txt).strip()
        if len(txt) < 4:
            return ''
        n = self._kw_norm(txt)
        if n:
            return n
        d = _parse_kw_body(txt)
        if d:
            data = d.get('data') or d
            if isinstance(data, dict):
                try:
                    if int(data.get('bitrate') or 0) == 1 and float(data.get('duration') or 0) > 0 and float(data.get('duration')) < 20:
                        return ''
                except Exception:
                    pass
                u = (data.get('surl') or data.get('url')) or d.get('surl') or d.get('url') or ''
                if not u and d.get('mp3base') and d.get('mp3url'):
                    u = str(d.get('mp3base')) + str(d.get('mp3url'))
                if u and str(u).lower() != 'none':
                    n = self._kw_norm(str(u))
                    if n:
                        return n
        m = re.search(r'https?://[^\s"\'<>]+', txt)
        return self._kw_norm(m.group(0)) if m else ''
    def _kw_norm(self, u):
        if not u or not isinstance(u, str):
            return ''
        u = u.strip().strip('"\'')
        if not u.startswith('http'):
            return ''
        u = u.replace('http:', 'https:')
        if re.search(r'588957081\.mp3|M5000004Gmy54cGDqK', u, re.I):
            return ''
        if re.search(r'kuwo\.cn/(download|app/download)', u, re.I):
            return ''
        return u


    def _netease_lyric(self, song):
        sid = str(song.get('neteaseId') or song.get('songId') or '')
        sid = re.sub(r'\D', '', sid.replace('ne_', ''))
        if not sid:
            return {'lyric': '', 'trans': ''}
        hdr = {'User-Agent': UA, 'Referer': 'https://music.163.com/', 'Accept': 'application/json, text/plain, */*'}
        urls = [
            'https://music.163.com/api/song/lyric?os=pc&id=' + sid + '&lv=-1&kv=-1&tv=-1',
            'https://music.163.com/api/song/lyric?id=' + sid + '&lv=-1&kv=-1&tv=-1',
            'https://music.163.com/api/song/lyric/v1?id=' + sid + '&lv=-1&kv=-1&tv=-1'
        ]
        def parse_ne(txt):
            if not txt:
                return None
            d = _parse_kw_body(txt)
            if not d:
                return None
            lyric = (d.get('lrc') or {}).get('lyric') if isinstance(d.get('lrc'), dict) else None
            if not lyric:
                lyric = d.get('lyric') or ''
            trans = (d.get('tlyric') or {}).get('lyric') if isinstance(d.get('tlyric'), dict) else None
            if not trans:
                trans = d.get('tlyric') or ''
            if not isinstance(lyric, str):
                lyric = ''
            if not isinstance(trans, str):
                trans = ''
            if not lyric.strip() and not trans.strip():
                return None
            return {'lyric': lyric, 'trans': trans}
        def try_one(i):
            if i >= len(urls):
                return {'lyric': '', 'trans': ''}
            try:
                resp = _req(urls[i], {'headers': hdr, 'timeout': 12000, 'redirect': 1})
                txt = self._text(resp)
            except Exception:
                return try_one(i + 1)
            got = parse_ne(txt)
            if got:
                return got
            return try_one(i + 1)
        return try_one(0)


    def _qq_lyric(self, song):
        """QQ 歌词：官方明文接口（c.y.qq.com classic），行级 LRC。
        拿不到就返回空，由 _lyric_of 走跨平台借词（酷狗/网易云），不再维护 QRC 逐字解密链。"""
        sid = str(song.get('songmid') or song.get('media_mid') or song.get('strMediaMid') or '')
        if not sid:
            return {'lyric': '', 'trans': ''}
        tail = ('&g_tk=5381&loginUin=0&hostUin=0&format=json&inCharset=utf8&outCharset=utf-8'
                '&notice=0&platform=yqq.json&needNewCode=0&nobase64=1')
        hdr = {'User-Agent': UA, 'Referer': 'https://y.qq.com/',
               'Accept': 'application/json, text/plain, */*'}
        urls = [
            'https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg?songmid=' + quote(sid) + tail,
            'https://i.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg?songmid=' + quote(sid) + tail,
        ]

        def _dec(v):
            v = str(v or '')
            if v and '[' not in v and '<' not in v:
                try:
                    v = _b64d(v) or v
                except Exception:
                    pass
            return v

        for url in urls:
            try:
                txt = self._text(_req(url, {'headers': hdr, 'timeout': 8000, 'redirect': 1}))
            except Exception:
                continue
            if not txt:
                continue
            d = _jsonp_safe(txt) or {}
            lyric = _dec(d.get('lyric') or d.get('lyrics') or d.get('songlyric') or '')
            trans = _dec(d.get('trans') or d.get('translyric') or d.get('tlyric') or '')
            if not lyric and re.search(r'\[\d{1,3}:\d{2}', str(txt)):
                lyric = str(txt)
            if len(re.sub(r'\s+', '', lyric)) < 4:
                continue
            return {'lyric': lyric, 'trans': trans or '', 'worded': lyric.find('<') >= 0}
        return {'lyric': '', 'trans': ''}

    # ==================== 网易云目录（对齐 yingyin-tv-music-netease v2.3.0 的分类/筛选） ====================
    NE_ARTIST_CATS = ((1001, '华语男'), (1002, '华语女'), (1003, '华语组合'),
                      (2001, '欧美男'), (2002, '欧美女'), (2003, '欧美组合'),
                      (6001, '日本男'), (6002, '日本女'), (6003, '日本组合'),
                      (7001, '韩国男'), (7002, '韩国女'), (7003, '韩国组合'),
                      (4001, '其他男'), (4002, '其他女'), (4003, '其他组合'))
    NE_NEW_AREAS = (('0', '全部'), ('7', '华语'), ('96', '欧美'), ('8', '日本'), ('16', '韩国'))
    NE_TAGS_FALLBACK = ('综艺', '流行', '怀旧', '清晨', '华语', '影视原声', '摇滚', '夜晚', '清新', '欧美',
                        'ACG', '民谣', '学习', '浪漫', '日语', '电子', '韩语', '粤语', '伤感', '治愈',
                        '说唱', '轻音乐', '古风', '爵士', '90后', '网络歌曲', '运动', '经典', '安静', '钢琴')
    NE_SECTIONS = (('daily', '每日推荐'), ('daily30', 'Daily30'), ('brush', '刷歌'),
                   ('playlists', '精选歌单'), ('ranks', '热门榜单'), ('new', '新歌首发'),
                   ('albums', '新碟上架'), ('singers', '热门歌手'), ('dj', '精选电台'),
                   ('styles', '曲风漫游'))

    def _ne_api(self, path, params=None):
        q = urlencode([(k, v) for k, v in (params or {}).items() if v not in (None, '')])
        url = 'https://music.163.com' + path + (('?' + q) if q else '')
        return self._json(self._get(url, timeout=self.SRC_TIMEOUT,
                                    referer='https://music.163.com/')) or {}

    def _ne_cached(self, key, ttl, loader):
        now = time.time()
        hit = Spider._ne_cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
        try:
            v = loader()
        except Exception:
            v = None
        if v:
            Spider._ne_cache[key] = (now + ttl, v)
        return v or []

    def _ne_norm_song(self, raw):
        """网易云歌曲（新旧两种返回结构）→ 本脚本统一 item"""
        if not isinstance(raw, dict):
            return None
        if isinstance(raw.get('mainSong'), dict):      # 电台节目包了一层 mainSong
            raw = raw['mainSong']
        sid = str(raw.get('id') or '').strip()
        title = str(raw.get('name') or '').strip()
        if not sid or not title:
            return None
        ar = raw.get('ar') or raw.get('artists') or []
        if not ar and isinstance(raw.get('artist'), dict):
            ar = [raw['artist']]
        names = []
        for a in ar:
            nm = str(a.get('name') or '').strip() if isinstance(a, dict) else ''
            if nm and nm not in names:          # 不能走 _clean_artists：它按空白切，会把英文歌手名拆开
                names.append(nm)
        artist = ' / '.join(names)
        al = raw.get('al') or raw.get('album') or {}
        if not isinstance(al, dict):
            al = {}
        try:
            iv = int(int(raw.get('dt') or raw.get('duration') or 0) // 1000)
        except Exception:
            iv = 0
        cover = _https(str(raw.get('picUrl') or al.get('picUrl') or ''))
        return {'p': 'ne', 'songId': sid, 'aux': '', 'title': title, 'artist': artist,
                'album': str(al.get('name') or ''), 'albumId': str(al.get('id') or ''),
                'cover': cover, 'interval': iv,
                'duration': ('%d:%02d' % (iv // 60, iv % 60)) if iv else ''}

    def _ne_norm_many(self, rows):
        out, seen = [], set()
        for x in (rows or []):
            it = self._ne_norm_song(x)
            if it and it['songId'] not in seen:
                seen.add(it['songId'])
                out.append(it)
        return out

    def _ne_tags(self):
        hit = Spider._ne_cache.get('ne:tags')
        if hit and hit[0] > time.time():
            return hit[1]
        d = self._ne_api('/api/playlist/catalogue')
        names = []
        for x in (d.get('sub') or []):
            nm = str(x.get('name') or '').strip() if isinstance(x, dict) else ''
            if nm and nm not in names:
                names.append(nm)
        if not names:
            names = list(self.NE_TAGS_FALLBACK)
        tags = ['全部'] + [n for n in names if n != '全部']
        Spider._ne_cache['ne:tags'] = (time.time() + 21600, tags)
        return tags

    def _ne_chart_list(self):
        """网易云全部榜单（/api/toplist/detail），缓存 6 小时"""
        def load():
            d = self._ne_api('/api/toplist/detail')
            out = []
            for x in (d.get('list') or []):
                if not isinstance(x, dict) or not x.get('id') or not x.get('name'):
                    continue
                out.append({'id': str(x['id']), 'name': str(x['name']),
                            'cover': _https(str(x.get('coverImgUrl') or '')),
                            'note': str(x.get('updateFrequency') or '')})
            return out
        return self._ne_cached('ne:charts', 21600, load)

    def _ne_xcard(self, kind, cid, title, cover, note='', extra=None):
        payload = {'k': kind, 'i': str(cid), 't': str(title or ''), 'c': str(cover or '')}
        if extra:
            payload.update(extra)
        return {
            'vod_id': 'ne2:' + self._enc(payload),
            'vod_name': str(title or '未命名'),
            'vod_pic': _https(str(cover or '')),
            'vod_remarks': str(note or ''),
            'vod_actor': '',
            'vod_content': '',
            'vod_lang': '网易云',
            'style': {'type': 'rect'},
        }

    def _ne_daily_items(self, section, page):
        """每日推荐 / Daily30 / 刷歌：免登录公开榜单按日期做种子抽 2 张拼 30 首（JS 版同思路）"""
        day = time.strftime('%Y-%m-%d')
        ck = 'ne:daily:%s:%s:%s' % (section, page, day)
        hit = Spider._ne_cache.get(ck)
        if hit and hit[0] > time.time():
            return hit[1]
        charts = self._ne_chart_list()
        if not charts:
            return []
        seed = '%s:%s:%s' % (day, section, page)
        rng = random.Random(hashlib.md5(seed.encode('utf-8')).hexdigest())
        picks = rng.sample(charts, min(2, len(charts)))
        songs, seen = [], set()
        for c in picks:
            try:
                rows = self._ne_bang(c['id'], 1)
            except Exception:
                rows = []
            for it in rows:
                k = (it.get('p'), it.get('songId'))
                if it.get('songId') and k not in seen:
                    seen.add(k)
                    songs.append(it)
        rng2 = random.Random(hashlib.md5(('%s:ne:%s' % (day, seed)).encode('utf-8')).hexdigest())
        rng2.shuffle(songs)
        songs = songs[:self.PER_PAGE]
        if songs:
            Spider._ne_cache[ck] = (time.time() + 21600, songs)
        return songs

    def _ne_section(self, section, pg, extend):
        page = max(1, int(pg or 1))
        extend = extend if isinstance(extend, dict) else {}
        if section in ('daily', 'daily30', 'brush'):
            if page > 1 and section != 'brush':
                return self._page_of([], page, False)
            songs = self._ne_daily_items(section, page)
            cards = []
            if songs:
                label = {'daily': '今日推荐 · 一起听', 'daily30': 'Daily30 · 一起听',
                         'brush': '刷歌 · 本批一起听'}[section]
                cards.append(self._ne_xcard('dailyset', '%s:%s' % (section, page), label,
                                            songs[0].get('cover') or '',
                                            '%d 首 · 连续播放' % len(songs),
                                            extra={'sec': section, 'pg': page}))
            cards.extend(self._card(i) for i in songs)
            return self._page_of(cards, page, section == 'brush' and len(songs) >= self.PER_PAGE)
        if section == 'playlists':
            tag = str(extend.get('tag') or '').strip() or '全部'
            d = self._ne_api('/api/playlist/list', {'cat': tag, 'order': 'hot',
                                                    'offset': (page - 1) * self.PER_PAGE,
                                                    'limit': self.PER_PAGE, 'total': 'true'})
            rows = d.get('playlists') or []
            cards = []
            for x in rows:
                if not isinstance(x, dict):
                    continue
                creator = (x.get('creator') or {}).get('nickname') or '网易云歌单'
                note = '%s · %s首' % (creator, x.get('trackCount') or '')
                cards.append(self._ne_xcard('playlist', x.get('id'), x.get('name'),
                                            x.get('coverImgUrl'), note[:30]))
            more = bool(d.get('more')) or len(rows) >= self.PER_PAGE
            return self._page_of(cards, page, more)
        if section == 'ranks':
            charts = self._ne_chart_list()
            chunk = charts[(page - 1) * self.PER_PAGE: page * self.PER_PAGE]
            cards = [self._ne_xcard('rank', c['id'], c['name'], c['cover'], c['note']) for c in chunk]
            return self._page_of(cards, page, page * self.PER_PAGE < len(charts))
        if section == 'new':
            area = str(extend.get('newArea') or '0')
            songs = self._ne_cached('ne:new:' + area, 21600, lambda: self._ne_norm_many(
                self._ne_api('/api/v1/discovery/new/songs', {'areaId': area, 'total': 'true'}).get('data')))
            chunk = songs[(page - 1) * self.PER_PAGE: page * self.PER_PAGE]
            return self._page_of([self._card(i) for i in chunk], page,
                                 page * self.PER_PAGE < len(songs))
        if section == 'albums':
            d = self._ne_api('/api/album/new', {'limit': self.PER_PAGE,
                                                'offset': (page - 1) * self.PER_PAGE, 'area': 'ALL'})
            rows = d.get('albums') or []
            cards = []
            for x in rows:
                if not isinstance(x, dict):
                    continue
                cards.append(self._ne_xcard('album', x.get('id'), x.get('name'), x.get('picUrl'),
                                            (x.get('artist') or {}).get('name') or ''))
            total = int(d.get('total') or 0)
            more = (page * self.PER_PAGE < total) if total else len(rows) >= self.PER_PAGE
            return self._page_of(cards, page, more)
        if section == 'singers':
            cat = str(extend.get('artistCat') or '1001')
            d = self._ne_api('/api/artist/list', {'categoryCode': cat, 'initial': -1,
                                                  'offset': (page - 1) * self.PER_PAGE,
                                                  'limit': self.PER_PAGE})
            rows = d.get('artists') or []
            cards = []
            for x in rows:
                if not isinstance(x, dict):
                    continue
                note = ('%s 首歌曲' % x.get('musicSize')) if x.get('musicSize') else '网易云歌手'
                cards.append(self._ne_xcard('singer', x.get('id'), x.get('name'),
                                            x.get('picUrl') or x.get('img1v1Url'), note))
            more = bool(d.get('more')) or len(rows) >= self.PER_PAGE
            return self._page_of(cards, page, more)
        if section == 'dj':
            def load():
                d = self._ne_api('/api/djradio/recommend/v1')
                cards = []
                for x in (d.get('djRadios') or []):
                    if not isinstance(x, dict):
                        continue
                    dj = (x.get('dj') or {}).get('nickname') or '网易云电台'
                    cards.append(self._ne_xcard('dj', x.get('id'), x.get('name'), x.get('picUrl'),
                                                'DJ · ' + dj))
                return cards
            items = self._ne_cached('ne:dj', 21600, load)
            chunk = items[(page - 1) * self.PER_PAGE: page * self.PER_PAGE]
            return self._page_of(chunk, page, page * self.PER_PAGE < len(items))
        if section == 'styles':
            def load():
                d = self._ne_api('/api/tag/list/get')
                out, seen = [], set()

                def walk(rows, depth):
                    if depth > 2:
                        return
                    for x in (rows or []):
                        if not isinstance(x, dict):
                            continue
                        tid, nm = x.get('tagId'), str(x.get('tagName') or '').strip()
                        if tid and nm and str(tid) not in seen:
                            seen.add(str(tid))
                            out.append(self._ne_xcard('style', tid, nm, x.get('picUrl'), '曲风漫游'))
                        walk(x.get('childrenTags'), depth + 1)
                walk(d.get('data'), 0)
                return out
            items = self._ne_cached('ne:styles', 21600, load)
            chunk = items[(page - 1) * self.PER_PAGE: page * self.PER_PAGE]
            return self._page_of(chunk, page, page * self.PER_PAGE < len(items))
        raise RuntimeError('网易云分区 %s 不存在' % section)

    def _ne_home_classes(self):
        classes = [{'type_id': 'ne@' + s, 'type_name': nm} for s, nm in self.NE_SECTIONS]
        filters = {
            'ne@playlists': [{'key': 'tag', 'name': '歌单分类',
                              'value': [{'n': t, 'v': '' if t == '全部' else t} for t in self._ne_tags()]}],
            'ne@new': [{'key': 'newArea', 'name': '新歌地区',
                        'value': [{'n': n, 'v': v} for v, n in self.NE_NEW_AREAS]}],
            'ne@singers': [{'key': 'artistCat', 'name': '歌手分类',
                            'value': [{'n': n, 'v': str(v)} for v, n in self.NE_ARTIST_CATS]}],
        }
        return classes, filters

    def _ne_coll_detail(self, vid):
        pd = self._dec(vid, 'ne2:')
        if not pd:
            raise RuntimeError('无效的网易云合集 ID')
        kind = str(pd.get('k') or '')
        cid = str(pd.get('i') or '')
        title = str(pd.get('t') or '网易云合集')
        cover = str(pd.get('c') or '')
        cap = int(SETTINGS.get('coll_max') or 100)
        if kind in ('playlist', 'rank'):
            items = self._ne_bang(cid, 1)
        elif kind == 'album':
            d = self._ne_api('/api/v1/album/' + quote(cid))
            items = self._ne_norm_many(d.get('songs'))
            al = d.get('album') or {}
            title = str(al.get('name') or title)
            cover = str(al.get('picUrl') or cover)
        elif kind == 'singer':
            d = self._ne_api('/api/artist/' + quote(cid))
            items = self._ne_norm_many(d.get('hotSongs'))
            title = str((d.get('artist') or {}).get('name') or title)
        elif kind == 'dj':
            d = self._ne_api('/api/dj/program/byradio', {'radioId': cid, 'offset': 0,
                                                        'limit': cap, 'asc': 'false'})
            items = self._ne_norm_many(d.get('programs'))
        elif kind == 'style':
            d = self._ne_api('/api/style-tag/home/song', {'tagId': cid, 'size': cap,
                                                         'cursor': 0, 'sort': 0})
            items = self._ne_norm_many((d.get('data') or {}).get('songs'))
        elif kind == 'dailyset':
            items = self._ne_daily_items(str(pd.get('sec') or 'daily'), int(pd.get('pg') or 1))
        else:
            raise RuntimeError('未知的网易云合集类型：%s' % kind)
        eps, seen = [], set()
        for it in items:
            sid = str(it.get('songId') or '')
            if not sid or sid in seen:
                continue
            seen.add(sid)
            name_ep = '%03d. %s - %s' % (len(eps) + 1, it.get('title') or '未知歌曲', it.get('artist') or '')
            name_ep = re.sub(r'[$#\r\n]', ' ', name_ep)[:80]
            eps.append(name_ep + '$q16p:' + self._enc({
                'p': 'ne', 'q': '320k', 'i': sid, 'a': it.get('aux') or '',
                't': it.get('title') or '', 'r': it.get('artist') or '',
                'd': it.get('interval') or 0, 'c': it.get('cover') or '',
                'al': it.get('album') or '', 'ai': it.get('albumId') or '',
            }))
            if len(eps) >= cap:
                break
        if not eps:
            raise RuntimeError('该网易云合集没有可用歌曲')
        return {
            'vod_id': vid, 'vod_name': title, 'vod_pic': _https(cover),
            'vod_remarks': '%d首' % len(eps), 'vod_actor': '',
            'vod_content': '网易云合集 · 共 %d 首，点单集播放或用壳的「播放全部」连播' % len(eps),
            'vod_play_from': '网易云·合集', 'vod_play_url': '#'.join(eps),
        }

    # ==================== FongMi 入口层 ====================
    PIC_SIZE = SETTINGS['pic_size']
    PER_PAGE = SETTINGS['per_page']
    PLAYLIST_PAGES = max(1, int(SETTINGS['playlist_pages']))
    HOME_LISTS = SETTINGS['home_lists']
    SEARCH_PLATS = SETTINGS['search_plats']
    PLAT_NAMES = {'ne': '网易云', 'qq': 'QQ音乐', 'kw': '酷我', 'kg': '酷狗',
                  'mg': '咪咕'}
    SRC_TIMEOUT = SETTINGS['source_timeout']
    KG_DEFAULT_LEVEL = 'exhigh'
    # (平台, 档位, 线路名)：档位名同星海 MUSIC_QUALITIES；星海挂了会按原脚本逻辑退回 320K/无损
    LINE_DEFS = (
        ('kw', 'flac', '酷我 无损 FLAC'),
        ('kw', '320k', '酷我 320K'),
        ('kg', 'hires', '酷狗 Hi-Res'),
        ('kg', 'flac', '酷狗 无损 FLAC'),
        ('kg', '320k', '酷狗 320K'),
        ('kg', '128k', '酷狗 128K'),
        ('ne', 'hires', '网易云 Hi-Res'),
        ('ne', 'flac', '网易云 无损 FLAC'),
        ('ne', '320k', '网易云 320K'),
        ('ne', '128k', '网易云 128K'),
        # QQ 走星海需认证（实测 403 仅认证用户），母带/Hi-Res 档没有稳定源，不挂空线路
        ('qq', 'flac', 'QQ 无损 FLAC'),
        ('qq', '320k', 'QQ 320K'),
        ('qq', '128k', 'QQ 128K'),
        ('mg', 'flac', '咪咕 无损'),
        ('mg', '320k', '咪咕 320K'),
    )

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

    def _search_one(self, pf, kw, page):
        if pf == 'kg':
            return self._search_kg(kw, page)
        if pf == 'ne':
            rows = self._search_ne(kw, page)
            self._ne_fill_covers(rows)
            return rows
        if pf == 'qq':
            return self._search_qq(kw, page)
        if pf == 'mg':
            return self._search_mg(kw, page)
        return self._search_kw(kw, page)

    def _fetch_plat(self, pf, kw, page, out):
        cached = Spider._search_cache.get((pf, kw, page))
        if cached and cached[1] > time.time():
            out[pf] = cached[0]
            return
        try:
            rows = self._search_one(pf, kw, page)
        except Exception as e:
            out[pf] = e
            return
        Spider._search_cache[(pf, kw, page)] = (rows, time.time() + SETTINGS['cache_ttl'])
        out[pf] = rows

    def _search_all(self, kw, page, rank=True):
        out = {}
        ths = []
        for pf in self.SEARCH_PLATS:
            th = threading.Thread(target=self._fetch_plat, args=(pf, kw, page, out))
            th.setDaemon(True)
            th.start()
            ths.append(th)
        deadline = time.time() + SETTINGS['total_timeout'] / 1000.0
        for th in ths:
            th.join(max(0.05, deadline - time.time()))
        items, seen, full, errs = [], {}, False, []
        for pf in self.SEARCH_PLATS:
            got = out.get(pf)
            if got is None:
                errs.append('%s(超时)' % self.PLAT_NAMES.get(pf, pf))
                continue
            if isinstance(got, Exception):
                errs.append('%s(%s)' % (self.PLAT_NAMES.get(pf, pf), str(got)[:32]))
                continue
            if len(got) >= 20:
                full = True
            for it in got:
                key = _norm(it.get('title')) + '|' + _norm(it.get('artist'))
                if key in seen:
                    # 同一首在别的平台有封面就补上（同曲同歌手，不是造假线路）
                    kept = items[seen[key]]
                    if not kept.get('cover') and it.get('cover'):
                        kept['cover'] = it['cover']
                    continue
                seen[key] = len(items)
                it['p'] = pf
                items.append(it)
        if not items and errs:
            raise RuntimeError('搜索失败：' + '；'.join(errs))
        if rank:
            items = _rel_filter_rank(items, kw)
        return items, full

    def _mg_bang(self, rank_id, page):
        """咪咕榜单：rank-info 接口，resId 即 contentId（星海取链已验证）"""
        ck = ('mg', str(rank_id), page)
        hit = Spider._bang_cache.get(ck)
        if not hit or hit[1] < time.time():
            d = self._json(self._get(
                'https://app.c.nf.migu.cn/bmw/rank/rank-info/v1.0?rankId=%s&pageNo=%d&pageSize=%d'
                % (quote(str(rank_id)), page, self.PER_PAGE),
                timeout=self.SRC_TIMEOUT, referer='https://m.music.migu.cn/')) or {}
            rows = ((d.get('data') or {}).get('contents')) or []
            items = []
            for it in rows:
                cid = str(it.get('resId') or '').strip()
                if not cid:
                    continue
                sd = it.get('songData')
                if isinstance(sd, str):
                    try:
                        sd = json.loads(sd)
                    except Exception:
                        sd = {}
                sd = sd if isinstance(sd, dict) else {}
                iv = int(sd.get('duration') or 0) // 1000
                items.append({
                    'p': 'mg', 'songId': cid, 'aux': '',   # 榜单不带 lrcUrl，歌词走跨平台借词
                    'title': it.get('txt') or sd.get('songName') or '',
                    'artist': _clean_artists(str(it.get('txt2') or '')),
                    'album': sd.get('album') or '', 'albumId': str(sd.get('albumId') or ''),
                    'cover': _https(str(it.get('img') or '')),
                    'interval': iv, 'duration': '%d:%02d' % (iv // 60, iv % 60) if iv else '',
                })
            if not items:
                raise RuntimeError('咪咕榜单 %s 无可用曲目' % rank_id)
            Spider._bang_cache[ck] = (items, time.time() + SETTINGS['cache_ttl'])
            hit = Spider._bang_cache[ck]
        return hit[0]

    def _bang_items(self, kind, bid, pg):
        page = max(1, int(pg or 1))
        if kind == 'kw':
            return self._kw_bang(bid, page), True
        if kind == 'ne':
            return self._ne_bang(bid, page), True
        if kind == 'qq':
            return self._qq_bang(bid, page), True
        if kind == 'mg':
            return self._mg_bang(bid, page), True
        items, total = self._kg_bang(bid, page)
        return items, bool(total and page * self.PER_PAGE < total)   # 酷狗榜带 total，末页不再多给一页

    def _kw_bang(self, bang_id, page):
        url = ('https://wapi.kuwo.cn/api/www/bang/bang/musicList?bangId=%s&pn=%d&rn=%d&httpsStatus=1'
               % (quote(str(bang_id)), page, self.PER_PAGE))
        d = _jsonp_safe(self._text(self._get(url, timeout=self.SRC_TIMEOUT,
                                            referer='https://www.kuwo.cn/'))) or {}
        rows = ((d.get('data') or {}).get('musicList')) or []
        out = []
        for it in rows:
            rid = str(it.get('rid') or '').strip()
            if not rid:
                continue
            iv = int(it.get('duration') or 0)
            out.append({
                'p': 'kw', 'songId': rid, 'aux': '',
                'title': it.get('name') or '', 'artist': _clean_artists(it.get('artist') or ''),
                'album': it.get('album') or '', 'albumId': str(it.get('albumid') or ''),
                'cover': it.get('pic') or it.get('albumpic') or '',
                'interval': iv, 'duration': '%d:%02d' % (iv // 60, iv % 60) if iv else '',
            })
        return out

    def _ne_bang(self, pid, page):
        ck = ('ne', str(pid))
        hit = Spider._bang_cache.get(ck)
        if not hit or hit[1] < time.time():
            # 旧接口偶发空 tracks（限流/风控），再试一次 v6 接口
            rows = []
            for _api in ('https://music.163.com/api/playlist/detail?id=' + str(pid),
                         'https://music.163.com/api/v6/playlist/detail?id=' + str(pid) + '&n=1000'):
                d = _jsonp_safe(self._text(self._get(
                    _api, timeout=self.SRC_TIMEOUT, referer='https://music.163.com/'))) or {}
                rows = (((d.get('result') or {}).get('tracks')) or
                        ((d.get('playlist') or {}).get('tracks')) or [])
                if rows:
                    break
            items = []
            for it in rows:
                if it.get('fee') == 4:          # 仅「购买专辑」档无直链，不入列；VIP/试听走星海后端可播
                    continue
                sid = str(it.get('id') or '')
                if not sid:
                    continue
                iv = int((it.get('duration') or 0) // 1000)
                al = it.get('album') or {}
                items.append({
                    'p': 'ne', 'songId': sid, 'aux': '',
                    'title': it.get('name') or '',
                    'artist': ' / '.join(dict.fromkeys(
                        str(a.get('name') or '').strip() for a in (it.get('artists') or [])
                        if isinstance(a, dict) and str(a.get('name') or '').strip())),
                    'album': al.get('name') or '', 'albumId': str(al.get('id') or ''),
                    'cover': str(al.get('picUrl') or '').replace('http:', 'https:'),
                    'interval': iv, 'duration': '%d:%02d' % (iv // 60, iv % 60) if iv else '',
                })
            if not items:
                raise RuntimeError('网易云榜单 %s 无可用曲目' % pid)
            Spider._bang_cache[ck] = (items, time.time() + SETTINGS['cache_ttl'])
            hit = Spider._bang_cache[ck]
        return hit[0]

    def _qq_bang(self, top_id, page):
        body = {'comm': {'ct': 24, 'cv': 0},
                'req_1': {'module': 'musicToplist.ToplistInfoServer', 'method': 'GetDetail',
                          'param': {'topId': int(top_id), 'offset': (page - 1) * self.PER_PAGE,
                                    'num': self.PER_PAGE}}}
        hdr = {'User-Agent': UA, 'Referer': 'https://y.qq.com/',
               'Content-Type': 'application/json'}
        resp = _req('https://u.y.qq.com/cgi-bin/musicu.fcg',
                            {'headers': hdr, 'timeout': self.SRC_TIMEOUT, 'redirect': 1,
                             'method': 'POST', 'postType': 'json', 'data': body})
        d = _jsonp_safe(self._text(resp)) or {}
        rows = (((d.get('req_1') or {}).get('data') or {}).get('songInfoList')) or []
        out = []
        for it in rows:
            mid = str(it.get('mid') or '')
            if not mid:
                continue
            iv = int(it.get('interval') or 0)
            al = it.get('album') or {}
            am = str(al.get('mid') or '')
            out.append({
                'p': 'qq', 'songId': mid, 'aux': '',
                'title': it.get('name') or '',
                'artist': _clean_artists(' / '.join(x.get('name') or ''
                                                    for x in (it.get('singer') or []))),
                'album': al.get('name') or '', 'albumId': am,
                'cover': ('https://y.qq.com/music/photo_new/T002R300x300M000%s.jpg' % am) if am else '',
                'interval': iv, 'duration': '%d:%02d' % (iv // 60, iv % 60) if iv else '',
            })
        return out

    def _kg_bang(self, rank_id, page):
        url = ('https://mobiles.kugou.com/api/v3/rank/song?rankid=%s&page=%d&pagesize=%d'
               % (quote(str(rank_id)), page, self.PER_PAGE))
        d = self._json(self._get(url, timeout=self.SRC_TIMEOUT, referer='https://www.kugou.com/')) or {}
        rows = ((d.get('data') or {}).get('info')) or []
        out = []
        for it in rows:
            h = str(it.get('hash') or '').upper().strip()
            if not h:
                continue
            fn = str(it.get('filename') or '')
            head, _, tail = fn.partition(' - ')
            title = str(it.get('songname') or '').strip() or (tail.strip() if tail else fn.strip())
            if not title:
                continue
            names = [str(a.get('author_name') or '').strip() for a in (it.get('authors') or [])
                     if isinstance(a, dict)]
            artist = _clean_artists(' / '.join(n for n in names if n)) or _clean_artists(head)
            dur = int(it.get('duration') or 0)
            aid = str(it.get('album_id') or '')
            pic = _https(str(it.get('album_sizable_cover') or '').replace('{size}', str(self.PIC_SIZE)))
            if not pic:
                pic = self._kg_cover(aid)
            out.append({
                'p': 'kg', 'songId': h, 'aux': str(it.get('filesize') or ''),
                'title': title, 'artist': artist,
                'album': '', 'albumId': aid,
                'cover': pic, 'interval': dur,
                'duration': '%d:%02d' % (dur // 60, dur % 60) if dur else '',
            })
        return out, int((d.get('data') or {}).get('total') or 0)

    def _page_of(self, items, pg, more=False):
        # 榜单按 pn、搜索按 page 取，拿回来的已经是「第 pg 页」；
        # 再交给基类 page() 会从第 (pg-1)*30 条切起，第 2 页直接被切空，故这里只补分页四格。
        page = max(1, int(pg or 1))
        items = list(items or [])
        full = more and len(items) >= 1   # more 由调用方给出「站点这一页没到底」
        return {'list': items[:self.PER_PAGE], 'page': page,
                'pagecount': page + 1 if full else page,
                'limit': self.PER_PAGE, 'total': len(items)}

    def _card(self, it):
        return {
            'vod_id': 'q16:' + self._enc({
                'p': it.get('p'), 'i': it.get('songId'), 'a': it.get('aux'),
                't': it.get('title'), 'r': it.get('artist'), 'al': it.get('album'),
                'c': it.get('cover'), 'd': it.get('interval') or 0, 'ai': it.get('albumId') or '',
            }),
            'vod_name': it.get('title') or '未知歌曲',
            'vod_pic': it.get('cover') or '',
            'vod_remarks': it.get('duration') or '',
            'vod_actor': it.get('artist') or '',
            'vod_content': ' / '.join(x for x in [it.get('artist'), it.get('album')] if x),
            'vod_lang': self.PLAT_NAMES.get(it.get('p'), ''),
            'style': {'type': 'list'},
        }


    def _type_id(self, kind, bid):
        return kind + str(bid)

    def _plat_default_bid(self, kind):
        for nm, kd, bd in self.HOME_LISTS:
            if kd == kind:
                return str(bd)
        return ''

    def _plat_filter_name(self, kind, name):
        prefix = {'kw': '酷我', 'qq': 'QQ', 'kg': '酷狗', 'ne': '网易云',
                  'mg': '咪咕'}.get(kind, '')
        return name[len(prefix):] if prefix and name.startswith(prefix) else name

    def homeContent(self, filter=None):
        # 网易云：JS 版同款分区 + 每分区自己的筛选（歌单分类 / 新歌地区 / 歌手分类）
        classes, filters = self._ne_home_classes()
        # 其余平台仍是一个大类 + 「榜单」筛选（点筛选换榜单，列表即榜单歌曲）
        for plat, plat_name in (('kw', '酷我音乐'), ('qq', 'QQ音乐'), ('kg', '酷狗音乐'),
                                ('mg', '咪咕音乐')):
            classes.append({'type_id': plat, 'type_name': plat_name})
            values = [{'n': self._plat_filter_name(plat, nm), 'v': str(bd)}
                      for nm, kd, bd in self.HOME_LISTS if kd == plat]
            if values:
                filters[plat] = [{'key': 'bang', 'name': '榜单', 'value': values}]
        # 旧版「ne = 网易云榜单歌曲」入口保留路由与筛选，壳里缓存的旧分类仍能打开
        values = [{'n': self._plat_filter_name('ne', nm), 'v': str(bd)}
                  for nm, kd, bd in self.HOME_LISTS if kd == 'ne']
        if values:
            filters['ne'] = [{'key': 'bang', 'name': '榜单', 'value': values}]
        return {'class': classes, 'filters': filters}

    def homeVideoContent(self, *a, **kw):
        # 首页不放推荐内容，只留分类和搜索
        return {'list': []}

    def categoryContent(self, tid='', pg='1', filter=False, extend=None):
        tid = str(tid or '').strip()
        if not isinstance(extend, dict):
            try:
                extend = json.loads(extend) if isinstance(extend, str) and extend.strip() else {}
            except Exception:
                extend = {}
        extend = extend or {}
        if tid.startswith('ne@'):
            return self._ne_section(tid[3:], pg, extend)
        if tid[:2] in ('kw', 'ne', 'qq', 'kg', 'mg') and len(tid) > 2:
            kind, bid = tid[:2], tid[2:]          # 兼容旧版 kind+bid 形式
        else:
            kind = tid if tid in ('kw', 'ne', 'qq', 'kg', 'mg') else (
                self.HOME_LISTS[0][1] if self.HOME_LISTS else 'kw')
            bid = str(extend.get('bang') or '').strip()
            if not bid:
                bid = self._plat_default_bid(kind)
        if kind not in ('kw', 'ne', 'qq', 'kg', 'mg') or not bid:
            raise RuntimeError('分类 %s 不存在' % tid)
        items, more = self._bang_items(kind, bid, pg)
        cards = [self._card(i) for i in items]
        if max(1, int(pg or 1)) <= 1:
            # 榜单第一页置顶「播放全部」合集卡，进详情即整榜连播；
            # 封面取榜单第一首的封面（v4 的空封面观感差，且已证实非没数据的原因）
            name = '播放全部'
            for nm, kd, bd in self.HOME_LISTS:
                if kd == kind and str(bd) == str(bid):
                    name = nm
                    break
            cover = ''
            for i in items:
                if i.get('cover'):
                    cover = i['cover']
                    break
            cards.insert(0, {
                'vod_id': 'q16a:' + self._enc({'kind': kind, 'bid': str(bid),
                                               't': '▶ 播放全部·%s' % name}),
                'vod_name': '▶ 播放全部·%s' % name,
                'vod_pic': cover,
                'vod_remarks': '合集',
                'vod_actor': '整榜连播',
                'vod_content': '点进详情即可从头连播整张榜单',
                'vod_lang': '合集',
                'style': {'type': 'list'},
            })
        return self._page_of(cards, pg, more)

    def searchContent(self, key='', quick=False, pg='1'):
        keyword = str(key or '').strip()
        if keyword and re.search(r'%[0-9A-Fa-f]{2}', keyword):
            keyword = unquote(keyword)
        if not keyword:
            return self._page_of([], pg, False)
        items, more = self._search_all(keyword, pg)
        return self._page_of([self._card(i) for i in items], pg, more)

    def _playlist_detail(self, payload):
        """「播放全部」合集：整张榜单铺成一集一集，进详情即可连播"""
        kind = str(payload.get('kind') or '')
        bid = str(payload.get('bid') or '')
        if kind not in ('kw', 'ne', 'qq', 'kg', 'mg') or not bid:
            raise RuntimeError('合集参数无效')
        items = []
        for pg in range(1, self.PLAYLIST_PAGES + 1):
            try:
                got, _more = self._bang_items(kind, bid, pg)
            except Exception:
                break
            if not got:
                break
            items.extend(got)
        eps = []
        seen = set()
        for it in items:
            sid = str(it.get('songId') or '')
            p = it.get('p')
            if not sid or p not in ('kw', 'ne', 'qq', 'kg', 'mg') or (p, sid) in seen:
                continue
            seen.add((p, sid))
            q = {'kw': '320k', 'kg': 'exhigh', 'ne': '320k', 'qq': '320k',
                 'mg': '320k'}.get(p)
            name_ep = '%03d. %s - %s' % (len(eps) + 1,
                                         it.get('title') or '未知歌曲',
                                         it.get('artist') or '')
            name_ep = re.sub(r'[$#\r\n]', ' ', name_ep)[:80]
            eps.append(name_ep + '$q16p:' + self._enc({
                'p': p, 'q': q, 'i': sid, 'a': it.get('aux') or '',
                't': it.get('title') or '', 'r': it.get('artist') or '',
                'd': it.get('interval') or 0, 'c': it.get('cover') or '',
                'al': it.get('album') or '', 'ai': it.get('albumId') or '',
            }))
        if not eps:
            raise RuntimeError('该榜单没有抓到可播放的歌曲')
        return {
            'vod_id': 'q16a:' + self._enc(payload),
            'vod_name': payload.get('t') or '播放全部',
            'vod_pic': '',
            'vod_remarks': '%d首' % len(eps),
            'vod_content': '共 %d 首 · 各平台 320K 线路，点单集播放，或用壳的「播放全部 / 连播」从头听' % len(eps),
            'vod_play_from': '巴士·播放全部',
            'vod_play_url': '#'.join(eps),
        }

    def detailContent(self, ids=None):
        out = []
        for v in (ids or []):
            if str(v).startswith('ne2:'):
                out.append(self._ne_coll_detail(str(v)))
                continue
            if str(v).startswith('q16a:'):
                pd = self._dec(v, 'q16a:')
                if not pd:
                    raise RuntimeError('无效的合集 ID')
                out.append(self._playlist_detail(pd))
                continue
            pd = self._dec(v, 'q16:')
            if not pd:
                raise RuntimeError('无效的歌曲 ID：%s' % str(v)[:20])
            p = pd.get('p')
            if p == 'kg' and not pd.get('c'):
                pd['c'] = self._kg_cover(pd.get('ai'))
            lines = [d for d in self.LINE_DEFS if d[0] == p]
            if not lines:
                raise RuntimeError('平台 %s 未接入播放' % (self.PLAT_NAMES.get(p, p)))
            urls = []
            for _, q, name in lines:
                pid = 'q16p:' + self._enc({
                    'p': p, 'q': q, 'i': pd.get('i'), 'a': pd.get('a'),
                    't': pd.get('t'), 'r': pd.get('r'), 'd': pd.get('d'),
                    'c': pd.get('c'), 'al': pd.get('al'), 'ai': pd.get('ai'),
                })
                urls.append(name + '$' + pid)
            out.append({
                'vod_id': v,
                'vod_name': pd.get('t') or '未知歌曲',
                'vod_pic': pd.get('c') or '',
                'vod_remarks': pd.get('d') or '',
                'vod_actor': pd.get('r') or '',
                'vod_content': ' / '.join(x for x in [pd.get('r'), pd.get('al')] if x),
                'vod_play_from': self.PLAT_NAMES.get(p, p),
                'vod_play_url': '#'.join(urls),
            })
        return {'list': out}

    def _plat_referer(self, p):
        return {'kw': 'https://www.kuwo.cn/', 'ne': 'https://music.163.com/', 'qq': 'https://y.qq.com/',
                'kg': 'https://www.kugou.com/', 'mg': 'https://m.music.migu.cn/',
                'qs': 'https://www.douyin.com/'}.get(p, '')

    def _fetch_url(self, pd, q):
        p = pd.get('p')
        # 1) 星海后端优先（xinghai.js 同款链路：星海自身挂了才走下面各平台兜底）
        u = self._xh_url(p, pd, q)
        if u:
            return u, self._plat_referer(p)
        # 2) 本地兜底
        if p == 'kw':
            return self._kuwo_url({'rid': pd.get('i')}, q), 'https://www.kuwo.cn/'
        if p == 'ne':
            return self._netease_url({'neteaseId': pd.get('i'), 'fee': 0,
                                      'interval': pd.get('d') or 0}, q), 'https://music.163.com/'
        if p == 'qq':
            return self._qq_race_play_url({'songmid': pd.get('i')}, q), 'https://y.qq.com/'
        if p == 'kg':
            u, ref = self._kg_borrow_url(pd.get('t'), pd.get('r'), q)
            if u:
                return u, ref
            raise RuntimeError('酷狗该档位无可用直链')
        if p == 'mg':
            u = self._mg_url_official(pd.get('i'), q)
            if u:
                return u, 'https://music.migu.cn/'
            raise RuntimeError('咪咕该档位无可用直链（星海与官方接口都未返回链接）')
        raise RuntimeError('未知平台：%s' % p)

    def _kg_borrow_url(self, title, artist, quality=''):
        """酷狗星海无链时借 QQ / 酷我的直链：歌名+歌手都对上才借用（对应旧脚本里缺失的 _kg_borrow_url）"""
        kwq = ('%s %s' % (title or '', artist or '')).strip()
        if not kwq:
            return '', ''
        for pf, fn in (('qq', lambda it: self._qq_race_play_url({'songmid': it.get('songId')}, '320k')),
                       ('kw', lambda it: self._kuwo_url({'rid': it.get('songId')}, '320k'))):
            try:
                rows = self._search_one(pf, kwq, 1) or []
            except Exception:
                continue
            for it in rows[:5]:
                if not (_title_match(title, it.get('title')) and
                        _artist_match(artist, it.get('artist'), it.get('title'))):
                    continue
                try:
                    u = fn(it)
                except Exception:
                    u = ''
                if u:
                    return u, ('https://y.qq.com/' if pf == 'qq' else 'https://www.kuwo.cn/')
        return '', ''

    def _lyric_by_item(self, pf, it):
        """按某平台的搜索结果条目去取该平台的歌词"""
        try:
            if pf == 'ne':
                return self._netease_lyric({'neteaseId': it.get('songId')})
            if pf == 'kg':
                return self._kg_lyric({'songId': it.get('songId'),
                                       'title': it.get('title'), 'artist': it.get('artist')})
            if pf == 'qq':
                return self._qq_lyric({'songmid': it.get('songId'),
                                       'title': it.get('title'), 'artist': it.get('artist')})
            if pf == 'mg':
                return self._mg_lyric(it.get('aux'), it.get('songId'))
        except Exception:
            return {}
        return {}

    def _borrow_lyric(self, title, artist, skip=()):
        """当前平台没词时跨平台借：网易云 / 酷狗 / QQ 并发搜，歌名与歌手都对上才取词"""
        title_c, artist = _title_core(title), str(artist or '').strip()
        if len(title_c) < 2:
            return {}
        plats = [pf for pf in ('ne', 'kg', 'qq') if pf not in skip]
        if not plats:
            return {}
        for q in ((title + ' ' + artist).strip(), title):
            got, deadline = {}, time.time() + 2.0
            ths = []
            for pf in plats:
                def run(pf=pf):
                    try:
                        got[pf] = self._search_one(pf, q, 1) or []
                    except Exception:
                        got[pf] = []
                th = threading.Thread(target=run)
                th.setDaemon(True)
                th.start()
                ths.append(th)
            for th in ths:
                th.join(max(0.02, deadline - time.time()))
            best, best_score = None, 0.0
            for pf in plats:
                for it in (got.get(pf) or [])[:12]:
                    if not _title_match(title, it.get('title')):
                        continue
                    if not _artist_match(artist, it.get('artist'), it.get('title')):
                        continue
                    score = 3.0 + (2.0 if _title_core(it.get('title')) == title_c else 0.0)
                    if score > best_score:
                        best, best_score = (pf, it), score
            if not best:
                continue
            hit = self._lyric_by_item(best[0], best[1])
            text = (hit or {}).get('lyric') or ''
            if text and not _is_instrumental_lrc(text):
                return hit
        return {}

    def _own_lyric(self, pd):
        p = pd.get('p')
        xh = Spider._lyric_cache.get('xh:%s:%s' % (p, str(pd.get('i') or '')))
        if isinstance(xh, dict) and xh.get('lyric'):
            return xh
        if p == 'kg':
            return self._kg_lyric({'songId': pd.get('i'), 'title': pd.get('t'),
                                   'artist': pd.get('r')})
        if p == 'ne':
            return self._netease_lyric({'neteaseId': pd.get('i')})
        if p == 'qq':
            return self._qq_lyric({'songmid': pd.get('i'), 'title': pd.get('t'),
                                   'artist': pd.get('r')})
        if p == 'mg':
            return self._mg_lyric(pd.get('a'), pd.get('i'))
        return {}

    def _lyric_of(self, pd):
        """取歌词：返回 {'lrc': 标准 LRC 文本}，按 key 缓存"""
        if not SETTINGS['lyric_enable']:
            return {}
        key = hashlib.md5((str(pd.get('p')) + str(pd.get('i'))).encode('utf-8')).hexdigest()
        hit = Spider._lyric_cache.get(key)
        if isinstance(hit, dict) and hit.get('lrc'):
            return hit
        miss_at = Spider._lyric_miss.get(key)
        if miss_at and time.time() - miss_at < SETTINGS['lyric_miss_ttl']:
            return {}
        try:
            got = self._own_lyric(pd)
        except Exception:
            got = {}
        raw = (got or {}).get('lyric') or ''
        if (not raw) or _is_instrumental_lrc(raw):
            # 本平台没词（或只有「纯音乐，请欣赏」）→ 跨平台借一次
            try:
                got = self._borrow_lyric(pd.get('t'), pd.get('r'), skip=(pd.get('p'),)) or {}
            except Exception:
                got = {}
            raw = (got or {}).get('lyric') or ''
        if not raw:
            Spider._lyric_miss[key] = time.time()
            return {}
        if re.search(r'<\s*\d+', raw):
            lrc = _word_to_lrc(raw) or _clean_lrc(raw)      # 逐字（酷狗 KRC）
        else:
            lrc = _clean_lrc(raw)
        if not lrc:
            return {}
        got = {'lrc': lrc}
        Spider._lyric_cache[key] = got
        return got

    def playerContent(self, flag='', id='', vipFlags=None):
        pd = self._dec(id, 'q16p:')
        if not pd:
            raise RuntimeError('无效的播放 ID')
        q = pd.get('q') or '320k'
        url, ref = self._fetch_url(pd, q)
        if not url:
            raise RuntimeError('该档位无可用直链（曲目可能需会员或已下架）')
        out = {
            'parse': 0,
            'playUrl': '',
            'url': url,
            'header': {'User-Agent': UA, 'Referer': ref},
            'pic': pd.get('c') or '',
            'lrc': '',
        }
        # 小汇同款：歌词只走播放结果的 lrc / lyric 两个键，不再挂 ASS 字幕层
        if SETTINGS['lyric_enable']:
            try:
                got = self._lyric_of(pd) or {}
            except Exception:
                got = {}
            lrc = got.get('lrc') or ''
            if lrc:
                out['lrc'] = lrc
                out['lyric'] = lrc
        return out

    def destroy(self):
        Spider._lyric_cache = {}
        Spider._lyric_miss = {}
        Spider._mg_lrc_cache = {}
        Spider._kg_album_cache = {}
        Spider._kg_url_cache = {}
        Spider._search_cache = {}
        Spider._bang_cache = {}
        Spider._ne_cache = {}





_KRC_KEY = bytes([0x40, 0x47, 0x61, 0x77, 0x5e, 0x32, 0x74, 0x47, 0x51, 0x36, 0x31, 0x2d, 0xce, 0xd2, 0x6e, 0x69])

_KRC_WORD_RE = re.compile(r'<\s*(\d+)\s*,\s*(\d+)\s*,?\s*\d*\s*>([^<]*)')

_KRC_LINE_RE = re.compile(r'^\[(\d+)\s*,\s*(\d+)\](.*)$')

def _krc_decrypt(s):
    s = str(s or '').strip()
    if not s:
        return ''
    if '[' in s and ('<' in s or '(' in s):
        return s
    try:
        raw = base64.b64decode(re.sub(r'\s+', '', s))
    except Exception:
        return ''
    start = 0
    if len(raw) >= 4 and raw[0] == 0x6b and raw[1] == 0x72 and raw[2] == 0x63 and raw[3] == 0x31:
        start = 4
    data = raw[start:]
    out = bytearray(len(data))
    for j in range(len(data)):
        out[j] = data[j] ^ _KRC_KEY[j % 16]
    plain = bytes(out).decode('utf-8', 'replace')
    if re.search(r'\[\d+[:,]\d+\]', plain) and ('<' in plain or '(' in plain):
        return plain
    try:
        t2 = zlib.decompress(bytes(out)).decode('utf-8', 'replace')
        if '[' in t2:
            return t2
    except Exception:
        pass
    if len(out) > 6 and out[0] == 0x78:
        try:
            t3 = zlib.decompressobj(-15).decompress(bytes(out)[2:-4]).decode('utf-8', 'replace')
            if '[' in t3:
                return t3
        except Exception:
            pass
    return ''

def _krc_to_enhanced_lrc(s):
    s = str(s or '').strip()
    if not s:
        return ''
    if '[' not in s and len(s) > 40:
        s = _krc_decrypt(s)
    if not s or ('<' not in s and '[' not in s):
        return ''
    out_lines = []
    for line in s.split(chr(10)):
        line = line.strip()
        if not line or line.startswith('{'):
            continue
        m = _KRC_LINE_RE.match(line)
        if not m:
            continue
        line_ms = int(m.group(1))
        rest = m.group(3).strip()
        words = []
        for wm in _KRC_WORD_RE.finditer(rest):
            off_ms = int(wm.group(1))
            dur_ms = int(wm.group(2))
            txt = wm.group(3).strip()
            if txt:
                words.append((off_ms, dur_ms, txt))
        if not words:
            if rest:
                out_lines.append(_fmt_lrc_tag(line_ms / 1000.0) + rest)
            continue
        head = _fmt_lrc_tag(line_ms / 1000.0)
        parts = []
        for off_ms, dur_ms, txt in words:
            t_sec = (line_ms + off_ms) / 1000.0
            d_sec = dur_ms / 1000.0
            parts.append(_fmt_lrc_word(t_sec, txt, d_sec))
        out_lines.append(head + ''.join(parts))
    return chr(10).join(out_lines)















def _b64d(s):
    if not s:
        return ''
    raw = str(s)
    try:
        return base64.b64decode(raw).decode('utf-8', 'replace')
    except Exception:
        pass
    t = re.sub(r'[^A-Za-z0-9+/=_-]', '', raw)
    t = t.replace('-', '+').replace('_', '/')
    pad = (4 - len(t) % 4) % 4
    if pad:
        t += '=' * pad
    try:
        return base64.b64decode(t).decode('utf-8', 'replace')
    except Exception:
        return ''


def _fmt_lrc_tag(sec):

    ms = int(round(float(sec) * 1000))

    return '[%02d:%02d.%03d]' % (ms // 60000, (ms % 60000) // 1000, ms % 1000)


def _fmt_lrc_word(sec, text, dur_or_end=None):

    d = float(dur_or_end) if dur_or_end is not None else 0.0

    if d > sec + 0.05 and (d - sec) <= 8 and sec >= 0.5 and d >= sec and (d - sec) < d * 0.85:

        d = d - sec

    ms = int(round(float(sec) * 1000))

    head = '<%02d:%02d.%03d' % (ms // 60000, (ms % 60000) // 1000, ms % 1000)

    if d > 0.02:

        head += ',%.3f' % d

    head += '>' + (text or '')

    return head


def _parse_kw_body(txt):
    if not txt:
        return None
    txt = str(txt).strip()
    d = _jsonp_safe(txt)
    if d:
        return d
    try:
        return json.loads(txt)
    except Exception:
        pass
    try:
        return json.loads(txt.replace("'", '"'))
    except Exception:
        return None
def _jsonp_safe(txt):
    try:
        return json.loads(txt)
    except Exception:
        pass
    m = re.search(r'[({]\s*({.*})[)}]\s*$', txt, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    m = re.search(r'(\{.*\})', txt, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    return None


# ---------- 试听/预览链接拦截 ----------
def _is_preview_play_url(u):
    s = str(u or '')
    if not s:
        return False
    if re.search(r'C400|filename=C400|/C400', s, re.I):
        return True
    if re.search(r'RS02|try[_-]?url|tsmusic|onlyplay|audition', s, re.I):
        return True
    if re.search(r'/(try|preview)/|freeTrial|free_trial|preview', s, re.I):
        return True
    if re.search(r'[?&](?:trial|try|preview|free_trial|audition)=', s, re.I):
        return True
    if 'jd-musicrep-ts' in s:
        return True
    if 'music.126.net' in s and re.search(r'/obj/w5n1/', s):
        return True
    if 'music.126.net' in s and re.search(r'/try/', s):
        return True
    if re.search(r'm[78]c?.music.126.net', s, re.I) and 'encrypt' in s:
        return True
    if re.search(r'ws\.126\.net|m10c?.music\.126\.net', s, re.I) and re.search(r'try|preview', s, re.I):
        return True
    if re.search(r'[?&](?:br|rate)=(?:96|64|32)\b', s) and re.search(r'trial|try|vip', s, re.I):
        return True
    return False

def _qq_level(q):
    # 念心 tx.php 的 master/hires 实测只给 4MB 假高音质，统一按 lossless 取
    q = str(q or '').strip().upper()
    if q in ('128K', 'HQ', 'STANDARD'):
        return 'standard'
    if q in ('320K', 'SQ', 'EXHIGH'):
        return 'exhigh'
    if q in ('FLAC', 'ZQ', 'LOSSLESS', 'FLAC24BIT', 'HIRES', 'HI-RES', 'HR', 'MASTER', 'MD', 'MQ', 'JYMASTER'):
        return 'lossless'
    return 'lossless'

def _molan_norm_url(u, meta=None):
    u = str(u or '').strip().strip('"\'')
    u = u.replace('\\u0026', '&').replace('\\&', '&')
    if u.startswith('//'):
        u = 'https:' + u
    if not u.lower().startswith('http'):
        return ''
    if u.startswith('http:'):
        u = 'https' + u[5:]
    if _is_preview_play_url(u):
        return ''
    br, size = 0, 0
    if meta:
        try:
            br = int(meta.get('br') or meta.get('bitrate') or 0)
        except Exception:
            br = 0
        try:
            size = int(meta.get('size') or 0)
        except Exception:
            size = 0
    if br < 1000:
        br *= 1000
    if not br:
        br = 128000
    if size and size * 8.0 / br <= 48:
        return ''
    return u