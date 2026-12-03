#!/usr/bin/env python3
"""Build the animated SVGs of the profile README, in the Verdant palette.

    GITHUB_TOKEN=... python3 tools/build.py dist

Every SVG embeds its own subset of JetBrains Mono (OFL, see assets/fonts),
so it looks the same everywhere. The GitHub workflow runs this every day and
publishes dist/ on the `output` branch, which the README points at.
"""
import base64
import html
import io
import json
import math
import os
import random
import re
import sys
import textwrap
from datetime import date, timedelta
import urllib.request
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = {
    400: ROOT / "assets/fonts/jbmono-regular.ttf",
    700: ROOT / "assets/fonts/jbmono-bold.ttf",
    800: ROOT / "assets/fonts/jbmono-extrabold.ttf",
}
LOGIN = os.environ.get("PROFILE_LOGIN", "HorusExE69")

# Verdant (same values as the zsh theme and Feather's verdant.toml)
BG = "#1b1720"
BG2 = "#17141b"
CARD = "#201b25"
BORDER = "#2e2833"
FG = "#f2e6ee"
MUTED = "#9b91a5"
GREY = "#786c82"
MINT = "#a8dcc5"
PINK = "#f2a7c3"
LAV = "#b9a7e8"
MAG = "#d9a0d5"
CYAN = "#a8d8e8"
YELLOW = "#f5d6a5"
LPINK = "#ffbed3"

MONO = "V,'JetBrains Mono',ui-monospace,SFMono-Regular,Menlo,Consolas,'DejaVu Sans Mono',monospace"
CW = 0.6  # JetBrains Mono advance width, in em

