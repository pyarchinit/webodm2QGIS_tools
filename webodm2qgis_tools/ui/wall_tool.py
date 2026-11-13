"""Strumento mappa per tracciare in pianta la linea di una parete: clic sinistro aggiunge un vertice,
clic destro (o Invio) chiude, Esc annulla, Backspace toglie l'ultimo vertice."""
from qgis.core import Qgis, QgsPointXY
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor


class WallTraceTool(QgsMapTool):
    traceDone = pyqtSignal(list)            # [QgsPointXY] nel CRS della mappa

    def __init__(self, canvas):
        QgsMapTool.__init__(self, canvas)
        self._band = QgsRubberBand(canvas, Qgis.GeometryType.Line)
        self._band.setColor(QColor(232, 89, 12))
        self._band.setWidth(3)
        self._pts = []
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _redraw(self, extra=None):
        self._band.reset(Qgis.GeometryType.Line)
        for p in self._pts + ([extra] if extra is not None else []):
            self._band.addPoint(p, False)
        self._band.updatePosition()
        self._band.update()

    def canvasMoveEvent(self, e):
        if self._pts:
            self._redraw(e.snapPoint() if hasattr(e, 'snapPoint') else e.mapPoint())

    def canvasReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            p = e.snapPoint() if hasattr(e, 'snapPoint') else e.mapPoint()
            self._pts.append(QgsPointXY(p))
            self._redraw()
        elif e.button() == Qt.MouseButton.RightButton:
            self._finish()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.reset()
            e.ignore()
        elif e.key() == Qt.Key.Key_Backspace and self._pts:
            self._pts.pop()
            self._redraw()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish()

    def _finish(self):
        pts = list(self._pts)
        self.reset()
        if len(pts) >= 2:
            self.traceDone.emit(pts)

    def reset(self):
        self._pts = []
        self._band.reset(Qgis.GeometryType.Line)

    def deactivate(self):
        self.reset()
        QgsMapTool.deactivate(self)
