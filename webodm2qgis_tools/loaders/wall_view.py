"""Disegnare su una parete verticale (prova).

Il dato sta in un solo posto: il layer della pianta (PolygonZ/LineStringZ nel CRS della mappa). Per una parete
il plugin crea:
- uno sfondo: la sezione della nuvola lungo la traccia, come immagine in coordinate (distanza, quota);
- una COPIA DI LAVORO del layer della pianta (layer in memoria, stesse colonne) con i soli oggetti di quella
  parete, aperti sul piano.
Si disegna nella copia con gli strumenti normali di QGIS; al salvataggio della copia ogni oggetto viene
riportato in 3D nel layer della pianta (core/wall.py). In pianta un poligono verticale si vede come una linea
(la traccia del muro), nella vista 3D in piedi sulla parete.
"""
import json
import os

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsFeature, QgsField,
                       QgsGeometry, QgsLineString, QgsMapThemeCollection, QgsMultiLineString, QgsMultiPoint,
                       QgsMultiPolygon, QgsPoint, QgsPolygon, QgsProfileGenerationContext, QgsProfilePlotRenderer,
                       QgsProfileRequest, QgsProject, QgsRasterLayer, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType, QObject
from qgis.PyQt.QtGui import QColor, QPainter

from ..core.wall import Wall
from ..i18n import T

FIELD = 'parete'                 # colonna del layer della pianta: id della parete su cui sta l'oggetto
SCOPE, KEY = 'webodm2qgis_tools', 'walls'
MAX_PX = 6000                    # lato massimo dell'immagine della sezione


def wall_crs(wall):
    """CRS ingegneristico locale della parete: X = distanza lungo la traccia, Y = quota, in metri."""
    return QgsCoordinateReferenceSystem.fromWkt(
        'LOCAL_CS["Parete %s (distanza, quota; m)",LOCAL_DATUM["Unknown",0],UNIT["metre",1],'
        'AXIS["X",EAST],AXIS["Y",NORTH]]' % wall.id.replace('"', ''))


# --- geometrie: piano della parete <-> mondo -----------------------------------------------------------------
def _parts(geom):
    g = geom.constGet()
    if g is None:
        return []
    if g.hasCurvedSegments():
        g = g.segmentize()
    if QgsWkbTypes.isMultiType(g.wkbType()):
        return [g.geometryN(i) for i in range(g.numGeometries())]
    return [g]


def _xy(curve):
    return [(p.x(), p.y()) for p in curve.points()]


def _xyz(curve):
    return [(p.x(), p.y(), p.z() if p.is3D() else 0.0) for p in curve.points()]


def _line3(pts):
    return QgsLineString([QgsPoint(x, y, z) for x, y, z in pts])


def _line2(pts):
    return QgsLineString([QgsPoint(x, y) for x, y in pts])


def local_to_world(geom, wall, multi):
    """Geometria disegnata sul piano (x = distanza, y = quota) -> geometria 3D nel CRS della pianta."""
    out = []
    for part in _parts(geom):
        t = QgsWkbTypes.geometryType(part.wkbType())
        if t == Qgis.GeometryType.Point:
            x, y, z = wall.to_world(part.x(), part.y())
            out.append(QgsPoint(x, y, z))
        elif t == Qgis.GeometryType.Line:
            out.append(_line3(wall.ring_to_world(_xy(part))))
        elif t == Qgis.GeometryType.Polygon:
            poly = QgsPolygon()
            poly.setExteriorRing(_line3(wall.ring_to_world(_xy(part.exteriorRing()))))
            for i in range(part.numInteriorRings()):
                poly.addInteriorRing(_line3(wall.ring_to_world(_xy(part.interiorRing(i)))))
            out.append(poly)
    return _collect(out, multi)


