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
MODEL_SCHEMA_VERSION = 2

# Features that stay stable when sliding the phone across the desk (e.g. Center -> Top Center),
# deliberately excluding spot-specific desk resonance frequencies (dominant_freq, spectral_centroid, decay)
# so moving the phone near a monitor stand or desk edge NEVER flips Left <-> Right!
POS_INV_FEATURES: list[str] = [
    "peak_mag",
    "crest_factor",
    "z_dominance",
    "energy_z_ratio",
    "corr_xz",
    "corr_yz",
    "corr_xy",
    "corr_gxz",
    "corr_gyz",
    "initial_sign_x",
    "initial_sign_y",
    "audio_peak_rms",
    "audio_centroid_hz",
    "audio_low_ratio",
    "audio_mid_ratio",
    "audio_high_ratio",
    "audio_lr_diff",
    "audio_itd_samples",
]

# Features that stay reliable when the phone is rotated ~90° (Landscape <-> Portrait / Vertical):
# drops top/bottom directional mic lag (now pointing Front<->Back) and raw X/Y rectangular body ratios,
# while preserving de-rotated wave/gyro correlations, Z-dominance, vibration spectrum, and mono audio timbre!
VERTICAL_SAFE_FEATURES: list[str] = [
    "peak_mag",
    "rms_mag",
    "crest_factor",
    "peak_z",
    "z_dominance",
    "energy_z_ratio",
    "corr_xz",
    "corr_yz",
    "corr_xy",
    "corr_gxz",
    "corr_gyz",
    "decay_ratio",
    "gyro_peak",
    "gyro_rms",
    "dominant_freq_hz",
    "spectral_centroid_hz",
    "zcr",
    "audio_peak_rms",
    "audio_centroid_hz",
    "audio_low_ratio",
    "audio_mid_ratio",
    "audio_high_ratio",
]

POS_INV_IDXS: list[int] = [FEATURE_NAMES.index(f) for f in POS_INV_FEATURES]
VERTICAL_SAFE_IDXS: list[int] = [FEATURE_NAMES.index(f) for f in VERTICAL_SAFE_FEATURES]


