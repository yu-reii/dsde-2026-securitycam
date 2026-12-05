"""Save side-by-side (previous | flagged) image pairs for random frames flagged is_duplicate,
so you can SEE whether they are really identical.   Usage: python inspect_duplicates.py [N]
Output: data_processed/dup_samples/pair_XX_camY_hashdiffZ.png  (left = previous kept frame, right = flagged)
"""
import io
import random
import sys
import zipfile

import pandas as pd
from PIL import Image

from config import DATA_DIR, MANIFEST_PATH, ZIP_PATH

N = int(sys.argv[1]) if len(sys.argv) > 1 else 12
m = pd.read_parquet(MANIFEST_PATH).sort_values(["camera_id", "timestamp", "filename"]).reset_index(drop=True)
idxs = m.index[m["is_duplicate"] & (m["camera_id"] == m["camera_id"].shift(1))].tolist()
random.seed(1)
picks = random.sample(idxs, min(N, len(idxs)))
out = DATA_DIR / "dup_samples"
out.mkdir(exist_ok=True)

W = 480
with zipfile.ZipFile(ZIP_PATH) as z:
    for k, i in enumerate(picks):
        ims = []
        for j in (i - 1, i):
            im = Image.open(io.BytesIO(z.read(m.at[j, "zip_path"]))).convert("RGB")
            ims.append(im.resize((W, int(im.height * W / im.width))))
        canvas = Image.new("RGB", (W * 2 + 10, max(x.height for x in ims)), "white")
        canvas.paste(ims[0], (0, 0))
        canvas.paste(ims[1], (W + 10, 0))
        name = f"pair_{k:02d}_cam{m.at[i, 'camera_id']}_hashdiff{m.at[i, 'hash_diff_prev']}.png"
        canvas.save(out / name)
print(f"Saved {len(picks)} pairs to {out}")
