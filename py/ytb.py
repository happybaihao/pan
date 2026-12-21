import re
import sys
import os
import json
import html
import time
import base64
import threading
from urllib.parse import quote, unquote

import requests
from base.spider import Spider

sys.path.append('..')

_YT_KEY = 'AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8'
_YT_PLAYER = 'https://www.youtube.com/youtubei/v1/player'
_YT_BROWSE = 'https://www.youtube.com/youtubei/v1/browse'
_YT_SEARCH = 'https://www.youtube.com/youtubei/v1/search'
_YT_TAB_VIDEOS = 'EgZ2aWRlb3PyBgQKAjoA'
_YT_PARAMS = '2AMB'
_UC_RE = re.compile(r'^UC[0-9A-Za-z_-]{20,}$')
_YT_CLIENTS = (
    ({'clientName': 'ANDROID', 'clientVersion': '20.10.43', 'androidSdkVersion': 34,
        'osName': 'Android', 'osVersion': '14', 'hl': 'en', 'gl': 'US'},
        'com.google.android.youtube/20.10.43 (Linux; U; Android 14) gzip'),
    ({'clientName': 'IOS', 'clientVersion': '20.10.4', 'deviceMake': 'Apple',
        'deviceModel': 'iPhone16,2', 'osName': 'iPhone', 'osVersion': '18.3.1.22D72',
        'hl': 'en', 'gl': 'US'},
        'com.google.ios.youtube/20.10.4 (iPhone16,2; U; CPU OS 18_3_1 like Mac OS X;)'),
)
_PLAY_CACHE = {}
_PLAY_INFLIGHT = {}
_PLAY_LOCK = threading.Lock()
_VISITOR = ['']
_CHROME_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
_FAVICON = 'https://www.youtube.com/s/desktop/2ad2ef02/img/favicon_144x144.png'

def _xml(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        .replace('"', '&quot;').replace("'", '&apos;'))

def _codecs_of(f):
    m = re.search(r'codecs="([^"]+)"', f.get('mimeType') or '')
    return m.group(1) if m else ''

def _range_of(d):
    return '%s-%s' % (d.get('start'), d.get('end'))

