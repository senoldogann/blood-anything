import sys


def outcome(mask):
    if (mask // 2) % 2 == 1:
        return 3
    if (mask // 8) % 2 == 1:
        return 7
    return 0


if __name__ == '__main__':
    sys.exit(outcome(int(sys.argv[1])))
