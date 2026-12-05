from .atcoder import AtCoder
from .codeforces import Codeforces
from .cses import CSES
from .dmoj import DMOJ
from .hackerrank import HackerRank
from .leetcode import LeetCode

ADAPTERS = {
    "atcoder": AtCoder,
    "codeforces": Codeforces,
    "cses": CSES,
    "dmoj": DMOJ,
    "hackerrank": HackerRank,
    "leetcode": LeetCode,
    "vnoj": DMOJ,
}