def world_to_local(geom, wall, multi):
    """Geometria 3D della pianta -> geometria 2D sul piano della parete."""
    out = []
    for part in _parts(geom):
        t = QgsWkbTypes.geometryType(part.wkbType())
        if t == Qgis.GeometryType.Point:
            d, z, _ = wall.to_local(part.x(), part.y(), part.z() if part.is3D() else 0.0)
            out.append(QgsPoint(d, z))
        elif t == Qgis.GeometryType.Line:
            out.append(_line2(wall.ring_to_local(_xyz(part))))
        elif t == Qgis.GeometryType.Polygon:
            poly = QgsPolygon()
            poly.setExteriorRing(_line2(wall.ring_to_local(_xyz(part.exteriorRing()))))
            for i in range(part.numInteriorRings()):
                poly.addInteriorRing(_line2(wall.ring_to_local(_xyz(part.interiorRing(i)))))
            out.append(poly)
    return _collect(out, multi)


def _collect(parts, multi):
    if not parts:
        return QgsGeometry()
    if not multi and len(parts) == 1:
        return QgsGeometry(parts[0])
    t = QgsWkbTypes.geometryType(parts[0].wkbType())
    coll = {Qgis.GeometryType.Point: QgsMultiPoint, Qgis.GeometryType.Line: QgsMultiLineString,
            Qgis.GeometryType.Polygon: QgsMultiPolygon}[t]()
    for p in parts:
        coll.addGeometry(p)
    return QgsGeometry(coll)


# --- controlli sui layer ------------------------------------------------------------------------------------
def plan_layer_problem(layer):
    """Testo dell'errore se il layer non puo' fare da pianta, altrimenti ''."""
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        return T('Scegli un layer vettoriale.')
    if not QgsWkbTypes.hasZ(layer.wkbType()):
        return T('Il layer {n} non ha la Z: serve un layer PolygonZ o LineStringZ.', n=layer.name())
    if layer.geometryType() not in (Qgis.GeometryType.Polygon, Qgis.GeometryType.Line, Qgis.GeometryType.Point):
        return T('Il layer {n} non ha geometrie.', n=layer.name())
    crs = layer.crs()
    if not crs.isValid() or crs.isGeographic():
        return T('Il layer {n} deve avere un CRS proiettato in metri.', n=layer.name())
    return ''


def create_plan_layer(path, crs, geometry='PolygonZ', name=None):
    """Nuovo GeoPackage per la pianta (PolygonZ o LineStringZ) con le colonne `classe`, `note` e `parete`.
    -> layer aperto, oppure solleva RuntimeError."""
    from qgis.core import QgsVectorFileWriter
    name = name or os.path.splitext(os.path.basename(path))[0]
    mem = QgsVectorLayer('%s?crs=%s&field=classe:string(50)&field=note:string(254)&field=%s:string(32)'
                         % (geometry, crs.authid() or 'EPSG:4326', FIELD), name, 'memory')
    mem.setCrs(crs)
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = 'GPKG'
    opts.layerName = name
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    err, msg, _out, _lyr = QgsVectorFileWriter.writeAsVectorFormatV3(
        mem, path, QgsProject.instance().transformContext(), opts)
    if err != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(T('Non riesco a scrivere {p}', p=path) + (': ' + msg if msg else ''))
    lyr = QgsVectorLayer('%s|layername=%s' % (path, name), name, 'ogr')
    if not lyr.isValid():
        raise RuntimeError(T('QGIS non riesce ad aprire {f}', f=path))
    return lyr


def ensure_wall_field(layer):
    """Aggiunge la colonna `parete` al layer della pianta se manca. -> indice della colonna."""
    idx = layer.fields().indexOf(FIELD)
    if idx >= 0:
        return idx
    ok = layer.dataProvider().addAttributes([QgsField(FIELD, QMetaType.Type.QString, len=32)])
    layer.updateFields()
    if not ok or layer.fields().indexOf(FIELD) < 0:
        raise RuntimeError(T('Non riesco ad aggiungere la colonna {f} al layer {n}.', f=FIELD, n=layer.name()))
    return layer.fields().indexOf(FIELD)


