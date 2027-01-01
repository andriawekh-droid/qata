import ipaddress
import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

_LABEL_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$')
_TLD_RE = re.compile(r'^(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$')

_BLOCKED_SUFFIXES = (
    '.localhost',
    '.local',
    '.internal',
    '.invalid',
    '.test',
)

CF_API_BASE = 'https://api.cloudflare.com/client/v4'
DOH_ENDPOINT = 'https://cloudflare-dns.com/dns-query'
DEFAULT_HTTP_TIMEOUT = 10


def _row_get(obj, key, default=None):
    if obj is None:
        return default
    if isinstance(obj, (dict, sqlite3.Row)):
        return obj[key] if key in obj.keys() else default
    return getattr(obj, key, default)


def parse_expiry(plan_expires_at):
    """Parse tanggal/waktu kedaluwarsa ISO ke datetime UTC aware (atau None)."""
    if not plan_expires_at:
        return None
    raw = str(plan_expires_at).strip()
    if not raw:
        return None
    try:
        # Format tanggal saja (YYYY-MM-DD): berlaku sampai akhir hari UTC
        if len(raw) == 10 and raw[4] == '-' and raw[7] == '-':
            dt = datetime.strptime(raw, '%Y-%m-%d').replace(
                hour=23, minute=59, second=59, tzinfo=timezone.utc
            )
            return dt
        # Normalisasi 'Z' dan spasi SQLite
        norm = raw.replace('Z', '+00:00')
        if ' ' in norm and 'T' not in norm:
            norm = norm.replace(' ', 'T', 1)
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def is_plan_expired(plan_expires_at, now=None):
    """Kembalikan True jika plan_expires_at terisi dan sudah melewati waktu sekarang."""
    exp = parse_expiry(plan_expires_at)
    if exp is None:
        return False
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    return ref.astimezone(timezone.utc) > exp


def user_has_custom_domain_entitlement(user, now=None):
    """Cek apakah user berhak memakai fitur Custom Domain (Admin atau Platinum aktif)."""
    if user is None:
        return False
    if bool(_row_get(user, 'is_admin', 0)):
        return True
    tier = (_row_get(user, 'plan_tier', 'free') or 'free').strip().lower()
    if tier != 'platinum':
        return False
    expires_at = _row_get(user, 'plan_expires_at', None)
    if is_plan_expired(expires_at, now=now):
        return False
    return True


def user_active_custom_domain(user, now=None):
    """Kembalikan custom_domain aktif (lowercase) atau None jika tidak memenuhi syarat."""
    if not user_has_custom_domain_entitlement(user, now=now):
        return None
    domain = (_row_get(user, 'custom_domain', '') or '').strip().lower()
    verified = bool(_row_get(user, 'custom_domain_verified', 0))
    if not domain or not verified:
        return None
    return domain


def normalize_domain(raw):
    """Normalisasi input domain: lowercase, buang skema, path, query, port, dan trailing dot."""
    if not raw:
        return ''
    s = str(raw).strip().lower()
    if '://' in s:
        s = s.split('://', 1)[1]
    # Buang path, query, fragment
    for sep in ('/', '?', '#'):
        if sep in s:
            s = s.split(sep, 1)[0]
    # Buang port jika bukan IPv6 bracket
    if ':' in s and not s.startswith('['):
        s = s.split(':', 1)[0]
    s = s.strip().rstrip('.')
    return s


def validate_custom_domain(raw, base_domain='qata.blog'):
    """Validasi hostname custom domain. Mengembalikan (normalized, error_code)."""
    domain = normalize_domain(raw)
    base = normalize_domain(base_domain) or 'qata.blog'

    if not domain:
        return '', 'empty'
    if len(domain) > 253:
        return '', 'too_long'
    if '*' in domain:
        return '', 'wildcard'
    if ' ' in domain or '\t' in domain or '\n' in domain:
        return '', 'invalid_format'

    # Tolak alamat IPv4 / IPv6
    ip_candidate = domain.strip('[]')
    try:
        ipaddress.ip_address(ip_candidate)
        return '', 'ip_address'
    except ValueError:
        pass

    if domain == 'localhost' or domain.endswith(_BLOCKED_SUFFIXES):
        return '', 'reserved'
    if domain == base or domain.endswith('.' + base):
        return '', 'own_domain'

    labels = domain.split('.')
    if len(labels) < 2:
        return '', 'invalid_format'
    for label in labels:
        if not label or not _LABEL_RE.match(label):
            return '', 'invalid_format'
    if not _TLD_RE.match(labels[-1]):
        return '', 'invalid_format'

    return domain, None


