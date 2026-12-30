# Local object-observation input

`build_observed_tracks(pose_frames, detection_frames, *, aspect_ratio=None)` returns the named equipment tracks accepted by `runner.analyze_experimental`. This is an association adapter for **external, attributed detector output**, not a trained detector, a wrist-to-object conversion, or a production provider.

```json
[{"timestamp_ms":100,"detections":[
  {"label":"dumbbell","x":0.22,"y":0.52,"confidence":0.91,"source":"detector","detector":"provider/model-version","track_id":"object-7"}
]}]
```

Use normalized visible **object centers** in the same oriented/cropped frame as the pose. Supported object labels are `barbell` and `dumbbell`. Source must be `detector` or `detected`; `detector` names the actual origin and `track_id` is optional. This contract is not authentication of the provider. Do not supply pose-derived, predicted, interpolated, or occluded centers. Frame timestamps must be strictly increasing within each stream. Only exact timestamp matches count. Supply image width/height as `aspect_ratio` to scale horizontal distances; otherwise the conservative matching heuristics operate in normalized image fractions.

A single visible barbell can be observed without wrists; two visible barbells are ambiguous. A dumbbell may be assigned to an anatomical side only if its detected center is unambiguously near the corresponding visible wrist, not because it is on the left or right side of the screen. A missing opposite wrist requires a recently and independently established matching detector ID. Crossed/near wrists, conflicting IDs, and duplicate candidates withhold assignments. The adapter records only the object center, never the wrist, and never fills gaps. A single object is not evidence of symmetry. Absolute thresholds, crossing rules, and association quality have not been validated against real footage.
