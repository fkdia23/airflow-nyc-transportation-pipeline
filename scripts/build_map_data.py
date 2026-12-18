#!/usr/bin/env python3
"""Prépare site/data/map.json, les données de la carte interactive des zones couvertes.

- Zones : contours officiels des zones de taxi (TLC), les mêmes que ceux lus par le DAG.
- Stations : stations de départ des trajets Citi Bike de 2019, avec l'échantillon de
  services/citibike_db/postgres-init.sh (une ligne sur huit, 15 colonnes, sans NULL). C'est la
  définition de docs/couverture-zones.png : les deux cartes affichent les mêmes totaux.

Le résultat est enregistré dans le dépôt : ces données de 2019 ne changent pas, le script n'est
donc à relancer que pour modifier la carte. Il lit environ 860 Mo.

Usage : pip install pyshp pyproj shapely, puis python3 scripts/build_map_data.py
"""
import collections
import csv
import io
import json
import pathlib
import re
import time
import urllib.request
import zipfile
import zlib
from concurrent.futures import ProcessPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "site" / "data" / "map.json"

ZONES_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zones.zip"
CITIBIKE_URL = "https://s3.amazonaws.com/tripdata/2019-citibike-tripdata.zip"

WIDTH = 1000  # largeur de la carte, en unités SVG
SIMPLIFY_FEET = 120  # précision des contours ; les zones sont en pieds (EPSG:2263)


def fetch(url, start=None, end=None, attempts=4):
    """Télécharge un fichier, ou une plage d'octets, avec quelques nouvelles tentatives."""
    headers = {} if start is None else {"Range": f"bytes={start}-{end}"}
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(2 * (attempt + 1))


def list_members():
    """Liste les CSV mensuels de l'archive en ne lisant que son index, placé à la fin."""
    request = urllib.request.Request(CITIBIKE_URL, method="HEAD")
    with urllib.request.urlopen(request, timeout=60) as response:
        size = int(response.headers["Content-Length"])
    tail_size = 1 << 20
    # L'index donne des positions absolues : des zéros remplacent le début du fichier
    tail = fetch(CITIBIKE_URL, size - tail_size, size - 1)
    eocd = tail.rfind(b"PK\x05\x06")
    index_size = int.from_bytes(tail[eocd + 12:eocd + 16], "little")
    index = tail[eocd - index_size:eocd]
    members = []
    position = 0
    while index[position:position + 4] == b"PK\x01\x02":
        def number(offset, length):
            return int.from_bytes(index[position + offset:position + offset + length], "little")
        name_size, extra_size, comment_size = number(28, 2), number(30, 2), number(32, 2)
        name = index[position + 46:position + 46 + name_size].decode("utf-8")
        if re.match(r"^2019-citibike-tripdata/.*\.csv$", name):
            members.append((name, number(42, 4), number(20, 4)))
        position += 46 + name_size + extra_size + comment_size
    return members


def read_rows(member):
    """Lit un CSV mensuel de l'archive et renvoie les lignes de l'échantillon du projet."""
    name, offset, compressed_size = member
    header = fetch(CITIBIKE_URL, offset, offset + 29)
    start = offset + 30 + int.from_bytes(header[26:28], "little") + int.from_bytes(header[28:30], "little")
    text = zlib.decompress(fetch(CITIBIKE_URL, start, start + compressed_size - 1), -zlib.MAX_WBITS)

    for number, line in enumerate(io.BytesIO(text), start=1):
        # Mêmes règles que postgres-init.sh : awk 'NF == 15 && NR % 8 == 0', puis grep -v NULL
        if number % 8 or line.count(b",") != 14 or b"NULL" in line:
            continue
        yield next(csv.reader([line.decode("utf-8")]))


