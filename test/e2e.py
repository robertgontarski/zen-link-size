#!/usr/bin/env python3
"""End-to-end check of Zen Link Size in a throwaway, headless Zen.

Nothing touches your real profile: the script builds a temporary profile,
installs the mod into it with install.sh, starts Zen through Marionette and
measures the tabs in the sidebar. The settings are typed into the mod's
fields on Zen's own settings page, the way a user sets them. The script then
restarts Zen to check that the settings survive, empties them, and finally
uninstalls the mod. Sidebar screenshots go to the output directory.

    python3 -I test/e2e.py [--zen /Applications/Zen.app] [--out DIR] [--headed]
                           [--zlg PATH_TO_ZEN_LINK_GROUPS]

Without --zlg, Zen Link Groups is stood in for by its two variables, which is
enough to check that its tree line follows the icon. With --zlg, its real
stylesheet is loaded and a group is drawn for the screenshots.

Standard library only.
"""

import argparse
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 28284
ELEMENT_KEY = "element-6066-11e4-a52e-4f735466cecf"
THEME = json.loads((ROOT / "theme.json").read_text())
MOD_ID = THEME["id"]
PREFERENCES = json.loads((ROOT / "preferences.json").read_text())
PROPERTY = {p["property"].split(".", 1)[1]: p["property"] for p in PREFERENCES}
CSS = (ROOT / "chrome.css").read_text()
# Every property the stylesheet declares (a selector never ends in ";").
DECLARED = sorted(set(re.findall(
    r"(?<![\w-])(--[\w-]+|[a-z][\w-]*)\s*:\s*[^;{}]+;", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
)))

PREFS = {
    "marionette.port": PORT,
    "zen.welcome-screen.seen": True,
    "zen.updates.show-update-notification": False,
    "browser.shell.checkDefaultBrowser": False,
    "browser.tabs.warnOnClose": False,
    "browser.warnOnQuit": False,
    # Retina-like screenshots.
    "layout.css.devPixelsPerPx": "2.0",
}

PAGES = [
    ("Mail", "#2f6fec"),
    ("Calendar", "#d23b3b"),
    ("Docs", "#2f8f3a"),
    ("Music", "#9a4fd6"),
    ("News", "#d9661a"),
]
PINNED = ("Notes", "#a87d00")
ESSENTIAL = ("Chat", "#0f8f86")
# A folder with one tab, and two tabs in a split view.
EXTRA = [("Reading", "#5e6a77"), ("Left", "#cf3f8a"), ("Right", "#3fcfc1")]

# What the settings are set to, and what the tabs should then measure.
CUSTOM = {"font-size": "16px", "tab-gap": "10px", "padding-block": "3px", "padding-inline": "14px"}
LINE_HEIGHT = 1.7  # Zen's --tab-label-line-height
ZLG_STUB = ":root { --zlg-line-x: 19.5px; --zlg-elbow-reach: 8px; }"


class MarionetteError(Exception):
    pass


class Marionette:
    """Just enough of the Marionette protocol: length-prefixed JSON."""

    def __init__(self, port, timeout=60):
        deadline = time.time() + timeout
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
                break
            except OSError:
                if time.time() > deadline:
                    raise
                time.sleep(0.3)
        self.sock.settimeout(120)
        self.msg_id = 0
        self._read()  # server hello

    def _read(self):
        header = b""
        while not header.endswith(b":"):
            chunk = self.sock.recv(1)
            if not chunk:
                raise MarionetteError("connection closed")
            header += chunk
        length = int(header[:-1])
        body = b""
        while len(body) < length:
            chunk = self.sock.recv(length - len(body))
            if not chunk:
                raise MarionetteError("connection closed")
            body += chunk
        return json.loads(body)

    def send(self, name, params=None):
        self.msg_id += 1
        payload = json.dumps([0, self.msg_id, name, params or {}]).encode()
        self.sock.sendall(str(len(payload)).encode() + b":" + payload)
        while True:
            msg = self._read()
            if msg[0] == 1 and msg[1] == self.msg_id:
                if msg[2]:
                    raise MarionetteError(f"{name}: {msg[2]}")
                return msg[3]

    def context(self, value):
        self.send("Marionette:SetContext", {"value": value})

    def js(self, script, *args):
        """Runs `script` (an async function body) in the current chrome window."""
        wrapped = f"return (async function () {{\n{script}\n}}).apply(this, arguments);"
        return self.send("WebDriver:ExecuteScript", {"script": wrapped, "args": list(args)})["value"]

    def wait(self, condition, *args, timeout=10, message="condition"):
        deadline = time.time() + timeout
        while True:
            value = self.js(condition, *args)
            if value:
                return value
            if time.time() > deadline:
                raise AssertionError(f"timed out waiting for {message}")
            time.sleep(0.1)


