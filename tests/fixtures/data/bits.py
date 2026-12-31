def observe(n):
    spelling = format(n, "b")
    digits = [int(c) for c in spelling]
    ones = [c for c in spelling if int(c)]
    return spelling, spelling[::-1], digits, ones
