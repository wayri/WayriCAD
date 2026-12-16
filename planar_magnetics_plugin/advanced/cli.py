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
    args = p.parse_args()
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
        r = export(d,args.export) if args.export else study(d)
        if args.corners:
            from .robust import envelope
            r["envelope"]=envelope(d,r,limits)
            if args.export:
                (args.export/"corners.json").write_text(text(r["envelope"]),encoding="utf-8")
        if args.thermal_h is not None:
            from .thermal import solve
            r["thermal"]=solve(d,r,h=args.thermal_h)
            if args.export:
                (args.export/"thermal.json").write_text(text(r["thermal"]),encoding="utf-8")
        if args.field3d:
            from .fields3d import solve3d
            r["field3d"]=solve3d(d,args.pitch,args.sub,mode=args.field3d,
                                 save=args.export/"field.npz" if args.export else None)
        if args.passive_cm2 is not None:
            from .passive import cooling
            r["passive"]=cooling(d,args.passive_cm2,ambient=args.ambient,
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
