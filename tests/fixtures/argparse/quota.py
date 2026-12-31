"""Synthetic four-slot quota adjustment with stateful helper returns."""
import argparse
import sys


slots = [(9, "north", 2), (27, "west", 0), (12, "east", 3), (6, "south", 1)]


def read_options():
    p = argparse.ArgumentParser()
    p.add_argument("slot", type=int, metavar="SLOT", help="slot index")
    p.add_argument("-g", "--grant", action="store_true", help="increase quota")
    p.add_argument("-z", "--zero", action="store_true", help="reset quota")
    p.add_argument("-v", "--verify", action="store_true", help="add verification unit")
    return p.parse_args()


def bump(index, amount):
    ident, label, old = slots[index]
    slots[index] = ident, label, old + amount
    print("adjust")
    print(old)
    return old


def wipe(index):
    ident, label, old = slots[index]
    slots[index] = ident, label, 0


def revise(options):
    if options.grant:
        previous = bump(options.slot, 2)
        print(previous)
        updated = bump(options.slot, 1)
        print(updated)
    if options.zero:
        wipe(options.slot)
    if options.verify:
        previous = bump(options.slot, 1)
        print(previous)


def report(index):
    ident, label, score = slots[index]
    print(label)
    print(ident)
    print(score)
    return score


def main():
    options = read_options()
    revise(options)
    status = report(options.slot)
    sys.exit(status)


if __name__ == "__main__":
    main()
