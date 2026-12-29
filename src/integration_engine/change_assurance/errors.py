class ChangeAssuranceError(Exception):
    """Base error for the synthetic change-assurance workflow."""


class AuthenticationError(ChangeAssuranceError):
    """The supplied actor credential is absent, invalid, or has the wrong role."""


class PolicyUnavailable(ChangeAssuranceError):
    """The policy engine or policy file could not be used."""


class PolicyDenied(ChangeAssuranceError):
    """The policy engine denied the requested transition."""


class StateConflict(ChangeAssuranceError):
    """The observed state no longer matches the state bound to the plan."""


class IdempotencyConflict(ChangeAssuranceError):
    """An idempotency key was reused for a different request."""


class InjectedPartialFailure(ChangeAssuranceError):
    """A test-only failure occurred after a synthetic resource update."""
