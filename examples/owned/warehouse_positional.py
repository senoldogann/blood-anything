import sys


def report(mask, review, release, inspect):
    items = [(71, "crate's tag", 0), (15, 'shelf "east"', 2),
             (82, 'both \'" and \\', 0), (6, "", 1)]
    positions = {"crate": 0, "note": 2, "remaining": 3}
    if review:
        position = positions["crate"]
        ident, title, policy = items[position]
        items[position] = ident, title, 3
    if release:
        position = positions["crate"]
        ident, title, policy = items[position]
        items[position] = ident, title, 0
    if inspect:
        position = positions["note"]
        ident, title, policy = items[position]
        items[position] = ident, title, 1
        position = positions["remaining"]
        ident, title, policy = items[position]
        items[position] = ident, title, 0

    selected = [entry for digit, entry in zip(format(mask, "b")[::-1], items) if int(digit)]
    names = [entry[1] for entry in selected]
    policies = [entry[2] for entry in selected]
    if policies:
        status = max(policies)
    else:
        status = 0

    print("Inventory scan")
    if names:
        print("Selected items:")
        print("")
    for name in names:
        print("  ! %s" % name)
    if names:
        print("")
    if status:
        print("Attention")
    else:
        print("Clear")
    print(status)
    return status


if __name__ == "__main__":
    sys.exit(report(int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])))