def read_member(member):
    """Compte les départs par station dans un CSV : {id: {(nom, latitude, longitude): nombre}}."""
    stations = collections.defaultdict(collections.Counter)
    for row in read_rows(member):
        station_id, station_name, lat, lon = row[3:7]
        if not (station_id and lat and lon):
            continue  # valeur absente dans le fichier, NULL dans PostgreSQL
        key = int(re.sub(r"\.0$", "", station_id))
        stations[key][(station_name, float(lat), float(lon))] += 1
    return {key: dict(counter) for key, counter in stations.items()}


def load_stations(workers=6):
    """Renvoie {id: (nom, latitude, longitude)}, avec la position la plus fréquente de l'année."""
    totals = collections.defaultdict(collections.Counter)
    members = list_members()
    with ProcessPoolExecutor(workers) as pool:
        for member, stations in zip(members, pool.map(read_member, members)):
            print(f"  {member[0]} : {len(stations)} stations", flush=True)
            for key, counter in stations.items():
                totals[key].update(counter)
    return {key: counter.most_common(1)[0][0] for key, counter in sorted(totals.items())}


def load_zones():
    """Renvoie [(identifiant, nom, arrondissement, géométrie)] dans la projection d'origine."""
    import shapefile
    from shapely.geometry import shape

    archive = zipfile.ZipFile(io.BytesIO(fetch(ZONES_URL)))
    parts = {ext: io.BytesIO(archive.read(f"taxi_zones/taxi_zones.{ext}")) for ext in ("shp", "shx", "dbf")}
    zones = []
    for item in shapefile.Reader(**parts).iterShapeRecords():
        record = item.record.as_dict()
        geometry = shape(item.shape.__geo_interface__)
        zones.append((int(record["LocationID"]), record["zone"], record["borough"], geometry.buffer(0)))
    return zones


def build(zones, stations):
    import shapely
    from pyproj import Transformer

    geometries = [zone[3] for zone in zones]
    tree = shapely.STRtree(geometries)
    to_feet = Transformer.from_crs("EPSG:4326", "EPSG:2263", always_xy=True)
    # Simplifie les frontières communes une seule fois, pour ne pas créer de trous entre les zones
    simplified = shapely.coverage_simplify(geometries, SIMPLIFY_FEET)

    min_x, min_y, max_x, max_y = shapely.total_bounds(simplified)
    scale = WIDTH / (max_x - min_x)

    def project(x, y):
        return round((x - min_x) * scale, 1), round((max_y - y) * scale, 1)

    def path(geometry):
        rings = []
        for polygon in getattr(geometry, "geoms", [geometry]):
            for ring in (polygon.exterior, *polygon.interiors):
                points = [project(x, y) for x, y in ring.coords[:-1]]
                points = [p for i, p in enumerate(points) if p != points[i - 1]]
                if len(points) > 2:
                    rings.append("M" + "L".join(f"{x:g},{y:g}" for x, y in points) + "Z")
        return "".join(rings)

    located = []
    counts = collections.Counter()
    for name, lat, lon in stations.values():
        x, y = to_feet.transform(lon, lat)
        matches = tree.query(shapely.Point(x, y), predicate="within")
        if len(matches) == 0:
            continue  # hors des zones de taxi, donc absente de la comparaison
        zone_index = int(matches[0])
        counts[zone_index] += 1
        located.append([*project(x, y), zone_index, name])

    return {
        "width": WIDTH,
        "height": round((max_y - min_y) * scale),
        "zones": [
            {"id": zone_id, "name": name, "borough": borough, "stations": counts[index], "path": path(simplified[index])}
            for index, (zone_id, name, borough, _) in enumerate(zones)
        ],
        "stations": located,
    }


def main():
    print("Lecture des stations Citi Bike de 2019...")
    stations = load_stations()
    data = build(load_zones(), stations)
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    covered = sum(1 for zone in data["zones"] if zone["stations"])
    print(f"{OUTPUT.relative_to(ROOT)} : {len(data['zones'])} zones, dont {covered} couvertes, "
          f"et {len(data['stations'])} stations")


if __name__ == "__main__":
    main()
