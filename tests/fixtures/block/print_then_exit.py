import sys


def result(n):
    return n % 7


if __name__ == '__main__':
    print(result(int(sys.argv[1])))
    sys.exit(7)
