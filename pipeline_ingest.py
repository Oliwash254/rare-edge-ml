import os
import requests
import psycopg2
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("ODDS_API_KEY")
DB_URI = os.getenv("SUPABASE_DB_URI") or os.getenv("DATABASE_URL")

if not DB_URI:
    raise ValueError("❌ No database connection string found in .env!")

def init_db(conn):
    """Ensures historical_games exists, updates schema, drops legacy indexes, and creates game_id index."""
    with conn.cursor() as cur:
        # 1. Base table creation
        cur.execute("""
            CREATE TABLE IF NOT EXISTS historical_games (
                id SERIAL PRIMARY KEY,
                game_id VARCHAR(100),
                sport VARCHAR(20) NOT NULL DEFAULT 'wnba',
                season INT NOT NULL,
                game_date TIMESTAMP WITH TIME ZONE NOT NULL,
                home_team VARCHAR(100) NOT NULL,
                away_team VARCHAR(100) NOT NULL
            );
        """)
        
        # 2. Add line movement tracking columns if missing
        cur.execute("""
            ALTER TABLE historical_games 
            ADD COLUMN IF NOT EXISTS game_id VARCHAR(100),
            ADD COLUMN IF NOT EXISTS opening_spread FLOAT,
            ADD COLUMN IF NOT EXISTS closing_spread FLOAT,
            ADD COLUMN IF NOT EXISTS time_of_spread_movement TIMESTAMP WITH TIME ZONE,
            ADD COLUMN IF NOT EXISTS opening_total FLOAT,
            ADD COLUMN IF NOT EXISTS closing_total FLOAT,
            ADD COLUMN IF NOT EXISTS time_of_total_movement TIMESTAMP WITH TIME ZONE,
            ADD COLUMN IF NOT EXISTS opening_moneyline_home FLOAT,
            ADD COLUMN IF NOT EXISTS closing_moneyline_home FLOAT,
            ADD COLUMN IF NOT EXISTS opening_moneyline_away FLOAT,
            ADD COLUMN IF NOT EXISTS closing_moneyline_away FLOAT,
            ADD COLUMN IF NOT EXISTS time_of_moneyline_movement TIMESTAMP WITH TIME ZONE;
        """)

        # 3. Drop legacy composite index if it exists so it doesn't conflict
        cur.execute("""
            DROP INDEX IF EXISTS ux_historical_games_sport_date_teams;
        """)

        # 4. Ensure unique index on game_id exists for ON CONFLICT (game_id)
        cur.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS ux_historical_games_game_id 
            ON historical_games (game_id);
        """)
    conn.commit()
    print("✅ Supabase schema, column migrations, and indexes verified!")

def fetch_historical_odds(sport, date_str):
    url = f"https://api.the-odds-api.com/v4/sports/{sport}/odds-history/"
    params = {
        "apiKey": API_KEY,
        "regions": "us",
        "markets": "h2h,spreads,totals",
        "date": date_str,
        "oddsFormat": "american"
    }
    
    print(f"📡 Requesting historical logs for {sport} at {date_str}...")
    try:
        response = requests.get(url, params=params)
        if response.status_code != 200:
            print(f"❌ Error fetching from API ({response.status_code}): {response.text}")
            return []
        return response.json().get("data", [])
    except Exception as e:
        print(f"❌ Network request exception: {e}")
        return []

def parse_and_map_game(game_item, sport, season):
    game_id = game_item.get("id")
    game_date = game_item.get("commence_time")
    home_team = game_item.get("home_team")
    away_team = game_item.get("away_team")
    
    clean_sport = sport.split("_")[-1]

    record = {
        "game_id": game_id,
        "sport": clean_sport,
        "season": season,
        "game_date": game_date,
        "home_team": home_team,
        "away_team": away_team,
        "opening_spread": None, "closing_spread": None, "time_of_spread_movement": None,
        "opening_total": None, "closing_total": None, "time_of_total_movement": None,
        "opening_moneyline_home": None, "closing_moneyline_home": None,
        "opening_moneyline_away": None, "closing_moneyline_away": None, "time_of_moneyline_movement": None
    }
    
    bookmakers = game_item.get("bookmakers", [])
    if bookmakers:
        main_book = bookmakers[0]
        markets = main_book.get("markets", [])
        
        for m in markets:
            m_type = m.get("key")
            last_update = m.get("last_update")
            outcomes = m.get("outcomes", [])
            
            if m_type == "spreads":
                for out in outcomes:
                    if out.get("name") == home_team:
                        record["closing_spread"] = out.get("point")
                        record["opening_spread"] = out.get("point")
                        record["time_of_spread_movement"] = last_update
            elif m_type == "totals":
                for out in outcomes:
                    if out.get("name") == "Over":
                        record["closing_total"] = out.get("point")
                        record["opening_total"] = out.get("point")
                        record["time_of_total_movement"] = last_update
            elif m_type == "h2h":
                for out in outcomes:
                    if out.get("name") == home_team:
                        record["closing_moneyline_home"] = out.get("price")
                        record["opening_moneyline_home"] = out.get("price")
                        record["time_of_moneyline_movement"] = last_update
                    elif out.get("name") == away_team:
                        record["closing_moneyline_away"] = out.get("price")
                        record["opening_moneyline_away"] = out.get("price")
                        
    return record

def push_to_supabase(records):
    if not records:
        print("ℹ️ No records parsed to ingest.")
        return
        
    conn = psycopg2.connect(DB_URI)
    init_db(conn)
    cursor = conn.cursor()
    
    upsert_query = """
    INSERT INTO historical_games (
        game_id, sport, season, game_date, home_team, away_team,
        opening_spread, closing_spread, time_of_spread_movement,
        opening_total, closing_total, time_of_total_movement,
        opening_moneyline_home, closing_moneyline_home,
        opening_moneyline_away, closing_moneyline_away, time_of_moneyline_movement
    ) VALUES (
        %(game_id)s, %(sport)s, %(season)s, %(game_date)s, %(home_team)s, %(away_team)s,
        %(opening_spread)s, %(closing_spread)s, %(time_of_spread_movement)s,
        %(opening_total)s, %(closing_total)s, %(time_of_total_movement)s,
        %(opening_moneyline_home)s, %(closing_moneyline_home)s,
        %(opening_moneyline_away)s, %(closing_moneyline_away)s, %(time_of_moneyline_movement)s
    )
    ON CONFLICT (game_id) DO UPDATE SET
        closing_spread = EXCLUDED.closing_spread,
        closing_total = EXCLUDED.closing_total,
        closing_moneyline_home = EXCLUDED.closing_moneyline_home,
        closing_moneyline_away = EXCLUDED.closing_moneyline_away;
    """
    
    try:
        print(f"📦 Shipping {len(records)} parsed records to Supabase...")
        for rec in records:
            cursor.execute(upsert_query, rec)
        conn.commit()
        print("✅ Success! Data synced into Supabase with no issues.")
    except Exception as e:
        conn.rollback()
        print(f"❌ Database error during write: {e}")
    finally:
        cursor.close()
        conn.close()

if __name__ == "__main__":
    raw_games = fetch_historical_odds(sport="baseball_mlb", date_str="2024-05-20T18:00:00Z")
    parsed_records = [parse_and_map_game(g, "baseball_mlb", 2024) for g in raw_games if g]
    push_to_supabase(parsed_records)