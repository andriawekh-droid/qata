from datetime import datetime, timedelta, timezone
import sqlite3

from custom_domains import is_plan_expired, parse_expiry

PLAN_CATALOG = {
    'premium_annual': {
        'key': 'premium_annual',
        'tier': 'premium',
        'billing': 'annual',
        'idr': 50000,
        'usd': 5,
    },
    'premium_lifetime': {
        'key': 'premium_lifetime',
        'tier': 'premium',
        'billing': 'lifetime',
        'idr': 250000,
        'usd': 25,
    },
    'platinum_annual': {
        'key': 'platinum_annual',
        'tier': 'platinum',
        'billing': 'annual',
        'idr': 100000,
        'usd': 10,
    },
    'platinum_lifetime': {
        'key': 'platinum_lifetime',
        'tier': 'platinum',
        'billing': 'lifetime',
        'idr': 500000,
        'usd': 50,
    },
}

PLAN_ORDER = (
    'premium_annual',
    'premium_lifetime',
    'platinum_annual',
    'platinum_lifetime',
)

TIER_RANK = {
    'free': 0,
    'premium': 1,
    'platinum': 2,
}


def _row_get(obj, key, default=None):
    if obj is None:
        return default
    if isinstance(obj, (dict, sqlite3.Row)):
        return obj[key] if key in obj.keys() else default
    return getattr(obj, key, default)


def get_plan(plan_key):
    if not plan_key:
        return None
    return PLAN_CATALOG.get(str(plan_key).strip().lower())


def get_plan_key(tier, billing):
    t = (tier or '').strip().lower()
    b = (billing or '').strip().lower()
    key = f'{t}_{b}'
    return key if key in PLAN_CATALOG else None


def get_plan_price(plan, currency='IDR'):
    if not plan:
        return 0
    return plan['usd'] if str(currency).upper() == 'USD' else plan['idr']


def days_until_expiry(plan_expires_at, now=None):
    """Jumlah hari tersisa menuju plan_expires_at (None jika lifetime/kosong)."""
    exp = parse_expiry(plan_expires_at)
    if exp is None:
        return None
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    delta = (exp.date() - ref.astimezone(timezone.utc).date()).days
    return delta


def normalize_discount_code(raw):
    return (raw or '').strip().upper()


def validate_discount_code(db, raw_code, plan_key, currency='IDR', now=None):
    """Validasi kode diskon terhadap paket dan mata uang.

    Mengembalikan (discount_row, error_key).
    Jika raw_code kosong, mengembalikan (None, None).
    """
    code = normalize_discount_code(raw_code)
    if not code:
        return None, None

    row = db.execute(
        'SELECT * FROM discount_codes WHERE UPPER(code) = ? LIMIT 1',
        (code,),
    ).fetchone()
    if row is None or not row['is_active']:
        return None, 'discount.err_invalid'

    if row['expires_at'] and is_plan_expired(row['expires_at'], now=now):
        return None, 'discount.err_expired'

    max_uses = row['max_uses']
    if max_uses is not None and int(row['used_count'] or 0) >= int(max_uses):
        return None, 'discount.err_exhausted'

    applicable = (row['applicable_plans'] or '').strip().lower()
    if applicable:
        allowed = {p.strip() for p in applicable.split(',') if p.strip()}
        if plan_key not in allowed:
            return None, 'discount.err_not_applicable'

    curr = str(currency or 'IDR').upper()
    dtype = (row['discount_type'] or '').strip().lower()
    if dtype == 'fixed_idr' and curr != 'IDR':
        return None, 'discount.err_currency'
    if dtype == 'fixed_usd' and curr != 'USD':
        return None, 'discount.err_currency'

    return row, None


