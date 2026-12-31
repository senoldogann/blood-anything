def compare(x, y):
    paired = [(a, b) for a, b in zip(format(x, "b"), format(y, "b")) if int(a)]
    return paired
