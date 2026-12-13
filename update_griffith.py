#!/usr/bin/env python3
import html
import re
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
import requests
from bs4 import BeautifulSoup
from time import time

SOURCE_URL = "https://agoralivestock.com.au/saleyard-griffith-sheep/"
OUTPUT_FILE = Path(__file__).with_name("griffith.xml")
HISTORY_FILE = Path(__file__).with_name("griffith_history.json")

def get_page(url=SOURCE_URL):
    separator = "&" if "?" in url else "?"
    fresh_url = f"{url}{separator}wagga_feed_ts={int(time())}"
    response = requests.get(
        fresh_url,
        timeout=30,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; wagga-feed/1.0)",
            "Cache-Control": "no-cache, no-store, max-age=0",
            "Pragma": "no-cache",
        },
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    text = re.sub(r"\s+", " ", html.unescape(soup.get_text(" ", strip=True))).strip()

    return soup, text


def get_text(url=SOURCE_URL):
    return get_page(url)[1]

def find(pattern, text):
    return re.search(pattern, text, re.IGNORECASE | re.DOTALL)

def money_range(low, high):
    low, high = sorted((int(low.replace(",", "")), int(high.replace(",", ""))))
    return "$%s – $%s/hd" % (f"{low:,}", f"{high:,}")

def single_money(value):
    return "$%s/hd" % f"{int(value.replace(',', '')):,}"

def range_from_match(match):
    return money_range(match.group(1), match.group(2))

def first_range(patterns, text):
    for pattern in patterns:
        match = find(pattern, text)
        if match:
            return range_from_match(match)
    return "Not reported"

def first_single(patterns, text):
    for pattern in patterns:
        match = find(pattern, text)
        if match:
            return single_money(match.group(1))
    return "Not reported"

def mutton_or_ewes_range(text):
    anchors = list(re.finditer(r"\bmutton\b|\bewes?\b", text, re.I))
    if not anchors:
        return "Not reported"
    for anchor in anchors:
        section = text[anchor.start():anchor.start() + 900]
        values = [int(v.replace(",", "")) for v in re.findall(r"(?:reaching|reached|sold\s+to|sold\s+for|made|topped\s+at)\s+\$([\d,]+)", section, re.I)]
        if len(values) >= 2:
            return money_range(str(min(values)), str(max(values)))
        if len(values) == 1:
            return single_money(str(values[0]))
        result = first_range([r"ranged\s+between\s+\$([\d,]+)\s+and\s+\$([\d,]+)", r"ranged\s+from\s+\$([\d,]+)\s+to\s+\$([\d,]+)"], section)
        if result != "Not reported":
            return result
    return "Not reported"

def market_direction(text):
    if re.search(r"\b(stronger|firmer|dearer|strengthened|gained momentum|strong buyer|strong demand)\b", text, re.I):
        return "FIRM"
    if re.search(r"\b(softer|cheaper|easier|eased|weaker|weakened)\b", text, re.I):
        return "SOFTER"
    return "STEADY"

def parse_history_date(value):
    """Parse Agora's human-readable sale dates as real calendar dates."""
    normalized = re.sub(r"(\d)(st|nd|rd|th)", r"\1", value.strip(), flags=re.I)
    return datetime.strptime(normalized, "%d %B %Y").date()

def load_previous_categories(current_date):
    try:
        history = json.loads(HISTORY_FILE.read_text(encoding="utf-8")) if HISTORY_FILE.exists() else {}
        current = parse_history_date(current_date)
        dated_history = []
        for date_text, values in history.items():
            try:
                parsed = parse_history_date(date_text)
            except (ValueError, TypeError):
                continue
            if parsed < current:
                dated_history.append((parsed, values))
        return max(dated_history, key=lambda item: item[0])[1] if dated_history else {}
    except Exception as exc:
        print(f"Could not load previous Griffith history: {exc}")
        return {}

