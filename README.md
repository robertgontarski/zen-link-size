# Zen Link Size

[![CI](https://github.com/robertgontarski/zen-link-size/actions/workflows/ci.yml/badge.svg)](https://github.com/robertgontarski/zen-link-size/actions/workflows/ci.yml)
[![License: MPL 2.0](https://img.shields.io/badge/license-MPL--2.0-blue.svg)](LICENSE)

A mod for the [Zen](https://zen-browser.app) browser. It sets the size of the tab titles in the sidebar, the space between tabs and the padding inside them, from Zen's own mod settings.

<p>
  <img src="docs/preview-default.png" width="230" alt="Zen's default tabs: 13.75px titles, 36px tall, 4px apart">
  <img src="docs/preview-large.png" width="230" alt="Larger: 16px titles, 10px between tabs, wider side padding">
  <img src="docs/preview-compact.png" width="230" alt="Compact: 12px titles, tabs touching, little padding">
</p>

Zen's defaults, a larger setup (16px, 10px apart, 3px and 14px padding) and a compact one (12px, no gap, 2px and 6px padding). These are real screenshots, taken by the end-to-end test.

## Settings

*Settings → Zen Mods → Zen Link Size*. Every field takes a CSS length, such as `13px`. An empty field keeps Zen's value, so the mod changes nothing until you fill one in. A change shows up as soon as you leave the field.

| Field | What it changes | Zen's value (macOS) |
| --- | --- | --- |
| Tab title size | font size of the tab titles, folder names included | `13.75px` |
| Space between tabs | the gap between two neighbouring tabs | `4px` |
| Padding above and below the title | the tab's height becomes the title's line plus this padding twice. Empty, Zen's fixed height stays | `36px` tall |
| Padding at the sides of a tab | the space before the icon and after the close button | `8px` |

The settings apply to the pinned and the regular tabs of every space, in the expanded sidebar. Essentials and the collapsed sidebar keep Zen's look. Tabs in a split view take the title size but keep Zen's height, gap and padding, since they sit side by side in one frame.

A title's line is 1.7 times the font size, so with a 13.75px title a tab is about 23.4px tall plus the padding. For tabs as tall as Zen's at that size, use about `6.3px`.

The values are stored in `about:config` as `zen-link-size.font-size`, `zen-link-size.tab-gap`, `zen-link-size.padding-block` and `zen-link-size.padding-inline`.

## With Zen Link Groups

[Zen Link Groups](https://github.com/robertgontarski/zen-link-groups) draws its tree line through the middle of the tab icon (`--zlg-line-x`). When the side padding moves the icon, this mod moves the line and the curve into the last child by the same amount, starting from Zen Link Groups' own value, including one you set in its settings. The gap between tabs does not break the line: Zen keeps the gap inside each tab, so neighbouring tabs still touch.

## Install

The mod is plain CSS, so it runs as a regular Zen mod, with no loader. Until it is in the Zen Mods store, install it from this repository. Requirements: Zen 1.24 or newer, and `python3`. The mod was tested on Zen 1.24.3b (Gecko 160) on macOS.

```sh
git clone https://github.com/robertgontarski/zen-link-size.git
cd zen-link-size

# 1. Quit Zen (Cmd+Q).
./install.sh --dry-run   # optional: shows what would change, changes nothing
./install.sh
# 2. Start Zen and set the sizes in Settings → Zen Mods → Zen Link Size.
```

The installer does what Zen does when it installs a mod from its store:

| Where | What |
| --- | --- |
| `<profile>/chrome/zen-themes/zen-link-size/` | the mod: `chrome.css`, `preferences.json`, `readme.md` |
| `<profile>/zen-themes.json` | the mod's entry in Zen's list of mods |
| `<profile>/chrome/zen-themes.css` | the sheet Zen loads at startup, written again with every enabled mod |

Run it without `sudo`: it writes only to your profile, and files owned by root would be unreadable for Zen, which runs as you. The installer refuses to run as root, and stops with a `chown` command if it finds files of another user from an earlier run.

Zen writes `zen-themes.css` itself only when a mod changes in its settings, so the installer adds the mod to it. Other mods stay as they are, and a mod you switched off stays off after an update.

By default the installer picks the profile this Zen install starts with (`installs.ini`). Point it at another one with `--profile "<profile directory>"`. Only the profile you install into has to be closed; Zen may keep running on other profiles. To update, pull and run `./install.sh` again.

If you install the mod from the Zen Mods store later, uninstall this copy first, or Zen will list the mod twice.

### Uninstall

```sh
./install.sh --uninstall
```

This removes the mod and its settings. You can also remove it in *Settings → Zen Mods*; its settings then stay in `about:config`.

## How it works

- **Settings.** Zen puts every filled-in text setting of a mod on `:root` as a CSS variable, with the dots turned into dashes (`zen-link-size.font-size` → `--zen-link-size-font-size`), and removes it when the field is emptied.
- **Zen's own values.** The tabs read their sizes from Zen's variables: `--tab-min-height`, `--tab-margin-block` (above and below each tab's background) and `--tab-padding-inline`. The mod copies Zen's values on the tab list (`--zls-zen-*`) and overrides the variables on each tab, falling back to the copy when a field is empty. That is why an empty field matches Zen exactly on every platform, without the mod hard-coding Zen's numbers.
- **Where it applies.** Title size is set on the pinned and the regular sections of each space, so tabs, folder names and split views inherit it. The other settings are set on each tab there, apart from the tabs of a split view and the glance preview drawn inside a tab, which keep their own sizes.
- **Zen's rules win.** Zen applies mods below its own styles in the cascade, so Zen's rules beat a mod's whatever their selectors. The mod sets variables where Zen sets none, and uses `!important` in the two places where it has to override Zen: the side margins of the tab background and the start of the reset button of a pinned tab, which Zen ties to the same variable as the gap.

```text
chrome.css          the mod
preferences.json    its settings, as Zen's settings page shows them
theme.json          the mod's manifest (Zen Mods store, Sine)
install.sh          local install, update and uninstall
tools/zen_mods.py   what install.sh does in the profile
test/               tests without a browser, and end to end on a real Zen
```

## Tests

```sh
python3 -I -m unittest discover -s test -p 'test_*.py'    # manifests, stylesheet, installer
python3 -I test/e2e.py --out /tmp/zls-e2e                  # end to end on a real Zen, headless
python3 -I test/e2e.py --zlg ../zen-link-groups --out /tmp/zls-e2e-zlg   # the same, with Zen Link Groups drawn
```

The end-to-end test does not touch your profile or the Zen you have open. It installs the mod with `install.sh` into a temporary profile, starts a second, headless Zen through Marionette and types the settings into the mod's fields on Zen's settings page. It checks that Zen's CSS parser accepts every declaration, then measures the tabs: the same geometry with the mod on and off while the fields are empty, the title size, the height, the gap, the icon's position, Essentials untouched, a folder's name, split view tabs keeping Zen's sizes, Zen Link Groups' line through the icon, the settings after a restart, Zen's look back after emptying the fields, and the uninstall. Sidebar screenshots go to the `--out` directory. With `--headed` you can watch the browser window. It needs only Python 3 (standard library).

CI runs the tests without a browser and lints the installer. The end-to-end test needs macOS with Zen installed, so it runs locally only.

## Known limitations

- The mod follows the variables Zen 1.24 uses for its tabs. A Zen update that renames them can stop a setting from working; empty fields keep working either way.
- Values without a unit (`13` instead of `13px`) are not valid CSS. An invalid title size falls back to Zen's; an invalid gap or padding gives no gap or padding.
- Zen Link Groups starts its line under a parent at 70% of the parent's height, which suits Zen's default tab height. In very short tabs (about 24px) the line starts a few pixels inside the parent's icon.

## License

[MPL-2.0](LICENSE).

This project is not affiliated with Zen Browser.
