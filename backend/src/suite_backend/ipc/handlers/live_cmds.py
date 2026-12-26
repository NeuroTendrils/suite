"""Live EEG commands for the BCI Lab (one session per backend process)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from suite_backend.app_context import AppContext
from suite_backend.ipc.registry import REGISTRY
from suite_backend.live import LiveSession, available_sources, make_source
from suite_backend.live.decoder import IntentFilter

_SESSION: dict[str, LiveSession | None] = {"s": None}


def _session() -> LiveSession:
    s = _SESSION["s"]
    if s is None:
        raise RuntimeError("no live session; call live.start first")
    return s


class Empty(BaseModel):
    pass


class LiveStartParams(BaseModel):
    kind: Literal["simulated", "brainflow", "lsl"] = "simulated"
    board_id: int = -1
    serial_port: str = ""
    mac_address: str = ""
    channels: list[int] | None = None
    stream_name: str | None = None
    units: Literal["uV", "V"] = "uV"
    seed: int = 0
    window_s: float = 2.0
    decoder: Literal["bandpower", "csp", "riemann", "population"] = "bandpower"
    artifact_rejection: bool = True
    smoothing: float = 0.4
    dwell: int = 3
    intent_threshold: float = 0.7


class CueParams(BaseModel):
    label: str


@REGISTRY.register("live.sources", Empty)
def live_sources(params: Empty, ctx: AppContext) -> dict:
    del params, ctx
    return {"sources": available_sources()}


@REGISTRY.register("live.start", LiveStartParams)
def live_start(params: LiveStartParams, ctx: AppContext) -> dict:
    del ctx
    if _SESSION["s"] is not None:
        _SESSION["s"].stop()
        _SESSION["s"] = None
    opts = params.model_dump(exclude={"kind", "window_s", "decoder", "smoothing", "dwell",
                                      "intent_threshold", "artifact_rejection"})
    intent = IntentFilter(alpha=params.smoothing, threshold=params.intent_threshold, dwell=params.dwell)
    _SESSION["s"] = LiveSession(make_source(params.kind, **opts), window_s=params.window_s,
                                decoder=params.decoder, intent=intent, artifacts=params.artifact_rejection)
    return _SESSION["s"].status()


@REGISTRY.register("live.status", Empty)
def live_status(params: Empty, ctx: AppContext) -> dict:
    del params, ctx
    s = _SESSION["s"]
    if s is None:
        return {"running": False}
    s.pull()
    return {"running": True, **s.status()}


@REGISTRY.register("live.cue.start", CueParams)
def live_cue_start(params: CueParams, ctx: AppContext) -> dict:
    del ctx
    _session().cue_start(params.label)
    return _session().status()


@REGISTRY.register("live.cue.end", Empty)
def live_cue_end(params: Empty, ctx: AppContext) -> dict:
    del params, ctx
    return _session().cue_end()


@REGISTRY.register("live.train", Empty)
def live_train(params: Empty, ctx: AppContext) -> dict:
    del params, ctx
    return _session().train()


@REGISTRY.register("live.predict", Empty)
def live_predict(params: Empty, ctx: AppContext) -> dict:
    del params, ctx
    return _session().predict()


@REGISTRY.register("live.stop", Empty)
def live_stop(params: Empty, ctx: AppContext) -> dict:
    del params, ctx
    if _SESSION["s"] is not None:
        _SESSION["s"].stop()
        _SESSION["s"] = None
    return {"running": False}
