import sys


def emit(mask):
    rows = [(7, "first", 0), (13, "same", 1), (22, "same", 1), (15, "", 0)]
    choices = [x[1] for x in zip(format(mask, "b")[::-1], rows) if int(x[0])]
    names = [row[1] for row in choices]
    if names:
        print("Begin")
    for title in names:
        print("  @ %s" % title)
    if names:
        print("")
    return 0


if __name__ == "__main__":
    sys.exit(emit(int(sys.argv[1])))
