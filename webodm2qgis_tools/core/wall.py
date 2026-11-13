"""Parete verticale definita da una traccia in pianta (polilinea). Puro Python.

Il piano della parete ha coordinate locali (d, z): d = distanza in metri lungo la traccia dal primo vertice,
z = quota (la stessa del CRS della pianta). Un punto (d, z) della parete sta nel mondo in
(x, y) = punto della traccia alla distanza d, Z = z. Con una traccia spezzata il piano si "piega" sui vertici:
per questo i lati che attraversano un vertice della traccia vanno spezzati li' (`densify`), altrimenti
taglierebbero l'angolo del muro.
"""
import math


class Wall:
    def __init__(self, wall_id, trace, zmin=0.0, zmax=10.0, tolerance=0.2):
        pts = [(float(x), float(y)) for x, y in trace]
        # vertici doppi consecutivi: segmenti di lunghezza zero non hanno direzione
        clean = [pts[0]] if pts else []
        for p in pts[1:]:
            if math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 1e-9:
                clean.append(p)
        if len(clean) < 2:
            raise ValueError('la traccia della parete ha bisogno di almeno due punti distinti')
        if not all(math.isfinite(v) for p in clean for v in p):
            raise ValueError('coordinate non numeriche')
        if not zmax > zmin:
            raise ValueError('quota massima non superiore alla minima')
        self.id = str(wall_id)
        self.trace = clean
        self.zmin, self.zmax, self.tolerance = float(zmin), float(zmax), float(tolerance)
        self.cum = [0.0]
        for a, b in zip(clean, clean[1:]):
            self.cum.append(self.cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))

    @property
    def length(self):
        return self.cum[-1]

    def breaks(self):
        """Distanze dei vertici interni della traccia (dove il piano si piega)."""
        return self.cum[1:-1]

    # --- conversioni -----------------------------------------------------------------------------
    def to_world(self, d, z):
        """(d, z) della parete -> (x, y, z) del mondo. Fuori dalla traccia prolunga il primo/ultimo segmento."""
        i = 0
        while i < len(self.trace) - 2 and d > self.cum[i + 1]:
            i += 1
        (x0, y0), (x1, y1) = self.trace[i], self.trace[i + 1]
        seg = self.cum[i + 1] - self.cum[i]
        t = (d - self.cum[i]) / seg
        return (x0 + t * (x1 - x0), y0 + t * (y1 - y0), z)

    def to_local(self, x, y, z):
        """(x, y, z) del mondo -> (d, z, distanza dalla traccia in pianta). Proiezione sul segmento piu' vicino."""
        best = None
        for i, ((x0, y0), (x1, y1)) in enumerate(zip(self.trace, self.trace[1:])):
            dx, dy = x1 - x0, y1 - y0
            seg2 = dx * dx + dy * dy
            t = ((x - x0) * dx + (y - y0) * dy) / seg2
            first, last = i == 0, i == len(self.trace) - 2
            t_c = min(max(t, 0.0 if not first else -math.inf), 1.0 if not last else math.inf)
            px, py = x0 + t_c * dx, y0 + t_c * dy
            dist = math.hypot(x - px, y - py)
            if best is None or dist < best[1] - 1e-12:
                best = (self.cum[i] + t_c * math.sqrt(seg2), dist)
        return (best[0], z, best[1])

    def densify(self, pts):
        """Sequenza di (d, z) -> stessa sequenza con un punto in piu' su ogni vertice della traccia attraversato
        da un lato (z interpolata), cosi' riportata nel mondo segue lo spigolo del muro."""
        if not pts:
            return []
        out = [pts[0]]
        brk = self.breaks()
        for (d0, z0), (d1, z1) in zip(pts, pts[1:]):
            lo, hi = min(d0, d1), max(d0, d1)
            inside = [b for b in brk if lo + 1e-9 < b < hi - 1e-9]
            inside.sort(reverse=d1 < d0)
            for b in inside:
                out.append((b, z0 + (z1 - z0) * (b - d0) / (d1 - d0)))
            out.append((d1, z1))
        return out

    def ring_to_world(self, pts):
        return [self.to_world(d, z) for d, z in self.densify(pts)]

    def ring_to_local(self, pts3d):
        """Vertici (x, y, z) -> (d, z). Toglie i punti aggiunti da `densify` (stanno su un vertice della
        traccia e allineati con i vicini), cosi' l'andata e ritorno non accumula vertici."""
        loc = [self.to_local(x, y, z)[:2] for x, y, z in pts3d]
        brk = self.breaks()
        out = []
        for i, p in enumerate(loc):
            if 0 < i < len(loc) - 1 and any(abs(p[0] - b) < 1e-6 for b in brk) and _collinear(loc[i - 1], p, loc[i + 1]):
                continue
            out.append(p)
        return out

    def max_offset(self, pts3d):
        """Distanza massima in pianta dei vertici dalla traccia: 0 per una geometria disegnata sulla parete."""
        return max((self.to_local(x, y, z)[2] for x, y, z in pts3d), default=0.0)

    # --- salvataggio nel progetto ------------------------------------------------------------------
    def to_dict(self):
        return {'id': self.id, 'trace': [list(p) for p in self.trace], 'zmin': self.zmin, 'zmax': self.zmax,
                'tolerance': self.tolerance}

    @classmethod
    def from_dict(cls, d):
        return cls(d['id'], d['trace'], d.get('zmin', 0.0), d.get('zmax', 10.0), d.get('tolerance', 0.2))


def _collinear(a, b, c, eps=1e-6):
    return abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) < eps


def next_id(existing):
    """'P1', 'P2', ... il primo libero."""
    n = 1
    taken = set(str(e) for e in existing)
    while 'P%d' % n in taken:
        n += 1
    return 'P%d' % n
