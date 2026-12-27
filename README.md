# jj-jj（独立点播源聚合与测活仓库）

本仓库（`Cancer-C/jj-jj`）用于维护独立的个人点播源聚合、自动测活与定时更新，与家用电视的 `family-hub` 配置完全隔离。

## 订阅链接

* **主推版（优先严格可用 / 易出片单）**
  * GitHub Pages：`https://cancer-c.github.io/jj-jj/18.json`
  * Raw 直链：`https://raw.githubusercontent.com/Cancer-C/jj-jj/main/18.json`
* **扩充版（保留更多可访问 / 软存活源）**
  * GitHub Pages：`https://cancer-c.github.io/jj-jj/18_all_alive.json`
  * Raw 直链：`https://raw.githubusercontent.com/Cancer-C/jj-jj/main/18_all_alive.json`

## 目录结构

```text
Cancer-C/jj-jj/
├── 18.json                          # 主推输出（过滤后高可用站点）
├── 18_all_alive.json                # 扩充输出（含软存活 / 备选站点）
├── scripts/
│   └── update_sources.py            # 拉取、去重、分层测活与写出脚本
└── .github/
    └── workflows/
        └── update-18.yml            # GitHub Actions 定时更新与自动提交
