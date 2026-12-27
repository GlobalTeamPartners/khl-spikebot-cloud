"""
Analytics Core - Dynamic Evolving Knowledge Base
Хранилище динамических знаний, профилей команд, игроков и ситуационных паттернов.
Автоматически адаптируется и обновляет статистические характеристики после каждого матча.
"""

import os
import json
import sqlite3
from datetime import datetime
from typing import Dict, Any, List, Optional

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "knowledge_base.sqlite")
JSON_EXPORT_PATH = os.path.join(os.path.dirname(__file__), "..", "knowledge_base_export.json")

class KnowledgeBase:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()
        self._seed_initial_data_if_empty()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            # 1. Таблица команд
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS teams (
                name TEXT PRIMARY KEY,
                games_tracked INTEGER DEFAULT 0,
                avg_shots_per_game REAL DEFAULT 28.5,
                shots_per_goal REAL DEFAULT 10.5,
                faceoff_win_rate REAL DEFAULT 50.0,
                blocked_shots_per_game REAL DEFAULT 12.0,
                powerplay_conversion REAL DEFAULT 19.5,
                penalty_kill_rate REAL DEFAULT 81.0,
                comeback_resilience REAL DEFAULT 0.45,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # 2. Таблица игроков
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS players (
                name TEXT PRIMARY KEY,
                team TEXT,
                role TEXT,
                games_tracked INTEGER DEFAULT 0,
                avg_shots_per_game REAL DEFAULT 2.0,
                goals INTEGER DEFAULT 0,
                conversion_rate REAL DEFAULT 0.09,
                streak_momentum REAL DEFAULT 1.0,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # 3. Таблица ситуационных паттернов (Situational Patterns / Game State Edges)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS situational_patterns (
                pattern_key TEXT PRIMARY KEY,
                category TEXT,
                occurrences INTEGER DEFAULT 0,
                successes INTEGER DEFAULT 0,
                historical_probability REAL DEFAULT 0.5,
                calibrated_confidence REAL DEFAULT 0.5,
                expected_value_edge REAL DEFAULT 0.0,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # 4. Таблица прогнозов для сопоставления с исходами (Predictions Ledger)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS predictions (
                prediction_id TEXT PRIMARY KEY,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                match_id TEXT,
                match_name TEXT,
                period INTEGER,
                prediction_type TEXT,
                predicted_outcome TEXT,
                predicted_probability REAL,
                quality_score REAL,
                quality_tier TEXT,
                feature_snapshot TEXT,
                is_resolved INTEGER DEFAULT 0,
                actual_outcome TEXT DEFAULT NULL,
                was_correct INTEGER DEFAULT NULL,
                brier_score REAL DEFAULT NULL,
                resolved_at TIMESTAMP DEFAULT NULL,
                resolution_notes TEXT DEFAULT NULL
            )
            """)

            # 5. Таблица метрик самообучения и динамики точности (Model Evolution History)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS model_evolution (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                sample_count INTEGER,
                win_rate REAL,
                brier_score REAL,
                log_loss REAL,
                drift_detected INTEGER DEFAULT 0,
                weights_snapshot TEXT,
                diagnostic_summary TEXT
            )
            """)

            conn.commit()

    def _seed_initial_data_if_empty(self):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as cnt FROM teams")
            if cursor.fetchone()["cnt"] == 0:
                # Импортируем исходные данные из season_stats.json если есть
                season_file = os.path.join(os.path.dirname(__file__), "..", "season_stats.json")
                if os.path.exists(season_file):
                    try:
                        with open(season_file, "r", encoding="utf-8") as f:
                            season_data = json.load(f)
                            for team_name, data in season_data.items():
                                spg = data.get("shots_per_goal", 10.5)
                                cursor.execute("""
                                INSERT OR REPLACE INTO teams (name, shots_per_goal, games_tracked)
                                VALUES (?, ?, ?)
                                """, (team_name, float(spg), 15))
                    except Exception as e:
                        print(f"Warning seeding teams: {e}")

                # Импортируем исходные данные из player_stats.json если есть
                player_file = os.path.join(os.path.dirname(__file__), "..", "player_stats.json")
                if os.path.exists(player_file):
                    try:
                        with open(player_file, "r", encoding="utf-8") as f:
                            p_data = json.load(f)
                            for pl_name, data in p_data.items():
                                cursor.execute("""
                                INSERT OR REPLACE INTO players 
                                (name, team, role, games_tracked, avg_shots_per_game, goals, conversion_rate)
                                VALUES (?, ?, ?, ?, ?, ?, ?)
                                """, (
                                    pl_name,
                                    data.get("team", ""),
                                    data.get("role", "нападающий"),
                                    data.get("games", 15),
                                    float(data.get("avg_shots", 2.0)),
                                    int(data.get("goals", 3)),
                                    round(data.get("goals", 3) / max(1, data.get("avg_shots", 2.0) * data.get("games", 15)), 3)
                                ))
                    except Exception as e:
                        print(f"Warning seeding players: {e}")

                # Засеиваем ключевые ситуационные паттерны хоккея
                initial_patterns = [
                    ("SHOT_ANOMALY_HIGH_NEXT_GOAL", "next_goal", 120, 89, 0.74, 0.72, 0.14),
                    ("DEFENSE_WALL_UNDER_PERIOD", "total_goals", 85, 62, 0.73, 0.71, 0.12),
                    ("FACEOFF_DOMINANCE_PERIOD_WIN", "period_outcome", 95, 67, 0.705, 0.69, 0.11),
                    ("LATE_PERIOD_EMPTY_NET_GOAL", "empty_net", 50, 41, 0.82, 0.80, 0.18),
                    ("MOMENTUM_SHOT_SURGE_WIN", "period_outcome", 110, 81, 0.736, 0.72, 0.13),
                    ("BACK_TO_BACK_FATIGUE_THIRD_PERIOD", "stamina_drop", 64, 46, 0.718, 0.70, 0.15)
                ]
                for p_key, cat, occ, succ, prob, conf, edge in initial_patterns:
                    cursor.execute("""
                    INSERT OR REPLACE INTO situational_patterns 
                    (pattern_key, category, occurrences, successes, historical_probability, calibrated_confidence, expected_value_edge)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (p_key, cat, occ, succ, prob, conf, edge))

                conn.commit()

    def get_team(self, team_name: str) -> Dict[str, Any]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM teams WHERE name = ? COLLATE NOCASE", (team_name,))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return {
                "name": team_name,
                "games_tracked": 0,
                "avg_shots_per_game": 28.5,
                "shots_per_goal": 10.5,
                "faceoff_win_rate": 50.0,
                "blocked_shots_per_game": 12.0,
                "powerplay_conversion": 19.5,
                "penalty_kill_rate": 81.0,
                "comeback_resilience": 0.45
            }

    def get_player(self, player_name: str) -> Dict[str, Any]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM players WHERE name = ? COLLATE NOCASE", (player_name,))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return {
                "name": player_name,
                "team": "Unknown",
                "role": "нападающий",
                "games_tracked": 0,
                "avg_shots_per_game": 2.0,
                "goals": 0,
                "conversion_rate": 0.08,
                "streak_momentum": 1.0
            }

    def get_pattern(self, pattern_key: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM situational_patterns WHERE pattern_key = ?", (pattern_key,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def update_pattern_outcome(self, pattern_key: str, success: bool):
        """Инкрементальное байесовское обновление паттерна при фиксации исхода"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM situational_patterns WHERE pattern_key = ?", (pattern_key,))
            row = cursor.fetchone()
            if row:
                occ = row["occurrences"] + 1
                succ = row["successes"] + (1 if success else 0)
                # Bayesian Laplace / Beta smoothing
                new_prob = round((succ + 1) / (occ + 2), 4)
                # Штраф за малую выборку и регуляризация
                confidence = round(new_prob * (1.0 - (1.0 / (1.0 + occ * 0.05))), 4)
                edge = round(max(0.0, new_prob - 0.52), 4)
                cursor.execute("""
                UPDATE situational_patterns 
                SET occurrences = ?, successes = ?, historical_probability = ?, calibrated_confidence = ?, expected_value_edge = ?, last_updated = CURRENT_TIMESTAMP
                WHERE pattern_key = ?
                """, (occ, succ, new_prob, confidence, edge, pattern_key))
            else:
                occ = 1
                succ = 1 if success else 0
                prob = round(succ / occ, 4)
                cursor.execute("""
                INSERT INTO situational_patterns (pattern_key, category, occurrences, successes, historical_probability, calibrated_confidence, expected_value_edge)
                VALUES (?, 'dynamic', ?, ?, ?, ?, ?)
                """, (pattern_key, occ, succ, prob, 0.5, 0.0))
            conn.commit()

    def update_team_stats(self, team_name: str, shots: int, goals: int, fo_pct: float, blocks: int):
        """Обновление экспоненциального скользящего среднего (EMA) для команды"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            curr = self.get_team(team_name)
            alpha = 0.15 # Вес последнего матча (скользящее обновление)
            
            new_games = curr.get("games_tracked", 0) + 1
            spg_match = shots / max(1, goals) if goals > 0 else shots
            new_spg = round(curr.get("shots_per_goal", 10.5) * (1 - alpha) + spg_match * alpha, 2)
            new_fo = round(curr.get("faceoff_win_rate", 50.0) * (1 - alpha) + fo_pct * alpha, 2)
            new_blocks = round(curr.get("blocked_shots_per_game", 12.0) * (1 - alpha) + blocks * alpha, 2)

            cursor.execute("""
            INSERT OR REPLACE INTO teams 
            (name, games_tracked, shots_per_goal, faceoff_win_rate, blocked_shots_per_game, last_updated)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (team_name, new_games, new_spg, new_fo, new_blocks))
            conn.commit()

    def update_player_stats(self, player_name: str, shots_in_match: int, goals: int, team: str = None):
        """Обновление показателей игрока и расчет импульса формы (momentum)"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            curr = self.get_player(player_name)
            new_games = curr.get("games_tracked", 0) + 1
            alpha = 0.20

            old_avg = curr.get("avg_shots_per_game", 2.0)
            new_avg = round(old_avg * (1 - alpha) + shots_in_match * alpha, 2)
            
            # Momentum: если игрок стреляет выше нормы несколько матчей подряд
            momentum = round(min(2.0, max(0.5, shots_in_match / max(0.8, old_avg))), 2)

            total_goals = curr.get("goals", 0) + goals
            conversion = round(total_goals / max(1, new_avg * new_games), 3)
            team_val = team if team else curr.get("team", "")

            cursor.execute("""
            INSERT OR REPLACE INTO players
            (name, team, role, games_tracked, avg_shots_per_game, goals, conversion_rate, streak_momentum, last_updated)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (player_name, team_val, curr.get("role", "нападающий"), new_games, new_avg, total_goals, conversion, momentum))
            conn.commit()

    def export_full_knowledge_to_json(self) -> str:
        """Экспорт всей базы знаний в переносимый JSON для продажи или бэкапа"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM teams")
            teams = [dict(r) for r in cursor.fetchall()]
            
            cursor.execute("SELECT * FROM players")
            players = [dict(r) for r in cursor.fetchall()]

            cursor.execute("SELECT * FROM situational_patterns")
            patterns = [dict(r) for r in cursor.fetchall()]

            cursor.execute("SELECT COUNT(*) as tot, AVG(was_correct) as winrate, AVG(brier_score) as brier FROM predictions WHERE is_resolved = 1")
            pred_stats = dict(cursor.fetchone() or {})

            payload = {
                "generated_at": datetime.now().isoformat(),
                "knowledge_version": "2.0-SelfLearning",
                "summary": {
                    "total_teams_profiled": len(teams),
                    "total_players_profiled": len(players),
                    "active_patterns": len(patterns),
                    "resolved_predictions_count": pred_stats.get("tot", 0),
                    "system_historical_winrate": round(float(pred_stats.get("winrate") or 0.0) * 100, 2),
                    "system_brier_score": round(float(pred_stats.get("brier") or 0.0), 4)
                },
                "situational_patterns": patterns,
                "teams": teams,
                "players": players
            }

            with open(JSON_EXPORT_PATH, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)

            return JSON_EXPORT_PATH
