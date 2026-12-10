"""Read-only trace, via and copper-zone estimates using native KiCad Python."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from wayricad_runtime.saved_board import assert_current, load_board, provenance


def read_protocol_json(path):
    if path is None:return None
    if path.stat().st_size>1024*1024:
        raise ValueError('Protocol configuration exceeds the 1 MiB input budget.')
    return json.loads(path.read_text(encoding='utf-8'))


def parser():
    root=argparse.ArgumentParser(description=__doc__)
    commands=root.add_subparsers(dest='command',required=True)
    commands.add_parser('protocol-profiles',help='List protocol discovery families and screening assumptions without KiCad.')
    line=commands.add_parser('cross-section',help='Calculate an explicit manual line cross section without opening a board.')
    line.add_argument('--topology',required=True,choices=('microstrip','symmetric-stripline','cpw','grounded-cpw','edge-coupled-stripline'))
    line.add_argument('--width-mm',type=float,required=True)
    line.add_argument('--height-mm',type=float,required=True,help='Reference separation; plane-to-plane spacing for stripline.')
    line.add_argument('--copper-mm',type=float,default=0.,help='Coplanar and coupled calculations require zero thickness.')
    line.add_argument('--gap-mm',type=float,help='Lateral-ground slot for CPW or pair gap for coupled stripline.')
    line.add_argument('--er',type=float,required=True)
    line.add_argument('--output',type=Path,help='Separate JSON report path.')
    for name in ('inspect','path','zone','infer-series','bulk','protocols'):
        command=commands.add_parser(name)
        command.add_argument('board',type=Path)
        command.add_argument('--output',type=Path,help='Write JSON atomically; source design files are never replaced.')
        if name=='protocols':
            command.add_argument('--rules',type=Path,help='JSON list of wildcard/regex protocol classification rules.')
            command.add_argument('--targets',type=Path,help='JSON exact-net/profile to explicit target ohms mapping.')
            command.add_argument('--min-confidence',type=float,default=.75)
            command.add_argument('--tolerance-pct',type=float,default=10.,help='Screening tolerance, not a protocol compliance limit.')
            command.add_argument('--frequency-mhz',type=float,default=100.,help='Analysis frequency; not inferred from protocol name.')
            command.add_argument('--max-sections',type=int,default=5000)
            command.add_argument('--max-nets',type=int,default=500)
        elif name=='bulk':
            command.add_argument('--net',action='append',help='Exact net; repeat to select several. Omit to extract all nets.')
            command.add_argument('--bundles',type=Path,help='JSON wayricad.rlc-bundles/v1 explicit net groups.')
            command.add_argument('--frequency-mhz',type=float,default=100.)
            command.add_argument('--named-ground-only',action='store_true',help='Restrict inferred references to named grounds; coverage remains mandatory.')
            command.add_argument('--max-sections',type=int,default=20000,help='Explicit section budget; truncation is reported, never passing.')
        elif name=='inspect':
            command.add_argument('--net',help='Include endpoints and zone IDs for this exact net.')
        elif name=='infer-series':
            command.add_argument('--start',required=True,help='Source pad on any net, e.g. J1.1.')
            command.add_argument('--end',required=True,help='Load pad on any net, e.g. U1.1.')
            command.add_argument('--include-unknown',action='store_true',help='Also propose net pairs through other device classes; all current pins and device states need review.')
        else:
            command.add_argument('--net',required=True)
            command.add_argument('--start',required=True,help='Start pad, e.g. U1.1.')
            command.add_argument('--end',required=True,help='End pad, e.g. J1.1.')
            command.add_argument('--reference',default='Auto',help='Auto ground reference, or an explicit copper layer.')
            command.add_argument('--frequency-mhz',type=float,default=100.)
            command.add_argument('--sweep-mhz',type=float,nargs=2,metavar=('MIN','MAX'),help='Add a 41-point AC resistance/series-impedance estimate sweep.')
            if name == 'path':
                command.add_argument('--mate-net', help='Explicit differential mate net. Omit for name-based detection.')
                command.add_argument('--mate-pads', nargs=2, metavar=('START','END'), help='Explicit endpoints on --mate-net.')
                command.add_argument('--rlgc-section', type=int, help='One-based track section number for distributed RLGC.')
                command.add_argument('--effective-loss-tangent', type=float, help='Reviewed effective dielectric loss tangent for that section.')
                command.add_argument('--impedance-target-ohm', type=float, help='Optional |Z0| target for sampled RLGC screening.')
                command.add_argument('--impedance-tolerance-pct', type=float, help='Target tolerance in percent (default: 10).')
        if name=='zone':
            command.add_argument('--zone-id',required=True,help='Filled-island ID from inspect --net.')
            command.add_argument('--corridor-width-mm',type=float,default=.2,
                                 help='Assumed current corridor width for terminal-dependent sheet R/L.')
    return root


def analyze(args):
    if args.command=='protocol-profiles':
        from .protocol_discovery import list_profiles
        return {'schema':'wayricad.rlc-protocol-profiles/v1','profiles':list_profiles()}
    if args.command=='cross-section':
        from .cross_section import estimate
        return {'schema':'wayricad.rlc-cross-section/v1','operation':'cross-section',
                'result':estimate(args.topology,args.width_mm,args.height_mm,args.er,
                                  copper_mm=args.copper_mm,gap_mm=args.gap_mm)}
    section_number = getattr(args, 'rlgc_section', None)
    loss_tangent = getattr(args, 'effective_loss_tangent', None)
    target_ohm = getattr(args, 'impedance_target_ohm', None)
    tolerance_pct = getattr(args, 'impedance_tolerance_pct', None)
    if tolerance_pct is not None and target_ohm is None:
        raise ValueError('Use --impedance-tolerance-pct with --impedance-target-ohm.')
    if (section_number is not None or loss_tangent is not None or target_ohm is not None) and (
            section_number is None or loss_tangent is None or args.sweep_mhz is None):
        raise ValueError('Use --rlgc-section and --effective-loss-tangent together with --sweep-mhz.')
    source=args.board.resolve()
    if not source.is_file() or source.suffix.lower()!='.kicad_pcb':
        raise ValueError('Choose an existing .kicad_pcb file.')
    try:
        import pcbnew
    except ImportError as exc:
        raise RuntimeError("Run this command with KiCad 10's Python interpreter, which provides pcbnew.") from exc
    from .measurement import TraceMeasurementEngine
    fingerprints=None
    if args.command=='protocols':
        from .bulk_ui import source_fingerprints,verify_sources
        fingerprints=source_fingerprints(source)
    source_digest=hashlib.sha256(source.read_bytes()).hexdigest()
    board=load_board(str(source), pcbnew=pcbnew)
    if board is None:raise ValueError('KiCad could not load the board.')
    evidence = provenance(board)
    source_evidence = {'saved_board_provenance': evidence} if evidence is not None else {}
    if args.command=='infer-series':
        from wayricad_runtime.series_topology import board_inventory,infer_series_paths
        result=infer_series_paths(board_inventory(board),args.start,args.end,
                                  include_unknown=args.include_unknown)
        if hashlib.sha256(source.read_bytes()).hexdigest()!=source_digest:
            raise ValueError('The saved PCB changed during discovery. Reload it and retry.')
        assert_current(board)
        return {'schema':'wayricad.rlc/v1','board':str(source),
                'board_sha256':source_digest,
                'operation':'infer-series',
                'result':result, **source_evidence}
    engine=TraceMeasurementEngine(board)
    if args.command=='protocols':
        from .protocol_scan import scan_engine
        verify_sources(fingerprints)
        report=scan_engine(engine,rules=read_protocol_json(args.rules),
            targets=read_protocol_json(args.targets),
            min_confidence=args.min_confidence,tolerance_pct=args.tolerance_pct,
            frequency_mhz=args.frequency_mhz,max_sections=args.max_sections,max_nets=args.max_nets)
        verify_sources(fingerprints)
        source_evidence['source_files']=fingerprints
        from datetime import datetime, timezone
        source_evidence['generated_utc']=datetime.now(timezone.utc).isoformat()
    elif args.command=='bulk':
        from .bulk import extract_board
        bundles=json.loads(args.bundles.read_text(encoding='utf-8')) if args.bundles else None
        report=extract_board(engine,nets=args.net,bundles=bundles,frequency_mhz=args.frequency_mhz,
                             infer_references=not args.named_ground_only,max_sections=args.max_sections)
    elif args.command=='inspect':
        report={'nets':engine.net_names(),'ground_nets':engine.ground_nets(),
                'layers':engine.available_layers(), 'zones':engine.zone_options(args.net)}
        if args.net:report['pads']=engine.pads_for_net(args.net)
    elif args.command=='path':
        from .path_signal_models import review_path
        if args.mate_pads and not args.mate_net:
            raise ValueError('Use --mate-pads with --mate-net.')
        if args.mate_net == args.net:
            raise ValueError('The differential mate must be a distinct net.')
        result = engine.measure(args.net, args.start, args.end, args.frequency_mhz, args.reference)
        review_path(engine, result, args.frequency_mhz, args.reference, args.mate_net, args.mate_pads)
        report = result.as_report()
    else:
        report=engine.measure_zone(args.net,args.start,args.end,args.zone_id,
            reference_layer=args.reference,frequency_mhz=args.frequency_mhz,
            corridor_width_mm=args.corridor_width_mm).as_report()
    if getattr(args,'sweep_mhz',None):
        from .frequency_analysis import sweep
        report['frequency_sweep'] = sweep(report, *args.sweep_mhz, section_number=section_number,
                                          effective_loss_tangent=loss_tangent, target_ohm=target_ohm,
                                          tolerance_pct=10. if tolerance_pct is None else tolerance_pct)
    if hashlib.sha256(source.read_bytes()).hexdigest()!=source_digest:
        raise ValueError('The saved PCB changed during extraction. Reload it and retry.')
    assert_current(board)
    return {'schema':'wayricad.rlc/v1','board':str(source),
            'board_sha256':source_digest,
            'operation':args.command,'result':report, **source_evidence}


def write_report(destination,document,source):
    destination=destination.resolve()
    if destination.suffix.lower()!='.json' or destination==source.resolve():
        raise ValueError('Output must be a separate .json report file.')
    payload=json.dumps(document,indent=2,allow_nan=False)+'\n'
    destination.parent.mkdir(parents=True,exist_ok=True)
    descriptor,temporary=tempfile.mkstemp(prefix='.wayricad-rlc-',suffix='.json',dir=destination.parent)
    try:
        with os.fdopen(descriptor,'w',encoding='utf-8') as stream:stream.write(payload)
        os.replace(temporary,destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv=None):
    args=parser().parse_args(argv)
    try:
        if getattr(args,'bundles',None) and args.output and args.output.resolve()==args.bundles.resolve():
            raise ValueError('Output must not overwrite the bundle definition file.')
        report=analyze(args)
        for name in ('rules','targets'):
            if getattr(args,name,None) and getattr(args,'output',None) and args.output.resolve()==getattr(args,name).resolve():
                raise ValueError('Output must not overwrite protocol rules or targets.')
        if getattr(args,'output',None):write_report(args.output,report,getattr(args,'board',Path.cwd()))
        else:print(json.dumps(report,indent=2,allow_nan=False))
        status=report.get('result',{}).get('status','ok')
        if args.command=='protocols':
            findings=report['result']['findings']
            if any(row['status']=='outside_target' for row in findings):return 2
            if status=='incomplete' or not findings or any(row['status']!='within_screening_target' for row in findings):return 3
        return 2 if status=='disconnected' else 3 if status in ('partial','cancelled','section_budget_exceeded') else 0
    except (RuntimeError,ValueError,OSError) as exc:
        print('WayriCAD RLC: '+str(exc),file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
