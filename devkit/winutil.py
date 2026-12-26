"""Windows process/socket introspection.

Uses the numeric listener state from ``GetExtendedTcpTable`` (never localized
words), with a structural ``netstat`` fallback. Also resolves process image
paths and terminates a single PID.
"""

import socket
import struct

_TCP_TABLE_OWNER_PID_LISTENER = 3
_AF_INET = 2
_AF_INET6 = 23
_NO_ERROR = 0


def list_listeners():
    """Return a list of ``(port, pid, address, image)`` tuples."""
    try:
        return _list_listeners_ctypes()
    except Exception:
        return _list_listeners_netstat()


def image_path(pid):
    """Resolve a PID's executable path, or None when it cannot be determined."""
    return _image_path_ctypes(pid)


def terminate_pid(pid):
    """Terminate exactly one PID. Returns ``(ok, error_message)``."""
    return _terminate_pid_ctypes(pid)


def _decode_port(raw):
    """Decode the network-byte-order port stored in the low 16 bits of `raw`."""
    return ((raw & 0xFF) << 8) | ((raw >> 8) & 0xFF)


def _list_listeners_ctypes():
    import ctypes
    from ctypes import wintypes

    class MIB_TCPROW_OWNER_PID(ctypes.Structure):
        _fields_ = [
            ("dwState", wintypes.DWORD),
            ("dwLocalAddr", wintypes.DWORD),
            ("dwLocalPort", wintypes.DWORD),
            ("dwRemoteAddr", wintypes.DWORD),
            ("dwRemotePort", wintypes.DWORD),
            ("dwOwningPid", wintypes.DWORD),
        ]

    class MIB_TCP6ROW_OWNER_PID(ctypes.Structure):
        _fields_ = [
            ("ucLocalAddr", ctypes.c_ubyte * 16),
            ("dwLocalScopeId", wintypes.DWORD),
            ("dwLocalPort", wintypes.DWORD),
            ("ucRemoteAddr", ctypes.c_ubyte * 16),
            ("dwRemoteScopeId", wintypes.DWORD),
            ("dwRemotePort", wintypes.DWORD),
            ("dwState", wintypes.DWORD),
            ("dwOwningPid", wintypes.DWORD),
        ]

    iphlpapi = ctypes.WinDLL("iphlpapi")
    fn = iphlpapi.GetExtendedTcpTable
    fn.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    fn.restype = wintypes.DWORD

    entries = []
    images = {}

    for af, row_cls in (
        (_AF_INET, MIB_TCPROW_OWNER_PID),
        (_AF_INET6, MIB_TCP6ROW_OWNER_PID),
    ):
        size = wintypes.DWORD(0)
        fn(None, ctypes.byref(size), False, af, _TCP_TABLE_OWNER_PID_LISTENER, 0)
        if size.value == 0:
            continue
        buf = ctypes.create_string_buffer(size.value)
        ret = fn(buf, ctypes.byref(size), False, af, _TCP_TABLE_OWNER_PID_LISTENER, 0)
        if ret != _NO_ERROR:
            continue
        count = wintypes.DWORD.from_buffer(buf).value
        offset = ctypes.sizeof(wintypes.DWORD)
        rows = (row_cls * count).from_buffer_copy(bytes(buf)[offset:])
        for row in rows:
            port = _decode_port(row.dwLocalPort)
            pid = row.dwOwningPid
            if af == _AF_INET:
                address = socket.inet_ntoa(struct.pack("<I", row.dwLocalAddr))
            else:
                address = socket.inet_ntop(socket.AF_INET6, bytes(row.ucLocalAddr))
            if pid not in images:
                images[pid] = _image_path_ctypes(pid)
            entries.append((port, pid, address, images[pid]))

    return entries


def _image_path_ctypes(pid):
    import ctypes
    from ctypes import wintypes

    process_query_limited_information = 0x1000
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    handle = k32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = k32.QueryFullProcessImageNameW(
            handle, 0, ctypes.cast(buf, wintypes.LPWSTR), ctypes.byref(size)
        )
        if not ok:
            return None
        return buf.value
    finally:
        k32.CloseHandle(handle)


def _terminate_pid_ctypes(pid):
    import ctypes
    from ctypes import wintypes

    process_terminate = 0x0001
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL

    handle = k32.OpenProcess(process_terminate, False, pid)
    if not handle:
        err = ctypes.get_last_error()
        return False, "OpenProcess failed (error {0})".format(err)
    try:
        ok = k32.TerminateProcess(handle, 1)
        if not ok:
            err = ctypes.get_last_error()
            return False, "TerminateProcess failed (error {0})".format(err)
    finally:
        k32.CloseHandle(handle)
    return True, ""


def _list_listeners_netstat():
    import subprocess

    try:
        proc = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception:
        return []

    entries = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        local = parts[1]
        foreign = parts[2]
        pid_str = parts[-1]
        if not pid_str.isdigit():
            continue
        # Identify listeners structurally (no foreign peer), not by matching
        # the localized state word.
        if foreign not in ("0.0.0.0:0", "[::]:0", "*:*"):
            continue
        address, _, port = local.rpartition(":")
        if not port.isdigit():
            continue
        pid = int(pid_str)
        entries.append((int(port), pid, address.strip("[]"), image_path(pid)))
    return entries
