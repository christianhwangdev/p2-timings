import snowflake.connector
import pandas as pd
import sqlite3
from contextlib import contextmanager
from pathlib import Path

def load_snowflake_creds(creds_file: str = "snowflake_creds.txt"):
    """Load credentials from a simple key=value text file."""
    creds = {}
    path = Path(creds_file).expanduser()
    
    if not path.exists():
        raise FileNotFoundError(f"❌ Credentials file not found: {creds_file}")
    
    with open(path, "r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                print(f"⚠️  Warning: Skipping invalid line {line_num}: {line}")
                continue
            key, value = [x.strip() for x in line.split("=", 1)]
            creds[key.upper()] = value
    
    required = {"ACCOUNT", "USER", "PASSWORD", "WAREHOUSE"}
    missing = required - set(creds.keys())
    if missing:
        raise ValueError(f"❌ Missing required credentials in file: {missing}")
    
    return creds


@contextmanager
def snowflake_connection(creds_file: str = "snowflake_creds.txt"):
    creds = load_snowflake_creds(creds_file)
    
    conn = snowflake.connector.connect(
        user=creds["USER"],
        password=creds["PASSWORD"],
        account=creds["ACCOUNT"],
        warehouse=creds["WAREHOUSE"],
        database="BIZ",
        schema="DBT",
        role="ZIPLINE_READ_ONLY",
    )
    try:
        yield conn
    finally:
        conn.close()


# ====================== MAIN SCRIPT ======================
if __name__ == "__main__":
    with snowflake_connection() as conn:
        cur = conn.cursor()
        
        # Using the raw table that actually works (powers P2_MISSIONS_AND_FLIGHTS)
        query = """
            select
              delivery_id,
              order_id,
              partner_id,
              partner_name,
              partner_site_id,
              partner_site_name,
              zipline_site_id,
              zipline_site_name,
              time_delivery_created_utc,
              time_delivered_utc
            from BIZ.DBT.FCT_P2_DELIVERIES
            where zipline_site_name is null
               or zipline_site_name not in ('Nest Z', 'Esparto', 'Nest 0')
            order by time_delivery_created_utc desc nulls last
            limit 1000
        """
        print("🔄 Running query on raw table FCT_P2_MISSION_FLIGHT (source of P2_MISSIONS_AND_FLIGHTS)...")
        cur.execute(query)
        df = cur.fetch_pandas_all()
        
        print(f"✅ Loaded {len(df):,} rows × {len(df.columns)} columns")
        print(df.head())
        
        # ================== SAVE TO FILES ==================
        base_name = "p2_missions_and_flights"
        
        # 1. CSV file (open in Excel, Google Sheets, etc.)
        csv_file = f"{base_name}.csv"
        df.to_csv(csv_file, index=False)
        print(f"💾 Saved {len(df):,} rows to {csv_file}")
        
        # 2. SQLite database (.db file)
        db_file = f"{base_name}.db"
        with sqlite3.connect(db_file) as sqlite_conn:
            df.to_sql("p2_missions_and_flights", sqlite_conn, if_exists="replace", index=False)
        print(f"💾 Saved {len(df):,} rows to SQLite database: {db_file}")
        
        print("\n🎉 Done! Open the CSV or .db file to explore the data.")
