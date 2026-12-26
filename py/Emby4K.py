import http.client
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    _BaseSpider = object

_SITE_NAME = 'Emby4K'
_VERSION = '2.0'
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
_DEVICE_ID = 'Emby4K-' + uuid.uuid4().hex[:16]
_TIMEOUT = 15

_PAGE_SIZE = 30
_SEARCH_SIZE = 50
_PROBE_TIMEOUT = 8
_PROBE_BYTES = 2048
_URL_TTL = 600
_SKIP_LIBS = ('播放列表', '相机')

_RETRY_CODES = (401, 403, 404, 429, 500, 502, 503, 504)

class _RetryAnother(RuntimeError):
    pass

class _AuthExpired(RuntimeError):
    pass

class _HttpError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE

def _log(msg):
    print(msg)

def _text(value):
    if value is None:
        return ''
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    return ''

def _trim(url):
    return (url or '').rstrip('/')

_PREFIX_SCHEMED_RE = re.compile(r'^/(https?://[^/]+)(/.*)?$', re.I)
_PREFIX_HOSTPORT_RE = re.compile(
    r'^/((?:[A-Za-z0-9._-]+|\[[0-9A-Fa-f:]+\]):\d{2,5})(/.*)?$')

def _parse_prefix_target(host):
    try:
        path = urllib.parse.urlsplit(host or '').path or ''
        m = _PREFIX_SCHEMED_RE.match(path)
        if m:
            return m.group(1).rstrip('/'), (m.group(2) or '').rstrip('/')
        m = _PREFIX_HOSTPORT_RE.match(path)
        if m:
            return m.group(1).rstrip('/'), (m.group(2) or '').rstrip('/')
    except Exception:
        pass
    return '', ''

def _origin_key(value):
    t = _text(value)
    if not t:
        return None
    if '://' not in t:
        t = 'http://' + t
    try:
        p = urllib.parse.urlsplit(t)
        port = p.port or (443 if (p.scheme or '').lower() == 'https' else 80)
        return ((p.scheme or 'http').lower(), (p.hostname or '').lower(), port)
    except Exception:
        return None

def _strip_auth_query(url):
    text = _text(url)
    if not text:
        return ''
    try:
        parts = urllib.parse.urlsplit(text)
    except Exception:
        return text
    drop = ('api_key', 'apikey')
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    kept = [(k, v) for k, v in pairs if k not in drop]
    query = urllib.parse.urlencode(kept)
    out = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, query, ''))
    return out

def _quote(value):
    return urllib.parse.quote(_text(value), safe='')

def _with_token_query(url, token):
    text = _text(url)
    if not text or not token:
        return text
    try:
        parts = urllib.parse.urlsplit(text)
    except Exception:
        return text
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    if any(k.lower() == 'x-emby-token' for k, _ in pairs):
        return text
    pairs.append(('X-Emby-Token', token))
    query = urllib.parse.urlencode(pairs)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, query, ''))