def _is_ignore_label(label: str) -> bool:
    low = label.lower()
    return any(tok in low for tok in ("noise", "typing", "ignore", "mouse"))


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
        self.pipeline_pos_inv: Pipeline | None = None
        self.pipeline_vertical: Pipeline | None = None
        self.classes: list[str] = []
        self.model_type: str = "rf"
        self.cv_accuracy: float | None = None
        self.train_time_ms: float | None = None
        self.top_features: list[dict[str, Any]] = []
        self.last_trained_at: int | None = None
        self.class_centroids: dict[str, list[float]] = {}
        self.class_radii: dict[str, float] = {}
        self.pos_centroids: dict[str, list[float]] = {}
        self.pos_radii: dict[str, float] = {}
        self.vert_centroids: dict[str, list[float]] = {}
        self.vert_radii: dict[str, float] = {}
        self.class_itd_medians: dict[str, float] = {}
        self.itd_lr_reliable: bool = False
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
            self.pipeline_pos_inv = saved.get("pipeline_pos_inv")
            self.pipeline_vertical = saved.get("pipeline_vertical")
            self.classes = list(saved.get("classes", []))
            self.model_type = str(saved.get("model_type", "rf"))
            self.cv_accuracy = saved.get("cv_accuracy")
            self.train_time_ms = saved.get("train_time_ms")
            self.top_features = list(saved.get("top_features", []))
            self.last_trained_at = saved.get("last_trained_at")
            self.class_centroids = dict(saved.get("class_centroids", {}))
            self.class_radii = dict(saved.get("class_radii", {}))
            self.pos_centroids = dict(saved.get("pos_centroids", {}))
            self.pos_radii = dict(saved.get("pos_radii", {}))
            self.vert_centroids = dict(saved.get("vert_centroids", {}))
            self.vert_radii = dict(saved.get("vert_radii", {}))
            self.class_itd_medians = dict(saved.get("class_itd_medians", {}))
            self.itd_lr_reliable = bool(saved.get("itd_lr_reliable", False))
            raw_yaw = saved.get("reference_yaw_deg")
            self.reference_yaw_deg = float(raw_yaw) % 360.0 if isinstance(raw_yaw, (int, float)) else None

            # Auto-upgrade older single-model desk profiles into the 2-expert position/angle engine
            # using the user's saved samples — ZERO manual retraining required!
            schema_v = int(saved.get("model_schema_version", 1))
            if (
                (schema_v < MODEL_SCHEMA_VERSION or self.pipeline_pos_inv is None or self.pipeline_vertical is None)
                and len(self.trainable_classes()) >= 2
            ):
                print(f"[ML] Auto-upgrading '{self.active_desk_name}' to 2-expert position/angle engine...")
                self.train(model_type=self.model_type)
            else:
                print(f"[ML] Loaded desk '{self.active_desk_name}' ({len(self.classes)} classes, ref_yaw={self.reference_yaw_deg})")
        except Exception as exc:
            print(f"[ML] Could not load saved desk profile: {exc}")

    def _save(self) -> None:
        self.desks_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "desk_id": self.active_desk_id,
                "desk_name": self.active_desk_name,
                "model_schema_version": MODEL_SCHEMA_VERSION,
                "feature_names": FEATURE_NAMES,
                "samples": self.samples,
                "pipeline": self.pipeline,
                "pipeline_pos_inv": self.pipeline_pos_inv,
                "pipeline_vertical": self.pipeline_vertical,
                "classes": self.classes,
                "model_type": self.model_type,
                "cv_accuracy": self.cv_accuracy,
                "train_time_ms": self.train_time_ms,
                "top_features": self.top_features,
                "last_trained_at": self.last_trained_at,
                "class_centroids": self.class_centroids,
                "class_radii": self.class_radii,
                "pos_centroids": self.pos_centroids,
                "pos_radii": self.pos_radii,
                "vert_centroids": self.vert_centroids,
                "vert_radii": self.vert_radii,
                "class_itd_medians": self.class_itd_medians,
                "itd_lr_reliable": self.itd_lr_reliable,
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

        def _make_pipe(seed_offset: int = 0) -> Pipeline:
            if chosen == "knn":
                k = min(5, max(1, min(len(self.samples[lbl]) for lbl in ready)))
                est = KNeighborsClassifier(n_neighbors=k, weights="distance")
            else:
                est = RandomForestClassifier(
                    n_estimators=140,
                    max_depth=8,
                    min_samples_leaf=1,
                    random_state=42 + seed_offset,
                )
            return Pipeline([
                ("var", VarianceThreshold(threshold=0.0)),
                ("scaler", StandardScaler()),
                ("clf", est),
            ])

        def _fit_ood(fitted_pipe: Pipeline, X_data: np.ndarray, y_data: np.ndarray, scale_mult: float = 1.60) -> tuple[dict[str, list[float]], dict[str, float]]:
            vs: VarianceThreshold = fitted_pipe.named_steps["var"]
            sc: StandardScaler = fitted_pipe.named_steps["scaler"]
            X_sc = sc.transform(vs.transform(X_data))
            c_map: dict[str, list[float]] = {}
            r_map: dict[str, float] = {}
            for lbl in fitted_pipe.classes_:
                pts = X_sc[y_data == lbl]
                cent = np.mean(pts, axis=0)
                dists = np.linalg.norm(pts - cent, axis=1)
                max_d = float(np.max(dists)) if len(dists) else 4.0
                r_map[str(lbl)] = round(max(5.8, max_d * scale_mult), 3)
                c_map[str(lbl)] = [float(v) for v in cent]
            return c_map, r_map

        # Expert 1A: Full 34-feature model trained on PURE un-diluted X (full dual-mic ITD/LR strength!)
        pipe = _make_pipe(0)
        min_count = min(len(self.samples[lbl]) for lbl in ready)
        n_splits = min(5, min_count)
        if n_splits >= 2:
            cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
            scores = cross_val_score(pipe, X, y, cv=cv, scoring="accuracy")
            cv_acc = float(np.mean(scores))
        else:
            cv_acc = 1.0
        pipe.fit(X, y)
        centroids, radii = _fit_ood(pipe, X, y, scale_mult=1.60)

        # Expert 1B: Position-Invariant Directional + Acoustic model (immune to Top-Center desk freq shifts!)
        X_pos = X[:, POS_INV_IDXS]
        pipe_pos = _make_pipe(7)
        pipe_pos.fit(X_pos, y)
        pos_centroids, pos_radii = _fit_ood(pipe_pos, X_pos, y, scale_mult=1.70)

        # Expert 2: Vertical / ~90°-Rotated model (no directional mic ITD/LR, no rectangular X/Y ratios,
        # augmented with mild aspect-ratio & desk-spot jitter so Portrait works smoothly anywhere on desk!)
        X_vert_base = X[:, VERTICAL_SAFE_IDXS]
        corr_sub = [VERTICAL_SAFE_FEATURES.index(c) for c in ("corr_xz", "corr_yz", "corr_gxz", "corr_gyz")]
        freq_sub = [VERTICAL_SAFE_FEATURES.index(c) for c in ("dominant_freq_hz", "spectral_centroid_hz")]
        X_v_lo = X_vert_base.copy()
        X_v_lo[:, corr_sub] *= 0.78
        X_v_lo[:, freq_sub] *= 0.88
        X_v_hi = X_vert_base.copy()
        X_v_hi[:, corr_sub] = np.clip(X_v_hi[:, corr_sub] * 1.15, -1.0, 1.0)
        X_v_hi[:, freq_sub] *= 1.12
        X_vert_fit = np.vstack([X_vert_base, X_v_lo, X_v_hi])
        y_vert_fit = np.concatenate([y, y, y])
        pipe_vert = _make_pipe(19)
        pipe_vert.fit(X_vert_fit, y_vert_fit)
        vert_centroids, vert_radii = _fit_ood(pipe_vert, X_vert_fit, y_vert_fit, scale_mult=1.80)

        # Learn dual-mic Left vs Right ITD medians for strong directional consistency across desk positions
        itd_idx = FEATURE_NAMES.index("audio_itd_samples")
        itd_medians: dict[str, float] = {}
        for lbl in pipe.classes_:
            vals = X[y == lbl, itd_idx]
            itd_medians[str(lbl)] = round(float(np.median(vals)), 2) if len(vals) else 0.0
        itd_lr_reliable = (
            "left" in itd_medians
            and "right" in itd_medians
            and abs(itd_medians["left"] - itd_medians["right"]) >= 12.0
        )

        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        var_step: VarianceThreshold = pipe.named_steps["var"]
        clf = pipe.named_steps["clf"]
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
        self.pipeline_pos_inv = pipe_pos
        self.pipeline_vertical = pipe_vert
        self.classes = list(pipe.classes_)
        self.model_type = chosen
        self.cv_accuracy = round(cv_acc, 4)
        self.train_time_ms = round(elapsed_ms, 1)
        self.top_features = top_feats
        self.last_trained_at = int(time.time() * 1000)
        self.class_centroids = centroids
        self.class_radii = radii
        self.pos_centroids = pos_centroids
        self.pos_radii = pos_radii
        self.vert_centroids = vert_centroids
        self.vert_radii = vert_radii
        self.class_itd_medians = itd_medians
        self.itd_lr_reliable = itd_lr_reliable

        self._save()
        return self.status()

    def predict(self, vector: list[float], orientation_mode: str = "aligned") -> dict[str, Any] | None:
        """
        Predict desk zone in < 2 ms using the 2-Expert Position & Orientation Engine:
          - `aligned` (0° / 180°): blends Position-Invariant Dual-Mic + Full model + ITD consistency guard
            so sliding the phone across the desk (Center -> Top Center) NEVER swaps Left <-> Right.
          - `perpendicular` (~90° Vertical / Portrait): routes cleanly to the Vertical-Safe IMU + Mono-Audio
            expert without directional mic distortion or body-aspect-ratio penalties.
        """
        if not self.is_trained or self.pipeline is None:
            return None

        X = np.array([vector], dtype=np.float64)
        use_vertical = (orientation_mode == "perpendicular") and (self.pipeline_vertical is not None)

        if use_vertical and self.pipeline_vertical is not None:
            X_v = X[:, VERTICAL_SAFE_IDXS]
            probs = self.pipeline_vertical.predict_proba(X_v)[0].astype(np.float64)
            ood_pipe = self.pipeline_vertical
            ood_X = X_v
            ood_centroids = self.vert_centroids
            ood_radii = self.vert_radii
            expert_used = "vertical"
        elif self.pipeline_pos_inv is not None:
            X_p = X[:, POS_INV_IDXS]
            probs_full = self.pipeline.predict_proba(X)[0].astype(np.float64)
            probs_pos = self.pipeline_pos_inv.predict_proba(X_p)[0].astype(np.float64)
            probs = 0.62 * probs_pos + 0.38 * probs_full

            # Dual-Mic Acoustic ITD Sanity Guard: when Left & Right have clear stereo arrival separation
            # (e.g. -21 vs +18 samples) and the phone is aligned horizontally, prevent desk-edge frequency
            # shifts from ever flipping a clear Left tap into Right (or vice-versa)!
            if self.itd_lr_reliable and "left" in self.classes and "right" in self.classes:
                audio_rms = float(vector[FEATURE_NAMES.index("audio_peak_rms")])
                itd = float(vector[FEATURE_NAMES.index("audio_itd_samples")])
                l_idx = self.classes.index("left")
                r_idx = self.classes.index("right")
                ign_prob = sum(float(probs[i]) for i, c in enumerate(self.classes) if _is_ignore_label(c))
                if audio_rms >= 0.025 and ign_prob < 0.35 and (probs[l_idx] + probs[r_idx]) >= 0.42:
                    d_left = abs(itd - self.class_itd_medians["left"])
                    d_right = abs(itd - self.class_itd_medians["right"])
                    if d_left <= 12.0 and d_right >= 22.0:
                        probs[l_idx] += 0.16
                        probs[r_idx] = max(0.0, probs[r_idx] - 0.16)
                    elif d_right <= 12.0 and d_left >= 22.0:
                        probs[r_idx] += 0.16
                        probs[l_idx] = max(0.0, probs[l_idx] - 0.16)
                    s_p = float(np.sum(probs))
                    if s_p > 0:
                        probs = probs / s_p

            ood_pipe = self.pipeline_pos_inv
            ood_X = X_p
            ood_centroids = self.pos_centroids
            ood_radii = self.pos_radii
            expert_used = "aligned_dual_mic"
        else:
            probs = self.pipeline.predict_proba(X)[0].astype(np.float64)
            ood_pipe = self.pipeline
            ood_X = X
            ood_centroids = self.class_centroids
            ood_radii = self.class_radii
            expert_used = "legacy"

        order = np.argsort(probs)[::-1]
        best_idx = int(order[0])
        second_conf = float(probs[int(order[1])]) if len(order) > 1 else 0.0
        best_label = str(self.classes[best_idx])
        best_conf = float(probs[best_idx])
        margin = best_conf - second_conf
        ignore_prob = sum(float(probs[i]) for i, c in enumerate(self.classes) if _is_ignore_label(c))

        prob_map = {
            str(lbl): round(float(p), 3)
            for lbl, p in sorted(zip(self.classes, probs), key=lambda kv: kv[1], reverse=True)
        }

        ood_rejected = False
        ood_distance = 0.0
        if best_label in ood_centroids and best_label in ood_radii:
            var_step = ood_pipe.named_steps.get("var")
            scaler: StandardScaler = ood_pipe.named_steps["scaler"]
            X_in = var_step.transform(ood_X) if var_step is not None else ood_X
            x_scaled = scaler.transform(X_in)[0]
            centroid = np.array(ood_centroids[best_label], dtype=np.float64)
            if len(x_scaled) == len(centroid):
                ood_distance = float(np.linalg.norm(x_scaled - centroid))
                if ood_distance > float(ood_radii[best_label]):
                    ood_rejected = True

        # Strict Keyboard / Noise Protection: never trigger an action when the ignore class has
        # meaningful vote share (>= 28%) unless the winning tap class is overwhelmingly confident (>= 75%)!
        ignored_class = _is_ignore_label(best_label)
        ignored = (
            (ignored_class and best_conf >= 0.38)
            or (ignore_prob >= 0.28 and best_conf < 0.75)
            or ood_rejected
        )
        confident = (best_conf >= CONFIDENCE_THRESHOLD) and (margin >= MIN_PROB_MARGIN) and (not ood_rejected)
        accepted_hit = confident and (not ignored)

        if ood_rejected:
            display_label = "unknown_movement"
        elif ignored:
            display_label = "ignore"
        elif confident:
            display_label = best_label
        else:
            display_label = "uncertain"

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
            "expert": expert_used,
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
