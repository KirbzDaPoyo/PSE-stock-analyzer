from pathlib import Path
from datetime import date, timedelta
import pandas as pd
import requests
import re
from bs4 import BeautifulSoup

CONFIG = {
    "start_date": str(date.today() - timedelta(days=90)),
    "end_date": str(date.today()),
    "min_daily_gain": 0.02,
    "stocks": [
        "ACEN",
        "AGI",
        "ALI",
        "AP",
        "BDO",
        "BPI",
        "GLO",
        "ICT",
        "JFC",
        "JGS",
        "LTG",
        "MYNLD",
        "PCOR",
        "SGP",
        "SMPH",
        "SPNEC",
        "TEL",
        "URC"
    ]
}

# Convert the date to the format expected by the PSE historical data endpoint
def format_date_for_pse(value):
    return pd.to_datetime(value).strftime("%m-%d-%Y")

def lookup_stock_ids(symbol):
    url = "https://edge.pse.com.ph/companyDirectory/search.ax"

    payload = {
        "pageNo": "1",
        "companyId": "",
        "keyword": symbol,
        "sortType": "",
        "dateSortType": "",
        "cmpySortType": "",
        "symbolSortType": "",
        "sector": "ALL",
        "subsector": "ALL"
    }

    headers = {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://edge.pse.com.ph/companyDirectory/form.do"
    }

    response = requests.post(url, data=payload, headers=headers, timeout=30)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    for tr in soup.select("tbody tr"):
        row_text = tr.get_text(" ", strip=True)

        if symbol.upper() not in row_text.upper().split():
            continue

        onclick_elements = tr.select("[onclick]")

        for element in onclick_elements:
            onclick = element.get("onclick", "")
            match = re.search(r"cmDetail\(['\"]?(\d+)['\"]?,\s*['\"]?(\d+)['\"]?\)", onclick)

            if match:
                return {
                    "cmpy_id": match.group(1),
                    "security_id": match.group(2)
                }

    raise ValueError(f"No exact cmpy_id/security_id match found for {symbol}")

def scrape_stock(symbol, stock_info):
    url = "https://edge.pse.com.ph/common/DisclosureCht.ax"

    payload = {
        "cmpy_id": stock_info["cmpy_id"],
        "security_id": stock_info["security_id"],
        "startDate": format_date_for_pse(CONFIG["start_date"]),
        "endDate": format_date_for_pse(CONFIG["end_date"])
    }

    headers = {
        "Content-Type": "application/json;charset=UTF-8",
        "Accept": "application/json",
        "Referer": "https://edge.pse.com.ph/companyPage/stockData.do?cmpy_id=" + stock_info["cmpy_id"],
        "User-Agent": "Mozilla/5.0"
    }

    # Debug
    print(f"Scraping {symbol}")

    response = requests.post(url, json=payload, headers=headers, timeout=30)
    response.raise_for_status()

    data = response.json()
    chart_data = data.get("chartData", [])
    rows = []

    for item in chart_data:
        rows.append({
            "symbol": symbol,
            "date": pd.to_datetime(item["CHART_DATE"]).date(),
            "open": item.get("OPEN"),
            "high": item.get("HIGH"),
            "low": item.get("LOW"),
            "close": item.get("CLOSE"),
            "value": item.get("VALUE")
        })

    df = pd.DataFrame(rows)
    df = df.drop_duplicates(subset=["symbol", "date"])
    df = df.sort_values("date")
    return df

def scrape_disclosures(symbol, stock_info):
    disclosure_sources = [
        {
            "source_type": "company_announcement",
            "url": "https://edge.pse.com.ph/announcements/search.ax",
            "referer": "https://edge.pse.com.ph/announcements/form.do"
        },
        {
            "source_type": "financial_report",
            "url": "https://edge.pse.com.ph/financialReports/search.ax",
            "referer": "https://edge.pse.com.ph/financialReports/form.do"
        },
        {
            "source_type": "other_report",
            "url": "https://edge.pse.com.ph/otherReports/search.ax",
            "referer": "https://edge.pse.com.ph/otherReports/form.do"
        }
    ]

    all_rows = []

    for source in disclosure_sources:
        payload = {
            "companyId": stock_info["cmpy_id"],
            "keyword": "",
            "tmplNm": "",
            "fromDate": format_date_for_pse(CONFIG["start_date"]),
            "toDate": format_date_for_pse(CONFIG["end_date"])
        }

        headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "User-Agent": "Mozilla/5.0",
            "Referer": source["referer"]
        }

        print(f"Scraping {source['source_type']} for {symbol}")

        response = requests.post(source["url"], data=payload, headers=headers, timeout=30)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        for tr in soup.select("tbody tr"):
            cells = tr.find_all("td")

            if len(cells) < 5:
                continue

            company_name = cells[0].get_text(strip=True)
            template_name = cells[1].get_text(strip=True)
            pse_form_number = cells[2].get_text(strip=True)
            announce_date = cells[3].get_text(strip=True)
            reference_number = cells[4].get_text(strip=True)

            links = tr.find_all("a")
            link = ""

            if links:
                href = links[-1].get("href", "")
                if href.startswith("/"):
                    link = "https://edge.pse.com.ph" + href
                else:
                    link = href

            all_rows.append({
                "symbol": symbol,
                "source_type": source["source_type"],
                "company_name": company_name,
                "template_name": template_name,
                "pse_form_number": pse_form_number,
                "announce_datetime": pd.to_datetime(announce_date, errors="coerce"),
                "reference_number": reference_number,
                "link": link
            })

    df = pd.DataFrame(all_rows)

    if df.empty:
        return df

    df = df.dropna(subset=["announce_datetime"])
    df["announce_date"] = df["announce_datetime"].dt.date
    df = df.drop_duplicates(subset=[
        "symbol",
        "source_type",
        "template_name",
        "announce_datetime",
        "reference_number"
    ])
    df = df.sort_values(["symbol", "announce_datetime", "source_type"])

    return df

