# Synthetic values deliberately contain duplicates and JSON-escaped ASCII.
STOCK = [("north", -9), ("same \"quoted\"", 18), ("same \"quoted\"", -23), ("path\\end", 7)]


def choose(mask):
    return [entry for digit, entry in zip(format(mask, "b")[::-1], STOCK) if int(digit)]


def overview(mask):
    selected = choose(mask)
    names = [entry[0] for entry in selected]
    values = [entry[1] for entry in selected]
    return selected, names, max(values) if values else 0
