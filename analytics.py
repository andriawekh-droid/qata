import re
from datetime import datetime, timedelta
from urllib.parse import urlparse
from flask import request, current_app
from i18n import WIB

BOT_UA_RE = re.compile(
    r'bot|crawl|spider|slurp|mediapartners|facebookexternalhit|whatsapp|'
    r'telegrambot|twitterbot|discordbot|linkedinbot|bingpreview|headless|'
    r'phantom|selenium|puppeteer|playwright|curl|wget|python-requests|'
    r'go-http-client|httpclient|uptime|monitor|pingdom|ahrefs|semrush|'
    r'mj12bot|dotbot|bytespider|gptbot|claudebot|anthropic|ccbot|petalbot|'
    r'yandex|baidu|duckduckbot|applebot|ia_archiver|lighthouse|pagespeed',
    re.IGNORECASE,
)

COUNTRY_NAMES_ID = {
    'ID': 'Indonesia',
    'SG': 'Singapura',
    'MY': 'Malaysia',
    'US': 'Amerika Serikat',
    'GB': 'Inggris',
    'AU': 'Australia',
    'JP': 'Jepang',
    'DE': 'Jerman',
    'NL': 'Belanda',
    'FR': 'Prancis',
    'IN': 'India',
    'CA': 'Kanada',
    'KR': 'Korea Selatan',
    'BR': 'Brasil',
    'PH': 'Filipina',
    'TH': 'Thailand',
    'VN': 'Vietnam',
    'CN': 'Tiongkok',
    'TW': 'Taiwan',
    'HK': 'Hong Kong',
    'RU': 'Rusia',
    'ES': 'Spanyol',
    'IT': 'Italia',
    'SE': 'Swedia',
    'CH': 'Swiss',
    'NZ': 'Selandia Baru',
    'AE': 'Uni Emirat Arab',
    'SA': 'Arab Saudi',
    'TR': 'Turki',
}

COUNTRY_NAMES_EN = {
    'ID': 'Indonesia',
    'SG': 'Singapore',
    'MY': 'Malaysia',
    'US': 'United States',
    'GB': 'United Kingdom',
    'AU': 'Australia',
    'JP': 'Japan',
    'DE': 'Germany',
    'NL': 'Netherlands',
    'FR': 'France',
    'IN': 'India',
    'CA': 'Canada',
    'KR': 'South Korea',
    'BR': 'Brazil',
    'PH': 'Philippines',
    'TH': 'Thailand',
    'VN': 'Vietnam',
    'CN': 'China',
    'TW': 'Taiwan',
    'HK': 'Hong Kong',
    'RU': 'Russia',
    'ES': 'Spain',
    'IT': 'Italy',
    'SE': 'Sweden',
    'CH': 'Switzerland',
    'NZ': 'New Zealand',
    'AE': 'United Arab Emirates',
    'SA': 'Saudi Arabia',
    'TR': 'Turkey',
}


def is_bot_or_prefetch(req):
    """Return True if the request is not a normal human GET page view."""
    if req.method != 'GET':
        return True
    sec_purpose = (req.headers.get('Sec-Purpose') or req.headers.get('Purpose') or '').strip().lower()
    if sec_purpose.startswith('prefetch'):
        return True
    ua = (req.headers.get('User-Agent') or '').strip()
    if not ua or BOT_UA_RE.search(ua):
        return True
    return False


def parse_referrer(req):
    """Normalize HTTP Referer into 'direct', 'internal', or external hostname."""
    raw = (req.referrer or '').strip()
    if not raw:
        return 'direct'

    parsed = urlparse(raw)
    host = (parsed.hostname or '').strip().lower()
    if not host:
        return 'direct'
    if host.startswith('www.'):
        host = host[4:]
    if not host:
        return 'direct'

    base_domain = (current_app.config.get('BASE_DOMAIN') or 'qata.blog').strip().lower()
    req_host = (req.host or '').split(':')[0].strip().lower()
    if req_host.startswith('www.'):
        req_host = req_host[4:]

    if host == base_domain or host.endswith('.' + base_domain) or (req_host and host == req_host):
        return 'internal'

    return host[:100]


