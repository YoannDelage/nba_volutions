"""
Pipeline de mise a jour quotidienne du dataset NBA.
Executer chaque matin : python daily_update.py
"""

import time
import cloudscraper
import pandas as pd
from datetime import date, timedelta
from io import StringIO
from pathlib import Path

# ─── CONFIG ──────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent
CSV_RAW = BASE_DIR / "data" / "bbref_player_gamelogs_2021_2026.csv"
CSV_FEATURED = BASE_DIR / "data" / "bbref_gamelogs_featured.csv"
DELAY = 3.5

SEASON_CALENDAR = {
    "2020-21": (pd.Timestamp("2020-12-22"), pd.Timestamp("2021-05-16")),
    "2021-22": (pd.Timestamp("2021-10-19"), pd.Timestamp("2022-04-10")),
    "2022-23": (pd.Timestamp("2022-10-18"), pd.Timestamp("2023-04-09")),
    "2023-24": (pd.Timestamp("2023-10-24"), pd.Timestamp("2024-04-14")),
    "2024-25": (pd.Timestamp("2024-10-22"), pd.Timestamp("2025-04-13")),
    "2025-26": (pd.Timestamp("2025-10-20"), pd.Timestamp("2026-04-12")),
}

scraper = cloudscraper.create_scraper(browser={"browser": "chrome", "platform": "windows"})


# ─── ÉTAPE 1 : SCRAPER LES MATCHS MANQUANTS ─────────────────────────
def fetch_daily_box_scores(d):
    url = f"https://www.basketball-reference.com/friv/dailyleaders.cgi?month={d.month}&day={d.day}&year={d.year}"
    resp = scraper.get(url)
    if resp.status_code == 429:
        print(f"  Rate limited, pause 60s...")
        time.sleep(60)
        resp = scraper.get(url)
    if resp.status_code != 200:
        return None
    try:
        tables = pd.read_html(StringIO(resp.text))
        if not tables:
            return None
        df = tables[0]
        df = df[df["Rk"] != "Rk"]
        df["date"] = d
        return df
    except ValueError:
        return None


def update_raw_data():
    print("=" * 60)
    print("ETAPE 1 : Mise a jour des donnees brutes")
    print("=" * 60)

    if Path(CSV_RAW).exists():
        df_existing = pd.read_csv(CSV_RAW)
        df_existing["date"] = pd.to_datetime(df_existing["date"], format="mixed")
        last_date = df_existing["date"].max().date()
        print(f"Dernier match en base : {last_date}")
    else:
        print(f"ERREUR : {CSV_RAW} introuvable. Lancer d'abord glbbref.ipynb.")
        return None

    yesterday = date.today() - timedelta(days=1)
    dates_to_fetch = []
    current = last_date + timedelta(days=1)
    while current <= yesterday:
        dates_to_fetch.append(current)
        current += timedelta(days=1)

    if not dates_to_fetch:
        print("Deja a jour !")
        return df_existing

    print(f"Dates a recuperer : {len(dates_to_fetch)} ({dates_to_fetch[0]} -> {dates_to_fetch[-1]})")

    new_data = []
    for i, d in enumerate(dates_to_fetch):
        df = fetch_daily_box_scores(d)
        if df is not None and len(df) > 0:
            new_data.append(df)
            print(f"  [{i+1}/{len(dates_to_fetch)}] {d} -- {len(df)} joueurs")
        else:
            print(f"  [{i+1}/{len(dates_to_fetch)}] {d} -- pas de matchs")
        time.sleep(DELAY)

    if new_data:
        df_new = pd.concat(new_data, ignore_index=True)
        df_all = pd.concat([df_existing, df_new], ignore_index=True)
        df_all.to_csv(CSV_RAW, index=False)
        print(f"\n{len(df_new)} nouvelles lignes ajoutees -> {CSV_RAW} ({len(df_all)} lignes)")
    else:
        df_all = df_existing
        print("\nAucun nouveau match trouve.")

    return df_all


