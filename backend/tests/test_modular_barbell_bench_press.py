"""Synthetic movement and withholding checks, not a real-video validation."""
from app.analysis.modular_lifts.rules.barbell_bench_press import RULE, analyze
from phase1_contract_cases import Phase1Contract


class TestBarbellBenchPress(Phase1Contract):
    slug = "barbell_bench_press"
    family = "press"
    feature = "wrist_elbow_offset"
    low_start = False
    rule = RULE
    analyze = staticmethod(analyze)

    @staticmethod
    def joints(flexed):
        return {
            "hip": (.70, .50), "shoulder": (.40, .50),
            "elbow": (.54, .50) if flexed else (.40, .37),
            "wrist": (.54, .45) if flexed else (.40, .24),
        }
