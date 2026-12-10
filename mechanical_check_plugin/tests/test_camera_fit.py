"""Verify projected framing independently at multiple viewport aspect ratios."""

from itertools import product
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from wayricad_mechanical.camera_fit import projected_fit


class CameraFitTests(unittest.TestCase):
    def test_wide_board_and_tall_connector_remain_inside_view(self):
        board = (0., 0., -1.6, 180., 36., 0.)
        connector = (2., 2., 0., 15., 13., 40.)
        boxes = (board, connector)
        for aspect, yaw, pitch, ortho in product((.6, 1., 2.6), (-1.8, .25), (.1, .78, 1.48), (False, True)):
            with self.subTest(aspect=aspect, yaw=yaw, pitch=pitch, ortho=ortho):
                center, _, distance = projected_fit(boxes, yaw, pitch, aspect, ortho)
                board_width = 0.
                for box in boxes:
                    for x, y, z in product(*[(box[i], box[i+3]) for i in range(3)]):
                        x, y, z = (x-center[0], y-center[1], z-center[2])
                        horizontal = -x*math.sin(yaw)+y*math.cos(yaw)
                        in_plane = x*math.cos(yaw)+y*math.sin(yaw)
                        vertical = z*math.cos(pitch)-in_plane*math.sin(pitch)
                        depth = distance if ortho else distance-in_plane*math.cos(pitch)-z*math.sin(pitch)
                        self.assertGreater(depth, 0.)
                        unit = depth*math.tan(math.radians(18))
                        board_width=max(board_width, abs(horizontal/(aspect*unit)), abs(vertical/unit))
                self.assertAlmostEqual(board_width, .88, places=12)
