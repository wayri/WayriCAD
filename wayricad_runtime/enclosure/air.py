"""Staggered Cartesian Boussinesq air. Artificial compressibility for steady solutions."""
import numpy as np
from . import check
try:
    from numba import njit
except ImportError:
    def njit(**options):
        def unavailable(*args):
            raise ValueError("The optional airflow solver needs numba in the analysis runtime")
        return lambda fn:unavailable


@njit(nogil=True)
def advance(mask,stride,u,v,p,t,s,active,steps,dx,nu,alpha,g,sound,dt):
    # u[a,i] is flux velocity from cell i to its positive neighbour.
    # mask 0 fluid, 1 conjugate surface, 2 isothermal wall, 3 adiabatic.
    c=dt/dx
    for step in range(steps):
        for i in active:
            div=u[0,i]-u[0,i-stride[0]]+u[1,i]-u[1,i-stride[1]]+u[2,i]-u[2,i-1]
            p[i]-=sound*sound*c*div
        for i in active:
            q=t[i]
            adv=0.
            cond=0.
            for a in range(3):
                h=stride[a]
                if mask[i+h]==0:
                    adv+=u[a,i]*(q if u[a,i]>=0 else t[i+h])
                    cond+=t[i+h]-q
                elif mask[i+h]!=3:
                    cond+=2*(t[i+h]-q)
                if mask[i-h]==0:
                    adv-=u[a,i-h]*(t[i-h] if u[a,i-h]>=0 else q)
                    cond+=t[i-h]-q
                elif mask[i-h]!=3:
                    cond+=2*(t[i-h]-q)
                if mask[i+h]!=0:
                    continue
                x=u[a,i]
                lap=0.
                transport=0.
                for b in range(3):
                    k=stride[b]
                    if stride[0]==3*stride[1] and b==1:
                        continue
                    if a==b:
                        left=u[a,i-k]
                        right=u[a,i+k]
                        plus=.5*(x+right)
                        minus=.5*(x+left)
                    else:
                        plus=.5*(u[b,i]+u[b,i+h])
                        minus=.5*(u[b,i-k]+u[b,i+h-k])
                        right=u[a,i+k] if mask[i+k]==0 and mask[i+k+h]==0 else -x
                        left=u[a,i-k] if mask[i-k]==0 and mask[i-k+h]==0 else -x
                    lap+=right+left-2*x
                    transport+=plus*(x if plus>=0 else right)-minus*(left if minus>=0 else x)
                force=(g*.5*(q+t[i+h])) if a==2 else 0.
                v[a,i]=x+c*(p[i]-p[i+h]-transport+nu/dx*lap+force*dx)
            s[i]=q+c*(alpha/dx*cond-adv)
        u,v=v,u
        t,s=s,t


class Air:
    def __init__(self,mask,mm,nu=1.65e-5,alpha=2.33e-5,g=9.81/303,sound=.55):
        self.mask=mask.ravel().copy()
        self.shape=mask.shape
        self.stride=np.array([mask.shape[1]*mask.shape[2],mask.shape[2],1])
        self.active=np.flatnonzero(self.mask==0)
        check(len(self.active)>0 and len(self.active)<550000,"Air domain size unsupported")
        self.t=np.zeros(mask.size)
        self.p=self.t.copy()
        self.u=np.zeros((3,mask.size))
        self.dx=mm*.001
        self.params=(self.dx,nu,alpha,g,sound,min(.33*self.dx/sound,.112*self.dx**2/max(nu,alpha)))

    def run(self,steps):
        check(steps%2==0,"Even step count required")
        before=self.u.copy()
        advance(self.mask,self.stride,self.u,self.u.copy(),self.p,self.t,self.t.copy(),
                self.active,steps,*self.params)
        i=self.active
        check(np.isfinite(self.u).all() and np.isfinite(self.t).all(),"Unstable CFD solve")
        div=sum(self.u[a,i]-self.u[a,i-k] for a,k in enumerate(self.stride))
        speed=max(1e-12,float(abs(self.u).max()))
        return dict(max_component_m_s=speed,relative_motion=float(abs(self.u-before).max()/speed),
                    rms_divergence=float(np.sqrt(np.mean(div**2))/speed))


def benchmark(n=24,ra=1e4):
    # Square heated cavity extruded along y with slip symmetry by translation.
    # Use a central 2D slice with suppressed y velocity and zero y flux.
    mask=np.full((n+2,3,n+2),3,np.int8)
    mask[1:-1,1,1:-1]=0
    mask[0,1,:]=mask[-1,1,:]=2
    air=Air(mask,1000/n,nu=.71,alpha=1.,g=ra*.71,sound=85.)
    T=air.t.reshape(mask.shape)
    T[0,:,:]=1.
    T[1:-1,1,1:-1]=(1-(np.arange(n)+.5)/n)[:,None]
    for _ in range(20):
        stats=air.run(1000)
        if stats["relative_motion"]<.00005:
            break
    return dict(n=n,Nu=float(2*n*(1-T[1,1,1:-1]).mean()),**stats)
