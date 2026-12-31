import sys

if len(sys.argv) != 2:
    print("expected quantity", file=sys.stderr)
    sys.exit(64)
if not sys.argv[1].isdigit() or len(sys.argv[1]) > 4:
    print("invalid quantity", file=sys.stderr)
    sys.exit(65)

quantity = int(sys.argv[1])
if quantity < 10:
    print(quantity * 3)
else:
    print(quantity * 2 + 5)
