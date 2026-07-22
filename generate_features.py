import psycopg2
import pandas as pd
import numpy as np
import sys

sys.stdout.reconfigure(line_buffering=True)

DB_URI = "postgresql://postgres:_c7sZww.SEqqpSU@db.avlcbelneozxxgikpoer.supabase.co:5432/postgres"

def load_data_from_db():
    print("📡 Fetching historical baseline games from Supabase...")
    conn = psycopg2.connect(DB_URI)
    query = """
        SELECT id, sport, season, game_date, home_team, away_team, 
               home_spread, home_final_score, away_final_score
        FROM historical_games 
        WHERE home_final_score IS NOT NULL 
        ORDER BY game_date ASC;
    """
    df = pd.read_sql(query, conn)
    conn.close()
    return df

def engineer_advanced_rolling_features(df):
    print("🛠️ Engineering elite market-edge feature matrices...")
    
    df = df.sort_values(by="game_date").reset_index(drop=True)
    
    team_last_date = {}
    team_history = {}  # Tracks list of (actual_margin, closing_spread_they_faced)
    
    home_rest_list, away_rest_list = [], []
    home_b2b_list, away_b2b_list = [], []
    home_cover_margin_list, away_cover_margin_list = [], []
    
    for idx, row in df.iterrows():
        g_date = pd.to_datetime(row["game_date"])
        home, away = row["home_team"], row["away_team"]
        h_score, a_score = int(row["home_final_score"]), int(row["away_final_score"])
        h_spread = float(row["home_spread"]) if row["home_spread"] else 0.0
        
        # 1. Fatigue tracking
        if home in team_last_date:
            days = (g_date.date() - team_last_date[home]).days
            home_rest, home_b2b = min(days, 10), (1 if days <= 1 else 0)
        else:
            home_rest, home_b2b = 3, 0
            
        if away in team_last_date:
            days = (g_date.date() - team_last_date[away]).days
            away_rest, away_b2b = min(days, 10), (1 if days <= 1 else 0)
        else:
            away_rest, away_b2b = 3, 0
            
        # 2. Market-Edge Math: How much did they over/underperform the spread recently?
        if home in team_history and len(team_history[home]) > 0:
            # Net performance against lines over last 5 matches
            home_cover_margin = np.mean([act - sprd for act, sprd in team_history[home][-5:]])
        else:
            home_cover_margin = 0.0
            
        if away in team_history and len(team_history[away]) > 0:
            away_cover_margin = np.mean([act - sprd for act, sprd in team_history[away][-5:]])
        else:
            away_cover_margin = 0.0

        home_rest_list.append(home_rest)
        away_rest_list.append(away_rest)
        home_b2b_list.append(home_b2b)
        away_b2b_list.append(away_b2b)
        home_cover_margin_list.append(home_cover_margin)
        away_cover_margin_list.append(away_cover_margin)
        
        # 3. Dynamic State Updates for next rows
        team_last_date[home] = g_date.date()
        team_last_date[away] = g_date.date()
        
        if home not in team_history: team_history[home] = []
        if away not in team_history: team_history[away] = []
        
        # actual margin = team_score - opponent_score
        team_history[home].append((h_score - a_score, h_spread))
        team_history[away].append((a_score - h_score, -h_spread))

    df["home_rest"] = home_rest_list
    df["away_rest"] = away_rest_list
    df["home_b2b"] = home_b2b_list
    df["away_b2b"] = away_b2b_list
    df["home_cover_margin"] = home_cover_margin_list
    df["away_cover_margin"] = away_cover_margin_list
    
    # Mathematical edge variations
    df["net_rest_advantage"] = df["home_rest"] - df["away_rest"]
    df["net_market_edge"] = df["home_cover_margin"] - df["away_cover_margin"]
    
    return df

def upload_features_to_supabase(df):
    print("📤 Committing optimized features back to Supabase rows in safe batches...")
    conn = psycopg2.connect(DB_URI)
    cursor = conn.cursor()
    
    try:
        cursor.execute("ALTER TABLE historical_games ADD COLUMN IF NOT EXISTS home_cover_margin FLOAT;")
        cursor.execute("ALTER TABLE historical_games ADD COLUMN IF NOT EXISTS away_cover_margin FLOAT;")
        cursor.execute("ALTER TABLE historical_games ADD COLUMN IF NOT EXISTS net_market_edge FLOAT;")
        conn.commit()
    except Exception:
        conn.rollback()

    update_query = """
        UPDATE historical_games SET
            home_rest = %s, away_rest = %s, home_b2b = %s, away_b2b = %s,
            home_cover_margin = %s, away_cover_margin = %s,
            net_rest_advantage = %s, net_market_edge = %s
        WHERE id = %s;
    """
    
    batch_records = []
    for _, r in df.iterrows():
        batch_records.append((
            float(r["home_rest"]), float(r["away_rest"]), int(r["home_b2b"]), int(r["away_b2b"]),
            float(r["home_cover_margin"]), float(r["away_cover_margin"]),
            float(r["net_rest_advantage"]), float(r["net_market_edge"]),
            str(r["id"])
        ))
        
    # Chunk sizing configuration to prevent Supabase connection timeouts
    CHUNK_SIZE = 200
    total_records = len(batch_records)
    
    try:
        for i in range(0, total_records, CHUNK_SIZE):
            chunk = batch_records[i:i + CHUNK_SIZE]
            cursor.executemany(update_query, chunk)
            conn.commit()  # Instantly flush data out of memory buffer
            print(f"📦 Synchronized records {i} through {min(i + CHUNK_SIZE, total_records)}...")
            
        print(f"✅ Successfully wrote advanced market matrices across {total_records} records!")
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        print(f"❌ Feature write error: {e}")
    finally:
        cursor.close()
        conn.close()

if __name__ == "__main__":
    features_df = load_data_from_db()
    processed_df = engineer_advanced_rolling_features(features_df)
    upload_features_to_supabase(processed_df)
    print("\n🏁 Process Complete!")