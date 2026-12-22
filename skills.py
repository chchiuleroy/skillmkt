#!/usr/bin/env python3
"""skills.py - minimal skill market (list / lint / add / remove / report). stdlib only.

Distilled from Uber's agent-skill marketplace: one git repo of SKILL.md folders,
a thin installer, a small linter. Install = copy (no symlinks); a hash manifest
per destination keeps us from overwriting or deleting files the user edited.
"""
import argparse, hashlib, html, json, os, re, shutil, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent / "skills"
AGENTS = {"claude": Path.home() / ".claude" / "skills", "codex": Path.home() / ".codex" / "skills"}
MANIFEST = ".skillmkt.json"  # {skill: {relpath: sha256}} written next to installed skills
NAME = re.compile(r"[A-Za-z0-9][\w.-]*")

LANG = "en"  # set from --lang / $SKILLMKT_LANG; logic always uses the English keys, only display is translated
ZH = {  # English text is the key, so adding a language never touches the logic
    "clean": "未修改", "absent": "未安裝", "modified locally": "本機已修改", "contains a link": "含連結",
    "not installed by skills.py": "非本工具安裝", "unreadable manifest": "manifest 無法讀取",
    "missing SKILL.md": "缺少 SKILL.md", "missing frontmatter": "缺少 frontmatter",
    "frontmatter name must equal folder name": "frontmatter 的 name 必須與資料夾名稱相同",
    "empty description": "description 是空的", "body has {n} lines (limit <500)": "內文有 {n} 行（上限 <500 行）",
    "no numbered steps": "沒有編號步驟", "no failure handling": "沒有失敗處理說明",
    "add": "安裝", "remove": "移除", "CONFLICT": "衝突", "{ag}: {n} not installed": "{ag}：{n} 尚未安裝",
    "wrote {out}": "已寫入 {out}", "refusing link: {p}": "拒絕連結：{p}", "bad skill name": "skill 名稱不合法",
    "--dest needs a single --agent": "--dest 必須搭配單一 --agent", "no such skill: {n}": "找不到 skill：{n}",
    "lint errors in {n}; run: skills.py lint {n}": "{n} 有 lint 錯誤；請執行：skills.py lint {n}",
    "OK": "通過", "unreadable ({kind})": "無法讀取（{kind}）", "skill": "Skill", "lint": "Lint 檢查",
    "{n} skill{s} in {repo}. clean = installed by skills.py and unmodified.":
        "共 {n} 個 skill（來源：{repo}）。「未修改」＝由 skills.py 安裝且未被改動。",
}


def tr(s, /, **kw):  # positional-only so a placeholder may be named {s}
    return (ZH.get(s, s) if LANG == "zh-TW" else s).format(**kw)


