"""Build traffic map assets from cnmaps-data 1.1.2 and Natural Earth 5.1.1 (Shapely 2, pycountry, pyshp)."""

import argparse
from collections import defaultdict
import json
from math import cos, radians, sin
from pathlib import Path
import re
import sqlite3
from zipfile import ZipFile

import numpy as np
import shapefile
from pycountry import countries
from shapely import MultiPolygon, Polygon, from_geojson, make_valid, simplify, transform, union_all
from shapely.geometry import shape


DATA = 'cnmaps_data/data/'
OUTPUT = Path(__file__).resolve().parents[1] / 'hub/web/traffic-map'
N = (sin(radians(25)) + sin(radians(47))) / 2
C = cos(radians(25)) ** 2 + 2 * N * sin(radians(25))
SHORT_NAMES = {
    '内蒙古自治区': '内蒙古', '广西壮族自治区': '广西', '宁夏回族自治区': '宁夏',
    '西藏自治区': '西藏', '新疆维吾尔自治区': '新疆',
}


def albers(points):
    lng, lat = points.T
    radius = np.rad2deg(np.sqrt(C - 2 * N * np.sin(np.deg2rad(lat))) / N)
    theta = N * np.deg2rad(lng - 105)
    return np.column_stack((radius * np.sin(theta), radius * np.cos(theta)))


def equal_earth(points):
    lng, lat = np.deg2rad(points).T
    axis = np.sqrt(3) / 2
    theta = np.arcsin(axis * np.sin(lat))
    t2 = theta ** 2
    a, b, c, d = 1.340264, -.081106, .000893, .003796
    x = lng * np.cos(theta) / (axis * (a + 3 * b * t2 + t2 ** 3 * (7 * c + 9 * d * t2)))
    y = -theta * (a + b * t2 + t2 ** 3 * (c + d * t2))
    return np.column_stack((x, y))


def local_projection(origin):
    lon0, lat0 = np.deg2rad(origin)
    sin0, cos0 = np.sin(lat0), np.cos(lat0)

    def project(points):
        lon, lat = np.deg2rad(points).T
        dx = lon - lon0
        sinlat, coslat = np.sin(lat), np.cos(lat)
        factor = np.sqrt(2 / np.maximum(1e-12, 1 + sin0 * sinlat + cos0 * coslat * np.cos(dx)))
        return np.rad2deg(np.column_stack((
            factor * coslat * np.sin(dx), factor * (sin0 * coslat * np.cos(dx) - cos0 * sinlat),
        )))

    return project


def points(sequence):
    return [round(coord, 4) for pair in sequence for coord in pair]


def feature(code, name, geometry, tolerance):
    geometry = simplify(geometry, tolerance=tolerance, preserve_topology=True)
    polygons = geometry.geoms if geometry.geom_type == 'MultiPolygon' else [geometry]
    center = max(polygons, key=lambda item: item.area).representative_point()
    rings = [points(ring.coords) for poly in polygons for ring in (poly.exterior, *poly.interiors)]
    short = SHORT_NAMES.get(name) or re.sub(r'(特别行政区|地区|省|市)$', '', name)
    return dict(code=code, name=name, short=short, label=points([center.coords[0]]),
                bounds=[round(value, 4) for value in geometry.bounds], rings=rings)


def bounds(shapes):
    return [
        round(min(s.bounds[0] for s in shapes), 4), round(min(s.bounds[1] for s in shapes), 4),
        round(max(s.bounds[2] for s in shapes), 4), round(max(s.bounds[3] for s in shapes), 4),
    ]


def save(name, data):
    (OUTPUT / name).write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n',
                               encoding='utf-8')


