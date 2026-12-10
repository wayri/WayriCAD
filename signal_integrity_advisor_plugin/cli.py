"""Quick SI saved-board inspection, screening and offline report export."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile


def protocol_budgets(command):
    for flag in ('max-delay-ns','max-skew-ps','max-impedance-error-percent','max-delay-to-rise-ratio'):
        command.add_argument('--'+flag,type=float,help='Explicit user budget; not a protocol compliance limit.')


def parser():
    root=argparse.ArgumentParser(description=__doc__)
    subs=root.add_subparsers(dest='command',required=True)
    feedback=subs.add_parser('route-feedback',help='Read-only, versioned routing findings for a saved or authenticated active PCB.')
    feedback.add_argument('board',type=Path)
    for flag in ('net','start','end'):
        feedback.add_argument('--'+flag,required=True)
    feedback.add_argument('--reference',default='Auto')
    feedback.add_argument('--return-net',action='append',default=[],help='Explicit return net to assess and watch. Repeatable.')
    feedback.add_argument('--rise-ns',type=float,default=1.)
    feedback.add_argument('--frequency-mhz',type=float,default=100.)
    feedback.add_argument('--target-ohm',type=float,help='Explicit target for resolved section impedance.')
    feedback.add_argument('--tolerance-percent',type=float,default=10.)
    feedback.add_argument('--max-delay-ns',type=float,help='Explicit limit applied only to a fully modeled route delay.')
    feedback.add_argument('--live',action='store_true',help='Capture unsaved copper from the authenticated originating editor.')
    feedback.add_argument('--geometry-only',action='store_true',help='Read live scoped copper measurements without capturing or electrically screening the whole PCB.')
    feedback.add_argument('--session',action='store_true',help='Read JSON requests on stdin and reuse the electrical context across replies.')
    feedback.add_argument('--source-uuid',help='Reviewed saved pad UUID, required for --live.')
    feedback.add_argument('--receiver-uuid',help='Reviewed saved pad UUID, required for --live.')
    feedback.add_argument('--expect-stamp',help='Reject any live revision other than this previously observed route digest.')
    feedback.add_argument('--output',type=Path,help='Write the same feedback to a separate JSON file atomically.')
    channel=subs.add_parser('channel',help='Solve a saved-board lossy two-port with reviewed series parts.')
    channel.add_argument('board',type=Path)
    channel.add_argument('--config',type=Path,required=True,help='JSON with source, receiver, components, frequencies_hz and model assumptions.')
    channel.add_argument('--output',type=Path,help='Separate Quick SI channel JSON, reopenable in the plugin.')
    thermal=subs.add_parser('thermal-3d',help='Explicit shared 3D current/heat study; not a high-frequency EM solution.')
    thermal.add_argument('study',type=Path);thermal.add_argument('--output',type=Path);thermal.add_argument('--html',type=Path)
    feedback=subs.add_parser('thermal-feedback',help='Review explicit 3D temperature samples against original route section DC resistances.')
    feedback.add_argument('source',type=Path);feedback.add_argument('--thermal',type=Path,required=True)
    feedback.add_argument('--mapping',type=Path);feedback.add_argument('--template',action='store_true')
    feedback.add_argument('--current-a',type=float);feedback.add_argument('--output',type=Path)
    neighbours=subs.add_parser('neighbours',help='Bounded same-layer geometric exposure heat map; no voltage inferred from colour.')
    neighbours.add_argument('board',type=Path)
    neighbours.add_argument('--net',action='append',default=[],help='Exact target net; repeat. Omit to search every connected net.')
    neighbours.add_argument('--layer',action='append',default=[],help='Copper layer name; repeat. Default every enabled layer.')
    neighbours.add_argument('--radius-mm',type=float,default=1.)
    neighbours.add_argument('--max-pairs',type=int,default=2000)
    neighbours.add_argument('--seconds',type=float,default=15.)
    neighbours.add_argument('--model',type=Path,help='Explicit hypothetical homogeneous-plane inputs JSON; never inferred.')
    neighbours.add_argument('--study-report',type=Path,help='Link existing explicit study section NEXT by source hashes and item UUIDs.')
    neighbours.add_argument('--output',type=Path)
    neighbours.add_argument('--html',type=Path)
    catalog=subs.add_parser('ibis-catalog',help='List bounded IBIS components, pins, selectors and model roles.')
    catalog.add_argument('source',type=Path)
    catalog.add_argument('--output',type=Path)
    timing=subs.add_parser('timing-advice',help='Suggest a bounded transient export grid from declared edges and resolved route delay; no simulation.')
    timing.add_argument('source',type=Path,help='Quick SI route/study JSON report.')
    timing.add_argument('--case',action='append',help='Exact study case ID; repeat. Default every case.')
    timing.add_argument('--output',type=Path)
    circuit=subs.add_parser('circuit',help='Export selected complete route reports as a native KiCad IBIS simulation circuit.')
    circuit.add_argument('source',type=Path,help='Saved Quick SI route or study JSON report.')
    circuit.add_argument('--assignments',type=Path,required=True,help='Explicit source/sink IBIS assignments and optional endpoint shunt_capacitors by case ID.')
    circuit.add_argument('--case',action='append',help='Study case ID; repeat to choose multiple paths. Default: every case.')
    circuit.add_argument('--output',type=Path,required=True,help='New simulation bundle directory; must not exist.')
    circuit.add_argument('--run-native',action='store_true',help='Run the exported transient using Windows KiCad and save full waveforms.')
    circuit.add_argument('--duration-ns',type=float,default=100.)
    circuit.add_argument('--timestep-ns',type=float,default=.1)
    circuit.add_argument('--frequency-mhz',type=float,default=100.)
    circuit.add_argument('--duty-percent',type=float,default=50.)
    circuit.add_argument('--allow-approximations',action='store_true',help='Review and permit supported lumped via/zone approximations.')
    circuit.add_argument('--via-capacitance-pf',type=float,help='Explicit via capacitance assumption for supported lumped via sections.')
    circuit.add_argument('--via-inductance-nh',type=float,help='Explicit complete via-loop inductance assumption, not isolated partial L.')
    circuit.add_argument('--copper-thickness-um',type=float,help='Explicit copper thickness assumption when absent from the saved stackup.')
    desktop=subs.add_parser('desktop',help='Run the complete optional upstream SignalIntegrity desktop; waits until it closes.')
    desktop.add_argument('project',type=Path,nargs='?',help='Optional trusted upstream .si project.')
    desktop.add_argument('--python',type=Path,help='Python executable with SignalIntegrity and Tk; defaults to this interpreter.')
    desktop.add_argument('--check',action='store_true',help='Check desktop imports/version without opening a window.')
    network=subs.add_parser('network',help='Read full Touchstone 2.x S matrices or Touchstone 1.0 via optional SignalIntegrity.')
    network.add_argument('source',type=Path)
    network.add_argument('--to-port',type=int,default=2,help='One-based receiving port; default 2.')
    network.add_argument('--from-port',type=int,default=1,help='One-based driven port; default 1.')
    network.add_argument('--output',type=Path)
    line=subs.add_parser('line-network',help='Export a screened route as an explicitly ideal lossless Touchstone two-port.')
    line.add_argument('source',type=Path,help='Complete Quick SI JSON route report.')
    line.add_argument('--stop-hz',type=float,required=True,help='Explicit final frequency in Hz; grid starts at DC.')
    line.add_argument('--points',type=int,default=1001)
    line.add_argument('--reference-ohm',type=float,default=50.)
    line.add_argument('--output',type=Path,required=True,help='Separate .s2p file.')
    subs.add_parser('profiles',help='List protocol screening profiles; no KiCad runtime required.')
    suite=subs.add_parser('suite',help='Screen saved Quick SI JSON reports; no KiCad runtime required.')
    suite.add_argument('--profile',required=True,help='Profile ID from profiles.')
    suite.add_argument('--reports',nargs='+',type=Path,required=True,help='Quick SI report files; set suite_role and suite_group for pairs/buses.')
    suite.add_argument('--output',type=Path)
    suite.add_argument('--html',type=Path)
    suite.add_argument('--timing-frequency-mhz',type=float,help='Explicit phase comparison frequency in MHz; never inferred from the protocol rate.')
    suite.add_argument('--timing-reference-group',help='Explicit reference pair group for mean-delay lane matching; default first valid group alphabetically.')
    protocol_budgets(suite)
    study=subs.add_parser('study',help='Run explicit multi-net route screens and optional directed local crosstalk pairs.')
    study.add_argument('board',type=Path)
    study.add_argument('--config',type=Path,required=True,help='Study JSON: cases with explicit pads/inputs and optional crosstalk directed pairs with rise, swing and ideal reference geometry.')
    study.add_argument('--output',type=Path)
    study.add_argument('--html',type=Path)
    for name in ('inspect','screen'):
        sub=subs.add_parser(name)
        sub.add_argument('board',type=Path,help='Saved KiCad PCB; never modified.')
        sub.add_argument('--net',required=name=='screen')
        sub.add_argument('--output',type=Path,help='Separate JSON report; replaces an existing report atomically.')
        if name=='screen':
            sub.add_argument('--start',required=True,help='Source pad, e.g. U1.1.')
            sub.add_argument('--end',required=True,help='Receiver pad, e.g. J1.1.')
            sub.add_argument('--reference',default='Auto',help='Reference copper layer, or Auto ground search.')
            sub.add_argument('--rise-ns',type=float,default=1.,help='Driver edge rise time; default 1 ns is an editable assumption.')
            sub.add_argument('--frequency-mhz',type=float,default=100.,help='Frequency for electrical length; not a data-rate assumption.')
            sub.add_argument('--source-ohm',type=float,default=20.,help='Resistive driver output impedance; default 20 ohm is an assumption.')
            sub.add_argument('--load-ohm',type=float,help='Resistive receiver/termination load; omitted means open circuit.')
            sub.add_argument('--z0-ohm',type=float,help='Explicit assumed uniform Z0 when geometry cannot establish one.')
            sub.add_argument('--epsilon-eff',type=float,help='Explicit effective permittivity for total-route delay screening.')
            sub.add_argument('--html',type=Path,help='Self-contained local HTML with route geometry and evidence.')
            sub.add_argument('--eye-bitrate-mbps',type=float,help='Opt in to an extracted board-section RLC PRBS7 eye at this bit rate.')
            sub.add_argument('--eye-swing-v',type=float,default=1.,help='Eye source open-circuit swing, default 1 V; an explicit modeling assumption.')
            sub.add_argument('--eye-load-pf',type=float,default=0.,help='Explicit receiver input capacitance in pF; default 0, not inferred from IBIS.')
            sub.add_argument('--eye-via-l-nh',type=float,help='Reviewed return-loop inductance per traversed via, nH; required for via routes.')
            sub.add_argument('--eye-via-c-pf',type=float,help='Reviewed total shunt capacitance per traversed via, pF; required for via routes.')
            sub.add_argument('--return-net',action='append',default=[],help='Explicit return net; repeat for multiple return nets. No return net is inferred.')
            sub.add_argument('--return-source',help='Source return pad, e.g. U1.2; requires --return-net.')
            sub.add_argument('--return-load',help='Receiver return pad, e.g. J1.2; requires --return-net.')
            sub.add_argument('--role',choices=['P','N','clock','data','control'],help='Optional protocol suite assignment for this route report.')
            sub.add_argument('--group',default='',help='Pair/bus group for --role, e.g. lane0 or byte0.')
    eye=subs.add_parser('eye',help='Standalone illustrative eye/step model; no KiCad runtime required.')
    for flag,label in [('z0-ohm','Uniform line impedance'),('delay-ns','One-way line delay'),('source-ohm','Source resistance'),('rise-ns','10–90 percent driver rise time'),('bitrate-mbps','NRZ bit rate')]:
        eye.add_argument('--'+flag,type=float,required=True,help=label)
    eye.add_argument('--load-ohm',type=float,help='Resistive load; omitted means open.')
    eye.add_argument('--swing-v',type=float,default=1.,help='Source open-circuit swing; default 1 V.')
    eye.add_argument('--output',type=Path)
    eye.add_argument('--html',type=Path)
    return root


def write_report(destination,payload,source,extension):
    destination=Path(destination).resolve();source=Path(source).resolve()
    if destination==source or destination.suffix.lower()!=extension:
        raise ValueError('Choose a separate '+extension+' report file, not a design file.')
    destination.parent.mkdir(parents=True,exist_ok=True)
    descriptor,temporary=tempfile.mkstemp(prefix='.wayricad-si-',dir=destination.parent)
    try:
        with os.fdopen(descriptor,'w',encoding='utf-8') as stream:stream.write(payload)
        os.replace(temporary,destination)
    finally:Path(temporary).unlink(missing_ok=True)


def execute(args):
    if args.command=='route-feedback':
        from .routing_feedback import command
        if args.output and args.output.suffix.lower() != '.json':
            raise ValueError('Choose a separate .json routing feedback file.')
        report=command(args)
        if args.output:
            from wayricad_runtime.thermoelectric_study import save_document
            save_document(args.output,json.dumps(report,indent=2,allow_nan=False)+'\n',
                          sources=[args.board,args.board.with_suffix('.kicad_pro'),args.board.with_suffix('.kicad_dru')])
        return report
    if args.command=='channel':
        from .channel_study import extract, save, solve
        if args.config.stat().st_size > 1024 * 1024:
            raise ValueError('Channel configuration exceeds 1 MiB.')
        config=json.loads(args.config.read_text(encoding='utf-8-sig'))
        required={'source','receiver','frequencies_hz'}
        allowed=required|{'components','reference','reference_ohm','source_ohm','load_ohm','loss_tangent'}
        if not isinstance(config,dict) or set(config)-allowed or required-set(config):
            raise ValueError('Provide source, receiver and frequencies_hz with supported channel options.')
        source,receiver,frequencies=(config.pop(key) for key in ('source','receiver','frequencies_hz'))
        components=config.pop('components',[])
        reference=config.pop('reference','Auto')
        extraction=extract(args.board,source,receiver,components,reference)
        result=solve(extraction,components,frequencies,**config)
        if args.output:
            save(args.output,result,protected=[args.config])
        return result
    if args.command=='thermal-feedback':
        from wayricad_runtime.thermoelectric_study import parse_study,save_document,load_report
        from .thermal_feedback import mapping_template,apply_temperature
        def load(path):
            if path.stat().st_size>16*1024*1024:raise ValueError('Thermal feedback input exceeds 16 MiB.')
            return parse_study(path.read_text(encoding='utf-8-sig'))
        path_report,thermal=load(args.source),load_report(args.thermal)
        if args.template:
            if args.mapping or args.current_a is not None:raise ValueError('Create a template separately from applying a mapping.')
            report=mapping_template(path_report,thermal)
        else:
            if not args.mapping:raise ValueError('Supply --mapping after reviewing --template output.')
            report=apply_temperature(path_report,thermal,load(args.mapping),args.current_a)
        if args.output:save_document(args.output,json.dumps(report,indent=2,allow_nan=False),sources=[args.source,args.thermal,*([args.mapping] if args.mapping else [])])
        return report
    if args.command=='neighbours':
        from .service import source_fingerprints,execute as execute_saved
        from .neighbour_report import html_report as neighbour_html
        from .neighbours import attach_study
        source=args.board.resolve();protected={p.resolve() for p in (source,source.with_suffix('.kicad_pro'),source.with_suffix('.kicad_dru'))}
        inputs={}
        for path in (args.model,args.study_report):
            if path:
                if path.stat().st_size>16*1024*1024:raise ValueError('Neighbour input exceeds 16 MiB.')
                inputs[path.resolve()]=path.read_bytes();protected.add(path.resolve())
        if any(path and path.resolve() in protected for path in (args.output,args.html)):
            raise ValueError('Reports must not overwrite source design, rules or model/study inputs.')
        settings=dict(radius_mm=args.radius_mm,nets=args.net,layers=args.layer,max_pairs=args.max_pairs,seconds=args.seconds)
        if args.model:settings['model']=json.loads(inputs[args.model.resolve()].decode('utf-8-sig'))
        request=dict(mode='neighbours',board_path=str(source),source_fingerprints=source_fingerprints(source),settings=settings)
        report=execute_saved(request)['neighbours']
        if args.study_report:attach_study(report,json.loads(inputs[args.study_report.resolve()].decode('utf-8-sig')))
        if any(path.read_bytes()!=raw for path,raw in inputs.items()):raise ValueError('Model or study input changed during the map run.')
        if source_fingerprints(source)!=request['source_fingerprints']:raise ValueError('Saved source changed before export.')
        if args.output:write_report(args.output,json.dumps(report,indent=2,allow_nan=False)+'\n',source,'.json')
        if args.html:write_report(args.html,neighbour_html(report),source,'.html')
        return report
    if args.command=='ibis-catalog':
        from .ibis_models import load_ibis
        result=load_ibis(args.source)
        if args.output:write_report(args.output,json.dumps(result,indent=2,allow_nan=False)+'\n',args.source,'.json')
        return result
    if args.command=='timing-advice':
        from .ibis_workflow import read_json
        from .setup_guide import timing_report_cases,circuit_timing_suggestion
        report,digest=read_json(args.source)
        identifiers,reports=timing_report_cases(report,args.case)
        result={'schema':'wayricad.si-timing-advice/v1','status':'ADVICE','cases':identifiers,
                'report_sha256':digest,**circuit_timing_suggestion(reports),
                'limits':'Declared edges/periods and resolved one-way delays only. Review actual IBIS bandwidth and timestep convergence; no simulation performed.'}
        if args.output:write_report(args.output,json.dumps(result,indent=2,allow_nan=False)+'\n',args.source,'.json')
        return result
    if args.command=='circuit':
        from .ibis_workflow import read_json,circuit_cases,require_case_sources,relative_model_paths
        from .si_circuit import export_circuit
        report,report_hash=read_json(args.source)
        assignments,config_hash=read_json(args.assignments,1024*1024)
        cases=circuit_cases(report,relative_model_paths(assignments,args.assignments),args.case)
        options={key:getattr(args,key) for key in ('duration_ns','timestep_ns','frequency_mhz','duty_percent',
                                                  'allow_approximations','via_capacitance_pf','via_inductance_nh','copper_thickness_um')}
        def guard():
            require_case_sources(cases)
            if read_json(args.source)[1]!=report_hash or read_json(args.assignments,1024*1024)[1]!=config_hash:
                raise ValueError('Report or IBIS assignments changed during export; no circuit was published.')
        result=export_circuit(cases,args.output,options,guard=guard)
        if args.run_native:
            from .native_ibis import run_native, write_result
            native=run_native(result)
            guard()
            result['native_waveforms']=str(write_result(result,native))
        return {key:value for key,value in result.items() if key!='clipboard_text'}
    if args.command=='desktop':
        from .signalintegrity_backend import run_desktop
        return run_desktop(python=args.python,project=args.project,check=args.check)
    if args.command=='network':
        from .signalintegrity_backend import analyze_touchstone
        report=analyze_touchstone(args.source,to_port=args.to_port,from_port=args.from_port)
        if args.output:write_report(args.output,json.dumps(report,indent=2,allow_nan=False)+'\n',args.source,'.json')
        return report
    if args.command=='line-network':
        from .signalintegrity_backend import ideal_line_touchstone
        if args.source.stat().st_size>16*1024*1024:raise ValueError('Input route report must be smaller than 16 MiB.')
        def reject_constant(value):raise ValueError('Non-finite JSON number: '+value)
        original=args.source.read_bytes()
        report=json.loads(original.decode('utf-8-sig'),parse_constant=reject_constant)
        if not isinstance(report,dict):raise ValueError('Input must be a Quick SI report object.')
        payload=ideal_line_touchstone(report,stop_hz=args.stop_hz,points=args.points,reference_ohm=args.reference_ohm)
        write_report(args.output,payload,args.source,'.s2p')
        return {'schema':'wayricad.ideal-line-export/v1','status':'ILLUSTRATIVE','output':str(args.output.resolve()),
                'source_sha256':hashlib.sha256(original).hexdigest(),
                'model':'Lossless uniform line only; not extracted board S-parameters.'}
    if args.command=='profiles':
        from .protocol_profiles import list_profiles
        return {'schema':'wayricad.protocol-profiles/v1','profiles':list_profiles()}
    if args.command=='suite':
        from .protocol_suite import screen_suite
        from .protocol_view import html_report
        if len(args.reports)>64:raise ValueError('Use at most 64 report files per suite.')
        sources={p.resolve() for p in args.reports}
        for target in (args.output,args.html):
            if target and target.resolve() in sources:raise ValueError('A suite output must not overwrite an input report.')
        paths=[]
        def reject_constant(value):raise ValueError('Non-finite JSON number: '+value)
        for source in args.reports:
            if source.stat().st_size>16*1024*1024:raise ValueError('Each input report must be smaller than 16 MiB.')
            report=json.loads(source.read_text(encoding='utf-8-sig'),parse_constant=reject_constant)
            if not isinstance(report,dict):raise ValueError('Each input must be one Quick SI JSON report object.')
            paths.append(report)
        budgets={key:getattr(args,key) for key in ('max_delay_ns','max_skew_ps','max_impedance_error_percent','max_delay_to_rise_ratio') if getattr(args,key) is not None}
        report=screen_suite(args.profile,paths,budgets=budgets,
                            timing_frequency_hz=None if args.timing_frequency_mhz is None else args.timing_frequency_mhz*1e6,
                            timing_reference_group=args.timing_reference_group)
        report['paths']=paths
        if args.output:write_report(args.output,json.dumps(report,indent=2,allow_nan=False)+'\n',__file__,'.json')
        if args.html:write_report(args.html,html_report(report),__file__,'.html')
        return report
    if args.command=='eye':
        from .eye_model import simulate_eye
        from .eye_view import standalone_html
        report=simulate_eye(**{name:getattr(args,name) for name in ('z0_ohm','delay_ns','source_ohm','load_ohm','rise_ns','bitrate_mbps','swing_v')})
        if args.output:write_report(args.output,json.dumps(report,indent=2,allow_nan=False)+'\n',__file__,'.json')
        if args.html:write_report(args.html,standalone_html(report),__file__,'.html')
        return report
    if args.command=='study':
        from .service import source_fingerprints,execute as execute_saved
        from .report_plots import study_html
        if args.config.stat().st_size>1024*1024:raise ValueError('Study input must be smaller than 1 MiB.')
        raw=args.config.read_bytes()
        def reject_constant(value):raise ValueError('Non-finite JSON number: '+value)
        config=json.loads(raw.decode('utf-8-sig'),parse_constant=reject_constant)
        protected={args.config.resolve(),args.board.resolve(),args.board.with_suffix('.kicad_pro').resolve(),args.board.with_suffix('.kicad_dru').resolve()}
        if any(target and target.resolve() in protected for target in (args.output,args.html)):raise ValueError('Study outputs must not overwrite its input configuration or design files.')
        request={'mode':'study','board_path':str(args.board.resolve()),'source_fingerprints':source_fingerprints(args.board),'study':config}
        report=execute_saved(request)['study'];report['config_sha256']=hashlib.sha256(raw).hexdigest()
        if args.config.read_bytes()!=raw:raise ValueError('Study configuration changed during analysis; rerun before exporting.')
        if args.output:write_report(args.output,json.dumps(report,indent=2,allow_nan=False)+'\n',args.board,'.json')
        if args.html:write_report(args.html,study_html(report),args.board,'.html')
        return report
    try:import pcbnew
    except ImportError as exc:raise RuntimeError("Use KiCad's Python interpreter for saved-board SI analysis; --help works with ordinary Python.") from exc
    source=args.board.resolve()
    if not source.is_file() or source.suffix.lower()!='.kicad_pcb':raise ValueError('Choose an existing .kicad_pcb file.')
    from .service import source_fingerprints,bind_saved_result
    fingerprints=source_fingerprints(source)
    original=hashlib.sha256(source.read_bytes()).hexdigest()
    from wayricad_runtime.saved_board import assert_current, load_board
    board=load_board(str(source), pcbnew=pcbnew)
    if board is None:raise ValueError('KiCad could not load the board.')
    from .measurement import TraceMeasurementEngine
    from .quick_si import analyze,html_report
    if args.command=='inspect':
        engine=TraceMeasurementEngine(board)
        report={'schema':'wayricad.quick-si-inventory/v1','nets':engine.net_names(),'layers':engine.available_layers(),'ground_nets':engine.ground_nets()}
        if args.net:report['pads']=engine.pads_for_net(args.net)
    else:
        inputs={name:getattr(args,name) for name in ('rise_ns','frequency_mhz','source_ohm','load_ohm','z0_ohm','epsilon_eff','eye_bitrate_mbps','eye_swing_v','eye_load_pf','eye_via_l_nh','eye_via_c_pf')}
        if args.return_net or args.return_source or args.return_load:
            roles={key:value for key,value in [('source',args.return_source),('load',args.return_load)] if value}
            inputs.update(return_nets=args.return_net,return_terminal_roles=roles,return_terminal_ids=list(roles.values()))
            from .study import checked_case
            checked_case({'net':args.net,'start':args.start,'end':args.end,'inputs':inputs})
        report,_=analyze(board,args.net,args.start,args.end,args.reference,**inputs)
    if source_fingerprints(source)!=fingerprints:raise ValueError('Board or project rules changed during analysis; rerun before exporting.')
    assert_current(board)
    report.update(board=str(source),board_sha256=original,source_fingerprints=fingerprints)
    report=bind_saved_result(report,source,fingerprints,board=board)
    if args.command=='screen':
        if args.role and not args.group.strip():raise ValueError('Supply --group with a protocol --role.')
        if args.group.strip() and not args.role:raise ValueError('Supply --role with a protocol --group.')
        if args.role:report.update(suite_role=args.role,suite_group=args.group.strip())
    if args.output:write_report(args.output,json.dumps(report,indent=2,allow_nan=False)+'\n',source,'.json')
    if getattr(args,'html',None):write_report(args.html,html_report(report),source,'.html')
    return report


def _feedback_session(args):
    from .live_screen import LiveElectricalSession
    from .routing_feedback import command

    if not args.live or args.geometry_only or args.output or args.expect_stamp:
        raise ValueError('--session requires electrical --live and accepts per-request stamps on standard input.')
    session = LiveElectricalSession()
    while line := sys.stdin.readline(4097):
        if len(line) > 4096:
            raise ValueError('Routing feedback session request exceeds 4096 characters.')
        request_id = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or set(request) - {'id', 'expect_stamp'}:
                raise ValueError('Provide a JSON object with optional id and expect_stamp.')
            if request.get('id') is not None and type(request['id']) not in (str, int):
                raise ValueError('id must be a string, integer or null.')
            request_id = request.get('id')
            stamp = request.get('expect_stamp')
            if stamp is not None and not isinstance(stamp, str):
                raise ValueError('expect_stamp must be a string or null.')
            job = argparse.Namespace(**vars(args))
            job.expect_stamp = stamp
            response = {'id': request_id, 'result': command(job, session=session)}
        except (ValueError, RuntimeError, OSError) as error:
            response = {'id': request_id, 'error': str(error)}
        print(json.dumps(response, allow_nan=False), flush=True)
    return 0


def main(argv=None):
    args=parser().parse_args(argv)
    if args.command=='thermal-3d':
        from wayricad_runtime.thermoelectric_study import cli
        command=[str(args.study)]
        if args.output:command+=['--output',str(args.output)]
        if args.html:command+=['--html',str(args.html)]
        return cli(command)
    try:
        if args.command in ('inspect','screen','study','neighbours','channel','route-feedback'):
            try:import pcbnew
            except ImportError:
                from wayricad_runtime.native_analysis import run_cli
                root = Path(__file__).resolve().parent
                command_line = list(sys.argv[1:] if argv is None else argv)
                if args.command=='route-feedback' and args.session:
                    return run_cli(root, command_line, stream=True)
                return run_cli(root, command_line)
        if args.command=='route-feedback' and args.session:
            return _feedback_session(args)
        report=execute(args)
        print(json.dumps(report,indent=2,allow_nan=False))
        if args.command=='route-feedback':
            state=report['analysis_status']
            return 4 if state=='SUPERSEDED' else 2 if state=='UNRESOLVED' else 3 if (
                state in ('INCOMPLETE','APPROXIMATE') or report['coverage_status']=='incomplete'
                or report['budgets']['status'] in ('outside','undetermined')) else 0
        return 2 if report.get('status') in ('UNRESOLVED','BLOCKED','blocked') else 3 if report.get('status') in ('INCOMPLETE','REVIEW') or report.get('eye',{}).get('status')=='UNAVAILABLE' else 0
    except (ValueError,RuntimeError,OSError) as exc:
        print(json.dumps({'error':str(exc)}),file=sys.stderr);return 1


if __name__=='__main__':raise SystemExit(main())
