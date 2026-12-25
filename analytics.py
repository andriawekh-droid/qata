import csv
import io
import re
from datetime import datetime, timedelta
from urllib.parse import urlparse
from flask import request, current_app
from flask_login import current_user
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


def is_authenticated_visitor():
    """Return True if the current request belongs to a logged-in user (including admin)."""
    try:
        return bool(current_user and getattr(current_user, 'is_authenticated', False))
    except Exception:
        return False


def should_ignore_hit(req):
    """Return True if the hit should be ignored (bot, prefetch, or logged-in user)."""
    return is_bot_or_prefetch(req) or is_authenticated_visitor()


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


def record_page_hit(db, path, page_type, post_id=None, user_id=None, commit=True):
    """Record one public page hit into global and (optionally) per-user daily rollup tables."""
    if should_ignore_hit(request):
        return False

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

        if user_id is not None:
            db.execute(
                '''INSERT INTO analytics_user_daily_pages (user_id, day, path, page_type, post_id, views)
                   VALUES (?, ?, ?, ?, ?, 1)
                   ON CONFLICT(user_id, day, path) DO UPDATE SET
                       views = views + 1,
                       page_type = excluded.page_type,
                       post_id = COALESCE(excluded.post_id, analytics_user_daily_pages.post_id)''',
                (user_id, day, clean_path, page_type, post_id),
            )
            db.execute(
                '''INSERT INTO analytics_user_daily_referrers (user_id, day, referrer, views)
                   VALUES (?, ?, ?, 1)
                   ON CONFLICT(user_id, day, referrer) DO UPDATE SET views = views + 1''',
                (user_id, day, referrer),
            )
            db.execute(
                '''INSERT INTO analytics_user_daily_countries (user_id, day, country, views)
                   VALUES (?, ?, ?, 1)
                   ON CONFLICT(user_id, day, country) DO UPDATE SET views = views + 1''',
                (user_id, day, country),
            )
            db.execute(
                '''INSERT INTO analytics_user_daily_devices (user_id, day, device, views)
                   VALUES (?, ?, ?, 1)
                   ON CONFLICT(user_id, day, device) DO UPDATE SET views = views + 1''',
                (user_id, day, device),
            )

        if commit:
            db.commit()
        return True
    except Exception as exc:
        current_app.logger.warning(f'Gagal mencatat analitik halaman: {exc}')
        return False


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


def _resolve_range(range_key):
    """Normalize range_key and return WIB date bounds for current and previous periods."""
    if range_key not in ('today', '7d', '30d', 'all'):
        range_key = '30d'

    today = datetime.now(WIB).date()
    if range_key == 'today':
        start_day = today
        prev_start_day = today - timedelta(days=1)
        prev_end_day = prev_start_day
        trend_days = 0
    elif range_key == '7d':
        start_day = today - timedelta(days=6)
        prev_start_day = today - timedelta(days=13)
        prev_end_day = today - timedelta(days=7)
        trend_days = 7
    elif range_key == '30d':
        start_day = today - timedelta(days=29)
        prev_start_day = today - timedelta(days=59)
        prev_end_day = today - timedelta(days=30)
        trend_days = 30
    else:
        start_day = None
        prev_start_day = None
        prev_end_day = None
        trend_days = 30

    return {
        'range_key': range_key,
        'today': today,
        'today_str': today.isoformat(),
        'start_day_str': start_day.isoformat() if start_day else None,
        'prev_start_str': prev_start_day.isoformat() if prev_start_day else None,
        'prev_end_str': prev_end_day.isoformat() if prev_end_day else None,
        'trend_days': trend_days,
    }


def _compute_delta(current_val, prev_val):
    """Compute period-over-period delta metadata."""
    if prev_val is None:
        return None
    diff = int(current_val) - int(prev_val)
    if prev_val == 0:
        pct = 100 if current_val > 0 else 0
    else:
        pct = round((diff * 100) / prev_val)
    direction = 'up' if diff > 0 else ('down' if diff < 0 else 'flat')
    return {
        'prev': int(prev_val),
        'diff': diff,
        'pct': pct,
        'direction': direction,
    }


