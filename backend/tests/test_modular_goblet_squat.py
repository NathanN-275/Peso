"""Synthetic movement and withholding checks, not a real-video validation."""
from app.analysis.modular_lifts.rules.goblet_squat import RULE, analyze
from phase1_contract_cases import Phase1Contract


class TestGobletSquat(Phase1Contract):
    slug = "goblet_squat"
    family = "squat"
    feature = "goblet_hand_height"
    low_start = False
    rule = RULE
    analyze = staticmethod(analyze)

    @staticmethod
    def joints(flexed):
        return {
            "hip": (.44, .70 if flexed else .43), "knee": (.56, .68), "ankle": (.52, .88),
            "shoulder": (.41, .32), "elbow": (.56, .42), "wrist": (.45, .32),
        }
