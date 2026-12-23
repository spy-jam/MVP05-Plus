"""Every wording of League News' top-prospect call-up and veteran send-down stories (news05.prospect_up_story,
veteran_down_story) of the sentence tying a move to a teammate's injured-list trip (il_link), and of the new closer, trading block
and injury history stories (closer_story, block_story, block_trade_line, il_history_line), each with a spread of players: ages and none, 5 to 21 seasons (8, 11 and 18 for "an"), a run
or none, hitters and pitchers playing well, badly, barely; last season or none; contracts of one year, more, or
none; clubs whose names end in Sox. Every wording must be reached, and none may read wrong: a/an, "1 games",
double spaces, stray punctuation, a missing number, a sentence without its full stop.
python tests/test_move_wordings.py"""
import itertools
import os
import random
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import news05 as N  # noqa: E402

seen, opts = set(), {}


def make_P(rng):
    def P(tag, *o):
        i = rng.randrange(len(o))
        seen.add((tag, len(o), i))
        opts[(tag, len(o))] = len(o)
        return o[i]
    return P


BAD = [(r"  ", "double space"), (r" [.,;:](?!\d)", "space before punctuation"), (r"[.,;:][.,;:]", "doubled punctuation"),
       (r"\ba (8|11|18)\b|\ba 8|\ba 18\.|\ba 11\.", "a before an 8/11/18"), (r"\ban (?!8|11\b|18\b|[aeiouAEIOU])", "an before a consonant"),
       (r"(?<![\d.])1 (games|innings|saves|seasons|years)\b", "1 with a plural"), (r"None|\{|\}|\(\)", "a missing value"),
       (r"Sox's|s's\b", "a club's possessive"), (r"\bthe The\b|\bThe the\b", "the the"), (r"\$0|\$K", "no money"), (r"\ba \$(8|11|18)\b", "a before an $8/11/18")]


def check(head, body, what):
    out = []
    for pat, why in BAD:
        for t, part in ((head, "head"), (body, "body")):
            if re.search(pat, t):
                out.append(f"{why} in the {part}: {t!r} ({what})")
    if not body.endswith("."):
        out.append(f"body without a full stop: {body!r}")
    if head.endswith(".") or not head[:1].isupper() or not body[:1].isupper():
        out.append(f"head or body starts or ends wrong: {head!r} / {body!r}")
    return out


hit_lines = [dict(ab=150, h=45, hr=9, rbi=30, g=40), dict(ab=90, h=17, hr=1, rbi=6, g=30), dict(ab=4, h=1, g=1),
             dict(ab=300, h=70, hr=2, rbi=1, g=80)]
pit_lines = [dict(outs=191, er=14, w=7, l=1), dict(outs=3, er=0, sv=1), dict(outs=60, er=40, w=0, l=5),
             dict(outs=150, er=45), dict(outs=40, er=5, sv=12, w=1, l=1)]