def remove_tiny_parts(geometry, minimum_area):
    polygons = list(geometry.geoms) if geometry.geom_type == 'MultiPolygon' else [geometry]
    largest = max(polygons, key=lambda polygon: polygon.area)
    # Remove subpixel islands and holes while keeping the largest land area of every region.
    return MultiPolygon([
        Polygon(polygon.exterior, [ring for ring in polygon.interiors if Polygon(ring).area >= minimum_area])
        for polygon in polygons if polygon is largest or polygon.area >= minimum_area
    ])


def country_land(archive, db, admin0):
    def land(path):
        return from_geojson(archive.read(DATA + 'datasets/' + path).decode())

    areas = []
    for iso3, name, path in db.execute(
        "SELECT iso3,country,path FROM administrative "
        "WHERE source='世界银行' AND level='国' AND kind='陆地' ORDER BY iso3"
    ):
        country = countries.get(alpha_3=iso3)
        code = country.alpha_2 if country else {'XKX': 'XK'}.get(iso3, iso3)
        areas.append((code, name, land(path)))
    # Keep DB-IP's existing geography groups addressable without overlapping their fills.
    separate = [(iso2, name, land(f'administrative/amap/land/{adcode}.geojson'))
                for iso2, name, adcode in [('HK', '香港', '810000'), ('MO', '澳门', '820000'),
                                            ('TW', '台湾', '710000')]]
    china = land('administrative/amap/land/100000.geojson')
    china = make_valid(china).difference(union_all([make_valid(area[2]) for area in separate]))
    areas += [('CN', '中国', china), *separate]
    existing = {code for code, _, _ in areas}
    with shapefile.Reader(str(admin0)) as reader:
        for entry in reader.iterShapeRecords():
            record = entry.record
            code = record.ISO_A2_EH
            if re.fullmatch(r'[A-Z]{2}', code) and code not in existing:
                areas.append((code, record.NAME_ZH or record.ADMIN, shape(entry.shape.__geo_interface__)))
                existing.add(code)
    return areas


def build_world(areas):
    projected = [(code, name, remove_tiny_parts(transform(geometry, equal_earth), .000004))
                 for code, name, geometry in areas]
    save('world.json', dict(world=True, bounds=bounds([shape for _, _, shape in projected]),
                            features=[feature(code, name, shape, .0018) for code, name, shape in projected]))


def load_subdivisions(admin1, country_codes):
    locations = defaultdict(lambda: defaultdict(list))
    with shapefile.Reader(str(admin1)) as reader:
        for entry in reader.iterShapeRecords():
            record = entry.record
            unit = countries.get(alpha_3=record.gu_a3)
            country = unit.alpha_2 if unit and unit.alpha_2 in country_codes else record.iso_a2
            if country not in country_codes or country in ('CN', 'AQ'):
                continue
            key = record.iso_3166_2 if record.iso_3166_2.startswith(country + '-') else record.adm1_code
            label = record.name_zh or record.name_en or record.name
            if label:
                aliases = {label, record.name, record.name_en, record.name_local, record.gn_name, record.woe_name,
                           *re.split(r'[|;]', record.name_alt)}
                locations[country][key].append((label, aliases - {''}, shape(entry.shape.__geo_interface__)))
    return locations


