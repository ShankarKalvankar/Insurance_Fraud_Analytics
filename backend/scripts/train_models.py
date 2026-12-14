"""Train all models and write artifacts + metrics.json.  Usage: python backend/scripts/train_models.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ml.train import run_training

if __name__ == "__main__":
    run_training()