# --- sfondo: sezione della nuvola ---------------------------------------------------------------------------
def render_section(wall, cloud, path, crs, point_px=2.0, resolution=None):
    """Sezione della nuvola `cloud` lungo la traccia (fascia di +/- tolerance) salvata in `path` (PNG + .pgw
    in coordinate distanza/quota). Aggiorna wall.zmin/zmax con la quota dei punti trovati.
    -> (path, risoluzione in m/pixel) oppure solleva RuntimeError."""
    req = QgsProfileRequest(_line2(wall.trace))
    req.setCrs(crs)
    req.setTolerance(wall.tolerance)
    req.setTransformContext(QgsProject.instance().transformContext())
    props = cloud.elevationProperties()
    props.setPointSize(point_px)
    props.setPointSizeUnit(Qgis.RenderUnit.Pixels)
    props.setPointSymbol(Qgis.PointCloudSymbol.Square)
    props.setRespectLayerColors(True)
    props.setMaximumScreenError(0.5)
    props.setMaximumScreenErrorUnit(Qgis.RenderUnit.Pixels)

    def generate(res):
        r = QgsProfilePlotRenderer([cloud], req)
        ctx = QgsProfileGenerationContext()
        ctx.setMapUnitsPerDistancePixel(res)
        ctx.setMaximumErrorMapUnits(res)
        r.setContext(ctx)
        r.startGeneration()
        r.waitForFinished()
        return r

    res = resolution or max(0.01, wall.length / MAX_PX)
    rend = generate(res)
    zr = rend.zRange()
    if zr.isEmpty() or not (zr.upper() > zr.lower()):
        raise RuntimeError(T('Nessun punto della nuvola entro {t} m dalla traccia.', t=wall.tolerance))
    margin = 0.05 * (zr.upper() - zr.lower())
    wall.zmin, wall.zmax = zr.lower() - margin, zr.upper() + margin
    height = wall.zmax - wall.zmin
    if resolution is None and max(wall.length, height) / res > MAX_PX:
        res = max(wall.length, height) / MAX_PX
        rend = generate(res)
    w, h = max(1, int(round(wall.length / res))), max(1, int(round(height / res)))
    img = rend.renderToImage(w, h, 0.0, wall.length, wall.zmin, wall.zmax)
    if img.isNull():
        raise RuntimeError(T('QGIS non ha prodotto l\'immagine della sezione.'))
    # sfondo bianco: le aree senza punti restano leggibili sotto i poligoni
    out = img.copy()
    out.fill(QColor(255, 255, 255))
    p = QPainter(out)
    p.drawImage(0, 0, img)
    p.end()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not out.save(path, 'PNG'):
        raise RuntimeError(T('Non riesco a scrivere {p}', p=path))
    # world file: centro del pixel in alto a sinistra; asse Y = quota
    with open(os.path.splitext(path)[0] + '.pgw', 'w', encoding='ascii') as f:
        f.write('%.10f\n0\n0\n%.10f\n%.10f\n%.10f\n' % (res, -res, res / 2.0, wall.zmax - res / 2.0))
    return path, res