def build_country_maps(areas, admin1):
    directory = OUTPUT / 'countries'
    directory.mkdir(exist_ok=True)
    locations = load_subdivisions(admin1, {code for code, _, _ in areas})
    for code, name, country in areas:
        if not re.fullmatch(r'[A-Z]{2}', code) or code == 'CN':
            continue
        polygons = list(country.geoms) if country.geom_type == 'MultiPolygon' else [country]
        center = max(polygons, key=lambda polygon: polygon.area).representative_point().coords[0]
        if code == 'AQ':
            center = (0, -90)
        project = local_projection(center)
        outline = transform(country, project)
        left, top, right, bottom = outline.bounds
        extent = max(right - left, bottom - top)
        tolerance = max(.00003, extent / 1200)
        outline = remove_tiny_parts(outline, tolerance ** 2 / 3)
        divisions = []
        for key, features in locations[code].items():
            label = max(features, key=lambda part: part[2].area)[0]
            aliases = sorted(set().union(*(part[1] for part in features)))
            parts = [make_valid(transform(part[2], project)) for part in features]
            geometry = union_all(parts) if len(parts) > 1 else parts[0]
            if geometry.geom_type not in ('Polygon', 'MultiPolygon'):
                polygons = [part for part in geometry.geoms if part.geom_type == 'Polygon']
                if not polygons:
                    continue
                geometry = MultiPolygon(polygons)
            area = feature(key, label, remove_tiny_parts(geometry, tolerance ** 2 / 3), tolerance)
            divisions.append(dict(area, aliases=aliases))
        save(f'countries/{code}.json', dict(bounds=bounds([outline]), features=divisions,
                                            outline=feature(code, name, outline, tolerance)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wheel', type=Path)
    parser.add_argument('--world-only', action='store_true', help='Skip rebuilding the detailed China layers')
    parser.add_argument('--admin0', type=Path, required=True, help='Natural Earth admin-0 countries ZIP')
    parser.add_argument('--admin1', type=Path, required=True, help='Natural Earth admin-1 states and provinces ZIP')
    args = parser.parse_args()
    OUTPUT.mkdir(exist_ok=True)
    with ZipFile(args.wheel) as archive, sqlite3.connect(':memory:') as db:
        db.deserialize(archive.read(DATA + 'index/administrative.db'))
        areas = country_land(archive, db, args.admin0)
        build_world(areas)
        build_country_maps(areas, args.admin1)
        if args.world_only:
            return
        provinces, cities, districts = {}, defaultdict(dict), defaultdict(list)
        for province, city, district, path, level in db.execute(
            "SELECT province,city,district,path,level FROM administrative "
            "WHERE source='高德' AND kind='陆地' AND level IN ('省','市','区县') ORDER BY path"
        ):
            code = Path(path).stem
            original = from_geojson(archive.read(DATA + 'datasets/' + path).decode())
            geometry = transform(original, albers)
            if level == '省':
                provinces[province] = (code, geometry, original)
            elif level == '市':
                cities[province][city] = (code, geometry)
            else:
                districts[(province, city)].append((code, district, geometry))

        national = []
        mainland = []
        for name, (code, geometry, original) in provinces.items():
            national.append(feature(code, name, geometry, .045))
            # Fit the main view to mainland and nearby islands. The sea inset shows the southern extent.
            polygons = original.geoms if original.geom_type == 'MultiPolygon' else [original]
            mainland.append(transform(MultiPolygon([p for p in polygons if p.bounds[3] >= 17.5]), albers))
            city_features, district_layers = [], {}
            for city, (city_code, city_geometry) in cities[name].items():
                city_features.append(feature(city_code, city, city_geometry, .011))
                children = districts[(name, city)]
                if children and not (len(children) == 1 and children[0][0] == city_code):
                    shapes = [child[2] for child in children]
                    extent = bounds(shapes)
                    tolerance = max(.0004, max(extent[2] - extent[0], extent[3] - extent[1]) / 1300)
                    district_layers[city_code] = dict(
                        bounds=extent,
                        features=[feature(child_code, child, shape, tolerance) for child_code, child, shape in children],
                    )
            save(code + '.json', dict(cities=dict(bounds=bounds([geometry]), features=city_features),
                                      districts=district_layers))
        maritime = transform(from_geojson(archive.read(
            DATA + 'datasets/administrative/amap/maritime/100000.geojson').decode()), albers)
        save('china.json', dict(bounds=bounds(mainland), features=national, inset=dict(
            bounds=bounds([maritime]), lines=[points(line.coords) for line in maritime.geoms],
        )))
        license_path = next(name for name in archive.namelist() if name.endswith('/licenses/LICENSE'))
        (OUTPUT / 'LICENSE.txt').write_bytes(archive.read(license_path))


if __name__ == '__main__':
    main()
