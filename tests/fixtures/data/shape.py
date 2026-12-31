def sample(n):
    a = (("left\\right", -5), (False, [1, 2]))
    b = (("left\"right", 17), (True, [3, 4]))
    return b if n else a
