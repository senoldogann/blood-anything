import sys


def total_digits(value):
    total = 0
    for digit in range(4):
        total = total + value % 10
        value = value // 10
    return total


if __name__ == '__main__':
    print(total_digits(int(sys.argv[1])))