class Spider(_BaseSpider):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.servers = []
        self._idx = 0
        self.host = ''
        self.token = ''
        self.user = ''
        self.username = ''
        self.password = ''
        self._user_prev = ''
        self.prefixProxy = False
        self.proxyTarget = ''
        self.proxySuffix = ''
        self._basePath = ''
        self.cache_ttl = 0
        self._cache = {}
        self._conns = {}
        self._url_cache = {}
        self.last_error = ''
        self._apply_server(0)

    def _apply_server(self, index):
        server = self.servers[index] if 0 <= index < len(self.servers) else {}
        self._drop_conn()
        self._url_cache = {}
        old_user = self.user
        self.host = _trim(server.get('host', ''))
        self.token = _text(server.get('token', ''))
        self.user = _text(server.get('user', ''))
        self.username = _text(server.get('username', ''))
        self.password = str(server.get('password', '') or '')
        self._user_prev = old_user if old_user and old_user != self.user else ''
        self.proxyTarget, self.proxySuffix = _parse_prefix_target(self.host)
        self.prefixProxy = bool(self.proxyTarget)
        self._basePath = (urllib.parse.urlsplit(self.host).path.rstrip('/')
                          if self.prefixProxy else '')

    def _next_server(self):
        if self._idx + 1 >= len(self.servers):
            return False
        self._idx += 1
        self._apply_server(self._idx)
        self._cache = {}
        _log('切换到下一个服务器：%s' % self.host)
        return True

    def init(self, extend=''):
        given = {}
        ttl = None
        try:
            if isinstance(extend, str):
                extend = json.loads(extend) if extend.strip() else {}
            if isinstance(extend, dict):
                def pick(*names):
                    for name in names:
                        value = extend.get(name)
                        if value:
                            return _text(value)
                    return ''

                host = pick('host', 'server', 'baseUrl')
                token = pick('token', 'apiKey', 'api_key')
                user = pick('user', 'userId')
                username = pick('username', 'userName')
                password = extend.get('password')
                password = str(password) if password is not None else ''
                upstream = _trim(_text(extend.get('upstream')))
                if upstream and '://' not in upstream:
                    upstream = 'http://' + upstream
                if host and upstream:
                    host = _trim(host) + '/' + upstream
                elif upstream and not host:
                    host = upstream
                if host:
                    given['host'] = _trim(host)
                if token:
                    given['token'] = token
                if user:
                    given['user'] = user
                if username:
                    given['username'] = username
                if password:
                    given['password'] = password
                if extend.get('cache') is not None:
                    try:
                        ttl = int(extend.get('cache'))
                    except (TypeError, ValueError):
                        ttl = None
        except Exception as error:
            self.last_error = '配置解析失败：%s' % error
        if given:
            self.servers = [{'host': _trim(given.get('host', '')),
                             'token': given.get('token', ''),
                             'user': given.get('user', ''),
                             'username': given.get('username', ''),
                             'password': given.get('password', ''),
                             'tag': ''}]
        else:
            self.servers = []
        self._idx = 0
        self._apply_server(0)
        self.cache_ttl = max(0, int(ttl if ttl is not None else 0))
        self._cache = {}
        self._drop_conn()

    def getName(self):
        return _SITE_NAME

    def getDependence(self):
        return []

    def _auth_header(self):
        return ('MediaBrowser Client="Emby4K", Device="Android", '
                'DeviceId="%s", Version="%s"' % (_DEVICE_ID, _VERSION))

    def _headers(self):
        return {
            'User-Agent': _UA,
            'Accept': 'application/json',
            'Referer': self.host + '/',
            'X-Emby-Token': self.token,
        }

    def _media_headers(self, url=None):
        headers = {
            'User-Agent': _UA,
            'Referer': self.host + '/',
        }
        if url is None or self._same_origin(url):
            headers['X-Emby-Token'] = self.token
        return headers

    def _same_origin(self, url):
        return _origin_key(url) == _origin_key(self.host)

    def _to_proxy(self, url):
        text = _text(url)
        if not text:
            return ''
        if text.startswith('/'):
            return self.host + text
        if not self.prefixProxy:
            return text
        try:
            p = urllib.parse.urlsplit(text)
        except Exception:
            return text
        if str(p.scheme).lower() not in ('http', 'https'):
            return text
        if self._same_origin(text):
            return text
        if _origin_key(text) != _origin_key(self.proxyTarget):
            return text
        path = p.path or '/'
        sfx = self.proxySuffix
        if sfx and (path == sfx or path.startswith(sfx + '/')):
            path = path[len(sfx):] or '/'
        out = self.host + path
        if p.query:
            out += '?' + p.query
        return out

    def _login(self):
        if not (self.username and self.password):
            raise RuntimeError('缺少凭据：extend 里请配置 username/password 或 token/user')
        body = {'Username': self.username, 'Pw': self.password}
        headers = {
            'User-Agent': _UA,
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'Accept-Encoding': 'identity',
            'Referer': self.host + '/',
            'X-Emby-Authorization': self._auth_header(),
        }
        last = None
        for path in ('/emby/Users/AuthenticateByName', '/Users/AuthenticateByName'):
            try:
                text = self._request_once(path, method='POST', body=body,
                                          timeout=_TIMEOUT, headers=headers,
                                          switch_on_error=False)
            except _HttpError as error:
                last = error
                if error.status == 404:
                    continue
                raise RuntimeError('登录失败：%s' % error)
            try:
                data = json.loads(text)
            except Exception:
                raise RuntimeError('登录失败：上游返回的不是 JSON：%s'
                                   % text.strip()[:120])
            token = _text(data.get('AccessToken') or data.get('Token'))
            if not token:
                raise RuntimeError('登录失败：响应里没有 AccessToken')
            self.token = token
            user = data.get('User')
            uid = _text(user.get('Id')) if isinstance(user, dict) else ''
            if not uid:
                uid = _text(data.get('UserId'))
            if uid:
                self.user = uid
            self._url_cache = {}
            self.last_error = ''
            _log('登录成功：%s（用户 %s）' % (self.username, self.user or '未知'))
            return
        raise RuntimeError('登录失败：%s' % (last or '未知错误'))

    def _conn_key(self, url=None):
        parts = urllib.parse.urlsplit(url or self.host)
        scheme = (parts.scheme or 'http').lower()
        return (scheme, (parts.hostname or '').lower(), parts.port or 0)

    def _get_conn(self, timeout, url=None):
        key = self._conn_key(url)
        conn = self._conns.get(key)
        if conn is None:
            scheme, hostname, port = key
            if not port:
                port = 443 if scheme == 'https' else 80
            if scheme == 'https':
                conn = http.client.HTTPSConnection(hostname, port, context=_SSL, timeout=timeout)
            else:
                conn = http.client.HTTPConnection(hostname, port, timeout=timeout)
            self._conns[key] = conn
        return conn

    def _drop_conn(self):
        for conn in list(self._conns.values()):
            try:
                conn.close()
            except Exception:
                pass
        self._conns = {}

    def _request_once(self, path, method='GET', body=None, timeout=_TIMEOUT,
                      headers=None, switch_on_error=True):
        if self._user_prev:

            path = path.replace(self._user_prev, self.user)
        if path.startswith('http'):
            parts = urllib.parse.urlsplit(path)
            path = urllib.parse.urlunsplit(('', '', parts.path, parts.query, ''))
        if self._basePath and path.startswith('/') and \
                not path.startswith(self._basePath + '/'):
            path = self._basePath + path
        data = None
        headers = dict(headers) if headers else self._headers()
        if body is not None:
            data = json.dumps(body).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        headers.setdefault('Accept-Encoding', 'identity')
        raw = None
        status = 0
        last = None

        for _ in range(2):
            conn = self._get_conn(timeout)
            try:
                conn.request(method, path, body=data, headers=headers)
                resp = conn.getresponse()
                raw = resp.read()
                status = resp.status
                if resp.will_close:
                    self._drop_conn()
                break
            except (http.client.HTTPException, OSError) as error:
                last = error
                self._drop_conn()
                continue
        if raw is None:
            raise _RetryAnother('连接失败：%s' % (last or '未知错误'))
        text = raw.decode('utf-8', 'replace')
        if status >= 400:
            message = 'HTTP %s %s' % (status, text.strip()[:160])
            if switch_on_error:
                if status == 401:
                    raise _AuthExpired(message)
                if status in _RETRY_CODES:
                    raise _RetryAnother(message)
            raise _HttpError(status, message)
        return text

    def _resolve_user(self):
        if self.user:
            return
        try:
            text = self._request_once('/emby/Users/Me')
        except _AuthExpired as error:
            if self.username and self.password:
                self._login()
                return
            raise RuntimeError('token 已失效：%s' % error)
        except _HttpError as error:
            if error.status == 404:
                raise RuntimeError('缺少 user：该站不支持 /Users/Me，请在 extend 里补 user')
            raise
        try:
            data = json.loads(text)
        except Exception:
            raise RuntimeError('读取用户信息失败：上游返回的不是 JSON')
        uid = _text(data.get('Id'))
        if not uid:
            raise RuntimeError('缺少 user：/Users/Me 未返回 Id，请在 extend 里补 user')
        self.user = uid

    def _ensure_login(self):
        if not self.host:
            raise RuntimeError('缺少配置：extend 里请填写 host（或 server）')
        if self.token:
            self._resolve_user()
            return
        if self.username and self.password:
            self._login()
        elif self.username or self.password:
            raise RuntimeError('账号密码不完整：username 和 password 都要填')
        else:
            raise RuntimeError('缺少凭据：extend 里请配置 username/password 或 token/user')

    def _request(self, path, method='GET', body=None, timeout=_TIMEOUT):
        last = None
        relogin_tried = False
        self._ensure_login()
        attempts = max(1, len(self.servers)) + 2
        for _ in range(attempts):
            try:
                return self._request_once(path, method=method, body=body, timeout=timeout)
            except _AuthExpired as error:
                last = error
                if self.username and self.password and not relogin_tried:
                    relogin_tried = True
                    try:
                        self._login()
                        continue
                    except _RetryAnother as login_error:
                        last = login_error
                if not self._next_server():
                    break
            except _RetryAnother as error:
                last = error
                if not self._next_server():
                    break
        raise RuntimeError(str(last) if last else '请求失败')

    def _json(self, path, method='GET', body=None, timeout=_TIMEOUT):
        text = self._request(path, method=method, body=body, timeout=timeout)
        try:
            return json.loads(text)
        except Exception:
            raise RuntimeError('上游返回的不是 JSON：%s' % text.strip()[:120])

    def _cache_get(self, key):
        if self.cache_ttl <= 0:
            return None
        item = self._cache.get(key)
        if not item:
            return None
        if item[0] < time.time():
            self._cache.pop(key, None)
            return None
        return item[1]

    def _cache_set(self, key, value):
        if self.cache_ttl <= 0:
            return
        self._cache[key] = (time.time() + self.cache_ttl, value)

    def _image(self, item_id, tags, width=400):
        tag = _text((tags or {}).get('Primary'))
        if not tag:
            return ''
        return ('%s/emby/Items/%s/Images/Primary?maxWidth=%d&tag=%s&quality=90'
                % (self.host, item_id, width, tag))

    def _item(self, value):
        item_id = _text(value.get('Id'))
        name = _text(value.get('Name'))
        if not item_id or not name:
            return None
        out = {
            'vod_id': item_id,
            'vod_name': name,
            'vod_pic': self._image(item_id, value.get('ImageTags')),
            'vod_remarks': _text(value.get('ProductionYear')),
            'vod_year': _text(value.get('ProductionYear')),
            'vod_area': _text(value.get('Type')),
            'type_name': _text(value.get('Type')),
        }
        genres = value.get('Genres')
        if isinstance(genres, list) and genres:
            out['vod_type'] = ' / '.join(_text(g) for g in genres)
        return out

    def _items(self, values):
        out = []
        for value in (values if isinstance(values, list) else []):
            if not isinstance(value, dict):
                continue
            item = self._item(value)
            if item:
                out.append(item)
        return out

    def _libraries(self):
        cached = self._cache_get('views')
        if cached is not None:
            return cached
        self._ensure_login()
        data = self._json('/emby/Users/%s/Views' % self.user)
        rows = []
        for value in (data.get('Items') or []):
            if not isinstance(value, dict):
                continue
            name = _text(value.get('Name'))
            if any(skip in name for skip in _SKIP_LIBS):
                continue
            lib_id = _text(value.get('Id'))
            if not lib_id:
                continue
            rows.append({'type_id': lib_id, 'type_name': name})
        self._cache_set('views', rows)
        return rows

    def homeContent(self, filter=False):
        result = {'class': [], 'filters': {}, 'list': []}
        try:
            rows = self._libraries()
            result['class'] = rows

            result['list'] = [{'vod_id': row['type_id'],
                               'vod_name': row['type_name'],
                               'vod_pic': '',
                               'vod_remarks': '媒体库'} for row in rows]
        except Exception as error:
            self.last_error = str(error)
            result['msg'] = str(error)
        return result

    def homeVideoContent(self):
        try:
            return {'list': self.homeContent(False).get('list') or []}
        except Exception as error:
            return {'list': [], 'msg': str(error)}

    def categoryContent(self, tid, pg, filter=False, extend=None):
        page = max(1, int(pg or 1))
        tid = _text(tid)
        key = 'cat:%s:%d' % (tid, page)
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        try:
            start = (page - 1) * _PAGE_SIZE
            query = {
                'SortBy': 'DateLastContentAdded,SortName',
                'SortOrder': 'Descending',
                'IncludeItemTypes': 'Movie,Series',
                'Recursive': 'true',
                'Fields': 'BasicSyncInfo,CanDelete,Container,PrimaryImageAspectRatio,'
                          'ProductionYear,CommunityRating,Status,CriticRating,EndDate,Path',
                'StartIndex': start,
                'ParentId': tid,
                'EnableImageTypes': 'Primary,Backdrop,Thumb,Banner',
                'ImageTypeLimit': 1,
                'Limit': _PAGE_SIZE,
                'EnableUserData': 'true',
            }
            self._ensure_login()
            data = self._json('/emby/Users/%s/Items?%s'
                              % (self.user, urllib.parse.urlencode(query)))
            list_ = self._items(data.get('Items'))
            total = int(data.get('TotalRecordCount') or 0)
            pagecount = (total + _PAGE_SIZE - 1) // _PAGE_SIZE if total else page
            result = {'list': list_, 'page': page, 'pagecount': max(1, pagecount),
                      'limit': _PAGE_SIZE, 'total': total}
            self._cache_set(key, result)
            return result
        except Exception as error:
            self.last_error = str(error)
            return {'list': [], 'page': page, 'pagecount': page,
                    'limit': _PAGE_SIZE, 'total': 0, 'msg': str(error)}

    def _episodes(self, series_id):
        self._ensure_login()
        seasons = self._json('/emby/Shows/%s/Seasons?UserId=%s&Limit=1000'
                              % (series_id, self.user))
        pairs = []
        for season in (seasons.get('Items') or []):
            if not isinstance(season, dict):
                continue
            season_id = _text(season.get('Id'))
            season_name = _text(season.get('Name')).replace('#', '-').replace('$', '|').strip()
            if not season_id:
                continue
            query = {
                'SeasonId': season_id,
                'Fields': 'BasicSyncInfo,CanDelete,CommunityRating,PrimaryImageAspectRatio,'
                          'ProductionYear,Overview',
                'UserId': self.user,
                'Limit': 1000,
            }
            episodes = self._json('/emby/Shows/%s/Episodes?%s'
                                  % (series_id, urllib.parse.urlencode(query)))
            for episode in (episodes.get('Items') or []):
                if not isinstance(episode, dict):
                    continue
                ep_id = _text(episode.get('Id'))
                ep_name = _text(episode.get('Name')).strip()
                if not ep_id:
                    continue
                pairs.append(('%s|%s' % (season_name, ep_name), ep_id))
        return pairs

    def _children(self, parent_id):
        query = {
            'ParentId': parent_id,
            'Fields': 'BasicSyncInfo,CanDelete,Container,PrimaryImageAspectRatio,'
                      'ProductionYear,CommunityRating,CriticRating',
            'ImageTypeLimit': 1,
            'StartIndex': 0,
            'EnableUserData': 'true',
        }
        self._ensure_login()
        data = self._json('/emby/Users/%s/Items?%s'
                          % (self.user, urllib.parse.urlencode(query)))
        pairs = []
        for value in (data.get('Items') or []):
            if not isinstance(value, dict):
                continue
            child_id = _text(value.get('Id'))
            name = _text(value.get('Name')).replace('#', '-').replace('$', '|').strip()
            if child_id and name:
                pairs.append((name, child_id))
        return pairs

    def detailContent(self, ids):
        result = []
        try:
            if isinstance(ids, dict):
                vid = _text(ids.get('vod_id') or ids.get('id'))
            elif isinstance(ids, (list, tuple)):
                vid = _text(ids[0]) if ids else ''
            else:
                vid = _text(ids)
            if not vid:
                return {'list': []}
            cached = self._cache_get('detail:%s' % vid)
            if cached is not None:
                return {'list': [cached]}
            self._ensure_login()
            info = self._json('/emby/Users/%s/Items/%s' % (self.user, vid))
            pairs = []
            if not info.get('IsFolder'):
                pairs.append((_text(info.get('Name')).strip(), vid))
            elif _text(info.get('Type')) == 'Series':
                pairs = self._episodes(vid)
            else:
                pairs = self._children(vid)
            vod = {
                'vod_id': vid,
                'vod_name': _text(info.get('Name')),
                'vod_pic': self._image(vid, info.get('ImageTags')),
                'vod_remarks': _text(info.get('ProductionYear')),
                'vod_year': _text(info.get('ProductionYear')),
                'vod_area': _text(info.get('Type')),
                'vod_actor': '',
                'vod_director': '',
                'vod_content': _text(info.get('Overview')).replace('\xa0', ' ').strip()
                or '暂无简介',
                'type_name': _text(info.get('Type')),
                'vod_play_from': 'EMBY',
                'vod_play_url': '#'.join('%s$%s' % (name, ident) for name, ident in pairs),
            }
            genres = info.get('Genres')
            if isinstance(genres, list) and genres:
                vod['vod_type'] = ' / '.join(_text(g) for g in genres)
            self._cache_set('detail:%s' % vid, vod)
            result.append(vod)
            return {'list': result}
        except Exception as error:
            self.last_error = str(error)
            return {'list': result, 'msg': str(error)}

    def searchContent(self, key, quick=False, pg='1'):
        page = max(1, int(pg or 1))
        word = _text(key)
        if not word:
            return {'list': [], 'page': page, 'pagecount': 0, 'limit': 0, 'total': 0}
        cache_key = 'search:%s:%d' % (word, page)
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached
        try:
            start = (page - 1) * _SEARCH_SIZE
            query = {
                'SortBy': 'SortName',
                'SortOrder': 'Ascending',
                'Fields': 'BasicSyncInfo,CanDelete,Container,PrimaryImageAspectRatio,'
                          'ProductionYear,Status,EndDate',
                'StartIndex': start,
                'EnableImageTypes': 'Primary,Backdrop,Thumb',
                'ImageTypeLimit': 1,
                'Recursive': 'true',
                'SearchTerm': word,
                'GroupProgramsBySeries': 'true',
                'IncludeItemTypes': 'Movie,Series',
                'Limit': _SEARCH_SIZE,
            }
            self._ensure_login()
            data = self._json('/emby/Users/%s/Items?%s'
                              % (self.user, urllib.parse.urlencode(query)))
            list_ = self._items(data.get('Items'))
            total = int(data.get('TotalRecordCount') or len(list_))
            result = {'list': list_, 'page': page,
                      'pagecount': (total + _SEARCH_SIZE - 1) // _SEARCH_SIZE if total else page,
                      'limit': _SEARCH_SIZE, 'total': total}
            self._cache_set(cache_key, result)
            return result
        except Exception as error:
            self.last_error = str(error)
            return {'list': [], 'page': page, 'pagecount': page,
                    'limit': _SEARCH_SIZE, 'total': 0, 'msg': str(error)}

    def searchContentPage(self, key, quick=False, pg='1'):
        return self.searchContent(key, quick, pg)

    def _probe(self, url, strict=False):
        head = None
        ctype = ''
        status = 0
        try:
            parts = urllib.parse.urlsplit(url)
            target = urllib.parse.urlunsplit(('', '', parts.path, parts.query, ''))
            headers = self._media_headers(url)
            headers['Accept'] = '*/*'
            headers['Range'] = 'bytes=0-%d' % (_PROBE_BYTES - 1)
            conn = self._get_conn(_PROBE_TIMEOUT, url)
            conn.request('GET', target, headers=headers)
            resp = conn.getresponse()
            status = resp.status
            ctype = (resp.headers.get('Content-Type') or '').lower()
            head = resp.read(_PROBE_BYTES)
            length = resp.length
            if length is None or length > _PROBE_BYTES:

                self._drop_conn()
            try:
                resp.close()
            except Exception:
                pass
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                if strict:
                    return 'fail', 'HTTP %d（缓存直链失效）' % error.code
                return 'pass', 'HTTP %d（多半是鉴权/来源限制，交给播放器自己试）' % error.code
            return 'fail', '直链实测 HTTP %d' % error.code
        except Exception:

            self._drop_conn()
            try:
                req_headers = self._media_headers(url)
                req_headers['Accept'] = '*/*'
                req_headers['Range'] = 'bytes=0-%d' % (_PROBE_BYTES - 1)
                req = urllib.request.Request(url, headers=req_headers, method='GET')
                resp = urllib.request.urlopen(req, timeout=_PROBE_TIMEOUT, context=_SSL)
            except urllib.error.HTTPError as error:
                if error.code in (401, 403):
                    if strict:
                        return 'fail', 'HTTP %d（缓存直链失效）' % error.code
                    return 'pass', 'HTTP %d（多半是鉴权/来源限制，交给播放器自己试）' % error.code
                return 'fail', '直链实测 HTTP %d' % error.code
            except Exception as error2:
                if strict:
                    return 'fail', '直链实测异常：%s' % str(error2)[:80]
                return 'pass', '直链实测异常：%s' % str(error2)[:80]
            try:
                head = resp.read(_PROBE_BYTES)
                ctype = (resp.headers.get('Content-Type') or '').lower()
                status = resp.status
            finally:
                try:
                    resp.close()
                except Exception:
                    pass
        if status not in (200, 206):
            return 'fail', '直链实测 HTTP %d' % status
        if head[:7] == b'#EXTM3U':
            return 'ok', ''
        if head[4:8] == b'ftyp':
            return 'ok', ''
        if head[:4] == b'\x1a\x45\xdf\xa3':
            return 'ok', ''
        if head[:4] == b'\x00\x00\x00\x18' or head[:4] == b'\x00\x00\x00\x1c':
            return 'ok', ''
        if b'ftyp' in head[:64]:
            return 'ok', ''
        if 'mpegurl' in ctype or 'video/' in ctype or 'application/octet-stream' in ctype:
            return 'ok', ''
        return 'fail', '直链不是媒体流（Content-Type: %s）' % ctype[:40]

    def playerContent(self, flag, id, vipFlags=None):
        ident = _text(id)
        if '$' in ident:
            ident = ident.split('$')[-1]
        ident = ident.strip()
        if not ident:
            return {'parse': 0, 'playUrl': '', 'url': '', 'header': {}, 'msg': '播放 id 为空'}

        cached = self._url_cache.get(ident)
        if cached and (time.time() - cached[0]) < _URL_TTL:
            state, reason = self._probe(cached[1], strict=True)
            if state == 'ok':
                return {'parse': 0, 'playUrl': '', 'url': cached[1],
                        'header': self._media_headers(cached[1])}
            _log('缓存直链未通过实测（%s），重新取直链' % reason)
            self._url_cache.pop(ident, None)
        try:
            self._ensure_login()
        except Exception as error:
            self.last_error = str(error)
            return {'parse': 0, 'playUrl': '', 'url': '', 'header': {},
                    'msg': str(error)}
        info_url = ('%s/emby/Items/%s/PlaybackInfo?UserId=%s&IsPlayback=false'
                    '&AutoOpenLiveStream=false&StartTimeTicks=0&MaxStreamingBitrate=7000000'
                    % (self.host, ident, self.user))
        try:
            body = {
                'DeviceProfile': {
                    'DirectPlayProfiles': [
                        {'Container': 'mp4,m4v,mkv,hls,webm', 'Type': 'Video'}],
                    'TranscodingProfiles': [
                        {'Container': 'ts', 'Type': 'Video', 'Protocol': 'hls'}],
                }
            }
            data = self._json(info_url, method='POST', body=body)
            sources = data.get('MediaSources')
            if not sources:
                return {'parse': 1, 'playUrl': '', 'url': info_url,
                        'header': self._media_headers(), 'msg': '该条目没有可播放的媒体源'}
            source = sources[0]
            direct = _text(source.get('DirectStreamUrl'))
            path = _text(source.get('Path'))
            media_id = _text(source.get('Id'))
            url = ''
            if direct:
                url = _strip_auth_query(self._to_proxy(direct))
                if self._same_origin(url):
                    url = _with_token_query(url, self.token)
            elif _text(source.get('Protocol')).lower() == 'http' and path:
                url = _strip_auth_query(self._to_proxy(path))
                if self._same_origin(url):
                    url = _with_token_query(url, self.token)
            if not url:
                return {'parse': 1, 'playUrl': '', 'url': info_url,
                        'header': self._media_headers(), 'msg': '服务端未返回直链，交由解析处理'}
            state, reason = self._probe(url)
            if state == 'fail':

                fallback = _strip_auth_query(self._to_proxy(
                    '%s/emby/Videos/%s/stream?static=true&MediaSourceId=%s'
                    % (self.host, ident, media_id)))
                if self._same_origin(fallback):
                    fallback = _with_token_query(fallback, self.token)
                state2, reason2 = self._probe(fallback)
                if state2 == 'fail':
                    return {'parse': 0, 'playUrl': '', 'url': '', 'header': {},
                            'msg': reason or reason2 or '直链实测未通过'}
                url = fallback
                if state2 == 'pass':
                    _log('兜底直链实测未判定（%s），仍交给播放器' % reason2)
            elif state == 'pass':
                _log('直链实测未判定（%s），仍交给播放器' % reason)
            if url:
                self._url_cache[ident] = (time.time(), url)
            return {'parse': 0, 'playUrl': '', 'url': url,
                    'header': self._media_headers(url)}
        except Exception as error:
            self.last_error = str(error)
            return {'parse': 0, 'playUrl': '', 'url': '', 'header': {},
                    'msg': str(error)}

    def isVideoFormat(self, url):
        if not isinstance(url, str) or not url:
            return False
        try:
            path = urllib.parse.urlsplit(url).path.lower()
        except Exception:
            return False
        return path.endswith(('.m3u8', '.mp4', '.mkv', '.ts', '.webm', '.m4v'))

    def manualVideoCheck(self):
        return False

    def action(self, action):
        if action == 'version':
            return '%s %s' % (_SITE_NAME, _VERSION)
        return self.last_error if action == 'status' else ''

    def liveContent(self, url):
        return {}

    def localProxy(self, param):
        return [404, 'text/plain', '', {}, 0]

    def destroy(self):
        self._cache = {}
        self._url_cache = {}
        self._drop_conn()