# --- profile ----------------------------------------------------------------

def build_profile(path):
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True)
    lines = [f"user_pref({json.dumps(k)}, {json.dumps(v)});" for k, v in PREFS.items()]
    (path / "user.js").write_text("\n".join(lines) + "\n")
    # install.sh only accepts a directory that looks like a profile.
    (path / "prefs.js").write_text("")


def write_pages(folder):
    """Small local pages with a colored favicon each, so the sidebar looks real."""
    folder.mkdir(parents=True, exist_ok=True)
    urls = {}
    for title, color in [*PAGES, PINNED, ESSENTIAL, *EXTRA]:
        name = title.lower()
        (folder / f"{name}.svg").write_text(
            "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'>"
            f"<rect width='16' height='16' rx='4' fill='{color}'/></svg>"
        )
        (folder / f"{name}.html").write_text(
            f'<!doctype html><title>{title}</title><link rel="icon" href="{name}.svg"><h1>{title}</h1>'
        )
        urls[title] = (folder / f"{name}.html").as_uri()
    return urls


def run_installer(profile, *extra):
    result = subprocess.run(
        ["bash", str(ROOT / "install.sh"), "--profile", str(profile), *extra],
        capture_output=True, text=True,
    )
    return result.returncode, result.stdout + result.stderr


# --- chrome-side snippets ---------------------------------------------------

WAIT_FOR_ZEN = (
    "return typeof gZenWorkspaces !== 'undefined' && gBrowser.tabs.length > 0 &&"
    " gZenWorkspaces.promiseInitialized.then(() => true)"
)

# True once the mod's style is in the window (it captures Zen's padding).
MOD_ACTIVE = """
return getComputedStyle(gBrowser.tabContainer).getPropertyValue("--zls-zen-padding-inline").trim() !== "";
"""

OPEN_TABS = """
const [urls, pinned, essential] = arguments;
const add = url => gBrowser.addTrustedTab(url, { inBackground: true });
for (const url of urls) add(url);
gBrowser.pinTab(add(pinned));
gZenPinnedTabManager.addToEssentials(add(essential));
gBrowser.selectedTab = gBrowser.tabs.find(t => !t.pinned && !t.hasAttribute("zen-empty-tab"));
return true;
"""

PAGES_LOADED = """
const titles = arguments[0];
return titles.every(title => gBrowser.tabs.some(t => t.label === title && !t.hasAttribute("busy")));
"""

MOD_INFO = """
const mods = await gZenMods.getMods();
const mod = mods[arguments[0]];
return mod ? { enabled: mod.enabled, preferences: (await gZenMods.getModPreferences(mod)).length } : null;
"""

