import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

DB_URI = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DB_URI")

if not DB_URI:
    raise ValueError("❌ No database URI found in environment variables!")

def recreate_table():
    print("🛠️ Rebuilding historical_games schema with complete betting & game metrics...")
    conn = psycopg2.connect(DB_URI)
    cursor = conn.cursor()
    
    # Drop existing incomplete table
    cursor.execute("DROP TABLE IF EXISTS historical_games CASCADE;")
    
    # Complete table schema matching pipeline_backfill.py requirements
    create_table_query = """
    CREATE TABLE historical_games (
        id SERIAL PRIMARY KEY,
        game_id VARCHAR(100) UNIQUE,
        sport VARCHAR(20),
        season INT,
        game_date DATE,
        home_team VARCHAR(100),
        away_team VARCHAR(100),
        home_spread FLOAT,
        away_spread FLOAT,
        total_over_under FLOAT,
        home_final_score INT,
        away_final_score INT,
        actual_home_margin FLOAT,
        home_covered_spread INT,
        home_rest FLOAT,
        away_rest FLOAT,
        home_b2b INT,
        away_b2b INT,
        home_cover_margin FLOAT,
        away_cover_margin FLOAT,
        net_rest_advantage FLOAT,
        net_market_edge FLOAT
    );
    """
    cursor.execute(create_table_query)
    conn.commit()
    cursor.close()
    conn.close()
    print("✅ Table historical_games created with all required betting columns!")

if __name__ == "__main__":
    recreate_table()