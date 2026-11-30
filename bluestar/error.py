"""Error kinds (mirrors app-lib's ErrorKind, trimmed to what this app needs)."""


class BluestarError(RuntimeError):
    """Base class: message is always safe to show to the user."""


class InputError(BluestarError):
    pass


class ContentError(BluestarError):
    """Archive / content-store / deployment problems."""


class GameRunningError(BluestarError):
    pass


class NotConfiguredError(BluestarError):
    pass
