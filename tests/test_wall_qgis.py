"""Parete verticale dentro QGIS 4 (senza interfaccia): sezione della nuvola, copia di lavoro, sincronizzazione
con il layer della pianta e renderer 3D.
    python run_qgis.py tests/test_wall_qgis.py [nuvola.laz] [x1,y1;x2,y2;...]
Senza argomenti usa una nuvola sintetica (un muro a L) scritta al volo: cosi' il test non dipende dai dati."""
import os
import struct
import sys
import tempfile
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,   # noqa: E402
                       QgsPointCloudLayer, QgsProject, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QCoreApplication                                                          # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from webodm2qgis_tools.core.wall import Wall                                                          # noqa: E402
from webodm2qgis_tools.loaders import wall_view as wv                                                 # noqa: E402

FAILS = []
TMP = tempfile.mkdtemp(prefix='w2q_wall_')
CRS = QgsCoordinateReferenceSystem('EPSG:25832')


def check(cond, msg):
    print(('ok   ' if cond else 'FALLITO ') + msg)
    if not cond:
        FAILS.append(msg)


def synthetic_las(path):
    """Muro a L alto 3 m, da (0,0) a (10,0) e poi a (10,6), un punto ogni 5 cm, LAS 1.2 formato 2 (RGB)."""
    pts = []
    n = 0
    for seg in (((0, 0), (10, 0)), ((10, 0), (10, 6))):
        (x0, y0), (x1, y1) = seg
        L = abs(x1 - x0) + abs(y1 - y0)
        steps = int(L / 0.05)
        for i in range(steps + 1):
            t = i / steps
            for k in range(61):
                z = k * 0.05
                stripe = 200 if int(z * 2) % 2 else 90
                pts.append((500000 + x0 + t * (x1 - x0), 5000000 + y0 + t * (y1 - y0), 100 + z, stripe))
                n += 1
    scale = 0.001
    mins = [min(p[i] for p in pts) for i in range(3)]
    maxs = [max(p[i] for p in pts) for i in range(3)]
    hdr = bytearray(227)
    hdr[0:4] = b'LASF'
    hdr[24], hdr[25] = 1, 2
    struct.pack_into('<H', hdr, 94, 227)
    struct.pack_into('<I', hdr, 96, 227)
    struct.pack_into('<I', hdr, 100, 0)
    hdr[104] = 2
    struct.pack_into('<H', hdr, 105, 26)
    struct.pack_into('<I', hdr, 107, n)
    struct.pack_into('<3d', hdr, 131, scale, scale, scale)
    struct.pack_into('<3d', hdr, 155, 500000, 5000000, 0)
    struct.pack_into('<6d', hdr, 179, maxs[0], mins[0], maxs[1], mins[1], maxs[2], mins[2])
    with open(path, 'wb') as f:
        f.write(hdr)
        for x, y, z, c in pts:
            f.write(struct.pack('<iiiHBBbBH', int(round((x - 500000) / scale)), int(round((y - 5000000) / scale)), int(round(z / scale)),
                                0, 0, 0, 0, 0, 0) + struct.pack('<HHH', c * 256, c * 256, c * 256))
    return [(500000, 5000000), (500010, 5000000), (500010, 5000006)]


def open_cloud(path):
    lyr = QgsPointCloudLayer(path, 'nuvola', 'pdal')
    if not lyr.isValid():
        return None
    if not lyr.crs().isValid():
        lyr.setCrs(CRS)
    dp = lyr.dataProvider()
    if dp.indexingState() != dp.PointCloudIndexGenerationState.Indexed:
        dp.generateIndex()
        t0 = time.time()
        while dp.indexingState() != dp.PointCloudIndexGenerationState.Indexed and time.time() - t0 < 300:
            QCoreApplication.processEvents()
            time.sleep(0.05)
        lyr.reload()
    r = QgsApplication.pointCloudRendererRegistry().defaultRenderer(lyr)   # RGB se la nuvola ha i colori
    if r is not None:
        lyr.setRenderer(r)
    QgsProject.instance().addMapLayer(lyr)
    return lyr


def plan_layer():
    lyr = QgsVectorLayer('PolygonZ?crs=EPSG:25832&field=fid_x:integer&field=classe:string(20)', 'pianta', 'memory')
    QgsProject.instance().addMapLayer(lyr)
    return lyr


if len(sys.argv) > 2:
    cloud_path = sys.argv[1]
    trace = [tuple(float(v) for v in p.split(',')) for p in sys.argv[2].split(';')]
else:
    cloud_path = os.path.join(TMP, 'muro.las')
    trace = synthetic_las(cloud_path)

cloud = open_cloud(cloud_path)
check(cloud is not None, 'nuvola aperta e indicizzata')
gp = wv.create_plan_layer(os.path.join(TMP, 'pianta_3d.gpkg'), CRS)
check(gp.isValid() and wv.plan_layer_problem(gp) == '' and gp.fields().indexOf('parete') >= 0,
      'nuovo GeoPackage PolygonZ adatto come pianta')
plan = plan_layer()
check(wv.plan_layer_problem(plan) == '', 'layer della pianta accettato')
check(wv.plan_layer_problem(QgsVectorLayer('Polygon?crs=EPSG:25832', 'x', 'memory')) != '', 'layer senza Z rifiutato')

