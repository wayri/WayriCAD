"""Terminal EMI sensitivity. RMS harmonics, SI inputs except named fields."""
import math
import numpy as np
from .design import check


def spectrum(matrix,hz,delta_V,duty=.25,rise_ns=10,delay_ns=None,receiver_ohm=50,
             return_nH=100,wire_m=.1,distance_m=10,harmonics=150):
    C=np.asarray(matrix["matrix_pF"],float)*1e-12
    check(C.shape==(6,6) and np.allclose(C,C.T,atol=1e-18) and
          abs(C.sum(axis=1)).max()<1e-17 and np.linalg.eigvalsh(C).min()>-1e-18,"Invalid matrix")
    delta=np.asarray(delta_V,float)
    delay=np.asarray(delay_ns if delay_ns is not None else [0]*6,float)
    check(delta.shape==delay.shape==(6,) and np.isfinite(delta).all() and np.isfinite(delay).all(),
          "Provide six finite terminal swings and delays")
    check(0<hz<=1e6 and 0<rise_ns*1e-9*hz<min(duty,1-duty) and 0<receiver_ohm<1e6
          and 0<=return_nH<=1e6 and 0<wire_m<=10 and 0<distance_m<=1000 and
          isinstance(harmonics,int) and 1<=harmonics<=4096,"Invalid switching or fixture parameters")
    n=np.arange(1,harmonics+1)
    f=n*hz
    omega=2*np.pi*f
    def sinc(x):
        # Exact nulls at positive integer multiples, within roundoff.
        i=np.rint(x)
        return np.where((i>0)&(abs(x-i)<=4*np.spacing(x)),0.,np.sinc(x))
    pulse=np.sqrt(2)*duty*sinc(n*duty)*sinc(f*rise_ns*1e-9)
    drive=pulse[:,None]*delta*np.exp(-1j*omega[:,None]*delay*1e-9)
    # Work in relative potentials to reject a common shift exactly.
    drive=drive-drive[:,:1]
    # Receiver and return inductance between secondary common node and primary ground.
    s=np.array([0,0,0,1,1,1])
    current=-1j*omega*(drive@C@s)/(1+1j*omega*(s@C@s)*(receiver_ohm+1j*omega*return_nH*1e-9))
    volts=abs(current)*receiver_ohm
    wavelength=299792458/f
    valid=(wire_m<=wavelength/10)&(distance_m>=wavelength)
    field=60*np.pi*wire_m*abs(current)/(wavelength*distance_m)
    rows=[dict(Hz=float(freq),A_rms=float(amp),V_rms=float(v),
               dBuV=20*math.log10(v*1e6) if v>1e-15 else None,
               V_m_rms=float(e) if ok else None) for freq,amp,v,e,ok in zip(f,abs(current),volts,field,valid)]
    return dict(harmonics=rows,band_A_rms=float(np.linalg.norm(current)),peak_line=rows[np.argmax(volts)],
                valid_far_field_lines=int(valid.sum()),inputs=dict(delta_V=delta.tolist(),delay_ns=delay.tolist(),
                frequency_Hz=hz,receiver_ohm=receiver_ohm,return_nH=return_nH,wire_m=wire_m,
                distance_m=distance_m,duty=duty,rise_ns=rise_ns),
                scope="Illustrative periodic CM loop and broadside short uniform-current wire. No LISN detector, chassis, DM emission, winding resonances or compliance.")


def compare(measured,predicted):
    check(measured and set(measured)==set(predicted),"Measurement keys differ")
    out={}
    for key,value in measured.items():
        check(value>0 and predicted[key]>=0 and math.isfinite(value) and math.isfinite(predicted[key]),
              "Use positive measurements and finite predictions")
        out[key]=dict(reference=value,model=predicted[key],error_pct=100*(predicted[key]/value-1))
    return out


def paper():
    """Reconstruct uniform-sheet energy using Table 3. Do not fit to Table 5."""
    cases={}
    for name,order,measured in [("PT-B","PSSP",dict(leak_uH=1.98,C_pF=246.15)),
                               ("PT-B*","PPSS",dict(leak_uH=4.34,C_pF=114.26))]:
        # Rectangular centre post derived from area, approximate mean path.
        mlt=2*(25.4+192/25.4)+8*(2.2+9.2/2)
        gaps=[.32,.8,.32]
        turns=np.array([9 if side=="P" else -9 for side in order])
        mmf=np.cumsum(turns)
        foil=np.array([.09,.035,.035,.09]) if name=="PT-B" else np.full(4,.035)
        start=mmf-turns
        integral=np.dot(gaps,mmf[:-1]**2)+np.dot(foil,(start**2+start*mmf+mmf**2)/3)
        leakage=4e-7*np.pi*mlt/9.2*integral*1e3
        c=sum(8.8541878128e-3*4.1*mlt*9*.92/gap for i,gap in enumerate(gaps) if order[i]!=order[i+1])
        cases[name]=dict(order=order,estimate=compare(measured,dict(leak_uH=leakage,C_pF=c)))
    return dict(source="https://doi.org/10.18618/REP.e202623",tables=[3,5],cases=cases,
                assumptions="EI38, extrapolated rectangular turn length, 9.2 mm sheet, relative permittivity 4.1, 35 µm except PT-B outer 90 µm. Static MMF and overlap versus 160 kHz leakage and reported interwinding C. No gap fringing or leads.",
                resonance=dict(source="https://www.princeton.edu/~minjie/files/chen-planarmodel-2016.pdf",
                comparison=compare(dict(MHz=128.31),dict(MHz=162.41)),note="Figure 20. Published model vs measurement, not a WayriCAD prediction."))
