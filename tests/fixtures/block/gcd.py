import sys


def common(a, b):
    while b > 0:
        a, b = b, a % b
    return a


if __name__ == '__main__':
    print(common(int(sys.argv[1]), int(sys.argv[2])))
