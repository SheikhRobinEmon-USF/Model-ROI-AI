"""Small-sample statistics shared by benchmarks, replay and routing."""

import math


def wilson(successes: int, n: int):
    if not 0 <= successes <= n:
        raise ValueError("Require 0 <= successes <= n")
    if not n:
        return None
    p, z = successes / n, 1.96
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    radius = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [max(0, center - radius), min(1, center + radius)]


def paired_exact(a_only: int, b_only: int):
    if min(a_only, b_only) < 0:
        raise ValueError("Counts cannot be negative")
    n = a_only + b_only
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(a_only, b_only) + 1)) / 2**n)


def percentile(values, p):
    if not values:
        return None
    if not 0 < p <= 1:
        raise ValueError("p must be in (0,1]")
    return sorted(values)[math.ceil(p * len(values)) - 1]
