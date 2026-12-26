"""ScreenQR — Ultra-fast cross-OS on-screen QR scanner."""

import os as _os

# Prevent OpenBLAS / OpenMP from reserving hundreds of MB of Private Commit
# and spawning idle worker threads when numpy is loaded lazily for scanning.
for _blas_env_var in (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
):
    _os.environ.setdefault(_blas_env_var, "1")
del _blas_env_var, _os

__version__ = "1.2.2"
__app_name__ = "ScreenQR"
__default_repo__ = "rozetkaaaa/ScreenQR"
__default_manifest_url__ = "https://rozetkaaaa.github.io/ScreenQR/version.json"
__default_pwa_url__ = "https://rozetkaaaa.github.io/ScreenQR/"
