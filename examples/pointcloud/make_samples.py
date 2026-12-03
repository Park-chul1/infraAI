"""Regenerate the synthetic LiDAR/sonar samples (fixed seed, no real survey data).

Pipe: 600 mm internal diameter, 12 m long, laid along +x with a 1 % fall.
* LiDAR (sample-lidar.xyz): air space only (water fills the invert below -0.20 m),
  squashed to an ellipse (about 12 % ovality) between 6.0 m and 7.0 m.
* Sonar (sample-sonar.csv): 0.5 m profiles, full ring (surcharged pipe), sediment
  rising to 0.12 m above the invert (20 % of diameter) between 3.0 m and 5.0 m.

    python3 examples/pointcloud/make_samples.py
"""
import math
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
R = 0.30
rng = np.random.default_rng(7)


def lidar():
    rows = []
    for x in np.arange(0, 12.0, 0.05):
        deformed = 6.0 <= x <= 7.0
        a, b = (R * 1.06, R * 0.94) if deformed else (R, R)       # ≈ 12 % ovality
        for theta in np.linspace(-math.pi, math.pi, 72, endpoint=False):
            y, z = a * math.cos(theta), b * math.sin(theta)
            if z < -0.20:                                         # under water: no LiDAR return
                continue
            rows.append((x, y + rng.normal(0, 0.003), z - 0.01 * x + rng.normal(0, 0.003)))
    with open(HERE / "sample-lidar.xyz", "w") as fh:
        fh.write("# synthetic sewer LiDAR, metres: x y z\n")
        fh.writelines(f"{x:.3f} {y:.4f} {z:.4f}\n" for x, y, z in rows)


def sonar():
    head = (0.02, 0.05)  # sonar head is not on the pipe centre
    with open(HERE / "sample-sonar.csv", "w") as fh:
        fh.write("distance_m,angle_deg,range_m\n")
        for d in np.arange(0, 10.01, 0.5):
            level = -R + (0.12 if 3.0 <= d <= 5.0 else 0.0)
            for angle in range(0, 360, 5):
                t = math.radians(angle)
                ux, uy = math.cos(t), math.sin(t)
                # ray from the head to the pipe wall (circle around 0,0)
                px, py = head
                bq = px * ux + py * uy
                dist = -bq + math.sqrt(bq * bq - (px * px + py * py - R * R))
                if uy < 0 and 3.0 <= d <= 5.0:  # hit the sediment surface first
                    dist = min(dist, (level - py) / uy)
                fh.write(f"{d:.2f},{angle},{dist + rng.normal(0, 0.002):.4f}\n")


if __name__ == "__main__":
    lidar()
    sonar()
