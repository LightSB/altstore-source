#!/usr/bin/env python3
"""Merge several AltStore/SideStore sources into one deduplicated source.

- Dedupe key: bundleIdentifier (case-insensitive). Variants with different
  bundle IDs (e.g. Provenance vs Provenance Alpha) are kept separately.
- App metadata: pick the richest entry (clear Chinese subtitle, screenshots,
  description), not just the first one seen.
- Versions: union of every source's versions, deduped by
  version+build+download URL, newest first. Direct upstream URLs are
  preferred over gh-proxy wrapped ones in source.json; source-proxy.json
  wraps GitHub URLs with gh-proxy for faster downloads in mainland China.
"""
import csv
import json
import re
import sys
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"

SOURCES = [
    ("FantasyPicks", "https://yescomputer.github.io/FantasyPicks/source.json"),
    ("AltGallery", "https://raw.githubusercontent.com/bebound/AltGallery/master/all-apps-proxy.json"),
    ("Laincat 工具箱", "https://cnb.cool/laincat/AltStore/-/git/raw/main/apps.json"),
    ("Kevin's GitHub Sideload Source", "https://kb01111.github.io/Sideload-Sources/source.json"),
]

SOURCE_NAME = "期待遇见光的源"
SOURCE_ID = "io.github.lightsb.altstore-source"
PROXY = "https://gh-proxy.com/"

GENERIC_SUBTITLE = re.compile(
    r"^(影音娱乐|实用工具|阅读|插画|游戏|其他)\s*·|Community-maintained", re.I
)
CJK = re.compile(r"[\u4e00-\u9fff]")

FEATURED_CANDIDATES = [
    "cz.kolbi.wqfiles",          # WQ Files
    "thewonderofyou.Feather",    # Feather
    "com.kdt.livecontainer",     # LiveContainer
    "com.stik.stikdebug",        # StikDebug
    "dev.huichen.atlas",         # Account Atlas
    "app.local.iPadn",           # iPadn
    "com.linkpass888.airbeep",   # AirBeep
    "app.aidoku.Aidoku",         # Aidoku
    "com.example.piliplus",      # PiliPlus
    "org.ppsspp.ppsspp",         # PPSSPP
    "com.utmapp.UTM-SE",         # UTM SE
    "com.lollipopkit.toolbox",   # ServerBox
]


