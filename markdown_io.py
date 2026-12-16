import io
import os
import re
import zipfile
from datetime import datetime, timezone

MAX_IMPORT_UPLOAD_SIZE = 5 * 1024 * 1024  # 5 MB batas unggahan
MAX_IMPORT_UNCOMPRESSED_SIZE = 10 * 1024 * 1024  # 10 MB total konten ZIP
MAX_SINGLE_MD_SIZE = 512 * 1024  # 512 KB per file Markdown
MAX_IMPORT_FILES = 100
ALLOWED_MD_EXTS = ('.md', '.markdown')

_FRONTMATTER_KEYS = {'title', 'slug', 'date', 'published_at', 'created_at', 'status'}
_H1_RE = re.compile(r'^#\s+(.+?)\s*#*\s*$')
_DATE_PREFIX_RE = re.compile(r'^\d{4}-\d{2}-\d{2}-')
_ISO_DATE_PREFIX_RE = re.compile(r'^(\d{4}-\d{2}-\d{2})')


def _unquote_yaml_value(raw_val):
    val = raw_val.strip()
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        inner = val[1:-1]
        return inner.replace('\\"', '"').replace('\\\\', '\\').strip()
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        inner = val[1:-1]
        return inner.replace("''", "'").strip()
    return val


def parse_import_date(value):
    """Parse tanggal dari frontmatter ke string UTC 'YYYY-MM-DD HH:MM:SS'."""
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None

    iso_candidate = raw[:-1] + '+00:00' if raw.endswith(('Z', 'z')) else raw
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt.strftime('%Y-%m-%d %H:%M:%S')
    except ValueError:
        pass

    for fmt in (
        '%Y-%m-%d %H:%M:%S',
        '%Y-%m-%d %H:%M',
        '%Y-%m-%d',
        '%Y/%m/%d %H:%M:%S',
        '%Y/%m/%d',
    ):
        try:
            dt = datetime.strptime(raw, fmt)
            return dt.strftime('%Y-%m-%d %H:%M:%S')
        except ValueError:
            continue

    return None


def _title_from_filename(filename):
    if not filename:
        return ''
    stem = os.path.splitext(os.path.basename(filename))[0]
    stem = _DATE_PREFIX_RE.sub('', stem)
    return re.sub(r'[-_]+', ' ', stem).strip()


def parse_markdown_document(raw_text, fallback_filename=''):
    """Parse teks Markdown (dengan frontmatter opsional) menjadi metadata & konten."""
    text = (raw_text or '').lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    lines = text.split('\n')

    meta = {}
    body_start_idx = 0

    if lines and lines[0].strip() == '---':
        for idx in range(1, len(lines)):
            marker = lines[idx].strip()
            if marker in ('---', '...'):
                for fm_line in lines[1:idx]:
                    stripped = fm_line.strip()
                    if not stripped or stripped.startswith('#') or ':' not in stripped:
                        continue
                    key, val = stripped.split(':', 1)
                    key_norm = key.strip().lower()
                    if key_norm in _FRONTMATTER_KEYS:
                        meta[key_norm] = _unquote_yaml_value(val)
                body_start_idx = idx + 1
                break

    body = '\n'.join(lines[body_start_idx:]).strip()

    title = (meta.get('title') or '').strip()
    if not title and body:
        body_lines = body.split('\n')
        match = _H1_RE.match(body_lines[0].strip())
        if match:
            title = match.group(1).strip()
            body = '\n'.join(body_lines[1:]).strip()

    if not title:
        title = _title_from_filename(fallback_filename)

    raw_date = meta.get('published_at') or meta.get('date') or meta.get('created_at') or ''
    parsed_date = parse_import_date(raw_date)

    return {
        'title': title,
        'slug': (meta.get('slug') or '').strip(),
        'date': parsed_date,
        'content': body,
    }


def _is_safe_zip_member(raw_name):
    normalized = raw_name.replace('\\', '/')
    if not normalized or normalized.startswith('/'):
        return False
    parts = [p for p in normalized.split('/') if p]
    if not parts:
        return False
    for part in parts:
        if part == '__MACOSX' or part == '..' or part.startswith('.'):
            return False
    return True


def extract_markdown_sources(filename, file_bytes):
    """Ekstrak daftar (nama_file, teks_markdown) dari file .md/.markdown atau .zip."""
    if len(file_bytes) > MAX_IMPORT_UPLOAD_SIZE:
        raise ValueError('too_large')

    lower_name = (filename or '').strip().lower()
    if lower_name.endswith(ALLOWED_MD_EXTS):
        if len(file_bytes) > MAX_SINGLE_MD_SIZE:
            raise ValueError('too_large')
        text = file_bytes.decode('utf-8-sig', errors='replace')
        return [(os.path.basename(filename), text)]

    if not lower_name.endswith('.zip'):
        raise ValueError('unsupported_ext')

    try:
        zf = zipfile.ZipFile(io.BytesIO(file_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError('invalid_zip') from exc

    sources = []
    total_uncompressed = 0

    with zf:
        infos = sorted(zf.infolist(), key=lambda item: item.filename)
        for info in infos:
            if info.is_dir():
                continue
            if not _is_safe_zip_member(info.filename):
                continue
            base_name = os.path.basename(info.filename.replace('\\', '/'))
            if not base_name.lower().endswith(ALLOWED_MD_EXTS):
                continue

            if len(sources) >= MAX_IMPORT_FILES:
                raise ValueError('too_many_files')
            if info.file_size > MAX_SINGLE_MD_SIZE:
                raise ValueError('too_large')
            if total_uncompressed + info.file_size > MAX_IMPORT_UNCOMPRESSED_SIZE:
                raise ValueError('too_large')

            data = zf.read(info.filename)
            if len(data) > MAX_SINGLE_MD_SIZE:
                raise ValueError('too_large')
            total_uncompressed += len(data)
            if total_uncompressed > MAX_IMPORT_UNCOMPRESSED_SIZE:
                raise ValueError('too_large')

            sources.append((base_name, data.decode('utf-8-sig', errors='replace')))

    return sources


def format_markdown_export(post):
    """Format baris postingan menjadi file Markdown ber-frontmatter YAML."""
    title = (post['title'] or '').replace('\\', '\\\\').replace('"', '\\"')
    slug = post['slug'] or ''
    status = post['status'] or 'draft'
    date_str = post['published_at'] or post['created_at'] or ''
    content = (post['content'] or '').rstrip()

    lines = [
        '---',
        f'title: "{title}"',
        f'slug: {slug}',
        f'status: {status}',
    ]
    if date_str:
        lines.append(f'date: {date_str}')
    lines.append('---')
    lines.append('')
    if content:
        lines.append(content)
    return '\n'.join(lines) + '\n'


def build_export_filename(post, used_names):
    """Buat nama file unik YYYY-MM-DD-slug.md untuk arsip ekspor."""
    date_source = (post['published_at'] or post['created_at'] or '').strip()
    date_match = _ISO_DATE_PREFIX_RE.match(date_source)
    date_prefix = f'{date_match.group(1)}-' if date_match else ''

    raw_slug = (post['slug'] or '').strip()
    safe_slug = re.sub(r'[^a-zA-Z0-9_-]+', '-', raw_slug).strip('-')
    if not safe_slug:
        safe_slug = f"post-{post['id']}"

    stem = f'{date_prefix}{safe_slug}'
    candidate = f'{stem}.md'
    counter = 2
    while candidate in used_names:
        candidate = f'{stem}-{counter}.md'
        counter += 1
    used_names.add(candidate)
    return candidate