def _build_daily_trend(trend_rows, today, trend_days):
    """Fill missing dates and compute bar height percentages for daily trend charts."""
    if trend_days <= 0:
        return []
    trend_map = {r['day']: int(r['views'] or 0) for r in trend_rows}
    max_trend = max(trend_map.values()) if trend_map else 0
    daily_trend = []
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
    return daily_trend


def _day_filter_clause(range_info, col='day'):
    """Build SQL WHERE condition fragment and params for a WIB YYYY-MM-DD day column."""
    rk = range_info['range_key']
    if rk == 'today':
        return f'{col} = ?', (range_info['today_str'],)
    if rk in ('7d', '30d'):
        return f'{col} >= ?', (range_info['start_day_str'],)
    return '', ()


def get_user_analytics(db, user_id, range_key='30d', lang='id', include_details=False):
    """Aggregate analytics for a single author across today, 7d, 30d, or all time."""
    info = _resolve_range(range_key)
    range_key = info['range_key']
    today = info['today']
    today_str = info['today_str']

    day_cond, day_params = _day_filter_clause(info, 'day')
    ap_day_cond, ap_day_params = _day_filter_clause(info, 'ap.day')
    user_where = f'WHERE user_id = ? AND {day_cond}' if day_cond else 'WHERE user_id = ?'
    user_params = (user_id,) + day_params
    ap_user_where = f'WHERE ap.user_id = ? AND {ap_day_cond}' if ap_day_cond else 'WHERE ap.user_id = ?'
    ap_user_params = (user_id,) + ap_day_params

    today_row = db.execute(
        'SELECT COALESCE(SUM(views), 0) AS total FROM analytics_user_daily_pages WHERE user_id = ? AND day = ?',
        (user_id, today_str),
    ).fetchone()
    today_views = int(today_row['total'] or 0)

    period_row = db.execute(
        f'SELECT COALESCE(SUM(views), 0) AS total FROM analytics_user_daily_pages {user_where}',
        user_params,
    ).fetchone()
    period_views = int(period_row['total'] or 0)

    views_delta = None
    if info['prev_start_str'] and info['prev_end_str']:
        prev_row = db.execute(
            '''SELECT COALESCE(SUM(views), 0) AS total
               FROM analytics_user_daily_pages
               WHERE user_id = ? AND day >= ? AND day <= ?''',
            (user_id, info['prev_start_str'], info['prev_end_str']),
        ).fetchone()
        views_delta = _compute_delta(period_views, int(prev_row['total'] or 0))

    # Likes for this period and all time (created_at is UTC, convert to WIB)
    total_likes_row = db.execute(
        '''SELECT COUNT(*) AS total
           FROM likes l
           JOIN posts p ON l.post_id = p.id
           WHERE p.user_id = ?''',
        (user_id,),
    ).fetchone()
    total_likes = int(total_likes_row['total'] or 0)

    like_day_cond, like_day_params = _day_filter_clause(info, "DATE(l.created_at, '+7 hours')")
    if like_day_cond:
        period_likes_row = db.execute(
            f'''SELECT COUNT(*) AS total
                FROM likes l
                JOIN posts p ON l.post_id = p.id
                WHERE p.user_id = ? AND {like_day_cond}''',
            (user_id,) + like_day_params,
        ).fetchone()
        period_likes = int(period_likes_row['total'] or 0)
    else:
        period_likes = total_likes

    # Writing stats
    pub_rows = db.execute(
        "SELECT content, reading_time FROM posts WHERE user_id = ? AND status = 'published'",
        (user_id,),
    ).fetchall()
    published_posts = len(pub_rows)
    total_words = sum(len((r['content'] or '').split()) for r in pub_rows)
    total_reading_minutes = sum(int(r['reading_time'] or 0) for r in pub_rows)
    avg_reading_minutes = round(total_reading_minutes / published_posts, 1) if published_posts > 0 else 0
    draft_row = db.execute(
        "SELECT COUNT(*) AS total FROM posts WHERE user_id = ? AND status = 'draft'",
        (user_id,),
    ).fetchone()
    draft_posts = int(draft_row['total'] or 0)

    writing_stats = {
        'published_posts': published_posts,
        'draft_posts': draft_posts,
        'total_words': total_words,
        'total_reading_minutes': total_reading_minutes,
        'avg_reading_minutes': avg_reading_minutes,
    }

    daily_trend = []
    if info['trend_days'] > 0:
        trend_start = (today - timedelta(days=info['trend_days'] - 1)).isoformat()
        trend_rows = db.execute(
            '''SELECT day, COALESCE(SUM(views), 0) AS views
               FROM analytics_user_daily_pages
               WHERE user_id = ? AND day >= ?
               GROUP BY day
               ORDER BY day ASC''',
            (user_id, trend_start),
        ).fetchall()
        daily_trend = _build_daily_trend(trend_rows, today, info['trend_days'])

    top_pages_raw = db.execute(
        f'''SELECT ap.path, ap.page_type, MAX(ap.post_id) AS post_id,
                   SUM(ap.views) AS views, p.title AS post_title,
                   CASE
                       WHEN MAX(ap.post_id) IS NOT NULL
                       THEN (SELECT COUNT(*) FROM likes l WHERE l.post_id = MAX(ap.post_id))
                       ELSE 0
                   END AS like_count
            FROM analytics_user_daily_pages ap
            LEFT JOIN posts p ON ap.post_id = p.id
            {ap_user_where}
            GROUP BY ap.path
            ORDER BY views DESC, ap.path ASC
            LIMIT 30''',
        ap_user_params,
    ).fetchall()
    top_pages = [
        {
            'path': r['path'],
            'page_type': r['page_type'],
            'post_id': r['post_id'],
            'post_title': r['post_title'],
            'like_count': int(r['like_count'] or 0),
            'views': int(r['views'] or 0),
        }
        for r in top_pages_raw
    ]
    _compute_share_and_bar(top_pages, period_views)

    top_referrers = []
    top_countries = []
    devices = []
    if include_details:
        top_refs_raw = db.execute(
            f'''SELECT referrer, SUM(views) AS views
                FROM analytics_user_daily_referrers
                {user_where}
                GROUP BY referrer
                ORDER BY views DESC, referrer ASC
                LIMIT 25''',
            user_params,
        ).fetchall()
        top_referrers = [
            {'referrer': r['referrer'], 'views': int(r['views'] or 0)}
            for r in top_refs_raw
        ]
        _compute_share_and_bar(top_referrers, period_views)

        top_countries_raw = db.execute(
            f'''SELECT country, SUM(views) AS views
                FROM analytics_user_daily_countries
                {user_where}
                GROUP BY country
                ORDER BY views DESC, country ASC
                LIMIT 25''',
            user_params,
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
                FROM analytics_user_daily_devices
                {user_where}
                GROUP BY device
                ORDER BY views DESC, device ASC''',
            user_params,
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
        'views_delta': views_delta,
        'period_likes': period_likes,
        'total_likes': total_likes,
        'writing_stats': writing_stats,
        'daily_trend': daily_trend,
        'top_pages': top_pages,
        'top_referrers': top_referrers,
        'top_countries': top_countries,
        'devices': devices,
    }


def get_global_analytics(db, range_key='30d', lang='id'):
    """Aggregate global admin analytics for today, 7d, 30d, or all time."""
    info = _resolve_range(range_key)
    range_key = info['range_key']
    today = info['today']
    today_str = info['today_str']

    day_cond, where_params = _day_filter_clause(info, 'day')
    ap_day_cond, ap_params = _day_filter_clause(info, 'ap.day')
    where_clause = f'WHERE {day_cond}' if day_cond else ''
    ap_where = f'WHERE {ap_day_cond}' if ap_day_cond else ''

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

    views_delta = None
    if info['prev_start_str'] and info['prev_end_str']:
        prev_row = db.execute(
            '''SELECT COALESCE(SUM(views), 0) AS total
               FROM analytics_daily_pages
               WHERE day >= ? AND day <= ?''',
            (info['prev_start_str'], info['prev_end_str']),
        ).fetchone()
        views_delta = _compute_delta(period_views, int(prev_row['total'] or 0))

    # Community growth in this period (DB timestamps are UTC, shift +7h for WIB)
    u_cond, u_params = _day_filter_clause(info, "DATE(created_at, '+7 hours')")
    u_where = f'WHERE {u_cond}' if u_cond else ''
    new_users = int(db.execute(f'SELECT COUNT(*) FROM users {u_where}', u_params).fetchone()[0] or 0)

    p_cond, p_params = _day_filter_clause(info, "DATE(COALESCE(published_at, created_at), '+7 hours')")
    p_where = f"WHERE status = 'published' AND {p_cond}" if p_cond else "WHERE status = 'published'"
    new_posts = int(db.execute(f'SELECT COUNT(*) FROM posts {p_where}', p_params).fetchone()[0] or 0)

    l_cond, l_params = _day_filter_clause(info, "DATE(created_at, '+7 hours')")
    l_where = f'WHERE {l_cond}' if l_cond else ''
    new_likes = int(db.execute(f'SELECT COUNT(*) FROM likes {l_where}', l_params).fetchone()[0] or 0)

    community_growth = {
        'new_users': new_users,
        'new_posts': new_posts,
        'new_likes': new_likes,
    }

    # Traffic split: platform (/ & /jelajahi) vs user blogs
    split_rows = db.execute(
        f'''SELECT CASE WHEN page_type IN ('home', 'explore') THEN 'platform' ELSE 'blog' END AS bucket,
                   COALESCE(SUM(views), 0) AS views
            FROM analytics_daily_pages
            {where_clause}
            GROUP BY bucket''',
        where_params,
    ).fetchall()
    split_map = {r['bucket']: int(r['views'] or 0) for r in split_rows}
    platform_views = split_map.get('platform', 0)
    blog_views = split_map.get('blog', 0)
    split_total = platform_views + blog_views
    if split_total > 0:
        platform_pct = round((platform_views * 100) / split_total)
        blog_pct = 100 - platform_pct
    else:
        platform_pct = 0
        blog_pct = 0

    traffic_split = {
        'platform_views': platform_views,
        'blog_views': blog_views,
        'platform_pct': platform_pct,
        'blog_pct': blog_pct,
    }

    # Top blogs / authors from per-user rollup table
    top_blogs_raw = db.execute(
        f'''SELECT ap.user_id, u.username, u.display_name, u.is_premium, u.is_admin,
                   SUM(ap.views) AS views
            FROM analytics_user_daily_pages ap
            JOIN users u ON ap.user_id = u.id
            {ap_where}
            GROUP BY ap.user_id
            ORDER BY views DESC, u.username ASC
            LIMIT 15''',
        ap_params,
    ).fetchall()
    top_blogs = [
        {
            'user_id': r['user_id'],
            'username': r['username'],
            'display_name': r['display_name'] or r['username'],
            'is_premium': bool(r['is_premium'] or r['is_admin']),
            'views': int(r['views'] or 0),
        }
        for r in top_blogs_raw
    ]
    _compute_share_and_bar(top_blogs, blog_views or period_views)

    daily_trend = []
    if info['trend_days'] > 0:
        trend_start = (today - timedelta(days=info['trend_days'] - 1)).isoformat()
        trend_rows = db.execute(
            '''SELECT day, COALESCE(SUM(views), 0) AS views
               FROM analytics_daily_pages
               WHERE day >= ?
               GROUP BY day
               ORDER BY day ASC''',
            (trend_start,),
        ).fetchall()
        daily_trend = _build_daily_trend(trend_rows, today, info['trend_days'])

    top_pages_raw = db.execute(
        f'''SELECT ap.path, ap.page_type, MAX(ap.post_id) AS post_id,
                   SUM(ap.views) AS views, p.title AS post_title
            FROM analytics_daily_pages ap
            LEFT JOIN posts p ON ap.post_id = p.id
            {ap_where}
            GROUP BY ap.path
            ORDER BY views DESC, ap.path ASC
            LIMIT 30''',
        ap_params,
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
        'views_delta': views_delta,
        'community_growth': community_growth,
        'traffic_split': traffic_split,
        'top_blogs': top_blogs,
        'daily_trend': daily_trend,
        'top_pages': top_pages,
        'top_referrers': top_referrers,
        'top_countries': top_countries,
        'devices': devices,
    }


def _safe_csv_cell(val):
    """Neutralize spreadsheet formula injection characters at the start of strings."""
    if isinstance(val, str) and val and val[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + val
    return val


def _write_csv_row(writer, row):
    writer.writerow([_safe_csv_cell(c) for c in row])


def build_user_analytics_csv(analytics, username, lang='id'):
    """Build UTF-8 BOM CSV report for an author's analytics."""
    buf = io.StringIO()
    buf.write('\ufeff')
    writer = csv.writer(buf)

    is_en = (lang == 'en')
    _write_csv_row(writer, ['Section', 'Metric / Label', 'Value / Views', 'Percentage / Extra'])
    _write_csv_row(writer, ['Summary', 'Username', username, ''])
    _write_csv_row(writer, ['Summary', 'Range', analytics['range'], 'WIB'])
    _write_csv_row(writer, ['Summary', 'Period Views' if is_en else 'Kunjungan Periode', analytics['period_views'], ''])
    _write_csv_row(writer, ['Summary', 'Today Views' if is_en else 'Kunjungan Hari Ini', analytics['today_views'], ''])
    if analytics.get('views_delta'):
        delta = analytics['views_delta']
        _write_csv_row(writer, ['Summary', 'Previous Period Views' if is_en else 'Kunjungan Periode Sebelumnya', delta['prev'], f"{delta['pct']}%"])
    _write_csv_row(writer, ['Summary', 'Period Likes' if is_en else 'Suka Periode Ini', analytics['period_likes'], ''])
    _write_csv_row(writer, ['Summary', 'Total Likes' if is_en else 'Total Suka', analytics['total_likes'], ''])

    ws = analytics['writing_stats']
    _write_csv_row(writer, ['Writing', 'Published Posts' if is_en else 'Tulisan Terbit', ws['published_posts'], ''])
    _write_csv_row(writer, ['Writing', 'Drafts' if is_en else 'Draf', ws['draft_posts'], ''])
    _write_csv_row(writer, ['Writing', 'Total Words' if is_en else 'Total Kata', ws['total_words'], ''])
    _write_csv_row(writer, ['Writing', 'Avg Reading Minutes' if is_en else 'Rata-rata Menit Baca', ws['avg_reading_minutes'], ''])

    for d in analytics.get('daily_trend', []):
        _write_csv_row(writer, ['Daily Trend', d['day'], d['views'], ''])

    for item in analytics.get('top_pages', []):
        label = item['post_title'] or item['path']
        _write_csv_row(writer, ['Top Pages', label, item['views'], f"{item['pct']}% | {item['path']} | likes:{item['like_count']}"])

    for item in analytics.get('top_referrers', []):
        _write_csv_row(writer, ['Referrers', item['referrer'], item['views'], f"{item['pct']}%"])

    for item in analytics.get('top_countries', []):
        _write_csv_row(writer, ['Countries', f"{item['name']} ({item['code']})", item['views'], f"{item['pct']}%"])

    for item in analytics.get('devices', []):
        _write_csv_row(writer, ['Devices', item['device'], item['views'], f"{item['pct']}%"])

    return buf.getvalue()


def build_global_analytics_csv(analytics, stats_summary, lang='id'):
    """Build UTF-8 BOM CSV report for global admin analytics."""
    buf = io.StringIO()
    buf.write('\ufeff')
    writer = csv.writer(buf)

    is_en = (lang == 'en')
    _write_csv_row(writer, ['Section', 'Metric / Label', 'Value / Views', 'Percentage / Extra'])
    _write_csv_row(writer, ['Summary', 'Range', analytics['range'], 'WIB'])
    _write_csv_row(writer, ['Summary', 'Total Users' if is_en else 'Total Pengguna', stats_summary.get('total_users', 0), ''])
    _write_csv_row(writer, ['Summary', 'Published Posts' if is_en else 'Tulisan Terbit', stats_summary.get('total_posts', 0), ''])
    _write_csv_row(writer, ['Summary', 'Drafts' if is_en else 'Draf', stats_summary.get('total_drafts', 0), ''])
    _write_csv_row(writer, ['Summary', 'All-Time Post Views' if is_en else 'Total Kunjungan Tulisan', stats_summary.get('total_views', 0), ''])
    _write_csv_row(writer, ['Summary', 'All-Time Likes' if is_en else 'Total Like', stats_summary.get('total_likes', 0), ''])
    _write_csv_row(writer, ['Summary', 'Period Views' if is_en else 'Kunjungan Periode', analytics['period_views'], ''])
    _write_csv_row(writer, ['Summary', 'Today Views' if is_en else 'Kunjungan Hari Ini', analytics['today_views'], ''])
    if analytics.get('views_delta'):
        delta = analytics['views_delta']
        _write_csv_row(writer, ['Summary', 'Previous Period Views' if is_en else 'Kunjungan Periode Sebelumnya', delta['prev'], f"{delta['pct']}%"])

    cg = analytics.get('community_growth', {})
    _write_csv_row(writer, ['Growth', 'New Users' if is_en else 'Pengguna Baru', cg.get('new_users', 0), ''])
    _write_csv_row(writer, ['Growth', 'New Published Posts' if is_en else 'Tulisan Baru Terbit', cg.get('new_posts', 0), ''])
    _write_csv_row(writer, ['Growth', 'New Likes' if is_en else 'Like Baru', cg.get('new_likes', 0), ''])

    ts = analytics.get('traffic_split', {})
    _write_csv_row(writer, ['Traffic Split', 'Platform', ts.get('platform_views', 0), f"{ts.get('platform_pct', 0)}%"])
    _write_csv_row(writer, ['Traffic Split', 'User Blogs' if is_en else 'Blog Pengguna', ts.get('blog_views', 0), f"{ts.get('blog_pct', 0)}%"])

    for d in analytics.get('daily_trend', []):
        _write_csv_row(writer, ['Daily Trend', d['day'], d['views'], ''])

    for item in analytics.get('top_blogs', []):
        _write_csv_row(writer, ['Top Blogs', f"{item['display_name']} (@{item['username']})", item['views'], f"{item['pct']}%"])

    for item in analytics.get('top_pages', []):
        label = item['post_title'] or item['path']
        _write_csv_row(writer, ['Top Pages', label, item['views'], f"{item['pct']}% | {item['path']}"])

    for item in analytics.get('top_referrers', []):
        _write_csv_row(writer, ['Referrers', item['referrer'], item['views'], f"{item['pct']}%"])

    for item in analytics.get('top_countries', []):
        _write_csv_row(writer, ['Countries', f"{item['name']} ({item['code']})", item['views'], f"{item['pct']}%"])

    for item in analytics.get('devices', []):
        _write_csv_row(writer, ['Devices', item['device'], item['views'], f"{item['pct']}%"])

    return buf.getvalue()
