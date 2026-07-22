import os
import psycopg2
from dotenv import load_dotenv

# Load environmental configurations
load_dotenv()
DB_URI = os.getenv("SUPABASE_DB_URI")

def initialize_database():
    if not DB_URI:
        print("❌ Error: SUPABASE_DB_URI not found in your .env file.")
        return

    print("📡 Connecting to Supabase instance...")
    
    # The final approved SQL schema statement
    create_table_sql = """
    CREATE TABLE IF NOT EXISTS historical_games (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        game_id VARCHAR NOT NULL UNIQUE,
        sport VARCHAR NOT NULL,
        season INT NOT NULL,
        game_date TIMESTAMP WITH TIME ZONE NOT NULL,
        home_team VARCHAR NOT NULL,
        away_team VARCHAR NOT NULL,
        
        home_conference VARCHAR,
        away_conference VARCHAR,
        is_divisional_game BOOLEAN DEFAULT FALSE,

        -- Market Data Features
        opening_spread NUMERIC,
        closing_spread NUMERIC,
        time_of_spread_movement TIMESTAMP WITH TIME ZONE,
        
        opening_total NUMERIC,
        closing_total NUMERIC,
        time_of_total_movement TIMESTAMP WITH TIME ZONE,
        
        opening_moneyline_home INT,
        closing_moneyline_home INT,
        opening_moneyline_away INT,
        closing_moneyline_away INT,
        time_of_moneyline_movement TIMESTAMP WITH TIME ZONE,
        
        public_betting_percentage_spread_home NUMERIC,
        public_betting_percentage_total_over NUMERIC,

        -- H2H History Features
        h2h_last_5_ats_home_covers INT,
        h2h_last_5_totals_over_rate NUMERIC,
        h2h_home_team_win_pct_vs_away NUMERIC,

        -- Streak Features
        home_current_ats_streak INT,
        away_current_ats_streak INT,
        home_last_5_ats_record_pct NUMERIC,
        away_last_5_ats_record_pct NUMERIC,
        home_last_10_ats_record_pct NUMERIC,
        away_last_10_ats_record_pct NUMERIC,
        home_current_total_ou_streak INT,
        away_current_total_ou_streak INT,

        -- Fatigue Features
        home_days_rest INT,
        away_days_rest INT,
        home_travel_distance_miles INT,
        away_travel_distance_miles INT,
        home_is_back_to_back BOOLEAN,
        away_is_back_to_back BOOLEAN,
        home_games_played_last_7_days INT,
        away_games_played_last_7_days INT,

        -- Lineup & Injury Impact Features
        home_starter_availability_score NUMERIC,
        away_starter_availability_score NUMERIC,
        home_key_player_out_flag BOOLEAN,
        away_key_player_out_flag BOOLEAN,
        home_minutes_restriction_flag BOOLEAN,
        away_minutes_restriction_flag BOOLEAN,

        -- Situational Splits Features
        home_ats_record_current_role_pct NUMERIC,
        away_ats_record_current_role_pct NUMERIC,
        home_ats_record_after_win_pct NUMERIC,
        home_ats_record_after_loss_pct NUMERIC,
        away_ats_record_after_win_pct NUMERIC,
        away_ats_record_after_loss_pct NUMERIC,

        -- Specific Sport Performance Metrics
        home_offensive_rating NUMERIC,
        away_offensive_rating NUMERIC,
        home_defensive_rating NUMERIC,
        away_defensive_rating NUMERIC,
        home_pace NUMERIC,
        away_pace NUMERIC,
        
        -- MLB Specifics
        home_runs_per_game NUMERIC,                  
        away_runs_per_game NUMERIC,
        park_factor NUMERIC DEFAULT 1.0,             
        home_pitcher_name VARCHAR,                   
        away_pitcher_name VARCHAR,                   
        home_pitcher_era NUMERIC,                    
        away_pitcher_era NUMERIC,                    
        home_whip NUMERIC,                           
        away_whip NUMERIC,                           

        -- NCAAF Specifics (Phase 3 Prep)
        home_yards_per_play_offense NUMERIC,        
        away_yards_per_play_offense NUMERIC,        
        home_yards_per_play_defense NUMERIC,        
        away_yards_per_play_defense NUMERIC,        
        home_turnover_margin INT,                    
        away_turnover_margin INT,                    

        -- Ground Truth Targets
        home_final_score INT,
        away_final_score INT,
        home_covered_spread BOOLEAN,
        total_result_over BOOLEAN,
        moneyline_winner VARCHAR,
        
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_historical_games_sport_season ON historical_games(sport, season);
    """

    try:
        conn = psycopg2.connect(DB_URI)
        cursor = conn.cursor()
        
        print("🛠️ Executing table initialization statements...")
        cursor.execute(create_table_sql)
        
        conn.commit()
        print("✅ Success! 'historical_games' table and index initialized with no production interference.")
        
    except Exception as e:
        print(f"❌ Database connection failed: {e}")
    finally:
        if 'cursor' in locals(): cursor.close()
        if 'conn' in locals(): conn.close()

if __name__ == "__main__":
    initialize_database()