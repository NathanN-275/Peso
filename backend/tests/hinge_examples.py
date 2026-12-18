"""Synthetic ordered image coordinates, not a real-video validation dataset."""
from copy import deepcopy


def frame(fraction, t, *, knee_x=.53):
    # fraction=0: folded; fraction=1: standing. Ankle and camera are fixed.
    bottom = {"shoulder": (.56,.35), "hip": (.34,.59), "knee": (knee_x,.74), "ankle": (.50,.94)}
    top = {"shoulder": (.50,.20), "hip": (.50,.51), "knee": (.50,.73), "ankle": (.50,.94)}
    return {"timestamp_ms": t, "landmarks": {
        f"left_{name}": {"x": x+(top[name][0]-x)*fraction,
                         "y": y+(top[name][1]-y)*fraction, "visibility": .96}
        for name,(x,y) in bottom.items()}}


PULL = (0,0,.2,.4,.6,.8,1,1)
RDL = tuple(reversed(PULL))+PULL[2:]


def clip(*, top_start=False, knee_x=.53, sequence=None):
    seq = sequence if sequence is not None else (RDL if top_start else PULL)
    return [frame(f, i*100, knee_x=knee_x) for i, f in enumerate(seq)]


def bar(frames, source="observed", confidence=.91):
    return {"barbell": [{"timestamp_ms": f["timestamp_ms"], "x": .51+i*.002,
                         "y": f["landmarks"]["left_hip"]["y"]+.15,
                         "confidence": confidence, "source": source}
                        for i,f in enumerate(frames)]}


def occlude(frames):
    hidden = deepcopy(frames)
    hidden[len(hidden)//2]["landmarks"]["left_hip"]["visibility"] = .1
    return hidden


def checks_by_id(result):
    return {c["id"]: c for c in result["checks"]}