def save_category_history(sale_date, values):
    try:
        history = json.loads(HISTORY_FILE.read_text(encoding="utf-8")) if HISTORY_FILE.exists() else {}
    except Exception:
        history = {}
    history[sale_date] = {k: v for k, v in values.items() if v is not None}
    dated_history = []
    for date_text in history:
        try:
            dated_history.append((parse_history_date(date_text), date_text))
        except (ValueError, TypeError):
            continue
    keep = [date_text for _, date_text in sorted(dated_history)[-20:]]
    HISTORY_FILE.write_text(json.dumps({k: history[k] for k in keep}, indent=2), encoding="utf-8")

def comparison_arrow(current, previous):
    if previous is None:
        return "→ $0/hd"
    change=round(current-previous)
    if change>0:
        return "↑ $" + str(change) + "/hd"
    if change<0:
        return "↓ $" + str(abs(change)) + "/hd"
    return "→ $0/hd"

def section_between(text, starts, ends):
    start = None
    for pattern in starts:
        match = re.search(pattern, text, re.I)
        if match:
            start = match.start()
            break
    if start is None:
        return ""
    end = len(text)
    for pattern in ends:
        match = re.search(pattern, text[start + 1:], re.I)
        if match:
            end = min(end, start + 1 + match.start())
    return text[start:end]


# These are the fixed Dakboard categories. The table data changes each week,
# but these labels and filters stay the same unless we deliberately change them.
TABLE_CATEGORIES = [
    {
        "label": "Dorper Ewes",
        "category": "Ewe",
        "sale_prefix": "Dorper",
        "min_weight": None,
        "max_weight": None,
    },
    {
        "label": "Dorper Hoggets",
        "category": "Hogget",
        "sale_prefix": "Dorper",
        "min_weight": None,
        "max_weight": None,
    },
    {
        "label": "Dorper Lambs 20-26kg",
        # Agora may publish the comprehensive Dorper results under either
        # Young Lamb or Lamb. Keep the same sale prefix and weight filters
        # and combine matching rows from both sections into one average.
        "category": ["Young Lamb", "Lamb"],
        "sale_prefix": "Dorper",
        "min_weight": 20.1,
        "max_weight": 26.0,
    },
]


def clean_cell(value):
    return re.sub(r"\s+", " ", value.replace("\xa0", " ")).strip()


def weight_bounds(weight_text):
    value = clean_cell(weight_text).replace("kg", "").strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", value)
    if match:
        return float(match.group(1)), float(match.group(2))
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\.1\+", value)
    if match:
        # 22.1+ means the lower bound is 22.1 with no upper bound.
        return float(match.group(1)) + 0.1, None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\+", value)
    if match:
        return float(match.group(1)), None
    return None, None


