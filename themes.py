"""Registry tema blog Qata (sumber kebenaran tunggal untuk daftar & validasi tema)."""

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
