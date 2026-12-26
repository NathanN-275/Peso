"""Synthetic normalized poses; never real-video validation evidence."""


def pull_cycle(mode, side="left", offset=0):
    if mode == "weighted_row":
        loose = ((.50,.40),(.50,.55),(.50,.70),(.70,.55))
        peak = ((.50,.40),(.65,.45),(.55,.50),(.70,.55))
    elif mode == "horizontal_row":
        loose = ((.50,.40),(.65,.40),(.80,.40),(.50,.65))
        peak = ((.50,.40),(.40,.50),(.55,.46),(.50,.65))
    elif mode == "bodyweight":
        loose = ((.50,.50),(.50,.35),(.50,.20),(.52,.75))
        peak = ((.50,.33),(.62,.32),(.50,.20),(.52,.58))
    else:
        assert mode == "pulldown"
        loose = ((.50,.50),(.50,.35),(.50,.20),(.52,.75))
        peak = ((.50,.50),(.64,.54),(.58,.45),(.52,.75))
    out = []
    for i, weight in enumerate((0,.45,1,.45,0)):
        landmarks = {}
        for joint, a, b in zip(("shoulder","elbow","wrist","hip"),loose,peak):
            landmarks[f"{side}_{joint}"] = {"x": a[0]+weight*(b[0]-a[0]),
                                            "y": a[1]+weight*(b[1]-a[1]),"visibility":.95}
        out.append({"timestamp_ms": offset + i*200, "landmarks": landmarks})
    return out


def evidence(source="detected", confidence=.9):
    return [{"timestamp_ms": t, "x": .50, "y": y, "confidence": confidence, "source": source}
            for t,y in zip(range(0,801,200), (.7,.6,.5,.6,.7))]