def parse_results_table(soup):
    """
    Parse the Min, Max and Avg $/head columns directly from Agora's live
    Griffith report table. Do not use the separately published Google Sheet:
    it can lag behind the report and produce stale comparison averages.
    """
    records = []
    table_found = False

    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        header_index = None
        headers = []

        for i, row in enumerate(rows):
            cells = [clean_cell(cell.get_text(" ", strip=True)) for cell in row.find_all(["th", "td"], recursive=False)]
            normalized = [re.sub(r"[^a-z]", "", value.lower()) for value in cells]
            if all(term in normalized for term in ("category", "weightrange", "saleprefix", "head")):
                # This is the live sale-results table. Locate the first $/head
                # Min/Max/Avg group after Head and its Change column.
                header_index = i
                headers = normalized
                break

        if header_index is None:
            continue

        head_index = headers.index("head")
        price_start = head_index + 2
        price_labels = {
            headers[i]: i
            for i in range(price_start, min(price_start + 3, len(headers)))
        }
        min_index = price_labels.get("min")
        max_index = price_labels.get("max")
        avg_index = price_labels.get("avg") or price_labels.get("average")
        if min_index is None or max_index is None or avg_index is None:
            raise RuntimeError("Agora live Griffith table has an unexpected $/head header layout: " + repr(headers))

        table_found = True
        current_category = ""
        current_prefix = ""
        current_weight = ""

        for row in rows[header_index + 1:]:
            cells = [clean_cell(cell.get_text(" ", strip=True)) for cell in row.find_all(["th", "td"], recursive=False)]
            if len(cells) <= max(min_index, max_index, avg_index, head_index, 2):
                continue

            category = cells[0] or current_category
            weight = cells[1] or current_weight
            prefix = cells[2] or current_prefix
            if category:
                current_category = category
            if weight:
                current_weight = weight
            if prefix:
                current_prefix = prefix
            if not current_category or not current_prefix:
                continue

            def numeric_cell(index):
                raw = re.sub(r"[^0-9.]", "", cells[index])
                return float(raw) if raw else None

            min_price = numeric_cell(min_index)
            max_price = numeric_cell(max_index)
            avg_price = numeric_cell(avg_index)
            if min_price is None or max_price is None or avg_price is None:
                continue

            # Agora leaves Weight Range blank on continuation rows for
            # additional fat scores. Carry the last range down so every
            # matching row is included in the category average.
            low_weight, high_weight = weight_bounds(current_weight)
            head_count = numeric_cell(head_index)
            records.append({
                "category": current_category,
                "sale_prefix": current_prefix,
                "weight_low": low_weight,
                "weight_high": high_weight,
                "price_min": int(min_price),
                "price_max": int(max_price),
                "price_avg": avg_price,
                "head_count": head_count,
            })

    if not table_found:
        raise RuntimeError("Agora live Griffith $/head results table was not found; refusing to use stale averages")

    results = {}
    for spec in TABLE_CATEGORIES:
        selected = []
        for record in records:
            allowed_categories = spec["category"] if isinstance(spec["category"], list) else [spec["category"]]
            if record["category"].lower() not in {name.lower() for name in allowed_categories}:
                continue
            if record["sale_prefix"].lower() != spec["sale_prefix"].lower():
                continue
            if spec["min_weight"] is not None:
                if record["weight_low"] is None:
                    continue
                if record["weight_high"] is not None:
                    if record["weight_high"] < spec["min_weight"] or record["weight_low"] > spec["max_weight"]:
                        continue
                elif record["weight_low"] > spec["max_weight"]:
                    continue
            selected.append(record)

        if selected:
            min_price = min(r["price_min"] for r in selected)
            max_price = max(r["price_max"] for r in selected)
            # The Dakboard lamb figure is the simple average of every matching
            # Dorper $/head Avg row across both Lamb and Young Lamb sections,
            # regardless of fat score or head count.
            average = sum(r["price_avg"] for r in selected) / len(selected)
            results[spec["label"]] = (min_price, max_price, average)
        else:
            results[spec["label"]] = None

    return results


def display_table_range(value_range):
    if value_range is None:
        return "Not reported"
    low, high = value_range[0], value_range[1]
    return single_money(str(low)) if low == high else money_range(str(low), str(high))


def table_category_value(value_range):
    if value_range is None:
        return None
    return value_range[2]


def category_value(table_results, label):
    return table_category_value(table_results.get(label))


def yarding_comparison(current, previous):
    if current is None or previous is None:
        return "→ 0 head"
    change = round(current - previous)
    if change > 0:
        return f"↑ {change:,} head"
    if change < 0:
        return f"↓ {abs(change):,} head"
    return "→ 0 head"


