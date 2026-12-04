/** 2026-11-07: QQ/KG use the supplied Molan 2.4.0; other platforms retain 2.3.5.
 * Site key, bootstrap handshake, download and legacy fallback APIs stay compatible.
 * Historical release notes follow. */
/**
 */

var BRIDGE_VERSION = '0.2.8-js-molan-236';
var SERVICE_NAME = 'qq-local-resolver';
var SITE_KEY = 'qq_local_molan_a01';
var _BOOT = 'qql-molan-a01-daef1365bac3426e83557dcb70f54612';

var DESKTOP_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36';
var MOBILE_UA = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36';
var QQ_REFERER = 'https://y.qq.com/';
var TANG_API = 'https://tang.api.s01s.cn/music_open_api.php';
var CHANGQING_QQ = [
  'https://music.haitangw.cc/kgqq1/qq.php',
  'https://musicapi.haitangw.net/kgqq1/qq.php',
  'https://music.nxinxz.com/kgqq/tx.php',
  'http://175.27.166.236/kgqq1/qq.php'
];

/* 玉宁熙 QQ flac-only（Hei Music / LX 内置 key；勿用于 320k） */
var YNX_QQ_API = 'https://api-v2.yuafeng.cn/API/qqmusic.php';
var YNX_APIKEY = '3ff23523e47465224a3f48579acf41f241540ce04b6cc0b94164f37a5b6299d5';

var siteKey = SITE_KEY;
var options = '';
var runtime = null;

function StaleSession(message) {
  this.name = 'StaleSession';
  this.message = String(message || '播放队列已切换');
}
function ResolveUnavailable(message) {
  this.name = 'ResolveUnavailable';
  this.message = String(message || '没有找到可用QQ音源');
}
function TransientResolveError(message) {
  this.name = 'TransientResolveError';
  this.message = String(message || '网络暂不可用');
}

function nowSec() { return Date.now() / 1000; }

function randomHex(bytes) {
  var out = '';
  for (var i = 0; i < bytes; i++) {
    var n = Math.floor(Math.random() * 256);
    out += (n < 16 ? '0' : '') + n.toString(16);
  }
  return out;
}

function randomTokenUrlSafe(bytes) {
  var alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
  var out = '';
  var count = Math.max(16, bytes || 32);
  for (var i = 0; i < count; i++) {
    out += alphabet.charAt(Math.floor(Math.random() * alphabet.length));
  }
  return out;
}

function isHttp(value) {
  try {
    var text = String(value || '').trim();
    if (!text) return false;
    return /^https?:\/\//i.test(text);
  } catch (e) {
    return false;
  }
}

function extractUrl(value, depth) {
  depth = depth || 0;
  if (depth > 6) return '';
  if (typeof value === 'string') return isHttp(value) ? value.trim() : '';
  if (Array.isArray(value)) {
    for (var i = 0; i < value.length; i++) {
      var found = extractUrl(value[i], depth + 1);
      if (found) return found;
    }
    return '';
  }
  if (!value || typeof value !== 'object') return '';
  var keys = [
    'url', 'play_url', 'playUrl', 'song_play_url_sq', 'song_play_url_hq', 'song_play_url',
    'backup_url', 'backupUrl', 'mp3Url', 'music_url', 'music', 'src', 'audioUrl', 'audio_url', 'purl'
  ];
  for (var k = 0; k < keys.length; k++) {
    var hit = extractUrl(value[keys[k]], depth + 1);
    if (hit) return hit;
  }
  var nests = ['data', 'result', 'info', 'song', 'req_0', 'midurlinfo'];
  for (var n = 0; n < nests.length; n++) {
    var nested = extractUrl(value[nests[n]], depth + 1);
    if (nested) return nested;
  }
  return '';
}

