"""Plain-English search over this season's real D1 players. Rules only: no AI, and nothing leaves this Mac.

    q = parse("6'5 wing from a smaller conference who shoots 38% from three", players)
    rows, small = search(players, q)

parse() works through the sentence one kind of phrase at a time, most specific first, and blanks out what
it used, so "6-7 rebounds" can't also be read as a height. Words nobody used are kept in q.unused, and the
page shows them, so a search never quietly ignores part of what was asked.

The ranking is plain too: points per game, or the skill that was asked for. The ScoutAgent score never
decides who shows up, because it did not beat points per game in the locked test (docs/REAL_RESULTS.md).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Annotated, Any, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

from scout.live import COMPARED, TRIES
from scout.query_parser import (_CENTER_RE, _DIVISION_RE, _EMPHASIS_PATTERNS, _HEIGHT_RE, _POSITION_PATTERNS, _keyword_heights,
                                inches_to_str)

# A clear gap follows these six in the 2027 ratings: the sixth averages 23 points better than an average team, the seventh 13.
POWER = {"sec", "big-12", "big-ten", "big-east", "acc", "pac-12"}
CONFERENCES = {  # id in the files -> (name, other ways to say it)
    "acc": ("ACC", []), "america-east": ("America East", []), "american": ("American", ["american conference", "aac"]),
    "asun": ("ASUN", ["atlantic sun"]), "atlantic-10": ("Atlantic 10", ["a-10", "a10"]), "big-12": ("Big 12", ["big twelve"]),
    "big-east": ("Big East", []), "big-sky": ("Big Sky", []), "big-south": ("Big South", []), "big-ten": ("Big Ten", ["big 10", "b1g"]),
    "big-west": ("Big West", []), "caa": ("CAA", ["coastal athletic", "colonial athletic"]),
    "cusa": ("Conference USA", ["c-usa", "cusa"]), "horizon": ("Horizon League", ["horizon"]), "ivy": ("Ivy League", ["ivy"]),
    "maac": ("MAAC", ["metro atlantic"]), "mac": ("MAC", ["mid-american"]), "meac": ("MEAC", ["mid-eastern"]),
    "mountain-west": ("Mountain West", []), "mvc": ("Missouri Valley", ["mvc", "the valley"]),
    "nec": ("NEC", ["northeast conference"]), "ovc": ("Ohio Valley", ["ovc"]), "pac-12": ("Pac-12", ["pac 12", "pac12"]),
    "patriot": ("Patriot League", []), "sec": ("SEC", ["southeastern conference"]), "socon": ("SoCon", ["southern conference"]),
    "southland": ("Southland", []), "summit": ("Summit League", ["summit"]), "sun-belt": ("Sun Belt", []), "swac": ("SWAC", ["southwestern athletic"]),
    "wac": ("WAC", ["western athletic"]), "wcc": ("WCC", ["west coast conference"]),
}
STATS = {  # column -> (what to call it, how it can be said)
    "points_pg": ("points", r"points?(?!\s*-?\s*guards?)|pts|ppg"), "rebounds_pg": ("rebounds", r"rebounds?|rebs?|boards?|rpg"),
    "assists_pg": ("assists", r"assists?|asts?|dimes?|apg"), "steals_pg": ("steals", r"steals?|stls?|spg"),
    "blocks_pg": ("blocks", r"blocks?|blks?|bpg"), "turnovers_pg": ("turnovers", r"turnovers?|tos?|topg"),
    "minutes_pg": ("minutes", r"minutes?|mins?|mpg"),
}
PERCENTS = {"three_pct": ("3P%", "three-point tries"), "ft_pct": ("FT%", "free throw"), "fg_pct": ("FG%", "shots")}  # as in "at least 1 free throw"
SKILLS = {  # tag from the shared patterns -> (column to rank by, what to call it)
    "passing": ("assists_pg", "assists"), "shooting": ("three_pct", "3P%"), "scoring": ("points_pg", "points per game"),
    "rebounding": ("rebounds_pg", "rebounds"), "defense": ("steals_blocks", "steals plus blocks"), "rim_protection": ("blocks_pg", "blocks"),
    "efficiency": ("ts_pct", "true shooting"), "ball_security": ("ast_to", "assists per turnover"),
}
COMPARE = {"passing": ["assists_pg"], "shooting": ["three_pct"], "scoring": ["points_pg"], "rebounding": ["rebounds_pg"],
           "defense": ["steals_pg", "blocks_pg"], "rim_protection": ["blocks_pg"], "efficiency": ["ts_pct"], "ball_security": ["ast_to"]}
MORE_SKILLS = [(r"\bscorers\b", "scoring"), (r"\bpassers\b", "passing"), (r"\bdefend\w*", "defense")]  # words the shared patterns miss
YEARS = [(r"fresh(?:man|men)s?|frosh", ["Freshman"]), (r"sophomores?|sophs?", ["Sophomore"]), (r"juniors?", ["Junior"]),
         (r"seniors?", ["Senior"]), (r"under-?class(?:man|men)", ["Freshman", "Sophomore"]), (r"upper-?class(?:man|men)", ["Junior", "Senior"])]
FILLER = set("""a an the who whom whose that which what is are was be has have had and or but with without for from in on at of to by as it its his he him
    they them this these those there i me my we our you your can could should would will does do did not just also so very really some any every all each
    find show give get got need want wants looking look search list see watch like likes good great best better top solid strong nice elite decent real
    player players guy guys kid kids someone somebody anybody prospect prospects people name names team teams school schools college colleges program
    programs conference conferences league basketball hoops ball men mens ncaa season year now currently today who's he's game games per night average
    averages averaging averaged shot shots specialist specialists about around least more less than play plays playing played please lol whos hes level out up number numbers""".split())

_N = r"(?P<n>\d{1,3}(?:\.\d+)?)"
_CMP = (r"(?:(?P<more>at least|no less than|over|above|more than|better than|minimum(?: of)?|>=?)"
        r"|(?P<less>under|below|less than|fewer than|at most|no more than|up to|max(?:imum)?(?: of)?|<=?))?\s*")
_AFTER = r"(?:(?P<more2>\s?\+|\s*(?:plus|or (?:more|better|higher|above))\b)|(?P<less2>\s*or (?:less|fewer|lower|under|below)\b))?"
_VERB = r"(?:\b(?:averag|scor|shoot|hit|mak|grab|get|dish|put|block|pull|hand|steal|play)\w*\s+(?:up\s+|down\s+|in\s+|out\s+|about\s+)?)?"
_GAME = r"(?:\s*(?:a|per|each|every)\s+(?:game|night|contest))?"
_STAT = "(?P<stat>" + "|".join(words for _, words in STATS.values()) + r")\b"
_WHERE = (r"(?P<where>threes?(?:[- ]point(?:ers?)?)?|3s|3p|deep|downtown|(?:beyond )?(?:the )?arc|free[- ]throws?|fts?|(?:the )?(?:foul |free[- ]throw )?(?:line|stripe)"
          r"|(?:the )?(?:field|floor)|field goals?|fg)")
_RANGE_RE = re.compile(rf"{_VERB}(?<![\w'.-])(?P<a>\d{{1,2}}(?:\.\d+)?)\s*(?:-|–|to)\s*(?P<b>\d{{1,2}}(?:\.\d+)?)\s*{_STAT}{_GAME}")
_PERCENT_RE = re.compile(rf"{_VERB}{_CMP}\b{_N}\s*(?:%|percent\b|pct\b){_AFTER}(?:\s*(?:from|on|at|behind|beyond)?\s*(?:the\s+|his\s+)?{_WHERE}\b(?:\s+(?:line|range|land|shoot\w*))?|\s+shooters?\b)?")
_PERCENT_BACK_RE = re.compile(rf"\b{_WHERE}\s*(?:%|percent(?:age)?\b|pct\b)\s*(?:of\s+|is\s+)?{_CMP}{_N}\s*%?{_AFTER}")
_LIMIT_RE = re.compile(rf"{_VERB}{_CMP}(?<![\w'.-]){_N}{_AFTER}\s*{_STAT}{_GAME}")
_SCORES_RE = re.compile(rf"\b(?:averag|scor)\w*\s+{_CMP}\b{_N}(?![\d.]*\s*(?:%|'|-|ft\b|feet|foot)){_AFTER}{_GAME}")
_SEVEN_RE = re.compile(r"\b(?:7|seven)[- ]?foot(?:er)?s?\b(?!\s*\d)")
_FEET = r"([5-7])\s*(?:'|’|ft\.?|feet|foot|-)\s*(1[01]|\d)\b\s*(?:\"|”|''|in(?:ches)?\b)?"
_HEIGHTS_RE = re.compile(rf"\b(?:between\s+|from\s+|(over|above|taller than)\s+|at least\s+)?{_FEET}\s*(?:to|and|but|or|through|-|–)\s*"
                         rf"(?:(under|below|shorter than)\s+|(?:at most|up to)\s+)?{_FEET}")  # 6'2 to 6'6, over 6'2 but under 6'6
_SMALLER = (r"\b(?:small(?:er)?|minor|lesser|lower)[- ](?:conferences?|leagues?|schools?|programs?|colleges?)\b|\bmid[- ]?majors?\b"
            r"|\bnon[- ]?power(?:[- ]conferences?)?\b|\boutside (?:of )?(?:the )?(?:big|power|major) conferences?\b")
_LOW = r"\blow[- ]?majors?\b|\b(?:weak(?:er|est)?|smallest)[- ](?:conferences?|leagues?)\b"
_BIG = (r"\bhigh[- ]?majors?\b|\bpower[- ]?(?:conferences?|five|six|four|[456])\b(?:\s+(?:conferences?|schools?|teams?))?"
        r"|\b(?:big|bigger|major|top)[- ](?:conferences?|schools?|programs?)\b")
_LATELY = (r"\b(?:lately|recently|of late|trending(?: up(?:ward)?)?|heating up|hot streak|on a (?:run|roll|tear)|improving|hot|right now"
           r"|(?:in |over )?(?:the |his |their )?(?:last|past) (?:few|five|5|couple(?: of)?) (?:games?|weeks?))\b")


def fold(text: str) -> str:
    """Lower case, without accents or punctuation, for comparing names."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9 ]", "", plain.lower().replace("-", " ")).split())


