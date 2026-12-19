"""Local IP-to-region lookup. The visitor address is never sent to a provider."""
from ipaddress import ip_address
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import threading

_lock = threading.Lock()
_reader = None
_signature = None


def address(value):
    try:
        ip = ip_address(value)
        return getattr(ip, 'ipv4_mapped', None) or ip
    except ValueError:
        return None


def _locate(ip):
    global _reader, _signature
    path = os.environ.get('TEAMAGENT_GEOIP_DB', '')
    if not path:
        return {}
    try:
        stat = os.stat(path)
        signature = (path, stat.st_ino, stat.st_mtime_ns)
        with _lock:
            if _signature != signature:
                import maxminddb
                reader = maxminddb.open_database(path)
                if _reader:
                    _reader.close()
                _reader, _signature = reader, signature
            return _reader.get(str(ip)) or {}
    except (ImportError, OSError, ValueError):
        return {}


def _name(item):
    names = item.get('names', {})
    return str(names.get('zh-CN') or names.get('en') or item.get('iso_code') or '')[:100]


def _key(value):
    return ''.join(char for char in value.casefold() if char.isalnum())


@lru_cache(maxsize=1)
def _china():
    source = Path(__file__).with_name('china_regions.json')
    return json.loads(source.read_text(encoding='utf-8'))['provinces']


def _matches(record, name, short=False):
    label, roman = record[:2]
    aliases = [label, roman]
    if short:
        suffix = re.search(r'(?:区|县|市|省|地区|盟)$', label)
        if suffix:
            endings = ('diqu', 'qu', 'xian', 'shi', 'sheng', 'meng')
            aliases.append(label[:suffix.start()])
            aliases.extend(roman[:-len(ending)] for ending in endings if roman.endswith(ending))
    return _key(name) in map(_key, aliases)


@lru_cache(maxsize=128)
def _province(name):
    aliases = {'innermongolia': '内蒙古自治区', 'neimenggu': '内蒙古自治区',
               'guangxi': '广西壮族自治区', 'ningxia': '宁夏回族自治区',
               'xinjiang': '新疆维吾尔自治区', 'tibet': '西藏自治区', 'xizang': '西藏自治区'}
    name = aliases.get(_key(name), name)
    return next((entry for entry in _china() if _matches(entry, name, short=True)), None)


def province_label(country, name):
    province = _province(name) if country == 'CN' else None
    return province[0] if province else name


@lru_cache(maxsize=2048)
def _china_city(province_name, city, district):
    province = _province(province_name)
    if not province:
        return city, district
    cities = province[2]
    # DB-IP puts the administrative unit in parentheses for some localities.
    locality, sep, qualifier = city.rstrip(')').rpartition('(')
    candidate = district or (qualifier.strip() if sep else city)
    matches = [(parent[0], entry[0]) for parent in cities for entry in parent[2]
               if candidate and _matches(entry, candidate, short=bool(district))]
    city_label = next((entry[0] for entry in cities if _matches(entry, city, short=True)), '')
    if city_label and not district:
        return city_label, ''
    if city_label:
        matches = [match for match in matches if match[0] == city_label]
    if len(matches) == 1:
        return matches[0]
    return city_label or (locality.strip() if sep else city), district


def region(ip):
    if ip is None or not ip.is_global:
        return ('', '', '', '', '', '')
    data = _locate(ip)
    country = data.get('country', {})
    subdivision = (data.get('subdivisions') or [{}])[0]
    code = str(country.get('iso_code', ''))[:2]
    region_name = _name(subdivision)
    region_id = str(subdivision.get('iso_code') or region_name)[:100] if code else ''
    city = _name(data.get('city') or {}) if region_id else ''
    district = _name(data.get('district') or {}) if city else ''
    if code == 'CN' and city:
        city, district = _china_city(region_name, city, district)
    return code, region_id, _name(country), region_name if code else '', city, district
