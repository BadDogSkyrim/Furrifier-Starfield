"""The furrifier's one error type for a problem the user can fix: a mistake in a TOML, a name the
load order doesn't have, a file that isn't where it should be. sf_furrify prints it as one ERROR
line (the traceback only with --verbose) and exits 2.

A ValueError, so the code that catches ValueError around a stage still catches it."""


class FurrifyError(ValueError):
    pass
