"""Run a freshly exported Quick SI circuit with KiCad's Windows ngspice runtime."""
import ctypes as C
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from collections import deque

MAX_SAMPLES = 250_000
MAX_CASES = 16


def run_native(export, *, cancelled=None):
    """Preserve the reviewed bundle and return validated native waveforms."""
    from wayricad_runtime.analysis_process import wait_for_worker, worker_options, stop_worker
    from wayricad_runtime.jobs import find_kicad_cli

    if os.name != 'nt':
        raise ValueError('Native IBIS currently requires the Windows KiCad ngspice distribution.')
    cli = Path(find_kicad_cli()).resolve()
    dll = cli.with_name('ngspice.dll')
    models = cli.parent.parent / 'lib' / 'ngspice'
    if not dll.is_file() or not (models / 'analog.cm').is_file():
        raise ValueError('Choose a Windows KiCad installation with ngspice.dll and lib/ngspice code models.')
    if cancelled and cancelled():
        raise InterruptedError('Native IBIS run cancelled.')
    bundle = Path(export['schematic']).resolve().parent
    with tempfile.TemporaryDirectory(prefix='wayricad-ibis-') as folder:
        root = Path(folder)
        request, response = root/'request.json', root/'response.json'
        request.write_text(json.dumps(dict(bundle=str(bundle), cli=str(cli), dll=str(dll), models=str(models))),
                           encoding='utf-8')
        with (root/'worker.log').open('w+', encoding='utf-8', errors='replace') as log:
            with subprocess.Popen([sys.executable, '-I', str(Path(__file__).resolve()), str(request), str(response)],
                                  cwd=root, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                  **worker_options()) as child:
                try:
                    wait_for_worker(child, 90, cancelled=cancelled, cancel_message='Native IBIS run cancelled.',
                                    timeout_message='Native IBIS exceeded 90 seconds. Shorten the time window or split the cases.')
                finally:
                    if child.poll() is None:
                        stop_worker(child)
            if not response.is_file():
                log.seek(0)
                raise RuntimeError('Native IBIS worker ended without waveforms. '+log.read()[-1500:])
        result = json.loads(response.read_text(encoding='utf-8'))
        if 'error' in result or child.returncode:
            raise ValueError(result.get('error', 'Native IBIS worker failed.'))
    return result


def write_result(export, result):
    path = Path(export['schematic']).with_name('ibis-transient.json')
    with path.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, allow_nan=False, separators=(',', ':'))
        stream.write('\n')
    return path


