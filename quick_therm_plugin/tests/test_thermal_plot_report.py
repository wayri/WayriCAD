"""QuickTherm saved-board visualization and exported evidence."""
from pathlib import Path
import tempfile
import unittest

from matplotlib.figure import Figure

from quick_therm_plugin.thermal_plot import _field_quads, draw_thermal_view, draw_temperature_comparison
from quick_therm_plugin.thermal_interactive import interactive_board_html
from quick_therm_plugin.report import write_diagnostic_report


VIEW={'outline':[{'outer_mm':[[0,0],[10,0],[10,8],[0,8]],'holes_mm':[]}],
      'bbox_mm':[0,0,10,8],
      'components':[{'id':'u1','reference':'U1','position_mm':[2,2],
                     'top_side':True,'side':'top','in_scope':True,'solved':True,
                     'junction_c':35,'issues':[]},
                    {'id':'u2','reference':'U2','position_mm':[8,6],
                     'top_side':False,'side':'bottom','in_scope':True,'solved':False,
                     'junction_c':None,'issues':['missing power']}],
      'field':{'status':'unavailable','reason':'Need three anchors',
               'meaning':'Interpolated junction estimates; not board surface temperature.'},
      'analytics':{'temperature_c':{'min':35,'max':35,'mean':35,'median':35},
                   'hottest_reference':'U1'}}


