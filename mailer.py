import argparse
import html
import json
import logging
import os
import sys
import urllib.error
import urllib.request

RESEND_API_URL = 'https://api.resend.com/emails'

logger = logging.getLogger(__name__)


def _get_setting(key, default=''):
    """Ambil konfigurasi dari Flask current_app.config jika tersedia, atau os.environ."""
    try:
        from flask import current_app
        val = current_app.config.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    except RuntimeError:
        pass
    env_val = os.environ.get(key, default)
    return str(env_val).strip() if env_val is not None else default


def is_mail_configured():
    """Periksa apakah RESEND_API_KEY sudah dikonfigurasi."""
    return bool(_get_setting('RESEND_API_KEY'))


def send_email(to, subject, html_body, text_body=None, from_addr=None, reply_to=None, timeout=10):
    """Kirim email transaksional melalui Resend REST API menggunakan stdlib urllib."""
    api_key = _get_setting('RESEND_API_KEY')
    if not api_key:
        return False, 'RESEND_API_KEY is not configured'

    if not from_addr:
        from_addr = _get_setting('QATA_MAIL_FROM')
    if not from_addr:
        base_domain = _get_setting('BASE_DOMAIN') or os.environ.get('QATA_BASE_DOMAIN', 'qata.blog').strip() or 'qata.blog'
        from_addr = f'Qata <noreply@{base_domain}>'

    if reply_to is None:
        reply_to = _get_setting('QATA_MAIL_REPLY_TO')

    recipients = [to] if isinstance(to, str) else list(to)
    recipients = [r.strip() for r in recipients if r and str(r).strip()]
    if not recipients:
        return False, 'Recipient email address is empty'

    payload = {
        'from': from_addr,
        'to': recipients,
        'subject': subject,
        'html': html_body,
    }
    if text_body:
        payload['text'] = text_body
    if reply_to and str(reply_to).strip():
        payload['reply_to'] = str(reply_to).strip()

    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        RESEND_API_URL,
        data=data,
        headers={
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
            'User-Agent': 'Qata/1.0',
        },
        method='POST',
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
            if resp.status not in (200, 201):
                return False, f'Unexpected status {resp.status}'
            parsed = json.loads(raw) if raw else {}
            return True, str(parsed.get('id', ''))
    except urllib.error.HTTPError as e:
        try:
            err_body = e.read().decode('utf-8', errors='replace')[:500]
        except Exception:
            err_body = str(e.reason)
        logger.warning('Resend API HTTP %s: %s', e.code, err_body)
        return False, f'HTTP {e.code}: {err_body}'
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        logger.error('Gagal menghubungi Resend API: %s', e)
        return False, str(e)


def send_password_reset_email(to_email, username, reset_url, lang='id', ttl_minutes=60):
    """Kirim email tautan reset password dengan template minimalis Qata."""
    safe_username = html.escape(str(username), quote=True)
    safe_url = html.escape(str(reset_url), quote=True)
    lang_code = (lang or 'id').strip().lower()

    if lang_code == 'en':
        subject = 'Reset your Qata password'
        heading = 'Reset your password'
        intro = f'Hi @{safe_username}, we received a request to reset the password for your Qata account.'
        cta_label = 'Set New Password'
        expiry_note = f'This link is valid for {ttl_minutes} minutes and can only be used once.'
        fallback_note = 'If the button above does not work, copy and open this link in your browser:'
        ignore_note = 'If you did not request a password reset, you can safely ignore this email.'
        text_body = (
            f'Hi @{username},\n\n'
            f'We received a request to reset the password for your Qata account.\n'
            f'Open the link below to set a new password (valid for {ttl_minutes} minutes, single-use):\n\n'
            f'{reset_url}\n\n'
            f'If you did not request this, you can safely ignore this email.\n'
        )
    else:
        subject = 'Atur ulang password akun Qata'
        heading = 'Atur ulang password'
        intro = f'Halo @{safe_username}, kami menerima permintaan untuk mengatur ulang password akun Qata Anda.'
        cta_label = 'Buat Password Baru'
        expiry_note = f'Tautan ini berlaku selama {ttl_minutes} menit dan hanya dapat digunakan satu kali.'
        fallback_note = 'Jika tombol di atas tidak berfungsi, salin dan buka tautan berikut di peramban Anda:'
        ignore_note = 'Jika Anda tidak meminta pengaturan ulang password, abaikan saja email ini.'
        text_body = (
            f'Halo @{username},\n\n'
            f'Kami menerima permintaan untuk mengatur ulang password akun Qata Anda.\n'
            f'Buka tautan berikut untuk membuat password baru (berlaku {ttl_minutes} menit, sekali pakai):\n\n'
            f'{reset_url}\n\n'
            f'Jika Anda tidak meminta pengaturan ulang password, abaikan saja email ini.\n'
        )

    html_body = f'''<!DOCTYPE html>
<html lang="{html.escape(lang_code, quote=True)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(subject)}</title>
</head>
<body style="margin:0;padding:32px 16px;background-color:#faf9f5;color:#1c1b18;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;line-height:1.6;">
  <div style="max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e6e3da;border-radius:8px;padding:32px 28px;">
    <p style="margin:0 0 20px;font-size:15px;font-weight:600;letter-spacing:0.02em;color:#1c1b18;">Qata</p>
    <h1 style="margin:0 0 14px;font-size:21px;font-weight:600;color:#1c1b18;">{heading}</h1>
    <p style="margin:0 0 20px;font-size:15px;color:#3a3832;">{intro}</p>
    <p style="margin:0 0 24px;">
      <a href="{safe_url}" style="display:inline-block;padding:11px 20px;background-color:#1c1b18;color:#faf9f5;text-decoration:none;border-radius:6px;font-size:14px;font-weight:500;">{cta_label}</a>
    </p>
    <p style="margin:0 0 14px;font-size:13px;color:#68645b;">{expiry_note}</p>
    <p style="margin:0 0 8px;font-size:13px;color:#68645b;">{fallback_note}</p>
    <p style="margin:0 0 20px;font-size:12px;word-break:break-all;color:#68645b;">
      <a href="{safe_url}" style="color:#4a4740;">{safe_url}</a>
    </p>
    <hr style="border:none;border-top:1px solid #ece9e0;margin:20px 0;">
    <p style="margin:0;font-size:12px;color:#8a8579;">{ignore_note}</p>
  </div>
</body>
</html>'''

    return send_email(
        to=to_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    )


