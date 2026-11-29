"""Release gate: no native photo generation or legacy state writes before acceptance."""
def active() -> bool:
    # Engineering release decision, deliberately not a setting or environment toggle.
    return False
