"""Deterministic pose sequences. Synthetic evidence is not field validation."""

def frames_for(side_frames, *, mirror=False):
  output = []
  for index, points in enumerate(side_frames):
    landmarks = {joint:{"x":1-x if mirror else x,"y":y,"visibility":.96}
                 for joint,(x,y) in points.items()}
    output.append({"timestamp_ms":index*120,"landmarks":landmarks})
  return output


def cycle_fixture(start, peak, *, end=None, mirror=False):
  end = end if end is not None else start
  midpoint = lambda a,b: {joint:((x+b[joint][0])/2,(y+b[joint][1])/2)
                          for joint,(x,y) in a.items()}
  return frames_for([start,midpoint(start,peak),peak,peak,midpoint(peak,end),end],mirror=mirror)


def lunge_fixture(lift, *, mirror=False):
  if lift == "bulgarian_split_squat":
    lead_from, lead_to, rear_from, rear_to, rear_peak, elevation = .49,.49,.29,.29,.29,.13
  elif lift == "reverse_lunge":
    lead_from, lead_to, rear_from, rear_to, rear_peak, elevation = .49,.49,.45,.45,.29,0
  else:
    lead_from, lead_to, rear_from, rear_to, rear_peak, elevation = .29,.49,.25,.46,.25,0
  def pose(lead, rear, low):
    return {
      "left_foot_index":(lead+.04,.82),"left_heel":(lead-.01,.82),"left_ankle":(lead,.77),
      "left_knee":(lead+.055,.59) if low else (lead,.61),
      "left_hip":(lead-.14,.58) if low else (lead,.43),
      "right_foot_index":(rear+.04,.82-elevation),"right_heel":(rear-.02,.81-elevation),
      "right_ankle":(rear,.77-elevation),"right_knee":(rear+.12,.64) if low else (rear,.61-elevation),
      "right_hip":(lead-.14,.58) if low else (rear+.01,.43),
    }
  return cycle_fixture(pose(lead_from,rear_from,False),pose(.49,rear_peak,True),
                       end=pose(lead_to,rear_to,False),mirror=mirror)


def motion_fixture(lift):
  if lift == "hip_thrust":
    start={"shoulder":(.30,.46),"hip":(.47,.66),"knee":(.63,.51),"ankle":(.64,.77)}
    peak={**start,"hip":(.47,.49)}
  elif lift == "leg_press":
    start={"hip":(.31,.53),"knee":(.51,.55),"ankle":(.71,.57)}
    peak={**start,"knee":(.44,.41),"ankle":(.52,.57)}
  elif lift == "leg_extension":
    start={"hip":(.32,.51),"knee":(.54,.52),"ankle":(.56,.74)}
    peak={**start,"ankle":(.74,.54)}
  elif lift == "leg_curl":
    start={"hip":(.33,.56),"knee":(.53,.56),"ankle":(.71,.57)}
    peak={**start,"ankle":(.53,.38)}
  elif lift == "calf_raise":
    start={"hip":(.51,.37),"knee":(.51,.57),"ankle":(.51,.75),"heel":(.49,.8),"foot_index":(.58,.8)}
    peak={**start,"hip":(.50,.32),"knee":(.50,.51),"ankle":(.52,.69),"heel":(.51,.73)}
  else:
    raise KeyError(lift)
  prefix=lambda pts:{f"left_{name}":point for name,point in pts.items()}
  return cycle_fixture(prefix(start),prefix(peak))