def files(d):
    """{relpath: sha256 | 'dir'} for everything under d; ValueError on any link, d itself included."""
    out = {}
    for p in [d, *sorted(d.rglob("*"))]:
        if p.is_symlink() or p.is_junction():
            raise ValueError(tr("refusing link: {p}", p=p))
        if p.is_file():
            out[p.relative_to(d).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        elif p != d:
            out[p.relative_to(d).as_posix() + "/"] = "dir"  # empty user dirs must count too
    return out


def lint(name):
    f = REPO / name / "SKILL.md"
    if not f.is_file():
        return [("E", tr("missing SKILL.md"))]
    lines = f.read_text(encoding="utf-8").splitlines()
    ends = [i for i, l in enumerate(lines) if l.strip() == "---"]
    if not lines or lines[0].strip() != "---" or len(ends) < 2:
        return [("E", tr("missing frontmatter"))]
    fm, body = lines[1:ends[1]], lines[ends[1] + 1:]
    res = []
    m = next((re.match(r"name:\s*(.+)", l) for l in fm if l.startswith("name:")), None)
    if not m or m[1].strip("\"' ") != name:
        res.append(("E", tr("frontmatter name must equal folder name")))
    i = next((i for i, l in enumerate(fm) if l.startswith("description:")), None)
    val = fm[i].split(":", 1)[1].strip() if i is not None else ""
    if not val.strip(">|-") and not (i is not None and i + 1 < len(fm) and fm[i + 1].startswith(" ") and fm[i + 1].strip()):
        res.append(("E", tr("empty description")))
    if len(body) >= 500:
        res.append(("E", tr("body has {n} lines (limit <500)", n=len(body))))
    text = "\n".join(body)
    if not re.search(r"(?m)^\s*\d+[.)]\s", text):
        res.append(("W", tr("no numbered steps")))
    if not re.search(r"(?i)失敗|錯誤|error|fail", text):
        res.append(("W", tr("no failure handling")))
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
        sys.exit(tr("bad skill name"))
    if getattr(a, "dest", None) and a.agent == "all":
        sys.exit(tr("--dest needs a single --agent"))
    agents = list(AGENTS) if a.agent == "all" else [a.agent]
    return names, [(ag, Path(a.dest) if a.dest else AGENTS[ag]) for ag in agents]


def describe(name):
    """First ~160 chars of the frontmatter description (handles folded/literal blocks)."""
    f = REPO / name / "SKILL.md"
    lines = f.read_text(encoding="utf-8").splitlines() if f.is_file() else []
    ends = [i for i, l in enumerate(lines) if l.strip() == "---"]
    if not lines or lines[0].strip() != "---" or len(ends) < 2:
        return ""
    fm = lines[1:ends[1]]
    i = next((i for i, l in enumerate(fm) if l.startswith("description:")), None)
    if i is None:
        return ""
    parts = [fm[i].split(":", 1)[1].strip().strip(">|-")]
    for l in fm[i + 1:]:
        if l.strip() and not l.startswith(" "):  # next top-level key ends the block
            break
        parts.append(l.strip())
    return " ".join(x for x in parts if x)[:160]


CSS = """:root{color-scheme:light dark;--ok:#1a7f37;--bad:#cf222e;--warn:#9a6700;--mute:#6e7781}
@media(prefers-color-scheme:dark){:root{--ok:#3fb950;--bad:#ff7b72;--warn:#d29922;--mute:#8b949e}}
body{font:15px/1.5 system-ui,"Noto Sans TC","Microsoft JhengHei",sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.45rem .6rem;border-bottom:1px solid #8884;vertical-align:top}
th{white-space:nowrap;font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;color:var(--mute)}
td.ok,span.ok{color:var(--ok);font-weight:600}td.na{color:var(--mute)}td.bad{color:var(--bad);font-weight:600}
.E{color:var(--bad)}.W{color:var(--warn)}.d{color:var(--mute);font-size:.85rem}code{font-size:.9em}"""


def report():
    """Static, dependency-free HTML overview: lint result + install state per agent."""
    e, rows = html.escape, []
    for n in sorted(p.name for p in REPO.iterdir() if p.is_dir()):
        try:
            res, desc = lint(n), describe(n)
            lint_cell = "<td>" + (f'<span class="ok">{e(tr("OK"))}</span>' if not res else "<br>".join(
                f'<span class="{l}">{l}: {e(m)}</span>' for l, m in res)) + "</td>"
        except (ValueError, OSError) as x:  # one unreadable skill must not sink the whole report
            desc = ""
            lint_cell = f'<td><span class="E">E: {e(tr("unreadable ({kind})", kind=type(x).__name__))}</span></td>'
        css, sts = {"clean": "ok", "absent": "na"}, []
        for d in AGENTS.values():
            try:
                st = state(d, n)
            except (ValueError, OSError):
                st = "unreadable manifest"
            sts.append(f'<td class="{css.get(st, "bad")}">{e(tr(st))}</td>')
        rows.append(f'<tr><td><code>{e(n)}</code><div class="d">{e(desc)}</div></td>{lint_cell}{"".join(sts)}</tr>')
    heads = "".join(f"<th>{e(a)}</th>" for a in AGENTS)
    foot = tr("{n} skill{s} in {repo}. clean = installed by skills.py and unmodified.",
              n=len(rows), s="" if len(rows) == 1 else "s", repo=str(REPO))
    return (f'<!doctype html><html lang="{"zh-Hant" if LANG == "zh-TW" else "en"}"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width">'
            f"<title>skillmkt</title><style>{CSS}</style><h1>skillmkt</h1>"
            f"<table><tr><th>{e(tr('skill'))}</th><th>{e(tr('lint'))}</th>{heads}</tr>{''.join(rows)}</table>"
            f'<p class="d">{e(foot)}</p>')


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lang", choices=["en", "zh-TW"], default=os.environ.get("SKILLMKT_LANG", "en"),
                    help="display language (default: $SKILLMKT_LANG or en); put it before the command")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("list", "lint", "add", "remove"):
        s = sub.add_parser(c)
        s.add_argument("names", nargs="*")
        if c in ("add", "remove"):
            s.add_argument("--agent", choices=[*AGENTS, "all"], required=True)
            s.add_argument("--dest", help="override install dir (single agent)")
    sub.add_parser("report").add_argument("--out", default="skillmkt-report.html")
    a = ap.parse_args()
    global LANG
    LANG = a.lang
    for stream in (sys.stdout, sys.stderr):  # a console that cannot show CJK/paths must not turn a finished action into a crash
        if getattr(stream, "errors", None) == "strict" and hasattr(stream, "reconfigure"):  # keep the user's own setting
            stream.reconfigure(errors="backslashreplace")  # \uXXXX keeps a path identifiable, unlike '?'
    if a.cmd == "report":
        Path(a.out).write_text(report(), encoding="utf-8")
        print(tr("wrote {out}", out=a.out))
        return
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
            print(n, *(f"{ag}={tr(state(d, n))}" for ag, d in AGENTS.items()))
        return
    names, dsts = targets(a)
    if a.cmd == "add":
        for n in names:
            if not (REPO / n).is_dir():
                sys.exit(tr("no such skill: {n}", n=n))
            if any(lvl == "E" for lvl, _ in lint(n)):
                sys.exit(tr("lint errors in {n}; run: skills.py lint {n}", n=n))
            try:
                files(REPO / n)  # must run BEFORE copytree, which would follow links
            except ValueError as e:
                sys.exit(str(e))
    conflicts = [(ag, d, n, st) for ag, d in dsts for n in names if (st := state(d, n)) not in ("absent", "clean")]
    for ag, d, n, st in conflicts:
        print(f"{tr('CONFLICT')} {ag}: {d / n} ({tr(st)})", file=sys.stderr)
    if conflicts:
        sys.exit(1)
    for ag, d in dsts:
        man = load(d)
        d.mkdir(parents=True, exist_ok=True)
        for n in names:
            t, st = d / n, state(d, n)
            if a.cmd == "remove" and st == "absent":
                print(tr("{ag}: {n} not installed", ag=ag, n=n))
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
            print(f"{ag}: {tr(a.cmd)} {n} -> {t}")


if __name__ == "__main__":
    main()
