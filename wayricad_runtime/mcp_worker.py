"""Internal fixed-operation worker for the suite MCP server."""
from __future__ import annotations

import json
from pathlib import Path
import sys

# Isolated Python ignores PYTHONPATH. Resolve only the distribution containing this worker.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wayricad_runtime.analysis_process import contain_converters
from wayricad_runtime.project_results import _canonical


def execute(operation, request):
    if operation == 'pi':
        from quick_pi_plugin.service import execute as solve_pi
        return solve_pi(request)
    if operation == 'thermal':
        from quick_therm_plugin.service import execute as thermal
        return thermal(request)
    if operation == 'signal':
        from signal_integrity_advisor_plugin.service import execute as signal
        screen = {**request, 'inputs': {'frequency_mhz': request['frequency_mhz']}}
        return signal(screen)['report']
    if operation == 'trace':
        from trace_impedance_plugin.cli import analyze, parser
        args = parser().parse_args([
            'path', request['board_path'],
            f"--net={request['net']}", f"--start={request['start']}",
            f"--end={request['end']}", f"--reference={request['reference']}",
            f"--frequency-mhz={request['frequency_mhz']}",
        ])
        return analyze(args)
    raise ValueError('Unsupported native analysis operation.')


def main(source, target):
    try:
        contain_converters()
        job = json.loads(Path(source).read_text(encoding='utf-8'))
        response = _canonical(execute(job['operation'], job['request']))
        code = 0
    except Exception as exc:
        response = _canonical({'error': str(exc)[:1000] or type(exc).__name__})
        code = 1
    Path(target).write_bytes(response)
    return code


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]))
