"""Shared composition defaults for the ocean CLI, request advisor and film renderer."""


def cell_size(width, height):
    """Keep dots whole on both axes, with about 640 samples along the long edge."""
    limit = min(width // 96, height // 72, 4096)
    candidates = [n for n in range(1, limit + 1)
                  if width % n == height % n == 0 and max(width, height) // n <= 2048]
    if not candidates:
        raise ValueError("Choose a grid of 96 to 2048 columns and 72 to 2048 rows.")
    # MP4 chroma subsampling needs at least 2x2 pixels for a fully coloured dot.
    return min(candidates, key=lambda n: (n < 2, abs(max(width, height) / n - 640)))


def horizon_for(width, height):
    return .66 if height > width else .55
