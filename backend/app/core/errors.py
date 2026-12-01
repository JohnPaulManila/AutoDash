class AppError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class TransientError(Exception):
    """A temporary failure. The step may be retried."""


class PermanentError(Exception):
    """A failure that will not succeed by retrying the same step."""
