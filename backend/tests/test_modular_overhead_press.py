"""Synthetic movement and withholding checks, not a real-video validation."""
from app.analysis.modular_lifts.rules.overhead_press import RULE, analyze
from phase1_contract_cases import Phase1Contract


class TestOverheadPress(Phase1Contract):
    slug = "overhead_press"
    family = "press"
    feature = "wrist_shoulder_offset"
    low_start = True
    rule = RULE
    analyze = staticmethod(analyze)

    @staticmethod
    def joints(flexed):
        return {
            "hip": (.42, .83), "shoulder": (.40, .50),
            "elbow": (.54, .50) if flexed else (.40, .37),
            "wrist": (.54, .45) if flexed else (.40, .24),
        }
