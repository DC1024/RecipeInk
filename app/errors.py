class Problem(Exception):
    """Only public stable codes and field paths pass through the API boundary."""

    def __init__(self, status: int, code: str, path: str = ""):
        self.status = status
        self.code = code
        self.path = path
        super().__init__(code)