def _snapshot(bundle, root):
    manifest_bytes = (bundle/'manifest.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest['schema'] != 'wayricad.quick-si-circuit/v1' or not 1 <= len(manifest['cases']) <= MAX_CASES:
        raise ValueError(f'Native IBIS supports 1–{MAX_CASES} reviewed circuit cases per run.')
    options = manifest['options']
    if options['duration_ns']/options['timestep_ns'] > 100_000:
        raise ValueError('Native IBIS supports up to 100,000 requested time steps. Shorten the run or increase the step.')
    (root/'models').mkdir()
    paths = ['circuit.kicad_sch', 'circuit.kicad_pro', 'quicksi.kicad_sym', 'sym-lib-table']
    for page in manifest['pages']:
        if not re.fullmatch(r'channel_[0-9]{3}\.kicad_sch', page):
            raise ValueError('Invalid circuit sheet in the reviewed export.')
        paths.append(page)
    for name in paths:
        (root/name).write_bytes((bundle/name).read_bytes())
    for record in manifest['model_files']:
        digest = record['sha256']
        name = record['bundled']
        if not re.fullmatch('[a-f0-9]{64}', digest) or name != f'models/{digest}.ibs':
            raise ValueError('Invalid bundled model record.')
        data = (bundle/name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('A bundled IBIS model changed after export. Export it again.')
        (root/name).write_bytes(data)
    return manifest, hashlib.sha256(manifest_bytes).hexdigest()


def _native_deck(netlist, cache, endpoints, directive):
    expected = {block['reference'].upper(): block['nets'][1].lower() for block in endpoints}
    includes = set()
    terminals = set()
    transient_count = 0
    rows = []
    for line in netlist.splitlines():
        directive_name = line.lstrip().split(None, 1)[0].lower() if line.strip() else ''
        if directive_name == '.include':
            match = re.fullmatch(r'\s*\.include\s+"([^"]+)"\s*', line, re.IGNORECASE)
            model = Path(match.group(1)).resolve() if match else None
            if model is None or not model.is_relative_to(cache) or model.suffix.lower() != '.cache':
                raise ValueError('KiCad generated an IBIS include outside the run cache.')
            ref = model.stem.upper()
            if ref not in expected or ref in includes or model.stat().st_size > 8*1024*1024:
                raise ValueError('Unexpected generated IBIS model file.')
            content = model.read_text(encoding='utf-8')
            for row in content.splitlines():
                token = row.lstrip().split(None, 1)
                if token and token[0].startswith('.') and token[0].lower() not in ('.subckt', '.model', '.ends'):
                    raise ValueError('The converted IBIS model uses an unsupported native directive.')
            if not re.search(r'^\s*\.subckt\s', content, re.IGNORECASE | re.MULTILINE):
                raise ValueError(f'KiCad did not convert IBIS endpoint {ref}. Review its model and pin.')
            includes.add(ref)
            rows.extend(content.splitlines())
            continue
        if directive_name == '.tran':
            transient_count += 1
            if line.lower().split() != directive.lower().split():
                raise ValueError('Native transient settings differ from the reviewed setup.')
        elif directive_name.startswith('.') and directive_name not in ('.title', '.model', '.end'):
            raise ValueError(f'Unexpected directive in generated circuit: {directive_name}.')
        elif directive_name.startswith('xu'):
            instance, ground, signal, *_ = line.split()
            ref = instance[1:].upper()
            if expected.get(ref) != signal.lower() or ground != '0' or ref in terminals:
                raise ValueError('Native endpoint wiring differs from the reviewed circuit.')
            terminals.add(ref)
        rows.append(line)
    if set(expected) != includes or set(expected) != terminals or transient_count != 1:
        raise ValueError('Native conversion omitted an IBIS endpoint or the transient directive.')
    return rows


class _Vector(C.Structure):
    _fields_ = [('name', C.c_char_p), ('type', C.c_int), ('flags', C.c_short),
                ('real', C.POINTER(C.c_double)), ('complex', C.c_void_p), ('length', C.c_int)]


def _solve(dll, code_models, rows, channels, stop_s):
    messages, exits = deque(maxlen=30), []
    def text(value, *_):
        messages.append(value.decode(errors='replace'))
        return 0
    def exited(status, *_):
        exits.append(status)
        return 0

    text_cb = C.CFUNCTYPE(C.c_int, C.c_char_p, C.c_int, C.c_void_p)(text)
    exit_cb = C.CFUNCTYPE(C.c_int, C.c_int, C.c_bool, C.c_bool, C.c_int, C.c_void_p)(exited)
    with os.add_dll_directory(str(dll.parent)):
        native = C.CDLL(str(dll))
        native.ngSpice_Init.argtypes = [C.c_void_p]*7
        native.ngSpice_Init.restype = C.c_int
        native.ngSpice_Command.argtypes = [C.c_char_p]
        native.ngSpice_Command.restype = C.c_int
        native.ngSpice_Circ.argtypes = [C.POINTER(C.c_char_p)]
        native.ngSpice_Circ.restype = C.c_int
        native.ngGet_Vec_Info.argtypes = [C.c_char_p]
        native.ngGet_Vec_Info.restype = C.POINTER(_Vector)
        if native.ngSpice_Init(text_cb, None, exit_cb, None, None, None, None):
            raise ValueError('KiCad ngspice initialization failed.')
        version = next((m.removeprefix('stdout ** ').strip() for m in messages if 'shared library' in m), 'ngspice')
        for code in sorted(code_models.glob('*.cm')):
            native.ngSpice_Command(f"codemodel '{code.as_posix()}'".encode())
        if exits or any(m.lower().startswith(('stderr error', 'stderr fatal')) for m in messages):
            raise ValueError('KiCad ngspice code-model loading failed. '+' '.join(messages)[-1200:])
        waveform_names = [f"v({block['nets'][1].lower()})" for block in channels]
        encoded = [line.encode('utf-8') for line in rows]
        deck = (C.c_char_p*(len(encoded)+1))(*encoded, None)
        if native.ngSpice_Circ(deck) or exits:
            raise ValueError('ngspice rejected the converted IBIS circuit. '+' '.join(messages)[-1200:])
        native.ngSpice_Command(('save '+' '.join(waveform_names)).encode())
        if native.ngSpice_Command(b'run') or exits:
            raise ValueError('Native IBIS solve failed. '+' '.join(messages)[-1200:])

        def vector(name):
            item = native.ngGet_Vec_Info(name.encode())
            if not item or not item.contents.real:
                raise ValueError('Native IBIS produced no complete waveform. '+' '.join(messages)[-1400:])
            size = item.contents.length
            if not 2 <= size <= MAX_SAMPLES or size*len(channels) > 2_000_000:
                raise ValueError('Native IBIS waveform exceeds the retained sample budget or is empty.')
            values = item.contents.real[:size]
            if not all(math.isfinite(value) for value in values):
                raise ValueError('Native IBIS returned non-finite waveform samples.')
            return values

        time_s = vector('time')
        if (any(b <= a for a, b in zip(time_s, time_s[1:])) or
                not math.isclose(time_s[-1], stop_s, rel_tol=1e-8, abs_tol=1e-15) or
                any(m.lower().startswith(('stderr error','stderr fatal','stderr mif-error')) for m in messages)):
            raise ValueError('Native IBIS transient failed or stopped before the requested end. '+' '.join(messages)[-1200:])
        result = []
        for block, name in zip(channels, waveform_names):
            voltage = vector(name)
            if len(voltage) != len(time_s):
                raise ValueError('Native IBIS returned misaligned waveform samples.')
            result.append(dict(case_id=block['case_id'], role=block['kind'].lower(), node=block['nets'][1],
                               voltage_v=voltage, minimum_v=min(voltage), maximum_v=max(voltage)))
    return version, time_s, result


def _execute(request, root):
    bundle, cli, dll, code_models = [Path(request[key]) for key in ('bundle', 'cli', 'dll', 'models')]
    manifest, digest = _snapshot(bundle, root)
    cache = root/'cache'
    cache.mkdir()
    target = root/'circuit.cir'
    proc = subprocess.run([str(cli), 'sch', 'export', 'netlist', '--format', 'spice',
                           '--output', str(target), str(root/'circuit.kicad_sch')],
                          cwd=root, capture_output=True, timeout=40, env=dict(os.environ, KICAD_CACHE_HOME=str(cache)))
    if proc.returncode or not target.is_file():
        raise ValueError('KiCad IBIS conversion failed. '+(proc.stdout+proc.stderr).decode(errors='replace')[-1800:])
    channels = [row for row in manifest['blocks'] if row['kind'] in ('SOURCE','SINK')]
    if len(channels) != 2*len(manifest['cases']):
        raise ValueError('Native IBIS requires a source and receiver for every case.')
    rows = _native_deck(target.read_text(encoding='utf-8'), cache, channels, manifest['transient_control']['directive'])
    # This dedicated process owns its ngspice configuration. Use empty startup
    # files so the result cannot inherit user commands or code-model settings.
    (root/'spinit').write_text('* WayriCAD native worker\n', encoding='ascii')
    (root/'.spiceinit').write_text('* WayriCAD native worker\n', encoding='ascii')
    os.environ['SPICE_SCRIPTS'] = str(root)
    os.environ['SPICE_USERINIT_DIR'] = str(root)
    version, time_s, result = _solve(dll, code_models, rows, channels, manifest['options']['duration_ns']*1e-9)
    return dict(schema='wayricad.quick-si-ibis-transient/v1', status='SOLVED', engine=version,
                circuit_manifest_sha256=digest, settings=manifest['options'], time_s=time_s, waveforms=result,
                notes=['Nonlinear IBIS endpoints with individually exported copper line sections and a common ideal return.',
                       'The native transient models the reviewed circuit. It supplies no protocol compliance verdict.'])


if __name__ == '__main__':
    request, output = map(Path, sys.argv[1:])
    try:
        root = Path(__file__).resolve().parent
        sys.path[:0] = [str(root), str(root.parent)]
        from wayricad_runtime.analysis_process import contain_converters
        contain_converters()
        result = _execute(json.loads(request.read_text(encoding='utf-8')), request.parent)
    except Exception as error:
        result = {'error': str(error)}
    output.write_text(json.dumps(result, allow_nan=False, separators=(',', ':')), encoding='utf-8')
    raise SystemExit(2 if 'error' in result else 0)
