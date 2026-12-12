import unittest

from quick_therm_plugin.junction_margins import SampledMargins, headroom


class HeadroomTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(reference='U<1>', minimum_c=0, maximum_c=80, status='PASS')
        self.samples = SampledMargins({'rows': [self.row]})

    def test_signed_margin(self):
        self.assertEqual(headroom(self.row, -3), (-3, 'Minimum'))
        self.assertEqual(headroom(self.row, 70), (10, 'Maximum'))
        self.assertEqual(headroom(self.row, 80), (0, 'Maximum'))
        self.assertIsNone(headroom(dict(self.row, status='UNKNOWN'), 20))
        self.assertIsNone(headroom(self.row, None))

    def test_excursion_survives_cooldown(self):
        for t, v in enumerate([20, 85, 90, 35]):
            self.samples.observe(t, [dict(reference='U<1>', junction_c=v)])
        self.assertEqual(self.samples.status, 'FAIL')
        self.assertEqual(self.samples.worst['U<1>'], (-10, 'Maximum', 2, 90))
        self.assertEqual(self.samples.first_violation['U<1>'], 1)
        self.assertIn('U&lt;1&gt;', self.samples.html())

    def test_body_or_missing_frame_blocks_clearance(self):
        self.samples.observe(0, [dict(reference='U<1>', junction_c=22)])
        self.assertEqual(self.samples.status, 'Within sampled limits')
        self.samples.observe(1, [dict(reference='U<1>', temperature_kind='body', junction_c=90)])
        self.samples.observe(2, [])
        self.assertEqual(self.samples.status, 'UNKNOWN')
        self.assertIn('1/3', self.samples.html())