class ThermalPlotReportTests(unittest.TestCase):
    def test_chart_preserves_distinct_rows_for_repeated_references(self):
        first = VIEW['components'][0]
        cooler = dict(first, id='second', junction_c=29)
        view = dict(VIEW, components=[*VIEW['components'], cooler])
        axes = draw_thermal_view(Figure(), view, 'Temperature chart')
        self.assertEqual([item['id'] for item in axes._wayricad_chart_rows], ['second', 'u1'])
        self.assertEqual([bar.get_y()+bar.get_height()/2 for bar in axes.patches], [0, 1])
        self.assertEqual([bar.get_width() for bar in axes.patches], [29, 35])

    def test_interactive_data_cannot_close_script_tag(self):
        html = interactive_board_html({**VIEW, 'note': '</script><script>alert(1)</script>'})
        self.assertNotIn('</script><script>alert(1)', html)
        self.assertIn('thermal-board-mask', html)
        self.assertIn('data-side="bottom"', html)
        self.assertIn('data-side="3d"', html)

    def test_temperature_comparison_never_substitutes_board_site_for_case(self):
        figure = Figure(figsize=(5, 3))
        ax = draw_temperature_comparison(figure, {'thermal_network': {'components': [
            {'reference': 'U1', 'junction_c': 60., 'board_site_c': 40.}]},
            'temperature_limits': {'rows': [{'reference': 'U1', 'maximum_c': 50.}]}})
        labels = ax.get_legend_handles_labels()[1]
        self.assertIn('Estimated junction', labels)
        self.assertIn('Board contact site (not package case)', labels)
        self.assertNotIn('Package case (when solved)', labels)
        self.assertIn('Maximum limit', labels)

    def test_nonuniform_3d_quads_use_actual_cell_edges(self):
        field = {"x_centers_mm": [.25, .625, 1.0625],
                 "y_centers_mm": [.25],
                 "x_edges_mm": [0, .5, .75, 1.375],
                 "y_edges_mm": [0, .5],
                 "values_c": [[30, 31, 32]]}
        quads, values = _field_quads(field, 1.6)
        self.assertEqual(values, [30, 31, 32])
        self.assertEqual([quad[1][0]-quad[0][0] for quad in quads], [.5, .25, .625])
        self.assertEqual(quads[1][0], (.5, 0, 1.6))

    def test_probe_markers_follow_displayed_field_and_keep_legacy_pins(self):
        grid = {"x_centers_mm": [2, 6], "y_centers_mm": [2, 6], "values_c": [[30, 31], [32, 33]]}
        network = {"layers": [{**grid, "name": "F.Cu"}, {**grid, "name": "In1.Cu"}]}
        probes = [
            {"label": "Front", "side": "top", "x_mm": 3, "y_mm": 3, "temperature_c": 30,
             "field_layer": "F.Cu", "source": "layered_board_model"},
            {"label": "Interior", "side": "top", "x_mm": 3, "y_mm": 3, "temperature_c": 31,
             "field_layer": "In1.Cu", "source": "layered_board_model"},
            {"label": "Junctions", "side": "top", "x_mm": 3, "y_mm": 3, "temperature_c": 32,
             "source": "component_junction_interpolation"},
            {"label": "Legacy", "side": "top", "x_mm": 3, "y_mm": 3, "temperature_c": 33},
        ]
        figure = Figure(figsize=(5, 3))
        draw_thermal_view(figure, VIEW, "Layer model: In1.Cu", network=network, probes=probes)
        labels = [artist.get_text().split()[0] for artist in figure.axes[0].texts if artist.get_text()]
        self.assertIn("Interior", labels)
        self.assertIn("Legacy", labels)
        self.assertNotIn("Front", labels)
        self.assertNotIn("Junctions", labels)
        draw_thermal_view(figure, VIEW, "Top-side map", network=network, probes=probes)
        labels = [artist.get_text().split()[0] for artist in figure.axes[0].texts if artist.get_text()]
        self.assertIn("Junctions", labels)
        self.assertIn("Legacy", labels)
        self.assertNotIn("Front", labels)
        self.assertNotIn("Interior", labels)

    def test_modes_draw_with_excluded_component(self):
        for mode in ('Top-side map','Bottom-side map','Top-side contour','Bottom-side contour',
                     'Top board model','Bottom board model','3D overview','Temperature chart'):
            figure=Figure(figsize=(5,3))
            draw_thermal_view(figure,VIEW,mode,'u2')
            self.assertTrue(figure.axes)

    def test_paired_board_maps_accept_one_shared_temperature_scale(self):
        field = {'x_centers_mm': [2, 8], 'y_centers_mm': [2, 6],
                 'values_c': [[25., 30.], [32., 35.]]}
        network = {'board_field': field, 'components': []}
        for mode in ('Top board model', 'Bottom board model'):
            figure = Figure(figsize=(5, 3))
            draw_thermal_view(figure, VIEW, mode, network=network,
                              temperature_limits_c=(20., 40.))
            self.assertEqual(tuple(figure.axes[1].get_ylim()), (20., 40.))

    def test_report_contains_map_analytics_and_excluded_row(self):
        mesh={'bounds_mm':[1.,1.,.0,2.,2.,1.],'vertices_mm':[[1.,1.,1.],[2.,1.,1.],[1.,2.,1.]],
              'triangles':[[0,1,2]]}
        view={**VIEW,'component_models':{'components':{'U1':mesh},
                   'coverage':{'loaded':['U1'],'missing':[{'reference':'U2','reason':'No enabled STEP model'}]}}}
        bundle={'board_thermal_view':view,
                'quick_therm':{'model':'Lumped steady-state screen','environment':'air','ambient_c':25,
                    'board_c':None,'coverage':{'scoped':2,'solved':1,
                        'excluded':[{'reference':'U2','issues':['missing power']}]},
                    'components':[{'reference':'U1','power_w':1.,'resistance_k_per_w':10.,
                        'junction_c':35.,'rise_above_ambient_k':10.,'heat_path':'air'}],
                    'assumptions':['Illustrative test values']}}
        with tempfile.TemporaryDirectory() as directory:
            result=write_diagnostic_report(Path(directory)/'therm.html',bundle)
            html=Path(result['html']).read_text(encoding='utf-8')
            self.assertIn('Top-side map',html)
            self.assertIn('Top-side contour',html)
            self.assertIn('Bottom-side map',html)
            self.assertIn('3D overview',html)
            self.assertIn('Temperature analytics',html)
            self.assertIn('STEP model coverage',html)
            self.assertIn('U2: No enabled STEP model',html)
            self.assertIn('"triangles":[[0,1,2]]',html)
            self.assertIn('missing power',html)
            self.assertIn('data:image/png;base64,',html)

    def test_report_includes_optional_board_heat_balance_and_3d(self):
        field={'x_centers_mm':[2,8],'y_centers_mm':[2,6],
               'values_c':[[30.,31.],[32.,33.]],'sampled_min_c':30.,'sampled_max_c':33.}
        thermal={'model':'lumped screen','environment':'air','ambient_c':25.,'board_c':None,
                 'coverage':{'scoped':1,'solved':1,'excluded':[]},
                 'components':[{'reference':'U1','power_w':1.,'resistance_k_per_w':10.,
                                'junction_c':35.,'rise_above_ambient_k':10.,'heat_path':'air'}],
                 'assumptions':[]}
        network={'model':'thin-sheet board screen','status':'converged','board_field':field,
                 'settings':{'board_k_w_mk':.3},'assumptions':['No CFD'],
                 'components':[{'reference':'U1','side':'top','heat_path':'board',
                                'source_heat_path':'air','board_site_c':32.,'sink_c':None,'junction_c':None}],
                 'heat_balance':{'input_w':1.,'board_convection_w':.6,'board_radiation_w':.4,
                                 'sink_convection_w':0.,'sink_radiation_w':0.,'residual_w':0.}}
        with tempfile.TemporaryDirectory() as directory:
            path=write_diagnostic_report(Path(directory)/'model.html',
                 {'quick_therm':thermal,'board_thermal_view':VIEW,'thermal_network':network})['html']
            html=Path(path).read_text(encoding='utf-8')
            self.assertIn('Top board model',html)
            self.assertIn('Bottom board model',html)
            self.assertIn('3D overview',html)
            self.assertIn('Board-network component sites',html)
            self.assertIn('Mean-contact junction estimate',html)
            self.assertIn('residual',html)

    def test_layered_field_mount_flux_and_report(self):
        field={'id':0,'name':'F.Cu','z_mm':0.0175,
               'x_centers_mm':[2,8],'y_centers_mm':[2,6],
               'values_c':[[20.,21.],[22.,23.]],'sampled_min_c':20.,'sampled_max_c':23.}
        other={**field,'id':31,'name':'B.Cu','z_mm':1.5825,
               'values_c':[[15.,16.],[17.,18.]],'sampled_min_c':15.,'sampled_max_c':18.}
        network={'model':'layer-resolved screen','status':'converged','layers':[field,other],
                 'settings':{'dielectric_k_w_mk':.3},'assumptions':['test'],
                 'components':[{'reference':'U1','side':'top','board_site_c':22.,'junction_c':None}],
                 'mounts':[{'id':'hole-1','temperature_c':10.,'heat_flux_w':.7}],
                 'heat_balance':{'input_w':1.,'convection_w':.2,'radiation_w':.1,
                                 'mount_flux_w':.7,'residual_w':0.}}
        for mode in ('Layer model: F.Cu','Layer model: B.Cu','3D overview'):
            figure=Figure(figsize=(5,3))
            draw_thermal_view(figure,VIEW,mode,network=network)
            self.assertTrue(figure.axes)
        thermal={'model':'lumped screen','environment':'air','ambient_c':20.,'board_c':None,
                 'coverage':{'scoped':1,'solved':1,'excluded':[]},
                 'components':[{'reference':'U1','power_w':1.,'resistance_k_per_w':10.,
                                'junction_c':30.,'rise_above_ambient_k':10.,'heat_path':'air'}],
                 'assumptions':[]}
        with tempfile.TemporaryDirectory() as directory:
            path=write_diagnostic_report(Path(directory)/'layered.html',
                {'quick_therm':thermal,'board_thermal_view':VIEW,'thermal_network':network})['html']
            html=Path(path).read_text(encoding='utf-8')
            self.assertIn('Layer model: F.Cu',html)
            self.assertIn('Fixed-temperature contacts',html)
            self.assertIn('hole-1',html)
            self.assertIn('Layer temperature peaks',html)

    def test_calculix_report_labels_imported_field_and_lower_face(self):
        field={'name':'F.Cu','z_mm':0.,'x_centers_mm':[2,8],'y_centers_mm':[2,6],
               'values_c':[[30.,31.],[32.,33.]],'sampled_min_c':30.,'sampled_max_c':33.}
        bottom={**field,'name':'B.Cu','z_mm':1.6,
                'values_c':[[20.,20.],[20.,20.]],'sampled_min_c':20.,'sampled_max_c':20.}
        network={'model':'CalculiX 3D steady conduction','status':'completed',
                 'layers':[field,bottom],'settings':{'bottom_temperature_c':20},
                 'assumptions':['Entire lower face fixed'],
                 'components':[{'reference':'U1','side':'top','board_site_c':31.,'junction_c':None}],
                 'heat_balance':{'source_w':1.,'bottom_outflow_w':1.,'residual_w':0.}}
        thermal={'model':'lumped screen','environment':'air','ambient_c':20.,'board_c':None,
                 'coverage':{'scoped':1,'solved':1,'excluded':[]},
                 'components':[{'reference':'U1','power_w':1.,'resistance_k_per_w':10.,
                                'junction_c':30.,'rise_above_ambient_k':10.,'heat_path':'air'}],
                 'assumptions':[]}
        with tempfile.TemporaryDirectory() as directory:
            path=write_diagnostic_report(Path(directory)/'calculix.html',
                {'quick_therm':thermal,'board_thermal_view':VIEW,'thermal_network':network})['html']
            html=Path(path).read_text(encoding='utf-8')
            self.assertIn('Imported CalculiX nodal temperatures',html)
            self.assertIn('lower-face outflow',html)
            self.assertIn('interpolated CalculiX board-surface',html)


if __name__=='__main__':unittest.main()
