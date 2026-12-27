import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# 1. 上游源列表（可直接扩展）
UPSTREAM_URLS = [
    # HyperCN/TVBox 的 18.json raw 直链
    "https://raw.githubusercontent.com/HyperCN/TVBox/main/18.json",
    # huangmao-drama 仓库里若有具体 json，把对应 raw 链接填在这里
    # 示例： "https://raw.githubusercontent.com/copilot29999/huangmao-drama/main/xxx.json",
]

# 自动扫描的 GitHub 仓库（自动找出里面的 .json 源）
UPSTREAM_REPOS = [
    ("copilot29999", "huangmao-drama"),
]

BASE_FILE = Path("18.json")
OUT_FILE = Path("18.json")
TIMEOUT = 6
MAX_WORKERS = 10
MIN_KEEP_FALLBACK = 1  # 防清空：如果本次测活全挂，则不覆盖原 18.json

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}


def fetch_text(url: str, timeout: int = TIMEOUT) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore").lstrip("\ufeff")


def strip_json_comments(text: str) -> str:
    return re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE).strip()


def discover_repo_jsons(owner: str, repo: str) -> list[str]:
    """通过 GitHub API 自动发现仓库根目录及子目录下的 JSON 配置直链"""
    urls = []
    api = f"https://api.github.com/repos/{owner}/{repo}/contents"
    try:
        items = json.loads(fetch_text(api, timeout=8))
        if isinstance(items, list):
            for it in items:
                if it.get("type") == "file" and it.get("name", "").lower().endswith(".json"):
                    dl = it.get("download_url")
                    if dl:
                        urls.append(dl)
    except Exception as e:
        print(f"[WARN] 扫描仓库 {owner}/{repo} 失败: {e}")
    return urls


def extract_sites_from_url(url: str, depth: int = 0) -> list[dict]:
    """同时兼容单仓 {"sites":[...]} 和多仓索引 {"urls":[...]}"""
    if depth > 1:
        return []
    sites = []
    try:
        raw = strip_json_comments(fetch_text(url, timeout=8))
        data = json.loads(raw)
        if isinstance(data.get("sites"), list):
            print(f"[FETCH] 单仓 {url} -> {len(data['sites'])} 条")
            sites.extend(data["sites"])
        elif isinstance(data.get("urls"), list):
            print(f"[FETCH] 多仓 {url} -> 发现 {len(data['urls'])} 个子源")
            for sub in data["urls"][:10]:
                sub_url = (sub.get("url") or "").strip()
                if sub_url.startswith("http"):
                    sites.extend(extract_sites_from_url(sub_url, depth + 1))
    except Exception as e:
        print(f"[WARN] 拉取上游失败 {url}: {e}")
    return sites


def load_candidates() -> list[dict]:
    candidates = []

    # 1) 保留仓库现有 18.json 参与新一轮测活
    if BASE_FILE.exists():
        try:
            old_data = json.loads(strip_json_comments(BASE_FILE.read_text(encoding="utf-8")))
            if isinstance(old_data.get("sites"), list):
                candidates.extend(old_data["sites"])
        except Exception as e:
            print(f"[WARN] 读取现有 18.json 失败: {e}")

    # 2) 拉取固定上游链接
    all_urls = list(UPSTREAM_URLS)

    # 3) 自动发现仓库里的 JSON 文件
    for owner, repo in UPSTREAM_REPOS:
        discovered = discover_repo_jsons(owner, repo)
        print(f"[DISCOVER] {owner}/{repo} -> {len(discovered)} 个 JSON")
        all_urls.extend(discovered)

    for u in dict.fromkeys(all_urls):
        candidates.extend(extract_sites_from_url(u))

    # 按规范化 api 地址去重
    dedup = {}
    for s in candidates:
        if not isinstance(s, dict):
            continue
        api = (s.get("api") or "").strip()
        if not api or not api.startswith(("http://", "https://")):
            continue
        norm_key = api.rstrip("/").lower()
        if norm_key not in dedup:
            dedup[norm_key] = s
    return list(dedup.values())


def test_site(site: dict) -> tuple[bool, int, dict]:
    """
    真实测活：
    - type: 1/0 采集接口：必须能返回合法 JSON 且 list 至少有 1 条内容
    - type: 3 JS/规则源：测试脚本/入口 URL 能否正常 HTTP 200 打开且非空
    """
    api = (site.get("api") or "").strip()
    site_type = site.get("type", 1)
    t0 = time.time()

    if site_type == 3:
        try:
            text = fetch_text(api, timeout=TIMEOUT)
            ok = len(text.strip()) > 30
            return ok, int((time.time() - t0) * 1000), site
        except Exception:
            return False, -1, site

    sep = "&" if "?" in api else "?"
    test_url = f"{api}{sep}ac=videolist&pg=1"
    try:
        raw = strip_json_comments(fetch_text(test_url, timeout=TIMEOUT))
        data = json.loads(raw)
        items = data.get("list")
        ok = isinstance(items, list) and len(items) > 0
        return ok, int((time.time() - t0) * 1000), site
    except Exception:
        return False, -1, site


def main():
    candidates = load_candidates()
    print(f"去重后待测活总数: {len(candidates)}")

    alive = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(test_site, s) for s in candidates]
        for fut in as_completed(futures):
            ok, ms, site = fut.result()
            if ok:
                print(f"[OK {ms}ms] {site.get('name')} -> {site.get('api')}")
                alive.append((ms, site))
            else:
                print(f"[DROP] {site.get('name')} -> {site.get('api')}")

    # 防清空兜底：如果全部失败，不覆盖旧 18.json
    if len(alive) < MIN_KEEP_FALLBACK:
        print("[ABORT] 可用站点数量低于阈值，保留原有 18.json 不覆盖。")
        return

    # 排序：HTTPS 优先，再按响应耗时从快到慢
    alive.sort(key=lambda x: (
        0 if str(x[1].get("api", "")).startswith("https://") else 1,
        x[0] if x[0] >= 0 else 99999,
    ))
    final_sites = [s for _, s in alive]

    OUT_FILE.write_text(
        json.dumps({"sites": final_sites}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"完成：已过滤失效源，保留 {len(final_sites)} 个可用站点并写入 {OUT_FILE}")


if __name__ == "__main__":
    main()
