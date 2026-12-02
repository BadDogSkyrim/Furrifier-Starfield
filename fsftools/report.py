"""The end of a run: one line saying how it went, and where the long listings go.

counting() counts the WARNING and ISSUE lines printed while it's on, so the last line can say how
many there were. detail() prints a long listing (families, samples) to the terminal only with
--verbose; with --log it always reaches the log file."""
import contextlib
import sys

FLAGS = ('WARNING', 'ISSUE:')


class _Counting:
    def __init__(self, inner):
        self.inner = inner
        self.warnings = 0
        self._partial = ''

    def write(self, text):
        lines = (self._partial + text).split('\n')
        self._partial = lines.pop()
        self.warnings += sum(1 for line in lines if any(f in line for f in FLAGS))
        return self.inner.write(text)

    def flush(self):
        self.inner.flush()

    def __getattr__(self, name):
        return getattr(self.inner, name)


@contextlib.contextmanager
def counting():
    """sys.stdout, counting the warning lines through it. Yields the counter (.warnings)."""
    counter = _Counting(sys.stdout)
    sys.stdout = counter
    try:
        yield counter
    finally:
        if counter._partial and any(f in counter._partial for f in FLAGS):
            counter.warnings += 1
        if sys.stdout is counter:
            sys.stdout = counter.inner


def _log_file():
    """The --log file, if a tee is on (fsftools.tee), else None."""
    from fsftools.tee import Tee
    stream = sys.stdout
    while isinstance(stream, _Counting):        # counting() wraps the tee, never the other way
        stream = stream.inner
    if isinstance(stream, Tee) and not stream.log.closed:
        return stream.log
    return None


def detail(text: str, verbose: bool):
    """A long listing: on the terminal with --verbose, in the --log file always."""
    if verbose:
        print(text)
        return
    log = _log_file()
    if log is not None:
        log.write(text + '\n')


def summary(code: int, warnings: int, refused: int) -> str:
    """The run's last line."""
    if refused:
        return (f"Done, but {refused} NPCs were not written: see the NOT WRITTEN lines"
                + (f", and {warnings} warnings (WARNING and ISSUE lines)." if warnings else "."))
    if warnings:
        return f"Done, with {warnings} warnings: see the WARNING and ISSUE lines above."
    return 'Done: no warnings.'
