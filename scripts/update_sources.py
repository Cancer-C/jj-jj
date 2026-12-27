import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# 1. 上游源列表：可以把你平时找到的公开 JSON 源或仓库 raw 地址填在这里
UPSTREAM_URLS = [
    # 示例：直接填写返回 {"sites": [...]} 的远程地址
    # "https://raw.githubusercontent.com/xxx/xxx/main/18.json",
]

# 2. 本地兜底/固定保留的源（就算上游挂了也会参与测活）
BASE_FILE = Path("18.json")
OUT_FILE = Path("18.json")
TIMEOUT = 6
MAX_WORKERS = 10

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", errors="ignore").lstrip("\ufeff")


def strip_json_comments(text: str) -> str:
    # 兼容部分 TVBox 源里的 // 注释
    return re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE).strip()


def load_candidates() -> list[dict]:
    candidates = []

    # 先读仓库现有的 18.json 作为基础池
    if BASE_FILE.exists():
        try:
            data = json.loads(strip_json_comments(BASE_FILE.read_text(encoding="utf-8")))
            candidates.extend(data.get("sites", []))
        except Exception as e:
            print(f"[WARN] 读取本地 18.json 失败: {e}")

    # 再从上游链接拉取补充
    for url in UPSTREAM_URLS:
        try:
            raw = strip_json_comments(fetch_text(url))
            data = json.loads(raw)
            sites = data.get("sites", [])
            if isinstance(sites, list):
                print(f"[OK] 拉取上游 {url} -> {len(sites)} 条")
                candidates.extend(sites)
        except Exception as e:
            print(f"[FAIL] 拉取上游失败 {url}: {e}")

    # 按 api 地址去重
    dedup = {}
    for s in candidates:
        if not isinstance(s, dict):
            continue
        api = (s.get("api") or "").strip().rstrip("/")
        if not api or not api.startswith(("http://", "https://")):
            continue
        if api not in dedup:
            dedup[api] = s
    return list(dedup.values())


def check_site(site: dict) -> tuple[bool, dict]:
    api = (site.get("api") or "").strip()
    site_type = site.get("type", 1)

    # type: 3 JS 爬虫无法用 ac=videolist 测活，默认保留
    if site_type == 3:
        return True, site

    sep = "&" if "?" in api else "?"
    test_url = f"{api}{sep}ac=videolist&pg=1"
    try:
        raw = strip_json_comments(fetch_text(test_url))
        data = json.loads(raw)
        if isinstance(data.get("list"), list) and len(data["list"]) > 0:
            return True, site
        return False, site
    except Exception:
        return False, site


def main():
    candidates = load_candidates()
    print(f"去重后待测活站点: {len(candidates)} 个")

    alive = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(check_site, s) for s in candidates]
        for fut in as_completed(futures):
            ok, site = fut.result()
            status = "OK" if ok else "DROP"
            print(f"[{status}] {site.get('name')} -> {site.get('api')}")
            if ok:
                alive.append(site)

    # 优先保留 https://，其次 http://
    alive.sort(key=lambda x: (0 if str(x.get("api", "")).startswith("https://") else 1, x.get("name", "")))

    OUT_FILE.write_text(
        json.dumps({"sites": alive}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"完成：保留 {len(alive)} 个可用站点，已写入 {OUT_FILE}")


if __name__ == "__main__":
    main()
