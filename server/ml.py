"""
Seismic Desk — Multi-Desk 60-Second Self-Calibration ML Engine
===============================================================
Supports multiple saved physical desks (e.g. "Home Desk", "Office Glass Desk",
"Cafe Table") in `models/desks/*.joblib`, each trained in < 1 second with:
  - VarianceThreshold + StandardScaler + RandomForest (or k-NN)
  - Stratified K-Fold cross-validation accuracy + Top learned features
  - Probability Margin + Out-of-Distribution (OOD) cluster boundary guard
  - Dedicated Noise/Ignore class support
"""

from pathlib import Path
import shutil
import time
from typing import Any

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_selection import VarianceThreshold
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from server.features import FEATURE_NAMES

DEFAULT_LABELS: list[str] = ["left", "center", "right", "ignore"]
ACTIONABLE_LABELS: list[str] = ["left", "center", "right"]
MIN_SAMPLES_PER_CLASS = 3
CONFIDENCE_THRESHOLD = 0.50
MIN_PROB_MARGIN = 0.16


def infer_zone(label: str) -> str:
    """Map a class label to a visual desk zone pad ('left', 'center', or 'right')."""
    low = label.lower()
    if "left" in low:
        return "left"
    if "right" in low:
        return "right"
    return "center"


def slugify_desk(name: str) -> str:
    clean = "".join(c if c.isalnum() else "_" for c in name.strip().lower()).strip("_")[:28]
    return clean or "home_desk"


