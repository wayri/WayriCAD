import unittest
import numpy as np
from planar_magnetics_plugin.advanced.fields3d import edges,gradient_system,winding,solve3d
from planar_magnetics_plugin.advanced.passive import bank
from planar_magnetics_plugin.advanced.design import preset


class FieldTests(unittest.TestCase):
    def test_plate_exact_series_dielectrics(self):
        shape=(4,5,6)
        material=np.ones(shape)
        material[:,:,1:3]=4
        fixed=np.zeros(shape,bool)
        fixed[:,:,[0,-1]]=True
        material[fixed]=np.inf
        values=np.zeros(shape)
        values[:,:,0]=1
        w=edges([np.array(1.),np.array(1.),np.ones((1,1,6))],material)
        for v in w:
            v[v>1e20]=0
        _,c,res=gradient_system(shape,w,[np.zeros_like(v) for v in w],fixed,values)
        self.assertAlmostEqual(c,.001*20/(2/4+2),places=10)
        self.assertLess(res,1e-8)

    def test_infinite_opposed_sheets(self):
        # Exact uniform field in three centre rows, zero outside.
        shape=(6,7,4)
        w=edges([np.array(1.),np.array(1.),np.ones((1,1,4))],np.ones(shape))
        q=[np.zeros_like(v) for v in w]
        q[2][:,2:5,:]=1
        fixed=np.zeros(shape,bool)
        fixed[:,:,[0,-1]]=True
        _,energy,_=gradient_system(shape,w,q,fixed,np.zeros(shape))
        self.assertAlmostEqual(energy,.001*6*3*3,places=10)

    def test_signed_path(self):
        x=np.array([-1.,.5,2.])
        p=[(0,0),(1,0),(1,1),(0,1),(0,0)]
        self.assertEqual(winding(p,x,x).sum(),1)
        self.assertEqual(winding(p[::-1],x,x).sum(),-1)

    def test_guard(self):
        with self.assertRaises(ValueError):
            solve3d(preset(0))
        with self.assertRaises(ValueError):
            bank(5001)
        self.assertEqual(bank(5000)["cells"],25)
        self.assertEqual(bank(1)["cells"],1)
