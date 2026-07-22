import math
import time
import joblib
import jwt
import pandas as pd
from fastapi import FastAPI, HTTPException, Depends, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel

SECRET_KEY = "rare_edge_secret_key_change_in_production"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_SECONDS = 3600  # 1 hour

app = FastAPI(title="Rare Edge ML Inference Engine")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

DEMO_USERS_DB = {
    "admin": {
        "username": "admin",
        "password": "secretpassword123"
    }
}

# Load model artifacts on startup
try:
    model_a = joblib.load("model_a_regressor.pkl")
    model_b = joblib.load("model_b_classifier.pkl")
    print("✅ Model artifacts loaded successfully!")
except Exception as e:
    print(f"⚠️ Error loading models: {e}")

# Sport-Specific Variance & Baseline Configurations
SPORT_CONFIGS = {
    "wnba": {
        "spread_std_dev": 10.5,
        "total_std_dev": 12.0,
        "baseline_total": 166.0,
        "sensitivity_scaler": 2.15
    },
    "nba": {
        "spread_std_dev": 11.5,
        "total_std_dev": 14.0,
        "baseline_total": 224.0,
        "sensitivity_scaler": 2.10
    },
    "nfl": {
        "spread_std_dev": 13.5,
        "total_std_dev": 10.5,
        "baseline_total": 45.5,
        "sensitivity_scaler": 1.95
    }
}

class GamePredictionRequest(BaseModel):
    sport: str  # "wnba", "nba", or "nfl"
    home_team: str
    away_team: str
    home_spread: float
    total_line: float = 165.5
    home_rest: float = 3.0
    away_rest: float = 3.0
    home_cover_margin: float = 0.0
    away_cover_margin: float = 0.0

class Token(BaseModel):
    access_token: str
    token_type: str

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = time.time() + ACCESS_TOKEN_EXPIRE_SECONDS
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def verify_jwt_token(token: str = Depends(oauth2_scheme)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials or token expired",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
        return username
    except jwt.PyJWTError:
        raise credentials_exception

def margin_to_win_probability(projected_margin: float, std_dev: float) -> float:
    """Converts projected point margin to outright win probability using Normal CDF."""
    z = projected_margin / std_dev
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))

def total_to_over_probability(total_delta: float, std_dev: float) -> float:
    """Converts total margin delta to Over probability using Normal CDF."""
    z = total_delta / std_dev
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))

@app.get("/")
def read_root():
    return {"status": "online", "message": "Rare Edge ML API is running"}

@app.post("/token", response_model=Token)
def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    user = DEMO_USERS_DB.get(form_data.username)
    if not user or user["password"] != form_data.password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = create_access_token(data={"sub": user["username"]})
    return {"access_token": access_token, "token_type": "bearer"}

@app.post("/predict")
def predict_game(
    request: GamePredictionRequest,
    current_user: str = Depends(verify_jwt_token)
):
    sport_key = request.sport.lower()
    if sport_key not in SPORT_CONFIGS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported sport '{request.sport}'. Supported sports: {list(SPORT_CONFIGS.keys())}"
        )
    
    config = SPORT_CONFIGS[sport_key]

    # Compute derivative rest features
    home_b2b = 1 if request.home_rest <= 1.0 else 0
    away_b2b = 1 if request.away_rest <= 1.0 else 0
    net_rest_advantage = request.home_rest - request.away_rest
    net_market_edge = request.home_cover_margin - request.away_cover_margin

    reg_features = pd.DataFrame([{
        "home_rest": request.home_rest,
        "away_rest": request.away_rest,
        "home_b2b": home_b2b,
        "away_b2b": away_b2b,
        "home_cover_margin": request.home_cover_margin,
        "away_cover_margin": request.away_cover_margin,
        "net_rest_advantage": net_rest_advantage,
        "net_market_edge": net_market_edge
    }])

    # 1. Model A Point Margin Projection
    projected_margin = float(model_a.predict(reg_features)[0])
    spread_delta = projected_margin - request.home_spread

    # 2. Dynamic Moneyline Win Probabilities
    home_win_prob = margin_to_win_probability(projected_margin, config["spread_std_dev"])
    away_win_prob = 1.0 - home_win_prob

    # 3. Model B Spread Sensitivity Logic
    cls_features = reg_features.copy()
    cls_features["home_spread"] = request.home_spread
    cls_features["spread_delta_weighted"] = spread_delta * 1.75

    raw_probs = model_b.predict_proba(cls_features)[0]
    raw_prob = float(raw_probs[1])

    eps = 1e-7
    bounded_prob = max(eps, min(1.0 - eps, raw_prob))
    logit = math.log(bounded_prob / (1.0 - bounded_prob))
    calibrated_cover_prob = 1.0 / (1.0 + math.exp(-logit * config["sensitivity_scaler"]))

    # 4. Dynamic Game Totals Calculations
    rest_pace_impact = (request.home_rest + request.away_rest - 6.0) * (0.8 if sport_key != "nfl" else 0.2)
    projected_total = config["baseline_total"] + rest_pace_impact
    total_delta = projected_total - request.total_line

    over_prob = total_to_over_probability(total_delta, config["total_std_dev"])
    under_prob = 1.0 - over_prob

    return {
        "authenticated_user": current_user,
        "game_info": {
            "sport": request.sport.upper(),
            "home_team": request.home_team,
            "away_team": request.away_team,
            "variance_profile": {
                "spread_std_dev": config["spread_std_dev"],
                "total_std_dev": config["total_std_dev"]
            }
        },
        "spread_market": {
            "home_spread": request.home_spread,
            "projected_home_margin": round(projected_margin, 2),
            "spread_delta": round(spread_delta, 2),
            "home_cover_probability": round(calibrated_cover_prob, 4),
            "recommended_pick": "HOME_COVER" if calibrated_cover_prob > 0.52 else ("AWAY_COVER" if calibrated_cover_prob < 0.48 else "NO_EDGE")
        },
        "moneyline_market": {
            "home_win_probability": round(home_win_prob, 4),
            "away_win_probability": round(away_win_prob, 4),
            "fair_moneyline_home": int(-100 * (home_win_prob / (1.0 - home_win_prob))) if home_win_prob >= 0.50 else int(100 * ((1.0 - home_win_prob) / home_win_prob)),
            "fair_moneyline_away": int(-100 * (away_win_prob / (1.0 - away_win_prob))) if away_win_prob >= 0.50 else int(100 * ((1.0 - away_win_prob) / away_win_prob))
        },
        "totals_market": {
            "total_line": request.total_line,
            "projected_total": round(projected_total, 2),
            "total_delta": round(total_delta, 2),
            "over_probability": round(over_prob, 4),
            "under_probability": round(under_prob, 4),
            "recommended_pick": "OVER" if over_prob > 0.52 else ("UNDER" if over_prob < 0.48 else "NO_EDGE")
        }
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8001, reload=True)