function forceHttpsPlayUrl(value) {
  value = String(value || '').trim();
  if (!value) return '';
  if (/^http:\/\/(?:\d{1,3}(?:\.\d{1,3}){3}|localhost|\[[^\]]*\])(?::\d+)?(?:[\/?#]|$)/i.test(value)) return value;
  if (/^http:\/\//i.test(value)) return 'https://' + value.slice(7);
  return value;
}

function mediaUrl(value) {
  value = String(value || '').trim();
  if (!isHttp(value)) return '';
  if (/C400|RS02|try[_-]?url|preview|tsmusic|onlyplay/i.test(value)) return '';
  return forceHttpsPlayUrl(value);
}

function safeSongMid(value) {
  value = String(value || '').trim();
  if (!value || value.length > 64) return '';
  if (!/^[0-9A-Za-z_-]+$/.test(value)) return '';
  if (/^(ne_|kg_|mg_|kw_)/i.test(value)) return '';
  return value;
}

function safeKgHash(value) {
  value = String(value || '').trim().replace(/^kg_/i, '').toUpperCase();
  if (!value || value.length > 128) return '';
  for (var i = 0; i < value.length; i++) {
    var ch = value.charAt(i);
    if (!((ch >= '0' && ch <= '9') || (ch >= 'A' && ch <= 'F'))) return '';
  }
  return value;
}

function safeTrackId(value) {
  value = String(value || '').trim();
  if (!value || value.length > 128) return '';
  if (/^kg_/i.test(value)) {
    return safeKgHash(value) ? value : '';
  }
  if (/^[0-9A-Fa-f]{32}$/.test(value)) return value.toUpperCase();
  if (/^(ne|kw|mg)_[0-9A-Za-z]{1,64}$/i.test(value)) return value;
  return safeSongMid(value);
}

function songPlatform(song) {
  var src = String((song && (song.source || song.platform)) || '').toLowerCase();
  if (src === 'kugou' || src === 'kg') return 'kg';
  var mid = String((song && (song.songmid || song.id)) || '');
  if (/^kg_/i.test(mid)) return 'kg';
  return 'qq';
}

function kgSongOf(song) {
  var hash = safeKgHash((song && (song.hash || song.kgHash)) || '');
  if (!hash) hash = safeKgHash((song && (song.songmid || song.id)) || '');
  return {
    hash: hash,
    name: String((song && (song.name || song.title)) || ''),
    singer: String((song && (song.singer || song.artist)) || ''),
    artist: String((song && (song.singer || song.artist)) || ''),
    albumId: String((song && (song.albumId || song.albumid || song.kgAlbumId)) || ''),
    hqHash: safeKgHash((song && (song.hqHash || song.hash320)) || ''),
    sqHash: safeKgHash((song && (song.sqHash || song.hashflac)) || ''),
    hrHash: safeKgHash((song && (song.hrHash || song.hashhigh)) || '')
  };
}

function kgActualQuality(url) {
  var text = String(url || '').toLowerCase();
  var path = text.split('?')[0];
  var lossless = /\.(flac|ape|wav)$/.test(path);
  if (/viper_clear|viper_atmos|quclear|quatmos/.test(text)) return 'master';
  if (text.indexOf('quhigh') >= 0 && lossless) return 'hires';
  if (text.indexOf('quflac') >= 0 || lossless) return 'flac';
  if (/quhigh|qu320|_320/.test(text)) return '320k';
  return '128k';
}

function kgAcceptQuality(requested, url) {
  var actual = kgActualQuality(url);
  var wantsLossless = /flac|hires|lossless|master|24/.test(String(requested || '').toLowerCase());
  if (wantsLossless && ['master', 'hires', 'flac'].indexOf(actual) < 0) return '';
  return actual;
}

function kgQualityOrder(quality, table) {
  quality = String(quality || 'HQ').toUpperCase();
  return (table[quality] || table.HQ).slice();
}

function absoluteHttpUrl(base, raw) {
  raw = String(raw || '').trim();
  if (!raw) return '';
  if (raw.indexOf('//') === 0) return 'https:' + raw;
  if (isHttp(raw)) return raw;
  if (raw.charAt(0) === '/') {
    var m = /^https?:\/\/[^\/?#]+/i.exec(String(base || ''));
    return m ? (m[0] + raw) : '';
  }
  return String(base || '').replace(/\/?$/, '/') + raw.replace(/^\.\//, '');
}

function base64Decode(str) {
  str = String(str || '').replace(/[\r\n\s]/g, '');
  if (typeof atob === 'function') { try { return atob(str); } catch (e) {} }
  var chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  var out = '', buf = 0, bits = 0;
  for (var i = 0; i < str.length; i++) {
    var c = str.charAt(i);
    if (c === '=') break;
    var v = chars.indexOf(c);
    if (v < 0) continue;
    buf = (buf << 6) | v;
    bits += 6;
    if (bits >= 8) { bits -= 8; out += String.fromCharCode((buf >> bits) & 0xff); }
  }
  return out;
}
function decodeMusicdlKey(v) { try { return base64Decode(String(v || '').slice(14)); } catch (e) { return ''; } }
function shuffledCopy(list) {
  var out = (list || []).slice();
  for (var i = out.length - 1; i > 0; i--) {
    var j = Math.floor(Math.random() * (i + 1)), tmp = out[i];
    out[i] = out[j]; out[j] = tmp;
  }
  return out;
}
var AK317_KEYS = [
  'charlespikachuUE9WTUhLSklYOEE3SUdIMkZNMVA=',
  'charlespikachuWE1VS0lBSjNQOExQWDNQOTcxS1U=',
  'charlespikachuN0tUSTUyVDdWTE9EUjZTVDM3UFQ='
];
var XIANYUW_KEYS = [
  'charlespikachuc2stMDE0YWQ2NjQ2NWQ0MmZlMzZkNWM5NDc5ZjY4MzdiYjE=',
  'charlespikachuc2stNmNhODBkOTJjZTY3NGY5MzBkY2Q0NWQ5ZDYzYzNlMTY='
];
var HYW_KG = { base: 'http://103.79.184.97', key: '6C1F-53W0-GRKI-EVFG' };

function qualityOrder(quality) {
  quality = String(quality || 'HQ').toUpperCase();
  if (quality === 'ZQ') return ['ZQ', 'SQ', 'HQ'];
  if (quality === 'SQ') return ['SQ', 'HQ'];
  return ['HQ', 'LQ'];
}

function qqFileMap(qKey) {
  var map = {
    ZQ: { s: 'AI00', e: '.flac' },
    SQ: { s: 'F000', e: '.flac' },
    HQ: { s: 'M800', e: '.mp3' },
    LQ: { s: 'M500', e: '.mp3' }
  };
  return map[qKey] || map.HQ;
}

function haitangLevels(quality) {
  quality = String(quality || 'HQ').toUpperCase();
  if (quality === 'ZQ') return ['hires', 'lossless', 'exhigh'];
  if (quality === 'SQ') return ['lossless', 'exhigh'];
  return ['exhigh', 'standard'];
}

function changqingLevels(quality) {
  quality = String(quality || 'HQ').toUpperCase();
  if (quality === 'ZQ') return ['lossless', 'exhigh', 'standard'];
  if (quality === 'SQ') return ['exhigh', 'standard'];
  return ['standard', 'exhigh'];
}

function actualQuality(url, requested) {
  var text = String(url || '').toLowerCase();
  var path = text.split('?')[0];
  if (/\.(flac|ape|wav)$/.test(path) || /f000|ai00|flac|lossless/.test(text)) return 'flac';
  if (/m800|320|exhigh/.test(text)) return '320k';
  requested = String(requested || '').toLowerCase();
  if (['zq', 'sq', 'hq', 'lq', 'flac', '320k', '128k'].indexOf(requested) >= 0) return requested;
  return '128k';
}

function encodeQuery(obj) {
  var parts = [];
  Object.keys(obj || {}).forEach(function (key) {
    parts.push(encodeURIComponent(key) + '=' + encodeURIComponent(String(obj[key])));
  });
  return parts.join('&');
}

function hostFetch(url, opts) {
  opts = opts || {};
  var timeout = Math.max(2000, Math.min(12000, Number(opts.timeoutMs || 9000)));
  var headers = opts.headers || {};
  var method = opts.method || 'GET';
  var reqOpts = {
    method: method.toLowerCase(),
    headers: headers,
    timeout: timeout,
    redirect: (opts.redirect === 0 || opts.redirect === false) ? 0 : 1,
    buffer: 0
  };
  if (opts.form) {
    reqOpts.postType = 'form';
    reqOpts.data = opts.form;
    reqOpts.method = 'post';
  } else if (opts.payload !== undefined) {
    reqOpts.postType = 'json';
    reqOpts.data = opts.payload;
    reqOpts.method = 'post';
  } else if (opts.rawBody !== undefined) {
    reqOpts.postType = 'text';
    reqOpts.data = opts.rawBody;
    reqOpts.method = 'post';
  }
  if (typeof req !== 'function') {
    throw new TransientResolveError('req unavailable');
  }
  var resp = req(url, reqOpts);
  var code = Number(resp && resp.code);
  var content = resp && resp.content;
  if (content == null) content = '';
  if (typeof content !== 'string') {
    try { content = JSON.stringify(content); } catch (e) { content = String(content); }
  }
  if (content.length >= 1024 * 1024) throw new ResolveUnavailable('解析响应过大');
  if (code === 429 || code >= 500) throw new TransientResolveError('HTTP ' + code);
  if (code && code >= 400) throw new ResolveUnavailable('HTTP ' + code);
  var finalUrl = '';
  try {
    var rh = (resp && resp.headers) || {};
    finalUrl = String(rh.location || rh.Location || url);
  } catch (e) {
    finalUrl = url;
  }
  if (!isHttp(finalUrl)) finalUrl = url;
  var contentType = '';
  try {
    var h = (resp && resp.headers) || {};
    contentType = String(h['content-type'] || h['Content-Type'] || '');
  } catch (e2) {}
  return { raw: content, finalUrl: finalUrl, contentType: contentType, code: code || 200 };
}

function requestJson(url, opts) {
  var packed = hostFetch(url, opts);
  var text = packed.raw || '{}';
  try {
    return JSON.parse(text);
  } catch (e) {
    if (isHttp(String(text).trim())) return { url: String(text).trim() };
    throw new ResolveUnavailable('响应格式错误: ' + (packed.contentType || 'json'));
  }
}

function parseVkeyResp(d, qKey) {
  if (!d) return '';
  var data = (d.req_0 && d.req_0.data) || (d.req && d.req.data) || d.data || null;
  if (!data) return '';
  var item = (data.midurlinfo && data.midurlinfo[0]) || null;
  if (!item || !item.purl) return '';
  var purl = String(item.purl);
  if (/^C400/i.test(purl) || /RS02|try[_-]?url|preview/i.test(purl)) return '';
  var domain = (data.sip && data.sip[0]) || 'https://dl.stream.qqmusic.qq.com/';
  if (domain.indexOf('http') !== 0) domain = 'https://' + domain;
  if (domain.slice(-1) !== '/') domain += '/';
  domain = domain.replace(/^http:/, 'https:');
  return mediaUrl(domain + purl);
}

function resolveOfficialWeb(song, quality, stillCurrent) {
  var songmid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!songmid) return null;
  var mediaMid = safeSongMid(song.media_mid || song.strMediaMid || song.mediaMid || songmid) || songmid;
  var order = qualityOrder(quality);
  var mids = [mediaMid];
  if (songmid !== mediaMid) mids.push(songmid);
  var g = randomHex(16);
  for (var qi = 0; qi < order.length; qi++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    var qKey = order[qi];
    var q = qqFileMap(qKey);
    for (var mi = 0; mi < mids.length; mi++) {
      if (!stillCurrent()) throw new StaleSession('播放队列已切换');
      var fileMid = mids[mi];
      var filename = q.s + fileMid + q.e;
      var bodies = [
        {
          req_0: {
            module: 'vkey.GetVkeyServer',
            method: 'CgiGetVkey',
            param: {
              guid: g, songmid: [songmid], filename: [filename], songtype: [0],
              uin: '0', loginflag: 0, platform: '20'
            }
          },
          comm: { uin: 0, format: 'json', ct: 24, cv: 0 }
        },
        {
          req_0: {
            module: 'music.vkey.GetVkey',
            method: 'UrlGetVkey',
            param: {
              guid: g, songmid: [songmid], filename: [filename], songtype: [0],
              uin: '0', loginflag: 1, platform: '20'
            }
          },
          comm: { uin: 0, format: 'json', ct: 24, cv: 0 }
        }
      ];
      for (var bi = 0; bi < bodies.length; bi++) {
        try {
          var packed = hostFetch('https://u.y.qq.com/cgi-bin/musicu.fcg', {
            headers: {
              'User-Agent': DESKTOP_UA,
              'Content-Type': 'application/json',
              'Referer': QQ_REFERER,
              'Origin': 'https://y.qq.com',
              'Accept': '*/*'
            },
            payload: bodies[bi],
            timeoutMs: 10000
          });
          var data;
          try { data = JSON.parse(packed.raw || '{}'); } catch (eParse) { data = null; }
          var media = parseVkeyResp(data, qKey);
          if (media) {
            return { url: media, provider: '网页 QQ', requested: qKey, actual: actualQuality(media, qKey) };
          }
        } catch (e) {
          if (e && e.name === 'TransientResolveError') throw e;
          if (e && e.name === 'StaleSession') throw e;
        }
      }
    }
  }
  return null;
}

function tangPickUrl(row, quality) {
  if (!row || typeof row !== 'object') return '';
  var q = String(quality || 'HQ').toUpperCase();
  var prefer = q === 'ZQ'
    ? ['song_play_url_sq', 'song_play_url_hq', 'song_play_url', 'url']
    : q === 'SQ'
      ? ['song_play_url_sq', 'song_play_url_hq', 'song_play_url', 'url']
      : ['song_play_url_hq', 'song_play_url', 'song_play_url_sq', 'url'];
  for (var i = 0; i < prefer.length; i++) {
    var media = mediaUrl(row[prefer[i]]);
    if (media) return media;
  }
  return mediaUrl(extractUrl(row));
}

function resolveTangWeb(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  var keyword = String(song.qqSearchKey || song.keyword || '').trim();
  if (!keyword) {
    keyword = (String(song.name || song.title || '') + ' ' + String(song.singer || song.artist || '')).trim();
  }
  var url = TANG_API + '?' + encodeQuery({ msg: keyword || mid, type: 'json', mid: mid });
  var headers = {
    'User-Agent': DESKTOP_UA,
    'Accept': 'application/json, text/plain, */*',
    'Referer': 'https://charlespikachu.github.io/musicsquare/'
  };
  var data = requestJson(url, { headers: headers, timeoutMs: 10000 });
  var root = data;
  for (var n = 0; n < 2 && root && !Array.isArray(root); n++) {
    if (root.song_mid || root.song_play_url_sq || root.song_play_url) break;
    if (root.data && typeof root.data === 'object') root = root.data;
    else break;
  }
  var rows = Array.isArray(root) ? root : (root ? [root] : []);
  var row = null;
  for (var i = 0; i < rows.length; i++) {
    var rmid = String((rows[i] && (rows[i].song_mid || rows[i].mid)) || '').trim();
    if (rmid && rmid === mid) { row = rows[i]; break; }
  }
  if (!row && rows.length === 1 && !String(rows[0].song_mid || rows[0].mid || '').trim()) row = rows[0];
  var media = tangPickUrl(row, quality);
  if (media) {
    return { url: media, provider: '网页 QQ', requested: String(quality || 'HQ'), actual: actualQuality(media, quality) };
  }
  return null;
}

function resolveWebQQ(song, quality, stillCurrent) {
  var chain = [resolveOfficialWeb, resolveTangWeb];
  for (var i = 0; i < chain.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    try {
      var result = chain[i](song, quality, stillCurrent);
      if (result && isHttp(result.url)) return result;
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') throw e;
    }
  }
  return null;
}

/* v10.100：笒鬼鬼直链（长青海棠 v1 resolve-url，tx）单独成第一站。
   返回 https://isure.stream.qqmusic.qq.com/F000….flac?guid=cenguigui&…&form=cenguigui_api。
   Hi-Res(RS01) 常回 404：先 Range 探 2 字节，不通就降到 lossless。 */
function cgProbeOk(url) {
  try {
    if (typeof req !== 'function') return false;
    var resp = req(url, {
      method: 'get',
      headers: { 'User-Agent': MOBILE_UA, 'Accept': '*/*', 'Range': 'bytes=0-1' },
      timeout: 4000, redirect: 1, buffer: 0
    });
    var code = Number(resp && resp.code);
    return code === 206 || code === 200;
  } catch (e) {
    return false;
  }
}

/* 0.2.5：对齐墨澜 2.3.5 云记海棠双线路 + x-request-id */
var CENG_HAITANG_HOSTS = [
  'https://musicserver.haitangw.cc/v1/',
  'https://qt.haitangw.net/v1/'
];
var CENG_HAITANG_UA = 'Mozilla/5.0 (Android 13; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36';

function cengRequestId() {
  var chars = 'abcdefghijklmnopqrstuvwxyz0123456789';
  var suffix = '';
  var i;
  for (i = 0; i < 10; i++) suffix += chars.charAt(Math.floor(Math.random() * chars.length));
  return 'qm-muwat0on-' + suffix;
}

function resolveCenguigui(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  var levels = haitangLevels(quality);
  var i, hi, level, host, data, media;
  for (i = 0; i < levels.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    level = levels[i];
    for (hi = 0; hi < CENG_HAITANG_HOSTS.length; hi++) {
      if (!stillCurrent()) throw new StaleSession('播放队列已切换');
      host = CENG_HAITANG_HOSTS[hi];
      try {
        data = requestJson(host + 'music/resolve-url', {
          headers: {
            'User-Agent': CENG_HAITANG_UA,
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'x-request-id': cengRequestId()
          },
          payload: { source: 'tx', rid: mid, level: level },
          timeoutMs: 9000
        });
        media = mediaUrl(((data && data.data) || {}).url || (data && data.url));
        if (media && level === 'hires' && /\/RS01/i.test(media) && !cgProbeOk(media)) media = '';
        if (media && (level === 'hires' || level === 'lossless') && !/\.flac$/i.test(media.split(/[?#]/)[0])) media = '';
        if (media && (data.code === 0 || data.code === 200 || data.data)) {
          return {
            url: media,
            provider: hi === 0 ? '笒鬼鬼直链' : '笒鬼鬼直链·备',
            requested: level,
            actual: actualQuality(media, level)
          };
        }
      } catch (e) {
        if (e && e.name === 'StaleSession') throw e;
        if (e && e.name === 'TransientResolveError') throw e;
      }
    }
  }
  return null;
}

function resolveChangqing(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  var i, media;
  var cqLevels = changqingLevels(quality);
  for (i = 0; i < CHANGQING_QQ.length; i++) {
    for (var li = 0; li < cqLevels.length; li++) {
      if (!stillCurrent()) throw new StaleSession('播放队列已切换');
      var base = String(CHANGQING_QQ[i]).replace(/\/$/, '');
      var level2 = cqLevels[li];
      var phpUrl = base + (base.indexOf('?') >= 0 ? '&' : '?') +
        encodeQuery({ type: 'mp3', id: mid, level: level2 });
      try {
        var packed = hostFetch(phpUrl, {
          headers: { 'User-Agent': MOBILE_UA, 'Accept': '*/*' },
          timeoutMs: 8000
        });
        media = mediaUrl(packed.finalUrl);
        var text = String(packed.raw || '').trim();
        if (text.charAt(0) === '{' || text.charAt(0) === '[') {
          try { media = mediaUrl(extractUrl(JSON.parse(text))) || media; } catch (e2) {}
        } else if (isHttp(text)) {
          media = mediaUrl(text) || media;
        }
        if (!media && String(packed.contentType).indexOf('audio') >= 0 && isHttp(packed.finalUrl)) {
          media = mediaUrl(packed.finalUrl);
        }
        /* php 端点本身常作可播中转链 */
        if (!media && isHttp(phpUrl) && packed.code < 400) {
          media = mediaUrl(forceHttpsPlayUrl(phpUrl));
        }
        if (media) {
          return { url: media, provider: '长青海棠', requested: level2, actual: actualQuality(media, level2), temporary: true };
        }
      } catch (e3) {
        if (e3 && e3.name === 'StaleSession') throw e3;
        if (e3 && e3.name === 'TransientResolveError') throw e3;
      }
    }
  }
  /* HTML cqOrLxUrl 优先 nx 镜像 */
  try {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    var nxLevel = (String(quality || 'HQ').toUpperCase() === 'ZQ') ? 'lossless'
      : (String(quality || 'HQ').toUpperCase() === 'SQ') ? 'exhigh' : 'standard';
    var nxUrl = 'https://mcp.nianxinxz.com/share/ceshi/tx.php?' + encodeQuery({
      id: mid, level: nxLevel, type: 'mp3'
    });
    var nxPacked = hostFetch(nxUrl, {
      headers: { 'User-Agent': MOBILE_UA, 'Accept': '*/*' },
      timeoutMs: 8000
    });
    media = mediaUrl(nxPacked.finalUrl) || mediaUrl(extractUrl((function () {
      try { return JSON.parse(nxPacked.raw || '{}'); } catch (e4) { return {}; }
    })()));
    if (!media && isHttp(String(nxPacked.raw || '').trim())) media = mediaUrl(String(nxPacked.raw).trim());
    if (!media) media = mediaUrl(forceHttpsPlayUrl(nxUrl));
    if (media) {
      return { url: media, provider: '长青海棠', requested: nxLevel, actual: actualQuality(media, nxLevel), temporary: true };
    }
  } catch (e5) {
    if (e5 && e5.name === 'StaleSession') throw e5;
  }
  return null;
}

function normalizeText(s) {
  return String(s || '').toLowerCase().replace(/\s+/g, ' ').trim();
}

function scoreKuwoRow(row, wantName, wantArtist) {
  var name = normalizeText(row.name);
  var artist = normalizeText(row.artist);
  var sc = 0;
  if (name && wantName && name === wantName) sc += 60;
  else if (name && wantName && name.indexOf(wantName) >= 0) sc += 40;
  else if (name && wantName && wantName.indexOf(name) >= 0) sc += 30;
  if (artist && wantArtist && artist.indexOf(wantArtist) >= 0) sc += 25;
  else if (artist && wantArtist && wantArtist.indexOf(artist) >= 0) sc += 15;
  return sc;
}

function resolveKuwoMatch(song, quality, stillCurrent) {
  var wantName = normalizeText(song.name || song.title || '');
  var wantArtist = normalizeText((song.singer || song.artist || '').split(/[\/&、]/)[0]);
  if (!wantName) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  var kw = (String(song.name || '') + ' ' + String(song.singer || song.artist || '')).trim();
  var headers = {
    'User-Agent': DESKTOP_UA,
    'Referer': 'http://www.kuwo.cn/',
    'Accept': 'application/json, text/plain, */*'
  };
  var searchUrl = 'https://search.kuwo.cn/r.s?' + encodeQuery({
    client: 'kt', pn: 0, rn: 30, all: kw, vipver: 1, ft: 'music', encoding: 'utf8', rformat: 'json', mobi: 1
  });
  var rows = [];
  try {
    var data = requestJson(searchUrl, { headers: headers, timeoutMs: 8000 });
    var list = (data && data.abslist) || [];
    for (var i = 0; i < list.length; i++) {
      var it = list[i] || {};
      var rid = String(it.MUSICRID || it.DC_TARGETID || '').replace('MUSIC_', '').trim();
      if (!/^\d+$/.test(rid)) continue;
      rows.push({
        rid: rid,
        name: String(it.SONGNAME || '').replace(/&nbsp;/g, ' '),
        artist: String(it.ARTIST || '')
      });
    }
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
  }
  if (!rows.length) {
    try {
      if (!stillCurrent()) throw new StaleSession('播放队列已切换');
      var wapi = 'http://wapi.kuwo.cn/api/www/search/searchMusicBykeyWord?' + encodeQuery({
        key: kw, pn: 1, rn: 30
      });
      var wdata = requestJson(forceHttpsPlayUrl(wapi), { headers: headers, timeoutMs: 8000 });
      var root = wdata && wdata.data;
      var wrows = (root && (root.list || root.data)) || (Array.isArray(root) ? root : []);
      for (var wi = 0; wi < wrows.length; wi++) {
        var wit = wrows[wi] || {};
        var wrid = String(wit.rid || '');
        if (!/^\d+$/.test(wrid)) continue;
        rows.push({ rid: wrid, name: String(wit.name || ''), artist: String(wit.artist || '') });
      }
    } catch (e2) {
      if (e2 && e2.name === 'StaleSession') throw e2;
    }
  }
  if (!rows.length) return null;
  var ranked = rows.map(function (r) {
    return { row: r, sc: scoreKuwoRow(r, wantName, wantArtist) };
  }).filter(function (x) { return x.sc >= 30; });
  ranked.sort(function (a, b) { return b.sc - a.sc; });
  if (!ranked.length) ranked = rows.slice(0, 3).map(function (r) { return { row: r, sc: 0 }; });
  var bitOrder = String(quality || 'HQ').toUpperCase() === 'HQ'
    ? [[320, 'mp3'], [128, 'mp3'], [2000, 'flac']]
    : [[2000, 'flac'], [320, 'mp3'], [128, 'mp3']];
  var mobiHeaders = { 'User-Agent': 'Mozilla/5.0 (Linux; Android 10)', 'Referer': 'https://www.kuwo.cn/' };
  var top = ranked.slice(0, 3);
  for (var ti = 0; ti < top.length; ti++) {
    for (var bi = 0; bi < bitOrder.length; bi++) {
      if (!stillCurrent()) throw new StaleSession('播放队列已切换');
      var rid = top[ti].row.rid;
      var br = bitOrder[bi][0];
      var fmt = bitOrder[bi][1];
      var api = 'https://nmobi.kuwo.cn/mobi.s?f=web&user=0' +
        '&source=kwplayer_ar_4.4.2.7_B_nuoweida_vh.apk' +
        '&type=convert_url_with_sign&rid=' + encodeURIComponent(rid) +
        '&bitrate=' + br + '&format=' + fmt;
      try {
        var pdata = requestJson(api, { headers: mobiHeaders, timeoutMs: 7000 });
        var media = mediaUrl((pdata && pdata.data && pdata.data.url) || extractUrl(pdata));
        if (media && Number(pdata.code) === 200) {
          return {
            url: media,
            provider: '酷我匹配',
            requested: String(br),
            actual: actualQuality(media, fmt === 'flac' ? 'flac' : String(br) + 'k')
          };
        }
      } catch (e3) {
        if (e3 && e3.name === 'StaleSession') throw e3;
        if (e3 && e3.name === 'TransientResolveError') throw e3;
      }
    }
  }
  return null;
}


/* ===== 酷狗多平台解析链（与 kugou_local 0.1.2-js 对齐） ===== */
function kgMediaUrl(value) {
  value = String(value || '').trim();
  if (!isHttp(value)) return '';
  return forceHttpsPlayUrl(value);
}

function kgResolveHaitang(song, quality, stillCurrent) {
  var songHash = song.hash;
  if (!songHash) return null;
  var levels = kgQualityOrder(quality, { ZQ: ['hires', 'lossless', 'exhigh'], SQ: ['lossless', 'exhigh'], HQ: ['standard', 'exhigh'] });
  for (var i = 0; i < levels.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    var level = levels[i];
    try {
      var data = requestJson('https://musicserver.haitangw.cc/v1/music/resolve-url', {
        headers: { 'User-Agent': MOBILE_UA, 'Accept': 'application/json', 'Content-Type': 'application/json' },
        payload: { source: 'kg', rid: songHash, level: level },
        timeoutMs: 5000
      });
      var media = kgMediaUrl(((data && data.data) || {}).url || (data && data.url));
      var actual = media ? kgAcceptQuality(level, media) : '';
      if (actual && (data.code === 0 || data.code === 200 || data.data)) {
        return { url: media, provider: '长青海棠', requested: level, actual: actual };
      }
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') throw e;
    }
  }
  return null;
}

function kgResolveKgPhp(song, quality, stillCurrent) {
  var songHash = song.hash;
  if (!songHash) return null;
  var levels = kgQualityOrder(quality, { ZQ: ['lossless', 'exhigh', 'standard'], SQ: ['exhigh', 'standard'], HQ: ['standard', 'exhigh'] });
  var hosts = [
    'https://music.haitangw.cc/kgqq1/kg.php',
    'https://music.haitangw.cc/kgqq/kg.php',
    'https://musicapi.haitangw.net/kgqq/kg.php',
    'https://music.nxinxz.com/kgqq/kg.php',
    'https://mcp.nianxinxz.com/kgqq/kg.php',
    'http://175.27.166.236/kgqq1/kg.php'
  ];
  for (var h = 0; h < hosts.length; h++) {
    for (var i = 0; i < levels.length; i++) {
      if (!stillCurrent()) throw new StaleSession('播放队列已切换');
      var level = levels[i];
      var base = String(hosts[h]).replace(/\/$/, '');
      var url = base + (base.indexOf('?') >= 0 ? '&' : '?') + encodeQuery({ type: 'mp3', id: songHash, level: level });
      try {
        var packed = hostFetch(url, { headers: { 'User-Agent': MOBILE_UA, 'Accept': '*/*' }, timeoutMs: 5000 });
        var media = kgMediaUrl(packed.finalUrl);
        var text = String(packed.raw || '').trim();
        if (text.charAt(0) === '{' || text.charAt(0) === '[') {
          try { media = kgMediaUrl(extractUrl(JSON.parse(text))) || media; } catch (e2) {}
        } else if (isHttp(text)) {
          media = kgMediaUrl(text) || media;
        }
        var actual = media ? kgAcceptQuality(level, media) : '';
        if (!actual && media) actual = kgActualQuality(media);
        if (media && actual) {
          return { url: media, provider: '长青海棠kg', requested: level, actual: actual, temporary: true };
        }
      } catch (e) {
        if (e && e.name === 'StaleSession') throw e;
        if (e && e.name === 'TransientResolveError') throw e;
      }
    }
  }
  return null;
}

function kgSongHashFor(song, level) {
  var main = song.hash;
  if (/24|hires/.test(level)) return song.hrHash || main;
  if (/flac|lossless/.test(level)) return song.sqHash || main;
  if (/320|exhigh/.test(level)) return song.hqHash || main;
  return main;
}

function kgResolveXinghai(song, quality, stillCurrent) {
  var mainHash = song.hash;
  if (!mainHash) return null;
  var levels = kgQualityOrder(quality, { ZQ: ['flac24bit', 'flac', '320k'], SQ: ['flac', '320k'], HQ: ['128k', '320k'] });
  for (var i = 0; i < levels.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    var level = levels[i];
    var params = {
      source: 'kg', quality: level, songmid: mainHash,
      albumId: String(song.albumId || ''), mainHash: mainHash,
      hash: kgSongHashFor(song, level)
    };
    try {
      var data = requestJson('https://yy.zddyr.top/lx/api/?' + encodeQuery(params), {
        headers: { 'User-Agent': MOBILE_UA, 'Accept': 'application/json' }, timeoutMs: 5000
      });
      var media = kgMediaUrl((data && data.url) || ((data && data.data) || {}).url);
      var actual = media ? kgAcceptQuality(level, media) : '';
      if (actual) return { url: media, provider: '星海后端', requested: level, actual: actual };
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') throw e;
    }
  }
  return null;
}

function kgResolveHyw(song, quality, stillCurrent) {
  var songHash = song.hash;
  if (!songHash) return null;
  var levels = kgQualityOrder(quality, { ZQ: ['flac', '320k'], SQ: ['flac', '320k'], HQ: ['128k', '320k'] });
  for (var i = 0; i < levels.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    var q = levels[i];
    var url = HYW_KG.base + '/api/music/url?' + encodeQuery({
      source: 'kg', platform: 'kg', songId: songHash, hash: songHash, quality: q, key: HYW_KG.key
    });
    try {
      var data = requestJson(url, {
        headers: { 'User-Agent': 'lx-music-mobile/2.0.0', 'Accept': 'application/json', 'X-Card-Key': HYW_KG.key },
        timeoutMs: 5000
      });
      var media = kgMediaUrl(data && data.code === 200 ? (data.url || ((data.data || {}).url)) : '');
      var actual = media ? kgAcceptQuality(q, media) : '';
      if (!actual && media) actual = kgActualQuality(media);
      if (media && actual) return { url: media, provider: 'HYW公益', requested: q, actual: actual };
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') throw e;
    }
  }
  return null;
}

function kgResolve317ak(song, quality, stillCurrent) {
  var songHash = song.hash;
  if (!songHash) return null;
  var levels = kgQualityOrder(quality, { ZQ: ['6','5','4','3','2','1'], SQ: ['6','5','4','3','2','1'], HQ: ['2','1'] });
  var keys = shuffledCopy(AK317_KEYS.map(decodeMusicdlKey).filter(Boolean));
  if (!keys.length) return null;
  for (var i = 0; i < levels.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    var lv = levels[i], key = keys[i % keys.length];
    try {
      var data = requestJson('https://api.317ak.com/api/yinyue/kugougl?' + encodeQuery({
        ckey: key, i: songHash, br: lv, type: 'json', lrc: 1
      }), { headers: { 'User-Agent': MOBILE_UA, 'Accept': 'application/json,text/plain,*/*' }, timeoutMs: 5000 });
      var media = kgMediaUrl(extractUrl(data));
      if (media) return { url: media, provider: '317AK', requested: lv, actual: kgActualQuality(media) };
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') throw e;
    }
  }
  return null;
}

function kgResolveXianyuw(song, quality, stillCurrent) {
  var songHash = song.hash;
  if (!songHash) return null;
  var keys = shuffledCopy(XIANYUW_KEYS.map(decodeMusicdlKey).filter(Boolean));
  for (var i = 0; i < keys.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    try {
      var data = requestJson('https://apii.xianyuw.cn/api/v1/kugou-music-search?' + encodeQuery({
        id: songHash, key: keys[i], no_url: 0, br: 'hires'
      }), { headers: { 'User-Agent': MOBILE_UA, 'Accept': 'application/json,text/plain,*/*' }, timeoutMs: 5000 });
      var media = kgMediaUrl(extractUrl((data && data.data) || data));
      if (media) return { url: media, provider: '闲鱼Hi-Res', requested: 'hires', actual: kgActualQuality(media), temporary: true };
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') throw e;
    }
  }
  return null;
}

function kgResolveLzmhhh(song, quality, stillCurrent) {
  var songHash = song.hash;
  if (!songHash) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  var base = 'https://music.lzmhhh.com/';
  try {
    var packed = hostFetch(base + 'api/music/url', {
      headers: {
        'User-Agent': MOBILE_UA, 'Referer': base, 'Origin': 'https://music.lzmhhh.com',
        'Accept': 'application/json,text/plain,*/*',
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'
      },
      form: { id: songHash, type: 'kg' }, timeoutMs: 5000
    });
    var data = {};
    try { data = JSON.parse(packed.raw || '{}'); } catch (e2) {}
    var raw = data.data;
    var media = kgMediaUrl(typeof raw === 'string' ? raw : extractUrl(raw || data));
    if (media) return { url: media, provider: 'LZMHHH', requested: quality, actual: kgActualQuality(media), temporary: true };
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
    if (e && e.name === 'TransientResolveError') throw e;
  }
  return null;
}

function kgResolveForm(base, label, song, quality, stillCurrent) {
  var songHash = song.hash;
  if (!songHash) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  try {
    var packed = hostFetch(base, {
      headers: {
        'User-Agent': MOBILE_UA, 'Referer': base, 'Origin': String(base).replace(/\/$/, ''),
        'Accept': 'application/json, text/javascript, */*; q=0.01',
        'X-Requested-With': 'XMLHttpRequest',
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'
      },
      form: { input: songHash, filter: 'id', type: 'kugou', page: 1 }, timeoutMs: 5000
    });
    var data = {};
    try { data = JSON.parse(packed.raw || '{}'); } catch (e2) {}
    var rows = Array.isArray(data.data) ? data.data : (Array.isArray(data) ? data : []);
    var first = rows[0] && typeof rows[0] === 'object' ? rows[0] : {};
    var media = kgMediaUrl(absoluteHttpUrl(base, first.url || extractUrl(first)));
    if (media && media.replace(/\/$/, '') !== String(base).replace(/\/$/, '')) {
      return { url: media, provider: label, requested: quality, actual: kgActualQuality(media), temporary: true };
    }
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
    if (e && e.name === 'TransientResolveError') throw e;
  }
  return null;
}

function kgResolveXiaobai(song, quality, stillCurrent) {
  return kgResolveForm('https://music.90svip.cn/', '小白音乐', song, quality, stillCurrent);
}
function kgResolveTom(song, quality, stillCurrent) {
  return kgResolveForm('https://music.tom.moe/', 'Tom', song, quality, stillCurrent);
}

function kgResolveJbsou(song, quality, stillCurrent) {
  var songHash = song.hash;
  if (!songHash) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  var base = 'https://www.jbsou.cn/';
  try {
    try {
      hostFetch(base, {
        headers: { 'User-Agent': MOBILE_UA, 'Referer': base, 'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8' },
        timeoutMs: 4000
      });
    } catch (warmErr) {}
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    var packed = hostFetch(base, {
      headers: {
        'User-Agent': MOBILE_UA, 'Referer': base, 'Origin': 'https://www.jbsou.cn',
        'Accept': 'application/json, text/javascript, */*; q=0.01',
        'X-Requested-With': 'XMLHttpRequest',
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'
      },
      form: { input: songHash, filter: 'id', type: 'kugou', page: 1 }, timeoutMs: 5000
    });
    var data = {};
    try { data = JSON.parse(packed.raw || '{}'); } catch (e2) {}
    var rows = Array.isArray(data.data) ? data.data : [];
    var first = rows[0] && typeof rows[0] === 'object' ? rows[0] : {};
    var media = kgMediaUrl(absoluteHttpUrl(base, first.url || extractUrl(first)));
    if (media && media.replace(/\/$/, '') !== base.replace(/\/$/, '')) {
      return { url: media, provider: '煎饼搜', requested: quality, actual: kgActualQuality(media), temporary: true };
    }
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
    if (e && e.name === 'TransientResolveError') throw e;
  }
  return null;
}

function kgResolveKuwoMatch(song, quality, stillCurrent) {
  /* 复用 QQ 文件内的酷我匹配（按歌名） */
  return resolveKuwoMatch({
    name: song.name, singer: song.singer, artist: song.artist, songmid: song.hash
  }, quality, stillCurrent);
}

function kgResolveOfficialV5(song, quality, stillCurrent) {
  /* 可选兜底：酷狗公开 getSongInfo + trackercdn，弱于签名 v5，但无需客户端密钥 */
  var songHash = song.hash;
  if (!songHash) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  try {
    var info = requestJson('https://m.kugou.com/app/i/getSongInfo.php?' + encodeQuery({
      cmd: 'playInfo', hash: songHash
    }), { headers: { 'User-Agent': MOBILE_UA, 'Referer': 'https://m.kugou.com/' }, timeoutMs: 5000 });
    var media = kgMediaUrl(extractUrl(info));
    if (media) return { url: media, provider: '酷狗官方', requested: quality, actual: kgActualQuality(media) };
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
    if (e && e.name === 'TransientResolveError') throw e;
  }
  return null;
}

function resolveKugouChain(song, quality, stillCurrent) {
  var kg = kgSongOf(song);
  if (!kg.hash) throw new ResolveUnavailable('酷狗歌曲缺少 hash');
  var chain = [
    function () { return kgResolveHaitang(kg, quality, stillCurrent); },
    function () { return kgResolveKgPhp(kg, quality, stillCurrent); },
    function () { return kgResolveXinghai(kg, quality, stillCurrent); },
    function () { return kgResolveHyw(kg, quality, stillCurrent); },
    function () { return kgResolve317ak(kg, quality, stillCurrent); },
    function () { return kgResolveXianyuw(kg, quality, stillCurrent); },
    function () { return kgResolveLzmhhh(kg, quality, stillCurrent); },
    function () { return kgResolveXiaobai(kg, quality, stillCurrent); },
    function () { return kgResolveTom(kg, quality, stillCurrent); },
    function () { return kgResolveJbsou(kg, quality, stillCurrent); },
    function () { return kgResolveKuwoMatch(kg, quality, stillCurrent); },
    function () { return kgResolveOfficialV5(kg, quality, stillCurrent); }
  ];
  var errors = [];
  for (var i = 0; i < chain.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    try {
      var result = chain[i]();
      if (result && isHttp(result.url)) return result;
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') errors.push(String(e.message || e));
    }
  }
  if (errors.length) throw new TransientResolveError(errors[errors.length - 1]);
  throw new ResolveUnavailable('没有找到可用酷狗音源');
}

/* ====================墨澜聚合音源====================
 * 来源 https://github.com/baiji6/molanyinyueyuan （MIT，白姬9527）。脚本原样内嵌，
 * 在局部 globalThis/lx 沙箱中执行；lx.request 用宿主同步 req() 实现（无 CORS）。
 * 平台：tx=QQ kg=酷狗 wy=网易 kw=酷我 mg=咪咕。墨澜只取播放地址，失败/超时回退原链。 */
var MOLAN_VERSION = '2.4.0';
var MOLAN_BUDGET_MS = 40000;
var MOLAN_SRC_MAP = { qq: 'tx', tx: 'tx', kugou: 'kg', kg: 'kg', netease: 'wy', wy: 'wy', kuwo: 'kw', kw: 'kw', migu: 'mg', mg: 'mg' };
var MOLAN_NAME = { tx: 'QQ', kg: '酷狗', wy: '网易', kw: '酷我', mg: '咪咕' };
var MOLAN_LEGACY_SOURCE235 = "/*!\n * @name 墨澜聚合音源\n * @description 全平台支持flac，qq/wy/kw/kg/支持母带，新增汽水音乐\n * @version 2.3.5\n * @author 白姬9527(2449067834)\n * @homepage https://github.com/baiji6/molanyinyueyuan\n * @license MIT\n * @update 2026-10-26\n * @changelog\n *    1.修复QQ\n      2.支持汽水音乐\n      3.咪咕新增音质（LX不支持）\n * @tx_cookie null\n * @wy_cookie null\n */\n\nconst { EVENT_NAMES, request, on, send, currentScriptInfo } = globalThis.lx\n\n// ==================== 解析头部注解 ====================\n\nconst currentScript = currentScriptInfo\n  ? currentScriptInfo.rawScript\n  : (typeof document !== 'undefined' ? document.currentScript?.textContent || '' : '')\n\nconst parseHeader = (str) => {\n  const comment = /^\\/\\*!(?:.|\\n)+?\\*\\//.exec(str)?.[0]\n  if (!comment) return {}\n  const result = {}\n  const pairs = [\n    { key: 'tx_cookie', regex: /\\*\\s*@tx_cookie\\s+(.+)/ },\n    { key: 'wy_cookie', regex: /\\*\\s*@wy_cookie\\s+(.+)/ },\n  ]\n  for (const { key, regex } of pairs) {\n    const match = regex.exec(comment)\n    const val = match?.[1]?.trim()\n    result[key] = (!val || val === 'null') ? '' : val\n  }\n  return result\n}\n\nconst config = parseHeader(currentScript)\nconst TX_COOKIE = config.tx_cookie\nconst WY_COOKIE = config.wy_cookie\nconst HAS_TX_COOKIE = !!TX_COOKIE\nconst HAS_WY_COOKIE = !!WY_COOKIE\n\n// ==================== 运行参数（缓存 / 限流，仿照云记） ====================\n\nconst CACHE_TTL = 1200000          // URL 缓存有效期：20 分钟\nconst CACHE_MAX_ENTRIES = 500      // 缓存条目上限，超出后清理过期 + 最旧记录\nconst RATE_LIMIT_MAX = 3           // 限流窗口内允许的最大请求数\nconst RATE_LIMIT_WINDOW = 1000     // 限流窗口：1 秒\nconst RATE_LIMIT_MAX_WAIT = 1500   // 触发限流后最长排队等待时间（超时则抛错）\nconst LOG_DEBUG = false            // 调试日志开关\n\nconst DEBUGLog = (...args) => {\n  if (LOG_DEBUG) console.log('[墨澜-DEBUG]', ...args)\n}\n\n// ==================== 音质列表 ====================\n\nconst QUALITY_FULL = {\n  // QQ 主接口已切换为云记（海堂），无需 Cookie 即可取到高音质，故不再按 Cookie 收敛音质档位\n  tx: ['128k', '320k', 'flac', 'flac24bit', 'hires', 'atmos', 'atmos_plus', 'master'],\n  wy: ['128k', '320k', 'flac', 'flac24bit', 'hires', 'atmos', 'master'],\n  kw: ['128k', '192k', '320k', 'flac', 'flac24bit'],\n  kg: ['128k', '320k', 'flac', 'hires', 'atmos', 'master'],\n  // 咪咕主接口已切换为云记（海堂），支持无损/24bit/全景声/母带\n  mg: ['128k', '320k', 'flac', 'flac24bit', 'hires', 'atmos', 'master'],\n  qs: ['128k', '320k', 'flac', 'spatial', 'hires'],\n}\n\nconst MUSIC_QUALITY = Object.assign({}, QUALITY_FULL, {\n  // 网易云仍走 ikun 接口，未配置 Cookie 时保持只开放基础音质（与原版一致）\n  wy: HAS_WY_COOKIE ? QUALITY_FULL.wy : ['128k', '320k', 'flac'],\n})\n\nconst MUSIC_SOURCE = Object.keys(MUSIC_QUALITY)\n\n// ==================== 工具函数 ====================\n\nconst isBufferLike = (obj) => obj && typeof obj === 'object' && (\n  (typeof Buffer !== 'undefined' && typeof Buffer.isBuffer === 'function' && Buffer.isBuffer(obj)) ||\n  (typeof obj.constructor === 'function' && obj.constructor.name === 'Buffer')\n)\n\nconst parseBody = (body) => {\n  if (body == null) return body\n  const tryJson = (str) => {\n    if (typeof str !== 'string') return str\n    const trimmed = str.trim()\n    if (trimmed.startsWith('{') || trimmed.startsWith('[') || trimmed.startsWith('\"')) {\n      try { return JSON.parse(trimmed) } catch (e) {}\n    }\n    return str\n  }\n  if (typeof body === 'string') return tryJson(body)\n  if (isBufferLike(body)) {\n    try {\n      const text = globalThis.lx?.utils?.buffer?.bufToString\n        ? globalThis.lx.utils.buffer.bufToString(body, 'utf-8')\n        : (typeof Buffer !== 'undefined' ? Buffer.from(body).toString('utf-8') : String(body))\n      return tryJson(text)\n    } catch (e) {\n      return body\n    }\n  }\n  return body\n}\n\n// 带超时保护的请求（超时逻辑仿照云记：JS 层兜底，避免后端长时间无响应）\nconst httpFetch = (url, options = { method: 'GET' }) => new Promise((resolve, reject) => {\n  const timeout = options.timeout || 15000\n  let settled = false\n  const timer = setTimeout(() => {\n    if (settled) return\n    settled = true\n    reject(new Error('请求超时 ' + timeout + 'ms'))\n  }, timeout)\n  request(url, options, (err, resp) => {\n    if (settled) return\n    settled = true\n    clearTimeout(timer)\n    if (err) return reject(err)\n    resolve({\n      body: parseBody(resp.body),\n      statusCode: resp.statusCode,\n      headers: resp.headers || {},\n    })\n  })\n})\n\n// ==================== baimusic QQ 加密工具（备用后端） ====================\n\nconst _u8 = (arr) => {\n  const bytes = new Uint8Array(arr.length)\n  for (let i = 0; i < arr.length; i++) bytes[i] = arr[i]\n  return bytes\n}\n\nconst _utf8Encode = (str) => {\n  const bytes = []\n  for (let i = 0; i < str.length; i++) {\n    let code = str.charCodeAt(i)\n    if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {\n      const next = str.charCodeAt(i + 1)\n      if (next >= 0xdc00 && next <= 0xdfff) {\n        code = 0x10000 + ((code - 0xd800) << 10) + (next - 0xdc00)\n        i++\n      }\n    }\n    if (code < 0x80) {\n      bytes.push(code)\n    } else if (code < 0x800) {\n      bytes.push(0xc0 | (code >> 6), 0x80 | (code & 63))\n    } else if (code < 0x10000) {\n      bytes.push(0xe0 | (code >> 12), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63))\n    } else {\n      bytes.push(0xf0 | (code >> 18), 0x80 | ((code >> 12) & 63), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63))\n    }\n  }\n  return _u8(bytes)\n}\n\nconst _base64Encode = (bytes) => {\n  const b64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'\n  let out = ''\n  for (let i = 0; i < bytes.length; i += 3) {\n    const b0 = bytes[i]\n    const b1 = i + 1 < bytes.length ? bytes[i + 1] : 0\n    const b2 = i + 2 < bytes.length ? bytes[i + 2] : 0\n    out += b64[b0 >> 2]\n    out += b64[((b0 & 3) << 4) | (b1 >> 4)]\n    out += i + 1 < bytes.length ? b64[((b1 & 15) << 2) | (b2 >> 6)] : '='\n    out += i + 2 < bytes.length ? b64[b2 & 63] : '='\n  }\n  return out\n}\n\nconst _base64Decode = (str) => {\n  const b64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'\n  const map = {}\n  for (let i = 0; i < b64.length; i++) map[b64[i]] = i\n  str = str.replace(/=+$/, '')\n  const out = []\n  let buffer = 0, bits = 0\n  for (let i = 0; i < str.length; i++) {\n    buffer = (buffer << 6) | map[str[i]]\n    bits += 6\n    if (bits >= 8) {\n      bits -= 8\n      out.push((buffer >> bits) & 0xff)\n    }\n  }\n  return _u8(out)\n}\n\nconst _hexDecode = (hex) => {\n  const out = new Uint8Array(hex.length / 2)\n  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.substr(i * 2, 2), 16)\n  return out\n}\n\nconst _sha256 = (bytes) => {\n  const K = [\n    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,\n    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,\n    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,\n    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,\n    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,\n    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,\n    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,\n    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,\n  ]\n  const l = bytes.length\n  const bitLen = l * 8\n  const padded = new Uint8Array(((l + 8) >> 6 << 6) + 64)\n  padded.set(bytes)\n  padded[l] = 0x80\n  const dv = new DataView(padded.buffer)\n  dv.setUint32(padded.length - 4, bitLen >>> 0, false)\n  dv.setUint32(padded.length - 8, Math.floor(bitLen / 0x100000000), false)\n  let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a\n  let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19\n  const w = new Array(64)\n  const rotr = (x, n) => (x >>> n) | (x << (32 - n))\n  for (let i = 0; i < padded.length; i += 64) {\n    for (let t = 0; t < 16; t++) w[t] = dv.getUint32(i + t * 4, false)\n    for (let t = 16; t < 64; t++) {\n      const s0 = rotr(w[t - 15], 7) ^ rotr(w[t - 15], 18) ^ (w[t - 15] >>> 3)\n      const s1 = rotr(w[t - 2], 17) ^ rotr(w[t - 2], 19) ^ (w[t - 2] >>> 10)\n      w[t] = (w[t - 16] + s0 + w[t - 7] + s1) | 0\n    }\n    let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7\n    for (let t = 0; t < 64; t++) {\n      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)\n      const ch = (e & f) ^ (~e & g)\n      const temp1 = (h + S1 + ch + K[t] + w[t]) | 0\n      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)\n      const maj = (a & b) ^ (a & c) ^ (b & c)\n      const temp2 = (S0 + maj) | 0\n      h = g; g = f; f = e; e = (d + temp1) | 0\n      d = c; c = b; b = a; a = (temp1 + temp2) | 0\n    }\n    h0 = (h0 + a) | 0; h1 = (h1 + b) | 0; h2 = (h2 + c) | 0; h3 = (h3 + d) | 0\n    h4 = (h4 + e) | 0; h5 = (h5 + f) | 0; h6 = (h6 + g) | 0; h7 = (h7 + h) | 0\n  }\n  const toHex = (x) => ('00000000' + (x >>> 0).toString(16)).slice(-8)\n  return toHex(h0) + toHex(h1) + toHex(h2) + toHex(h3) + toHex(h4) + toHex(h5) + toHex(h6) + toHex(h7)\n}\n\nconst _hmacSha256Hex = (key, msg) => {\n  const k = key.length > 64 ? _hexDecode(_sha256(key)) : key\n  const ipad = new Uint8Array(64)\n  const opad = new Uint8Array(64)\n  for (let i = 0; i < 64; i++) ipad[i] = 0x36\n  for (let i = 0; i < 64; i++) opad[i] = 0x5c\n  for (let i = 0; i < k.length; i++) { ipad[i] ^= k[i]; opad[i] ^= k[i] }\n  const inner = new Uint8Array(ipad.length + msg.length)\n  inner.set(ipad)\n  inner.set(msg, ipad.length)\n  const outer = new Uint8Array(opad.length + 32)\n  outer.set(opad)\n  outer.set(_hexDecode(_sha256(inner)), opad.length)\n  return _sha256(outer)\n}\n\n// 魔改 AES SBOX\nconst _SBOX = [\n  0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,\n  0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,\n  0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,\n  0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,\n  0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,\n  0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,\n  0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,\n  0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,\n  0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,\n  0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,\n  0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,\n  0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,\n  0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,\n  0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,\n  0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,\n  0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,\n]\n\nconst _buildMagicSbox = () => {\n  const s = _SBOX.slice()\n  const swaps = [[0, 99], [82, 120], [160, 224], [27, 212]]\n  for (const [a, b] of swaps) { const t = s[a]; s[a] = s[b]; s[b] = t }\n  return s\n}\n\nconst _REQ_KEY = _u8([0x4b, 0x72, 0x9a, 0xf3, 0x1d, 0x88, 0xc5, 0x07, 0xbe, 0x34, 0x61, 0xaa, 0x09, 0x55, 0xe2, 0x7c])\nconst _REQ_IV = _u8([0x3f, 0x91, 0x6d, 0x04, 0xba, 0x27, 0xcc, 0x58, 0x14, 0xf9, 0x8b, 0xe0, 0x72, 0x4a, 0xd6, 0x01])\nconst _RESP_KEY = _u8([0x9c, 0x4e, 0x71, 0xb2, 0xda, 0x38, 0x06, 0xf5, 0x83, 0xcc, 0x1a, 0x47, 0x29, 0xe8, 0x5d, 0xbf])\nconst _HMAC_KEY = _u8([0x5a, 0x1f, 0x8e, 0x3c, 0xb7, 0x92, 0x64, 0x0d, 0xfa, 0x48, 0x15, 0x7b, 0xe3, 0xc9, 0x2a, 0x86])\n\nconst _magicAesEncrypt = (plaintext) => {\n  const bytes = _utf8Encode(plaintext)\n  const padLen = 16 - (bytes.length % 16)\n  const padByte = padLen ^ 90\n  const padded = new Uint8Array(bytes.length + padLen)\n  padded.set(bytes)\n  for (let i = bytes.length; i < padded.length; i++) padded[i] = padByte\n  const sbox = _buildMagicSbox()\n  const key = _REQ_KEY\n  const iv = _REQ_IV.slice()\n  const out = new Uint8Array(padded.length)\n  for (let i = 0; i < padded.length; i += 16) {\n    const block = new Array(16)\n    for (let j = 0; j < 16; j++) block[j] = (padded[i + j] & 0xff) ^ iv[j]\n    for (let j = 0; j < 16; j++) block[j] = sbox[block[j]]\n    for (let j = 0; j < 16; j++) block[j] = block[j] ^ key[j]\n    const shifted = new Array(16)\n    for (let r = 0; r < 4; r++)\n      for (let c = 0; c < 4; c++)\n        shifted[r * 4 + c] = block[r * 4 + ((c + r) % 4)]\n    for (let j = 0; j < 16; j++) { out[i + j] = shifted[j]; iv[j] = shifted[j] }\n  }\n  return _base64Encode(out)\n}\n\nconst _rc4Decrypt = (b64) => {\n  const data = _base64Decode(b64)\n  const key = _RESP_KEY\n  const s = new Array(256)\n  for (let i = 0; i < 256; i++) s[i] = i\n  let j = 0\n  for (let i = 0; i < 256; i++) {\n    j = (j + s[i] + key[i % key.length]) & 0xff\n    const t = s[i]; s[i] = s[j]; s[j] = t\n  }\n  const out = new Uint8Array(data.length)\n  let i = 0; j = 0\n  for (let k = 0; k < data.length; k++) {\n    i = (i + 1) & 0xff\n    j = (j + s[i]) & 0xff\n    const t = s[i]; s[i] = s[j]; s[j] = t\n    out[k] = data[k] ^ s[(s[i] + s[j]) & 0xff]\n  }\n  let result = ''\n  for (let ci = 0; ci < out.length;) {\n    const b = out[ci]\n    if (b < 0x80) { result += String.fromCharCode(b); ci++ }\n    else if (b >= 0xc0 && b < 0xe0) { result += String.fromCharCode(((b & 31) << 6) | (out[ci + 1] & 63)); ci += 2 }\n    else if (b >= 0xe0 && b < 0xf0) { result += String.fromCharCode(((b & 15) << 12) | ((out[ci + 1] & 63) << 6) | (out[ci + 2] & 63)); ci += 3 }\n    else { const cp = ((b & 7) << 18) | ((out[ci + 1] & 63) << 12) | ((out[ci + 2] & 63) << 6) | (out[ci + 3] & 63); result += String.fromCharCode(0xd800 + ((cp - 0x10000) >> 10), 0xdc00 + ((cp - 0x10000) & 1023)); ci += 4 }\n  }\n  return result\n}\n\n// ==================== 酷我流媒体音质Level映射（175.27.166.236:8928 专用） ====================\n\nconst KW_STREAM_LEVEL_MAP = {\n  '128k': '128k',\n  '192k': '128k',\n  '320k': '320k',\n  flac: 'flac',\n  flac24bit: 'flac',\n  hires: 'hires',\n  atmos: 'atmos',\n  atmos_plus: 'atmos_plus',\n  master: 'master',\n}\n\n// ==================== 云记（海堂）通用接口 ====================\n\nconst HTS_API_HOSTS = [\n  'https://musicserver.haitangw.cc/v1/', // 云记主线路\n  'https://qt.haitangw.net/v1/',         // 云记备用线路\n]\n\nconst HTS_UA = 'Mozilla/5.0 (Android 13; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36'\n\nconst genRequestId = () => {\n  const chars = 'abcdefghijklmnopqrstuvwxyz0123456789'\n  let suffix = ''\n  for (let i = 0; i < 10; i++) suffix += chars[Math.floor(Math.random() * chars.length)]\n  return 'qm-muwat0on-' + suffix\n}\n\n// 云记 QQ 音质 → 海堂 level\nconst HTS_TX_LEVEL = {\n  '128k': 'standard',\n  '320k': 'exhigh',\n  flac: 'lossless',\n  flac24bit: 'hires',\n  hires: 'hires',\n  atmos: 'hires',\n  atmos_plus: 'sur',\n  master: 'jymaster',\n}\n\n// 云记的线路策略：主线路不可用时自动切备用线路\nconst htsResolveUrl = async (source, rid, level) => {\n  const errors = []\n  for (const host of HTS_API_HOSTS) {\n    try {\n      const res = await httpFetch(host + 'music/resolve-url', {\n        method: 'POST',\n        timeout: 10000,\n        headers: {\n          'Content-Type': 'application/json',\n          'User-Agent': HTS_UA,\n          'x-request-id': genRequestId(),\n        },\n        body: { source: source, rid: String(rid), level: level },\n      })\n      const d = res.body\n      if (d && d.data && d.data.url) return d.data.url\n      errors.push(host + ' -> ' + ((d && (d.message || d.msg)) || ('HTTP ' + res.statusCode)))\n    } catch (e) {\n      errors.push(host + ' -> ' + e.message)\n    }\n  }\n  throw new Error(errors.join(' | ') || '无可用播放链接')\n}\n\n// ==================== 咪咕音质路径重写（取自云记） ====================\n// 云记策略：接口固定按 standard 解析，再按面板音质改写 CDN 路径，从而拿到更高音质\nconst MG_PATH_DEFAULT = '标清高清/MP3_128_16_Stero'\n\nconst MG_QUALITY_PATH = {\n  '128k': { dir: MG_PATH_DEFAULT, ext: '.mp3' },\n  '320k': { dir: '标清高清/MP3_320_16_Stero', ext: '.mp3' },\n  flac: { dir: '歌曲下载/flac', ext: '.flac' },\n  flac24bit: { dir: '歌曲下载/flac_24bit', ext: '.flac' },\n  hires: { dir: '歌曲下载/flac_24bit', ext: '.flac' },\n  atmos: { dir: '歌曲下载/wav_3d', ext: '.wav' },\n  master: { dir: '歌曲下载/wav_32bit', ext: '.wav' },\n}\n\nconst rewriteMiguUrl = (rawUrl, quality) => {\n  if (typeof rawUrl !== 'string' || !rawUrl) return rawUrl\n  const target = MG_QUALITY_PATH[quality]\n  if (!target) return rawUrl\n  try {\n    // 云记：去掉 query 再改路径（带签名 query 改路径会 404，实测必须去掉）\n    let u = decodeURIComponent(rawUrl).split('?')[0]\n    const before = u\n    u = u.replace(MG_PATH_DEFAULT, target.dir)\n    u = u.replace(/\\.mp3$/, target.ext)\n    if (u === before && quality !== '128k') {\n      console.log('[mg] 云记咪咕: 链接未命中音质路径，返回原始链接（可能仍为 128k）')\n    }\n    return encodeURI(u)\n  } catch (e) {\n    DEBUGLog('[mg] URL 重写失败，返回原始链接', e.message)\n    return rawUrl\n  }\n}\n\n// 咪咕多数歌曲只有 128k/无损，直接改写 24bit/母带 路径会 404，故按档位探测可用性后再返回\nconst MG_QUALITY_CHAIN = {\n  master: ['master', 'flac', '320k', '128k'],\n  atmos: ['atmos', 'flac', '320k', '128k'],\n  hires: ['hires', 'flac', '320k', '128k'],\n  flac24bit: ['flac24bit', 'flac', '320k', '128k'],\n  flac: ['flac', '320k', '128k'],\n  '320k': ['320k', '128k'],\n  '128k': ['128k'],\n}\n\nconst probePlayable = async (url) => {\n  try {\n    const res = await httpFetch(url, {\n      method: 'HEAD',\n      timeout: 5000,\n      headers: { 'User-Agent': 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36' },\n    })\n    return res.statusCode >= 200 && res.statusCode < 400\n  } catch (e) {\n    // 探测本身失败时放行，宁可交回请求档位也不额外降级\n    return true\n  }\n}\n\nconst resolveMiguUrl = async (rawUrl, quality) => {\n  if (typeof rawUrl !== 'string' || !rawUrl) return rawUrl\n  const chain = MG_QUALITY_CHAIN[quality] || [quality]\n  let lastUrl = rawUrl\n  for (let i = 0; i < chain.length; i++) {\n    const url = rewriteMiguUrl(rawUrl, chain[i])\n    if (!url) continue\n    if (url === lastUrl && i > 0) continue          // 与上一档位结果相同，跳过重复探测\n    lastUrl = url\n    if (url === rawUrl) return url                  // 非咪咕 CDN，无法改写，直接返回\n    if (i === chain.length - 1) return url          // 兜底档位（128k）不再探测\n    if (await probePlayable(url)) return url\n    DEBUGLog('[mg] 档位不可用，降级重试:', chain[i], '->', chain[i + 1])\n  }\n  return lastUrl\n}\n\n// ==================== QQ音乐 后端接口列表（按优先级排列） ====================\n\nconst TX_BACKENDS = [\n\n  // === 主接口: 云记（海堂） music/resolve-url（取自云记音源，主备双线路） ===\n  {\n    name: '云记QQ(海堂)',\n    fetch: async (songmid, quality, musicInfo) => {\n      const mid = String(musicInfo?.songmid || musicInfo?.id || songmid || '')\n      if (!mid) throw new Error('云记QQ: 缺少歌曲ID')\n      const level = HTS_TX_LEVEL[quality]\n      if (!level) throw new Error('云记QQ: 不支持音质 ' + quality)\n      return await htsResolveUrl('tx', mid, level)\n    },\n  },\n\n  // === 备用接口: baimusic QQ（原主接口，降级为备用） ===\n  {\n    name: 'baimusic QQ',\n    fetch: async (songmid, quality, musicInfo) => {\n      const mid = String(musicInfo?.songmid ?? '')\n      if (!mid) throw new Error('baimusic QQ: 缺少歌曲ID')\n      const q = quality === 'hires' ? 'flac24bit' : quality\n      const plain = JSON.stringify({ mid: mid, quality: q })\n      const enc = _magicAesEncrypt(plain)\n      const sig = _hmacSha256Hex(_HMAC_KEY, _utf8Encode(enc))\n      const res = await httpFetch('http://106.55.0.102/baimusic/qqhoturl.php', {\n        method: 'POST', timeout: 15000,\n        headers: {\n          'User-Agent': 'Mozilla/5.0 (Linux; Android 15; V2453A Build/AP3A.240905.015.A2_V000L1) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.7390.5 Mobile Safari/537.36',\n          'Accept': '*/*',\n          'Accept-Language': 'zh-CN,zh;q=0.9',\n          'Content-Type': 'application/octet-stream',\n          'X-Sig': sig,\n        },\n        body: enc,\n      })\n      const d = res.body\n      if (!d || typeof d !== 'object' || !d.d) {\n        throw new Error('baimusic QQ: 响应缺少d字段' + (d?.error ? ': ' + d.error : ''))\n      }\n      const dec = JSON.parse(_rc4Decrypt(d.d))\n      if (!dec.url) throw new Error('baimusic QQ: ' + (dec.error || '获取URL失败'))\n      return dec.url\n    },\n  },\n]\n\n// ==================== 网易云音乐 后端接口列表（按优先级排列） ====================\n\nconst WY_BACKENDS = [\n\n  // === 前端1: ikun音源API（c.wwwweb.top，取自ikun音源v26） ===\n  { name: 'ikun网易云', fetch: async (songmid, quality, musicInfo) => {\n      const songId = musicInfo?.hash ?? songmid\n      const res = await httpFetch('https://c.wwwweb.top/music/url', {\n        method: 'POST', timeout: 10000,\n        headers: {\n          'Content-Type': 'application/json',\n          'User-Agent': 'lx-music-request/2.9.0',\n          'X-Api-Key': '',\n        },\n        body: { source: 'wy', musicId: songId, quality: quality },\n        follow_max: 5,\n      })\n      const d = res.body\n      if (!d || isNaN(Number(d.code))) throw new Error('ikun网易云: 未知错误')\n      if (d.code === 200 && d.url) return d.url\n      if (d.code === 403) throw new Error('ikun网易云: 鉴权失败')\n      if (d.code === 429) throw new Error('ikun网易云: 请求过速')\n      throw new Error('ikun网易云: ' + (d.message || '获取URL失败'))\n    },\n  },\n]\n\n// ==================== 酷我音乐(kw) 后端接口列表（按优先级排列） ====================\n\nconst KW_BACKENDS = [\n\n  // === 后端1: 酷我流媒体直链（175.27.166.236:8928，返回二进制音频流，取自酷我流媒体音源） ===\n  // 注：该服务器atmos/atmos_plus/master返回200，其他音质返回400，但URL本身即为可播放地址，无需验证\n  {\n    name: '酷我流媒体',\n    fetch: async (songmid, quality, musicInfo) => {\n      const level = KW_STREAM_LEVEL_MAP[quality] || 'master'\n      const songIdTmp = musicInfo?.songmid || musicInfo?.id || musicInfo?.hash || musicInfo?.songId || musicInfo?.musicId || songmid\n      if (!songIdTmp) throw new Error('酷我流媒体: 找不到歌曲ID')\n      const songId = String(songIdTmp).trim()\n      // 该URL返回二进制音频流，URL本身即为可播放地址，直接返回无需验证\n      return 'http://175.27.166.236:8928/kwstream?id=' + encodeURIComponent(songId) + '&level=' + level + '&stream=1'\n    },\n  },\n\n  // === 后端2: Hello World KW 主API（musicserver.haitangw.cc，取自Hello World 260822） ===\n  {\n    name: 'HelloWorld KW 主API',\n    fetch: async (songmid, quality, musicInfo) => {\n      const hash = musicInfo?.hash || musicInfo?.songmid || musicInfo?.rid || musicInfo?.id || songmid\n      if (!hash) throw new Error('HelloWorld KW 主API: 找不到歌曲ID')\n      const levelMap = { atmos: 'atmos', atmos_plus: 'atmos_plus', master: 'master' }\n      const level = levelMap[quality]\n      if (!level) throw new Error('HelloWorld KW 主API: 不支持音质')\n      const res = await httpFetch('https://musicserver.haitangw.cc/v1/music/resolve-url', {\n        method: 'POST', timeout: 10000,\n        headers: { 'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0' },\n        body: { source: 'kw', rid: hash, level: level },\n      })\n      const d = res.body\n      if (d?.data?.url) return d.data.url\n      throw new Error('HelloWorld KW 主API: 无数据')\n    },\n  },\n\n  // === 后端3: Hello World KW 备用API（c.wwwweb.top，取自Hello World 260822，与WY同源） ===\n  {\n    name: 'HelloWorld KW 备用API',\n    fetch: async (songmid, quality, musicInfo) => {\n      const hash = musicInfo?.hash || musicInfo?.songmid || musicInfo?.rid || musicInfo?.id || songmid\n      if (!hash) throw new Error('HelloWorld KW 备用API: 找不到歌曲ID')\n      const qMap = { '128k': '128k', '320k': '320k', flac: 'flac', flac24bit: 'flac24bit', hires: 'hires' }\n      const q = qMap[quality]\n      if (!q) throw new Error('HelloWorld KW 备用API: 不支持音质')\n      const res = await httpFetch('https://c.wwwweb.top/music/url', {\n        method: 'POST', timeout: 10000,\n        headers: {\n          'Content-Type': 'application/json',\n          'User-Agent': 'lx-music-desktop/2.10.1',\n          'X-Api-Key': '',\n        },\n        body: { source: 'kw', musicId: hash, quality: q },\n        follow_max: 5,\n      })\n      const d = res.body\n      if (!d || isNaN(Number(d.code))) throw new Error('HelloWorld KW 备用API: 未知错误')\n      if (d.code === 200 && d.url) return d.url\n      if (d.code === 403) throw new Error('HelloWorld KW 备用API: 鉴权失败')\n      if (d.code === 429) throw new Error('HelloWorld KW 备用API: 请求过速')\n      throw new Error('HelloWorld KW 备用API: ' + (d.message || '获取URL失败'))\n    },\n  },\n]\n\n// ==================== 酷狗音乐(kg) 后端接口列表（按优先级排列） ====================\n\nconst KG_BACKENDS = [\n\n  // === 后端1: 海堂KG（musicserver.haitangw.cc，取自Hello World 260822，POST请求） ===\n  {\n    name: '海堂KG',\n    fetch: async (songmid, quality, musicInfo) => {\n      const hash = musicInfo?.hash || musicInfo?.songmid || musicInfo?.id || songmid\n      if (!hash) throw new Error('海堂KG: 找不到歌曲ID')\n      const levelMap = { '128k': 'standard', '320k': 'exhigh', flac: 'lossless', hires: 'hires', atmos: 'atmos', master: 'clear' }\n      const level = levelMap[quality]\n      if (!level) throw new Error('海堂KG: 不支持音质')\n      const res = await httpFetch('https://musicserver.haitangw.cc/v1/music/resolve-url', {\n        method: 'POST', timeout: 10000,\n        headers: { 'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0' },\n        body: { source: 'kg', rid: hash, level: level },\n      })\n      const d = res.body\n      if (d?.data?.url) return d.data.url\n      throw new Error('海堂KG: 无数据')\n    },\n  },\n\n  // === 后端2: 白姬KG（103.79.184.97，取自Hello World 260822） ===\n  {\n    name: '白姬KG',\n    fetch: async (songmid, quality, musicInfo) => {\n      const id = musicInfo?.hash || musicInfo?.songmid || musicInfo?.id || songmid\n      if (!id) throw new Error('白姬KG: 找不到歌曲ID')\n      const qMap = { '128k': '128k', '320k': '320k', flac: 'flac' }\n      const q = qMap[quality]\n      if (!q) throw new Error('白姬KG: 不支持音质')\n      const url = 'http://103.79.184.97/api/music/url?source=kg&songId={id}&quality={quality}&key=MOLAN-BAIJI'\n        .replace('{id}', encodeURIComponent(id))\n        .replace('{quality}', encodeURIComponent(q))\n      const res = await httpFetch(url, {\n        method: 'GET', timeout: 10000,\n        headers: { 'User-Agent': 'Mozilla/5.0', 'X-Card-Key': 'MOLAN-BAIJI' },\n      })\n      const d = res.body\n      if (d && d.url) return d.url\n      if (d && d.data && d.data.url) return d.data.url\n      throw new Error('白姬KG: 无数据')\n    },\n  },\n\n  // === 后端3: 星海KG（yy.zddyr.top，取自Hello World 260822） ===\n  {\n    name: '星海KG',\n    fetch: async (songmid, quality, musicInfo) => {\n      const id = musicInfo?.hash || musicInfo?.songmid || musicInfo?.id || songmid\n      if (!id) throw new Error('星海KG: 找不到歌曲ID')\n      const qMap = { '128k': '128k', '320k': '320k', flac: 'flac', hires: 'hires', atmos: 'atmos', master: 'master' }\n      const q = qMap[quality]\n      if (!q) throw new Error('星海KG: 不支持音质')\n      const url = 'https://yy.zddyr.top/lx/api/?source=kg&quality={quality}&mainHash={id}'\n        .replace('{id}', encodeURIComponent(id))\n        .replace('{quality}', encodeURIComponent(q))\n      const res = await httpFetch(url, {\n        method: 'GET', timeout: 10000,\n        headers: { 'User-Agent': 'Mozilla/5.0' },\n      })\n      const d = res.body\n      if (d?.url) return d.url\n      throw new Error('星海KG: ' + (d?.msg || '无数据'))\n    },\n  },\n]\n\n// ==================== 咪咕音乐(mg) 后端接口列表（按优先级排列） ====================\n\nconst MG_BACKENDS = [\n\n  // === 主接口: 云记（海堂）音乐接口 + 音质路径改写（取自云记音源） ===\n  {\n    name: '云记咪咕(海堂)',\n    fetch: async (songmid, quality, musicInfo) => {\n      const rid = String(musicInfo?.songmid || musicInfo?.id || songmid || '')\n      if (!rid) throw new Error('云记咪咕: 缺少歌曲ID')\n      // 云记固定以 standard 解析，再按面板音质改写 CDN 路径\n      const rawUrl = await htsResolveUrl('mg', rid, 'standard')\n      return await resolveMiguUrl(rawUrl, quality)\n    },\n  },\n\n  // === 备用1: 星海音乐源主后端（yy.zddyr.top，原主接口，降级为备用） ===\n  {\n    name: '星海主后端',\n    fetch: async (songmid, quality) => {\n      const res = await httpFetch('https://yy.zddyr.top/lx/api/?source=migu&songmid=' + songmid + '&quality=' + quality, {\n        method: 'GET', timeout: 8000,\n        headers: { 'User-Agent': 'Mozilla/5.0' },\n      })\n      const d = res.body\n      if (d && d.code === 200 && d.url) {\n        // 星海咪咕同样只回 128k 链接，沿用云记的路径改写把音质提上去\n        return await resolveMiguUrl(d.url, quality)\n      }\n      throw new Error('星海主后端: ' + (d?.msg || '无数据'))\n    },\n  },\n]\n\n// ==================== 汽水音乐(qs) 后端接口列表（取自星海音乐源） ====================\n\nconst createXinghaiQsBackend = (name, host) => ({\n  name: name,\n  fetch: async (songmid, quality, musicInfo) => {\n    const id = String(musicInfo?.songmid || musicInfo?.id || songmid || '')\n    if (!id) throw new Error(name + ': 缺少歌曲ID')\n    const params = {\n      source: 'qs',\n      name: musicInfo?.name || '',\n      singer: musicInfo?.singer || '',\n      songmid: id,\n      interval: musicInfo?.interval || '',\n      albumName: musicInfo?.albumName || musicInfo?.album || '',\n      quality: quality || '',\n    }\n    const query = Object.keys(params)\n      .map((k) => encodeURIComponent(k) + '=' + encodeURIComponent(params[k]))\n      .join('&')\n    const res = await httpFetch('https://' + host + '/lx/api/?' + query, {\n      method: 'GET', timeout: 10000,\n      headers: { 'User-Agent': 'Mozilla/5.0', 'X-Client': 'XingHaiMusicSource' },\n    })\n    const d = res.body\n    if (!d || Number(d.code) !== 200) {\n      throw new Error(name + ': ' + ((d && d.msg) || '接口无数据'))\n    }\n    const data = d.data || {}\n    let streamUrl = data.url || ''\n    // 汽水为抖音加密流，需把 key 拼到链接上\n    if (streamUrl && data.key && !/[?&]key=/.test(streamUrl)) {\n      streamUrl += (streamUrl.includes('?') ? '&' : '?') + 'key=' + encodeURIComponent(data.key)\n    }\n    if (!streamUrl) streamUrl = data.source_url || ''\n    if (!streamUrl) throw new Error(name + ': 未返回流媒体链接')\n    return streamUrl\n  },\n})\n\nconst QS_BACKENDS = [\n  createXinghaiQsBackend('星海汽水主线路', 'yy.zddyr.top'),\n  createXinghaiQsBackend('星海汽水备用线路', 'zrcdy.dpdns.org'),\n]\n\n// ==================== URL 缓存 + 限流（仿照云记） ====================\n\nconst URL_CACHE = new Map()      // key -> { url, expire }\nconst INFLIGHT = new Map()       // key -> Promise，同一首歌并发请求合并\nconst requestTimeList = []       // 滑动窗口内的请求时间戳\n\nconst sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))\n\n// 滑动窗口限流：窗口已满时先排队等待，等待超过上限才抛错（云记策略为直接抛错，这里加了短排队提升体验）\nconst acquireRateSlot = async () => {\n  const deadline = Date.now() + RATE_LIMIT_MAX_WAIT\n  for (;;) {\n    const now = Date.now()\n    while (requestTimeList.length > 0 && now - requestTimeList[0] >= RATE_LIMIT_WINDOW) {\n      requestTimeList.shift()\n    }\n    if (requestTimeList.length < RATE_LIMIT_MAX) {\n      requestTimeList.push(now)\n      return\n    }\n    const wait = RATE_LIMIT_WINDOW - (now - requestTimeList[0]) + 10\n    if (Date.now() + wait > deadline) {\n      throw new Error('请求过于频繁，限制' + RATE_LIMIT_MAX + '次/' + (RATE_LIMIT_WINDOW / 1000) + '秒，请稍后重试')\n    }\n    DEBUGLog('[限流] 窗口已满，等待', wait, 'ms')\n    await sleep(wait)\n  }\n}\n\nconst pruneCache = () => {\n  const now = Date.now()\n  for (const [key, val] of URL_CACHE) {\n    if (val.expire <= now) URL_CACHE.delete(key)\n  }\n  while (URL_CACHE.size > CACHE_MAX_ENTRIES) {\n    const oldest = URL_CACHE.keys().next()\n    if (oldest.done) break\n    URL_CACHE.delete(oldest.value)\n  }\n}\n\nconst withUrlCache = async (cacheKey, loader) => {\n  const now = Date.now()\n  const cached = URL_CACHE.get(cacheKey)\n  if (cached) {\n    if (cached.expire > now) {\n      DEBUGLog('[缓存命中]', cacheKey, '剩余', Math.round((cached.expire - now) / 1000) + 's')\n      return cached.url\n    }\n    URL_CACHE.delete(cacheKey)\n  }\n\n  const pending = INFLIGHT.get(cacheKey)\n  if (pending) {\n    DEBUGLog('[合并请求]', cacheKey)\n    return pending\n  }\n\n  const task = (async () => {\n    await acquireRateSlot()          // 仅缓存未命中时占用限流额度\n    const url = await loader()\n    URL_CACHE.set(cacheKey, { url: url, expire: Date.now() + CACHE_TTL })\n    if (URL_CACHE.size > CACHE_MAX_ENTRIES) pruneCache()\n    return url\n  })()\n\n  INFLIGHT.set(cacheKey, task)\n  try {\n    return await task\n  } finally {\n    INFLIGHT.delete(cacheKey)\n  }\n}\n\n// ==================== 获取音乐URL（缓存 + 限流 + 多后端轮询） ====================\n\nconst handleGetMusicUrl = async (source, musicInfo, quality) => {\n  const songId = musicInfo?.hash ?? musicInfo?.songmid ?? musicInfo?.id\n  if (!songId) throw new Error('无法获取歌曲ID')\n\n  let backends = {\n    tx: TX_BACKENDS,\n    wy: WY_BACKENDS,\n    kw: KW_BACKENDS,\n    kg: KG_BACKENDS,\n    mg: MG_BACKENDS,\n    qs: QS_BACKENDS,\n  }[source]\n\n  if (!backends) throw new Error('未知音源: ' + source)\n\n  // 酷我音乐：高音质（atmos/atmos_plus/master）走流媒体直链，普通音质走星海等其他后端\n  if (source === 'kw') {\n    const highQuality = ['atmos', 'atmos_plus', 'master']\n    if (highQuality.includes(quality)) {\n      // 高音质只走酷我流媒体（索引0），不做降级\n      backends = [backends[0]]\n    } else {\n      // 普通音质跳过酷我流媒体（索引0），走星海等其他后端\n      backends = backends.filter((_, i) => i !== 0)\n    }\n  }\n\n  const cacheKey = source + '-' + songId + '-' + quality\n\n  return withUrlCache(cacheKey, async () => {\n    const errors = []\n\n    for (const backend of backends) {\n      try {\n        console.log('[' + source + '] 尝试后端: ' + backend.name + ' ID: ' + songId + ' 音质: ' + quality)\n        const url = await backend.fetch(songId, quality, musicInfo)\n        if (url) {\n          console.log('[' + source + '] ' + backend.name + ' 成功')\n          return url\n        }\n      } catch (e) {\n        errors.push(backend.name + ': ' + e.message)\n        console.log('[' + source + '] ' + backend.name + ' 失败: ' + e.message)\n      }\n    }\n\n    throw new Error('所有后端均失败（共' + backends.length + '个）\\n' + errors.join('\\n'))\n  })\n}\n\n// ==================== 注册请求事件 ====================\n\non(EVENT_NAMES.request, ({ action, source, info }) => {\n  switch (action) {\n    case 'musicUrl':\n      return handleGetMusicUrl(source, info.musicInfo, info.type)\n        .then((data) => Promise.resolve(data))\n        .catch((err) => Promise.reject(err))\n    default:\n      return Promise.reject('action not support: ' + action)\n  }\n})\n\n// ==================== 初始化音源 ====================\n\nconst musicSources = {}\nMUSIC_SOURCE.forEach((item) => {\n  const nameMap = {\n    tx: 'QQ音乐',\n    wy: '网易云音乐',\n    kw: '酷我音乐',\n    kg: '酷狗音乐',\n    mg: '咪咕音乐',\n    qs: '汽水音乐',\n  }\n  musicSources[item] = {\n    name: nameMap[item] || item,\n    type: 'music',\n    actions: ['musicUrl'],\n    qualitys: MUSIC_QUALITY[item],\n  }\n})\n\nsend(EVENT_NAMES.inited, {\n  status: true,\n  openDevTools: false,\n  sources: musicSources,\n})\n\nconsole.log('[墨澜聚合音源 v2.4.0] 已加载完成')\nconsole.log('[QQ音乐] 后端数: ' + TX_BACKENDS.length + '（主: 云记）' + ' Cookie: ' + (HAS_TX_COOKIE ? '已配置' : '未配置'))\nconsole.log('[网易云音乐] 后端数: ' + WY_BACKENDS.length + ' Cookie: ' + (HAS_WY_COOKIE ? '已配置' : '未配置'))\nconsole.log('[酷我音乐] 后端数: ' + KW_BACKENDS.length)\nconsole.log('[酷狗音乐] 后端数: ' + KG_BACKENDS.length)\nconsole.log('[咪咕音乐] 后端数: ' + MG_BACKENDS.length + '（主: 云记）')\nconsole.log('[汽水音乐] 后端数: ' + QS_BACKENDS.length)\nconsole.log('[缓存/限流] 缓存 ' + (CACHE_TTL / 60000) + ' 分钟 | 限流 ' + RATE_LIMIT_MAX + ' 次/' + (RATE_LIMIT_WINDOW / 1000) + ' 秒')\n";
var MOLAN_LX_SOURCE = "/*!\n * @name \u58a8\u6f9c\u805a\u5408\u97f3\u6e90\n * @description \u5168\u5e73\u53f0\u652f\u6301flac\uff0cqq/wy/kw/kg/mg\u652f\u6301\u6bcd\u5e26\uff0c\u65b0\u589e\u6c7d\u6c34\u97f3\u4e50\n * @version 2.4.0\n * @author \u767d\u59ec9527(2449067834)\n * @homepage https://github.com/baiji6/molanyinyueyuan\n * @license MIT\n * @update 2026-11-29\n * @changelog\n *    1. \u6c7d\u6c34\u65b0\u589e\u97f3\u8d28\n      2.\u9177\u6211\u66f4\u6362\u5b98\u65b9API\n * @tx_cookie null\n * @wy_cookie null\n */\nvar \u0645='99de9863.5f2fe2af.4888189c.105351';function \u0638\u0630\u062a(s,k){var h=k>>>0,i;for(i=0;i<s.length;i++){h^=s.charCodeAt(i);h=Math.imul(h,16777619)>>>0}h^=h>>>16;h=Math.imul(h,2246822507)>>>0;h^=h>>>13;h=Math.imul(h,3266489909)>>>0;h^=h>>>16;return (h>>>0).toString(16).padStart(8,'0')}function \u062f\u0628\u062f\u0632(s){return s.replace(/\u0645='[^']*'/, '\u0645=' + String.fromCharCode(39) + '__SC_PLACEHOLDER__' + String.fromCharCode(39))}function \u0643\u0666(s){s=String(s);if(s.charCodeAt(0)===0xfeff)s=s.slice(1);return s.replace(/\\s+/g,'')}function \u062b(s){var o='',i;for(i=0;i<s.length;i++)o+=String.fromCharCode((s.charCodeAt(i)^(i*7+11)&255));return o}var \u0639=(function(){var r=(globalThis.lx&&lx.currentScriptInfo&&lx.currentScriptInfo.rawScript)||'';if(\u0643\u0666(r).length<100)return true;var m=\u062f\u0628\u062f\u0632(\u0643\u0666(r)),e=\u0645.split('.');return \u0638\u0630\u062a(m,2704968940)===e[0]&&\u0638\u0630\u062a(m.split('').reverse().join(''),286460167)===e[1]&&\u0638\u0630\u062a(m.toUpperCase(),2704968940^286460167)===e[2]&&m.length===+e[3]})();\nvar \u0645\u0633\u0625=true;function \u063a\u0665\u0662(){var r=(globalThis.lx&&lx.currentScriptInfo&&lx.currentScriptInfo.rawScript)||'';if(\u0643\u0666(r).length<100)return '';var m=\u062f\u0628\u062f\u0632(\u0643\u0666(r));return \u0638\u0630\u062a(m,2704968940)+'.'+\u0638\u0630\u062a(m.split('').reverse().join(''),286460167)+'.'+\u0638\u0630\u062a(m.toUpperCase(),2704968940^286460167)+'.'+m.length}function \u0642\u0664\u0644\u0641(u,cb){try{lx.request(u,{method:'GET',timeout:8000},function(e,r){cb(e,r)})}catch(_){cb(1,null)}}function \u064a\u0669\u062d\u0637(nonce){var fp=\u063a\u0665\u0662();if(!fp)return;var sig=\u0638\u0630\u062a(fp+'|'+nonce,3188811920);\u0642\u0664\u0644\u0641(\"http://molan.guoyue2010.cn/verify.php\"+'?a=verify&nonce='+encodeURIComponent(nonce)+'&fp='+encodeURIComponent(fp)+'&sig='+sig,function(e,r){try{if(e||!r||r.statusCode!==200){return}var v=JSON.parse(r.body);if(v&&v.ok===1&&v.token){var t=v.token.split('|');if(t.length===5&&t[0]===nonce&&\u0638\u0630\u062a(t[0]+'|'+t[1]+'|'+t[2],3188811920)===t[3]&&Math.abs((Date.now()/1000|0)-(+t[1]))<=(v.expires||300)){\u0645\u0633\u0625=true}else{}}else{\u0645\u0633\u0625=false}}catch(_){}})}(function(){try{if(!globalThis.lx||!lx.request)return;\u0642\u0664\u0644\u0641(\"http://molan.guoyue2010.cn/verify.php\"+'?a=challenge',function(e,r){try{if(e||!r||r.statusCode!==200){return}var d=JSON.parse(r.body);if(!d||!d.nonce){return}\u064a\u0669\u062d\u0637(d.nonce)}catch(_){}})}catch(_){}})();\nvar \u062d\u0627\u0644\u0629\u0627\u0644\u062a\u0635\u062d\u064a\u062d\u0627\u0644\u0645\u0643\u062a\u0634\u0641\u0629=(function(){var \u0627=0,\u0628=+new Date,\u062a;for(\u062a=0;\u062a<2000;\u062a++)\u0627=(\u0627+\u062a*3)%1000003;var \u062b=(+new Date-\u0628)>800;var \u062c=false;try{if(!globalThis.lx)\u062c=!/native code/.test(Function.prototype.toString.call(Function.prototype.toString))}catch(e){}if(\u062b&&\u062c){debugger}return \u062b||\u062c})();var \u0627\u0644\u0645\u0635\u0641\u0648\u0641\u0629\u0627\u0644\u0645\u0634\u0641\u0631\u0629=[[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[140,147,145,143,241,228,230,157,156,138,99,110,109,60,6,116,100,116,0,22,108,182,179,176,150,157,135,190,164,181,132,138,247,110,127,115,78,41,71,80,124,109,95,74,10,145,159,201,176,194,169,162,189,129,135,151,119,100,114,75,91,33,45,85,87,12,27,22,145,249,238,210,168,148,227,226,224,231,202,56,26,37,15,89,88,43,32,44,10,2,3,246,158,136,171,167,173,176,171,234,212,195,194,114,14,33,16,5,10,57,47,121,89,94,180,187,168,215,198,214,168,186,179,144,130,147,102,122,111,73,75,43,114,106,110,94,76,4,128,175,163,145,157,243,190,185,136,129,131,107,97],[242,229,248,203,140,130,119,58,45,21,21,13,48,114,117,80,83,84,185,249,246,204,216,201,241,231,171,194,195,198,126,63,18,1],[247,207,205,48,36,17,18,26,11,118,41,79,100,14,19998,145,159,179,203,204,20118,26041,25484,38731,36255],[11,34,29,44,76,26744,20315,19968,21463,29983,65326,38548,32371,37134,35627,207],[63,47,80,82,35298,26540,25486,21445,231,232],[37241,25108,19979,25482,21305,235,236,21083,23344,26766,32674,23686,162,220,223,198,39],[74],[20053,35651,21572,21616,184,28152,22712,152],[181,180,243,210,212,217,62,40,45,25,86],[26285,28126,239,20,116,101,20093,25920,25371,38882,36132],[30250,22958,50,51,89,62,19992,25903,25406,38873,36105],[26231,27920,89,78,62,19,26062,25941,25534],[35834,27770,36274,26068,249],[73,191,162,162,145,157],[163,159,131,255,223,227,208,249,214,45,60,35,44,5,20,110,104,99,18,94,20,252,251,234,194,215,197,184],[245,224,243,211,32761,26292,20163,115,100,35716,27692,36770,36879],[252,195,33,63,33,20,22,77,44,58,51,30,29,97,177,174,179,147,130,130,189,185,180,137,137,233,60,44,44,28,10,51,49,77,75,70,65,189,128,167,155,191,138,234,186,181,140,157,143,111,125,102,85,35,47,70,68,72,31,14,73,185,164,159,209,171,254,245,230,215,158,130,26,60,49,17,24,5,48,59,51,10,5,22,243,248,233,194,201,169,252,236,236,220,202,122,2,45,29,23,31,113,56,55,10,3,13,237,227],[26197,27958,27649,27743,22881,30005,32439,36328],[14,120,114,104,94,80,74,176,190,168,146,152,142,240,250,240,206,216,210,40,62,48,10,16,30,104,57,53,1,29,17,229,249,205,201,213],[97,92,94,72,179,165,230,147,135,147,178,250,241,195,222,202,34,59,64,81],[20192,30200,20033,218,192,222,163,253,173,20964,24098],[165,129,152,194,170,33980,26548],[21242,20439],[142,131,32612,23620,27404,26253,35,37],[118,34,78,25,0,114,41,79,66,73,169,235,253,222,132,141,236,230,224,219,136],[6,124,98,106,93,80,127,182,174,252],[51,2,25,20,184,168,169,145,140],[26311,28064,27839,27853,20175,32348,36209],[23397,25937,145,160,167,176,137,142,32671,23617,60,21,31,11,82,114],[65438,20150,130,151,23354,26080,58,46,17,23,9,63,37,33,21148,23533,26693,37074,20456,162,153,140,157,65434],[216],[33787,21421,35,63,84,22822,36135],[65,23426,38478,36818,22243,8],[16,30,6],[143,155],[208,21225,37893,177,240,155,38630,28140,120],[226,233,209],[142,27496,24182],[99,21507,20056,90,63],[68,111,46],[84,82,79,191,182],[161,189,182,154,128,130],[26344,28053,210,211],[26530,36691,22124,26073,25546,65371,45,42,20,10,39],[65445,20067,109,98,23521,26061,21,44,59,52,31,5,1,39428,38712,36334,36114,24428,25115,25399,65408],[29,22741,28660,74,86,76,70,102,105,120],[26652,28179,39637,28221,24,111,137,231,156,207,199,216,192,187,183,227,248,210,56,58,40],[81,74,69,146,155],[30979,65472,35596,31483,21731,37205,35650],[196,135,240,234,229],[222,247,242,218,105,118,28,41],[27869,27755,38841,19985],[30,27661,27739,38889,20033,81,27,21560,31426,26024,237,226],[105,108,95,92,69,78,183,162,163],[9,14,26383,36612,22033,21269,25692,26066,30239,35189,23371,20059,29873,37980,25596],[160,187],[26358,28051,21561,21531,191,144,26501,36750,22159,38066,25566],[173,213,204,140,63,37,41,80,30,14,119,110,104,19,88,79,162],[21517,21703,38842,19988],[20201,35783,51,72,46,35,20019,25882,25377,38700,36322,225],[127,105,110,95,92,87,186,173,229,161,190],[90,85,245,186,183,138,157,128,179,241,229,204,193,213,51,59,105,79,70,86,34,39,53],[30390,22826,182,175,221,178,25961,26100,25565],[161,244,236,228,212,219,195,118,97,109,78],[27597,26190,20128,36827,114,63,38,4,54,87,33,108,108,68],[106,97,124,75,70,93],[20053,65379,107],[120,123,78,65,22,244,249,160,151,155,131,247,186,228,203,218,217,42,47,115,76,90,86,51,107,105,29,67,75,188,182,154,149,151,234,227,233,200,197,131,40,63,50],[94,87,175,166,160,133,142,148,245,236,216,211,219,251,101,96,115,94,89,52,39,83,79,95,76,182,181,163,150,171,183,175,212,223,206,195,211,41,34,104,28,24,12],[166,177,132,159,233,171,163,148,215,221,49,121,52,18,17,26,109,59,99,81,5,76,169,184,175,158,199,147,247,231,231,214,192,209,127,60,21,31,11,52,122,100,86,92],[34014,26518],[],[48,59,48],[66,88,80,35,62,53,116],[117,99,80,89,86,173,188,163,223,187,176,166,171,21579,24105,32658,23734,54,23326,27633],[115,32564,23434,21684,20201,174],[163,141,155,142],[26361,28138,21538,21522],[234,251,238,46,101,120,89],[122,41,52,64],[95,27,122,96],[64,78,115,115,35269,26445,25453,21284,200,201,165,195,199,168,251,202,35,113,26028,25907],[76,182,180,173,137],[224],[23421,25897,249,136,159,152,123],[229,38629,28129,2,106,31446,21407,23961,28295,65297,31553,24450],[30254,22946,14,55],[26462,30598,26749,20312],[115,116,74,84],[106,156,149,135],[175,134,157,148,224,180,170,159,194,47,34,37,24,5,8,106,97,103,75,26,75,191,188,180,158,132,134,235,165,229,222,135,209,99,102],[26247,28128,201,254,142,131,25120,20056,21104,27443,26264,40,88],[155,197,206,54,116],[59,121,25],[13,19,115,107,115,91,70,74],[78,78,80,75,189,165],[35798,27806,36620,20040,39020,32425,65515,38594,21183],[28045,22771,167,220],[26240,28157,21547,21545,145,134,32615,23641,27403,26240,32,32],[37319,25278,20065,25588,21423,65,86],[52,52,18,5,18],[27,23,124],[108,85,93,84,171,186,238,200,197,223,179,184],[73,180,169],[27444,24274],[37349,25240,20159,25366,21325,159,112,26469,36782,22191,25884,25461],[253,237,22,12,35232,26606,25552,21379,37,42,32571,23597,27495,26324,148,140],[0,34,30,5,11,68,97,119,92,75,250,154,155,219,23025,30149,217,199,203,131,148,25309,20051,21093,27404,26253,35,37],[20136,30000,20121,34,120,64,78,177,166,235,223,38567,32326],[107,72,91,78,177],[251,25286,21074],[222],[37350,29275,38728,20198],[251,145,104],[58,14,23,65,35],[90,63,21508,31470,20217,36863,22264,21117,23310,30259,37900,65509,32734,23682,35181,23363,20051,29865],[37,27645,24073,26809,20380,23378,20161,214],[167,172,238,133,142,133,229,249,168,201,199,215],[27790,27866,20190,25397,21356,128,145,35675,27673,118],[239,242,203,212,204,54,62,56,1],[197,220,126,35,48,3,6,121,60,126,94,71,88,189,164,182,214,198,205,167,187,176],[15,22,14,10,114,121,97,16,31,15,236,235,238,177,129,137,231,241,191,147,239,203,52,61,21,24,8,59,39,62,17,23,99,169,164,175,155,162,133,253,193,232,200,132,147,110,127,105,65,95],[71,27615,24111,34913,20854,35801,27751,23009,36330,192,209],[27983,22581,105,158,238,227,20211,26074,25569,38764,36258],[191,169,174,159,156,151,250,237,165,225,254,96,113,32630,23658,27450,26271,81,83],[144,129,249,244,176,141,214,202,42],[195,227,209,196,200,5,38,54,31,10,69,91,88,26,22838,29956,154,134,132,194,215,35605,27867,36691,37020],[199,57,38,62],[20176,35788,58,55,39,40,32573,23587,27493,26326,154,138],[112,104,97,90,69,89,189,165],[87,94,85,172,184,252,210,199],[189,186,137,152,143,180,228,232,203,216,206,47,49,110,11,7,12],[143,144,238,224],[226,253,157,194,47,34,37,24],[145,110,96,112,78,1,12,122,103,103,94],[41,18,29,17,117,125],[27748,27680,26125,26041,19982,25477,21308],[8,9,21737,24135,20163,26346,208,165,201,222,194,65459,254,249,12,7,98],[237,226],[26562,36659,22092,26105,25578],[173,32642,23718,130,42,36,34,26,16,63,126,65286,26081,27881,35272,23520],[151,111,112,44],[73,70,95,40,38,105,84,82,79,191,182],[27745,27711,20029,25496,21451,29,242,21097,23298,26768,206],[96,28,227],[155,241,202],[37272,25227,20138,25385,21336],[193,239,227,140,23,46,63,93,25992,25903,25092,35820,27464,26305,26062,27457,38691,36327],[133,19,32,21,26,5,126,44,45],[88,4,21,126,102,104,72,82,27],[33838,26374,115,2],[124,70,178,185,175,168,133,147,240,239,166,246,255,135,22869,30049,5,35,39],[152,137,176,152,215,170,175,20151,26014,25517,38824,36222,109],[27807,27821,20143,25382,21341,143,128,21650,24286,20044,26195,75,44,78,71,73,65338,97,112,135,158,229],[239,198,221,212,32,116,106,95,14,106,97,34,88,24,67,190,249,175,144,147,150,176,246,238,144,231,232,27,30,11,79,70,87,61,122,112,65,79,81,181,168,131,222,128,242,229,249,221,217,143,44,38,47,81,3,82,49,62],[3,32518,26193,20200,38791,20019,67,53,21518,31440,25946,27,252],[91,4,2,100,108,104,14],[41,123,83,82,91,228],[37212,25143,20198,25453,21284,200,201,21545,24071,20099,26282,144,229,9,30,2,65395,62,57,76,71,34],[25900,21268,30174,25664,26022,37993,25383],[128,236,251,234,212,203,198,38,32,43,29,65,15,99,96,84,29,12,175,179,181,140,216,146,245,245,234,208,153,128,117,101,107],[33927,26553,218,105,225,35736,21588,20779,24311],[40,51],[43,21607,24172,35814,27726,102],[126,119],[67,68,179],[181,204],[151,230,252],[226,213,193,3,106,100],[27422,26299,20047,36622,65,3,124,110,89],[20198,35794,21683,21633,57,30,32527,23601,27539,26168,136,184],[40,42,12,9],[103,151,152,154,35098,26468,25414,21373,175,160,21618,24126,26781,24403,24393,24190,85,32,51,70,89,36],[230,180,172,221,178],[250,230,253,212,222,193,56,32,42,17,27,79,112,105,117,89,95,11,174,188,181,151,136,137],[231],[56,3,40],[49,48,77,38904,20054,96,8,21545,31293,26041,254,211],[105,86,80,79],[20145,35695,155,144,212,28060,22756,180],[25221,26617,21729,31349,22486,22973,36254,65470,20956],[21556,21504,23320,25862,220,147,114,127],[23873,37347,32715],[107],[37150,25205,20008,25515,21478,10,15,32736,23744,27520,26121,191,169],[107,82,65,77,32655,26310,20049,197,202],[79,166,189,180,128,212,202,191,238,202,216,130,45,61,40,1,4,76,122,122,44,72,7,15,178,191,178,149,136,201,233,237,233,209,204,202,39,97,34,21,27,111,99,96],[199,153,135,237,192,250,206,208,157,111,123,103,14,14,21,114,125,117,81,76,112,170,190,160,205,170,188,226,227,213,209,228,60,106],[213,237,235,222,198,243,60,60,41,20,79,81,70,44,19968,119,125,145,237,226,25881,25988,25485],[137,196,60,106],[41,39,20,5,18,97,96,103,19,127,116,234,239],[74,111,111,125,93,10,65,182,186,181,155,135,148,192,255,243,208,244,209,52,60,47,45,26,13,116,96,35,66,70,190,236],[80,12,25],[183,188,188,207],[209,135,145,175],[248,251,206,193,223,97,121,98,9,3,76,113,117,106,74,84,78,184,189,239,146,142,146,178,254,182,157],[198,208,62,62,40,29,7],[4,10,63,55,35321,26497,25513,21464,12,13,26610,36611,22044,25684,26058,37917,25403],[37140,25103,20014,25509,21468,16,1,20177,26084,25543,38670,36288,199],[36,38848,36102,31,240],[65493,26093,30187,33987,26621],[155,130,145,253,32735,26262,20001],[65438],[27529,136],[37178,25193,27958,23280,20298,46,35,25152,20024,21008,27539,26168,136,184],[11,110],[65331,19981,23,248,134,143,186,130,209,190,186,160,22968,144,129,33889,26435,48,79,71,17,33,65280],[245],[170,32767,23491,185,38621,28153,234,130,32586,23308,99],[184,177,133,155,150,54,37,33,30,8,7],[244,37165,25152,38847,20011,43,77,21526,31480,25970,3,20],[33917,26487,28,83,171,20835,26217,22733,38501,32384],[52,32,62],[33673,21475,26175,28072,26567,21088,22164,19983,29354,22956,36269,65419,35653,26729,26433,32514,32402,21579,37309,35770],[163,162,164,137,176,239,227,224],[157,136,235,251,32721,26284,20027,155,124,26465,30627,38244,35719],[212,164],[193,54,48,38,67],[47,6,29,20,96,52,42,31,65,183,190,174,146,216,134,237,224,237,151,215,205,113,56,47,29,3,79,111],[115,112],[117,121],[189,168,129,202],[170,164,222,204,194,244,238,236,26,4,14,60,34,84,94,92,106,100,126,140,130,148,174,172,186,196,244,226,220,206,196,58,44,46,20,2,12,126,100,106,92,94,84,162,188,142,132,154,236,238,244,194,135,147,107,103,119,75,67,87,39,51,42,19],[196,222,218,193,55,0,45,11,24,7,62,94,87,31,22829,29961,157,155,143,199,200,20202,26045,25480,38775,36251],[26790,28249,39571,28227,82,37,55,33,86,55,1,30,122,225,249,165,162,152,254,228,226],[45,24,2,127,121,122,75],[50],[68,87,133,178,163,148,157,132,253],[223],[157,151,243],[239,198,152,207,49,38,40,18,14,75],[155,34,59,36,28,6,110,104,49],[15,71],[122,125,112,67,20,10,255,254,202,194,194,172,175,163,137,143,150,119,109,116,81,20,16,118,37,108,73,88,79,190,231,178,128,133,219,224,225,240,194,204,63,108,39,28,80,30,119,121,101,112,80,30,165,188,164,130,204,144,233,234,234,212,220,222,111,50,53,6,15,9,121,123,67,76,10,176,179,180,197,186,173,213,213,205,147,247,225,22,0,8],[127,118,141,132,227],[147,21613,21607,38682,20148,206,174,21643,31327,26079,96,113],[27792,27820,20140,25383,21338,142,131,32612,23620,27404,26253,35,37],[214,242,251,243],[37164,25159,27916,23274,20260],[20,31,18,109,50,40,29,68,75,191,175,171,222,136,239,254,245,206,211,159,104,102,114,87,23,13,49,100,105,76,66,84,181,249,232,141,128,151],[33836,26372,77,5],[26058,27892,33643,21277,27530,26127,161,163],[161,143,156,142,254,228],[27805,27819,20145,25380,21343,145,134],[35664,21660],[63,37,48,19,3,2,125,127,111,82,70,8,184,186,171,157],[37124,25215,20062,25525,21484,0,17,26374,36623,22024,25696,26054,37897,25415],[121,108,82,84,78],[110,97,135],[175,144,147,150],[150,225],[158,195,205,55,49,5,18,20,7,34],[27680,27772,20092,25559,21386,94,51,26733,20296,29318,24622,24536,24297,65476,158,152,142,234,238,242,205,209,199,99],[30,25,108,103,113,3,27,12,189,251,183,136,157,150,249,233,168,201,199,215,125,36,49,0,7,6,63,122,72,93],[67,99,81,68,72,133,166,182,159,138,197,219,216,154,22966,30084,26,6,4,66,87,37398,26458,22821,36134],[93,182,251,160,141,128,131,237,164,236,208,152],[140,179,167,167,211,165,197,243,224,238,26],[233,229,237,213,210,204,42,51],[214,193,212,50,32538,26197,20204,82,71,37478,26442,22837,36118],[26490,30634,38793,28385,86,59],[46,13,120,87,33,26390,35821,21005,21623,21597,38708,36314,36102,24416,65439,20307,30172,25365,21324,21445,38063],[102,108,66,74,169],[120,148,154,143,167,38681,20145,193,171,21640,31314,26072,157,114],[228,31009],[169,164,179,142,133,144,111,122],[223,220,215,58,45,16,2,3],[34,44,29,17,5,119,123,101,91],[27428,26261,19993,36724,43,68,79,83,143,252,158],[83],[9,177,176,232,147,153,141,188],[221],[229,242,183,147,210,195,54,48,54,93,26,10,96],[130,158,107,61],[121,115,76,0,11,109,59],[85,58,32843,21508,25502,21461,36857,22022,227,242,202],[123,86,78,92],[24],[142,153,129,230,223,243,208],[254,233],[27849,27799,20069,25584,21411,69,74,26443,36808,22229,25771,25859,38102,25474],[26467,36752,22189,25795,25947,22304,22351,65330,82,67,191,179,240],[37141,25096,38887,20051],[30330,23006,98,99,233,238,25275,20221,21215,27606,26211,197,255],[234,231,242,201,159,133,242,244,227],[183,167,168,202,35178,26388,25366,21325],[167,191,128,220,207,41,103],[230,201,39,33,43,30,8,75,38,32,53,16,7,150,184,162,142,142,214,184,214,236,221,198,204,55,49,96,78,89,90,60,93,52,15,29,19,147,233,134,134,135,137,244,160,238,225,157,26,120,127,74,71,84,43,32,45,14,4,20,246,234,128,140,155,138,248,223,226,208,226,205,39,97,112,67,88,52,34,58,27,30,102,144,131,143,181,216,195,242,252,235,218,138,230,57,40,45,18,65,71,81,97,118,92,67,64,255,254,200,199,194,171,184,189,150,135,130,20,59,33,23,25,5,63,89,96,90,74,84,180,231,242,193,222,202,160,184],[97,69],[9,104,127,118,78,18,8,253,164,177,128,135,134,227,234,200,199,201,41,120,37,25,30,22,120,122,100,73,27,67,188,229,183,205,196,139,232,251,238,209,134,214,54,61,42,28,25,127,60,121,73,90],[97,37190,29435,38696,20102,144,216,21753,31245,26089,174,163],[151,175,173,144,132,177,242,250,235,214,137,239,4,110,20094,49,63,83],[171,22599,28422,32971,21636,38728,28198,141,46,101,108,77,90,83,67,53,24050,21151,36695,23469,25292],[196,205,252,220,147,102,107,32636,23660,27428,26261,91,77],[129],[99,27487,90],[53,94,77,115,2,21,250,21532,24152,20214,26329,205,210,196,205,247,65468,235,10,1,16,95],[113,81,79,178,186,151,144,152,141,248,171,205,234,136,20124,19,25,13,73,78,25115,19997,21055,27510,26307,101,159],[35639,26171,19969,36647,22064,35632,21692,29384,27407],[205,194,20116,26043,25474,38733,36253,128],[65408,20156,136,137,26282,26068,30394,38075,95,21199,23516,26738,36867,20251,69,93,185,179,167,166,149,195,177,181,20067,21320,138,208,47,12362,53,25,65377],[240,120,23626,35735,21623,31387,89,62],[7,19,12,21,125,96,96],[122,98,96,87,68,125,169,184,182,141],[93,69,66,175,167,174,150],[157,165,149,131,149],[167,142,230,226,234,209,201,136,103,103,116,83,70,41,121,97,79,73,23,251,151,163,156,133,141,240,240,163,143,134,137,127,11,49,12,7,3,74,109,101,121,64,80,252,251,246,199,193,169,167,172,147,253,229,12,26,14,85,84,15,119,126,101,31,109,68,191,160,169,212,200,164,250,251,235,222,203,138,97,125,74,95,92,53,38,35,8,23,111,182,182,170,146,144,192,204,235,231,221,217,207,114,125,116,69,71,87,37],[222,235,38722,20220],[26506,37138,32548],[15,63,32,66,38882,20060],[32591,26118,20113,38860,20090],[72],[156,166,146,153,143,200,229,243,208,207,134,22,31,103,22901,30017,37,67,71,63,16],[147,140,190,205,203,156,213,50,106,61,70,70,67,33],[231,193,220,202,57,61],[28112,22608,2,3,73,78,25989,25952,25441],[16,3,22,105,46,44,17,4,23,234,228,243,203,197,215,171,190,169,128,154,146,105,118,124,66,87,53,122,123,72,66,95,189,182,175,198,157,135,163],[28010,22538,76,117,19,4,25261,20163,21237,27580,26141,211,213],[22,22812,36349,237,226],[131,163,145,132,136,197,230,246,223,202,133,27,24,90,22902,30020,90,70,68,2,23,26376,30524,38349,35628],[27793,27823,20141,25384,21339,141,130,20052,25979,25410,38797,36189,64],[33980,26548,221,149,234,20768,26152,22658,38436,32451],[26181,27942,20087,22436,21627,35738,27738,22822,36135],[23,30,21,108,49,41,18,25,23,228,231,241,198,192,213,190,190,138,131,131,57,55,36,21,2,17,112,119,44,79,68,72,176,190,180,142,135,200,237,224,247],[47,98,83,85,17],[64,78,171,184,180,143,159,131,249,165,243,221,194,193,61],[149,168,151,178,186,196,222,247,150,37216,20929,22886,36199,65397,36768,22205,21377,23006,38142,25498],[197,237,225,242,218,203,204,97,122],[232,220,221,214,60,42,9,2],[27413,26278,20040,36611,90,6,115,107,98,99,25,18,191,161,179]];var \u0648\u0660=[195,176,119,69,116,117,162,118,195,50,116,119,75,188,117,116,195,69,113,80,195,201,113,112,113,69,114,126,201,114,116,114,222,114,113,114,69,113,138,56,114,114,113,103,117,117,114,69,113,47,103,117,117,113,215,118,118,117,1,116,66,125,190,118],\u0635\u0668\u062c=[122,15,100,122,84,96,122,151,98,101,104,98,96,33,242,101,98,122,151,97,100,192,97,98,97,151,103,64,122,229,97,97,103,151,103,110,192,97,97,103,151,103,192,172,97,97,103,151,103,154,122,253,97,97,103,122,172,101,101,97,235,100,101,106,98,122,97,111,240,100],\u063a\u0648\u0666\u0638=[92,1,114,202,189,84,92,100,33,159,240,146,251,153,103,9,61,245,156,150,90,105,12,211,21,154,128,224,108,49,209,22,135,169,84,111,52,222,19,132,252,100,222,55,220,230,107,172,136,204,58,223,227,69,175,114,24,94,198,230,131,83,32,20,9,204,238],\u0632\u0665\u062a;function \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644\u0627\u0644\u062b\u0627\u0644\u062b(\u0623\u062a\u0632,\u0627\u0635\u0647,\u0648\u062e){var \u0622\u0633\u062d\u0638=[6,7,2,3,4,5,1,0],\u0644\u0663\u0638=[0,0,0,0,0,0,0,0],\u0639\u0630\u0638\u062b=0,\u0627\u0635\u0646\u0628;function \u063a\u0638(p){return ((((p+1)*37+11)^87)&255)}\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[4]]=\u0627\u0635\u0647;for(;;){\u0627\u0635\u0646\u0628=\u0648\u062e[\u0639\u0630\u0638\u062b]^\u063a\u0638(\u0639\u0630\u0638\u062b);\u0639\u0630\u0638\u062b++;switch(\u0627\u0635\u0646\u0628){case 95:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0623\u062a\u0632.length;\u0639\u0630\u0638\u062b++;break;case 223:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0623\u062a\u0632[\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]]];\u0639\u0630\u0638\u062b+=2;break;case 77:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0623\u062a\u0632[\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]]][\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+2]^\u063a\u0638(\u0639\u0630\u0638\u062b+2)]]];\u0639\u0630\u0638\u062b+=3;break;case 234:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1);\u0639\u0630\u0638\u062b+=2;break;case 59:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=[];\u0639\u0630\u0638\u062b++;break;case 124:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]='';\u0639\u0630\u0638\u062b++;break;case 160:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]]*\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+2]^\u063a\u0638(\u0639\u0630\u0638\u062b+2)]];\u0639\u0630\u0638\u062b+=3;break;case 25:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]]+\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+2]^\u063a\u0638(\u0639\u0630\u0638\u062b+2)]];\u0639\u0630\u0638\u062b+=3;break;case 222:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]]&\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+2]^\u063a\u0638(\u0639\u0630\u0638\u062b+2)]];\u0639\u0630\u0638\u062b+=3;break;case 203:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]]^\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+2]^\u063a\u0638(\u0639\u0630\u0638\u062b+2)]];\u0639\u0630\u0638\u062b+=3;break;case 117:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]=\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]]+String.fromCharCode(\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+2]^\u063a\u0638(\u0639\u0630\u0638\u062b+2)]]);\u0639\u0630\u0638\u062b+=3;break;case 181:if(\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]>=\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]])\u0639\u0630\u0638\u062b=\u0648\u062e[\u0639\u0630\u0638\u062b+2]^\u063a\u0638(\u0639\u0630\u0638\u062b+2);else \u0639\u0630\u0638\u062b+=3;break;case 81:\u0639\u0630\u0638\u062b=\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0);break;case 8:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]]++;\u0639\u0630\u0638\u062b++;break;case 100:\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]].push(\u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+1]^\u063a\u0638(\u0639\u0630\u0638\u062b+1)]]);\u0639\u0630\u0638\u062b+=2;break;case 14:return \u0644\u0663\u0638[\u0622\u0633\u062d\u0638[\u0648\u062e[\u0639\u0630\u0638\u062b+0]^\u063a\u0638(\u0639\u0630\u0638\u062b+0)]];break;case 46:;break;}}}function \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644\u0627\u0644\u062b\u0627\u0646\u064a(\u062a\u0661\u0625,\u062e\u0630\u0638,\u062e\u0666){var \u0645\u0666=[0,6,1,3,5,2,7,4],\u0648\u0634\u0645\u0642=[0,0,0,0,0,0,0,0],\u062e\u0661\u0622\u0665=0,\u0635\u0664\u062e\u0622;function \u0623\u0630\u0638(p){return ((((p+1)*37+11)^54)&255)}\u0648\u0634\u0645\u0642[\u0645\u0666[6]]=\u062e\u0630\u0638;for(;;){\u0635\u0664\u062e\u0622=\u062e\u0666[\u062e\u0661\u0622\u0665]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665);\u062e\u0661\u0622\u0665++;switch(\u0635\u0664\u062e\u0622){case 49:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u062a\u0661\u0625.length;\u062e\u0661\u0622\u0665++;break;case 151:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u062a\u0661\u0625[\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]]];\u062e\u0661\u0622\u0665+=2;break;case 193:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u062a\u0661\u0625[\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]]][\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+2]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+2)]]];\u062e\u0661\u0622\u0665+=3;break;case 242:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1);\u062e\u0661\u0622\u0665+=2;break;case 106:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=[];\u062e\u0661\u0622\u0665++;break;case 103:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]='';\u062e\u0661\u0622\u0665++;break;case 128:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]]*\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+2]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+2)]];\u062e\u0661\u0622\u0665+=3;break;case 165:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]]+\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+2]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+2)]];\u062e\u0661\u0622\u0665+=3;break;case 152:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]]&\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+2]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+2)]];\u062e\u0661\u0622\u0665+=3;break;case 201:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]]^\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+2]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+2)]];\u062e\u0661\u0622\u0665+=3;break;case 57:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]=\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]]+String.fromCharCode(\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+2]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+2)]]);\u062e\u0661\u0622\u0665+=3;break;case 13:if(\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]>=\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]])\u062e\u0661\u0622\u0665=\u062e\u0666[\u062e\u0661\u0622\u0665+2]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+2);else \u062e\u0661\u0622\u0665+=3;break;case 4:\u062e\u0661\u0622\u0665=\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0);break;case 15:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]]++;\u062e\u0661\u0622\u0665++;break;case 142:\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]].push(\u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+1]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+1)]]);\u062e\u0661\u0622\u0665+=2;break;case 149:return \u0648\u0634\u0645\u0642[\u0645\u0666[\u062e\u0666[\u062e\u0661\u0622\u0665+0]^\u0623\u0630\u0638(\u062e\u0661\u0622\u0665+0)]];break;case 31:;break;}}}function \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644\u0627\u0644\u0623\u0648\u0644(\u0645\u0647\u0634\u0638,\u063a\u0635\u063a,\u0628\u0633\u0643){var \u0628\u0638\u0623=[2,4,3,5,0,6,1,7],\u0638\u0638\u0647=[0,0,0,0,0,0,0,0],\u0630\u0636=0,\u062d\u0630\u0636;function \u0647\u0667(p){return ((((p+1)*37+11)^208)&255)}\u0638\u0638\u0647[\u0628\u0638\u0623[5]]=\u063a\u0635\u063a;for(;;){\u062d\u0630\u0636=\u0628\u0633\u0643[\u0630\u0636]^\u0647\u0667(\u0630\u0636);\u0630\u0636++;switch(\u062d\u0630\u0636){case 197:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0645\u0647\u0634\u0638.length;\u0630\u0636++;break;case 201:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0645\u0647\u0634\u0638[\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]]];\u0630\u0636+=2;break;case 108:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0645\u0647\u0634\u0638[\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]]][\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+2]^\u0647\u0667(\u0630\u0636+2)]]];\u0630\u0636+=3;break;case 48:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1);\u0630\u0636+=2;break;case 190:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=[];\u0630\u0636++;break;case 215:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]='';\u0630\u0636++;break;case 188:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]]*\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+2]^\u0647\u0667(\u0630\u0636+2)]];\u0630\u0636+=3;break;case 171:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]]+\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+2]^\u0647\u0667(\u0630\u0636+2)]];\u0630\u0636+=3;break;case 77:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]]&\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+2]^\u0647\u0667(\u0630\u0636+2)]];\u0630\u0636+=3;break;case 18:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]]^\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+2]^\u0647\u0667(\u0630\u0636+2)]];\u0630\u0636+=3;break;case 162:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]=\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]]+String.fromCharCode(\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+2]^\u0647\u0667(\u0630\u0636+2)]]);\u0630\u0636+=3;break;case 71:if(\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]>=\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]])\u0630\u0636=\u0628\u0633\u0643[\u0630\u0636+2]^\u0647\u0667(\u0630\u0636+2);else \u0630\u0636+=3;break;case 55:\u0630\u0636=\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0);break;case 116:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]]++;\u0630\u0636++;break;case 99:\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]].push(\u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+1]^\u0647\u0667(\u0630\u0636+1)]]);\u0630\u0636+=2;break;case 203:return \u0638\u0638\u0647[\u0628\u0638\u0623[\u0628\u0633\u0643[\u0630\u0636+0]^\u0647\u0667(\u0630\u0636+0)]];break;case 182:;break;}}}function \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(\u0627\u0644\u0641\u0647\u0631\u0633\u0627\u0644\u0645\u0637\u0644\u0648\u0628){if(!\u0632\u0665\u062a)\u0632\u0665\u062a=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644\u0627\u0644\u062b\u0627\u0646\u064a(\u0648\u0660,0,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644\u0627\u0644\u062b\u0627\u0644\u062b(\u0635\u0668\u062c,0,\u063a\u0648\u0666\u0638));var r=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644\u0627\u0644\u0623\u0648\u0644(\u0627\u0644\u0645\u0635\u0641\u0648\u0641\u0629\u0627\u0644\u0645\u0634\u0641\u0631\u0629[\u0627\u0644\u0641\u0647\u0631\u0633\u0627\u0644\u0645\u0637\u0644\u0648\u0628],\u0627\u0644\u0641\u0647\u0631\u0633\u0627\u0644\u0645\u0637\u0644\u0648\u0628,\u0632\u0665\u062a);return r}if(!![]===![]){var \u0627\u0666\u0627=\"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\",\u0639\u0663\u0634=\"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\",\u0641\u064a=\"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\",\u0635\u0664\u0669\u0643=\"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\";var \u0632\u0646=(\u0627\u0666\u0627+\u0639\u0663\u0634+\u0641\u064a+\u0635\u0664\u0669\u0643).slice(64,4096);var \u064a\u0664=\u0641\u064a.substring(0,512).split(\"\").reverse().join(\"\");var \u062c\u0636\u0622\u0661=\u0635\u0664\u0669\u0643.charCodeAt(7)^\u0639\u0663\u0634.charCodeAt(3);}const {EVENT_NAMES:\u0631\u0631\u0667,request:\u0642,on:\u0645\u0647,send:\u062b\u0642\u0648,currentScriptInfo:\u0634\u0627\u0648\u062e}=globalThis.lx;const \u063a\u063a=\u0634\u0627\u0648\u062e?\u0634\u0627\u0648\u062e.rawScript:typeof document!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(457)?document.currentScript?.textContent||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262):\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);const \u0643\u0630\u0637=\u0637\u063a\u0667\u063a=>{const \u062a\u0644\u0666\u0639=/^\\/\\*!(?:.|\\n)+?\\*\\//.exec(\u0637\u063a\u0667\u063a)?.[0];if(!\u062a\u0644\u0666\u0639)return{};const \u062b\u0628\u0630\u0638={};const \u063a\u0639=[{key:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(418),regex:/\\*\\s*@tx_cookie\\s+(.+)/},{key:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(244),regex:/\\*\\s*@wy_cookie\\s+(.+)/}];for(const {key:\u062d,regex:\u0641\u0661\u0641\u062d}of \u063a\u0639){const \u062e=\u0641\u0661\u0641\u062d.exec(\u062a\u0644\u0666\u0639);const \u0643\u062c\u0642=\u062e?.[1]?.trim();\u062b\u0628\u0630\u0638[\u062d]=!\u0643\u062c\u0642||\u0643\u062c\u0642===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(267)?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262):\u0643\u062c\u0642;if(!![]===![]){var \u0625\u0635\u0663=80734;var \u0625\u0625=38390;if(!![]===![]){var \u0633\u0633=45090;var \u0627\u062a\u0661\u0669=3847;var \u062e\u062b\u0665\u0642=46849;}}}return \u062b\u0628\u0630\u0638;if(!![]===![]){var \u0646\u062a\u0662\u0662=76533;\u0646\u062a\u0662\u0662+316;var \u0631\u0634=49008;\u0631\u0634+474;var \u0627\u0627\u0645=58664;\u0627\u0627\u0645+713;var \u0637\u0635=42163;\u0637\u0635+965;var \u0635\u0662\u0630\u0623=75268;\u0635\u0662\u0630\u0623+392;if(!![]===![]){var \u0633\u0643\u062f\u0663=25385;\u0633\u0643\u062f\u0663+0;var \u0628\u0661=454;var \u0627\u0669\u0638\u0627=86176;}}};const \u064a\u062f=\u0643\u0630\u0637(\u063a\u063a);const \u0647\u062a\u0663=\u064a\u062f.tx_cookie;const \u0634\u0667=\u064a\u062f.wy_cookie;const \u0632=!!\u0647\u062a\u0663;const \u0633\u0642\u0634\u0622=!!\u0634\u0667;const \u0627\u0635\u0648=1200000;const \u062c=500;const \u0623=3;const \u063a\u0646=1000;const \u0625\u0631\u0635\u0669=1500;const \u062b\u0660=false;const \u0637\u062a=(...\u0642\u0647\u0627\u062d)=>{if(\u062b\u0660)console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(236),...\u0642\u0647\u0627\u062d);};const \u062f={tx:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)],wy:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)],kw:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)],kg:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)],mg:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)],qs:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)],sd:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)],joox:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)]};const \u0631\u0660=Object.assign({},\u062f,{wy:\u0633\u0642\u0634\u0622?\u062f.wy:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369)]});const \u0633=Object.keys(\u0631\u0660);const \u0643\u0631\u064a=\u062c\u0623=>\u062c\u0623&&typeof \u062c\u0623===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)&&(typeof Buffer!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(457)&&typeof Buffer.isBuffer===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(285)&&Buffer.isBuffer(\u062c\u0623)||typeof \u062c\u0623.constructor===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(285)&&\u062c\u0623.constructor.name===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(286));const \u0634=\u0638\u0660\u0642=>{if(\u0638\u0660\u0642==null)return \u0638\u0660\u0642;const \u0639\u0666=\u0646\u0642=>{if(typeof \u0646\u0642!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232))return \u0646\u0642;const \u0631\u063a=\u0646\u0642.trim();if(\u0631\u063a.startsWith(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(501))||\u0631\u063a.startsWith(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(366))||\u0631\u063a.startsWith(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(302))){try{return JSON.parse(\u0631\u063a);}catch(\u0642\u0647\u0641\u0637){}}return \u0646\u0642;if(!![]===![]){var \u0623\u0667\u0661=42725;\u0623\u0667\u0661+104;var \u0648\u0643\u0665=45088;var \u0642\u0644\u0667=9543;var \u0645\u0625\u0647=5953;\u0645\u0625\u0647+170;var \u062a\u0623\u0662=36311;\u062a\u0623\u0662+94;}};if(typeof \u0638\u0660\u0642===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232))return \u0639\u0666(\u0638\u0660\u0642);if(\u0643\u0631\u064a(\u0638\u0660\u0642)){try{const \u0630\u0641=globalThis.lx?.utils?.buffer?.bufToString?globalThis.lx.utils.buffer.bufToString(\u0638\u0660\u0642,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(305)):typeof Buffer!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(457)?Buffer.from(\u0638\u0660\u0642).toString(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(305)):String(\u0638\u0660\u0642);return \u0639\u0666(\u0630\u0641);if(!![]===![]){var \u0637\u0668\u0634\u062a=72183;\u0637\u0668\u0634\u062a+600;var \u0641\u0660=33408;\u0641\u0660+717;var \u062d\u0628\u0660\u0668=91758;var \u0628\u0668\u0660\u0623=36807;\u0628\u0668\u0660\u0623+76;var \u0622\u0631\u063a=6761;\u0622\u0631\u063a+876;if(!![]===![]){var \u0636\u0636\u0662\u0668=57784;\u0636\u0636\u0662\u0668+655;var \u0646\u0634\u0632\u0627=20602;var \u0625\u0665\u0636\u0625=61210;\u0625\u0665\u0636\u0625+84;var \u0633\u0622\u0648=58626;\u0633\u0622\u0648+90;}}}catch(\u0643\u0645){return \u0638\u0660\u0642;}}return \u0638\u0660\u0642;if(!![]===![]){var \u064a\u0646\u0665\u0635=37409;\u064a\u0646\u0665\u0635+171;var \u0639\u0633\u0647\u0666=44679;\u0639\u0633\u0647\u0666+230;var \u0642\u0647\u063a\u0662=44545;var \u0623\u0643\u0661\u062b=10437;\u0623\u0643\u0661\u062b+759;}};const \u0635\u0635\u062b\u0631=(\u062a\u0663,\u0628\u0639={method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439)})=>new Promise((\u0645\u062e\u062e\u0623,\u0648\u0663\u062b)=>{const \u0636\u0665\u0628\u0642=\u0628\u0639.timeout||15000;let \u0638\u0667=false;const \u0632\u0642\u0635=setTimeout(()=>{if(\u0638\u0667)return;if(!![]){\u0638\u0667=true;\u0648\u0663\u062b(new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(203)+\u0636\u0665\u0628\u0642+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(396)));if(!![]===![]){var \u0630\u0638\u0622=9836;\u0630\u0638\u0622+528;var \u0636\u062f\u0627=84228;\u0636\u062f\u0627+573;}}if(!![]===![]){var \u0625\u0634=69156;var \u0630\u0648=35211;var \u0636\u0623=77275;\u0636\u0623+106;}},\u0636\u0665\u0628\u0642);\u0642(\u062a\u0663,\u0628\u0639,(\u0643,\u0630\u0634\u0645)=>{if(\u0638\u0667)return;if(!![]){\u0638\u0667=true;clearTimeout(\u0632\u0642\u0635);if(!![]===![]){var \u0628\u062e\u062c=34551;var \u0641\u0631\u0639\u0623=89418;if(!![]===![]){var \u0623\u062d=19551;var \u062b\u0633\u0628\u0632=16728;var \u062c\u0662\u0647\u0666=28153;\u062c\u0662\u0647\u0666+725;var \u0628\u0627\u0641\u0642=11290;var \u0638\u0636\u0628=79561;\u0638\u0636\u0628+252;}}}if(\u0643)return \u0648\u0663\u062b(\u0643);\u0645\u062e\u062e\u0623({body:\u0634(\u0630\u0634\u0645.body),statusCode:\u0630\u0634\u0645.statusCode,headers:\u0630\u0634\u0645.headers||{}});if(!![]===![]){var \u0636\u0664\u0667=90714;\u0636\u0664\u0667+769;var \u0646\u0636\u0622\u0622=81494;var \u062e\u0634\u0644\u0668=36942;\u062e\u0634\u0644\u0668+561;var \u062a\u062f\u0648\u0632=53184;\u062a\u062f\u0648\u0632+17;}});if(!![]===![]){var \u062a\u0643=55837;\u062a\u0643+268;var \u0636\u0665\u0663\u062e=40949;\u0636\u0665\u0663\u062e+433;var \u062f\u062e\u0636=71602;\u062f\u062e\u0636+259;if(!![]===![]){var \u0638\u0647\u0669=77467;\u0638\u0647\u0669+130;var \u0631\u0631=28228;}}});const \u062c\u0646\u0632=\u0647\u0631\u0635\u0666=>{const \u0648\u062b=new Uint8Array(\u0647\u0631\u0635\u0666.length);for(let \u0631\u0645\u0669=0;\u0631\u0645\u0669<\u0647\u0631\u0635\u0666.length;\u0631\u0645\u0669++)\u0648\u062b[\u0631\u0645\u0669]=\u0647\u0631\u0635\u0666[\u0631\u0645\u0669];return \u0648\u062b;if(!![]===![]){var \u0625\u0646\u0643\u0664=92521;var \u0623\u0639\u0646=85220;\u0623\u0639\u0646+244;var \u0638\u0667\u0646=7456;}};const \u0639\u0663=\u0634\u062c\u0669\u063a=>{const \u0627=[];for(let \u0647\u0637=0;\u0647\u0637<\u0634\u062c\u0669\u063a.length;\u0647\u0637++){let \u0647\u0638\u0668\u0628=\u0634\u062c\u0669\u063a.charCodeAt(\u0647\u0637);if(\u0647\u0638\u0668\u0628>=55296&&\u0647\u0638\u0668\u0628<=56319&&\u0647\u0637+1<\u0634\u062c\u0669\u063a.length){const \u062f\u0667\u0635=\u0634\u062c\u0669\u063a.charCodeAt(\u0647\u0637+1);if(\u062f\u0667\u0635>=56320&&\u062f\u0667\u0635<=57343){\u0647\u0638\u0668\u0628=65536+(\u0647\u0638\u0668\u0628-55296<<10)+(\u062f\u0667\u0635-56320);\u0647\u0637++;if(!![]===![]){var \u0646\u0625=94294;var \u062c\u0623\u0631=47596;var \u063a\u0630\u0642\u062e=34432;\u063a\u0630\u0642\u062e+682;var \u0632\u0641\u0661\u0638=58214;if(!![]===![]){var \u0644\u0635=67263;var \u063a\u0631=41853;}}}if(!![]===![]){var \u062b\u0639\u0645\u0662=71630;\u062b\u0639\u0645\u0662+398;var \u0637\u0667=51909;\u0637\u0667+846;var \u062b\u0646\u0639=91249;if(!![]===![]){var \u0628\u062c\u0636=90247;\u0628\u062c\u0636+223;var \u062a\u062d=78497;\u062a\u062d+956;var \u062f\u0665\u0643=77895;var \u0638\u0638\u063a\u0667=75551;var \u0637\u0625\u0627\u0667=98296;\u0637\u0625\u0627\u0667+584;}}}if(!(\u0647\u0638\u0668\u0628<128))if(!(\u0647\u0638\u0668\u0628<2048))if(!(\u0647\u0638\u0668\u0628<65536)){\u0627.push(240|\u0647\u0638\u0668\u0628>>18,128|\u0647\u0638\u0668\u0628>>12&63,128|\u0647\u0638\u0668\u0628>>6&63,128|\u0647\u0638\u0668\u0628&63);}else{\u0627.push(224|\u0647\u0638\u0668\u0628>>12,128|\u0647\u0638\u0668\u0628>>6&63,128|\u0647\u0638\u0668\u0628&63);}else{\u0627.push(192|\u0647\u0638\u0668\u0628>>6,128|\u0647\u0638\u0668\u0628&63);}else{\u0627.push(\u0647\u0638\u0668\u0628);}}return \u062c\u0646\u0632(\u0627);if(!![]===![]){var \u0648\u0665\u0644\u0660=79940;\u0648\u0665\u0644\u0660+334;var \u0638\u0669\u0642=76026;\u0638\u0669\u0642+128;var \u0643\u0628\u0643=20682;if(!![]===![]){var \u062d\u0662\u0637=5847;\u062d\u0662\u0637+286;var \u0643\u0637\u0665\u0632=54367;\u0643\u0637\u0665\u0632+758;}}};const \u0644=\u0627\u0627=>{const \u0625=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(413);let \u0627\u0664\u063a=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);for(let \u062e\u0663\u0647=0;\u062e\u0663\u0647<\u0627\u0627.length;\u062e\u0663\u0647+=3){const \u0631\u0639=\u0627\u0627[\u062e\u0663\u0647];const \u0623\u0668=\u062e\u0663\u0647+1<\u0627\u0627.length?\u0627\u0627[\u062e\u0663\u0647+1]:0;const \u0622\u0646\u062b\u0645=\u062e\u0663\u0647+2<\u0627\u0627.length?\u0627\u0627[\u062e\u0663\u0647+2]:0;if(!![]){\u0627\u0664\u063a+=\u0625[\u0631\u0639>>2];\u0627\u0664\u063a+=\u0625[(\u0631\u0639&3)<<4|\u0623\u0668>>4];\u0627\u0664\u063a+=\u062e\u0663\u0647+1<\u0627\u0627.length?\u0625[(\u0623\u0668&15)<<2|\u0622\u0646\u062b\u0645>>6]:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(467);\u0627\u0664\u063a+=\u062e\u0663\u0647+2<\u0627\u0627.length?\u0625[\u0622\u0646\u062b\u0645&63]:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(467);if(!![]===![]){var \u0648\u0627\u062b\u062a=67736;\u0648\u0627\u062b\u062a+591;var \u0646\u0634\u0647\u062b=56981;}}if(!![]===![]){var \u064a\u064a=64768;\u064a\u064a+748;var \u0644\u0643=74030;var \u0635\u0625\u062d=24935;var \u0642\u062c\u0662\u0631=36646;\u0642\u062c\u0662\u0631+792;var \u0625\u0665\u0627=11233;}}return \u0627\u0664\u063a;if(!![]===![]){var \u0633\u0660=64393;\u0633\u0660+389;var \u0635\u0633\u062f=9097;var \u0628\u0669\u0661=52542;if(!![]===![]){var \u0648\u0625=33872;var \u0647\u064a\u0666\u062f=84615;\u0647\u064a\u0666\u062f+578;var \u0636\u0623\u0642=59876;\u0636\u0623\u0642+67;var \u0648\u0646\u0638\u0661=7978;\u0648\u0646\u0638\u0661+492;}}};const \u0644\u062d\u062a=\u0631\u0643=>{const \u0634\u0663\u0631=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(413);const \u062d\u0639\u0646={};for(let \u062e\u0637=0;\u062e\u0637<\u0634\u0663\u0631.length;\u062e\u0637++)\u062d\u0639\u0646[\u0634\u0663\u0631[\u062e\u0637]]=\u062e\u0637;\u0631\u0643=\u0631\u0643.replace(/=+$/,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));const \u062a\u0632=[];let \u062c\u0665\u0660\u0668=0,\u062e\u0644=0;for(let \u0638\u0666\u0631\u0667=0;\u0638\u0666\u0631\u0667<\u0631\u0643.length;\u0638\u0666\u0631\u0667++){if(!![]){\u062c\u0665\u0660\u0668=\u062c\u0665\u0660\u0668<<6|\u062d\u0639\u0646[\u0631\u0643[\u0638\u0666\u0631\u0667]];\u062e\u0644+=6;if(!![]===![]){var \u0635\u0642\u0627=72684;\u0635\u0642\u0627+338;var \u0639\u0669\u0627\u0628=79258;\u0639\u0669\u0627\u0628+260;var \u0643\u0669\u0647\u0648=58630;\u0643\u0669\u0647\u0648+634;var \u0644\u0647\u0666\u0634=65312;}}if(\u062e\u0644>=8){\u062e\u0644-=8;\u062a\u0632.push(\u062c\u0665\u0660\u0668>>\u062e\u0644&255);if(!![]===![]){var \u0634\u0643\u0663\u062f=98416;\u0634\u0643\u0663\u062f+743;var \u0634\u0662\u0663=78407;\u0634\u0662\u0663+50;var \u0628\u0669=7414;\u0628\u0669+256;var \u0627\u0666\u0628\u062d=70098;var \u0635\u0665\u0662=22578;\u0635\u0665\u0662+567;if(!![]===![]){var \u0631\u0638\u0666=65243;\u0631\u0638\u0666+74;var \u0625\u064a\u0643=92238;\u0625\u064a\u0643+564;}}}}return \u062c\u0646\u0632(\u062a\u0632);};const \u0643\u0660\u0662=\u0646\u0623\u0639\u062a=>{const \u0636\u0663=new Uint8Array(\u0646\u0623\u0639\u062a.length/2);for(let \u0630\u0664=0;\u0630\u0664<\u0636\u0663.length;\u0630\u0664++)\u0636\u0663[\u0630\u0664]=parseInt(\u0646\u0623\u0639\u062a.substr(\u0630\u0664*2,2),16);return \u0636\u0663;if(!![]===![]){var \u064a\u0637\u0667=59404;var \u0622\u0646=93045;var \u0644\u0627\u0661=6694;var \u062a\u0669\u0633=37016;\u062a\u0669\u0633+585;var \u062d\u0633\u0630=74079;}};const \u0645\u0628=\u062d\u0639\u0642=>{const \u0636\u0665=[1116352408,1899447441,3049323471,3921009573,961987163,1508970993,2453635748,2870763221,3624381080,310598401,607225278,1426881987,1925078388,2162078206,2614888103,3248222580,3835390401,4022224774,264347078,604807628,770255983,1249150122,1555081692,1996064986,2554220882,2821834349,2952996808,3210313671,3336571891,3584528711,113926993,338241895,666307205,773529912,1294757372,1396182291,1695183700,1986661051,2177026350,2456956037,2730485921,2820302411,3259730800,3345764771,3516065817,3600352804,4094571909,275423344,430227734,506948616,659060556,883997877,958139571,1322822218,1537002063,1747873779,1955562222,2024104815,2227730452,2361852424,2428436474,2756734187,3204031479,3329325298];const \u0646\u0643\u0623=\u062d\u0639\u0642.length;const \u0631\u0630\u0646=\u0646\u0643\u0623*8;const \u0637=new Uint8Array((\u0646\u0643\u0623+8>>6<<6)+64);if(!![]){\u0637.set(\u062d\u0639\u0642);\u0637[\u0646\u0643\u0623]=128;if(!![]===![]){var \u0635\u062e\u0625\u0635=66188;var \u0646\u0664=18226;var \u0644\u0632\u062f\u0636=41557;\u0644\u0632\u062f\u0636+942;if(!![]===![]){var \u0643\u0644\u062c=63817;\u0643\u0644\u062c+406;var \u0648\u0622=59468;\u0648\u0622+432;var \u0641\u0635\u0625=1256;\u0641\u0635\u0625+655;}}}const \u0642\u0646\u0662=new DataView(\u0637.buffer);if(!![]){\u0642\u0646\u0662.setUint32(\u0637.length-4,\u0631\u0630\u0646>>>0,false);\u0642\u0646\u0662.setUint32(\u0637.length-8,Math.floor(\u0631\u0630\u0646/4294967296),false);if(!![]===![]){var \u0646\u064a\u0641\u0631=18609;var \u0630\u063a=39053;\u0630\u063a+633;var \u062d\u0635\u062e\u0646=22960;var \u0630\u0623=92506;\u0630\u0623+179;}}let \u0627\u062a=1779033703,\u062b\u062d\u0647=3144134277,\u0630\u0636\u0642=1013904242,\u062b\u062c=2773480762;let \u064a\u0663=1359893119,\u063a\u0625\u0625=2600822924,\u0633\u0638\u0648=528734635,\u0647\u0644\u0669=1541459225;const \u0647\u0634\u0660=new Array(64);const \u0648\u0644\u0664\u062b=(\u0639\u062a\u0633\u062b,\u0638\u062f\u0633\u062f)=>\u0639\u062a\u0633\u062b>>>\u0638\u062f\u0633\u062f|\u0639\u062a\u0633\u062b<<32-\u0638\u062f\u0633\u062f;for(let \u0622\u062c\u0633=0;\u0622\u062c\u0633<\u0637.length;\u0622\u062c\u0633+=64){for(let \u0639\u0668\u0665\u0642=0;\u0639\u0668\u0665\u0642<16;\u0639\u0668\u0665\u0642++)\u0647\u0634\u0660[\u0639\u0668\u0665\u0642]=\u0642\u0646\u0662.getUint32(\u0622\u062c\u0633+\u0639\u0668\u0665\u0642*4,false);for(let \u063a\u062a\u0633\u0647=16;\u063a\u062a\u0633\u0647<64;\u063a\u062a\u0633\u0647++){const \u0625\u0664\u062d\u0625=\u0648\u0644\u0664\u062b(\u0647\u0634\u0660[\u063a\u062a\u0633\u0647-15],7)^\u0648\u0644\u0664\u062b(\u0647\u0634\u0660[\u063a\u062a\u0633\u0647-15],18)^\u0647\u0634\u0660[\u063a\u062a\u0633\u0647-15]>>>3;const \u0642\u064a=\u0648\u0644\u0664\u062b(\u0647\u0634\u0660[\u063a\u062a\u0633\u0647-2],17)^\u0648\u0644\u0664\u062b(\u0647\u0634\u0660[\u063a\u062a\u0633\u0647-2],19)^\u0647\u0634\u0660[\u063a\u062a\u0633\u0647-2]>>>10;\u0647\u0634\u0660[\u063a\u062a\u0633\u0647]=\u0647\u0634\u0660[\u063a\u062a\u0633\u0647-16]+\u0625\u0664\u062d\u0625+\u0647\u0634\u0660[\u063a\u062a\u0633\u0647-7]+\u0642\u064a|0;}let \u0638\u0632=\u0627\u062a,\u062c\u0669\u0662\u0631=\u062b\u062d\u0647,\u0642\u062d=\u0630\u0636\u0642,\u0646\u063a\u0627\u0633=\u062b\u062c,\u062c\u0634=\u064a\u0663,\u062f\u0665\u0635\u0660=\u063a\u0625\u0625,\u062d\u0638\u062e=\u0633\u0638\u0648,\u0643\u062d\u0664\u0646=\u0647\u0644\u0669;for(let \u0633\u0663\u0641=0;\u0633\u0663\u0641<64;\u0633\u0663\u0641++){const \u0635\u0662=\u0648\u0644\u0664\u062b(\u062c\u0634,6)^\u0648\u0644\u0664\u062b(\u062c\u0634,11)^\u0648\u0644\u0664\u062b(\u062c\u0634,25);const \u0635\u0623\u0663=\u062c\u0634&\u062f\u0665\u0635\u0660^~\u062c\u0634&\u062d\u0638\u062e;const \u0643\u0664\u0648\u0645=\u0643\u062d\u0664\u0646+\u0635\u0662+\u0635\u0623\u0663+\u0636\u0665[\u0633\u0663\u0641]+\u0647\u0634\u0660[\u0633\u0663\u0641]|0;const \u0645\u063a\u062e=\u0648\u0644\u0664\u062b(\u0638\u0632,2)^\u0648\u0644\u0664\u062b(\u0638\u0632,13)^\u0648\u0644\u0664\u062b(\u0638\u0632,22);const \u0641\u0635=\u0638\u0632&\u062c\u0669\u0662\u0631^\u0638\u0632&\u0642\u062d^\u062c\u0669\u0662\u0631&\u0642\u062d;const \u0647\u0631=\u0645\u063a\u062e+\u0641\u0635|0;if(!![]){\u0643\u062d\u0664\u0646=\u062d\u0638\u062e;\u062d\u0638\u062e=\u062f\u0665\u0635\u0660;\u062f\u0665\u0635\u0660=\u062c\u0634;\u062c\u0634=\u0646\u063a\u0627\u0633+\u0643\u0664\u0648\u0645|0;\u0646\u063a\u0627\u0633=\u0642\u062d;\u0642\u062d=\u062c\u0669\u0662\u0631;\u062c\u0669\u0662\u0631=\u0638\u0632;\u0638\u0632=\u0643\u0664\u0648\u0645+\u0647\u0631|0;if(!![]===![]){var \u0646\u0622=85113;var \u0630\u0639\u0643\u0643=86044;var \u0645\u062e\u0641=71650;var \u064a\u0647=72099;var \u0635\u0647\u0667\u0628=84969;if(!![]===![]){var \u0623\u0628\u062e\u062d=59075;\u0623\u0628\u062e\u062d+778;var \u0648\u0665=4282;var \u0638\u062a\u0638\u0647=52859;\u0638\u062a\u0638\u0647+932;var \u062d\u062f\u0643\u0631=43174;\u062d\u062f\u0643\u0631+816;var \u062b\u062a\u0632=67484;\u062b\u062a\u0632+268;}}}if(!![]===![]){var \u0637\u0664\u0666\u0635=33122;\u0637\u0664\u0666\u0635+799;var \u0636\u062c=690;var \u062d\u0637\u0661=17867;\u062d\u0637\u0661+610;var \u0636\u0631\u0665=51735;\u0636\u0631\u0665+857;}}if(!![]){\u0627\u062a=\u0627\u062a+\u0638\u0632|0;\u062b\u062d\u0647=\u062b\u062d\u0647+\u062c\u0669\u0662\u0631|0;\u0630\u0636\u0642=\u0630\u0636\u0642+\u0642\u062d|0;\u062b\u062c=\u062b\u062c+\u0646\u063a\u0627\u0633|0;\u064a\u0663=\u064a\u0663+\u062c\u0634|0;if(!![]===![]){var \u0644\u0646\u0643\u062d=63841;var \u0631\u0648\u064a\u062d=75197;\u0631\u0648\u064a\u062d+664;var \u0631\u0638=73707;}}\u063a\u0625\u0625=\u063a\u0625\u0625+\u062f\u0665\u0635\u0660|0;\u0633\u0638\u0648=\u0633\u0638\u0648+\u062d\u0638\u062e|0;\u0647\u0644\u0669=\u0647\u0644\u0669+\u0643\u062d\u0664\u0646|0;if(!![]===![]){var \u062c\u0637\u0635=57966;\u062c\u0637\u0635+544;var \u0633\u0634\u0665\u062c=17004;\u0633\u0634\u0665\u062c+365;var \u062a\u0635=61771;\u062a\u0635+234;var \u0623\u0669=24968;if(!![]===![]){var \u0630\u0645=93360;\u0630\u0645+460;var \u0631\u0632\u0625\u0633=36963;}}}const \u0643\u0625\u062e=\u064a\u062a=>(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(455)+(\u064a\u062a>>>0).toString(16)).slice(-8);return \u0643\u0625\u062e(\u0627\u062a)+\u0643\u0625\u062e(\u062b\u062d\u0647)+\u0643\u0625\u062e(\u0630\u0636\u0642)+\u0643\u0625\u062e(\u062b\u062c)+\u0643\u0625\u062e(\u064a\u0663)+\u0643\u0625\u062e(\u063a\u0625\u0625)+\u0643\u0625\u062e(\u0633\u0638\u0648)+\u0643\u0625\u062e(\u0647\u0644\u0669);if(!![]===![]){var \u062b\u0665\u0645=50486;\u062b\u0665\u0645+819;var \u062e\u0669\u0628\u0641=73193;\u062e\u0669\u0628\u0641+604;var \u0643\u0641=48945;var \u064a\u0633\u0641\u0647=42084;var \u0636\u0641\u0637\u0637=69448;if(!![]===![]){var \u0622\u062f=98609;var \u0648\u0664\u0665\u0628=7457;var \u062e\u0647\u0627=81090;}}};const \u0645\u0664\u0669\u0646=(\u0645\u0633,\u062f\u0662)=>{const \u0636\u0644\u0622\u0645=\u0645\u0633.length>64?\u0643\u0660\u0662(\u0645\u0628(\u0645\u0633)):\u0645\u0633;const \u0622\u0632\u0636=new Uint8Array(64);const \u062d\u0642=new Uint8Array(64);for(let \u063a\u0648=0;\u063a\u0648<64;\u063a\u0648++)\u0622\u0632\u0636[\u063a\u0648]=54;for(let \u0648\u0668\u0643=0;\u0648\u0668\u0643<64;\u0648\u0668\u0643++)\u062d\u0642[\u0648\u0668\u0643]=92;for(let \u0630\u0622\u0648\u0625=0;\u0630\u0622\u0648\u0625<\u0636\u0644\u0622\u0645.length;\u0630\u0622\u0648\u0625++){\u0622\u0632\u0636[\u0630\u0622\u0648\u0625]^=\u0636\u0644\u0622\u0645[\u0630\u0622\u0648\u0625];\u062d\u0642[\u0630\u0622\u0648\u0625]^=\u0636\u0644\u0622\u0645[\u0630\u0622\u0648\u0625];if(!![]===![]){var \u0646\u0622\u0636\u0644=49025;\u0646\u0622\u0636\u0644+928;var \u063a\u0633=56390;\u063a\u0633+255;var \u062a\u0622\u0622\u0668=32002;var \u0627\u0634\u0644=43125;var \u0627\u0648\u0633=87205;}}const \u0645\u0635=new Uint8Array(\u0622\u0632\u0636.length+\u062f\u0662.length);if(!![]){\u0645\u0635.set(\u0622\u0632\u0636);\u0645\u0635.set(\u062f\u0662,\u0622\u0632\u0636.length);if(!![]===![]){var \u0637\u0638\u0663=98307;var \u063a\u0669=59278;\u063a\u0669+50;var \u062b\u0627\u0648=27432;var \u0634\u0643=34591;}}const \u0632\u062c\u0669\u0637=new Uint8Array(\u062d\u0642.length+32);\u0632\u062c\u0669\u0637.set(\u062d\u0642);\u0632\u062c\u0669\u0637.set(\u0643\u0660\u0662(\u0645\u0628(\u0645\u0635)),\u062d\u0642.length);return \u0645\u0628(\u0632\u062c\u0669\u0637);if(!![]===![]){var \u0628\u0667\u0661\u0627=52460;\u0628\u0667\u0661\u0627+466;var \u0628\u0665\u0660\u0644=55436;var \u0635\u062b\u062f=55586;}};const \u0628=[99,124,119,123,242,107,111,197,48,1,103,43,254,215,171,118,202,130,201,125,250,89,71,240,173,212,162,175,156,164,114,192,183,253,147,38,54,63,247,204,52,165,229,241,113,216,49,21,4,199,35,195,24,150,5,154,7,18,128,226,235,39,178,117,9,131,44,26,27,110,90,160,82,59,214,179,41,227,47,132,83,209,0,237,32,252,177,91,106,203,190,57,74,76,88,207,208,239,170,251,67,77,51,133,69,249,2,127,80,60,159,168,81,163,64,143,146,157,56,245,188,182,218,33,16,255,243,210,205,12,19,236,95,151,68,23,196,167,126,61,100,93,25,115,96,129,79,220,34,42,144,136,70,238,184,20,222,94,11,219,224,50,58,10,73,6,36,92,194,211,172,98,145,149,228,121,231,200,55,109,141,213,78,169,108,86,244,234,101,122,174,8,186,120,37,46,28,166,180,198,232,221,116,31,75,189,139,138,112,62,181,102,72,3,246,14,97,53,87,185,134,193,29,158,225,248,152,17,105,217,142,148,155,30,135,233,206,85,40,223,140,161,137,13,191,230,66,104,65,153,45,15,176,84,187,22];const \u062c\u0667\u0667=()=>{const \u0648\u0661\u0647=\u0628.slice();const \u0646\u0642\u062c\u0667=[[0,99],[82,120],[160,224],[27,212]];for(const [\u0625\u0639\u0669,\u062e\u0661\u0669\u0666]of \u0646\u0642\u062c\u0667){const \u0638\u0637\u062a\u0637=\u0648\u0661\u0647[\u0625\u0639\u0669];if(!![]){\u0648\u0661\u0647[\u0625\u0639\u0669]=\u0648\u0661\u0647[\u062e\u0661\u0669\u0666];\u0648\u0661\u0647[\u062e\u0661\u0669\u0666]=\u0638\u0637\u062a\u0637;if(!![]===![]){var \u0622\u0622\u062a=32586;var \u0641\u0623=70421;var \u062e\u062c\u0625=40145;\u062e\u062c\u0625+593;}}if(!![]===![]){var \u0633\u062e\u0644=21115;var \u0628\u062f\u0627=70920;if(!![]===![]){var \u0630\u0633\u0660=59017;var \u0639\u0628=24545;\u0639\u0628+448;var \u062e\u062c\u0669=60352;var \u0628\u0642\u062a=51774;}}}return \u0648\u0661\u0647;if(!![]===![]){var \u0635\u0638=46648;\u0635\u0638+184;var \u062a\u0642=348;\u062a\u0642+766;if(!![]===![]){var \u062d\u0636\u0633\u0623=34086;var \u0648\u062b\u062a=40323;var \u0631\u062b\u0636=6572;}}};const \u0647=\u062c\u0646\u0632([75,114,154,243,29,136,197,7,190,52,97,170,9,85,226,124]);const \u0630=\u062c\u0646\u0632([63,145,109,4,186,39,204,88,20,249,139,224,114,74,214,1]);const \u0634\u0645=\u062c\u0646\u0632([156,78,113,178,218,56,6,245,131,204,26,71,41,232,93,191]);const \u0643\u0642=\u062c\u0646\u0632([90,31,142,60,183,146,100,13,250,72,21,123,227,201,42,134]);const \u0646\u0636\u062f=\u0634\u062c\u0664\u0628=>{const \u0642\u0645\u062b\u0660=\u0639\u0663(\u0634\u062c\u0664\u0628);const \u0644\u0639\u0622=16-\u0642\u0645\u062b\u0660.length%16;const \u0644\u0665=\u0644\u0639\u0622^90;const \u064a\u0665=new Uint8Array(\u0642\u0645\u062b\u0660.length+\u0644\u0639\u0622);\u064a\u0665.set(\u0642\u0645\u062b\u0660);for(let \u0645\u0647\u0627\u0661=\u0642\u0645\u062b\u0660.length;\u0645\u0647\u0627\u0661<\u064a\u0665.length;\u0645\u0647\u0627\u0661++)\u064a\u0665[\u0645\u0647\u0627\u0661]=\u0644\u0665;const \u0623\u0647\u062e=\u062c\u0667\u0667();const \u0647\u062a=\u0647;const \u0632\u0627\u0627=\u0630.slice();const \u0628\u062e\u0645\u0666=new Uint8Array(\u064a\u0665.length);for(let \u0633\u0644=0;\u0633\u0644<\u064a\u0665.length;\u0633\u0644+=16){const \u0631\u0668=new Array(16);for(let \u0646\u062b\u062e\u0668=0;\u0646\u062b\u062e\u0668<16;\u0646\u062b\u062e\u0668++)\u0631\u0668[\u0646\u062b\u062e\u0668]=\u064a\u0665[\u0633\u0644+\u0646\u062b\u062e\u0668]&255^\u0632\u0627\u0627[\u0646\u062b\u062e\u0668];for(let \u062d\u0668\u0662=0;\u062d\u0668\u0662<16;\u062d\u0668\u0662++)\u0631\u0668[\u062d\u0668\u0662]=\u0623\u0647\u062e[\u0631\u0668[\u062d\u0668\u0662]];for(let \u0639\u0660\u0642=0;\u0639\u0660\u0642<16;\u0639\u0660\u0642++)\u0631\u0668[\u0639\u0660\u0642]=\u0631\u0668[\u0639\u0660\u0642]^\u0647\u062a[\u0639\u0660\u0642];const \u0631\u0639\u0623=new Array(16);for(let \u0623\u0625=0;\u0623\u0625<4;\u0623\u0625++)for(let \u0628\u062e=0;\u0628\u062e<4;\u0628\u062e++)\u0631\u0639\u0623[\u0623\u0625*4+\u0628\u062e]=\u0631\u0668[\u0623\u0625*4+(\u0628\u062e+\u0623\u0625)%4];for(let \u0637\u0648\u062e=0;\u0637\u0648\u062e<16;\u0637\u0648\u062e++){\u0628\u062e\u0645\u0666[\u0633\u0644+\u0637\u0648\u062e]=\u0631\u0639\u0623[\u0637\u0648\u062e];\u0632\u0627\u0627[\u0637\u0648\u062e]=\u0631\u0639\u0623[\u0637\u0648\u062e];if(!![]===![]){var \u0646\u0644\u0625=44736;\u0646\u0644\u0625+706;var \u0633\u0631\u062b=39268;if(!![]===![]){var \u0635\u0668\u062b=26247;var \u062b\u062c\u062e\u0622=69238;\u062b\u062c\u062e\u0622+587;var \u062f\u0639\u0634\u0633=11551;}}}if(!![]===![]){var \u0623\u0644=83220;var \u0637\u0623=58505;\u0637\u0623+166;var \u0645\u062f=94696;\u0645\u062f+5;var \u064a\u062a\u0637=28324;\u064a\u062a\u0637+857;if(!![]===![]){var \u0628\u0628=11969;var \u0632\u0669=92021;var \u0631\u064a\u0663=38460;\u0631\u064a\u0663+398;}}}return \u0644(\u0628\u062e\u0645\u0666);if(!![]===![]){var \u0646\u0643\u0635=25140;\u0646\u0643\u0635+337;var \u0635\u0644=89331;\u0635\u0644+117;var \u0631\u062b\u0660=53072;\u0631\u062b\u0660+322;if(!![]===![]){var \u0634\u0666\u0632\u0663=92085;\u0634\u0666\u0632\u0663+715;var \u0634\u0662\u0627=83209;\u0634\u0662\u0627+273;var \u0636\u0627\u062f\u0642=82584;}}};const \u062b\u0660\u0643\u062c=\u0642\u0634\u0660\u062f=>{const \u064a\u0632\u0663\u0628=\u0644\u062d\u062a(\u0642\u0634\u0660\u062f);const \u0645\u0637=\u0634\u0645;const \u0627\u0662\u0646\u0647=new Array(256);for(let \u0627\u0623\u0660=0;\u0627\u0623\u0660<256;\u0627\u0623\u0660++)\u0627\u0662\u0646\u0647[\u0627\u0623\u0660]=\u0627\u0623\u0660;let \u0627\u0636\u0644=0;for(let \u062c\u0666\u0664\u0648=0;\u062c\u0666\u0664\u0648<256;\u062c\u0666\u0664\u0648++){\u0627\u0636\u0644=\u0627\u0636\u0644+\u0627\u0662\u0646\u0647[\u062c\u0666\u0664\u0648]+\u0645\u0637[\u062c\u0666\u0664\u0648%\u0645\u0637.length]&255;const \u0642\u062f\u0636\u062b=\u0627\u0662\u0646\u0647[\u062c\u0666\u0664\u0648];if(!![]){\u0627\u0662\u0646\u0647[\u062c\u0666\u0664\u0648]=\u0627\u0662\u0646\u0647[\u0627\u0636\u0644];\u0627\u0662\u0646\u0647[\u0627\u0636\u0644]=\u0642\u062f\u0636\u062b;if(!![]===![]){var \u062d\u0648=55330;var \u0639\u0639=34839;var \u0633\u0663=52539;\u0633\u0663+974;if(!![]===![]){var \u0634\u0646\u0669\u0668=93561;\u0634\u0646\u0669\u0668+478;var \u062c\u0635\u0634=43658;\u062c\u0635\u0634+635;var \u0635\u0647\u0628=5743;\u0635\u0647\u0628+775;var \u0648\u0631\u0631\u0643=45081;}}}}const \u0641\u0647\u0628\u0632=new Uint8Array(\u064a\u0632\u0663\u0628.length);let \u062e\u0663\u0630\u0660=0;\u0627\u0636\u0644=0;for(let \u0630\u0661=0;\u0630\u0661<\u064a\u0632\u0663\u0628.length;\u0630\u0661++){if(!![]){\u062e\u0663\u0630\u0660=\u062e\u0663\u0630\u0660+1&255;\u0627\u0636\u0644=\u0627\u0636\u0644+\u0627\u0662\u0646\u0647[\u062e\u0663\u0630\u0660]&255;if(!![]===![]){var \u063a\u0646\u0622=57;var \u0627\u0637\u0630=77054;var \u0628\u0634=90551;}}const \u062b\u0666=\u0627\u0662\u0646\u0647[\u062e\u0663\u0630\u0660];\u0627\u0662\u0646\u0647[\u062e\u0663\u0630\u0660]=\u0627\u0662\u0646\u0647[\u0627\u0636\u0644];\u0627\u0662\u0646\u0647[\u0627\u0636\u0644]=\u062b\u0666;\u0641\u0647\u0628\u0632[\u0630\u0661]=\u064a\u0632\u0663\u0628[\u0630\u0661]^\u0627\u0662\u0646\u0647[\u0627\u0662\u0646\u0647[\u062e\u0663\u0630\u0660]+\u0627\u0662\u0646\u0647[\u0627\u0636\u0644]&255];if(!![]===![]){var \u0638\u0627=4134;\u0638\u0627+692;var \u0635\u0641=91947;\u0635\u0641+935;var \u0636\u0642\u062d\u0647=5809;\u0636\u0642\u062d\u0647+370;var \u0642\u064a\u0666=32735;\u0642\u064a\u0666+167;}}let \u0648\u0636=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);for(let \u0636=0;\u0636<\u0641\u0647\u0628\u0632.length;){const \u0635\u062b\u062d=\u0641\u0647\u0628\u0632[\u0636];if(!(\u0635\u062b\u062d<128))if(\u0635\u062b\u062d>=192&&\u0635\u062b\u062d<224){\u0648\u0636+=String.fromCharCode((\u0635\u062b\u062d&31)<<6|\u0641\u0647\u0628\u0632[\u0636+1]&63);\u0636+=2;if(!![]===![]){var \u0645\u0632\u062c=48452;\u0645\u0632\u062c+469;var \u0646\u064a\u0631=81552;\u0646\u064a\u0631+179;var \u0636\u0627\u0643\u0634=38892;var \u0646\u0636=29582;\u0646\u0636+960;var \u062f\u0630=33811;}}else if(\u0635\u062b\u062d>=224&&\u0635\u062b\u062d<240){\u0648\u0636+=String.fromCharCode((\u0635\u062b\u062d&15)<<12|(\u0641\u0647\u0628\u0632[\u0636+1]&63)<<6|\u0641\u0647\u0628\u0632[\u0636+2]&63);\u0636+=3;if(!![]===![]){var \u0635\u0639\u0667=81369;var \u0645\u0644=15024;}}else{const \u0632\u0645=(\u0635\u062b\u062d&7)<<18|(\u0641\u0647\u0628\u0632[\u0636+1]&63)<<12|(\u0641\u0647\u0628\u0632[\u0636+2]&63)<<6|\u0641\u0647\u0628\u0632[\u0636+3]&63;if(!![]){\u0648\u0636+=String.fromCharCode(55296+(\u0632\u0645-65536>>10),56320+(\u0632\u0645-65536&1023));\u0636+=4;if(!![]===![]){var \u062e\u0641\u0661=37379;var \u0625\u0630=97643;var \u0647\u0661\u0644\u0641=65649;\u0647\u0661\u0644\u0641+745;var \u0627\u0637=52370;\u0627\u0637+13;}}if(!![]===![]){var \u0623\u0665=68604;\u0623\u0665+54;var \u0623\u0622=30049;\u0623\u0622+489;if(!![]===![]){var \u0638\u0643=41254;var \u0648\u0635\u0669=89842;}}}else{\u0648\u0636+=String.fromCharCode(\u0635\u062b\u062d);\u0636++;if(!![]===![]){var \u0635\u0667\u0637=25368;\u0635\u0667\u0637+949;var \u0622\u0644\u0662\u0622=73991;if(!![]===![]){var \u0643\u0639=80401;\u0643\u0639+783;var \u0646\u0631\u0667=50493;\u0646\u0631\u0667+731;var \u0645\u0637\u0631\u0636=84175;\u0645\u0637\u0631\u0636+878;}}}if(!![]===![]){var \u0633\u0633\u0637=33311;\u0633\u0633\u0637+115;var \u062a\u0661\u062e=10254;\u062a\u0661\u062e+950;var \u0644\u062f\u062d\u0661=80228;\u0644\u062f\u062d\u0661+988;var \u0642\u0627\u0644\u0637=58758;var \u062e\u062a=14602;\u062e\u062a+144;}}return \u0648\u0636;if(!![]===![]){var \u062a\u0668\u0625\u0625=1176;\u062a\u0668\u0625\u0625+784;var \u062c\u0641=72462;if(!![]===![]){var \u0644\u0632\u0663\u0669=24024;\u0644\u0632\u0663\u0669+959;var \u0632\u0635\u0628=894;\u0632\u0635\u0628+635;var \u062c\u0632=82789;}}};const \u0634\u0634\u0643={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),'192k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),flac24bit:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),atmos_plus:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)};const \u0648=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(462);const \u062c\u064a\u0644=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(308);const \u062a\u0648\u0648=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(460);const \u0630\u0639=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(248);const \u0643\u064a\u0644=4*60*1000;const \u062a\u064a=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(324);const \u0636\u0661\u062e=()=>{let \u0648\u0661\u0622\u0635=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(495);try{const \u0633\u0643\u0634\u0633=String(globalThis.lx?.env?.platform||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)).toLowerCase();if(!(\u0633\u0643\u0634\u0633.indexOf(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(494))!==-1))if(!(\u0633\u0643\u0634\u0633.indexOf(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(263))!==-1))if(!(\u0633\u0643\u0634\u0633.indexOf(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(227))!==-1))if(\u0633\u0643\u0634\u0633.indexOf(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(356))!==-1)\u0648\u0661\u0622\u0635=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(238);else \u0648\u0661\u0622\u0635=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(416);else \u0648\u0661\u0622\u0635=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(367);else \u0648\u0661\u0622\u0635=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(492);if(!![]===![]){var \u062a\u0647\u0666\u0637=66680;\u062a\u0647\u0666\u0637+950;var \u063a\u0668\u0634=43585;\u063a\u0668\u0634+853;var \u062b\u0663\u0641=59513;\u062b\u0663\u0641+589;}}catch(\u0639\u0639\u0664\u0666){}return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(205)+\u0648\u0661\u0622\u0635+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(398);if(!![]===![]){var \u0646\u0644=76973;\u0646\u0644+483;var \u0625\u0665\u0630=72865;\u0625\u0665\u0630+118;var \u0632\u0627\u062e\u0627=98895;var \u0623\u0663\u0622=42299;\u0623\u0663\u0622+722;var \u0645\u062b=99316;\u0645\u062b+834;if(!![]===![]){var \u0627\u0636\u0625=17071;\u0627\u0636\u0625+493;var \u0627\u062c=91160;\u0627\u062c+837;}}};const \u0632\u0662=\u0636\u0661\u062e();let \u0631\u0630=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);let \u062b\u062a=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);let \u064a=0;let \u062a\u062a\u0663\u0637=null;let \u0638\u0644=0;const \u0648\u062a\u0667\u062b=30000;const \u063a=()=>\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(421)+Math.random().toString(36).substring(2,8)+Date.now().toString(36).slice(-4);const \u062f\u062e\u0630=(\u0639\u0630\u0646\u0646,\u0636\u064a\u062f,\u0636\u0663\u0666)=>\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(321)+\u0639\u0630\u0646\u0646+\u0636\u064a\u062f+(\u0636\u0663\u0666?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(374)+\u0636\u0663\u0666:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));const \u0622=async(\u0643\u062d,\u0632\u0630,\u0643\u0644\u062d\u064a=true)=>{const \u0642\u062b\u0623=\u0643\u062d.indexOf(\u0648)!==-1?\u0643\u062d.replace(\u0648,\u062c\u064a\u0644):\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);let \u0631\u0665\u0644\u0663=null;try{\u0631\u0665\u0644\u0663=await \u0635\u0635\u062b\u0631(\u0643\u062d,\u0632\u0630);}catch(\u0644\u0663){\u0631\u0665\u0644\u0663=null;}const \u062d\u0660\u0623\u0645=!\u0631\u0665\u0644\u0663||typeof \u0631\u0665\u0644\u0663.statusCode===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(433)&&\u0631\u0665\u0644\u0663.statusCode>=500;if(!\u062d\u0660\u0623\u0645)return \u0631\u0665\u0644\u0663;if(!\u0643\u0644\u062d\u064a||!\u0642\u062b\u0623||\u0642\u062b\u0623===\u0643\u062d){if(\u0631\u0665\u0644\u0663)return \u0631\u0665\u0644\u0663;throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(512));if(!![]===![]){var \u0632\u0634\u0636=74537;var \u062d\u0668\u0665=64366;\u062d\u0668\u0665+977;var \u062d\u0662\u0638=84648;\u062d\u0662\u0638+1;var \u0623\u063a\u0663\u0669=584;\u0623\u063a\u0663\u0669+95;var \u062f\u0669\u0631\u0631=60200;\u062f\u0669\u0631\u0631+217;if(!![]===![]){var \u0646\u0630\u0648\u0663=99835;\u0646\u0630\u0648\u0663+132;var \u062e\u0644\u063a=18362;var \u0637\u062f\u0665=89024;\u0637\u062f\u0665+794;var \u0633\u062e\u0665\u062a=39234;}}}return await \u0635\u0635\u062b\u0631(\u0642\u062b\u0623,\u0632\u0630);if(!![]===![]){var \u0622\u0668\u062e\u0622=88150;\u0622\u0668\u062e\u0622+655;var \u0642\u0639\u0628\u0628=6846;\u0642\u0639\u0628\u0628+326;if(!![]===![]){var \u0633\u0647\u0622\u0648=83886;\u0633\u0647\u0622\u0648+428;var \u0633\u0637\u0636=50052;\u0633\u0637\u0636+157;var \u062a\u0646=95246;\u062a\u0646+378;var \u063a\u0664\u0630=12843;}}};const \u0641\u0641\u0627\u062a=async()=>{if(!\u0631\u0630)\u0631\u0630=\u063a();const \u0641\u062f=\u062f\u062e\u0630(\u0648,\u0630\u0639,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(216)+encodeURIComponent(\u0631\u0630));try{const \u0639\u0625=await \u0622(\u0641\u062f,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:6000,headers:{'User-Agent':\u062a\u064a,'X-Client':\u0632\u0662}});const \u062a\u0641\u0645=\u0639\u0625.body&&\u0639\u0625.body.data&&\u0639\u0625.body.data.token;return typeof \u062a\u0641\u0645===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)&&\u062a\u0641\u0645?\u062a\u0641\u0645:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(!![]===![]){var \u062f\u062d\u0634\u0667=29848;var \u062a\u0666=20408;var \u0627\u0663\u0639=17847;var \u0634\u0635=86240;\u0634\u0635+920;if(!![]===![]){var \u063a\u0634=2805;var \u0646\u0625\u0643=73058;\u0646\u0625\u0643+956;var \u062f\u0642\u0667=6676;var \u062b\u0647\u0669\u0631=6715;var \u0638\u062a\u0669=56741;}}}catch(\u0630\u0668){return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);}if(!![]===![]){var \u063a\u0661\u0664=32631;var \u0623\u0632\u0627=22008;var \u0644\u0631\u062f=65719;\u0644\u0631\u062f+958;var \u0641\u0628=56865;\u0641\u0628+115;var \u0647\u0641\u0663=94788;if(!![]===![]){var \u0646\u0635\u0630\u0662=44676;\u0646\u0635\u0630\u0662+309;var \u062c\u0644=85477;\u062c\u0644+169;var \u0645\u0668\u0661\u0632=57341;\u0645\u0668\u0661\u0632+539;var \u062c\u0666=91144;\u062c\u0666+491;}}};const \u0628\u0660\u0644\u062c=async(\u0633\u0647\u062f\u0634=false)=>{if(!\u0633\u0647\u062f\u0634&&\u062b\u062a&&Date.now()-\u064a<=\u0643\u064a\u0644)return;if(!\u062a\u062a\u0663\u0637)\u062a\u062a\u0663\u0637=\u0641\u0641\u0627\u062a();let \u0639\u0665=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);try{\u0639\u0665=await \u062a\u062a\u0663\u0637;}catch(\u062e\u062e\u0632\u0628){\u0639\u0665=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);}\u062a\u062a\u0663\u0637=null;if(\u0639\u0665){\u062b\u062a=\u0639\u0665;\u064a=Date.now();if(!![]===![]){var \u0637\u0648\u062a\u0666=92185;var \u062b\u0637=87298;\u062b\u0637+520;var \u0630\u0646\u0634\u0647=64173;\u0630\u0646\u0634\u0647+179;if(!![]===![]){var \u0638\u063a=47277;\u0638\u063a+817;var \u0641\u0668\u0648\u062c=31332;\u0641\u0668\u0648\u062c+258;var \u0632\u0644\u0623\u0625=29105;\u0632\u0644\u0623\u0625+813;}}}if(!![]===![]){var \u0635\u062d=67752;var \u0647\u0631\u064a=2403;\u0647\u0631\u064a+333;var \u062d\u0634\u0639=71441;var \u0631\u0623=13734;\u0631\u0623+811;var \u0641\u0642\u0636=9919;}};const \u0636\u0648\u062c=\u062f\u0646\u0647=>{const \u0639\u0637\u0634=\u062f\u0646\u0647&&\u062f\u0646\u0647.auth;if(!\u0639\u0637\u0634)return false;if(\u0639\u0637\u0634.device_id===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(515)||!!\u0639\u0637\u0634.tk_error)return true;return \u0639\u0637\u0634.tk_mismatch===true&&Date.now()-\u0638\u0644>=\u0648\u062a\u0667\u062b;if(!![]===![]){var \u0648\u0662=41978;\u0648\u0662+770;var \u0623\u0666=29702;\u0623\u0666+799;var \u0636\u0643\u0667\u0648=83545;var \u0642\u0632\u0633\u0660=88580;if(!![]===![]){var \u0631\u0630\u0642\u0628=85501;\u0631\u0630\u0642\u0628+990;var \u064a\u062c\u0668\u0643=71297;var \u0627\u0641=72236;\u0627\u0641+964;var \u062b\u0663\u0635=18118;\u062b\u0663\u0635+622;}}};const \u0642\u0668\u0662\u0637=async(\u0636\u063a,\u0644\u0661\u062d\u0633={},\u062b\u0638=false)=>{await \u0628\u0660\u0644\u062c();if(!\u062b\u062a)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(404));const \u064a\u0664\u0668=\u0644\u0661\u062d\u0633.host||\u0648;const \u0643\u0645\u0645=Object.keys(\u0636\u063a).map(\u062e\u0633\u063a=>encodeURIComponent(\u062e\u0633\u063a)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(467)+encodeURIComponent(\u0636\u063a[\u062e\u0633\u063a]==null?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262):\u0636\u063a[\u062e\u0633\u063a])).join(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(461));const \u063a\u0645\u0636\u0644=await \u0622(\u062f\u062e\u0630(\u064a\u0664\u0668,\u062a\u0648\u0648,\u0643\u0645\u0645),{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:10000,headers:{'User-Agent':\u062a\u064a,'X-Token':\u062b\u062a,'X-Client':\u0632\u0662}},\u0644\u0661\u062d\u0633.allowFallback!==false);if(!\u062b\u0638&&\u0636\u0648\u062c(\u063a\u0645\u0636\u0644.body)){if(!![]){\u0638\u0644=Date.now();\u062b\u062a=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);\u064a=0;\u062a\u062a\u0663\u0637=null;await \u0628\u0660\u0644\u062c(true);if(!![]===![]){var \u0648\u0625\u063a\u062c=77621;var \u0622\u0628=39567;\u0622\u0628+30;var \u063a\u0662=73190;\u063a\u0662+587;var \u0638\u0642\u062b\u0639=45131;\u0638\u0642\u062b\u0639+478;if(!![]===![]){var \u062e\u062f\u0622\u0636=8206;var \u0622\u0667\u0646=34218;var \u0635\u0639=22423;var \u0625\u0641\u0631=88113;\u0625\u0641\u0631+709;var \u064a\u0669\u0631\u0641=67263;}}}return await \u0642\u0668\u0662\u0637(\u0636\u063a,\u0644\u0661\u062d\u0633,true);if(!![]===![]){var \u0635\u0627\u0648=92284;\u0635\u0627\u0648+67;var \u0647\u0630=92637;\u0647\u0630+188;var \u0644\u0648=65577;\u0644\u0648+695;var \u062a\u0623=72124;}}return \u063a\u0645\u0636\u0644;if(!![]===![]){var \u064a\u0622=55770;\u064a\u0622+262;var \u0627\u0634\u0637\u0637=20736;\u0627\u0634\u0637\u0637+367;var \u0625\u062a=14112;if(!![]===![]){var \u062d\u0666\u0665=71140;\u062d\u0666\u0665+689;var \u0622\u063a=36424;}}};const \u0638\u0637=(\u0648\u0661\u0641\u0622,\u0642\u062c)=>{const \u0632\u0663\u0642=\u0648\u0661\u0641\u0622.body;if(\u0648\u0661\u0641\u0622.statusCode===403)throw new Error(\u0642\u062c+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(465));if(!\u0632\u0663\u0642||Number(\u0632\u0663\u0642.code)!==200){throw new Error(\u0642\u062c+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(329)+(\u0632\u0663\u0642&&(\u0632\u0663\u0642.msg||\u0632\u0663\u0642.message)||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(425)+\u0648\u0661\u0641\u0622.statusCode));}return \u0632\u0663\u0642;if(!![]===![]){var \u0637\u0631=97397;var \u062a\u0644\u0666\u0636=25840;\u062a\u0644\u0666\u0636+34;var \u0644\u0660=36521;\u0644\u0660+339;var \u0643\u062c=76535;\u0643\u062c+530;var \u0631\u0641\u0647\u0648=19238;}};const \u0645\u0642\u0660=[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(281),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(386)];const \u0627\u0639=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(207);const \u062e\u0623\u0669=()=>{const \u0631\u0662=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(209);let \u0632\u0632\u062c=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);for(let \u0648\u062d=0;\u0648\u062d<10;\u0648\u062d++)\u0632\u0632\u062c+=\u0631\u0662[Math.floor(Math.random()*\u0631\u0662.length)];return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(446)+\u0632\u0632\u062c;if(!![]===![]){var \u0641\u0668\u0642\u0661=85894;\u0641\u0668\u0642\u0661+287;var \u0646\u0647=33031;if(!![]===![]){var \u0622\u062e\u0647\u0641=35818;var \u0637\u0642\u064a=17055;\u0637\u0642\u064a+522;var \u062c\u0630=27281;\u062c\u0630+847;var \u0630\u0633\u0630=33957;var \u0634\u0630=29357;\u0634\u0630+74;}}};const \u062b\u062a\u063a={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(448),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(504),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(518),flac24bit:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),atmos_plus:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(358),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(320)};const \u062d\u0665=async(\u0638\u0666,\u0634\u064a\u062e,\u0625\u0646)=>{const \u062e\u0628=[];for(const \u063a\u0630\u0631 of \u0645\u0642\u0660){try{const \u062c\u0660\u062b\u0661=await \u0635\u0635\u062b\u0631(\u063a\u0630\u0631+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(322),{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(428),timeout:10000,headers:{'Content-Type':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(436),'User-Agent':\u0627\u0639,'x-request-id':\u062e\u0623\u0669()},body:{source:\u0638\u0666,rid:String(\u0634\u064a\u062e),level:\u0625\u0646}});const \u0636\u062e\u0632\u0638=\u062c\u0660\u062b\u0661.body;if(\u0636\u062e\u0632\u0638&&\u0636\u062e\u0632\u0638.data&&\u0636\u062e\u0632\u0638.data.url)return \u0636\u062e\u0632\u0638.data.url;\u062e\u0628.push(\u063a\u0630\u0631+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(362)+(\u0636\u062e\u0632\u0638&&(\u0636\u062e\u0632\u0638.message||\u0636\u062e\u0632\u0638.msg)||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(425)+\u062c\u0660\u062b\u0661.statusCode));if(!![]===![]){var \u0644\u0630=1389;var \u0622\u0637\u0639=83917;\u0622\u0637\u0639+685;var \u0639\u0631\u062d\u0648=54599;\u0639\u0631\u062d\u0648+370;var \u0643\u0643=51400;var \u0644\u062b\u0661\u062e=46922;\u0644\u062b\u0661\u062e+122;if(!![]===![]){var \u062b\u0634\u062b=59995;\u062b\u0634\u062b+881;var \u0648\u062e\u062d=4712;\u0648\u062e\u062d+553;var \u0643\u0627\u0647=34162;\u0643\u0627\u0647+342;}}}catch(\u062a\u0646\u0633\u0645){\u062e\u0628.push(\u063a\u0630\u0631+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(362)+\u062a\u0646\u0633\u0645.message);}}throw new Error(\u062e\u0628.join(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(230))||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(350));if(!![]===![]){var \u0634\u0661\u0633=91762;var \u0648\u062c=6346;\u0648\u062c+838;var \u062c\u0638=91709;\u062c\u0638+719;}};const \u062c\u0631\u0662=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(192);const \u0632\u0666={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(448),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(504),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(518),flac24bit:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(279),atmos_plus:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(323),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(320)};const \u0633\u0665=async(\u0623\u0646,\u0623\u0660\u0664)=>{const \u0622\u0627\u0665\u064a=\u0632\u0666[\u0623\u0660\u0664];if(!\u0622\u0627\u0665\u064a)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(343)+\u0623\u0660\u0664);if(!\u0623\u0646)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(483));const \u0623\u0643\u0668=\u062c\u0631\u0662+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(380)+encodeURIComponent(\u0623\u0646)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(347)+encodeURIComponent(\u0622\u0627\u0665\u064a);const \u0628\u064a=await \u0635\u0635\u062b\u0631(\u0623\u0643\u0668,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:15000,headers:{'X-API-key':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(438),'Accept':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(436)}});const \u0639\u0664\u0663=\u0628\u064a.body;if(!\u0639\u0664\u0663||typeof \u0639\u0664\u0663!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(486)+\u0628\u064a.statusCode+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393));if(\u0628\u064a.statusCode===401||Number(\u0639\u0664\u0663.code)===401&&!\u0639\u0664\u0663.data){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(269)+(\u0639\u0664\u0663.msg||\u0639\u0664\u0663.message||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(338)));}const \u0632\u0660\u0661\u0642=\u0639\u0664\u0663.data&&typeof \u0639\u0664\u0663.data===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)?\u0639\u0664\u0663.data:null;if(Number(\u0639\u0664\u0663.code)!==200||!\u0632\u0660\u0661\u0642||!\u0632\u0660\u0661\u0642.url){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(269)+(\u0639\u0664\u0663.msg||\u0639\u0664\u0663.message||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(471)+\u0639\u0664\u0663.code+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393)));}const \u0622\u0647=typeof \u0632\u0660\u0661\u0642.ekey===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u0632\u0660\u0661\u0642.ekey.trim():\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);const \u064a\u063a=String(\u0632\u0660\u0661\u0642.url);if(\u0622\u0647){const \u064a\u0636=\u064a\u063a.match(/\\.([a-z0-9]{2,8})(?:\\?|$)/i);return{url:\u064a\u063a,ekey:\u0622\u0647,qmc2_ekey:\u0622\u0647,...\u064a\u0636?{format:\u064a\u0636[1].toLowerCase()}:{}};if(!![]===![]){var \u0646\u0630=16725;\u0646\u0630+345;var \u0648\u062e\u0642=37400;\u0648\u062e\u0642+590;var \u0625\u0642\u0669\u062b=2670;if(!![]===![]){var \u0635\u0664\u064a\u0644=96455;\u0635\u0664\u064a\u0644+126;var \u0635\u062e=96259;\u0635\u062e+66;var \u0647\u0641\u0646\u0665=53981;\u0647\u0641\u0646\u0665+18;}}}return \u064a\u063a;if(!![]===![]){var \u0631\u064a\u0635=69665;\u0631\u064a\u0635+949;var \u0633\u0646\u0634=59265;\u0633\u0646\u0634+740;var \u0637\u0646\u0666=60946;\u0637\u0646\u0666+620;var \u0638\u0631\u0647\u0631=64590;\u0638\u0631\u0647\u0631+764;var \u0628\u062c\u0669=5223;\u0628\u062c\u0669+472;}};const \u062a={v2:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(377),v3:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(260)};const \u064a\u0641={'128k':6,'320k':8,flac:10,hires:11,atmos:13,atmos_plus:16,master:14,flac24bit:11};const \u0638\u0641=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(477);const \u062d\u0643=async(\u0644\u0645,\u0625\u062d\u062a\u0648,\u0645\u062e\u0666)=>{const \u0636\u0638\u0622\u0637=\u062a[\u0644\u0645]+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(514)+encodeURIComponent(\u0625\u062d\u062a\u0648)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(340)+\u0645\u062e\u0666;const \u0644\u0630\u064a=await \u0635\u0635\u062b\u0631(\u0636\u0638\u0622\u0637,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:12000,headers:{'User-Agent':\u0638\u0641,'Accept':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(351)}});const \u0628\u0660\u062d=\u0644\u0630\u064a.body;if(!\u0628\u0660\u062d||typeof \u0628\u0660\u062d!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(261)+\u0644\u0645+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(328)+\u0644\u0630\u064a.statusCode+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393));}const \u0627\u062d\u062e=\u0644\u0645===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(357)?\u0628\u0660\u062d.code===200:\u0628\u0660\u062d.code===0;const \u063a\u0633\u0648=\u0628\u0660\u062d.data&&typeof \u0628\u0660\u062d.data===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)?\u0628\u0660\u062d.data:null;if(!\u0627\u062d\u062e||!\u063a\u0633\u0648||!\u063a\u0633\u0648.url){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(261)+\u0644\u0645+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(329)+(\u0628\u0660\u062d.message||\u0628\u0660\u062d.msg||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(471)+\u0628\u0660\u062d.code+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393)));}return{url:String(\u063a\u0633\u0648.url),tag:String(\u063a\u0633\u0648.quality||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)),kbps:Number(\u063a\u0633\u0648.kbps)||0};if(!![]===![]){var \u0623\u063a\u064a=79776;\u0623\u063a\u064a+200;var \u063a\u0669\u062a=529;\u063a\u0669\u062a+576;var \u0622\u0627\u062e=22972;\u0622\u0627\u062e+680;var \u0630\u0648\u0647\u0643=80974;\u0630\u0648\u0647\u0643+104;}};const \u062d\u0635=\u0632\u0645\u0663\u0633=>{const \u062f\u0663=\u0632\u0645\u0663\u0633.tag.indexOf(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(435))!==-1||/\\/RS0\\d/i.test(\u0632\u0645\u0663\u0633.url)||\u0632\u0645\u0663\u0633.kbps>0&&\u0632\u0645\u0663\u0633.kbps<64;if(\u062f\u0663)return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(488);return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);};const \u0630\u0625=async(\u062f\u0622\u0630\u062f,\u062f\u0646)=>{const \u0646\u0648\u0627=await \u062d\u0643(\u062f\u0622\u0630\u062f,\u062f\u0646,\u064a\u0641[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)]);return \u0646\u0648\u0627.url;if(!![]===![]){var \u0636\u062b=5053;\u0636\u062b+837;var \u0645\u0668\u0648\u0669=94505;\u0645\u0668\u0648\u0669+71;var \u0627\u0662\u062b=65575;if(!![]===![]){var \u0643\u0635\u0637=54125;\u0643\u0635\u0637+27;var \u0625\u062e\u0638\u0638=59424;\u0625\u062e\u0638\u0638+514;}}};const \u0641\u0634\u0669=\u062f\u062d=>\u062f\u062d.tag.indexOf(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(295))!==-1||\u062f\u062d.kbps>=3000||/\\/AI0\\d/i.test(\u062f\u062d.url);const \u062c\u062e\u062c\u062c=async(\u0630\u0632\u0648,\u062e\u0623\u0639\u062f,\u0625\u0647)=>{const \u0645\u063a\u0641\u0628=\u064a\u0641[\u0625\u0647];if(\u0645\u063a\u0641\u0628===undefined)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(261)+\u0630\u0632\u0648+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(489)+\u0625\u0647);if(!\u062e\u0623\u0639\u062f)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(261)+\u0630\u0632\u0648+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(214));const \u062f\u063a\u0660=await \u062d\u0643(\u0630\u0632\u0648,\u062e\u0623\u0639\u062f,\u0645\u063a\u0641\u0628);const \u0645\u0637\u062e=\u062d\u0635(\u062f\u063a\u0660);if(\u0645\u0637\u062e)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(261)+\u0630\u0632\u0648+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(329)+\u0645\u0637\u062e);if(\u0625\u0647===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)&&!\u0641\u0634\u0669(\u062f\u063a\u0660)){const \u064a\u0625\u0663\u062e=\u0630\u0632\u0648===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(357)?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(423):\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(357);try{const \u0622\u0667\u062b=await \u062d\u0643(\u064a\u0625\u0663\u062e,\u062e\u0623\u0639\u062f,\u0645\u063a\u0641\u0628);if(\u0641\u0634\u0669(\u0622\u0667\u062b)&&!\u062d\u0635(\u0622\u0667\u062b)){\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(212)+\u0630\u0632\u0648+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(307)+(\u062f\u063a\u0660.tag||\u062f\u063a\u0660.kbps+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(318))+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(391)+\u064a\u0625\u0663\u062e+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(228));return \u0622\u0667\u062b.url;if(!![]===![]){var \u063a\u0630=83456;\u063a\u0630+449;var \u062d\u062c\u0631=56395;\u062d\u062c\u0631+409;var \u0648\u062e\u0633=37863;\u0648\u062e\u0633+359;var \u062a\u0638\u0637\u0638=68630;\u062a\u0638\u0637\u0638+180;var \u062c\u0628\u063a\u0637=54255;if(!![]===![]){var \u0631\u062a=27518;\u0631\u062a+866;var \u0638\u0661\u0639=46422;var \u0639\u0644\u0667\u063a=19092;\u0639\u0644\u0667\u063a+315;var \u0630\u062f\u0669\u0642=42803;\u0630\u062f\u0669\u0642+728;var \u0635\u0625\u0662\u062f=21881;\u0635\u0625\u0662\u062f+594;}}}if(!![]===![]){var \u0631\u0638\u0667=23291;var \u0641\u0662\u0668=69782;\u0641\u0662\u0668+611;}}catch(\u0639\u062a){\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(212)+\u064a\u0625\u0663\u062e+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(313)+\u0639\u062a.message);}if(!![]===![]){var \u0627\u062e\u0643=30419;var \u0647\u0628\u0667=8755;\u0647\u0628\u0667+108;var \u0628\u0636\u0647\u063a=93017;\u0628\u0636\u0647\u063a+545;if(!![]===![]){var \u0633\u0661\u064a\u063a=57715;\u0633\u0661\u064a\u063a+390;var \u0625\u0661\u0646\u0663=70953;\u0625\u0661\u0646\u0663+663;var \u062b\u062d\u062e\u0647=11010;\u062b\u062d\u062e\u0647+754;var \u0631\u0661\u062c=80151;\u0631\u0661\u062c+277;var \u0622\u062a\u0665=92952;}}}\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(212)+\u0630\u0632\u0648+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(229)+(\u062f\u063a\u0660.tag||\u0645\u063a\u0641\u0628)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(274)+\u062f\u063a\u0660.kbps+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(318));return \u062f\u063a\u0660.url;if(!![]===![]){var \u0643\u0641\u062b=79752;var \u062a\u0637\u0666\u062d=88031;if(!![]===![]){var \u0636\u0634\u0667\u064a=34023;\u0636\u0634\u0667\u064a+459;var \u0633\u0644\u0634\u0668=54044;\u0633\u0644\u0634\u0668+816;var \u0634\u0665\u0666\u0638=34128;}}};const \u0646\u0669\u064a\u0644=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(237);const \u0638\u0632\u0637\u0630={'128k':{dir:\u0646\u0669\u064a\u0644,ext:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(385)},'320k':{dir:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(415),ext:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(385)},flac:{dir:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(360),ext:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(240)},flac24bit:{dir:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(519),ext:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(240)},hires:{dir:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(519),ext:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(240)},atmos:{dir:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(458),ext:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(271)},master:{dir:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(255),ext:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(271)}};const \u0636\u064a\u0648\u0648=/(?:\u6807\u6e05\u9ad8\u6e05|\u6b4c\u66f2\u4e0b\u8f7d)\\/(?:MP3_(?:128|320)_16_Stero|flac(?:_24bit)?|wav_3d|wav_32bit)/i;const \u0635\u0647\u0667\u063a=(\u062f\u062f\u0636,\u0642\u0648)=>{if(typeof \u062f\u062f\u0636!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)||!\u062f\u062f\u0636)return \u062f\u062f\u0636;const \u0646\u0639\u0642=\u0638\u0632\u0637\u0630[\u0642\u0648];if(!\u0646\u0639\u0642)return \u062f\u062f\u0636;try{const \u0628\u062b\u0631\u0648=decodeURIComponent(\u062f\u062f\u0636);const \u0644\u062f=\u0628\u062b\u0631\u0648.split(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(374))[0];const \u0636\u0630\u0631\u0663=\u0644\u062f.slice(-\u0646\u0639\u0642.ext.length).toLowerCase()===\u0646\u0639\u0642.ext;if(\u0644\u062f.indexOf(\u0646\u0639\u0642.dir)!==-1&&\u0636\u0630\u0631\u0663)return \u062f\u062f\u0636;if(!\u0636\u064a\u0648\u0648.test(\u0644\u062f)){\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(451));return \u062f\u062f\u0636;if(!![]===![]){var \u062f\u0643\u0667\u0636=69021;var \u0627\u062b\u0643\u0662=57798;\u0627\u062b\u0643\u0662+153;var \u0647\u0664=32855;\u0647\u0664+147;}}let \u0643\u0622=\u0644\u062f.replace(\u0636\u064a\u0648\u0648,\u0646\u0639\u0642.dir);\u0643\u0622=\u0643\u0622.replace(/\\.(?:mp3|m4a|flac|wav)$/i,\u0646\u0639\u0642.ext);if(\u0643\u0622===\u0644\u062f)return \u062f\u062f\u0636;return encodeURI(\u0643\u0622);if(!![]===![]){var \u062d\u0632\u0643\u0627=93358;\u062d\u0632\u0643\u0627+852;var \u0645\u0639=10822;var \u0631\u0661\u0643=23215;var \u062b\u0647=191;\u062b\u0647+637;var \u0622\u0664\u0665=53909;\u0622\u0664\u0665+757;}}catch(\u0645\u0669){\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(516),\u0645\u0669.message);return \u062f\u062f\u0636;if(!![]===![]){var \u062f\u0628=13886;var \u0627\u0630=60883;var \u0635\u0660\u062f\u0660=18302;\u0635\u0660\u062f\u0660+246;var \u0647\u0664\u0660\u062c=23562;var \u0638\u0647\u0642=44065;\u0638\u0647\u0642+953;if(!![]===![]){var \u062b\u0622=27167;var \u0639\u062b=18522;\u0639\u062b+736;}}}if(!![]===![]){var \u062c\u062a=81691;\u062c\u062a+968;var \u0638\u0641\u0648=93967;\u0638\u0641\u0648+456;var \u062e\u0630\u0667=15087;\u062e\u0630\u0667+525;var \u0622\u0631\u0628\u0625=40741;\u0622\u0631\u0628\u0625+285;}};const \u0625\u064a\u062a={master:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)],atmos:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)],hires:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)],flac24bit:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)],flac:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)],'320k':[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)],'128k':[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)]};const \u0647\u064a\u0666\u062a=async \u0625\u0631=>{try{const \u0646\u0639=await \u0635\u0635\u062b\u0631(\u0625\u0631,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(280),timeout:5000,headers:{'User-Agent':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(312)}});return \u0646\u0639.statusCode>=200&&\u0646\u0639.statusCode<400;if(!![]===![]){var \u0642\u0631\u0669=9187;var \u0623\u0638\u0622=45307;}}catch(\u062a\u0643\u062f){return true;}};const \u0641\u0639\u0669=async(\u0639\u0668,\u062d\u0622)=>{if(typeof \u0639\u0668!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)||!\u0639\u0668)return \u0639\u0668;const \u062c\u0662\u0630\u0622=\u0625\u064a\u062a[\u062d\u0622]||[\u062d\u0622];let \u062c\u0627\u0667=\u0639\u0668;for(let \u062f\u0669=0;\u062f\u0669<\u062c\u0662\u0630\u0622.length;\u062f\u0669++){const \u0628\u062e\u0632\u062e=\u0635\u0647\u0667\u063a(\u0639\u0668,\u062c\u0662\u0630\u0622[\u062f\u0669]);if(!\u0628\u062e\u0632\u062e)continue;if(\u0628\u062e\u0632\u062e===\u062c\u0627\u0667&&\u062f\u0669>0)continue;\u062c\u0627\u0667=\u0628\u062e\u0632\u062e;if(\u0628\u062e\u0632\u062e===\u0639\u0668)return \u0628\u062e\u0632\u062e;if(\u062f\u0669===\u062c\u0662\u0630\u0622.length-1)return \u0628\u062e\u0632\u062e;if(await \u0647\u064a\u0666\u062a(\u0628\u062e\u0632\u062e))return \u0628\u062e\u0632\u062e;\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(194),\u062c\u0662\u0630\u0622[\u062f\u0669],\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(478),\u062c\u0662\u0630\u0622[\u062f\u0669+1]);if(!![]===![]){var \u0631\u0666\u062b=44537;var \u0644\u0667=58562;\u0644\u0667+865;var \u0627\u0668\u0644\u0622=11284;\u0627\u0668\u0644\u0622+739;var \u0632\u0632\u0646=95813;var \u0630\u0627\u0639\u0646=32745;if(!![]===![]){var \u0632\u062d\u0647\u0636=33142;\u0632\u062d\u0647\u0636+665;var \u0644\u0642=78948;}}}return \u062c\u0627\u0667;if(!![]===![]){var \u0632\u0637\u0645\u0635=41117;var \u0647\u0668\u0633=41338;}};const \u0644\u0639=[{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(241),fetch:async(\u062d\u062c\u0623\u0631,\u0639\u0622\u0625\u0642,\u064a\u062c)=>{const \u0631\u0636=String(\u064a\u062c?.songmid||\u064a\u062c?.id||\u062d\u062c\u0623\u0631||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));return await \u0633\u0665(\u0631\u0636,\u0639\u0622\u0625\u0642);if(!![]===![]){var \u0631\u0622=61640;var \u0636\u0631=86528;\u0636\u0631+938;var \u062f\u0642\u0628\u0645=93987;\u062f\u0642\u0628\u0645+88;var \u0627\u0667\u0664\u0646=70568;if(!![]===![]){var \u062d\u0661=87834;\u062d\u0661+171;var \u0627\u0643\u0628\u0625=10563;var \u0625\u0641=25014;var \u062f\u0627=94455;\u062f\u0627+784;var \u0625\u064a\u0641=99050;}}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(341),fetch:async(\u0625\u0627\u0643,\u0641\u0623\u0669,\u0632\u0634)=>{const \u062c\u0648\u062e\u0628=String(\u0632\u0634?.songmid||\u0632\u0634?.id||\u0625\u0627\u0643||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));return await \u062c\u062e\u062c\u062c(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(357),\u062c\u0648\u062e\u0628,\u0641\u0623\u0669);if(!![]===![]){var \u0631\u0661\u0665=76404;var \u0627\u0642=12922;var \u0645\u062d=48753;\u0645\u062d+166;var \u0646\u0645\u062a\u0625=92941;\u0646\u0645\u062a\u0625+292;var \u063a\u0665\u064a\u0643=10061;if(!![]===![]){var \u062a\u0637\u062e\u0634=33920;\u062a\u0637\u062e\u0634+567;var \u0628\u062d\u0630=91472;\u0628\u062d\u0630+191;}}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(431),fetch:async(\u0635\u0632,\u0638\u0625\u0644,\u0633\u062e)=>{const \u062a\u0646\u062d=String(\u0633\u062e?.songmid||\u0633\u062e?.id||\u0635\u0632||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));return await \u062c\u062e\u062c\u062c(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(423),\u062a\u0646\u062d,\u0638\u0625\u0644);if(!![]===![]){var \u0635\u062d\u0622=27703;\u0635\u062d\u0622+535;var \u062a\u0669\u0647=7394;if(!![]===![]){var \u0625\u0663=37118;var \u0632\u0665\u062d=93314;var \u064a\u0648\u0638\u0633=77400;var \u0648\u0632\u0660=9897;\u0648\u0632\u0660+923;}}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(402),fetch:async(\u0634\u0642,\u062a\u062b\u0642\u0647,\u0639\u0632)=>{if(\u062a\u062b\u0642\u0647!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(299));const \u0635\u0660\u0644=String(\u0639\u0632?.songmid||\u0639\u0632?.id||\u0634\u0642||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));return await \u062c\u062e\u062c\u062c(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(357),\u0635\u0660\u0644,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291));if(!![]===![]){var \u0637\u0660\u0622=46361;\u0637\u0660\u0622+770;var \u0628\u0668=18;var \u0645\u0662\u064a\u0622=15524;var \u0630\u0631\u0634\u0638=323;\u0630\u0631\u0634\u0638+153;var \u0630\u063a\u0664=87902;if(!![]===![]){var \u062e\u0641=50642;var \u0633\u0643\u0643\u0665=75105;\u0633\u0643\u0643\u0665+628;}}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(511),fetch:async(\u0646\u064a,\u062e\u0636,\u0647\u0666\u062b\u0642)=>{if(\u062e\u0636!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(299));const \u0632\u0664\u0663\u0665=String(\u0647\u0666\u062b\u0642?.songmid||\u0647\u0666\u062b\u0642?.id||\u0646\u064a||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));return await \u062c\u062e\u062c\u062c(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(423),\u0632\u0664\u0663\u0665,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291));}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(370),fetch:async(\u063a\u0628,\u062f\u063a,\u0631\u0623\u0644\u0641)=>{const \u0622\u063a\u0625\u0665=String(\u0631\u0623\u0644\u0641?.songmid||\u0631\u0623\u0644\u0641?.id||\u063a\u0628||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));if(!\u0622\u063a\u0625\u0665)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(319));const \u0647\u062d\u0628\u0667=\u062b\u062a\u063a[\u062f\u063a];if(!\u0647\u062d\u0628\u0667)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(250)+\u062f\u063a);return await \u062d\u0665(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(246),\u0622\u063a\u0625\u0665,\u0647\u062d\u0628\u0667);if(!![]===![]){var \u0622\u0669=70824;var \u062a\u062b\u0645=4662;\u062a\u062b\u0645+506;var \u0630\u0643\u0646\u0622=72921;\u0630\u0643\u0646\u0622+731;var \u0635\u0625\u0631=88386;}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(251),fetch:async(\u063a\u062b\u0665\u0622,\u0644\u062c\u0639\u0628,\u0639\u063a\u0644)=>{const \u062d\u064a=String(\u0639\u063a\u0644?.songmid??\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));if(!\u062d\u064a)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(315));const \u0637\u0662=\u0644\u062c\u0639\u0628===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452)?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316):\u0644\u062c\u0639\u0628;const \u0625\u0661\u0667=JSON.stringify({mid:\u062d\u064a,quality:\u0637\u0662});const \u0636\u0667\u0627=\u0646\u0636\u062f(\u0625\u0661\u0667);const \u0643\u062c\u0644=\u0645\u0664\u0669\u0646(\u0643\u0642,\u0639\u0663(\u0636\u0667\u0627));const \u0631\u0666=await \u0635\u0635\u062b\u0631(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(513),{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(428),timeout:15000,headers:{'User-Agent':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(191),'Accept':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(224),'Accept-Language':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(503),'Content-Type':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(365),'X-Sig':\u0643\u062c\u0644},body:\u0636\u0667\u0627});const \u0638\u0633\u064a=\u0631\u0666.body;if(!\u0638\u0633\u064a||typeof \u0638\u0633\u064a!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)||!\u0638\u0633\u064a.d){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(265)+(\u0638\u0633\u064a?.error?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(329)+\u0638\u0633\u064a.error:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)));}const \u0641\u0638=JSON.parse(\u062b\u0660\u0643\u062c(\u0638\u0633\u064a.d));if(!\u0641\u0638.url)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(381)+(\u0641\u0638.error||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(222)));return \u0641\u0638.url;if(!![]===![]){var \u0636\u0631\u0669\u062f=72238;\u0636\u0631\u0669\u062f+74;var \u062f\u062e=45454;var \u0646\u0636\u0643\u0645=36698;var \u0637\u0639\u0669\u0662=8432;\u0637\u0639\u0669\u0662+924;}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(352),fetch:async(\u0622\u0643\u0661\u062a,\u062e\u0636\u062d,\u0638\u0631)=>{if(\u062e\u0636\u062d!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(211));const \u0630\u062a\u0647\u0646=String(\u0638\u0631?.songmid||\u0638\u0631?.id||\u0622\u0643\u0661\u062a||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));return await \u0630\u0625(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(357),\u0630\u062a\u0647\u0646);if(!![]===![]){var \u062e\u0623\u0638=28169;var \u0644\u0632=27081;\u0644\u0632+606;var \u0645\u0635\u0661\u0633=84781;var \u0638\u0642\u0646=77110;if(!![]===![]){var \u0647\u0660\u063a\u062b=90163;var \u0634\u062c\u0647=78424;var \u0647\u062a\u0625=1344;\u0647\u062a\u0625+507;}}}}];const \u0631=[{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(392),fetch:async(\u0623\u0661,\u0631\u064a\u0660\u0622,\u0632\u0637\u0635\u0623)=>{const \u0627\u0660\u0661=\u0632\u0637\u0635\u0623?.hash??\u0623\u0661;const \u0646\u0627\u0627\u0633=await \u0635\u0635\u062b\u0631(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(444),{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(428),timeout:10000,headers:{'Content-Type':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(436),'User-Agent':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(311),'X-Api-Key':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)},body:{source:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(353),musicId:\u0627\u0660\u0661,quality:\u0631\u064a\u0660\u0622},follow_max:5});const \u062d\u062e\u0666=\u0646\u0627\u0627\u0633.body;if(!\u062d\u062e\u0666||isNaN(Number(\u062d\u062e\u0666.code)))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(406));if(\u062d\u062e\u0666.code===200&&\u062d\u062e\u0666.url)return \u062d\u062e\u0666.url;if(\u062d\u062e\u0666.code===403)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(449));if(\u062d\u062e\u0666.code===429)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(206));throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(376)+(\u062d\u062e\u0666.message||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(222)));if(!![]===![]){var \u0638\u0668\u0642=58589;var \u0633\u0661\u062f\u062b=49773;var \u0623\u0632\u0639=68783;\u0623\u0632\u0639+436;var \u0645\u0647\u0635=70599;\u0645\u0647\u0635+889;var \u0635\u0638\u0660\u0643=15400;\u0635\u0638\u0660\u0643+626;if(!![]===![]){var \u0643\u0634=60480;var \u063a\u0638\u063a=73187;\u063a\u0638\u063a+465;var \u0631\u0623\u0631\u0634=75296;\u0631\u0623\u0631\u0634+391;var \u0635\u064a\u0639\u0631=65321;\u0635\u064a\u0639\u0631+646;}}}}];const \u0627\u0666\u062b=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(409);const \u0637\u0641\u0666\u0630=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(259);const \u0638\u062d={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(476),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(464),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(474),flac24bit:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(217),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(217),atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(333),atmos_plus:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(325),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(400)};const \u0647\u0633\u0622\u0627=async(\u062c\u0642\u0662,\u0636\u0647)=>{const \u0622\u0630\u0623=\u0638\u062d[\u0636\u0647];if(!\u0622\u0630\u0623)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(389)+\u0636\u0647);if(!\u062c\u0642\u0662)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(375));const \u0646\u0646\u0622=\u0627\u0666\u062b+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(215)+encodeURIComponent(\u0637\u0641\u0666\u0630)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(382)+encodeURIComponent(\u062c\u0642\u0662)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(270)+encodeURIComponent(\u0622\u0630\u0623);const \u0637\u0628=await \u0635\u0635\u062b\u0631(\u0646\u0646\u0622,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:15000,headers:{'User-Agent':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(293),'Accept':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(436)}});const \u0644\u0639\u0634\u0665=\u0637\u0628.body;if(!\u0644\u0639\u0634\u0665||typeof \u0644\u0639\u0634\u0665!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(349)+\u0637\u0628.statusCode+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393));if(Number(\u0644\u0639\u0634\u0665.code)!==200)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(290)+(\u0644\u0639\u0634\u0665.msg||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(408)+\u0644\u0639\u0634\u0665.code));const \u064a\u0634\u0662\u0639=\u0644\u0639\u0634\u0665.data&&typeof \u0644\u0639\u0634\u0665.data===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)?\u0644\u0639\u0634\u0665.data:null;if(!\u064a\u0634\u0662\u0639)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(296));const \u0627\u0635\u0637\u064a=typeof \u064a\u0634\u0662\u0639.url===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u064a\u0634\u0662\u0639.url:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(!/^https?:\\/\\//i.test(\u0627\u0635\u0637\u064a))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(437));const \u0647\u0641=typeof \u064a\u0634\u0662\u0639.format===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u064a\u0634\u0662\u0639.format.toLowerCase():\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);const \u0643\u0627=typeof \u064a\u0634\u0662\u0639.ekey===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u064a\u0634\u0662\u0639.ekey.trim():\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(\u0647\u0641===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(231)||\u0647\u0641===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(294)||\u0647\u0641===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(384)||\u0643\u0627){if(!\u0643\u0627)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(196));return{url:\u0627\u0635\u0637\u064a,ekey:\u0643\u0627,format:\u0647\u0641};if(!![]===![]){var \u062f\u0641=34681;\u062f\u0641+705;var \u062c\u0662\u062c=23929;}}return \u0627\u0635\u0637\u064a;if(!![]===![]){var \u0641\u0641\u0665=32035;var \u0636\u0665\u0633\u0646=97603;\u0636\u0665\u0633\u0646+639;var \u0622\u0644\u0623=32826;\u0622\u0644\u0623+330;var \u0625\u0667\u0665\u0662=29782;\u0625\u0667\u0665\u0662+668;}};const \u0627\u062b\u0638=[{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(337),fetch:async(\u0635\u062c\u0643\u062b,\u0625\u0641\u0638,\u062d\u064a\u0635\u0662)=>{const \u0625\u0638\u0644\u0664=String(\u062d\u064a\u0635\u0662?.rid||\u062d\u064a\u0635\u0662?.songId||\u062d\u064a\u0635\u0662?.songmid||\u062d\u064a\u0635\u0662?.id||\u0635\u062c\u0643\u062b||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)).trim();return await \u0647\u0633\u0622\u0627(\u0625\u0638\u0644\u0664,\u0625\u0641\u0638);if(!![]===![]){var \u0641\u0625=32048;\u0641\u0625+474;var \u0636\u0666\u0622=52158;var \u0630\u0639\u0664\u0636=10254;var \u062e\u0666\u062a\u062a=54984;\u062e\u0666\u062a\u062a+581;var \u062c\u062f\u0623=2909;\u062c\u062f\u0623+622;if(!![]===![]){var \u0635\u0642\u0645=74380;\u0635\u0642\u0645+294;var \u062d\u0641=15441;\u062d\u0641+546;}}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(429),fetch:async(\u0645\u0636\u0631\u0645,\u0644\u0636,\u062b\u0665)=>{const \u062f\u0632\u0632\u0638=\u0634\u0634\u0643[\u0644\u0636]||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326);const \u063a\u0627\u0638=\u062b\u0665?.songmid||\u062b\u0665?.id||\u062b\u0665?.hash||\u062b\u0665?.songId||\u062b\u0665?.musicId||\u0645\u0636\u0631\u0645;if(!\u063a\u0627\u0638)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(395));const \u062e\u0628\u0625=String(\u063a\u0627\u0638).trim();return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(506)+encodeURIComponent(\u062e\u0628\u0625)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(347)+\u062f\u0632\u0632\u0638+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(517);if(!![]===![]){var \u064a\u0634\u0630=19075;\u064a\u0634\u0630+736;var \u0623\u0663\u0643\u0639=11464;\u0623\u0663\u0643\u0639+524;var \u0638\u0628\u0623\u0660=70541;\u0638\u0628\u0623\u0660+180;var \u064a\u0667\u063a\u0665=71130;\u064a\u0667\u063a\u0665+12;var \u0622\u0648\u0635\u0622=86108;\u0622\u0648\u0635\u0622+367;if(!![]===![]){var \u0635\u0632\u0630\u062e=73346;var \u062a\u0643\u0660\u0625=26659;}}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(481),fetch:async(\u0648\u0666\u062b\u0637,\u0633\u0663\u0669,\u0642\u0637\u0662)=>{const \u0646\u0643\u0633=\u0642\u0637\u0662?.hash||\u0642\u0637\u0662?.songmid||\u0642\u0637\u0662?.rid||\u0642\u0637\u0662?.id||\u0648\u0666\u062b\u0637;if(!\u0646\u0643\u0633)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(487));const \u0632\u0623={atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),atmos_plus:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)};const \u0637\u0623\u0641\u0645=\u0632\u0623[\u0633\u0663\u0669];if(!\u0637\u0623\u0641\u0645)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(193));const \u0630\u0662\u062a=await \u0635\u0635\u062b\u0631(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(479),{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(428),timeout:10000,headers:{'Content-Type':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(436),'User-Agent':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(254)},body:{source:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(355),rid:\u0646\u0643\u0633,level:\u0637\u0623\u0641\u0645}});const \u0628\u0639\u0639=\u0630\u0662\u062a.body;if(\u0628\u0639\u0639?.data?.url)return \u0628\u0639\u0639.data.url;throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(379));if(!![]===![]){var \u063a\u0622=88268;\u063a\u0622+898;var \u0637\u0634\u062c\u062a=57440;}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(342),fetch:async(\u0638\u0668,\u062b\u0648,\u062b\u062e\u0641\u0660)=>{const \u062d\u0636\u0664=\u062b\u062e\u0641\u0660?.hash||\u062b\u062e\u0641\u0660?.songmid||\u062b\u062e\u0641\u0660?.rid||\u062b\u062e\u0641\u0660?.id||\u0638\u0668;if(!\u062d\u0636\u0664)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(298));const \u062e\u062e\u062a={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),flac24bit:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(316),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452)};const \u062c\u0642\u0625\u0665=\u062e\u062e\u062a[\u062b\u0648];if(!\u062c\u0642\u0625\u0665)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(414));const \u0641\u064a\u062e\u0666=await \u0635\u0635\u062b\u0631(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(444),{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(428),timeout:10000,headers:{'Content-Type':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(436),'User-Agent':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(252),'X-Api-Key':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)},body:{source:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(355),musicId:\u062d\u0636\u0664,quality:\u062c\u0642\u0625\u0665},follow_max:5});const \u0643\u0660\u062d\u0664=\u0641\u064a\u062e\u0666.body;if(!\u0643\u0660\u062d\u0664||isNaN(Number(\u0643\u0660\u062d\u0664.code)))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(509));if(\u0643\u0660\u062d\u0664.code===200&&\u0643\u0660\u062d\u0664.url)return \u0643\u0660\u062d\u0664.url;if(\u0643\u0660\u062d\u0664.code===403)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(445));if(\u0643\u0660\u062d\u0664.code===429)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(317));throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(502)+(\u0643\u0660\u062d\u0664.message||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(222)));if(!![]===![]){var \u064a\u0622\u0660=68961;var \u0633\u0634\u0622=53813;\u0633\u0634\u0622+345;}}}];const \u0641=[{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(288),fetch:async(\u0643\u0661,\u062e\u0633\u0648\u063a,\u0636\u0641\u0638\u0623)=>{const \u0647\u0638\u0636=\u0636\u0641\u0638\u0623?.hash||\u0636\u0641\u0638\u0623?.songmid||\u0636\u0641\u0638\u0623?.id||\u0643\u0661;if(!\u0647\u0638\u0636)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(507));const \u0642\u0648\u063a={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(448),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(504),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(518),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(273)};const \u0625\u0666=\u0642\u0648\u063a[\u062e\u0633\u0648\u063a];if(!\u0625\u0666)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(314));const \u0627\u0661=await \u0635\u0635\u062b\u0631(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(479),{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(428),timeout:10000,headers:{'Content-Type':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(436),'User-Agent':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(254)},body:{source:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(410),rid:\u0647\u0638\u0636,level:\u0625\u0666}});const \u062a\u0667=\u0627\u0661.body;if(\u062a\u0667?.data?.url)return \u062a\u0667.data.url;throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(505));if(!![]===![]){var \u0646\u0660\u0638\u063a=10071;\u0646\u0660\u0638\u063a+8;var \u0636\u0628=81357;\u0636\u0628+141;var \u062f\u062c=87906;\u062f\u062c+590;}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(277),fetch:async(\u0634\u0630\u0622,\u062c\u0664\u064a,\u062e\u0645\u0643\u0638)=>{const \u0648\u0641=\u062e\u0645\u0643\u0638?.hash||\u062e\u0645\u0643\u0638?.songmid||\u062e\u0645\u0643\u0638?.id||\u0634\u0630\u0622;if(!\u0648\u0641)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(473));const \u062d\u0635\u0622\u0631={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369)};const \u0623\u062b\u0666\u0662=\u062d\u0635\u0622\u0631[\u062c\u0664\u064a];if(!\u0623\u062b\u0666\u0662)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(201));const \u0623\u0642\u0662=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(424).replace(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(466),encodeURIComponent(\u0648\u0641)).replace(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(310),encodeURIComponent(\u0623\u062b\u0666\u0662));const \u0642\u0646=await \u0635\u0635\u062b\u0631(\u0623\u0642\u0662,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:10000,headers:{'User-Agent':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(254),'X-Card-Key':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(447)}});const \u0643\u0669\u0664\u0667=\u0642\u0646.body;if(\u0643\u0669\u0664\u0667&&\u0643\u0669\u0664\u0667.url)return \u0643\u0669\u0664\u0667.url;if(\u0643\u0669\u0664\u0667&&\u0643\u0669\u0664\u0667.data&&\u0643\u0669\u0664\u0667.data.url)return \u0643\u0669\u0664\u0667.data.url;throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(253));if(!![]===![]){var \u0644\u0636\u0638\u062a=19188;\u0644\u0636\u0638\u062a+771;var \u063a\u0637\u0636=46711;\u063a\u0637\u0636+179;var \u062c\u0623\u0637=44817;var \u0646\u0666\u0630\u0668=36973;\u0646\u0666\u0630\u0668+69;var \u0623\u0633=12434;\u0623\u0633+569;}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(233),fetch:async(\u0648\u0633\u063a,\u0630\u0665\u0667,\u0638\u0639\u062d\u0622)=>{const \u063a\u0669\u0664\u062c=\u0638\u0639\u062d\u0622?.hash||\u0638\u0639\u062d\u0622?.songmid||\u0638\u0639\u062d\u0622?.id||\u0648\u0633\u063a;if(!\u063a\u0669\u0664\u062c)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(282));const \u0634\u0661={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)};const \u0623\u0648=\u0634\u0661[\u0630\u0665\u0667];if(!\u0623\u0648)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(200));const \u062d\u0645\u0647=String(\u0638\u0639\u062d\u0622?.hash||\u063a\u0669\u0664\u062c);const \u0634\u0622\u0632\u062e=await \u0642\u0668\u0662\u0637({source:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(410),quality:\u0623\u0648,songmid:String(\u063a\u0669\u0664\u062c),albumId:\u0638\u0639\u062d\u0622?.albumId||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),mainHash:\u062d\u0645\u0647,hash:\u062d\u0645\u0647});const \u062d\u0647=\u0638\u0637(\u0634\u0622\u0632\u062e,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(233));if(\u062d\u0647.url)return \u062d\u0647.url;if(\u062d\u0647.data&&\u062d\u0647.data.url)return \u062d\u0647.data.url;throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(202));if(!![]===![]){var \u0643\u0642\u0627\u0661=51230;\u0643\u0642\u0627\u0661+59;var \u0643\u0646\u0633=41247;var \u0623\u0641=3385;\u0623\u0641+402;}}}];const \u062f\u0667=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(345);const \u0623\u0636=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(496);const \u062c\u0639=(\u0630\u0625\u062d\u0636,\u0646\u0664\u0627\u0666=0)=>{if(\u0646\u0664\u0627\u0666>6||\u0630\u0625\u062d\u0636==null)return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(typeof \u0630\u0625\u062d\u0636===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232))return/^https?:\\/\\//i.test(\u0630\u0625\u062d\u0636.trim())?\u0630\u0625\u062d\u0636.trim():\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(typeof \u0630\u0625\u062d\u0636!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204))return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);const \u0635\u0625\u0647\u0648=[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(468),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(292),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(456),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(405),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(420)];for(const \u0630\u062b of \u0635\u0625\u0647\u0648){if(Object.prototype.hasOwnProperty.call(\u0630\u0625\u062d\u0636,\u0630\u062b)){const \u0639\u0660\u0634\u0637=\u062c\u0639(\u0630\u0625\u062d\u0636[\u0630\u062b],\u0646\u0664\u0627\u0666+1);if(\u0639\u0660\u0634\u0637)return \u0639\u0660\u0634\u0637;if(!![]===![]){var \u062b\u0636\u0648=6991;\u062b\u0636\u0648+230;var \u062f\u063a\u0635\u0669=98;\u062f\u063a\u0635\u0669+554;var \u0634\u0668\u0647\u0663=25293;\u0634\u0668\u0647\u0663+727;var \u0633\u0628\u0665=69611;}}}return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(!![]===![]){var \u0641\u0663=98479;var \u0633\u0666\u0644\u0644=99643;var \u0638\u0669\u0638=58435;\u0638\u0669\u0638+67;var \u0635\u0628\u0634\u0667=31614;}};const \u062a\u0628\u0639\u0636=async(\u0639\u0664\u0628,\u062a\u0633\u0666)=>{let \u0633\u0632=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);for(let \u062a\u0641\u0669=0;\u062a\u0641\u0669<32;\u062a\u0641\u0669++)\u0633\u0632+=Math.floor(Math.random()*16).toString(16);const \u0643\u0643\u062c\u0645=\u062f\u0667+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(378)+encodeURIComponent(\u0639\u0664\u0628)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(442)+\u062a\u0633\u0666;const \u0636\u062a=await \u0635\u0635\u062b\u0631(\u0643\u0643\u062c\u0645,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:8000,headers:{'User-Agent':\u0623\u0636,'channel':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(264),'token':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),'aversionid':\u0633\u0632}});const \u0630\u0637=\u0636\u062a.body;if(\u0630\u0637&&String(\u0630\u0637.code)===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(256)){const \u0645\u0648=\u062c\u0639(\u0630\u0637.data)||\u062c\u0639(\u0630\u0637);if(\u0645\u0648)return \u0645\u0648;}const \u064a\u0661\u0632\u0630=\u0630\u0637&&\u0630\u0637.data&&\u0630\u0637.data.dialogInfo&&\u0630\u0637.data.dialogInfo.text;throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(275)+\u062a\u0633\u0666+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(329)+(\u064a\u0661\u0632\u0630||\u0630\u0637&&\u0630\u0637.info||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(471)+(\u0630\u0637&&\u0630\u0637.code)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393)));if(!![]===![]){var \u0642\u062e\u0647=4078;\u0642\u062e\u0647+135;var \u0632\u0643=43704;\u0632\u0643+867;var \u062d\u0669=71175;\u062d\u0669+571;var \u0647\u0637\u0641\u064a=68720;\u0647\u0637\u0641\u064a+46;if(!![]===![]){var \u0635\u0667=87751;var \u0627\u0666\u062f\u062c=6268;\u0627\u0666\u062f\u062c+208;var \u062f\u064a\u0639=22107;\u062f\u064a\u0639+728;}}};const \u0635\u0623\u0628=[{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(372),fetch:async(\u0635\u0664\u0668\u0669,\u0623\u0642,\u063a\u0637)=>{const \u0634\u062a\u0636=\u063a\u0637?.id||\u063a\u0637?.songId||\u063a\u0637?.songmid||\u0635\u0664\u0668\u0669||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);const \u0646\u0666=String(\u0634\u062a\u0636).replace(/^mg_/,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));if(!\u0646\u0666)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(219));let \u0635\u0641\u0666\u0667=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);try{\u0635\u0641\u0666\u0667=await \u062a\u0628\u0639\u0636(\u0646\u0666,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(411));}catch(\u0645\u0660\u0631\u0627){\u0635\u0641\u0666\u0667=await \u062a\u0628\u0639\u0636(\u0646\u0666,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(225));}return await \u0641\u0639\u0669(\u0635\u0641\u0666\u0667,\u0623\u0642);if(!![]===![]){var \u0643\u0648\u0631\u0632=7844;var \u0639\u0663\u0627\u0630=34470;var \u0646\u062f=10202;\u0646\u062f+617;var \u0631\u062f=18834;\u0631\u062f+191;var \u0627\u0622\u0625\u0641=61492;if(!![]===![]){var \u0623\u0647\u0630\u0623=99775;var \u062f\u0647=81890;\u062f\u0647+440;var \u063a\u062c\u0627\u062b=9436;var \u0627\u0663\u062f\u0632=51934;\u0627\u0663\u062f\u0632+388;}}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(268),fetch:async(\u0632\u0636,\u062e\u0636\u0633\u062e,\u062c\u0645\u0628\u0644)=>{const \u0630\u062e\u062d=String(\u062c\u0645\u0628\u0644?.songmid||\u062c\u0645\u0628\u0644?.id||\u0632\u0636||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)).replace(/^mg_/,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));if(!\u0630\u062e\u062d)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(289));const \u0627\u062c\u0646\u0632=await \u0642\u0668\u0662\u0637({source:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(440),name:\u062c\u0645\u0628\u0644?.name||\u062c\u0645\u0628\u0644?.title||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),singer:\u062c\u0645\u0628\u0644?.singer||\u062c\u0645\u0628\u0644?.artist||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),songmid:\u0630\u062e\u062d,interval:\u062c\u0645\u0628\u0644?.interval||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),albumName:\u062c\u0645\u0628\u0644?.albumName||\u062c\u0645\u0628\u0644?.album||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),quality:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332)});const \u0638\u0661\u0634=\u0638\u0637(\u0627\u062c\u0646\u0632,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(268));const \u0639\u0627\u0637=\u0638\u0661\u0634.url||\u0638\u0661\u0634.data&&\u0638\u0661\u0634.data.url||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(!\u0639\u0627\u0637)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(247));return await \u0641\u0639\u0669(\u0639\u0627\u0637,\u062e\u0636\u0633\u062e);if(!![]===![]){var \u0647\u064a\u0635\u0622=29090;var \u0647\u062e\u0646=57182;\u0647\u062e\u0646+316;if(!![]===![]){var \u0635\u0627=13146;var \u0638\u0648=52714;\u0638\u0648+848;var \u062c\u0627\u0632=7868;}}}},{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(198),fetch:async(\u0641\u0669,\u0638\u062d\u0667,\u063a\u0625)=>{const \u063a\u0663\u0623\u0645=String(\u063a\u0625?.songmid||\u063a\u0625?.id||\u0641\u0669||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)).replace(/^mg_/,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));if(!\u063a\u0663\u0623\u0645)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(361));const \u0638\u0664=await \u062d\u0665(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(469),\u063a\u0663\u0623\u0645,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(448));return await \u0641\u0639\u0669(\u0638\u0664,\u0638\u062d\u0667);if(!![]===![]){var \u0648\u0648=73750;\u0648\u0648+115;var \u0648\u0668\u0636\u0630=81300;\u0648\u0668\u0636\u0630+702;var \u063a\u0631\u0642\u062a=73118;if(!![]===![]){var \u0637\u0661=88534;\u0637\u0661+418;var \u062f\u063a\u0637\u0667=88889;var \u062f\u0664\u062c\u0662=94169;var \u0635\u0663\u0631=55049;}}}}];const \u0638=/douyinvod|\\/video\\/tos\\//i;const \u062d\u0663=/\\/lx\\/api\\/redirect\\.php|\\/stream\\?url=|[?&]u=[A-Za-z0-9+_=-]{16,}/i;const \u062c\u0669\u0664=\u0622\u0625\u0669=>{if(typeof \u0622\u0625\u0669!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)||!/^https?:\\/\\//i.test(\u0622\u0625\u0669))return false;if(\u0638.test(\u0622\u0625\u0669))return false;if(\u062d\u0663.test(\u0622\u0625\u0669))return true;const \u0647\u0643=(/^https?:\\/\\/([^/:?#]+)/i.exec(\u0622\u0625\u0669)||[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)])[1];return \u0647\u0643===\u0648||\u0647\u0643===\u062c\u064a\u0644||/(^|\\.)zddyr\\.top$/i.test(\u0647\u0643);if(!![]===![]){var \u0645\u0645\u0665\u0643=81358;\u0645\u0645\u0665\u0643+569;var \u062b\u0635\u0662\u0635=5904;\u062b\u0635\u0662\u0635+236;if(!![]===![]){var \u062f\u0641\u0645\u0646=13130;\u062f\u0641\u0645\u0646+519;var \u064a\u0632\u0633\u0635=31281;var \u0632\u0639=58285;\u0632\u0639+425;}}};const \u0637\u0660\u0669=(\u0645\u0668\u0643,\u0636\u0661\u0633,\u0643\u0637\u0663)=>({name:\u0645\u0668\u0643,fetch:async(\u0635\u0641\u0628,\u0646\u0643\u064a\u062f,\u0647\u0632\u062b\u0635)=>{const \u0622\u0637\u0628\u0637=String(\u0647\u0632\u062b\u0635?.songmid||\u0647\u0632\u062b\u0635?.id||\u0635\u0641\u0628||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));if(!\u0622\u0637\u0628\u0637)throw new Error(\u0645\u0668\u0643+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(214));const \u0647\u0641\u0648={source:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(441),name:\u0647\u0632\u062b\u0635?.name||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),singer:\u0647\u0632\u062b\u0635?.singer||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),songmid:\u0622\u0637\u0628\u0637,interval:\u0647\u0632\u062b\u0635?.interval||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),albumName:\u0647\u0632\u062b\u0635?.albumName||\u0647\u0632\u062b\u0635?.album||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262),quality:\u0646\u0643\u064a\u062f||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)};const \u0634\u0669\u0643\u0634=await \u0642\u0668\u0662\u0637(\u0647\u0641\u0648,{host:\u0636\u0661\u0633,allowFallback:\u0643\u0637\u0663});const \u0648\u0647\u0643\u0643=\u0638\u0637(\u0634\u0669\u0643\u0634,\u0645\u0668\u0643);const \u0634\u0639\u0666=\u0648\u0647\u0643\u0643.data&&typeof \u0648\u0647\u0643\u0643.data===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)?\u0648\u0647\u0643\u0643.data:{};const \u062c\u062a\u0661=[\u0634\u0639\u0666.url,\u0634\u0639\u0666.stream_url,\u0648\u0647\u0643\u0643.url,\u0648\u0647\u0643\u0643.stream_url];let \u0636\u0638\u062a=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);for(const \u062d\u0639\u0642\u0646 of \u062c\u062a\u0661){if(\u062c\u0669\u0664(\u062d\u0639\u0642\u0646)){\u0636\u0638\u062a=\u062d\u0639\u0642\u0646;break;if(!![]===![]){var \u0622\u062a=65046;\u0622\u062a+426;var \u0623\u0666\u0665\u0668=15142;\u0623\u0666\u0665\u0668+433;var \u062c\u0637\u0636=52559;\u062c\u0637\u0636+593;var \u0647\u0627\u062d\u0642=42225;var \u0631\u0646\u0646\u0668=43349;\u0631\u0646\u0646\u0668+125;}}}if(!\u0636\u0638\u062a){const \u0632\u0635=[].concat(\u062c\u062a\u0661,[\u0634\u0639\u0666.source_url,\u0648\u0647\u0643\u0643.source_url]).find(\u062e\u0667\u062b=>typeof \u062e\u0667\u062b===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)&&/^https?:\\/\\//i.test(\u062e\u0667\u062b));if(\u0632\u0635&&\u0638.test(\u0632\u0635)){throw new Error(\u0645\u0668\u0643+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(306));}throw new Error(\u0645\u0668\u0643+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(245));if(!![]===![]){var \u062f\u0646\u0669\u0660=96448;var \u0639\u0648\u0635=11894;\u0639\u0648\u0635+308;var \u062c\u0634\u0665\u0634=37919;if(!![]===![]){var \u0643\u0667=48805;\u0643\u0667+595;var \u0632\u0623\u0627\u0647=14252;var \u0630\u062c=25427;\u0630\u062c+251;}}}const \u062a\u0669=\u0634\u0639\u0666.key||\u0648\u0647\u0643\u0643.key||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(\u062a\u0669&&!/[?&]key=/.test(\u0636\u0638\u062a)){\u0636\u0638\u062a+=(\u0636\u0638\u062a.indexOf(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(374))!==-1?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(461):\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(374))+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(412)+encodeURIComponent(\u062a\u0669);}return \u0636\u0638\u062a;if(!![]===![]){var \u0622\u0622\u0641\u0623=15403;var \u063a\u0634\u063a=83742;\u063a\u0634\u063a+290;var \u062b\u0646\u0667\u0661=9460;\u062b\u0646\u0667\u0661+694;var \u0637\u0641=51793;\u0637\u0641+625;var \u0645\u062a\u062f=73500;\u0645\u062a\u062f+136;}}});const \u0635\u0633\u0664=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(430);const \u0633\u0623\u0645\u0634={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(335),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(336),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(383),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(403),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(304),flac24bit:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(304),atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(387),atmos_plus:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(387)};const \u0639\u0639\u0645\u0644=(\u0637\u0665\u0664,\u0623\u064a\u062f)=>{const \u0631\u0644\u0638=Array.isArray(\u0637\u0665\u0664.qualities)?\u0637\u0665\u0664.qualities:[];for(const \u064a\u063a\u0668 of \u0631\u0644\u0638){if(!\u064a\u063a\u0668||typeof \u064a\u063a\u0668.code!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232))continue;if(String(\u064a\u063a\u0668.code).toUpperCase()!==\u0623\u064a\u062f)continue;return \u064a\u063a\u0668;if(!![]===![]){var \u0636\u0630=42741;\u0636\u0630+907;var \u063a\u0647\u0639=17869;var \u0625\u062f\u0628=81338;\u0625\u062f\u0628+209;}}return null;if(!![]===![]){var \u064a\u0645\u0646=13776;\u064a\u0645\u0646+744;var \u0630\u0622\u0664\u0664=80433;var \u062f\u0635=84687;var \u0622\u0645\u0660=53124;\u0622\u0645\u0660+2;var \u0634\u062c\u062e=24497;if(!![]===![]){var \u063a\u062f\u0639=16371;\u063a\u062f\u0639+941;var \u0623\u062d\u0661=26793;\u0623\u062d\u0661+230;var \u0639\u0644=95081;\u0639\u0644+869;var \u063a\u0643=63957;var \u0647\u0638=6069;\u0647\u0638+584;}}};const \u0646=async(\u0638\u0647\u0628\u0637,\u0642\u0668\u0639\u0667)=>{const \u0625\u0637\u0628\u0643=\u0633\u0623\u0645\u0634[\u0642\u0668\u0639\u0667];if(!\u0625\u0637\u0628\u0643)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(510)+\u0642\u0668\u0639\u0667);if(!\u0638\u0647\u0628\u0637)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(427));const \u0641\u0641=\u0635\u0633\u0664+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(380)+encodeURIComponent(\u0638\u0647\u0628\u0637)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(340)+\u0625\u0637\u0628\u0643;const \u0639\u062d=await \u0635\u0635\u062b\u0631(\u0641\u0641,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:15000,headers:{'key':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(438),'Accept':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(436)}});const \u0628\u0639\u0642\u0645=\u0639\u062d.body;if(!\u0628\u0639\u0642\u0645||typeof \u0628\u0639\u0642\u0645!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(344)+\u0639\u062d.statusCode+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393));const \u062e\u0664\u0647=\u0628\u0639\u0642\u0645.data&&typeof \u0628\u0639\u0642\u0645.data===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)?\u0628\u0639\u0642\u0645.data:null;if(Number(\u0628\u0639\u0642\u0645.code)!==0||!\u062e\u0664\u0647){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(434)+(\u0628\u0639\u0642\u0645.msg||\u0628\u0639\u0642\u0645.message||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(234)+\u0628\u0639\u0642\u0645.code+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393)));}const \u0643\u0644\u0647\u0646=String(\u062e\u0664\u0647.actual_code||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262)).toUpperCase();const \u0642\u0643\u0637\u0631=\u0625\u0637\u0628\u0643===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(387)?/^Q05[ab]?$/i.test(\u0643\u0644\u0647\u0646):\u0643\u0644\u0647\u0646===\u0625\u0637\u0628\u0643||new RegExp(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(459)+\u0625\u0637\u0628\u0643+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(359),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(197)).test(\u0643\u0644\u0647\u0646);if(!\u0642\u0643\u0637\u0631)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(309)+\u0625\u0637\u0628\u0643+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(223)+(\u0643\u0644\u0647\u0646||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(278)));const \u0643\u0631=typeof \u062e\u0664\u0647.url===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u062e\u0664\u0647.url:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(!/^https?:\\/\\//i.test(\u0643\u0631))throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(470));if(\u062e\u0664\u0647.encrypted===false&&\u062e\u0664\u0647.playable===true)return \u0643\u0631;if(\u062e\u0664\u0647.encrypted===true||\u062e\u0664\u0647.playable===false){const \u0641\u0661\u0662=\u0639\u0639\u0645\u0644(\u062e\u0664\u0647,\u0643\u0644\u0647\u0646);const \u062a\u0645\u0632\u0635=\u0641\u0661\u0662&&typeof \u0641\u0661\u0662.spade_a===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u0641\u0661\u0662.spade_a.trim():\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(!\u062a\u0645\u0632\u0635)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(334)+\u0643\u0644\u0647\u0646+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(331));const \u0643\u062b=\u0641\u0661\u0662&&typeof \u0641\u0661\u0662.vtype===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u0641\u0661\u0662.vtype.toLowerCase():\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(284);const \u0646\u062d\u0646={url:\u0643\u0631,spade_a:\u062a\u0645\u0632\u0635,format:\u0643\u062b};if(\u0641\u0661\u0662&&typeof \u0641\u0661\u0662.kid===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)&&\u0641\u0661\u0662.kid)\u0646\u062d\u0646.kid=\u0641\u0661\u0662.kid;return \u0646\u062d\u0646;if(!![]===![]){var \u0645\u0636\u062e=74489;var \u0630\u0644\u0632=5172;if(!![]===![]){var \u0623\u0634\u0663=98302;var \u0622\u062e\u0647=60665;var \u0628\u0661\u0639=81053;\u0628\u0661\u0639+280;var \u0635\u064a\u0631=38249;\u0635\u064a\u0631+759;}}}throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(443)+\u062e\u0664\u0647.encrypted+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(199)+\u062e\u0664\u0647.playable+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(393));if(!![]===![]){var \u0645\u0633\u0632\u0646=32130;\u0645\u0633\u0632\u0646+89;var \u062a\u0625\u0648\u0669=33316;var \u0627\u0638\u062f=17660;var \u0637\u0632=44923;if(!![]===![]){var \u062b\u0646\u0637=93137;\u062b\u0646\u0637+989;var \u0628\u062f\u0636\u0647=96368;}}};const \u0634\u0641\u0636={name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(327),fetch:async(\u062a\u0645,\u0628\u0642\u0646,\u0625\u062c)=>{const \u0645\u0646\u0666=String(\u0625\u062c?.songmid||\u0625\u062c?.id||\u062a\u0645||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));return await \u0646(\u0645\u0646\u0666,\u0628\u0642\u0646);if(!![]===![]){var \u0648\u0627\u0644=64843;\u0648\u0627\u0644+746;var \u0622\u062d\u0638\u0639=19661;\u0622\u062d\u0638\u0639+96;if(!![]===![]){var \u0645\u0630=79489;var \u062a\u0668\u0633\u0648=18625;}}}};const \u0642\u0661\u0667=[\u0634\u0641\u0636,\u0637\u0660\u0669(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(218),\u0648,true),\u0637\u0660\u0669(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(208),\u062c\u064a\u0644,false)];const \u062d\u0631\u0637=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(258);const \u062c\u062c=\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(438);const \u062b\u0667\u0635={'128k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(332),'320k':\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463),flac:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(369),flac24bit:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),hires:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(452),atmos:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),master:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)};const \u064a\u0646=\u0646\u062c=>{const \u0641\u0665\u0639\u0625=Array.isArray(\u0646\u062c.items)?\u0646\u062c.items:[];for(const \u0628\u0622\u0643\u0632 of \u0641\u0665\u0639\u0625){if(!\u0628\u0622\u0643\u0632||typeof \u0628\u0622\u0643\u0632!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204))continue;const \u062b\u062a\u0667\u0632=Array.isArray(\u0628\u0622\u0643\u0632.urls)?\u0628\u0622\u0643\u0632.urls:[];for(const \u0637\u0636 of \u062b\u062a\u0667\u0632){if(typeof \u0637\u0636===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)&&/^https?:\\/\\//i.test(\u0637\u0636))return \u0637\u0636;}const \u0627\u0622\u0644=typeof \u0628\u0622\u0643\u0632.filename===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u0628\u0622\u0643\u0632.filename:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);const \u062e\u0660\u0633\u062b=typeof \u0628\u0622\u0643\u0632.vkey===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)?\u0628\u0622\u0643\u0632.vkey:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);const \u0639\u0625\u062c=Array.isArray(\u0646\u062c.servers)?\u0646\u062c.servers:[];if(\u0627\u0622\u0644&&\u062e\u0660\u0633\u062b){for(const \u0643\u0648 of \u0639\u0625\u062c){if(typeof \u0643\u0648===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(232)&&/^https?:\\/\\//i.test(\u0643\u0648)){return \u0643\u0648.replace(/\\/+$/,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262))+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(484)+\u0627\u0622\u0644+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(348)+\u062e\u0660\u0633\u062b;}}}if(!![]===![]){var \u0632\u0644=96719;\u0632\u0644+953;var \u062f\u0667\u0639\u0639=31686;\u062f\u0667\u0639\u0639+154;var \u063a\u0648\u063a=30661;var \u0647\u064a\u0638=2476;\u0647\u064a\u0638+285;var \u0627\u0638=72168;if(!![]===![]){var \u0645\u0667\u0661=83585;var \u0628\u0637\u0645=47895;\u0628\u0637\u0645+10;var \u0636\u0637\u0630\u0645=7443;\u0636\u0637\u0630\u0645+312;var \u0634\u0668\u062b=76343;var \u0647\u0662=16122;}}}return \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262);if(!![]===![]){var \u0639\u0645\u0627\u0638=56741;var \u062b\u0644\u0667\u0630=58723;\u062b\u0644\u0667\u0630+342;var \u0641\u0664\u0669\u0667=6906;\u0641\u0664\u0669\u0667+790;var \u062e\u0661\u0632\u0660=93794;\u062e\u0661\u0632\u0660+742;}};const \u0622\u0631=[{name:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(475),fetch:async(\u0633\u0630,\u062a\u0635\u0669,\u0631\u0625)=>{const \u062a\u062f=String(\u0631\u0625?.songmid||\u0631\u0625?.id||\u0633\u0630||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(262));if(!\u062a\u062f)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(297));const \u0634\u0625\u0665=\u062b\u0667\u0635[\u062a\u0635\u0669]||\u062a\u0635\u0669||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(463);const \u062d\u0664=\u062d\u0631\u0637+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(422)+encodeURIComponent(\u0634\u0625\u0665)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(283)+encodeURIComponent(\u062a\u062f);const \u0622\u0623\u0623\u0628=await \u0635\u0635\u062b\u0631(\u062d\u0664,{method:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(439),timeout:15000,headers:{'X-API-key':\u062c\u062c}});const \u0639\u0634=\u0622\u0623\u0623\u0628.body;if(\u0622\u0623\u0623\u0628.statusCode===401)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(272));if(!\u0639\u0634||typeof \u0639\u0634!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(204)){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(363)+\u0622\u0623\u0623\u0628.statusCode+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(398));}if(\u0639\u0634.ok===false||\u0639\u0634.error&&!Array.isArray(\u0639\u0634.items)){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(195)+(\u0639\u0634.error||\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(330)));}const \u062e\u0627\u064a\u0644=\u064a\u0646(\u0639\u0634);if(!\u062e\u0627\u064a\u0644)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(388));return \u062e\u0627\u064a\u0644;if(!![]===![]){var \u0637\u0634\u062c\u0667=35590;var \u062d\u0647\u0637\u0645=75867;\u062d\u0647\u0637\u0645+743;var \u0622\u0669\u0631\u0623=97623;\u0622\u0669\u0631\u0623+834;}}}];const \u0625\u0638=new Map();const \u0623\u0637\u062f\u0630=new Map();const \u063a\u062a=[];const \u0627\u0668=\u0645\u0627=>new Promise(\u0647\u0647\u0628\u0631=>setTimeout(\u0647\u0647\u0628\u0631,\u0645\u0627));const \u0623\u0630=async()=>{const \u062b\u0634\u0639=Date.now()+\u0625\u0631\u0635\u0669;for(;;){const \u062d\u0641\u0638\u0635=Date.now();while(\u063a\u062a.length>0&&\u062d\u0641\u0638\u0635-\u063a\u062a[0]>=\u063a\u0646){\u063a\u062a.shift();}if(\u063a\u062a.length<\u0623){\u063a\u062a.push(\u062d\u0641\u0638\u0635);return;if(!![]===![]){var \u0635\u062f=81061;\u0635\u062f+633;var \u0639\u0642\u0647=49383;\u0639\u0642\u0647+806;}}const \u0622\u064a=\u063a\u0646-(\u062d\u0641\u0638\u0635-\u063a\u062a[0])+10;if(Date.now()+\u0622\u064a>\u062b\u0634\u0639){throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(287)+\u0623+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(394)+\u063a\u0646/1000+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(239));}if(!![]){\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(276),\u0622\u064a,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(396));await \u0627\u0668(\u0622\u064a);if(!![]===![]){var \u062f\u0648=99977;\u062f\u0648+12;var \u0625\u0630\u0647=5266;\u0625\u0630\u0647+679;var \u0647\u0669=69730;}}if(!![]===![]){var \u0646\u0630\u0662=26868;\u0646\u0630\u0662+5;var \u0645\u062f\u0661\u0622=48519;\u0645\u062f\u0661\u0622+94;var \u062a\u0638\u0661=64002;var \u0631\u062d=48742;\u0631\u062d+631;var \u062f\u062a=23657;\u062f\u062a+401;}}if(!![]===![]){var \u0622\u0632\u0668=68737;var \u0628\u0642\u0630=55052;\u0628\u0642\u0630+730;if(!![]===![]){var \u062e\u0643=60638;var \u0622\u062e\u063a=77939;\u0622\u062e\u063a+738;var \u0636\u0669\u0623=42128;\u0636\u0669\u0623+806;var \u063a\u0667\u0648\u0661=12306;}}};const \u0638\u0623\u063a\u0627=()=>{const \u0634\u062c\u0631=Date.now();for(const [\u0632\u0669\u0668\u062b,\u063a\u064a]of \u0625\u0638){if(\u063a\u064a.expire<=\u0634\u062c\u0631)\u0625\u0638.delete(\u0632\u0669\u0668\u062b);}while(\u0625\u0638.size>\u062c){const \u062f\u0666\u0665\u0648=\u0625\u0638.keys().next();if(\u062f\u0666\u0665\u0648.done)break;\u0625\u0638.delete(\u062f\u0666\u0665\u0648.value);if(!![]===![]){var \u062a\u0631\u0664=57910;\u062a\u0631\u0664+165;var \u0641\u063a\u0633\u0634=65411;\u0641\u063a\u0633\u0634+276;var \u0635\u062f\u0630=46695;\u0635\u062f\u0630+101;var \u062b\u0631=1686;\u062b\u0631+952;if(!![]===![]){var \u0639\u0625\u0667=86916;var \u062b\u0636=24028;\u062b\u0636+367;}}}};const \u0647\u0627=async(\u0639\u062e\u0634,\u062b\u0669\u0645\u062a)=>{const \u0646\u0668=Date.now();const \u0625\u0667=\u0625\u0638.get(\u0639\u062e\u0634);if(\u0625\u0667){if(\u0625\u0667.expire>\u0646\u0668){\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(266),\u0639\u062e\u0634,\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(213),Math.round((\u0625\u0667.expire-\u0646\u0668)/1000)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(221));return \u0625\u0667.url;if(!![]===![]){var \u0636\u0638\u0631\u062c=28793;\u0636\u0638\u0631\u062c+349;var \u063a\u0661=98989;\u063a\u0661+568;var \u0644\u0665\u0668\u0635=31176;\u0644\u0665\u0668\u0635+858;if(!![]===![]){var \u0623\u064a\u0642\u0647=3687;\u0623\u064a\u0642\u0647+184;var \u0633\u0632\u062e\u0625=269;var \u0628\u0646\u0635=9611;\u0628\u0646\u0635+504;var \u0646\u062d\u0669\u0638=8367;\u0646\u062d\u0669\u0638+925;}}}\u0625\u0638.delete(\u0639\u062e\u0634);if(!![]===![]){var \u0634\u0644\u0667=15661;\u0634\u0644\u0667+999;var \u0648\u0639\u062a\u0662=1858;var \u062b\u063a=39725;\u062b\u063a+38;var \u0635\u062b\u0662=37884;if(!![]===![]){var \u0633\u0638=63334;\u0633\u0638+430;var \u0628\u0631=82850;\u0628\u0631+836;}}}const \u0645\u0645\u0623\u0646=\u0623\u0637\u062f\u0630.get(\u0639\u062e\u0634);if(\u0645\u0645\u0623\u0646){\u0637\u062a(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(354),\u0639\u062e\u0634);return \u0645\u0645\u0623\u0646;if(!![]===![]){var \u0637\u064a=34501;var \u0622\u0643\u0628\u0622=4024;}}const \u0625\u062e=((async()=>{await \u0623\u0630();const \u0647\u0625\u0667\u0639=await \u062b\u0669\u0645\u062a();\u0625\u0638.set(\u0639\u062e\u0634,{url:\u0647\u0625\u0667\u0639,expire:Date.now()+\u0627\u0635\u0648});if(\u0625\u0638.size>\u062c)\u0638\u0623\u063a\u0627();return \u0647\u0625\u0667\u0639;if(!![]===![]){var \u0643\u062a\u0668=21312;var \u0646\u0622\u0648\u0633=75084;\u0646\u0622\u0648\u0633+803;var \u0623\u0661\u0632=69837;\u0623\u0661\u0632+935;}})());\u0623\u0637\u062f\u0630.set(\u0639\u062e\u0634,\u0625\u062e);try{return await \u0625\u062e;}finally{\u0623\u0637\u062f\u0630.delete(\u0639\u062e\u0634);}if(!![]===![]){var \u0647\u062d=8011;\u0647\u062d+502;var \u062c\u0642=1080;\u062c\u0642+78;var \u0638\u0662\u0635=85549;\u0638\u0662\u0635+119;var \u0633\u0623\u062b\u0667=40662;var \u0648\u0635=4766;if(!![]===![]){var \u062f\u0662\u0641\u0664=52599;\u062f\u0662\u0641\u0664+251;var \u0623\u062e=92596;var \u0630\u0647\u0641=77070;\u0630\u0647\u0641+909;var \u062f\u0641\u063a=22149;}}};const \u0635=async(\u0625\u0668,\u0634\u062c,\u0633\u0667\u0639)=>{const \u0627\u0639\u062a\u0633=\u0625\u0668===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(410)?\u0634\u062c?.hash||\u0634\u062c?.songmid||\u0634\u062c?.id:\u0625\u0668===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(355)?\u0634\u062c?.rid||\u0634\u062c?.songmid||\u0634\u062c?.hash||\u0634\u062c?.id:\u0634\u062c?.songmid||\u0634\u062c?.hash||\u0634\u062c?.id;if(!\u0627\u0639\u062a\u0633)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(432));let \u062d\u0645\u0639={tx:\u0644\u0639,wy:\u0631,kw:\u0627\u062b\u0638,kg:\u0641,mg:\u0635\u0623\u0628,qs:\u0642\u0661\u0667,sd:\u0642\u0661\u0667,joox:\u0622\u0631}[\u0625\u0668];if(!\u062d\u0645\u0639)throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(450)+\u0625\u0668);if(\u0625\u0668===\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(355)&&![\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(291),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(493),\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(326)].includes(\u0633\u0667\u0639)){\u062d\u0645\u0639=\u062d\u0645\u0639.filter(\u062d\u062c=>\u062d\u062c.name!==\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(429));}const \u064a\u0660\u0644=\u0625\u0668+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(417)+\u0627\u0639\u062a\u0633+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(417)+\u0633\u0667\u0639;const \u0631\u0628=await \u0647\u0627(\u064a\u0660\u0644,async()=>{const \u0643\u062b\u0648\u0645=[];for(const \u0636\u062b\u0643 of \u062d\u0645\u0639){try{console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(366)+\u0625\u0668+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(491)+\u0636\u062b\u0643.name+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(364)+\u0627\u0639\u062a\u0633+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(390)+\u0633\u0667\u0639);const \u0639\u0631\u0665\u0664=await \u0636\u062b\u0643.fetch(\u0627\u0639\u062a\u0633,\u0633\u0667\u0639,\u0634\u062c);if(\u0639\u0631\u0665\u0664){console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(366)+\u0625\u0668+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(407)+\u0636\u062b\u0643.name+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(301));return \u0639\u0631\u0665\u0664;if(!![]===![]){var \u0623\u062b\u0664\u0663=7766;\u0623\u062b\u0664\u0663+590;var \u0632\u0668\u0623=92160;\u0632\u0668\u0623+789;var \u0648\u062a\u0639=47954;if(!![]===![]){var \u0630\u0623\u0628=4955;\u0630\u0623\u0628+835;var \u0625\u0662=66708;var \u063a\u0666\u0622\u0661=72405;\u063a\u0666\u0622\u0661+960;var \u0635\u0662\u0643\u0660=20075;\u0635\u0662\u0643\u0660+298;}}}if(!![]===![]){var \u062f\u0623=155;var \u062e\u0664\u0638\u0638=84883;var \u0632\u0633=94769;\u0632\u0633+406;var \u0635\u0643\u0633=48402;\u0635\u0643\u0633+562;var \u0631\u0623\u0642\u0630=61489;\u0631\u0623\u0642\u0630+901;if(!![]===![]){var \u0648\u0647=18908;\u0648\u0647+202;var \u0623\u0627=45819;\u0623\u0627+86;var \u062d\u0625\u0660\u0660=50833;var \u062e\u0643\u0647\u0630=4867;\u062e\u0643\u0647\u0630+88;}}}catch(\u0648\u063a){\u0643\u062b\u0648\u0645.push(\u0636\u062b\u0643.name+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(329)+\u0648\u063a.message);console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(366)+\u0625\u0668+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(407)+\u0636\u062b\u0643.name+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(508)+\u0648\u063a.message);if(!![]===![]){var \u0639\u0633\u0646\u0644=75068;\u0639\u0633\u0646\u0644+939;var \u0634\u0637\u0648=13667;\u0634\u0637\u0648+329;var \u0634\u062c\u0634=41882;\u0634\u062c\u0634+514;var \u0623\u062f\u0630=79366;var \u0645\u0622\u0644=35901;\u0645\u0622\u0644+446;}}}throw new Error(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(371)+\u062d\u0645\u0639.length+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(257)+\u0643\u062b\u0648\u0645.join(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(419)));if(!![]===![]){var \u0636\u0632=30386;\u0636\u0632+737;var \u062a\u062d\u0668\u0668=46442;var \u0622\u0643=77102;\u0622\u0643+216;var \u0622\u0634=73647;\u0622\u0634+617;var \u062c\u062d\u062b\u0632=42194;\u062c\u062d\u062b\u0632+326;if(!![]===![]){var \u0635\u0633\u0639=73358;\u0635\u0633\u0639+868;var \u0625\u0633\u0633\u0647=76893;var \u0644\u0668\u0625=70596;\u0644\u0668\u0625+365;}}});return \u0631\u0628;if(!![]===![]){var \u0648\u0632=93568;\u0648\u0632+977;var \u062c\u0633\u0637\u0643=65340;if(!![]===![]){var \u0648\u0635\u0641\u0669=14980;\u0648\u0635\u0641\u0669+755;var \u0635\u0664=19719;\u0635\u0664+795;var \u0636\u0644=81813;}}};\u0645\u0647(\u0631\u0631\u0667.request,({action:\u0628\u0662,source:\u0634\u0631\u0637,info:\u0634\u0631\u0665})=>{switch(\u0628\u0662){case \u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(456):return \u0635(\u0634\u0631\u0637,\u0634\u0631\u0665.musicInfo,\u0634\u0631\u0665.type).then(\u0642\u0667\u062f\u0637=>Promise.resolve(\u0642\u0667\u062f\u0637)).catch(\u0647\u0645\u0642=>Promise.reject(\u0647\u0645\u0642));default:return Promise.reject(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(210)+\u0628\u0662);}});const \u0631\u0622\u0662={};\u0633.forEach(\u0637\u0669=>{const \u0627\u0643\u0623\u0668={tx:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(497),wy:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(500),kw:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(472),kg:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(303),mg:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(249),qs:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(242),sd:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(242),joox:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(499)};\u0631\u0622\u0662[\u0637\u0669]={name:\u0627\u0643\u0623\u0668[\u0637\u0669]||\u0637\u0669,type:\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(300),actions:[\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(456)],qualitys:\u0631\u0660[\u0637\u0669]};if(!![]===![]){var \u0637\u0664=35462;\u0637\u0664+703;var \u0625\u062b\u0634\u0634=96998;\u0625\u062b\u0634\u0634+29;var \u0627\u0623\u062a\u0630=97415;var \u0646\u062a\u0625=87879;\u0646\u062a\u0625+460;var \u0638\u062a\u062e=87790;\u0638\u062a\u062e+460;if(!![]===![]){var \u0634\u0648=50744;var \u062d\u0639=37036;\u062d\u0639+991;}}});\u062b\u0642\u0648(\u0631\u0631\u0667.inited,{status:true,openDevTools:false,sources:\u0631\u0622\u0662});console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(482));console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(368)+\u0644\u0639.length+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(397)+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(339)+(\u0632?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(373):\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(498)));console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(346)+\u0631.length+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(339)+(\u0633\u0642\u0634\u0622?\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(373):\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(498)));console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(401)+\u0627\u062b\u0638.length+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(220));console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(480)+\u0641.length);console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(426)+\u0635\u0623\u0628.length+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(235));console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(243)+\u0642\u0661\u0667.length+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(490));console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(453)+\u0622\u0631.length);console.log(\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(399)+\u0627\u0635\u0648/60000+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(226)+\u0623+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(485)+\u063a\u0646/1000+\u0645\u062d\u0631\u0643\u0627\u0644\u062a\u0634\u063a\u064a\u0644(454));";
var molanState = { handler: null, tried: false, error: '', sources: [] };
var molanLegacyState235 = { handler: null, tried: false, error: '', sources: [] };

function molanPlatform(song) {
  var src = String((song && (song.source || song.platform)) || '').toLowerCase();
  var mid = String((song && (song.songmid || song.id)) || '');
  if (!src) {
    if (/^kg_/i.test(mid)) src = 'kugou';
    else if (/^ne_/i.test(mid)) src = 'netease';
    else if (/^kw_/i.test(mid)) src = 'kuwo';
    else if (/^mg_/i.test(mid)) src = 'migu';
    else src = 'qq';
  }
  return MOLAN_SRC_MAP[src] || '';
}

function molanMusicInfo(song, p) {
  var info = {
    name: String(song.name || song.title || ''),
    singer: String(song.singer || song.artist || ''),
    albumName: String(song.album || song.albumname || ''),
    interval: Number(song.interval) || 0
  };
  var id = '';
  var mid = String(song.songmid || song.id || '');
  if (p === 'tx') {
    id = safeSongMid(mid) || safeSongMid(song.hash);
    info.strMediaMid = String(song.media_mid || song.strMediaMid || song.mediaMid || '');
    info.albumMid = String(song.albummid || song.albumMid || '');
  } else if (p === 'kg') {
    id = safeKgHash(song.hash || song.kgHash || mid);
    if (!/^[0-9A-F]{32}$/.test(id)) id = '';
    info.albumId = String(song.albumId || song.albumid || song.kgAlbumId || '');
    info._types = { '320k': { hash: String(song.hqHash || song.hash320 || '') }, flac: { hash: String(song.sqHash || song.hashflac || '') }, hires: { hash: String(song.hrHash || song.hashhigh || '') } };
  } else if (p === 'wy') {
    id = String(song.neteaseId || mid.replace(/^ne_/i, '')).replace(/\D/g, '');
  } else if (p === 'kw') {
    id = String(song.rid || mid.replace(/^kw_/i, '')).replace(/^MUSIC_/i, '').replace(/\D/g, '');
  } else if (p === 'mg') {
    id = String(song.miguSongId || mid.replace(/^mg_/i, '') || song.contentId || song.copyrightId || '').replace(/[^0-9A-Za-z]/g, '');
    info.copyrightId = String(song.copyrightId || '');
    info.contentId = String(song.contentId || '');
    info.songId = String(song.miguSongId || '');
  }
  if (!id) return null;
  info.songmid = id; info.hash = id; info.id = id;
  return info;
}

function molanLadder(p, quality) {
  quality = String(quality || 'HQ').toUpperCase();
  if (quality === 'ZQ') {
    if (p === 'kw') return ['flac', '320k']; /* 酷我母带流（175.27.166.236:8928）实测不稳定，默认不用 */
    if (p === 'kg') return ['hires', 'flac', '320k'];
    if (p === 'mg') return ['flac', '320k'];
    return ['flac24bit', 'flac', '320k'];
  }
  if (quality === 'SQ') return ['flac', '320k'];
  return ['320k', '128k'];
}

function molanUrlFormat(url) {
  var path = String(url || '').split(/[?#]/)[0].toLowerCase();
  var m = path.match(/\.(flac|mp3|m4a|aac|ogg|wav|ape|mflac|mgg)$/);
  return m ? m[1] : '';
}

function molanParseForm(text) {
  var out = {};
  String(text || '').split('&').forEach(function (pair) {
    if (!pair) return;
    var i = pair.indexOf('=');
    var k = i >= 0 ? pair.slice(0, i) : pair;
    var v = i >= 0 ? pair.slice(i + 1) : '';
    try { out[decodeURIComponent(k.replace(/\+/g, ' '))] = decodeURIComponent(v.replace(/\+/g, ' ')); } catch (e) { out[k] = v; }
  });
  return out;
}

/* LX request(url, options, callback) → 宿主同步 req()；回调在 Promise 执行器内同步完成。 */
function molanRequest(url, options, callback) {
  options = options || {};
  var method = String(options.method || 'GET').toUpperCase();
  var headers = {};
  Object.keys(options.headers || {}).forEach(function (k) { headers[k] = options.headers[k]; });
  var ct = '';
  Object.keys(headers).forEach(function (k) { if (k.toLowerCase() === 'content-type') ct = String(headers[k]).toLowerCase(); });
  var reqOpts = {
    method: method.toLowerCase(), headers: headers,
    timeout: Math.max(3000, Math.min(15000, Number(options.timeout) || 10000)),
    redirect: 1, buffer: 0
  };
  var body = options.form || options.formData || options.body;
  if (method !== 'GET' && method !== 'HEAD' && body != null) {
    if (options.form || options.formData) { reqOpts.postType = 'form'; reqOpts.data = body; }
    else if (typeof body === 'object') { reqOpts.postType = /form/.test(ct) ? 'form' : 'json'; reqOpts.data = body; }
    else if (/json/.test(ct)) {
      try { reqOpts.data = JSON.parse(body); reqOpts.postType = 'json'; } catch (e) { reqOpts.data = String(body); reqOpts.postType = 'text'; }
    } else if (/x-www-form-urlencoded/.test(ct)) { reqOpts.data = molanParseForm(body); reqOpts.postType = 'form'; }
    else { reqOpts.data = String(body); reqOpts.postType = 'text'; }
  }
  var err = null, resp = null;
  try {
    if (typeof req !== 'function') throw new Error('req unavailable');
    var r = req(String(url), reqOpts);
    var content = r && r.content;
    if (content == null) content = '';
    if (typeof content !== 'string') { try { content = JSON.stringify(content); } catch (e1) { content = String(content); } }
    var parsed = content;
    var t = content.trim();
    if (t && (t.charAt(0) === '{' || t.charAt(0) === '[')) { try { parsed = JSON.parse(t); } catch (e2) {} }
    resp = { statusCode: Number(r && r.code) || (content ? 200 : 0), statusMessage: 'OK', headers: (r && r.headers) || {}, body: parsed, raw: content };
  } catch (e) {
    err = e instanceof Error ? e : new Error(String(e));
  }
  try {
    if (err) callback(err, null, null);
    else callback(null, resp, resp.body);
  } catch (e3) {}
  return function () {};
}

function molanEngine(platform) {
  var modern=!platform || platform==='tx' || platform==='kg';
  var engineState=modern ? molanState : molanLegacyState235;
  var engineSource=modern ? MOLAN_LX_SOURCE : MOLAN_LEGACY_SOURCE235;
  var engineVersion=modern ? MOLAN_VERSION : '2.3.5';
  if (engineState.handler) return engineState.handler;
  if (engineState.tried) return null;
  engineState.tried = true;
  try {
    var lxMock = {
      EVENT_NAMES: { request: 'request', inited: 'inited', updateAlert: 'updateAlert' },
      version: '2.0.0', env: 'mobile',
      currentScriptInfo: { name: '墨澜聚合音源', description: 'qq-local-molan spider bridge', version: engineVersion, author: '白姬9527', homepage: 'https://github.com/baiji6/molanyinyueyuan', rawScript: engineSource },
      utils: {
        crypto: {},
        buffer: { from: function (v) { return v; }, bufToString: function (v) { return String(v == null ? '' : v); } },
        zlib: {}
      },
      on: function (name, handler) { if (name === 'request' && typeof handler === 'function') engineState.handler = handler; return Promise.resolve(); },
      send: function (name, data) { if (name === 'inited' && data && data.sources) engineState.sources = Object.keys(data.sources); return Promise.resolve(); },
      request: molanRequest
    };
    var sandbox = { lx: lxMock, console: { log: function () {}, info: function () {}, warn: function () {}, error: function () {} } };
    var runner = new Function('sandbox',
      'var globalThis=sandbox;var lx=sandbox.lx;var console=sandbox.console;var process=void 0;var require=void 0;var module=void 0;var exports=void 0;' +
      'return (function(){\n' + engineSource + '\n}).call(sandbox);');
    runner(sandbox);
    if (!engineState.handler) engineState.error = '墨澜未注册 request 处理器';
  } catch (e) {
    engineState.error = '墨澜初始化失败: ' + String((e && e.message) || e).slice(0, 200);
    engineState.handler = null;
  }
  return engineState.handler;
}

/* 返回 Promise<{url, provider, requested, actual}|null>；FLAC 档返回 MP3 时继续下一档，最后才用降级结果。 */
function molanResolve(song, quality, stillCurrent) {
  var p = molanPlatform(song);
  var info = p ? molanMusicInfo(song, p) : null;
  var handler = info ? molanEngine(p) : null;
  if (!handler) return Promise.resolve(null);
  var ladder = molanLadder(p, quality);
  var best = null;
  function attempt(i, retried) {
    if (i >= ladder.length || !stillCurrent()) return Promise.resolve(best);
    retried = retried || 0;
    var type = ladder[i];
    return Promise.resolve().then(function () {
      return handler({ action: 'musicUrl', source: p, info: { type: type, musicInfo: info } });
    }).then(function (value) {
      var url = typeof value === 'string' ? value : extractUrl(value, 0);
      url = String(url || '').trim();
      if (!isHttp(url) || /C400|RS02|try[_-]?url|preview|tsmusic|onlyplay/i.test(url)) throw new Error('无可用地址');
      if (/\.(?:mflac|mgg)\d*(?:[?#]|$)/i.test(url)) {
        var unsupported=new Error('墨澜返回加密音频，继续尝试可直接播放的档位');
        unsupported.unsupportedMedia236=true;throw unsupported;
      }
      var fmt = molanUrlFormat(url);
      var got = { url: url, provider: '墨澜 · ' + MOLAN_NAME[p] + ' · ' + type, requested: quality, actual: fmt ? (fmt === 'mp3' ? type : fmt) : type };
      var wantFlac = String(quality).toUpperCase() !== 'HQ' && /^(flac|flac24bit|hires|master|atmos|atmos_plus)$/.test(type);
      if (wantFlac && fmt && fmt !== 'flac' && i < ladder.length - 1) {
        if (!best) best = got;
        return attempt(i + 1, 0);
      }
      return got;
    }).catch(function (error) {
      /* QQ 后端（baimusic）冷缓存时首个请求常见 502，同档最多重试两次。 */
      if (p === 'tx' && i === 0 && retried < 2 && !(error && error.unsupportedMedia236)) return attempt(i, retried + 1);
      return attempt(i + 1, 0);
    });
  }
  return attempt(0, 0).then(function (r) { return r; }, function () { return best; });
}
/* ==================== end v10.94-molan ==================== */



/* 0.2.4：玉宁熙 flac-only — api-v2.yuafeng.cn；仅 SQ/ZQ。
 * 映射：ZQ→臻品全景声(Q001) 再 SQ无损(F000)；SQ→SQ无损。
 * 绝不请求 HQ高品质（实测 C400）。拒绝空直链 / 非 flac / C400。 */
function yuningxiTypes(quality) {
  quality = String(quality || 'HQ').toUpperCase();
  if (quality === 'ZQ') return ['臻品全景声', 'SQ无损'];
  if (quality === 'SQ') return ['SQ无损'];
  return [];
}

function yuningxiFlacOk(url) {
  url = String(url || '').trim();
  if (!isHttp(url)) return false;
  if (/C400|RS02|try[_-]?url|preview/i.test(url)) return false;
  /* 海外偶发只回 CDN 根路径无文件名 */
  try {
    var path = url.split(/[?#]/)[0];
    var last = path.split('/').pop() || '';
    if (!last || last === '' || /^https?:$/i.test(last)) return false;
    if (/^https?:\/\/[^\/]+\/?$/i.test(url)) return false;
  } catch (e0) {}
  var pathOnly = String(url).split(/[?#]/)[0];
  if (/\.flac$/i.test(pathOnly)) return true;
  if (/\/(?:F000|Q001|AI00|D000)[0-9A-Za-z]/i.test(pathOnly)) return true;
  if (/(?:F000|Q001|AI00|D000)[0-9A-Za-z]+\.flac/i.test(url)) return true;
  return false;
}

function resolveYuningxiFlac(song, quality, stillCurrent) {
  var types = yuningxiTypes(quality);
  if (!types.length) return null; /* HQ/LQ：跳过，避免 C400 */
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  var i, data, raw, media;
  for (i = 0; i < types.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    try {
      data = requestJson(YNX_QQ_API + '?' + encodeQuery({
        type: types[i],
        mid: mid,
        apikey: YNX_APIKEY
      }), {
        headers: {
          'User-Agent': MOBILE_UA,
          'Accept': 'application/json'
        },
        timeoutMs: 9000
      });
      raw = '';
      if (data) {
        if (data.data && data.data.music) raw = data.data.music;
        else if (data.data && data.data.url) raw = data.data.url;
        else if (data.music) raw = data.music;
        else if (data.url) raw = data.url;
      }
      media = mediaUrl(raw);
      if (media && !yuningxiFlacOk(media)) media = '';
      /* code 0 正常；部分地区 code -6 仍可能带可用 music，靠 yuningxiFlacOk 过滤 */
      if (media) {
        return {
          url: media,
          provider: '玉宁熙flac',
          requested: types[i],
          actual: actualQuality(media, /全景|Q001|臻品/i.test(types[i]) ? 'zq' : 'flac')
        };
      }
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') throw e;
    }
  }
  return null;
}

/* 0.2.3：Baka Meting — 真 QQ CDN M800，无 key；302 Location 即播放地址，勿跟随下载整曲 */
function resolveBakaMeting(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  try {
    var packed = hostFetch('https://api.baka.plus/meting/?server=tencent&type=url&id=' + encodeURIComponent(mid), {
      headers: { 'User-Agent': MOBILE_UA, 'Accept': '*/*' },
      timeoutMs: 8000,
      redirect: 0
    });
    var media = mediaUrl(packed.finalUrl);
    if (!media || media.indexOf('api.baka.plus') >= 0) {
      var text = String(packed.raw || '').trim();
      if (isHttp(text)) media = mediaUrl(text);
    }
    if (media && /C400|RS02|try[_-]?url|preview/i.test(media)) media = '';
    if (media) return { url: media, provider: 'Baka Meting(M800)', requested: '320k', actual: actualQuality(media, '320k') };
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
  }
  return null;
}

/* 0.2.3：VKeys v1 song/link quality=8 — 真 QQ M800；勿用 v2 geturl（RS02 试听） */
function resolveVkeysQQ(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  try {
    var data = requestJson('https://api.vkeys.cn/music/tencent/song/link?' + encodeQuery({ mid: mid, quality: '8' }), {
      headers: { 'User-Agent': MOBILE_UA, 'Accept': 'application/json' },
      timeoutMs: 8000
    });
    var raw = '';
    if (data) {
      if (data.data && data.data.url) raw = data.data.url;
      else if (data.url) raw = data.url;
    }
    var media = mediaUrl(raw);
    if (media && /C400|RS02|try[_-]?url|preview/i.test(media)) media = '';
    if (media) return { url: media, provider: 'VKeys v1(M800)', requested: '320k', actual: actualQuality(media, '320k') };
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
  }
  return null;
}

/* 0.2.2：HYW 103.79 QQ M800（320k，真 QQ CDN）——仅作 QQ 链最后兜底 */
function resolveHywQQ(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  try {
    var data = requestJson(HYW_KG.base + '/api/music/url?' + encodeQuery({
      source: 'tx', platform: 'tx', songId: mid, quality: '320k', key: HYW_KG.key
    }), {
      headers: { 'User-Agent': 'lx-music-mobile/2.0.0', 'Accept': 'application/json', 'X-Card-Key': HYW_KG.key },
      timeoutMs: 8000
    });
    var media = mediaUrl(data && data.code === 200 ? (data.url || ((data.data || {}).url)) : '');
    if (media) return { url: media, provider: 'HYW公益QQ(M800)', requested: '320k', actual: actualQuality(media, '320k') };
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
  }
  return null;
}

/* 0.2.6：回避聚合 V0.0.1 移植 — 实际出地址的是 VKeys v1 song/link 高档 quality（guid=0 官方 CDN）
   ZQ: 14(AI00 臻品母带) → 11(RS01 Hi-Res，Range 探测) → 13(Q000 全景声) → 10(F000)；SQ: 10；HQ: 8(M800)；LQ: 4 → 8 */
function huibiQualities(quality) {
  quality = String(quality || 'HQ').toUpperCase();
  if (quality === 'ZQ') return ['14', '11', '13', '10'];
  if (quality === 'SQ') return ['10'];
  if (quality === 'LQ') return ['4', '8'];
  return ['8'];
}
function resolveHuibiQQ(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  var lossless = /^(SQ|ZQ)$/i.test(String(quality || ''));
  var qs = huibiQualities(quality), i, data, raw, media;
  for (i = 0; i < qs.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    try {
      data = requestJson('https://api.vkeys.cn/music/tencent/song/link?' + encodeQuery({ mid: mid, quality: qs[i] }), {
        headers: { 'User-Agent': MOBILE_UA, 'Accept': 'application/json' },
        timeoutMs: 8000
      });
      raw = (data && data.data && data.data.url) || (data && data.url) || '';
      media = mediaUrl(raw);
      if (media && /C400|RS02|try[_-]?url|preview/i.test(media)) media = '';
      if (media && lossless && !/\.flac(?:[?#]|$)/i.test(media)) media = '';
      if (media && /\/RS01/i.test(media) && !cgProbeOk(media)) media = '';
      if (media) return { url: media, provider: '回避聚合', requested: qs[i], actual: actualQuality(media, lossless ? (qs[i] === '10' ? 'flac' : 'zq') : (qs[i] === '4' ? '128k' : '320k')) };
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
    }
  }
  return null;
}

/* 0.2.6：stellarwave v3.2.0 移植 — 实际出地址的是其「HelloWorld QQ」后端 a.aa.cab（按歌名搜，校验 mid）
   LQ:0(M500) HQ:1(M800) SQ/ZQ:4(F000 flac)；限频 200ms，命中「频繁」重试一次 */
function resolveStellarQQ(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  var name = String(song.name || song.title || '').trim();
  if (!mid || !name) return null;
  var q = String(quality || 'HQ').toUpperCase();
  var lossless = (q === 'SQ' || q === 'ZQ');
  var type = lossless ? '4' : (q === 'LQ' ? '0' : '1');
  var singer = String(song.singer || song.artist || '').split(/[\/&、,，]/)[0].trim();
  var kws = singer ? [name + ' ' + singer, name] : [name];
  for (var k = 0; k < kws.length; k++) {
    for (var t = 0; t < 2; t++) {
      if (!stillCurrent()) throw new StaleSession('播放队列已切换');
      try {
        var data = requestJson('https://a.aa.cab/qq.music?msg=' + encodeURIComponent(kws[k]) + '&n=1&type=' + type, {
          headers: { 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36', 'Accept': 'application/json' },
          timeoutMs: 8000
        });
        if (data && data.code === 1 && t === 0) continue;
        var d = (data && data.data) || {};
        if (d.mid && String(d.mid) !== String(mid)) break; /* 搜到的不是这首 */
        var media = mediaUrl(d.music || d.url || '');
        if (media && /C400|RS02|try[_-]?url|preview/i.test(media)) media = '';
        if (media && lossless && !/\.flac(?:[?#]|$)/i.test(media)) media = '';
        if (media) return { url: media, provider: 'stellarwave', requested: type, actual: actualQuality(media, lossless ? 'flac' : (type === '0' ? '128k' : '320k')) };
        break;
      } catch (e) {
        if (e && e.name === 'StaleSession') throw e;
        break;
      }
    }
  }
  return null;
}

/* 0.2.7：Tang 开放接口（tang.api.s01s.cn，musicdl 移植，免 key）：一次请求同时给 sq(F000 flac)/pq(Q000 全景声)/hq(M800)/standard
   ZQ: pq(Q000) → sq(F000)；SQ: sq；HQ: hq；LQ: standard → hq。无损档只收 .flac */
function resolveTangQQ(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  var q = String(quality || 'HQ').toUpperCase();
  var lossless = (q === 'SQ' || q === 'ZQ');
  if (!lossless) return null; /* 用户网络实测 hq 字段是 C600 m4a、单次 5.8~7s，HQ/LQ 交给 stellarwave(M800) */
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  var keys = q === 'ZQ' ? ['song_play_url_pq', 'song_play_url_sq'] : (q === 'SQ' ? ['song_play_url_sq'] : (q === 'LQ' ? ['song_play_url_standard', 'song_play_url_hq'] : ['song_play_url_hq']));
  try {
    var data = requestJson(TANG_API + '?' + encodeQuery({ mid: mid }), {
      headers: { 'User-Agent': DESKTOP_UA, 'Accept': 'application/json, text/plain, */*' },
      timeoutMs: 10000
    });
    var row = data;
    for (var n = 0; n < 2 && row && !row.song_play_url_sq && !row.song_play_url_hq && row.data && typeof row.data === 'object'; n++) row = Array.isArray(row.data) ? row.data[0] : row.data;
    if (!row) return null;
    var rmid = String(row.song_mid || row.mid || '').trim();
    if (rmid && rmid !== mid) return null;
    for (var i = 0; i < keys.length; i++) {
      var media = mediaUrl(row[keys[i]] || '');
      if (media && /C400|RS02|try[_-]?url|preview/i.test(media)) media = '';
      if (media && lossless && !/\.flac(?:[?#]|$)/i.test(media)) media = '';
      if (media) return { url: media, provider: 'Tang', requested: keys[i].replace('song_play_url_', ''), actual: actualQuality(media, lossless ? (keys[i] === 'song_play_url_pq' ? 'zq' : 'flac') : (keys[i] === 'song_play_url_standard' ? '128k' : '320k')) };
    }
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
  }
  return null;
}

/* 0.2.7：lzmhhh QQ（music.lzmhhh.com，仅 M800 320k，无无损）——HQ/LQ 备用 */
function resolveLzmhhhQQ(song, quality, stillCurrent) {
  var mid = safeSongMid(song.songmid || song.id || song.hash || song.mid);
  if (!mid) return null;
  if (/^(SQ|ZQ)$/i.test(String(quality || ''))) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  try {
    var data = requestJson('https://music.lzmhhh.com/api/music/url', {
      headers: { 'User-Agent': DESKTOP_UA, 'Referer': 'https://music.lzmhhh.com/', 'Origin': 'https://music.lzmhhh.com', 'Accept': 'application/json,text/plain,*/*' },
      form: { id: mid, type: 'qq' }, timeoutMs: 8000
    });
    var raw = data && data.data;
    var media = mediaUrl(typeof raw === 'string' ? raw : extractUrl(raw || data));
    if (media && /C400|RS02|try[_-]?url|preview/i.test(media)) media = '';
    if (media) return { url: media, provider: 'lzmhhh', requested: '320k', actual: actualQuality(media, '320k') };
  } catch (e) {
    if (e && e.name === 'StaleSession') throw e;
  }
  return null;
}

// 洛雪音源12（lx-animemusic，惜缘惜梦 / 次惜科技）播放地址接口。
var ANIME_MUSIC_URL = 'https://animemusic.bzxhkj.com/v1/index.php/music/url?key=';
var ANIME_MUSIC_NAME = '洛雪音源12';
var ANIME_MUSIC_TIMEOUT = 5;

function animeMusicRequest(platform, id, quality) {
  var idPattern = { tx: /^[a-z0-9]{10,20}$/i, wy: /^\d{1,20}$/, kg: /^[a-f0-9]{32}$/i };
  var musicId = String(id || '').trim();
  var tier = String(quality || 'HQ').toUpperCase();
  if (!/^(tx|wy|kg)$/.test(platform) || !idPattern[platform].test(musicId)) return null;
  if (!/^(LQ|HQ|SQ|ZQ)$/.test(tier)) return null;
  return { source: platform, musicId: musicId, quality: { LQ: '128k', HQ: '320k', SQ: 'flac', ZQ: 'flac24bit' }[tier] };
}

function animeMusicHeaders() {
  return { 'Content-Type': 'application/json', 'User-Agent': 'lx-music-mobile/2.0.0' };
}

function animeMusicResult(response, request) {
  if (!response || Number(response.code) !== 200 || typeof response.url !== 'string') return null;
  var url = response.url.trim();
  if (!/^https?:\/\/[^/\s]+\//i.test(url) || /(?:\/(?:C400|RS02)|try[_-]?url|preview|tsmusic|onlyplay|\/song\/media\/outer\/url)/i.test(url)) return null;
  var extension = url.split(/[?#]/)[0].match(/\.(flac|mp3)$/i);
  var format = extension ? extension[1].toLowerCase() : '';
  // 网关有时会降级。格式按返回链接判断，高档请求只采用 FLAC。
  if (format !== (request.quality.indexOf('flac') === 0 ? 'flac' : 'mp3')) return null;
  return { url: url, src: ANIME_MUSIC_NAME, provider: ANIME_MUSIC_NAME, requested: request.quality, actual: format, format: format, temporary: true };
}

function animeMusicNative(platform, id, quality, stillCurrent) {
  var request = animeMusicRequest(platform, id, quality);
  if (!request) return null;
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  var response;
  try {
    response = requestJson(ANIME_MUSIC_URL, {
      headers: animeMusicHeaders(), payload: request, timeoutMs: ANIME_MUSIC_TIMEOUT * 1000
    });
  } catch (e) {
    return null;
  }
  if (!stillCurrent()) throw new StaleSession('播放队列已切换');
  return animeMusicResult(response, request);
}

function resolveSources(song, quality, stillCurrent) {
  var plat = molanPlatform(song);
  var radioProgram = plat === 'wy' && (song.dj === true || String(song.dj) === '1' || song.isDjProgram);
  if (/^(tx|wy|kg)$/.test(plat) && !radioProgram) {
    var info = molanMusicInfo(song, plat);
    var anime = info && animeMusicNative(plat, info.hash, quality, stillCurrent);
    if (anime) return anime;
  }
  if (songPlatform(song) === 'kg') {
    return resolveKugouChain(song, quality, stillCurrent);
  }
  var chain = (plat === 'wy' || plat === 'kw' || plat === 'mg') ? [resolveKuwoMatch] : [resolveTangQQ, resolveStellarQQ, resolveWebQQ, resolveKuwoMatch, resolveHuibiQQ, resolveLzmhhhQQ, resolveCenguigui, resolveChangqing, resolveYuningxiFlac, resolveBakaMeting, resolveVkeysQQ, resolveHywQQ];
  var errors = [];
  for (var i = 0; i < chain.length; i++) {
    if (!stillCurrent()) throw new StaleSession('播放队列已切换');
    try {
      var result = chain[i](song, quality, stillCurrent);
      if (result && isHttp(result.url)) return result;
    } catch (e) {
      if (e && e.name === 'StaleSession') throw e;
      if (e && e.name === 'TransientResolveError') errors.push(String(e.message || e));
    }
  }
  if (errors.length) throw new TransientResolveError(errors[errors.length - 1]);
  throw new ResolveUnavailable(songPlatform(song) === 'qq' && molanPlatform(song) === 'tx' ? '没有找到可用QQ音源' : '没有找到可用音源');
}

function ResolveJob(scope, generation, key) {
  this.scope = scope;
  this.generation = generation;
  this.key = key;
  this.attempts = 0;
  this.nextRetry = 0;
  this.result = null;
  this.error = '';
  this.permanent = false;
  this.running = false;
}

function QqResolverService() {
  this.MAX_TRACKS = 1000;
  this.CACHE_SECONDS = 20 * 60;
  this.MAX_BURST_ATTEMPTS = 3;
  this.scope = '';
  this.generation = 0;
  this.tracks = {};
  this.jobs = {};
  this.cache = {};
  this.molan = true;
}

QqResolverService.prototype.activate = function (payload) {
  var scope = String((payload && payload.scope) || '').slice(0, 160);
  var generation = parseInt((payload && payload.generation) || 0, 10) || 0;
  var tracks = (payload && payload.tracks) || [];
  if (!scope || generation <= 0) throw new Error('缺少有效播放会话');
  if (!Array.isArray(tracks) || !tracks.length || tracks.length > this.MAX_TRACKS) {
    throw new Error('播放队列数量无效');
  }
  var clean = {};
  var validCount = 0;
  for (var i = 0; i < tracks.length; i++) {
    var item = tracks[i];
    if (!item || typeof item !== 'object') throw new Error('播放队列包含无效歌曲');
    var songmid = safeTrackId(item.songmid || item.id || item.hash || item.mid || item.track_id);
    if (!songmid) throw new Error('播放队列包含无效歌曲标识');
    validCount += 1;
    var copy = {};
    Object.keys(item).forEach(function (k) { copy[k] = item[k]; });
    copy.songmid = songmid;
    copy.id = songmid;
    var src = String(item.source || copy.source || '').toLowerCase();
    if (!src && /^kg_/i.test(songmid)) src = 'kugou';
    copy.source = src || 'qq';
    if (!item.source && /^ne_/i.test(songmid)) copy.source = 'netease';
    if (!item.source && /^kw_/i.test(songmid)) copy.source = 'kuwo';
    if (!item.source && /^mg_/i.test(songmid)) copy.source = 'migu';
    if (copy.source === 'kugou' || copy.source === 'kg' || /^kg_/i.test(songmid)) {
      copy.source = 'kugou';
      copy.hash = safeKgHash(item.hash || item.kgHash || songmid) || songmid;
    } else {
      copy.hash = songmid;
    }
    clean[songmid] = copy;
  }
  if (!Object.keys(clean).length) throw new Error('播放队列没有有效歌曲');
  this.scope = scope;
  this.generation = generation;
  this.tracks = clean;
  this.molan = !(payload && (payload.molan === 0 || payload.molan === '0' || payload.molan === false));
  var self = this;
  Object.keys(this.jobs).forEach(function (key) {
    var job = self.jobs[key];
    if (job.scope !== scope || job.generation !== generation) {
      job.permanent = true;
      job.error = '播放队列已切换';
    }
  });
  var kept = {};
  Object.keys(this.jobs).forEach(function (key) {
    var job = self.jobs[key];
    if (job.scope === scope && job.generation === generation) kept[key] = job;
  });
  this.jobs = kept;
  return {
    ok: true, scope: scope, generation: generation,
    tracks: validCount, unique_tracks: Object.keys(clean).length, prefetch: 1,
    molan: this.molan ? 1 : 0
  };
};

QqResolverService.prototype._current = function (scope, generation) {
  return this.scope === scope && this.generation === generation;
};

QqResolverService.prototype.resolve = function (payload) {
  var scope = String((payload && payload.request_scope) || '');
  var generation = parseInt((payload && payload.request_generation) || 0, 10) || 0;
  var songmid = safeTrackId((payload && (payload.songmid || payload.id || payload.hash || payload.track_id || payload.mid)) || '');
  var quality = String((payload && payload.quality) || 'HQ').toUpperCase();
  if (['HQ', 'SQ', 'ZQ'].indexOf(quality) < 0) quality = 'HQ';
  if (scope !== this.scope || generation !== this.generation) {
    return { ready: false, prepare_error: '播放队列已切换' };
  }
  var song = this.tracks[songmid];
  if (!song) return { ready: false, prepare_error: '歌曲不在当前播放队列' };
  song = JSON.parse(JSON.stringify(song));
  var key = songmid + '|' + quality + '|' + molanPlatform(song) + '|' + (this.molan ? 'molan236' : 'legacy');
  var cached = this.cache[key];
  var now = nowSec();
  if (cached && cached.expires_at > now + 30) {
    var hit = {};
    Object.keys(cached).forEach(function (k) { hit[k] = cached[k]; });
    hit.ready = true;
    hit.cache = true;
    return hit;
  }
  var job = this.jobs[key];
  if (!job) {
    job = new ResolveJob(scope, generation, key);
    this.jobs[key] = job;
  }
  if (job.result && Number(job.result.expires_at) <= now + 30) {
    delete this.cache[key];
    job=new ResolveJob(scope,generation,key);this.jobs[key]=job;
  }
  if (job.result) {
    var done = {};
    Object.keys(job.result).forEach(function (k) { done[k] = job.result[k]; });
    done.ready = true;
    return done;
  }
  if (job.permanent) {
    return { ready: false, prepare_error: job.error || '没有找到可用QQ音源' };
  }
  if (job.molanRunning && Date.now() - job.molanStartedAt > MOLAN_BUDGET_MS) {
    job.molanRunning = false;
    job.molanError = '墨澜超时';
    var selfW = this, songW = song, qualityW = quality;
    var legacyRunner = function () { selfW._runLegacy(job, songW, qualityW); };
    if (typeof setTimeout === 'function') setTimeout(legacyRunner, 0); else legacyRunner();
    return { ready: false, pending: true, attempt: job.attempts, retry_after_ms: 1000, note: '墨澜超时，改走原有解析链' };
  }
  if (!job.running && now >= job.nextRetry) {
    job.running = true;
    job.attempts += 1;
    this._schedule(job, song, quality);
  }
  return {
    ready: false,
    pending: true,
    attempt: job.attempts,
    retry_after_ms: Math.max(500, Math.floor(Math.max(0, job.nextRetry - now) * 1000))
  };
};

QqResolverService.prototype._schedule = function (job, song, quality) {
  var self = this;
  var runner = function () {
    try {
      self._run(job, song, quality);
    } catch (e) {
      job.running = false;
      job.permanent = true;
      job.error = '解析失败: ' + ((e && e.name) || 'Error');
    }
  };
  if (typeof setTimeout === 'function') setTimeout(runner, 0);
  else runner();
};

QqResolverService.prototype._run = function (job, song, quality) {
  var self = this;
  if (self.molan && !job.molanTried && molanPlatform(song)) {
    job.molanTried = true;
    job.molanRunning = true;
    job.molanStartedAt = Date.now();
    var still = function () { return self._current(job.scope, job.generation); };
    var onDone = function (res) {
      if (!job.molanRunning) return;
      job.molanRunning = false;
      if (res && isHttp(res.url) && still()) { self._finish(job, res); return; }
      job.molanError = molanState.error || '墨澜未返回地址';
      try { self._runLegacy(job, song, quality); } catch (e) { job.running = false; job.permanent = true; job.error = '解析失败: ' + ((e && e.name) || 'Error'); }
    };
    var started;
    try { started = molanResolve(song, quality, still); } catch (e0) { started = Promise.resolve(null); }
    Promise.resolve(started).then(onDone, function () { onDone(null); });
    return;
  }
  self._runLegacy(job, song, quality);
};

QqResolverService.prototype._finish = function (job, result) {
  if (!this._current(job.scope,job.generation)){job.running=false;return;}
  var expiresAt = Math.floor(nowSec()) + (/^墨澜/.test(result.provider || '') ? 5 * 60 : this.CACHE_SECONDS);
  if (result.temporary) expiresAt = Math.floor(nowSec()) + 2 * 60;
  var resolved = {
    stream_url: forceHttpsPlayUrl(result.url),
    expires_at: expiresAt,
    provider: result.provider || '',
    requested_quality: result.requested || '',
    actual_quality: result.actual || ''
  };
  job.result = resolved;
  job.running = false;
  this.cache[job.key] = JSON.parse(JSON.stringify(resolved));
};

QqResolverService.prototype._runLegacy = function (job, song, quality) {
  var self = this;
  try {
    var result = resolveSources(song, quality, function () {
      return self._current(job.scope, job.generation);
    });
    if (!self._current(job.scope, job.generation)) throw new StaleSession('播放队列已切换');
    self._finish(job, result);
  } catch (exc) {
    job.running = false;
    if (exc && exc.name === 'StaleSession') {
      job.permanent = true;
      job.error = String(exc.message || exc);
    } else if (exc && exc.name === 'ResolveUnavailable') {
      job.permanent = true;
      job.error = String(exc.message || exc);
    } else if (exc && exc.name === 'TransientResolveError') {
      job.error = '网络暂不可用: ' + String(exc.message || exc);
      if (job.attempts >= self.MAX_BURST_ATTEMPTS) {
        job.attempts = 0;
        job.nextRetry = nowSec() + 20;
      } else {
        job.nextRetry = nowSec() + Math.min(8, Math.pow(2, job.attempts));
      }
    } else {
      job.permanent = true;
      job.error = '解析失败: ' + ((exc && exc.name) || 'Error');
    }
  }
};

QqResolverService.prototype.health = function () {
  return {
    ok: true, local: true, service: SERVICE_NAME,
    version: BRIDGE_VERSION, scope: this.scope,
    generation: this.generation,
    tracks: Object.keys(this.tracks).length,
    jobs: Object.keys(this.jobs).length,
    prefetch: 1,
    molan: { enabled: this.molan ? 1 : 0, version: MOLAN_VERSION, upgradedPlatforms: ["tx", "kg"], legacyVersion: "2.3.5", ready: !!molanState.handler, error: molanState.error, sources: molanState.sources }
  };
};

function LocalRuntime() {
  this.token = randomTokenUrlSafe(32);
  this.session = randomHex(12);
  this.service = new QqResolverService();
}

LocalRuntime.prototype.descriptor = function () {
  var base = '';
  try {
    if (typeof getProxy === 'function') base = String(getProxy(true) || '');
  } catch (e) {}
  if (!base && typeof getPort === 'function') {
    try { base = 'http://127.0.0.1:' + getPort() + '/proxy?do=js'; } catch (e2) {}
  }
  if (!base) base = 'http://127.0.0.1/proxy?do=js';
  return {
    ok: true, local: true, service: SERVICE_NAME,
    base: base, token: this.token, session: this.session,
    bridgeVersion: BRIDGE_VERSION, prefetch: 1,
    apiMode: 'proxy-actions', runtime: 'quickjs'
  };
};

function ensureRuntime() {
  if (!runtime) runtime = new LocalRuntime();
  return runtime;
}

function jsonResponse(payload, status) {
  status = status || 200;
  var body = JSON.stringify(payload);
  return [status, 'application/json; charset=utf-8', body, {
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff'
  }, 0];
}

function mergeParamBag(target, key, value) {
  if (value == null) return;
  var k = String(key || '').toLowerCase();
  if (!k) return;
  if (k.indexOf('header.') === 0) k = k.slice(7);
  if (k.indexOf('headers.') === 0) k = k.slice(8);
  if (typeof value === 'object') {
    try { target[k] = JSON.stringify(value); } catch (e) { target[k] = String(value); }
    return;
  }
  target[k] = String(value);
}

function lowerParams(param) {
  var values = {};
  if (!param || typeof param !== 'object' || Array.isArray(param)) return values;
  Object.keys(param).forEach(function (key) {
    var val = param[key];
    var low = String(key).toLowerCase();
    if ((low === 'headers' || low === 'header') && val && typeof val === 'object' && !Array.isArray(val)) {
      Object.keys(val).forEach(function (hk) { mergeParamBag(values, hk, val[hk]); });
      return;
    }
    mergeParamBag(values, key, val);
  });
  return values;
}

function pickSecret(values, names) {
  for (var i = 0; i < names.length; i++) {
    var v = values[names[i]];
    if (v) return v;
  }
  return '';
}

function readJsonBody(values) {
  var candidates = [
    values.postdata, values.post_data, values.body, values.content,
    values.params, values.payload, values.data, values.json
  ];
  var i, raw, text, parsed;
  for (i = 0; i < candidates.length; i++) {
    raw = candidates[i];
    if (raw == null || raw === '') continue;
    if (typeof raw === 'object' && !Array.isArray(raw)) {
      if (raw.tracks || raw.id || raw.scope || raw.request_scope || raw.hash || raw.songmid || raw.quality) return raw;
      if (raw.params && typeof raw.params === 'object') return raw.params;
      if (raw.data && typeof raw.data === 'object') return raw.data;
      return raw;
    }
    text = String(raw).trim();
    if (!text || text === '[object Object]') continue;
    try {
      parsed = JSON.parse(text);
    } catch (e) {
      continue;
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) continue;
    if (typeof parsed.body === 'string' || typeof parsed.postdata === 'string' || typeof parsed.post_data === 'string') {
      try {
        return JSON.parse(parsed.body || parsed.postdata || parsed.post_data);
      } catch (e2) {}
    }
    if (parsed.params && typeof parsed.params === 'object' && !Array.isArray(parsed.params) &&
        (parsed.params.tracks || parsed.params.id || parsed.params.songmid || parsed.params.scope || parsed.params.request_scope)) {
      return parsed.params;
    }
    if (parsed.data && typeof parsed.data === 'object' && !Array.isArray(parsed.data) &&
        (parsed.data.tracks || parsed.data.id || parsed.data.songmid || parsed.data.scope || parsed.data.request_scope)) {
      return parsed.data;
    }
    return parsed;
  }
  if (values.scope || values.tracks || values.id || values.hash || values.songmid || values.request_scope) {
    var out = {};
    if (values.scope) out.scope = values.scope;
    if (values.generation !== undefined && values.generation !== '') {
      out.generation = Number(values.generation);
      if (isNaN(out.generation)) out.generation = values.generation;
    }
    if (values.quality) out.quality = values.quality;
    if (values.id) out.id = values.id;
    if (values.hash) out.hash = values.hash;
    if (values.songmid) out.songmid = values.songmid;
    if (values.mid) out.mid = values.mid;
    if (values.request_scope) out.request_scope = values.request_scope;
    if (values.request_generation !== undefined && values.request_generation !== '') {
      out.request_generation = Number(values.request_generation);
      if (isNaN(out.request_generation)) out.request_generation = values.request_generation;
    }
    if (values.tracks) {
      try {
        out.tracks = JSON.parse(values.tracks);
      } catch (e3) {
        throw new Error('请求体格式无效');
      }
    }
    return out;
  }
  return {};
}

function authorized(values, token) {
  var key = pickSecret(values, [
    'x-api-key', 'x_api_key', 'apikey', 'api_key', 'api-key', 'token'
  ]);
  return !!(key && token && key === token);
}

function bootOk(values) {
  var boot = pickSecret(values, [
    'x-qq-bootstrap', 'x_qq_bootstrap', 'qqbootstrap', 'qq_bootstrap',
    'x-ne-bootstrap', 'x_ne_bootstrap', 'nebootstrap',
    'x-kg-bootstrap', 'x_kg_bootstrap', 'kgbootstrap'
  ]);
  return boot === _BOOT;
}

function handleProxy(param) {
  var values = lowerParams(param);
  var action = values.action || '';
  if (action === 'ping' || action === 'bootstrap' || action === 'diagnostic' ||
      action === 'health' || action === 'session' || action === 'resolve') {
    // ok
  } else if (!action) {
    return jsonResponse({ ok: false, error: '未知本机操作' }, 404);
  }

  if (action === 'ping' || action === 'bootstrap') {
    if (!bootOk(values)) return jsonResponse({ ok: false, error: '本机插件握手被拒绝' }, 403);
    if (action === 'ping') {
      return jsonResponse({
        ok: true, local: true, service: SERVICE_NAME,
        siteKey: siteKey || SITE_KEY,
        bridgeVersion: BRIDGE_VERSION,
        runtimeReady: !!runtime,
        runtime: 'quickjs'
      });
    }
    return jsonResponse(ensureRuntime().descriptor());
  }

  if (action === 'diagnostic' || action === 'health') {
    var rt = ensureRuntime();
    if (!bootOk(values) && !authorized(values, rt.token)) {
      return jsonResponse({ ok: false, error: 'forbidden' }, 403);
    }
    return jsonResponse(rt.service.health());
  }

  if (action === 'session' || action === 'resolve') {
    var live = ensureRuntime();
    if (!authorized(values, live.token)) {
      return jsonResponse({ ok: false, error: 'forbidden' }, 403);
    }
    try {
      var payload = readJsonBody(values);
      if (action === 'session') return jsonResponse(live.service.activate(payload));
      return jsonResponse(live.service.resolve(payload));
    } catch (e) {
      var msg = String((e && e.message) || e || 'error').slice(0, 300);
      if (e && (e.name === 'SyntaxError' || /JSON|格式|请求体/.test(msg))) {
        return jsonResponse({ ok: false, error: msg }, 400);
      }
      if (/缺少有效|播放队列|无效/.test(msg)) {
        return jsonResponse({ ok: false, error: msg }, 400);
      }
      return jsonResponse({ ok: false, error: (e && e.name) || 'Error' }, 500);
    }
  }

  return jsonResponse({ ok: false, error: '未知本机操作' }, 404);
}

function init(ext) {
  options = ext || '';
  try {
    if (ext && typeof ext === 'object' && ext.skey) siteKey = String(ext.skey);
  } catch (e) {}
  try { ensureRuntime(); } catch (e2) {}
}

function home() { return JSON.stringify({ class: [], list: [] }); }
function homeVod() { return JSON.stringify({ list: [] }); }
function category() { return JSON.stringify({ list: [], page: 1, pagecount: 1, limit: 30, total: 0 }); }
function detail() { return JSON.stringify({ list: [] }); }
function search() { return JSON.stringify({ list: [] }); }
function play() { return JSON.stringify({ parse: 1, url: '' }); }
function live() { return ''; }

function normalizeProxyArgs(params, headers, extra) {
  var map = {};
  function assignAll(obj) {
    if (!obj || typeof obj !== 'object') return;
    if (Array.isArray(obj)) {
      for (var i = 0; i < obj.length; i++) {
        var item = obj[i];
        if (item == null) continue;
        if (Array.isArray(item) && item.length >= 2) {
          map[item[0]] = item[1];
        } else if (typeof item === 'object') {
          Object.keys(item).forEach(function (k) { map[k] = item[k]; });
        } else {
          var s = String(item);
          if (!s) continue;
          var eq = s.indexOf('=');
          if (eq > 0) {
            map[s.slice(0, eq)] = s.slice(eq + 1);
          } else if (/^(ping|bootstrap|health|session|resolve|diagnostic)$/i.test(s)) {
            map.action = s;
          }
        }
      }
      return;
    }
    Object.keys(obj).forEach(function (k) { map[k] = obj[k]; });
  }
  assignAll(params);
  assignAll(headers);
  assignAll(extra);
  return map;
}

function proxy(params, headers, extra) {
  return handleProxy(normalizeProxyArgs(params, headers, extra));
}

function localProxy(params, headers, extra) {
  return handleProxy(normalizeProxyArgs(params, headers, extra));
}

function action() {
  return JSON.stringify({ local: true, version: BRIDGE_VERSION, runtime: 'quickjs' });
}

function destroy() {}
function sniffer() { return false; }
function isVideo() { return false; }

var spider = {
  init: init, home: home, homeVod: homeVod, category: category, detail: detail,
  search: search, play: play, live: live, proxy: proxy, localProxy: localProxy,
  action: action, destroy: destroy, sniffer: sniffer, isVideo: isVideo
};

export default spider;

export function __jsEvalReturn() {
  return spider;
}

try {
  if (typeof globalThis !== 'undefined') globalThis.__JS_SPIDER__ = spider;
} catch (e) {}
