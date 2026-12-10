"""Abrupt analysis-worker cancellation must not orphan its native converter."""
import ctypes
import os
from pathlib import Path
from unittest.mock import Mock

import pytest
import subprocess
import sys
import time

from wayricad_runtime.analysis_process import stop_worker, wait_for_worker, worker_options


def test_worker_completion_does_not_wait_for_next_poll():
    process = Mock()
    process.poll.return_value = None
    process.wait.return_value = 0
    progress = Mock()
    wait_for_worker(process, 2, progress=progress,
                    cancel_message='cancelled', timeout_message='timeout')
    process.poll.assert_called_once_with()
    process.wait.assert_called_once_with(timeout=.1)
    progress.assert_called_once_with()


def test_worker_wait_checks_cancellation_and_caps_wait_to_budget(monkeypatch):
    process = Mock()
    process.poll.return_value = None
    process.wait.side_effect = subprocess.TimeoutExpired('worker', .05)
    moments = iter((0., 0., .05))
    monkeypatch.setattr(time, 'monotonic', lambda: next(moments))
    with pytest.raises(TimeoutError, match='timeout'):
        wait_for_worker(process, .05, cancel_message='cancelled', timeout_message='timeout')
    process.wait.assert_called_once_with(timeout=.05)
    with pytest.raises(InterruptedError, match='cancelled'):
        monkeypatch.setattr(time, 'monotonic', lambda: 0.)
        wait_for_worker(process, .05, cancelled=lambda: True,
                        cancel_message='cancelled', timeout_message='timeout')
    process.wait.assert_called_once_with(timeout=.05)


def linux_process_state(stat):
    # The parenthesized comm field can contain spaces and parentheses.
    tail=stat.rpartition(')')[2].split()
    return tail[0] if ')' in stat and tail else None


def test_linux_process_state_preserves_dead_vs_running_with_complex_names():
    for name in ('python3.14','python main','python (child)'):
        assert linux_process_state(f'123 ({name}) Z 1 2 3')=='Z'
        assert linux_process_state(f'123 ({name}) S 1 2 3')=='S'
    assert linux_process_state('missing status') is None


def posix_alive(pid):
    try:
        os.kill(pid, 0)
        # Linux zombies no longer execute or hold snapshot files.
        status = Path(f'/proc/{pid}/stat')
        return not (status.is_file() and linux_process_state(status.read_text()) == 'Z')
    except (ProcessLookupError, FileNotFoundError):
        return False


def test_posix_alive_handles_reaping_between_probe_and_status_read(monkeypatch):
    def reaped(_path):
        raise FileNotFoundError()

    monkeypatch.setattr(os, 'kill', lambda pid, signal: None)
    monkeypatch.setattr(Path, 'is_file', lambda path: True)
    monkeypatch.setattr(Path, 'read_text', reaped)
    assert not posix_alive(123)


def alive(pid):
    if os.name != 'nt':
        return posix_alive(pid)
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
    api.OpenProcess.restype = ctypes.c_void_p
    api.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
    api.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = api.OpenProcess(0x100000, False, pid)
    if not handle:
        return False
    try:
        return api.WaitForSingleObject(handle, 0) == 258
    finally:
        api.CloseHandle(handle)


def test_worker_cancellation_kills_owned_converter_before_scratch_cleanup(tmp_path):
    child = tmp_path/'converter.py'
    child.write_text('import time\ntime.sleep(120)\n')
    worker = tmp_path/'worker.py'
    worker.write_text(
        'import sys,subprocess,time\nfrom pathlib import Path\n'
        f'sys.path.insert(0,{str(Path(__file__).resolve().parents[1])!r})\n'
        'from wayricad_runtime.analysis_process import contain_converters\n'
        'contain_converters()\n'
        f'p=subprocess.Popen([sys.executable,{str(child)!r}])\n'
        f'Path({str(tmp_path/"pid")!r}).write_text(str(p.pid))\n'
        'time.sleep(120)\n')
    process = subprocess.Popen([sys.executable, '-B', str(worker)], **worker_options())
    pid = None
    try:
        deadline = time.monotonic()+10
        while not (tmp_path/'pid').exists() and time.monotonic()<deadline:
            assert process.poll() is None, 'Worker containment failed before converter launch'
            time.sleep(.05)
        pid = int((tmp_path/'pid').read_text())
        assert alive(pid)
        stop_worker(process)
        deadline = time.monotonic()+5
        while alive(pid) and time.monotonic()<deadline:
            time.sleep(.05)
        status=Path(f'/proc/{pid}/stat')
        try:detail=status.read_text()
        except OSError:detail='No Linux process status available'
        assert not alive(pid), 'Converter survived analysis cancellation: '+detail
    finally:
        if process.poll() is None:
            stop_worker(process)
        if pid is not None and alive(pid):
            os.kill(pid, 9)  # Only the child created and identified above.