# Geometry of the tabs in the sidebar; px relative to each tab's box.
MEASURE = """
const rect = el => el.getBoundingClientRect();
const probe = tab => {
  // How far --zlg-line-x reaches into this tab, the way Zen Link Groups uses it.
  const div = document.createElement("div");
  div.style.cssText = "position: absolute; height: 0; visibility: hidden; width: var(--zlg-line-x)";
  tab.appendChild(div);
  const width = rect(div).width;
  div.remove();
  return width;
};
const describe = tab => {
  const box = rect(tab);
  const bg = rect(tab.querySelector(".tab-background"));
  const icon = rect(tab.querySelector(".tab-icon-image"));
  const label = tab.querySelector(".tab-label");
  const reset = tab.querySelector(".tab-reset-pin-button");
  return {
    label: tab.label,
    pinned: tab.pinned,
    top: box.top,
    bottom: box.bottom,
    bgTop: bg.top,
    bgBottom: bg.bottom,
    bgHeight: bg.height,
    bgLeft: bg.left - box.left,
    bgRight: box.right - bg.right,
    iconLeft: icon.left - box.left,
    iconCenter: icon.left + icon.width / 2 - box.left,
    fontSize: parseFloat(getComputedStyle(label).fontSize),
    lineX: probe(tab),
    // Shown on a pinned tab whose page changed.
    resetLeft: reset && rect(reset).width > 0 ? rect(reset).left - box.left : null,
  };
};
const visible = tab => !tab.closing && rect(tab).height > 0;
const tabs = [...document.querySelectorAll("#tabbrowser-arrowscrollbox .tabbrowser-tab")]
  .filter(t => !t.hasAttribute("zen-empty-tab") && !t.hasAttribute("zen-glance-tab") && visible(t));
const essentials = [...document.querySelectorAll("#zen-essentials .tabbrowser-tab")].filter(visible);
return {
  tabs: tabs.map(describe),
  essentials: essentials.map(t => ({ label: t.label, width: rect(t).width, height: rect(t).height })),
};
"""

FOLDER_AND_SPLIT = """
const [reading, left, right] = arguments[0].map(url => gBrowser.addTrustedTab(url, { inBackground: true }));
gZenFolders.createFolder([reading], { label: "Reading" });
gZenViewSplitter.splitTabs([left, right], "vsep", -1, { activate: false });
return true;
"""

# The folder's name, and the sizes of the tabs in the split view.
MEASURE_FOLDER_AND_SPLIT = """
const group = document.querySelector("#tabbrowser-arrowscrollbox tab-group[split-view-group]");
const label = document.querySelector("#tabbrowser-arrowscrollbox zen-folder .tab-group-label");
return {
  folderFont: label ? parseFloat(getComputedStyle(label).fontSize) : null,
  split: [...(group?.querySelectorAll(".tabbrowser-tab") ?? [])].map(tab => {
    const bg = getComputedStyle(tab.querySelector(".tab-background"));
    const content = getComputedStyle(tab.querySelector(".tab-content"));
    return {
      label: tab.label,
      fontSize: parseFloat(getComputedStyle(tab.querySelector(".tab-label")).fontSize),
      minHeight: bg.minHeight,
      margin: [bg.marginTop, bg.marginRight, bg.marginBottom, bg.marginLeft],
      padding: [content.paddingLeft, content.paddingRight],
    };
  }),
};
"""

REMOVE_FOLDER_AND_SPLIT = """
const titles = arguments[0];
const folder = document.querySelector("zen-folder");
gBrowser.removeTabs(gBrowser.tabs.filter(t => titles.includes(t.label)));
await folder?.delete?.();
return true;
"""

LOAD_SHEET = """
const [uri] = arguments;
windowUtils.loadSheet(Services.io.newURI(uri), windowUtils.AUTHOR_SHEET);
return true;
"""

# A Zen Link Groups group drawn with its attributes alone (no script):
# the first tab is the root, the next two its children.
FAKE_GROUP = """
const tabs = gBrowser.tabs.filter(t => !t.pinned && !t.hasAttribute("zen-empty-tab"));
const [root, ...members] = tabs.slice(0, 3);
for (const tab of [root, ...members]) tab.setAttribute("zlg-color", "0");
root.setAttribute("zlg-role", "root");
root.setAttribute("zlg-trunk", "");
members.forEach(tab => tab.setAttribute("zlg-role", "member"));
members.at(-1).setAttribute("zlg-last", "");
return [root.label, ...members.map(t => t.label)];
"""

OPEN_SETTINGS = """
const tab = gBrowser.addTrustedTab("about:preferences#zenMarketplace", { inBackground: false });
gBrowser.selectedTab = tab;
return true;
"""