def calculate_upgrade_quote(user, target_plan_key, currency='IDR', discount_row=None, now=None):
    """Hitung rincian harga pembelian/upgrade paket.

    Aturan yang disepakati:
    - Upgrade Tahunan -> Tahunan (yang masih aktif): harga paket baru dikurangi
      kredit pro-rata sisa langganan lama (harga_lama * sisa_hari / 365).
    - Menuju Sekali Bayar (Lifetime): TIDAK dikurangi pro-rata sisa langganan tahunan
      (potongan hanya dari kode diskon bila ada).
    """
    target = get_plan(target_plan_key)
    if not target:
        return None

    curr = str(currency or 'IDR').upper()
    base_price = get_plan_price(target, curr)

    cur_tier = (_row_get(user, 'plan_tier', 'free') or 'free').strip().lower()
    cur_billing = (_row_get(user, 'plan_billing', 'none') or 'none').strip().lower()
    cur_expires = _row_get(user, 'plan_expires_at', None)

    prorata_credit = 0
    if (
        cur_billing == 'annual'
        and target['billing'] == 'annual'
        and TIER_RANK.get(target['tier'], 0) > TIER_RANK.get(cur_tier, 0)
        and not is_plan_expired(cur_expires, now=now)
    ):
        old_plan = get_plan(get_plan_key(cur_tier, 'annual'))
        remaining = days_until_expiry(cur_expires, now=now)
        if old_plan and remaining is not None and remaining > 0:
            clamped_days = min(365, remaining)
            old_price = get_plan_price(old_plan, curr)
            raw_credit = old_price * (clamped_days / 365.0)
            if curr == 'USD':
                prorata_credit = round(raw_credit, 2)
            else:
                # Bulatkan ke ribuan terdekat untuk IDR
                prorata_credit = int(round(raw_credit / 1000.0) * 1000)

    subtotal = max(0, base_price - prorata_credit)
    discount_amount = 0
    discount_code = None

    if discount_row is not None:
        dtype = (discount_row['discount_type'] or '').strip().lower()
        dval = float(discount_row['discount_value'] or 0)
        discount_code = discount_row['code']
        if dtype == 'percent':
            raw_disc = subtotal * (max(0.0, min(100.0, dval)) / 100.0)
            discount_amount = round(raw_disc, 2) if curr == 'USD' else int(round(raw_disc))
        elif dtype == 'fixed_idr' and curr == 'IDR':
            discount_amount = int(round(max(0.0, dval)))
        elif dtype == 'fixed_usd' and curr == 'USD':
            discount_amount = round(max(0.0, dval), 2)

    final_raw = max(0.0, subtotal - discount_amount)
    if curr == 'USD':
        final_price = round(final_raw, 2)
        if float(final_price).is_integer():
            final_price = int(final_price)
        base_out = int(base_price) if float(base_price).is_integer() else base_price
        prorata_out = int(prorata_credit) if float(prorata_credit).is_integer() else prorata_credit
        disc_out = int(discount_amount) if float(discount_amount).is_integer() else discount_amount
    else:
        final_price = int(round(final_raw))
        base_out = int(round(base_price))
        prorata_out = int(round(prorata_credit))
        disc_out = int(round(discount_amount))

    return {
        'plan_key': target['key'],
        'tier': target['tier'],
        'billing': target['billing'],
        'currency': curr,
        'base_price': base_out,
        'prorata_credit': prorata_out,
        'discount_amount': disc_out,
        'discount_code': discount_code,
        'final_price': final_price,
    }


def compute_new_expiry(current_expires_at, current_tier, current_billing, target_tier, target_billing, now=None):
    """Hitung tanggal kedaluwarsa baru (YYYY-MM-DD) atau None untuk lifetime."""
    if str(target_billing).strip().lower() == 'lifetime':
        return None

    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    today = ref.astimezone(timezone.utc).date()

    cur_tier = (current_tier or 'free').strip().lower()
    cur_billing = (current_billing or 'none').strip().lower()
    cur_tier_t = (target_tier or 'premium').strip().lower()

    # Upgrade Tahunan -> Tahunan (tier berbeda): +1 tahun penuh (365 hari) sejak sekarang
    if cur_billing == 'annual' and cur_tier != cur_tier_t:
        return (today + timedelta(days=365)).isoformat()

    # Perpanjangan paket tahunan yang sama: +365 hari dari max(hari ini, expiry lama)
    if cur_billing == 'annual' and cur_tier == cur_tier_t:
        exp_dt = parse_expiry(current_expires_at)
        if exp_dt is not None and exp_dt.date() > today:
            return (exp_dt.date() + timedelta(days=365)).isoformat()

    return (today + timedelta(days=365)).isoformat()
