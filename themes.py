"""Registry tema blog Qata (sumber kebenaran tunggal untuk daftar & validasi tema)."""

import hashlib
import re

MAX_CUSTOM_CSS_BYTES = 25 * 1024  # 25 KB batas maksimum custom CSS per pengguna

_CSS_COMMENT_RE = re.compile(r'/\*.*?\*/', re.DOTALL)
_CSS_IMPORT_RE = re.compile(r'@import\b', re.IGNORECASE)
_CSS_URL_RE = re.compile(r'url\s*\(', re.IGNORECASE)
_CSS_FORBIDDEN_SYNTAX_RE = re.compile(r'expression\s*\(|javascript:|</style', re.IGNORECASE)

THEMES = [
    {
        'id': 'light',
        'category': 'standard',
        'name_key': 'theme.light.name',
        'desc_key': 'theme.light.desc',
        'css_file': None,
    },
    {
        'id': 'dark',
        'category': 'standard',
        'name_key': 'theme.dark.name',
        'desc_key': 'theme.dark.desc',
        'css_file': None,
    },
    {
        'id': 'sepia',
        'category': 'standard',
        'name_key': 'theme.sepia.name',
        'desc_key': 'theme.sepia.desc',
        'css_file': None,
    },
    {
        'id': 'forest',
        'category': 'standard',
        'name_key': 'theme.forest.name',
        'desc_key': 'theme.forest.desc',
        'css_file': None,
    },
    {
        'id': 'koran',
        'category': 'editorial',
        'name_key': 'theme.koran.name',
        'desc_key': 'theme.koran.desc',
        'css_file': 'themes/koran.css',
    },
    {
        'id': 'murni',
        'category': 'editorial',
        'name_key': 'theme.murni.name',
        'desc_key': 'theme.murni.desc',
        'css_file': 'themes/murni.css',
    },
    {
        'id': 'poster',
        'category': 'editorial',
        'name_key': 'theme.poster.name',
        'desc_key': 'theme.poster.desc',
        'css_file': 'themes/poster.css',
    },
    {
        'id': 'mesin-tik',
        'category': 'editorial',
        'name_key': 'theme.mesin-tik.name',
        'desc_key': 'theme.mesin-tik.desc',
        'css_file': 'themes/mesin-tik.css',
    },
    {
        'id': 'klasik',
        'category': 'editorial',
        'name_key': 'theme.klasik.name',
        'desc_key': 'theme.klasik.desc',
        'css_file': 'themes/klasik.css',
    },
    {
        'id': 'layar-penuh',
        'category': 'editorial',
        'name_key': 'theme.layar-penuh.name',
        'desc_key': 'theme.layar-penuh.desc',
        'css_file': 'themes/layar-penuh.css',
    },
    {
        'id': 'embun',
        'category': 'editorial',
        'name_key': 'theme.embun.name',
        'desc_key': 'theme.embun.desc',
        'css_file': 'themes/embun.css',
    },
]

VALID_THEMES = tuple(item['id'] for item in THEMES)
_THEMES_BY_ID = {item['id']: item for item in THEMES}
CUSTOM_THEME_CSS = {item['id']: item['css_file'] for item in THEMES if item['css_file']}


def resolve_theme(value):
    """Kembalikan ID tema yang valid atau fallback ke 'light'."""
    if value in _THEMES_BY_ID:
        return value
    return 'light'


def get_theme(theme_id):
    """Ambil metadata tema berdasarkan ID, fallback ke 'light'."""
    return _THEMES_BY_ID.get(theme_id, _THEMES_BY_ID['light'])


def custom_css_hash(css):
    """Kembalikan hash pendek SHA-256 untuk cache-busting custom CSS."""
    return hashlib.sha256((css or '').encode('utf-8')).hexdigest()[:10]


def validate_custom_css(raw_css):
    """Validasi custom CSS pengguna. Kembalikan (css_bersih, error_i18n_key)."""
    css = (raw_css or '').strip()
    if not css:
        return '', None

    if len(css.encode('utf-8')) > MAX_CUSTOM_CSS_BYTES:
        return None, 'themes.err_css_too_large'

    stripped = _CSS_COMMENT_RE.sub('', css)
    for sample in (css, stripped):
        if _CSS_IMPORT_RE.search(sample):
            return None, 'themes.err_css_forbidden_import'
        if _CSS_URL_RE.search(sample):
            return None, 'themes.err_css_forbidden_url'
        if _CSS_FORBIDDEN_SYNTAX_RE.search(sample):
            return None, 'themes.err_css_forbidden_syntax'

    return css, None
