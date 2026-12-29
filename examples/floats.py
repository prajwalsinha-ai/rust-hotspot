def clamp(x: float, lo: float, hi: float) -> float:
    if x < lo:
        return lo
    elif x > hi:
        return hi
    return x


def average(xs: list[float]) -> float:
    if len(xs) == 0:
        return 0.0
    return sum(xs) / len(xs)


if __name__ == "__main__":
    print(clamp(12.5, 0.0, 10.0), average([1.0, 2.0, 3.0]))