def fetch(name, url):
    req = urllib.request.Request(url, headers={"User-Agent": "LightSB-source-merger/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    (RAW / f"{name}.json").write_bytes(data)
    return json.loads(data)


def strip_proxy(url):
    if isinstance(url, str) and url.startswith(PROXY):
        return url[len(PROXY):]
    return url


def add_proxy(url):
    if isinstance(url, str) and re.match(r"https://(github\.com|raw\.githubusercontent\.com)/", url):
        return PROXY + url
    return url


def parse_date(s):
    if not s:
        return datetime.min.replace(tzinfo=timezone.utc)
    s = str(s).strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d"):
        try:
            dt = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.min.replace(tzinfo=timezone.utc)


def entry_score(app):
    score = 0
    sub = app.get("subtitle") or ""
    if sub and not GENERIC_SUBTITLE.search(sub):
        score += 4
        if CJK.search(sub):
            score += 3
    if app.get("screenshots"):
        score += 2
    desc = app.get("localizedDescription") or ""
    score += min(len(desc) // 80, 3)
    if app.get("iconURL"):
        score += 1
    if app.get("developerName"):
        score += 1
    if app.get("appPermissions"):
        score += 1
    return score


def collect_versions(app):
    out = []
    for v in app.get("versions") or []:
        if v.get("downloadURL"):
            out.append(v)
    if not out and app.get("downloadURL"):
        out.append({
            "version": app.get("version"),
            "buildVersion": app.get("buildVersion"),
            "date": app.get("versionDate"),
            "localizedDescription": app.get("versionDescription"),
            "downloadURL": app.get("downloadURL"),
            "size": app.get("size"),
            "minOSVersion": app.get("minOSVersion"),
        })
    return out


def norm_version(v):
    url = strip_proxy(v.get("downloadURL") or "")
    return {
        "version": str(v.get("version") or ""),
        **({"buildVersion": str(v["buildVersion"])} if v.get("buildVersion") else {}),
        "date": str(v.get("date") or "")[:10] or None,
        "localizedDescription": v.get("localizedDescription") or "",
        "downloadURL": url,
        "size": int(v["size"]) if str(v.get("size") or "").isdigit() else v.get("size"),
        "minOSVersion": str(v.get("minOSVersion") or "") or None,
        "_sort": parse_date(v.get("date")),
    }


CATEGORY_RULES = [
    ("成人向", r"18\+|成人|hentai|insav|avplay"),
    ("沙盒逃逸与系统工具", r"erosion|gestalt|wq ?files|wqguard|wqmanager|wqtoolkit|escape|airbeep|aircard|facet|liquid ?glass|hermes|微信实验室|wclab|虚拟定位|location|roam|locus|wrappin|电池|充电功率|process monitor|高刷|carplay|壁纸|posterboard|通话录音提示音|钱包卡|锁屏"),
    ("侧载签名与 IPA 工具", r"altstore|sidestore|feather|ksign|sayosign|livecontainer|lbox|asspp|dlipa|getipa|ipadn|ipa watch|modmyipa|azula|debtoipa|appdb|3ufpsync|ryuksign|sideinstaller|签名|侧载|ipa|app store 历史|历史版本下载|解密"),
    ("模拟器、虚拟机与跨系统", r"模拟器|emulator|delta|provenance|manic|ppsspp|dolphin|armsx|psx3|s2arm|pojav|minecraft|utm|andarium|husk|henge|linux|ish|swipterm|madeira|playport|ideck|windows 游戏|windows games|android on|安卓|macos|虚拟机|pocket8|sameboy|icube|ifly|switch"),
    ("AI、开发、远程与服务器", r"\bai\b|kelivo|off grid|conduit|poki|luker|opencode|code app|nyxian|swipt|serverbox|服务器|ssh|远程|twin ?desk|parsec|airhand|screen sharing|ghost remote|orca|dylix|自动化|下载管理器|gopeed|fluxdown|itorrent|qbit|bt 下载"),
    ("影音、漫画与阅读", r"漫画|manga|comic|anime|番剧|追番|bilibili|哔哩|直播|live|音乐|music|spotube|melox|kumone|youtube|iptv|jellyfin|emby|影视|短剧|阅读|reader|小说|电子书|有声书|播放器|视频"),
    ("第三方与改版客户端", r"twitter|neofreebird|instagram|telegram|discord|twitch|apollo|reddit|douyin|抖音|知乎|贴吧|虎扑|linux\.do|fluxdo|v2ex|hackers|酷安|coolapk|pixiv|第三方|改版|客户端"),
    ("游戏", r"游戏|game|大富翁|rush hours|flappy|osu|pokemmo|vcmi|oldos|经典 ios"),
]


def classify(app):
    text = f"{app.get('name','')} {app.get('subtitle','')}".lower()
    for cat, pat in CATEGORY_RULES:
        if re.search(pat, text, re.I):
            return cat
    return "日常工具与其他"


def main():
    RAW.mkdir(exist_ok=True)
    merged = {}          # bundle lower -> record
    per_source_counts = {}
    for src_name, url in SOURCES:
        data = fetch(src_name, url)
        apps = data.get("apps") or []
        per_source_counts[src_name] = len(apps)
        for app in apps:
            bundle = (app.get("bundleIdentifier") or "").strip()
            if not bundle:
                continue
            key = bundle.lower()
            rec = merged.setdefault(key, {
                "best": None, "best_score": -1, "sources": [], "versions": {},
            })
            if src_name not in rec["sources"]:
                rec["sources"].append(src_name)
            score = entry_score(app)
            if score > rec["best_score"]:
                rec["best"], rec["best_score"] = app, score
            for v in collect_versions(app):
                nv = norm_version(v)
                if not nv["downloadURL"]:
                    continue
                vkey = (nv["version"], nv.get("buildVersion", ""), nv["downloadURL"])
                old = rec["versions"].get(vkey)
                if old is None or len(nv["localizedDescription"]) > len(old["localizedDescription"]):
                    rec["versions"][vkey] = nv

    apps_out = []
    for rec in merged.values():
        best = rec["best"]
        versions = sorted(rec["versions"].values(), key=lambda v: v["_sort"], reverse=True)
        if not versions:
            continue
        for v in versions:
            v.pop("_sort", None)
            v["date"] = v["date"] or "2026-01-01"
            if v["size"] is None:
                v.pop("size")
            if not v["minOSVersion"]:
                v.pop("minOSVersion")
        tint = str(best.get("tintColor") or "#3B82F6")
        if not tint.startswith("#"):
            tint = "#" + tint
        category = best.get("category") or "utilities"
        if category == "social-networking":
            category = "social"
        perms = best.get("appPermissions") or {}
        if not isinstance(perms, dict):
            perms = {}
        privacy = perms.get("privacy")
        app_permissions = {
            "entitlements": perms.get("entitlements") or [],
            "privacy": privacy if isinstance(privacy, dict) else {},
        }
        latest = versions[0]
        app = {
            "name": best.get("name") or best.get("bundleIdentifier"),
            "bundleIdentifier": best.get("bundleIdentifier"),
            "developerName": best.get("developerName") or "",
            "subtitle": best.get("subtitle") or "",
            "localizedDescription": best.get("localizedDescription") or "",
            "iconURL": strip_proxy(best.get("iconURL") or ""),
            "tintColor": tint,
            "category": category,
            "screenshots": [strip_proxy(s) for s in (best.get("screenshots") or []) if isinstance(s, str)],
            "appPermissions": app_permissions,
            "versions": versions,
            # legacy fields for older clients
            "version": latest["version"],
            "versionDate": latest["date"],
            "versionDescription": latest["localizedDescription"],
            "downloadURL": latest["downloadURL"],
            "size": latest.get("size"),
            "minOSVersion": latest.get("minOSVersion"),
            "_sources": rec["sources"],
            "_category_cn": classify(best),
        }
        apps_out.append(app)

    apps_out.sort(key=lambda a: a["name"].lower())
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    featured = [b for b in FEATURED_CANDIDATES
                if any(a["bundleIdentifier"].lower() == b.lower() for a in apps_out)]

    def build(proxy):
        apps = []
        for a in apps_out:
            a = {k: v for k, v in a.items() if not k.startswith("_")}
            if proxy:
                a = json.loads(json.dumps(a))
                a["iconURL"] = add_proxy(a["iconURL"])
                a["screenshots"] = [add_proxy(s) for s in a["screenshots"]]
                a["downloadURL"] = add_proxy(a["downloadURL"])
                for v in a["versions"]:
                    v["downloadURL"] = add_proxy(v["downloadURL"])
            apps.append(a)
        return {
            "name": SOURCE_NAME + ("（代理加速版）" if proxy else ""),
            "identifier": SOURCE_ID + (".proxy" if proxy else ""),
            "subtitle": f"四源去重合并 · {len(apps)} 款 iOS 侧载应用",
            "description": (
                "由 AltGallery、Laincat 工具箱、Kevin's GitHub Sideload Source、FantasyPicks "
                "四个公开源去重合并而成，按 Bundle ID 去重，版本取各源并集。"
                "IPA 均直链原作者发布地址，本源不托管、不重打包任何应用文件。"
                "多数为未签名 IPA，需用自己的证书签名安装；部分应用需要 JIT 或特殊权限。"
                + ("此为代理加速版，GitHub 链接经 gh-proxy 转发。" if proxy else "")
            ),
            "iconURL": "https://github.com/LightSB.png",
            "website": "https://github.com/LightSB",
            "tintColor": "#3B82F6",
            "featuredApps": featured,
            "apps": apps,
            "news": [{
                "title": f"源已更新：{len(apps)} 款应用（{today}）",
                "identifier": f"update-{today}",
                "caption": "四源去重合并，版本为各源并集。IPA 直链原作者，本源不托管文件。",
                "date": today,
                "tintColor": "#3B82F6",
                "notify": False,
            }],
        }

    (ROOT / "source.json").write_text(
        json.dumps(build(False), ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "source-proxy.json").write_text(
        json.dumps(build(True), ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- human-readable deduplicated list ----
    total_raw = sum(per_source_counts.values())
    by_cat = defaultdict(list)
    for a in apps_out:
        by_cat[a["_category_cn"]].append(a)
    order = [c for c, _ in CATEGORY_RULES] + ["日常工具与其他"]
    lines = [
        f"# {SOURCE_NAME} · 去重完整清单",
        "",
        f"更新日期：{today}（UTC）",
        "",
        "## 合并结果",
        "",
        "| 来源 | 条目数 |",
        "| --- | ---: |",
    ]
    for name, _ in SOURCES:
        lines.append(f"| {name} | {per_source_counts[name]} |")
    lines += [
        f"| **合计** | **{total_raw}** |",
        f"| **按 Bundle ID 去重后** | **{len(apps_out)}** |",
        f"| 去掉的重复条目 | {total_raw - len(apps_out)} |",
        "",
        "说明：同名不同 Bundle ID 的变体（如 Provenance 与 Provenance Alpha、"
        "LiveContainer 与 LiveContainer+SideStore）视为不同应用保留。"
        "每个应用的版本是各源版本的并集，最新版排在最前。"
        "IPA 均直链原作者发布地址，本清单不托管文件。",
        "",
        "## 分类统计",
        "",
        "| 分类 | 数量 |",
        "| --- | ---: |",
    ]
    for cat in order:
        if by_cat.get(cat):
            lines.append(f"| {cat} | {len(by_cat[cat])} |")
    for cat in order:
        items = by_cat.get(cat) or []
        if not items:
            continue
        lines += ["", f"## {cat}（{len(items)}）", "",
                  "| 应用 | 用途 | 最新版本 | 最低 iOS | 出现在几个源 |",
                  "| --- | --- | --- | --- | ---: |"]
        for a in sorted(items, key=lambda x: x["name"].lower()):
            sub = (a["subtitle"] or "").replace("|", "／")
            lines.append(
                f"| {a['name']} | {sub} | {a['version']} | "
                f"{a.get('minOSVersion') or '-'} | {len(a['_sources'])} |")
    (ROOT / "清单.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    with open(ROOT / "清单.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["应用", "Bundle ID", "分类", "用途", "开发者", "最新版本",
                    "最低iOS", "大小(字节)", "下载链接", "来源"])
        for a in apps_out:
            w.writerow([a["name"], a["bundleIdentifier"], a["_category_cn"],
                        a["subtitle"], a["developerName"], a["version"],
                        a.get("minOSVersion") or "", a.get("size") or "",
                        a["downloadURL"], "、".join(a["_sources"])])

    # ---- validation ----
    bundles = [a["bundleIdentifier"].lower() for a in apps_out]
    assert len(bundles) == len(set(bundles)), "duplicate bundle IDs remain"
    bad = [a["name"] for a in apps_out
           if not a["name"] or not a["downloadURL"].startswith("http")]
    print(json.dumps({
        "per_source": per_source_counts,
        "total_raw": total_raw,
        "unique_apps": len(apps_out),
        "duplicates_removed": total_raw - len(apps_out),
        "categories": {c: len(by_cat[c]) for c in order if by_cat.get(c)},
        "featured_found": featured,
        "apps_missing_download": bad,
        "source_json_kb": (ROOT / "source.json").stat().st_size // 1024,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