# --- copia di lavoro e sincronizzazione ---------------------------------------------------------------------
class WallSession(QObject):
    """Una parete aperta: sfondo, copia di lavoro e collegamento con il layer della pianta."""

    def __init__(self, wall, plan, parent=None):
        QObject.__init__(self, parent)
        self.wall, self.plan = wall, plan
        self.crs = wall_crs(wall)
        self.multi = QgsWkbTypes.isMultiType(plan.wkbType())
        self.link = {}                  # fid della copia -> fid nella pianta
        self._loading = False
        ensure_wall_field(plan)
        self.proxy = self._make_proxy()
        self.background = None
        self.reload()
        self.proxy.committedFeaturesAdded.connect(self._added)
        self.proxy.committedGeometriesChanges.connect(self._geoms)
        self.proxy.committedAttributeValuesChanges.connect(self._attrs)
        self.proxy.committedFeaturesRemoved.connect(self._removed)
        self.plan.afterCommitChanges.connect(self._plan_changed)
        self.plan.afterRollBack.connect(self._plan_changed)

    def _make_proxy(self):
        gtype = {Qgis.GeometryType.Polygon: 'Polygon', Qgis.GeometryType.Line: 'LineString',
                 Qgis.GeometryType.Point: 'Point'}[self.plan.geometryType()]
        if self.multi:
            gtype = 'Multi' + gtype
        name = T('Parete {i} - disegno ({n})', i=self.wall.id, n=self.plan.name())
        lyr = QgsVectorLayer('%s?crs=%s' % (gtype, 'EPSG:4326'), name, 'memory')
        lyr.setCrs(self.crs)
        pk = set(self.plan.dataProvider().pkAttributeIndexes())
        fields = [f for i, f in enumerate(self.plan.fields()) if i not in pk]
        lyr.dataProvider().addAttributes(fields)
        lyr.updateFields()
        idx = lyr.fields().indexOf(FIELD)
        lyr.setEditorWidgetSetup(idx, QgsEditorWidgetSetup('Hidden', {}))
        lyr.setDefaultValueDefinition(idx, _default("'%s'" % self.wall.id.replace("'", "''")))
        # stile: lo stesso della pianta, cosi' sulla parete si riconoscono le classi
        if self.plan.renderer() is not None:
            lyr.setRenderer(self.plan.renderer().clone())
        return lyr

    def _plan_features(self):
        idx = self.plan.fields().indexOf(FIELD)
        for f in self.plan.getFeatures():
            if idx >= 0 and str(f[idx] or '') == self.wall.id:
                yield f

    def reload(self):
        """Ricarica la copia di lavoro dagli oggetti della pianta che stanno su questa parete."""
        if self.proxy.isEditable():
            return
        self._loading = True
        try:
            dp = self.proxy.dataProvider()
            dp.truncate()
            self.link = {}
            names = [f.name() for f in self.proxy.fields()]
            src = []
            for f in self._plan_features():
                nf = QgsFeature(self.proxy.fields())
                nf.setAttributes([f[n] if f.fields().indexOf(n) >= 0 else None for n in names])
                nf.setGeometry(world_to_local(f.geometry(), self.wall, self.multi))
                src.append((f.id(), nf))
            ok, added = dp.addFeatures([nf for _, nf in src])
            if ok:
                for (pfid, _), nf in zip(src, added):
                    self.link[nf.id()] = pfid
            self.proxy.triggerRepaint()
        finally:
            self._loading = False

    # copia -> pianta: si scrive nel buffer di modifica della pianta se e' in modifica, altrimenti direttamente
    def _write(self, fn):
        if self.plan.isEditable():
            return fn(self.plan, buffer=True)
        res = fn(self.plan.dataProvider(), buffer=False)
        self.plan.triggerRepaint()
        return res

    def _plan_attrs(self, f):
        pf = self.plan.fields()
        attrs = [None] * pf.count()
        for i, fld in enumerate(f.fields()):
            j = pf.indexOf(fld.name())
            if j >= 0:
                attrs[j] = f[i]
        attrs[pf.indexOf(FIELD)] = self.wall.id
        return attrs

    def _added(self, _layer_id, features):
        if self._loading:
            return
        for f in features:
            nf = QgsFeature(self.plan.fields())
            nf.setAttributes(self._plan_attrs(f))
            nf.setGeometry(local_to_world(f.geometry(), self.wall, self.multi))

            def add(target, buffer, nf=nf):
                if buffer:
                    return target.addFeature(nf), nf.id()
                ok, out = target.addFeatures([nf])
                return ok, (out[0].id() if ok and out else None)
            ok, pfid = self._write(add)
            if ok and pfid is not None:
                self.link[f.id()] = pfid

    def _geoms(self, _layer_id, geoms):
        for fid, g in geoms.items():
            pfid = self.link.get(fid)
            if pfid is None:
                continue
            g3 = local_to_world(g, self.wall, self.multi)
            self._write(lambda t, buffer: t.changeGeometry(pfid, g3) if buffer
                        else t.changeGeometryValues({pfid: g3}))

    def _attrs(self, _layer_id, changes):
        pf = self.plan.fields()
        for fid, values in changes.items():
            pfid = self.link.get(fid)
            if pfid is None:
                continue
            mapped = {}
            for i, v in values.items():
                j = pf.indexOf(self.proxy.fields().at(i).name())
                if j >= 0 and pf.at(j).name() != FIELD:
                    mapped[j] = v
            if mapped:
                self._write(lambda t, buffer: t.changeAttributeValues(pfid, mapped) if buffer
                            else t.changeAttributeValues({pfid: mapped}))

    def _removed(self, _layer_id, fids):
        gone = [self.link.pop(fid) for fid in list(fids) if fid in self.link]
        if gone:
            self._write(lambda t, buffer: t.deleteFeatures(gone))

    def _plan_changed(self, *_):
        # la pianta e' stata salvata o annullata: i suoi id possono essere cambiati, si riallinea la copia
        self.reload()

    def close(self):
        for sig, slot in ((self.plan.afterCommitChanges, self._plan_changed),
                          (self.plan.afterRollBack, self._plan_changed)):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass


