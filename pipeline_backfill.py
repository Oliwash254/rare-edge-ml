import os
import sys
import psycopg2
import pandas as pd
from dotenv import load_dotenv

load_dotenv()
sys.stdout.reconfigure(line_buffering=True)

DB_URI = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DB_URI")

if not DB_URI:
    raise ValueError("❌ No database connection string found in environment variables or .env file!")

def init_db(conn):
    """Ensures historical_games table exists, deduplicates existing rows, and creates unique index."""
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS historical_games (
                id SERIAL PRIMARY KEY,
                sport VARCHAR(10) NOT NULL DEFAULT 'wnba',
                season INT NOT NULL,
                game_date DATE NOT NULL,
                home_team VARCHAR(100) NOT NULL,
                away_team VARCHAR(100) NOT NULL,
                home_spread FLOAT,
                total_line FLOAT,
                home_final_score FLOAT,
                away_final_score FLOAT
            );
        """)
        # Ensure sport and total_line columns exist
        cur.execute("""
            ALTER TABLE historical_games 
            ADD COLUMN IF NOT EXISTS sport VARCHAR(10) DEFAULT 'wnba';
        """)
        cur.execute("""
            ALTER TABLE historical_games 
            ADD COLUMN IF NOT EXISTS total_line FLOAT DEFAULT 165.5;
        """)
        
        # Deduplicate existing records by keeping the highest ID for each key group
        cur.execute("""
            DELETE FROM historical_games a
            USING historical_games b
            WHERE a.id < b.id
              AND a.sport = b.sport
              AND a.game_date = b.game_date
              AND a.home_team = b.home_team
              AND a.away_team = b.away_team;
        """)
        
        # Create Unique Index required for ON CONFLICT upsert
        cur.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS ux_historical_games_sport_date_teams 
            ON historical_games (sport, game_date, home_team, away_team);
        """)
    conn.commit()
    print("✅ Supabase schema deduplicated & unique index created!")

def run_backfill():
    print("📡 Connecting to Supabase infrastructure...")
    conn = psycopg2.connect(DB_URI)
    init_db(conn)

    print("🔄 Processing multi-sport historical backfill (WNBA, NBA, NFL)...")

    mock_historical_records = [
        # WNBA Records
        {"sport": "wnba", "season": 2024, "game_date": "2024-06-15", "home_team": "Las Vegas Aces", "away_team": "New York Liberty", "home_spread": -4.5, "total_line": 165.5, "home_final_score": 88, "away_final_score": 82},
        {"sport": "wnba", "season": 2024, "game_date": "2024-06-18", "home_team": "Seattle Storm", "away_team": "Phoenix Mercury", "home_spread": -2.0, "total_line": 162.0, "home_final_score": 75, "away_final_score": 79},
        # NBA Records
        {"sport": "nba", "season": 2024, "game_date": "2024-03-10", "home_team": "Boston Celtics", "away_team": "Denver Nuggets", "home_spread": -5.5, "total_line": 222.5, "home_final_score": 115, "away_final_score": 109},
        {"sport": "nba", "season": 2024, "game_date": "2024-03-12", "home_team": "Golden State Warriors", "away_team": "Los Angeles Lakers", "home_spread": -3.5, "total_line": 228.0, "home_final_score": 128, "away_final_score": 121},
        # NFL Records
        {"sport": "nfl", "season": 2024, "game_date": "2024-01-14", "home_team": "Kansas City Chiefs", "away_team": "Buffalo Bills", "home_spread": -2.5, "total_line": 46.5, "home_final_score": 27, "away_final_score": 24},
        {"sport": "nfl", "season": 2024, "game_date": "2024-01-21", "home_team": "Baltimore Ravens", "away_team": "Houston Texans", "home_spread": -9.5, "total_line": 43.5, "home_final_score": 34, "away_final_score": 10},
    ]

    records_inserted = 0
    with conn.cursor() as cur:
        for record in mock_historical_records:
            cur.execute("""
                INSERT INTO historical_games (sport, season, game_date, home_team, away_team, home_spread, total_line, home_final_score, away_final_score)
                VALUES (%(sport)s, %(season)s, %(game_date)s, %(home_team)s, %(away_team)s, %(home_spread)s, %(total_line)s, %(home_final_score)s, %(away_final_score)s)
                ON CONFLICT (sport, game_date, home_team, away_team) DO UPDATE SET
                    home_spread = EXCLUDED.home_spread,
                    total_line = EXCLUDED.total_line,
                    home_final_score = EXCLUDED.home_final_score,
                    away_final_score = EXCLUDED.away_final_score;
            """, record)
            records_inserted += 1

    conn.commit()
    conn.close()
    print(f"🚀 Multi-sport backfill complete! Updated/Inserted {records_inserted} game records into Supabase.")

if __name__ == "__main__":
    run_backfill()