wall = Wall('P1', trace, tolerance=0.3)
png = os.path.join(TMP, 'parete_P1.png')
path, res = wv.render_section(wall, cloud, png, CRS, point_px=3)
check(os.path.isfile(png) and os.path.isfile(png[:-4] + '.pgw'), 'sezione scritta (%.3f m/px, quote %.2f..%.2f)'
      % (res, wall.zmin, wall.zmax))
bg = wv.add_background(png, wall)
check(bg.isValid() and abs(bg.extent().width() - wall.length) < 2 * res, 'sfondo in coordinate distanza/quota')
check(abs(bg.extent().yMaximum() - wall.zmax) < 2 * res, 'asse Y = quota')

s = wv.WallSession(wall, plan)
check(plan.fields().indexOf('parete') >= 0, 'colonna parete aggiunta alla pianta')
check(s.proxy.featureCount() == 0, 'copia di lavoro vuota')

# disegno sulla parete, attraverso lo spigolo del muro a L (d = 8..12)
z0 = wall.zmin + 0.5
s.proxy.startEditing()
f = QgsFeature(s.proxy.fields())
f.setGeometry(QgsGeometry.fromWkt('Polygon((8 %f, 12 %f, 12 %f, 8 %f, 8 %f))' % (z0, z0, z0 + 1, z0 + 1, z0)))
f['classe'] = 'USM 1'
s.proxy.addFeature(f)
check(s.proxy.commitChanges(), 'salvataggio della copia')
feats = list(plan.getFeatures())
check(len(feats) == 1, 'oggetto arrivato nella pianta')
g = feats[0].geometry()
check(QgsWkbTypes.hasZ(g.wkbType()), 'geometria 3D')
check(feats[0]['parete'] == 'P1' and feats[0]['classe'] == 'USM 1', 'attributi copiati')
pts = [(p.x(), p.y(), p.z()) for p in g.vertices()]
check(wall.max_offset(pts) < 1e-6, 'vertici sulla traccia del muro')
if len(trace) == 3:
    corner = trace[1]
    check(any(abs(x - corner[0]) < 1e-6 and abs(y - corner[1]) < 1e-6 for x, y, _ in pts), 'spigolo del muro rispettato')
check(abs(min(p[2] for p in pts) - z0) < 1e-6 and abs(max(p[2] for p in pts) - z0 - 1) < 1e-6, 'quote giuste')
print('     pianta:', g.asWkt(3)[:160])

# modifica della geometria e di un attributo nella copia
fid = next(s.proxy.getFeatures()).id()
s.proxy.startEditing()
s.proxy.changeGeometry(fid, QgsGeometry.fromWkt('Polygon((1 %f, 3 %f, 3 %f, 1 %f, 1 %f))' % (z0, z0, z0 + 2, z0 + 2, z0)))
s.proxy.changeAttributeValue(fid, s.proxy.fields().indexOf('classe'), 'USM 2')
check(s.proxy.commitChanges(), 'salvataggio delle modifiche')
f2 = next(plan.getFeatures())
zs = [p.z() for p in f2.geometry().vertices()]
check(f2['classe'] == 'USM 2' and abs(max(zs) - z0 - 2) < 1e-6, 'modifiche riportate nella pianta')

# pianta in modifica: si scrive nel suo buffer, al salvataggio la copia si riallinea
plan.startEditing()
s.proxy.startEditing()
f = QgsFeature(s.proxy.fields())
f.setGeometry(QgsGeometry.fromWkt('Polygon((4 %f, 5 %f, 5 %f, 4 %f, 4 %f))' % (z0, z0, z0 + 1, z0 + 1, z0)))
s.proxy.addFeature(f)
s.proxy.commitChanges()
check(plan.featureCount() == 2, 'aggiunta nel buffer della pianta')
check(plan.commitChanges(), 'salvataggio della pianta')
check(s.proxy.featureCount() == 2 and len(s.link) == 2, 'copia riallineata dopo il salvataggio della pianta')

# un oggetto disegnato in pianta (senza parete) non compare sulla parete
plan.startEditing()
h = QgsFeature(plan.fields())
h.setGeometry(QgsGeometry.fromWkt('PolygonZ((500001 5000001 100, 500002 5000001 100, 500002 5000002 100, 500001 5000001 100))'))
plan.addFeature(h)
plan.commitChanges()
check(s.proxy.featureCount() == 2, 'oggetti della pianta senza parete esclusi')

# cancellazione
s.proxy.startEditing()
s.proxy.deleteFeature(next(s.proxy.getFeatures()).id())
s.proxy.commitChanges()
check(plan.featureCount() == 2, 'cancellazione riportata nella pianta')

check(wv.setup_3d(plan) and plan.renderer3D() is not None, 'renderer 3D con quota assoluta')
wv.save_wall(wall)
check([w.id for w in wv.saved_walls()] == ['P1'], 'parete salvata nel progetto')
s.close()
print('sezione:', png)
print('FALLITI: %d' % len(FAILS) if FAILS else 'test_wall_qgis: tutto ok')
app.exitQgis()
sys.exit(1 if FAILS else 0)
