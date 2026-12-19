"""Live EEG for the BCI Lab: acquisition sources, calibration and a sliding-window decoder.

Sources are pull-based. Each `read()` returns the samples that arrived since the last call,
so no background thread is needed in the backend. BrainFlow and pylsl are optional
dependencies (`pip install suite-backend[live]`); the simulated source needs neither.
"""

from suite_backend.live.decoder import BandPowerDecoder, CspLdaDecoder, IntentFilter
from suite_backend.live.session import LiveSession
from suite_backend.live.sources import available_sources, make_source

__all__ = ["BandPowerDecoder", "CspLdaDecoder", "IntentFilter", "LiveSession", "available_sources", "make_source"]
