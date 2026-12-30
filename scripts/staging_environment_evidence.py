"""Offline checker for a normalized staging environment policy specimen.

Inputs are assertions, not authenticated provider observations. This checker
does not contact GitHub, use credentials, authorize a workflow, or prove that a
database credential is restricted. Verify each assertion independently later.
"""

_FIELDS = {
    "environment", "branches", "tags", "main_is_protected", "requires_review",
    "prevent_self_review", "allow_admin_bypass", "independent_reviewer_count",
}


def assess_staging_environment(observation):
    """Return stable blocker codes; never echo raw observations."""
    if type(observation) is not dict or set(observation) != _FIELDS:
        issues = ["incomplete_observation"]
    else:
        issues = []
        if observation["environment"] != "staging-ledger-preview":
            issues.append("wrong_environment")
        if observation["branches"] != ["main"] or observation["tags"] != []:
            issues.append("branch_or_tag_scope")
        for field, expected, reason in (
            ("main_is_protected", True, "main_not_verified_protected"),
            ("requires_review", True, "review_not_required"),
            ("prevent_self_review", True, "self_review_not_blocked"),
            ("allow_admin_bypass", False, "admin_bypass_not_blocked"),
        ):
            if observation[field] is not expected:
                issues.append(reason)
        count = observation["independent_reviewer_count"]
        if type(count) is not int or count < 1:
            issues.append("no_independent_reviewer")
    return {
        "policy_matches": not issues,
        "blockers": issues,
        "hosted_settings_verified": False,
        "workflow_authorized": False,
    }
