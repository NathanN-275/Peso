"""Hand-constructed motion examples to exercise gates, not release validation clips."""


def example(setup="floor", high=False, offset=0):
    # Coordinates: shoulder, elbow, wrist, hip, knee, ankle.
    floor_pose = [(52,45),(51,66),(50,87),(50,62),(53,70),(50,90)]
    hang_pose = [(50,31),(50,46),(50,62),(50,52),(52,70),(50,90)]
    pull = [(50,29),(50,36),(50,44),(50,52),(52,70),(50,90)]
    turn = [(48,30),(59,27),(50,30),(50,50),(52,70),(50,90)]
    catch = ([(50,38),(50,26),(50,14),(50,60),(53,70),(50,90)] if high else
             [(50,49),(50,35),(50,20),(50,72),(55,70),(50,90)])
    tall = [(50,28),(50,16),(50,4),(50,49),(51,70),(50,90)]
    initial = floor_pose if setup == "floor" else hang_pose
    poses = [initial,initial,pull,turn,catch,catch,tall,tall]
    frames, track = [], []
    for i, points in enumerate(poses):
        t = i*160+offset
        landmarks = {"left_"+name:{"x":x/100,"y":y/100,"visibility":.95}
                     for name,(x,y) in zip(("shoulder","elbow","wrist","hip","knee","ankle"),points)}
        frames.append({"timestamp_ms":t,"landmarks":landmarks})
        x,y = points[2]
        track.append({"timestamp_ms":t,"x":x/100,"y":y/100,"confidence":.9,"source":"manual_barbell"})
    return frames, {"barbell":track}
