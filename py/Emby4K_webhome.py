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

# ============================================================================
# Emby4K WebHome Bridge (append-only extension for emby_home.html)
# ----------------------------------------------------------------------------
# 这一段追加在原版 Emby4K.py 末尾，不改动上面任何一行爬虫/播放逻辑。
# 作用：让 App 的 homePage 网页（emby_home.html）能读写 Emby 数据、触发播放。
#
# 链路：
#   emby_home.html --fm.req--> {App 本地网关}/proxy?do=py&siteKey=Emby4K&action=emby_bootstrap
#        -> Spider.localProxy() 识别 emby_* 动作，按需启动 127.0.0.1 随机端口 HTTP 服务
#        -> 返回 {base, token}
#   emby_home.html --fm.req(X-EM-Key)--> 127.0.0.1:{port}/api/*
#        -> 工作线程里调用 Spider._json / _request / playerContent
#   图片：/api/image?id=..&kind=Primary&tag=..&w=.. 由本机服务带 X-Emby-Token 回源并缓存
#
# 安全：本地服务只监听 127.0.0.1；bootstrap 需要与 HTML 共有的握手串；
#       所有 /api/* 需要 X-EM-Key（或 X-GV-Key / k=）会话令牌。
# ============================================================================

import hashlib
import os
import sys
import threading
import time
import urllib.parse

_EM_BRIDGE_VERSION = "1.0.0"
_EM_SITE_KEY = "Emby4K"
_EM_BOOT = "emby-webhome-4k9f2c7a1e5d8b3c6"
_EM_IMG_MAX_ENTRIES = 140
_EM_IMG_MAX_BYTES = 48 * 1024 * 1024

_EM_STATE = {
    "lock": threading.RLock(),
    "api_lock": threading.RLock(),
    "server": None,
    "port": 0,
    "token": "",
    "spider": None,
    "jobs": {},
    "img": {},
    "img_order": [],
    "img_bytes": 0,
    "cfg": {"libs": [], "hide": []},
    "views": {"key": "", "at": 0.0, "list": []},
}

_EM_FIELDS_LIST = (
    "ProductionYear,CommunityRating,PremiereDate,DateCreated,Genres,RunTimeTicks,Status,"
    "UserData,ImageTags,BackdropImageTags,SeriesPrimaryImageTag,SeriesId,ParentId,"
    "ParentBackdropItemId,ParentBackdropImageTag,SeriesName,ParentIndexNumber,IndexNumber,"
    "Path,Overview,ChildCount,RecursiveItemCount,OfficialRating,Taglines,OriginalTitle,ProviderIds"
)

_EM_SORTS = {
    "latest": ("DateLastContentAdded,SortName", "Descending"),
    "added": ("DateCreated,SortName", "Descending"),
    "name": ("SortName", "Ascending"),
    "year": ("ProductionYear,SortName", "Descending"),
    "rating": ("CommunityRating,SortName", "Descending"),
    "random": ("Random", "Descending"),
}

_EM_BASE_SPIDER = Spider


# ----------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------
def _em_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _em_int(value, default=0):
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except Exception:
        return default


def _em_float(value, default=0.0):
    try:
        if value is None or value == "":
            return default
        return float(value)
    except Exception:
        return default


def _em_quality(*parts):
    t = " ".join([_em_text(p) for p in parts if p]).lower()
    if not t:
        return ""
    if re.search(r"(2160p|(?<![a-z0-9])4k(?![a-z0-9])|uhd)", t):
        return "4K"
    if "1080p" in t or "1080i" in t:
        return "1080P"
    if "720p" in t:
        return "720P"
    if "480p" in t:
        return "480P"
    return ""


def _em_hdr(*parts):
    t = " ".join([_em_text(p) for p in parts if p]).lower()
    if not t:
        return ""
    if "dolby vision" in t or "dovi" in t or re.search(r"(?:^|[^a-z0-9])dv(?:$|[^a-z0-9])", t):
        return "DV"
    if "hdr10+" in t or "hdr10plus" in t:
        return "HDR10+"
    if "hdr10" in t:
        return "HDR10"
    if "hdr" in t:
        return "HDR"
    if "remux" in t:
        return "REMUX"
    return ""


def _em_params(param):
    if isinstance(param, str):
        try:
            param = json.loads(param)
        except Exception:
            param = {}
    if not isinstance(param, dict):
        return {}
    out = {}
    for k, v in param.items():
        try:
            out[str(k).lower()] = "" if v is None else str(v)
        except Exception:
            continue
    return out


def _em_reply(obj, code=200):
    try:
        body = json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:
        body = '{"ok":false,"error":"json encode failed"}'
    return [code, "application/json; charset=utf-8", body,
            {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}]


