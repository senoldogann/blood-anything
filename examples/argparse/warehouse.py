"""Synthetic inventory policy command."""
import argparse
import sys


items = [(71, "crate's tag", 0), (15, 'shelf "east"', 2),
         (82, 'both \'" and \\', 0), (6, "", 1),
         (34, "outer bay ", 0), (43, "return", 4)]


def parse():
    parser = argparse.ArgumentParser()
    parser.add_argument("mask", type=int, metavar="MASK", help="inventory bits")
    parser.add_argument("-r", "--review", action="store_true", help="review crate")
    parser.add_argument("-p", "--release", action="store_true", help="release crate")
    parser.add_argument("-i", "--inspect", action="store_true", help="inspect note")
    parser.add_argument("-c", "--clear", action="store_true", help="clear remaining item")
    return parser.parse_args()


def alter(key, new_policy):
    indices = {"crate": 0, "note": 2, "remaining": 3, "bay": 4, "return": 5}
    position = indices[key]
    item_id, title, policy = items[position]
    policy = new_policy
    items[position] = item_id, title, policy


def apply(flags):
    if flags.review:
        alter("crate", 3)
    if flags.release:
        alter("crate", 0)
    if flags.inspect:
        alter("note", 1)
        alter("bay", 2)
    if flags.clear:
        alter("remaining", 0)
        alter("return", 0)


def chosen(mask):
    return [entry for digit, entry in zip(format(mask, "b")[::-1], items) if int(digit)]


def report(mask):
    selected = chosen(mask)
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
    return status


def main():
    flags = parse()
    apply(flags)
    status = report(flags.mask)
    sys.exit(status)


if __name__ == "__main__":
    main()
