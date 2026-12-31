import sys


def square(value):
    return value * value


def score(n):
    return square(n % 8) - n


if __name__ == '__main__':
    print(score(int(sys.argv[1])))
