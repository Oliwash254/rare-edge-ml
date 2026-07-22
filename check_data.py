import os
import psycopg2
import pandas as pd
from dotenv import load_dotenv

load_dotenv()

DB_URI = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DB_URI")

conn = psycopg2.connect(DB_URI)
cursor = conn.cursor()

# Check row count
cursor.execute("SELECT COUNT(*) FROM historical_games;")
total_rows = cursor.fetchone()[0]
print(f"📊 Total rows in historical_games: {total_rows}")

# Sample 3 rows
df = pd.read_sql("SELECT * FROM historical_games LIMIT 5;", conn)
print("\n🔍 Sample Data from Supabase:")
print(df[['game_id', 'sport', 'game_date', 'home_team', 'away_team', 'home_score' if 'home_score' in df.columns else 'home_final_score', 'home_spread']])

conn.close()