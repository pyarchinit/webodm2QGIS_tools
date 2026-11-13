"""Geometria della parete verticale (core/wall.py), senza QGIS.
Esegui: python tests/test_wall.py"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from webodm2qgis_tools.core.wall import Wall, next_id     # noqa: E402

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)
        print('FALLITO:', msg)


def close(a, b, eps=1e-6):
    return all(abs(x - y) < eps for x, y in zip(a, b)) and len(a) == len(b)


# muro a L: 10 m verso est, poi 5 m verso nord
w = Wall('P1', [(100, 200), (110, 200), (110, 205)], 0, 8)
check(math.isclose(w.length, 15) and w.breaks() == [10.0], 'lunghezza e spigolo')
check(close(w.to_world(4, 2.5), (104, 200, 2.5)), 'primo segmento')
check(close(w.to_world(12, 1), (110, 202, 1)), 'secondo segmento')
check(close(w.to_world(-1, 0), (99, 200, 0)) and close(w.to_world(16, 0), (110, 206, 0)), 'prolungamento ai capi')
check(close(w.to_local(104, 200, 3), (4, 3, 0)), 'ritorno sul primo segmento')
check(close(w.to_local(110, 203, 3), (13, 3, 0)), 'ritorno sul secondo segmento')
d, z, off = w.to_local(105, 199.5, 1)
check(math.isclose(d, 5) and math.isclose(off, 0.5), 'punto fuori dal muro: distanza dalla traccia')

# un poligono a cavallo dello spigolo: il lato orizzontale va spezzato sullo spigolo
ring = [(8, 1), (12, 1), (12, 3), (8, 3), (8, 1)]
world = w.ring_to_world(ring)
check((110, 200, 1) in [tuple(round(v, 9) for v in p) for p in world], 'spigolo inserito nel lato inferiore')
check(len(world) == 7, 'due punti in piu\' (sopra e sotto): %d' % len(world))
back = w.ring_to_local(world)
check(close([v for p in back for v in p], [v for p in ring for v in p]), 'andata e ritorno senza vertici in piu\'')
check(w.max_offset(world) < 1e-9, 'geometria sulla parete')

# lato percorso al contrario (d decrescente)
check(len(w.densify([(12, 0), (8, 2)])) == 3, 'spigolo anche sul lato al contrario')

# traccia con vertici doppi e dati non validi
check(Wall('x', [(0, 0), (0, 0), (3, 4)]).length == 5, 'vertice doppio ignorato')
for bad in ([(0, 0)], [(0, 0), (0, 0)]):
    try:
        Wall('x', bad)
        check(False, 'traccia degenere accettata: %r' % bad)
    except ValueError:
        pass
try:
    Wall('x', [(0, 0), (1, 0)], 5, 5)
    check(False, 'quote uguali accettate')
except ValueError:
    pass

w2 = Wall.from_dict(w.to_dict())
check(w2.trace == w.trace and w2.zmax == 8, 'salvataggio e lettura')
check(next_id([]) == 'P1' and next_id(['P1', 'P3']) == 'P2', 'id delle pareti')

print('FALLITI: %d' % len(FAILS) if FAILS else 'test_wall: tutto ok')
sys.exit(1 if FAILS else 0)
