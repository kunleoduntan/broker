class EngineError(Exception):
    """Base class for every error raised by the engine."""


class ValidationError(EngineError):
    """Input is incomplete or inconsistent."""


class ImbalanceError(EngineError):
    """A posting's debits and credits are not equal."""


class CapExceededError(EngineError):
    """A commission rate is above the configured cap and the cap blocks."""


class RuleNotFoundError(EngineError):
    """No rule is effective for the requested class, jurisdiction and date."""
