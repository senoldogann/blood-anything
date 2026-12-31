def present(n):
    items = [int(c) for c in format(n, "b") if int(c)]
    return True if items else False