@dataclass
class Query:
    """What a search asks for. Empty means anything goes."""

    text: str = ""
    positions: list[str] = field(default_factory=list)
    height_min: int | None = None
    height_max: int | None = None
    years: list[str] = field(default_factory=list)
    conferences: list[str] = field(default_factory=list)
    level: str | None = None  # smaller | low | power
    team: str | None = None   # weaker | stronger
    school: str | None = None
    name: str | None = None
    limits: list[tuple[str, str, float]] = field(default_factory=list)  # (column, op, value), percentages as 38.0
    skills: list[str] = field(default_factory=list)
    role: str | None = None   # starter | bench
    lately: bool = False
    lower_divisions: list[str] = field(default_factory=list)
    unused: list[str] = field(default_factory=list)

    def understood(self) -> bool:
        return any(v for k, v in vars(self).items() if k not in ("text", "unused", "lower_divisions"))

    def order(self) -> tuple[str, str]:
        """(column to rank by, what to call it)."""
        if self.lately:
            return "trend", "points in his last 5 games against his earlier ones"
        if len(self.skills) == 1:
            return SKILLS[self.skills[0]]
        if self.skills:
            return "skills", " and ".join(SKILLS[s][1] for s in self.skills) + ", averaged as percentiles"
        return "points_pg", "points per game"

    def tries(self) -> list[str]:
        """Percentages this search filters or ranks by. Each needs a minimum number of tries to mean anything."""
        used = [c for c, _, _ in self.limits] + [c for s in self.skills for c in COMPARE[s]]
        return [c for c in PERCENTS if c in used]

    def chips(self) -> list[str]:
        """Short labels for everything the search is using."""
        out = [f'Named "{self.name}"'] if self.name else []
        out += [self.school] if self.school else []
        out += ["Position: " + ", ".join(self.positions)] if self.positions else []
        if self.height_min and self.height_max:
            out.append(f"Height {inches_to_str(self.height_min)} to {inches_to_str(self.height_max)}")
        elif self.height_min or self.height_max:
            out.append(f"{inches_to_str(self.height_min)} or taller" if self.height_min else f"{inches_to_str(self.height_max)} or shorter")
        out += [", ".join(self.years)] if self.years else []
        out += [", ".join(CONFERENCES[c][0] for c in self.conferences)] if self.conferences else []
        out += [{"smaller": "Outside the six power conferences", "low": "Weaker half of conferences", "power": "Six power conferences"}[self.level]] if self.level else []
        out += [f"{self.team.capitalize()} half of D1 teams"] if self.team else []
        out += [{"starter": "Starts at least half his games", "bench": "Mostly off the bench"}[self.role]] if self.role else []
        for i, (column, op, value) in enumerate(self.limits):
            label = PERCENTS[column][0] if column in PERCENTS else STATS[column][0].capitalize()
            number = f"{value:g}%" if column in PERCENTS else f"{value:g}"
            if op == ">=" and self.limits[i + 1:i + 2] and self.limits[i + 1][:2] == (column, "<="):
                out.append(f"{label}: {number} to {self.limits[i + 1][2]:g}")
                continue
            if op == "<=" and i and self.limits[i - 1][:2] == (column, ">="):
                continue
            out.append({">=": f"{label}: {number} or more", ">": f"{label}: over {number}",
                        "<=": f"{label}: {number} or less", "<": f"{label}: under {number}"}[op])
        out += [f"At least {TRIES[c][1]} {PERCENTS[c][1]} a game" for c in self.tries()]
        return out


