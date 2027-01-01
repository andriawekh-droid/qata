#!/usr/bin/env python3
"""Skrip cron harian untuk pengingat perpanjangan paket tahunan, auto-expire, dan pembersihan Cloudflare."""

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timezone

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from custom_domains import cf_delete_custom_hostname, custom_domain_cache
from mailer import is_mail_configured, send_renewal_reminder_email
from plans import days_until_expiry


def _load_env_file(env_path):
    """Muat file .env sederhana bila dijalankan dari cron tanpa EnvironmentFile."""
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except OSError:
        pass


def run_renewal_check(
    db_path,
    base_domain='qata.blog',
    cf_zone_id='',
    cf_api_token='',
    now=None,
    dry_run=False,
):
    """Jalankan pemeriksaan pengingat H-30/H-7/H-1, auto-expire, dan pembersihan CF H+30."""
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)

    stats = {
        'reminded_30': 0,
        'reminded_7': 0,
        'reminded_1': 0,
        'expired': 0,
        'cf_cleaned': 0,
    }

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        # 1. Pengingat & auto-expire untuk paket tahunan aktif (non-admin)
        annual_rows = conn.execute(
            '''SELECT id, username, email, plan_tier, plan_billing, plan_expires_at,
                      plan_reminder_stage, custom_domain
               FROM users
               WHERE is_active = 1
                 AND is_admin = 0
                 AND plan_billing = 'annual'
                 AND plan_expires_at IS NOT NULL
                 AND plan_expires_at != '' '''
        ).fetchall()

        mail_ready = is_mail_configured()
        for u in annual_rows:
            days_left = days_until_expiry(u['plan_expires_at'], now=ref)
            if days_left is None:
                continue

            if days_left <= 0:
                # Auto-expire: turunkan ke Gratis, pertahankan custom_domain_cf_id sementara sampai H+30
                stats['expired'] += 1
                if not dry_run:
                    conn.execute(
                        '''UPDATE users
                           SET plan_tier = 'free',
                               plan_billing = 'none',
                               is_premium = 0,
                               plan_reminder_stage = 0,
                               custom_domain_verified = 0
                           WHERE id = ?''',
                        (u['id'],),
                    )
                    if u['custom_domain']:
                        custom_domain_cache.invalidate(u['custom_domain'])
                continue

            stage = int(u['plan_reminder_stage'] or 0)
            target_stage = None
            stat_key = None
            if days_left <= 1 and stage < 3:
                target_stage, stat_key = 3, 'reminded_1'
            elif days_left <= 7 and stage < 2:
                target_stage, stat_key = 2, 'reminded_7'
            elif days_left <= 30 and stage < 1:
                target_stage, stat_key = 1, 'reminded_30'

            if target_stage is not None:
                stats[stat_key] += 1
                if not dry_run:
                    sent = True
                    if mail_ready and u['email']:
                        renew_url = f"https://{base_domain}/dashboard/donasi?plan={u['plan_tier']}_annual"
                        sent, _ = send_renewal_reminder_email(
                            to_email=u['email'],
                            username=u['username'],
                            plan_tier=u['plan_tier'],
                            expires_at=u['plan_expires_at'],
                            days_left=days_left,
                            renew_url=renew_url,
                        )
                    if sent:
                        conn.execute(
                            'UPDATE users SET plan_reminder_stage = ? WHERE id = ?',
                            (target_stage, u['id']),
                        )

        # 2. Pembersihan custom hostname Cloudflare pada H+30 setelah jatuh tempo
        cleanup_rows = conn.execute(
            '''SELECT id, username, custom_domain, custom_domain_cf_id, plan_expires_at
               FROM users
               WHERE is_admin = 0
                 AND plan_tier = 'free'
                 AND plan_expires_at IS NOT NULL
                 AND plan_expires_at != ''
                 AND (
                     (custom_domain_cf_id IS NOT NULL AND custom_domain_cf_id != '')
                     OR (custom_domain IS NOT NULL AND custom_domain != '')
                 )'''
        ).fetchall()

        cf_ready = bool(str(cf_zone_id or '').strip() and str(cf_api_token or '').strip())
        for u in cleanup_rows:
            days_left = days_until_expiry(u['plan_expires_at'], now=ref)
            if days_left is None or days_left > -30:
                continue

            stats['cf_cleaned'] += 1
            if not dry_run:
                if u['custom_domain_cf_id'] and cf_ready:
                    cf_delete_custom_hostname(
                        u['custom_domain_cf_id'], cf_zone_id, cf_api_token
                    )
                conn.execute(
                    '''UPDATE users
                       SET custom_domain = NULL,
                           custom_domain_verified = 0,
                           custom_domain_token = NULL,
                           custom_domain_cf_id = NULL,
                           custom_domain_verified_at = NULL,
                           plan_expires_at = NULL
                       WHERE id = ?''',
                    (u['id'],),
                )
                if u['custom_domain']:
                    custom_domain_cache.invalidate(u['custom_domain'])

        if not dry_run:
            conn.commit()
    finally:
        conn.close()

    return stats


def main():
    _load_env_file('/etc/qata.env')
    _load_env_file(os.path.join(ROOT_DIR, '.env'))
    default_db = os.path.join(ROOT_DIR, 'instance', 'qata.db')

    parser = argparse.ArgumentParser(description='Cek pengingat & kedaluwarsa paket Qata.')
    parser.add_argument('--db', default=default_db, help='Path ke file SQLite database.')
    parser.add_argument('--date', default=None, help='Tanggal simulasi (YYYY-MM-DD).')
    parser.add_argument('--dry-run', action='store_true', help='Hanya tampilkan tanpa mengubah data/kirim email.')
    args = parser.parse_args()

    now = None
    if args.date:
        now = datetime.strptime(args.date, '%Y-%m-%d').replace(hour=12, tzinfo=timezone.utc)

    base_domain = os.environ.get('QATA_BASE_DOMAIN', 'qata.blog').strip().lower()
    cf_zone_id = os.environ.get('CF_ZONE_ID', '').strip()
    cf_api_token = os.environ.get('CF_API_TOKEN', '').strip()

    stats = run_renewal_check(
        db_path=args.db,
        base_domain=base_domain,
        cf_zone_id=cf_zone_id,
        cf_api_token=cf_api_token,
        now=now,
        dry_run=args.dry_run,
    )
    prefix = '[DRY-RUN] ' if args.dry_run else ''
    print(
        f"{prefix}reminded_30={stats['reminded_30']} "
        f"reminded_7={stats['reminded_7']} "
        f"reminded_1={stats['reminded_1']} "
        f"expired={stats['expired']} "
        f"cf_cleaned={stats['cf_cleaned']}"
    )


if __name__ == '__main__':
    main()
