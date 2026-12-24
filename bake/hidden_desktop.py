"""Runs a program that needs a window without showing one.

On Windows the program gets its own desktop, which is never displayed and never takes focus,
while the GPU renders as usual. Elsewhere it runs normally.
"""
import ctypes
import os
import subprocess
import sys
import uuid
from ctypes import wintypes

TIMED_OUT = 124

_GENERIC_ALL = 0x10000000
_CREATE_SUSPENDED = 0x4
_STARTF_USESTDHANDLES = 0x100
_JOB_EXTENDED_LIMITS = 9
_JOB_KILL_ON_CLOSE = 0x2000
_WAIT_TIMEOUT = 0x102
_WAIT_FOREVER = 0xFFFFFFFF


class _StartupInfo(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('lpReserved', wintypes.LPWSTR), ('lpDesktop', wintypes.LPWSTR),
                ('lpTitle', wintypes.LPWSTR)] + [(name, wintypes.DWORD) for name in (
                    'dwX', 'dwY', 'dwXSize', 'dwYSize', 'dwXCountChars', 'dwYCountChars',
                    'dwFillAttribute', 'dwFlags')] + [
        ('wShowWindow', wintypes.WORD), ('cbReserved2', wintypes.WORD), ('lpReserved2', ctypes.c_void_p),
        ('hStdInput', wintypes.HANDLE), ('hStdOutput', wintypes.HANDLE), ('hStdError', wintypes.HANDLE)]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [('hProcess', wintypes.HANDLE), ('hThread', wintypes.HANDLE),
                ('dwProcessId', wintypes.DWORD), ('dwThreadId', wintypes.DWORD)]


class _BasicLimits(ctypes.Structure):
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD),
                ('SchedulingClass', wintypes.DWORD)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [('Basic', _BasicLimits), ('IoCounters', ctypes.c_uint64 * 6),
                ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]


def run_hidden(argv, log_path, timeout_s):
    """Runs argv, writing its output to log_path. Returns its exit code, or TIMED_OUT."""
    if sys.platform != 'win32':
        with open(log_path, 'wb') as log:
            try:
                return subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, timeout=timeout_s).returncode
            except subprocess.TimeoutExpired:
                return TIMED_OUT
    return _run_on_own_desktop(argv, log_path, timeout_s)


def _win32():
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.CreateDesktopW.restype = wintypes.HANDLE
    user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                      wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    return kernel32, user32


def _checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


def _run_on_own_desktop(argv, log_path, timeout_s):
    import msvcrt
    kernel32, user32 = _win32()
    name = 'bake_' + uuid.uuid4().hex
    desktop = _checked(user32.CreateDesktopW(name, None, None, 0, _GENERIC_ALL, None))
    # Closing the job kills the program: without it, an interrupted bake leaves it running unseen.
    job = _checked(kernel32.CreateJobObjectW(None, None))
    try:
        limits = _ExtendedLimits()
        limits.Basic.LimitFlags = _JOB_KILL_ON_CLOSE
        _checked(kernel32.SetInformationJobObject(job, _JOB_EXTENDED_LIMITS, ctypes.byref(limits),
                                                  ctypes.sizeof(limits)))
        with open(log_path, 'wb') as log:
            handle = msvcrt.get_osfhandle(log.fileno())
            os.set_handle_inheritable(handle, True)
            startup = _StartupInfo(cb=ctypes.sizeof(_StartupInfo), lpDesktop='winsta0\\' + name,
                                   dwFlags=_STARTF_USESTDHANDLES, hStdOutput=handle, hStdError=handle)
            process = _ProcessInformation()
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            _checked(kernel32.CreateProcessW(None, command, None, None, True, _CREATE_SUSPENDED, None, None,
                                             ctypes.byref(startup), ctypes.byref(process)))
            try:
                _checked(kernel32.AssignProcessToJobObject(job, process.hProcess))
                kernel32.ResumeThread(process.hThread)
                if kernel32.WaitForSingleObject(process.hProcess, int(timeout_s * 1000)) == _WAIT_TIMEOUT:
                    # Wait for it to die, or the log file is still open when the caller reads or removes it
                    _checked(kernel32.TerminateJobObject(job, TIMED_OUT))
                    kernel32.WaitForSingleObject(process.hProcess, _WAIT_FOREVER)
                    return TIMED_OUT
                code = wintypes.DWORD()
                _checked(kernel32.GetExitCodeProcess(process.hProcess, ctypes.byref(code)))
                return code.value
            finally:
                kernel32.CloseHandle(process.hThread)
                kernel32.CloseHandle(process.hProcess)
    finally:
        kernel32.CloseHandle(job)
        user32.CloseDesktop(desktop)