PEOPLE = {"PG": "point guards", "SG": "shooting guards", "SF": "small forwards", "PF": "power forwards", "C": "centers",
          "PG SG": "guards", "SG SF": "wings", "SF PF": "forwards", "PF C": "bigs", "PG SG SF": "guards and wings", "SG SF PF": "wings and forwards", "SF PF C": "forwards and bigs"}
CAN = {"passing": "pass", "shooting": "shoot", "scoring": "score", "rebounding": "rebound", "defense": "defend",
       "rim_protection": "protect the rim", "efficiency": "score efficiently", "ball_security": "take care of the ball"}
FROM = {"three_pct": "from three", "ft_pct": "from the line", "fg_pct": "from the field"}


def _and(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def _amounts(q: Query, percent: bool) -> list[str]:
    """"15+ points", "under 3 turnovers", "38%+ from three", in the order they were asked for."""
    out, limits = [], [x for x in q.limits if (x[0] in PERCENTS) == percent]
    for i, (column, op, value) in enumerate(limits):
        n, what = f"{value:g}" + "%" * percent, FROM[column] if percent else STATS[column][0]
        if op == "<=" and i and limits[i - 1][:2] == (column, ">="):
            out[-1] = f"{limits[i - 1][2]:g} to {n} {what}"
        else:
            out.append({">=": f"{n}+ {what}", ">": f"over {n} {what}", "<=": f"at most {n} {what}", "<": f"under {n} {what}"}[op])
    return out


def headline(q: Query) -> str:
    """What the search asked for, as the heading over its results: "Freshman wings who can shoot"."""
    if q.name:
        return f"Players named “{q.name}”"
    people = PEOPLE.get(" ".join(q.positions)) or _and([PEOPLE[p] for p in q.positions])
    years = [y.lower() for y in q.years]
    if years and not people and not q.role:
        years = [{"freshman": "freshmen"}.get(y, y + "s") for y in years]
    elif not people:
        people = "players"
    leagues = [("" if c in ("america-east", "cusa") else "the ") + CONFERENCES[c][0] for c in q.conferences]
    skills = [s for s in q.skills if s != "scoring" or "efficiency" not in q.skills]
    low, high = (inches_to_str(h) if h else "" for h in (q.height_min, q.height_max))
    counts, shares = _amounts(q, False), _amounts(q, True)
    parts = [{"starter": "starting", "bench": "bench"}.get(q.role or ""), _and(years) if years else "", people,
             f"{low} to {high}" if low and high else f"{low} or taller" if low else f"{high} or shorter" if high else "",
             f"at {q.school}" if q.school else "", f"in {_and(leagues)}" if leagues else "",
             {"smaller": "from smaller conferences", "low": "from the weakest conferences", "power": "from the power conferences"}.get(q.level or ""),
             f"on {q.team} teams" if q.team else "", f"who can {_and([CAN[s] for s in skills])}" if skills else "",
             f"with {_and(counts)}" if counts else "", f"shooting {_and(shares)}" if shares else "", "heating up lately" if q.lately else ""]
    text = " ".join(p for p in parts if p)
    if text == "players":
        return "All players"
    return text[0].upper() + text[1:]


# ---------------------------------------------------------------------- the filters
AT_MOST = {"turnovers_pg"}  # the box for this one is a most, the others are a least
Boxes = Literal["points_pg", "rebounds_pg", "assists_pg", "steals_pg", "blocks_pg", "turnovers_pg", "minutes_pg", "three_pct", "ft_pct", "fg_pct"]
Inches = Annotated[int, Field(ge=60, le=90)]


class Picked(BaseModel):
    """Filters someone clicked. Only the ones that were sent count, and each replaces what the words said."""
    model_config = ConfigDict(extra="forbid")
    positions: list[Literal["PG", "SG", "SF", "PF", "C"]] = []
    years: list[Literal["Freshman", "Sophomore", "Junior", "Senior"]] = []
    skills: list[Literal["passing", "shooting", "scoring", "rebounding", "defense", "rim_protection", "efficiency", "ball_security"]] = []
    height_min: Inches | None = None
    height_max: Inches | None = None
    where: str = ""  # smaller, low, power or a conference
    team: Literal["weaker", "stronger"] | None = None
    role: Literal["starter", "bench"] | None = None
    lately: Literal["yes"] | None = None
    stats: dict[Boxes, Annotated[float, Field(ge=0, le=100)] | None] = {}

    @field_validator("where")
    @classmethod
    def _known(cls, v: str) -> str:
        if v and v not in CONFERENCES and v not in ("smaller", "low", "power"):
            raise ValueError("unknown conference")
        return v


def _boxed(limit: tuple[str, str, float]) -> bool:
    """Does a filter box show this limit? "Under 10 points" has none, so it stays in words."""
    return limit[1][0] == ("<" if limit[0] in AT_MOST else ">")


def pick(q: Query, picked: Picked) -> Query:
    """The search with the clicked filters in place of what the words said."""
    sent = {k: getattr(picked, k) for k in picked.model_fields_set}
    if "where" in sent:
        where = sent.pop("where")
        q = replace(q, level=where if where in ("smaller", "low", "power") else None, conferences=[where] if where in CONFERENCES else [])
    if "stats" in sent:
        stats = sent.pop("stats")
        kept = [x for x in q.limits if x[0] not in stats or not _boxed(x)]
        q = replace(q, limits=kept + [(c, "<=" if c in AT_MOST else ">=", v) for c, v in stats.items() if v is not None])
    if "lately" in sent:
        sent["lately"] = bool(sent["lately"])
    return replace(q, **sent)


def in_use(q: Query) -> dict[str, Any]:
    """What each filter is set to, for the page."""
    wheres = [w for w in (q.level, *q.conferences) if w]
    names = [CONFERENCES[w][0] if w in CONFERENCES else {"smaller": "Smaller conferences", "low": "Weakest half", "power": "Power conferences"}[w] for w in wheres]
    return {"positions": q.positions, "years": q.years, "skills": q.skills, "height_min": q.height_min, "height_max": q.height_max,
            "where": "" if not wheres else wheres[0] if len(wheres) == 1 else "several", "where_text": _and(names) if names else "",
            "team": q.team, "role": q.role, "lately": "yes" if q.lately else None,
            # stats are compared at one decimal, so "over 10" is exactly 10.1 or more
            "stats": {c: round(v + {">": 0.1, "<": -0.1}.get(op, 0), 1) for c, op, v in q.limits if _boxed((c, op, v))}}


def in_words(q: Query) -> list[str]:
    """What the search is using that no filter shows."""
    rest = replace(q, positions=[], height_min=None, height_max=None, years=[], conferences=[], level=None, team=None, role=None, skills=[],
                   limits=[x for x in q.limits if not _boxed(x)]).chips()
    return list(dict.fromkeys(rest + [f"At least {TRIES[c][1]} {PERCENTS[c][1]} a game" for c in q.tries()]))


def _op(m: re.Match, column: str) -> str:
    """">=" unless he said otherwise. A bare number of turnovers is a maximum."""
    g = m.groupdict()
    if g.get("less"):
        return "<=" if re.match(r"at most|no more|up to|max|<=", g["less"]) else "<"
    if g.get("less2"):
        return "<="
    if g.get("more"):
        return ">=" if re.match(r"at least|no less|min|>=", g["more"]) else ">"
    return "<=" if column == "turnovers_pg" and not g.get("more2") else ">="


def _percent_column(where: str | None) -> str:
    if where and re.match(r"three|3|deep|downtown|(?:beyond )?(?:the )?arc", where):
        return "three_pct"
    return "ft_pct" if where and re.search(r"free|ft|foul|line|stripe", where) else "fg_pct"


class _Reader:
    """The sentence, with used phrases blanked out by spaces so positions never shift."""

    def __init__(self, text: str) -> None:
        text = text.replace("’", "'").replace("‘", "'").replace("”", '"').replace("“", '"')
        self.original = re.sub(r"\b(?:3|three)[- ]?(?:pt|point|pointers?)\b(?!\s*(?:a|per)\s)", "three", text, flags=re.I)
        self.left = self.original.lower()

    def take(self, pattern: str | re.Pattern) -> list[re.Match]:
        """Every match, blanked out of what is left."""
        found = list(re.finditer(pattern, self.left))
        for m in found:
            self.left = self.left[:m.start()] + " " * (m.end() - m.start()) + self.left[m.end():]
        return found

    def unused(self) -> list[str]:
        """Whole words no phrase touched, minus filler."""
        words = [m for m in re.finditer(r"[^\s,;:!?()\"]+", self.original) if self.left[m.start():m.end()] == m[0].lower()]
        return [w for w in (m[0].strip(".'&/+-") for m in words) if w and w.lower() not in FILLER]


def _phrase(words: str) -> str:
    return rf"(?<!\w){re.escape(words)}(?!\w)"


def parse(text: str, players: pd.DataFrame) -> Query:
    """Turn a sentence into a Query. `players` supplies the schools and names it can mention."""
    q, names = Query(text=text.strip()), players["name"].map(fold)
    whole = fold(q.text)
    if " " in whole and names.str.contains(rf"\b{re.escape(whole)}\b").any():
        q.name = q.text
        return q
    r = _Reader(q.text)

    between = r.take(_HEIGHTS_RE)  # first, or the "2 to" in "6 ft 2 to 6 ft 6" reads as two turnovers
    for m in r.take(_RANGE_RE):
        column = next(c for c, (_, words) in STATS.items() if re.fullmatch(words, m["stat"]))
        q.limits += [(column, ">=", float(m["a"])), (column, "<=", float(m["b"]))]
    for pattern in (_PERCENT_BACK_RE, _PERCENT_RE):
        for m in r.take(pattern):
            column = _percent_column(m["where"])
            q.limits.append((column, _op(m, column), float(m["n"])))
    for m in r.take(_LIMIT_RE):
        column = next(c for c, (_, words) in STATS.items() if re.fullmatch(words, m["stat"]))
        q.limits.append((column, _op(m, column), float(m["n"])))
    for m in r.take(_SCORES_RE):
        q.limits.append(("points_pg", _op(m, "points_pg"), float(m["n"])))
    r.take(r"\btop\s+\d+\b")

    if between:
        over, ft, inch, under, ft2, inch2 = between[0].groups()
        low, high = sorted((12 * int(ft) + int(inch), 12 * int(ft2) + int(inch2)))
        q.height_min, q.height_max = low + bool(over), high - bool(under)
    elif r.take(_SEVEN_RE):
        q.height_min = 84
    else:
        q.height_min, q.height_max = _keyword_heights(r.left)
        if q.height_min and q.height_max and q.height_min > q.height_max:
            q.height_min = q.height_max = None
        r.take(_HEIGHT_RE)

    for words, years in YEARS:
        q.years += years if r.take(rf"\b(?:{words})\b") else []
    q.years = list(dict.fromkeys(q.years))
    q.lately = bool(r.take(_LATELY))
    q.role = "starter" if r.take(r"\bstart(?:er|ers|s|ing)\b") else "bench" if r.take(r"\b(?:off the )?bench\b|\breserves?\b|\bsixth m[ae]n\b") else None
    q.team = "weaker" if r.take(r"\b(?:weak(?:er)?|bad|losing) teams?\b") else "stronger" if r.take(r"\b(?:strong(?:er)?|good|winning) teams?\b") else None

    for level, pattern in (("low", _LOW), ("smaller", _SMALLER), ("power", _BIG)):
        if r.take(pattern) and not q.level:
            q.level = level
    said = [(words, c) for c, (label, more) in CONFERENCES.items() for words in {label.lower(), *more}
            if c != "american" or words != "american"]  # on its own, American is the school
    for words, c in sorted(said, key=lambda x: -len(x[0])):
        if r.take(_phrase(words)) and c not in q.conferences:
            q.conferences.append(c)
    for place in sorted(players["place"].dropna().unique(), key=len, reverse=True):
        if r.take(_phrase(place.lower())):
            q.school = place
            break

    for m in r.take(_DIVISION_RE):
        n = "NAIA" if m["naia"] else "D" + {"i": "1", "ii": "2", "iii": "3"}.get(m["n"], m["n"])
        q.lower_divisions += [n] if n != "D1" and n not in q.lower_divisions else []
    for pattern, positions in _POSITION_PATTERNS:
        q.positions += positions if r.take(pattern) else []
    centers = _CENTER_RE.search("".join(o if low != " " else " " for o, low in zip(r.original, r.left)))
    if centers:
        q.positions.append("C")
        r.left = r.left[:centers.start()] + " " * (centers.end() - centers.start()) + r.left[centers.end():]
    q.positions = [p for p in ("PG", "SG", "SF", "PF", "C") if p in q.positions]
    q.skills = list(dict.fromkeys(tag for pattern, tag in [*MORE_SKILLS, *_EMPHASIS_PATTERNS] if r.take(pattern)))

    # A name inside a longer sentence needs a first and last name in a row. One word could be anything.
    q.unused = r.unused()
    pairs = [" ".join(q.unused[i:i + 2]) for i in range(len(q.unused) - 1)]
    named = next((p for p in pairs if f"{p.lower()}" in r.original.lower() and (names == fold(p)).any()), None)
    if named:
        q.name, q.unused = named, [w for w in q.unused if w not in named.split()]
    elif not q.understood() and q.unused:
        words = fold(" ".join(q.unused))
        if words and names.str.contains(rf"\b{re.escape(words)}\b").any():
            q.name, q.unused = " ".join(q.unused), []
    return q


def search(players: pd.DataFrame, q: Query, small: bool = False) -> tuple[pd.DataFrame, int]:
    """(matching players in order, how many more matched but have under 200 minutes).

    Limits compare the rounded numbers the page shows, so a player listed at 15.0 is a match for "15 points".
    A search by name always includes small samples.
    """
    t = players
    keep = pd.Series(True, index=t.index)
    if q.name:
        keep &= t["name"].map(fold).str.contains(rf"\b{re.escape(fold(q.name))}\b")
    if q.school:
        keep &= t["place"] == q.school
    if q.positions:
        keep &= t["position"].isin(q.positions)
    if q.height_min:
        keep &= t["height_in"] >= q.height_min
    if q.height_max:
        keep &= t["height_in"] <= q.height_max
    if q.years:
        keep &= t["year"].isin(q.years)
    if q.conferences:
        keep &= t["conference"].isin(q.conferences)
    if q.level:
        keep &= {"power": t["conference"].isin(POWER), "smaller": ~t["conference"].isin(POWER), "low": t["conference_strength"] <= 0.5}[q.level]
    if q.team:
        keep &= t["team_pct"] <= 50 if q.team == "weaker" else t["team_pct"] > 50
    if q.role:
        starter = t["starts"] >= t["games"] / 2
        keep &= starter if q.role == "starter" else ~starter
    for column, op, value in q.limits:
        shown = (t[column] * (100 if column in PERCENTS else 1)).astype(float).round(1)
        keep &= {">=": shown >= value, ">": shown > value, "<=": shown <= value, "<": shown < value}[op]
    for column in q.tries():
        tries, least = TRIES[column]
        keep &= t[tries] >= least
    column, _ = q.order()
    if q.lately:
        keep &= t["trend"] > 0
    t = t[keep]
    if not (small or q.name):
        hidden = int((t["sample"] == "small").sum())
        t = t[t["sample"] == "full"]
    else:
        hidden = 0
    if column == "steals_blocks":
        t = t.assign(steals_blocks=t["steals_pg"] + t["blocks_pg"])
    elif column == "skills":
        t = t.assign(skills=t[[f"pct_{c}" for s in q.skills for c in COMPARE[s]]].mean(axis=1))
    return t.sort_values([column, "minutes", "player_id"], ascending=[False, False, True], na_position="last"), hidden


assert set(c for cols in COMPARE.values() for c in cols) <= set(COMPARED)
