"""Regression checks for bounded, layer-aware 3D result displays."""

import unittest

from quick_pi_plugin.volume_view import layer_names, sampled_cells


def sample_bundle():
    return {
        'geometry': {'layers': [
            {'name': 'F.Cu', 'z_mm': .02, 'thickness_mm': .04, 'polygons': [1]},
            {'name': 'B.Cu', 'z_mm': 1.02, 'thickness_mm': .04, 'polygons': [1]}]},
        'mesh': {'tetrahedra': [[0, 1, 2, 3], [1, 2, 3, 4], [2, 3, 4, 5]]},
        'result': {
            'cell_centroid_mm': [[1, 2, .02], [1, 2, .5], [1, 2, 1.02]],
            'cell_J_A_mm2': [[3, 4, 0], None, [0, 0, 2]],
            'cell_power_W': [.4, None, .6],
            'cell_volume_mm3': [.2, .2, .3],
            'potential_V': [1, 1, 1, 1, None, 0],
        },
    }


class VolumeViewTests(unittest.TestCase):
    def test_layer_filter_and_unknowns(self):
        bundle = sample_bundle()
        self.assertEqual(layer_names(bundle), ['All copper', 'F.Cu', 'B.Cu', 'Interlayer barrels'])
        xyz, values, count = sampled_cells(bundle, 'F.Cu')
        self.assertEqual(count, 1)
        self.assertEqual(xyz.tolist(), [[1, 2, .02]])
        self.assertEqual(values.tolist(), [5.])
        self.assertEqual(sampled_cells(bundle, 'Interlayer barrels')[2], 0)
        self.assertEqual(sampled_cells(bundle, 'B.Cu', 'loss_density')[1].tolist(), [2.])

    def test_offline_volume_report_keeps_complete_json(self):
        import json,tempfile
        from pathlib import Path
        from quick_pi_plugin.volume_view import write_volume_report
        bundle=sample_bundle()
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'volume.html';write_volume_report(path,bundle)
            html=path.read_text(encoding='utf-8')
            self.assertEqual(html.count('<canvas '),3)
            self.assertIn('Shift-drag to pan',html)
            self.assertIn('Display movement does not change',html)
            self.assertEqual(json.loads(path.with_suffix('.json').read_text()),bundle)

    def test_orbit_keeps_color_limits_and_restores_detailed_field(self):
        import numpy as np
        from matplotlib.backend_bases import MouseEvent
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from quick_pi_plugin.volume_view import add_orbit_preview

        figure = Figure()
        canvas = FigureCanvasAgg(figure)
        axis = figure.add_subplot(projection='3d')
        values = np.linspace(0, 3, 1600)
        values[41], values[147] = -9, 16
        xyz = np.column_stack((values/4, values*0, values/10))
        full = axis.scatter(*xyz.T, c=values)
        remove = add_orbit_preview(canvas, axis, full, xyz, values)
        preview = axis.collections[1]
        self.assertIs(preview.norm, full.norm)
        self.assertFalse(preview.get_visible())
        self.assertEqual((min(preview.get_array()), max(preview.get_array())), (-9, 16))
        self.assertLessEqual(len(preview.get_array()), 1000)
        canvas.draw()
        x, y = axis.bbox.x0+10, axis.bbox.y0+10
        for name in ('button_press_event', 'button_release_event'):
            canvas.callbacks.process(name, MouseEvent(name, canvas, x, y, button=1))
            self.assertEqual(preview.get_visible(), name=='button_press_event')
        np.testing.assert_array_equal(full.get_array(), values)
        remove()
        canvas.callbacks.process('button_press_event', MouseEvent('button_press_event',canvas,x,y,button=1))
        self.assertTrue(full.get_visible())

    def test_heated_volume_exposes_temperatures_and_cold_comparison(self):
        from quick_pi_plugin.volume_view import feedback_text, field_quantities

        bundle = sample_bundle()
        self.assertNotIn('temperature', field_quantities(bundle).values())
        result = bundle['result']
        result.update(total_power_W=1.1, drop_over_current_ohm=.011,
                      element_temperature_c=[28., None, 31.],
                      joule_feedback={'converged': True, 'peak_temperature_c': 31.,
                                      'cold': {'total_power_W': 1., 'drop_over_current_ohm': .01}})
        self.assertIn('temperature', field_quantities(bundle).values())
        self.assertEqual(sampled_cells(bundle, quantity='temperature')[1].tolist(), [28., 31.])
        self.assertIn('Resistance 10', feedback_text(bundle))
        result.pop('element_temperature_c')
        result['joule_feedback']={'converged':False, 'diagnostic':'Temperature cap reached.'}
        self.assertNotIn('temperature', field_quantities(bundle).values())
        self.assertIn('Cold reference shown.', feedback_text(bundle))

    def test_display_limit_does_not_change_model(self):
        bundle = sample_bundle()
        _, values, total = sampled_cells(bundle, limit=1)
        self.assertEqual(total, 2)
        self.assertEqual(len(values), 1)
        self.assertEqual(len(bundle['result']['cell_centroid_mm']), 3)
        with self.assertRaisesRegex(ValueError, 'Unknown copper layer'):
            sampled_cells(bundle, 'In99.Cu')
        with self.assertRaisesRegex(ValueError, 'Unknown 3D field'):
            sampled_cells(bundle, quantity='bogus')


if __name__ == '__main__':
    unittest.main()
