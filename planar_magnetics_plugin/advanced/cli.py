"""Run locally with python -m planar_magnetics_plugin.advanced.cli."""
import argparse
import json
from pathlib import Path
from .design import preset, PRESETS
from .study import study
from .export import export, text
from .report import summary


def main():
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    p = argparse.ArgumentParser(description="Quick Magnetics • detached winding studies")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--input",type=Path)
    source.add_argument("--preset",type=int,choices=range(len(PRESETS)),default=0,
                        help=", ".join(f"{i} {name}" for i,name in enumerate(PRESETS)))
    p.add_argument("--export",type=Path,help="New folder for design, results and PCB coupons")
    p.add_argument("--json",action="store_true")
    p.add_argument("--sweep",action="store_true",help="Rank the bounded 200 W design family in JSON")
    p.add_argument("--thermal-h",type=float,help="QuickTherm effective face coefficient W/m²K at 25 °C")
    p.add_argument("--rank",action="store_true",help="Compare the E32 family across operating corners")
    p.add_argument("--corners",action="store_true",help="Screen the chosen E32 forward transformer")
    p.add_argument("--limits",type=Path,help="JSON override of operating grids or targets")
    p.add_argument("--field3d",choices=("primary","secondary","balanced","electric"))
    p.add_argument("--pitch",type=float,default=.6)
    p.add_argument("--sub",type=int,default=1)
    p.add_argument("--passive-cm2",type=float,help="Effective collector area at 5 W/m²K, 0 for bare")
    p.add_argument("--ambient",type=float,default=25)
    p.add_argument("--bank-w",type=float,help="Independent 48/12 V forward cells, 1 to 5000 W total")
    p.add_argument("--advanced",choices=["matrix","copper","ferrite","emissions","publication"])
    p.add_argument("--settings",type=Path,help="Advanced case override JSON")
    p.add_argument("--optimize-vias",action="store_true")
    p.add_argument("--mesh-contacts",action="store_true")
    p.add_argument("--harmonic-contacts",action="store_true",help="Frequency-dependent site sharing and solder loss")
    p.add_argument("--core-clamp",type=float,help="Core to passive collector K/W")
    p.add_argument("--mount",choices=["integrated","smd","tht"],help="No-heatsink 3D airflow · preset 20")
    p.add_argument("--base-pcb")
    p.add_argument("--center-mm",type=float,nargs=2)
    p.add_argument("--vacuum",action="store_true")
    p.add_argument("--core-strap",action="store_true")
    p.add_argument("--contact-w-k",type=float,default=.5)
    p.add_argument("--clip-k-w",type=float,default=5.)
    p.add_argument("--host-mm",type=float,default=80)
    p.add_argument("--host-planes",type=float,default=2)
    p.add_argument("--air-mm",type=float,default=2)
    p.add_argument("--no-radiation",action="store_true")
    args = p.parse_args()
    if (args.base_pcb or args.vacuum) and not args.mount or args.core_strap and not args.vacuum or args.center_mm and not args.base_pcb:
        p.error("Specify --mount, use --core-strap with --vacuum and --center-mm with --base-pcb")
    if args.mount and (args.thermal_h is not None or args.passive_cm2 is not None or args.advanced or
                       args.bank_w is not None or args.rank or args.sweep or args.field3d or args.core_clamp):
        p.error("Use --mount independently of fixed film, collector and other sweeps")
    if args.settings and not args.advanced:
        p.error("Use --settings with --advanced")
    if args.advanced and (args.rank or args.sweep or args.bank_w is not None or args.field3d or args.corners or
                          args.passive_cm2 is not None or args.thermal_h is not None):
        p.error("Run advanced studies independently")
    if sum([args.bank_w is not None,args.rank,args.sweep])>1 or (
            args.rank or args.sweep or args.bank_w is not None) and (args.field3d or args.passive_cm2 is not None):
        p.error("Run bank, sweep and ranking independently")
    if args.bank_w is not None:
        if args.input or args.export or args.preset or args.corners or args.limits or args.thermal_h is not None:
            p.error("The bank uses the fixed paired E32 template")
        from .passive import bank
        try:
            print(text(bank(args.bank_w)))
        except ValueError as exc:
            p.error(str(exc))
        return
    if args.limits and not (args.rank or args.corners):
        p.error("Use limits with --rank or --corners")
    if args.sweep and (args.rank or args.corners):
        p.error("Use --sweep separately")
    if args.sweep:
        if args.input or args.export or args.thermal_h is not None or args.preset:
            p.error("Run the fixed comparison separately from an individual study")
        from .optimize import sweep
        print(text(sorted(sweep(),key=lambda a:a["total_W"])))
        return
    try:
        limits=json.loads(args.limits.read_text(encoding="utf-8-sig")) if args.limits else {}
        if not isinstance(limits,dict):
            p.error("Use an object for limits")
        if args.rank:
            if args.corners or args.input or args.export or args.preset or args.thermal_h is not None:
                p.error("Run ranking separately")
            from .robust import compare
            print(text(compare(limits)))
            return
        d = json.loads(args.input.read_text(encoding="utf-8-sig")) if args.input else preset(args.preset)
        if args.harmonic_contacts:
            d["harmonic_contacts"]=True
        if args.core_clamp is not None:
            d["core_clamp_K_W"]=args.core_clamp
        if args.optimize_vias:
            from .transfers import optimize
            d,ranking=optimize(d)
        if args.advanced:
            from . import advanced
            cfg=json.loads(args.settings.read_text(encoding="utf-8-sig")) if args.settings else {}
            if args.export:
                args.export.mkdir(parents=True,exist_ok=False)
            result=advanced.run(d,args.advanced,cfg,args.export)
            if args.export:
                (args.export/"advanced.json").write_text(text(result),encoding="utf-8")
            print(text(result) if args.json else advanced.summary(result))
            return
        r = export(d,args.export) if args.export else study(d)
        if args.mesh_contacts or args.optimize_vias or d.get("harmonic_contacts"):
            from .transfers import resolve
            r["transfer"]=resolve(d,r,.04,args.export,harmonic=d.get("harmonic_contacts",False))
            if args.optimize_vias:
                r["ranking"]=ranking
            if args.export:
                (args.export/"results.json").write_text(text(r),encoding="utf-8")
        if args.corners:
            from .robust import envelope
            r["envelope"]=envelope(d,r,limits)
            if args.export:
                (args.export/"corners.json").write_text(text(r["envelope"]),encoding="utf-8")
        if args.mount:
            from .conjugate import run
            from .host import Host
            host=Host(args.base_pcb,args.center_mm) if args.base_pcb else None
            key="vacuum" if args.vacuum else "air"
            scene={} if args.export else None
            case=run(d,args.mount,args.host_mm,args.host_planes,args.air_mm,ambient=args.ambient,
                     radiate=not args.no_radiation,host=host,vacuum=args.vacuum,strap=args.core_strap,
                     budget=args.contact_w_k,clip=args.clip_k_w,scene=scene,save=args.export/(key+".npz") if args.export else None)
            r[key]=case
            if args.export:
                (args.export/"cooling.html").write_text(scene["html"],encoding="utf-8")
                (args.export/(key+".json")).write_text(text(case),encoding="utf-8")
            if not args.json:
                print(f'3D {key} · {args.mount} · peak {case["peak_C"]:.2f} °C · converged {case["converged"]}')
        if args.thermal_h is not None:
            from .thermal import solve
            r["thermal"]=solve(d,r,h=args.thermal_h,ambient=args.ambient,spreader_cm2=args.passive_cm2 or 0.,transfer=r.get("transfer"))
            if args.export:
                (args.export/"thermal.json").write_text(text(r["thermal"]),encoding="utf-8")
        if args.field3d:
            from .fields3d import solve3d
            r["field3d"]=solve3d(d,args.pitch,args.sub,mode=args.field3d,
                                 save=args.export/"field.npz" if args.export else None)
        if args.passive_cm2 is not None:
            from .passive import cooling
            r["passive"]=cooling(d,args.passive_cm2,h=args.thermal_h if args.thermal_h is not None else 5,ambient=args.ambient,
                                 save=args.export/"thermal.npz" if args.export else None)
        for key in ("field3d","passive"):
            if key in r:
                r[key]["input_sha256"]=r["input_sha256"]
                if args.export:
                    (args.export/(key+".json")).write_text(text(r[key]),encoding="utf-8")
                if not args.json:
                    print(text(r[key]))
        print(text(r) if args.json else summary(r))
        if not args.json and "thermal" in r:
            print(f'QuickTherm fixed-loss peak {r["thermal"]["peak_C"]:.2f} °C')
    except (ValueError,TypeError,KeyError,IndexError,OSError) as e:
        p.error(str(e))


if __name__=="__main__":
    main()
