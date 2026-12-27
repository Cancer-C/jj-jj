import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

UPSTREAM_URLS = [
    "https://raw.githubusercontent.com/HyperCN/TVBox/main/18.json",
    "https://v6.gh-proxy.org/https://raw.githubusercontent.com/Dong-learn9/TVBox-zyjk/main/19.json",
    "https://v6.gh-proxy.org/https://raw.githubusercontent.com/Dong-learn9/TVBox-zyjk/main/js.json",
    "https://v6.gh-proxy.org/https://raw.githubusercontent.com/c120487/00/main/vip.json",
    "https://v6.gh-proxy.org/https://raw.githubusercontent.com/c120487/00/main/00tvx1c.txt",
]

UPSTREAM_REPOS = [
    ("copilot29999", "huangmao-drama"),
]

BASE_FILE = Path("18.json")
OUT_MAIN = Path("18.json")
OUT_EXPANDED = Path("18_all_alive.json")

TIMEOUT = 10
MAX_WORKERS = 16
KEEP_SOFT_OK = True          # 保留“能打开但暂时空列表/非标准 JSON”的源
EXPAND_URLS_LIMIT = 50       # 多仓展开上限（之前太小会漏源）
MIN_KEEP_FALLBACK = 1

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def fetch_text(url: str, timeout: int = TIMEOUT) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore").lstrip("\ufeff")


def strip_json_comments(text: str) -> str:
    text = re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return text.strip()


def discover_repo_jsons(owner: str, repo: str) -> list[str]:
    urls = []
    api = f"https://api.github.com/repos/{owner}/{repo}/contents"
    try:
        items = json.loads(fetch_text(api, timeout=10))
        if isinstance(items, list):
            for it in items:
                name = (it.get("name") or "").lower()
                if it.get("type") == "file" and name.endswith((".json", ".txt")):
                    if it.get("download_url"):
                        urls.append(it["download_url"])
    except Exception as e:
        print(f"[WARN] 扫描 {owner}/{repo} 失败: {e}")
    return urls


def extract_sites_from_url(url: str, depth: int = 0) -> list[dict]:
    if depth > 2:
        return []
    sites = []
    try:
        raw = strip_json_comments(fetch_text(url, timeout=12))
        data = json.loads(raw)
        if isinstance(data, dict):
            if isinstance(data.get("sites"), list):
                print(f"[FETCH] 单仓 {url} -> {len(data['sites'])} 条")
                sites.extend(data["sites"])
            if isinstance(data.get("urls"), list):
                subs = data["urls"][:EXPAND_URLS_LIMIT]
                print(f"[FETCH] 多仓 {url} -> 展开 {len(subs)}/{len(data['urls'])} 个子源")
                for sub in subs:
                    sub_url = (sub.get("url") or "").strip()
                    if sub_url.startswith("http"):
                        sites.extend(extract_sites_from_url(sub_url, depth + 1))
    except Exception as e:
        print(f"[WARN] 拉取失败 {url}: {e}")
    return sites


def load_candidates() -> list[dict]:
    candidates = []
    if BASE_FILE.exists():
        try:
            old = json.loads(strip_json_comments(BASE_FILE.read_text(encoding="utf-8")))
            if isinstance(old.get("sites"), list):
                candidates.extend(old["sites"])
        except Exception as e:
            print(f"[WARN] 读取现有 18.json 失败: {e}")

    urls = list(UPSTREAM_URLS)
    for owner, repo in UPSTREAM_REPOS:
        urls.extend(discover_repo_jsons(owner, repo))

    for u in dict.fromkeys(urls):
        candidates.extend(extract_sites_from_url(u))

    dedup = {}
    for s in candidates:
        if not isinstance(s, dict):
            continue
        api = (s.get("api") or "").strip()
        if not api.startswith(("http://", "https://")):
            continue
        ext = str(s.get("ext") or "").strip()
        stype = s.get("type", 1)
        key = f"{stype}|{api.rstrip('/').lower()}|{ext.lower()}"
        if key not in dedup:
            dedup[key] = s
    return list(dedup.values())


