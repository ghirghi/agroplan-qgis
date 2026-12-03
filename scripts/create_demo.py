"""Generate small synthetic demo inputs using the standard library only."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / 'examples'
CRS = {'type': 'name', 'properties': {'name': 'EPSG:31983'}}


def save_collection(name, features):
    collection = {'type': 'FeatureCollection', 'name': name, 'crs': CRS, 'features': features}
    path = DESTINATION / (name + '.geojson')
    path.write_text(json.dumps(collection, ensure_ascii=False, indent=2), encoding='utf-8')


def feature(geometry_type, coordinates, **properties):
    return {'type': 'Feature', 'properties': properties,
            'geometry': {'type': geometry_type, 'coordinates': coordinates}}


def create_demo():
    DESTINATION.mkdir(exist_ok=True)
    x, y = 400000, 7500000
    boundary = [[x, y], [x + 200, y], [x + 200, y + 120], [x, y + 120], [x, y]]
    obstacle = [[x + 90, y + 40], [x + 110, y + 40], [x + 110, y + 60],
                [x + 90, y + 60], [x + 90, y + 40]]
    save_collection('talhao', [feature('Polygon', [boundary], talhao='Demonstração sintética')])
    save_collection('obstaculos', [feature('Polygon', [obstacle], tipo='Ilha demonstrativa')])
    save_collection('pulverizador', [feature('LineString', [[x + offset, y], [x + offset, y + 120]],
                                            pass_id=index)
                                       for index, offset in enumerate((50, 86), 1)])
    save_collection('linhas_semeadura', [feature('LineString', [[x + 47.5 + index * .5, y],
                                                              [x + 47.5 + index * .5, y + 120]],
                                                 row_id=index + 1)
                                          for index in range(13)])
    save_collection('curva_referencia', [feature('LineString', [[x + 20, y + 10],
                                                               [x + 21, y + 30],
                                                               [x + 24, y + 50],
                                                               [x + 29, y + 70],
                                                               [x + 36, y + 90],
                                                               [x + 45, y + 110]], ref_id=1)])
    points = ['X;Y;Z']
    for east in range(0, 201, 20):
        for north in range(0, 121, 20):
            points.append('{};{};{:.3f}'.format(x + east, y + north, 100 + .01 * east + .02 * north))
    (DESTINATION / 'apoio_topografico.csv').write_text('\n'.join(points) + '\n', encoding='utf-8')
    save_collection('linhas_quebra', [feature('LineString', [[x + 100, y, 101],
                                                           [x + 100, y + 120, 103.4]], tipo='Quebra sintética')])
    rows = ['ncols 20', 'nrows 12', 'xllcorner 400000', 'yllcorner 7500000',
            'cellsize 10', 'NODATA_value -9999']
    for row in range(12):
        north = 120 - (row + .5) * 10
        rows.append(' '.join('{:.3f}'.format(100 + .01 * ((col + .5) * 10) + .02 * north)
                             for col in range(20)))
    (DESTINATION / 'mdt_plano.asc').write_text('\n'.join(rows) + '\n', encoding='ascii')
    (DESTINATION / 'mdt_plano.prj').write_text(
        'PROJCS["SIRGAS 2000 / UTM zone 23S",GEOGCS["SIRGAS 2000",'
        'DATUM["Sistema_de_Referencia_Geocentrico_para_las_AmericaS_2000",'
        'SPHEROID["GRS 1980",6378137,298.257222101]],PRIMEM["Greenwich",0],'
        'UNIT["degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],'
        'PARAMETER["latitude_of_origin",0],PARAMETER["central_meridian",-45],'
        'PARAMETER["scale_factor",0.9996],PARAMETER["false_easting",500000],'
        'PARAMETER["false_northing",10000000],UNIT["metre",1],AUTHORITY["EPSG","31983"]]',
        encoding='ascii')
    print(DESTINATION)


if __name__ == '__main__':
    create_demo()
