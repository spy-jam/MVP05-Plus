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


# two saves are of one run when the games both have played ended the same
def result(d, h, a, hr, ar):
    return dict(day=d, home=h, away=a, played=True, hr=hr, ar=ar)


old = dict(games=[result(1, 10, 20, 5, 3), result(2, 10, 20, 1, 0)])
assert N.same_run(old, dict(games=old["games"] + [result(3, 10, 20, 2, 7)]))
assert not N.same_run(old, dict(games=[result(1, 10, 20, 5, 3), result(2, 10, 20, 4, 6)]))
assert N.same_run(old, dict(games=[result(400, 10, 20, 4, 6)]))  # (another season's: nothing to say)
# the clubs' final records when the last backup before the postseason is from July: the pitchers' wins and losses
_row = lambda t, w, l_, y=2008: dict(year=y, team=t, batter=False, stats=dict(w=w, l=l_))
_post = {"history": {1: [_row(0, 30, 10), _row(0, 9, 9, 2007)], 2: [_row(1, 24, 40)], 3: [_row(0, 10, 14)]}}
_july = {"games": [{"played": True}, {"played": False}], "records": {0: (27, 17), 1: (17, 27)}}
_got = N.whole_records(_post, _july)
assert _got["records"] == {0: (40, 24), 1: (24, 40)} and not _got["whole"]
_july["games"][1]["played"] = True
assert N.whole_records(_post, _july)["records"] == {0: (27, 17), 1: (17, 27)}
print("ok")