def analyze(df):
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["symbol", "date"])
    results = []

    for symbol, group in df.groupby("symbol"):
        group = group.sort_values("date").copy()
        group["previous_close"] = group["close"].shift(1)
        group["daily_gain"] = (group["close"] - group["previous_close"]) / group["previous_close"]
        group["hit_2_percent"] = group["daily_gain"] >= CONFIG["min_daily_gain"]

        matched = group[group["hit_2_percent"]].copy()

        if matched.empty:
            continue

        results.append(matched[[
            "symbol",
            "date",
            "previous_close",
            "close",
            "daily_gain"
        ]])

    if not results:
        return pd.DataFrame()

    return pd.concat(results).sort_values(["date", "symbol"])

def match_gain_days_with_disclosures(two_percent_days, disclosures, window_before=1, window_after=1):
    if two_percent_days.empty or disclosures.empty:
        return pd.DataFrame()

    gains = two_percent_days.copy()
    news = disclosures.copy()

    gains["date"] = pd.to_datetime(gains["date"])
    news["announce_date"] = pd.to_datetime(news["announce_date"])

    rows = []

    for _, gain_row in gains.iterrows():
        symbol = gain_row["symbol"]
        gain_date = gain_row["date"]

        symbol_announcements = news[news["symbol"] == symbol].copy()

        start_date = gain_date - pd.Timedelta(days=window_before)
        end_date = gain_date + pd.Timedelta(days=window_after)

        nearby = symbol_announcements[
            (symbol_announcements["announce_date"] >= start_date)
            & (symbol_announcements["announce_date"] <= end_date)
        ]

        for _, announcement_row in nearby.iterrows():
            days_from_gain = (announcement_row["announce_date"] - gain_date).days

            rows.append({
                "symbol": symbol,
                "gain_date": gain_date.date(),
                "previous_close": gain_row["previous_close"],
                "close": gain_row["close"],
                "daily_gain": gain_row["daily_gain"],
                "announce_date": announcement_row["announce_date"].date(),
                "days_from_gain": days_from_gain,
                "source_type": announcement_row["source_type"],
                "template_name": announcement_row["template_name"],
                "pse_form_number": announcement_row["pse_form_number"],
                "reference_number": announcement_row["reference_number"],
                "link": announcement_row["link"]
            })

    return pd.DataFrame(rows)

def summarize_disclosure_baseline(disclosures, gain_days_with_disclosures):
    if disclosures.empty:
        return pd.DataFrame()

    all_summary = (
        disclosures
        .groupby(["source_type", "template_name"])
        .agg(
            total_disclosures=("template_name", "count"),
            total_symbols=("symbol", "nunique")
        )
        .reset_index()
    )

    if gain_days_with_disclosures.empty:
        all_summary["matched_disclosures"] = 0
        all_summary["matched_gain_days"] = 0
        all_summary["matched_symbols"] = 0
        return all_summary

    matched_summary = (
        gain_days_with_disclosures
        .groupby(["source_type", "template_name"])
        .agg(
            matched_disclosures=("template_name", "count"),
            matched_gain_days=("gain_date", "nunique"),
            matched_symbols=("symbol", "nunique"),
            average_daily_gain=("daily_gain", "mean")
        )
        .reset_index()
    )

    summary = all_summary.merge(
        matched_summary,
        on=["source_type", "template_name"],
        how="left"
    )

    summary["matched_disclosures"] = summary["matched_disclosures"].fillna(0)
    summary["matched_gain_days"] = summary["matched_gain_days"].fillna(0)
    summary["matched_symbols"] = summary["matched_symbols"].fillna(0)
    summary["average_daily_gain"] = summary["average_daily_gain"].fillna(0)

    summary = summary.sort_values(
        ["matched_gain_days", "matched_symbols", "average_daily_gain"],
        ascending=False
    )

    return summary

def summarize_disclosure_patterns(gain_days_with_disclosures):
    if gain_days_with_disclosures.empty:
        return pd.DataFrame()

    summary = (
        gain_days_with_disclosures
        .groupby(["source_type", "template_name"])
        .agg(
            matched_rows=("template_name", "count"),
            unique_gain_days=("gain_date", "nunique"),
            unique_symbols=("symbol", "nunique"),
            average_daily_gain=("daily_gain", "mean"),
            earliest_days_from_gain=("days_from_gain", "min"),
            latest_days_from_gain=("days_from_gain", "max")
        )
        .reset_index()
        .sort_values(["unique_gain_days", "matched_rows"], ascending=False)
    )

    return summary

