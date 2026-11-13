"""Dialogo della parete: layer della pianta in cui disegnare, nuvola da sezionare, fascia e punti."""
import os

from qgis.core import QgsMapLayerProxyModel, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                                 QLabel, QPushButton, QWidget)

from ..i18n import T
from ..loaders import wall_view


class WallDialog(QDialog):
    def __init__(self, length, folder='', parent=None):
        QDialog.__init__(self, parent)
        self.folder = folder
        self.setWindowTitle(T('Disegna su una parete'))
        form = QFormLayout(self)
        intro = QLabel(T('Traccia lunga {m:.2f} m. Si disegna sulla sezione della nuvola; gli oggetti finiscono '
                         'nel layer della pianta, in 3D.', m=length))
        intro.setWordWrap(True)
        form.addRow(intro)
        self.plan = QgsMapLayerComboBox()
        self.plan.setFilters(QgsMapLayerProxyModel.Filter.PolygonLayer | QgsMapLayerProxyModel.Filter.LineLayer)
        self.plan.layerChanged.connect(lambda *_: self._explain())
        new = QPushButton(T('Nuovo layer PolygonZ...'))
        new.setToolTip(T('Crea un GeoPackage PolygonZ nel CRS della nuvola e lo usa come pianta'))
        new.clicked.connect(self._new_layer)
        row = QWidget()
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.plan, 1)
        hl.addWidget(new)
        form.addRow(T('Layer della pianta (con Z)'), row)
        self.cloud = QgsMapLayerComboBox()
        self.cloud.setFilters(QgsMapLayerProxyModel.Filter.PointCloudLayer)
        form.addRow(T('Nuvola di punti'), self.cloud)
        self.tol = QDoubleSpinBox()
        self.tol.setRange(0.01, 5)
        self.tol.setDecimals(2)
        self.tol.setSingleStep(0.05)
        self.tol.setValue(0.20)
        self.tol.setSuffix(' m')
        form.addRow(T('Fascia: distanza massima dalla traccia'), self.tol)
        self.px = QDoubleSpinBox()
        self.px.setRange(1, 20)
        self.px.setDecimals(0)
        self.px.setValue(4)
        self.px.setSuffix(' px')
        form.addRow(T('Dimensione dei punti'), self.px)
        self.note = QLabel()
        self.note.setWordWrap(True)
        form.addRow(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.setMinimumWidth(560)
        self._filter()
        if self.plan.currentLayer() is None:
            self._auto_layer()

    def _plan_crs(self):
        cloud = self.cloud.currentLayer()
        return cloud.crs() if cloud is not None and cloud.crs().isValid() else QgsProject.instance().crs()

    def _auto_layer(self):
        """Nessun layer con Z nel progetto: ne crea uno (o riapre quello creato l'altra volta) senza chiedere."""
        crs = self._plan_crs()
        if not crs.isValid() or crs.isGeographic():
            return
        folder = self.folder or QgsProject.instance().homePath() or os.path.expanduser('~')
        path, n = os.path.join(folder, 'pianta_3d.gpkg'), 1
        while True:
            if not os.path.exists(path):
                try:
                    lyr = wall_view.create_plan_layer(path, crs)
                except RuntimeError as e:
                    self.note.setText(str(e))
                    return
                break
            lyr = QgsVectorLayer('%s|layername=%s' % (path, os.path.splitext(os.path.basename(path))[0]),
                                 os.path.splitext(os.path.basename(path))[0], 'ogr')
            if lyr.isValid() and not wall_view.plan_layer_problem(lyr) and lyr.crs() == crs:
                break                                    # quello creato l'altra volta: si riusa
            n += 1
            path = os.path.join(folder, 'pianta_3d_%d.gpkg' % n)
        QgsProject.instance().addMapLayer(lyr)
        self._filter()
        self.plan.setLayer(lyr)
        self.note.setText(T('Nel progetto non c\'era un layer con la Z: ho creato {p} (PolygonZ, {c}) e lo uso come '
                            'pianta.', p=path, c=crs.authid()))

    def _filter(self):
        """Toglie dalla tendina i layer che non possono fare da pianta e ne tiene il motivo."""
        self.excluded = []
        bad = []
        for lyr in QgsProject.instance().mapLayers().values():
            if not isinstance(lyr, QgsVectorLayer) or not lyr.isSpatial():
                continue
            problem = wall_view.plan_layer_problem(lyr)
            if problem:
                bad.append(lyr)
                self.excluded.append(problem)
        self.plan.setExceptedLayerList(bad)
        self._explain()

    def _explain(self):
        if self.plan.currentLayer() is not None:
            self.note.setText('')
            return
        lines = [T('Nessun layer adatto come pianta: serve un layer di poligoni o linee con la Z (PolygonZ o '
                   'LineStringZ) in un CRS in metri. Premi "Nuovo layer PolygonZ..." per crearne uno.')]
        lines += ['- ' + p for p in self.excluded[:6]]
        self.note.setText('\n'.join(lines))

    def _new_layer(self):
        crs = self._plan_crs()
        start = os.path.join(self.folder or QgsProject.instance().homePath() or os.path.expanduser('~'),
                             'pianta_3d.gpkg')
        path, _ = QFileDialog.getSaveFileName(self, T('Nuovo layer PolygonZ...'), start, 'GeoPackage (*.gpkg)')
        if not path:
            return
        if not path.lower().endswith('.gpkg'):
            path += '.gpkg'
        try:
            lyr = wall_view.create_plan_layer(path, crs)
        except RuntimeError as e:
            self.note.setText(str(e))
            return
        QgsProject.instance().addMapLayer(lyr)
        self._filter()
        self.plan.setLayer(lyr)

    def _ok(self):
        lyr = self.plan.currentLayer()
        if lyr is None:
            self._explain()
            return
        problem = wall_view.plan_layer_problem(lyr)
        if not problem and self.cloud.currentLayer() is None:
            problem = T('Carica prima una nuvola di punti.')
        if problem:
            self.note.setText(problem)
            return
        self.accept()

    def values(self):
        return self.plan.currentLayer(), self.cloud.currentLayer(), self.tol.value(), self.px.value()
