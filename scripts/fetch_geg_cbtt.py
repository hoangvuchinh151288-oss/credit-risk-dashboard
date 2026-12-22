#!/usr/bin/env python3
"""Lấy danh sách tài liệu công bố của GEG (CTCP Điện Gia Lai) từ trang IR geccom.vn
và ghi vào data/geg-cbtt.json để geg.html đọc. Chạy bởi GitHub Actions (.github/workflows/geg-cbtt.yml).

Trang geccom.vn dựng bằng Next.js, danh sách tải bằng script → cần trình duyệt (Playwright).
Mỗi tài liệu là một thẻ <a> trỏ tới https://web-cdn.geccom.vn/geccom/<mã>.pdf, ngày đăng nằm cạnh thẻ đó.

Nguyên tắc an toàn (giống fetch_sbt_cbtt.py):
- Không bao giờ xóa mục cũ: gộp mục mới vào danh sách hiện có (khóa = đường dẫn PDF).
- Nếu không lấy được dòng nào ở mọi trang → thoát mã 1, không ghi file.
- Chỉ ghi file khi có mục mới, hoặc để đóng dấu "đã kiểm tra" mỗi ngày một lần.
"""
import json, os, re, sys, datetime
from playwright.sync_api import sync_playwright

BASE = "https://geccom.vn"
# (đường dẫn, nhãn nguồn). Trang con nào không tồn tại sẽ trả 0 dòng và được bỏ qua.
PAGES = [
    ("/cong-bo-thong-tin/bat-thuong", "Bất thường"),
    ("/cong-bo-thong-tin/doi-tuong-khac", "Đối tượng khác"),
    ("/cong-bo-thong-tin/thong-bao", "Thông báo"),
    ("/tai-lieu-bao-cao/bao-cao-tai-chinh-quy", "Báo cáo tài chính quý"),
    ("/tai-lieu-bao-cao/bao-cao-tai-chinh-ban-nien-soat-xet", "Báo cáo tài chính bán niên soát xét"),
    ("/tai-lieu-bao-cao/bao-cao-tai-chinh-nam-kiem-toan", "Báo cáo tài chính năm kiểm toán"),
    ("/dai-hoi-dong-co-dong/dhdcd-thuong-nien", "ĐHĐCĐ thường niên"),
    ("/dai-hoi-dong-co-dong/dhdcd-bat-thuong", "ĐHĐCĐ bất thường"),
    ("/quan-he-nha-dau-tu", "Trang IR"),
]
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "geg-cbtt.json")
VN = datetime.timezone(datetime.timedelta(hours=7))
LINK_OK = re.compile(r"^https://web-cdn\.geccom\.vn/geccom/[A-Za-z0-9_\-]+\.pdf$")

EXTRACT_JS = r"""
() => Array.from(document.querySelectorAll('a[href*="web-cdn.geccom.vn"]')).map(a => {
  let box = a.parentElement, date = '';
  for (let i = 0; i < 4 && box; i++) {
    const m = (box.innerText || '').match(/\b\d{2}\/\d{2}\/\d{4}\b/g);
    // Lấy ngày CUỐI trong khối: tiêu đề có thể chứa ngày (vd "Báo cáo số 418 ngày 17/12/2026"),
    // ngày đăng nằm sau tiêu đề.
    if (m && box.innerText.replace(a.innerText, '').match(/\b\d{2}\/\d{2}\/\d{4}\b/)) { date = m[m.length - 1]; break; }
    box = box.parentElement;
  }
  return {t: (a.innerText || '').replace(/Xem file/gi, ''), h: a.href, d: date};
})
"""


def scrape(page, path, label, years):
    url = BASE + path
    page.goto(url, wait_until="networkidle", timeout=90000)
    try:
        page.wait_for_selector('a[href*="web-cdn.geccom.vn"]', timeout=25000)
    except Exception:
        return url, []
    rows = page.evaluate(EXTRACT_JS)
    # Thử bấm năm trước (đầu tháng 1 năm hiện tại có thể chưa có tài liệu).
    for y in years[1:]:
        try:
            page.get_by_text(str(y), exact=True).first.click(timeout=5000)
            page.wait_for_timeout(2500)
            rows += page.evaluate(EXTRACT_JS)
        except Exception:
            pass
    items = []
    for r in rows:
        title = " ".join((r.get("t") or "").split())
        link = (r.get("h") or "").strip()
        date = r.get("d") or ""
        if not title or not LINK_OK.match(link) or len(date) != 10:
            continue
        items.append({"date": date, "time": "", "title": title, "link": link, "cat_src": label})
    return url, items


def sort_key(it):
    d, m, y = it["date"].split("/")
    return f"{y}{m}{d}"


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
        for path, label in PAGES:
            try:
                url, items = scrape(page, path, label, years)
                print(f"{url}: {len(items)} dòng")
                if items:
                    sources.append(url)
                fetched += items
            except Exception as e:
                print(f"LỖI {path}: {e}", file=sys.stderr)
        browser.close()

    if not fetched:
        print("Không lấy được dòng nào — giữ nguyên dữ liệu cũ.", file=sys.stderr)
        sys.exit(1)

    merged = {it["link"]: it for it in old.get("items", [])}
    new_keys = []
    for it in fetched:
        k = it["link"]
        if k not in merged:
            new_keys.append(k)
            merged[k] = it
        elif merged[k].get("cat_src") == "Trang IR" and it["cat_src"] != "Trang IR":
            merged[k] = it  # ưu tiên nhãn của trang con cụ thể hơn
    items = sorted(merged.values(), key=sort_key, reverse=True)

    last_check = (old.get("checked_at") or "")[:10]
    if not new_keys and last_check == now.strftime("%Y-%m-%d"):
        print("Không có công bố mới; đã kiểm tra hôm nay — không ghi file.")
        return

    out = {
        "source": "geccom.vn — Quan hệ nhà đầu tư (CBTT, BCTC, ĐHĐCĐ)",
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