def send_renewal_reminder_email(to_email, username, plan_tier, expires_at, days_left, renew_url, lang='id'):
    """Kirim email pengingat perpanjangan paket tahunan (H-30 / H-7 / H-1)."""
    safe_username = html.escape(str(username), quote=True)
    safe_tier = html.escape(str(plan_tier or 'premium').capitalize(), quote=True)
    safe_exp = html.escape(str(expires_at), quote=True)
    safe_url = html.escape(str(renew_url), quote=True)
    lang_code = (lang or 'id').strip().lower()

    if lang_code == 'en':
        subject = f'Your Qata {plan_tier.capitalize()} plan expires in {days_left} day(s)'
        heading = 'Plan renewal reminder'
        intro = (
            f'Hi @{safe_username}, your <strong>{safe_tier}</strong> annual plan '
            f'will expire in <strong>{days_left} day(s)</strong> (on {safe_exp}).'
        )
        detail = 'If not renewed before the expiration date, your account will automatically revert to the Free plan (your posts and blog remain safe).'
        cta_label = 'Renew Plan'
        text_body = (
            f'Hi @{username},\n\n'
            f'Your Qata {plan_tier.capitalize()} annual plan expires in {days_left} day(s) ({expires_at}).\n'
            f'Renew here: {renew_url}\n\n'
            f'If not renewed before expiration, your account will automatically revert to Free.\n'
        )
    else:
        subject = f'Pengingat: paket {plan_tier.capitalize()} Qata berakhir dalam {days_left} hari'
        heading = 'Pengingat perpanjangan paket'
        intro = (
            f'Halo @{safe_username}, masa aktif paket <strong>{safe_tier}</strong> tahunan Anda '
            f'akan berakhir dalam <strong>{days_left} hari</strong> (pada {safe_exp}).'
        )
        detail = 'Jika tidak diperpanjang sebelum tenggat waktu, akun otomatis kembali ke paket Gratis. Seluruh tulisan dan blog Anda tetap aman.'
        cta_label = 'Perpanjang Paket'
        text_body = (
            f'Halo @{username},\n\n'
            f'Paket {plan_tier.capitalize()} tahunan Qata Anda akan berakhir dalam {days_left} hari ({expires_at}).\n'
            f'Perpanjang di sini: {renew_url}\n\n'
            f'Jika tidak diperpanjang sebelum tenggat waktu, akun otomatis kembali ke paket Gratis.\n'
        )

    html_body = f'''<!DOCTYPE html>
<html lang="{html.escape(lang_code, quote=True)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(subject)}</title>
</head>
<body style="margin:0;padding:32px 16px;background-color:#faf9f5;color:#1c1b18;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;line-height:1.6;">
  <div style="max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e6e3da;border-radius:8px;padding:32px 28px;">
    <p style="margin:0 0 20px;font-size:15px;font-weight:600;letter-spacing:0.02em;color:#1c1b18;">Qata</p>
    <h1 style="margin:0 0 14px;font-size:21px;font-weight:600;color:#1c1b18;">{heading}</h1>
    <p style="margin:0 0 14px;font-size:15px;color:#3a3832;">{intro}</p>
    <p style="margin:0 0 22px;font-size:14px;color:#68645b;">{detail}</p>
    <p style="margin:0 0 20px;">
      <a href="{safe_url}" style="display:inline-block;padding:11px 20px;background-color:#1c1b18;color:#faf9f5;text-decoration:none;border-radius:6px;font-size:14px;font-weight:500;">{cta_label}</a>
    </p>
    <hr style="border:none;border-top:1px solid #ece9e0;margin:20px 0;">
    <p style="margin:0;font-size:12px;color:#8a8579;word-break:break-all;">{safe_url}</p>
  </div>
</body>
</html>'''

    return send_email(
        to=to_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Uji kirim email Qata melalui Resend API.')
    parser.add_argument('--to', required=True, help='Alamat email tujuan')
    parser.add_argument('--from', dest='from_addr', default=None, help='Alamat pengirim (opsional, default QATA_MAIL_FROM)')
    parser.add_argument('--subject', default='Uji Pengiriman Email Qata', help='Subjek email uji')
    args = parser.parse_args()

    ok, info = send_email(
        to=args.to,
        subject=args.subject,
        html_body=(
            '<p>Halo dari <strong>Qata</strong>!</p>'
            '<p>Konfigurasi pengiriman email melalui Resend API berhasil.</p>'
        ),
        text_body='Halo dari Qata! Konfigurasi pengiriman email melalui Resend API berhasil.',
        from_addr=args.from_addr,
    )
    if ok:
        print(f'Email berhasil dikirim. Resend ID: {info}')
        sys.exit(0)
    else:
        print(f'Gagal mengirim email: {info}', file=sys.stderr)
        sys.exit(1)