problems = []
rng = random.Random(5)
for _ in range(60):
    for club, full in (("Royals", "Kansas City Royals"), ("Red Sox", "Boston Red Sox"), ("White Sox", "Chicago White Sox")):
        for n, age, run in itertools.product((5, 8, 11, 18, 21), (None, 30, 38), (None, 2001)):
            pit = rng.random() < .5
            now_line = rng.choice((pit_lines if pit else hit_lines) + [None])
            then_line = rng.choice((pit_lines if pit else hit_lines) + [None])
            now, how = N.form_text(now_line, pit)
            f = dict(club=club, full=full, who="RHP Chris Carpenter" if pit else "SS David Eckstein",
                     last="Carpenter" if pit else "Eckstein", farm="Omaha (AAA)", n=n, run=run, age=age, now=now,
                     how=how, before=N.form_text(then_line, pit, past=True)[0], then=N.form_text(then_line, pit)[0],
                     contract=rng.choice([None, (4_000_000, 1), (2_200_000, 3), (500_000, 2), (13_000_000, 5)]),
                     year=2007, left=rng.choice((1, .4, 0)))
            h, b = N.veteran_down_story(make_P(rng), f)
            problems += check(h, b, f"veteran {f}")
        for what, age, years, frm, earlier in itertools.product(("top prospect", "young star"), (None, 20, 24, 26),
                                                                ([], [2005], [2004, 2005], [2003, 2004, 2005]),
                                                                ("", " from Omaha (AAA)"), (False, True)):
            f = dict(club=club, full=full, who="SS Mark Smallenberg", last="Smallenberg", frm=frm, what=what, age=age,
                     years=years, earlier=earlier)
            h, b = N.prospect_up_story(make_P(rng), f)
            problems += check(h, b, f"prospect {f}")
        for up, gap, length, injury, pit, same in itertools.product((True, False), (0, 1, 3), (15, 60, None),
                                                                     ("a pulled hamstring", "an inflamed left elbow", ""),
                                                                     (True, False), (True, False)):
            line = N.il_link(make_P(rng), dict(up=up, who="2B Mark Grudzielanek", gap=gap, length=length,
                                               injury=injury, pitcher=pit, same=same))
            problems += check("Head", "Body" + line, f"injured-list link up={up} gap={gap} {length} {injury!r}")
            if not line.startswith(" ") or not line.endswith("."):
                problems.append(f"injured-list link reads wrong: {line!r}")
        # a new closer; a player on the trading block; a trade of one who'd been on it; an injury's history
        for where, old, how in itertools.product(("setup", "middle relief", "long relief", "the rotation",
                                                  "the disabled list", "gone", ""), (True, False), ("poor", "")):
            line = N.form_text(rng.choice(pit_lines), True)[0]
            f = dict(club=club, full=full, city="Boston" if "Sox" in club else "Kansas City", who="LHP Jeremy Affeldt",
                     last="Affeldt", old_who="RHP Scott Sullivan" if old else None, old_last="Sullivan" if old else None,
                     where=where, line=rng.choice((line, "")), old_line=N.form_text(rng.choice(pit_lines), True)[0],
                     old_how=how)
            h, b = N.closer_story(make_P(rng), f)
            problems += check(h, b, f"closer {f}")
        for pit, con, age, why in itertools.product((True, False), (None, (4_000_000, 1), (2_200_000, 3)),
                                                    (None, 26, 35), ([], ["playing time"], ["contract"],
                                                                     ["playing time", "contract"])):
            line = N.form_text(rng.choice(pit_lines if pit else hit_lines), pit)[0]
            f = dict(club=club, full=full, who="OF Steve Brassard", last="Brassard", line=line, contract=con,
                     year=2007, age=age, unhappy=why)
            h, b = N.block_story(make_P(rng), f)
            problems += check(h, b, f"block {f}")
        problems += check("Head", "Body" + N.block_trade_line(make_P(rng), dict(club=club, last="Brassard",
                                                                                  since=21700)), "block trade")
        for n, same, injury, ly, on in itertools.product((1, 2, 3, 6), (None, 21700), ("a pulled hamstring", ""),
                                                         (True, False), (True, False)):
            line = N.il_history_line(make_P(rng), dict(n=n, same=same, injury=injury, last_year=ly, on_list=on))
            if line:
                problems += check("Head", "Body." + line, f"injury history n={n} same={same}")
            if line and (not line.startswith(" ") or not line.endswith(".")):
                problems.append(f"injury history reads wrong: {line!r}")
missing = sorted(f"{t[0]}/{n} #{i}" for t, n in opts.items() for i in range(n) if (t[0], n, i) not in seen)
for p in sorted(set(problems))[:40]:
    print("FAIL", p)
print(f"{len(seen)} wordings reached of {sum(opts.values())}" + (f"; never reached: {missing}" if missing else ""))
print("all good" if not problems and not missing else f"{len(set(problems))} problems")
sys.exit(1 if problems or missing else 0)
