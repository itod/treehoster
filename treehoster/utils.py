import os, math, datetime
import regex as re

from django.conf import settings
from django.utils import formats
from django.utils.dateformat import format, time_format
from dateparser import parse as ParseDate


FUTURE = datetime.date(year=datetime.MAXYEAR, month=1, day=1)


def md5_hash(string):
    import hashlib
    string = string.strip().lower().encode('utf-8')
    res = hashlib.md5(string).hexdigest()
    return res


def load_dot_env():
    import dotenv
    file_name = '.env'
    file_path = os.path.join(settings.BASE_DIR, file_name)
    # print('path %s' % (file_path))
    assert os.path.isfile(file_path)
    dotenv.load_dotenv(dotenv_path=file_path, verbose=True, override=True)


def count_bits(n):
    return int(math.log2(n)+1)


def is_power_of_two(n):
    if n == 0:
        return False
    return (math.ceil(math.log2(n)) == math.floor(math.log2(n)))


def trees_parse_date(string):
    date = None
    if string:
        current_year = datetime.date.today().year
        circa_regex = re.compile(r'(Circa|Cir|Ung|Ungefähr|Etw?a?|Abt|About|Bef|Before|Aft|After)\.?', flags=re.I)
        string = circa_regex.sub('', string).strip()
        date = ParseDate(string, settings={
            'PREFER_DAY_OF_MONTH': 'first',
            'PREFER_DATES_FROM': 'past',
            'RELATIVE_BASE': datetime.datetime(current_year, 1, 1),
        })
    return date


def normalize_date_text(date_text):
    """Strip leading zeros from single-digit days (e.g. '05 Apr 1870' -> '5 Apr 1870')."""
    if not date_text:
        return date_text
    return re.sub(r'(?<![0-9-])0([1-9])(?=\s+[A-Za-z])', r'\1', date_text.strip())


def trees_format_datetime(value):
    fmt = 'j M Y, P T'
    if value in (None, ''):
        return ''
    try:
        return formats.date_format(value, fmt)
    except AttributeError:
        try:
            return format(value, fmt)
        except AttributeError:
            return ''


def trees_format_date(value):
    fmt = 'j M Y'
    if value in (None, ''):
        return ''
    try:
        return formats.date_format(value, fmt)
    except AttributeError:
        try:
            return format(value, fmt)
        except AttributeError:
            return ''


def trees_format_time(value):
    fmt = 'P T'
    if value in (None, ''):
        return ''
    try:
        return formats.time_format(value, fmt)
    except (AttributeError, TypeError):
        try:
            return time_format(value, fmt)
        except (AttributeError, TypeError):
            return ''
