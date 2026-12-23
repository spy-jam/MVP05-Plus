"""League News' dates: trades made in a long break belong to this season, last season's leftovers to the last, and an
archive that has one dated a year early is put right. No game files needed: python3 tests/test_news_dates.py"""
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import news05 as N


def at(y, m, d):
    return (datetime.date(y, m, d) - N.DAY0).days + 1


def game(d, played):
    return dict(day=d, played=played)


# a break: the last game May 8, the next one July 7
save = dict(games=[game(at(2008, 5, 7), True), game(at(2008, 5, 8), True), game(at(2008, 7, 7), False),
                   game(at(2008, 9, 8), False)])
assert N.newest_date(save) == at(2008, 7, 7)
# before the first game; after the last one; none at all
assert N.newest_date(dict(games=[game(at(2008, 3, 30), False)])) == at(2008, 3, 30)
assert N.newest_date(dict(games=[game(at(2008, 9, 8), True)])) == at(2008, 9, 9)
assert N.newest_date(dict(games=[])) is None
# a makeup left unplayed behind the newest game doesn't hold the date back
assert N.newest_date(dict(games=[game(at(2008, 5, 1), False), game(at(2008, 5, 8), True)])) == at(2008, 5, 9)
assert [N.list_name(z) for z in ("home runs", "RBIs", "stolen bases", "hits")] == ["home run", "RBI", "stolen base", "hits"]
print("ok")
