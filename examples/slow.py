def fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


def total_upto(n):
    total = 0
    for i in range(n):
        total += i * i
    return total


if __name__ == "__main__":
    print(fib(20), total_upto(1000))
