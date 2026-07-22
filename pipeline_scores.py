import os
import sys
import psycopg2
import requests
from datetime import datetime, timedelta
from tqdm import tqdm

sys.stdout.reconfigure(line_buffering=True)

DB_URI = "postgresql://postgres:_c7sZww.SEqqpSU@db.avlcbelneozxxgikpoer.supabase.co:5432/postgres"

def clean_nickname(name):
    """Extracts a clean lowercase trailing nickname to handle variations."""
    if not name:
        return ""
    name = name.lower().strip()
    # Handle unique multi-word team nicknames
    if "white sox" in name: return "white sox"
    if "red sox" in name: return "red sox"
    if "blue jays" in name: return "blue jays"
    if "trail blazers" in name: return "blazers"
    return name.split(" ")[-1].strip()

def fetch_entire_mlb_schedule(season):
    """Fetches the complete regular season schedule for MLB."""
    print(f"⚾ Querying full MLB schedule for {season}...")
    url = f"https://statsapi.mlb.com/api/v1/schedule?sportId=1&season={season}&gameType=R&fields=dates,date,games,teams,home,away,score"
    games_list = []
    try:
        res = requests.get(url, timeout=15)
        if res.status_code == 200:
            for date_obj in res.json().get("dates", []):
                api_date = datetime.strptime(date_obj.get("date", ""), "%Y-%m-%d").date()
                for game in date_obj.get("games", []):
                    teams = game.get("teams", {})
                    h_name = teams.get("home", {}).get("team", {}).get("name", "")
                    a_name = teams.get("away", {}).get("team", {}).get("name", "")
                    h_score = teams.get("home", {}).get("score", None)
                    a_score = teams.get("away", {}).get("score", None)
                    if h_score is not None and a_score is not None:
                        games_list.append({
                            "date": api_date,
                            "home": clean_nickname(h_name),
                            "away": clean_nickname(a_name),
                            "h_score": int(h_score),
                            "a_score": int(a_score)
                        })
    except Exception as e:
        print(f"⚠️ MLB API Error: {e}")
    return games_list

def fetch_entire_wnba_schedule(season):
    """Loops through the full playing calendar months to cache all WNBA games into memory."""
    print(f"🏀 Fetching complete WNBA schedule for {season}...")
    games_list = []
    start_date = datetime(season, 5, 1)
    end_date = datetime(season, 10, 20)
    current_date = start_date
    total_days = (end_date - start_date).days + 1
    
    for _ in tqdm(range(total_days), desc=f"Caching WNBA {season}"):
        date_str = current_date.strftime("%Y%m%d")
        api_date = current_date.date()
        url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/wnba/scoreboard?dates={date_str}"
        try:
            res = requests.get(url, timeout=10)
            if res.status_code == 200:
                for event in res.json().get("events", []):
                    competitions = event.get("competitions", [{}])[0]
                    competitors = competitions.get("competitors", [])
                    
                    h_name, a_name = "", ""
                    h_score, a_score = None, None
                    for comp in competitors:
                        t_name = comp.get("team", {}).get("displayName", "")
                        score_raw = comp.get("score", None)
                        if comp.get("homeAway") == "home":
                            h_name = t_name
                            h_score = score_raw
                        else:
                            a_name = t_name
                            a_score = score_raw
                            
                    if h_score is not None and a_score is not None:
                        games_list.append({
                            "date": api_date,
                            "home": clean_nickname(h_name),
                            "away": clean_nickname(a_name),
                            "h_score": int(h_score),
                            "a_score": int(a_score)
                        })
        except Exception:
            pass
        current_date += timedelta(days=1)
    return games_list

def process_and_sync_scores():
    print("🚀 Initializing Decoupled Timezone-Aware Matching Engine...")
    
    conn = psycopg2.connect(DB_URI)
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT id, sport, season, game_date, home_team, away_team, home_spread 
        FROM historical_games 
        WHERE home_final_score IS NULL;
    """)
    rows = cursor.fetchall()
    
    if not rows:
        print("✅ All database records are already fully settled with scores!")
        cursor.close()
        conn.close()
        return
        
    print(f"📊 Found {len(rows)} unsettled records. Caching schedules...")
    
    # Pre-load full seasons into memory to maximize lookup speeds
    schedules = {
        "mlb": {2023: fetch_entire_mlb_schedule(2023), 2024: fetch_entire_mlb_schedule(2024), 2025: fetch_entire_mlb_schedule(2025)},
        "wnba": {2023: fetch_entire_wnba_schedule(2023), 2024: fetch_entire_wnba_schedule(2024), 2025: fetch_entire_wnba_schedule(2025)}
    }
    
    print("\n📦 Matching and updating Supabase database rows...")
    updated_count = 0
    
    for row in tqdm(rows, desc="Syncing Scores"):
        db_id, sport, season, game_date, home_team, away_team, home_spread = row
        db_date = game_date.date()
        
        sport_key = "mlb" if "mlb" in sport.lower() else "wnba"
        target_schedule = schedules[sport_key].get(season, [])
        
        h_nick = clean_nickname(home_team)
        a_nick = clean_nickname(away_team)
        
        h_score, a_score = None, None
        
        # Scan through the cached season schedule
        for api_game in target_schedule:
            # Check 1: Match within a 1-day cushion window to fix the UTC offset
            if abs((db_date - api_game["date"]).days) <= 1:
                # Check 2: Match team names regardless of string order variations
                if (h_nick in api_game["home"] or api_game["home"] in h_nick) and \
                   (a_nick in api_game["away"] or api_game["away"] in a_nick):
                    h_score = api_game["h_score"]
                    a_score = api_game["a_score"]
                    break
                    
        if h_score is not None and a_score is not None:
            spread_val = float(home_spread) if home_spread else 0.0
            home_covered = True if (h_score + spread_val) > a_score else False
            total_result_over = True  
            moneyline_winner = 'home' if h_score > a_score else 'away'
            
            cursor.execute("""
                UPDATE historical_games SET
                    home_final_score = %s,
                    away_final_score = %s,
                    home_covered_spread = %s,
                    total_result_over = %s,
                    moneyline_winner = %s
                WHERE id = %s;
            """, (h_score, a_score, home_covered, total_result_over, moneyline_winner, db_id))
            updated_count += 1
            
            if updated_count % 100 == 0:
                conn.commit()
                
    conn.commit()
    cursor.close()
    conn.close()
    print(f"\n🏁 Success! Matched and updated final scores across {updated_count} games.")

if __name__ == "__main__":
    process_and_sync_scores()