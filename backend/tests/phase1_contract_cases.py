"""Reusable synthetic contract applied to each experimental Phase 1 lift entry point."""
import pytest


class Phase1Contract:
    def frame(self, t, flexed, visibility=.95, side="left"):
        return {"timestamp_ms": t, "landmarks": {
            f"{side}_{joint}": {"x": x, "y": y, "visibility": visibility}
            for joint, (x, y) in self.joints(flexed).items()
        }}

    def enumerate_positions(self):
        return [(0, self.low_start), (250, not self.low_start), (500, self.low_start),
                (750, not self.low_start), (1000, self.low_start)]

    def clip(self):
        return [self.frame(t, bent) for t, bent in self.enumerate_positions()]

    def test_public_entry_point_two_complete_reps_and_timestamped_observation(self):
        assert self.rule["slug"] == self.slug and self.rule["family"] == self.family
        out = self.analyze(self.clip())
        assert [(r["start_ms"], r["end_ms"]) for r in out["reps"]] == [(0, 500), (500, 1000)]
        phases = out["reps"][0]["phases"]
        assert [(p["name"], p["start_ms"], p["end_ms"]) for p in phases] == [
            (self.rule["phase_names"][0], 0, 250), (self.rule["phase_names"][1], 250, 500)]
        obs = [c for c in out["checks"] if c["id"] == self.feature]
        assert [c["timestamp_ms"] for c in obs] == [250, 750]
        assert all(c["confidence"] == "limited" and self.rule["feature_boundary"] in c["message"] for c in obs)


    @pytest.mark.parametrize("view", ["front", "diagonal", "unknown"])
    def test_other_views_do_not_get_side_view_coaching(self, view):
        out = self.analyze(self.clip(), view=view)
        assert not out["reps"] and out["checks"][0]["confidence"] == "unreliable"


    def test_low_confidence_partial_rep_and_visibility_gaps(self):
        assert not self.analyze([self.frame(t, b, .20) for t, b in self.enumerate_positions()])["reps"]
        assert not self.analyze(self.clip()[:2])["reps"]
        group = self.clip()[:3]
        assert not self.analyze([group[0], self.frame(250, not self.low_start, .10), group[2]])["reps"]
        assert not self.analyze([group[0], group[1], self.frame(1000, self.low_start)])["reps"]
        assert not self.analyze([group[0], group[1], self.frame(249, self.low_start)])["reps"]
        assert not self.analyze([group[0], self.frame(250, not self.low_start, side="right"), group[2]])["reps"]


    def test_equipment_visibility_is_separate_from_body_rep_confidence(self):
        frames = self.clip()[:3]
        def track(source):
            return {"barbell": [{"timestamp_ms": f["timestamp_ms"], "x": x, "y": .45,
                                 "confidence": .95, "source": source} for f, x in zip(frames, [.5, .6, .5])]}
        absent = self.analyze(frames)
        proxy = self.analyze(frames, equipment=track("pose_wrist_proxy"))
        assert absent == proxy and len(absent["reps"]) == 1
        assert any(c["id"] == "equipment_visibility" and c["confidence"] == "unreliable" for c in proxy["checks"])
        observed = self.analyze(frames, equipment=track("observed"))
        if not self.rule["equipment_track"]:
            assert observed == absent  # Barbell cannot establish a goblet's position.
            return
        assert any(c["id"] == "equipment_travel" and "10.0%" in c["message"] for c in observed["checks"])
        incomplete = track("observed")
        incomplete["barbell"][1]["confidence"] = .2
        assert self.analyze(frames, equipment=incomplete) == absent
