#!/usr/bin/env python3
"""Lấy danh sách Công bố thông tin (Định kỳ + Bất thường) của SBT từ trang IR TTC AgriS
và ghi vào data/sbt-cbtt.json để sbt.html đọc. Chạy bởi GitHub Actions (.github/workflows/sbt-cbtt.yml).

Nguyên tắc an toàn:
- Không bao giờ xóa mục cũ: gộp mục mới vào danh sách hiện có.
- Nếu không lấy được dòng nào ở mọi trang → thoát mã 1, không ghi file (Actions báo lỗi, trang giữ dữ liệu cũ).
- Chỉ ghi file khi có mục mới, hoặc để đóng dấu "đã kiểm tra" mỗi ngày một lần.
"""
import json, sys, os, datetime
from urllib.parse import quote, urljoin
from playwright.sync_api import sync_playwright

BASE = "https://ttcagris.com.vn"
LIST_URL = BASE + "/quan-he-nha-dau-tu/cong-bo-thong-tin?year={year}&cate={cate}"
CATES = {2: "Định kỳ", 3: "Bất thường"}
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "sbt-cbtt.json")
VN = datetime.timezone(datetime.timedelta(hours=7))


def abs_link(href):
    if not href:
        return ""
    if href.startswith("http"):
        return href
    path = href if href.startswith("/") else "/" + href
    return BASE + quote(path, safe="/()-_.,~%")


def scrape(page, year, cate):
    url = LIST_URL.format(year=year, cate=cate)
    page.goto(url, wait_until="networkidle", timeout=90000)
    try:
        page.wait_for_selector("table tbody tr td a", timeout=30000)
    except Exception:
        return url, []  # năm chưa có công bố (vd đầu tháng 1) hoặc trang lỗi
    rows = page.eval_on_selector_all(
        "table tbody tr",
        """trs => trs.map(tr => {
            const td = tr.querySelectorAll('td');
            const a = tr.querySelector('a');
            return {d: td[0] ? td[0].innerText : '', t: td[1] ? td[1].innerText : '',
                    h: a ? a.getAttribute('href') : ''};
        })""",
    )
    items = []
    for r in rows:
        title = " ".join((r["t"] or "").split())
        parts = [p.strip() for p in (r["d"] or "").replace("\n", " ").split("|")]
        date = parts[0] if parts else ""
        if not title or len(date) != 10:
            continue
        items.append({
            "date": date,
            "time": " ".join(parts[1].split()) if len(parts) > 1 else "",
            "title": title,
            "link": abs_link(r["h"]),
            "cat_src": CATES[cate],
        })
    return url, items


def key(it):
    return (it["date"], it["title"].lower())


def sort_key(it):
    d, m, y = it["date"].split("/")
    t = it.get("time", "")
    hm = "00:00"
    if t:
        try:
            hh, mm = t.split()[0].split(":")
            hh = int(hh) % 12 + (12 if "CH" in t else 0)
            hm = f"{hh:02d}:{mm}"
        except Exception:
            pass
    return f"{y}{m}{d}{hm}"


def main():
    now = datetime.datetime.now(VN)
    years = [now.year, now.year - 1]
    old = {"items": []}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)

    fetched, sources = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="vi-VN", timezone_id="Asia/Ho_Chi_Minh")
        for y in years:
            for c in CATES:
                try:
                    url, items = scrape(page, y, c)
                    print(f"{url}: {len(items)} dòng")
                    sources.append(url)
                    fetched += items
                except Exception as e:
                    print(f"LỖI {y}/{c}: {e}", file=sys.stderr)
        browser.close()

    if not fetched:
        print("Không lấy được dòng nào — giữ nguyên dữ liệu cũ.", file=sys.stderr)
        sys.exit(1)

    merged = {key(it): it for it in old.get("items", [])}
    new_keys = [key(it) for it in fetched if key(it) not in merged]
    for it in fetched:
        merged[key(it)] = it  # cập nhật link/giờ nếu trang gốc sửa
    items = sorted(merged.values(), key=sort_key, reverse=True)

    last_check = (old.get("checked_at") or "")[:10]
    if not new_keys and items == old.get("items") and last_check == now.strftime("%Y-%m-%d"):
        print("Không có công bố mới; đã kiểm tra hôm nay — không ghi file.")
        return

    out = {
        "source": "ttcagris.com.vn — Quan hệ nhà đầu tư › Công bố thông tin (Định kỳ, Bất thường)",
        "source_urls": sources,
        "checked_at": now.isoformat(timespec="minutes"),
        "updated_at": now.isoformat(timespec="minutes") if new_keys else old.get("updated_at", now.isoformat(timespec="minutes")),
        "new_in_last_run": len(new_keys),
        "count": len(items),
        "items": items,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"Đã ghi {len(items)} mục ({len(new_keys)} mới).")


if __name__ == "__main__":
    main()
