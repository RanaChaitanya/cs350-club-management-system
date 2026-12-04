from core.models import Club


def club(request):
    """Expose the single club (if set up) to every template."""
    return {"club": Club.load()}
