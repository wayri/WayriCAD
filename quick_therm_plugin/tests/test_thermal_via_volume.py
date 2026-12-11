"""Analytical and topology checks for the explicit 3D via coupon."""
import math
import unittest

import numpy as np

from quick_therm_plugin.thermal_via_volume import build_via_coupon, via_profile
from quick_therm_plugin.thermal_volume import solve_volume


def inputs(**overrides):
    via = {"id":"V1", "kind":"via", "x_mm":5., "y_mm":10., "drill_mm":.15,
           "span_layers":[0,31], "contact_layers":[0,31],
           "outer_diameters_mm":{"0":.35, "31":.35}}
    layers = [{"id":0, "name":"F.Cu", "z_mm":.02, "thickness_mm":.04},
              {"id":31, "name":"B.Cu", "z_mm":.58, "thickness_mm":.04}]
    settings = dict(half_width_mm=.3, pitch_mm=.2, sector_count=16, plating_divisions=2,
                    plating_mm=.025, dielectric_k_w_mk=1., copper_k_w_mk=1., bottom_c=20, top_c=50)
    settings.update(overrides)
    return via, layers, settings


def solve(mesh):
    return solve_volume(**{name:value for name,value in mesh.items() if name!="material_ids"})


class ViaVolumeTests(unittest.TestCase):
    def test_linear_solution_and_positive_downward_wall_heat(self):
        via,layers,settings = inputs()
        layers[0]["z_mm"] = math.nextafter(layers[0]["z_mm"], math.inf)
        mesh,evidence,indices = build_via_coupon(via,layers,**settings)
        result,audit = solve(mesh)
        z = mesh["nodes_mm"][:,2]
        np.testing.assert_allclose(result, 20.+30.*z/.6, atol=1e-10)
        profile = via_profile(mesh,evidence,indices,result)
        expected_heat = evidence["wall_cross_section_mm2"]*1e-6*30./(.6e-3)
        np.testing.assert_allclose(profile["axial_wall_heat_w"], expected_heat, atol=1e-12)
        self.assertAlmostEqual(audit["balance_w"], 0., places=12)
        self.assertEqual([row["id"] for row in profile["land_layers"]], [0,31])

    def test_wall_and_lands_share_conformal_faces_and_fill_is_separate(self):
        via,layers,settings = inputs(fill_k_w_mk=2., copper_k_w_mk=385.)
        mesh,meta,_ = build_via_coupon(via,layers,**settings)
        tets = mesh["tetrahedra"]
        materials = mesh["material_ids"]
        xyz = mesh["nodes_mm"][tets]
        volumes = np.abs(np.linalg.det(xyz[:,1:]-xyz[:,:1]))/6
        bore = (.15/2)**2*settings["sector_count"]/2*math.sin(2*math.pi/settings["sector_count"])
        self.assertAlmostEqual(volumes[materials==3].sum(), bore*.6, places=11)
        self.assertAlmostEqual(volumes[materials==1].sum(), meta["wall_cross_section_mm2"]*.6, places=11)
        self.assertAlmostEqual(volumes.sum(), (.3*2)**2*.6, places=11)
        # Every shared triangle is conformal and paired at most twice.
        faces=np.sort(tets[:,[[0,1,2],[0,1,3],[0,2,3],[1,2,3]]].reshape(-1,3),axis=1)
        order=np.lexsort(faces.T[::-1])
        grouped=faces[order]
        repeat=np.all(grouped[1:]==grouped[:-1],axis=1)
        self.assertFalse(np.any(repeat[1:] & repeat[:-1]))
        neighboring=np.repeat(materials,4)[order]
        pairs={tuple(sorted(p)) for p in zip(neighboring[:-1][repeat],neighboring[1:][repeat])}
        self.assertTrue({(0,1),(0,2),(1,2),(1,3)} <= pairs)
        self.assertEqual(len(mesh["link_nodes"]),0)

    def test_caps_are_separate_solids_and_do_not_implicitly_fill_drilled_bore(self):
        cap = {"diameter_mm":.18,"thickness_mm":.012,"conductivity_w_mk":385.}
        via,layers,settings = inputs(top_c=None,heat_w=.01,copper_k_w_mk=385.,
                                     caps={"top":cap,"bottom":dict(cap,thickness_mm=.024)})
        mesh,meta,indices = build_via_coupon(via,layers,**settings)
        xyz = mesh["nodes_mm"][mesh["tetrahedra"]]
        volumes = np.abs(np.linalg.det(xyz[:,1:]-xyz[:,:1]))/6
        mask = mesh["material_ids"]
        cap_area = (.18/2)**2*settings["sector_count"]/2*math.sin(2*math.pi/settings["sector_count"])
        expected = {"top":4,"bottom":5}
        self.assertFalse(np.any(mask==3))
        for side,partition in expected.items():
            self.assertAlmostEqual(volumes[mask==partition].sum(),cap_area*meta["caps"][side]["thickness_mm"],places=12)
        self.assertAlmostEqual(mesh["nodes_mm"][:,2].max(),.612)
        self.assertAlmostEqual(mesh["nodes_mm"][:,2].min(),-.024)
        self.assertEqual(len(np.unique(mesh["tetrahedra"])),len(mesh["nodes_mm"]))
        self.assertFalse(np.any((mesh["nodes_mm"][mesh["fixed_nodes"],2] == 0.)
                                & (np.linalg.norm(mesh["nodes_mm"][mesh["fixed_nodes"],:2]-[5,10],axis=1)<.09-1e-10)))
        result,audit = solve(mesh)
        profile = via_profile(mesh,meta,indices,result)
        self.assertAlmostEqual(audit["input_w"],.01,places=12)
        self.assertAlmostEqual(audit["balance_w"],0.,places=12)
        self.assertAlmostEqual(profile["depth_mm"][0],0.)
        self.assertAlmostEqual(profile["depth_mm"][-1],.6)
        self.assertAlmostEqual(profile["caps"]["bottom"]["outer_mean_temperature_c"],20.)
        self.assertGreater(profile["caps"]["top"]["outer_mean_temperature_c"],
                           profile["caps"]["top"]["inner_mean_temperature_c"])

    def test_independent_single_cap_and_filled_bore_share_conformal_faces(self):
        cap = {"diameter_mm":.35,"thickness_mm":.02,"conductivity_w_mk":180.}
        via,layers,settings = inputs(fill_k_w_mk=1.2,caps={"top":cap})
        mesh,meta,_ = build_via_coupon(via,layers,**settings)
        tets = mesh["tetrahedra"]
        faces = np.sort(tets[:,[[0,1,2],[0,1,3],[0,2,3],[1,2,3]]].reshape(-1,3),axis=1)
        order=np.lexsort(faces.T[::-1])
        adjacent=faces[order]
        pairs=np.all(adjacent[1:]==adjacent[:-1],axis=1)
        labels=np.repeat(mesh["material_ids"],4)[order]
        interfaces={tuple(sorted(pair)) for pair in zip(labels[:-1][pairs],labels[1:][pairs])}
        self.assertTrue({(1,4),(2,4),(3,4)} <= interfaces)
        self.assertNotIn(5,mesh["material_ids"])
        self.assertEqual(meta["fill_k_w_mk"],1.2)
        result,audit=solve(mesh)
        self.assertAlmostEqual(result.max(),50.)
        self.assertAlmostEqual(audit["balance_w"],0.,places=12)

    def test_capping_rejects_unbound_geometry_and_preserves_uncapped_mesh(self):
        via,layers,settings = inputs()
        reference,_,_ = build_via_coupon(via,layers,**settings)
        explicit_open,_,_ = build_via_coupon(via,layers,**settings,caps={})
        for key in reference:
            np.testing.assert_array_equal(reference[key],explicit_open[key])
        cap = {"diameter_mm":.2,"thickness_mm":.01,"conductivity_w_mk":385.}
        invalid = (
            {"inner":cap}, {"top":{"diameter_mm":.3}},
            {"top":dict(cap,diameter_mm=.15)}, {"top":dict(cap,diameter_mm=.36)},
            {"top":dict(cap,thickness_mm=0.)}, {"top":dict(cap,conductivity_w_mk=True)},
        )
        for caps in invalid:
            with self.subTest(caps=caps),self.assertRaises(ValueError):
                build_via_coupon(via,layers,**settings,caps=caps)

    def test_flux_load_is_conservative_and_rejects_inconsistent_profiles(self):
        via,layers,settings = inputs(top_c=None, heat_w=.01, copper_k_w_mk=385.,
                                     side_temperatures_c=[23.,20.])
        mesh,evidence,indices = build_via_coupon(via,layers,**settings)
        solved,audit = solve(mesh)
        self.assertAlmostEqual(audit["input_w"],.01,places=13)
        self.assertAlmostEqual(audit["balance_w"],0,places=12)
        self.assertGreater(via_profile(mesh,evidence,indices,solved)["axial_wall_heat_w"][0],0)
        with self.assertRaisesRegex(ValueError,"agree"):
            build_via_coupon(via,layers,**dict(settings,side_temperatures_c=[23.,19.]))
        with self.assertRaisesRegex(ValueError,"complete ordered"):
            build_via_coupon(dict(via,span_layers=[0]),layers,**settings)


if __name__=="__main__":
    unittest.main()