# ─── ÉTAPE 2 : NETTOYAGE ────────────────────────────────────────────
def clean_data(df_all):
    print("\n" + "=" * 60)
    print("ETAPE 2 : Nettoyage")
    print("=" * 60)

    df_all["date"] = pd.to_datetime(df_all["date"], format="mixed")

    df_all.rename(columns={"Unnamed: 3": "Location", "Unnamed: 5": "Result"}, inplace=True, errors="ignore")
    if "Location" in df_all.columns:
        df_all["Location"] = df_all["Location"].fillna("vs")

    num_cols = ["FG", "FGA", "3P", "3PA", "FT", "FTA", "ORB", "DRB", "TRB", "AST", "STL", "BLK", "TOV", "PF", "PTS"]
    for c in num_cols:
        if c in df_all.columns:
            df_all[c] = pd.to_numeric(df_all[c], errors="coerce").fillna(0).astype(int)

    df_all["GmSc"] = pd.to_numeric(df_all.get("GmSc"), errors="coerce")
    df_all["+/-"] = pd.to_numeric(df_all.get("+/-"), errors="coerce")

    df_all["FG%"] = (df_all["FG"] / df_all["FGA"]).where(df_all["FGA"] > 0, 0).round(3)
    df_all["3P%"] = (df_all["3P"] / df_all["3PA"]).where(df_all["3PA"] > 0, 0).round(3)
    df_all["FT%"] = (df_all["FT"] / df_all["FTA"]).where(df_all["FTA"] > 0, 0).round(3)

    df_all["2P"] = df_all["FG"] - df_all["3P"]
    df_all["2PA"] = df_all["FGA"] - df_all["3PA"]
    df_all["2P%"] = (df_all["2P"] / df_all["2PA"]).where(df_all["2PA"] > 0, 0).round(3)
    df_all["MS"] = (df_all["FGA"] - df_all["FG"]) + (df_all["FTA"] - df_all["FT"])
    df_all["TS%"] = (df_all["PTS"] / (2 * (df_all["FGA"] + 0.44 * df_all["FTA"]))).where((df_all["FGA"] + df_all["FTA"]) > 0, 0).round(3)
    df_all["eFG%"] = ((df_all["FG"] + 0.5 * df_all["3P"]) / df_all["FGA"]).where(df_all["FGA"] > 0, 0).round(3)
    df_all["3PAr"] = (df_all["3PA"] / df_all["FGA"]).where(df_all["FGA"] > 0, 0).round(3)
    df_all["FTr"] = (df_all["FTA"] / df_all["FGA"]).where(df_all["FGA"] > 0, 0).round(3)
    df_all["AST/TOV"] = (df_all["AST"] / df_all["TOV"]).where(df_all["TOV"] > 0, 0).round(2)
    df_all["STK"] = df_all["STL"] + df_all["BLK"]
    df_all["PTS/FGA"] = (df_all["PTS"] / df_all["FGA"]).where(df_all["FGA"] > 0, 0).round(3)

    df_all["SCORE_TTFL"] = (
        df_all["PTS"] + df_all["TRB"] + df_all["AST"] + df_all["STL"] + df_all["BLK"]
        - df_all["TOV"]
        + 2 * df_all["FG"] - df_all["FGA"]
        + 2 * df_all["3P"] - df_all["3PA"]
        + 2 * df_all["FT"] - df_all["FTA"]
    )

    def minutes_to_float(mp):
        try:
            parts = str(mp).split(":")
            return int(parts[0]) + int(parts[1]) / 60 if len(parts) == 2 else float(mp)
        except:
            return 0.0

    df_all["MIN"] = df_all["MP"].apply(minutes_to_float).round(2)

    df_all["season"] = df_all["date"].apply(
        lambda d: f"{d.year-1}-{d.year % 100:02d}" if d.month <= 6 else f"{d.year}-{(d.year+1) % 100:02d}"
    )

    df_all = df_all.sort_values(["Player", "date"]).reset_index(drop=True)

    print(f"Shape apres nettoyage : {df_all.shape}")
    return df_all


