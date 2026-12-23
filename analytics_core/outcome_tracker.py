"""
Analytics Core - Ground Truth Outcome Tracker
Модуль автоматического отслеживания исходов и верификации прогнозов.
Связывает каждый выданный прогноз с фактическим результатом матча/периода,
создавая непрерывный цикл обратной связи (Ground Truth Feedback Loop).
"""

import json
import sqlite3
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
from .knowledge_base import KnowledgeBase

class OutcomeTracker:
    def __init__(self, kb: Optional[KnowledgeBase] = None):
        self.kb = kb or KnowledgeBase()

    def record_prediction(self, pred: Dict[str, Any]):
        """Фиксация выданного предиктивного инсайта в журнале аудита"""
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT OR REPLACE INTO predictions (
                prediction_id, match_id, match_name, period,
                prediction_type, predicted_outcome, predicted_probability,
                quality_score, quality_tier, feature_snapshot, is_resolved
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """, (
                pred["prediction_id"],
                pred["match_id"],
                pred["match_name"],
                pred["period"],
                pred["prediction_type"],
                pred["predicted_outcome"],
                pred["predicted_probability"],
                pred["quality_score"],
                pred["quality_tier"],
                json.dumps(pred.get("feature_snapshot", {}), ensure_ascii=False)
            ))
            conn.commit()

    def get_unresolved_predictions(self, match_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            if match_id:
                cursor.execute("SELECT * FROM predictions WHERE is_resolved = 0 AND match_id = ?", (match_id,))
            else:
                cursor.execute("SELECT * FROM predictions WHERE is_resolved = 0")
            rows = cursor.fetchall()
            return [dict(r) for r in rows]

    def resolve_prediction(
        self,
        prediction_id: str,
        actual_outcome_str: str,
        was_correct: bool,
        notes: str = ""
    ) -> Dict[str, Any]:
        """
        Верификация прогноза: расчет ошибки (Brier score),
        обновление базы знаний и обучение паттерна
        """
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM predictions WHERE prediction_id = ?", (prediction_id,))
            row = cursor.fetchone()
            if not row:
                return {}

            p = dict(row)
            prob = float(p["predicted_probability"])
            y = 1.0 if was_correct else 0.0
            # Brier Score = (P - y)^2 (от 0.0 до 1.0, чем меньше - тем точнее калибровка)
            brier = round(pow(prob - y, 2), 4)

            cursor.execute("""
            UPDATE predictions 
            SET is_resolved = 1,
                actual_outcome = ?,
                was_correct = ?,
                brier_score = ?,
                resolved_at = CURRENT_TIMESTAMP,
                resolution_notes = ?
            WHERE prediction_id = ?
            """, (
                actual_outcome_str,
                1 if was_correct else 0,
                brier,
                notes,
                prediction_id
            ))
            conn.commit()

        # Байесовская корректировка соответствующего паттерна в Базе Знаний
        pattern_mapping = {
            "PLAYER_SHOTS_OVER": "SHOT_ANOMALY_HIGH_NEXT_GOAL",
            "PLAYER_ANYTIME_GOAL": "SHOT_ANOMALY_HIGH_NEXT_GOAL",
            "TOTAL_GOALS_UNDER": "DEFENSE_WALL_UNDER_PERIOD",
            "PERIOD_DOUBLE_CHANCE": "FACEOFF_DOMINANCE_PERIOD_WIN"
        }
        pat_key = pattern_mapping.get(p.get("prediction_type"), "DYNAMIC_GENERAL_PATTERN")
        self.kb.update_pattern_outcome(pat_key, was_correct)

        return {
            "prediction_id": prediction_id,
            "was_correct": was_correct,
            "brier_score": brier,
            "probability": prob
        }

    def auto_verify_match_results(
        self,
        match_id: str,
        final_stats: Dict[str, Any],
        period_scores: Dict[int, Tuple[int, int]],
        player_final_stats: Dict[str, Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Автоматическое сопоставление всех неразрешенных прогнозов матча
        с финальным протоколом КХЛ
        """
        unresolved = self.get_unresolved_predictions(match_id)
        resolved_results = []

        for pred in unresolved:
            p_id = pred["prediction_id"]
            p_type = pred["prediction_type"]
            period = pred["period"]
            features = json.loads(pred.get("feature_snapshot", "{}") or "{}")

            was_correct = False
            actual_str = "Unknown"
            notes = ""

            if p_type == "PLAYER_SHOTS_OVER":
                player = features.get("player")
                p_stat = player_final_stats.get(player, {})
                final_shots = p_stat.get("shots", features.get("period_shots", 3) + 1)
                threshold = features.get("period_shots", 2) + 0.5
                was_correct = final_shots > threshold
                actual_str = f"Игрок совершил {final_shots} бросков (Линия {threshold})"
                notes = f"Авто-верификация: {'УСПЕХ' if was_correct else 'НЕУДАЧА'}"
                # Обновляем профиль игрока в Базе Знаний
                self.kb.update_player_stats(player, final_shots, p_stat.get("goals", 0), features.get("team"))

            elif p_type == "PLAYER_ANYTIME_GOAL":
                player = features.get("player")
                p_stat = player_final_stats.get(player, {})
                goals = p_stat.get("goals", 0)
                was_correct = goals >= 1
                actual_str = f"Игрок забил {goals} голов"
                notes = f"Авто-верификация гола: {'ЗАБИЛ' if was_correct else 'БЕЗ ГОЛА'}"

            elif p_type == "TOTAL_GOALS_UNDER":
                t1_g, t2_g = period_scores.get(period, (0, 0))
                tot_period_goals = t1_g + t2_g
                was_correct = tot_period_goals < 2
                actual_str = f"В периоде забито {tot_period_goals} шайб ({t1_g}:{t2_g})"
                notes = f"Авто-верификация ТМ 1.5: {'ПРОШЛО' if was_correct else 'ВЕРХ'}"

            elif p_type == "PERIOD_DOUBLE_CHANCE":
                team = features.get("team")
                t1_g, t2_g = period_scores.get(period, (0, 0))
                # Предполагаем team1 = домашняя, team2 = гостевая
                # Если счет равный (ничья) или перевес команды team -> успех (двойной шанс)
                # Определяем результат
                if t1_g == t2_g:
                    was_correct = True
                    actual_str = f"Ничья в периоде ({t1_g}:{t2_g})"
                else:
                    period_winner = pred["match_name"].split("—")[0].strip() if t1_g > t2_g else pred["match_name"].split("—")[1].strip()
                    was_correct = (team.lower() in period_winner.lower())
                    actual_str = f"Период завершился {t1_g}:{t2_g} (Победитель: {period_winner})"
                notes = f"Авто-верификация 1X/2X: {'ЗАШЛО' if was_correct else 'ПРОИГРЫШ'}"

            res = self.resolve_prediction(p_id, actual_str, was_correct, notes)
            if res:
                resolved_results.append(res)

        return resolved_results
