from .aizu import Aizu
from .atcoder import AtCoder
from .codeforces import Codeforces
from .cses import CSES
from .dmoj import DMOJ
from .hackerrank import HackerRank
from .leetcode import LeetCode
from .library_checker import LibraryChecker
from .yukicoder import Yukicoder

ADAPTERS = {
    "aizu": Aizu,
    "atcoder": AtCoder,
    "codeforces": Codeforces,
    "cses": CSES,
    "dmoj": DMOJ,
    "hackerrank": HackerRank,
    "leetcode": LeetCode,
    "library-checker": LibraryChecker,
    "vnoj": DMOJ,
    "yukicoder": Yukicoder,
}
