def sum_squares(xs):
    total = 0
    for x in xs:
        total += x * x
    return total


def count_even(xs: list[int]) -> int:
    n = 0
    i = 0
    while i < len(xs):
        if xs[i] % 2 == 0:
            n += 1
        i += 1
    return n


def evens(n):
    out = []
    for i in range(0, n, 2):
        out.append(i)
    return out


if __name__ == "__main__":
    print(sum_squares([1, 2, 3, 4]), count_even([1, 2, 3, 4]), evens(10))
