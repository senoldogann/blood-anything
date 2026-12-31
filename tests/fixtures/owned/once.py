import sys


def emit():
    rows = [(4, "Ready", 2)]
    ident, label, policy = rows[0]
    rows[0] = ident, label, 0
    print(rows[0][1])
    return rows[0][2]


if __name__ == "__main__":
    sys.exit(emit())
