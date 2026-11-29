def flat_outline(reader):
    """Read every PDF destination, including entries nested in the glossary."""
    def destinations(entries):
        for entry in entries:
            if isinstance(entry, list):
                yield from destinations(entry)
            else:
                yield entry

    return destinations(reader.outline)
