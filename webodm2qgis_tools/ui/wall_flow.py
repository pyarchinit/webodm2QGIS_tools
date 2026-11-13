"""Flusso "Disegna su una parete" (prova): traccia in pianta -> dialogo -> sezione della nuvola come sfondo ->
seconda finestra mappa con la copia di lavoro in modifica; il layer della pianta riceve gli oggetti in 3D."""
import os
import tempfile

from qgis.core import QgsCoordinateTransform, QgsProject
from qgis.PyQt.QtCore import QObject
from qgis.PyQt.QtWidgets import QDialog

from ..core.wall import Wall, next_id
from ..i18n import T
from ..loaders import layers, wall_view
from .wall_dialog import WallDialog
from .wall_tool import WallTraceTool

GROUP = 'Pareti 3D'


class WallFlow(QObject):
    def __init__(self, iface, ctl, parent=None):
        QObject.__init__(self, parent)
        self.iface, self.ctl = iface, ctl
        self.tool = WallTraceTool(iface.mapCanvas())
        self.tool.traceDone.connect(self._trace_done)
        self.sessions = {}              # id parete -> WallSession

    def start(self):
        self.iface.mapCanvas().setMapTool(self.tool)
        self.ctl.ui.message('info', T('Traccia la parete in pianta: clic sui vertici, clic destro per finire, Esc annulla.'))

    def _folder(self):
        s = self.ctl.session
        base = s.root if s.valid() and s.root else (QgsProject.instance().homePath() or tempfile.gettempdir())
        return os.path.join(base, 'pareti')

    def _trace_done(self, pts):
        canvas = self.iface.mapCanvas()
        canvas.unsetMapTool(self.tool)
        length = sum(a.distance(b) for a, b in zip(pts, pts[1:]))
        dlg = WallDialog(length, self._folder(), self.iface.mainWindow())
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        plan, cloud, tol, px = dlg.values()
        # la traccia e' nel CRS della mappa: la parete vive nel CRS del layer della pianta
        xf = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), plan.crs(), QgsProject.instance())
        trace = [(q.x(), q.y()) for q in (xf.transform(p) for p in pts)]
        taken = [w.id for w in wall_view.saved_walls()] + list(self.sessions)
        try:
            wall = Wall(next_id(taken), trace, tolerance=tol)
            self.ctl.ui.message('info', T('Sezione della nuvola in corso...'))
            path, _res = wall_view.render_section(wall, cloud, os.path.join(self._folder(), 'parete_%s.png' % wall.id),
                                                  plan.crs(), point_px=px)
            bg = wall_view.add_background(path, wall)
            sess = wall_view.WallSession(wall, plan, self)
        except (ValueError, RuntimeError) as e:
            self.ctl.ui.message('crit', str(e))
            return
        sess.background = bg
        self.sessions[wall.id] = sess
        group = layers.ensure_group(T('Parete {i}', i=wall.id), layers.ensure_group(GROUP))
        # spenti nella mappa principale (sono in coordinate distanza/quota), accesi solo nella vista della parete
        layers.add_to_group(sess.proxy, group, visible=False)
        layers.add_to_group(bg, group, visible=False)
        theme = wall_view.make_theme(T('Parete {i}', i=wall.id), [sess.proxy, bg])
        view = self.iface.createNewMapCanvas(T('Parete {i}', i=wall.id))
        if view is not None:
            view.setDestinationCrs(sess.crs)
            view.setTheme(theme)
            view.setExtent(bg.extent())
            view.refresh()
        wall_view.save_wall(wall)
        if wall_view.setup_3d(plan):
            self.ctl.ui.message('info', T('Al layer {n} e\' stata data una vista 3D con quota assoluta.', n=plan.name()))
        self.iface.setActiveLayer(sess.proxy)
        sess.proxy.startEditing()
        self.ctl.ui.message('success', T('Parete {i}: disegna nella finestra della parete e salva le modifiche del layer '
                                         '"disegno"; gli oggetti arrivano in 3D nel layer {n}.', i=wall.id, n=plan.name()))

    def unload(self):
        if self.iface.mapCanvas().mapTool() is self.tool:
            self.iface.mapCanvas().unsetMapTool(self.tool)
        for s in self.sessions.values():
            s.close()
        self.sessions = {}
