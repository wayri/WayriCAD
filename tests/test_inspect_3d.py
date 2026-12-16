"""Offline field evidence, geometry boundaries and safe local payloads."""
import unittest

from wayricad_runtime.inspect_3d import document, field_scene, route_scene


class StudyViews(unittest.TestCase):
    def test_surface_omits_unseen_extrema_and_preserves_order(self):
        scene = field_scene('T', [[1,0,0],[0,0,0],[1,1,0],[0,0,1]], [2,3,4,99], [[2,0,1]])
        self.assertEqual(scene['values'], [2,3,4])
        self.assertEqual(scene['faces'], [2,0,1])
        for bad in ([[2,0,-1]], [[0,1,4]], [[0,1,1.5]]):
            with self.assertRaises(ValueError):
                field_scene('T', [[1,0,0],[0,0,0],[1,1,0]], [2,3,4], bad)

    def test_no_guessed_values_or_active_markup(self):
        with self.assertRaises(ValueError):
            field_scene('V', [[1,0,0]], [float('nan')])
        label = '</script><script>alert(1)</script>'
        page = document(field_scene(label, [[0,0,0]], [0]))
        self.assertNotIn(label, page)
        self.assertIn('data:text/javascript;base64,', page)
        self.assertNotIn('__SCENE__', page)

    def test_separate_routes_and_explicit_transitions(self):
        path=dict(kind='line',layer='F.Cu',points=[[1,1],[3,4]])
        via=dict(kind='via',layer='F.Cu',end_layer='B.Cu',points=[[3,4]])
        scene=route_scene([path,via,dict(path,kind='component'),dict(via,end_layer=None)],
                          lambda row:row['points'])
        self.assertEqual(len(scene['paths']),2)
        self.assertEqual(scene['paths'][1]['points'],[[3,4,0],[3,4,-1]])
        self.assertIn('illustrative',scene['note'])

    def test_step_and_temperature_layers_keep_independent_values(self):
        from quick_therm_plugin.board_snapshot import board_snapshot
        from quick_therm_plugin.tests.test_thermal_3d import field,rectangle
        view=dict(outline=[dict(outer_mm=rectangle(0,0,10,8),holes_mm=[])],
                  board_thickness_mm=1.6,components=[dict(reference='U1'),dict(reference='U2')],
                  component_models=dict(components={'U1':dict(vertices_mm=[[1,1,2],[1,2,2],[2,2,2]],
                                                              triangles=[[0,1,2]])}))
        scene=board_snapshot(view,dict(board_field=field(),components=[dict(reference='U1',junction_c=90)]))
        self.assertEqual(set(scene['values']),{30,40,50,60,90})
        self.assertEqual(set(scene['xyz'][2::3]),{.8,2})
        self.assertIn('U1',scene['groups'][-1][1])
        self.assertIn('1 of 2',scene['note'])