def probe_url_alive(url: str) -> bool:
    try:
        txt = fetch_text(url, timeout=TIMEOUT)
        return len(txt.strip()) > 0
    except Exception:
        return False


def test_site(site: dict) -> tuple[str, int, dict]:
    """
    返回状态：
    - STRICT_OK: 接口有真实列表/脚本内容
    - SOFT_OK: 站点/入口能打开，但接口空列表或非标准结构
    - DROP: 打不开/超时/报错
    """
    api = (site.get("api") or "").strip()
    stype = site.get("type", 1)
    ext = str(site.get("ext") or "").strip()
    t0 = time.time()

    if stype == 3:
        api_ok = probe_url_alive(api)
        ext_ok = probe_url_alive(ext) if ext.startswith(("http://", "https://")) else True
        ms = int((time.time() - t0) * 1000)
        if api_ok and ext_ok:
            return "STRICT_OK", ms, site
        if api_ok or ext_ok:
            return "SOFT_OK", ms, site
        return "DROP", -1, site

    if stype == 4:
        ok = probe_url_alive(api)
        return ("STRICT_OK" if ok else "DROP"), int((time.time() - t0) * 1000), site

    # type 0 / 1 采集接口：先测 videolist，再测 list 兜底
    for ac in ("ac=videolist&pg=1", "ac=list&pg=1"):
        sep = "&" if "?" in api else "?"
        url = f"{api}{sep}{ac}"
        try:
            raw = strip_json_comments(fetch_text(url, timeout=TIMEOUT))
            data = json.loads(raw)
            items = data.get("list")
            if isinstance(items, list) and len(items) > 0:
                return "STRICT_OK", int((time.time() - t0) * 1000), site
            if isinstance(data, dict) and ("list" in data or "class" in data):
                return "SOFT_OK", int((time.time() - t0) * 1000), site
        except Exception:
            continue

    # 域名本身能打开也算软存活（防海外节点误杀）
    if probe_url_alive(api):
        return "SOFT_OK", int((time.time() - t0) * 1000), site
    return "DROP", -1, site


def main():
    candidates = load_candidates()
    print(f"去重后待测活总数: {len(candidates)}")

    strict_list, soft_list = [], []
    stats = {"STRICT_OK": 0, "SOFT_OK": 0, "DROP": 0}

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(test_site, s) for s in candidates]
        for fut in as_completed(futures):
            status, ms, site = fut.result()
            stats[status] += 1
            print(f"[{status} {ms}ms] {site.get('name')} -> {site.get('api')}")
            if status == "STRICT_OK":
                strict_list.append((ms, site))
            elif status == "SOFT_OK":
                soft_list.append((ms, site))

    print(f"统计: STRICT_OK={stats['STRICT_OK']}, SOFT_OK={stats['SOFT_OK']}, DROP={stats['DROP']}")

    combined = strict_list + (soft_list if KEEP_SOFT_OK else [])
    if len(combined) < MIN_KEEP_FALLBACK:
        print("[ABORT] 可用站点过少，保留原 18.json。")
        return

    combined.sort(key=lambda x: (
        0 if str(x[1].get("api", "")).startswith("https://") else 1,
        x[0] if x[0] >= 0 else 99999,
    ))
    all_sites = [s for _, s in combined]

    strict_list.sort(key=lambda x: (
        0 if str(x[1].get("api", "")).startswith("https://") else 1,
        x[0] if x[0] >= 0 else 99999,
    ))
    main_sites = [s for _, s in strict_list] or all_sites

    OUT_MAIN.write_text(json.dumps({"sites": main_sites}, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_EXPANDED.write_text(json.dumps({"sites": all_sites}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {OUT_MAIN} ({len(main_sites)} 条) 与 {OUT_EXPANDED} ({len(all_sites)} 条)")


if __name__ == "__main__":
    main()