class DeskClassifier:
    """Manages multi-desk sample storage, fast training, OOD rejection, and inference."""

    def __init__(self, models_root: Path, legacy_model_path: Path | None = None) -> None:
        self.desks_dir = models_root / "desks"
        self.desks_dir.mkdir(parents=True, exist_ok=True)

        # Auto-migrate legacy single-desk file into `desks/home_desk.joblib`
        default_file = self.desks_dir / "home_desk.joblib"
        if legacy_model_path and legacy_model_path.exists() and not default_file.exists():
            try:
                shutil.copy2(legacy_model_path, default_file)
            except OSError:
                pass

        self.active_desk_id: str = "home_desk"
        self.active_desk_name: str = "Home Desk"
        self._reset_memory_state()
        self._load_active_desk()

    def _reset_memory_state(self) -> None:
        self.samples: dict[str, list[list[float]]] = {lbl: [] for lbl in DEFAULT_LABELS}
        self.recording_label: str | None = None
        self.pipeline: Pipeline | None = None
        self.classes: list[str] = []
        self.model_type: str = "rf"
        self.cv_accuracy: float | None = None
        self.train_time_ms: float | None = None
        self.top_features: list[dict[str, Any]] = []
        self.last_trained_at: int | None = None
        self.class_centroids: dict[str, list[float]] = {}
        self.class_radii: dict[str, float] = {}
        self.reference_yaw_deg: float | None = None

    @property
    def model_path(self) -> Path:
        return self.desks_dir / f"{self.active_desk_id}.joblib"

    @property
    def is_trained(self) -> bool:
        return self.pipeline is not None and len(self.classes) >= 2

    def list_desks(self) -> list[dict[str, Any]]:
        desks: dict[str, dict[str, Any]] = {
            "home_desk": {"id": "home_desk", "name": "Home Desk", "trained": False, "classes": 0}
        }
        for path in sorted(self.desks_dir.glob("*.joblib")):
            desk_id = path.stem
            name = desk_id.replace("_", " ").title()
            trained = False
            n_classes = 0
            try:
                meta = joblib.load(path)
                name = str(meta.get("desk_name") or name)
                trained = meta.get("pipeline") is not None and meta.get("feature_names") == FEATURE_NAMES
                n_classes = len(meta.get("classes", [])) if trained else 0
            except Exception:
                pass
            desks[desk_id] = {"id": desk_id, "name": name, "trained": trained, "classes": n_classes}

        if self.active_desk_id not in desks:
            desks[self.active_desk_id] = {
                "id": self.active_desk_id,
                "name": self.active_desk_name,
                "trained": self.is_trained,
                "classes": len(self.classes),
            }
        else:
            desks[self.active_desk_id]["name"] = self.active_desk_name
            desks[self.active_desk_id]["trained"] = self.is_trained
            desks[self.active_desk_id]["classes"] = len(self.classes)
        return list(desks.values())

    def create_desk(self, name: str) -> dict[str, Any]:
        clean_name = name.strip()[:32]
        if not clean_name:
            raise ValueError("Desk name cannot be empty")
        desk_id = slugify_desk(clean_name)
        self.active_desk_id = desk_id
        self.active_desk_name = clean_name
        self._reset_memory_state()
        self._save()
        return self.status()

    def switch_desk(self, desk_id: str) -> dict[str, Any]:
        clean_id = slugify_desk(desk_id)
        self.active_desk_id = clean_id
        self.active_desk_name = clean_id.replace("_", " ").title()
        self._reset_memory_state()
        self._load_active_desk()
        return self.status()

    def delete_desk(self, desk_id: str) -> dict[str, Any]:
        clean_id = slugify_desk(desk_id)
        if clean_id == "home_desk":
            raise ValueError("Cannot delete default Home Desk (use Reset All instead).")
        target = self.desks_dir / f"{clean_id}.joblib"
        if target.exists():
            try:
                target.unlink()
            except OSError:
                pass
        if self.active_desk_id == clean_id:
            return self.switch_desk("home_desk")
        return self.status()

    def _load_active_desk(self) -> None:
        if not self.model_path.exists():
            return
        try:
            saved = joblib.load(self.model_path)
            if saved.get("desk_name"):
                self.active_desk_name = str(saved["desk_name"])
            if saved.get("feature_names") != FEATURE_NAMES:
                return
            loaded_samples = saved.get("samples", {})
            for lbl, vecs in loaded_samples.items():
                # Migrate legacy 'noise' -> 'ignore' and drop removed 'mug'/'keys' defaults
                target_lbl = "ignore" if lbl == "noise" else lbl
                if target_lbl in ("mug", "keys"):
                    continue
                if target_lbl in self.samples:
                    self.samples[target_lbl].extend(list(vecs))
                else:
                    self.samples[target_lbl] = list(vecs)
            self.pipeline = saved.get("pipeline")
            self.classes = list(saved.get("classes", []))
            self.model_type = str(saved.get("model_type", "rf"))
            self.cv_accuracy = saved.get("cv_accuracy")
            self.train_time_ms = saved.get("train_time_ms")
            self.top_features = list(saved.get("top_features", []))
            self.last_trained_at = saved.get("last_trained_at")
            self.class_centroids = dict(saved.get("class_centroids", {}))
            self.class_radii = dict(saved.get("class_radii", {}))
            raw_yaw = saved.get("reference_yaw_deg")
            self.reference_yaw_deg = float(raw_yaw) % 360.0 if isinstance(raw_yaw, (int, float)) else None
            print(f"[ML] Loaded desk '{self.active_desk_name}' ({len(self.classes)} classes, ref_yaw={self.reference_yaw_deg})")
        except Exception as exc:
            print(f"[ML] Could not load saved desk profile: {exc}")

    def _save(self) -> None:
        self.desks_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "desk_id": self.active_desk_id,
                "desk_name": self.active_desk_name,
                "feature_names": FEATURE_NAMES,
                "samples": self.samples,
                "pipeline": self.pipeline,
                "classes": self.classes,
                "model_type": self.model_type,
                "cv_accuracy": self.cv_accuracy,
                "train_time_ms": self.train_time_ms,
                "top_features": self.top_features,
                "last_trained_at": self.last_trained_at,
                "class_centroids": self.class_centroids,
                "class_radii": self.class_radii,
                "reference_yaw_deg": self.reference_yaw_deg,
            },
            self.model_path,
        )

    def set_reference_yaw(self, yaw_deg: float, save: bool = True) -> dict[str, Any]:
        """Store the phone's heading (0..360°) when this desk was calibrated, preserving all taps."""
        self.reference_yaw_deg = round(float(yaw_deg) % 360.0, 1)
        if save:
            self._save()
        return self.status()

    def ensure_label(self, label: str) -> str:
        clean = label.strip().lower().replace(" ", "_")[:24]
        if clean not in DEFAULT_LABELS:
            raise ValueError("Supported classes are Left, Center, Right, and Ignore.")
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
            self._reset_memory_state()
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
        """Train VarianceThreshold + StandardScaler + RandomForest/k-NN in < 1 second."""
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
                n_estimators=140,
                max_depth=8,
                min_samples_leaf=1,
                random_state=42,
            )

        pipe = Pipeline([
            ("var", VarianceThreshold(threshold=0.0)),
            ("scaler", StandardScaler()),
            ("clf", clf),
        ])

        min_count = min(len(self.samples[lbl]) for lbl in ready)
        n_splits = min(5, min_count)
        if n_splits >= 2:
            cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
            scores = cross_val_score(pipe, X, y, cv=cv, scoring="accuracy")
            cv_acc = float(np.mean(scores))
        else:
            cv_acc = 1.0

        pipe.fit(X, y)
        # Orientation-Invariant Dual-Mic Augmentation:
        # If recorded samples contain non-zero dual-mic L/R cues (e.g., recorded in Landscape),
        # fit the final model on [original samples + portrait-safe twins with lr_diff=0, itd=0]
        # so the same calibration works accurately in BOTH Landscape AND Portrait (and any angle)
        # without ever losing recordings or needing retraining!
        lr_idx = FEATURE_NAMES.index("audio_lr_diff")
        itd_idx = FEATURE_NAMES.index("audio_itd_samples")
        has_dual_mic = bool(np.any(np.abs(X[:, lr_idx]) > 1e-4) or np.any(np.abs(X[:, itd_idx]) > 1e-4))
        if has_dual_mic:
            X_portrait = X.copy()
            X_portrait[:, lr_idx] = 0.0
            X_portrait[:, itd_idx] = 0.0
            X_fit = np.vstack([X, X_portrait])
            y_fit = np.concatenate([y, y])
        else:
            X_fit = X
            y_fit = y

        pipe.fit(X_fit, y_fit)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        var_step: VarianceThreshold = pipe.named_steps["var"]
        scaler: StandardScaler = pipe.named_steps["scaler"]
        X_scaled = scaler.transform(var_step.transform(X_fit))
        centroids: dict[str, list[float]] = {}
        radii: dict[str, float] = {}
        for lbl in pipe.classes_:
            cls_pts = X_scaled[y_fit == lbl]
            centroid = np.mean(cls_pts, axis=0)
            dists = np.linalg.norm(cls_pts - centroid, axis=1)
            max_d = float(np.max(dists)) if len(dists) else 4.0
            radii[str(lbl)] = round(max(5.5, max_d * 1.55), 3)
            centroids[str(lbl)] = [float(v) for v in centroid]

        kept_indices = var_step.get_support(indices=True)
        top_feats: list[dict[str, Any]] = []
        if chosen == "rf" and hasattr(clf, "feature_importances_"):
            importances = clf.feature_importances_
            ranked = np.argsort(importances)[::-1][:5]
            for idx in ranked:
                if importances[idx] > 0:
                    orig_idx = int(kept_indices[int(idx)])
                    top_feats.append({
                        "name": FEATURE_NAMES[orig_idx],
                        "weight": round(float(importances[idx]), 3),
                    })

        self.pipeline = pipe
        self.classes = list(pipe.classes_)
        self.model_type = chosen
        self.cv_accuracy = round(cv_acc, 4)
        self.train_time_ms = round(elapsed_ms, 1)
        self.top_features = top_feats
        self.last_trained_at = int(time.time() * 1000)
        self.class_centroids = centroids
        self.class_radii = radii

        self._save()
        return self.status()

    def predict(self, vector: list[float]) -> dict[str, Any] | None:
        """Predict the desk zone/object in < 2 ms with OOD anomaly rejection."""
        if not self.is_trained or self.pipeline is None:
            return None

        X = np.array([vector], dtype=np.float64)
        probs = self.pipeline.predict_proba(X)[0]
        order = np.argsort(probs)[::-1]
        best_idx = int(order[0])
        second_conf = float(probs[int(order[1])]) if len(order) > 1 else 0.0
        best_label = str(self.classes[best_idx])
        best_conf = float(probs[best_idx])
        margin = best_conf - second_conf

        prob_map = {
            str(lbl): round(float(p), 3)
            for lbl, p in sorted(zip(self.classes, probs), key=lambda kv: kv[1], reverse=True)
        }

        ood_rejected = False
        ood_distance = 0.0
        if best_label in self.class_centroids and best_label in self.class_radii:
            var_step = self.pipeline.named_steps.get("var")
            scaler: StandardScaler = self.pipeline.named_steps["scaler"]
            X_in = var_step.transform(X) if var_step is not None else X
            x_scaled = scaler.transform(X_in)[0]
            centroid = np.array(self.class_centroids[best_label], dtype=np.float64)
            if len(x_scaled) == len(centroid):
                ood_distance = float(np.linalg.norm(x_scaled - centroid))
                if ood_distance > float(self.class_radii[best_label]):
                    ood_rejected = True

        confident = (best_conf >= CONFIDENCE_THRESHOLD) and (margin >= MIN_PROB_MARGIN) and (not ood_rejected)
        ignored_class = any(tok in best_label.lower() for tok in ("noise", "typing", "ignore", "mouse"))
        ignored = (best_conf >= 0.45 and ignored_class) or ood_rejected
        accepted_hit = confident and (not ignored)

        display_label = "unknown_movement" if ood_rejected else (best_label if (confident or ignored) else "uncertain")

        return {
            "label": display_label,
            "raw_label": best_label,
            "confidence": round(best_conf, 3),
            "margin": round(margin, 3),
            "ood_rejected": ood_rejected,
            "ood_distance": round(ood_distance, 2),
            "confident": confident,
            "ignored": ignored,
            "accepted_hit": accepted_hit,
            "zone": infer_zone(best_label) if accepted_hit else "center",
            "probabilities": prob_map,
        }

    def status(self) -> dict[str, Any]:
        counts = {lbl: len(vecs) for lbl, vecs in self.samples.items()}
        ready = self.trainable_classes()
        return {
            "active_desk_id": self.active_desk_id,
            "active_desk_name": self.active_desk_name,
            "desks": self.list_desks(),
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
            "reference_yaw_deg": self.reference_yaw_deg,
        }
