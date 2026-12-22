"""
Seismic Desk — 60-Second Self-Calibration Machine Learning Engine
==================================================================
Trains a custom classifier for ANY physical desk (wood, glass, metal) in < 1 second
using ~8–10 recorded impacts per zone or object:

  1. Record Mode:   Each valid 250 ms impact appends its 28-feature vector to the active label.
  2. Train Mode:    StandardScaler + RandomForest (or k-NN) trains in milliseconds and reports
                    honest Stratified K-Fold cross-validation accuracy + top discriminating features.
  3. Live Predict:  Every new valid desk impact is classified in < 2 ms with per-class probabilities!
  4. Persistence:   Automatically saves & reloads your calibrated desk profile in `models/desk_profile.joblib`.
"""

from pathlib import Path
import time
from typing import Any

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from server.features import FEATURE_NAMES

DEFAULT_LABELS: list[str] = ["left", "center", "right", "mug", "keys"]
MIN_SAMPLES_PER_CLASS = 3
CONFIDENCE_THRESHOLD = 0.45


def infer_zone(label: str) -> str:
    """Map a class label to a visual desk zone pad ('left', 'center', or 'right')."""
    low = label.lower()
    if "left" in low:
        return "left"
    if "right" in low:
        return "right"
    return "center"


class DeskClassifier:
    """Manages sample collection, fast desk calibration training, and real-time inference."""

    def __init__(self, model_path: Path) -> None:
        self.model_path = model_path
        self.samples: dict[str, list[list[float]]] = {lbl: [] for lbl in DEFAULT_LABELS}
        self.recording_label: str | None = None

        self.pipeline: Pipeline | None = None
        self.classes: list[str] = []
        self.model_type: str = "rf"
        self.cv_accuracy: float | None = None
        self.train_time_ms: float | None = None
        self.top_features: list[dict[str, Any]] = []
        self.last_trained_at: int | None = None

        # Gesture gate: require 2 knocks within 1.2s for selected labels (prevents wrist-rest triggers!)
        self.double_knock_labels: set[str] = {"center"}
        self.double_knock_window_ms: float = 1200.0
        self._pending_knocks: dict[str, float] = {}

        self._load_if_exists()

    @property
    def is_trained(self) -> bool:
        return self.pipeline is not None and len(self.classes) >= 2

    def _load_if_exists(self) -> None:
        if not self.model_path.exists():
            return
        try:
            saved = joblib.load(self.model_path)
            if saved.get("feature_names") != FEATURE_NAMES:
                return
            loaded_samples = saved.get("samples", {})
            for lbl, vecs in loaded_samples.items():
                self.samples[lbl] = list(vecs)
            self.pipeline = saved.get("pipeline")
            self.classes = list(saved.get("classes", []))
            self.model_type = str(saved.get("model_type", "rf"))
            self.cv_accuracy = saved.get("cv_accuracy")
            self.train_time_ms = saved.get("train_time_ms")
            self.top_features = list(saved.get("top_features", []))
            self.last_trained_at = saved.get("last_trained_at")
            print(f"[ML] Loaded calibrated desk profile ({len(self.classes)} classes) from {self.model_path.name}")
        except Exception as exc:
            print(f"[ML] Could not load saved profile: {exc}")

    def _save(self) -> None:
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "feature_names": FEATURE_NAMES,
                "samples": self.samples,
                "pipeline": self.pipeline,
                "classes": self.classes,
                "model_type": self.model_type,
                "cv_accuracy": self.cv_accuracy,
                "train_time_ms": self.train_time_ms,
                "top_features": self.top_features,
                "last_trained_at": self.last_trained_at,
            },
            self.model_path,
        )

    def ensure_label(self, label: str) -> str:
        clean = label.strip().lower().replace(" ", "_")[:24]
        if not clean:
            raise ValueError("Label cannot be empty")
        if clean not in self.samples:
            self.samples[clean] = []
        return clean

    def start_recording(self, label: str) -> str:
        clean = self.ensure_label(label)
        self.recording_label = clean
        return clean

    def stop_recording(self) -> None:
        self.recording_label = None

    def add_sample(self, label: str, vector: list[float]) -> int:
        clean = self.ensure_label(label)
        if len(vector) != len(FEATURE_NAMES):
            raise ValueError(f"Expected {len(FEATURE_NAMES)} features, got {len(vector)}")
        self.samples[clean].append([float(v) for v in vector])
        return len(self.samples[clean])

    def undo_last(self, label: str) -> int:
        clean = label.strip().lower()
        if clean in self.samples and self.samples[clean]:
            self.samples[clean].pop()
        return len(self.samples.get(clean, []))

    def clear_samples(self, label: str | None = None, clear_all: bool = False) -> None:
        if clear_all:
            self.samples = {lbl: [] for lbl in DEFAULT_LABELS}
            self.recording_label = None
            self.pipeline = None
            self.classes = []
            self.cv_accuracy = None
            self.train_time_ms = None
            self.top_features = []
            self.last_trained_at = None
            if self.model_path.exists():
                try:
                    self.model_path.unlink()
                except OSError:
                    pass
            return

        if label:
            clean = label.strip().lower()
            if clean in self.samples:
                self.samples[clean] = []
            if self.recording_label == clean:
                self.recording_label = None

    def trainable_classes(self) -> list[str]:
        return [lbl for lbl, vecs in self.samples.items() if len(vecs) >= MIN_SAMPLES_PER_CLASS]

    def train(self, model_type: str = "rf") -> dict[str, Any]:
        """Train StandardScaler + RandomForest (or k-NN) on all classes with >= 3 samples."""
        ready = self.trainable_classes()
        if len(ready) < 2:
            raise ValueError(
                f"Record at least {MIN_SAMPLES_PER_CLASS} impacts for at least 2 classes before training."
            )

        self.recording_label = None
        X_list: list[list[float]] = []
        y_list: list[str] = []
        for lbl in ready:
            for vec in self.samples[lbl]:
                X_list.append(vec)
                y_list.append(lbl)

        X = np.array(X_list, dtype=np.float64)
        y = np.array(y_list)

        t0 = time.perf_counter()
        chosen = "knn" if model_type == "knn" else "rf"

        if chosen == "knn":
            k = min(5, max(1, min(len(self.samples[lbl]) for lbl in ready)))
            clf = KNeighborsClassifier(n_neighbors=k, weights="distance")
        else:
            clf = RandomForestClassifier(
                n_estimators=120,
                max_depth=8,
                min_samples_leaf=1,
                random_state=42,
            )

        pipe = Pipeline([
            ("scaler", StandardScaler()),
            ("clf", clf),
        ])

        # Honest Stratified K-Fold Cross-Validation accuracy
        min_count = min(len(self.samples[lbl]) for lbl in ready)
        n_splits = min(5, min_count)
        if n_splits >= 2:
            cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
            scores = cross_val_score(pipe, X, y, cv=cv, scoring="accuracy")
            cv_acc = float(np.mean(scores))
        else:
            cv_acc = 1.0

        # Fit final model on 100% of recorded samples
        pipe.fit(X, y)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        # Extract top 5 most informative features (Random Forest feature_importances_)
        top_feats: list[dict[str, Any]] = []
        if chosen == "rf" and hasattr(clf, "feature_importances_"):
            importances = clf.feature_importances_
            ranked = np.argsort(importances)[::-1][:5]
            for idx in ranked:
                if importances[idx] > 0:
                    top_feats.append({
                        "name": FEATURE_NAMES[int(idx)],
                        "weight": round(float(importances[idx]), 3),
                    })

        self.pipeline = pipe
        self.classes = list(pipe.classes_)
        self.model_type = chosen
        self.cv_accuracy = round(cv_acc, 4)
        self.train_time_ms = round(elapsed_ms, 1)
        self.top_features = top_feats
        self.last_trained_at = int(time.time() * 1000)

        self._save()
        return self.status()

    def set_double_knock_labels(self, labels: list[str]) -> list[str]:
        self.double_knock_labels = {str(lbl).strip().lower() for lbl in labels if str(lbl).strip()}
        self._pending_knocks.clear()
        return sorted(self.double_knock_labels)

    def predict(self, vector: list[float]) -> dict[str, Any] | None:
        """Predict the desk zone/object in < 2 ms and apply the Double-Knock gesture gate."""
        if not self.is_trained or self.pipeline is None:
            return None

        X = np.array([vector], dtype=np.float64)
        probs = self.pipeline.predict_proba(X)[0]
        best_idx = int(np.argmax(probs))
        best_label = str(self.classes[best_idx])
        best_conf = float(probs[best_idx])

        prob_map = {
            str(lbl): round(float(p), 3)
            for lbl, p in sorted(zip(self.classes, probs), key=lambda kv: kv[1], reverse=True)
        }

        confident = best_conf >= CONFIDENCE_THRESHOLD
        ignored = confident and any(tok in best_label.lower() for tok in ("noise", "typing", "ignore"))

        # Apply Double-Knock gate (e.g. Center requires >=2 knocks within 1.2s so wrist rests don't fire)
        now_ms = time.monotonic() * 1000.0
        requires_double = confident and (not ignored) and (best_label in self.double_knock_labels)
        triggered = confident and (not ignored)
        combo_count = 1
        required_count = 2 if requires_double else 1
        gesture_state = "triggered" if triggered else ("ignored" if ignored else "uncertain")

        if requires_double:
            prev_ms = self._pending_knocks.get(best_label)
            if prev_ms is not None and (now_ms - prev_ms) <= self.double_knock_window_ms:
                # Second knock arrived in time -> FIRE!
                del self._pending_knocks[best_label]
                triggered = True
                combo_count = 2
                gesture_state = "double_knock_triggered"
            else:
                # First knock (could be wrist rest) -> arm and wait for a 2nd knock
                self._pending_knocks[best_label] = now_ms
                triggered = False
                combo_count = 1
                gesture_state = "armed"

        return {
            "label": best_label if confident else "uncertain",
            "raw_label": best_label,
            "confidence": round(best_conf, 3),
            "confident": confident,
            "ignored": ignored,
            "triggered": triggered,
            "combo_count": combo_count,
            "required_count": required_count,
            "gesture_state": gesture_state,
            "zone": infer_zone(best_label) if (confident and not ignored) else "center",
            "probabilities": prob_map,
        }

    def status(self) -> dict[str, Any]:
        counts = {lbl: len(vecs) for lbl, vecs in self.samples.items()}
        ready = self.trainable_classes()
        return {
            "is_trained": self.is_trained,
            "recording_label": self.recording_label,
            "model_type": self.model_type,
            "classes": self.classes,
            "counts": counts,
            "total_samples": sum(counts.values()),
            "trainable_classes": ready,
            "can_train": len(ready) >= 2,
            "min_samples_per_class": MIN_SAMPLES_PER_CLASS,
            "cv_accuracy": self.cv_accuracy,
            "train_time_ms": self.train_time_ms,
            "top_features": self.top_features,
            "last_trained_at": self.last_trained_at,
            "double_knock_labels": sorted(self.double_knock_labels),
            "double_knock_window_ms": self.double_knock_window_ms,
        }
