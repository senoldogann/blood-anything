import sys


def max_policy(policies):
    return max(policies) if policies else 0


def report(index, level):
    rows = [(99, "west", 2), (7, "east", 0), (24, "south", 1), (12, "west", 0)]
    ident, label, old = rows[index]
    rows[index] = (ident, label, level)
    print(old)
    print(rows[index][2])
    if level:
        rows[index] = (ident, label, 0)
    print(rows[index][2])
    names = [row[1] for row in rows]
    for name in names:
        print("-> %s" % name)
    policies = [row[2] for row in rows]
    return max_policy(policies)


if __name__ == "__main__":
    sys.exit(report(int(sys.argv[1]), int(sys.argv[2])))