def _default(expr):
    from qgis.core import QgsDefaultValue
    return QgsDefaultValue(expr, True)


# --- vista 3D: renderer della pianta ------------------------------------------------------------------------
def setup_3d(layer):
    """Renderer 3D con quota assoluta (le Z del layer), se il layer non ne ha gia' uno. True se impostato."""
    if layer.renderer3D() is not None:
        return False
    try:
        from qgis._3d import (QgsLine3DSymbol, QgsPhongMaterialSettings, QgsPoint3DSymbol, QgsPolygon3DSymbol,
                              QgsVectorLayer3DRenderer)
    except ImportError:
        return False
    t = layer.geometryType()
    mat = QgsPhongMaterialSettings()
    mat.setAmbient(QColor(230, 90, 20))
    mat.setDiffuse(QColor(230, 90, 20))
    if t == Qgis.GeometryType.Polygon:
        sym = QgsPolygon3DSymbol()
        sym.setExtrusionHeight(0)
        try:
            from qgis._3d import Qgs3DTypes
            sym.setCullingMode(Qgs3DTypes.NoCulling)      # un poligono verticale si vede da entrambi i lati
        except (ImportError, AttributeError):
            pass
        sym.setAddBackFaces(True)
    elif t == Qgis.GeometryType.Line:
        sym = QgsLine3DSymbol()
        sym.setRenderAsSimpleLines(True)
        sym.setWidth(2)
    else:
        sym = QgsPoint3DSymbol()
    sym.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
    sym.setMaterialSettings(mat)
    layer.setRenderer3D(QgsVectorLayer3DRenderer(sym))
    layer.trigger3DUpdate()
    return True


# --- registro delle pareti nel progetto ---------------------------------------------------------------------
def saved_walls(project=None):
    project = project or QgsProject.instance()
    raw, ok = project.readEntry(SCOPE, KEY, '[]')
    try:
        return [Wall.from_dict(d) for d in json.loads(raw)] if ok or raw else []
    except (ValueError, KeyError, TypeError):
        return []


def save_wall(wall, project=None):
    project = project or QgsProject.instance()
    walls = [w for w in saved_walls(project) if w.id != wall.id] + [wall]
    project.writeEntry(SCOPE, KEY, json.dumps([w.to_dict() for w in walls]))


def add_background(path, wall):
    lyr = QgsRasterLayer(path, T('Parete {i} - sezione della nuvola', i=wall.id), 'gdal')
    if not lyr.isValid():
        raise RuntimeError(T('QGIS non riesce ad aprire {f}', f=path))
    lyr.setCrs(wall_crs(wall))
    return lyr


def make_theme(name, layers_):
    rec = QgsMapThemeCollection.MapThemeRecord()
    rec.setLayerRecords([QgsMapThemeCollection.MapThemeLayerRecord(lyr) for lyr in layers_])
    QgsProject.instance().mapThemeCollection().insert(name, rec)
    return name
