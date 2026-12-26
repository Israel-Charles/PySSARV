"""A small example of the runtime: a signal feeds a filter."""

from pyssarv.core import ConfigStore, Runtime
from pyssarv.demo.median import MedianFilter
from pyssarv.demo.signals import SIGNALS


def build(store: ConfigStore | None = None) -> Runtime:
    """A runtime with a `signal` module and a `median` module reading it."""
    runtime = Runtime(store)
    runtime.add("signal", SIGNALS, "sine")
    runtime.add("median", MedianFilter)
    return runtime
