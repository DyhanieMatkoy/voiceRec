
# Custom hook for scipy fixes
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# Collect all scipy submodules
hiddenimports = collect_submodules('scipy')

# Add specific scipy modules that are often missed
hiddenimports += [
    'scipy._lib._ccallback_c',
    'scipy._lib._fpumode',
    'scipy._lib.messagestream',
    'scipy._lib._test_ccallback',
    'scipy._lib._util',
    'scipy.sparse.csgraph._validation',
    'scipy.sparse._matrix',
    'scipy.sparse._sparsetools',
    'scipy.sparse._csparsetools',
    'scipy.special._ufuncs_cxx',
    'scipy.special._ellip_harm_2',
    'scipy.special._cdflib',
    'scipy.linalg.cython_blas',
    'scipy.linalg.cython_lapack',
    'scipy.linalg._flinalg',
    'scipy.integrate._ode',
    'scipy.integrate.lsoda',
    'scipy.integrate._dop',
    'scipy.integrate._bvp',
    'scipy.spatial.transform._rotation_groups',
    'scipy.spatial.ckdtree',
    'scipy.spatial.qhull',
    'scipy.stats._stats',
    'scipy.stats._continuous_distns',
    'scipy.stats._discrete_distns',
    'scipy.ndimage._nd_image',
    'scipy.ndimage._ni_support',
]

# Collect data files
datas = collect_data_files('scipy')
