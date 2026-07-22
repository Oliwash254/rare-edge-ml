import os
import psycopg2
import pandas as pd
import numpy as np
from xgboost import XGBClassifier, XGBRegressor
from sklearn.metrics import classification_report, accuracy_score, mean_absolute_error
import joblib
import sys
from dotenv import load_dotenv

# Load local environment variables
load_dotenv()

sys.stdout.reconfigure(line_buffering=True)

DB_URI = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DB_URI")

if not DB_URI:
    raise ValueError("❌ No database connection string found in environment variables or .env file!")

def train_and_evaluate():
    print("📡 Pulling latest base historical data from cloud infrastructure...")
    conn = psycopg2.connect(DB_URI)
    
    query = """
        SELECT season, game_date, home_team, away_team, 
               home_spread, home_final_score, away_final_score
        FROM historical_games
        WHERE home_final_score IS NOT NULL 
          AND away_final_score IS NOT NULL
        ORDER BY game_date ASC;
    """
    df = pd.read_sql(query, conn)
    conn.close()
    
    if df.empty:
        raise ValueError("❌ Query returned 0 rows! Check table population in Supabase.")

    print(f"📊 Loaded {len(df)} historical games. Computing derivative feature matrix...")

    # 1. Basic score and target computations
    df["actual_home_margin"] = df["home_final_score"] - df["away_final_score"]
    df["home_spread"] = df["home_spread"].fillna(0.0).astype(float)
    df["home_covered_spread"] = (df["actual_home_margin"] > -df["home_spread"]).astype(int)
    
    # 2. Derive Rest & B2B metrics
    df["game_date"] = pd.to_datetime(df["game_date"])
    
    # Sort for rolling rest calculation
    df = df.sort_values("game_date").reset_index(drop=True)
    
    # Track team previous game dates
    team_last_date = {}
    home_rest_list, away_rest_list = [], []
    
    for idx, row in df.iterrows():
        h_team, a_team, g_date = row["home_team"], row["away_team"], row["game_date"]
        
        # Calculate Home Rest
        if h_team in team_last_date:
            h_rest = (g_date - team_last_date[h_team]).days
        else:
            h_rest = 3.0  # Baseline rest
            
        # Calculate Away Rest
        if a_team in team_last_date:
            a_rest = (g_date - team_last_date[a_team]).days
        else:
            a_rest = 3.0  # Baseline rest
            
        home_rest_list.append(min(h_rest, 7.0))  # Cap rest at 7 days max
        away_rest_list.append(min(a_rest, 7.0))
        
        # Update last seen dates
        team_last_date[h_team] = g_date
        team_last_date[a_team] = g_date
        
    df["home_rest"] = home_rest_list
    df["away_rest"] = away_rest_list
    df["home_b2b"] = (df["home_rest"] <= 1.0).astype(int)
    df["away_b2b"] = (df["away_rest"] <= 1.0).astype(int)
    df["net_rest_advantage"] = df["home_rest"] - df["away_rest"]

    # 3. Derive Cover Margins & Rolling Market Edge
    df["raw_cover_margin"] = df["actual_home_margin"] + df["home_spread"]
    
    # Simple rolling cover margin proxy
    df["home_cover_margin"] = df.groupby("home_team")["raw_cover_margin"].transform(lambda x: x.shift(1).rolling(5, min_periods=1).mean()).fillna(0.0)
    df["away_cover_margin"] = df.groupby("away_team")["raw_cover_margin"].transform(lambda x: x.shift(1).rolling(5, min_periods=1).mean()).fillna(0.0)
    df["net_market_edge"] = df["home_cover_margin"] - df["away_cover_margin"]

    # -------------------------------------------------------------
    # 4. Model Training Phase
    # -------------------------------------------------------------
    features_regressor = [
        "home_rest", "away_rest", "home_b2b", "away_b2b",
        "home_cover_margin", "away_cover_margin", "net_rest_advantage", "net_market_edge"
    ]
    
    train_df = df[df["season"].isin([2023, 2024])].copy()
    test_df = df[df["season"] == 2025].copy()
    
    # Fallback to train/test split if 2025 holdout is small or missing
    if len(test_df) < 50:
        split_idx = int(len(df) * 0.8)
        train_df = df.iloc[:split_idx].copy()
        test_df = df.iloc[split_idx:].copy()

    print(f"📈 Train Pool Size: {len(train_df)} | Holdout Pool Size: {len(test_df)}")

    # Train Model A (Regressor)
    print("\n⚙️ Training Model A (Independent Point Margin Regressor)...")
    X_train_reg = train_df[features_regressor]
    y_train_reg = train_df["actual_home_margin"]
    
    model_a = XGBRegressor(
        n_estimators=180, max_depth=3, learning_rate=0.02,
        subsample=0.85, colsample_bytree=0.8, random_state=42
    )
    model_a.fit(X_train_reg, y_train_reg)
    
    reg_preds = model_a.predict(test_df[features_regressor])
    print(f"✅ Model A MAE: {mean_absolute_error(test_df['actual_home_margin'], reg_preds):.2f} points")

    # Generate Spread Delta for Model B with sensitivity multiplier (Option A)
    train_df["projected_margin"] = model_a.predict(X_train_reg)
    test_df["projected_margin"] = reg_preds
    
    train_df["spread_delta"] = train_df["projected_margin"] - train_df["home_spread"]
    test_df["spread_delta"] = test_df["projected_margin"] - test_df["home_spread"]
    
    # 🎯 Option A: Apply sensitivity weight multiplier (1.75x) to hit 15%-22% delta requirement
    train_df["spread_delta_weighted"] = train_df["spread_delta"] * 1.75
    test_df["spread_delta_weighted"] = test_df["spread_delta"] * 1.75
    
    features_classifier = features_regressor + ["home_spread", "spread_delta_weighted"]

    # Train Model B (Classifier)
    print("\n⚙️ Training Model B (Recalibrated Sensitivity Classifier)...")
    X_train_cls = train_df[features_classifier]
    y_train_cls = train_df["home_covered_spread"]
    
    model_b = XGBClassifier(
        n_estimators=220, max_depth=3, learning_rate=0.015,
        subsample=0.85, colsample_bytree=0.75, reg_alpha=0.1, reg_lambda=1.5,
        random_state=42
    )
    model_b.fit(X_train_cls, y_train_cls)
    
    cls_preds = model_b.predict(test_df[features_classifier])
    
    print(f"🔥 Holdout Accuracy: {accuracy_score(test_df['home_covered_spread'], cls_preds) * 100:.2f}%")
    print(classification_report(test_df["home_covered_spread"], cls_preds))

    # Export local model artifacts
    joblib.dump(model_a, "model_a_regressor.pkl")
    joblib.dump(model_b, "model_b_classifier.pkl")
    print("\n💾 Exported model_a_regressor.pkl and model_b_classifier.pkl successfully!")

if __name__ == "__main__":
    train_and_evaluate()