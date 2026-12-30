"""Deterministic motion fixtures, not labeled exercise video."""
from math import cos, radians, sin


def point(x, y, visibility=.95):
    return dict(x=x, y=y, visibility=visibility)


def motion(angles, knees=None):
    frames = []
    for index, angle in enumerate(angles):
        # Shoulder is above the elbow. Rotate the forearm about the elbow.
        r = radians(angle)
        landmarks = {
            "left_shoulder": point(.4,.32), "left_elbow": point(.4,.48),
            "left_wrist": point(.4+.14*sin(r), .48-.14*cos(r)),
            "left_hip": point(.52,.55),"left_knee": point(.52,.72),
        }
        if knees is not None:
            k = radians(knees[index])
            landmarks["left_ankle"] = point(.52+.13*sin(k),.72-.13*cos(k))
        frames.append(dict(timestamp_ms=index*100,landmarks=landmarks))
    return frames


def direct_tracks(heights, source="observed"):
    return [dict(timestamp_ms=i*100,x=.4,y=y,source=source,confidence=.9) for i,y in enumerate(heights)]
