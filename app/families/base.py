"""Family base class. All geometry parameters and outputs are in mm."""


class ParamError(ValueError):
    """Parameter out of range; carries the field name and the allowed range."""

    def __init__(self, field, value, allowed):
        self.field = field
        self.value = value
        self.allowed = allowed
        super().__init__(f"parameter '{field}'={value!r} out of range {allowed}")


class Family:
    name = "BASE"

    def defaults(self) -> dict:
        """Default parameters, all lengths in mm."""
        raise NotImplementedError

    def validate(self, params: dict) -> dict:
        """Merge with defaults and check ranges; raise ParamError on violation."""
        raise NotImplementedError

    def build(self, params: dict):
        """Return a build123d Part/Solid built from params (mm)."""
        raise NotImplementedError