def create_final_pattern_summary(disclosure_baseline_summary):
    if disclosure_baseline_summary.empty:
        return pd.DataFrame()

    summary = disclosure_baseline_summary.copy()

    summary = summary.sort_values(
        ["matched_gain_days", "matched_symbols", "average_daily_gain"],
        ascending=False
    )

    summary["pattern"] = (
        summary["source_type"].astype(str)
        + " - "
        + summary["template_name"].astype(str)
    )

    summary["pattern_explanation"] = (
        "This disclosure pattern appeared near "
        + summary["matched_gain_days"].astype(int).astype(str)
        + " gain day(s), across "
        + summary["matched_symbols"].astype(int).astype(str)
        + " stock(s), with an average daily gain of "
        + (summary["average_daily_gain"] * 100).round(2).astype(str)
        + "%."
    )

    summary = summary[[
        "pattern",
        "pattern_explanation",
        "source_type",
        "template_name",
        "total_disclosures",
        "matched_gain_days",
        "matched_symbols",
        "average_daily_gain"
    ]]

    return summary

def main():
    output_dir = Path("output")
    output_dir.mkdir(exist_ok=True)

    all_prices = []
    all_disclosures = []
    diagnostics = []

    for symbol in CONFIG["stocks"]:
        try:
            stock_info = lookup_stock_ids(symbol)
            df = scrape_stock(symbol, stock_info)
            disclosures = scrape_disclosures(symbol, stock_info)

            diagnostics.append({
                "symbol": symbol,
                "cmpy_id": stock_info["cmpy_id"],
                "security_id": stock_info["security_id"],
                "price_rows_scraped": len(df),
                "disclosures_scraped": len(disclosures)
            })

            if not df.empty:
                all_prices.append(df)
                print(f"{symbol}: saved {len(df)} rows")
            else:
                print(f"{symbol}: no rows found")

            if not disclosures.empty:
                all_disclosures.append(disclosures)
                print(f"{symbol}: saved {len(disclosures)} disclosures")
            else:
                print(f"{symbol}: no disclosures found")
            
        except Exception as error:
            diagnostics.append({
                "symbol": symbol,
                "error": str(error)
            })
            print(f"{symbol}: error: {error}")

    pd.DataFrame(diagnostics).to_csv(output_dir / "diagnostics.csv", index=False)
    if not all_prices:
        print("No price rows were scraped. Check output/diagnostics.csv.")
        return

    prices = pd.concat(all_prices).sort_values(["symbol", "date"])
    two_percent_days = analyze(prices)

    if all_disclosures:
        disclosures = pd.concat(all_disclosures).sort_values(["symbol", "announce_datetime"])
    else:
        disclosures = pd.DataFrame()

    gain_days_with_disclosures = match_gain_days_with_disclosures(
        two_percent_days,
        disclosures
    )

    disclosure_baseline_summary = summarize_disclosure_baseline(
        disclosures,
        gain_days_with_disclosures
    )

    disclosure_pattern_summary = summarize_disclosure_patterns(
        gain_days_with_disclosures
    )

    final_pattern_summary = create_final_pattern_summary(
        disclosure_baseline_summary
    )
    
    prices.to_csv(output_dir / "prices.csv", index=False)
    two_percent_days.to_csv(output_dir / "two_percent_days.csv", index=False)
    disclosures.to_csv(output_dir / "disclosures.csv", index=False)
    gain_days_with_disclosures.to_csv(output_dir / "gain_days_with_disclosures.csv", index=False)
    disclosure_baseline_summary.to_csv(output_dir / "disclosure_baseline_summary.csv", index=False)
    disclosure_pattern_summary.to_csv(output_dir / "disclosure_pattern_summary.csv", index=False)
    final_pattern_summary.to_csv(output_dir / "final_pattern_summary.csv", index=False)

    print("")
    print("Finished.")
    print(f"Price rows: {len(prices)}")
    print(f"Days with at least 2 percent increase: {len(two_percent_days)}")
    print("Files created:")
    print("| output/prices.csv")
    print("| output/two_percent_days.csv")
    print("| output/disclosures.csv")
    print("| output/gain_days_with_disclosures.csv")
    print("| output/diagnostics.csv")
    print("| output/disclosure_baseline_summary.csv")
    print("| output/disclosure_pattern_summary.csv")
    print("| output/final_pattern_summary.csv")

    if not two_percent_days.empty:
        print("")
        print(two_percent_days.to_string(index=False))
    
    if not final_pattern_summary.empty:
        print("")
        print("Top detected disclosure patterns:")

        for number, (_, row) in enumerate(final_pattern_summary.head(10).iterrows(), start=1):
            print("")
            print(f"{number}. {row['pattern']}")
            print(f"   {row['pattern_explanation']}")

if __name__ == "__main__":
    main()