# Types into the mod's fields on the settings page; "" empties a field.
TYPE_SETTINGS = """
const values = arguments[0];
const tab = gBrowser.tabs.find(t => t.linkedBrowser.currentURI.spec.startsWith("about:preferences"));
const doc = tab.linkedBrowser.contentDocument;
const inputs = {};
for (const property of Object.keys(values)) {
  const input = doc.getElementById(property.replaceAll(".", "-") + "-input");
  if (!input) return { missing: property };
  inputs[property] = input;
}
for (const [property, value] of Object.entries(values)) {
  inputs[property].value = value;
  inputs[property].dispatchEvent(new Event("change"));
}
return { labels: Object.fromEntries(Object.entries(inputs).map(([p, input]) => [
  p, input.closest(".zenThemeMarketplaceItemPreference")?.querySelector("label")?.getAttribute("value"),
])) };
"""

SETTINGS_FIELDS = """
const tab = gBrowser.tabs.find(t => t.linkedBrowser.currentURI.spec.startsWith("about:preferences"));
const doc = tab?.linkedBrowser.contentDocument;
return arguments[0].every(property => doc?.getElementById(property.replaceAll(".", "-") + "-input"));
"""

PREFS_ARE = """
const values = arguments[0];
return Object.entries(values).every(([property, value]) =>
  Services.prefs.getStringPref(property, "") === value &&
  document.documentElement.style.getPropertyValue("--" + property.replaceAll(".", "-")) === value);
"""

CLOSE_SETTINGS = """
for (const tab of gBrowser.tabs.filter(t => t.linkedBrowser.currentURI.spec.startsWith("about:preferences"))) {
  gBrowser.removeTab(tab);
}
gBrowser.selectedTab = gBrowser.tabs.find(t => !t.pinned && !t.hasAttribute("zen-empty-tab"));
return true;
"""

# The properties of `names` that Zen's CSS parser drops from `css`. Zen does
# not report parse errors in the mods sheet to the console, so the stylesheet
# is parsed here and every declaration looked up.
DROPPED_DECLARATIONS = """
const [css, names] = arguments;
const sheet = new CSSStyleSheet();
sheet.replaceSync(css);
const styles = [];
const walk = rules => {
  for (const rule of rules) {
    if (rule.style) styles.push(rule.style);
    if (rule.cssRules) walk(rule.cssRules);
  }
};
walk(sheet.cssRules);
return names.filter(name => !styles.some(style => style.getPropertyValue(name) !== ""));
"""


class Run:
    def __init__(self, m, out):
        self.m = m
        self.out = out
        self.failures = []
        self.shots = 0

    def settle(self, seconds=0.6):
        time.sleep(seconds)

    def measure(self):
        self.settle(0.4)
        return self.m.js(MEASURE)

    def screenshot(self, name):
        """The tab list only: Essentials, pinned and regular tabs."""
        self.shots += 1
        self.m.context("chrome")
        el = self.m.send("WebDriver:FindElement", {"using": "css selector", "value": "#tabbrowser-tabs"})["value"]
        data = self.m.send("WebDriver:TakeScreenshot", {"id": el[ELEMENT_KEY], "full": False, "hash": False})
        path = self.out / f"{self.shots:02d}-{name}.png"
        path.write_bytes(base64.b64decode(data["value"]))
        return path

    def check(self, label, condition, detail=""):
        status = "ok  " if condition else "FAIL"
        print(f"  [{status}] {label}" + (f" -- {detail}" if detail and not condition else ""))
        if not condition:
            self.failures.append(label)

    def type_settings(self, values):
        properties = {PROPERTY[key]: value for key, value in values.items()}
        result = self.m.js(TYPE_SETTINGS, properties)
        if "missing" in result:
            raise AssertionError(f"no field for {result['missing']} on the settings page")
        self.m.wait(PREFS_ARE, properties, message="settings to reach the browser")
        return result["labels"]


def close(a, b, tolerance=0.05):
    return abs(a - b) <= tolerance


def same_geometry(a, b):
    keys = ("top", "bottom", "bgHeight", "bgLeft", "bgRight", "iconLeft", "fontSize")
    tabs_a, tabs_b = a["tabs"], b["tabs"]
    if [t["label"] for t in tabs_a] != [t["label"] for t in tabs_b]:
        return False
    return all(close(x[k], y[k]) for x, y in zip(tabs_a, tabs_b) for k in keys) and a["essentials"] == b["essentials"]


