from .aizu import Aizu
from .atcoder import AtCoder
from .codechef import CodeChef
from .codeforces import Codeforces
from .cses import CSES
from .dmoj import DMOJ, DMOJFamily
from .hackerrank import HackerRank
from .kattis import Kattis
from .kilonova import Kilonova
from .leetcode import LeetCode
from .library_checker import LibraryChecker
from .spoj import SPOJ
from .timus import Timus
from .yukicoder import Yukicoder

ADAPTERS = {
    "aizu": Aizu,
    "atcoder": AtCoder,
    "codechef": CodeChef,
    "codeforces": Codeforces,
    "cses": CSES,
    "dmoj": DMOJ,
    "hackerrank": HackerRank,
    "kattis": Kattis,
    "kilonova": Kilonova,
    "leetcode": LeetCode,
    "library-checker": LibraryChecker,
    "spoj": SPOJ,
    "timus": Timus,
    "vnoj": DMOJFamily,
    "yukicoder": Yukicoder,
}
