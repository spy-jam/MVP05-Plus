"""League News through a season: a story writer that fails doesn't stop the paper, and small wording rules hold.
No game files needed: python3 tests/test_news_months.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import articles05 as A
import news05 as N


def broken(x, c):
    raise KeyError("a player with no numbers")


told = A.teller(None)
assert told(broken, {}) == []
assert told(lambda x, c: [1, 2], {}) == [1, 2]
A.STRICT = True
try:
    told(broken, {})
    raise SystemExit("STRICT hid an error")
except KeyError:
    pass
A.STRICT = False
assert N.list_name("strikeouts") == "strikeout" and N.list_name("saves") == "saves"
print("ok")
