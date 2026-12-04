from pathlib import Path
import shutil


PROJECT_ROOT = Path(__file__).resolve().parent
shutil.copytree(
    PROJECT_ROOT / "frontend",
    PROJECT_ROOT / "public",
    dirs_exist_ok=True,
)
