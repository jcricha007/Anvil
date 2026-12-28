"""Optional oneMKL LP64 PARDISO backend for the installed worker."""
import ctypes as C
import os
from pathlib import Path

import numpy as np


def _available():
    if os.name == "nt":
        # MEMORYSTATUSEX starts with two DWORDs, then seven 64-bit counters.
        data = (C.c_uint64*8)()
        data[0] = C.sizeof(data)
        if C.windll.kernel32.GlobalMemoryStatusEx(C.byref(data)):
            return int(data[2])
    elif hasattr(os, "sysconf"):
        try:
            return os.sysconf("SC_AVPHYS_PAGES")*os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError):
            pass
    return None


def _library(path):
    path = Path(path)
    if not path.is_absolute() or not path.is_file() or C.sizeof(C.c_void_p) != 8:
        raise ValueError("Set ANVIL_MKL_RT to an absolute 64-bit oneMKL runtime file.")
    if "ILP64" in os.environ.get("MKL_INTERFACE_LAYER", "").upper():
        raise ValueError("The installed worker requires the oneMKL LP64 interface.")
    return C.CDLL(str(path))


def solve_upper(matrix, load, path):
    """Positive-definite upper CSR only. Release native factors even after errors."""
    n = len(load)
    if (matrix.format != "csr" or matrix.shape != (n, n) or not 0 < n <= 4200000
            or matrix.nnz >= 2**31 or load.shape != (n,) or not np.isfinite(load).all()):
        raise ValueError("Invalid sparse system for oneMKL.")
    matrix.sum_duplicates()
    matrix.sort_indices()
    matrix.check_format(full_check=True)
    a = np.ascontiguousarray(matrix.data, dtype=np.float64)
    ia = np.ascontiguousarray(matrix.indptr, dtype=np.int32)
    ja = np.ascontiguousarray(matrix.indices, dtype=np.int32)
    if (not np.isfinite(a).all() or np.any(np.diff(ia) <= 0)
            or not np.array_equal(ja[ia[:-1]], np.arange(n)) or np.any(a[ia[:-1]] <= 0)):
        raise ValueError("Expected a finite upper triangle with positive diagonal.")
    lib = _library(path)
    solve = lib.pardiso
    solve.restype = None
    solve.argtypes = [C.c_void_p]*16
    state = (C.c_void_p*64)()
    opts = (C.c_int*64)()
    opts[0], opts[1], opts[7], opts[9] = 1, 2, 4, 13
    opts[17], opts[26], opts[34] = -1, 1, 1
    b = np.array(load, dtype=np.float64, copy=True)
    u = np.zeros_like(b)
    perm = np.zeros(n, dtype=np.int32)
    ref = C.byref
    one, zero, kind, count = (C.c_int(v) for v in (1, 0, 2, n))

    def phase(number):
        error = C.c_int(0)
        solve(state, ref(one), ref(one), ref(kind), ref(C.c_int(number)), ref(count),
              a.ctypes.data, ia.ctypes.data, ja.ctypes.data, perm.ctypes.data,
              ref(one), opts, ref(zero), b.ctypes.data, u.ctypes.data, ref(error))
        if error.value and number != -1:
            raise ValueError(f"PARDISO phase {number} failed ({error.value}). Check memory, mesh and supports.")

    try:
        phase(11)
        memory = 1024*max(opts[14], opts[15]+opts[16])
        available = _available()
        if available and memory > .8*available:
            raise ValueError(f"Factorization needs approximately {memory/1024**3:.1f} GiB. "
                             "Use a coarser global mesh or smaller refinement regions.")
        phase(22)
        if opts[13]:
            raise ValueError("Perturbed pivot in the installed solve. Check joints and restraints.")
        phase(33)
        if not np.isfinite(u).all():
            raise ValueError("Nonfinite PARDISO solution.")
        return u
    finally:
        phase(-1)