def parse_country(req):
    """Read country ISO-2 code from Cloudflare CF-IPCountry header."""
    raw = (req.headers.get('CF-IPCountry') or '').strip().upper()
    if len(raw) == 2 and raw.isascii() and raw.isalpha() and raw not in ('XX', 'T1'):
        return raw
    return 'UNKNOWN'


def parse_device(req):
    """Categorize User-Agent into desktop, mobile, or tablet."""
    ua = (req.headers.get('User-Agent') or '').lower()
    if 'ipad' in ua or 'tablet' in ua or ('android' in ua and 'mobile' not in ua):
        return 'tablet'
    if 'mobile' in ua or 'iphone' in ua or 'ipod' in ua or 'android' in ua:
        return 'mobile'
    return 'desktop'


def record_page_hit(db, path, page_type, post_id=None, commit=True):
    """Record one public page hit into daily rollup tables."""
    if is_bot_or_prefetch(request):
        return

    day = datetime.now(WIB).strftime('%Y-%m-%d')
    clean_path = (path or '/')[:200]
    referrer = parse_referrer(request)
    country = parse_country(request)
    device = parse_device(request)

    try:
        db.execute(
            '''INSERT INTO analytics_daily_pages (day, path, page_type, post_id, views)
               VALUES (?, ?, ?, ?, 1)
               ON CONFLICT(day, path) DO UPDATE SET
                   views = views + 1,
                   page_type = excluded.page_type,
                   post_id = COALESCE(excluded.post_id, analytics_daily_pages.post_id)''',
            (day, clean_path, page_type, post_id),
        )
        db.execute(
            '''INSERT INTO analytics_daily_referrers (day, referrer, views)
               VALUES (?, ?, 1)
               ON CONFLICT(day, referrer) DO UPDATE SET views = views + 1''',
            (day, referrer),
        )
        db.execute(
            '''INSERT INTO analytics_daily_countries (day, country, views)
               VALUES (?, ?, 1)
               ON CONFLICT(day, country) DO UPDATE SET views = views + 1''',
            (day, country),
        )
        db.execute(
            '''INSERT INTO analytics_daily_devices (day, device, views)
               VALUES (?, ?, 1)
               ON CONFLICT(day, device) DO UPDATE SET views = views + 1''',
            (day, device),
        )
        if commit:
            db.commit()
    except Exception as exc:
        current_app.logger.warning(f'Gagal mencatat analitik halaman: {exc}')


def get_country_name(code, lang='id'):
    """Resolve ISO-2 country code to localized display name."""
    if code == 'UNKNOWN':
        return 'Tidak diketahui / Lokal' if lang != 'en' else 'Unknown / Local'
    mapping = COUNTRY_NAMES_EN if lang == 'en' else COUNTRY_NAMES_ID
    return mapping.get(code, code)


def _compute_share_and_bar(rows, total_views):
    """Compute share percentage and bar width percentage relative to top row."""
    max_views = rows[0]['views'] if rows else 0
    for row in rows:
        row['pct'] = round((row['views'] * 100) / total_views) if total_views > 0 else 0
        row['bar_pct'] = round((row['views'] * 100) / max_views) if max_views > 0 else 0
    return rows


