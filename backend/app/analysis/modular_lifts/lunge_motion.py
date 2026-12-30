"""Offline side-view planted-foot and step-direction evidence for single-leg lifts."""
from __future__ import annotations

from .leg_motion import SIDES, angle, check, complete_cycles, distance, evidence, rep


def _signal(frame, lead):
  rear = "left" if lead == "right" else "right"
  names = ("hip", "knee", "ankle", "heel", "foot_index")
  points = evidence(frame, [f"{side}_{name}" for side in (lead, rear) for name in names])
  if points is None:
    return None
  pts = {f"{role}_{name}":points[f"{side}_{name}"]
         for role, side in (("lead",lead),("rear",rear)) for name in names}
  knee = angle(pts["lead_hip"], pts["lead_knee"], pts["lead_ankle"])
  if knee is None:
    return None
  return 180-knee, pts


def _size(p):
  return distance(p["lead_hip"],p["lead_knee"])+distance(p["lead_knee"],p["lead_ankle"])


def _facing(p, size):
  lead_dx = p["lead_foot_index"][0]-p["lead_heel"][0]
  rear_dx = p["rear_foot_index"][0]-p["rear_heel"][0]
  if abs(lead_dx) < .06*size or abs(rear_dx) < .035*size or lead_dx*rear_dx <= 0:
    return None
  return 1 if lead_dx > 0 else -1


def _stationary(samples, name, threshold):
  first = samples[0].points[name]
  return all(distance(first,sample.points[name]) <= threshold for sample in samples)


def _geometry(cycle, lift):
  start, peak, end = cycle.start.points, cycle.peak.points, cycle.end.points
  size = _size(peak)
  if size < .12:
    return False
  facing = _facing(peak, size)
  if facing is None or _facing(start, size) != facing or _facing(end, size) != facing:
    return False
  lead, rear = "lead_foot_index", "rear_foot_index"
  if (peak[lead][0]-peak[rear][0])*facing < .38*size:
    return False
  # Visible drop while lead knee bends. Avoid counting a pseudo-rep caused
  # by camera movement with no relative change between the hip and forefoot.
  if ((peak["lead_hip"][1]-peak[lead][1])-(start["lead_hip"][1]-start[lead][1])) < .16*size:
    return False
  if peak["lead_heel"][1] < peak[lead][1]-.10*size:
    return False
  sm = cycle.samples
  peak_index = sm.index(cycle.peak)
  if lift=="bulgarian_split_squat":
    return ((start[lead][0]-start[rear][0])*facing >= .36*size
            and (end[lead][0]-end[rear][0])*facing >= .36*size
            and all(s.points[lead][1]-s.points[rear][1] >= .16*size for s in sm)
            and _stationary(sm,lead,.12*size) and _stationary(sm,rear,.13*size))
  if (abs(start[lead][0]-start[rear][0]) > .30*size or abs(end[lead][0]-end[rear][0]) > .30*size
      or abs(peak[lead][1]-peak[rear][1]) > .13*size):
    return False
  if lift=="reverse_lunge":
    return ((peak[rear][0]-start[rear][0])*facing <= -.30*size
            and _stationary(sm,lead,.14*size)
            and distance(start[rear],end[rear]) <= .23*size)
  return ((peak[lead][0]-start[lead][0])*facing >= .30*size
          and (end[rear][0]-peak[rear][0])*facing >= .30*size
          and _stationary(sm[:peak_index+1],rear,.15*size)
          and _stationary(sm[peak_index:],lead,.15*size))


def analyze_variant(frames, *, view, lift, start_level, peak_level, phases, check_id, guidance, message):
  if view != "side":
    return {"reps":[], "checks":[check(check_id,guidance)]}
  candidates = [(cycle,side) for side in SIDES
                for cycle in complete_cycles(frames, lambda frame: _signal(frame,side),
                                             start_level=start_level,peak_level=peak_level)
                if _geometry(cycle,lift)]
  accepted = []
  for cycle, side in sorted(candidates,key=lambda item:item[0].peak.score-item[0].start.score,reverse=True):
    if all(cycle.start.timestamp_ms >= other.end.timestamp_ms or cycle.end.timestamp_ms <= other.start.timestamp_ms
           for other,_ in accepted):
      accepted.append((cycle,side))
  accepted.sort(key=lambda item:item[0].start.timestamp_ms)
  return {"reps":[rep(cycle,*phases,side=side) for cycle,side in accepted],
          "checks":[check(check_id,message,sample=cycle.peak) for cycle,_ in accepted]
                   or [check(check_id,guidance)]}
