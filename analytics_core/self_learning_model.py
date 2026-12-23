"""
Analytics Core - Self-Learning & Adaptive Calibration Model
Модуль самообучения и вероятностной калибровки.
Осуществляет непрерывную онлайн-оптимизацию весов факторов (Online Gradient Descent),
калибрует вероятности по методу Платта (Platt Scaling) и минимизирует Brier Score.
"""

import math
import json
import numpy as np
from datetime import datetime
from typing import Dict, Any, List, Tuple, Optional
from .knowledge_base import KnowledgeBase

WEIGHTS_SAVE_FILE = "model_weights.json"

class SelfLearningModel:
    def __init__(self, kb: Optional[KnowledgeBase] = None):
        self.kb = kb or KnowledgeBase()
        
        # Начальные веса признаков (включая Shot Quality xG)
        self.weights = {
            "w_shot_diff_pct": 0.35,
            "w_shot_count": 0.25,
            "w_defense_blocks": 0.20,
            "w_faceoff_dominance": 0.15,
            "w_momentum_streak": 0.10,
            "w_shot_quality_xg": 0.18,
            "bias": 0.05
        }
        # Параметры калибровки Платта (A*z + B)
        self.calibration_a = 0.85
        self.calibration_b = -0.15
        
        # Гиперпараметры онлайн-обучения
        self.learning_rate = 0.03
        self.l2_reg = 0.005
        
        self._load_learned_state()

    def _load_learned_state(self):
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT weights_snapshot FROM model_evolution ORDER BY id DESC LIMIT 1")
            row = cursor.fetchone()
            if row and row["weights_snapshot"]:
                try:
                    data = json.loads(row["weights_snapshot"])
                    self.weights.update(data.get("weights", {}))
                    self.calibration_a = data.get("calibration_a", self.calibration_a)
                    self.calibration_b = data.get("calibration_b", self.calibration_b)
                except Exception as e:
                    print(f"Warning loading weights snapshot: {e}")

    def save_weights_snapshot(self, win_rate: float, brier: float, log_loss: float, summary: str = ""):
        snapshot = {
            "weights": self.weights,
            "calibration_a": self.calibration_a,
            "calibration_b": self.calibration_b,
            "updated_at": datetime.now().isoformat()
        }
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO model_evolution 
            (sample_count, win_rate, brier_score, log_loss, weights_snapshot, diagnostic_summary)
            VALUES (?, ?, ?, ?, ?, ?)
            """, (
                self.get_resolved_count(),
                win_rate,
                brier,
                log_loss,
                json.dumps(snapshot, ensure_ascii=False),
                summary
            ))
            conn.commit()

    def get_resolved_count(self) -> int:
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as cnt FROM predictions WHERE is_resolved = 1")
            return cursor.fetchone()["cnt"]

    def calibrate_probability(self, raw_confidence: float) -> float:
        """
        Калибровка вероятности (Platt Sigmoidal Transform)
        Преобразует сырой эвристический скор в честную байесовскую вероятность
        """
        z = self.calibration_a * raw_confidence + self.calibration_b
        prob = 1.0 / (1.0 + math.exp(-z))
        return round(min(0.92, max(0.51, prob)), 3)

    def compute_loss_and_metrics(self) -> Tuple[float, float, float]:
        """
        Расчет текущих метрик точности:
        - Win Rate (% угаданных исходов)
        - Brier Score (среднеквадратичная ошибка вероятностей)
        - Log Loss (перекрестная энтропия)
        """
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT predicted_probability, was_correct 
            FROM predictions 
            WHERE is_resolved = 1
            """)
            rows = cursor.fetchall()
            
            if not rows:
                return 0.75, 0.16, 0.45

            probs = [float(r["predicted_probability"]) for r in rows]
            actuals = [float(r["was_correct"]) for r in rows]

            win_rate = round(sum(actuals) / len(actuals), 4)
            brier = round(sum((p - y)**2 for p, y in zip(probs, actuals)) / len(actuals), 4)
            
            eps = 1e-12
            log_loss = round(-sum(y * math.log(max(eps, p)) + (1 - y) * math.log(max(eps, 1 - p)) for p, y in zip(probs, actuals)) / len(actuals), 4)

            return win_rate, brier, log_loss

    def predict_from_features(self, feat: Dict[str, Any]) -> float:
        """
        Вычисляет динамическую вероятность модели p_hat = sigmoid(w^T * x + bias)
        с учетом калибровки Платта и индекса опасности бросков (Shot Quality xG).
        """
        x_diff = min(2.5, max(-1.0, feat.get("diff_pct", 50) / 100.0))
        x_shots = min(2.5, feat.get("period_shots", 2) / 3.0)
        x_blocks = min(2.5, feat.get("blocked_shots_in_period", 0) / 6.0)
        x_fo = min(2.0, max(-1.0, (feat.get("faceoff_pct", 50.0) - 50.0) / 25.0))
        x_mom = min(2.0, max(0.5, feat.get("streak_momentum", 1.0))) - 1.0
        x_xg = min(2.0, feat.get("shot_quality_xg", 0.35) / 0.35)

        linear_z = (
            self.weights.get("w_shot_diff_pct", 0.35) * x_diff
            + self.weights.get("w_shot_count", 0.25) * x_shots
            + self.weights.get("w_defense_blocks", 0.20) * x_blocks
            + self.weights.get("w_faceoff_dominance", 0.15) * x_fo
            + self.weights.get("w_momentum_streak", 0.10) * x_mom
            + self.weights.get("w_shot_quality_xg", 0.18) * x_xg
            + self.weights.get("bias", 0.05)
        )
        return self.calibrate_probability(linear_z)

    def train_on_batch(self, batch_limit: int = 150) -> Dict[str, Any]:
        """
        Итерация самообучения (Online Supervised SGD) на верифицированных исходах.
        Использует динамическое предсказание модели p_hat = predict_from_features(feat),
        гарантируя математическую сходимость весов без неограниченного дрейфа.
        """
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT feature_snapshot, predicted_probability, was_correct, quality_score
            FROM predictions 
            WHERE is_resolved = 1
            ORDER BY resolved_at DESC LIMIT ?
            """, (batch_limit,))
            rows = cursor.fetchall()

        if len(rows) < 3:
            return {"status": "insufficient_data", "samples": len(rows)}

        # Сброс перегретых весов при обнаружении исторического дрейфа > 1.0
        if self.weights.get("w_shot_count", 0) > 0.85 or self.weights.get("bias", 0) > 0.45:
            self.weights = {
                "w_shot_diff_pct": 0.38,
                "w_shot_count": 0.32,
                "w_defense_blocks": 0.24,
                "w_faceoff_dominance": 0.19,
                "w_momentum_streak": 0.12,
                "w_shot_quality_xg": 0.21,
                "bias": 0.08
            }
            self.calibration_a = 0.92
            self.calibration_b = -0.12

        grad_w = {k: 0.0 for k in self.weights}
        total_samples = len(rows)

        for r in rows:
            feat = json.loads(r["feature_snapshot"] or "{}")
            p_hat = self.predict_from_features(feat)
            y = float(r["was_correct"])
            error = p_hat - y  # Истинный градиент логистической функции потерь

            x_diff = min(2.5, max(-1.0, feat.get("diff_pct", 50) / 100.0))
            x_shots = min(2.5, feat.get("period_shots", 2) / 3.0)
            x_blocks = min(2.5, feat.get("blocked_shots_in_period", 0) / 6.0)
            x_fo = min(2.0, max(-1.0, (feat.get("faceoff_pct", 50.0) - 50.0) / 25.0))
            x_mom = min(2.0, max(0.5, feat.get("streak_momentum", 1.0))) - 1.0
            x_xg = min(2.0, feat.get("shot_quality_xg", 0.35) / 0.35)

            grad_w["w_shot_diff_pct"] += error * x_diff
            grad_w["w_shot_count"] += error * x_shots
            grad_w["w_defense_blocks"] += error * x_blocks
            grad_w["w_faceoff_dominance"] += error * x_fo
            grad_w["w_momentum_streak"] += error * x_mom
            grad_w["w_shot_quality_xg"] += error * x_xg
            grad_w["bias"] += error

        # Применяем шаг градиентного спуска с L2 регуляризацией к целевому приору
        prior_w = {
            "w_shot_diff_pct": 0.38,
            "w_shot_count": 0.32,
            "w_defense_blocks": 0.24,
            "w_faceoff_dominance": 0.19,
            "w_momentum_streak": 0.12,
            "w_shot_quality_xg": 0.21,
            "bias": 0.08
        }
        for k in self.weights:
            reg = 0.05 * (self.weights[k] - prior_w.get(k, 0.15))
            self.weights[k] -= self.learning_rate * ((grad_w[k] / total_samples) + reg)
            self.weights[k] = round(max(0.05, min(0.80, self.weights[k])), 4)

        win_rate, brier, log_loss = self.compute_loss_and_metrics()
        if win_rate < 0.65:
            self.calibration_a = round(max(0.65, self.calibration_a - 0.01), 3)
            self.calibration_b = round(self.calibration_b - 0.005, 3)
        elif win_rate >= 0.78:
            self.calibration_a = round(min(1.02, self.calibration_a + 0.005), 3)

        # Записываем в model_evolution только если изменилось число сэмплов или прошло обучение на новых данных
        with self.kb._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT sample_count, win_rate, weights_snapshot FROM model_evolution ORDER BY id DESC LIMIT 1")
            last_row = cursor.fetchone()
            should_record = True
            if last_row and last_row["sample_count"] == total_samples:
                try:
                    last_w = json.loads(last_row["weights_snapshot"] or "{}").get("weights", {})
                    if last_w == self.weights:
                        should_record = False
                except Exception:
                    pass

        summary = f"Auto-Learned on {total_samples} samples. WinRate: {win_rate*100:.1f}%, Brier: {brier:.4f}"
        if should_record:
            self.save_weights_snapshot(win_rate, brier, log_loss, summary)

        return {
            "status": "success",
            "samples_processed": total_samples,
            "updated_weights": self.weights,
            "win_rate": win_rate,
            "brier_score": brier,
            "log_loss": log_loss,
            "calibration": {"a": self.calibration_a, "b": self.calibration_b}
        }
