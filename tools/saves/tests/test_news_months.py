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
# a pitcher's line reads straight: never "allowing ... and struck out ...", or two "and"s before the decision
class Named:
    name = staticmethod(lambda k: "Russ Ortiz")
    club = staticmethod(lambda t: "Royals")


for sd in range(400):
    for h, r_ in ((None, None), (6, 4)):
        for outs, er in ((19, 4), (15, 5), (27, 2), (22, 1), (14, 7)):
            w = A.pit_words(Named, (1, outs, h, r_ and er, er, 1, 6), str(sd), 2)
            assert not (("allowing" in w or "giving up" in w) and "and struck out" in w), w
            assert "and lasted" not in w, w
assert A.past_note("It's a career year.") == "It was a career year."
assert A.past_note("He's a notch above his norm.") == "He was a notch above his norm."
assert A.apart(["RP", "LRP", "C"]) == ["RP", "C"]
assert N.form_text(dict(outs=61, er=8, sv=1, w=1), True)[0] == "1-0 with a 3.54 ERA and 1 save in 20 1/3 innings"
print("ok")