class CustomDomainCache:
    """Cache in-memory TTL singkat untuk lookup HTTP_HOST -> username di middleware WSGI."""

    def __init__(self, ttl=60, max_entries=1000):
        self.ttl = ttl
        self.max_entries = max_entries
        self._store = {}  # host -> (username_or_none, expires_monotonic)

    def invalidate(self, host=None):
        if host is None:
            self._store.clear()
            return
        norm = normalize_domain(host)
        self._store.pop(norm, None)

    def get(self, host, db_path):
        norm = normalize_domain(host)
        if not norm or not db_path:
            return None

        now_mono = time.monotonic()
        cached = self._store.get(norm)
        if cached is not None and now_mono < cached[1]:
            return cached[0]

        username = None
        conn = None
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                '''SELECT username, is_admin, plan_tier, plan_expires_at
                   FROM users
                   WHERE custom_domain = ?
                     AND custom_domain_verified = 1
                     AND is_active = 1
                   LIMIT 1''',
                (norm,),
            ).fetchone()
            if row is not None and user_has_custom_domain_entitlement(row):
                username = row['username']
        except sqlite3.Error:
            return None
        finally:
            if conn is not None:
                conn.close()

        if len(self._store) >= self.max_entries:
            self._store.clear()
        self._store[norm] = (username, now_mono + self.ttl)
        return username


custom_domain_cache = CustomDomainCache(ttl=60, max_entries=1000)


def cf_is_configured(config):
    """Periksa apakah kredensial Cloudflare for SaaS API tersedia di config."""
    if not config:
        return False
    zone_id = str(config.get('CF_ZONE_ID', '') or '').strip()
    api_token = str(config.get('CF_API_TOKEN', '') or '').strip()
    return bool(zone_id and api_token)


def _cf_request(method, path, zone_id, api_token, payload=None, timeout=DEFAULT_HTTP_TIMEOUT):
    zone = str(zone_id or '').strip()
    token = str(api_token or '').strip()
    if not zone or not token:
        return {'ok': False, 'data': None, 'error': 'Cloudflare API belum dikonfigurasi.'}

    url = f"{CF_API_BASE}/zones/{urllib.parse.quote(zone, safe='')}{path}"
    data_bytes = json.dumps(payload).encode('utf-8') if payload is not None else None
    headers = {
        'Authorization': f'Bearer {token}',
        'Content-Type': 'application/json',
        'Accept': 'application/json',
    }
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode('utf-8', errors='replace')
            parsed = json.loads(body) if body else {}
            if parsed.get('success'):
                return {'ok': True, 'data': parsed.get('result'), 'error': None}
            errors = parsed.get('errors') or []
            msg = '; '.join(str(e.get('message', e)) for e in errors) or 'Permintaan Cloudflare API gagal.'
            return {'ok': False, 'data': parsed.get('result'), 'error': msg}
    except urllib.error.HTTPError as e:
        err_body = ''
        try:
            err_body = e.read().decode('utf-8', errors='replace')
            parsed = json.loads(err_body)
            errors = parsed.get('errors') or []
            msg = '; '.join(str(err.get('message', err)) for err in errors) or f'HTTP {e.code}'
        except Exception:
            msg = f'HTTP {e.code}'
        return {'ok': False, 'data': None, 'error': msg}
    except Exception as e:
        return {'ok': False, 'data': None, 'error': str(e)}


