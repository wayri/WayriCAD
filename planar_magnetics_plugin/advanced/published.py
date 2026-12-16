"""EI38 Table 3 reconstruction for comparison with the 2026 flyback study.
The original winding artwork, fixture and full material curves are unavailable.
"""
import math
import numpy as np
from .fields3d import edges,gradient_system,sides
from .design import check


def reconstruct(order,pitch=.5):
    check(order in ("PSSP","PPSS") and .28<=pitch<=1,"Use a published four-layer pattern")
    # Centre leg dimensions from Ae and E width. Uniform rectangular turn paths.
    hx=192/25.4/2
    hy=12.7
    def axis(r):
        n=int(math.ceil(r/pitch))
        return (np.arange(2*n)-n+.5)*pitch
    x,y=axis(27),axis(33)
    t=.09 if order=="PSSP" else .035
    lam=[t,.32,.035,.8,.035,.32,t]
    void=(7.62-sum(lam))/2
    dz=np.r_[np.full(6,1.25),np.full(4,1.095),np.full(4,void/4),lam,
             np.full(4,(void-.178)/4),.178,np.full(4,1.095), np.full(6,1.25)]
    z=dz.cumsum()-dz/2-dz.sum()/2
    X,Y,Z=np.ix_(x,y,z)
    widths=[np.array(pitch),np.array(pitch),dz[None,None,:]]
    shape=(len(x),len(y),len(z))
    core=(abs(X)<19.05)&(abs(Y)<hy)&(abs(Z)<8.19)&((abs(Z)>3.81)|
        ((abs(X)<hx)&(Z<3.81-.178))|(abs(X)>hx+11.4))
    # Independent closed rectangular turns. Lateral shifts average over the foil width.
    offset=np.maximum(abs(X)-hx,abs(Y)-hy)
    fixed=np.zeros(shape,bool)
    V=np.zeros(shape)
    q=[np.zeros(tuple(n-int(i==j) for i,n in enumerate(shape))) for j in range(3)]
    for i,side in enumerate(order):
        k=14+2*i
        count,width,amps=(9,.92,1) if side=="P" else (3,3.,-3)
        for c in 2.2+(.5+np.arange(count))*9.2/count:
            strip=abs(offset[:,:,0]-c)<=width/2
            fixed[:,:,k]|=strip
            V[:,:,k][strip]=float(side=="P")
            q[2][:,:,k-1:k+1]+=np.clip((c-offset)/width+.5,0,1)*amps/2
    material=np.where(core,1800.,1.)
    fixed_m=np.zeros(shape,bool)
    fixed_m[0,0,0]=True
    _,l,rl=gradient_system(shape,edges(widths,material),q,fixed_m,np.zeros(shape))
    material=np.where((offset>0)&(offset<11.4)&(abs(Z)<sum(lam)/2),4.1,1.)
    material[fixed]=np.inf
    w=edges(widths,material)
    for k,item in enumerate(w):
        a,b=sides(k)
        item[fixed[a]&fixed[b]]=0
    _,cap,rc=gradient_system(shape,w,[np.zeros_like(v) for v in w],fixed,V)
    return dict(order=order,pitch_mm=pitch,leak_uH=l*.4*np.pi,C_pF=cap*8.8541878128,
                residual=max(rl,rc),shape=shape,source="https://doi.org/10.18618/REP.e202623",
                assumptions="Closed rectangular turns, inferred leg and yoke, relative permeability 1800, εr 4.1. Missing fixture, fringing at terminations and frequency-dependent current redistribution.")