def check_custom(run, base, measured):
    tabs = measured["tabs"]
    regular = [t for t in tabs if not t["pinned"]]
    base_tab = base["tabs"][0]
    font = float(CUSTOM["font-size"].removesuffix("px"))
    gap = float(CUSTOM["tab-gap"].removesuffix("px"))
    pad_block = float(CUSTOM["padding-block"].removesuffix("px"))
    shift = float(CUSTOM["padding-inline"].removesuffix("px")) - 8

    run.check(f"titles are {font:g}px", all(close(t["fontSize"], font) for t in tabs), [t["fontSize"] for t in tabs])
    height = max(LINE_HEIGHT * font, 16) + 2 * pad_block
    run.check(
        f"tabs are the title's line box plus {pad_block:g}px above and below ({height:.1f}px)",
        all(close(t["bgHeight"], height, 0.1) for t in tabs),
        [t["bgHeight"] for t in tabs],
    )
    gaps = [b["bgTop"] - a["bgBottom"] for a, b in zip(regular, regular[1:])]
    run.check(f"{gap:g}px between tabs", all(close(g, gap) for g in gaps), gaps)
    touching = [b["top"] - a["bottom"] for a, b in zip(regular, regular[1:])]
    run.check("tab boxes still touch, so Zen Link Groups' lines stay joined", all(close(d, 0) for d in touching), touching)
    run.check(
        f"the icon moves {shift:g}px with the side padding",
        all(close(t["iconLeft"], base_tab["iconLeft"] + shift) for t in tabs),
        [t["iconLeft"] for t in tabs],
    )
    run.check(
        "the background keeps Zen's side margins",
        all(close(t["bgLeft"], base_tab["bgLeft"]) and close(t["bgRight"], base_tab["bgRight"]) for t in tabs),
        [(t["bgLeft"], t["bgRight"]) for t in tabs],
    )
    run.check("...the pinned tab included", any(t["pinned"] for t in tabs), tabs)
    resets = [(t["resetLeft"], t["bgLeft"]) for t in tabs if t["resetLeft"] is not None]
    run.check(
        "a changed pinned tab's reset button stays level with the background",
        resets and all(close(reset, bg) for reset, bg in resets),
        resets,
    )
    run.check("Essentials keep their size", measured["essentials"] == base["essentials"], measured["essentials"])


def check_line(run, measured, when):
    tabs = measured["tabs"]
    run.check(
        f"Zen Link Groups' line runs through the icon {when}",
        all(t["lineX"] > 0 and abs(t["lineX"] - t["iconCenter"]) < 0.5 for t in tabs),
        [(t["label"], t["lineX"], t["iconCenter"]) for t in tabs],
    )


