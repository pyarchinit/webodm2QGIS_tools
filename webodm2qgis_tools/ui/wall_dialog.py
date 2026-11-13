"""Dialogo della parete: layer della pianta in cui disegnare, nuvola da sezionare, fascia e punti."""
from qgis.core import QgsMapLayerProxyModel, QgsProject
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel

from ..i18n import T
from ..loaders import wall_view


class WallDialog(QDialog):
    def __init__(self, length, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle(T('Disegna su una parete'))
        form = QFormLayout(self)
        form.addRow(QLabel(T('Traccia lunga {m:.2f} m. Si disegna sulla sezione della nuvola; gli oggetti finiscono '
                             'nel layer della pianta, in 3D.', m=length)))
        self.plan = QgsMapLayerComboBox()
        self.plan.setFilters(QgsMapLayerProxyModel.Filter.PolygonLayer | QgsMapLayerProxyModel.Filter.LineLayer)
        self.plan.setExceptedLayerList([l for l in QgsProject.instance().mapLayers().values()
                                        if wall_view.plan_layer_problem(l)])
        form.addRow(T('Layer della pianta (con Z)'), self.plan)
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
        if self.plan.currentLayer() is None:
            self.note.setText(T('Nessun layer adatto: crea un GeoPackage PolygonZ o LineStringZ nel CRS della mappa.'))

    def _ok(self):
        lyr = self.plan.currentLayer()
        problem = wall_view.plan_layer_problem(lyr) if lyr is not None else T('Scegli un layer vettoriale.')
        if not problem and self.cloud.currentLayer() is None:
            problem = T('Carica prima una nuvola di punti.')
        if problem:
            self.note.setText(problem)
            return
        self.accept()

    def values(self):
        return self.plan.currentLayer(), self.cloud.currentLayer(), self.tol.value(), self.px.value()
