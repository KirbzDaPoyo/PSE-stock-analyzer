from pathlib import Path
from datetime import date, timedelta
import pandas as pd
import requests
import re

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

    html = response.text

    matches = re.findall(
        r"cmDetail\(['\"]?(\d+)['\"]?,\s*['\"]?(\d+)['\"]?\).*?class=['\"]?alignC['\"]?[^>]*>\s*" + re.escape(symbol) + r"\s*<",
        html,
        re.IGNORECASE | re.DOTALL
    )

    cmpy_id, security_id = matches[0]

    return {
        "cmpy_id": cmpy_id,
        "security_id": security_id
    }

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

def main():
    Path("output").mkdir(exist_ok=True)

    all_prices = []
    diagnostics = []

    for symbol in CONFIG["stocks"]:
        try:
            stock_info = lookup_stock_ids(symbol)
            df = scrape_stock(symbol, stock_info)

            diagnostics.append({
                "symbol": symbol,
                "cmpy_id": stock_info["cmpy_id"],
                "security_id": stock_info["security_id"],
                "rows_scraped": len(df)
            })

            if not df.empty:
                all_prices.append(df)
                print(f"{symbol}: saved {len(df)} rows")
            else:
                print(f"{symbol}: no rows found")
                
        except Exception as error:
            diagnostics.append({
                "symbol": symbol,
                "cmpy_id": stock_info["cmpy_id"],
                "security_id": stock_info["security_id"],
                "error": str(error)
            })
            print(f"{symbol}: error: {error}")

    pd.DataFrame(diagnostics).to_csv("output/diagnostics.csv", index=False)
    prices = pd.concat(all_prices).sort_values(["symbol", "date"])
    two_percent_days = analyze(prices)
    prices.to_csv("output/prices.csv", index=False)
    two_percent_days.to_csv("output/two_percent_days.csv", index=False)

    print("")
    print("Finished.")
    print(f"Price rows: {len(prices)}")
    print(f"Days with at least 2 percent increase: {len(two_percent_days)}")
    print("Files created:")
    print("| output/prices.csv")
    print("| output/two_percent_days.csv")
    print("| output/diagnostics.csv")

    if not two_percent_days.empty:
        print("")
        print(two_percent_days.to_string(index=False))

if __name__ == "__main__":
    main()