# ─── ÉTAPE 3 : FEATURE ENGINEERING ──────────────────────────────────
def build_features(df_all):
    print("\n" + "=" * 60)
    print("ETAPE 3 : Feature Engineering")
    print("=" * 60)

    # Supprimer toutes les anciennes features pour recalcul propre
    keep_cols = [
        "Rk", "Player", "Tm", "Location", "Opp", "Result", "MP", "FG", "FGA", "FG%",
        "3P", "3PA", "3P%", "FT", "FTA", "FT%", "ORB", "DRB", "TRB", "AST", "STL",
        "BLK", "TOV", "PF", "PTS", "+/-", "GmSc", "date", "season", "2P", "2PA", "2P%",
        "MS", "TS%", "eFG%", "3PAr", "FTr", "AST/TOV", "STK", "PTS/FGA", "SCORE_TTFL", "MIN",
    ]
    df_all = df_all[[c for c in keep_cols if c in df_all.columns]].copy()

    g = df_all.groupby("Player")

    # 1. Rolling joueur
    print("  1/12 Rolling TTFL...")
    for w in [5, 10, 20]:
        df_all[f"TTFL_avg_L{w}"] = g["SCORE_TTFL"].transform(lambda x: x.shift(1).rolling(w, min_periods=1).mean()).round(2)
    df_all["TTFL_std_L10"] = g["SCORE_TTFL"].transform(lambda x: x.shift(1).rolling(10, min_periods=3).std()).round(2)
    for stat in ["PTS", "TRB", "AST", "MIN"]:
        for w in [5, 10]:
            df_all[f"{stat}_avg_L{w}"] = g[stat].transform(lambda x: x.shift(1).rolling(w, min_periods=1).mean()).round(2)
    df_all["GmSc_avg_L5"] = g["GmSc"].transform(lambda x: x.shift(1).rolling(5, min_periods=1).mean()).round(2)
    df_all["TTFL_trend"] = (df_all["TTFL_avg_L5"] - df_all["TTFL_avg_L20"]).round(2)

    # 2. Matchup
    print("  2/12 Matchup joueur vs adversaire...")
    gm = df_all.groupby(["Player", "Opp"])
    df_all["TTFL_vs_OPP_avg"] = gm["SCORE_TTFL"].transform(lambda x: x.shift(1).expanding(min_periods=1).mean()).round(2)
    df_all["TTFL_vs_OPP_count"] = gm.cumcount()
    df_all["PTS_vs_OPP_avg"] = gm["PTS"].transform(lambda x: x.shift(1).expanding(min_periods=1).mean()).round(2)
    df_all["TRB_vs_OPP_avg"] = gm["TRB"].transform(lambda x: x.shift(1).expanding(min_periods=1).mean()).round(2)

    # 3. Defense adversaire
    print("  3/12 Profil defensif adversaire...")
    opp_game = df_all.groupby(["Opp", "date"]).agg(
        opp_ttfl_allowed=("SCORE_TTFL", "sum"), opp_pts_allowed=("PTS", "sum"),
        opp_trb_allowed=("TRB", "sum"), opp_ast_allowed=("AST", "sum"), opp_pace_proxy=("FGA", "sum"),
    ).reset_index().sort_values(["Opp", "date"])
    g_opp = opp_game.groupby("Opp")
    for col in ["opp_ttfl_allowed", "opp_pts_allowed", "opp_trb_allowed", "opp_ast_allowed", "opp_pace_proxy"]:
        opp_game[f"{col}_L10"] = g_opp[col].transform(lambda x: x.shift(1).rolling(10, min_periods=3).mean()).round(2)
    df_all = df_all.merge(
        opp_game[["Opp", "date", "opp_ttfl_allowed_L10", "opp_pts_allowed_L10", "opp_trb_allowed_L10", "opp_ast_allowed_L10", "opp_pace_proxy_L10"]],
        on=["Opp", "date"], how="left",
    )

    # 4. Contexte
    print("  4/12 Contexte du match...")
    df_all["is_home"] = (df_all["Location"] == "vs").astype(int)
    df_all["days_rest"] = (df_all["date"] - g["date"].shift(1)).dt.days.fillna(7).clip(upper=10)
    df_all["is_b2b"] = (df_all["days_rest"] == 1).astype(int)

    def games_last_7d(group):
        dates = group["date"].values
        counts = []
        for i, d in enumerate(dates):
            window_start = d - pd.Timedelta(days=7)
            counts.append(((dates[:i] >= window_start) & (dates[:i] < d)).sum())
        return pd.Series(counts, index=group.index)
    df_all["games_last_7d"] = df_all.groupby("Player", group_keys=False).apply(games_last_7d)

    df_all["is_win"] = (df_all["Result"] == "W").astype(int)
    team_games = df_all.drop_duplicates(subset=["Tm", "date"]).sort_values(["Tm", "date"])
    team_games["win_streak"] = team_games.groupby("Tm")["is_win"].transform(
        lambda x: (x.groupby((x != x.shift()).cumsum()).cumcount() + 1) * (2 * x - 1)
    )
    team_games["win_streak"] = team_games.groupby("Tm")["win_streak"].shift(1).fillna(0).astype(int)
    df_all = df_all.merge(team_games[["Tm", "date", "win_streak"]], on=["Tm", "date"], how="left")
    df_all.drop(columns=["is_win"], inplace=True)

    # 5. Profil saison
    print("  5/12 Profil saison...")
    gs = df_all.groupby(["Player", "season"])
    df_all["TTFL_season_avg"] = gs["SCORE_TTFL"].transform(lambda x: x.shift(1).expanding().mean()).round(2)
    df_all["games_played_season"] = gs.cumcount()
    season_start = df_all["season"].map(lambda s: SEASON_CALENDAR.get(s, (pd.Timestamp("2020-01-01"), pd.Timestamp("2026-12-31")))[0])
    season_end = df_all["season"].map(lambda s: SEASON_CALENDAR.get(s, (pd.Timestamp("2020-01-01"), pd.Timestamp("2026-12-31")))[1])
    season_span = (season_end - season_start).dt.days.replace(0, 1)
    df_all["season_progress"] = ((df_all["date"] - season_start).dt.days / season_span).clip(0, 1).round(3)
    df_all["TTFL_season_rank"] = df_all.groupby(["season", "date"])["TTFL_season_avg"].rank(ascending=False, method="min")

    # 6. Temporel
    print("  6/12 Encodages temporels...")
    df_all["month"] = df_all["date"].dt.month
    df_all["day_of_week"] = df_all["date"].dt.dayofweek

    # 7. Upside
    print("  7/12 Explosivite...")
    df_all["TTFL_max_L20"] = g["SCORE_TTFL"].transform(lambda x: x.shift(1).rolling(20, min_periods=3).max()).round(1)
    df_all["TTFL_floor_L20"] = g["SCORE_TTFL"].transform(lambda x: x.shift(1).rolling(20, min_periods=3).min()).round(1)
    df_all["TTFL_pct_above_40_L20"] = g["SCORE_TTFL"].transform(lambda x: (x.shift(1) > 40).rolling(20, min_periods=3).mean()).round(3)

    # 8. Rolling box score complets
    print("  8/12 Rolling box score complets...")
    for stat in ["FG", "FGA", "3P", "3PA", "FT", "FTA", "STL", "BLK", "TOV", "MS", "MIN"]:
        for w in [2, 5, 10]:
            df_all[f"{stat}_avg_L{w}"] = g[stat].transform(lambda x: x.shift(1).rolling(w, min_periods=1).mean()).round(2)

    # 9. Momentum
    print("  9/12 Momentum...")
    df_all["TTFL_last_game"] = g["SCORE_TTFL"].shift(1)
    df_all["TTFL_momentum"] = (df_all["TTFL_last_game"] - df_all["TTFL_avg_L10"]).round(2)

    # 10. Tendance minutes/usage
    print("  10/12 Tendance minutes/usage...")
    df_all["MIN_trend"] = (df_all["MIN_avg_L2"] / df_all["MIN_avg_L10"]).where(df_all["MIN_avg_L10"] > 0, 1).round(3)
    df_all["FGA_trend"] = (df_all["FGA_avg_L2"] / df_all["FGA_avg_L10"]).where(df_all["FGA_avg_L10"] > 0, 1).round(3)

    # 11. Win streak adversaire
    print("  11/12 Win streak adversaire...")
    opp_results = df_all.drop_duplicates(subset=["Opp", "date"]).sort_values(["Opp", "date"]).copy()
    opp_results["opp_is_win"] = (opp_results["Result"] == "L").astype(int)
    opp_results["opp_win_streak"] = opp_results.groupby("Opp")["opp_is_win"].transform(
        lambda x: (x.groupby((x != x.shift()).cumsum()).cumcount() + 1) * (2 * x - 1)
    )
    opp_results["opp_win_streak"] = opp_results.groupby("Opp")["opp_win_streak"].shift(1).fillna(0).astype(int)
    df_all = df_all.merge(opp_results[["Opp", "date", "opp_win_streak"]], on=["Opp", "date"], how="left")

    # 12. Splits Home/Away
    print("  12/12 Splits Home/Away...")
    home_avg = df_all[df_all["is_home"] == 1].copy()
    home_avg["TTFL_home_avg"] = home_avg.groupby("Player")["SCORE_TTFL"].transform(lambda x: x.shift(1).expanding(min_periods=1).mean()).round(2)
    away_avg = df_all[df_all["is_home"] == 0].copy()
    away_avg["TTFL_away_avg"] = away_avg.groupby("Player")["SCORE_TTFL"].transform(lambda x: x.shift(1).expanding(min_periods=1).mean()).round(2)
    df_all = df_all.merge(home_avg[["Player", "date", "TTFL_home_avg"]], on=["Player", "date"], how="left")
    df_all = df_all.merge(away_avg[["Player", "date", "TTFL_away_avg"]], on=["Player", "date"], how="left")
    df_all = df_all.sort_values(["Player", "date"])
    df_all["TTFL_home_avg"] = df_all.groupby("Player")["TTFL_home_avg"].ffill()
    df_all["TTFL_away_avg"] = df_all.groupby("Player")["TTFL_away_avg"].ffill()
    df_all["TTFL_home_away_diff"] = (df_all["TTFL_home_avg"] - df_all["TTFL_away_avg"]).round(2)

    print(f"\nShape finale : {df_all.shape}")
    return df_all


# ─── MAIN ────────────────────────────────────────────────────────────
if __name__ == "__main__":
    df = update_raw_data()
    if df is not None:
        df = clean_data(df)
        df = build_features(df)
        df.to_csv(CSV_FEATURED, index=False)
        print(f"\n{'='*60}")
        print(f"TERMINE -- {CSV_FEATURED} sauvegarde ({len(df)} lignes, {len(df.columns)} colonnes)")
        print(f"{'='*60}")