def scenario(run, args, urls, profile):
    m = run.m
    print("2. Zen loads the mod at startup and lists its settings")
    run.check("the mod's style is active", m.js(MOD_ACTIVE))
    code, output = run_installer(profile)
    run.check(
        "install.sh refuses a profile Zen has open",
        code != 0 and "Zen has this profile open" in output,
        output,
    )
    dropped = m.js(DROPPED_DECLARATIONS, CSS, DECLARED)
    run.check(f"Zen's CSS parser accepts all {len(DECLARED)} properties the mod sets", not dropped, dropped)
    info = m.js(MOD_INFO, MOD_ID)
    run.check("Zen knows the mod, enabled, with its settings", info == {"enabled": True, "preferences": len(PREFERENCES)}, info)

    m.js(OPEN_TABS, [urls[t] for t, _ in PAGES], urls[PINNED[0]], urls[ESSENTIAL[0]])
    m.wait(PAGES_LOADED, [t for t, _ in PAGES] + [PINNED[0], ESSENTIAL[0]], timeout=20, message="pages")
    if args.zlg:
        sheet = Path(args.zlg) / "src" / "CSS" / "zenLinkGroups.uc.css"
        m.js(LOAD_SHEET, sheet.resolve().as_uri())
        group = m.js(FAKE_GROUP)
        print(f"  (Zen Link Groups loaded from {sheet}, group {group[0]} → {', '.join(group[1:])})")
    else:
        stub = run.out / "zlg-stub.css"
        stub.write_text(ZLG_STUB)
        m.js(LOAD_SHEET, stub.as_uri())

    print("3. Empty settings change nothing")
    m.js('Services.prefs.setBoolPref("zen.themes.disable-all", true); return true;')
    m.wait(f"return !(function () {{ {MOD_ACTIVE} }})()", message="mods to switch off")
    base = run.measure()
    m.js('Services.prefs.setBoolPref("zen.themes.disable-all", false); return true;')
    m.wait(MOD_ACTIVE, message="mods to switch back on")
    empty = run.measure()
    run.check("tabs measure the same with the mod on and off", same_geometry(base, empty), (base, empty))
    check_line(run, empty, "by default")
    run.screenshot("default")

    print("4. Settings typed on Zen's settings page")
    m.js(OPEN_SETTINGS)
    m.wait(SETTINGS_FIELDS, list(PROPERTY.values()), timeout=20, message="the mod's fields on the settings page")
    labels = run.type_settings(CUSTOM)
    run.check(
        "every field has its label from preferences.json",
        labels == {p["property"]: p["label"] for p in PREFERENCES},
        labels,
    )
    m.js(CLOSE_SETTINGS)
    custom = run.measure()
    check_custom(run, base, custom)
    check_line(run, custom, "after the side padding changed")
    run.screenshot("custom")

    print("5. Smaller everything")
    m.js(OPEN_SETTINGS)
    m.wait(SETTINGS_FIELDS, list(PROPERTY.values()), timeout=20, message="the settings page")
    compact = {"font-size": "12px", "tab-gap": "0px", "padding-block": "2px", "padding-inline": "6px"}
    run.type_settings(compact)
    m.js(CLOSE_SETTINGS)
    small = run.measure()
    expected = max(LINE_HEIGHT * 12, 16) + 4
    regular = [t for t in small["tabs"] if not t["pinned"]]
    run.check(
        f"compact tabs are {expected:.1f}px with no gap",
        all(close(t["bgHeight"], expected, 0.1) for t in small["tabs"])
        and all(close(b["bgTop"], a["bgBottom"]) for a, b in zip(regular, regular[1:])),
        [(t["bgHeight"], t["bgTop"], t["bgBottom"]) for t in small["tabs"]],
    )
    check_line(run, small, "with less side padding")
    run.screenshot("compact")

    print("6. Folders and split views")
    m.js(FOLDER_AND_SPLIT, [urls[t] for t, _ in EXTRA])
    m.wait(PAGES_LOADED, [t for t, _ in EXTRA], timeout=20, message="folder and split pages")
    m.wait("return !!document.querySelector('#tabbrowser-arrowscrollbox tab-group[split-view-group]')",
           message="the split view in the sidebar")
    run.settle()
    with_mod = m.js(MEASURE_FOLDER_AND_SPLIT)
    m.js('Services.prefs.setBoolPref("zen.themes.disable-all", true); return true;')
    m.wait(f"return !(function () {{ {MOD_ACTIVE} }})()", message="mods to switch off")
    run.settle(0.4)
    zen = m.js(MEASURE_FOLDER_AND_SPLIT)
    m.js('Services.prefs.setBoolPref("zen.themes.disable-all", false); return true;')
    m.wait(MOD_ACTIVE, message="mods to switch back on")
    run.check("a folder's name follows the title size", with_mod["folderFont"] == 12, with_mod)
    run.check("split view tabs are measured", len(with_mod["split"]) == 2, with_mod)
    run.check("...their titles follow the title size", all(t["fontSize"] == 12 for t in with_mod["split"]), with_mod)
    strip = lambda tabs: [{k: v for k, v in t.items() if k != "fontSize"} for t in tabs]
    run.check(
        "...but they keep Zen's height, margins and padding",
        strip(with_mod["split"]) == strip(zen["split"]),
        (with_mod["split"], zen["split"]),
    )
    m.js(REMOVE_FOLDER_AND_SPLIT, [t for t, _ in EXTRA])
    m.wait("return !document.querySelector('#tabbrowser-arrowscrollbox :is(zen-folder, tab-group[split-view-group])')",
           message="the folder and the split view to go")
    return base, small


