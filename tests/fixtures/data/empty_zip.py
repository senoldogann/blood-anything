def both(n):
    chosen = [int(c) for c in format(n, "b") if int(c)]
    markers = ["left", "right"]
    forward = [(digit, mark) for digit, mark in zip(chosen, markers)]
    backward = [(mark, digit) for mark, digit in zip(markers, chosen)]
    return forward, backward