class Spider(Spider):
    def getName(self):
        return "YouTube视频"

    def init(self, extend):
        try:
            self.extendDict = json.loads(extend)
        except:
            self.extendDict = {}

        self.session = requests.Session()

        self.proxy_str = None
        if 'proxy' in self.extendDict:
            proxy_val = self.extendDict['proxy']
            if proxy_val:
                if isinstance(proxy_val, dict):
                    self.session.proxies = proxy_val
                    if 'http' in proxy_val:
                        self.proxy_str = proxy_val['http'].replace('http://', '')
                elif isinstance(proxy_val, str):
                    self.proxy_str = proxy_val
                    p_url = f'http://{proxy_val}'
                    self.session.proxies = {'http': p_url, 'https': p_url}

        self.header = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": "https://www.youtube.com"
        }
        self.session.headers.update(self.header)
        self.session.cookies.set('CONSENT', 'YES+cb.20210328-17-p0.en+FX+667', domain='.youtube.com')
        self.session.cookies.set('PREF', 'hl=zh-CN&gl=US', domain='.youtube.com')

        self.config = {}
        if 'json' in self.extendDict:
            try:
                config_url = self.extendDict['json']
                if config_url.startswith('./'):
                    config_path = os.path.join(os.path.dirname(__file__), config_url[2:])
                    with open(config_path, 'r', encoding='utf-8') as f:
                        self.config = json.load(f)
                else:
                    r = self.session.get(config_url, timeout=5)
                    self.config = r.json()
            except:
                pass

        self.continuation_cache = {}
        self.first_page_cache = {}
        self._page_cache = {}
        self._page_inflight = {}
        self._warmed = False
        self._exo = None
        self._ch_videos_cache = {}
        self._detail_cache = {}

    def homeContent(self, filter):
        result = {}
        result['class'] = self.config.get('class', [
            {'type_id': '动漫', 'type_name': '动漫'},
            {'type_id': '短剧', 'type_name': '短剧'},
            {'type_id': '音乐', 'type_name': '音乐'},
            {'type_id': '游戏', 'type_name': '游戏'},
            {'type_id': '综艺', 'type_name': '综艺'},
            {'type_id': '新闻', 'type_name': '新闻'},
            {'type_id': 'live', 'type_name': '直播'},
            {'type_id': '纪录片', 'type_name': '纪录片'},
            {'type_id': '体育', 'type_name': '体育'},
            {'type_id': '科技', 'type_name': '科技'},
            {'type_id': '美食', 'type_name': '美食'},
            {'type_id': '旅游', 'type_name': '旅游'},
            {'type_id': '搞笑', 'type_name': '搞笑'},
            {'type_id': '影视解说', 'type_name': '影视解说'},
            {'type_id': '知识', 'type_name': '知识'},
            {'type_id': '汽车', 'type_name': '汽车'},
            {'type_id': '健身', 'type_name': '健身'},
            {'type_id': '萌宠', 'type_name': '萌宠'},
            {'type_id': '儿童', 'type_name': '儿童'},
            {'type_id': '教程', 'type_name': '教程'},
            {'type_id': '评测', 'type_name': '评测'},
            {'type_id': '数码', 'type_name': '数码'},
            {'type_id': '财经', 'type_name': '财经'},
            {'type_id': '历史', 'type_name': '历史'},
            {'type_id': '脱口秀', 'type_name': '脱口秀'}
        ])
        if filter and 'filters' in self.config:
            result['filters'] = self.config['filters']
        return result

    def homeVideoContent(self):
        result = {'list': []}
        try:
            text, data = self._fetch_initial(search_keyword='追剧', timeout=8, tries=2)
            if data is not None:
                result['list'] = self._extract_videos_from_api(data, 20)
            if not result['list']:
                result['list'] = self._api_search_fallback('追剧', 20)[0]
        except:
            pass
        return result

    def _warmup(self):
        if getattr(self, '_warmed', False):
            return
        self._warmed = True

        def run():
            try:
                text = self._get_html('https://www.youtube.com/', timeout=6, tries=1,
                    headers={'User-Agent': _CHROME_UA})
                self._grab_visitor(text)
            except Exception:
                pass

        try:
            t = threading.Thread(target=run)
            t.daemon = True
            t.start()
        except Exception:
            pass

    def _get_html(self, url, timeout=10, tries=2, headers=None):
        tries = max(1, tries)
        for i in range(tries):
            try:
                r = self.session.get(url, timeout=(5, timeout), headers=headers)
                if r.status_code == 200 and r.text:
                    return r.text
                if r.status_code in (404, 410):
                    return ''
            except:
                pass
            if i + 1 < tries:
                time.sleep(0.15)
        return ''

    def _fetch_initial(self, search_keyword=None, channel_name=None, timeout=10, tries=2):
        self._warmup()
        if channel_name:
            url = self._channel_url(channel_name)
        else:
            url = 'https://www.youtube.com/results?search_query=%s' % quote(search_keyword or '')
        text = self._get_html(url, timeout=timeout, tries=tries,
            headers={'User-Agent': _CHROME_UA})
        self._grab_visitor(text)
        if not text:
            return '', None
        return text, self._parse_initial_data(text)

    @staticmethod
    def _channel_url(name):
        name = (name or '').strip().lstrip('@')
        if _UC_RE.match(name):
            return 'https://www.youtube.com/channel/%s/videos' % name
        return 'https://www.youtube.com/@%s/videos' % quote(unquote(name), safe='._-')

    @staticmethod
    def _parse_initial_data(html_str):
        for pat in (r'var\s+ytInitialData\s*=\s*',
            r'window\[\s*"ytInitialData"\s*\]\s*=\s*',
            r'\bytInitialData\s*=\s*'):
            m = re.search(pat, html_str or '')
            if not m:
                continue
            try:
                obj, _ = json.JSONDecoder().raw_decode(html_str[m.end():].lstrip())
                if isinstance(obj, dict):
                    return obj
            except:
                pass
        return None

    @staticmethod
    def _video_details(html_str):
        m = re.search(r'"videoDetails"\s*:\s*', html_str or '')
        if not m:
            return {}
        try:
            obj, _ = json.JSONDecoder().raw_decode(html_str[m.end():].lstrip())
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _title_from_html(html_str):
        m = re.search(r'<meta[^>]+(?:property|name)="og:title"[^>]+content="([^"]*)"', html_str or '')
        if m and m.group(1).strip():
            t = html.unescape(m.group(1)).strip()
            return re.sub(r'\s*-\s*YouTube$', '', t)
        return ''

    def _api_ctx(self):
        client = {'clientName': 'WEB', 'clientVersion': '2.20240310.01.00',
            'hl': 'zh-CN', 'gl': 'US'}
        hdr = {'Content-Type': 'application/json', 'User-Agent': _CHROME_UA}
        if _VISITOR[0]:
            client['visitorData'] = _VISITOR[0]
            hdr['X-Goog-Visitor-Id'] = _VISITOR[0]
        return client, hdr

    def _api_post(self, path, payload, timeout=10, sess=None):
        sess = sess or self.session
        try:
            r = sess.post('%s/%s?key=%s' % ('https://www.youtube.com/youtubei/v1', path, _YT_KEY),
                json=payload, headers=self._api_ctx()[1], timeout=timeout)
            if r.status_code != 200:
                return None
            return r.json()
        except Exception:
            return None

    def _api_search_fallback(self, keyword, limit=30):
        if not keyword:
            return [], None
        client, _ = self._api_ctx()
        data = self._api_post('search', {'context': {'client': client}, 'query': keyword},
            timeout=12)
        if not data:
            return [], None
        return (self._extract_videos_from_api(data, limit),
            self._extract_next_continuation(data))

    def _api_channel_videos(self, channel_id, limit=30):
        if not channel_id:
            return [], None
        client, _ = self._api_ctx()
        for params in (_YT_TAB_VIDEOS, None):
            body = {'context': {'client': client}, 'browseId': channel_id}
            if params:
                body['params'] = params
            data = self._api_post('browse', body, timeout=8)
            if not data:
                continue
            videos = self._extract_videos_from_api(data, limit)
            if videos:
                return videos, self._extract_next_continuation(data)
        return [], None

    def _channel_videos(self, channel_id, handle='', limit=30):
        key = channel_id or (('@' + handle) if handle else '')
        if not key:
            return []
        if key in self._ch_videos_cache:
            return list(self._ch_videos_cache[key])
        videos = []
        if channel_id:
            videos, _ = self._api_channel_videos(channel_id, limit)
        if not videos and handle:
            videos, _ = self._handle_pagination(1, channel_name=handle,
                cache_prefix='det_ch')
        out = [v for v in videos if isinstance(v, dict) and v.get('vod_id')]
        if out:
            self._ch_videos_cache[key] = list(out)
        return out

    def _dedup(self, cache_prefix, videos, page=None):
        seen = set()
        now = time.time()
        for (pref, pg), item in list(getattr(self, '_page_cache', {}).items()):
            if pref != cache_prefix or pg == page or item[0] <= now:
                continue
            for v in item[1]:
                vid = v.get('vod_id') if isinstance(v, dict) else None
                if vid:
                    seen.add(vid)
        out = []
        for v in videos:
            vid = v.get('vod_id') if isinstance(v, dict) else None
            if not vid or vid in seen:
                continue
            seen.add(vid)
            out.append(v)
        return out

    def _page_get(self, cache_prefix, page):
        item = self._page_cache.get((cache_prefix, page))
        if item and item[0] > time.time():
            return item[1], item[2]
        return None

    def _page_put(self, cache_prefix, page, videos, has_more, ttl=600):
        if len(self._page_cache) > 240:
            self._page_cache.clear()
        self._page_cache[(cache_prefix, page)] = (time.time() + ttl, list(videos), bool(has_more))

    def _prefetch_page(self, page, search_keyword, channel_name, cache_prefix):
        if page < 2 or page > 30:
            return
        key = (cache_prefix, page)
        if self._page_get(cache_prefix, page) is not None:
            return
        if key in self._page_inflight:
            return
        if f"{cache_prefix}_{page}" not in self.continuation_cache:
            return
        ev = threading.Event()
        self._page_inflight[key] = ev

        def run():
            try:
                videos, has_more = self._load_page(page, search_keyword, channel_name,
                    cache_prefix, False)
                if videos:
                    self._page_put(cache_prefix, page, videos, has_more)
            except Exception:
                pass
            finally:
                self._page_inflight.pop(key, None)
                ev.set()

        try:
            t = threading.Thread(target=run)
            t.daemon = True
            t.start()
        except Exception:
            self._page_inflight.pop(key, None)
            ev.set()

    def _first_page(self, search_keyword, channel_name, cache_prefix):
        if search_keyword and not channel_name and _VISITOR[0]:
            client, _ = self._api_ctx()
            data = self._api_post('search',
                {'context': {'client': client}, 'query': search_keyword},
                timeout=8)
            if data is not None:
                videos = self._extract_videos_from_api(data, 30)
                token = self._extract_next_continuation(data)
                if videos and token:
                    return videos, token

        html_content, data = self._fetch_initial(search_keyword, channel_name)
        videos = self._extract_videos_from_api(data, 30) if data is not None else []
        if not videos and html_content:
            videos = self._extract_videos_fixed(html_content, 30)

        token = self._extract_next_continuation(data) if data is not None else None
        if not token and html_content:
            token = self._extract_continuation_token(html_content)

        if not videos:
            videos, fb_token = self._api_search_fallback(
                search_keyword or channel_name or '', 30)
            if not token:
                token = fb_token
        return videos, token

    def _load_page(self, page, search_keyword, channel_name, cache_prefix, _allow_rebuild=True):
        key = f"{cache_prefix}_{page}"
        if key not in self.continuation_cache and _allow_rebuild:
            for p in range(1, min(page, 8)):
                self._handle_pagination(p, search_keyword, channel_name,
                    cache_prefix, False)
                if key in self.continuation_cache:
                    break
                if f"{cache_prefix}_{p+1}" not in self.continuation_cache:
                    break

        token = self.continuation_cache.get(key)
        if not token:
            return [], False

        hit = self._page_get(cache_prefix, page)
        if hit is not None:
            return hit

        client, _ = self._api_ctx()
        api_type = 'browse' if channel_name else 'search'
        out = []
        seen_local = set()
        has_more = False
        for _ in range(3):
            data = self._api_post(api_type,
                {'context': {'client': client}, 'continuation': token},
                timeout=12)
            if not data:
                break
            for v in self._dedup(cache_prefix, self._extract_videos_from_api(data, 30), page):
                vid = v.get('vod_id')
                if vid in seen_local:
                    continue
                seen_local.add(vid)
                out.append(v)
            next_token = self._extract_next_continuation(data)
            if next_token:
                self.continuation_cache[f"{cache_prefix}_{page+1}"] = next_token
            has_more = bool(next_token)
            if len(out) >= 8 or not next_token:
                break
            token = next_token
        return out, has_more

    def _handle_pagination(self, page, search_keyword=None, channel_name=None,
        cache_prefix=None, _allow_rebuild=True):
        for attr in ('continuation_cache', 'first_page_cache', '_page_cache', '_page_inflight'):
            if not hasattr(self, attr):
                setattr(self, attr, {})
        cache_prefix = cache_prefix or ''
        try:
            page = int(page or 1)
        except Exception:
            page = 1
        if page < 1:
            page = 1

        if page > 1:
            hit = self._page_get(cache_prefix, page)
            if hit is None:
                ev = self._page_inflight.get((cache_prefix, page))
                if ev is not None and ev.wait(2.5):
                    hit = self._page_get(cache_prefix, page)
            if hit is not None:
                if hit[1]:
                    self._prefetch_page(page + 1, search_keyword, channel_name, cache_prefix)
                return hit

        if page == 1:
            pref = cache_prefix + '_'
            for k in [k for k in self.continuation_cache
                if k.startswith(pref) and k[len(pref):].isdigit()]:
                self.continuation_cache.pop(k, None)
            for k in [k for k in self._page_cache if k[0] == cache_prefix and k[1] > 1]:
                self._page_cache.pop(k, None)

            videos, token = self._first_page(search_keyword, channel_name, cache_prefix)
            has_more = bool(token)
            if token:
                self.continuation_cache[f"{cache_prefix}_2"] = token
            videos = self._dedup(cache_prefix, videos, 1)
            if videos:
                self._page_put(cache_prefix, 1, videos, has_more)
                self.first_page_cache[cache_prefix] = (list(videos), has_more)
            elif cache_prefix in self.first_page_cache:
                videos = list(self.first_page_cache[cache_prefix][0])
                has_more = self.first_page_cache[cache_prefix][1]
        else:
            videos, has_more = self._load_page(page, search_keyword, channel_name,
                cache_prefix, _allow_rebuild)
            if videos:
                self._page_put(cache_prefix, page, videos, has_more)

        if has_more:
            self._prefetch_page(page + 1, search_keyword, channel_name, cache_prefix)
        return videos, has_more

    def categoryContent(self, cid, page, filter, ext):
        try:
            page = int(page or 1)
        except:
            page = 1
        if isinstance(ext, str):
            try:
                ext = json.loads(ext)
            except:
                ext = {}
        if not isinstance(ext, dict):
            ext = {}
        videos = []
        has_more = False
        tid = str(ext.get('tid') or cid or '').strip()

        if tid.startswith('LIST:'):
            items = [x.strip() for x in tid[5:].split(',')]
            for item in items:
                if '@' in item and page == 1:
                    parts = item.split('@')
                    name = parts[0] if parts[0] else parts[1]
                    videos.append(
                        {"vod_id": f"channel_{parts[1]}", "vod_name": name, "vod_pic": _FAVICON, "vod_remarks": "频道"}
                    )
                elif '@' not in item:
                    v_list, m = self._handle_pagination(page, search_keyword=item, cache_prefix=f"search_{item}")
                    videos.extend(v_list)
                    if m: has_more = True
        elif tid.startswith('channel_'):
            videos, has_more = self._handle_pagination(page, channel_name=tid[8:], cache_prefix=tid)
        else:
            videos, has_more = self._handle_pagination(page, search_keyword=tid, cache_prefix=f"search_{tid}")

        res_list = []
        seen = set()
        for v in videos:
            if v['vod_id'] not in seen:
                res_list.append(v)
                seen.add(v['vod_id'])

        return {
            'list': res_list,
            'page': page,
            'pagecount': page + 1 if has_more else page,
            'limit': len(res_list),
            'total': len(res_list)
        }

    def detailContent(self, did):
        try:
            video_id = (did[0] if isinstance(did, (list, tuple)) else str(did)).strip()
        except Exception:
            video_id = ''
        if not video_id:
            return {'list': []}
        if not hasattr(self, '_detail_cache') or not isinstance(self._detail_cache, dict):
            self._detail_cache = {}

        if video_id.startswith('channel_'):
            channel_name = video_id[8:]
            all_videos = []
            for p in range(1, 4):
                v, m = self._handle_pagination(p, channel_name=channel_name, cache_prefix=f"ch_{channel_name}")
                all_videos.extend(v)
                if not m: break

            play_urls = [f"{self._safe_title(v['vod_name'])}${v['vod_id']}" for v in all_videos]
            return {
                'list': [
                    {
                        "vod_id": video_id,
                        "vod_name": f"频道: {channel_name}",
                        "vod_pic": _FAVICON,
                        "vod_play_from": "频道列表",
                        "vod_play_url": "#".join(play_urls)
                    }
                ]
            }

        try:
            hit = self._detail_cache.get(video_id) if isinstance(self._detail_cache, dict) else None
            if hit and hit[0] > time.time():
                return {'list': [dict(hit[1])]}

            html_content = self._get_html(f"https://www.youtube.com/watch?v={video_id}",
                timeout=8, tries=2,
                headers={'User-Agent': _CHROME_UA})
            self._grab_visitor(html_content)

            vd = self._video_details(html_content)
            title = (vd.get('title') or '').strip() or self._title_from_html(html_content)
            channel_id = (vd.get('channelId') or '').strip()

            author_id = ''
            m = re.search(r'"canonicalBaseUrl":"/([^"]+)"', html_content or '')
            if m:
                author_id = unquote(m.group(1)).strip().lstrip('@')
            if not channel_id:
                m = re.search(r'"channelId":"(UC[0-9A-Za-z_-]{20,})"', html_content or '')
                if m:
                    channel_id = m.group(1)
            if not title:
                title = self._get_video_title(video_id)

            related = self._extract_related_videos_fixed(html_content, video_id, 30)

            self._prefetch_play(video_id)

            channel_v = self._channel_videos(channel_id, author_id or channel_id, 30)

            play_url1 = f"{self._safe_title(title)}${video_id}"

            play_url2_parts = []
            for cv in channel_v:
                if cv['vod_id'] != video_id:
                    play_url2_parts.append(f"{self._safe_title(cv['vod_name'])}${cv['vod_id']}")

            play_url3_parts = []
            for rv in related:
                if rv['vod_id'] != video_id:
                    play_url3_parts.append(f"{self._safe_title(rv['vod_name'])}${rv['vod_id']}")

            vod = {
                "vod_id": video_id,
                "vod_name": title,
                "vod_pic": f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
                "vod_director": author_id or (vd.get('author') or '').strip(),
                "vod_play_from": '当前视频$$$UP主频道$$$相关推荐',
                "vod_play_url": f"{play_url1}$$$" + "#".join(play_url2_parts) + "$$$" + "#".join(play_url3_parts)
            }
            if title and html_content:
                if len(self._detail_cache) > 40:
                    self._detail_cache.clear()
                self._detail_cache[video_id] = (time.time() + 600, dict(vod))
            return {'list': [vod]}
        except:
            return {'list': []}

    def searchContent(self, key, quick, pg=1):
        try:
            pg = int(pg or 1)
        except Exception:
            pg = 1
        v, m = self._handle_pagination(pg, search_keyword=key,
            cache_prefix=f"search_{key}")
        return {'list': v, 'page': pg, 'pagecount': pg + 1 if m else pg,
            'limit': len(v), 'total': len(v)}

    @staticmethod
    def _cached_play(vid):
        if not vid:
            return None, 0
        with _PLAY_LOCK:
            hit = _PLAY_CACHE.get(vid)
        if hit and hit[0] > time.time():
            return dict(hit[1]), 0
        return None, 0

    @staticmethod
    def _cache_play(vid, res, ttl):
        if not vid or not res:
            return
        if ttl <= 0:
            ttl = 1800
        with _PLAY_LOCK:
            if len(_PLAY_CACHE) > 96:
                _PLAY_CACHE.clear()
            _PLAY_CACHE[vid] = (time.time() + ttl, dict(res))

    def _new_session(self):
        s = requests.Session()
        s.headers.update(self.header)
        s.cookies.set('CONSENT', 'YES+cb.20210328-17-p0.en+FX+667', domain='.youtube.com')
        s.cookies.set('PREF', 'hl=zh-CN&gl=US', domain='.youtube.com')
        try:
            if self.session.proxies:
                s.proxies.update(self.session.proxies)
        except Exception:
            pass
        return s

    def _prefetch_play(self, vid):
        if not vid:
            return
        res, _ = self._cached_play(vid)
        if res:
            return
        ev = threading.Event()
        with _PLAY_LOCK:
            if vid in _PLAY_INFLIGHT:
                return
            _PLAY_INFLIGHT[vid] = ev

        def run():
            sess = None
            try:
                sess = self._new_session()
                res, ttl = self._build_play(vid, sess)
                if res:
                    self._cache_play(vid, res, ttl)
            except Exception:
                pass
            finally:
                with _PLAY_LOCK:
                    _PLAY_INFLIGHT.pop(vid, None)
                ev.set()
                try:
                    if sess is not None:
                        sess.close()
                except Exception:
                    pass

        try:
            t = threading.Thread(target=run)
            t.daemon = True
            t.start()
        except Exception:
            with _PLAY_LOCK:
                _PLAY_INFLIGHT.pop(vid, None)
            ev.set()

    def playerContent(self, flag, pid, vipFlags):
        video_id = (pid or '').split('$')[-1].strip()
        res, ttl = self._cached_play(video_id)

        if not res and video_id:
            with _PLAY_LOCK:
                ev = _PLAY_INFLIGHT.get(video_id)
            if ev is not None:
                ev.wait(4.0)
                res, ttl = self._cached_play(video_id)

        if not res:
            try:
                res, ttl = self._build_play(video_id)
            except Exception:
                res, ttl = None, 0
            if res:
                self._cache_play(video_id, res, ttl)

        if not res:
            res = {"parse": 1,
                "url": "https://www.youtube.com/embed/%s?autoplay=1" % video_id,
                "header": json.dumps(self.header)}
        out = dict(res)
        if self.proxy_str:
            out["proxy"] = self.proxy_str
        return out

    def _grab_visitor(self, html_text):
        try:
            m = re.search(r'"visitorData"\s*:\s*"([^"]+)"', html_text or '')
            if m and len(m.group(1)) > 10:
                _VISITOR[0] = m.group(1)
        except Exception:
            pass

    def _refresh_visitor(self, vid):
        try:
            text = self._get_html('https://www.youtube.com/watch?v=' + vid,
                timeout=6, tries=1,
                headers={'User-Agent': _CHROME_UA})
            self._grab_visitor(text)
        except Exception:
            pass

    def _yt_player(self, vid, sess=None, budget=12):
        sess = sess or self.session
        deadline = time.monotonic() + budget
        refreshed = False
        while True:
            vis = _VISITOR[0]
            for client, ua in _YT_CLIENTS:
                cli = dict(client)
                hdr = {'Content-Type': 'application/json', 'User-Agent': ua}
                if vis:
                    cli['visitorData'] = vis
                    hdr['X-Goog-Visitor-Id'] = vis
                for with_params in (True, False):
                    left = deadline - time.monotonic()
                    if left <= 1:
                        return None
                    body = {'videoId': vid, 'context': {'client': cli},
                        'contentCheckOk': True, 'racyCheckOk': True}
                    if with_params:
                        body['params'] = _YT_PARAMS
                    try:
                        r = sess.post(_YT_PLAYER + '?key=' + _YT_KEY,
                            json=body, headers=hdr,
                            timeout=min(8, left))
                        if r.status_code != 200:
                            continue
                        j = r.json()
                    except Exception:
                        continue
                    if (j.get('playabilityStatus') or {}).get('status') == 'OK' \
                            and j.get('streamingData'):
                        return j
            if refreshed or time.monotonic() >= deadline:
                return None
            refreshed = True
            if not _VISITOR[0]:
                self._refresh_visitor(vid)

    @staticmethod
    def _muxed_uri(j):
        mux = [f for f in ((j.get('streamingData') or {}).get('formats') or [])
            if f.get('url')]
        if not mux:
            return None
        mux.sort(key=lambda f: -(int(f.get('bitrate') or 0)))
        return mux[0]['url']

    @staticmethod
    def _kernel_is_exo():
        try:
            from jnius import autoclass
            ctx = autoclass('android.app.ActivityThread').currentApplication()
            if ctx is not None:
                sp = ctx.getSharedPreferences('com.fongmi.android.xx_preferences', 0)
                return int(sp.getInt('player', 2)) == 2
        except Exception:
            pass
        try:
            p = ('/data/data/com.fongmi.android.xx/shared_prefs/'
                'com.fongmi.android.xx_preferences.xml')
            with open(p, 'r', encoding='utf-8', errors='ignore') as fp:
                txt = fp.read()
            m = (re.search(r'<int[^>]*name="player"[^>]*value="(-?\d+)"', txt)
                or re.search(r'<int[^>]*value="(-?\d+)"[^>]*name="player"', txt))
            if m:
                return int(m.group(1)) == 2
        except Exception:
            pass
        return True

    def _is_exo(self):
        if getattr(self, '_exo', None) is None:
            self._exo = self._kernel_is_exo()
        return self._exo

    def _build_play(self, vid, sess=None):
        j = self._yt_player(vid, sess)
        if not j:
            return None, 0
        sd = j.get('streamingData') or {}
        try:
            exp = int(sd.get('expiresInSeconds') or 18000)
        except Exception:
            exp = 18000
        ttl = min(max(exp - 600, 600), 14400)
        hdr = json.dumps(self.header)

        hls = (sd.get('hlsManifestUrl') or '').strip()
        if hls:
            return {"parse": 0, "url": hls, "header": hdr}, ttl

        exo = self._is_exo()

        if exo:
            uri = self._dash_uri(j)
            if uri:
                return {"parse": 0, "url": uri, "header": hdr}, ttl
        mux = self._muxed_uri(j)
        if mux:
            return {"parse": 0, "url": mux, "header": hdr}, ttl
        if not exo:
            uri = self._dash_uri(j)
            if uri:
                return {"parse": 0, "url": uri, "header": hdr}, ttl
        return None, 0

    def _dash_uri(self, j):
        sd = j.get('streamingData') or {}
        try:
            dur = int((j.get('videoDetails') or {}).get('lengthSeconds') or 0)
        except Exception:
            dur = 0
        approx = 0
        vids, auds = [], []
        for f in (sd.get('adaptiveFormats') or []):
            url = f.get('url')
            ir, xr = f.get('initRange'), f.get('indexRange')
            if not url or not isinstance(ir, dict) or not isinstance(xr, dict):
                continue
            try:
                approx = max(approx, int(f.get('approxDurationMs') or 0))
            except Exception:
                pass
            full = f.get('mimeType') or ''
            mime = full.split(';')[0].strip()
            irs, xrs = _range_of(ir), _range_of(xr)
            if mime == 'video/mp4' and 'avc1' in full and f.get('width') and f.get('height'):
                vids.append((f, url, irs, xrs))
            elif mime == 'audio/mp4' and 'mp4a' in full:
                auds.append((f, url, irs, xrs))
        if not vids or not auds:
            return None
        is_live = dur <= 0 and approx <= 0
        if dur <= 0 and approx > 0:
            dur = approx // 1000
        if dur <= 0:
            dur = 3600
        if approx:
            a = approx // 1000
            if a > dur and a - dur <= 3:
                dur = a
        best = {}
        for t in vids:
            h = int(t[0].get('height') or 0)
            br = int(t[0].get('bitrate') or 0)
            if h not in best or br > best[h][0]:
                best[h] = (br, t)
        reps = [best[h][1] for h in sorted(best)]
        if len(reps) > 5:
            n = len(reps)
            idx = sorted(set(int(round(i * (n - 1) / 4.0)) for i in range(5)))
            reps = [reps[i] for i in idx]
        auds.sort(key=lambda t: -int(t[0].get('bitrate') or 0))
        xml = self._dash_xml(dur, reps, auds[0], is_live)
        return 'data:application/dash+xml;base64,' + \
            base64.b64encode(xml.encode('utf-8')).decode('ascii')

    @staticmethod
    def _dash_xml(dur, reps, arep, is_live=False):
        o = ['<?xml version="1.0" encoding="UTF-8"?>']
        if is_live:
            o.append('<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                'xsi:schemaLocation="urn:mpeg:dash:schema:mpd:2011 DASH-MPD.xsd" '
                'type="dynamic" minimumUpdatePeriod="PT5S" '
                'minBufferTime="PT1.500S" '
                'profiles="urn:mpeg:dash:profile:isoff-live:2011">')
            o.append('<Period start="PT0S">')
        else:
            o.append('<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                'xsi:schemaLocation="urn:mpeg:dash:schema:mpd:2011 DASH-MPD.xsd" '
                'type="static" mediaPresentationDuration="PT%dS" minBufferTime="PT1.500S" '
                'profiles="urn:mpeg:dash:profile:isoff-on-demand:2011">' % dur)
            o.append('<Period duration="PT%dS" start="PT0S">' % dur)
        o.append('<AdaptationSet id="0" contentType="video" mimeType="video/mp4" '
            'segmentAlignment="true" startWithSAP="1">')
        for i, (f, url, ir, xr) in enumerate(reps):
            fps = int(f.get('fps') or 0)
            fps_attr = ' frameRate="%d"' % fps if fps else ''
            o.append('<Representation id="v%d" codecs="%s" width="%d" height="%d" '
                'bandwidth="%d"%s maxPlayoutRate="1" startWithSAP="1">'
                '<BaseURL>%s</BaseURL>'
                '<SegmentBase indexRange="%s"><Initialization range="%s"/></SegmentBase>'
                '</Representation>'
                % (i, _xml(_codecs_of(f)), int(f.get('width') or 0),
                    int(f.get('height') or 0),
                    int(f.get('bitrate') or f.get('averageBitrate') or 1),
                    fps_attr, _xml(url), xr, ir))
        o.append('</AdaptationSet>')
        f, url, ir, xr = arep
        o.append('<AdaptationSet id="1" contentType="audio" mimeType="audio/mp4" '
            'segmentAlignment="true">')
        o.append('<Representation id="a0" codecs="%s" audioSamplingRate="%d" bandwidth="%d">'
            '<BaseURL>%s</BaseURL>'
            '<SegmentBase indexRange="%s"><Initialization range="%s"/></SegmentBase>'
            '</Representation>'
            % (_xml(_codecs_of(f)), int(f.get('audioSampleRate') or 44100),
                int(f.get('bitrate') or f.get('averageBitrate') or 1),
                _xml(url), xr, ir))
        o.append('</AdaptationSet>')
        o.append('</Period>')
        o.append('</MPD>')
        return ''.join(o)

    def _extract_videos_fixed(self, html_str, limit=30):
        data = self._parse_initial_data(html_str)
        if data is None:
            return []
        return self._extract_videos_from_api(data, limit)

    def _extract_videos_from_api(self, data, limit=30):
        videos = []
        def scan(obj):
            if isinstance(obj, dict):
                if 'videoRenderer' in obj:
                    v = self._parse_renderer(obj['videoRenderer'])
                    if v: videos.append(v)
                elif 'compactVideoRenderer' in obj:
                    v = self._parse_renderer(obj['compactVideoRenderer'])
                    if v: videos.append(v)
                elif 'lockupViewModel' in obj:
                    v = self._parse_lockup(obj['lockupViewModel'])
                    if v: videos.append(v)
                else:
                    for k in obj:
                        if k in ('reelShelfRenderer', 'shortsLockupViewModel',
                            'reelItemRenderer', 'richShelfRenderer'):
                            continue
                        scan(obj[k])
            elif isinstance(obj, list):
                for i in obj: scan(i)
        scan(data)
        return videos[:limit]

    def _parse_renderer(self, r):
        try:
            vid = r.get('videoId')
            if not vid: return None
            title_obj = r.get('title', {})
            title = title_obj.get('simpleText') or title_obj.get('runs', [{}])[0].get('text', '')
            if not title: return None
            dur = r.get('lengthText', {}).get('simpleText', 'LIVE')
            return {
                "vod_id": vid,
                "vod_name": html.unescape(title),
                "vod_pic": f"https://img.youtube.com/vi/{vid}/hqdefault.jpg",
                "vod_remarks": dur
            }
        except: return None

    def _parse_lockup(self, l):
        try:
            if l.get('contentType') not in (None, 'LOCKUP_CONTENT_TYPE_VIDEO'): return None
            vid = l.get('contentId')
            if not vid: return None
            md = l.get('metadata', {}).get('lockupMetadataViewModel', {})
            title = (md.get('title') or {}).get('content')
            if not title: return None
            remark = ''
            try:
                rows = md.get('metadata', {}).get('contentMetadataViewModel', {}).get('metadataRows', [])
                parts = rows[0].get('metadataParts', []) if rows else []
                texts = [p.get('text', {}).get('content', '') for p in parts if isinstance(p, dict)]
                texts = [t for t in texts if t]
                remark = texts[0] if texts else ''
            except: pass
            return {
                "vod_id": vid,
                "vod_name": html.unescape(title),
                "vod_pic": f"https://img.youtube.com/vi/{vid}/hqdefault.jpg",
                "vod_remarks": remark or 'VIDEO'
            }
        except: return None

    def _extract_continuation_token(self, html_str):
        data = self._parse_initial_data(html_str)
        return self._extract_next_continuation(data) if data is not None else None

    def _extract_next_continuation(self, data):
        def from_item(item):
            if not isinstance(item, dict):
                return None
            cir = item.get('continuationItemRenderer') or {}
            ep = cir.get('continuationEndpoint') or {}
            return (ep.get('continuationCommand') or {}).get('token')

        preferred = []
        try:
            for cmd in (data.get('onResponseReceivedCommands') or []):
                act = (cmd or {}).get('appendContinuationItemsAction') or {}
                for item in (act.get('continuationItems') or []):
                    tok = from_item(item)
                    if tok:
                        preferred.append(tok)
        except Exception:
            pass
        if preferred:
            return preferred[-1]

        found = []
        def collect(obj):
            if isinstance(obj, dict):
                tok = from_item(obj)
                if tok:
                    found.append(tok)
                for k, v in obj.items():
                    if k == 'continuationItemRenderer':
                        continue
                    collect(v)
            elif isinstance(obj, list):
                for i in obj:
                    collect(i)
        collect(data)
        return found[-1] if found else None

    def _extract_related_videos_fixed(self, html_str, current_id, limit=20):
        return self._extract_videos_fixed(html_str, limit)

    def _get_video_title(self, vid):
        try:
            text = self._get_html(
                f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json",
                timeout=4, tries=1)
            return json.loads(text).get('title', vid)
        except: return vid

    def _safe_title(self, title):
        if not title: return "video"
        return re.sub(r'[#$@%&!?*|\\/:<>]', ' ', title)[:60]

    def destroy(self):
        self.session.close()