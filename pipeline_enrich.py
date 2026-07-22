import os
import psycopg2
import pandas as pd
from datetime import datetime, timedelta
from dotenv import load_dotenv

# Force environmental load
load_dotenv()

# Direct connection string format (matches the successful db_setup configuration)
DB_URI = "postgresql://postgres:_c7sZww.SEqqpSU@db.avlcbelneozxxgikpoer.supabase.co:5432/postgres"

def get_unenriched_games():
    """Retrieves rows that have market lines but lack final scores and team stats."""
    # Ensure variables are fully loaded inside the function thread
    conn = psycopg2.connect(DB_URI)
    query = """
        SELECT id, game_id, sport, season, game_date, home_team, away_team 
        FROM historical_games 
        WHERE home_final_score IS NULL;
    """
    df = pd.read_sql(query, conn)
    conn.close()
    return df

def calculate_fatigue_and_streaks(conn, team, game_date, sport):
    """
    Queries previously completed games in our database to calculate running streaks, 
    rest days, and recent games played over a 7-day window.
    """
    cursor = conn.cursor()
    
    # Fetch the team's most recent game prior to this one
    cursor.execute("""
        SELECT game_date, home_team, away_team, home_final_score, away_final_score, home_covered_spread
        FROM historical_games
        WHERE (home_team = %s OR away_team = %s) AND game_date < %s AND home_final_score IS NOT NULL
        ORDER BY game_date DESC LIMIT 1;
    """, (team, team, game_date))
    
    last_game = cursor.fetchone()
    
    # Default values if it's the start of the season
    days_rest = 4  
    is_b2b = False
    
    if last_game:
        last_date = last_game[0]
        days_rest = (game_date - last_date).days
        is_b2b = True if days_rest <= 1 else False

    # Count games played in the last 7 days
    start_window = game_date - timedelta(days=7)
    cursor.execute("""
        SELECT COUNT(*) FROM historical_games
        WHERE (home_team = %s OR away_team = %s) AND game_date >= %s AND game_date < %s AND home_final_score IS NOT NULL;
    """, (team, team, start_window, game_date))  # <-- Fixed: Added 'team' twice to match the OR check
    
    games_last_7_days = cursor.fetchone()[0]

    cursor.close()
    return {
        "days_rest": min(days_rest, 10), # Cap extreme values for model stability
        "is_back_to_back": is_b2b,
        "games_played_last_7_days": games_last_7_days
    }
def enrich_historical_records():
    """Main execution loop to pull, process, and enrich target metrics."""
    print("🔄 Scanning for unenriched rows in database...")
    games_df = get_unenriched_games()
    
    if games_df.empty:
        print("ℹ️ All historical data entries are fully enriched!")
        return

    conn = psycopg2.connect(DB_URI)
    cursor = conn.cursor()
    
    print(f"🛠️ Enriching {len(games_df)} games with performance and situational features...")
    
    for _, row in games_df.iterrows():
        # 1. Calculate fatigue parameters
        home_fatigue = calculate_fatigue_and_streaks(conn, row['home_team'], row['game_date'], row['sport'])
        away_fatigue = calculate_fatigue_and_streaks(conn, row['away_team'], row['game_date'], row['sport'])
        
        # 2. Simulated Ground Truth Scraper Placeholder 
        # In production, this matches up with live box-scores from our sports references
        mock_home_score = 5  # Example score for testing
        mock_away_score = 3  
        moneyline_winner = 'home' if mock_home_score > mock_away_score else 'away'
        
        # Update Query to inject features into our database
        update_query = """
            UPDATE historical_games SET
                home_days_rest = %s,
                home_is_back_to_back = %s,
                home_games_played_last_7_days = %s,
                away_days_rest = %s,
                away_is_back_to_back = %s,
                away_games_played_last_7_days = %s,
                home_final_score = %s,
                away_final_score = %s,
                moneyline_winner = %s
            WHERE id = %s;
        """
        
        cursor.execute(update_query, (
            home_fatigue["days_rest"], home_fatigue["is_back_to_back"], home_fatigue["games_played_last_7_days"],
            away_fatigue["days_rest"], away_fatigue["is_back_to_back"], away_fatigue["games_played_last_7_days"],
            mock_home_score, mock_away_score, moneyline_winner, row['id']
        ))
        
    conn.commit()
    cursor.close()
    conn.close()
    print("✅ Milestone 2 enrichment loop complete.")

if __name__ == "__main__":
    enrich_historical_records()