def cf_create_custom_hostname(hostname, zone_id, api_token, ssl_method='txt', timeout=DEFAULT_HTTP_TIMEOUT):
    """Daftarkan custom hostname baru ke Cloudflare for SaaS."""
    norm = normalize_domain(hostname)
    method = ssl_method if ssl_method in ('txt', 'http', 'email') else 'txt'
    payload = {
        'hostname': norm,
        'ssl': {
            'method': method,
            'type': 'dv',
            'settings': {
                'min_tls_version': '1.2',
            },
        },
    }
    return _cf_request('POST', '/custom_hostnames', zone_id, api_token, payload=payload, timeout=timeout)


def cf_get_custom_hostname(cf_id, zone_id, api_token, timeout=DEFAULT_HTTP_TIMEOUT):
    """Ambil status custom hostname dari Cloudflare for SaaS."""
    cid = str(cf_id or '').strip()
    if not cid:
        return {'ok': False, 'data': None, 'error': 'ID custom hostname kosong.'}
    safe_id = urllib.parse.quote(cid, safe='')
    return _cf_request('GET', f'/custom_hostnames/{safe_id}', zone_id, api_token, timeout=timeout)


def cf_delete_custom_hostname(cf_id, zone_id, api_token, timeout=DEFAULT_HTTP_TIMEOUT):
    """Hapus custom hostname dari Cloudflare for SaaS."""
    cid = str(cf_id or '').strip()
    if not cid:
        return {'ok': False, 'data': None, 'error': 'ID custom hostname kosong.'}
    safe_id = urllib.parse.quote(cid, safe='')
    return _cf_request('DELETE', f'/custom_hostnames/{safe_id}', zone_id, api_token, timeout=timeout)


def _doh_query(name, record_type, timeout=DEFAULT_HTTP_TIMEOUT):
    params = urllib.parse.urlencode({'name': name, 'type': record_type})
    url = f'{DOH_ENDPOINT}?{params}'
    req = urllib.request.Request(url, headers={'Accept': 'application/dns-json'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode('utf-8', errors='replace')
        data = json.loads(raw) if raw else {}
    answers = []
    for ans in data.get('Answer') or []:
        if ans.get('data'):
            answers.append(str(ans['data']).strip())
    return answers


def check_dns_propagation(domain, target='fallback.qata.blog', txt_name=None, txt_value=None, timeout=DEFAULT_HTTP_TIMEOUT):
    """Cek propagasi DNS domain melalui Cloudflare DNS-over-HTTPS (CNAME/A/TXT)."""
    norm_domain = normalize_domain(domain)
    norm_target = normalize_domain(target) or 'fallback.qata.blog'

    result = {
        'domain': norm_domain,
        'target': norm_target,
        'dns_ok': False,
        'match_type': None,
        'cname_records': [],
        'a_records': [],
        'target_ips': [],
        'txt_ok': True if not txt_value else False,
        'txt_records': [],
        'error': None,
    }

    if not norm_domain:
        result['error'] = 'Domain tidak valid.'
        return result

    try:
        cnames = [r.rstrip('.').lower() for r in _doh_query(norm_domain, 'CNAME', timeout=timeout)]
        result['cname_records'] = cnames
        if norm_target in cnames:
            result['dns_ok'] = True
            result['match_type'] = 'cname'

        if not result['dns_ok']:
            a_records = _doh_query(norm_domain, 'A', timeout=timeout)
            target_ips = _doh_query(norm_target, 'A', timeout=timeout)
            result['a_records'] = a_records
            result['target_ips'] = target_ips
            if a_records and target_ips and (set(a_records) & set(target_ips)):
                result['dns_ok'] = True
                result['match_type'] = 'a'

        if txt_name and txt_value:
            txt_records = [r.strip('"') for r in _doh_query(normalize_domain(txt_name), 'TXT', timeout=timeout)]
            result['txt_records'] = txt_records
            result['txt_ok'] = txt_value.strip() in txt_records
    except Exception as e:
        result['error'] = str(e)

    return result
