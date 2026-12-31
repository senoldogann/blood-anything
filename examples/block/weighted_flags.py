import sys


def score(mask):
    if mask % 2 == 1:
        total = 9
    else:
        total = 2
    if (mask // 4) % 2 == 1:
        total = total + 13
    if (mask // 16) % 2 == 1:
        total = total * 2
    return total - 3


if __name__ == '__main__':
    print(score(int(sys.argv[1])))