def get_global_analytics(db, range_key='30d', lang='id'):
    """Aggregate global admin analytics for today, 7d, 30d, or all time."""
    if range_key not in ('today', '7d', '30d', 'all'):
        range_key = '30d'

    today = datetime.now(WIB).date()
    today_str = today.isoformat()
    if range_key == 'today':
        where_clause = 'WHERE day = ?'
        ap_where = 'WHERE ap.day = ?'
        where_params = (today_str,)
        trend_days = 0
    elif range_key == '7d':
        start_day = (today - timedelta(days=6)).isoformat()
        where_clause = 'WHERE day >= ?'
        ap_where = 'WHERE ap.day >= ?'
        where_params = (start_day,)
        trend_days = 7
    elif range_key == '30d':
        start_day = (today - timedelta(days=29)).isoformat()
        where_clause = 'WHERE day >= ?'
        ap_where = 'WHERE ap.day >= ?'
        where_params = (start_day,)
        trend_days = 30
    else:
        where_clause = ''
        ap_where = ''
        where_params = ()
        trend_days = 30

    today_row = db.execute(
        'SELECT COALESCE(SUM(views), 0) AS total FROM analytics_daily_pages WHERE day = ?',
        (today_str,),
    ).fetchone()
    today_views = int(today_row['total'] or 0)

    period_row = db.execute(
        f'SELECT COALESCE(SUM(views), 0) AS total FROM analytics_daily_pages {where_clause}',
        where_params,
    ).fetchone()
    period_views = int(period_row['total'] or 0)

    daily_trend = []
    if trend_days > 0:
        trend_start = (today - timedelta(days=trend_days - 1)).isoformat()
        trend_rows = db.execute(
            '''SELECT day, COALESCE(SUM(views), 0) AS views
               FROM analytics_daily_pages
               WHERE day >= ?
               GROUP BY day
               ORDER BY day ASC''',
            (trend_start,),
        ).fetchall()
        trend_map = {r['day']: int(r['views'] or 0) for r in trend_rows}

        max_trend = max(trend_map.values()) if trend_map else 0
        for offset in range(trend_days - 1, -1, -1):
            d_obj = today - timedelta(days=offset)
            d_iso = d_obj.isoformat()
            v = trend_map.get(d_iso, 0)
            pct = round((v * 100) / max_trend) if max_trend > 0 else 0
            if v > 0 and pct < 4:
                pct = 4
            daily_trend.append({
                'day': d_iso,
                'label': d_obj.strftime('%d/%m'),
                'views': v,
                'pct': pct,
            })

    top_pages_raw = db.execute(
        f'''SELECT ap.path, ap.page_type, MAX(ap.post_id) AS post_id,
                   SUM(ap.views) AS views, p.title AS post_title
            FROM analytics_daily_pages ap
            LEFT JOIN posts p ON ap.post_id = p.id
            {ap_where}
            GROUP BY ap.path
            ORDER BY views DESC, ap.path ASC
            LIMIT 30''',
        where_params,
    ).fetchall()
    top_pages = [
        {
            'path': r['path'],
            'page_type': r['page_type'],
            'post_id': r['post_id'],
            'post_title': r['post_title'],
            'views': int(r['views'] or 0),
        }
        for r in top_pages_raw
    ]
    _compute_share_and_bar(top_pages, period_views)

    top_refs_raw = db.execute(
        f'''SELECT referrer, SUM(views) AS views
            FROM analytics_daily_referrers
            {where_clause}
            GROUP BY referrer
            ORDER BY views DESC, referrer ASC
            LIMIT 25''',
        where_params,
    ).fetchall()
    top_referrers = [
        {'referrer': r['referrer'], 'views': int(r['views'] or 0)}
        for r in top_refs_raw
    ]
    _compute_share_and_bar(top_referrers, period_views)

    top_countries_raw = db.execute(
        f'''SELECT country, SUM(views) AS views
            FROM analytics_daily_countries
            {where_clause}
            GROUP BY country
            ORDER BY views DESC, country ASC
            LIMIT 25''',
        where_params,
    ).fetchall()
    top_countries = [
        {
            'code': r['country'],
            'name': get_country_name(r['country'], lang),
            'views': int(r['views'] or 0),
        }
        for r in top_countries_raw
    ]
    _compute_share_and_bar(top_countries, period_views)

    devices_raw = db.execute(
        f'''SELECT device, SUM(views) AS views
            FROM analytics_daily_devices
            {where_clause}
            GROUP BY device
            ORDER BY views DESC, device ASC''',
        where_params,
    ).fetchall()
    devices = [
        {'device': r['device'], 'views': int(r['views'] or 0)}
        for r in devices_raw
    ]
    _compute_share_and_bar(devices, period_views)

    return {
        'range': range_key,
        'today_views': today_views,
        'period_views': period_views,
        'daily_trend': daily_trend,
        'top_pages': top_pages,
        'top_referrers': top_referrers,
        'top_countries': top_countries,
        'devices': devices,
    }
