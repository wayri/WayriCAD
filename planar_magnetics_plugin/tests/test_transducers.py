"""Analytical checks of signed RMS responses and open winding geometry."""
import json
import math
import unittest

from planar_magnetics_plugin.transducers import Inputs, MODES, design, response, report


class TransducerTests(unittest.TestCase):
    def test_toroid_linkage_and_continuity(self):
        coil = design(Inputs(xyz=(1,-2,0)))
        # Independent radial midpoint quadrature for a centered 1 A primary.
        flux = sum(2e-7/(.0103+.0094*(i+.5)/10000) for i in range(10000))
        self.assertAlmostEqual(coil.mutual_h/(flux*.0094/10000*.0016*24),1,places=8)
        self.assertEqual(len(coil.vias),47)
        for a,b,v in zip(coil.segments,coil.segments[1:],coil.vias):
            self.assertEqual((a.x2_mm,a.y2_mm),(b.x1_mm,b.y1_mm))
            self.assertEqual((v.x_mm,v.y_mm),(a.x2_mm,a.y2_mm))
            self.assertEqual((a.layer,b.layer),(v.from_layer,v.to_layer))
        x,y,z=response(coil,1000)
        self.assertAlmostEqual(x['open_circuit_v'],math.tau*1000*coil.mutual_h)
        self.assertEqual(x['output_rms']*2,y['output_rms'])
        self.assertAlmostEqual(y['phase_deg']-x['phase_deg'],180)
        self.assertIsNone(z['phase_deg'])
        self.assertLess(x['output_rms'],x['open_circuit_v'])

    def test_pickup_area_matches_continuous_spiral(self):
        coil = design(Inputs(mode=MODES[1],turns=10))
        r1,r2 = .01985,.01435
        expected = math.pi*10*(r1*r1+r1*r2+r2*r2)/3
        self.assertLess(abs(coil.area_turn_m2/expected-1),.005)
        self.assertEqual(response(coil,2)[2]['open_circuit_v'],
                         2*response(coil,1)[2]['open_circuit_v'])
        self.assertFalse(coil.vias)

    def test_speaker_motional_resistance_and_energy(self):
        d = Inputs(mode=MODES[2],turns=10)
        coil = design(d)
        row = response(coil,coil.mechanical_hz)[2]
        w = math.sqrt(d.spring_n_m/(d.mass_g*.001))
        real = coil.resistance_ohm+d.force_factor_tm**2/d.damping_ns_m
        self.assertAlmostEqual(row['impedance_ohm'],math.hypot(real,w*coil.inductance_h))
        self.assertAlmostEqual(row['current_a']**2*real,
                               row['copper_w']+row['velocity_m_s']**2*d.damping_ns_m)
        self.assertAlmostEqual(row['velocity_m_s'],row['output_rms']*w)

    def test_json_and_limits(self):
        for mode in MODES:
            data = report(design(Inputs(mode=mode,turns=10)))
            self.assertEqual(len(data['samples']),81)
            self.assertEqual(data['samples'][40]['hz'],1000)
            json.dumps(data,allow_nan=False)
        for d in (Inputs(aperture_mm=40),Inputs(turns=120),Inputs(load_ohm=0),
                  Inputs(xyz=(1,2,math.nan)),Inputs(frequency_hz=0)):
            with self.assertRaises(ValueError):
                design(d)
