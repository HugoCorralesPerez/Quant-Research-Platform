"""Exception hierarchy. The API maps every QRPError to a 4xx response with its message."""


class QRPError(Exception):
    """Base class for errors caused by input, configuration or data."""


class DataError(QRPError):
    """The data cannot be parsed or does not satisfy the canonical schema."""


class QualityGateError(QRPError):
    """The data quality report blocks execution."""


class ConfigError(QRPError):
    """A parameter or a combination of parameters is invalid."""


class LookAheadError(QRPError):
    """A strategy uses information that was not available at decision time."""


class SandboxError(QRPError):
    """Custom code was rejected or failed inside the sandbox."""


class NotFoundError(QRPError):
    """The requested entity does not exist."""
