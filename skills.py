#!/usr/bin/env python3
"""skills.py - minimal skill market (list / lint / add / remove). stdlib only.

Distilled from Uber's agent-skill marketplace: one git repo of SKILL.md folders,
a thin installer, a small linter. Install = copy (no symlinks); a hash manifest
per destination keeps us from overwriting or deleting files the user edited.
"""
import argparse, hashlib, json, re, shutil, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent / "skills"
AGENTS = {"claude": Path.home() / ".claude" / "skills", "codex": Path.home() / ".codex" / "skills"}
MANIFEST = ".skillmkt.json"  # {skill: {relpath: sha256}} written next to installed skills
NAME = re.compile(r"[A-Za-z0-9][\w.-]*")


def files(d):
    """{relpath: sha256 | 'dir'} for everything under d; ValueError on any link, d itself included."""
    out = {}
    for p in [d, *sorted(d.rglob("*"))]:
        if p.is_symlink() or p.is_junction():
            raise ValueError(f"refusing link: {p}")
        if p.is_file():
            out[p.relative_to(d).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        elif p != d:
            out[p.relative_to(d).as_posix() + "/"] = "dir"  # empty user dirs must count too
    return out


def lint(name):
    f = REPO / name / "SKILL.md"
    if not f.is_file():
        return [("E", "missing SKILL.md")]
    lines = f.read_text(encoding="utf-8").splitlines()
    ends = [i for i, l in enumerate(lines) if l.strip() == "---"]
    if not lines or lines[0].strip() != "---" or len(ends) < 2:
        return [("E", "missing frontmatter")]
    fm, body = lines[1:ends[1]], lines[ends[1] + 1:]
    res = []
    m = next((re.match(r"name:\s*(.+)", l) for l in fm if l.startswith("name:")), None)
    if not m or m[1].strip("\"' ") != name:
        res.append(("E", "frontmatter name must equal folder name"))
    i = next((i for i, l in enumerate(fm) if l.startswith("description:")), None)
    val = fm[i].split(":", 1)[1].strip() if i is not None else ""
    if not val.strip(">|-") and not (i is not None and i + 1 < len(fm) and fm[i + 1].startswith(" ") and fm[i + 1].strip()):
        res.append(("E", "empty description"))
    if len(body) >= 500:
        res.append(("E", f"body has {len(body)} lines (limit <500)"))
    text = "\n".join(body)
    if not re.search(r"(?m)^\s*\d+[.)]\s", text):
        res.append(("W", "no numbered steps"))
    if not re.search(r"(?i)失敗|錯誤|error|fail", text):
        res.append(("W", "no failure handling"))
    return res


def load(dst):
    p = dst / MANIFEST
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def state(dst, name):
    """absent | clean | <reason it is unsafe to overwrite/remove>"""
    t = dst / name
    if not (t.exists() or t.is_symlink()):
        return "absent"
    rec = load(dst).get(name)
    if rec is None:
        return "not installed by skills.py"
    if t.is_symlink() or t.is_junction():
        return "modified locally"
    try:
        return "clean" if files(t) == rec else "modified locally"
    except ValueError:
        return "contains a link"


def targets(a):
    names = [n for n in a.names or sorted(p.name for p in REPO.iterdir() if p.is_dir()) if NAME.fullmatch(n)]
    if len(names) != len(a.names or names):
        sys.exit("bad skill name")
    if getattr(a, "dest", None) and a.agent == "all":
        sys.exit("--dest needs a single --agent")
    agents = list(AGENTS) if a.agent == "all" else [a.agent]
    return names, [(ag, Path(a.dest) if a.dest else AGENTS[ag]) for ag in agents]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("list", "lint", "add", "remove"):
        s = sub.add_parser(c)
        s.add_argument("names", nargs="*")
        if c in ("add", "remove"):
            s.add_argument("--agent", choices=[*AGENTS, "all"], required=True)
            s.add_argument("--dest", help="override install dir (single agent)")
    a = ap.parse_args()
    if a.cmd == "lint":
        names = a.names or sorted(p.name for p in REPO.iterdir() if p.is_dir())
        bad = 0
        for n in names:
            for lvl, msg in lint(n):
                print(f"{lvl} {n}: {msg}")
                bad += lvl == "E"
        sys.exit(1 if bad else 0)
    if a.cmd == "list":
        for n in sorted(p.name for p in REPO.iterdir() if p.is_dir()):
            print(n, *(f"{ag}={state(d, n)}" for ag, d in AGENTS.items()))
        return
    names, dsts = targets(a)
    if a.cmd == "add":
        for n in names:
            if not (REPO / n).is_dir():
                sys.exit(f"no such skill: {n}")
            if any(lvl == "E" for lvl, _ in lint(n)):
                sys.exit(f"lint errors in {n}; run: skills.py lint {n}")
            try:
                files(REPO / n)  # must run BEFORE copytree, which would follow links
            except ValueError as e:
                sys.exit(str(e))
    conflicts = [(ag, d, n, st) for ag, d in dsts for n in names if (st := state(d, n)) not in ("absent", "clean")]
    for ag, d, n, st in conflicts:
        print(f"CONFLICT {ag}: {d / n} ({st})", file=sys.stderr)
    if conflicts:
        sys.exit(1)
    for ag, d in dsts:
        man = load(d)
        d.mkdir(parents=True, exist_ok=True)
        for n in names:
            t, st = d / n, state(d, n)
            if a.cmd == "remove" and st == "absent":
                print(f"{ag}: {n} not installed")
                continue
            if a.cmd == "add":
                new = Path(tempfile.mkdtemp(prefix=f".{n}.", dir=d))  # unique name: never reuses a user's dir
                try:  # stage first: a failed copy must leave the old install and manifest intact
                    shutil.copytree(REPO / n, new, dirs_exist_ok=True)
                    man[n] = files(new)
                    if st == "clean":
                        shutil.rmtree(t)
                    new.rename(t)
                finally:
                    shutil.rmtree(new, ignore_errors=True)  # no-op once renamed
            else:
                shutil.rmtree(t)
                man.pop(n, None)
            (d / MANIFEST).write_text(json.dumps(man, indent=1), encoding="utf-8")  # per skill, not per run
            print(f"{ag}: {a.cmd} {n} -> {t}")


if __name__ == "__main__":
    main()