def start_zen(args, profile, log_name):
    binary = Path(args.zen) / "Contents" / "MacOS" / "zen"
    cmd = [str(binary), "--marionette", "-no-remote", "-profile", str(profile)]
    if not args.headed:
        cmd += ["--headless", "--window-size=1280,860"]
    env = {**os.environ, "MOZ_CRASHREPORTER_DISABLE": "1", "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"}
    log = open(args.out / log_name, "w")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
    m = Marionette(PORT)
    m.send("WebDriver:NewSession", {"capabilities": {}})
    m.context("chrome")
    m.wait(WAIT_FOR_ZEN, timeout=60, message="Zen startup")
    return proc, m, log


def stop_zen(proc, m, log, graceful):
    try:
        m.send("Marionette:Quit", {"flags": ["eAttemptQuit" if graceful else "eForceQuit"]})
    except Exception:
        pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
    log.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zen", default="/Applications/Zen.app")
    parser.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "zen-link-size-e2e")
    parser.add_argument("--headed", action="store_true", help="show the window instead of running headless")
    parser.add_argument("--zlg", help="path to a zen-link-groups checkout, to draw a real group")
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.glob("*.png"):
        old.unlink()
    profile = args.out / "profile"
    build_profile(profile)
    urls = write_pages(args.out / "pages")

    print("1. The installer adds the mod to the profile")
    code, output = run_installer(profile)
    run = Run(None, args.out)
    run.check("install.sh succeeds", code == 0, output)
    folder = profile / "chrome" / "zen-themes" / MOD_ID
    run.check(
        "the mod's files are in its folder",
        all((folder / name).is_file() for name in ("chrome.css", "preferences.json", "readme.md")),
    )
    mods = json.loads((profile / "zen-themes.json").read_text())
    run.check("zen-themes.json lists it, enabled", mods.get(MOD_ID, {}).get("enabled") is True, mods)
    sheet = (profile / "chrome" / "zen-themes.css").read_text()
    run.check("zen-themes.css carries its style", (ROOT / "chrome.css").read_text() in sheet)

    proc, m, log = start_zen(args, profile, "zen.log")
    run.m = m
    try:
        base, small = scenario(run, args, urls, profile)
    finally:
        stop_zen(proc, m, log, graceful=True)

    print("7. Settings survive a restart")
    proc, m, log = start_zen(args, profile, "zen-restart.log")
    run.m = m
    try:
        m.wait(MOD_ACTIVE, message="the mod's style")
        m.wait(PAGES_LOADED, [t for t, _ in PAGES], timeout=20, message="restored pages")
        restarted = run.measure()
        run.check(
            "the tabs come back with the same sizes",
            [round(t["bgHeight"], 1) for t in restarted["tabs"]] == [round(t["bgHeight"], 1) for t in small["tabs"]]
            and all(close(t["fontSize"], 12) for t in restarted["tabs"]),
            (restarted["tabs"], small["tabs"]),
        )

        print("8. Emptying the fields brings Zen's look back")
        m.js(OPEN_SETTINGS)
        m.wait(SETTINGS_FIELDS, list(PROPERTY.values()), timeout=20, message="the settings page")
        run.type_settings({key: "" for key in PROPERTY})
        m.js(CLOSE_SETTINGS)
        cleared = run.measure()
        run.check("tabs measure as without the mod", same_geometry(base, cleared), (base, cleared))
    finally:
        stop_zen(proc, m, log, graceful=True)

    print("9. Uninstall")
    m = None
    prefs_js = profile / "prefs.js"
    prefs_js.write_text(prefs_js.read_text() + f'user_pref("{PROPERTY["font-size"]}", "15px");\n')
    code, output = run_installer(profile, "--uninstall")
    run.check("install.sh --uninstall succeeds", code == 0, output)
    run.check("the mod's folder is gone", not folder.exists())
    mods = json.loads((profile / "zen-themes.json").read_text())
    run.check("zen-themes.json no longer lists it", MOD_ID not in mods, mods)
    sheet = (profile / "chrome" / "zen-themes.css").read_text()
    run.check("zen-themes.css no longer carries its style", "--zen-link-size-" not in sheet)
    run.check("its settings are gone from prefs.js", f'"{MOD_ID}.' not in prefs_js.read_text())

    print(f"\nscreenshots and logs: {args.out}")
    if run.failures:
        print(f"{len(run.failures)} check(s) failed")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
