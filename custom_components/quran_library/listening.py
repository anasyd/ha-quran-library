"""Home Assistant listening profiles and chapter resolution."""

import asyncio
import re
import time
import unicodedata


def key(value):
    return "".join(
        c for c in unicodedata.normalize("NFKD", value.casefold()) if c.isalnum()
    )


def chapter_key(value):
    value = re.sub(r"^(?:surah|sura|surat)\s+", "", value.strip(), flags=re.I)
    clean = key(value)
    return {"yaseen": "yasin", "yasein": "yasin", "yaasin": "yasin"}.get(clean, clean)


def similarity(a, b):
    """Normalized edit distance including adjacent transpositions."""
    if not a or not b:
        return 0
    previous = list(range(len(b) + 1))
    older = previous
    for i, left in enumerate(a, 1):
        row = [i]
        for j, right in enumerate(b, 1):
            cost = min(
                previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (left != right)
            )
            if i > 1 and j > 1 and left == b[j - 2] and right == a[i - 2]:
                cost = min(cost, older[j - 2] + 1)
            row.append(cost)
        older, previous = previous, row
    return 1 - previous[-1] / max(len(a), len(b))


def sound(text):
    text = (
        text.replace("ee", "i").replace("oo", "u").replace("q", "k").replace("ou", "u")
    )
    return re.sub(r"(.)\1+", r"\1", text.rstrip("h"))


def chapter_score(query, chapter):
    latin = chapter_key(chapter["name"])
    forms = {latin, latin.removeprefix("al"), key(chapter["arabic"])}
    return max(
        (
            max(similarity(query, f), 0.96 * similarity(sound(query), sound(f)))
            for f in forms
            if len(f) >= 4
        ),
        default=0,
    )


class ReciterRequired(ValueError):
    """The chapter is known, but the recording needs clarification."""


class ReciterPrompt(str):
    needs_reciter = True


def reciter_key(name):
    # Normalize common Latin transliterations while retaining consonants.
    value = key(name).removeprefix("al")
    return re.sub(r"(.)\1+", r"\1", value.replace("ou", "u").replace("ai", "a").replace("ay", "a").replace("ei", "a").replace("y", "i"))


def reciter_ids(records, artist):
    exact, variants = set(), set()
    query = key(artist)
    for record in records:
        person = record["code"].split("/")[0]
        if person in exact:
            continue
        fields = (record["name"], record["arabic"], person)
        names = {piece for field in fields for piece in (field, *re.findall(r"[^\W_]+", field))}
        if query and any(query == key(n) for n in names):
            exact.add(person)
        elif len(query) >= 4 and any(query in key(n) or reciter_key(artist) == reciter_key(n) for n in names):
            variants.add(person)
    return exact or variants


def pick(data, profile, title, artist=None, *, explicit=True):
    query = chapter_key(title)
    chapters = [
        s
        for s in data["chapters"]
        if query
        and query
        in (
            chapter_key(s["name"]),
            key(s["arabic"]),
            str(s["n"]),
            f"{s['n']:03}",
            key("al " + s["name"]),
        )
    ]
    if not chapters:
        chapters = [
            s for s in data["chapters"] if key(s["name"]).removeprefix("al") == query
        ]
    if not chapters and explicit and 4 <= len(query) <= 40 and query.isalpha():
        ranked = sorted(
            ((chapter_score(query, chapter), chapter) for chapter in data["chapters"]),
            key=lambda pair: pair[0],
            reverse=True,
        )
        if ranked and ranked[0][0] >= 0.75:
            if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.09:
                raise ValueError(
                    f"Did you mean {ranked[0][1]['name']} or {ranked[1][1]['name']}? Please repeat the request with the chapter number."
                )
            chapters = [ranked[0][1]]
    if len(chapters) != 1:
        return None
    s = chapters[0]
    recs = data["recordings"]
    favs = profile["favourites"]
    history = [h["code"] for h in profile["history"]]
    if artist:
        ids = reciter_ids(recs, artist)
        if len(ids) != 1:
            raise ReciterRequired("Please give the full name of the reciter.")
        person = ids.pop()
        prefs = history + favs
    elif favs:
        choice = next(
            (f for h in history for f in favs if h.split("/")[0] == f.split("/")[0]),
            None,
        )
        if len(favs) > 1 and not choice:
            raise ReciterRequired(
                "Which favourite reciter should I use? Please say the surah and reciter together."
            )
        choice = choice or favs[0]
        person = choice.split("/")[0]
        prefs = [choice] + history
    elif history:
        person = history[0].split("/")[0]
        prefs = history
    else:
        return None
    options = {
        r["code"]: r
        for r in recs
        if r["code"].split("/")[0] == person and s["n"] in r["numbers"]
    }
    if not options:
        raise ReciterRequired(
            "That reciter doesn't have this surah available. Please choose another reciter."
        )
    return next(
        (options[c] for c in prefs if c in options), next(iter(options.values()))
    ), s


class Listening:
    def __init__(self, store, profiles):
        self.store = store
        self.profiles = profiles or {}
        self.lock = asyncio.Lock()

    def get(self, user):
        return self.profiles.get(user, {"favourites": [], "history": []})

    async def update(self, user, action, code="", number=0):
        async with self.lock:
            old = self.get(user)
            new = dict(old)
            if action == "clear":
                new["history"] = []
            elif action == "played":
                new["history"] = [
                    {"code": code, "n": number, "at": int(time.time())}
                ] + old["history"][:99]
            elif action in ("favourite", "unfavourite"):
                new["favourites"] = [
                    f
                    for f in old["favourites"]
                    if f.split("/")[0] != code.split("/")[0]
                ]
                if action == "favourite":
                    new["favourites"].append(code)
            updated = {**self.profiles, user: new}
            await self.store.async_save(updated)
            self.profiles = updated
            return new