def main():
    soup, text = get_page()
    # The page can contain multiple embedded report blocks. A first-match
    # search can accidentally select last week's report; select the newest
    # dated report and read its yarding from that same block.
    date_pattern = re.compile(
        r"Report Date:\s*(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s+\d{4})",
        re.I,
    )
    date_matches = list(date_pattern.finditer(text))
    if not date_matches:
        raise RuntimeError("Agora Griffith report date not found")

    dated_reports = []
    for match in date_matches:
        normalized = re.sub(r"(\d)(st|nd|rd|th)", r"\1", match.group(1), flags=re.I)
        try:
            parsed = datetime.strptime(normalized, "%d %B %Y").date()
        except ValueError:
            continue
        dated_reports.append((parsed, match))

    if not dated_reports:
        raise RuntimeError("Agora Griffith report dates could not be parsed")

    parsed_sale_date, date_match = max(dated_reports, key=lambda item: item[0])
    sale_date = date_match.group(1)
    next_date = date_pattern.search(text, date_match.end())
    report_section = text[date_match.end():next_date.start() if next_date else len(text)]
    yarding_match = find(r"Total Yarding:\s*([\d,]+)", report_section)
    if not yarding_match:
        # Some page layouts put the yarding just before the date heading.
        start = max(0, date_match.start() - 500)
        yarding_match = find(r"Total Yarding:\s*([\d,]+)", text[start:date_match.start()])
    if not yarding_match:
        raise RuntimeError(f"Agora Griffith yarding not found for report dated {sale_date}")
    age_days = (datetime.now(timezone.utc).date() - parsed_sale_date).days
    # Griffith is normally a weekly sale, but a holiday or cancelled sale can
    # leave the last genuine report published for another week. Keep the
    # existing feed when no newer sale is available, rather than failing the
    # whole workflow or rewriting the Dakboard item with old/partial data.
    if age_days < 0:
        raise RuntimeError(
            f"Agora Griffith report is future-dated: report date {sale_date} "
            f"is {abs(age_days)} days ahead"
        )
    # During the seasonal break, Agora may continue showing the last
    # genuine sale indefinitely. Keep the existing feed and its original sale
    # date until a newer report appears; do not fail just because it is old.
    if age_days >= 7:
        print(
            f"No newer Griffith sheep sale is published by Agora. Keeping the "
            f"existing feed for the {sale_date} sale ({age_days} days old); "
            "this is not a scraper failure."
        )
        return

    previous = load_previous_categories(sale_date)
    table_results = parse_results_table(soup)
    if not table_results or any(table_results.get(spec["label"]) is None for spec in TABLE_CATEGORIES):
        missing = [
            spec["label"] for spec in TABLE_CATEGORIES
            if not table_results or table_results.get(spec["label"]) is None
        ]
        print(
            "Agora Griffith report is incomplete; missing required categories: "
            + ", ".join(missing)
            + ". Keeping the existing feed and its original sale date unchanged."
        )
        return

    current_values = {
        spec["label"]: category_value(table_results, spec["label"])
        for spec in TABLE_CATEGORIES
    }

    print(
        f"Agora Griffith report date={sale_date}; yarding={yarding_match.group(1)}; "
        + "; ".join(
            f"{label}=$" + str(table_results[label][0]) + "-$" + str(table_results[label][1]) + "; avg=$" + f"{table_results[label][2]:.2f}"
            for label in current_values
        )
    )

    current_yarding = int(yarding_match.group(1).replace(",", ""))
    previous_yarding = previous.get("Yarding")
    yarding_change = yarding_comparison(current_yarding, previous_yarding)

    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    ET.SubElement(channel, "title").text = "Griffith Sheep Sale"
    ET.SubElement(channel, "link").text = SOURCE_URL
    item = ET.SubElement(channel, "item")
    ET.SubElement(item, "title").text = "Griffith Sheep Sale — " + date_match.group(1)

    lines = []
    for spec in TABLE_CATEGORIES:
        label = spec["label"]
        display = display_table_range(table_results.get(label))
        value = current_values[label]
        change = comparison_arrow(value, previous.get(label)) if value is not None else "➡️ $0/hd"
        lines.append(f"<br><b>{label}:</b><br>{display} ({change})")

    lines.append(
        "<br><i>Yarding: " + yarding_match.group(1) + " head</i><br><i>" + yarding_change + "</i>"
    )
    description = "\\n".join(lines)

    ET.SubElement(item, "description").text = description
    ET.SubElement(item, "pubDate").text = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    ET.SubElement(item, "guid").text = SOURCE_URL
    ET.ElementTree(root).write(OUTPUT_FILE, encoding="utf-8", xml_declaration=True)

    history_values = {label: value for label, value in current_values.items() if value is not None}
    history_values["Yarding"] = current_yarding
    save_category_history(sale_date, history_values)

    xml = OUTPUT_FILE.read_text(encoding="utf-8")
    escaped_description = description.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    xml = xml.replace(
        "<description>" + escaped_description + "</description>",
        "<description><![CDATA[" + description.replace("\\n", "<br>") + "]]></description>",
    )
    OUTPUT_FILE.write_text(xml, encoding="utf-8")


if __name__ == "__main__":
    # Let GitHub Actions fail visibly instead of silently reporting success
    # while leaving a stale feed on Dakboard.
    main()