def _em_new_token():
    try:
        return os.urandom(20).hex()
    except Exception:
        return hashlib.md5(str(time.time()).encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------
# item normalization
# ----------------------------------------------------------------------------
def _em_norm_item(it, overview_limit=380):
    if not isinstance(it, dict):
        return None
    iid = _em_text(it.get("Id"))
    name = _em_text(it.get("Name"))
    if not iid or not name:
        return None
    itype = _em_text(it.get("Type"))

    tags = it.get("ImageTags") if isinstance(it.get("ImageTags"), dict) else {}
    p_tag = _em_text(tags.get("Primary"))
    p_id = iid
    if not p_tag:
        sid = _em_text(it.get("SeriesId"))
        stag = _em_text(it.get("SeriesPrimaryImageTag"))
        if sid and stag:
            p_id, p_tag = sid, stag

    b_tag = ""
    b_id = iid
    bts = it.get("BackdropImageTags")
    if isinstance(bts, list):
        for t in bts:
            if _em_text(t):
                b_tag = _em_text(t)
                break
    if not b_tag:
        pt = _em_text(it.get("ParentBackdropImageTag"))
        pid = (_em_text(it.get("ParentBackdropItemId"))
               or _em_text(it.get("SeriesId"))
               or _em_text(it.get("ParentId")))
        if pt and pid:
            b_id, b_tag = pid, pt

    ud = it.get("UserData") if isinstance(it.get("UserData"), dict) else {}
    played = bool(ud.get("Played"))
    pos = _em_int(ud.get("PlaybackPositionTicks"))
    ticks = _em_int(it.get("RunTimeTicks"))
    if not ticks and isinstance(it.get("MediaSources"), list) and it["MediaSources"]:
        ms0 = it["MediaSources"][0]
        if isinstance(ms0, dict):
            ticks = _em_int(ms0.get("RunTimeTicks"))
    pct = 0
    if pos > 0 and ticks > 0 and not played:
        pct = int(pos * 100 / ticks)
        if pct < 1:
            pct = 1
        if pct > 99:
            pct = 99

    path = _em_text(it.get("Path"))
    ov = _em_text(it.get("Overview")).replace("\xa0", " ").strip()
    if overview_limit and len(ov) > overview_limit:
        ov = ov[:overview_limit - 1].rstrip() + "…"

    genres = []
    if isinstance(it.get("Genres"), list):
        for g in it["Genres"]:
            g = _em_text(g)
            if g and g not in genres:
                genres.append(g)

    year = _em_int(it.get("ProductionYear")) or 0
    rating = _em_float(it.get("CommunityRating"))
    unplayed = ud.get("UnplayedItemCount")
    date_src = _em_text(it.get("PremiereDate")) or _em_text(it.get("DateCreated"))

    out = {
        "id": iid,
        "name": name,
        "type": itype,
        "year": year or None,
        "rating": round(rating, 1) if rating else None,
        "officialRating": _em_text(it.get("OfficialRating")),
        "genres": genres[:8],
        "runtime": int(round(ticks / 600000000.0)) if ticks else 0,
        "overview": ov,
        "played": played,
        "favorite": bool(ud.get("IsFavorite")),
        "progress": pct,
        "unplayed": _em_int(unplayed) if unplayed is not None else None,
        "series": _em_text(it.get("SeriesName")),
        "season": _em_int(it.get("ParentIndexNumber")) or None,
        "episode": _em_int(it.get("IndexNumber")) or None,
        "primary": {"id": p_id, "tag": p_tag} if p_tag else None,
        "backdrop": {"id": b_id, "tag": b_tag} if b_tag else None,
        "quality": _em_quality(name, path),
        "hdr": _em_hdr(name, path),
        "path": path,
        "date": date_src[:10],
        "status": _em_text(it.get("Status")),
        "childCount": _em_int(it.get("RecursiveItemCount") or it.get("ChildCount")),
    }
    return out


def _em_norm_list(values, overview_limit=380):
    out = []
    if not isinstance(values, list):
        return out
    for v in values:
        if isinstance(v, dict):
            item = _em_norm_item(v, overview_limit)
            if item:
                out.append(item)
    return out


# ----------------------------------------------------------------------------
# data access (all spider-touching calls hold _EM_STATE["api_lock"])
# ----------------------------------------------------------------------------
def _em_get(sp, path, params=None, timeout=25):
    if params:
        clean = {}
        for k, v in params.items():
            if v is None or v == "":
                continue
            clean[k] = v
        path = path + ("&" if "?" in path else "?") + urllib.parse.urlencode(clean)
    return sp._json(path, timeout=timeout)


_EM_LIB_CACHE_TTL = 60.0


def _em_list_params(extra=None, kind=None):
    p = {
        "IncludeItemTypes": "BoxSet" if kind == "boxsets" else "Movie,Series",
        "Recursive": "true",
        "Fields": _EM_FIELDS_LIST,
        "EnableImageTypes": "Primary,Backdrop,Thumb",
        "ImageTypeLimit": "1",
        "EnableUserData": "true",
    }
    if extra:
        p.update(extra)
    return p


def _em_cfg_tokens(value):
    """把 ext 里的 libs / hideLibs 拆成字符串列表（支持中英文逗号、分号、顿号、换行）。"""
    if isinstance(value, (list, tuple)):
        out = []
        for x in value:
            t = _em_text(x)
            if t:
                out.append(t)
        return out
    t = _em_text(value)
    if not t:
        return []
    return [x.strip() for x in re.split(r"[,\uFF0C;\uFF1B\u3001\n\r]+", t) if x.strip()]


def _em_load_cfg(extend):
    """读取站点 ext 里可选的分类配置（换 Emby 服时不必改 HTML）：

    - libs:      白名单 + 显示顺序；"库名" 或 "库名=显示名"；留空 = 显示服务器全部视频库
    - hideLibs:  隐藏指定库（名称包含即隐藏，也可填库 Id）
    """
    raw = extend
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except Exception:
            raw = {}
    cfg_libs = []
    cfg_hide = []
    if isinstance(raw, dict):
        libs_raw = raw.get("libs")
        if libs_raw is None:
            libs_raw = raw.get("embyLibs")
        if libs_raw is None:
            libs_raw = raw.get("emby_libs")
        items = list(libs_raw) if isinstance(libs_raw, (list, tuple)) else _em_cfg_tokens(libs_raw)
        for entry in items:
            t = _em_text(entry)
            if not t:
                continue
            src, alias = t, ""
            for sep in ("=", "->", "|"):
                if sep in t:
                    a, b = t.split(sep, 1)
                    src, alias = a.strip(), b.strip()
                    break
            if src:
                cfg_libs.append((src, alias))
        hide_raw = raw.get("hideLibs")
        if hide_raw is None:
            hide_raw = raw.get("hide_libs")
        cfg_hide = _em_cfg_tokens(hide_raw)
    with _EM_STATE["lock"]:
        _EM_STATE["cfg"] = {"libs": cfg_libs, "hide": cfg_hide}
        _EM_STATE["views"] = {"key": "", "at": 0.0, "list": []}


def _em_views(sp, force=False):
    cache_key = "%s|%s" % (_em_text(getattr(sp, "host", "")), _em_text(getattr(sp, "user", "")))
    with _EM_STATE["lock"]:
        cached = _EM_STATE.get("views") or {}
        if (not force and cached.get("key") == cache_key
                and (time.time() - (cached.get("at") or 0.0)) < _EM_LIB_CACHE_TTL):
            return [dict(x) for x in (cached.get("list") or [])]

    data = _em_get(sp, "/emby/Users/%s/Views" % urllib.parse.quote(sp.user or "", safe=""), timeout=15)
    raw = []
    for v in (data.get("Items") if isinstance(data, dict) else None) or []:
        if not isinstance(v, dict):
            continue
        name = _em_text(v.get("Name"))
        vid = _em_text(v.get("Id"))
        if not vid or not name:
            continue
        if any(s in name for s in _SKIP_LIBS):
            continue
        kind = _em_text(v.get("CollectionType")).lower()
        if kind in ("music", "books", "livetv", "playlists"):
            continue
        raw.append({"id": vid, "name": name, "kind": kind or "video"})

    with _EM_STATE["lock"]:
        cfg = _EM_STATE.get("cfg") or {}
    libs = list(cfg.get("libs") or [])
    hide = list(cfg.get("hide") or [])

    out = []
    if libs:
        for src, alias in libs:
            hit = None
            for r in raw:
                if r["id"] == src or r["name"] == src:
                    hit = r
                    break
            if hit is None or any(hit["id"] == o["id"] for o in out):
                continue
            out.append({"id": hit["id"], "name": alias or hit["name"], "kind": hit["kind"]})
        # 白名单一个都对不上（换了服务器 / 库名改过）时退回显示全部，避免页面没有分类
        if not out:
            out = [dict(r) for r in raw]
    else:
        out = [dict(r) for r in raw]

    if hide:
        out = [r for r in out if not any(h == r["id"] or h in r["name"] for h in hide)]

    with _EM_STATE["lock"]:
        _EM_STATE["views"] = {"key": cache_key, "at": time.time(), "list": [dict(x) for x in out]}
    return out


def _em_view_kind(sp, tid):
    tid = _em_text(tid)
    if not tid:
        return ""
    try:
        for v in _em_views(sp):
            if v.get("id") == tid:
                return _em_text(v.get("kind"))
    except Exception:
        pass
    return ""


def _em_home(sp):
    with _EM_STATE["api_lock"]:
        sp._ensure_login()
        uid = urllib.parse.quote(sp.user or "", safe="")
        views = _em_views(sp)

        resume = []
        try:
            d = _em_get(sp, "/emby/Users/%s/Items/Resume" % uid, {
                "Limit": "12", "Recursive": "true", "IncludeItemTypes": "Movie,Episode",
                "Fields": _EM_FIELDS_LIST, "EnableImageTypes": "Primary,Backdrop,Thumb",
                "ImageTypeLimit": "1", "EnableUserData": "true",
            }, timeout=20)
            resume = _em_norm_list(d.get("Items"), 160)
        except Exception:
            resume = []

        latest = []
        try:
            d = sp._json("/emby/Users/%s/Items/Latest?%s" % (uid, urllib.parse.urlencode({
                "Limit": "18", "IncludeItemTypes": "Movie,Series", "Fields": _EM_FIELDS_LIST,
                "EnableImageTypes": "Primary,Backdrop,Thumb", "ImageTypeLimit": "1",
                "EnableUserData": "true",
            })), timeout=25)
            raw = d if isinstance(d, list) else (d.get("Items") if isinstance(d, dict) else [])
            latest = _em_norm_list(raw, 380)
        except Exception:
            latest = []

        favorites = []
        try:
            d = _em_get(sp, "/emby/Users/%s/Items" % uid, _em_list_params({
                "Filters": "IsFavorite", "SortBy": "DateCreated,SortName",
                "SortOrder": "Descending", "Limit": "14",
            }))
            favorites = _em_norm_list(d.get("Items"), 200)
        except Exception:
            favorites = []

        rails = []
        for v in views[:5]:
            try:
                vkind = v.get("kind") or ""
                if vkind == "boxsets":
                    rails_params = {
                        "ParentId": v["id"], "SortBy": "SortName",
                        "SortOrder": "Ascending", "Limit": "16",
                    }
                else:
                    rails_params = {
                        "ParentId": v["id"], "SortBy": "DateLastContentAdded,SortName",
                        "SortOrder": "Descending", "Limit": "16",
                    }
                d = _em_get(sp, "/emby/Users/%s/Items" % uid, _em_list_params(rails_params, kind=vkind))
                items = _em_norm_list(d.get("Items"), 120)
            except Exception:
                items = []
            if items:
                rails.append({"tid": v["id"], "title": v["name"], "kind": v["kind"], "items": items})

        return {
            "views": views,
            "resume": resume,
            "latest": latest,
            "favorites": favorites,
            "rails": rails,
        }


def _em_category(sp, tid, page, sort, st, genre):
    page = max(1, _em_int(page, 1) or 1)
    limit = 30
    with _EM_STATE["api_lock"]:
        sp._ensure_login()
        uid = urllib.parse.quote(sp.user or "", safe="")
        kind = _em_view_kind(sp, tid)
        if kind == "boxsets":
            # 合集库没有“最近入库内容”字段，按名称/入库时间排序
            sb, so = {
                "added": ("DateCreated", "Descending"),
                "name": ("SortName", "Ascending"),
                "random": ("Random", "Descending"),
            }.get(sort or "", ("SortName", "Ascending"))
        else:
            sb, so = _EM_SORTS.get(sort or "", _EM_SORTS["latest"])
        params = _em_list_params({
            "SortBy": sb, "SortOrder": so,
            "StartIndex": (page - 1) * limit, "Limit": limit,
        }, kind=kind)
        if tid:
            params["ParentId"] = tid
        if st == "unwatched":
            params["Filters"] = "IsUnplayed"
        elif st == "watched":
            params["Filters"] = "IsPlayed"
        elif st == "favorite":
            params["Filters"] = "IsFavorite"
        elif st == "resume":
            params["Filters"] = "IsResumable"
        if genre:
            params["Genres"] = genre
        d = _em_get(sp, "/emby/Users/%s/Items" % uid, params, timeout=30)
        items = _em_norm_list(d.get("Items"), 300)
        total = _em_int(d.get("TotalRecordCount")) or len(items)
        pagecount = max(1, (total + limit - 1) // limit) if total else page
        return {"list": items, "page": page, "pagecount": pagecount, "total": total, "limit": limit}


def _em_filters(sp, tid):
    with _EM_STATE["api_lock"]:
        sp._ensure_login()
        kind = _em_view_kind(sp, tid)
        inc = "BoxSet" if kind == "boxsets" else "Movie,Series"
        data = None
        attempts = [
            ("/emby/Items/Filters2", {"UserId": sp.user, "ParentId": tid, "IncludeItemTypes": inc, "Recursive": "true"}),
            ("/emby/Items/Filters", {"UserId": sp.user, "ParentId": tid}),
        ]
        for path, params in attempts:
            try:
                d = _em_get(sp, path, params, timeout=15)
                if isinstance(d, dict) and ("Genres" in d or "Years" in d):
                    data = d
                    break
            except Exception:
                continue
        if data is None:
            data = {}

    genres = []
    for g in data.get("Genres") or []:
        n = _em_text(g.get("Name") if isinstance(g, dict) else g)
        if n and n not in genres:
            genres.append(n)
    years = []
    for y in data.get("Years") or []:
        ys = _em_text(y)
        if re.match(r"^\d{4}$", ys) and ys not in years:
            years.append(ys)
    years = sorted(years, reverse=True)[:16]
    return {"genres": genres[:32], "years": years}


def _em_search(sp, wd, page):
    page = max(1, _em_int(page, 1) or 1)
    limit = 36
    with _EM_STATE["api_lock"]:
        sp._ensure_login()
        uid = urllib.parse.quote(sp.user or "", safe="")
        params = {
            "SortBy": "SortName", "SortOrder": "Ascending",
            "Fields": _EM_FIELDS_LIST,
            "StartIndex": (page - 1) * limit,
            "EnableImageTypes": "Primary,Backdrop,Thumb", "ImageTypeLimit": "1",
            "Recursive": "true", "SearchTerm": wd, "GroupProgramsBySeries": "true",
            "IncludeItemTypes": "Movie,Series", "Limit": limit, "EnableUserData": "true",
        }
        d = _em_get(sp, "/emby/Users/%s/Items" % uid, params, timeout=25)
        items = _em_norm_list(d.get("Items"), 300)
        total = _em_int(d.get("TotalRecordCount")) or len(items)
        pagecount = max(1, (total + limit - 1) // limit) if total else page
        return {"list": items, "page": page, "pagecount": pagecount, "total": total, "limit": limit}


def _em_sources(info):
    out = []
    srcs = info.get("MediaSources") if isinstance(info.get("MediaSources"), list) else []
    for idx, s in enumerate(srcs):
        if not isinstance(s, dict):
            continue
        path = _em_text(s.get("Path"))
        fname = path.replace("\\", "/").split("/")[-1] if path else ""
        streams = s.get("MediaStreams") if isinstance(s.get("MediaStreams"), list) else []
        v = {}
        a = {}
        for st in streams:
            if not isinstance(st, dict):
                continue
            if not v and _em_text(st.get("Type")) == "Video":
                v = st
            if not a and _em_text(st.get("Type")) == "Audio":
                a = st
        w = _em_int(v.get("Width"))
        h = _em_int(v.get("Height"))
        res = ""
        if h >= 2000 or w >= 3800:
            res = "2160P"
        elif h >= 1000 or w >= 1900:
            res = "1080P"
        elif h >= 700:
            res = "720P"
        elif h > 0:
            res = "%dP" % h
        else:
            res = _em_quality(s.get("Name"), fname) or ""
            if res == "4K":
                res = "2160P"

        vcodec = _em_text(v.get("Codec")).upper()
        if _em_text(v.get("Profile")):
            vcodec = (vcodec + " " + _em_text(v.get("Profile"))).strip()
        hdr = _em_text(v.get("VideoRangeType")) or _em_text(v.get("VideoRange"))
        if hdr.lower() in ("sdr", ""):
            hdr = _em_hdr(s.get("Name"), fname)
        audio = ""
        if a:
            audio = _em_text(a.get("DisplayTitle")) or _em_text(a.get("Codec")).upper()
            if not audio and _em_text(a.get("Language")):
                audio = _em_text(a.get("Language")).upper()
        size = _em_int(s.get("Size"))
        bitrate = _em_int(s.get("Bitrate"))
        runtime = int(round(_em_int(s.get("RunTimeTicks")) / 600000000.0)) if _em_int(s.get("RunTimeTicks")) else 0
        if not runtime:
            runtime = int(round(_em_int(info.get("RunTimeTicks")) / 600000000.0)) if _em_int(info.get("RunTimeTicks")) else 0
        if not size and bitrate and runtime:
            size = int(bitrate * runtime * 60 / 8)
        out.append({
            "id": _em_text(s.get("Id")) or _em_text(info.get("Id")),
            "name": _em_text(s.get("Name")) or fname or ("版本 %d" % (idx + 1)),
            "file": fname,
            "path": path,
            "container": _em_text(s.get("Container")).upper(),
            "size": size,
            "bitrate": bitrate,
            "runtime": runtime,
            "resolution": res,
            "video": vcodec,
            "hdr": hdr,
            "audio": audio,
        })
    return out


def _em_detail(sp, vid):
    vid = vid.strip()
    if not vid:
        return None
    with _EM_STATE["api_lock"]:
        sp._ensure_login()
        uid = urllib.parse.quote(sp.user or "", safe="")
        try:
            info = sp._json("/emby/Users/%s/Items/%s" % (uid, urllib.parse.quote(vid, safe="")), timeout=25)
        except Exception:
            return None
        if not isinstance(info, dict) or not _em_text(info.get("Id")):
            return None

        base = _em_norm_item(info, 0)
        if not base:
            return None
        base["taglines"] = [_em_text(t) for t in (info.get("Taglines") or []) if _em_text(t)][:3]
        base["premiereDate"] = _em_text(info.get("PremiereDate"))[:10]
        base["dateCreated"] = _em_text(info.get("DateCreated"))[:10]
        base["sources"] = _em_sources(info)
        base["seasons"] = []
        base["children"] = []

        itype = _em_text(info.get("Type"))
        if itype == "Series":
            try:
                sdata = _em_get(sp, "/emby/Shows/%s/Seasons" % urllib.parse.quote(vid, safe=""), {
                    "UserId": sp.user,
                    "Fields": "ItemCounts,Overview,ProductionYear,RunTimeTicks,UserData,"
                              "ImageTags,BackdropImageTags,SeriesPrimaryImageTag,SeriesId,Path",
                }, timeout=25)
                for s in sdata.get("Items") or []:
                    if not isinstance(s, dict):
                        continue
                    sid = _em_text(s.get("Id"))
                    if not sid:
                        continue
                    season = _em_norm_item(s, 0) or {
                        "id": sid, "name": _em_text(s.get("Name")), "type": "Season",
                        "primary": None, "backdrop": None, "genres": [], "overview": "",
                        "played": False, "favorite": False, "progress": 0, "runtime": 0,
                        "year": _em_int(s.get("ProductionYear")) or None,
                        "season": _em_int(s.get("IndexNumber")) or None, "episode": None,
                        "series": base.get("name"), "quality": "", "hdr": "",
                        "unplayed": None, "rating": None, "path": "",
                    }
                    eps = []
                    try:
                        edata = _em_get(sp, "/emby/Shows/%s/Episodes" % urllib.parse.quote(vid, safe=""), {
                            "SeasonId": sid, "UserId": sp.user, "Fields": _EM_FIELDS_LIST,
                            "EnableUserData": "true", "Limit": "2000",
                        }, timeout=30)
                        eps = _em_norm_list(edata.get("Items"), 260)
                    except Exception:
                        eps = []
                    season["episodes"] = eps
                    base["seasons"].append(season)
            except Exception:
                base["seasons"] = []
        elif itype in ("Season", "Folder", "BoxSet", "CollectionFolder") or (
                info.get("IsFolder") and itype not in ("Series", "Season")):
            try:
                cdata = _em_get(sp, "/emby/Users/%s/Items" % uid, {
                    "ParentId": vid, "Recursive": "false", "Fields": _EM_FIELDS_LIST,
                    "EnableUserData": "true", "ImageTypeLimit": "1",
                    "EnableImageTypes": "Primary,Backdrop,Thumb",
                    "SortBy": "SortName", "SortOrder": "Ascending", "Limit": "500",
                }, timeout=25)
                base["children"] = _em_norm_list(cdata.get("Items"), 160)
            except Exception:
                base["children"] = []
        return base


def _em_resolve_source(sp, item_id, source_id):
    uid = _em_text(sp.user)
    qs = {
        "UserId": uid, "IsPlayback": "true", "AutoOpenLiveStream": "true",
        "StartTimeTicks": "0", "MaxStreamingBitrate": "140000000",
    }
    body = {
        "DeviceProfile": {
            "DirectPlayProfiles": [
                {"Container": "mp4,m4v,mkv,hls,webm,ts,iso", "Type": "Video"}],
            "TranscodingProfiles": [
                {"Container": "ts", "Type": "Video", "Protocol": "hls"}],
        }
    }
    if source_id:
        qs["MediaSourceId"] = source_id
        body["MediaSourceId"] = source_id
    data = sp._json(
        "/emby/Items/%s/PlaybackInfo?%s" % (
            urllib.parse.quote(item_id, safe=""), urllib.parse.urlencode(qs)),
        method="POST", body=body, timeout=20)
    sources = data.get("MediaSources") if isinstance(data, dict) else None
    if not isinstance(sources, list) or not sources:
        return ""
    source = None
    if source_id:
        for s in sources:
            if isinstance(s, dict) and _em_text(s.get("Id")) == source_id:
                source = s
                break
    if source is None:
        source = sources[0] if isinstance(sources[0], dict) else {}
    direct = _em_text(source.get("DirectStreamUrl"))
    path = _em_text(source.get("Path"))
    url = ""
    if direct:
        url = _strip_auth_query(sp._to_proxy(direct))
    if not url and path and _em_text(source.get("Protocol")).lower() == "http":
        url = _strip_auth_query(sp._to_proxy(path))
    if not url:
        fallback = "%s/emby/Videos/%s/stream?static=true&MediaSourceId=%s" % (
            sp.host, urllib.parse.quote(item_id, safe=""),
            urllib.parse.quote(_em_text(source.get("Id")) or source_id, safe=""))
        url = _strip_auth_query(sp._to_proxy(fallback))
    if url and sp._same_origin(url):
        url = _with_token_query(url, sp.token)
    return url


def _em_resolve_play(sp, flag, pid, source_id):
    with _EM_STATE["api_lock"]:
        sp._ensure_login()
        if source_id:
            try:
                url = _em_resolve_source(sp, pid, source_id)
            except Exception:
                url = ""
            if url:
                hdr = {}
                try:
                    hdr = dict((str(k), str(v)) for k, v in sp._media_headers(url).items())
                except Exception:
                    hdr = {}
                return {"url": url, "playUrl": "", "header": hdr, "parse": 0,
                        "format": "", "msg": ""}
        res = sp.playerContent(flag, pid, None)
        if not isinstance(res, dict):
            res = {"url": "" if res is None else str(res)}
        hdr = res.get("header") if isinstance(res.get("header"), dict) else {}
        return {
            "url": str(res.get("url") or ""),
            "playUrl": str(res.get("playUrl") or ""),
            "header": dict((str(k), str(v)) for k, v in hdr.items()),
            "parse": res.get("parse", 0),
            "format": str(res.get("format") or ""),
            "msg": str(res.get("msg") or ""),
        }


def _em_set_flag(sp, kind, item_id, on):
    with _EM_STATE["api_lock"]:
        sp._ensure_login()
        base = "FavoriteItems" if kind == "favorite" else "PlayedItems"
        path = "/emby/Users/%s/%s/%s" % (
            urllib.parse.quote(sp.user or "", safe=""), base,
            urllib.parse.quote(item_id, safe=""))
        sp._request(path, method=("POST" if on else "DELETE"), timeout=15)
        return True


# ----------------------------------------------------------------------------
# image proxy (token-authenticated + in-memory cache)
# ----------------------------------------------------------------------------
def _em_fresh_conn(sp, timeout=20):
    parts = urllib.parse.urlsplit(sp.host or "")
    scheme = (parts.scheme or "http").lower()
    hostname = parts.hostname or ""
    port = parts.port or (443 if scheme == "https" else 80)
    if scheme == "https":
        return http.client.HTTPSConnection(hostname, port, context=_SSL, timeout=timeout)
    return http.client.HTTPConnection(hostname, port, timeout=timeout)


def _em_ensure_login(sp):
    if sp.token and sp.user:
        return
    with _EM_STATE["api_lock"]:
        sp._ensure_login()


def _em_img_get(key):
    with _EM_STATE["lock"]:
        return _EM_STATE["img"].get(key)


def _em_img_put(key, ctype, data):
    if not data or len(data) > 3 * 1024 * 1024:
        return
    with _EM_STATE["lock"]:
        img = _EM_STATE["img"]
        if key in img:
            return
        order = _EM_STATE["img_order"]
        img[key] = (ctype, data)
        order.append(key)
        _EM_STATE["img_bytes"] += len(data)
        while order and (len(order) > _EM_IMG_MAX_ENTRIES
                         or _EM_STATE["img_bytes"] > _EM_IMG_MAX_BYTES):
            old = order.pop(0)
            val = img.pop(old, None)
            if val:
                _EM_STATE["img_bytes"] -= len(val[1])
        if _EM_STATE["img_bytes"] < 0:
            _EM_STATE["img_bytes"] = 0


# ----------------------------------------------------------------------------
# local HTTP server
# ----------------------------------------------------------------------------
def _em_build_handler():
    try:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    except Exception:
        from http.server import BaseHTTPRequestHandler
        ThreadingHTTPServer = None
    try:
        import hmac as _hmac
    except Exception:
        _hmac = None

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "Emby4KWebHome/" + _EM_BRIDGE_VERSION

        def log_message(self, fmt, *args):
            return

        def _send(self, code, body, mime="application/json; charset=utf-8"):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-EM-Key, X-GV-Key")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.end_headers()
            try:
                self.wfile.write(body)
            except Exception:
                pass

        def _send_bytes(self, ctype, body):
            self.send_response(200)
            self.send_header("Content-Type", ctype or "image/jpeg")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=86400, immutable")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                self.wfile.write(body)
            except Exception:
                pass

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False, default=str)
            self._send(code, body)

        def _authed(self, q):
            token = str(_EM_STATE.get("token") or "")
            if not token:
                return False
            got = str(self.headers.get("X-EM-Key") or self.headers.get("X-GV-Key") or "")
            if not got:
                vals = q.get("k") or []
                got = str(vals[0]) if vals else ""
            if not got:
                return False
            if _hmac is not None:
                try:
                    return _hmac.compare_digest(got, token)
                except Exception:
                    return False
            return got == token

        def _spider(self):
            sp = _EM_STATE.get("spider")
            if sp is None:
                raise RuntimeError("蜘蛛尚未初始化")
            return sp

        def _run(self, fn):
            t0 = time.time()
            data = fn()
            return data, round(time.time() - t0, 3)

        def do_OPTIONS(self):
            self._send(200, b"")

        def do_GET(self):
            try:
                parts = urllib.parse.urlsplit(self.path)
                q = urllib.parse.parse_qs(parts.query)
                if not self._authed(q):
                    return self._json({"ok": False, "error": "unauthorized"}, 401)
                if parts.path == "/api/image":
                    return self._image(q)
                self._route_get(parts.path, q)
            except Exception as exc:
                try:
                    self._json({"ok": False, "error": str(exc)[:300] or "internal error"}, 500)
                except Exception:
                    pass

        def do_POST(self):
            try:
                parts = urllib.parse.urlsplit(self.path)
                q = urllib.parse.parse_qs(parts.query)
                if not self._authed(q):
                    return self._json({"ok": False, "error": "unauthorized"}, 401)
                body = {}
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except Exception:
                    n = 0
                if 0 < n <= 262144:
                    raw = self.rfile.read(n)
                    try:
                        obj = json.loads(raw.decode("utf-8", "ignore") or "{}")
                        if isinstance(obj, dict):
                            body = obj
                    except Exception:
                        body = {}
                if parts.path == "/api/play/start":
                    return self._play_start(body, q)
                if parts.path == "/api/flag":
                    return self._flag(body)
                return self._json({"ok": False, "error": "not found"}, 404)
            except Exception as exc:
                try:
                    self._json({"ok": False, "error": str(exc)[:300] or "internal error"}, 500)
                except Exception:
                    pass

        # ---- routes ----------------------------------------------------
        def _route_get(self, path, q):
            sp = self._spider()

            def first(name, default=""):
                vals = q.get(name) or []
                return str(vals[0]) if vals else default

            if path == "/api/health":
                return self._json({
                    "ok": True, "local": True, "bridge": _EM_BRIDGE_VERSION,
                    "siteKey": _EM_SITE_KEY,
                    "python": "%d.%d" % (sys.version_info[0], sys.version_info[1]),
                })

            if path == "/api/diag":
                info = {
                    "bridge": _EM_BRIDGE_VERSION,
                    "python": sys.version.split()[0],
                    "host": _em_text(getattr(sp, "host", "")),
                    "hasUser": bool(getattr(sp, "user", "")),
                    "hasToken": bool(getattr(sp, "token", "")),
                    "cacheImages": len(_EM_STATE.get("img") or {}),
                }
                return self._json({"ok": True, "data": info})

            if path == "/api/home":
                data, cost = self._run(lambda: _em_home(sp))
                return self._json({"ok": True, "cost": cost, "data": data})

            if path == "/api/category":
                tid = first("tid")
                page = first("page", "1") or "1"
                sort = first("sort", "latest")
                st = first("state", "all")
                genre = first("genre")
                data, cost = self._run(lambda: _em_category(sp, tid, page, sort, st, genre))
                return self._json({"ok": True, "cost": cost, "data": data})

            if path == "/api/filters":
                tid = first("tid")
                data, cost = self._run(lambda: _em_filters(sp, tid))
                return self._json({"ok": True, "cost": cost, "data": data})

            if path == "/api/search":
                wd = first("wd")
                page = first("page", "1") or "1"
                if not wd:
                    return self._json({"ok": True, "cost": 0,
                                       "data": {"list": [], "page": 1, "pagecount": 0, "total": 0}})
                data, cost = self._run(lambda: _em_search(sp, wd, page))
                return self._json({"ok": True, "cost": cost, "data": data})

            if path == "/api/detail":
                vid = first("id")
                data, cost = self._run(lambda: _em_detail(sp, vid))
                if not data:
                    return self._json({"ok": False, "error": "未找到该条目，可能已被移除或没有访问权限"}, 404)
                return self._json({"ok": True, "cost": cost, "data": data})

            if path == "/api/play/status":
                job = first("job")
                with _EM_STATE["lock"]:
                    info = _EM_STATE["jobs"].get(job)
                    snap = dict(info) if isinstance(info, dict) else None
                if snap is None:
                    return self._json({"ok": False, "error": "解析任务不存在或已过期"}, 404)
                now = time.time()
                snap["elapsed"] = round((snap.get("t1") or now) - (snap.get("t0") or now), 1)
                return self._json({"ok": True, "job": snap})

            return self._json({"ok": False, "error": "not found"}, 404)

        def _flag(self, body):
            kind = str(body.get("kind") or "")
            pid = str(body.get("id") or "")
            on = bool(body.get("on"))
            if kind not in ("favorite", "played") or not pid:
                return self._json({"ok": False, "error": "参数不正确"}, 400)
            sp = self._spider()
            _em_set_flag(sp, kind, pid, on)
            return self._json({"ok": True, "data": {"id": pid, kind: on}})

        def _play_start(self, body, q):
            flag = str(body.get("flag") or "EMBY")
            pid = str(body.get("id") or "")
            source_id = str(body.get("sourceId") or "")
            if not pid:
                return self._json({"ok": False, "error": "缺少播放 ID"}, 400)
            sp = self._spider()
            jid = (os.urandom(6).hex()
                   if hasattr(os, "urandom") else str(int(time.time() * 1000)))
            now = time.time()
            with _EM_STATE["lock"]:
                jobs = _EM_STATE["jobs"]
                if len(jobs) > 80:
                    for k in list(jobs.keys()):
                        if jobs[k].get("state") != "running" and now - jobs[k].get("t0", now) > 300:
                            jobs.pop(k, None)
                    if len(jobs) > 120:
                        for k in sorted(jobs, key=lambda x: jobs[x].get("t0", 0))[:60]:
                            if jobs[k].get("state") != "running":
                                jobs.pop(k, None)
                jobs[jid] = {"state": "running", "t0": now, "t1": 0,
                             "flag": flag, "result": None, "error": ""}

            def work():
                try:
                    out = _em_resolve_play(sp, flag, pid, source_id)
                    with _EM_STATE["lock"]:
                        j = _EM_STATE["jobs"].get(jid)
                        if j is not None:
                            j["state"] = "done"
                            j["result"] = out
                            j["t1"] = time.time()
                except Exception as exc:
                    with _EM_STATE["lock"]:
                        j = _EM_STATE["jobs"].get(jid)
                        if j is not None:
                            j["state"] = "error"
                            j["error"] = str(exc)[:240]
                            j["t1"] = time.time()

            try:
                threading.Thread(target=work, name="emby-play", daemon=True).start()
            except Exception as exc:
                return self._json({"ok": False, "error": "无法启动解析线程: %s" % exc}, 500)
            return self._json({"ok": True, "job": jid})

        def _image(self, q):
            def first(name, default=""):
                vals = q.get(name) or []
                return str(vals[0]) if vals else default

            iid = first("id")
            kind = first("kind", "Primary") or "Primary"
            if kind not in ("Primary", "Backdrop", "Thumb", "Logo", "Banner"):
                kind = "Primary"
            tag = first("tag")
            try:
                w = int(float(first("w", "420") or "420"))
            except Exception:
                w = 420
            w = max(48, min(2400, w))
            if not iid:
                return self._json({"ok": False, "error": "missing id"}, 400)
            key = (iid, kind, tag, w)
            hit = _em_img_get(key)
            if hit is not None:
                return self._send_bytes(hit[0], hit[1])
            sp = self._spider()
            try:
                _em_ensure_login(sp)
            except Exception as exc:
                return self._json({"ok": False, "error": str(exc)[:160]}, 503)
            path = "/emby/Items/%s/Images/%s" % (urllib.parse.quote(iid, safe=""), kind)
            qs = {"maxWidth": str(w), "quality": "90"}
            if tag:
                qs["tag"] = tag
            path = path + "?" + urllib.parse.urlencode(qs)
            base_path = getattr(sp, "_basePath", "") or ""
            if base_path and not path.startswith(base_path + "/"):
                path = base_path + path
            status = 0
            ctype = "image/jpeg"
            body = b""
            try:
                conn = _em_fresh_conn(sp, 20)
                headers = {
                    "User-Agent": _UA,
                    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                    "Referer": (sp.host or "") + "/",
                    "X-Emby-Token": str(sp.token or ""),
                    "Accept-Encoding": "identity",
                }
                conn.request("GET", path, headers=headers)
                resp = conn.getresponse()
                status = resp.status
                ctype = resp.getheader("Content-Type") or ctype
                body = resp.read()
                try:
                    conn.close()
                except Exception:
                    pass
            except Exception:
                status = 0
            if status == 200 and body:
                _em_img_put(key, ctype, body)
                return self._send_bytes(ctype, body)
            return self._json({"ok": False, "error": "image unavailable", "status": status}, 404)

    return Handler, ThreadingHTTPServer


def _em_ensure_server(spider):
    with _EM_STATE["lock"]:
        _EM_STATE["spider"] = spider
        if _EM_STATE.get("server") is not None:
            return _EM_STATE["port"], _EM_STATE["token"]
        Handler, ThreadingHTTPServer = _em_build_handler()
        if ThreadingHTTPServer is not None:
            srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        else:
            try:
                from socketserver import ThreadingMixIn
                from http.server import HTTPServer

                class _TS(ThreadingMixIn, HTTPServer):
                    daemon_threads = True
                    allow_reuse_address = True
                srv = _TS(("127.0.0.1", 0), Handler)
            except Exception:
                from http.server import HTTPServer
                srv = HTTPServer(("127.0.0.1", 0), Handler)
        srv.daemon_threads = True
        try:
            srv.allow_reuse_address = True
        except Exception:
            pass
        port = int(srv.server_address[1])
        token = _em_new_token()
        _EM_STATE["server"] = srv
        _EM_STATE["port"] = port
        _EM_STATE["token"] = token
        th = threading.Thread(target=srv.serve_forever,
                              kwargs={"poll_interval": 0.25},
                              name="emby-webhome-http", daemon=True)
        th.start()
        return port, token


def _em_handle_action(spider, p):
    act = p.get("action", "")
    if act == "emby_ping":
        return _em_reply({
            "ok": True, "local": True, "bridge": _EM_BRIDGE_VERSION,
            "siteKey": _EM_SITE_KEY, "python": sys.version.split()[0],
            "runtimeReady": True,
        })
    if act == "emby_bootstrap":
        boot = p.get("boot") or p.get("x-emby-home") or p.get("x-em-home") or ""
        try:
            import hmac as _hm
            good = _hm.compare_digest(boot, _EM_BOOT)
        except Exception:
            good = boot == _EM_BOOT
        if not good:
            return _em_reply({"ok": False, "error": "握手被拒绝"}, 403)
        port, token = _em_ensure_server(spider)
        return _em_reply({
            "ok": True, "local": True,
            "base": "http://127.0.0.1:%d" % port,
            "token": token, "bridge": _EM_BRIDGE_VERSION,
            "siteKey": _EM_SITE_KEY, "python": sys.version.split()[0],
        })
    return _em_reply({"ok": False, "error": "未知操作"}, 404)


class Spider(_EM_BASE_SPIDER):
    """在原 Spider 上只重写 init / localProxy：emby_* 走网页桥接，其余原样交还。"""

    def init(self, extend=""):
        out = _EM_BASE_SPIDER.init(self, extend)
        try:
            _em_load_cfg(extend)
        except Exception:
            pass
        return out

    def localProxy(self, param):
        try:
            p = _em_params(param)
            act = p.get("action", "")
            if act.startswith("emby_"):
                return _em_handle_action(self, p)
        except Exception as exc:
            try:
                return _em_reply({"ok": False,
                                  "error": "bridge error: %s" % str(exc)[:160]}, 500)
            except Exception:
                pass
        return _EM_BASE_SPIDER.localProxy(self, param)

    def proxy(self, params):
        return self.localProxy(params)


# ==== EMBY4K WEBHOME BRIDGE END ====