EASE = "cubic-bezier(.2,.7,.2,1)"


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def fx(v):
    """Short number for attributes."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def esc(s):
    return html.escape(s, quote=False)


def woff(weight, text):
    font = TTFont(FONTS[weight])
    opts = subset.Options()
    opts.layout_features = []
    opts.hinting = False
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    sub.populate(text=text + " ")
    sub.subset(font)
    font.flavor = "woff"
    buf = io.BytesIO()
    font.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def page(w, h, title, body, css="", defs=""):
    doc = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}" role="img" aria-labelledby="t">'
        f'<title id="t">{esc(title)}</title>'
        f"<style>@@FONTS@@text{{font-family:{MONO}}}{css}</style>"
        f"<defs>{defs}</defs>{body}</svg>"
    )
    by_weight = {}
    for attrs, inner in re.findall(r"<text\b([^>]*)>(.*?)</text>", doc, re.S):
        m = re.search(r'font-weight="(\d+)"', attrs)
        wt = int(m.group(1)) if m else 400
        by_weight.setdefault(wt, set()).update(html.unescape(re.sub(r"<[^>]+>", "", inner)))
    faces = "".join(
        f"@font-face{{font-family:V;font-weight:{wt};"
        f"src:url(data:font/woff;base64,{woff(wt, ''.join(sorted(chars)))}) format('woff')}}"
        for wt, chars in sorted(by_weight.items())
    )
    return doc.replace("@@FONTS@@", faces)


def T(x, y, content, size, fill=None, weight=400, anchor="start", track=0, attrs=""):
    """One line of monospace text. `content` is a string or [(text, color)]."""
    if isinstance(content, str):
        plain, inner = content, esc(content)
    else:
        plain = "".join(s for s, _ in content)
        inner = "".join(f'<tspan fill="{c}">{esc(s)}</tspan>' if c else esc(s) for s, c in content)
    n = len(plain)
    length = n * size * CW + max(n - 1, 0) * track
    fill_attr = f' fill="{fill}"' if fill else ""
    return (
        f'<text x="{fx(x)}" y="{fx(y)}" font-size="{size}" font-weight="{weight}"{fill_attr} '
        f'text-anchor="{anchor}" textLength="{fx(length)}" lengthAdjust="spacing" '
        f'xml:space="preserve" {attrs}>{inner}</text>'
    )


def discrete(attr, points, total, begin="0s", repeat=True):
    """SMIL step animation from [(time, value)], time in seconds."""
    pts = sorted(points)
    if pts[0][0] > 0:
        pts.insert(0, (0, pts[0][1]))
    if repeat and pts[-1][0] < total:
        pts.append((total, pts[-1][1]))
    times, values = [], []
    for t, v in pts:
        k = t / total
        if times and k <= times[-1]:
            values[-1] = v
            continue
        times.append(k)
        values.append(v)
    rep = 'repeatCount="indefinite"' if repeat else 'fill="freeze"'
    return (
        f'<animate attributeName="{attr}" calcMode="discrete" begin="{begin}" dur="{fx(total)}s" '
        f'keyTimes="{";".join(f"{k:.4f}" for k in times)}" '
        f'values="{";".join(fx(v) for v in values)}" {rep}/>'
    )


LEAF = (
    '<g id="leaf"><path d="M0 12C0 5 5 0 12 0C12 7 7 12 0 12Z"/>'
    f'<path d="M1.5 10.5L8 4" stroke="{BG}" stroke-width="1.3" stroke-linecap="round" fill="none"/></g>'
)
PETAL = (
    '<path id="petal" d="M0 -4.2L-1.4 -6.5C-4.5 -6.5 -6 -2 -4.6 1.5C-3.4 4.4 -1.4 6 0 7'
    'C1.4 6 3.4 4.4 4.6 1.5C6 -2 4.5 -6.5 1.4 -6.5Z"/>'
)
FLOWER = (
    '<g id="flower">'
    + "".join(f'<use href="#petal" transform="rotate({a}) translate(0 -7)"/>' for a in range(0, 360, 72))
    + f'<circle r="2.4" fill="{YELLOW}"/></g>'
)


def leaf(x, y, size, color, attrs=""):
    s = size / 12
    return f'<use href="#leaf" fill="{color}" transform="translate({fx(x)} {fx(y)}) scale({fx(s)})" {attrs}/>'


def frame(w, h, rx=14):
    return f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="{rx}" fill="{BG}" stroke="{BORDER}"/>'


# --------------------------------------------------------------------------
# header: name, typing tagline, falling petals
# --------------------------------------------------------------------------

def header():
    W, H = 840, 206
    rnd = random.Random(69)
    cx = W / 2
    name = "HorusExE69"
    nsize = 52
    nw = len(name) * nsize * CW

    defs = (
        f'<clipPath id="card"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="16"/></clipPath>'
        + "".join(
            f'<radialGradient id="g{k}"><stop offset="0" stop-color="{c}" stop-opacity=".5"/>'
            f'<stop offset="1" stop-color="{c}" stop-opacity="0"/></radialGradient>'
            for k, c in (("p", PINK), ("m", MINT), ("l", LAV))
        )
        + f'<linearGradient id="name" gradientUnits="userSpaceOnUse" x1="{fx(cx - nw / 2)}" x2="{fx(cx + nw / 2)}" '
        f'y1="0" y2="0" spreadMethod="repeat">'
        f'<stop offset="0" stop-color="{MINT}"/><stop offset=".33" stop-color="{PINK}"/>'
        f'<stop offset=".66" stop-color="{LAV}"/><stop offset="1" stop-color="{MINT}"/>'
        f'<animateTransform attributeName="gradientTransform" type="translate" from="0 0" to="{fx(nw)} 0" '
        f'dur="7s" repeatCount="indefinite"/></linearGradient>'
        + LEAF + PETAL + FLOWER
    )

    b = [frame(W, H, 16), '<g clip-path="url(#card)">']
    b.append(f'<circle class="br" cx="{W - 90}" cy="10" r="250" fill="url(#gp)"/>')
    b.append(f'<circle class="br d2" cx="80" cy="{H}" r="240" fill="url(#gm)"/>')
    b.append(f'<circle class="br d3" cx="{cx}" cy="{H + 140}" r="220" fill="url(#gl)" opacity=".6"/>')

    # falling petals (and a few leaves), already mid-air at load
    for i in range(16):
        x = rnd.uniform(-20, W)
        dx = rnd.uniform(30, 160)
        dur = rnd.uniform(10, 18)
        begin = -rnd.uniform(0, dur)
        scale = rnd.uniform(0.55, 1.1)
        op = rnd.uniform(0.3, 0.8)
        is_leaf = i % 5 == 4
        color = MINT if is_leaf else rnd.choice([PINK, LPINK, PINK, MAG])
        spin = rnd.uniform(5, 12)
        sway = rnd.uniform(10, 26)
        sway_dur = rnd.uniform(2.6, 4.2)
        rot = "360" if rnd.random() < 0.5 else "-360"
        shape = leaf(-6, -6, 12, color) if is_leaf else f'<use href="#petal" fill="{color}"/>'
        b.append(
            f'<g opacity="{fx(op)}"><g>'
            f'<animateTransform attributeName="transform" type="translate" '
            f'values="{fx(x)} -20;{fx(x + dx)} {H + 20}" dur="{fx(dur)}s" begin="{fx(begin)}s" repeatCount="indefinite"/>'
            f'<g><animateTransform attributeName="transform" type="translate" values="0 0;{fx(sway)} 0;0 0" '
            f'keyTimes="0;.5;1" calcMode="spline" keySplines=".45 0 .55 1;.45 0 .55 1" '
            f'dur="{fx(sway_dur)}s" begin="{fx(-rnd.uniform(0, 3))}s" repeatCount="indefinite"/>'
            f'<g transform="scale({fx(scale)})"><g>'
            f'<animateTransform attributeName="transform" type="rotate" from="0" to="{rot}" '
            f'dur="{fx(spin)}s" repeatCount="indefinite"/>{shape}</g></g></g></g></g>'
        )
    b.append("</g>")

    # kicker + name
    b.append(T(cx, 64, "HABRETAG  ·  42 LYON", 12, MUTED, 700, "middle", track=2.5, attrs='class="rise"'))
    b.append(T(cx, 126, name, nsize, "url(#name)", 800, "middle", attrs='class="rise d1"'))

    # typing tagline, cycling through phrases
    phrases = [
        "student at 42 Lyon",
        "mainly C and Python",
        "building my own code editor",
        "making games on the side",
        "Python scripts for everything",
        "yes, my terminal is pink",
    ]
    size, y = 16, 168
    cw = size * CW
    ts, hold, ds, gap, t = 0.07, 2.2, 0.03, 0.5, 1.2
    slots = []
    for p in phrases:
        n = len(p)
        slots.append((p, t, t + n * ts, t + n * ts + hold))
        t = t + n * ts + hold + n * ds + gap
    total = t
    for i, (p, s, te, he) in enumerate(slots):
        n = len(p)
        x0 = cx - n * cw / 2
        widths = [(s, 0)] + [(s + k * ts, k * cw) for k in range(1, n + 1)]
        widths += [(he + (n - k) * ds, k * cw) for k in range(n - 1, -1, -1)]
        de = he + n * ds
        defs += (
            f'<clipPath id="ty{i}"><rect x="{fx(x0)}" y="{y - size}" height="{size * 1.5}" width="0">'
            f'{discrete("width", widths, total)}</rect></clipPath>'
        )
        b.append(T(x0, y, p, size, FG, 400, attrs=f'clip-path="url(#ty{i})"'))
        caret_x = [(tt, x0 + w + 1) for tt, w in widths]
        b.append(
            f'<rect x="{fx(x0)}" y="{y - size + 2}" width="2" height="{size + 3}" fill="{PINK}" opacity="0">'
            f'{discrete("x", caret_x, total)}'
            f'{discrete("opacity", [(0, 0), (s - 0.35, 1), (de + 0.2, 0)], total)}</rect>'
        )

    css = (
        f".br{{animation:br 8s ease-in-out infinite}}.d2{{animation-delay:-4s}}.d3{{animation-delay:-2s}}"
        f"@keyframes br{{0%,100%{{opacity:.55}}50%{{opacity:1}}}}"
        f".rise{{animation:rise 1.1s {EASE} both}}.d1{{animation-delay:.15s}}"
        f"@keyframes rise{{from{{opacity:0;transform:translateY(10px)}}to{{opacity:1;transform:none}}}}"
    )
    return page(W, H, "HorusExE69 (habretag), student at 42 Lyon", "".join(b), css, defs)


# --------------------------------------------------------------------------
# stack pills, section titles, footer
# --------------------------------------------------------------------------

STACK = [("C", MINT), ("C++", PINK), ("Python", LAV), ("Shell", YELLOW), ("Blueprint", CYAN),
         ("Godot", MINT), ("Git", PINK), ("Linux", LAV)]


def stack():
    W, H = 840, 48
    size = 13
    cw = size * CW
    gap = 10
    widths = [len(n) * cw + 38 for n, _ in STACK]
    x = (W - sum(widths) - gap * (len(STACK) - 1)) / 2
    b = []
    for k, ((name, col), w) in enumerate(zip(STACK, widths)):
        b.append(
            f'<g class="in" style="animation-delay:{fx(0.2 + k * 0.08)}s">'
            f'<rect x="{fx(x)}" y="8" width="{fx(w)}" height="32" rx="16" fill="{CARD}" stroke="{BORDER}"/>'
            f'<circle cx="{fx(x + 17)}" cy="24" r="4" fill="{col}"/>'
            f"{T(x + 28, 28.5, name, size, FG)}</g>"
        )
        x += w + gap
    css = (f".in{{animation:in .7s {EASE} both}}"
           f"@keyframes in{{from{{opacity:0;transform:translateY(8px)}}to{{opacity:1;transform:none}}}}")
    return page(W, H, "Stack: " + ", ".join(n for n, _ in STACK), "".join(b), css)


def title(word):
    W, H = 840, 44
    size = 15
    label = [("~/", PINK), (word, MINT)]
    tw = (2 + len(word)) * size * CW
    cx = W / 2
    l1, l2 = cx - tw / 2 - 18, cx + tw / 2 + 18
    defs = (
        f'<linearGradient id="fl" x1="0" x2="1"><stop offset="0" stop-color="{BORDER}" stop-opacity="0"/>'
        f'<stop offset="1" stop-color="{LAV}" stop-opacity=".7"/></linearGradient>'
        f'<linearGradient id="fr" x1="0" x2="1"><stop offset="0" stop-color="{LAV}" stop-opacity=".7"/>'
        f'<stop offset="1" stop-color="{BORDER}" stop-opacity="0"/></linearGradient>'
    )
    b = (
        f'<rect class="gl r" x="{fx(l1 - 200)}" y="21.5" width="200" height="1.5" fill="url(#fl)"/>'
        f'<rect class="gl l" x="{fx(l2)}" y="21.5" width="200" height="1.5" fill="url(#fr)"/>'
        f'<circle cx="{fx(l1 - 4)}" cy="22.25" r="2" fill="{PINK}"/><circle cx="{fx(l2 + 4)}" cy="22.25" r="2" fill="{PINK}"/>'
        + T(cx, 27, label, size, None, 700, "middle")
    )
    css = (f".gl{{transform-box:fill-box;animation:grow 1.4s {EASE} both}}.r{{transform-origin:right}}.l{{transform-origin:left}}"
           f"@keyframes grow{{from{{transform:scaleX(0)}}to{{transform:scaleX(1)}}}}")
    return page(W, H, f"~/{word}", b, css, defs)


def footer():
    W, H = 840, 64
    cx = W / 2
    defs = (
        f'<linearGradient id="ln" x1="0" x2="1"><stop offset="0" stop-color="{MINT}" stop-opacity="0"/>'
        f'<stop offset=".3" stop-color="{MINT}"/><stop offset=".5" stop-color="{PINK}"/>'
        f'<stop offset=".7" stop-color="{LAV}"/><stop offset="1" stop-color="{LAV}" stop-opacity="0"/></linearGradient>'
        f'<filter id="glow" x="-200%" y="-200%" width="500%" height="500%"><feGaussianBlur stdDeviation="3"/></filter>'
        + PETAL + FLOWER
    )
    path = f"M{cx - 250} 22H{cx + 250}"
    motion = (f'<animateMotion path="{path}" dur="7s" repeatCount="indefinite" keyPoints="0;1;0" keyTimes="0;.5;1" '
              f'calcMode="spline" keySplines=".45 0 .55 1;.45 0 .55 1"/>')
    b = (
        f'<path d="{path}" stroke="url(#ln)" stroke-width="1.2" opacity=".55"/>'
        f'<g><circle r="5" fill="{PINK}" filter="url(#glow)" opacity=".9"/><circle r="2" fill="{FG}"/>{motion}</g>'
        f'<g transform="translate({cx} 46) scale(.55)" fill="{PINK}"><g>'
        f'<animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="20s" repeatCount="indefinite"/>'
        f'<use href="#flower"/></g></g>'
    )
    return page(W, H, "end of the page", b, "", defs)


SOCIALS = [
    ("youtube", "@Horus_exe", PINK),
    ("instagram", "@hanseption", MINT),
    ("discord", "lxvai69", LAV),
]

ICONS = {
    # drawn in a 22x22 box
    "youtube": lambda c: (f'<rect x="0" y="3" width="22" height="16" rx="5" fill="{c}"/>'
                          f'<path d="M9 7.5L15 11L9 14.5Z" fill="{BG}"/>'),
    "instagram": lambda c: (f'<rect x="2" y="2" width="18" height="18" rx="5.5" fill="none" stroke="{c}" stroke-width="2"/>'
                            f'<circle cx="11" cy="11" r="4.2" fill="none" stroke="{c}" stroke-width="2"/>'
                            f'<circle cx="16.2" cy="5.8" r="1.3" fill="{c}"/>'),
    "discord": lambda c: (f'<path d="M4.5 5C7 3.6 9 3.3 9.6 3.6L10.2 4.8Q11 4.7 11.8 4.8L12.4 3.6C13 3.3 15 3.6 17.5 5'
                          f'C19.6 8.4 20.4 12 20 15.6C18.4 16.9 16.6 17.8 14.9 18.2L14 16.6Q15.4 16 16.3 15.3'
                          f'Q11 17.6 5.7 15.3Q6.6 16 8 16.6L7.1 18.2C5.4 17.8 3.6 16.9 2 15.6C1.6 12 2.4 8.4 4.5 5Z" fill="{c}"/>'
                          f'<ellipse cx="8.3" cy="11.6" rx="1.6" ry="1.8" fill="{BG}"/>'
                          f'<ellipse cx="13.7" cy="11.6" rx="1.6" ry="1.8" fill="{BG}"/>'),
}


def social(kind, handle, color, delay):
    size = 13
    W = int(len(handle) * size * CW + 64)
    H = 44
    b = (
        f'<g class="in" style="animation-delay:{delay}s">'
        f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="22" fill="{CARD}" stroke="{BORDER}"/>'
        f'<g transform="translate(16 11)">{ICONS[kind](color)}</g>'
        + T(48, 26.5, handle, size, FG)
        + "</g>"
    )
    css = (f".in{{animation:in .7s {EASE} both}}"
           f"@keyframes in{{from{{opacity:0;transform:translateY(6px)}}to{{opacity:1;transform:none}}}}")
    return page(W, H, f"{kind} {handle}", b, css)


# --------------------------------------------------------------------------
# data from the GitHub API: project cards and stats
# --------------------------------------------------------------------------

QUERY = """
query($login: String!) {
  user(login: $login) {
    followers { totalCount }
    organizations(first: 30) { nodes { login name } }
    contributionsCollection {
      totalCommitContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false) {
      totalCount
      nodes {
        name stargazerCount
        primaryLanguage { name }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name } } }
      }
    }
  }
}
"""


def fetch():
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        sys.exit("GITHUB_TOKEN is not set")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": {"login": LOGIN}}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-readme-build"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if data.get("errors"):
        sys.exit(f"GitHub API error: {data['errors']}")
    return data["data"]["user"]


CARDS = [
    ("feather", "My own code editor: faster than VSCode, and I can change every setting.", MINT),
    ("ftorture", "A 42 tester for libft, ft_printf, get_next_line, push_swap and Python modules.", PINK),
    ("verdant-theme", "The green and pink Oh My Zsh theme these colors come from.", LAV),
    ("JustTab", "Oh My Zsh plugin: hold Tab on an empty line to see the current folder, release it to hide it.", CYAN),
]

# Organizations always shown. Epic Games is a private membership, so the API
# does not return it with the workflow token. Public memberships are added on
# their own, and the tiles shrink as the list grows.
ORGS = [("EpicGames", "Epic Games")]


def card(name, desc, color, repo, phase):
    W, H = 410, 128
    lang = (repo.get("primaryLanguage") or {}).get("name", "")
    stars = repo.get("stargazerCount", 0)
    defs = (
        f'<clipPath id="cc"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="12"/></clipPath>'
        f'<linearGradient id="sh" gradientUnits="userSpaceOnUse" x1="0" x2="{W}" y1="0" y2="0" spreadMethod="repeat">'
        f'<stop offset="0" stop-color="{color}" stop-opacity="0"/><stop offset=".5" stop-color="{color}"/>'
        f'<stop offset="1" stop-color="{color}" stop-opacity="0"/>'
        f'<animateTransform attributeName="gradientTransform" type="translate" from="0 0" to="{W} 0" '
        f'dur="5s" begin="{fx(-phase)}s" repeatCount="indefinite"/></linearGradient>'
        + LEAF
    )
    b = [frame(W, H, 12), f'<g clip-path="url(#cc)"><rect x="0" y="0" width="{W}" height="2" fill="url(#sh)"/></g>']
    b.append(f'<g class="sway">{leaf(22, 24, 14, color)}</g>')
    b.append(T(46, 36, name, 16, FG, 700))
    for k, line in enumerate(textwrap.wrap(desc, 49)[:2]):
        b.append(T(22, 66 + k * 20, line, 12, MUTED))
    if lang and lang not in SKIP_LANGS:
        b.append(f'<circle cx="27" cy="{H - 24}" r="5" fill="{color}"/>')
        b.append(T(39, H - 20, lang, 12, MUTED))
    b.append(T(W - 22, H - 20, [("★ ", YELLOW), (str(stars), MUTED)], 12, None, 400, "end"))
    css = (".sway{transform-box:fill-box;transform-origin:0 100%;animation:sw 4s ease-in-out infinite}"
           "@keyframes sw{0%,100%{transform:rotate(0)}50%{transform:rotate(-8deg)}}")
    return page(W, H, f"{name}: {desc}", "".join(b), css, defs)


# Build files, plus languages I do not write myself
SKIP_LANGS = {"Makefile", "Dockerfile", "CMake", "Batchfile", "Roff", "Rust", "Lua"}


def stats(user):
    W, H = 840, 204
    repos = user["repositories"]["nodes"]
    stars = sum(r["stargazerCount"] for r in repos)
    contrib = user["contributionsCollection"]["contributionCalendar"]["totalContributions"]
    commits = user["contributionsCollection"]["totalCommitContributions"]

    # sqrt of the bytes, so one huge repo does not swallow everything else
    score = {}
    for r in repos:
        for e in r["languages"]["edges"]:
            n = e["node"]["name"]
            if n not in SKIP_LANGS:
                score[n] = score.get(n, 0) + math.sqrt(e["size"])
    total = sum(score.values()) or 1
    top = sorted(score.items(), key=lambda kv: -kv[1])[:6]
    colors = [MINT, PINK, LAV, CYAN, YELLOW, MAG]

    b = [frame(W, H, 14)]
    b.append(T(28, 40, [("~/", PINK), ("numbers", MINT)], 13, None, 700))
    rows = [
        ("stars", f"{stars:,}", YELLOW),
        ("contributions, last year", f"{contrib:,}", MINT),
        ("commits, last year", f"{commits:,}", PINK),
        ("public repos", f"{user['repositories']['totalCount']:,}", LAV),
    ]
    for k, (label, value, col) in enumerate(rows):
        y = 76 + k * 32
        b.append(
            f'<g class="in" style="animation-delay:{fx(0.2 + k * 0.12)}s">'
            f'<circle cx="33" cy="{y - 4.5}" r="4" fill="{col}"/>'
            f"{T(48, y, label, 13, MUTED)}{T(392, y, value, 14, FG, 700, 'end')}"
            f'<path d="M48 {y + 11}H392" stroke="{BORDER}" stroke-dasharray="2 4"/></g>'
        )
    b.append(f'<path d="M420 26V{H - 26}" stroke="{BORDER}"/>')

    bx, bw, by = 448, 364, 60
    b.append(T(bx, 40, [("~/", PINK), ("languages", MINT)], 13, None, 700))
    defs = (f'<clipPath id="bar"><rect x="{bx}" y="{by}" height="10" rx="5" width="0">'
            f'<animate attributeName="width" from="0" to="{bw}" dur="1.4s" begin=".3s" fill="freeze" '
            f'calcMode="spline" keyTimes="0;1" keySplines=".2 .7 .2 1"/></rect></clipPath>')
    b.append(f'<rect x="{bx}" y="{by}" width="{bw}" height="10" rx="5" fill="{CARD}"/>')
    b.append('<g clip-path="url(#bar)">')
    x = bx
    for (name, v), col in zip(top, colors):
        w = bw * v / total
        b.append(f'<rect x="{fx(x)}" y="{by}" width="{fx(w + 0.5)}" height="10" fill="{col}"/>')
        x += w
    if x < bx + bw:  # everything after the top 6
        b.append(f'<rect x="{fx(x)}" y="{by}" width="{fx(bx + bw - x)}" height="10" fill="{GREY}"/>')
    b.append("</g>")
    colw = 182
    for k, ((name, v), col) in enumerate(zip(top, colors)):
        cx = bx + (k % 2) * colw
        y = 104 + (k // 2) * 32
        pct = f"{100 * v / total:.1f}%"
        b.append(
            f'<g class="in" style="animation-delay:{fx(0.6 + k * 0.1)}s">'
            f'<circle cx="{cx + 5}" cy="{y - 4.5}" r="4" fill="{col}"/>'
            f"{T(cx + 18, y, name, 13, FG)}{T(cx + colw - 22, y, pct, 12, MUTED, 400, 'end')}</g>"
        )
    css = (f".in{{animation:in .8s {EASE} both}}"
           f"@keyframes in{{from{{opacity:0;transform:translateY(6px)}}to{{opacity:1;transform:none}}}}")
    summary = f"{stars} stars, {contrib} contributions last year; top languages: " + ", ".join(n for n, _ in top)
    return page(W, H, summary, "".join(b), css, defs)


MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def day(d):
    return f"{MONTHS[d.month - 1]} {d.day}"


def streaks(user):
    """Current streak, best streak and active days from the contribution calendar."""
    cal = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    days = sorted((date.fromisoformat(d["date"]), d["contributionCount"]) for w in cal for d in w["contributionDays"])
    active = sum(1 for _, n in days if n)

    best = (0, None, None)
    run, start = 0, None
    for d, n in days:
        if n:
            run, start = run + 1, start if run else d
            if run > best[0]:
                best = (run, start, d)
        else:
            run = 0

    # today may still be empty: the streak is alive until tomorrow
    i = len(days) - 1
    if i >= 0 and days[i][1] == 0:
        i -= 1
    cur, cur_start = 0, None
    while i >= 0 and days[i][1]:
        cur, cur_start = cur + 1, days[i][0]
        i -= 1
    return cur, cur_start, best, active


def flame_path(h, w, lean, lick):
    """A flame standing on (0, 0), with a small second tongue on the left."""
    pts = [
        (w, 0), (w * 1.12, -h * .36), (w * .66, -h * .6),
        (w * .42, -h * .76), (lean + w * .16, -h * .84), (lean, -h),
        (lean - w * .06, -h * .86), (w * .02, -h * .72), (-w * .18, -h * .62),
        (-w * .3, -h * .66), (-w * .42, -h * lick + h * .08), (-w * .58, -h * lick),
        (-w * .7, -h * .6), (-w * 1.06, -h * .42), (-w, -h * .2),
        (-w * .96, -h * .04), (-w * .5, 0), (0, 0),
    ]
    segs = " ".join("C" + " ".join(f"{fx(x)} {fx(y)}" for x, y in pts[k:k + 3]) for k in range(0, len(pts), 3))
    return f"M0 0{segs}Z"


def flame_layer(h, w, fill, dur, delay, shapes):
    """One layer of the flame, morphing between a few shapes."""
    paths = [flame_path(h * sh, w * sw, w * ln, lk) for sh, sw, ln, lk in shapes]
    paths.append(paths[0])
    n = len(paths) - 1
    keys = ";".join(fx(k / n) for k in range(n + 1))
    splines = ";".join([".45 0 .55 1"] * n)
    return (
        f'<path d="{paths[0]}" fill="{fill}"><animate attributeName="d" values="{";".join(paths)}" '
        f'keyTimes="{keys}" calcMode="spline" keySplines="{splines}" dur="{dur}s" begin="{delay}s" '
        f'repeatCount="indefinite"/></path>'
    )


def streak(user):
    W, H = 840, 216
    cur, cur_start, (best, b0, b1), active = streaks(user)
    alive = cur > 0
    fx0, fy = W / 2, 150  # flame base

    defs = (
        f'<linearGradient id="fo" x1="0" x2="0" y1="1" y2="0">'
        f'<stop offset="0" stop-color="#7cc4a6"/><stop offset=".7" stop-color="{MINT}"/>'
        f'<stop offset="1" stop-color="{MINT}" stop-opacity=".75"/></linearGradient>'
        f'<linearGradient id="fm" x1="0" x2="0" y1="1" y2="0">'
        f'<stop offset="0" stop-color="{PINK}"/><stop offset="1" stop-color="{LPINK}"/></linearGradient>'
        f'<linearGradient id="fc" x1="0" x2="0" y1="1" y2="0">'
        f'<stop offset="0" stop-color="#fff1f6"/><stop offset="1" stop-color="{LPINK}"/></linearGradient>'
        f'<radialGradient id="glow"><stop offset="0" stop-color="{PINK}" stop-opacity=".45"/>'
        f'<stop offset=".55" stop-color="{MINT}" stop-opacity=".12"/>'
        f'<stop offset="1" stop-color="{MINT}" stop-opacity="0"/></radialGradient>'
    )
    b = [frame(W, H, 14)]
    for x in (285, 555):
        b.append(f'<path d="M{x} 48V{H - 48}" stroke="{BORDER}"/>')

    # side numbers
    def column(cx, value, color, label, sub, delay):
        return (
            f'<g class="pop" style="animation-delay:{delay}s">'
            + T(cx, 100, str(value), 36, color, 800, "middle")
            + T(cx, 130, label, 13, FG, 700, "middle")
            + T(cx, 152, sub, 11, MUTED, 400, "middle")
            + "</g>"
        )
    best_sub = f"{day(b0)} to {day(b1)}" if best else "nothing yet"
    b.append(column(150, best, MINT, "best streak", best_sub, .3))
    b.append(column(690, active, PINK, "active days", "last 12 months", .45))

    # the flame
    b.append(f'<ellipse class="pulse" cx="{fx0}" cy="{fy - 44}" rx="86" ry="78" fill="url(#glow)"/>')
    b.append(f'<ellipse cx="{fx0}" cy="{fy + 1}" rx="40" ry="4" fill="{MINT}" opacity=".18"/>')
    dim = "" if alive else ' opacity=".35"'
    b.append(f'<g transform="translate({fx0} {fy})"{dim}><g class="wob">')
    b.append(flame_layer(108, 44, "url(#fo)", 1.9, 0, [(1, 1, 0, .78), (.93, 1.04, .16, .72), (1.05, .97, -.12, .84)]))
    b.append(flame_layer(76, 31, "url(#fm)", 1.5, -.4, [(1, 1, .05, .74), (1.07, .96, -.14, .8), (.94, 1.03, .18, .7)]))
    b.append(flame_layer(42, 18, "url(#fc)", 1.2, -.2, [(1, 1, 0, .72), (.9, 1.05, .2, .7), (1.08, .95, -.15, .76)]))
    b.append("</g>")
    if alive:  # embers
        rnd = random.Random(5)
        for k in range(7):
            x = rnd.uniform(-26, 26)
            dx = rnd.uniform(-18, 18)
            dur = rnd.uniform(2.2, 3.6)
            col = PINK if k % 2 else MINT
            b.append(
                f'<circle cx="{fx(x)}" cy="-60" r="{fx(rnd.uniform(1.2, 2.4))}" fill="{col}" opacity="0">'
                f'<animate attributeName="cy" values="-50;-136" dur="{fx(dur)}s" begin="{fx(-k * .55)}s" repeatCount="indefinite"/>'
                f'<animate attributeName="cx" values="{fx(x)};{fx(x + dx)}" dur="{fx(dur)}s" begin="{fx(-k * .55)}s" repeatCount="indefinite"/>'
                f'<animate attributeName="opacity" values="0;.9;0" keyTimes="0;.25;1" dur="{fx(dur)}s" begin="{fx(-k * .55)}s" repeatCount="indefinite"/>'
                f"</circle>"
            )
    b.append("</g>")
    b.append(f'<g class="pop" style="animation-delay:.15s">{T(fx0, fy - 12, str(cur), 26 if cur < 100 else 22, BG, 800, "middle")}</g>')
    b.append(T(fx0, fy + 28, "day streak", 14, PINK, 700, "middle"))
    b.append(T(fx0, fy + 48, f"since {day(cur_start)}" if alive else "starts with the next commit", 11, MUTED, 400, "middle"))

    css = (
        f".wob{{transform-box:fill-box;transform-origin:50% 100%;animation:wob 2.6s ease-in-out infinite}}"
        f"@keyframes wob{{0%,100%{{transform:scale(1,1)}}50%{{transform:scale(.97,1.05)}}}}"
        f".pulse{{animation:pulse 2.2s ease-in-out infinite}}@keyframes pulse{{0%,100%{{opacity:.7}}50%{{opacity:1}}}}"
        f".pop{{transform-box:fill-box;transform-origin:center;animation:pop .7s {EASE} both}}"
        f"@keyframes pop{{from{{opacity:0;transform:scale(.6)}}to{{opacity:1;transform:scale(1)}}}}"
    )
    title = f"{cur} day streak, best streak {best} days, {active} active days in the last 12 months"
    return page(W, H, title, "".join(b), css, defs)


def avatar(login, size=256):
    req = urllib.request.Request(f"https://avatars.githubusercontent.com/{login}?s={size}",
                                 headers={"User-Agent": "profile-readme-build"})
    with urllib.request.urlopen(req, timeout=30) as r:
        kind = r.headers.get_content_type()
        return f"data:{kind};base64,{base64.b64encode(r.read()).decode()}"


def all_orgs(user):
    """Hand-written ORGS first, then any public membership the API returns."""
    seen, out = set(), []
    found = [(o["login"], o["name"] or o["login"]) for o in user["organizations"]["nodes"]]
    for login, name in ORGS + found:
        if login.lower() not in seen:
            seen.add(login.lower())
            out.append((login, name))
    return out


def orgs_card(orgs):
    """One tile per org. Tiles are big when there are few and shrink as more appear."""
    W, gap, margin = 840, 18, 20
    n = max(len(orgs), 1)
    per_row = min(n, 6)
    rows = math.ceil(n / per_row)
    tw = min(260 * n ** -0.3, (W - 2 * margin - gap * (per_row - 1)) / per_row)
    th = tw * 0.9
    H = math.ceil(rows * th + (rows - 1) * gap + 8)
    r = tw * 0.23  # avatar radius

    defs = (
        f'<linearGradient id="ring" x1="0" x2="1" y1="0" y2="1">'
        f'<stop offset="0" stop-color="{MINT}"/><stop offset="1" stop-color="{PINK}"/></linearGradient>'
        f'<radialGradient id="halo"><stop offset="0" stop-color="{PINK}" stop-opacity=".35"/>'
        f'<stop offset="1" stop-color="{MINT}" stop-opacity="0"/></radialGradient>'
    )
    b = []
    for k, (login, name) in enumerate(orgs):
        row, col = divmod(k, per_row)
        in_row = min(per_row, n - row * per_row)
        x0 = (W - in_row * tw - (in_row - 1) * gap) / 2 + col * (tw + gap)
        y0 = 4 + row * (th + gap)
        cx, cy = x0 + tw / 2, y0 + th * 0.4
        nfs = min(20, tw * 0.085, (tw - 24) / (len(name) * CW))
        lfs = min(13, nfs * 0.68, (tw - 24) / ((len(login) + 1) * CW))
        defs += f'<clipPath id="av{k}"><circle cx="{fx(cx)}" cy="{fx(cy)}" r="{fx(r)}"/></clipPath>'
        dash = 2 * math.pi * (r + 6) / 9
        b.append(
            f'<g class="pop" style="animation-delay:{fx(0.15 + k * 0.1)}s">'
            f'<rect x="{fx(x0 + .5)}" y="{fx(y0 + .5)}" width="{fx(tw - 1)}" height="{fx(th - 1)}" rx="18" '
            f'fill="{BG}" stroke="{BORDER}"/>'
            f'<circle class="pulse" cx="{fx(cx)}" cy="{fx(cy)}" r="{fx(r * 1.9)}" fill="url(#halo)"/>'
            f'<g><animateTransform attributeName="transform" type="rotate" from="0 {fx(cx)} {fx(cy)}" '
            f'to="360 {fx(cx)} {fx(cy)}" dur="12s" repeatCount="indefinite"/>'
            f'<circle cx="{fx(cx)}" cy="{fx(cy)}" r="{fx(r + 6)}" fill="none" stroke="url(#ring)" '
            f'stroke-width="{fx(max(1.2, r / 30))}" stroke-dasharray="{fx(dash * .78)} {fx(dash * .22)}" '
            f'stroke-linecap="round"/></g>'
            f'<image href="{avatar(login)}" x="{fx(cx - r)}" y="{fx(cy - r)}" width="{fx(2 * r)}" '
            f'height="{fx(2 * r)}" clip-path="url(#av{k})"/>'
            + T(cx, y0 + th * 0.78, name, round(nfs, 1), FG, 700, "middle")
            + T(cx, y0 + th * 0.78 + lfs * 1.7, "@" + login, round(lfs, 1), MUTED, 400, "middle")
            + "</g>"
        )
    css = (
        f".pop{{transform-box:fill-box;transform-origin:center;animation:pop .8s {EASE} both}}"
        f"@keyframes pop{{from{{opacity:0;transform:scale(.85)}}to{{opacity:1;transform:scale(1)}}}}"
        f".pulse{{animation:pulse 3s ease-in-out infinite}}@keyframes pulse{{0%,100%{{opacity:.55}}50%{{opacity:1}}}}"
    )
    return page(W, H, "Organizations: " + ", ".join(nm for _, nm in orgs), "".join(b), css, defs)


# --------------------------------------------------------------------------

def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "dist")
    out.mkdir(parents=True, exist_ok=True)
    user = fetch()
    by_name = {r["name"]: r for r in user["repositories"]["nodes"]}
    files = {
        "header.svg": header(),
        "stack.svg": stack(),
        "title-projects.svg": title("projects"),
        "title-orgs.svg": title("orgs"),
        "title-activity.svg": title("activity"),
        "stats.svg": stats(user),
        "streak.svg": streak(user),
        "footer.svg": footer(),
    }
    for k, (name, desc, color) in enumerate(CARDS):
        files[f"card-{name}.svg"] = card(name, desc, color, by_name.get(name, {}), k * 1.25)
    files["orgs.svg"] = orgs_card(all_orgs(user))
    for k, (kind, handle, color) in enumerate(SOCIALS):
        files[f"social-{kind}.svg"] = social(kind, handle, color, fx(0.2 + k * 0.1))
    for name, svg in files.items():
        (out / name).write_text(svg, encoding="utf-8")
        print(f"{name:24} {len(svg) / 1024:6.1f} KB")


if __name__ == "__main__":
    main()
