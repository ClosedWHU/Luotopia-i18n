#!/usr/bin/env python3
"""Detect "filler" translations and duplicated keys in the Luotopia ARB files.

Two classes of filler are forbidden:

1. English filler — a translated locale whose value is a verbatim copy of the
   English template (en.arb).
2. Simplified-Chinese filler — a Traditional locale (zh_Hant / yue_Hant) whose
   value is a verbatim copy of the Simplified reference (zh.arb) and contains
   simplified-only glyphs. yue_Hans (Cantonese in simplified script) is not
   checked: formal written Cantonese legitimately uses Standard Written
   Chinese, so equality with Mandarin is not, by itself, filler.

A catalog must also define every key once. JSON keeps only the last
definition, so a key that arrives twice — added by hand, or repeated by a
Weblate export — silently drops a translation. Every catalog is checked for
that in both modes: it costs one read per file, and a duplicate is never only
the business of the commit that happens to touch that key.

Some values legitimately keep the same spelling everywhere: the Latin loanwords
and technical terms listed in KEEP_VALUES (mirrored from the ``@@keep-english``
policy note), brand names, currency codes, units, OS names, build channels,
URLs, and placeholder-only format strings. A value in that set is not flagged;
everything else must be translated.

Usage:
    check_i18n.py            # check every locale
    check_i18n.py --staged   # check only keys added/changed in the index
                             # (what the pre-commit hook runs)

Exit code: 0 clean, 1 filler or a duplicated key found.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ARB_DIR = Path(__file__).resolve().parent.parent

TEMPLATE = "en"
SIMPLIFIED = "zh"
TRANSLATED_LOCALES = [
    "es", "fr", "ja", "ko", "pt", "ru", "vi", "zh", "zh_Hant", "yue_Hans",
    "yue_Hant",
]
TRADITIONAL_LOCALES = {"zh_Hant", "yue_Hant"}

# Values whose English spelling is correct in every locale. Mirrors the
# ``@@keep-english`` note: Latin loanwords / technical terms, brand names,
# currency codes, units, OS names, build channels, URLs, and format-only
# templates. Kept as exact strings so the check never guesses.
KEEP_VALUES = {
    # @@keep-english loanwords / technical terms
    "Total", "Original", "Manual", "Campus", "Audio", "Info", "Distance",
    "Status", "Date", "Version", "Type", "Source", "Forum", "Messages",
    "Notifications", "Session", "Mobile", "Architecture", "Documents",
    "Images", "Karma", "Delta", "Regular", "Error", "General",
    "Auto", "Satellite", "Patient", "Instructions", "Minute", "Video",
    "Email", "Sem", "Agenda", "min",
    # App / product / provider brand forms
    "Luotopia", "Neo School", "Shiguang", "Starlink", "Chaoxing", "Zhihui Luojia",
    "Budao Lepao", "Huawei Watch", "MiSans", "Google Noto Sans", "aTrust VPN",
    "WeChat Pay", "Alipay", "UnionPay", "CERNET", "China Telecom",
    "China Unicom", "China Mobile", "Moonshot (Moonshot AI)",
    "Zhipu AI (GLM)", "Baidu Qianfan", "Alibaba Tongyi Qianwen",
    "Tencent Hunyuan", "01.AI (Yi)", "Baichuan AI", "Gemini", "Anthropic",
    "OpenAI Completion", "OpenAI Response", "TinyFish", "Open-Meteo",
    "AccuWeather", "Nominatim", "China Weather Net", "WHU Safe Pay",
    "Little Yellow", "Little Green", "Feng Garden", "Gui Garden",
    "Mei Garden", "WHU", "Wakeup", "Wakeup CSV", "CS易办", "CS Yiban", "Ham",
    # Acronyms / tokens / units
    "VPN", "AI", "IP", "MAC", "ID", "OK", "MCP", "OpenID", "FAQ", "AED",
    "Passkey", "token", "Bearer token", "Top P", "AQI", "PM2.5", "PM10", "CO", "NO₂",
    "SO₂", "O₃", "µg/m³", "GPA", "GP", "WHU GPA", "Lv", "SHA-256",
    "Streamable HTTP", "stts", "Root / jailbreak",
    # OS names / build channels / colors
    "Linux", "macOS", "Windows", "Alpha", "Beta", "Stable", "Indigo",
    # Single-word loanwords / admin & dev terms whose English spelling is
    # correct across the supported languages (kept to avoid false positives).
    # "Dose" and "Injection" are the correct French/Portuguese spellings too
    # (Latin medical loanwords), so fr/pt legitimately equal the template.
    "Dose", "Injection", "Longitude", "Latitude", "Machines",
    # Map-provider names and data-format labels retain their official spelling.
    "Tencent Maps", "Baidu Maps", "Amap", "JSON",
    # These words have the same established spelling in the affected Romance
    # locales and are translated where their inflection differs.
    "Visible", "Urgent", "Note", "Destination",
    "Latitude {lat}, longitude {lon}",
    # Placeholder-only format string, identical in every locale by design.
    "+{delay} · {dose}",
    "Auth Epoch", "Logs", "Pause", "Bio", "Spam", "Webmail", "QR code",
    "Check-in", "Local", "Cloud", "Message…", "Menu", "Quiz", "Photo",
    "Volume", "Transport", "Description", "Classification", "Publication",
    # "Promotion(s)", "Certification(s)" and "Editor" are the correct French /
    # Spanish / Portuguese spellings too (Latin loanwords), so those locales
    # legitimately equal the template.
    "Promotion", "Promotions", "Certifications", "Editor",
    "Discussion", "Administration", "Target", "Reason", "Job",
    "Inactive", "Active", "Correct", "Point", "Escalator", "Permanent",
    "Maximum", "Minimum", "Points", "Cadence", "Distance (km)", "Microphone",
    "Photos", "Assistant", "Conversations", "Important", "No", "—",
    "Appeal", "Appealed", "Decision", "Dismiss", "Impersonation", "Pending",
    "Resolved",
    # URLs
    "https://ca.whu.edu.cn/index.html",
    "https://mcp.example.com/mcp",
    "https://example.com/wallpaper.jpg",
    "ip-api.com",
    # Placeholder-only format strings, units, times, dates and symbols
    "{count} sections", "{count} questions", "Quota",
    "{count} machines", "{station} · Machines", "{minutes} minutes · {status}",
    "{rating} / 5", "{price} CNY", "{amount} CNY",
    "{value} CNY", "{lowPrice}-{highPrice} CNY", "~{meters}m",
    "{minutes} min", "{minute} min", "{hour} h", "Sem {s}", "{value}%",
    "{month}/{day}", "{day} - {endDay}", "{start} - {end}",
    "{from} - {to}", "{building} - {room}", "{type} · {venue}",
    "{page} · {tab}",
    "{condition} · {minTemp}°/{maxTemp}°", "{city} · {source} · {date}",
    "[{covers}] {prompt}", "SHA-256: {checksum}", "GPA: {gpa}",
    "GP {point}", "AQI {value}", "Worker {index}", "Video {index}",
    "Lv{level} · {title}", "Lv{level} · {karma} Karma", "Lv{level}",
    "{failed}: {error}", "{month} {year}", "{year}", "{weekday}", "Total {value}",
    "{count} messages", "08:00", "10:00", "14:00", "9/22-9/28",
    "15 min", "30 min", "15 minutes", "30 minutes", "~", "–", ", ",
}

# Keys whose Simplified Chinese spelling is also correct in Traditional and
# Cantonese (brand names whose glyphs do not differ between scripts).
KEEP_CHINESE_SAME = {
    "appTitle",
    "campusAppZhihuiLuojia",
}

# Simplified-only glyphs that have a distinct Traditional form. A Traditional
# locale (zh_Hant / yue_Hant) copying the Simplified reference is only flagged
# when one of these is present, so strings whose characters are identical in
# both scripts (e.g. 刷新投稿, 设置) are not false-flagged.
SIMPLIFIED_ONLY = set(
    "们个这说问见发现时开关门电车长让动应还进经结级线钟铁钱纸论议记讲语认识设备试请读调谁该书东华亚么义乡买卖卫历压参双变号叶吗员图处复头实宝审尽层岁广应厂库庆开张强录归当彻径术积织组练给红细绝继绪续网罗聪联胜脑脚脸腾营获蓝药艺苏观觉规视触计订讨证译诗话诸课谈谢谓负账货责质费赚贺资赋购贷贸赶赵达迁过还远违运连迟选逻遗邮邻郑邓银镜闻阅闪闭队阳阴阵页项预领颜题频颗额风飞饮饭饰饱驾驶马鱼鸟龙龟"
)

_META_RE = re.compile(r"^@")


def _load(locale: str) -> dict:
    with (ARB_DIR / f"{locale}.arb").open(encoding="utf-8") as handle:
        return json.load(handle)


def _duplicate_keys(locale: str) -> list[str]:
    """Top-level keys [locale] defines more than once, in order of appearance.

    ``object_pairs_hook=list`` hands over the entries as written instead of
    the dict a plain load builds, which is where the earlier definitions
    would already be gone.
    """
    seen: set[str] = set()
    duplicates: list[str] = []
    with (ARB_DIR / f"{locale}.arb").open(encoding="utf-8") as handle:
        for key, _value in json.load(handle, object_pairs_hook=list):
            if key in seen and key not in duplicates:
                duplicates.append(key)
            seen.add(key)
    return duplicates


def _values(data: dict) -> dict[str, str]:
    return {
        key: value
        for key, value in data.items()
        if isinstance(value, str) and not _META_RE.match(key)
    }


def _is_cjk(value: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in value)


def check_locale(
    locale: str,
    template: dict[str, str],
    simplified: dict[str, str],
    locale_values: dict[str, str],
    keys: set[str] | None,
) -> list[str]:
    violations: list[str] = []
    scope = keys if keys is not None else set(locale_values)

    if locale in TRADITIONAL_LOCALES:
        for key in scope:
            if key not in locale_values or key not in simplified:
                continue
            if key in KEEP_CHINESE_SAME:
                continue
            value = locale_values[key]
            if value != simplified[key] or not _is_cjk(value):
                continue
            # Only flag when a simplified-only glyph is present, so strings
            # whose glyphs are identical in both scripts (全部, 设置) are not
            # false-flagged.
            if not any(ch in SIMPLIFIED_ONLY for ch in value):
                continue
            violations.append(
                f"{locale}.arb: {key} copies Simplified Chinese "
                f"({simplified[key]!r})"
            )
    for key in scope:
        if key not in locale_values or key not in template:
            continue
        value = locale_values[key]
        if value == template[key] and value not in KEEP_VALUES:
            violations.append(
                f"{locale}.arb: {key} copies English ({template[key]!r})"
            )
    return violations


def staged_keys() -> dict[str, set[str]]:
    """Map locale -> keys added or changed in the index, from the staged diff."""
    result: dict[str, set[str]] = {}
    proc = subprocess.run(
        ["git", "diff", "--cached", "--", "*.arb"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ARB_DIR,
    )
    if proc.returncode != 0:
        print("check_i18n: git diff failed; falling back to full check",
              file=sys.stderr)
        return {}

    current = None
    for line in proc.stdout.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
            if path.endswith(".arb"):
                current = Path(path).stem
                result.setdefault(current, set())
        elif line.startswith("+") and not line.startswith("+++") and current:
            match = re.match(r'\+\s*"([^"]+)"\s*:', line)
            if match:
                result[current].add(match.group(1))
    return result


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    template = _values(_load(TEMPLATE))
    simplified = _values(_load(SIMPLIFIED))

    duplicates = [
        f"{locale}.arb: {key} is defined more than once "
        f"(only the last definition takes effect)"
        for locale in sorted({TEMPLATE, *TRANSLATED_LOCALES})
        for key in _duplicate_keys(locale)
    ]
    if duplicates:
        print("check_i18n: duplicated keys detected:")
        for line in duplicates:
            print(f"  {line}")
        print(
            "check_i18n: keep one definition per key. The last one is the one "
            "in effect; drop the others."
        )
        return 1

    staged_mode = "--staged" in sys.argv
    staged = staged_keys() if staged_mode else {}
    if staged_mode and not staged:
        print("check_i18n: no staged ARB changes")
        return 0

    violations: list[str] = []
    for locale in TRANSLATED_LOCALES:
        keys = staged.get(locale) if staged else None
        if staged and keys is None:
            continue
        violations.extend(
            check_locale(
                locale,
                template,
                simplified,
                _values(_load(locale)),
                keys,
            )
        )

    if violations:
        print("check_i18n: filler translations detected:")
        for line in violations:
            print(f"  {line}")
        print(
            "check_i18n: translate these instead of copying English / "
            "Simplified Chinese (see the @@keep-english note in each ARB)."
        )
        return 1

    print("check_i18n: " + ("no filler in staged changes" if staged else "clean"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
